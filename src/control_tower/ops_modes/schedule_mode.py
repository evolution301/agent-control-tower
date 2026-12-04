"""Non-blocking scheduler mode (`/schedule` & `/automation`, stored in `.tower/schedules.json`).

Implements a zero-dependency 5-field Cron parser & next-run calculator, relative
countdown duration parser, and non-blocking `tick_schedules` loop safe for polling
from `worker.py` or `tower schedule tick`. Never blocks or pauses the process.
"""

from __future__ import annotations

import calendar
import contextlib
import json
import os
import re
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from .. import dispatch as dispatch_mod
from .. import swarm
from ..board import Board
from ..config import TowerConfig, unknown_role_message
from ..locks import tower_lock

_LOCK = threading.RLock()
_WORKER_TICK_STATE = threading.local()
_DURATION_TOKEN_RE = re.compile(r"(\d+)\s*([smhdSMHD])")
_SCHED_ID_RE = re.compile(r"^SC-(\d{4,})$")


@contextlib.contextmanager
def worker_tick_scope() -> Iterator[None]:
    """Mark the current thread as ticking inside `tower worker` so `dispatch:` enqueues non-blockingly."""
    prev = bool(getattr(_WORKER_TICK_STATE, "active", False))
    _WORKER_TICK_STATE.active = True
    try:
        yield
    finally:
        _WORKER_TICK_STATE.active = prev


def _is_worker_tick() -> bool:
    return bool(getattr(_WORKER_TICK_STATE, "active", False))

_FIELD_BOUNDS: tuple[tuple[str, int, int], ...] = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("dom", 1, 31),
    ("month", 1, 12),
    ("dow", 0, 6),
)


def _schedules_path(cfg: TowerConfig) -> Path:
    return cfg.state_dir / "schedules.json"


def _local_now() -> datetime:
    return datetime.now().astimezone().replace(microsecond=0)


def _fmt_dt(dt: datetime) -> str:
    if dt.tzinfo is None:
        return dt.replace(microsecond=0).isoformat()
    return dt.replace(microsecond=0).isoformat()


def _parse_iso_dt(value: str) -> datetime:
    raw = (value or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%S%z")


def _align_dt(dt: datetime, reference: datetime) -> datetime:
    """Ensure two datetimes share offset awareness so comparisons never raise TypeError."""
    if reference.tzinfo is None and dt.tzinfo is not None:
        return dt.astimezone().replace(tzinfo=None)
    if reference.tzinfo is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=reference.tzinfo)
    return dt


def _atomic_write_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(store, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_suffix(f".json.tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)


def _load_store_unlocked(cfg: TowerConfig) -> dict[str, Any]:
    path = _schedules_path(cfg)
    if not path.exists():
        return {"seq": 0, "schedules": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            highest = 0
            for item in raw:
                m = _SCHED_ID_RE.match(str(item.get("id") or ""))
                if m:
                    highest = max(highest, int(m.group(1)))
            return {"seq": highest, "schedules": raw}
        if isinstance(raw, dict):
            items = list(raw.get("schedules") or [])
            seq = int(raw.get("seq") or 0)
            for item in items:
                m = _SCHED_ID_RE.match(str(item.get("id") or ""))
                if m:
                    seq = max(seq, int(m.group(1)))
            return {"seq": seq, "schedules": items}
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError(f"failed to read schedules file {path}: {exc}") from exc
    return {"seq": 0, "schedules": []}


# ---------------------------------------------------------------------------
# Zero-Dependency 5-Field Cron & Relative Duration Parser
# ---------------------------------------------------------------------------


def _parse_cron_field(token_str: str, name: str, min_v: int, max_v: int) -> tuple[set[int], bool]:
    cleaned = token_str.strip()
    if not cleaned:
        raise ValueError(f"empty cron field {name!r}")
    is_star = cleaned == "*"
    allow_seven = name == "dow"
    upper_bound = 7 if allow_seven else max_v

    values: set[int] = set()
    for part in cleaned.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"invalid empty list element in cron field {name}={token_str!r}")

        step_val = 1
        if "/" in part:
            base, step_raw = part.split("/", 1)
            if not step_raw.isdigit() or int(step_raw) <= 0:
                raise ValueError(f"invalid cron step {part!r} in field {name}")
            step_val = int(step_raw)
        else:
            base = part

        if base == "*":
            start, end = min_v, max_v
        elif "-" in base:
            lo_raw, hi_raw = base.split("-", 1)
            if not (lo_raw.isdigit() and hi_raw.isdigit()):
                raise ValueError(f"invalid cron range {part!r} in field {name}")
            start, end = int(lo_raw), int(hi_raw)
            if start < min_v or end > upper_bound or start > end:
                raise ValueError(
                    f"cron range {part!r} out of bounds ({min_v}..{max_v}) in field {name}"
                )
        else:
            if not base.isdigit():
                raise ValueError(f"invalid cron value {part!r} in field {name}")
            val = int(base)
            if val < min_v or val > upper_bound:
                raise ValueError(
                    f"cron value {val} out of bounds ({min_v}..{max_v}) in field {name}"
                )
            start = val
            end = upper_bound if "/" in part else val

        for v in range(start, end + 1, step_val):
            values.add(0 if (allow_seven and v == 7) else v)

    if not values:
        raise ValueError(f"cron field {name}={token_str!r} matched no values")
    return values, is_star


def parse_cron(expr: str) -> dict[str, Any]:
    """Parse a standard 5-field Cron expression (`minute hour dom month dow`)."""
    fields = (expr or "").strip().split()
    if len(fields) != 5:
        raise ValueError(
            f"cron expression must have exactly 5 fields (minute hour dom month dow), got {expr!r}"
        )
    parsed: dict[str, Any] = {"expr": " ".join(fields)}
    for raw_field, (name, min_v, max_v) in zip(fields, _FIELD_BOUNDS):
        vals, is_star = _parse_cron_field(raw_field, name, min_v, max_v)
        parsed[name] = vals
        parsed[f"{name}_star"] = is_star
    return parsed


def _cron_day_matches(spec: dict[str, Any], dt: datetime) -> bool:
    dom_match = dt.day in spec["dom"]
    cron_dow = (dt.weekday() + 1) % 7  # Sunday=0, Monday=1, ..., Saturday=6
    dow_match = cron_dow in spec["dow"]
    if spec["dom_star"] and spec["dow_star"]:
        return True
    if spec["dom_star"]:
        return dow_match
    if spec["dow_star"]:
        return dom_match
    return dom_match or dow_match


def cron_matches(expr: str | dict[str, Any], dt: datetime) -> bool:
    """Return True if `dt` (at minute precision) satisfies the 5-field Cron spec."""
    spec = parse_cron(expr) if isinstance(expr, str) else expr
    return (
        dt.month in spec["month"]
        and _cron_day_matches(spec, dt)
        and dt.hour in spec["hour"]
        and dt.minute in spec["minute"]
    )


def next_cron_time(expr: str, after: datetime | None = None) -> datetime:
    """Compute the strictly next matching timestamp (`> after`) for a 5-field Cron expression."""
    spec = parse_cron(expr)
    base = after if after is not None else _local_now()
    cand = base.replace(second=0, microsecond=0) + timedelta(minutes=1)
    max_year = cand.year + 8

    while cand.year <= max_year:
        if cand.month not in spec["month"]:
            if cand.month == 12:
                cand = cand.replace(year=cand.year + 1, month=1, day=1, hour=0, minute=0)
            else:
                cand = cand.replace(month=cand.month + 1, day=1, hour=0, minute=0)
            continue

        if not _cron_day_matches(spec, cand):
            days_in_month = calendar.monthrange(cand.year, cand.month)[1]
            if cand.day >= days_in_month:
                if cand.month == 12:
                    cand = cand.replace(year=cand.year + 1, month=1, day=1, hour=0, minute=0)
                else:
                    cand = cand.replace(month=cand.month + 1, day=1, hour=0, minute=0)
            else:
                cand = cand.replace(day=cand.day + 1, hour=0, minute=0)
            continue

        if cand.hour not in spec["hour"]:
            higher_hours = [h for h in sorted(spec["hour"]) if h > cand.hour]
            if higher_hours:
                cand = cand.replace(hour=higher_hours[0], minute=0)
            else:
                cand = (cand.replace(hour=0, minute=0) + timedelta(days=1))
            continue

        if cand.minute not in spec["minute"]:
            higher_mins = [m for m in sorted(spec["minute"]) if m > cand.minute]
            if higher_mins:
                cand = cand.replace(minute=higher_mins[0])
            else:
                cand = (cand.replace(minute=0) + timedelta(hours=1))
            continue

        return cand

    raise ValueError(f"cron expression {expr!r} has no matching run within 8 years after {base.isoformat()}")


def parse_duration(delay: str) -> timedelta:
    """Parse relative countdown strings like `'30s'`, `'15m'`, `'2h'`, `'1d'`, or `'1h30m'`."""
    raw = (delay or "").strip()
    if not raw:
        raise ValueError("delay duration cannot be empty")
    pos = 0
    total_seconds = 0
    unit_map = {"s": 1, "m": 60, "h": 3600, "d": 86400}

    for match in _DURATION_TOKEN_RE.finditer(raw):
        if raw[pos:match.start()].strip():
            raise ValueError(f"invalid relative duration {delay!r}; expected forms like '30s', '15m', '2h', '1d'")
        amount = int(match.group(1))
        unit = match.group(2).lower()
        total_seconds += amount * unit_map[unit]
        pos = match.end()

    if pos == 0 or raw[pos:].strip():
        raise ValueError(f"invalid relative duration {delay!r}; expected forms like '30s', '15m', '2h', '1d'")
    if total_seconds <= 0:
        raise ValueError(f"relative duration must be > 0, got {delay!r}")
    return timedelta(seconds=total_seconds)


# ---------------------------------------------------------------------------
# Action Validation & Non-Blocking Execution
# ---------------------------------------------------------------------------


def _validate_action(cfg: TowerConfig, action: str) -> str:
    cleaned = (action or "").strip()
    if cleaned == "inbox":
        return cleaned
    if cleaned.startswith("swarm:"):
        target = cleaned[len("swarm:"):].strip()
        if not target:
            raise ValueError("swarm schedule action must specify a target, e.g. 'swarm:@worker' or 'swarm:@all'")
        if not target.startswith("@"):
            target = f"@{target}"
        return f"swarm:{target}"
    if cleaned.startswith("dispatch:"):
        role = cleaned[len("dispatch:"):].strip()
        if not role:
            raise ValueError("dispatch schedule action must specify a role, e.g. 'dispatch:coder'")
        if cfg.roles and role not in cfg.roles:
            raise ValueError(unknown_role_message(cfg, role))
        return f"dispatch:{role}"
    if cleaned.startswith("cmd:"):
        cmd = cleaned[len("cmd:"):].strip()
        if not cmd:
            raise ValueError("cmd schedule action must specify a command, e.g. 'cmd:pytest -q'")
        return f"cmd:{cmd}"
    raise ValueError(
        f"unsupported schedule action {action!r}; expected 'inbox', 'swarm:<@worker|@all>', "
        "'dispatch:<role>', or 'cmd:<shell_cmd>'"
    )


def _execute_action(
    cfg: TowerConfig,
    sched: dict[str, Any],
    *,
    async_dispatch: bool | None = None,
) -> dict[str, Any]:
    action = str(sched["action"])
    sched_id = str(sched["id"])
    name = str(sched["name"])
    prompt = str(sched.get("prompt") or "").strip()
    board = Board(cfg)

    if action == "inbox":
        summary = prompt or f"[schedule:{sched_id}] {name}"
        board.notify(
            {
                "event": "schedule_notice",
                "schedule": sched_id,
                "name": name,
                "summary": summary,
            }
        )
        board.log("schedule_inbox", schedule=sched_id, name=name, summary=summary[:300])
        return {"kind": "inbox", "ok": True, "summary": summary}

    if action.startswith("swarm:"):
        target = action[len("swarm:"):].strip()
        if not target.startswith("@"):
            target = f"@{target}"
        base_text = prompt or f"[schedule:{sched_id}] {name}"
        body = base_text if target in base_text.split() else f"{target} {base_text}"
        res = swarm.post_message(cfg, body)
        board.log("schedule_swarm", schedule=sched_id, target=target, woken=res.get("woken", []))
        return {
            "kind": "swarm",
            "ok": True,
            "target": target,
            "message_id": (res.get("message") or {}).get("id", ""),
            "woken": res.get("woken", []),
        }

    if action.startswith("dispatch:"):
        role = action[len("dispatch:"):].strip()
        if role not in cfg.roles:
            board.log("schedule_dispatch_error", schedule=sched_id, role=role, error="unknown role")
            return {"kind": "dispatch", "ok": False, "role": role, "error": f"unknown role {role!r}"}
        brief = prompt or f"Scheduled task ({sched_id}): {name}"
        use_async = (
            bool(async_dispatch)
            if async_dispatch is not None
            else (_is_worker_tick() or cfg.effective_dispatch_mode(role) == "async")
        )
        with _LOCK:
            with tower_lock(cfg):
                task = board.create(role, brief, batch=sched_id)
                if use_async:
                    task.mode = "async"
                    board.save(task)
        if use_async:
            from ..worker import enqueue

            job = enqueue(cfg, "dispatch", task.id)
            board.log(
                "schedule_dispatch",
                schedule=sched_id,
                role=role,
                task=task.id,
                job=job["id"],
                status="queued",
            )
            return {
                "kind": "dispatch",
                "ok": True,
                "role": role,
                "task_id": task.id,
                "job_id": job["id"],
                "status": "queued",
            }
        dispatched = dispatch_mod.dispatch(cfg, board, task)
        task_id = dispatched["id"] if isinstance(dispatched, dict) else dispatched.id
        status = dispatched.get("status", "reported") if isinstance(dispatched, dict) else dispatched.status
        board.log("schedule_dispatch", schedule=sched_id, role=role, task=task_id, status=status)
        return {"kind": "dispatch", "ok": status != "failed", "role": role, "task_id": task_id, "status": status}

    if action.startswith("cmd:"):
        shell_cmd = action[len("cmd:"):].strip()
        timed_out = False
        try:
            proc = subprocess.run(
                shell_cmd,
                cwd=str(cfg.workspace),
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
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
            timeout_note = f"command timed out after 60s: {shell_cmd}"
            raw_stderr = f"{raw_stderr}\n{timeout_note}".strip() if raw_stderr else timeout_note

        out = (raw_stdout + ("\n" + raw_stderr if raw_stderr else "")).strip()[:2000]
        summary = f"[schedule:{sched_id}] {name} (`{shell_cmd}`) -> exit {returncode}"
        if out:
            summary += f": {out.splitlines()[0][:200]}"
        board.notify(
            {
                "event": "schedule_cmd",
                "schedule": sched_id,
                "name": name,
                "cmd": shell_cmd,
                "returncode": returncode,
                "timed_out": timed_out,
                "output": out,
                "summary": summary,
            }
        )
        board.log("schedule_cmd", schedule=sched_id, cmd=shell_cmd, returncode=returncode)
        return {
            "kind": "cmd",
            "ok": returncode == 0,
            "cmd": shell_cmd,
            "returncode": returncode,
            "timed_out": timed_out,
            "output": out,
        }

    return {"kind": "unknown", "ok": False, "error": f"unsupported action {action!r}"}


# ---------------------------------------------------------------------------
# Public CRUD & Tick API
# ---------------------------------------------------------------------------


def add_schedule(
    cfg: TowerConfig,
    name: str,
    action: str,
    *,
    cron: str = "",
    delay: str = "",
    prompt: str = "",
    repeat: bool | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Register a recurring Cron schedule or one-shot countdown timer (`SC-XXXX`)."""
    cleaned_name = (name or "").strip()
    if not cleaned_name:
        raise ValueError("schedule name cannot be empty")

    cleaned_cron = " ".join((cron or "").strip().split())
    cleaned_delay = (delay or "").strip()
    if bool(cleaned_cron) == bool(cleaned_delay):
        raise ValueError("specify exactly one of `cron` (recurring) or `delay` (countdown timer)")

    norm_action = _validate_action(cfg, action)
    ref_now = now if now is not None else _local_now()

    if cleaned_cron:
        next_dt = next_cron_time(cleaned_cron, after=ref_now)
        is_repeat = True if repeat is None else bool(repeat)
    else:
        delta = parse_duration(cleaned_delay)
        next_dt = ref_now.replace(microsecond=0) + delta
        is_repeat = False if repeat is None else bool(repeat)

    with _LOCK:
        with tower_lock(cfg):
            store = _load_store_unlocked(cfg)
            seq = int(store["seq"]) + 1
            sched_id = f"SC-{seq:04d}"
            entry: dict[str, Any] = {
                "id": sched_id,
                "name": cleaned_name,
                "action": norm_action,
                "cron": cleaned_cron,
                "delay": cleaned_delay,
                "prompt": (prompt or "").strip(),
                "repeat": is_repeat,
                "status": "active",
                "runs": 0,
                "created_at": _fmt_dt(ref_now),
                "next_run_at": _fmt_dt(next_dt),
                "last_run_at": "",
                "last_result": None,
            }
            store["seq"] = seq
            store["schedules"].append(entry)
            _atomic_write_store(_schedules_path(cfg), store)

    Board(cfg).log(
        "schedule_added",
        id=sched_id,
        name=cleaned_name,
        action=norm_action,
        cron=cleaned_cron,
        delay=cleaned_delay,
        next_run_at=entry["next_run_at"],
    )
    return {"ok": True, **entry, "schedule": dict(entry)}


def tick_schedules(
    cfg: TowerConfig,
    now: datetime | None = None,
    *,
    async_dispatch: bool | None = None,
) -> dict[str, Any]:
    """Evaluate all active schedules at `now`, claiming atomically under `tower_lock` before executing."""
    ref_now = (now if now is not None else _local_now()).replace(microsecond=0)

    with _LOCK:
        with tower_lock(cfg):
            store = _load_store_unlocked(cfg)
            due_entries: list[dict[str, Any]] = []
            store_dirty = False
            for item in store["schedules"]:
                if item.get("status") != "active":
                    continue
                next_raw = str(item.get("next_run_at") or "").strip()
                if not next_raw:
                    continue
                try:
                    due_dt = _align_dt(_parse_iso_dt(next_raw), ref_now)
                except (ValueError, TypeError) as exc:
                    item["status"] = "failed"
                    item["last_result"] = {"kind": "error", "ok": False, "error": f"invalid next_run_at: {exc}"}
                    store_dirty = True
                    continue
                if ref_now >= due_dt:
                    # Atomically claim & advance before releasing tower_lock so concurrent
                    # ticks never double-fire a one-shot or same-minute Cron schedule.
                    try:
                        if item.get("cron") and item.get("repeat", True):
                            next_val = _fmt_dt(next_cron_time(str(item["cron"]), after=ref_now))
                            next_status = "active"
                        elif item.get("delay") and item.get("repeat"):
                            next_val = _fmt_dt(ref_now + parse_duration(str(item["delay"])))
                            next_status = "active"
                        else:
                            next_val = ""
                            next_status = "running"
                    except (ValueError, TypeError) as exc:
                        item["status"] = "failed"
                        item["next_run_at"] = ""
                        item["last_result"] = {"kind": "error", "ok": False, "error": f"invalid schedule spec: {exc}"}
                        store_dirty = True
                        continue
                    item["runs"] = int(item.get("runs") or 0) + 1
                    item["last_run_at"] = _fmt_dt(ref_now)
                    item["next_run_at"] = next_val
                    item["status"] = next_status
                    due_entries.append(dict(item))
                    store_dirty = True
            if store_dirty:
                _atomic_write_store(_schedules_path(cfg), store)

    executed: list[tuple[str, dict[str, Any]]] = []
    for sched_copy in due_entries:
        try:
            result = _execute_action(cfg, sched_copy, async_dispatch=async_dispatch)
        except Exception as exc:  # noqa: BLE001
            result = {"kind": "error", "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        executed.append((str(sched_copy["id"]), result))

    triggered_views: list[dict[str, Any]] = []
    if executed:
        result_by_id = dict(executed)
        with _LOCK:
            with tower_lock(cfg):
                store = _load_store_unlocked(cfg)
                for item in store["schedules"]:
                    sid = str(item.get("id") or "")
                    if sid not in result_by_id:
                        continue
                    res = result_by_id[sid]
                    item["last_result"] = res
                    if item.get("status") == "running":
                        item["status"] = "completed"
                        item["next_run_at"] = ""
                    triggered_views.append(dict(item))
                _atomic_write_store(_schedules_path(cfg), store)

        board = Board(cfg)
        for view in triggered_views:
            board.log(
                "schedule_triggered",
                id=view["id"],
                name=view["name"],
                action=view["action"],
                runs=view["runs"],
                status=view["status"],
                next_run_at=view["next_run_at"],
            )
    else:
        with _LOCK:
            store = _load_store_unlocked(cfg)

    return {
        "ok": True,
        "now": _fmt_dt(ref_now),
        "triggered_count": len(triggered_views),
        "triggered": triggered_views,
        "schedules": list(store["schedules"]),
    }


def remove_schedule(cfg: TowerConfig, sched_id: str) -> dict[str, Any]:
    """Remove a schedule entry `SC-XXXX` from `.tower/schedules.json`."""
    raw_id = (sched_id or "").strip().upper()
    if raw_id.isdigit():
        raw_id = f"SC-{int(raw_id):04d}"

    with _LOCK:
        with tower_lock(cfg):
            store = _load_store_unlocked(cfg)
            kept: list[dict[str, Any]] = []
            removed: dict[str, Any] | None = None
            for item in store["schedules"]:
                if str(item.get("id") or "").upper() == raw_id:
                    removed = item
                else:
                    kept.append(item)
            if removed is None:
                raise KeyError(f"unknown schedule {sched_id!r}")
            store["schedules"] = kept
            _atomic_write_store(_schedules_path(cfg), store)

    Board(cfg).log("schedule_removed", id=raw_id, name=removed.get("name", ""))
    return {"ok": True, "id": raw_id, "removed": removed}


def list_schedules(cfg: TowerConfig) -> dict[str, Any]:
    """List all schedules stored in `.tower/schedules.json`."""
    with _LOCK:
        store = _load_store_unlocked(cfg)
    items = list(store["schedules"])
    return {
        "ok": True,
        "count": len(items),
        "schedules": items,
    }
