"""Knowledge persistence & context hygiene (`/learn` & `/compact` hygiene).

Writes structured Markdown playbook cards directly into `.tower/skills/` (and optional
`roles/<role>/skills/`) compatible with `control_tower.skills` so `skills.search()`
and role dispatch indexes pick up lessons immediately. Also inspects Swarm board,
conversation threads, and open task rounds to advise when `/compact` + `/learn`
should be triggered before approaching the ~150k token ceiling.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import skills as skills_mod
from .. import swarm
from ..board import Board, STATUS_REWORK
from ..config import TowerConfig, unknown_role_message
from ..locks import tower_lock

_LOCK = threading.RLock()
_SLUG_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")
_CONTEXT_BUDGET_TOKENS = 150_000


def _slugify(title: str) -> str:
    cleaned = _SLUG_RE.sub("-", (title or "").strip().lower()).strip("-")[:48].strip("-")
    return cleaned or "lesson-card"


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _render_lesson_markdown(
    *,
    skill_id: str,
    title: str,
    problem: str,
    fix: str,
    cause: str,
    role: str,
    tags: list[str],
    version: int,
    stamp: str,
) -> str:
    first_problem = (problem.strip().splitlines()[0] if problem.strip() else "").strip()
    first_fix = (fix.strip().splitlines()[0] if fix.strip() else "").strip()
    one_liner = f"{first_problem} -> {first_fix}".strip(" ->")[:115] or title.strip()[:115]
    tags_csv = ",".join(tags)
    tags_md = ", ".join(f"`{t}`" for t in tags) if tags else "- none"

    header = (
        f"<!-- skill: id={skill_id}; kind=lesson; version={version}; updated={stamp}; "
        f"role={role or 'shared'}; tags={tags_csv} -->\n\n"
    )
    return (
        header
        + f"# {title.strip()}\n\n"
        + f"> {one_liner}\n\n"
        + "## Problem\n\n"
        + f"{problem.strip()}\n\n"
        + "## Root Cause\n\n"
        + f"{(cause or '').strip() or '(not specified)'}\n\n"
        + "## Steps\n\n"
        + f"{fix.strip()}\n\n"
        + "## Checks\n\n"
        + f"- Verify fix holds and regression test covers: {first_problem[:100] or title.strip()}\n\n"
        + "## Tags\n\n"
        + f"{tags_md}\n"
    )


def record_lesson(
    cfg: TowerConfig,
    title: str,
    problem: str,
    fix: str,
    *,
    cause: str = "",
    role: str = "",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Persist a reusable lesson card into `cfg.skills_dir` (and `roles/<role>/skills/` if valid)."""
    cleaned_title = (title or "").strip()
    cleaned_problem = (problem or "").strip()
    cleaned_fix = (fix or "").strip()
    if not cleaned_title:
        raise ValueError("lesson title cannot be empty")
    if not cleaned_problem:
        raise ValueError("lesson problem cannot be empty")
    if not cleaned_fix:
        raise ValueError("lesson fix cannot be empty")

    cleaned_role = (role or "").strip()
    if cleaned_role == "shared":
        cleaned_role = ""
    if cleaned_role and cleaned_role not in cfg.roles:
        raise ValueError(unknown_role_message(cfg, cleaned_role))

    clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
    slug = _slugify(cleaned_title)
    stamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    scope_role = cleaned_role or "shared"
    skill_id = f"{scope_role}/{slug}"

    role_written_path = ""
    role_index_lines: list[str] = []

    with _LOCK:
        with tower_lock(cfg):
            shared_root = skills_mod.library_root(cfg)
            target_path = (
                skills_mod.skill_path(cfg, cleaned_role, slug)
                if cleaned_role
                else (shared_root / f"{slug}.md")
            )

            version = 1
            if target_path.exists():
                meta = skills_mod._meta(target_path)
                prev_ver = int(meta.get("version", "1") or 1)
                history_dir = shared_root / ".history" / scope_role / slug
                history_dir.mkdir(parents=True, exist_ok=True)
                _atomic_write_text(
                    history_dir / f"v{prev_ver}.md",
                    target_path.read_text(encoding="utf-8"),
                )
                version = prev_ver + 1

            lesson_md = _render_lesson_markdown(
                skill_id=skill_id,
                title=cleaned_title,
                problem=cleaned_problem,
                fix=cleaned_fix,
                cause=cause,
                role=scope_role,
                tags=clean_tags,
                version=version,
                stamp=stamp,
            )
            _atomic_write_text(target_path, lesson_md)

            if cleaned_role:
                role_written_path = str(target_path)
                role_index_lines = skills_mod.rebuild_index(cfg, cleaned_role)

            skills_mod.rebuild_library_index(cfg)

    Board(cfg).log(
        "lesson_recorded",
        slug=slug,
        title=cleaned_title,
        version=version,
        role=scope_role,
        tags=clean_tags,
    )
    return {
        "ok": True,
        "id": skill_id,
        "slug": slug,
        "title": cleaned_title,
        "version": version,
        "role": scope_role,
        "tags": clean_tags,
        "path": str(target_path),
        "role_path": role_written_path,
        "role_index_lines": role_index_lines,
    }


def _deduplicated_entries(cfg: TowerConfig) -> list[dict[str, Any]]:
    raw_entries = skills_mod.library_entries(cfg)
    by_id: dict[str, dict[str, Any]] = {}
    for entry in raw_entries:
        ident = str(entry["id"])
        slug = str(entry["slug"])
        meta = skills_mod._meta(Path(entry["path"]))
        tags = [t.strip() for t in (meta.get("tags") or "").split(",") if t.strip()]
        role_meta = meta.get("role") or entry["role"]
        by_id[ident] = {
            "id": ident,
            "slug": slug,
            "role": role_meta,
            "shared": bool(entry["shared"]),
            "roles": [] if entry["shared"] else [entry["role"]],
            "title": entry["title"],
            "summary": entry["summary"],
            "version": int(entry["version"]),
            "updated": entry["updated"],
            "tags": tags,
            "kind": meta.get("kind") or "skill",
            "path": entry["path"],
        }
    return sorted(by_id.values(), key=lambda x: (str(x["slug"]), str(x["id"])))


def search_lessons(cfg: TowerConfig, query: str = "", limit: int = 10) -> dict[str, Any]:
    """Search recorded lessons and skills via `control_tower.skills.search`."""
    cleaned_q = (query or "").strip()
    cap = max(1, int(limit or 10))
    raw_hits = skills_mod.search(cfg, cleaned_q, limit=cap * 2)

    seen_ids: set[str] = set()
    results: list[dict[str, Any]] = []
    for hit in raw_hits:
        ident = str(hit["id"])
        if ident in seen_ids:
            continue
        seen_ids.add(ident)
        path = Path(hit["path"])
        slug = path.stem
        meta = skills_mod._meta(path)
        tags = [t.strip() for t in (meta.get("tags") or "").split(",") if t.strip()]
        results.append(
            {
                **hit,
                "slug": slug,
                "tags": tags,
                "kind": meta.get("kind") or "skill",
            }
        )
        if len(results) >= cap:
            break

    return {
        "ok": True,
        "query": cleaned_q,
        "count": len(results),
        "results": results,
        "lessons": results,
    }


def list_lessons(cfg: TowerConfig) -> dict[str, Any]:
    """List all lessons/skills in the tower skill library."""
    items = _deduplicated_entries(cfg)
    return {
        "ok": True,
        "count": len(items),
        "lessons": items,
    }


def check_context_hygiene(cfg: TowerConfig, threshold_pct: int = 50) -> dict[str, Any]:
    """Inspect Swarm board, active conversations, and open task rounds for `/compact` + `/learn`."""
    board = Board(cfg)

    # 1. Swarm shared board & active worker histories
    swarm_msgs = swarm.read_messages(cfg)
    swarm_board_chars = sum(len(m.body) + len(m.author) + 32 for m in swarm_msgs)

    swarm_state = swarm.load_state(cfg)
    active_workers = [w for w in swarm_state.workers.values() if w.state != "killed"]
    worker_history_chars = 0
    max_worker_turns = 0
    total_worker_turns = 0
    for w in active_workers:
        turns = len(w.history)
        total_worker_turns += turns
        max_worker_turns = max(max_worker_turns, turns)
        for turn in w.history:
            worker_history_chars += len(str(turn.get("content") or "")) + 24

    # 2. Peer-to-peer conversation histories (.tower/conversations/*.json)
    conv_threads = 0
    conv_messages = 0
    conv_chars = 0
    if cfg.conversations_dir.exists():
        for cpath in cfg.conversations_dir.glob("*.json"):
            try:
                raw_text = cpath.read_text(encoding="utf-8")
                conv_threads += 1
                conv_chars += len(raw_text)
                cdata = json.loads(raw_text)
                if isinstance(cdata, dict) and isinstance(cdata.get("messages"), list):
                    conv_messages += len(cdata["messages"])
            except (OSError, ValueError):
                continue

    # 3. Open task rounds & rework history
    all_tasks = board.all()
    open_tasks = board.open_tasks()
    max_open_rounds = max((int(t.round or 0) for t in open_tasks), default=0)
    rework_tasks = [
        t for t in all_tasks if t.status == STATUS_REWORK or int(t.round or 0) >= 2 or len(t.assignments) >= 2
    ]
    task_chars = sum(len(t.brief or "") + len(json.dumps(t.report or {}, ensure_ascii=False)) for t in open_tasks)

    total_chars = swarm_board_chars + worker_history_chars + conv_chars + task_chars
    estimated_tokens = total_chars // 4

    token_pct = (estimated_tokens / float(_CONTEXT_BUDGET_TOKENS)) * 100.0
    board_density_pct = (len(swarm_msgs) / 200.0) * 100.0
    turn_density_pct = (max_worker_turns / 80.0) * 100.0
    round_density_pct = (max_open_rounds / 10.0) * 100.0

    pressure_pct = round(max(token_pct, board_density_pct, turn_density_pct, round_density_pct), 2)
    effective_threshold = max(0, int(threshold_pct))
    needs_compact = pressure_pct >= effective_threshold if effective_threshold > 0 else True

    recommendations: list[str] = []
    if needs_compact:
        recommendations.append(
            f"Run `/compact` to summarize context: estimated pressure is {pressure_pct:.1f}% "
            f"(~{estimated_tokens:,} / {_CONTEXT_BUDGET_TOKENS:,} tokens, "
            f"{len(swarm_msgs)} board msgs, max {max_worker_turns} worker history turns)."
        )
        recommendations.append(
            "Run `/learn` (`tower learn add ...`) before `/compact` so resolved pitfalls and "
            "verified patterns are persisted into `.tower/skills/`."
        )
    elif rework_tasks:
        sample_ids = ", ".join(t.id for t in rework_tasks[:4])
        recommendations.append(
            f"Run `/learn` (`tower learn add ...`) to capture root causes from "
            f"{len(rework_tasks)} multi-round/rework task(s) ({sample_ids})."
        )

    return {
        "ok": True,
        "needs_compact": needs_compact,
        "threshold_pct": effective_threshold,
        "pressure_pct": pressure_pct,
        "token_pct": round(token_pct, 2),
        "estimated_tokens": estimated_tokens,
        "context_budget_tokens": _CONTEXT_BUDGET_TOKENS,
        "metrics": {
            "swarm_board_messages": len(swarm_msgs),
            "swarm_board_chars": swarm_board_chars,
            "active_swarm_workers": len(active_workers),
            "total_worker_turns": total_worker_turns,
            "max_worker_turns": max_worker_turns,
            "conversation_threads": conv_threads,
            "conversation_messages": conv_messages,
            "open_tasks": len(open_tasks),
            "max_open_task_rounds": max_open_rounds,
            "rework_tasks": len(rework_tasks),
        },
        "recommendations": recommendations,
    }
