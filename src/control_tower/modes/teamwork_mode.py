"""`/teamwork` 跨阶段里程碑推进与签字放行门禁模式（Teamwork Mode）。

核心门禁：
1. 创建项目时仅第 1 阶段（`index=1`）为 `active`，后续阶段 `2..N` 全部锁定为 `locked`。
2. `submit_phase` 严禁提交 `locked` 或已 `approved` 的阶段，并逐一核对声明的 `files` 在 `cfg.workspace` 磁盘上真实存在。
3. `signoff_phase` 仅允许对 `awaiting_signoff` 阶段签字：
   - `approve`：标记当前阶段 `approved` 并解锁下一阶段为 `active`（若为最后阶段则标记整个项目 `status='completed'`）；
   - `rework` ：打回当前阶段为 `rework`，后续阶段继续保持 `locked`。

持久化位置：`.tower/teamwork/TW-0001.json`
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from ..board import Board, now_ts
from ..config import TowerConfig
from ..locks import tower_lock

_THREAD_LOCK = threading.RLock()
_TW_ID_RE = re.compile(r"^TW-(\d+)$")


def _teamwork_dir(cfg: TowerConfig) -> Path:
    path = cfg.state_dir / "teamwork"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _teamwork_path(cfg: TowerConfig, tw_id: str) -> Path:
    cleaned = (tw_id or "").strip()
    if not _TW_ID_RE.match(cleaned):
        raise KeyError(f"unknown teamwork id {tw_id!r}")
    return _teamwork_dir(cfg) / f"{cleaned}.json"


def _next_tw_id_unlocked(cfg: TowerConfig) -> str:
    highest = 0
    for p in _teamwork_dir(cfg).glob("TW-*.json"):
        m = _TW_ID_RE.match(p.stem)
        if m:
            highest = max(highest, int(m.group(1)))
    return f"TW-{highest + 1:04d}"


def _load_tw_unlocked(cfg: TowerConfig, tw_id: str) -> dict[str, Any]:
    path = _teamwork_path(cfg, tw_id)
    if not path.exists():
        raise KeyError(f"unknown teamwork {tw_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_tw_unlocked(cfg: TowerConfig, record: dict[str, Any]) -> dict[str, Any]:
    record["updated_at"] = now_ts()
    path = _teamwork_path(cfg, record["id"])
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


def _normalize_phases(phases: list[str | dict[str, Any]]) -> list[dict[str, Any]]:
    if not phases:
        raise ValueError("teamwork phases cannot be empty")
    parsed: list[dict[str, Any]] = []
    for idx, raw in enumerate(phases, start=1):
        if isinstance(raw, str):
            p_title = raw.strip()
            p_desc = ""
        elif isinstance(raw, dict):
            p_title = str(raw.get("title") or raw.get("name") or "").strip()
            p_desc = str(raw.get("description") or raw.get("brief") or "").strip()
        else:
            raise ValueError(f"invalid phase entry at index {idx}: {raw!r}")

        if not p_title:
            raise ValueError(f"phase {idx} title cannot be empty")

        parsed.append(
            {
                "index": idx,
                "title": p_title,
                "description": p_desc,
                "status": "active" if idx == 1 else "locked",
                "summary": "",
                "files": [],
                "submitted_at": "",
                "signed_off_by": "",
                "signed_off_at": "",
                "note": "",
            }
        )
    return parsed


def _verify_claimed_files(cfg: TowerConfig, files: list[str]) -> list[str]:
    ws_root = Path(cfg.workspace).resolve()
    verified: list[str] = []
    for item in files:
        raw_str = str(item or "").strip()
        if not raw_str:
            raise ValueError("claimed file path cannot be empty")
        p = Path(raw_str)
        resolved = (p if p.is_absolute() else (ws_root / p)).resolve()
        try:
            resolved.relative_to(ws_root)
        except ValueError as exc:
            raise ValueError(
                f"claimed file {raw_str!r} escapes workspace {ws_root}"
            ) from exc
        if not resolved.exists():
            raise ValueError(
                f"claimed file {raw_str!r} does not exist on disk under {ws_root}"
            )
        verified.append(raw_str)
    return verified


def _get_phase(record: dict[str, Any], phase_index: int) -> dict[str, Any]:
    for ph in record.get("phases") or []:
        if int(ph.get("index", -1)) == int(phase_index):
            return ph
    raise ValueError(f"unknown phase_index {phase_index} in {record.get('id')}")


def create_teamwork(
    cfg: TowerConfig,
    title: str,
    phases: list[str | dict[str, Any]],
) -> dict[str, Any]:
    """创建多阶段里程碑研发单 `TW-XXXX`（阶段 1 激活，阶段 2..N 锁定）。"""
    cleaned_title = (title or "").strip()
    if not cleaned_title:
        raise ValueError("teamwork title cannot be empty")
    normalized_phases = _normalize_phases(phases)

    now = now_ts()
    with _THREAD_LOCK:
        with tower_lock(cfg):
            tw_id = _next_tw_id_unlocked(cfg)
            record: dict[str, Any] = {
                "id": tw_id,
                "title": cleaned_title,
                "status": "active",
                "current_phase": 1,
                "phases": normalized_phases,
                "completed_at": "",
                "created_at": now,
                "updated_at": now,
            }
            _save_tw_unlocked(cfg, record)

    _log_ledger(cfg, "teamwork_created", tw_id=record["id"], title=cleaned_title, phase_count=len(normalized_phases))
    return {**record, "ok": True}


def submit_phase(
    cfg: TowerConfig,
    tw_id: str,
    phase_index: int,
    summary: str,
    files: list[str] | None = None,
) -> dict[str, Any]:
    """提交当前阶段交付物：校验非锁定/非已批状态及落盘文件真实存在，置为 `awaiting_signoff`。"""
    cleaned_summary = (summary or "").strip()
    if not cleaned_summary:
        raise ValueError("phase summary cannot be empty")

    verified_files = _verify_claimed_files(cfg, list(files or []))

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_tw_unlocked(cfg, tw_id)
            phase = _get_phase(record, phase_index)
            p_status = phase.get("status")
            if p_status == "locked":
                raise ValueError(
                    f"phase {phase_index} is locked; sign off earlier phases before submitting"
                )
            if p_status == "approved":
                raise ValueError(f"phase {phase_index} is already approved")

            phase["summary"] = cleaned_summary
            phase["files"] = verified_files
            phase["submitted_at"] = now_ts()
            phase["status"] = "awaiting_signoff"
            _save_tw_unlocked(cfg, record)

    _log_ledger(
        cfg,
        "teamwork_phase_submitted",
        tw_id=tw_id,
        phase_index=int(phase_index),
        files=verified_files,
    )
    return {**record, "ok": True}


def signoff_phase(
    cfg: TowerConfig,
    tw_id: str,
    phase_index: int,
    verdict: str,
    by: str = "operator",
    note: str = "",
) -> dict[str, Any]:
    """对处于 `awaiting_signoff` 的阶段进行人工签字放行（`approve`）或打回返工（`rework`）。"""
    cleaned_verdict = (verdict or "").strip().lower()
    if cleaned_verdict not in ("approve", "rework"):
        raise ValueError(f"invalid teamwork verdict {verdict!r}; expected 'approve' or 'rework'")

    signer = (by or "").strip() or "operator"
    cleaned_note = (note or "").strip()
    now = now_ts()

    with _THREAD_LOCK:
        with tower_lock(cfg):
            record = _load_tw_unlocked(cfg, tw_id)
            phase = _get_phase(record, phase_index)
            if phase.get("status") != "awaiting_signoff":
                raise ValueError(
                    f"phase {phase_index} is in status {phase.get('status')!r}; "
                    "must be 'awaiting_signoff' before sign-off"
                )

            phase["signed_off_by"] = signer
            phase["signed_off_at"] = now
            phase["note"] = cleaned_note

            all_phases = record.get("phases") or []
            if cleaned_verdict == "approve":
                phase["status"] = "approved"
                next_idx = int(phase_index) + 1
                if next_idx <= len(all_phases):
                    next_phase = _get_phase(record, next_idx)
                    if next_phase.get("status") == "locked":
                        next_phase["status"] = "active"
                    record["current_phase"] = next_idx
                else:
                    record["status"] = "completed"
                    record["completed_at"] = now
            else:
                phase["status"] = "rework"
                for later in all_phases:
                    if int(later.get("index", 0)) > int(phase_index) and later.get("status") != "approved":
                        later["status"] = "locked"

            _save_tw_unlocked(cfg, record)

    _log_ledger(
        cfg,
        "teamwork_phase_signed_off",
        tw_id=tw_id,
        phase_index=int(phase_index),
        verdict=cleaned_verdict,
        by=signer,
        project_status=record["status"],
    )
    return {**record, "ok": True}


def show_teamwork(cfg: TowerConfig, tw_id: str) -> dict[str, Any]:
    """查看单个多阶段项目详情。"""
    with _THREAD_LOCK:
        record = _load_tw_unlocked(cfg, tw_id)
    return {**record, "ok": True}


def list_teamwork(cfg: TowerConfig) -> dict[str, Any]:
    """按编号顺序列出全部多阶段研发项目。"""
    with _THREAD_LOCK:
        root = _teamwork_dir(cfg)
        items: list[dict[str, Any]] = []
        for p in sorted(root.glob("TW-*.json")):
            if not _TW_ID_RE.match(p.stem):
                continue
            try:
                items.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    items.sort(key=lambda item: str(item.get("id", "")))
    return {"ok": True, "count": len(items), "teamwork": items, "items": items}
