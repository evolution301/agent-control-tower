"""Workflow orchestration mode (`/run-workflow`, stored in `.tower/workflows/WF-XXXX.json`).

Provides composable Python orchestration primitives (`step`, `parallel`, `pipeline`,
`phase`) as well as both a `.py` script runner (`run_workflow_script`) and a
declarative dict/JSON runner (`run_workflow_spec`).
"""

from __future__ import annotations

import inspect
import json
import os
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from .. import dispatch as dispatch_mod
from .. import swarm
from ..board import Board, now_ts
from ..config import TowerConfig
from ..locks import tower_lock

_LOCK = threading.RLock()
_WF_ID_RE = re.compile(r"^WF-(\d{4,})$")
_WORKER_CLEAN_RE = re.compile(r"[^a-z0-9_-]+")


class WorkflowGateError(RuntimeError):
    """Raised when `raise_on_fail=True` and a workflow phase or gate fails."""

    def __init__(self, message: str, record: dict[str, Any]):
        super().__init__(message)
        self.record = record


def _workflows_dir(cfg: TowerConfig) -> Path:
    path = cfg.state_dir / "workflows"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _normalize_wf_id(wf_id: str) -> str:
    raw = (wf_id or "").strip().upper()
    if raw.isdigit():
        return f"WF-{int(raw):04d}"
    return raw


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_suffix(f".json.tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)


def _reserve_workflow(cfg: TowerConfig, name: str, kind: str, spec_view: Any) -> dict[str, Any]:
    with _LOCK:
        with tower_lock(cfg):
            wf_dir = _workflows_dir(cfg)
            highest = 0
            for p in wf_dir.glob("WF-*.json"):
                m = _WF_ID_RE.match(p.stem)
                if m:
                    highest = max(highest, int(m.group(1)))
            wf_id = f"WF-{highest + 1:04d}"
            record = {
                "id": wf_id,
                "name": (name or wf_id).strip(),
                "kind": kind,
                "status": "running",
                "ok": False,
                "summary": "",
                "halted": False,
                "halted_phase": "",
                "created_at": now_ts(),
                "finished_at": "",
                "spec": spec_view,
                "trace": None,
            }
            _atomic_write_json(wf_dir / f"{wf_id}.json", record)
            return record


def _save_workflow(cfg: TowerConfig, record: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        with tower_lock(cfg):
            path = _workflows_dir(cfg) / f"{record['id']}.json"
            _atomic_write_json(path, record)
    return record


def _sanitize_spec(node: Any) -> Any:
    """Convert step/block descriptors into JSON-safe structures for persistence."""
    if callable(node):
        fn_name = getattr(node, "__name__", type(node).__name__)
        return f"<callable:{fn_name}>"
    if isinstance(node, dict):
        return {str(k): _sanitize_spec(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [_sanitize_spec(item) for item in node]
    if isinstance(node, Path):
        return str(node)
    if isinstance(node, (str, int, float, bool)) or node is None:
        return node
    return str(node)


# ---------------------------------------------------------------------------
# Public DSL Primitives
# ---------------------------------------------------------------------------


def step(
    name: str,
    *,
    brief: str = "",
    role: str = "",
    via: str = "swarm",
    workspace: str = "inherit",
    fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Create a single workflow step descriptor."""
    cleaned_name = (name or "").strip()
    if not cleaned_name:
        raise ValueError("step name cannot be empty")
    via_norm = (via or "swarm").strip().lower()
    if via_norm not in ("swarm", "dispatch", "fn"):
        raise ValueError(f"unsupported step via={via!r}; expected 'swarm' or 'dispatch'")
    desc: dict[str, Any] = {
        "type": "step",
        "name": cleaned_name,
        "brief": brief or "",
        "role": (role or "").strip(),
        "via": via_norm,
        "workspace": (workspace or "inherit").strip(),
    }
    if fn is not None:
        if not callable(fn):
            raise TypeError(f"step fn must be callable, got {type(fn).__name__}")
        desc["fn"] = fn
    return desc


def parallel(*items: Any, max_workers: int = 4) -> dict[str, Any]:
    """Run child steps or nested blocks concurrently in a ThreadPoolExecutor."""
    if len(items) == 1 and isinstance(items[0], (list, tuple)):
        children = list(items[0])
    else:
        children = list(items)
    if max_workers < 1:
        raise ValueError("max_workers must be >= 1")
    return {
        "type": "parallel",
        "max_workers": int(max_workers),
        "items": children,
    }


def pipeline(*stages: Any) -> dict[str, Any]:
    """Run stages sequentially, substituting `{prev}` with the previous stage's summary."""
    if len(stages) == 1 and isinstance(stages[0], (list, tuple)):
        children = list(stages[0])
    else:
        children = list(stages)
    return {
        "type": "pipeline",
        "stages": children,
    }


def phase(name: str, body: Any, *, gate_cmd: str = "") -> dict[str, Any]:
    """Execute `body` and enforce an optional shell `gate_cmd` in `cfg.workspace`."""
    cleaned_name = (name or "").strip()
    if not cleaned_name:
        raise ValueError("phase name cannot be empty")
    return {
        "type": "phase",
        "name": cleaned_name,
        "body": body,
        "gate_cmd": (gate_cmd or "").strip(),
    }


# ---------------------------------------------------------------------------
# Execution Engine
# ---------------------------------------------------------------------------


def _format_brief(template: str, prev_summary: str) -> str:
    if not template or "{prev}" not in template:
        return template or ""
    try:
        return template.format(prev=prev_summary)
    except (KeyError, ValueError, IndexError):
        return template.replace("{prev}", prev_summary)


def _safe_worker_name(raw: str) -> str:
    candidate = _WORKER_CLEAN_RE.sub("-", (raw or "").strip().lower()).strip("-_")
    if not candidate or not candidate[0].isalnum():
        candidate = f"wf-{candidate}" if candidate else "wf-step"
    if candidate in ("all", "coordinator") or candidate.startswith("coordinator-"):
        candidate = f"wf-{candidate}"
    return swarm.validate_worker_name(candidate[:24].rstrip("-_") or "wf-step")


def _call_step_fn(fn: Callable[..., Any], cfg: TowerConfig, prev_summary: str) -> Any:
    try:
        sig = inspect.signature(fn)
        positional = [
            p
            for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
        if has_varargs or len(positional) >= 2:
            return fn(cfg, prev_summary)
        if len(positional) == 0:
            return fn()
    except (TypeError, ValueError):
        pass
    return fn(cfg)


def _exec_step(cfg: TowerConfig, node: dict[str, Any], prev_summary: str, wf_id: str) -> dict[str, Any]:
    name = str(node.get("name") or "step").strip()
    raw_brief = str(node.get("brief") or "")
    formatted_brief = _format_brief(raw_brief, prev_summary)
    role = str(node.get("role") or "").strip()
    via = str(node.get("via") or "swarm").strip().lower()
    workspace = str(node.get("workspace") or "inherit").strip() or "inherit"
    fn = node.get("fn")
    started_at = now_ts()

    if callable(fn):
        try:
            raw_res = _call_step_fn(fn, cfg, prev_summary)
            if isinstance(raw_res, dict):
                ok = bool(raw_res.get("ok", True))
                summary = str(raw_res.get("summary") or raw_res.get("output") or "")
                if not summary and "ok" not in raw_res:
                    summary = json.dumps(raw_res, ensure_ascii=False)
                return {
                    "type": "step",
                    "name": name,
                    "mode": "fn",
                    "ok": ok,
                    "summary": summary,
                    "brief": formatted_brief,
                    "detail": _sanitize_spec(raw_res),
                    "started_at": started_at,
                    "finished_at": now_ts(),
                }
            if isinstance(raw_res, bool):
                return {
                    "type": "step",
                    "name": name,
                    "mode": "fn",
                    "ok": raw_res,
                    "summary": f"{name}: {'ok' if raw_res else 'failed'}",
                    "brief": formatted_brief,
                    "started_at": started_at,
                    "finished_at": now_ts(),
                }
            return {
                "type": "step",
                "name": name,
                "mode": "fn",
                "ok": True,
                "summary": "" if raw_res is None else str(raw_res),
                "brief": formatted_brief,
                "started_at": started_at,
                "finished_at": now_ts(),
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "type": "step",
                "name": name,
                "mode": "fn",
                "ok": False,
                "summary": f"{type(exc).__name__}: {exc}",
                "error": str(exc),
                "brief": formatted_brief,
                "started_at": started_at,
                "finished_at": now_ts(),
            }

    effective_brief = formatted_brief.strip() or f"Execute workflow step: {name}"

    if via == "dispatch":
        target_role = role if role in cfg.roles else (next(iter(cfg.roles), "") if not role else "")
        if target_role and target_role in cfg.roles:
            board = Board(cfg)
            with _LOCK:
                with tower_lock(cfg):
                    task = board.create(target_role, effective_brief, batch=wf_id)
            dispatched = dispatch_mod.dispatch(cfg, board, task)
            if isinstance(dispatched, dict):
                ok = bool(dispatched.get("ok", dispatched.get("status") != "failed"))
                summary = str(dispatched.get("summary") or f"task {task.id}")
                task_id = str(dispatched.get("id") or task.id)
                status = str(dispatched.get("status") or "reported")
            else:
                status = str(dispatched.status)
                ok = status not in ("failed", "rework") and dispatched.state not in ("blocked", "failed")
                rep = dispatched.report or {}
                summary = str(rep.get("summary") or f"task {dispatched.id} ({status})")
                task_id = dispatched.id
            return {
                "type": "step",
                "name": name,
                "mode": "dispatch",
                "role": target_role,
                "task_id": task_id,
                "status": status,
                "ok": ok,
                "summary": summary,
                "brief": effective_brief,
                "started_at": started_at,
                "finished_at": now_ts(),
            }

    # Default / fallback: execute a Swarm worker turn.
    # Serialize worker registration (`add_workers(..., auto_wake=False)`) so parallel
    # branches never race on `state.json`, then run the turn concurrently via `post_message`.
    base_worker = _safe_worker_name(role or name)
    need_post = True
    with _LOCK:
        state = swarm.load_state(cfg)
        existing = state.workers.get(base_worker)
        if existing is not None and existing.state == "waiting":
            worker_used = base_worker
        else:
            worker_used = base_worker
            if existing is not None:
                # Either killed or currently working in a sibling parallel branch
                suffix_idx = 2
                while _safe_worker_name(f"{base_worker[:19]}-{suffix_idx}") in state.workers:
                    suffix_idx += 1
                worker_used = _safe_worker_name(f"{base_worker[:19]}-{suffix_idx}")
            swarm.add_workers(
                cfg,
                worker_used,
                effective_brief,
                workspace=workspace,
                auto_wake=False,
            )

    swarm_res = swarm.post_message(cfg, f"@{worker_used} {effective_brief}") if need_post else {}

    replies = swarm_res.get("replies") or []
    if replies:
        first = replies[0]
        ok = int(first.get("exit_code", 0)) == 0
        msg_body = str((first.get("message") or {}).get("body") or "").strip()
        summary = msg_body.splitlines()[0] if msg_body else effective_brief
    else:
        ok = bool(swarm_res.get("ok", True))
        summary = effective_brief

    return {
        "type": "step",
        "name": name,
        "mode": "swarm",
        "worker": worker_used,
        "ok": ok,
        "summary": summary,
        "brief": effective_brief,
        "started_at": started_at,
        "finished_at": now_ts(),
    }


def _exec_parallel(cfg: TowerConfig, node: dict[str, Any], prev_summary: str, wf_id: str) -> dict[str, Any]:
    raw_items = node.get("items")
    if raw_items is None:
        raw_items = node.get("steps") or node.get("children") or []
    items = list(raw_items)
    max_workers = max(1, int(node.get("max_workers", 4) or 4))
    started_at = now_ts()

    if not items:
        return {
            "type": "parallel",
            "ok": True,
            "max_workers": max_workers,
            "results": [],
            "summary": "",
            "halted": False,
            "started_at": started_at,
            "finished_at": now_ts(),
        }

    with ThreadPoolExecutor(max_workers=min(max_workers, len(items))) as pool:
        futures = [pool.submit(_exec_node, cfg, child, prev_summary, wf_id) for child in items]
        results = [fut.result() for fut in futures]

    ok = all(bool(r.get("ok", False)) for r in results)
    halted = any(bool(r.get("halted", False)) for r in results)
    summaries = [str(r.get("summary") or "").strip() for r in results if str(r.get("summary") or "").strip()]
    return {
        "type": "parallel",
        "ok": ok,
        "halted": halted,
        "max_workers": max_workers,
        "results": results,
        "summary": " | ".join(summaries),
        "started_at": started_at,
        "finished_at": now_ts(),
    }


def _exec_pipeline(cfg: TowerConfig, node: dict[str, Any], prev_summary: str, wf_id: str) -> dict[str, Any]:
    raw_stages = node.get("stages")
    if raw_stages is None:
        raw_stages = node.get("steps") or node.get("items") or []
    stages = list(raw_stages)
    started_at = now_ts()

    results: list[dict[str, Any]] = []
    rolling_prev = prev_summary
    ok = True
    halted = False
    halted_at = ""

    for idx, stage in enumerate(stages):
        res = _exec_node(cfg, stage, rolling_prev, wf_id)
        results.append(res)
        rolling_prev = str(res.get("summary") or "")
        if not res.get("ok", False):
            ok = False
            halted = True
            halted_at = str(res.get("halted_phase") or res.get("name") or f"stage-{idx + 1}")
            break

    return {
        "type": "pipeline",
        "ok": ok,
        "halted": halted,
        "halted_at": halted_at,
        "results": results,
        "summary": rolling_prev,
        "started_at": started_at,
        "finished_at": now_ts(),
    }


def _exec_phase(cfg: TowerConfig, node: dict[str, Any], prev_summary: str, wf_id: str) -> dict[str, Any]:
    name = str(node.get("name") or "phase").strip()
    body = node.get("body")
    if body is None:
        body = node.get("steps") or node.get("items")
    gate_cmd = str(node.get("gate_cmd") or "").strip()
    started_at = now_ts()

    if isinstance(body, (list, tuple)):
        body_node: dict[str, Any] = {"type": "pipeline", "stages": list(body)}
    elif isinstance(body, dict):
        body_node = body
    elif callable(body):
        body_node = step(name, fn=body)
    else:
        raise ValueError(f"phase {name!r} has invalid body: {body!r}")

    body_res = _exec_node(cfg, body_node, prev_summary, wf_id)
    body_ok = bool(body_res.get("ok", False))

    gate_info: dict[str, Any] | None = None
    gate_ok = True
    if gate_cmd:
        if body_ok:
            timed_out = False
            try:
                proc = subprocess.run(
                    gate_cmd,
                    cwd=str(cfg.workspace),
                    shell=True,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=300,
                )
                returncode = int(proc.returncode)
                raw_stdout = proc.stdout or ""
                raw_stderr = proc.stderr or ""
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                returncode = 124
                raw_stdout = (
                    exc.stdout
                    if isinstance(exc.stdout, str)
                    else ((exc.stdout or b"").decode("utf-8", errors="replace"))
                )
                raw_stderr = (
                    exc.stderr
                    if isinstance(exc.stderr, str)
                    else ((exc.stderr or b"").decode("utf-8", errors="replace"))
                )
                timeout_msg = f"gate_cmd timed out after 300s: {gate_cmd}"
                raw_stderr = f"{raw_stderr}\n{timeout_msg}".strip() if raw_stderr else timeout_msg

            gate_ok = returncode == 0
            combined_out = (raw_stdout + ("\n" + raw_stderr if raw_stderr else "")).strip()
            gate_info = {
                "cmd": gate_cmd,
                "returncode": returncode,
                "ok": gate_ok,
                "timed_out": timed_out,
                "output": combined_out[-2000:],
            }
        else:
            gate_ok = False
            gate_info = {
                "cmd": gate_cmd,
                "returncode": -1,
                "ok": False,
                "skipped": "phase body failed before gate_cmd",
                "output": "",
            }

    phase_ok = body_ok and gate_ok
    summary = str(body_res.get("summary") or "")
    if not phase_ok:
        if body_ok and gate_info is not None:
            summary = f"phase {name!r} gate failed (exit {gate_info['returncode']}): {gate_cmd}"
        elif not summary:
            summary = f"phase {name!r} failed"

    return {
        "type": "phase",
        "name": name,
        "ok": phase_ok,
        "halted": not phase_ok,
        "halted_phase": "" if phase_ok else name,
        "body": body_res,
        "gate": gate_info,
        "summary": summary,
        "started_at": started_at,
        "finished_at": now_ts(),
    }


def _exec_node(cfg: TowerConfig, node: Any, prev_summary: str, wf_id: str) -> dict[str, Any]:
    if callable(node):
        return _exec_step(cfg, step(getattr(node, "__name__", "fn-step"), fn=node), prev_summary, wf_id)
    if isinstance(node, (list, tuple)):
        return _exec_pipeline(cfg, {"type": "pipeline", "stages": list(node)}, prev_summary, wf_id)
    if not isinstance(node, dict):
        raise ValueError(f"unsupported workflow node: {node!r}")

    if "workflow" in node and "type" not in node:
        return _exec_node(cfg, node["workflow"], prev_summary, wf_id)

    kind = str(node.get("type") or "step").strip().lower()
    if kind == "step":
        return _exec_step(cfg, node, prev_summary, wf_id)
    if kind == "parallel":
        return _exec_parallel(cfg, node, prev_summary, wf_id)
    if kind == "pipeline":
        return _exec_pipeline(cfg, node, prev_summary, wf_id)
    if kind == "phase":
        return _exec_phase(cfg, node, prev_summary, wf_id)
    raise ValueError(f"unknown workflow node type {kind!r}")


def _execute_and_persist(
    cfg: TowerConfig,
    node: Any,
    *,
    name: str = "",
    kind: str = "spec",
    extra_meta: dict[str, Any] | None = None,
    raise_on_fail: bool = False,
) -> dict[str, Any]:
    board = Board(cfg)
    record = _reserve_workflow(cfg, name=name, kind=kind, spec_view=_sanitize_spec(node))
    if extra_meta:
        record.update(extra_meta)
    wf_id = record["id"]
    board.log("workflow_started", id=wf_id, name=record["name"], kind=kind)

    try:
        trace = _exec_node(cfg, node, "", wf_id)
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}"
        record.update(
            {
                "ok": False,
                "status": "failed",
                "summary": err_msg,
                "error": str(exc),
                "halted": True,
                "halted_phase": "",
                "finished_at": now_ts(),
                "trace": {"ok": False, "error": str(exc), "summary": err_msg},
            }
        )
        _save_workflow(cfg, record)
        board.log(
            "workflow_finished",
            id=wf_id,
            name=record["name"],
            ok=False,
            status="failed",
            error=err_msg[:300],
        )
        raise

    ok = bool(trace.get("ok", False))
    halted_phase = str(trace.get("halted_phase") or trace.get("halted_at") or "")

    record.update(
        {
            "ok": ok,
            "status": "completed" if ok else "failed",
            "summary": str(trace.get("summary") or ""),
            "halted": bool(trace.get("halted", not ok)),
            "halted_phase": halted_phase,
            "finished_at": now_ts(),
            "trace": trace,
        }
    )
    _save_workflow(cfg, record)
    board.log(
        "workflow_finished",
        id=wf_id,
        name=record["name"],
        ok=ok,
        status=record["status"],
        halted_phase=halted_phase,
    )
    if raise_on_fail and not ok:
        raise WorkflowGateError(
            f"workflow {wf_id} failed" + (f" at {halted_phase}" if halted_phase else ""),
            record,
        )
    return record


# ---------------------------------------------------------------------------
# Public Runners & Queries
# ---------------------------------------------------------------------------


def run_workflow_script(
    cfg: TowerConfig,
    script_path: str | Path,
    name: str = "",
    args: dict[str, Any] | None = None,
    *,
    raise_on_fail: bool = False,
) -> dict[str, Any]:
    """Execute a `.py` workflow file and persist its trace to `.tower/workflows/WF-XXXX.json`."""
    path = Path(script_path)
    if not path.is_absolute():
        candidate = Path(cfg.workspace) / path
        if candidate.exists():
            path = candidate
    if not path.exists():
        raise FileNotFoundError(f"workflow script not found: {script_path}")

    source = path.read_text(encoding="utf-8")
    executed_records: list[dict[str, Any]] = []
    wf_name_default = (name or path.stem).strip()

    def _inline_run(node: Any, *, name: str = "") -> dict[str, Any]:
        rec = _execute_and_persist(
            cfg,
            node,
            name=name or wf_name_default,
            kind="script",
            extra_meta={"script_path": str(path), "args": dict(args or {})},
            raise_on_fail=raise_on_fail,
        )
        executed_records.append(rec)
        return rec

    ns: dict[str, Any] = {
        "__name__": "__tower_workflow__",
        "__file__": str(path),
        "step": step,
        "parallel": parallel,
        "pipeline": pipeline,
        "phase": phase,
        "run": _inline_run,
        "cfg": cfg,
        "args": dict(args or {}),
    }
    code = compile(source, str(path), "exec")
    exec(code, ns)  # noqa: S102 - intentional local workflow script runner

    if executed_records:
        return executed_records[-1]

    wf_obj = ns.get("WORKFLOW")
    if wf_obj is None:
        wf_obj = ns.get("workflow")
    if wf_obj is None:
        raise ValueError(
            f"workflow script {path.name!r} neither defined `WORKFLOW = ...` nor called `run(...)`"
        )
    if callable(wf_obj) and not isinstance(wf_obj, dict):
        sig = inspect.signature(wf_obj)
        if len(sig.parameters) >= 2:
            wf_obj = wf_obj(cfg, dict(args or {}))
        elif len(sig.parameters) == 1:
            wf_obj = wf_obj(cfg)
        else:
            wf_obj = wf_obj()

    return _execute_and_persist(
        cfg,
        wf_obj,
        name=wf_name_default,
        kind="script",
        extra_meta={"script_path": str(path), "args": dict(args or {})},
        raise_on_fail=raise_on_fail,
    )


def run_workflow_spec(
    cfg: TowerConfig,
    spec: dict[str, Any],
    name: str = "",
    *,
    raise_on_fail: bool = False,
) -> dict[str, Any]:
    """Execute a declarative JSON/dict workflow and persist `WF-XXXX.json`."""
    if not isinstance(spec, dict) or not spec:
        raise ValueError("workflow spec must be a non-empty dict")
    resolved_name = (name or str(spec.get("name") or "")).strip()
    return _execute_and_persist(
        cfg,
        spec,
        name=resolved_name,
        kind="spec",
        raise_on_fail=raise_on_fail,
    )


def show_workflow(cfg: TowerConfig, wf_id: str) -> dict[str, Any]:
    """Load a single workflow record `WF-XXXX` from `.tower/workflows/`."""
    norm = _normalize_wf_id(wf_id)
    path = _workflows_dir(cfg) / f"{norm}.json"
    if not path.exists():
        raise KeyError(f"unknown workflow {wf_id!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def list_workflows(cfg: TowerConfig) -> dict[str, Any]:
    """List all persisted workflows sorted by ID."""
    wf_dir = cfg.state_dir / "workflows"
    items: list[dict[str, Any]] = []
    if wf_dir.exists():
        for path in sorted(wf_dir.glob("WF-*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                items.append(data)
            except (OSError, ValueError):
                continue
    items.sort(key=lambda item: str(item.get("id") or ""))
    return {
        "ok": True,
        "count": len(items),
        "workflows": items,
    }
