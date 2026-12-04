"""`/boost` 棘手缺陷排障与异体严审四步状态机（Boost Mode）。

强制状态机（跳步一律抛出 `ValueError`）：
`created -> reproduced -> root_caused -> fixed -> verified`（复查不通过打回 `rework`，从 `root_caused` 重新查起）

铁律门禁：
1. 未复现（无非空 `cmd` 与 `output`）不得定根因。
2. 未定根因（`stage != 'root_caused'`）不得提交修复。
3. 修复命令实跑（`run=True`）退出码非 0 不得标记 `fixed`。
4. 独立复查铁律：当设置了修复角色 `role` 时，`reviewer` 严禁与 `role` 相同（干活与验货分离）。

持久化位置：`.tower/boosts/BS-0001.json`
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

from ..board import Board, now_ts
from ..config import TowerConfig
from ..locks import tower_lock

_THREAD_LOCK = threading.RLock()
_BOOST_ID_RE = re.compile(r"^BS-(\d+)$")


def _boosts_dir(cfg: TowerConfig) -> Path:
    path = cfg.state_dir / "boosts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _boost_path(cfg: TowerConfig, boost_id: str) -> Path:
    cleaned = (boost_id or "").strip()
    if not _BOOST_ID_RE.match(cleaned):
        raise KeyError(f"unknown boost id {boost_id!r}")
    return _boosts_dir(cfg) / f"{cleaned}.json"


def _next_boost_id_unlocked(cfg: TowerConfig) -> str:
    highest = 0
    for p in _boosts_dir(cfg).glob("BS-*.json"):
        m = _BOOST_ID_RE.match(p.stem)
        if m:
            highest = max(highest, int(m.group(1)))
    return f"BS-{highest + 1:04d}"


def _load_boost_unlocked(cfg: TowerConfig, boost_id: str) -> dict[str, Any]:
    path = _boost_path(cfg, boost_id)
    if not path.exists():
        raise KeyError(f"unknown boost {boost_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_boost_unlocked(cfg: TowerConfig, record: dict[str, Any]) -> dict[str, Any]:
    record["updated_at"] = now_ts()
    path = _boost_path(cfg, record["id"])
    payload = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_suffix(f".json.tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)
    return record


def _log_ledger(cfg: TowerConfig, event: str, **fields: Any) -> None:
    try:
        Board(cfg).log(event, **fields)
    except Exception:
        pass


def _run_shell(cfg: TowerConfig, cmd: str, timeout: int = 300) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cfg.workspace),
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        combined = (stdout + ("\n" + stderr if stderr else "")).strip()
        return int(proc.returncode), combined
    except subprocess.TimeoutExpired as exc:
        stdout = (
            exc.stdout
            if isinstance(exc.stdout, str)
            else ((exc.stdout or b"").decode("utf-8", errors="replace"))
        )
        stderr = (
            exc.stderr
            if isinstance(exc.stderr, str)
            else ((exc.stderr or b"").decode("utf-8", errors="replace"))
        )
        msg = f"command timed out after {timeout}s: {cmd}"
        combined = "\n".join(part for part in (stdout.strip(), stderr.strip(), msg) if part).strip()
        return 124, combined


def start_boost(
    cfg: TowerConfig,
    bug_brief: str,
    role: str = "",
    reviewer: str = "",
) -> dict[str, Any]:
    """开启 `/boost` 深度排障单 `BS-XXXX`（初始阶段 `created`）。"""
    cleaned_brief = (bug_brief or "").strip()
    if not cleaned_brief:
        raise ValueError("bug_brief cannot be empty")

    cleaned_role = (role or "").strip()
    cleaned_reviewer = (reviewer or "").strip()
    if cleaned_role and cleaned_reviewer and cleaned_role == cleaned_reviewer:
        raise ValueError(
            f"independent review iron law violated: reviewer {cleaned_reviewer!r} "
            f"must differ from author role {cleaned_role!r}"
        )

    now = now_ts()
    with _THREAD_LOCK:
        with tower_lock(cfg):
            boost_id = _next_boost_id_unlocked(cfg)
            record: dict[str, Any] = {
                "id": boost_id,
                "bug_brief": cleaned_brief,
                "role": cleaned_role,
                "reviewer": cleaned_reviewer,
                "stage": "created",
                "status": "created",
                "reproduction": None,
                "root_cause": None,
                "fix": None,
                "reviews": [],
                "rework_reason": "",
                "history": [{"ts": now, "stage": "created"}],
                "created_at": now,
                "updated_at": now,
            }
            _save_boost_unlocked(cfg, record)

    _log_ledger(cfg, "boost_started", boost_id=record["id"], role=record["role"], reviewer=record["reviewer"])
    return {**record, "ok": True}


def record_reproduce(
    cfg: TowerConfig,
    boost_id: str,
    cmd: str,
    output: str = "",
    run: bool = False,
) -> dict[str, Any]:
    """第 1 步：记录真实复现命令与输出（`run=True` 时在工作区实跑），进入 `reproduced`。"""
    cleaned_cmd = (cmd or "").strip()
    if not cleaned_cmd:
        raise ValueError("reproduce cmd cannot be empty")

    with _THREAD_LOCK:
        current = _load_boost_unlocked(cfg, boost_id)
    if current.get("stage") not in ("created", "reproduced", "rework"):
        raise ValueError(
            f"boost {boost_id} is in stage {current.get('stage')!r}; "
            "record_reproduce requires stage 'created', 'reproduced', or 'rework'"
        )

    exit_code: int | None = None
    if run:
        exit_code, ran_output = _run_shell(cfg, cleaned_cmd)
        final_output = ran_output or (output or "").strip()
    else:
        final_output = (output or "").strip()

    if not final_output:
        raise ValueError("reproduce output cannot be empty: real reproduction evidence is required")

    now = now_ts()
    repro_data = {
        "cmd": cleaned_cmd,
        "output": final_output[-4000:],
        "exit_code": exit_code,
        "ran": bool(run),
        "ts": now,
    }

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_boost_unlocked(cfg, boost_id)
            if record.get("stage") not in ("created", "reproduced", "rework"):
                raise ValueError(
                    f"boost {boost_id} is in stage {record.get('stage')!r}; "
                    "record_reproduce requires stage 'created', 'reproduced', or 'rework'"
                )
            record["reproduction"] = repro_data
            record["stage"] = "reproduced"
            record["status"] = "reproduced"
            record.setdefault("history", []).append({"ts": now, "stage": "reproduced", "cmd": cleaned_cmd})
            _save_boost_unlocked(cfg, record)

    _log_ledger(cfg, "boost_reproduced", boost_id=boost_id, cmd=cleaned_cmd, ran=bool(run))
    return {**record, "ok": True}


def record_root_cause(
    cfg: TowerConfig,
    boost_id: str,
    hypothesis: str,
    files: list[str] | None = None,
) -> dict[str, Any]:
    """第 2 步：记录根因定位结论（仅允许在 `reproduced` 或 `rework` 阶段调用），进入 `root_caused`。"""
    cleaned_hyp = (hypothesis or "").strip()
    if not cleaned_hyp:
        raise ValueError("root cause hypothesis cannot be empty")
    cleaned_files = [str(f).strip() for f in (files or []) if str(f).strip()]

    now = now_ts()
    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_boost_unlocked(cfg, boost_id)
            stage = record.get("stage")
            if stage not in ("reproduced", "rework"):
                raise ValueError(
                    f"boost {boost_id} is in stage {stage!r}; "
                    "record_root_cause requires stage 'reproduced' or 'rework'"
                )
            record["root_cause"] = {
                "hypothesis": cleaned_hyp,
                "files": cleaned_files,
                "ts": now,
            }
            record["stage"] = "root_caused"
            record["status"] = "root_caused"
            record.setdefault("history", []).append({"ts": now, "stage": "root_caused", "files": cleaned_files})
            _save_boost_unlocked(cfg, record)

    _log_ledger(cfg, "boost_root_caused", boost_id=boost_id, files=cleaned_files)
    return {**record, "ok": True}


def record_fix(
    cfg: TowerConfig,
    boost_id: str,
    check_cmd: str,
    files: list[str] | None = None,
    output: str = "",
    run: bool = False,
) -> dict[str, Any]:
    """第 3 步：提交修复与回归验证（仅允许在 `root_caused` 阶段调用；`run=True` 时必须退出码为 0）。"""
    cleaned_cmd = (check_cmd or "").strip()
    if not cleaned_cmd:
        raise ValueError("fix check_cmd cannot be empty")
    cleaned_files = [str(f).strip() for f in (files or []) if str(f).strip()]

    with _THREAD_LOCK:
        current = _load_boost_unlocked(cfg, boost_id)
    if current.get("stage") != "root_caused":
        raise ValueError(
            f"boost {boost_id} is in stage {current.get('stage')!r}; "
            "record_fix requires stage 'root_caused'"
        )

    exit_code: int | None = None
    if run:
        exit_code, ran_output = _run_shell(cfg, cleaned_cmd)
        if exit_code != 0:
            raise ValueError(
                f"fix check_cmd failed with exit code {exit_code}: {ran_output[:500]}"
            )
        final_output = ran_output or (output or "").strip()
    else:
        final_output = (output or "").strip()

    now = now_ts()
    fix_data = {
        "check_cmd": cleaned_cmd,
        "files": cleaned_files,
        "output": final_output[-4000:],
        "exit_code": exit_code,
        "ran": bool(run),
        "ts": now,
    }

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_boost_unlocked(cfg, boost_id)
            if record.get("stage") != "root_caused":
                raise ValueError(
                    f"boost {boost_id} is in stage {record.get('stage')!r}; "
                    "record_fix requires stage 'root_caused'"
                )
            record["fix"] = fix_data
            record["stage"] = "fixed"
            record["status"] = "fixed"
            record.setdefault("history", []).append({"ts": now, "stage": "fixed", "check_cmd": cleaned_cmd})
            _save_boost_unlocked(cfg, record)

    _log_ledger(cfg, "boost_fixed", boost_id=boost_id, check_cmd=cleaned_cmd, files=cleaned_files, ran=bool(run))
    return {**record, "ok": True}


def record_review(
    cfg: TowerConfig,
    boost_id: str,
    verdict: str,
    reviewer: str = "",
    note: str = "",
    run_verify: bool = False,
) -> dict[str, Any]:
    """第 4 步：异体独立复查（仅允许 `fixed` 阶段；`reviewer` 严禁等于 `boost.role`）。"""
    cleaned_verdict = (verdict or "").strip().lower()
    if cleaned_verdict not in ("pass", "fail"):
        raise ValueError(f"invalid review verdict {verdict!r}; expected 'pass' or 'fail'")

    with _THREAD_LOCK:
        current = _load_boost_unlocked(cfg, boost_id)
    if current.get("stage") != "fixed":
        raise ValueError(
            f"boost {boost_id} is in stage {current.get('stage')!r}; "
            "record_review requires stage 'fixed'"
        )

    effective_reviewer = (reviewer or "").strip() or str(current.get("reviewer") or "").strip() or "qa"

    author_role = (current.get("role") or "").strip()
    if author_role and effective_reviewer == author_role:
        raise ValueError(
            f"independent review iron law violated: reviewer {effective_reviewer!r} "
            f"must differ from author role {author_role!r}"
        )

    verify_runs: list[dict[str, Any]] = []
    final_note = (note or "").strip()
    if run_verify:
        for vcmd in cfg.verify_commands or []:
            code, out = _run_shell(cfg, vcmd)
            verify_runs.append({"cmd": vcmd, "exit_code": code, "output": out[-2000:]})
            if code != 0:
                cleaned_verdict = "fail"
                fail_msg = f"verify command failed ({vcmd} -> exit {code})"
                final_note = f"{final_note}; {fail_msg}".strip("; ") if final_note else fail_msg

    new_state = "verified" if cleaned_verdict == "pass" else "rework"
    reason = "" if cleaned_verdict == "pass" else (final_note or "independent review rejected fix")
    now = now_ts()
    review_entry = {
        "ts": now,
        "reviewer": effective_reviewer,
        "verdict": cleaned_verdict,
        "note": final_note,
        "reason": reason,
        "verify_runs": verify_runs,
    }

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_boost_unlocked(cfg, boost_id)
            if record.get("stage") != "fixed":
                raise ValueError(
                    f"boost {boost_id} is in stage {record.get('stage')!r}; "
                    "record_review requires stage 'fixed'"
                )
            effective_reviewer = (
                (reviewer or "").strip()
                or str(record.get("reviewer") or "").strip()
                or "qa"
            )
            rec_author = (record.get("role") or "").strip()
            if rec_author and effective_reviewer == rec_author:
                raise ValueError(
                    f"independent review iron law violated: reviewer {effective_reviewer!r} "
                    f"must differ from author role {rec_author!r}"
                )
            review_entry["reviewer"] = effective_reviewer
            record.setdefault("reviews", []).append(review_entry)
            record["last_review"] = review_entry
            record["stage"] = new_state
            record["status"] = new_state
            record["rework_reason"] = reason
            record.setdefault("history", []).append(
                {"ts": now, "stage": new_state, "reviewer": effective_reviewer, "verdict": cleaned_verdict}
            )
            _save_boost_unlocked(cfg, record)

    _log_ledger(
        cfg,
        "boost_reviewed",
        boost_id=boost_id,
        reviewer=effective_reviewer,
        verdict=cleaned_verdict,
        status=new_state,
    )
    return {**record, "ok": True}


def show_boost(cfg: TowerConfig, boost_id: str) -> dict[str, Any]:
    """查看单个排障单详情。"""
    with _THREAD_LOCK:
        record = _load_boost_unlocked(cfg, boost_id)
    return {**record, "ok": True}


def list_boosts(cfg: TowerConfig) -> dict[str, Any]:
    """按编号顺序列出全部排障单。"""
    with _THREAD_LOCK:
        root = _boosts_dir(cfg)
        boosts: list[dict[str, Any]] = []
        for p in sorted(root.glob("BS-*.json")):
            if not _BOOST_ID_RE.match(p.stem):
                continue
            try:
                boosts.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    boosts.sort(key=lambda item: str(item.get("id", "")))
    return {"ok": True, "count": len(boosts), "boosts": boosts}
