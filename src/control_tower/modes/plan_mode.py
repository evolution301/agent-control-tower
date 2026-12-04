"""`/plan` 与 `/grill-me` 方案对齐与审批执行门禁模式（Plan Mode）。

状态流转：
- `grilling`  : 正在向需求方追问架构、范围、边界异常与验收标准
- `answered`  : 已记录澄清回答，待整理编号步骤草案
- `draft`     : 已生成结构化分步方案草案，等待人工审批签字
- `approved`  : 已人工签字放行（唯一允许进入 `execute_plan` 的合法前置状态）
- `executing` : 正在按步骤派发蜂群或角色任务
- `executed`  : 全部步骤已派发完成

持久化位置：`.tower/plans/PL-0001.json`
"""

from __future__ import annotations

import inspect
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from .. import dispatch as dispatch_mod
from .. import swarm as swarm_mod
from ..board import Board, now_ts
from ..config import TowerConfig
from ..locks import tower_lock

_THREAD_LOCK = threading.RLock()
_PLAN_ID_RE = re.compile(r"^PL-(\d+)$")


def _plans_dir(cfg: TowerConfig) -> Path:
    path = cfg.state_dir / "plans"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _plan_path(cfg: TowerConfig, plan_id: str) -> Path:
    cleaned = (plan_id or "").strip()
    if not _PLAN_ID_RE.match(cleaned):
        raise KeyError(f"unknown plan id {plan_id!r}")
    return _plans_dir(cfg) / f"{cleaned}.json"


def _next_plan_id_unlocked(cfg: TowerConfig) -> str:
    highest = 0
    for p in _plans_dir(cfg).glob("PL-*.json"):
        m = _PLAN_ID_RE.match(p.stem)
        if m:
            highest = max(highest, int(m.group(1)))
    return f"PL-{highest + 1:04d}"


def _load_plan_unlocked(cfg: TowerConfig, plan_id: str) -> dict[str, Any]:
    path = _plan_path(cfg, plan_id)
    if not path.exists():
        raise KeyError(f"unknown plan {plan_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_plan_unlocked(cfg: TowerConfig, record: dict[str, Any]) -> dict[str, Any]:
    record["updated_at"] = now_ts()
    path = _plan_path(cfg, record["id"])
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


def _generate_grill_questions(brief: str) -> list[str]:
    topic = " ".join(brief.strip().split())
    short = topic if len(topic) <= 48 else topic[:45] + "..."
    return [
        f"【架构与接口边界】针对「{short}」，核心模块拆分、数据持久化路径与对外调用契约是否已有既定规范或兼容要求？",
        f"【改动范围与禁区】本次「{short}」允许新增/修改哪些目录与文件，哪些存量核心配置或公共入口严禁触碰？",
        f"【边界与异常兜底】在并发读写、空输入/非法参数、外部依赖超时或中途失败时，「{short}」应拒绝报错还是降级回滚？",
        f"【客观验收标准】「{short}」交付时以哪些具体测试命令（verify_commands）、状态码或指标作为 100% 完成的签字依据？",
    ]


def _dispatch_step(cfg: TowerConfig, role_name: str, brief_text: str, *, batch: str) -> str:
    """兼容真实 `dispatch(cfg, board, task)` 与测试桩的四参 `(cfg, board, role, brief)` 签名。"""
    board = Board(cfg)
    fn = dispatch_mod.dispatch
    params = list(inspect.signature(fn).parameters.values())
    pos_params = [
        p
        for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    required_pos = [p for p in pos_params if p.default is inspect.Parameter.empty]
    if (len(pos_params) >= 4 and len(required_pos) >= 4) or (
        len(pos_params) >= 3 and pos_params[2].name in ("role", "role_name")
    ):
        res = fn(cfg, board, role_name, brief_text)
        if isinstance(res, dict):
            return str(res.get("id") or "")
        return str(getattr(res, "id", "") or "")

    task = board.create(role_name, brief_text, batch=batch)
    settled = fn(cfg, board, task)
    return str(getattr(settled, "id", task.id))


def grill(
    cfg: TowerConfig,
    brief: str,
    title: str = "",
    questions: list[str] | None = None,
) -> dict[str, Any]:
    """发起 `/grill-me` 需求边界追问，创建 `status='grilling'` 的方案单 `PL-XXXX`。"""
    cleaned_brief = (brief or "").strip()
    if not cleaned_brief:
        raise ValueError("plan brief cannot be empty")

    if questions is not None:
        final_questions = [str(q).strip() for q in questions if str(q).strip()]
        if not final_questions:
            final_questions = _generate_grill_questions(cleaned_brief)
    else:
        final_questions = _generate_grill_questions(cleaned_brief)

    resolved_title = (title or "").strip() or cleaned_brief.splitlines()[0][:80]
    now = now_ts()

    with _THREAD_LOCK:
        with tower_lock(cfg):
            plan_id = _next_plan_id_unlocked(cfg)
            record: dict[str, Any] = {
                "id": plan_id,
                "title": resolved_title,
                "brief": cleaned_brief,
                "status": "grilling",
                "questions": final_questions,
                "answers": {},
                "steps": [],
                "files": [],
                "verify_commands": [],
                "approved_by": "",
                "approved_at": "",
                "approval_note": "",
                "execution": None,
                "created_at": now,
                "updated_at": now,
            }
            _save_plan_unlocked(cfg, record)

    _log_ledger(cfg, "plan_grill_started", plan_id=record["id"], title=resolved_title, questions=len(final_questions))
    return {**record, "ok": True}


def answer_grill(
    cfg: TowerConfig,
    plan_id: str,
    answers: dict[str, str] | list[str],
) -> dict[str, Any]:
    """记录 `/grill-me` 边界澄清回答，将方案单推进至 `status='answered'`。"""
    if isinstance(answers, dict):
        normalized = {str(k).strip(): str(v).strip() for k, v in answers.items() if str(k).strip()}
    elif isinstance(answers, list):
        normalized = {f"Q{idx}": str(ans).strip() for idx, ans in enumerate(answers, start=1) if str(ans).strip()}
    else:
        raise ValueError("answers must be a dict or list of strings")

    if not normalized:
        raise ValueError("answers cannot be empty")

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_plan_unlocked(cfg, plan_id)
            if record.get("status") in ("executing", "executed"):
                raise ValueError(f"cannot answer grill on plan {plan_id} in status {record.get('status')!r}")
            merged = dict(record.get("answers") or {})
            merged.update(normalized)
            record["answers"] = merged
            record["status"] = "answered"
            _save_plan_unlocked(cfg, record)

    _log_ledger(cfg, "plan_grill_answered", plan_id=plan_id, answer_count=len(normalized))
    return {**record, "ok": True}


def draft_plan(
    cfg: TowerConfig,
    brief: str,
    steps: list[str],
    title: str = "",
    plan_id: str = "",
    files: list[str] | None = None,
    verify_commands: list[str] | None = None,
) -> dict[str, Any]:
    """创建或更新分步执行方案草案（`status='draft'`）。"""
    cleaned_steps = [str(s).strip() for s in (steps or []) if str(s).strip()]
    if not cleaned_steps:
        raise ValueError("plan steps cannot be empty")

    numbered_steps = [
        {"index": idx, "title": step_title, "status": "pending"}
        for idx, step_title in enumerate(cleaned_steps, start=1)
    ]
    cleaned_brief = (brief or "").strip()
    cleaned_title = (title or "").strip()

    with _THREAD_LOCK:
        with tower_lock(cfg):
            if (plan_id or "").strip():
                record = _load_plan_unlocked(cfg, plan_id.strip())
                if record.get("status") in ("executing", "executed"):
                    raise ValueError(f"cannot re-draft plan {plan_id} in status {record.get('status')!r}")
                if cleaned_brief:
                    record["brief"] = cleaned_brief
                if cleaned_title:
                    record["title"] = cleaned_title
                record["steps"] = numbered_steps
                if files is not None:
                    record["files"] = [str(f).strip() for f in files if str(f).strip()]
                if verify_commands is not None:
                    record["verify_commands"] = [str(c).strip() for c in verify_commands if str(c).strip()]
                # 草案变更后重置审批状态，强制重新签字
                record["status"] = "draft"
                record["approved_by"] = ""
                record["approved_at"] = ""
                record["approval_note"] = ""
                _save_plan_unlocked(cfg, record)
            else:
                if not cleaned_brief:
                    raise ValueError("plan brief cannot be empty when creating a new draft")
                new_id = _next_plan_id_unlocked(cfg)
                now = now_ts()
                record = {
                    "id": new_id,
                    "title": cleaned_title or cleaned_brief.splitlines()[0][:80],
                    "brief": cleaned_brief,
                    "status": "draft",
                    "questions": [],
                    "answers": {},
                    "steps": numbered_steps,
                    "files": [str(f).strip() for f in (files or []) if str(f).strip()],
                    "verify_commands": [str(c).strip() for c in (verify_commands or []) if str(c).strip()],
                    "approved_by": "",
                    "approved_at": "",
                    "approval_note": "",
                    "execution": None,
                    "created_at": now,
                    "updated_at": now,
                }
                _save_plan_unlocked(cfg, record)

    _log_ledger(cfg, "plan_drafted", plan_id=record["id"], step_count=len(numbered_steps))
    return {**record, "ok": True}


def approve_plan(
    cfg: TowerConfig,
    plan_id: str,
    by: str = "operator",
    note: str = "",
) -> dict[str, Any]:
    """人工签字批准方案（`status='approved'`），并将 `plan_approved` 记入主审计账本。"""
    approver = (by or "").strip() or "operator"
    cleaned_note = (note or "").strip()

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_plan_unlocked(cfg, plan_id)
            if not record.get("steps"):
                raise ValueError(f"cannot approve plan {plan_id} without steps; call draft_plan first")
            if record.get("status") in ("executing", "executed"):
                raise ValueError(f"plan {plan_id} is already {record.get('status')!r}")
            record["status"] = "approved"
            record["approved_by"] = approver
            record["approved_at"] = now_ts()
            record["approval_note"] = cleaned_note
            _save_plan_unlocked(cfg, record)

    _log_ledger(cfg, "plan_approved", plan_id=record["id"], by=approver, note=cleaned_note)
    return {**record, "ok": True}


def execute_plan(
    cfg: TowerConfig,
    plan_id: str,
    via: str = "swarm",
    role: str = "",
) -> dict[str, Any]:
    """执行已批准方案：未签字（`status != 'approved'`）一律抛出 `ValueError` 硬拒绝。"""
    mode = (via or "swarm").strip().lower()
    if mode not in ("swarm", "dispatch"):
        raise ValueError(f"unsupported execution mode {via!r}; expected 'swarm' or 'dispatch'")

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_plan_unlocked(cfg, plan_id)
            if record.get("status") != "approved":
                raise ValueError(
                    f"plan {plan_id} cannot be executed in status {record.get('status')!r}; "
                    "status must be 'approved' (call approve_plan first)"
                )
            steps = list(record.get("steps") or [])
            if not steps:
                raise ValueError(f"plan {plan_id} has no steps to execute")

            target_role = (role or "").strip()
            if mode == "dispatch":
                if not target_role:
                    target_role = next(iter(cfg.roles), "")
                if not target_role or target_role not in cfg.roles:
                    raise ValueError(
                        f"unknown or missing role {target_role!r} for plan dispatch"
                    )

            record["status"] = "executing"
            _save_plan_unlocked(cfg, record)

    _log_ledger(cfg, "plan_executing", plan_id=plan_id, via=mode)

    step_titles = [str(s["title"]) for s in steps]
    brief_text = str(record["brief"])

    try:
        if mode == "swarm":
            worker_base = "plan"
            try:
                existing_workers = swarm_mod.load_state(cfg).workers
                if "plan" in existing_workers or "plan-1" in existing_workers:
                    worker_base = f"plan-{plan_id.lower().replace('-', '')}"
            except Exception:
                worker_base = "plan"

            swarm_res = swarm_mod.add_workers(
                cfg,
                worker_base,
                brief_text,
                tasks=step_titles,
                workspace="share",
            )
            added_names = [w["name"] for w in (swarm_res.get("added") or []) if isinstance(w, dict) and "name" in w]
            execution_info: dict[str, Any] = {
                "via": "swarm",
                "worker_base": worker_base,
                "workers": added_names,
                "swarm_result": swarm_res,
                "executed_at": now_ts(),
            }
            updated_steps = []
            for idx, s in enumerate(steps):
                item = dict(s)
                item["status"] = "done"
                if idx < len(added_names):
                    item["worker"] = added_names[idx]
                updated_steps.append(item)
        else:
            dispatched_tasks: list[str] = []
            updated_steps = []
            for s in steps:
                step_brief = f"[{plan_id} Step {s['index']}] {s['title']}\n\nContext:\n{brief_text}"
                task_id = _dispatch_step(cfg, target_role, step_brief, batch=plan_id)
                dispatched_tasks.append(task_id)
                item = dict(s)
                item["status"] = "done"
                item["task_id"] = task_id
                updated_steps.append(item)
            execution_info = {
                "via": "dispatch",
                "role": target_role,
                "tasks": dispatched_tasks,
                "executed_at": now_ts(),
            }
    except Exception:
        # 派发异常时恢复为 approved 以便排查重试，避免卡死在 executing
        with _THREAD_LOCK:
            with tower_lock(cfg):
                rollback = _load_plan_unlocked(cfg, plan_id)
                rollback["status"] = "approved"
                _save_plan_unlocked(cfg, rollback)
        raise

    with _THREAD_LOCK:
        with tower_lock(cfg):
            final_record = _load_plan_unlocked(cfg, plan_id)
            final_record["steps"] = updated_steps
            final_record["execution"] = execution_info
            final_record["status"] = "executed"
            _save_plan_unlocked(cfg, final_record)

    _log_ledger(cfg, "plan_executed", plan_id=plan_id, via=mode)
    return {**final_record, "ok": True}


def show_plan(cfg: TowerConfig, plan_id: str) -> dict[str, Any]:
    """查看单个方案单详情。"""
    with _THREAD_LOCK:
        record = _load_plan_unlocked(cfg, plan_id)
    return {**record, "ok": True}


def list_plans(cfg: TowerConfig) -> dict[str, Any]:
    """按编号顺序列出全部方案单。"""
    with _THREAD_LOCK:
        root = _plans_dir(cfg)
        plans: list[dict[str, Any]] = []
        for p in sorted(root.glob("PL-*.json")):
            if not _PLAN_ID_RE.match(p.stem):
                continue
            try:
                plans.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    plans.sort(key=lambda item: str(item.get("id", "")))
    return {"ok": True, "count": len(plans), "plans": plans}
