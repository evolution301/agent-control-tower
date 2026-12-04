"""`tower` command line interface.

Design goals: every command is one verb, reads/writes only the workspace, and
prints something a human can paste into a chat.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from . import __version__
from .analytics import build_report as build_bi_report, render_text as render_bi_text
from .roles import add_role, config_file, list_roles, remove_role
from .board import (
    Board,
    PERSON_STATES,
    STATUS_ACCEPTED,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_REPORTED,
    STATUS_RESTATING,
    STATUS_REWORK,
    attention_status,
)
from .config import ensure_layout, load_config, unknown_role_message
from .board_view import render as render_board, watch as watch_board
from .dispatch import dispatch, dispatch_restate
from .converse import load_conversation, parse_messages, relay_report_messages, say
from .huddle import huddle as run_huddle
from .onboard import onboard as run_onboard
from .skills import rebuild_index, save_skill, skill_index_lines
from .supervise import due_human, overdue_tasks, parse_due, supervise
from .triage import redispatch_with_reasons, triage as run_triage, triage_task
from .snapshot import build_snapshot
from .verify import review_gate, verify_report

ROLE_SCAFFOLD = """# {role}

You are the **{role}** role.

## Mission
{description}

## Rules
- Work only inside `roles/{role}/` unless the task says otherwise.
- Always write `{{task_id}}-REPORT.md` with Summary / Files / Checks / Open issues.
- Never claim a check you did not run.
- Do not ask the human questions; decide and record assumptions under "Open issues".
"""

TOWER_TOML = """# agent-control-tower config (YAML syntax, .toml name for familiarity)
name: my-team
workspace: .

# Roles are the only way work enters the system.
roles:
  backend:
    description: Implements data, APIs, integrations and infrastructure.
    adapter: mock            # mock | cli | dsh | openai
    write_scopes: ["src/", "server/"]
    max_rounds: 3
  frontend:
    description: Owns layout, components, styling and browser verification.
    adapter: mock
    write_scopes: ["src/web/"]
    max_rounds: 3
  qa:
    description: Independent verification. Reproduces claims, files defects.
    adapter: mock
    write_scopes: []
    max_rounds: 2

# Optional: commands that must pass before the tower accepts any report.
# Leave empty until you have real checks — an empty list verifies nothing, but a
# builtin like `echo ok` verifies nothing too while *looking* like it does
# (B5, 2026-11-22). `tower accept` warns while no real check is configured.
# verify_commands:
#   - "pytest -q"
#   - "npm run build"

# Adapter options (all optional):
# adapters:
#   cli:
#     command: ["claude", "-p", "{prompt_file}"]
#   openai:
#     base_url: "https://api.openai.com/v1"
#     model: "gpt-4.1-mini"
#     api_key_env: "OPENAI_API_KEY"
#   dsh:
#     base_url: "http://127.0.0.1:65163"
#     sessions: { lead: "session-...", backend: "session-..." }

# For fragile/remote hosts: dispatch batches strictly one at a time.
serial_requests: false
request_gap_s: 1.5
"""


from .board import attention_status


def _cfg(args):
    """Which tower this command talks to — and it must never change by accident.

    Resolution is exactly: `--workspace` > a `tower.toml` found by walking up
    from cwd > **error**. There is deliberately NO fallback to the global
    active-project pointer: with several towers alive that silently routed
    `say`/`dispatch`/`accept` into the wrong tower (2026-11-10 field report).
    The pointer (`tower projects use`) only steers the GUI panel; it never
    redirects a CLI write.
    """
    explicit = getattr(args, "global_workspace", None) or getattr(args, "workspace", None)
    if explicit:
        return load_config(explicit)
    try:
        return load_config(os.getcwd())
    except FileNotFoundError:
        raise FileNotFoundError(
            f"no tower.toml in {Path.cwd()} or any parent — pass "
            "`--workspace <tower-dir>` (the CLI no longer falls back to the "
            "global active-project pointer: with several towers that silently "
            "routed commands to the wrong one)"
        ) from None


def _announce_workspace(cfg) -> None:
    """Write commands say which tower they resolved.

    stderr keeps `--json` stdout a single parseable document; humans and bots
    still see the line first.
    """
    print(f"resolved workspace = {cfg.workspace}", file=sys.stderr)


def _bind(cfg):
    """Record the tower that did real work — never on read-only commands.

    Binding is what a later plugin update reconnects to. It is written on the
    commands that *act*, not on `doctor`/`status`, so `doctor` can still report a
    mismatch between the configured aim and the last tower that actually worked.
    """
    try:
        from . import registry

        registry.record_binding(cfg.workspace, source="cli")
    except Exception:
        pass
    return cfg


def _say(args, message: str):
    """Human-facing line: stdout normally, stderr when the caller asked for JSON
    so that stdout stays a single parseable JSON document."""
    stream = sys.stderr if getattr(args, "json", False) else sys.stdout
    print(message, file=stream)


def _print(obj, as_json: bool = False):
    if as_json:
        # B13: --json must survive any Windows pipeline (PowerShell 5.1 decodes
        # native output with the console code page): pure ASCII, always.
        print(json.dumps(obj, ensure_ascii=True, indent=2))
    else:
        if isinstance(obj, str):
            print(obj)
        else:
            print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_init(args) -> int:
    root = Path(args.path or os.getcwd()).resolve()
    root.mkdir(parents=True, exist_ok=True)
    cfg_path = root / "tower.toml"
    if cfg_path.exists() and not args.force:
        print(f"refusing to overwrite {cfg_path} (use --force)")
        return 1
    cfg_path.write_text(TOWER_TOML, encoding="utf-8")
    for role in ("backend", "frontend", "qa"):
        role_dir = root / "roles" / role
        role_dir.mkdir(parents=True, exist_ok=True)
        (role_dir / "AGENT.md").write_text(
            ROLE_SCAFFOLD.format(role=role, description={"backend": "Build and maintain the server side.",
                                                         "frontend": "Build and maintain the browser UI.",
                                                         "qa": "Verify other roles' claims independently."}[role]),
            encoding="utf-8",
        )
    (root / ".gitignore").write_text(".tower/\n__pycache__/\n*.pyc\n", encoding="utf-8")
    print(f"initialised tower in {root}")
    print("next: tower dispatch backend \"describe the task\"")
    return 0


def _dispatch_preflight(cfg, role_name: str) -> str | None:
    """B4: a stale dsh base_url must fail the dispatch NOW, not hang the task.

    The desktop port changes on every restart; before this check a dispatch
    "succeeded" (task id returned) and then sat at `running` forever because the
    adapter talked to a dead port. One session/list probe (3s, localhost is
    enough) fails fast with the same wording `tower doctor` uses.
    """
    role = cfg.roles.get(role_name)
    if role is None or role.adapter != "dsh":
        return None
    opts = dict(cfg.adapter_options.get("dsh") or {})
    base = str(opts.get("base_url") or "").strip()
    if not base:
        return f"dsh adapter has no base_url — run `tower bootstrap`"
    try:
        from .adapters import get_adapter

        adapter = get_adapter("dsh", opts)
        adapter.rpc("session/list", {"_request": {}}, timeout=3)
    except Exception as exc:  # noqa: BLE001 - any failure here is a fail-fast
        return (f"dsh adapter {base} unreachable or unauthorized: {exc} — "
                "check base_url (the desktop port changes on every restart) and secret; "
                "run `tower doctor`")
    return None


def _group_for(cfg, task, group_id: str = "") -> str:
    """v3 §4: a task always belongs to a room; `--group` joins one, else one is opened."""
    from . import groups as groups_mod

    if group_id:
        try:
            groups_mod.attach(cfg, group_id, task.id)
        except (OSError, ValueError):
            return ""
        return group_id
    if not getattr(cfg, "group_auto", True):
        return ""
    first = (task.brief or "").strip().splitlines()
    title = first[0][:80] if first else task.id
    try:
        group = groups_mod.create(cfg, title, [task.role])
        groups_mod.attach(cfg, group.id, task.id)
    except OSError:
        return ""
    return group.id


def _dispatch_refused(exc) -> int:
    """One line on stderr, not a traceback the operator has to translate."""
    message = " ".join(str(exc).replace("\\n", " ").split())
    print("dispatch refused: " + message, file=sys.stderr)
    return 2


def _kickoff_refusal(cfg, task) -> str:
    """The dispatch gate, checked before an async task is queued."""
    from . import kickoff

    problems = kickoff.validate(kickoff.load_package(cfg, task.group)) if task.group else ["no group"]
    if not cfg.kickoff_require or not problems:
        return ""
    return ("no task package for this dispatch — run `tower kickoff` first:\n- "
            + "\n- ".join(problems))


def cmd_dispatch(args) -> int:
    cfg = _cfg(args)
    _announce_workspace(cfg)
    _bind(cfg)
    ensure_layout(cfg)
    board = Board(cfg)
    role = args.role
    if role not in cfg.roles:
        _say(args, unknown_role_message(cfg, role))
        return 2
    preflight = _dispatch_preflight(cfg, role)
    if preflight:
        _say(args, f"dispatch REFUSED (pre-flight): {preflight}")
        return 2
    brief = args.brief or ""
    brief_files = getattr(args, "brief_file", None) or []
    if isinstance(brief_files, str):
        brief_files = [brief_files] if brief_files else []
    parallel = bool(getattr(args, "parallel", False)) or len(brief_files) > 1
    # parallel submit: one role, several independent briefs, nobody waits on a
    # 30-minute adapter turn for brief #1 before brief #2 is even queued
    if parallel:
        from .worker import backlog_warning, enqueue, wait_for_worker, worker_status

        briefs = []
        for path_text in brief_files:
            try:
                briefs.append((Path(path_text).read_text(encoding="utf-8"), path_text))
            except OSError as exc:
                _say(args, f"cannot read brief file {path_text!r}: {exc}")
                return 2
        if not brief_files:
            briefs = [(brief, "-")]
        briefs = [(text.strip(), label) for text, label in briefs if text.strip()]
        if not briefs:
            _say(args, "empty brief")
            return 2
        try:
            due_at = parse_due(getattr(args, "due", "") or "")
        except ValueError as exc:
            _say(args, str(exc))
            return 2
        kind = "restate" if getattr(args, "restate", False) else "dispatch"
        notify = str(getattr(args, "notify", "") or "")
        queued = []
        spawned = False
        for text, label in briefs:
            task = board.create(role, text, batch=args.batch or "",
                                mandate={"requester": getattr(args, "requester", "") or "operator",
                                         "strength": getattr(args, "strength", "") or "explicit",
                                         "policy": "tower.toml"})
            task.due_at = due_at
            task.mode = "async"
            task.waiter = ({"kind": "lead_session", "target": notify[len("session:"):]}
                           if notify.startswith("session:") else {"kind": "inbox", "target": ""})
            board.save(task)
            job = enqueue(cfg, kind, task.id)
            spawned = spawned or bool(job.get("spawned"))
            board.event("enqueued", job=job["id"], kind=kind, task=task.id, mode="async",
                        parallel=True)
            queued.append({"task": task.id, "job": job["id"], "brief": label})
        consumer = _ensure_consumer(cfg)
        status = worker_status(cfg)
        if args.json:
            _print({"queued": queued, "worker_alive": consumer}, as_json=True)
            return 0
        for item in queued:
            print(f"queued {item['task']} (job {item['job']}) — {item['brief']}")
        print(f"{len(queued)} task(s) submitted in parallel to {role}; "
              "the bot runs them in its own order, settlements land in `tower inbox`")
        if not consumer:
            _say(args, "worker could not be started — the jobs are queued but nothing is "
                       "consuming them; run `tower worker`")
            return 1
        return 0
    if brief_files:
        try:
            brief = Path(brief_files[0]).read_text(encoding="utf-8")
        except OSError as exc:
            _say(args, f"cannot read brief file {brief_files[0]!r}: {exc}")
            return 2
    if not brief.strip():
        brief = sys.stdin.read()
    if not brief.strip():
        _say(args, "empty brief")
        return 2
    key = getattr(args, "key", "") or ""
    if key:
        existing = board.find_by_idem(key)
        if existing is not None:
            if getattr(args, "json", False):
                _print(existing.to_dict(), as_json=True)
            else:
                print(f"idempotent hit: task {existing.id} already exists for key {key!r}")
            return 0
    mandate = {
        "requester": getattr(args, "requester", "") or "operator",
        "strength": getattr(args, "strength", "") or "explicit",
        "policy": "tower.toml",
    }
    try:
        due_at = parse_due(getattr(args, "due", "") or "")
    except ValueError as exc:
        _say(args, str(exc))
        return 2
    task = board.create(role, brief.strip(), batch=args.batch or "", idem_key=key, mandate=mandate)
    task.due_at = due_at
    task.group = getattr(args, "group", "") or _group_for(cfg, task)
    board.save(task)
    # --async (or dispatch_mode: async / role override): enqueue and return the id
    # in under a second; a tower worker runs the adapter and settles the task.
    async_mode = (getattr(args, "async_", False)
                  or cfg.effective_dispatch_mode(task.role) == "async")
    if async_mode and not args.dry_run:
        if not getattr(args, "restate", False):
            refusal = _kickoff_refusal(cfg, task)
            if refusal:
                return _dispatch_refused(refusal)
        from .worker import enqueue, ensure_worker

        kind = "restate" if getattr(args, "restate", False) else "dispatch"
        notify = str(getattr(args, "notify", "") or "")
        if notify.startswith("session:"):
            task.waiter = {"kind": "lead_session", "target": notify[len("session:"):]}
        else:
            task.waiter = {"kind": "inbox", "target": ""}
        task.mode = "async"
        task.group = getattr(args, "group", "") or _group_for(cfg, task)
        if not task.due_at:
            task.due_at = parse_due(cfg.default_due or "4h")
        board.save(task)
        job = enqueue(cfg, kind, task.id)
        spawned = bool(job.get("spawned"))
        board.event("enqueued", job=job["id"], kind=kind, task=task.id, mode="async")
        from .worker import wait_for_worker, worker_status

        if not _ensure_consumer(cfg):
            _say(args, f"queued {task.id} but NO worker is consuming this workspace — "
                       "run `tower worker` (or `tower worker --status` to inspect)")
            return 1
        if args.json:
            _print({"id": task.id, "role": task.role, "queued": True,
                    "job": job["id"], "mode": "async",
                    "settle": "tower inbox (async_settled)"}, as_json=True)
            return 0
        print(f"queued {task.id} (job {job['id']}) — the worker will run it")
        print("settlement lands in `tower inbox`; watch progress with `tower show "
              + task.id + "`")
        return 0
    if getattr(args, "restate", False):
        task = dispatch_restate(cfg, board, task, dry_run=args.dry_run)
        if args.json:
            _print(task.to_dict(), as_json=True)
            return 0
        print(f"task {task.id} role={task.role} status={task.status}")
        if task.restatement:
            print("\n--- restatement (no work has run yet) ---")
            print(task.restatement[:1200])
            print(f"\nnext: tower restate ok {task.id}   # work is dispatched only after this")
        return 0
    try:
        task = dispatch(cfg, board, task, dry_run=args.dry_run,
                        group=getattr(args, "group", "") or "")
    except ValueError as exc:
        return _dispatch_refused(exc)
    relayed = [] if args.dry_run else relay_report_messages(cfg, board, task)
    if not args.dry_run and not getattr(args, "no_auto", False):
        _auto_triage(cfg, board, task)
    if args.json:
        # Machine mode: stdout carries exactly one JSON document and nothing else
        # so adapters (the DSH bundle) can parse it. The human report below must
        # never leak into --json output.
        doc = task.to_dict()
        doc["relayed"] = relayed
        _print(doc, as_json=True)
        return 0
    print(f"task {task.id} role={task.role} status={task.status}")
    if due_at:
        print(f"due: {due_at}  ({due_human(task)})")
    for entry in relayed:
        print(f"relayed to {entry['to']}: conversation {entry['conversation']}")
    if task.report:
        print("\n--- report ---")
        print(f"summary: {task.report.get('summary', '')[:400]}")
        print(f"files: {len(task.report.get('files', []))} | checks: {len(task.report.get('checks', []))}")
        v = verify_report(cfg, task, legacy=bool(getattr(args, "legacy", False)))
        print(f"verify: {'PASS' if v.ok else 'FAIL'} {v.problems or ''}")
    return 0


def cmd_batch(args) -> int:
    """Dispatch the same brief to several roles."""
    cfg = _cfg(args)
    _announce_workspace(cfg)
    _bind(cfg)
    ensure_layout(cfg)
    board = Board(cfg)
    roles = list(args.roles)
    brief = args.brief or ""
    # `tower batch backend qa "ship it"`: argparse cannot tell the trailing brief
    # from another role name (roles is nargs="+"), so an unknown trailing name is
    # taken as the brief instead of being silently skipped.
    unknown = [role for role in roles if role not in cfg.roles]
    if unknown and not brief:
        brief = " ".join(unknown)
        roles = [role for role in roles if role in cfg.roles]
        _say(args, f"treating {brief!r} as the brief, not a role")
    if not roles:
        _say(args, "no known roles given")
        return 2
    if not brief.strip():
        _say(args, 'empty brief — pass it as --brief "..." or as the last argument')
        return 2
    rc = 0
    try:
        due_at = parse_due(getattr(args, "due", "") or "")
    except ValueError as exc:
        _say(args, str(exc))
        return 2
    for i, role in enumerate(roles):
        task = board.create(role, brief, batch=args.batch or "")
        task.due_at = due_at
        board.save(task)
        task = dispatch(cfg, board, task, dry_run=args.dry_run)
        relay_report_messages(cfg, board, task)
        if not args.dry_run and not getattr(args, "no_auto", False):
            _auto_triage(cfg, board, task)
        print(f"{task.id} {role} -> {task.status}")
        if cfg.serial_requests and i < len(roles) - 1:
            import time

            time.sleep(cfg.request_gap_s)
    return rc


def cmd_inbox(args) -> int:
    cfg = _cfg(args)
    board = Board(cfg)
    from .worker import backlog_warning

    warning = backlog_warning(cfg)
    if warning:
        print(warning)
    entries = board.inbox(unread_only=not args.all)
    if not entries:
        print("inbox empty")
        return 0
    total = len(entries)
    offset = max(0, int(getattr(args, "offset", 0) or 0))
    limit = int(getattr(args, "limit", 20) or 0)
    page = entries[offset: offset + limit] if limit > 0 else entries[offset:]
    if not page:
        print(f"inbox: offset {offset} is past the end ({total} entries)")
        return 0
    for e in page:
        r = e.get("report") or {}
        repeats = int(e.get("count", 1) or 1)
        suffix = f" ×{repeats}" if repeats > 1 else ""
        print(f"[{e.get('ts', '')}] {e.get('task', '-')} ({e.get('role', '-')}){suffix}")
        print(f"  summary: {((r.get('summary') or e.get('summary') or '')[:200])}")
        print(f"  files: {len(r.get('files') or [])} | checks: {len(r.get('checks') or [])}")
    shown_to = offset + len(page)
    more = f" — more: --offset {shown_to}" if shown_to < total else ""
    print(f"inbox: {offset + 1}-{shown_to} of {total} ({'all' if args.all else 'unread'}){more}")
    if args.read:
        n = board.mark_inbox_read()
        print(f"marked {n} read")
    return 0


def cmd_board(args) -> int:
    """Terminal panel: what needs a person, what is in flight, who is doing what."""
    cfg = _cfg(args)
    if args.watch:
        watch_board(cfg, interval=args.interval)
        return 0
    snap = build_snapshot(cfg, Board(cfg))
    print(render_board(snap, colour=None if not args.json else False))
    if args.json:
        _print(snap.as_dict(), as_json=True)
    return 0


def cmd_panel(args) -> int:
    """Local web panel, bound to 127.0.0.1 by default.

    No `--port`: the panel keeps a stable URL — it reuses the port this workspace
    used last time, else 8787, else the next free one, and remembers the result.
    """
    from .panel import serve

    cfg = _cfg(args)
    serve(cfg, host=args.host, port=args.port, open_browser=args.open_browser,
          allow_projects=args.allow_projects)
    return 0


def cmd_attention(args) -> int:
    """list what needs a person, or claim/resolve the attention lifecycle.

    v0.12 (John 2026-11-09): open → claimed(by issues bot) → resolved(reason).
    A claimed task is 「处理中」 and no longer counts in 「需要你」; a resolved
    task is closed for good (triage will not re-raise it).
    """
    cfg = _cfg(args)
    _announce_workspace(cfg)
    board = Board(cfg)
    action = getattr(args, "action", "") or ""
    task_id = getattr(args, "task", "") or ""
    note = getattr(args, "note", "") or ""
    note_file = getattr(args, "note_file", "") or ""
    if note_file:
        try:
            note = Path(note_file).read_text(encoding="utf-8").rstrip("\r\n")
        except OSError:
            _say(args, f"cannot read note file {note_file!r}")
            return 2
    by = getattr(args, "by", "") or (cfg.escalation_role or "issues")

    if action in ("claim", "resolve"):
        if not task_id:
            _say(args, f"usage: tower attention {action} <task-id> --note \"...\"")
            return 2
        task = board.load(task_id)
        if action == "claim":
            board.claim_attention(task, by=by, note=note)
            if len(note) > 300:
                board.log("attention_note", task=task.id, role=task.role,
                          resolution="claimed", by=by, note=note)
            print(f"{task.id} attention CLAIMED by {by}")
            return 0
        target = getattr(args, "as_", "dropped") or "dropped"
        if target == "rework":
            # a fresh attempt is a fresh issue: clear the resolved marker
            task.attention = None
            board.transition(task, STATUS_REWORK, note=f"attention resolved (rework): {note}")
            print(f"{task.id} attention RESOLVED -> rework")
        elif target == "accepted":
            board.resolve_attention(task, "accepted", note=note, by=by)
            board.transition(task, STATUS_ACCEPTED, note=f"attention resolved (accepted): {note}")
            print(f"{task.id} attention RESOLVED -> accepted")
        else:
            board.resolve_attention(task, "dropped", note=note, by=by)
            board.transition(task, STATUS_FAILED, note=f"attention resolved (dropped): {note}")
            print(f"{task.id} attention RESOLVED -> dropped")
        if len(note) > 300:
            # the task history keeps the whole note; the ledger line board.py
            # writes is capped at 300 chars, so long notes lose their tail.
            board.log("attention_note", task=task.id, role=task.role,
                      resolution=target, by=by, note=note)
        return 0

    tasks = board.needs_person()
    claimed = [t for t in board.all()
               if attention_status(t) == "claimed" and t.status != STATUS_ACCEPTED]
    if getattr(args, "json", False):
        _print([t.to_dict() for t in tasks], as_json=True)
        return 0
    if not tasks and not claimed:
        print("nothing needs you — all tasks are working, idle or accepted")
        return 0
    for t in tasks:
        question = (t.attention or {}).get("question", "")
        print(f"{t.id}  {t.role:<10} {t.state or t.status:<8} {t.brief[:50]}")
        if question:
            print(f"      → {question}")
    if claimed:
        print(f"\n处理中（issues bot 已接手，{len(claimed)}）:")
        for t in claimed:
            attention = t.attention or {}
            print(f"{t.id}  {t.role:<10} claimed_by={attention.get('claimed_by', '?')} "
                  f"{t.brief[:40]}")
    return 0


_AGE_UNITS = {"s": 1.0, "m": 60.0, "h": 3600.0}


def _parse_age(value: str) -> float:
    """`24h`, `90m`, `30s` (bare numbers are seconds) -> seconds."""
    text = (value or "").strip().lower()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([smh]?)", text)
    if not match:
        raise ValueError(f"bad duration {value!r} — use e.g. 24h, 90m, 30s")
    return float(match.group(1)) * _AGE_UNITS[match.group(2) or "s"]


def _parse_statuses(value: str) -> list[str]:
    statuses = [item.strip() for item in (value or "").split(",") if item.strip()]
    if not statuses:
        raise ValueError("--status needs at least one status (e.g. rework,reported,late)")
    return statuses


def _janitor_accept(cfg, hit, as_json=False) -> int:
    """Rule 6 goes through `tower accept`, so verify and the qa gate still apply."""
    args = argparse.Namespace(
        task=hit.task_id,
        note=f"janitor: rule #{hit.rule} | {hit.evidence}",
        no_review=False,
        legacy=False,
        json=as_json,
        workspace=str(cfg.workspace),
    )
    if not as_json:
        return cmd_accept(args)
    # cmd_accept prints its own success line; keep stdout a single JSON document.
    real = sys.stdout
    sys.stdout = sys.stderr
    try:
        return cmd_accept(args)
    finally:
        sys.stdout = real


def cmd_janitor(args) -> int:
    """Find zombie tasks. Dry-run by default; --apply drops with a ledger trail."""
    from .janitor import find_zombies

    cfg = _cfg(args)
    _announce_workspace(cfg)
    try:
        older_than_s = _parse_age(getattr(args, "older_than", "") or "24h")
        statuses = _parse_statuses(getattr(args, "status", "") or "rework,reported,late")
    except ValueError as exc:
        _say(args, str(exc))
        return 2
    limit = int(getattr(args, "limit", 50) or 50)
    if limit < 1:
        _say(args, "--limit must be at least 1")
        return 2
    # The engine truncates at `limit`; ask for everything so an --apply can
    # refuse instead of quietly acting on part of the board.
    everything = find_zombies(
        cfg, older_than_s=older_than_s, statuses=tuple(statuses), limit=10 ** 6
    )
    hits = everything[:limit]
    counts: dict[int, int] = {}
    for hit in everything:
        counts[hit.rule] = counts.get(hit.rule, 0) + 1
    broken = ", ".join(f"rule {rule}: {n}" for rule, n in sorted(counts.items()))

    if getattr(args, "json", False):
        _print({
            "count": len(hits),
            "total": len(everything),
            "limit": limit,
            "older_than_s": older_than_s,
            "statuses": statuses,
            "counts": {str(rule): n for rule, n in sorted(counts.items())},
            "hits": [
                {"task": hit.task_id, "role": hit.role, "status": hit.status,
                 "rule": hit.rule, "action": hit.action, "evidence": hit.evidence}
                for hit in hits
            ],
        }, as_json=True)
    else:
        print(f"{'id':<8} | {'role':<10} | {'status':<9} | rule | "
              f"suggested action | evidence")
        print("-" * 100)
        for hit in hits:
            print(f"{hit.task_id:<8} | {hit.role:<10} | {hit.status:<9} | "
                  f"{hit.rule:<4} | {hit.action:<16} | {hit.evidence}")
        print()
        print(f"{len(everything)} zombies" + (f" ({broken})" if broken else ""))
        if len(everything) > limit:
            print(f"... {len(everything) - limit} more - raise --limit", file=sys.stderr)
    if not getattr(args, "apply", False):
        return 0
    if len(everything) > limit:
        _say(args, f"found {len(everything)} > limit — re-run with --limit")
        return 2

    board = Board(cfg)
    accept_reports = bool(getattr(args, "accept_reports", False))
    for hit in hits:
        if hit.action == "accept":
            if not accept_reports:
                _say(args, f"{hit.task_id} kept (rule {hit.rule} advisory — "
                           f"pass --accept-reports to accept)")
                continue
            code = _janitor_accept(cfg, hit, as_json=bool(getattr(args, "json", False)))
            if code != 0:
                return code
            continue
        note = f"janitor: rule #{hit.rule} | {hit.evidence}"
        try:
            task = board.load(hit.task_id)
            board.resolve_attention(task, "dropped", note=note, by="janitor")
            board.transition(task, STATUS_FAILED,
                             note=f"attention resolved (dropped): {note}")
        except (FileNotFoundError, OSError, ValueError) as exc:
            _say(args, f"janitor stopped at {hit.task_id}: {exc}")
            return 2
        _say(args, f"{hit.task_id} dropped — janitor: rule #{hit.rule}")
    return 0


def cmd_escalate(args) -> int:
    """Hand a task to another role with an audit trail (issues → deputy → planner)."""
    from .escalation import deliver

    cfg = _cfg(args)
    _announce_workspace(cfg)
    board = Board(cfg)
    task = board.load(args.task)
    target = getattr(args, "to", "") or cfg.escalation_role or "issues"
    if target not in cfg.roles:
        _say(args, unknown_role_message(cfg, target))
        return 2
    question = (getattr(args, "question", "") or
                ((task.attention or {}).get("question", "")) or "")
    note = getattr(args, "note", "") or ""
    if attention_status(task) == "open":
        board.claim_attention(task, by=target, note=note or "escalated")
    result = deliver(cfg, board, task, target, question=question, note=note, chain=True)
    if not result.get("ok"):
        _say(args, f"escalation failed: {result.get('reason', '?')}")
        return 2
    chain = (task.escalation or {}).get("chain") or [target]
    print(f"{task.id} escalated to {target} as {result['issues_task']} "
          f"(chain: {' → '.join(chain)})")
    return 0


def cmd_accept(args) -> int:
    cfg = _cfg(args)
    _announce_workspace(cfg)
    board = Board(cfg)
    task = board.load(args.task)
    # B5 (2026-11-22): builtin-only checks are self-grading — say so, loudly.
    from .bootstrap import BUILTINS, command_available

    real = [c for c in (cfg.verify_commands or [])
            if command_available(c) and c.strip().split(" ")[0].strip("\"'") not in BUILTINS]
    if not real:
        _say(args, "WARN: no real verification configured — every configured check is a "
                   "builtin (echo/test/…) or unrunnable. Put a real command in "
                   "verify_commands; this accept verifies structure only.")
    # A restating task has no report by construction; accepting it would accept
    # a claim that was never made. The gate has exactly one exit: `restate ok`.
    if task.status == STATUS_RESTATING:
        _say(args, f"{task.id} is still restating — no work has run. "
                   f"Accept the restatement first: tower restate ok {task.id}")
        return 2
    v = verify_report(cfg, task)
    if not v.ok:
        board.transition(task, STATUS_REWORK, note="verification failed: " + "; ".join(v.problems))
        print("REJECTED -> rework")
        for p in v.problems:
            print("  -", p)
        return 1
    # A verdict from a configured reviewer is what "qa says yes" means; without
    # it this is one person accepting their own claim.
    problem = review_gate(cfg, task)
    if problem:
        if getattr(args, "no_review", False):
            task.review = {**(task.review or {}), "waived_by": "human"}
            board.save(task)
            board.log("review_waived", task=task.id, role=task.role)
            print(f"{task.id} review waived (--no-review)")
        else:
            _say(args, problem)
            return 2
    board.transition(task, STATUS_ACCEPTED, note=args.note or "verified and accepted", verification=v.as_dict())
    print(f"{task.id} ACCEPTED")
    if task.group:
        from . import groups as groups_mod

        open_left = [
            other.id for other in board.all()
            if other.group == task.group and other.id != task.id
            and other.status not in (STATUS_ACCEPTED, STATUS_FAILED, STATUS_REWORK)
        ]
        if not open_left:
            groups_mod.close(cfg, task.group, f"last task accepted ({task.id})")
            print(f"group {task.group} closed and archived")
    return 0


def cmd_rework(args) -> int:
    cfg = _cfg(args)
    _announce_workspace(cfg)
    board = Board(cfg)
    task = board.load(args.task)
    board.transition(task, STATUS_REWORK, note=args.note or "rework requested")
    task.round += 1
    if task.round > task.max_rounds:
        board.transition(task, STATUS_REWORK, note=f"max rounds ({task.max_rounds}) exceeded — escalate to human")
        print(f"{task.id} still in rework; round budget exhausted, escalate to the human")
        return 1
    task = dispatch(cfg, board, task)
    print(f"{task.id} round {task.round} -> {task.status}")
    return 0


def cmd_restate(args) -> int:
    """Accept a task's restatement, then dispatch the work (playbook point 7).

    This is the only transition out of `restating`: no report exists yet, so the
    task cannot be accepted, and the work prompt carries the accepted
    restatement as `## Confirmed understanding`.
    """
    cfg = _cfg(args)
    _announce_workspace(cfg)
    _bind(cfg)
    board = Board(cfg)
    task = board.load(args.task)
    if task.status != STATUS_RESTATING:
        _say(args, f"{task.id} is not waiting for a restatement (status={task.status})")
        return 2
    if not (task.restatement or "").strip():
        _say(args, f"{task.id} has no restatement recorded — re-run dispatch with --restate")
        return 2
    task.restate_ok = True
    task.attention = None
    board.transition(task, STATUS_PENDING, note=args.note or "restatement accepted by a person")
    board.log("restatement_accepted", task=task.id, role=task.role)
    task = dispatch(cfg, board, task)
    if getattr(args, "json", False):
        _print(task.to_dict(), as_json=True)
        return 0
    print(f"{task.id} restatement accepted — work dispatched")
    print(f"status={task.status}")
    if task.report:
        print("\n--- report ---")
        print(f"summary: {task.report.get('summary', '')[:400]}")
        v = verify_report(cfg, task)
        print(f"verify: {'PASS' if v.ok else 'FAIL'} {v.problems or ''}")
    return 0


def cmd_say(args) -> int:
    """Relay one bot-to-bot message. Both halves are filed, never whispered."""
    cfg = _cfg(args)
    _announce_workspace(cfg)
    _bind(cfg)
    ensure_layout(cfg)
    board = Board(cfg)
    message = args.message or sys.stdin.read()
    if not message.strip():
        _say(args, "empty message")
        return 2
    try:
        entry = say(cfg, board, args.sender, args.to, message.strip(), task_id=args.task)
    except FileNotFoundError as exc:
        _say(args, str(exc))
        return 2
    except KeyError as exc:
        _say(args, str(exc))
        return 2
    except ValueError as exc:
        _say(args, str(exc))
        return 2
    if getattr(args, "json", False):
        _print(entry, as_json=True)
        return 0
    print(f"conversation {entry['conversation']}: {args.sender} → {args.to}"
          f"  [{'delivered' if entry['delivered'] else 'NOT delivered — recorded on the message'}]")
    print(f"archived for the lead: {entry['conversation']}")
    if not entry["delivered"]:
        print(f"detail: {entry['detail']}")
    return 0


def cmd_huddle(args) -> int:
    """Open a room for up to six roles, two rounds, then everyone works."""
    cfg = _cfg(args)
    _bind(cfg)
    ensure_layout(cfg)
    board = Board(cfg)
    try:
        record = run_huddle(cfg, board, list(args.roles), args.topic, rounds=args.rounds)
    except (KeyError, ValueError) as exc:
        _say(args, str(exc))
        return 2
    if getattr(args, "json", False):
        _print(record, as_json=True)
        return 0
    print(f"huddle {record['id']}: {record['topic']}")
    print(f"roles: {', '.join(record['roles'])} · rounds: {record['rounds']}")
    print(f"minutes: {record['path']}")
    for turn in record["turns"]:
        if turn["round"] == 2 and turn.get("commitments"):
            for c in turn["commitments"]:
                if c != "none":
                    print(f"  commitment · {turn['role']}: {c[:100]}")
    return 0


def cmd_projects(args) -> int:
    """Many towers, one switcher: list, register, forget, or make one active."""
    from . import registry

    action = args.projects_command
    if action == "list" or action is None:
        projects = registry.load_projects()
        active = registry.get_active()
        active_name = active["name"] if active else ""
        if getattr(args, "json", False):
            _print({"active": active_name, "projects": projects}, as_json=True)
            return 0
        if not projects:
            print("no projects registered — `tower projects add <path>` or `tower projects scan`")
            return 0
        width = max(len(p["name"]) for p in projects)
        for item in projects:
            mark = "●" if item["name"] == active_name else " "
            row = registry.summarise(item)
            print(f"{mark} {item['name']:<{width}}  {item['path']}")
            if row["ok"]:
                zombie_count = 0
                try:
                    from .janitor import find_zombies

                    zombie_count = len(find_zombies(load_config(Path(item["path"])),
                                                    limit=10 ** 6))
                except Exception:
                    zombie_count = 0
                open_text = f"{row['open']}"
                if zombie_count:
                    open_text += f" (zombie {zombie_count})"
                print(f"    bots {row['bots']} · tasks {row['tasks']} · open {open_text}"
                      f" · needs you {row['needs_you']} · overdue {row['overdue']}")
            else:
                print(f"    broken: {row['error']}")
        return 0

    if action == "scan":
        found = registry.discover([args.root] if args.root else None)
        added = []
        for path in found:
            if any(Path(p["path"]).resolve() == path for p in registry.load_projects()):
                continue
            added.append(registry.add_project(path))
        if getattr(args, "json", False):
            _print({"found": [str(p) for p in found], "added": added}, as_json=True)
            return 0
        print(f"scanned {args.root or '~'} · found {len(found)} tower(s) · added {len(added)}")
        for item in added:
            print(f"  + {item['name']}  {item['path']}")
        return 0

    if action == "add":
        try:
            entry = registry.add_project(args.path, name=args.name or "", color=args.color or "")
        except ValueError as exc:
            _say(args, str(exc))
            return 2
        print(f"registered {entry['name']}  {entry['path']}")
        return 0

    if action == "remove":
        try:
            entry = registry.remove_project(args.name)
        except KeyError as exc:
            _say(args, str(exc))
            return 2
        print(f"forgot {entry['name']}")
        return 0

    if action == "use":
        try:
            entry = registry.set_active(args.name)
        except KeyError as exc:
            _say(args, str(exc))
            return 2
        # one file, one order: an explicit switch also re-aims the binding, so a
        # mount-time record can never outrank the user's choice (2026-11-22 B1)
        try:
            registry.record_binding(entry["path"], source="projects-use")
        except Exception:
            pass
        print(f"active project: {entry['name']}  {entry['path']}")
        return 0

    _say(args, f"unknown projects subcommand {action!r}")
    return 2


def cmd_deploy(args) -> int:
    """Deploy guard: refuse to overwrite an online file that changed since last sync."""
    from . import deploy as deploy_mod

    cfg = _cfg(args)
    _announce_workspace(cfg)
    board = Board(cfg)
    action = args.action
    fetch_cmd = getattr(args, "fetch_cmd", "") or None
    role = getattr(args, "role", "") or ""
    note = getattr(args, "note", "") or ""

    if action == "status":
        records = deploy_mod.status(cfg)
        if getattr(args, "json", False):
            _print(records, as_json=True)
            return 0
        if not records:
            print("no tracked deploys (run `tower deploy init|pull <local> --remote <path>`)")
            return 0
        for record in records:
            print(f"{record.get('remote')}  baseline={record.get('baseline_sha')}  "
                  f"at={record.get('baseline_at')}")
        return 0

    local = getattr(args, "local", "") or ""
    remote = getattr(args, "remote", "") or ""
    if not local or not remote:
        _say(args, "usage: tower deploy <check|pull|init|done> <local> --remote <remote-path>")
        return 2
    try:
        if action == "check":
            result = deploy_mod.check(cfg, local, remote, fetch_cmd)
        elif action == "pull":
            result = deploy_mod.pull(cfg, local, remote, fetch_cmd, role=role, note=note)
        elif action == "init":
            result = deploy_mod.init(cfg, local, remote, fetch_cmd, role=role, note=note)
        elif action == "done":
            result = deploy_mod.done(cfg, local, remote, fetch_cmd, role=role, note=note)
        else:  # pragma: no cover - parser restricts the choices
            _say(args, f"unknown deploy action {action!r}")
            return 2
    except deploy_mod.DeployError as exc:
        board.log("deploy_refused", action=action, local=local, remote=remote, error=str(exc)[:400])
        _say(args, f"deploy {action} REFUSED: {exc}")
        return 1
    board.log(f"deploy_{action}", local=str(result.get("local", local)),
              remote=remote, verdict=result.get("verdict"),
              local_sha=result.get("local_sha"), remote_sha=result.get("remote_sha"))
    if getattr(args, "json", False):
        _print(result, as_json=True)
        return int(result.get("exit_code", 0))
    print(f"deploy {action}: {result.get('verdict')}")
    for key in ("local", "remote", "local_sha", "remote_sha", "baseline_sha"):
        if result.get(key):
            print(f"  {key}: {result[key]}")
    if result.get("message"):
        print(f"  → {result['message']}")
    if result.get("receipt"):
        print(f"  receipt: {result['receipt']}")
    return int(result.get("exit_code", 0))


def cmd_worker(args) -> int:
    from .worker import backlog_warning, worker_status

    if getattr(args, "status", False):
        cfg = _cfg(args)
        status = worker_status(cfg)
        print(f"workspace:        {status['workspace']}")
        print(f"worker alive:     {status['alive']}   (pid {status['pid']}, "
              f"version {status['version'] or '?'})")
        print(f"heartbeat age:    {status['heartbeat_age_s']}s")
        print(f"pool:  {status['pool']}   (recorded pid holds the worker lock: "
              f"{status['pid_holds_lock']})")
        for job in status["jobs"]:
            line = f"worker: job {job['id']} ({job['kind']})"
            if job["task"]:
                line += f" task {job['task']}"
            if job["role"]:
                line += f" role {job['role']}"
            print(f"{line} started {round(job['age_minutes'] or 0)}m ago")
        print(f"queue:            pending {status['pending']} · claimed "
              f"{status['claimed']} · done {status['done']}")
        if status["oldest_pending_minutes"]:
            print(f"oldest pending:   {status['oldest_pending_minutes']} min")
        warning = backlog_warning(cfg)
        if warning:
            print(warning)
        if not status["alive"]:
            print("next: `tower worker` starts one for THIS workspace (dispatching or "
                  "reviewing also auto-starts it)")
            return 2
        return 0
    
    """Run the async queue worker: claim → run adapter → settle → notify.

    Started automatically by `dispatch --async` when no live heartbeat exists;
    run it by hand to keep a visible process (or with --once in scripts/CI).
    """
    from .worker import run_worker

    cfg = _cfg(args)
    ensure_layout(cfg)
    return run_worker(cfg, once=getattr(args, "once", False),
                      force=bool(getattr(args, "force", False)),
                      concurrency=int(getattr(args, "concurrency", 0) or 0))


def cmd_ctx(args) -> int:
    """Context pressure per session (sessions configured in tower.toml).

    Source of truth is the host's session/projections. Compaction itself is a
    host-context capability: the DSH plugin's tower_compact tool calls the
    compaction seam in-process (a server RPC for /compact does not exist).
    """
    cfg = _cfg(args)
    sessions = {}
    options = cfg.adapter_options.get("dsh") or {}
    sessions.update(options.get("sessions") or {})
    if not sessions:
        print("no sessions configured in tower.toml [adapter_options.dsh.sessions]")
        return 0
    from .adapters import get_adapter

    adapter = get_adapter("dsh", dict(options))
    width = max(len(str(name)) for name in sessions) if sessions else 5
    for role, session_id in sorted(sessions.items()):
        info = adapter.session_pressure(str(session_id)) if hasattr(adapter, "session_pressure") else None
        if info is None:
            print(f"{role:<{width}}  {session_id}  pressure=? (projections unavailable)")
        else:
            pct = info.get("pct", 0)
            marker = " ⚠ COMPACT NOW (>=50%)" if pct >= 50 else ""
            win = info.get("contextWindow")
            win_note = f" (window {win})" if win else ""
            print(f"{role:<{width}}  {session_id}  pressure={pct}%{win_note}{marker}")
    print("\nrule (John): pressure >= 50% -> compact. One-shot: DSH plugin tool "
          "`tower_compact { session }` (in-process, no extra turn).")
    return 0


def cmd_queue(args) -> int:
    """Inspect or clear one role session's live DSH queue.

    `session/updateQueue` answers `{"ok": false, "error": ...}` when the argument
    shape is wrong; the adapter used to turn that into `None`, so a purge script
    read "no error" and reported success while removing nothing (2026-11-23).
    This command removes all doubt: it prints queue before/after, and exits 1
    when the host refused anything.
    """
    from . import queue as q
    from .adapters import get_adapter

    cfg = _cfg(args)
    options = dict(cfg.adapter_options.get("dsh") or {})
    sessions = dict(options.get("sessions") or {})
    role = str(getattr(args, "role", "") or "").strip()
    session_id = str(getattr(args, "session", "") or "").strip()
    if not session_id and role:
        session_id = str(sessions.get(role) or "").strip()
    if not session_id:
        known = ", ".join(sorted(sessions)) or "none"
        _say(args, f"role {role or '(none)'} has no pinned session — configured roles: {known}")
        return 2
    adapter = get_adapter("dsh", options)
    action = str(getattr(args, "queue_action", "") or "list")
    try:
        if action == "purge":
            info = q.purge(
                adapter,
                session_id,
                only=str(getattr(args, "only", "all") or "all"),
                limit=int(getattr(args, "max", 0) or 0) or None,
            )
            if getattr(args, "json", False):
                _print(info, as_json=True)
            else:
                print(f"session {session_id}: queue {info['queue_before']} → "
                      f"{info['queue_after']} ({len(info['removed'])} removed, "
                      f"filter={info['filter']})")
                for item_id in info["removed"][:20]:
                    print(f"  - {str(item_id)[:8]}")
                if len(info["removed"]) > 20:
                    print(f"  … and {len(info['removed']) - 20} more")
                for err in info.get("errors") or []:
                    print(f"  ! {err}")
            return 1 if info.get("errors") else 0
        items = q.list_items(adapter, session_id)
        if getattr(args, "json", False):
            _print({"session": session_id, "queue": len(items), "items": items}, as_json=True)
            return 0
        print(f"session {session_id}: queue {len(items)}")
        for index, item in enumerate(items, 1):
            print(f"  {index:>2}. {str(item['id'])[:8]} {item['placement']:<8} "
                  f"{item['kind']:<6} {q.summarise(item, 100)}")
        if not items:
            print("  (empty)")
        return 0
    except Exception as exc:  # noqa: BLE001 - every failure here is worth printing
        _say(args, f"queue {action} failed: {exc}")
        return 1


def cmd_notify(args) -> int:
    """`tower notify test` — push one message to the resolved target."""
    from . import org, worker
    from .adapters import get_adapter

    cfg = _cfg(args)
    if str(getattr(args, "notify_action", "") or "") != "test":
        _say(args, "usage: tower notify test")
        return 2
    session, reason = worker.lead_push_target(cfg)
    if not session:
        if getattr(args, "json", False):
            _print({"pushed": False, "session": "", "reason": reason}, as_json=True)
            return 1
        print("no target — set [notify] session")
        return 1
    role = cfg.roles.get(org.lead(cfg))
    adapter_name = role.adapter if role else "dsh"
    options = dict(cfg.adapter_options.get(adapter_name) or {})
    result = get_adapter(adapter_name, options).deliver_to_session(
        session, "[tower] notify test"
    )
    if getattr(args, "json", False):
        _print({"pushed": result.exit_code == 0, "session": session,
                "exit": result.exit_code}, as_json=True)
        return 0 if result.exit_code == 0 else 1
    if result.exit_code != 0:
        print(f"push failed: exit {result.exit_code}")
        return 1
    print(f"pushed to {session} (exit 0)")
    return 0


def cmd_kickoff(args) -> int:
    """v3 §3: agree before dispatching — plan / assignments / acceptance / merge order."""
    from . import kickoff as kickoff_mod

    cfg = _cfg(args)
    _announce_workspace(cfg)
    _bind(cfg)
    ensure_layout(cfg)
    board = Board(cfg)
    brief = args.brief or ""
    if getattr(args, "brief_file", ""):
        try:
            brief = Path(args.brief_file).read_text(encoding="utf-8")
        except OSError as exc:
            _say(args, f"cannot read brief file {args.brief_file!r}: {exc}")
            return 2
    if not brief.strip():
        brief = sys.stdin.read()
    if not brief.strip():
        _say(args, "empty brief")
        return 2
    roles = list(args.role or [])
    if not roles:
        roles = [name for name, role in cfg.roles.items() if not getattr(role, "secretary", False)]
    # --json promises one document on stdout. A huddle or adapter that prints
    # progress must not corrupt the pipe, so stdout is stderr while it runs.
    real_stdout = sys.stdout
    if getattr(args, "json", False):
        sys.stdout = sys.stderr
    try:
        result = kickoff_mod.kickoff(
            cfg, board, brief.strip(), roles, title=args.title or "", discuss=args.discuss
        )
    except KeyError as exc:
        _say(args, str(exc).strip("'"))
        return 2
    except ValueError as exc:
        _say(args, str(exc))
        return 2
    finally:
        sys.stdout = real_stdout
    group = result["group"]
    if getattr(args, "json", False):
        _print({"group": group, "package": result["package"], "path": result["path"],
                "minutes": result["minutes"], "problems": result["problems"],
                "discuss": result.get("discuss")}, as_json=True)
        return 0
    print(f"group {group['id']} (discussing) — {len(group['roles'])} role(s): "
          + ", ".join(group["roles"]))
    print(f"package: {result['path']}")
    print(f"minutes: {result['minutes']}")
    if result["problems"]:
        print("package still needs (a dispatch is refused while kickoff.require is on):")
        for problem in result["problems"]:
            print("  -", problem)
    print(f"next: fill the package file, then: tower dispatch <role> --group {group['id']} --due 90m")
    return 0


def cmd_group(args) -> int:
    """v3 §4: a task lives in one room; the room is closed when the work is done."""
    from . import groups as groups_mod

    cfg = _cfg(args)
    board = Board(cfg)
    if args.group_command == "list":
        rows = groups_mod.all_groups(cfg) if args.all else groups_mod.live(cfg)
        if getattr(args, "json", False):
            _print([g.to_dict() for g in rows], as_json=True)
            return 0
        if not rows:
            _say(args, "no groups — `tower kickoff` opens one, or dispatch with --group")
            return 0
        for group in rows:
            print(f"{group.id}  {group.status:<10} tasks={len(group.tasks):<2} {group.title[:60]}")
        return 0
    if args.group_command == "show":
        from . import kickoff

        group = groups_mod.load(cfg, args.group)
        package = kickoff.load_package(cfg, group.id)
        tasks = [board.load(task_id) for task_id in group.tasks]
        if getattr(args, "json", False):
            _print({"group": group.to_dict(), "package": package,
                    "package_draft": None if package is None else bool(package.get("draft")),
                    "tasks": [t.to_dict() for t in tasks]}, as_json=True)
            return 0
        print(f"{group.id}  {group.status}  {group.title}")
        for task in tasks:
            print(f"  {task.id}  {task.role:<12} {task.status:<12} due={task.due_at or '-'}")
        if package:
            print(f"package: {package.get('id')} (draft={package.get('draft')})")
        return 0
    try:
        group = groups_mod.close(cfg, args.group, args.reason or "closed by operator")
    except (OSError, ValueError) as exc:
        _say(args, f"cannot close {args.group}: {exc}")
        return 2
    if getattr(args, "json", False):
        _print(group.to_dict(), as_json=True)
        return 0
    print(f"group {group.id} closed — archived under {cfg.conversations_dir}")
    return 0


def _pool_file(cfg) -> Path:
    return cfg.state_dir / "dsh_pool.json"


def _read_pool(cfg) -> dict | None:
    """The pool record written by `tower bootstrap`; None when there is no usable file."""
    try:
        data = json.loads(_pool_file(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _pool_entry_id(entry) -> str:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        return str(entry.get("session") or entry.get("id") or "")
    return ""


def _pool_entry_title(entry) -> str:
    return str(entry.get("title") or "") if isinstance(entry, dict) else ""


def _claim_pooled_session(cfg, config_path: Path, role: str) -> str:
    """Move the first free pooled session to `role`; return its id or "".

    The record is the bootstrap-written `{"free": [...], "claimed": {role: ...}}`.
    Read-modify-write happens under the tower lock so two role adds cannot take
    the same id.
    """
    from .locks import tower_lock
    from .roles import set_session

    with tower_lock(cfg):
        record = _read_pool(cfg)
        free = (record or {}).get("free")
        claimed = (record or {}).get("claimed")
        if isinstance(claimed, dict) and role in claimed:
            session = _pool_entry_id(claimed[role])
            if session:
                set_session(config_path, role, session)
                return session
        if not isinstance(free, list):
            return ""
        while free:
            entry = free.pop(0)
            session = _pool_entry_id(entry)
            if not session:
                continue
            if not isinstance(claimed, dict):
                claimed = {}
            set_session(config_path, role, session)
            claimed[role] = entry if isinstance(entry, dict) else {"session": session}
            record["claimed"] = claimed
            _pool_file(cfg).write_text(
                json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            return session
    return ""


def _cmd_dsh_pool(cfg) -> int:
    record = _read_pool(cfg)
    if record is None:
        print("pool not initialised — run tower bootstrap with adapters.dsh.pool_size > 0")
        return 0
    print(f"pool: {_pool_file(cfg)}")
    free = record.get("free") if isinstance(record.get("free"), list) else []
    claimed = record.get("claimed") or {}
    rows = []
    for entry in free:
        rows.append(("free", _pool_entry_id(entry), _pool_entry_title(entry)))
    if isinstance(claimed, dict):
        for role, entry in claimed.items():
            rows.append(("claimed", _pool_entry_id(entry), str(role)))
    elif isinstance(claimed, list):
        for entry in claimed:
            role = entry.get("role") if isinstance(entry, dict) else ""
            rows.append(("claimed", _pool_entry_id(entry), str(role or "")))
    for state, session, detail in rows:
        print(f"  {state:<8} {session or '?':<42} {detail}".rstrip())
    if not rows:
        print("  (empty)")
    return 0


def cmd_dsh(args) -> int:
    """v3 §2: the sidebar is data, not a hand edit followed by a restart."""
    from . import sidebar

    cfg = _cfg(args)
    if args.dsh_command == "pool":
        record = _read_pool(cfg)
        if getattr(args, "json", False):
            _print(record if record is not None else {"initialised": False}, as_json=True)
            return 0
        return _cmd_dsh_pool(cfg)
    if args.dsh_command == "status":
        info = sidebar.status(cfg)
        if getattr(args, "json", False):
            _print(info, as_json=True)
            return 0
        print(f"registry: {info.get('registry')} ({'found' if info.get('registry_found') else 'MISSING'})")
        for row in info.get("roles", []):
            state = "registered" if row.get("registered") else (
                "no session id" if not row.get("wired") else "MISSING in sidebar"
            )
            print(f"  {str(row.get('role')):<14} {str(row.get('session') or '-'):<38} {state}")
        missing = info.get("missing") or [row.get("session") for row in info.get("roles", [])
                                           if row.get("wired") and not row.get("registered")]
        if any(missing):
            print("fix: tower dsh register --apply   # then restart DSH once")
        print(sidebar.restart_hint())
        return 0
    if args.dsh_command == "register":
        if args.apply and sidebar.register(cfg, apply=False).get("workspace_found"):
            path = config_file(cfg.workspace)
            sessions = (cfg.adapter_options.get("dsh") or {}).get("sessions") or {}
            claimed = [name for name, role in cfg.roles.items()
                       if role.adapter == "dsh" and not sessions.get(name)
                       and _claim_pooled_session(cfg, path, name)]
            if claimed:
                if not getattr(args, "json", False):
                    print("claimed pooled session — visible now, no restart needed")
                from .config import reload_config

                cfg = reload_config(cfg)
        info = sidebar.register(cfg, apply=bool(args.apply))
        if getattr(args, "json", False):
            _print(info, as_json=True)
            return 0 if info.get("workspace_found") else 3
        if not info.get("workspace_found"):
            print(info.get("error") or "no DSH workspace registry on this machine — open the workspace in DSH once")
            return 3
        print(f"registry: {info.get('registry')}")
        print(f"would add: {', '.join(info.get('added') or info.get('missing') or []) or '(nothing)'}")
        if not args.apply:
            print("dry run — add --apply to write it (a .bak-<ts> backup is kept)")
        else:
            print(f"written: {info.get('registry')}")
            print(sidebar.restart_hint())
        return 0
    print(sidebar.restart_hint())
    return 0


def cmd_relay(args) -> int:
    """Deliver a message to any DSH session (or `--to tower` = this inbox)."""
    from .adapters import get_adapter
    from .relay import send_relay

    cfg = _cfg(args)
    _announce_workspace(cfg)
    ensure_layout(cfg)
    board = Board(cfg)
    adapter_name = getattr(args, "adapter", "") or "dsh"
    options = dict(cfg.adapter_options.get(adapter_name) or {})
    adapter = get_adapter(adapter_name, options)
    from .relay import duration_seconds

    wait_file = str(getattr(args, "wait", "") or "")
    timeout_raw = str(getattr(args, "timeout", "") or "")
    timeout_s = duration_seconds(timeout_raw) if timeout_raw else int(getattr(args, "timeout_s", 300))
    if not ((getattr(args, "to", "") or getattr(args, "to_flag", "")).strip()):
        _say(args, 'missing target: tower relay <target> -m "..." (or --to <target>)')
        return 2
    try:
        entry = send_relay(
            cfg, board, adapter,
            to=(getattr(args, "to", "") or getattr(args, "to_flag", "")).strip(),
            message=args.message,
            sender=getattr(args, "from_", "") or "",
            reply=getattr(args, "reply", "") or "",
            await_receipt=getattr(args, "await_receipt", False) or bool(wait_file),
            timeout_s=timeout_s,
            wait_file=wait_file,
        )
    except ValueError as exc:
        _say(args, str(exc))
        return 2
    if args.json:
        _print(entry, as_json=True)
        return 0
    status = "delivered" if entry["delivered"] else "NOT delivered"
    print(f"relay {entry['id']} → {entry['to']} ({entry['resolution']}): {status}")
    if entry.get("watch"):
        print(f"awaiting receipt for {args.timeout_s}s — outcome lands in `tower inbox`")
    if not entry["delivered"]:
        print(entry.get("detail", ""))
        return 3
    return 0


def cmd_reflect(args) -> int:
    """Distil a finished task's rework history into a draft skill (pstack reflect)."""
    from .worker import reflect_skill_draft

    cfg = _cfg(args)
    board = Board(cfg)
    task = board.load(args.task)
    path = reflect_skill_draft(cfg, board, task)
    if path:
        print(f"draft skill written: {path}")
        print("review it, then move it to roles/<role>/skills/ and run `tower skill save`")
        return 0
    _say(args, "fewer than 2 rework rounds — nothing structural to distil yet")
    return 1


def cmd_unstick(args) -> int:
    """Free a task stuck in claimed/in_progress with no live worker (B3).

    The default re-queues it as pending so the next dispatch/worker pass owns it
    again; `--as dropped` closes it instead. Always recorded in the ledger.
    """
    from .board import STATUS_FAILED, STATUS_PENDING

    cfg = _cfg(args)
    board = Board(cfg)
    task = board.load(args.task)
    target = getattr(args, "as_", "pending")
    # "dropped" is a report *state*, not a task status: a stuck task closes as
    # failed (= gave up) so REPORT_STATES vocabulary stays intact.
    new_status = STATUS_FAILED if target == "dropped" else STATUS_PENDING
    board.transition(task, new_status,
                     note=f"unstuck from {task.status} by operator "
                          f"(no live worker心跳, {task.updated_at})")
    task.state = ""
    task.attention = None
    board.save(task)
    board.event("unstuck", task=task.id, frm=task.status, to=new_status)
    print(f"{task.id}: {task.status} -> {new_status}")
    return 0


def cmd_review(args) -> int:
    """Trigger one adversarial review pass over a task (default: automatic)."""
    from .worker import enqueue, ensure_worker

    cfg = _cfg(args)
    _announce_workspace(cfg)
    ensure_layout(cfg)
    board = Board(cfg)
    task = board.load(args.task)
    reviewer = ""
    for name in getattr(cfg, "review_roles", []) or []:
        if name in cfg.roles and name != task.role:
            reviewer = name
            break
    if not reviewer:
        _say(args, "no reviewer configured (review_roles) for this tower")
        return 2
    job = enqueue(cfg, "adversarial", task.id, payload={"reviewer": reviewer})
    spawned = bool(job.get("spawned"))
    board.event("review_queued", task=task.id, reviewer=reviewer, manual=True)
    from .worker import wait_for_worker, worker_status

    if not _ensure_consumer(cfg):
        _say(args, f"queued {job['id']} but NO worker is consuming this workspace — "
                   "run `tower worker`")
        return 1
    print(f"queued adversarial review {job['id']} — {reviewer} breaks {task.id}; "
          "verdict lands in `tower inbox`")
    return 0


def cmd_principles(args) -> int:
    """The work-discipline cards injected into every dispatch (pstack-derived)."""
    from .principles import ORDER, PRINCIPLES, show

    name = getattr(args, "name", "") or ""
    if not name:
        for item in ORDER:
            print(f"{item} — applies when {PRINCIPLES[item]['applies']}")
        print("\nfull card: tower principles <name>")
        return 0
    try:
        print(show(name))
        return 0
    except KeyError as exc:
        _say(args, str(exc.args[0]))
        return 2


def cmd_stats(args) -> int:
    """BI view: throughput, verified rate, lead time, per-role and supervision."""
    if getattr(args, "all", False):
        from . import registry

        data = registry.overview()
        if getattr(args, "json", False):
            _print(data, as_json=True)
            return 0
        totals = data["totals"]
        print(f"all projects · generated {data['generated_at']}")
        print(f"projects {totals['projects']}  bots {totals['bots']}  tasks {totals['tasks']}  "
              f"accepted {totals['accepted']}  open {totals['open']}  "
              f"needs you {totals['needs_you']}  overdue {totals['overdue']}"
              + (f"  broken {totals['broken']}" if totals["broken"] else ""))
        width = max((len(row["name"]) for row in data["projects"]), default=4)
        print("")
        print(f"{'project':<{width}}  bots  tasks  acc  open  need  late")
        for row in data["projects"]:
            if not row["ok"]:
                print(f"{row['name']:<{width}}  BROKEN: {row['error']}")
                continue
            print(f"{row['name']:<{width}}  {row['bots']:>4}  {row['tasks']:>5}  "
                  f"{row['accepted']:>3}  {row['open']:>4}  {row['needs_you']:>4}  {row['overdue']:>4}")
        return 0

    cfg = _cfg(args)
    board = Board(cfg)
    report = build_bi_report(cfg, board, days=args.days)
    if getattr(args, "json", False):
        _print(report, as_json=True)
        return 0
    print(render_bi_text(report))
    return 0


def _triage_dispatch(cfg, board, task, reasons: str, timeout_s: float | None = None):
    """Re-dispatch a rejected job with its own failure reasons attached.

    Thin wrapper over `triage.redispatch_with_reasons` (the shared path also used
    by the async worker). This takes cfg, so it does NOT match
    `triage.triage_task`'s 3-arg `dispatch_fn(board, task, reasons)` contract
    directly — the callers below bind cfg with a closure (the formal fix for the
    2026-11-08 exit-1 crash: a failed task on the board made the next dispatch
    die in auto-triage with "missing 1 required positional argument: reasons").

    `timeout_s` is the per-turn adapter budget used by `tower triage --retry`
    (B12): the interactive path never waits the role's full 30-minute timeout.
    """
    redispatch_with_reasons(cfg, board, task, reasons, timeout_s=timeout_s)


def _auto_triage(cfg, board, task):
    """Close the ordinary loop for one task: verify + accept, or rework, or escalate."""
    if not getattr(cfg, "auto_triage", True):
        return None
    return triage_task(cfg, board, task, dispatch_fn=(lambda b, t, r: _triage_dispatch(cfg, b, t, r)))


def cmd_triage(args) -> int:
    """The tower's own follow-up pass: verify, accept, retry — escalate only when stuck."""
    cfg = _cfg(args)
    board = Board(cfg)
    retry = bool(getattr(args, "retry", False))
    budget = float(getattr(args, "budget", 300) or 0)
    dispatch_fn = None
    if retry:
        # B12: re-dispatching is an explicit decision; a synchronous retry is
        # capped by --budget so one adapter turn cannot hang the lead for hours.
        dispatch_fn = (lambda b, t, r: _triage_dispatch(cfg, b, t, r, timeout_s=budget))
    result = run_triage(cfg, board, dispatch_fn=dispatch_fn)
    if getattr(args, "json", False):
        _print(result, as_json=True)
        return 0
    if not result["touched"]:
        print("nothing to triage — the queue is empty")
        return 0
    print(f"triaged {result['touched']} item(s): "
          + ", ".join(f"{k} {v}" for k, v in sorted(result["outcomes"].items())))
    for item in result["results"]:
        if item["outcome"] not in ("done", "waiting"):
            print(f"  {item['task']}  {item['outcome']}"
                  + (f"  round {item['round']}" if item.get("round") else ""))
    if result["needs_person"]:
        print(f"\nstill needs a person: {', '.join(result['needs_person'])}")
    else:
        print("\nnothing needs a person")
    return 0


def cmd_supervise(args) -> int:
    """Pull up every open task past its deadline, in its own session."""
    cfg = _cfg(args)
    _bind(cfg)
    ensure_layout(cfg)
    board = Board(cfg)
    result = supervise(cfg, board)
    if getattr(args, "json", False):
        _print(result, as_json=True)
        return 0
    if not result["touched"]:
        overdue = overdue_tasks(board, cfg)
        if not overdue:
            print("nothing overdue")
        return 0
    print(f"supervised {result['touched']} overdue task(s):")
    for r in result["results"]:
        print(f"  {r['task']}  {r['role']:<10} {r['outcome']:<18} nudges={r['nudges']}")
        if r.get("summary"):
            print(f"      {r['summary'][:160]}")
    return 0


def cmd_skill(args) -> int:
    """Save an accepted task as a reusable skill, or list what a role knows."""
    cfg = _cfg(args)
    _bind(cfg)
    board = Board(cfg)
    if args.skill_command == "save":
        try:
            info = save_skill(cfg, board, args.task)
        except (KeyError, ValueError) as exc:
            _say(args, str(exc))
            return 2
        if getattr(args, "json", False):
            _print(info, as_json=True)
            return 0
        print(f"skill saved: {info['path']}")
        for line in info["index_lines"]:
            print(f"  {line}")
        return 0
    if args.skill_command in ("search", "show", "patch", "stats"):
        from .skills import library_entries, patch as patch_skill, rebuild_library_index
        from .skills import resolve as resolve_skill, search as search_skills, stats as skill_stats

        if args.skill_command == "search":
            query = " ".join(args.query or [])
            rows = search_skills(cfg, query, limit=args.limit)
            if getattr(args, "json", False):
                _print(rows, as_json=True)
                return 0
            if not rows:
                _say(args, f"no skill matched {query!r} — the library has "
                           f"{len(library_entries(cfg))} entries")
                return 0
            for row in rows:
                print(f"{row['id']:<40} v{row['version']}  {row['title']}")
                if row["summary"]:
                    print(f"    {row['summary'][:160]}")
            return 0
        if args.skill_command == "show":
            try:
                entry = resolve_skill(cfg, args.name)
            except KeyError as exc:
                _say(args, str(exc).strip("'"))
                return 2
            if getattr(args, "json", False):
                _print(entry, as_json=True)
                return 0
            print(entry["body"].strip() or f"(empty) {entry['path']}")
            return 0
        if args.skill_command == "patch":
            try:
                body = Path(args.body_file).read_text(encoding="utf-8")
            except OSError as exc:
                _say(args, f"cannot read {args.body_file!r}: {exc}")
                return 2
            try:
                info = patch_skill(cfg, args.name, body, note=args.note, by=args.by)
            except KeyError as exc:
                _say(args, str(exc).strip("'"))
                return 2
            rebuild_library_index(cfg)
            if getattr(args, "json", False):
                _print(info, as_json=True)
                return 0
            print(f"skill {info['id']} bumped v{info['previous']} -> v{info['version']}: {info['path']}")
            return 0
        rows = skill_stats(cfg)
        if getattr(args, "json", False):
            _print(rows, as_json=True)
            return 0
        if not rows:
            _say(args, "no skills yet — accept a job then `tower skill save <task>`")
            return 0
        for row in rows:
            print(f"{row['role']:<14} skills={row.get('skills', 0)}  "
                  f"reused={row.get('reused', 0)}  v-sum={row.get('versions', 0)}")
        return 0
    # list
    roles = list(cfg.roles) if not getattr(args, "role", "") else [args.role]
    for role in roles:
        lines = skill_index_lines(cfg, role)
        if not lines:
            continue
        print(f"{role}:")
        for line in lines:
            print(f"  {line}")
    if not any(skill_index_lines(cfg, r) for r in roles):
        _say(args, "no skills yet — finish a job, accept it, then: "
                   "tower skill save <task>")
    return 0


def cmd_onboard(args) -> int:
    """Interview the operator (or read notes.md) and grow the team."""
    cfg = _cfg(args)
    path = config_file(cfg.workspace)
    try:
        result = run_onboard(
            path,
            notes_path=Path(args.source) if getattr(args, "source", "") else None,
            adapter=args.adapter or "dsh",
            force=getattr(args, "force", False),
        )
    except (KeyError, ValueError) as exc:
        _say(args, str(exc))
        return 2
    if getattr(args, "json", False):
        _print(result, as_json=True)
        return 0
    print(f"team grown: {', '.join(result['roles'])}")
    print(f"plan: {result['plan']}")
    print("next: tower role list   # then wire sessions: tower bootstrap")
    return 0


def _age_minutes(ts: str) -> float:
    from datetime import datetime

    try:
        parsed = datetime.strptime((ts or "").strip(), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return 0.0
    return max(0.0, (datetime.now(parsed.tzinfo) - parsed).total_seconds() / 60)


def _adapter_reachable(base_url: str, timeout: float = 1.0) -> bool:
    """Is anything listening where tower.toml says the harness lives?

    The desktop app picks a new port every restart; a stale `base_url` turns every
    dispatch into `connection refused` while the task board still looks busy. A
    plain TCP probe is enough to say "reachable / DOWN" in `tower status`.
    """
    from urllib.parse import urlparse
    import socket

    parsed = urlparse(str(base_url or "").strip())
    if not parsed.hostname:
        return False
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((parsed.hostname, port), timeout=timeout):
            return True
    except OSError:
        return False


def cmd_status(args) -> int:
    cfg = _cfg(args)
    board = Board(cfg)
    tasks = board.all()
    if args.json:
        _print([t.to_dict() for t in tasks], as_json=True)
        return 0
    # B6 (2026-11-23): the board said "in_progress" for an hour after the harness
    # port moved and the worker died with it. Say the adapter state up front.
    base_url = str((cfg.adapter_options.get("dsh") or {}).get("base_url") or "").strip()
    if base_url:
        if _adapter_reachable(base_url):
            print(f"adapter dsh {base_url}: reachable")
        else:
            print(f"adapter dsh {base_url}: DOWN — nothing is listening; the desktop "
                  f"app changes port on restart, update adapters.dsh.base_url (tower doctor)")
    from .worker import worker_status

    live_worker = worker_status(cfg)
    if live_worker.get("current_job"):
        print(f"worker: job {live_worker['current_job']} ({live_worker['current_kind']}) "
              f"started {round(live_worker['current_age_minutes'] or 0)}m ago")
    if not tasks:
        print("no tasks yet")
        return 0
    reviews_dir = cfg.state_dir / "reviews"
    for rep_path in sorted(reviews_dir.glob("*.json")):
        try:
            rep = json.loads(rep_path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        print(f"reviewer {rep.get('reviewer')}: score={rep.get('score')} "
              f"(reviewed={rep.get('reviewed')}, proved={rep.get('proved')}, "
              f"dropped={rep.get('dropped')}, out_of_scope={rep.get('out_of_scope')})")
    width = max(len(t.id) for t in tasks)
    for t in tasks:
        state = f"{t.state}/{t.status}" if t.state else t.status
        due = due_human(t)
        flag = " ⚠" if t.overdue else ""
        if t.mode == "async":
            flag += " a"
        if (t.review or {}).get("verdict") == "pending":
            flag += " ⧗review"
        elif (t.review or {}).get("verdict"):
            flag += f" ✓{t.review['verdict']}"
        # B3: a claimed/in_progress task with no movement for staleness_minutes
        # is probably orphaned (dead worker) — surface it, then `tower unstick`.
        if t.status in ("claimed", "in_progress"):
            age_min = _age_minutes(t.updated_at)
            if age_min >= getattr(cfg, "staleness_minutes", 30):
                flag += " ⧗stale"
        print(f"{t.id:<{width}}  {t.role:<10} {state:<18} rounds={t.round} {due:<14}{flag} {t.brief[:60]}")
    from .worker import backlog_warning

    warning = backlog_warning(cfg)
    if warning:
        print("\n" + warning)
    return 0


def cmd_show(args) -> int:
    cfg = _cfg(args)
    board = Board(cfg)
    task = board.load(args.task)
    _print(task.to_dict(), as_json=True)
    return 0


def cmd_log(args) -> int:
    cfg = _cfg(args)
    if not cfg.ledger_path.exists():
        print("no ledger yet")
        return 0
    lines = cfg.ledger_path.read_text(encoding="utf-8").splitlines()
    for line in lines[-args.tail :]:
        print(line)
    return 0


def cmd_demo(args) -> int:
    """End-to-end offline demo: dispatch -> report -> verify -> accept."""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cmd_init(argparse.Namespace(path=str(root), force=True))
        cfg = load_config(root)
        board = Board(cfg)
        task = board.create("backend", "Produce a placeholder artifact pipeline.")
        task = dispatch(cfg, board, task)
        print(f"[1] dispatched {task.id} -> {task.status}")
        v = verify_report(cfg, task)
        print(f"[2] verify: {'PASS' if v.ok else 'FAIL'} {v.problems or ''}")
        board.transition(task, STATUS_ACCEPTED, note="demo accept", verification=v.as_dict())
        print(f"[3] accepted {task.id}")
        print("[4] ledger lines:", len(cfg.ledger_path.read_text(encoding='utf-8').splitlines()))
    return 0


SHELL_BUILTINS = {
    "echo", "cd", "true", "false", ":", "dir", "copy", "type", "set",
    "rem", "exit", "if", "for", "cat", "printf",
}


def _command_available(command: str) -> bool:
    """Whether a verify command can actually run on this machine."""
    import shutil

    token = command.strip().split()[0].strip(chr(34) + chr(39)) if command.strip() else ""
    if not token or token in SHELL_BUILTINS:
        return True
    if "/" in token or chr(92) in token:
        return Path(token).exists()
    return shutil.which(token) is not None


def _dsh_preflight(cfg) -> list[str]:
    """Probe each configured dsh endpoint once: reachable? authorized? sessions pinned?

    A tower config can look flawless and still point at a closed port or a stale
    secret. Without a live probe the first symptom is a dispatch that "does not
    fail" until the wait_s timeout, which reads like a tower bug.
    Cheap: one `session/list` per distinct base_url.
    """
    problems: list[str] = []
    by_base: dict[str, dict] = {}
    for name, role in cfg.roles.items():
        if role.adapter != "dsh":
            continue
        opts = dict(cfg.adapter_options.get("dsh") or {})
        base = str(opts.get("base_url") or "").strip()
        if not base:
            problems.append(f"role {name}: dsh adapter has no base_url")
            continue
        by_base.setdefault(base, opts)

    for base, opts in by_base.items():
        try:
            from .adapters import get_adapter

            adapter = get_adapter("dsh", opts)
            reply = adapter.rpc("session/list", {"_request": {}}, timeout=15)
        except Exception as exc:  # pragma: no cover - network dependent
            problems.append(
                f"dsh adapter {base} unreachable or unauthorized: {exc} — check base_url "
                "(the desktop port changes on every restart) and secret"
            )
            continue
        try:
            value = adapter._result_value(reply)
        except Exception:  # noqa: BLE001 - doctor reports, never crashes
            value = None
        items = (value or {}).get("items") if isinstance(value, dict) else None
        known = {str(i.get("sessionId")) for i in (items or []) if isinstance(i, dict)}
        if not known:
            # Some desktop hosts answer session/list with no rows; the on-disk
            # projection cache still resolves titles. Absence here is not proof.
            continue
        for role_name, sid in (opts.get("sessions") or {}).items():
            if sid and str(sid) not in known:
                problems.append(
                    f"role {role_name}: pinned session {sid} is not on {base} "
                    "— dispatch would create a duplicate session"
                )
    return problems


def cmd_doctor(args) -> int:
    cfg = _cfg(args)
    problems = []
    warnings = []
    notes = []
    for command in cfg.verify_commands:
        if not _command_available(command):
            problems.append(
                "verify command %r: %r is not on PATH" % (command, command.strip().split(" ")[0])
            )
    # B5 (2026-11-23): `echo ok` is not a gate. Say it once, in doctor, where the
    # tower is configured — not only at accept time when the work is already done.
    from .bootstrap import BUILTINS as _builtins, command_available as _available

    real_checks = [c for c in (cfg.verify_commands or [])
                   if _available(c) and c.strip().split(" ")[0].strip("\"'") not in _builtins]
    if not real_checks:
        warnings.append(
            "no real verification: verify_commands is empty or only builtins "
            "(echo/test/…) — `tower accept` verifies structure only. Add a command "
            "that fails when the work is wrong.")
    # 2026-11-10: a queue nobody consumes must be a doctor PROBLEM, not silence
    from .worker import worker_status

    status = worker_status(cfg)
    if status["pending"] and not status["alive"]:
        problems.append(
            f"{status['pending']} queued job(s) but NO worker alive for this workspace "
            f"(oldest {status['oldest_pending_minutes']} min) — run `tower worker`")
    # B3 (2026-11-22): a running task whose worker is gone is a zombie — say so.
    if not status["alive"]:
        from .board import age_seconds

        board = Board(cfg)
        for task in board.all():
            if task.status not in ("claimed", "in_progress"):
                continue
            age = age_seconds(task.updated_at)
            role = cfg.roles.get(task.role)
            budget = role.timeout_s if role else 1800
            if age is not None and age > budget:
                problems.append(
                    f"task {task.id} ({task.role}) has been {task.status} for "
                    f"{age / 60:.0f} min with NO worker alive — it will be adopted "
                    "to rework on the next `tower worker` start")
    # playbook point 2: few, well-trained bots — size and overlap are smell.
    from .janitor import find_zombies

    zombies = find_zombies(cfg)
    if zombies:
        problems.append(f"{len(zombies)} zombie tasks (run tower janitor)")
    if len(cfg.roles) > 5:
        warnings.append(
            f"{len(cfg.roles)} roles — a few well-trained bots beat a crowd; consider merging"
        )
    seen: dict[str, str] = {}
    for name, role in sorted(cfg.roles.items()):
        for scope in role.write_scopes:
            if scope in seen:
                warnings.append(
                    f"roles {seen[scope]!r} and {name!r} both write {scope!r} — split the scope "
                    "or merge the roles"
                )
            else:
                seen[scope] = name
    # playbook point 4: credentials belong to the role, not the global environment.
    for name, role in cfg.roles.items():
        if role.env and not (cfg.role_dir(name) / ".env").exists():
            warnings.append(
                f"role {name}: carries env vars but has no roles/{name}/.env — credentials "
                "resolve from the global environment; give the role its own .env"
            )
    # the aim check: a plugin update must not leave the tools pointed at another tower
    try:
        from . import registry

        configured = Path(cfg.workspace).resolve()
        bound = registry.read_binding()
        if bound and Path(bound["path"]).resolve() != configured:
            warnings.append(
                f"aim: this workspace is {configured} but this machine last used "
                f"{bound['path']} ({bound.get('recorded_at', 'unknown time')}) — "
                "check which tower you mean before dispatching, or `tower projects use`"
            )
        elif bound is None:
            notes.append(
                "aim: no bound tower recorded yet — the first dispatch will bind this one "
                "(expected after `projects use`; not a configuration error)"
            )
    except Exception:
        pass
    for name, role in cfg.roles.items():
        if role.adapter not in ("mock", "cli", "dsh", "openai"):
            problems.append(f"role {name}: unknown adapter {role.adapter}")
        opts = cfg.adapter_options.get(role.adapter) or {}
        if role.adapter == "cli" and not opts.get("command"):
            problems.append(f"role {name}: cli adapter has no command")
        if role.adapter == "openai" and not (opts.get("api_key") or os.environ.get(opts.get("api_key_env", "OPENAI_API_KEY"))):
            problems.append(f"role {name}: openai adapter has no API key in env")
        if role.adapter == "dsh" and not (opts.get("sessions") or {}).get(name):
            problems.append(f"role {name}: dsh adapter has no session id")
    # Live preflight: a config can look perfect and still point at a dead port
    # or a stale secret. Without this the first symptom is a dispatch that sits
    # there "not failing" until the wait_s timeout. (observed 2026-11: doctor
    # said "problems: none" with base_url on a closed port.)
    for line in _dsh_preflight(cfg):
        problems.append(line)
    if cfg.roles and cfg.notify_kind == "inbox" and not cfg.notify_session:
        warnings.append(
            "settlements only go to .tower/inbox — the secretary is never told; "
            "set [notify] kind = lead_session and session = <your session id> "
            "(tower inbox is pull-only)"
        )
    for reviewer in cfg.review_roles:
        if reviewer not in cfg.roles:
            warnings.append(
                "adversarial review never runs: review role %r is not a role here — "
                "add it or set review_roles" % reviewer
            )
    print("workspace:", cfg.workspace)
    print("roles:", ", ".join(sorted(cfg.roles)))
    for note in notes:
        print("info:", note)
    for warning in warnings:
        print("warning:", warning)
    print("problems:", problems or "none")
    return 0 if not problems else 1


def cmd_role_list(args) -> int:
    cfg = _cfg(args)
    rows = list_roles(cfg)
    if getattr(args, "json", False):
        _print(rows, as_json=True)
        return 0
    if not rows:
        _say(args, 'no roles yet — add one: tower role add <name> --description "..."')
        return 0
    if getattr(args, "tree", False):
        from . import org, sidebar

        board_state = {row["role"]: row for row in sidebar.status(cfg).get("roles", [])}
        org_rows = org.tree(cfg)
        if not any(entry.get("members") for entry in org_rows):
            print("flat tower (no leader/report_to set) — add `leader: true` + `report_to: <role>` to layer it")

        rendered: set[str] = set()

        def render(entry, depth: int) -> None:
            role = str(entry.get("role"))
            if role in rendered:
                return
            rendered.add(role)
            reg = board_state.get(role, {})
            side = "sidebar:ok" if reg.get("registered") else "sidebar:MISSING"
            mark = "●" if entry.get("leader") else ("◆" if entry.get("secretary") else "·")
            print(f"{'  ' * depth}{mark} {role}  {side}")
            for member in entry.get("members") or []:
                render(member, depth + 1)

        for entry in org_rows:
            render(entry, 0)
        return 0
    width = max(len(row["name"]) for row in rows)
    for row in rows:
        scope = ", ".join(row["write_scopes"]) or "-"
        session = row["session_id"] or "NO session id"
        print(f"{row['name']:<{width}}  {row['adapter']:<6} rounds={row['max_rounds']}  scope={scope}  {session}")
        if row["description"]:
            print(f"    {row['description']}")
    return 0


def cmd_role_add(args) -> int:
    cfg = _cfg(args)
    path = config_file(cfg.workspace)
    if getattr(args, "guided", False) or getattr(args, "template", ""):
        return _guided_role_add(cfg, path, args)
    charter = Path(args.charter).read_text(encoding="utf-8") if args.charter else ""
    try:
        info = add_role(
            path,
            args.name,
            description=args.description,
            adapter=args.adapter,
            write_scopes=args.scope,
            max_rounds=args.max_rounds,
            timeout_s=args.timeout,
            session_id=args.session,
            charter=charter,
            force=args.force,
        )
    except (ValueError, FileNotFoundError) as exc:
        _say(args, f"error: {exc}")
        return 2
    claimed = ""
    if not info["session_id"] and info["adapter"] == "dsh":
        claimed = _claim_pooled_session(cfg, path, info["name"])
        if claimed:
            info["session_id"] = claimed
    if getattr(args, "json", False):
        _print(info, as_json=True)
        return 0
    verb = "replaced" if info["replaced"] else "added"
    scopes = ", ".join(info["write_scopes"]) or "-"
    print(f"role {info['name']} {verb} (adapter={info['adapter']}, scope={scopes})")
    print(f"charter: {info['charter']}")
    if info["session_id"]:
        print(f"session wired: {info['session_id']}")
    if claimed:
        print("claimed pooled session — visible now, no restart needed")
    # B8 (2026-11-23): a bot is four pieces. Missing sessions/role_titles used to
    # fail silently — dispatch ran, the turn never started, the task sat "running"
    # for hours. Print the checklist instead of a single "next:" hint.
    from .config import reload_config

    cfg = reload_config(cfg)
    options = cfg.adapter_options.get("dsh") or {}
    wired = bool((options.get("sessions") or {}).get(info["name"]))
    titled = bool((options.get("role_titles") or {}).get(info["name"]))
    print("checklist (a missing piece shows up as a dispatch that never starts):")
    print(f"  [x] roles.{info['name']} in tower.toml")
    print(f"  [{'x' if wired else ' '}] adapters.dsh.sessions.{info['name']}   # tower bootstrap, or --session <id>")
    print(f"  [{'x' if titled else ' '}] adapters.dsh.role_titles.{info['name']}   # the name the bot shows in the sidebar")
    print(f"  [x] {info['charter']}")
    if not (wired and titled):
        print("next: tower bootstrap   # wires every role's session + title in one run")
    return 0


def _guided_role_add(cfg, path, args) -> int:
    """v3 §1/§2: one question ("what is this project?") builds the whole team."""
    from . import sidebar, templates
    from .config import reload_config

    pack_name = args.template or "b2b-site"
    try:
        specs = templates.roles_for(pack_name)
    except KeyError:
        _say(args, f"unknown template {pack_name!r} — one of: {templates.describe()}")
        return 2
    if getattr(args, "guided", False) and not getattr(args, "json", False):
        print(f"building the {pack_name!r} team: " + ", ".join(s["name"] for s in specs))
        print("(non-interactive: pass --template <pack> to choose another shape)")
    made = []
    claimed_any = False
    for spec in specs:
        charter = templates.charter(spec, cfg.workspace)
        try:
            info = add_role(
                path,
                str(spec["name"]),
                description=str(spec.get("description") or ""),
                adapter=str(spec.get("adapter") or "dsh"),
                write_scopes=list(spec.get("write_scopes") or []),
                report_to=str(spec.get("report_to") or ""),
                leader=bool(spec.get("leader")),
                secretary=bool(spec.get("secretary")),
                charter=charter,
                force=bool(getattr(args, "force", False)),
            )
        except (ValueError, FileNotFoundError) as exc:
            _say(args, f"{spec['name']}: {exc} (pass --force to replace)")
            continue
        if not info["session_id"] and info["adapter"] == "dsh":
            claimed = _claim_pooled_session(cfg, path, str(spec["name"]))
            if claimed:
                info["session_id"] = claimed
                claimed_any = True
        made.append(info)

    cfg = reload_config(cfg)
    side = sidebar.register(cfg, apply=False)
    rows = sidebar.status(cfg).get("roles", [])
    registered = sum(1 for row in rows if row.get("registered"))
    if getattr(args, "json", False):
        _print({"template": pack_name, "roles": made, "sidebar": side}, as_json=True)
        return 0
    for info in made:
        print(f"added {info['name']:<12} scope={', '.join(info['write_scopes']) or '-'}")
    if claimed_any:
        print("claimed pooled session — visible now, no restart needed")
    if not sidebar.role_sessions(cfg):
        print("sidebar: 0 wired — run `tower bootstrap` to create sessions; "
              "the sidebar only shows roles that have one")
    else:
        missing = side.get("missing") or []
        print(f"sidebar: {registered} registered, {len(missing)} missing")
        if missing:
            print("  missing: " + ", ".join(str(m) for m in missing))
            print("  fix: tower dsh register --apply")
    if not (claimed_any and registered and not (side.get("missing") or [])):
        print(sidebar.restart_hint())
    print("next: tower bootstrap   # session ids + titles for every role in one run")
    print("      tower dsh status  # confirm each role is visible in the sidebar")
    return 0


def cmd_role_remove(args) -> int:
    cfg = _cfg(args)
    path = config_file(cfg.workspace)
    try:
        info = remove_role(path, args.name, purge=args.purge)
    except (ValueError, FileNotFoundError) as exc:
        _say(args, f"error: {exc}")
        return 2
    if getattr(args, "json", False):
        _print(info, as_json=True)
        return 0
    suffix = f" (roles/{info['name']}/ deleted)" if info["purged"] else " (charter kept; --purge deletes it)"
    print(f"role {info['name']} removed{suffix}")
    return 0


def cmd_bootstrap(args) -> int:
    from .bootstrap import run_bootstrap

    cfg = _cfg(args)
    path = config_file(cfg.workspace)
    try:
        summary = run_bootstrap(
            path,
            base_url=args.base_url or "",
            secret=args.secret or "",
            pin=not args.no_pin,
            smoke_role=args.smoke or "",
            delete=args.delete_session or "",
            workspace=cfg.workspace,
        )
    except (ValueError, FileNotFoundError) as exc:
        _say(args, f"error: {exc}")
        return 2
    if getattr(args, "json", False):
        _print(summary, as_json=True)
        return 1 if summary.get("error") else 0
    print("config: " + summary["config"])
    for step in summary["steps"]:
        print("  " + json.dumps(step, ensure_ascii=False))
    for row in summary.get("roles", []):
        print("  %-16s %-44s %s" % (row["role"], row["session_id"] or "(unresolved)", row["resolution"]))
    if summary.get("smoke"):
        print("smoke: exit=%s" % summary["smoke"]["exit_code"])
        print(summary["smoke"]["text"])
    if summary.get("error"):
        _say(args, "error: " + summary["error"])
        return 1
    return 0


def cmd_plugin_install(args) -> int:
    from .plugin_install import install

    try:
        summary = install(profile=args.profile, source=args.source or None, dry_run=args.dry_run)
    except (FileNotFoundError, ValueError, OSError) as exc:
        _say(args, f"error: {exc}")
        return 2
    if getattr(args, "json", False):
        _print(summary, as_json=True)
        return 0
    print("profile  : " + summary["profile"])
    version = summary["version"]
    if summary.get("previous_version"):
        version += " (was %s)" % summary["previous_version"]
    print("version  : " + version)
    print("bundles  : " + ("added" if summary["bundle_added"] else "already registered"))
    if summary.get("dry_run"):
        print("dry run  : nothing written")
        return 0
    print("installed: " + summary["installed_to"])
    print("next     : restart the DSH desktop app — the tower_* tools appear in new sessions")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tower", description="Dispatch tasks to role agents and verify their reports.")
    p.add_argument("--version", action="version", version=f"agent-control-tower {__version__}")
    p.add_argument("--workspace", dest="global_workspace", default=None,
                   help="tower workspace (defaults to cwd and walks up)")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="create a tower in a directory")
    s.add_argument("path", nargs="?")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("dispatch", help="create + run a task for one role")
    s.add_argument("role")
    s.add_argument("brief", nargs="?")
    s.add_argument("--batch", default="")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--json", action="store_true")
    s.add_argument("--key", default="", help="idempotency key: the same key never creates a second task")
    s.add_argument("--requester", default="", help="who asked for this work (recorded in the mandate)")
    s.add_argument("--strength", default="", choices=["", "explicit", "inferred"],
                   help="explicit (a person asked) or inferred (a rule allowed it)")
    s.add_argument("--restate", action="store_true",
                   help="ask the role to restate the brief first; no work runs until `tower restate ok`")
    s.add_argument("--no-auto", action="store_true",
                   help="do not auto-triage (leave the report for a human to accept)")
    s.add_argument("--async", dest="async_", action="store_true",
                   help="queue the task and return its id in under a second; a tower worker "
                        "runs the adapter and the settlement lands in `tower inbox`")
    s.add_argument("--brief-file", action="append", default=[], metavar="PATH",
                   help="read the brief from a file; repeat it to submit several briefs to "
                        "the same role in parallel (async by construction)")
    s.add_argument("--parallel", action="store_true",
                   help="submit without waiting: queue the work and return the task ids "
                        "(same as --async; with several briefs they all run in parallel)")
    s.add_argument("--notify", default="", metavar="KIND",
                   help="where the settlement notice goes: 'inbox' (default) or 'session:<id>' "
                        "to also push one message to the lead's DSH session")
    s.add_argument("--due", default="",
                   help="deadline: 90m / 2h / 3d or '2026-11-09 18:00'; defaults to [deadline].default (4h); "
                        "a silent overrun is chased through the lane leader")
    s.add_argument("--group", default="", metavar="G-0001",
                   help="join the group the kickoff opened; without it one is opened per task")
    s.set_defaults(func=cmd_dispatch)

    s = sub.add_parser("say", help="relay one bot-to-bot message; both halves are filed")
    s.add_argument("sender")
    s.add_argument("to")
    s.add_argument("message", nargs="?")
    s.add_argument("--task", default="", help="link the exchange to a task id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_say)

    s = sub.add_parser("huddle", help="put up to six roles in one room for a bounded discussion")
    s.add_argument("roles", nargs="+")
    s.add_argument("--topic", default="")
    s.add_argument("--rounds", type=int, default=2, choices=[1, 2])
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_huddle)

    s = sub.add_parser("supervise", help="chase every open task past its deadline")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_supervise)

    s = sub.add_parser("review", help="trigger one adversarial review pass over a task")
    s.add_argument("task", help="task id, e.g. T-0001")
    s.set_defaults(func=cmd_review)
    s = sub.add_parser("unstick", help="free a task stuck in claimed/in_progress (B3)")
    s.add_argument("task", help="task id, e.g. T-0001")
    s.add_argument("--as", dest="as_", choices=["pending", "dropped"], default="pending",
                   help="re-queue as pending (default) or close as dropped")
    s.set_defaults(func=cmd_unstick)
    s = sub.add_parser("reflect", help="distil a task's rework history into a draft skill")
    s.add_argument("task", help="task id, e.g. T-0001")
    s.set_defaults(func=cmd_reflect)

    s = sub.add_parser("principles", help="the work-discipline cards every dispatch follows")
    s.add_argument("name", nargs="?", default="", help="show one full card (default: list)")
    s.set_defaults(func=cmd_principles)

    s = sub.add_parser("worker", help="run the async queue worker (dispatch --async / review)")
    s.add_argument("--once", action="store_true", help="drain the current queue and exit")
    s.add_argument("--status", action="store_true",
                   help="print the queue consumer state for this workspace and exit")
    s.add_argument("--force", action="store_true",
                   help="B3: exit immediately even with jobs in flight (they are adopted on next start)")
    s.add_argument("--concurrency", type=int, default=0,
                   help="pool size for this run (overrides `workers`; default: workers, else 4)")
    s.set_defaults(func=cmd_worker)
    s = sub.add_parser("deploy", help="deploy guard: check/pull/init/done a server file")
    s.add_argument("action", choices=["check", "pull", "init", "done", "status"])
    s.add_argument("local", nargs="?", default="", help="local working-copy path")
    s.add_argument("--remote", default="", help="remote path (as the fetch command expects)")
    s.add_argument("--fetch-cmd", default="",
                   help="command that prints the remote file to stdout; overrides deploy.fetch")
    s.add_argument("--role", default="", help="also append the receipt to roles/<role>/DEPLOY-SYNC.md")
    s.add_argument("--note", default="")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_deploy)

    s = sub.add_parser("ctx", help="context pressure per configured session (50 percent or more = compact now)")
    s.set_defaults(func=cmd_ctx)

    s = sub.add_parser("queue", help="inspect or purge one role session's queued turns")
    qs = s.add_subparsers(dest="queue_action")
    ql = qs.add_parser("list", help="show queued turns with their kind and a summary")
    ql.add_argument("role", nargs="?", default="", help="role name (session pinned in tower.toml)")
    ql.add_argument("--session", default="", help="raw session id (overrides the role)")
    ql.add_argument("--json", action="store_true")
    ql.set_defaults(func=cmd_queue)
    qp = qs.add_parser("purge", help="remove queued turns; prints queue before/after and exits 1 on refusal")
    qp.add_argument("role", nargs="?", default="", help="role name (session pinned in tower.toml)")
    qp.add_argument("--session", default="", help="raw session id (overrides the role)")
    qp.add_argument("--only", default="all", choices=["all", "peer", "notice"],
                    help="which turns to remove (default all)")
    qp.add_argument("--max", type=int, default=0, help="stop after this many removals (0 = no cap)")
    qp.add_argument("--json", action="store_true")
    qp.set_defaults(func=cmd_queue)
    s.set_defaults(func=cmd_queue, role="", session="", only="all", max=0, json=False)

    s = sub.add_parser("notify", help="verify settlements reach the secretary")
    ns = s.add_subparsers(dest="notify_action")
    nt = ns.add_parser("test", help="push one message to the resolved notify target")
    nt.add_argument("--json", action="store_true")
    nt.set_defaults(func=cmd_notify)

    s = sub.add_parser("kickoff", help="agree on plan/scope/acceptance before any dispatch (opens a group)")
    s.add_argument("brief", nargs="?")
    s.add_argument("--brief-file", default="", metavar="PATH")
    s.add_argument("--role", action="append", default=[], help="role in the discussion (repeatable)")
    s.add_argument("--title", default="")
    s.add_argument("--discuss", action="store_true", help="also run one huddle round and file the minutes")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_kickoff)

    s = sub.add_parser("group", help="one task = one room: list, show or close groups")
    gs = s.add_subparsers(dest="group_command", required=True)
    gp = gs.add_parser("list", help="open groups (--all includes the closed ones)")
    gp.add_argument("--all", action="store_true")
    gp.add_argument("--json", action="store_true")
    gp.set_defaults(func=cmd_group)
    gp = gs.add_parser("show", help="one group, its package and its tasks")
    gp.add_argument("group")
    gp.add_argument("--json", action="store_true")
    gp.set_defaults(func=cmd_group)
    gp = gs.add_parser("close", help="close and archive a group")
    gp.add_argument("group")
    gp.add_argument("--reason", default="")
    gp.add_argument("--json", action="store_true")
    gp.set_defaults(func=cmd_group)

    s = sub.add_parser("dsh", help="the desktop sidebar: is each bot visible, register it, what to restart")
    ds = s.add_subparsers(dest="dsh_command", required=True)
    dp = ds.add_parser("status", help="per role: registered in the sidebar or missing")
    dp.add_argument("--json", action="store_true")
    dp.set_defaults(func=cmd_dsh)
    dp = ds.add_parser("pool", help="sessions bootstrap pre-registered, free or claimed by a role")
    dp.add_argument("pool_command", nargs="?", default="list", choices=["list"])
    dp.add_argument("--json", action="store_true")
    dp.set_defaults(func=cmd_dsh)
    dp = ds.add_parser("register", help="write the missing sessions into the DSH workspace registry")
    dp.add_argument("--apply", action="store_true", help="write it (a backup is kept)")
    dp.add_argument("--json", action="store_true")
    dp.set_defaults(func=cmd_dsh)

    s = sub.add_parser("relay", help="deliver a message to any DSH session (or --to tower)")
    s.add_argument("to", nargs="?", default="",
                   help="target: session id, unique title substring, or the alias 'tower'")
    s.add_argument("--to", dest="to_flag", default="",
                   help="same as the positional target (the contract used to say --to)")
    s.add_argument("-m", "--message", required=True, help="the message text")
    s.add_argument("--from", dest="from_", default="", help="label the sender (default: the tower name)")
    s.add_argument("--reply", default="", help="mark this as the answer to relay <id>")
    s.add_argument("--adapter", default="", help="adapter used for delivery (default: dsh)")
    s.add_argument("--await-receipt", action="store_true",
                   help="watch for a reply carrying the relay id; outcome lands in `tower inbox`")
    s.add_argument("--wait", default="", metavar="REPLY_FILE",
                   help="watch this file instead: the receipt is its content once it appears")
    s.add_argument("--timeout", default="", metavar="DURATION",
                   help="watch budget like 45m / 2h / 90s (default 300s)")
    s.add_argument("--timeout-s", type=int, default=300, help="receipt watch budget in seconds (default 300)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_relay)

    s = sub.add_parser("triage", help="the tower's own follow-up pass: verify, accept, retry, escalate")
    s.add_argument("--retry", action="store_true",
                   help="B12: also re-dispatch rejected tasks (default: verify/accept only)")
    s.add_argument("--budget", type=float, default=300,
                   help="per-task adapter budget in seconds for --retry (default 300)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_triage)

    s = sub.add_parser("stats", help="business view: throughput, verified rate, lead time, roles")
    s.add_argument("--days", type=int, default=14, help="throughput window in days (default 14)")
    s.add_argument("--all", action="store_true", help="aggregate every registered project")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_stats)

    s = sub.add_parser("projects", help="many towers, one switcher: list, scan, add, forget, use")
    ps = s.add_subparsers(dest="projects_command")
    plist = ps.add_parser("list", help="registered projects with their numbers")
    plist.add_argument("--json", action="store_true")
    plist.set_defaults(func=cmd_projects)
    sc = ps.add_parser("scan", help="find tower.toml under a root and register them")
    sc.add_argument("--root", default="")
    sc.add_argument("--json", action="store_true")
    sc.set_defaults(func=cmd_projects)
    pa = ps.add_parser("add", help="register one project directory")
    pa.add_argument("path")
    pa.add_argument("--name", default="")
    pa.add_argument("--color", default="")
    pa.set_defaults(func=cmd_projects)
    pr = ps.add_parser("remove", help="forget a project (files are untouched)")
    pr.add_argument("name")
    pr.set_defaults(func=cmd_projects)
    pu = ps.add_parser("use", help="make one project active (what tools and the panel follow)")
    pu.add_argument("name")
    pu.set_defaults(func=cmd_projects)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_projects)

    s = sub.add_parser("skill", help="distil accepted work into reusable skills")
    sk = s.add_subparsers(dest="skill_command", required=True)
    sks = sk.add_parser("save", help="turn one accepted task into roles/<role>/skills/<slug>.md")
    sks.add_argument("task")
    sks.add_argument("--json", action="store_true")
    sks.set_defaults(func=cmd_skill)
    skl = sk.add_parser("list", help="show each role's skill index (what dispatch injects)")
    skl.add_argument("--role", default="")
    skl.set_defaults(func=cmd_skill)
    sks = sk.add_parser("search", help="company-wide library: what does anyone already know")
    sks.add_argument("query", nargs="*")
    sks.add_argument("--limit", type=int, default=8)
    sks.add_argument("--json", action="store_true")
    sks.set_defaults(func=cmd_skill)
    sks = sk.add_parser("show", help="read one skill in full")
    sks.add_argument("name")
    sks.add_argument("--json", action="store_true")
    sks.set_defaults(func=cmd_skill)
    sks = sk.add_parser("patch", help="amend a skill: version bump, old body kept under .history")
    sks.add_argument("name")
    sks.add_argument("body_file")
    sks.add_argument("--note", default="")
    sks.add_argument("--by", default="operator")
    sks.add_argument("--json", action="store_true")
    sks.set_defaults(func=cmd_skill)
    sks = sk.add_parser("stats", help="per role: skills, reuse, versions (is the library alive)")
    sks.add_argument("--json", action="store_true")
    sks.set_defaults(func=cmd_skill)

    s = sub.add_parser("onboard", help="interview the operator and grow the team from the answers")
    s.add_argument("--from", dest="source", default="", help="notes file: '## <role>' sections + 'scope:' lines")
    s.add_argument("--adapter", default="dsh", help="adapter for the new roles (default dsh)")
    s.add_argument("--force", action="store_true", help="replace roles that already exist")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_onboard)

    s = sub.add_parser("restate", help="accept a restatement so the work may start")
    rss = s.add_subparsers(dest="restate_command", required=True)
    rs = rss.add_parser("ok", help="confirm the role understood the brief, then dispatch the work")
    rs.add_argument("task")
    rs.add_argument("--note", default="")
    rs.add_argument("--json", action="store_true")
    rs.add_argument("--no-auto", action="store_true")
    rs.set_defaults(func=cmd_restate)

    s = sub.add_parser("batch", help="dispatch one brief to several roles")
    s.add_argument("roles", nargs="+")
    s.add_argument("--brief", default="")
    s.add_argument("--batch", default="")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--due", default="", help="deadline for every task in the batch")
    s.add_argument("--no-auto", action="store_true", help="do not auto-triage after each dispatch")
    s.set_defaults(func=cmd_batch)

    s = sub.add_parser("inbox", help="show reports filed by roles")
    s.add_argument("--all", action="store_true")
    s.add_argument("--read", action="store_true", help="mark all reports read")
    s.add_argument("--limit", type=int, default=20,
                   help="page size (default 20; 0 prints everything)")
    s.add_argument("--offset", type=int, default=0, help="skip this many entries")
    s.set_defaults(func=cmd_inbox)

    s = sub.add_parser("board", help="terminal panel (use --watch to keep it refreshing)")
    s.add_argument("--watch", action="store_true")
    s.add_argument("--interval", type=float, default=2.0)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_board)

    s = sub.add_parser("panel", help="local web panel on 127.0.0.1 (stable URL)")
    s.add_argument("--port", type=int, default=None,
                   help="force one port; by default the panel reuses its remembered port, else 8787, else +1")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--workspace", default=None, help="tower workspace (same as the global flag)")
    s.add_argument("--open-browser", action="store_true")
    s.add_argument("--allow-projects", action="store_true",
                   help="let writes target any registered project, not just the workspace the panel started in")
    s.set_defaults(func=cmd_panel)

    s = sub.add_parser("attention", help="list / claim / resolve what needs a person")
    s.add_argument("action", nargs="?", default="", choices=["", "claim", "resolve"])
    s.add_argument("task", nargs="?", default="")
    s.add_argument("--by", default="", help="who claims/resolves (default: escalation.role)")
    s.add_argument("--note", default="", help="short reason, recorded in the task history")
    s.add_argument("--note-file", default="", metavar="PATH",
                   help="read the note from a file (keeps every line; overrides --note)")
    s.add_argument("--as", dest="as_", default="dropped",
                   choices=["dropped", "rework", "accepted"], help="resolution kind")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_attention)
    s = sub.add_parser("janitor", help="find zombie tasks (dry-run by default)")
    s.add_argument("--older-than", default="24h", metavar="AGE",
                   help="only tasks untouched this long (h/m/s suffix, default 24h)")
    s.add_argument("--status", default="rework,reported,late",
                   help="comma-separated statuses to scan (default: rework,reported,late)")
    s.add_argument("--limit", type=int, default=50,
                   help="max hits (default 50); --apply refuses if the scan found more")
    s.add_argument("--apply", action="store_true",
                   help="drop rule 1-5 hits and record why; rule 6 stays advisory")
    s.add_argument("--accept-reports", action="store_true",
                   help="also send rule 6 stale reports through `tower accept`")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_janitor)
    s = sub.add_parser("escalate", help="hand a task to another role with an audit trail")
    s.add_argument("task", help="task id, e.g. T-0051")
    s.add_argument("--to", default="", help="target role (default: escalation.role or issues)")
    s.add_argument("--question", default="", help="one-line issue statement for the ticket")
    s.add_argument("--note", default="", help="context for the receiving role")
    s.set_defaults(func=cmd_escalate)

    s = sub.add_parser("accept", help="verify and accept a reported task")
    s.add_argument("task")
    s.add_argument("--note", default="")
    s.add_argument("--legacy", action="store_true",
                   help="B16: skip the self-review gate for reports written before it")
    s.add_argument("--no-review", action="store_true",
                   help="waive the qa verdict gate; the waiver is recorded on the task")
    s.set_defaults(func=cmd_accept)

    s = sub.add_parser("rework", help="send a task back with feedback")
    s.add_argument("task")
    s.add_argument("--note", default="")
    s.set_defaults(func=cmd_rework)

    s = sub.add_parser("status", help="list tasks")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("show", help="show one task as JSON")
    s.add_argument("task")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("log", help="tail the ledger")
    s.add_argument("--tail", type=int, default=20)
    s.set_defaults(func=cmd_log)

    s = sub.add_parser("demo", help="offline end-to-end demo (no model, no network)")
    s.set_defaults(func=cmd_demo)

    s = sub.add_parser("doctor", help="check the configuration")
    s.set_defaults(func=cmd_doctor)
    s = sub.add_parser("role", help="list, add or remove roles (bots)")
    rs = s.add_subparsers(dest="role_command", required=True)
    r = rs.add_parser("list", help="list roles and their wired session ids")
    r.add_argument("--json", action="store_true")
    r.add_argument("--tree", action="store_true", help="draw the org chart and the sidebar state")
    r.set_defaults(func=cmd_role_list)
    r = rs.add_parser("add", help="add a role (bot): writes tower.toml + roles/<name>/AGENT.md")
    r.add_argument("name", nargs="?")
    r.add_argument("--guided", action="store_true",
                   help="build a whole team from one template (all five pieces, incl. sidebar)")
    r.add_argument("--template", default="", help="b2b-site | service-api | content-site | generic")
    r.add_argument("--description", default="")
    r.add_argument("--adapter", default="dsh", help="mock | cli | dsh | openai")
    r.add_argument("--scope", action="append", default=[], help="write scope, repeatable")
    r.add_argument("--max-rounds", type=int, default=2)
    r.add_argument("--timeout", type=int, default=1800)
    r.add_argument("--session", default="", help="DSH session id of this bot (wires adapters.dsh.sessions)")
    r.add_argument("--charter", default="", help="path to a markdown charter for roles/<name>/AGENT.md")
    r.add_argument("--force", action="store_true")
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_role_add)
    r = rs.add_parser("remove", help="unregister a role (bot)")
    r.add_argument("name")
    r.add_argument("--purge", action="store_true", help="also delete roles/<name>/")
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_role_remove)
    s = sub.add_parser("bootstrap", help="wire this machine in one run: harness URL, secret, role sessions")
    s.add_argument("--base-url", default="", help="harness URL (default: probe the listening ports)")
    s.add_argument("--secret", default="", help="base64 HMAC secret (default: env or the bridge scripts)")
    s.add_argument("--no-pin", action="store_true", help="do not write resolved session ids into tower.toml")
    s.add_argument("--smoke", default="", help="role to send one real brief to when the wiring is done")
    s.add_argument("--delete-session", default="", help="delete one session id (e.g. an accidental twin)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_bootstrap)
    s = sub.add_parser("plugin", help="install the dsh-tower bundle into a DSH profile")
    ps = s.add_subparsers(dest="plugin_command", required=True)
    pl = ps.add_parser("install", help="write the bundle into <profile>/node_modules and register it")
    pl.add_argument("--profile", default="desktop")
    pl.add_argument("--source", default="", help="local packages/dsh-tower checkout (default: download from GitHub)")
    pl.add_argument("--dry-run", action="store_true")
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(func=cmd_plugin_install)

    from .modes_cli import register_modes_parsers
    from .swarm.cli_cmd import register_swarm_parser

    register_swarm_parser(sub, _cfg)
    register_modes_parsers(sub, _cfg)
    return p




def _force_utf8_stdio() -> None:
    """Any Windows code page: piped output is UTF-8, always.

    The plugin channel spawns `tower` and decodes UTF-8; under cp936 the locale
    encoder mangled every Chinese brief into U+FFFD (2026-11-09 field report).
    Interactive consoles keep their native wrapper (isatty), so GUI display is
    untouched.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and not stream.isatty() and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
        except (OSError, ValueError, AttributeError):
            pass


def _ensure_consumer(cfg, timeout_s: float = 10.0) -> bool:
    """True when a worker is (or is about to be) consuming this workspace's queue.

    `ensure_worker` returns the moment the detached process is created — the
    heartbeat lands 1–3 s later (cold Python start), so checking `alive` straight
    after spawn produced a false "no worker" alarm (2026-11-10). Always wait for
    the heartbeat instead of trusting the spawn call.
    """
    from .worker import wait_for_worker, worker_alive

    return worker_alive(cfg) or wait_for_worker(cfg, timeout_s=timeout_s)


def main(argv: list[str] | None = None) -> int:

    _force_utf8_stdio()
    # A GBK console cannot encode every charter line; degrade instead of crashing.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
