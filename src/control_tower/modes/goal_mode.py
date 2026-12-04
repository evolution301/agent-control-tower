"""`/goal` 可验证长期目标死磕闭环模式（Goal Mode）。

核心约束：
1. 严禁设立“不可客观验证”的空头目标：`verify_commands` 为空时直接抛出 `ValueError`。
2. 每次校验在 `cfg.workspace` 下真实执行全部 `verify_commands`，完整记录输出与退出码。
3. 未达标时自动将失败命令及报错摘要派发给修复角色（`role`），循环复验直到 `achieved` 或耗尽预算（`exhausted`）。

持久化位置：`.tower/goals/GL-0001.json`
"""

from __future__ import annotations

import inspect
import json
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

from .. import dispatch as dispatch_mod
from ..board import Board, now_ts
from ..config import TowerConfig
from ..locks import tower_lock

_THREAD_LOCK = threading.RLock()
_GOAL_ID_RE = re.compile(r"^GL-(\d+)$")


def _goals_dir(cfg: TowerConfig) -> Path:
    path = cfg.state_dir / "goals"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _goal_path(cfg: TowerConfig, goal_id: str) -> Path:
    cleaned = (goal_id or "").strip()
    if not _GOAL_ID_RE.match(cleaned):
        raise KeyError(f"unknown goal id {goal_id!r}")
    return _goals_dir(cfg) / f"{cleaned}.json"


def _next_goal_id_unlocked(cfg: TowerConfig) -> str:
    highest = 0
    for p in _goals_dir(cfg).glob("GL-*.json"):
        m = _GOAL_ID_RE.match(p.stem)
        if m:
            highest = max(highest, int(m.group(1)))
    return f"GL-{highest + 1:04d}"


def _load_goal_unlocked(cfg: TowerConfig, goal_id: str) -> dict[str, Any]:
    path = _goal_path(cfg, goal_id)
    if not path.exists():
        raise KeyError(f"unknown goal {goal_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_goal_unlocked(cfg: TowerConfig, record: dict[str, Any]) -> dict[str, Any]:
    record["updated_at"] = now_ts()
    path = _goal_path(cfg, record["id"])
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


def _dispatch_repair(cfg: TowerConfig, role_name: str, brief_text: str, *, batch: str) -> str:
    """调用 `control_tower.dispatch.dispatch` 派发修复轮次，兼容三参 Task 与四参测试桩。"""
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


def set_goal(
    cfg: TowerConfig,
    objective: str,
    verify_commands: list[str] | None = None,
    role: str = "",
    max_iterations: int = 5,
) -> dict[str, Any]:
    """创建可客观验证的目标单 `GL-XXXX`；若 `verify_commands` 为空则抛 `ValueError`。"""
    cleaned_obj = (objective or "").strip()
    if not cleaned_obj:
        raise ValueError("goal objective cannot be empty")
    if int(max_iterations) < 1:
        raise ValueError("max_iterations must be >= 1")

    raw_cmds = verify_commands if verify_commands else (cfg.verify_commands or [])
    cleaned_cmds = [str(c).strip() for c in raw_cmds if str(c).strip()]
    if not cleaned_cmds:
        raise ValueError(
            "verify_commands cannot be empty: a /goal must have at least one objective verification command"
        )

    now = now_ts()
    with _THREAD_LOCK:
        with tower_lock(cfg):
            goal_id = _next_goal_id_unlocked(cfg)
            record: dict[str, Any] = {
                "id": goal_id,
                "objective": cleaned_obj,
                "verify_commands": cleaned_cmds,
                "role": (role or "").strip(),
                "max_iterations": int(max_iterations),
                "iterations": 0,
                "status": "active",
                "stop_reason": "",
                "achieved_at": "",
                "history": [],
                "created_at": now,
                "updated_at": now,
            }
            _save_goal_unlocked(cfg, record)

    _log_ledger(
        cfg,
        "goal_set",
        goal_id=record["id"],
        objective=cleaned_obj[:240],
        verify_count=len(cleaned_cmds),
        role=record["role"],
        max_iterations=record["max_iterations"],
    )
    return {**record, "ok": True}


def check_goal(cfg: TowerConfig, goal_id: str) -> dict[str, Any]:
    """在 `cfg.workspace` 中执行全部 `verify_commands`，全部退出码为 0 时置为 `achieved`。"""
    with _THREAD_LOCK:
        snapshot = _load_goal_unlocked(cfg, goal_id)

    commands = list(snapshot.get("verify_commands") or [])
    if not commands:
        raise ValueError(f"goal {goal_id} has no verify_commands")

    check_results: list[dict[str, Any]] = []
    all_passed = True

    for cmd in commands:
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cfg.workspace),
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
            )
            exit_code = int(proc.returncode)
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            exit_code = 124
            stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            stderr = f"command timed out after 300s: {cmd}"

        combined = (stdout + ("\n" + stderr if stderr else "")).strip()
        passed = exit_code == 0
        if not passed:
            all_passed = False
        check_results.append(
            {
                "cmd": cmd,
                "exit_code": exit_code,
                "ok": passed,
                "output": combined[-4000:],
            }
        )

    now = now_ts()
    check_entry = {
        "ts": now,
        "event": "check",
        "passed": all_passed,
        "checks": check_results,
    }

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_goal_unlocked(cfg, goal_id)
            record.setdefault("history", []).append(check_entry)
            if all_passed:
                record["status"] = "achieved"
                record["achieved_at"] = now
            elif record.get("status") not in ("stopped", "blocked"):
                record["status"] = "active"
            _save_goal_unlocked(cfg, record)

    _log_ledger(cfg, "goal_checked", goal_id=goal_id, passed=all_passed, status=record["status"])
    if all_passed:
        _log_ledger(cfg, "goal_achieved", goal_id=goal_id)
    return {**record, "ok": True, "passed": all_passed, "last_check": check_entry}


def _format_failures(check_entry: dict[str, Any]) -> str:
    lines: list[str] = []
    for item in check_entry.get("checks") or []:
        if not item.get("ok"):
            snippet = (item.get("output") or "(no output)")[:1000]
            lines.append(f"- `{item.get('cmd')}` (exit {item.get('exit_code')}):\n{snippet}")
    return "\n".join(lines) or "- verification failed"


def run_goal(cfg: TowerConfig, goal_id: str) -> dict[str, Any]:
    """自动循环执行「校验 → 派单修复 → 复验」，直到 `achieved`、被中止（`blocked`）或耗尽迭代预算（`exhausted`）。"""
    with _THREAD_LOCK:
        initial = _load_goal_unlocked(cfg, goal_id)

    if initial.get("status") in ("stopped", "blocked"):
        with _THREAD_LOCK:
            with tower_lock(cfg):
                record = _load_goal_unlocked(cfg, goal_id)
                record["status"] = "blocked"
                _save_goal_unlocked(cfg, record)
        return {**record, "ok": False}

    max_iter = max(1, int(initial.get("max_iterations") or 1))
    checked = check_goal(cfg, goal_id)
    if checked.get("status") == "achieved":
        return checked

    role_name = str(checked.get("role") or "").strip()
    objective = str(checked.get("objective") or "")

    # 没有可用修复角色时，无法自动改码推进，直接标记 exhausted
    if not role_name or role_name not in cfg.roles:
        with _THREAD_LOCK:
            with tower_lock(cfg):
                record = _load_goal_unlocked(cfg, goal_id)
                if record.get("status") in ("stopped", "blocked"):
                    record["status"] = "blocked"
                else:
                    record["status"] = "exhausted"
                _save_goal_unlocked(cfg, record)
        _log_ledger(cfg, "goal_exhausted", goal_id=goal_id, reason="no_configured_role")
        return {**record, "ok": False}

    for attempt in range(1, max_iter + 1):
        with _THREAD_LOCK:
            current = _load_goal_unlocked(cfg, goal_id)
        if current.get("status") in ("stopped", "blocked"):
            with _THREAD_LOCK:
                with tower_lock(cfg):
                    record = _load_goal_unlocked(cfg, goal_id)
                    record["status"] = "blocked"
                    _save_goal_unlocked(cfg, record)
            return {**record, "ok": False}

        failures = _format_failures(checked.get("last_check") or {})
        repair_brief = f"Goal {goal_id}: {objective}\nFix failing checks:\n{failures}"
        task_id = _dispatch_repair(cfg, role_name, repair_brief, batch=goal_id)

        with _THREAD_LOCK:
            with tower_lock(cfg):
                record = _load_goal_unlocked(cfg, goal_id)
                record["iterations"] = int(record.get("iterations") or 0) + 1
                record.setdefault("history", []).append(
                    {
                        "ts": now_ts(),
                        "event": "dispatch",
                        "attempt": attempt,
                        "role": role_name,
                        "task_id": task_id,
                    }
                )
                _save_goal_unlocked(cfg, record)

        checked = check_goal(cfg, goal_id)
        if checked.get("status") == "achieved":
            return checked

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_goal_unlocked(cfg, goal_id)
            if record.get("status") in ("stopped", "blocked"):
                record["status"] = "blocked"
            else:
                record["status"] = "exhausted"
            _save_goal_unlocked(cfg, record)

    _log_ledger(cfg, "goal_exhausted", goal_id=goal_id, iterations=record.get("iterations", 0))
    return {**record, "ok": False}


def stop_goal(cfg: TowerConfig, goal_id: str, reason: str = "") -> dict[str, Any]:
    """人工停止目标循环。"""
    cleaned_reason = (reason or "").strip()
    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_goal_unlocked(cfg, goal_id)
            record["status"] = "stopped"
            record["stop_reason"] = cleaned_reason
            record.setdefault("history", []).append(
                {"ts": now_ts(), "event": "stopped", "reason": cleaned_reason}
            )
            _save_goal_unlocked(cfg, record)

    _log_ledger(cfg, "goal_stopped", goal_id=goal_id, reason=cleaned_reason)
    return {**record, "ok": True}


def show_goal(cfg: TowerConfig, goal_id: str) -> dict[str, Any]:
    """查看单个目标单详情。"""
    with _THREAD_LOCK:
        record = _load_goal_unlocked(cfg, goal_id)
    return {**record, "ok": True}


def list_goals(cfg: TowerConfig) -> dict[str, Any]:
    """按编号顺序列出全部目标单。"""
    with _THREAD_LOCK:
        root = _goals_dir(cfg)
        goals: list[dict[str, Any]] = []
        for p in sorted(root.glob("GL-*.json")):
            if not _GOAL_ID_RE.match(p.stem):
                continue
            try:
                goals.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    goals.sort(key=lambda item: str(item.get("id", "")))
    return {"ok": True, "count": len(goals), "goals": goals}
