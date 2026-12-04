"""9 大原生高级协作模式命令行控制器（`modes_cli`）。

统一注册并驱动以下顶层 CLI 子命令（与 `packages/dsh-tower/lib/modes.js` 零偏差对齐）：
- `tower modes`     : 10 模式选型矩阵展示与任务智能选型推荐（`recommend`）
- `tower plan`      : `/plan` & `/grill-me` 追问对齐、编号草案、签字审批与派发门禁
- `tower goal`      : `/goal` 可验证长期目标闭环（`set` / `check` / `run` / `stop` / `status`）
- `tower boost`     : `/boost` 复现→根因→修复→异体独立复查四步状态机
- `tower workflow`  : `/run-workflow` Python 脚本或 JSON 规格编排流水线
- `tower teamwork`  : `/teamwork` 跨阶段里程碑交付与人工签字放行门禁
- `tower schedule`  : `/schedule` & `/automation` 非阻塞 Cron 巡检与倒计时任务
- `tower browser`   : `/browser` 双端视口（1440×900 + 390×844）干净 URL 审查与契约派单
- `tower learn`     : `/learn` 踩坑经验卡片固化与 `/compact` 上下文水位体检
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
from typing import Any, Callable

from .board import now_ts
from .config import TowerConfig
from .locks import tower_lock
from .modes import (
    answer_grill,
    approve_plan,
    check_goal,
    create_teamwork,
    draft_plan,
    execute_plan,
    grill,
    list_boosts,
    list_goals,
    list_modes,
    list_plans,
    list_teamwork,
    recommend_mode,
    record_fix,
    record_reproduce,
    record_review,
    record_root_cause,
    run_goal,
    set_goal,
    show_boost,
    show_goal,
    show_plan,
    show_teamwork,
    signoff_phase,
    start_boost,
    stop_goal,
    submit_phase,
)
from .ops_modes import (
    WorkflowGateError,
    add_schedule,
    audit_url,
    check_context_hygiene,
    dispatch_browser,
    list_browser_runs,
    list_lessons,
    list_schedules,
    list_workflows,
    record_lesson,
    remove_schedule,
    run_workflow_script,
    run_workflow_spec,
    search_lessons,
    show_browser_run,
    show_workflow,
    tick_schedules,
)


def _emit_workspace(cfg: TowerConfig) -> None:
    """写操作统一在 stderr 输出解析到的工作区路径，保持 `--json` stdout 为单一合法 JSON 文档。"""
    print(f"resolved workspace = {cfg.workspace}", file=sys.stderr)
    try:
        from . import registry

        registry.record_binding(cfg.workspace, source="cli")
    except Exception:
        pass


def _print_json(data: Any) -> None:
    # 使用纯 ASCII 转义可安全穿过 Windows PowerShell 5.1 任意控制台代码页管道，
    # Python json.loads 与 Node JSON.parse 均无损还原完整中文字符串。
    print(json.dumps(data, ensure_ascii=True, indent=2))


def _add_leaf_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="输出机器可读 JSON")
    parser.add_argument(
        "--workspace",
        dest="workspace",
        default=argparse.SUPPRESS,
        help="指定控制塔工作区目录（同全局 --workspace）",
    )


def _is_json(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "json", False))


_CLI_ERRORS = (
    ValueError,
    TypeError,
    KeyError,
    FileNotFoundError,
    PermissionError,
    TimeoutError,
    RuntimeError,
    WorkflowGateError,
    subprocess.TimeoutExpired,
)


def _fail(exc: Exception) -> int:
    print(f"error: {exc}", file=sys.stderr)
    return 2


def _resolve_goal_id(cfg: TowerConfig, raw_id: str, *, prefer_active: bool = True) -> str:
    cleaned = (raw_id or "").strip()
    if cleaned:
        return cleaned
    goals = list_goals(cfg).get("goals") or []
    if not goals:
        raise ValueError("no goals found in workspace; run `tower goal set <objective> --verify <cmd>` first")
    if prefer_active:
        for item in reversed(goals):
            if item.get("status") == "active":
                return str(item["id"])
    return str(goals[-1]["id"])


def _apply_goal_overrides(cfg: TowerConfig, goal_id: str, *, role: str = "", max_iter: int | None = None) -> None:
    """当 `tower goal run` 传入 `--role` 或 `--max-iter` 时，运行前原子更新目标单配置。"""
    cleaned_role = (role or "").strip()
    if not cleaned_role and max_iter is None:
        return
    if max_iter is not None and int(max_iter) < 1:
        raise ValueError("max_iterations must be >= 1")
    show_goal(cfg, goal_id)  # 先校验 ID 合法且存在
    goal_path = cfg.state_dir / "goals" / f"{goal_id.strip()}.json"
    with tower_lock(cfg):
        record = json.loads(goal_path.read_text(encoding="utf-8"))
        if cleaned_role:
            record["role"] = cleaned_role
        if max_iter is not None:
            record["max_iterations"] = int(max_iter)
        record["updated_at"] = now_ts()
        tmp = goal_path.with_suffix(f".json.tmp.{os.getpid()}.{threading.get_ident()}")
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, goal_path)


# ===========================================================================
# 1. modes（选型矩阵与智能推荐）
# ===========================================================================


def _cmd_modes_list(args: argparse.Namespace) -> int:
    res = list_modes()
    if _is_json(args):
        _print_json(res)
        return 0
    print(f"🧭 控制塔 10 大原生模式选型矩阵（共 {res['count']} 种）：")
    for item in res["matrix"]:
        print(f"  - {item['id']:<10} [{item['slash']}]")
        print(f"      场景: {item['scenario_zh']}")
        print(f"      原则: {item['principle_zh']}")
        print(f"      命令: {item['cli_hint']}")
    return 0


def _cmd_modes_recommend(args: argparse.Namespace) -> int:
    raw_parts = getattr(args, "query", None) or []
    query_text = " ".join(raw_parts).strip() if isinstance(raw_parts, list) else str(raw_parts).strip()
    res = recommend_mode(query_text)
    if _is_json(args):
        _print_json(res)
        return 0
    print(f"🎯 推荐模式: {res['recommended']} ({res['slash']})")
    print(f"   理由: {res['reason']}")
    print(f"   命令提示: {res['cli_hint']}")
    print(f"   DSH 工具: {res['dsh_tool']}")
    return 0


# ===========================================================================
# 2. plan（/plan & /grill-me）
# ===========================================================================


def _print_plan_human(res: dict[str, Any]) -> None:
    print(f"📋 方案 {res['id']} [{res['status']}] — {res.get('title', '')}")
    if res.get("questions") and res.get("status") == "grilling":
        print("   待澄清边界问题：")
        for idx, q in enumerate(res["questions"], start=1):
            print(f"     {idx}. {q}")
    if res.get("answers"):
        print(f"   已记录澄清回答：{len(res['answers'])} 条")
    if res.get("steps"):
        print("   执行步骤：")
        for st in res["steps"]:
            extra = f" (worker={st['worker']})" if st.get("worker") else (
                f" (task={st['task_id']})" if st.get("task_id") else ""
            )
            print(f"     {st['index']}. [{st.get('status', 'pending')}] {st['title']}{extra}")
    if res.get("approved_by"):
        note = f" — {res['approval_note']}" if res.get("approval_note") else ""
        print(f"   签字批准: {res['approved_by']} @ {res.get('approved_at', '')}{note}")


def _cmd_plan_grill(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = grill(cfg, args.brief, title=args.title, questions=args.questions or None)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_plan_human(res)
    return 0


def _cmd_plan_answer(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        if args.answers_json:
            try:
                parsed = json.loads(args.answers_json)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid --answers-json: {exc}") from exc
        elif args.answers:
            parsed = list(args.answers)
        else:
            raise ValueError("pass --answers-json <json> or --answers <text ...>")
        res = answer_grill(cfg, args.plan_id, parsed)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_plan_human(res)
    return 0


def _cmd_plan_draft(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = draft_plan(
            cfg,
            args.brief,
            steps=list(args.steps or []),
            title=args.title,
            plan_id=args.plan_id,
            files=args.files or None,
            verify_commands=args.verify or None,
        )
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_plan_human(res)
    return 0


def _cmd_plan_approve(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = approve_plan(cfg, args.plan_id, by=args.by, note=args.note)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_plan_human(res)
    return 0


def _cmd_plan_execute(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = execute_plan(cfg, args.plan_id, via=args.via, role=args.role)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_plan_human(res)
    return 0


def _cmd_plan_show(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        pid = (getattr(args, "plan_id", "") or "").strip()
        if not pid:
            plans = list_plans(cfg).get("plans") or []
            if not plans:
                raise ValueError("no plans found in workspace")
            pid = str(plans[-1]["id"])
        res = show_plan(cfg, pid)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_plan_human(res)
    return 0


def _cmd_plan_list(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        pid = (getattr(args, "plan_id", "") or "").strip()
        if pid:
            return _cmd_plan_show(args, load_cfg)
        res = list_plans(cfg)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    if not res["plans"]:
        print("📋 当前没有方案单（试试：tower plan grill \"描述复杂需求\"）")
        return 0
    print(f"📋 方案单列表（共 {res['count']} 个）：")
    for p in res["plans"]:
        print(f"  - {p['id']} [{p['status']:<9}] steps={len(p.get('steps') or [])}  {p.get('title', '')}")
    return 0


# ===========================================================================
# 3. goal（/goal）
# ===========================================================================


def _print_goal_human(res: dict[str, Any]) -> None:
    print(
        f"🏁 目标 {res['id']} [{res['status']}] "
        f"(iter={res.get('iterations', 0)}/{res.get('max_iterations', 1)}) — {res.get('objective', '')}"
    )
    if res.get("role"):
        print(f"   修复角色: {res['role']}")
    last = res.get("last_check")
    if isinstance(last, dict):
        for chk in last.get("checks") or []:
            mark = "✓" if chk.get("ok") else "✗"
            print(f"   [{mark}] exit={chk.get('exit_code')}  {chk.get('cmd')}")


def _cmd_goal_set(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = set_goal(
            cfg,
            args.objective,
            verify_commands=args.verify or None,
            role=args.role,
            max_iterations=args.max_iter,
        )
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_goal_human(res)
    return 0


def _cmd_goal_check(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        gid = _resolve_goal_id(cfg, args.goal_id, prefer_active=True)
        res = check_goal(cfg, gid)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_goal_human(res)
    return 0


def _cmd_goal_run(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        gid = _resolve_goal_id(cfg, args.goal_id, prefer_active=True)
        _apply_goal_overrides(cfg, gid, role=args.role, max_iter=args.max_iter)
        res = run_goal(cfg, gid)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_goal_human(res)
    return 0


def _cmd_goal_stop(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        gid = _resolve_goal_id(cfg, args.goal_id, prefer_active=True)
        res = stop_goal(cfg, gid, reason=args.reason)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_goal_human(res)
    return 0


def _cmd_goal_status(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        gid = (getattr(args, "goal_id", "") or "").strip()
        if gid:
            res = show_goal(cfg, gid)
            if _is_json(args):
                _print_json(res)
            else:
                _print_goal_human(res)
            return 0
        res = list_goals(cfg)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    if not res["goals"]:
        print("🏁 当前没有目标单（试试：tower goal set \"全部测试通过\" --verify \"pytest -q\"）")
        return 0
    print(f"🏁 目标单列表（共 {res['count']} 个）：")
    for g in res["goals"]:
        print(
            f"  - {g['id']} [{g['status']:<9}] iter={g.get('iterations', 0)}/{g.get('max_iterations', 1)}  "
            f"{g.get('objective', '')}"
        )
    return 0


# ===========================================================================
# 4. boost（/boost 四步排障状态机）
# ===========================================================================


def _print_boost_human(res: dict[str, Any]) -> None:
    stage = res.get("stage") or res.get("status", "")
    print(f"🚀 排障单 {res['id']} [{stage}] — {res.get('bug_brief', '')}")
    if res.get("role") or res.get("reviewer"):
        rev_label = (
            res.get("reviewer")
            or (res.get("last_review") or {}).get("reviewer")
            or ("(待指定，不得与 qa 相同)" if res.get("role") == "qa" else "qa")
        )
        print(f"   作者角色: {res.get('role') or '(未指定)'}  |  独立复查: {rev_label}")
    if res.get("root_cause"):
        print(f"   根因结论: {res['root_cause'].get('hypothesis', '')}")
    if res.get("fix"):
        print(f"   修复校验: {res['fix'].get('check_cmd', '')}")
    if res.get("rework_reason"):
        print(f"   打回原因: {res['rework_reason']}")


def _cmd_boost_start(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = start_boost(cfg, args.brief, role=args.role, reviewer=args.reviewer)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_boost_human(res)
    return 0


def _cmd_boost_reproduce(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = record_reproduce(cfg, args.boost_id, cmd=args.cmd, output=args.output, run=args.run)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_boost_human(res)
    return 0


def _cmd_boost_root_cause(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = record_root_cause(cfg, args.boost_id, hypothesis=args.hypothesis, files=args.files or None)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_boost_human(res)
    return 0


def _cmd_boost_fix(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = record_fix(
            cfg,
            args.boost_id,
            check_cmd=args.cmd,
            files=args.files or None,
            output=args.output,
            run=args.run,
        )
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_boost_human(res)
    return 0


def _cmd_boost_review(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = record_review(
            cfg,
            args.boost_id,
            verdict=args.verdict,
            reviewer=args.reviewer,
            note=args.note,
            run_verify=args.run_verify,
        )
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_boost_human(res)
    return 0


def _cmd_boost_status(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        bid = (getattr(args, "boost_id", "") or "").strip()
        if bid:
            res = show_boost(cfg, bid)
            if _is_json(args):
                _print_json(res)
            else:
                _print_boost_human(res)
            return 0
        res = list_boosts(cfg)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    if not res["boosts"]:
        print("🚀 当前没有 /boost 排障单（试试：tower boost start \"偶现死锁排障\" --role backend --reviewer qa）")
        return 0
    print(f"🚀 /boost 排障单列表（共 {res['count']} 个）：")
    for b in res["boosts"]:
        print(f"  - {b['id']} [{b.get('stage', ''):<11}] role={b.get('role') or '-'}  {b.get('bug_brief', '')}")
    return 0


# ===========================================================================
# 5. workflow（/run-workflow 编排流水线）
# ===========================================================================


def _print_workflow_human(res: dict[str, Any]) -> None:
    print(f"⚙️ 流水线 {res['id']} [{res.get('status', '')}] — {res.get('name', '')}")
    if res.get("halted_phase"):
        print(f"   阻断阶段: {res['halted_phase']}")
    if res.get("summary"):
        first = str(res["summary"]).splitlines()[0][:120]
        print(f"   摘要: {first}")


def _cmd_workflow_run(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        script_target = (args.script or args.script_pos or "").strip()
        spec_raw = (args.spec_json or "").strip()
        wf_args: dict[str, Any] | None = None
        if args.args_json:
            try:
                parsed_args = json.loads(args.args_json)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid --args-json: {exc}") from exc
            if not isinstance(parsed_args, dict):
                raise ValueError("--args-json must decode to a JSON object")
            wf_args = parsed_args

        if spec_raw:
            try:
                spec_obj = json.loads(spec_raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid --spec-json: {exc}") from exc
            res = run_workflow_spec(cfg, spec_obj, name=args.name)
        elif script_target:
            res = run_workflow_script(cfg, script_target, name=args.name, args=wf_args)
        else:
            raise ValueError("specify --script <workflow.py> or --spec-json <json>")
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_workflow_human(res)
    return 0


def _cmd_workflow_status(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        wid = (getattr(args, "wf_id", "") or "").strip()
        if wid:
            res = show_workflow(cfg, wid)
            if _is_json(args):
                _print_json(res)
            else:
                _print_workflow_human(res)
            return 0
        res = list_workflows(cfg)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    if not res["workflows"]:
        print("⚙️ 当前没有流水线运行记录（试试：tower workflow run --script flow.py）")
        return 0
    print(f"⚙️ 流水线运行列表（共 {res['count']} 条）：")
    for w in res["workflows"]:
        print(f"  - {w['id']} [{w.get('status', ''):<9}] kind={w.get('kind', '')}  {w.get('name', '')}")
    return 0


# ===========================================================================
# 6. teamwork（/teamwork 多阶段里程碑门禁）
# ===========================================================================


def _print_teamwork_human(res: dict[str, Any]) -> None:
    print(f"🤝 阶段项目 {res['id']} [{res['status']}] (当前阶段 {res.get('current_phase', 1)}) — {res.get('title', '')}")
    for ph in res.get("phases") or []:
        files_tag = f" files={len(ph.get('files') or [])}" if ph.get("files") else ""
        print(f"   Phase {ph['index']}: [{ph['status']:<16}] {ph['title']}{files_tag}")


def _cmd_teamwork_create(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = create_teamwork(cfg, args.title, phases=list(args.phases or []))
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_teamwork_human(res)
    return 0


def _cmd_teamwork_submit(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        phase_idx = args.phase
        if phase_idx is None:
            current = show_teamwork(cfg, args.tw_id)
            phase_idx = int(current.get("current_phase") or 1)
        res = submit_phase(
            cfg,
            args.tw_id,
            phase_index=int(phase_idx),
            summary=args.summary,
            files=args.files or None,
        )
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_teamwork_human(res)
    return 0


def _cmd_teamwork_signoff(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        phase_idx = args.phase
        if phase_idx is None:
            current = show_teamwork(cfg, args.tw_id)
            phase_idx = int(current.get("current_phase") or 1)
        res = signoff_phase(
            cfg,
            args.tw_id,
            phase_index=int(phase_idx),
            verdict=args.verdict,
            by=args.by,
            note=args.note,
        )
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_teamwork_human(res)
    return 0


def _cmd_teamwork_status(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        tid = (getattr(args, "tw_id", "") or "").strip()
        if tid:
            res = show_teamwork(cfg, tid)
            if _is_json(args):
                _print_json(res)
            else:
                _print_teamwork_human(res)
            return 0
        res = list_teamwork(cfg)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    if not res["items"]:
        print("🤝 当前没有 /teamwork 多阶段项目（试试：tower teamwork create \"Q4 改版\" --phases \"摸底\" \"实施\" \"验收\"）")
        return 0
    print(f"🤝 多阶段研发项目（共 {res['count']} 个）：")
    for tw in res["items"]:
        print(
            f"  - {tw['id']} [{tw['status']:<9}] phase={tw.get('current_phase', 1)}/{len(tw.get('phases') or [])}  "
            f"{tw.get('title', '')}"
        )
    return 0


# ===========================================================================
# 7. schedule（/schedule & /automation 非阻塞调度）
# ===========================================================================


def _cmd_schedule_add(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = add_schedule(
            cfg,
            args.name,
            args.action_target,
            cron=args.cron,
            delay=args.delay,
            prompt=args.prompt,
            repeat=True if args.repeat else None,
        )
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        kind = f"cron={res['cron']}" if res.get("cron") else f"in={res.get('delay')}"
        print(f"⏰ 已注册定时任务 {res['id']} [{res['status']}] ({kind}) -> {res['action']} @ {res['next_run_at']}")
    return 0


def _cmd_schedule_tick(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = tick_schedules(cfg)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        print(f"⏰ 定时巡检完成：触发 {res['triggered_count']} 项（当前登记 {len(res['schedules'])} 项）")
        for item in res["triggered"]:
            print(f"  ↳ {item['id']} ({item['name']}) -> {item['action']} [{item['status']}]")
    return 0


def _cmd_schedule_remove(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = remove_schedule(cfg, args.sched_id)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        print(f"⏰ 已移除定时任务 {res['id']} ({res['removed'].get('name', '')})")
    return 0


def _cmd_schedule_list(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        res = list_schedules(cfg)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    if not res["schedules"]:
        print("⏰ 当前没有定时任务（试试：tower schedule add digest --cron \"0 9 * * *\" --action inbox --prompt \"早报\"）")
        return 0
    print(f"⏰ 定时任务列表（共 {res['count']} 项）：")
    for s in res["schedules"]:
        spec = s.get("cron") or f"in:{s.get('delay')}"
        print(f"  - {s['id']} [{s['status']:<9}] {s['name']:<18} ({spec}) -> {s['action']}  next={s.get('next_run_at') or '-'}")
    return 0


# ===========================================================================
# 8. browser（/browser 双端干净 URL 验货）
# ===========================================================================


def _print_browser_human(res: dict[str, Any]) -> None:
    mode = res.get("mode", "audit")
    if mode == "dispatch":
        print(
            f"🌐 浏览器契约派单 {res['id']} [{res.get('status', '')}] -> "
            f"role={res.get('role', '')} task={res.get('task_id', '')} ({res.get('clean_url', '')})"
        )
        return
    print(
        f"🌐 浏览器验收 {res['id']} [{res.get('status', '')}] "
        f"HTTP {res.get('http_status', 0)} — {res.get('audited_url') or res.get('clean_url', '')}"
    )
    if res.get("dirty_params_stripped"):
        print(f"   已剥离脏参数: {', '.join(res['dirty_params_stripped'])}")
    seo = res.get("seo_checks") or {}
    if seo:
        print(
            f"   SEO 体检: title={seo.get('title')!r}  h1={seo.get('h1_count', 0)}  "
            f"jsonld_dups={seo.get('duplicate_jsonld_types') or []}"
        )
    for prob in res.get("problems") or []:
        print(f"   ✗ {prob}")


def _cmd_browser_audit(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        use_clean = False if getattr(args, "no_clean_url", False) else True
        res = audit_url(cfg, args.url, clean_url=use_clean)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_browser_human(res)
    return 0


def _cmd_browser_dispatch(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = dispatch_browser(cfg, args.url, brief=args.brief, role=args.role)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        _print_browser_human(res)
    return 0


def _cmd_browser_status(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        bid = (getattr(args, "br_id", "") or "").strip()
        if bid:
            res = show_browser_run(cfg, bid)
            if _is_json(args):
                _print_json(res)
            else:
                _print_browser_human(res)
            return 0
        res = list_browser_runs(cfg)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    if not res["runs"]:
        print("🌐 当前没有浏览器验收记录（试试：tower browser audit https://example.com --clean-url）")
        return 0
    print(f"🌐 浏览器验收记录（共 {res['count']} 条）：")
    for r in res["runs"]:
        print(f"  - {r['id']} [{r.get('status', ''):<8}] mode={r.get('mode', '')}  {r.get('clean_url', '')}")
    return 0


# ===========================================================================
# 9. learn（/learn 经验固化 & /compact 水位治理）
# ===========================================================================


def _cmd_learn_add(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        _emit_workspace(cfg)
        res = record_lesson(
            cfg,
            args.title,
            problem=args.problem,
            fix=args.fix,
            cause=args.cause,
            role=args.role,
            tags=args.tags or None,
        )
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
    else:
        print(f"📚 已沉淀经验卡 {res['slug']} (v{res['version']}, role={res['role']}) -> {res['path']}")
    return 0


def _cmd_learn_search(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        raw_parts = getattr(args, "query", None) or []
        query_str = " ".join(raw_parts).strip() if isinstance(raw_parts, list) else str(raw_parts).strip()
        res = search_lessons(cfg, query=query_str, limit=args.limit)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    if not res["results"]:
        print(f"📚 未找到匹配 {res['query']!r} 的经验卡")
        return 0
    print(f"📚 检索到 {res['count']} 张匹配经验卡：")
    for item in res["results"]:
        print(f"  - {item['slug']:<28} ({item.get('role', 'shared')})  {item.get('title', '')}")
    return 0


def _cmd_learn_list(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        res = list_lessons(cfg)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    if not res["lessons"]:
        print("📚 技能经验库为空（试试：tower learn add \"标题\" --problem \"...\" --fix \"...\"）")
        return 0
    print(f"📚 经验技能库（共 {res['count']} 张）：")
    for item in res["lessons"]:
        print(f"  - {item['slug']:<28} v{item.get('version', 1)} ({item.get('role', 'shared')})  {item.get('title', '')}")
    return 0


def _cmd_learn_hygiene(args: argparse.Namespace, load_cfg: Callable[[argparse.Namespace], TowerConfig]) -> int:
    try:
        cfg = load_cfg(args)
        res = check_context_hygiene(cfg, threshold_pct=args.threshold)
    except _CLI_ERRORS as exc:
        return _fail(exc)
    if _is_json(args):
        _print_json(res)
        return 0
    badge = "⚠️ 建议立即 /compact" if res["needs_compact"] else "✓ 上下文水位健康"
    print(
        f"🧹 上下文卫生体检: {badge} "
        f"(pressure={res['pressure_pct']}%, ~{res['estimated_tokens']}/{res['context_budget_tokens']} tokens)"
    )
    for rec in res.get("recommendations") or []:
        print(f"  - {rec}")
    return 0


# ===========================================================================
# Parser Registration Entry
# ===========================================================================


def register_modes_parsers(
    sub: argparse._SubParsersAction,
    load_cfg: Callable[[argparse.Namespace], TowerConfig],
) -> None:
    """向主 `tower` CLI 注册全部 9 个原生模式顶层子命令。"""

    # 1. modes
    p_modes = sub.add_parser("modes", help="10 大原生协作模式选型矩阵与确定性任务推荐")
    p_modes.set_defaults(json=False, func=_cmd_modes_list)
    _add_leaf_flags(p_modes)
    ms = p_modes.add_subparsers(dest="modes_command", required=False)

    s = ms.add_parser("list", help="列出全部 10 大协作模式矩阵")
    _add_leaf_flags(s)
    s.set_defaults(func=_cmd_modes_list)

    s = ms.add_parser("recommend", help="根据任务描述推荐最佳协作模式")
    s.add_argument("query", nargs="*", default=[], help="任务描述文本")
    _add_leaf_flags(s)
    s.set_defaults(func=_cmd_modes_recommend)

    # 2. plan
    p_plan = sub.add_parser("plan", help="/plan & /grill-me 边界追问、分步草案、审批门禁与自动派发")
    p_plan.set_defaults(json=False, func=lambda a: _cmd_plan_list(a, load_cfg))
    _add_leaf_flags(p_plan)
    ps = p_plan.add_subparsers(dest="plan_command", required=False)

    s = ps.add_parser("grill", help="发起 /grill-me 需求边界追问单")
    s.add_argument("brief", help="需求或架构任务描述")
    s.add_argument("--title", default="", help="方案短标题")
    s.add_argument("--questions", action="extend", nargs="+", default=[], help="自定义追问列表")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_plan_grill(a, load_cfg))

    s = ps.add_parser("answer", help="记录边界追问的澄清回答")
    s.add_argument("plan_id", help="方案编号，如 PL-0001")
    s.add_argument("--answers-json", default="", help="JSON 格式回答（字典或数组）")
    s.add_argument("--answers", action="extend", nargs="+", default=[], help="按顺序排列的文本回答")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_plan_answer(a, load_cfg))

    s = ps.add_parser("draft", help="创建或更新编号分步方案草案（更新后需重新签字）")
    s.add_argument("brief", nargs="?", default="", help="需求描述（更新已有方案时可省略）")
    s.add_argument("--steps", action="extend", nargs="+", default=[], help="有序步骤标题列表")
    s.add_argument("--title", default="", help="方案短标题")
    s.add_argument("--plan-id", default="", help="绑定更新已有方案编号，如 PL-0001")
    s.add_argument("--files", action="extend", nargs="+", default=[], help="涉及的文件列表")
    s.add_argument("--verify", action="extend", nargs="+", default=[], help="验收校验命令列表")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_plan_draft(a, load_cfg))

    s = ps.add_parser("approve", help="人工签字批准方案（解锁 execute 门禁）")
    s.add_argument("plan_id", help="方案编号，如 PL-0001")
    s.add_argument("--by", default="operator", help="批准人标识")
    s.add_argument("--note", default="", help="审批备注")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_plan_approve(a, load_cfg))

    s = ps.add_parser("execute", help="按已批准步骤派发执行（未签字硬拒绝）")
    s.add_argument("plan_id", help="方案编号，如 PL-0001")
    s.add_argument("--via", default="swarm", choices=["swarm", "dispatch"], help="执行后端：swarm | dispatch")
    s.add_argument("--role", default="", help="via=dispatch 时的目标角色")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_plan_execute(a, load_cfg))

    s = ps.add_parser("show", help="查看单个方案详情")
    s.add_argument("plan_id", nargs="?", default="", help="方案编号（省略时显示最新方案）")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_plan_show(a, load_cfg))

    s = ps.add_parser("list", help="列出全部方案单")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_plan_list(a, load_cfg))

    s = ps.add_parser("status", help="查看方案列表或指定方案详情")
    s.add_argument("plan_id", nargs="?", default="", help="可选方案编号")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_plan_list(a, load_cfg))

    # 3. goal
    p_goal = sub.add_parser("goal", help="/goal 可验证长期目标自动收敛闭环")
    p_goal.set_defaults(json=False, func=lambda a: _cmd_goal_status(a, load_cfg))
    _add_leaf_flags(p_goal)
    gs = p_goal.add_subparsers(dest="goal_command", required=False)

    s = gs.add_parser("set", help="设定带客观校验命令的长期目标")
    s.add_argument("objective", help="目标说明")
    s.add_argument("--verify", action="extend", nargs="+", default=[], help="必须全部返回 0 的校验命令")
    s.add_argument("--role", default="", help="自动修复派单角色")
    s.add_argument("--max-iter", "--max-iterations", dest="max_iter", type=int, default=5, help="最大自动修复轮次")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_goal_set(a, load_cfg))

    s = gs.add_parser("check", help="实跑目标校验命令并更新达标状态")
    s.add_argument("goal_id", nargs="?", default="", help="目标编号（省略时校验最新活跃目标）")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_goal_check(a, load_cfg))

    s = gs.add_parser("run", help="循环执行『校验→派单修复→复验』直至达标或预算耗尽")
    s.add_argument("goal_id", nargs="?", default="", help="目标编号（省略时运行最新活跃目标）")
    s.add_argument("--role", default="", help="覆盖修复角色")
    s.add_argument("--max-iter", "--max-iterations", dest="max_iter", type=int, default=None, help="覆盖最大修复轮次")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_goal_run(a, load_cfg))

    s = gs.add_parser("stop", help="中止目标循环")
    s.add_argument("goal_id", nargs="?", default="", help="目标编号（省略时停止最新活跃目标）")
    s.add_argument("--reason", default="", help="中止原因")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_goal_stop(a, load_cfg))

    for sub_name in ("status", "list", "show"):
        s = gs.add_parser(sub_name, help="查看目标列表或指定目标详情")
        s.add_argument("goal_id", nargs="?", default="", help="可选目标编号，如 GL-0001")
        _add_leaf_flags(s)
        s.set_defaults(func=lambda a: _cmd_goal_status(a, load_cfg))

    # 4. boost
    p_boost = sub.add_parser("boost", help="/boost 四阶深度排障（复现→查根因→修复→异体独立复查）")
    p_boost.set_defaults(json=False, func=lambda a: _cmd_boost_status(a, load_cfg))
    _add_leaf_flags(p_boost)
    bs = p_boost.add_subparsers(dest="boost_command", required=False)

    s = bs.add_parser("start", help="创建排障单 BS-XXXX")
    s.add_argument("brief", help="缺陷现象或严审目标描述")
    s.add_argument("--role", default="", help="负责复现与修复的作者角色")
    s.add_argument("--reviewer", default="", help="异体独立复查角色（严禁与 role 相同）")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_boost_start(a, load_cfg))

    s = bs.add_parser("reproduce", help="第 1 步：记录或实跑真实复现证据")
    s.add_argument("boost_id", help="排障单编号，如 BS-0001")
    s.add_argument("--cmd", "--check-cmd", dest="cmd", default="", help="复现命令")
    s.add_argument("--output", default="", help="捕获的复现输出")
    s.add_argument("--run", action="store_true", help="在工作区现场执行复现命令")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_boost_reproduce(a, load_cfg))

    s = bs.add_parser("root-cause", help="第 2 步：记录根因定位结论")
    s.add_argument("boost_id", help="排障单编号，如 BS-0001")
    s.add_argument("--hypothesis", "--cause", dest="hypothesis", default="", help="确认的根因解释")
    s.add_argument("--files", action="extend", nargs="+", default=[], help="涉及文件列表")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_boost_root_cause(a, load_cfg))

    s = bs.add_parser("fix", help="第 3 步：提交修复与回归校验（支持 --cmd 与 --check-cmd）")
    s.add_argument("boost_id", help="排障单编号，如 BS-0001")
    s.add_argument("--cmd", "--check-cmd", dest="cmd", default="", help="回归验证命令")
    s.add_argument("--output", default="", help="验证输出摘要")
    s.add_argument("--run", action="store_true", help="在工作区实跑验证命令（必须返回 0）")
    s.add_argument("--files", action="extend", nargs="+", default=[], help="修改的文件列表")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_boost_fix(a, load_cfg))

    s = bs.add_parser("review", help="第 4 步：异体独立复查签字（支持 --run 与 --run-verify）")
    s.add_argument("boost_id", help="排障单编号，如 BS-0001")
    s.add_argument("--verdict", default="pass", help="复查结论：pass | fail")
    s.add_argument("--reviewer", default="", help="复查角色（不得与修复作者相同）")
    s.add_argument("--note", default="", help="复查意见或打回原因")
    s.add_argument("--run", "--run-verify", dest="run_verify", action="store_true", help="实跑工作区 verify_commands")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_boost_review(a, load_cfg))

    for sub_name in ("status", "list", "show"):
        s = bs.add_parser(sub_name, help="查看排障单列表或指定详情")
        s.add_argument("boost_id", nargs="?", default="", help="可选排障单编号，如 BS-0001")
        _add_leaf_flags(s)
        s.set_defaults(func=lambda a: _cmd_boost_status(a, load_cfg))

    # 5. workflow
    p_wf = sub.add_parser("workflow", help="/run-workflow Python 确定性扇出与阶段门禁流水线")
    p_wf.set_defaults(json=False, func=lambda a: _cmd_workflow_status(a, load_cfg))
    _add_leaf_flags(p_wf)
    ws = p_wf.add_subparsers(dest="workflow_command", required=False)

    s = ws.add_parser("run", help="运行 Python 编排脚本或内联 JSON 流水线")
    s.add_argument("script_pos", nargs="?", default="", help="可选位置脚本路径")
    s.add_argument("--script", default="", help="Python 编排脚本路径")
    s.add_argument("--spec-json", default="", help="声明式 JSON 流水线定义")
    s.add_argument("--name", default="", help="流水线运行名称")
    s.add_argument("--args-json", default="", help="传给脚本 args 字典的 JSON")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_workflow_run(a, load_cfg))

    for sub_name in ("status", "list", "show"):
        s = ws.add_parser(sub_name, help="查看流水线运行列表或单条轨迹")
        s.add_argument("wf_id", nargs="?", default="", help="可选流水线编号，如 WF-0001")
        _add_leaf_flags(s)
        s.set_defaults(func=lambda a: _cmd_workflow_status(a, load_cfg))

    # 6. teamwork
    p_tw = sub.add_parser("teamwork", help="/teamwork 跨阶段里程碑交付与人工签字放行")
    p_tw.set_defaults(json=False, func=lambda a: _cmd_teamwork_status(a, load_cfg))
    _add_leaf_flags(p_tw)
    ts = p_tw.add_subparsers(dest="teamwork_command", required=False)

    s = ts.add_parser("create", help="创建多阶段研发项目（阶段 1 激活，后续锁定）")
    s.add_argument("title", help="项目名称")
    s.add_argument("--phases", action="extend", nargs="+", default=[], help="按顺序排列的阶段标题")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_teamwork_create(a, load_cfg))

    s = ts.add_parser("submit", help="提交阶段交付物并校验声明文件真实存在")
    s.add_argument("tw_id", help="项目编号，如 TW-0001")
    s.add_argument("--phase", type=int, default=None, help="1 起始阶段序号（默认当前阶段）")
    s.add_argument("--summary", default="", help="阶段交付摘要")
    s.add_argument("--files", action="extend", nargs="+", default=[], help="工作区内已落盘文件列表")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_teamwork_submit(a, load_cfg))

    s = ts.add_parser("signoff", help="阶段人工签字放行（approve 解锁下一阶段 / rework 打回）")
    s.add_argument("tw_id", help="项目编号，如 TW-0001")
    s.add_argument("--phase", type=int, default=None, help="1 起始阶段序号（默认当前阶段）")
    s.add_argument("--verdict", default="approve", help="签字结论：approve | rework")
    s.add_argument("--by", default="operator", help="签字人标识")
    s.add_argument("--note", default="", help="签字备注")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_teamwork_signoff(a, load_cfg))

    for sub_name in ("status", "list", "show"):
        s = ts.add_parser(sub_name, help="查看多阶段项目状态")
        s.add_argument("tw_id", nargs="?", default="", help="可选项目编号，如 TW-0001")
        _add_leaf_flags(s)
        s.set_defaults(func=lambda a: _cmd_teamwork_status(a, load_cfg))

    # 7. schedule
    p_sc = sub.add_parser("schedule", help="/schedule & /automation 非阻塞 Cron 与倒计时调度")
    p_sc.set_defaults(json=False, func=lambda a: _cmd_schedule_list(a, load_cfg))
    _add_leaf_flags(p_sc)
    scs = p_sc.add_subparsers(dest="schedule_command", required=False)

    s = scs.add_parser("add", help="新增 Cron 周期任务或一次性倒计时提醒")
    s.add_argument("name", help="计划任务名称")
    s.add_argument(
        "--action",
        "--target",
        dest="action_target",
        default="inbox",
        help="触发动作：inbox | swarm:@all | dispatch:<role> | cmd:<shell>",
    )
    s.add_argument("--cron", default="", help="5 段式 Cron 表达式，如 '0 9 * * *'")
    s.add_argument("--in", "--delay", dest="delay", default="", help="相对倒计时，如 30s / 10m / 2h / 1d")
    s.add_argument("--prompt", default="", help="触发时投递的消息或任务说明")
    s.add_argument("--repeat", action="store_true", help="倒计时到期后继续周期重复")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_schedule_add(a, load_cfg))

    s = scs.add_parser("tick", help="非阻塞评估并触发所有已到期任务")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_schedule_tick(a, load_cfg))

    s = scs.add_parser("remove", help="删除指定计划任务")
    s.add_argument("sched_id", help="计划任务编号，如 SC-0001")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_schedule_remove(a, load_cfg))

    for sub_name in ("list", "status"):
        s = scs.add_parser(sub_name, help="列出全部计划任务")
        _add_leaf_flags(s)
        s.set_defaults(func=lambda a: _cmd_schedule_list(a, load_cfg))

    # 8. browser
    p_br = sub.add_parser("browser", help="/browser 双端视口（1440×900 + 390×844）干净 URL 验收")
    p_br.set_defaults(json=False, func=lambda a: _cmd_browser_status(a, load_cfg))
    _add_leaf_flags(p_br)
    brs = p_br.add_subparsers(dest="browser_command", required=False)

    s = brs.add_parser("audit", help="剥离脏参数审查干净 URL（HTTP/H1/img/JSON-LD 去重 + 双端截图）")
    s.add_argument("url", help="待验收页面 URL")
    s.add_argument("--clean-url", action="store_true", help="强制剥离 UTM/缓存穿透查询参数（默认开启）")
    s.add_argument("--no-clean-url", action="store_true", help="保留原始查询参数")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_browser_audit(a, load_cfg))

    s = brs.add_parser("dispatch", help="生成双端视口与交互悬停验收契约并派发给角色")
    s.add_argument("url", help="待验收页面 URL")
    s.add_argument("--brief", default="", help="补充交互校验要求")
    s.add_argument("--role", default="", help="接收派单的目标角色")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_browser_dispatch(a, load_cfg))

    for sub_name in ("status", "list", "show"):
        s = brs.add_parser(sub_name, help="查看浏览器验收记录")
        s.add_argument("br_id", nargs="?", default="", help="可选验收记录编号，如 BR-0001")
        _add_leaf_flags(s)
        s.set_defaults(func=lambda a: _cmd_browser_status(a, load_cfg))

    # 9. learn
    p_ln = sub.add_parser("learn", help="/learn 踩坑经验卡片固化与 /compact 上下文水位检查")
    p_ln.set_defaults(json=False, func=lambda a: _cmd_learn_list(a, load_cfg))
    _add_leaf_flags(p_ln)
    lns = p_ln.add_subparsers(dest="learn_command", required=False)

    s = lns.add_parser("add", help="将排障或架构踩坑沉淀为可复用技能卡")
    s.add_argument("title", help="经验卡标题")
    s.add_argument("--problem", default="", help="故障现象或踩坑表现")
    s.add_argument("--fix", default="", help="经验证的解决动作或铁律")
    s.add_argument("--cause", default="", help="底层根因说明")
    s.add_argument("--role", default="", help="同步写入该角色的技能索引")
    s.add_argument("--tags", action="extend", nargs="+", default=[], help="标签列表")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_learn_add(a, load_cfg))

    s = lns.add_parser("search", help="按关键词检索经验与技能库")
    s.add_argument("query", nargs="*", default=[], help="搜索关键词")
    s.add_argument("--limit", type=int, default=10, help="最多返回条数")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_learn_search(a, load_cfg))

    s = lns.add_parser("list", help="列出技能库中全部经验卡")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_learn_list(a, load_cfg))

    s = lns.add_parser("hygiene", help="检查会话与消息板上下文压力并提示 /compact 与 /learn")
    s.add_argument("--threshold", type=int, default=50, help="触发告警的上下文水位百分比阈值（默认 50）")
    _add_leaf_flags(s)
    s.set_defaults(func=lambda a: _cmd_learn_hygiene(a, load_cfg))
