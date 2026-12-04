"""反重力十大原生模式武器库网页控制台：`/modes`。

采用与控制塔 HQ（`/`）及蜂群看板（`/swarm`）完全一致的 FDE 极简视觉体系：
- 默认 Minimal-White 亮色 + Linear-Dark 暗色，共享 `tower-hq-theme-v2` 与离线 `/assets/pico.css`、`/assets/hq.css`；
- 零外部 CDN、零阴影（`box-shadow: none`）、零渐变、内联 SVG favicon；
- 顶部 4 格 KPI 指标条（进行中方案/目标、活跃排障/阶段研发、生效中定时任务、已沉淀经验技能）；
- 交互式「模式智能选型器」：输入任务描述 → `POST /api/modes/action` `{action: "recommend"}` → 高亮 10 大模式并生成可一键复制的 CLI 与 DSH `/slash` 指令；
- 分栏标签工作台（WAI-ARIA `tablist` + `hidden="until-found"`）：实时管理与操作 `/plan`、`/goal`、`/boost`、`/teamwork`、`/run-workflow`、`/schedule`、`/browser` 与 `/learn`。
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .config import TowerConfig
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
    signoff_phase,
    start_boost,
    stop_goal,
    submit_phase,
)
from .ops_modes import (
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
    tick_schedules,
)


def _as_lines(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        return [line.strip() for line in value.splitlines() if line.strip()]
    return []


def _as_csv_or_lines(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        raw = value.replace("\r\n", "\n")
        parts = raw.split("\n") if "\n" in raw else raw.split(",")
        return [p.strip() for p in parts if p.strip()]
    return []


def _int_field(body: dict[str, Any], *keys: str, default: int | None = None) -> int | None:
    for key in keys:
        if key not in body:
            continue
        raw = body[key]
        if raw is None or raw == "":
            continue
        if isinstance(raw, bool):
            raise TypeError(f"{key} must be an integer, got boolean")
        return int(raw)
    return default


def _display_name(cfg: TowerConfig) -> str:
    """Resolve registered project display name, falling back to cfg.name."""
    try:
        from . import registry

        target = (
            cfg.workspace.resolve()
            if hasattr(cfg.workspace, "resolve")
            else Path(str(cfg.workspace)).resolve()
        )
        for item in registry.load_projects():
            if Path(item["path"]).resolve() == target:
                return item.get("name") or cfg.name
    except Exception:
        pass
    return cfg.name


def build_modes_payload(cfg: TowerConfig) -> dict[str, Any]:
    """Aggregate all 10 modes, live state records, and context hygiene for `GET /api/modes`."""
    modes_res = list_modes()
    plans_list = list_plans(cfg).get("plans", [])
    goals_list = list_goals(cfg).get("goals", [])
    boosts_list = list_boosts(cfg).get("boosts", [])
    tw_list = list_teamwork(cfg).get("teamwork", [])
    wf_list = list_workflows(cfg).get("workflows", [])
    sched_list = list_schedules(cfg).get("schedules", [])
    br_list = list_browser_runs(cfg).get("runs", [])
    lessons_list = list_lessons(cfg).get("lessons", [])
    hygiene = check_context_hygiene(cfg)

    plans_active = sum(1 for p in plans_list if p.get("status") != "executed")
    goals_active = sum(1 for g in goals_list if g.get("status") == "active")
    goals_achieved = sum(1 for g in goals_list if g.get("status") == "achieved")
    boosts_active = sum(1 for b in boosts_list if b.get("stage") != "verified")
    boosts_verified = sum(1 for b in boosts_list if b.get("stage") == "verified")
    tw_active = sum(1 for t in tw_list if t.get("status") != "completed")
    sched_active = sum(1 for s in sched_list if s.get("status") == "active")

    matrix = modes_res.get("matrix", [])
    return {
        "ok": True,
        "project": cfg.name,
        "display_name": _display_name(cfg),
        "workspace": str(cfg.workspace),
        "roles": list(cfg.roles.keys()),
        "modes": matrix,
        "matrix": matrix,
        "plans": plans_list,
        "goals": goals_list,
        "boosts": boosts_list,
        "teamwork": tw_list,
        "workflows": wf_list,
        "schedules": sched_list,
        "browser_runs": br_list,
        "lessons": lessons_list,
        "hygiene": hygiene,
        "kpis": {
            "active_plans_goals": plans_active + goals_active,
            "active_boost_teamwork": boosts_active + tw_active,
            "active_schedules": sched_active,
            "saved_lessons": len(lessons_list),
            "plans_active": plans_active,
            "plans_total": len(plans_list),
            "goals_active": goals_active,
            "goals_achieved": goals_achieved,
            "goals_total": len(goals_list),
            "boosts_active": boosts_active,
            "boosts_verified": boosts_verified,
            "boosts_total": len(boosts_list),
            "teamwork_active": tw_active,
            "teamwork_total": len(tw_list),
            "schedules_active": sched_active,
            "schedules_total": len(sched_list),
            "workflows_total": len(wf_list),
            "browser_total": len(br_list),
            "lessons_total": len(lessons_list),
        },
    }


def handle_modes_action(cfg: TowerConfig, body: dict[str, Any]) -> dict[str, Any]:
    """Dispatch `POST /api/modes/action` mutations and deterministic recommendations."""
    act = str(body.get("action") or "").strip().lower()
    if not act:
        raise ValueError("modes action cannot be empty")

    if act == "recommend":
        text = str(body.get("text") if "text" in body else body.get("query", ""))
        lang = str(body.get("lang") or "zh")
        return recommend_mode(text, lang=lang)

    # ── Plan / Grill Mode ─────────────────────────────────────────────
    if act in ("plan_grill", "grill"):
        brief = str(body.get("brief") or body.get("text") or "")
        title = str(body.get("title") or "")
        questions = _as_lines(body["questions"]) if "questions" in body else None
        return grill(cfg, brief, title=title, questions=questions)

    if act == "plan_answer":
        plan_id = str(body.get("plan_id") or body.get("id") or "")
        answers = body.get("answers")
        if isinstance(answers, str):
            answers = _as_lines(answers)
        return answer_grill(cfg, plan_id, answers)  # type: ignore[arg-type]

    if act == "plan_draft":
        brief = str(body.get("brief") or body.get("text") or "")
        steps = _as_lines(body.get("steps"))
        title = str(body.get("title") or "")
        plan_id = str(body.get("plan_id") or body.get("id") or "")
        files = _as_csv_or_lines(body.get("files")) if "files" in body else None
        verify_cmds = _as_lines(body.get("verify_commands")) if "verify_commands" in body else None
        return draft_plan(
            cfg,
            brief,
            steps,
            title=title,
            plan_id=plan_id,
            files=files,
            verify_commands=verify_cmds,
        )

    if act in ("plan_approve", "approve"):
        plan_id = str(body.get("plan_id") or body.get("id") or "")
        by = str(body.get("by") or "operator")
        note = str(body.get("note") or "")
        return approve_plan(cfg, plan_id, by=by, note=note)

    if act == "plan_execute":
        plan_id = str(body.get("plan_id") or body.get("id") or "")
        via = str(body.get("via") or "swarm")
        role = str(body.get("role") or "")
        return execute_plan(cfg, plan_id, via=via, role=role)

    # ── Goal Mode ─────────────────────────────────────────────────────
    if act == "goal_set":
        objective = str(body.get("objective") or body.get("brief") or body.get("text") or "")
        raw_verify = body.get("verify_commands") if "verify_commands" in body else body.get("verify")
        verify_cmds = _as_lines(raw_verify) if raw_verify is not None else None
        role = str(body.get("role") or "")
        max_iter = _int_field(body, "max_iterations", "max_iter", default=5)
        assert max_iter is not None
        return set_goal(cfg, objective, verify_commands=verify_cmds, role=role, max_iterations=max_iter)

    if act == "goal_check":
        goal_id = str(body.get("goal_id") or body.get("id") or "")
        return check_goal(cfg, goal_id)

    if act == "goal_run":
        goal_id = str(body.get("goal_id") or body.get("id") or "")
        role_override = str(body.get("role") or "").strip()
        max_iter_override = _int_field(body, "max_iterations", "max_iter", default=None)
        if role_override or max_iter_override is not None:
            from .modes_cli import _apply_goal_overrides

            _apply_goal_overrides(
                cfg,
                goal_id,
                role=role_override,
                max_iter=max_iter_override,
            )
        return run_goal(cfg, goal_id)

    if act == "goal_stop":
        goal_id = str(body.get("goal_id") or body.get("id") or "")
        reason = str(body.get("reason") or "")
        return stop_goal(cfg, goal_id, reason=reason)

    # ── Boost 4-Step Mode ─────────────────────────────────────────────
    if act == "boost_start":
        bug_brief = str(body.get("bug_brief") or body.get("brief") or body.get("text") or "")
        role = str(body.get("role") or "")
        reviewer = str(body.get("reviewer") or "")
        return start_boost(cfg, bug_brief, role=role, reviewer=reviewer)

    if act == "boost_reproduce":
        boost_id = str(body.get("boost_id") or body.get("id") or "")
        cmd = str(body.get("cmd") or "")
        output = str(body.get("output") or "")
        run_flag = bool(body.get("run", False))
        return record_reproduce(cfg, boost_id, cmd=cmd, output=output, run=run_flag)

    if act == "boost_root_cause":
        boost_id = str(body.get("boost_id") or body.get("id") or "")
        hypothesis = str(body.get("hypothesis") or "")
        files = _as_csv_or_lines(body.get("files"))
        return record_root_cause(cfg, boost_id, hypothesis=hypothesis, files=files)

    if act == "boost_fix":
        boost_id = str(body.get("boost_id") or body.get("id") or "")
        check_cmd = str(body.get("check_cmd") or body.get("cmd") or "")
        files = _as_csv_or_lines(body.get("files"))
        output = str(body.get("output") or "")
        run_flag = bool(body.get("run", False))
        return record_fix(cfg, boost_id, check_cmd=check_cmd, files=files, output=output, run=run_flag)

    if act == "boost_review":
        boost_id = str(body.get("boost_id") or body.get("id") or "")
        verdict = str(body.get("verdict") or "pass")
        reviewer = str(body.get("reviewer") or "")
        note = str(body.get("note") or "")
        run_verify = bool(body.get("run_verify") or body.get("run", False))
        return record_review(
            cfg,
            boost_id,
            verdict=verdict,
            reviewer=reviewer,
            note=note,
            run_verify=run_verify,
        )

    # ── Teamwork Milestone Mode ───────────────────────────────────────
    if act == "teamwork_create":
        title = str(body.get("title") or "")
        raw_phases = body.get("phases")
        phases: list[Any]
        if isinstance(raw_phases, list):
            phases = raw_phases
        else:
            phases = _as_csv_or_lines(raw_phases)
        return create_teamwork(cfg, title=title, phases=phases)

    if act == "teamwork_submit":
        tw_id = str(body.get("tw_id") or body.get("id") or "")
        phase_idx = _int_field(body, "phase_index", "phase", default=1)
        assert phase_idx is not None
        summary = str(body.get("summary") or "")
        files = _as_csv_or_lines(body.get("files"))
        return submit_phase(cfg, tw_id, phase_index=phase_idx, summary=summary, files=files)

    if act == "teamwork_signoff":
        tw_id = str(body.get("tw_id") or body.get("id") or "")
        phase_idx = _int_field(body, "phase_index", "phase", default=1)
        assert phase_idx is not None
        verdict = str(body.get("verdict") or "approve")
        by = str(body.get("by") or "operator")
        note = str(body.get("note") or "")
        return signoff_phase(cfg, tw_id, phase_index=phase_idx, verdict=verdict, by=by, note=note)

    # ── Workflow Mode ─────────────────────────────────────────────────
    if act == "workflow_run":
        script = str(body.get("script") or "").strip()
        name = str(body.get("name") or "")
        if script:
            return run_workflow_script(cfg, Path(script), name=name)
        spec = body.get("spec")
        if isinstance(spec, str):
            spec = json.loads(spec)
        if not isinstance(spec, dict):
            raise ValueError("workflow_run requires `script` path or `spec` dict")
        return run_workflow_spec(cfg, spec, name=name)

    # ── Schedule Mode ─────────────────────────────────────────────────
    if act == "schedule_add":
        name = str(body.get("name") or "")
        sched_action = str(
            body.get("schedule_action")
            or body.get("target_action")
            or body.get("kind")
            or "inbox"
        )
        cron = str(body.get("cron") or "")
        delay = str(body.get("delay") or body.get("in") or "")
        prompt = str(body.get("prompt") or "")
        repeat = body.get("repeat") if "repeat" in body else None
        return add_schedule(
            cfg,
            name=name,
            action=sched_action,
            cron=cron,
            delay=delay,
            prompt=prompt,
            repeat=repeat,
        )

    if act == "schedule_tick":
        return tick_schedules(cfg)

    if act == "schedule_remove":
        sched_id = str(body.get("sched_id") or body.get("id") or "")
        return remove_schedule(cfg, sched_id)

    # ── Browser Mode ──────────────────────────────────────────────────
    if act == "browser_audit":
        url = str(body.get("url") or "")
        clean_flag = bool(body.get("clean_url", True))
        return audit_url(cfg, url, clean_url=clean_flag)

    if act == "browser_dispatch":
        url = str(body.get("url") or "")
        brief = str(body.get("brief") or "")
        role = str(body.get("role") or "")
        return dispatch_browser(cfg, url, brief=brief, role=role)

    # ── Learn & Hygiene Mode ──────────────────────────────────────────
    if act == "learn_add":
        title = str(body.get("title") or "")
        problem = str(body.get("problem") or "")
        fix = str(body.get("fix") or "")
        cause = str(body.get("cause") or "")
        role = str(body.get("role") or "")
        tags = _as_csv_or_lines(body.get("tags")) if "tags" in body else None
        return record_lesson(
            cfg,
            title=title,
            problem=problem,
            fix=fix,
            cause=cause,
            role=role,
            tags=tags,
        )

    if act == "learn_search":
        query = str(body.get("query") or body.get("text") or "")
        limit = _int_field(body, "limit", default=10)
        assert limit is not None
        return search_lessons(cfg, query=query, limit=limit)

    if act == "learn_hygiene":
        threshold = _int_field(body, "threshold_pct", "threshold", default=50)
        assert threshold is not None
        return check_context_hygiene(cfg, threshold_pct=threshold)

    raise ValueError(f"unknown modes action {act!r}")


LABELS: dict[str, dict[str, str]] = {
    "zh": {
        "page_title": "模式武器库",
        "brand_name": "控制塔 HQ",
        "nav_group_main": "工作区",
        "nav_overview": "今日工作台",
        "nav_swarm": "蜂群协同",
        "nav_modes": "模式武器库",
        "mob_overview": "工作台",
        "mob_swarm": "蜂群",
        "mob_modes": "模式",
        "mob_rec": "选型",
        "theme_light": "亮",
        "theme_dark": "暗",
        "service_ok": "服务正常",
        "service_down": "连接断开",
        "topbar_title": "模式武器库",
        "hygiene_ok": "上下文健康 {p}%",
        "hygiene_warn": "建议 /compact · {p}%",
        "btn_refresh": "刷新",
        "kpi_pg_lbl": "活跃方案 / 目标",
        "kpi_pg_sub": "方案 {p} · 目标 {g}（已达标 {a}）",
        "kpi_bt_lbl": "排障 / 阶段研发",
        "kpi_bt_sub": "四步排障 {b} · 里程碑 {t}",
        "kpi_sc_lbl": "生效定时任务",
        "kpi_sc_sub": "总计 {t} 项 · 流水线 {w} 次",
        "kpi_ln_lbl": "已沉淀技能卡",
        "kpi_ln_sub": "上下文 {p}% · 浏览器验货 {b} 次",
        "rec_title": "模式智能选型器",
        "rec_sub": "输入一句话任务描述，确定性匹配最合适的协作模式，杜绝小改动盲目开集群白耗额度",
        "rec_ph": "例如：跨多天重做结账流程并按阶段签字推进，或偶现死锁需要复现查根因…",
        "rec_btn": "智能推荐",
        "preset_boost": "偶现死锁 Bug 复现查根因",
        "preset_swarm": "多个独立页面并行改版",
        "preset_goal": "通宵跑测试直到全绿达标",
        "preset_browser": "实测干净 URL 1440×900 与 390×844",
        "rec_badge": "推荐模式",
        "rec_cli_lbl": "终端 CLI 命令",
        "rec_dsh_lbl": "DSH 对话指令 / 工具",
        "btn_copy": "复制",
        "btn_copied": "已复制",
        "btn_open_tab": "进入工作台 →",
        "tab_matrix": "10 大模式矩阵",
        "tab_plans": "方案追问 /plan",
        "tab_goals": "死磕目标 /goal",
        "tab_boosts": "四步排障 /boost",
        "tab_teamwork": "里程碑 /teamwork",
        "tab_schedules": "定时巡检 /schedule",
        "tab_browser": "真机验货 /browser",
        "tab_learn": "经验沉淀 /learn",
        "col_scenario": "适用场景",
        "col_principle": "核心铁律",
        "plan_grill_title": "发起需求边界追问（/grill-me）",
        "plan_draft_title": "起草分步执行方案（/plan draft）",
        "plan_list_title": "方案单列表",
        "lbl_title_opt": "标题（可选）",
        "lbl_plan_id_opt": "关联方案单号（可选，如 PL-0001）",
        "lbl_brief": "需求描述",
        "lbl_steps": "分步清单（每行一步）",
        "btn_grill": "生成追问单",
        "btn_draft": "保存方案草案",
        "btn_approve": "签字批准 (Approve)",
        "btn_execute": "执行方案 (Execute)",
        "empty_plans": "暂无方案单。复杂需求先在左侧发起 /grill-me 或起草分步方案，获批后再执行。",
        "goal_form_title": "设立可验证目标（/goal set）",
        "goal_list_title": "长期目标单",
        "lbl_objective": "目标说明",
        "lbl_verify_cmds": "客观验证命令（必填，每行一条）",
        "lbl_goal_role": "修复角色（可选，如 backend）",
        "lbl_max_iter": "最大修复轮数",
        "btn_goal_set": "创建目标",
        "btn_goal_check": "实跑验证 (Check)",
        "btn_goal_run": "自动死磕 (Run)",
        "btn_goal_stop": "停止",
        "empty_goals": "暂无目标单。设定带客观验证命令的目标后，可随时触发真实校验。",
        "boost_form_title": "开启四步深度排障（/boost start）",
        "boost_step_title": "推进排障阶段（复现 → 根因 → 修复 → 异体复查）",
        "boost_list_title": "排障单列表",
        "lbl_bug_brief": "缺陷现象描述",
        "lbl_role": "修复角色（如 backend）",
        "lbl_reviewer": "独立复查角色（严禁与修复同人）",
        "btn_boost_start": "创建排障单",
        "btn_boost_repro": "记录复现 (Reproduce)",
        "btn_boost_rc": "登记根因 (Root Cause)",
        "btn_boost_fix": "提交修复 (Fix)",
        "btn_boost_pass": "复查通过 (Pass)",
        "btn_boost_fail": "打回返工 (Fail)",
        "ph_boost_cmd": "复现命令，如 pytest -k race",
        "ph_boost_out": "复现输出（勾选实跑时自动捕获）",
        "ph_boost_hyp": "确认的根因结论",
        "ph_boost_files": "关联文件（逗号分隔，可选）",
        "ph_boost_fix_cmd": "回归验证命令（必须返回 0）",
        "ph_boost_note": "复查意见或打回原因（可选）",
        "lbl_run_ws": "实跑命令",
        "empty_boosts": "暂无排障单。遇到棘手缺陷可在此强制走完「复现 → 查根因 → 修复 → 独立复查」四步闭环。",
        "tw_form_title": "新建多阶段里程碑（/teamwork create）",
        "tw_list_title": "里程碑项目与流水线记录",
        "lbl_tw_title": "项目名称",
        "lbl_tw_phases": "阶段划分（每行一个阶段）",
        "btn_tw_create": "创建里程碑",
        "btn_tw_submit": "提交阶段产物",
        "btn_tw_approve": "签字放行 (Approve)",
        "btn_tw_rework": "打回返工 (Rework)",
        "ph_tw_summary": "阶段交付摘要…",
        "ph_tw_files": "已落盘文件（逗号分隔，可选）",
        "default_tw_summary": "阶段交付物已备齐，申请签字验收",
        "empty_teamwork": "暂无跨阶段研发项目。创建后仅解锁第 1 阶段，签字放行后自动解锁下一阶段。",
        "sched_form_title": "新增非阻塞定时任务（/schedule add）",
        "sched_list_title": "定时与倒计时队列",
        "lbl_sched_name": "任务名称",
        "lbl_sched_action": "触发动作（inbox / swarm:@all / cmd:...）",
        "lbl_sched_cron": "Cron 表达式（与倒计时二选一）",
        "lbl_sched_delay": "一次性倒计时（如 15m、2h）",
        "lbl_sched_prompt": "提醒文案或消息内容",
        "btn_sched_add": "注册定时任务",
        "btn_sched_tick": "立即巡检触发 (Tick)",
        "btn_sched_rm": "移除",
        "empty_schedules": "暂无定时任务。支持标准 5 段 Cron 或一次性倒计时（零 shell sleep 阻塞）。",
        "br_form_title": "干净 URL 视觉与结构审计（/browser audit）",
        "br_list_title": "浏览器验货报告",
        "lbl_br_url": "目标页面 URL（自动剥离 UTM / 缓存参数）",
        "lbl_br_clean": "强制剥离追踪与缓存查询参数",
        "btn_br_audit": "执行页面审计",
        "empty_browser": "暂无浏览器验货记录。输入 URL 可自动检查状态码、H1、裂图、JSON-LD 重复及双端截图。",
        "ln_form_title": "沉淀踩坑经验技能卡（/learn add）",
        "ln_list_title": "共享技能与经验库（.tower/skills/）",
        "hygiene_card_title": "150k 上下文卫生巡检（/compact & /learn）",
        "lbl_ln_title": "经验标题",
        "lbl_ln_problem": "问题现象",
        "lbl_ln_cause": "根因分析（可选）",
        "lbl_ln_fix": "解决步骤与防回流规范",
        "lbl_ln_tags": "标签（逗号分隔，可选）",
        "btn_ln_add": "写入技能库",
        "empty_lessons": "暂无沉淀技能卡。解决棘手问题后记录在此，后续同角色派单将自动注入技能索引。",
        "toast_ok": "操作已完成",
        "toast_err": "操作失败：{err}",
    },
    "en": {
        "page_title": "Native Modes Suite",
        "brand_name": "Control Tower",
        "nav_group_main": "Workspace",
        "nav_overview": "Today's Desk",
        "nav_swarm": "Swarm Board",
        "nav_modes": "Modes Suite",
        "mob_overview": "Desk",
        "mob_swarm": "Swarm",
        "mob_modes": "Modes",
        "mob_rec": "Match",
        "theme_light": "Light",
        "theme_dark": "Dark",
        "service_ok": "Online",
        "service_down": "Offline",
        "topbar_title": "Native Modes Suite",
        "hygiene_ok": "Context {p}%",
        "hygiene_warn": "Run /compact · {p}%",
        "btn_refresh": "Refresh",
        "kpi_pg_lbl": "Active Plans / Goals",
        "kpi_pg_sub": "Plans {p} · Goals {g} ({a} achieved)",
        "kpi_bt_lbl": "Active Boost / Teamwork",
        "kpi_bt_sub": "Boosts {b} · Teamwork {t}",
        "kpi_sc_lbl": "Active Schedules",
        "kpi_sc_sub": "Total {t} · Workflows {w}",
        "kpi_ln_lbl": "Saved Skills / Lessons",
        "kpi_ln_sub": "Context {p}% · Browser QA {b}",
        "rec_title": "Intelligent Mode Recommender",
        "rec_sub": "Describe your task to match the right Antigravity mode and avoid wasting cluster tokens on single-file edits",
        "rec_ph": "e.g. Phased multi-day checkout overhaul with milestone sign-offs, or reproduce a flaky deadlock…",
        "rec_btn": "Recommend Mode",
        "preset_boost": "Reproduce & root-cause flaky bug",
        "preset_swarm": "Parallel multi-page UI overhaul",
        "preset_goal": "Run overnight until tests pass",
        "preset_browser": "Clean URL 1440×900 & 390×844 audit",
        "rec_badge": "Recommended",
        "rec_cli_lbl": "Terminal CLI Command",
        "rec_dsh_lbl": "DSH Slash & Tool",
        "btn_copy": "Copy",
        "btn_copied": "Copied",
        "btn_open_tab": "Open Workbench →",
        "tab_matrix": "10-Mode Matrix",
        "tab_plans": "Plans /plan",
        "tab_goals": "Goals /goal",
        "tab_boosts": "Bug Hunt /boost",
        "tab_teamwork": "Teamwork /teamwork",
        "tab_schedules": "Schedules /schedule",
        "tab_browser": "Browser QA /browser",
        "tab_learn": "Lessons /learn",
        "col_scenario": "When to Use",
        "col_principle": "Operating Rule",
        "plan_grill_title": "Boundary Interview (/grill-me)",
        "plan_draft_title": "Draft Numbered Plan (/plan draft)",
        "plan_list_title": "Plans",
        "lbl_title_opt": "Title (optional)",
        "lbl_plan_id_opt": "Target Plan ID (optional, e.g. PL-0001)",
        "lbl_brief": "Requirement Brief",
        "lbl_steps": "Numbered Steps (one per line)",
        "btn_grill": "Start Grill",
        "btn_draft": "Save Draft",
        "btn_approve": "Approve Plan",
        "btn_execute": "Execute Plan",
        "empty_plans": "No plans yet. Clarify boundaries with /grill-me or draft steps before execution.",
        "goal_form_title": "Set Verifiable Goal (/goal set)",
        "goal_list_title": "Goals",
        "lbl_objective": "Objective",
        "lbl_verify_cmds": "Verification Commands (required, one per line)",
        "lbl_goal_role": "Repair Role (optional, e.g. backend)",
        "lbl_max_iter": "Max Repair Iterations",
        "btn_goal_set": "Create Goal",
        "btn_goal_check": "Run Check",
        "btn_goal_run": "Run Loop",
        "btn_goal_stop": "Stop",
        "empty_goals": "No goals yet. Every goal requires at least one objective verification command.",
        "boost_form_title": "Start 4-Step Bug Hunt (/boost start)",
        "boost_step_title": "Advance Stage (Reproduce → Root Cause → Fix → Review)",
        "boost_list_title": "Boost Runs",
        "lbl_bug_brief": "Bug Symptom Brief",
        "lbl_role": "Author Role (e.g. backend)",
        "lbl_reviewer": "Independent Reviewer (must differ from author)",
        "btn_boost_start": "Start Boost",
        "btn_boost_repro": "Reproduce",
        "btn_boost_rc": "Record Root Cause",
        "btn_boost_fix": "Submit Fix",
        "btn_boost_pass": "Approve (Pass)",
        "btn_boost_fail": "Reject (Rework)",
        "ph_boost_cmd": "Repro command, e.g. pytest -k race",
        "ph_boost_out": "Captured output (auto when Run checked)",
        "ph_boost_hyp": "Confirmed root-cause hypothesis",
        "ph_boost_files": "Files (comma-separated, optional)",
        "ph_boost_fix_cmd": "Fix check command (must exit 0)",
        "ph_boost_note": "Review note or rework reason (optional)",
        "lbl_run_ws": "Run in workspace",
        "empty_boosts": "No boost bug hunts yet. Enforces Reproduce → Root Cause → Fix → Independent Review.",
        "tw_form_title": "Create Phased Roadmap (/teamwork create)",
        "tw_list_title": "Teamwork Milestones & Workflows",
        "lbl_tw_title": "Project Title",
        "lbl_tw_phases": "Phases (one per line)",
        "btn_tw_create": "Create Roadmap",
        "btn_tw_submit": "Submit Deliverable",
        "btn_tw_approve": "Approve Phase",
        "btn_tw_rework": "Request Rework",
        "ph_tw_summary": "Phase deliverable summary…",
        "ph_tw_files": "Delivered files (comma-separated, optional)",
        "default_tw_summary": "Phase deliverable ready for sign-off",
        "empty_teamwork": "No phased teamwork projects yet. Phase 1 starts active while later phases stay locked until sign-off.",
        "sched_form_title": "Add Non-Blocking Schedule (/schedule add)",
        "sched_list_title": "Schedules & Timers",
        "lbl_sched_name": "Schedule Name",
        "lbl_sched_action": "Action (inbox / swarm:@all / cmd:...)",
        "lbl_sched_cron": "5-Field Cron (mutually exclusive with timer)",
        "lbl_sched_delay": "One-Shot Timer (e.g. 15m, 2h)",
        "lbl_sched_prompt": "Prompt / Message",
        "btn_sched_add": "Add Schedule",
        "btn_sched_tick": "Tick Due Now",
        "btn_sched_rm": "Remove",
        "empty_schedules": "No schedules registered. Supports 5-field Cron and one-shot countdown timers without shell sleep.",
        "br_form_title": "Clean-URL Visual & SEO Audit (/browser audit)",
        "br_list_title": "Browser Verification Runs",
        "lbl_br_url": "Target URL (strips UTM / cache params)",
        "lbl_br_clean": "Strip tracking & cache query parameters",
        "btn_br_audit": "Audit URL",
        "empty_browser": "No browser runs yet. Audits HTTP status, H1, broken images, duplicate JSON-LD, and dual viewports.",
        "ln_form_title": "Persist Lesson Card (/learn add)",
        "ln_list_title": "Shared Skill & Lesson Library (.tower/skills/)",
        "hygiene_card_title": "150k Context Hygiene (/compact & /learn)",
        "lbl_ln_title": "Lesson Title",
        "lbl_ln_problem": "Problem Symptom",
        "lbl_ln_cause": "Root Cause (optional)",
        "lbl_ln_fix": "Fix Steps & Guardrail",
        "lbl_ln_tags": "Tags (comma-separated, optional)",
        "btn_ln_add": "Save Lesson",
        "empty_lessons": "No lessons saved yet. Captured lessons automatically feed future role skill indexes.",
        "toast_ok": "Action completed",
        "toast_err": "Action failed: {err}",
    },
}


PAGE = r"""<!doctype html>
<html lang="__LANG__" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<script id="fouc">
try {
  var _qs = new URLSearchParams(location.search);
  var _th = _qs.get("theme") || localStorage.getItem("tower-hq-theme-v2") || "light";
  if (_th !== "dark" && _th !== "light") _th = "light";
  document.documentElement.setAttribute("data-theme", _th);
  var _mc = document.querySelector('meta[name="color-scheme"]');
  if (_mc) _mc.content = _th;
} catch (_) {}
</script>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%23111113'/%3E%3Ctext x='16' y='21' text-anchor='middle' font-family='ui-monospace,monospace' font-size='16' font-weight='700' fill='%23ffffff'%3ET%3C/text%3E%3C/svg%3E">
<link rel="stylesheet" href="/assets/pico.css">
<link rel="stylesheet" href="/assets/hq.css">
<title>__NAME__ — 模式武器库</title>
<style>
  *, *::before, *::after {
    box-shadow:none!important;
    text-shadow:none!important;
  }

  .modes-inner {
    max-width: 1180px;
    margin: 0 auto;
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 18px;
    min-width: 0;
  }

  .tb-proj-chip {
    display: inline-flex;
    align-items: center;
    height: 22px;
    padding: 0 8px;
    border-radius: 5px;
    border: 1px solid var(--border);
    background: var(--muted);
    color: var(--muted-fg);
    font: 500 11.5px/1 var(--mono);
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .md-hygiene-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 30px;
    padding: 0 10px;
    border-radius: var(--r-sm);
    border: 1px solid var(--border);
    background: var(--muted);
    color: var(--fg);
    font: 500 12px/1 var(--sans);
    white-space: nowrap;
  }

  .md-hygiene-pill.is-ok {
    border-color: var(--ok-border);
    background: var(--ok-bg);
    color: var(--dot-ok);
  }

  .md-hygiene-pill.is-warn {
    border-color: var(--warn-border);
    background: var(--warn-bg);
    color: var(--dot-warn);
  }

  .md-toast {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 9px 14px;
    border-radius: var(--r-md);
    border: 1px solid var(--border);
    background: var(--muted);
    color: var(--fg);
    font-size: 13px;
    line-height: 1.4;
  }

  .md-toast.is-ok {
    border-color: var(--ok-border);
    background: var(--ok-bg);
  }

  .md-toast.is-err {
    border-color: var(--destructive-border);
    background: var(--destructive-bg);
    color: var(--destructive);
  }

  .md-toast-msg {
    flex: 1 1 auto;
    min-width: 0;
    word-break: break-word;
  }

  .md-toast-close {
    display: inline-flex !important;
    align-items: center;
    justify-content: center;
    width: 22px !important;
    height: 22px !important;
    padding: 0 !important;
    margin: 0 !important;
    border: 0 !important;
    border-radius: 4px !important;
    background: transparent !important;
    color: var(--muted-fg) !important;
  }

  /* ── 4-KPI Strip ───────────────────────────────────────────────── */
  .kpi-strip.kpi-4 {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }

  .md-kpi-cell {
    cursor: pointer !important;
  }

  /* ── Mode Recommender Card ─────────────────────────────────────── */
  .md-rec-card {
    padding: 20px 22px !important;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .md-rec-h1 {
    font-size: 18px !important;
    font-weight: 650 !important;
    color: var(--fg) !important;
    letter-spacing: -0.02em;
    line-height: 1.3 !important;
  }

  .md-rec-sub {
    font-size: 13px !important;
    color: var(--muted-fg) !important;
    margin-top: 3px !important;
  }

  .md-rec-form {
    display: flex;
    gap: 10px;
    align-items: center;
    flex-wrap: wrap;
  }

  .md-input,
  .md-select,
  .md-textarea {
    width: 100% !important;
    margin: 0 !important;
    border-radius: var(--r-sm) !important;
    border: 1px solid var(--input) !important;
    background: var(--bg) !important;
    color: var(--fg) !important;
    font: 400 13.5px/1.45 var(--sans) !important;
    transition: border-color 140ms var(--ease);
  }

  .md-input,
  .md-select {
    height: 36px !important;
    padding: 0 11px !important;
  }

  .md-textarea {
    padding: 8px 11px !important;
    min-height: 68px;
    resize: vertical;
  }

  .md-input:focus,
  .md-select:focus,
  .md-textarea:focus {
    border-color: var(--ring) !important;
  }

  .md-rec-input-wrap {
    flex: 1 1 320px;
    min-width: 0;
  }

  #recBtn {
    width: auto !important;
    flex: 0 0 auto;
  }

  .md-presets {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .md-preset-btn {
    display: inline-flex !important;
    align-items: center;
    height: 27px !important;
    padding: 0 10px !important;
    margin: 0 !important;
    border-radius: 999px !important;
    border: 1px solid var(--border) !important;
    background: var(--muted) !important;
    color: var(--muted-fg) !important;
    font: 500 12px/1 var(--sans) !important;
    transition: border-color 140ms var(--ease), color 140ms var(--ease), background-color 140ms var(--ease);
  }

  .md-preset-btn:hover {
    color: var(--fg) !important;
    border-color: var(--ring) !important;
    background: var(--accent) !important;
  }

  .md-rec-result {
    border: 1px solid var(--ok-border);
    background: var(--ok-bg);
    border-radius: var(--r-md);
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .md-rec-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .md-rec-mode {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .md-rec-slash {
    font: 600 14px/1.2 var(--mono);
    color: var(--fg);
  }

  .md-rec-reason {
    font-size: 13.5px;
    color: var(--fg);
    line-height: 1.5;
  }

  .md-cmd-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  .md-cmd-box {
    border: 1px solid var(--border);
    border-radius: var(--r-sm);
    background: var(--card);
    padding: 9px 11px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
  }

  .md-cmd-hd {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    font-weight: 500;
    color: var(--muted-fg);
  }

  .md-cmd-code {
    font: 500 12px/1.45 var(--mono);
    color: var(--fg);
    word-break: break-all;
    white-space: pre-wrap;
  }

  .md-copy-btn {
    height: 23px !important;
    padding: 0 8px !important;
    font-size: 11.5px !important;
  }

  /* ── Accessible WAI-ARIA Single-Row Tablist ────────────────────── */
  .md-tabs-shell {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    overflow: hidden;
  }

  .md-tablist {
    display: flex;
    align-items: stretch;
    overflow-x: auto;
    scrollbar-width: thin;
    scroll-snap-type: inline proximity;
    border-bottom: 1px solid var(--border);
    background: var(--muted);
    padding: 0 6px;
    gap: 0;
  }

  .md-tab {
    position: relative;
    flex: 0 0 auto;
    scroll-snap-align: start;
    display: inline-flex !important;
    align-items: center;
    gap: 5px;
    height: 42px !important;
    padding: 0 9px !important;
    margin: 0 !important;
    border: 0 !important;
    border-radius: 0 !important;
    background: transparent !important;
    color: var(--muted-fg) !important;
    font: 500 12.5px/1 var(--sans) !important;
    white-space: nowrap;
    transition: color 140ms var(--ease);
  }

  .md-tab:hover {
    color: var(--fg) !important;
  }

  .md-tab[aria-selected="true"] {
    color: var(--fg) !important;
  }

  .md-tab[aria-selected="true"]::after {
    content: "";
    position: absolute;
    inset: auto 0 0;
    border-block-end: 2px solid var(--fg);
  }

  .md-tab-count {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 17px;
    height: 17px;
    padding: 0 4px;
    border-radius: 4px;
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--muted-fg);
    font: 600 10.5px/1 var(--mono);
    font-variant-numeric: tabular-nums;
  }

  /* Place all panels in one grid cell; style only child wrapper so hidden="until-found" renders zero box */
  .md-panels-stage {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    align-items: start;
  }

  .md-tabpanel {
    grid-area: 1 / 1;
    min-width: 0;
  }

  .md-tabpanel[hidden] {
    pointer-events: none;
  }

  @supports (content-visibility: hidden) {
    .md-tabpanel[hidden="until-found"] {
      display: revert !important;
    }
  }

  .md-panel-inner {
    padding: 20px;
    display: flex;
    flex-direction: column;
    gap: 18px;
    min-width: 0;
  }

  /* ── 10-Mode Matrix Grid ───────────────────────────────────────── */
  .md-matrix-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }

  .md-mode-card {
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--bg);
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 0;
    transition: border-color 140ms var(--ease);
  }

  .md-mode-card.is-recommended {
    border-color: var(--dot-ok);
    background: var(--ok-bg);
  }

  .md-mode-hd {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
  }

  .md-mode-slash {
    font: 600 13.5px/1.3 var(--mono);
    color: var(--fg);
  }

  .md-mode-tool {
    font: 500 11.5px/1 var(--mono);
    color: var(--muted-fg);
    padding: 3px 7px;
    border-radius: 4px;
    border: 1px solid var(--border);
    background: var(--card);
  }

  .md-mode-scenario {
    font-size: 13.5px;
    font-weight: 600;
    color: var(--fg);
    line-height: 1.4;
  }

  .md-mode-principle {
    font-size: 13px;
    color: var(--muted-fg);
    line-height: 1.45;
  }

  .md-mode-cli {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 7px 9px;
    border-radius: var(--r-sm);
    border: 1px solid var(--border);
    background: var(--card);
    font: 500 11.5px/1.4 var(--mono);
    color: var(--fg);
    min-width: 0;
  }

  .md-mode-cli code {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    background: transparent !important;
    padding: 0 !important;
    color: inherit !important;
  }

  /* ── Workbench 2-Column Layout (Form + Live Items) ─────────────── */
  .md-workbench {
    display: grid;
    grid-template-columns: 360px minmax(0, 1fr);
    gap: 18px;
    align-items: start;
  }

  .md-form-stack {
    display: flex;
    flex-direction: column;
    gap: 14px;
    min-width: 0;
  }

  .md-box {
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--bg);
    padding: 15px 16px;
    display: flex;
    flex-direction: column;
    gap: 11px;
    min-width: 0;
  }

  .md-box-h3 {
    font-size: 14px !important;
    font-weight: 600 !important;
    color: var(--fg) !important;
    line-height: 1.35 !important;
  }

  .md-field {
    display: flex;
    flex-direction: column;
    gap: 5px;
  }

  .md-field label {
    font-size: 12.5px;
    font-weight: 500;
    color: var(--muted-fg);
    margin: 0 !important;
  }

  .md-check-row {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 13px;
    color: var(--fg);
  }

  .md-check-row input[type="checkbox"] {
    width: 16px !important;
    height: 16px !important;
    margin: 0 !important;
  }

  .md-list-col {
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
  }

  .md-list-hd {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .md-item-card {
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--bg);
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 9px;
  }

  .md-item-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
  }

  .md-item-id {
    font: 600 12px/1 var(--mono);
    color: var(--muted-fg);
  }

  .md-item-title {
    font-size: 14px;
    font-weight: 600;
    color: var(--fg);
    line-height: 1.4;
  }

  .md-item-meta {
    font-size: 13px;
    color: var(--muted-fg);
    line-height: 1.5;
    word-break: break-word;
  }

  .md-status-pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 22px;
    padding: 0 8px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--fg);
    font: 500 11.5px/1 var(--mono);
  }

  .md-status-pill.is-ok {
    border-color: var(--ok-border);
    background: var(--ok-bg);
    color: var(--dot-ok);
  }

  .md-status-pill.is-warn {
    border-color: var(--warn-border);
    background: var(--warn-bg);
    color: var(--dot-warn);
  }

  .md-status-pill.is-err {
    border-color: var(--destructive-border);
    background: var(--destructive-bg);
    color: var(--destructive);
  }

  .md-steps-list {
    padding-left: 18px !important;
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 13px;
    color: var(--fg);
  }

  .md-stage-track {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .md-stage-node {
    font: 500 11.5px/1 var(--mono);
    padding: 4px 8px;
    border-radius: 4px;
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--muted-fg);
  }

  .md-stage-node.is-done {
    border-color: var(--ok-border);
    background: var(--ok-bg);
    color: var(--dot-ok);
  }

  .md-stage-node.is-cur {
    border-color: var(--ring);
    color: var(--fg);
    font-weight: 600;
  }

  .md-actions-row {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    padding-top: 2px;
  }

  .md-actions-row button,
  .md-inline-row button {
    width: auto !important;
    flex: 0 0 auto;
  }

  .md-inline-stage {
    border-top: 1px solid var(--border);
    padding-top: 9px;
    display: flex;
    flex-direction: column;
    gap: 7px;
  }

  .md-inline-row {
    display: flex;
    align-items: center;
    gap: 7px;
    flex-wrap: wrap;
  }

  .md-input-sm {
    height: 31px !important;
    padding: 0 9px !important;
    font-size: 12.5px !important;
    flex: 1 1 150px;
    width: auto !important;
    min-width: 110px;
  }

  .md-select-sm {
    height: 31px !important;
    padding: 0 26px 0 9px !important;
    font-size: 12.5px !important;
    width: auto !important;
    flex: 0 0 auto;
  }

  .md-empty {
    border: 1px dashed var(--border);
    border-radius: var(--r-md);
    padding: 24px 18px;
    text-align: center;
    color: var(--muted-fg);
    font-size: 13.5px;
    line-height: 1.5;
  }

  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
      transition: none !important;
      animation: none !important;
    }
  }

  @media (max-width: 960px) {
    .kpi-strip.kpi-4 {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .kpi-strip.kpi-4 .kpi-cell:nth-child(2) {
      border-right: 0 !important;
    }
    .kpi-strip.kpi-4 .kpi-cell:nth-child(1),
    .kpi-strip.kpi-4 .kpi-cell:nth-child(2) {
      border-bottom: 1px solid var(--border) !important;
    }
    .md-matrix-grid,
    .md-cmd-grid,
    .md-workbench {
      grid-template-columns: minmax(0, 1fr);
    }
  }

  @media (max-width: 540px) {
    .kpi-strip.kpi-4 {
      grid-template-columns: minmax(0, 1fr);
    }
    .kpi-strip.kpi-4 .kpi-cell {
      border-right: 0 !important;
      border-bottom: 1px solid var(--border) !important;
    }
    .kpi-strip.kpi-4 .kpi-cell:last-child {
      border-bottom: 0 !important;
    }
    .md-panel-inner {
      padding: 14px;
    }
    #recBtn {
      width: 100% !important;
      flex: 1 1 100%;
    }
  }
</style>
</head>
<body>
<div class="app-shell" id="appShell">
  <div class="mobile-backdrop" id="mobileBackdrop" aria-hidden="true"></div>

  <aside class="fde-sidebar" id="sidebar" aria-label="Sidebar navigation">
    <div class="sb-top">
      <div class="sb-brand">
        <span class="logochip" id="mark" aria-hidden="true">__MARK__</span>
        <div class="sb-brand-meta">
          <span class="sb-brand-name" id="sbBrandName">控制塔 HQ</span>
          <span class="sb-brand-sub" id="sbBrandSub">__NAME__</span>
        </div>
        <button type="button" class="sb-mobile-close" id="mobileCloseBtn" aria-label="Close menu">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>
        </button>
      </div>

      <nav class="sb-nav" aria-label="Workspace navigation">
        <div class="sb-group">
          <div class="sb-group-label" id="navGroupMain">工作区</div>
          <a class="sb-item" href="/?lang=__QLANG__" id="navOverviewLink" data-keep-qs="1">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>
            <span class="sb-label" id="navOverviewText">今日工作台</span>
          </a>
          <a class="sb-item" href="/swarm?lang=__QLANG__" id="swarmLink" data-keep-qs="1">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.59 13.51 6.83 3.98M15.41 6.51l-6.82 3.98"/></svg>
            <span class="sb-label" id="navSwarmText">蜂群协同</span>
          </a>
          <a class="sb-item is-active" href="/modes?lang=__QLANG__" id="modesLink" data-keep-qs="1" aria-current="page">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
            <span class="sb-label" id="modesText">模式武器库</span>
          </a>
        </div>
      </nav>
    </div>

    <div class="sb-footer">
      <div class="sb-status">
        <span class="status-dot ok" id="liveDot" aria-hidden="true"></span>
        <span id="liveText">服务正常</span>
        <span class="clock-txt tnum" id="clock">—</span>
      </div>
      <div class="sb-controls">
        <div class="seg" aria-label="Language and theme preferences">
          <div class="seg-group">
            <a href="?lang=zh" data-lang="zh" id="langZhLink">中文</a>
            <a href="?lang=en" data-lang="en" id="langEnLink">EN</a>
          </div>
          <span class="seg-sep" aria-hidden="true"></span>
          <div class="seg-group">
            <button type="button" data-theme-choice="light" id="themeLightBtn">亮</button>
            <button type="button" data-theme-choice="dark" id="themeDarkBtn">暗</button>
          </div>
        </div>
      </div>
    </div>
  </aside>

  <div class="app-main-col">
    <header class="fde-topbar">
      <div class="tb-left">
        <button type="button" class="icon-btn tb-mobile-menu" id="mobileMenuBtn" aria-label="Open menu">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg>
        </button>
        <button type="button" class="icon-btn tb-desktop-toggle" id="sidebarToggleBtn" aria-label="Toggle sidebar">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/></svg>
        </button>
        <span class="tb-divider" aria-hidden="true"></span>
        <div class="tb-crumb">
          <span class="tb-crumb-view" id="modesTopTitle">模式武器库</span>
          <span class="tb-proj-chip" id="projBadge">__NAME__</span>
        </div>
      </div>

      <div class="tb-right">
        <span class="md-hygiene-pill is-ok" id="hygienePill">
          <span class="status-dot ok" id="hygieneDot" aria-hidden="true"></span>
          <span id="hygieneText" class="tnum">上下文健康 0%</span>
        </span>
        <button type="button" class="btn-outline btn-sm" id="btnRefresh">刷新</button>
      </div>
    </header>

    <main class="fde-content" id="mainScroll">
      <div class="modes-inner">
        <div class="md-toast" id="toast" role="status" aria-live="polite" hidden>
          <span class="status-dot" id="toastDot" aria-hidden="true"></span>
          <span class="md-toast-msg" id="toastMsg"></span>
          <button type="button" class="md-toast-close" id="toastClose" aria-label="Dismiss">×</button>
        </div>

        <section class="kpi-strip kpi-4" aria-label="Modes KPIs">
          <button type="button" class="kpi-cell md-kpi-cell" data-jump-tab="plans">
            <div class="kpi-cell-top">
              <span class="kpi-cell-label" id="kpiPgLbl">活跃方案 / 目标</span>
              <span class="status-dot ok" id="kpiPgDot" aria-hidden="true"></span>
            </div>
            <div class="kpi-cell-val tnum" id="kpiPgVal">0</div>
            <div class="kpi-cell-sub" id="kpiPgSub">方案 0 · 目标 0（已达标 0）</div>
          </button>

          <button type="button" class="kpi-cell md-kpi-cell" data-jump-tab="boosts">
            <div class="kpi-cell-top">
              <span class="kpi-cell-label" id="kpiBtLbl">排障 / 阶段研发</span>
              <span class="status-dot ok" id="kpiBtDot" aria-hidden="true"></span>
            </div>
            <div class="kpi-cell-val tnum" id="kpiBtVal">0</div>
            <div class="kpi-cell-sub" id="kpiBtSub">四步排障 0 · 里程碑 0</div>
          </button>

          <button type="button" class="kpi-cell md-kpi-cell" data-jump-tab="schedules">
            <div class="kpi-cell-top">
              <span class="kpi-cell-label" id="kpiScLbl">生效定时任务</span>
              <span class="status-dot ok" id="kpiScDot" aria-hidden="true"></span>
            </div>
            <div class="kpi-cell-val tnum" id="kpiScVal">0</div>
            <div class="kpi-cell-sub" id="kpiScSub">总计 0 项 · 流水线 0 次</div>
          </button>

          <button type="button" class="kpi-cell md-kpi-cell" data-jump-tab="learn">
            <div class="kpi-cell-top">
              <span class="kpi-cell-label" id="kpiLnLbl">已沉淀技能卡</span>
              <span class="status-dot ok" id="kpiLnDot" aria-hidden="true"></span>
            </div>
            <div class="kpi-cell-val tnum" id="kpiLnVal">0</div>
            <div class="kpi-cell-sub" id="kpiLnSub">上下文 0% · 浏览器验货 0 次</div>
          </button>
        </section>

        <section class="fde-card md-rec-card" aria-labelledby="recTitle">
          <div>
            <h1 class="md-rec-h1" id="recTitle">模式智能选型器</h1>
            <p class="md-rec-sub" id="recSub">输入一句话任务描述，确定性匹配最合适的协作模式，杜绝小改动盲目开集群白耗额度</p>
          </div>
          <form class="md-rec-form" id="recommend-form">
            <div class="md-rec-input-wrap">
              <input class="md-input" id="recommend-input" name="text" placeholder="例如：跨多天重做结账流程并按阶段签字推进，或偶现死锁需要复现查根因…" autocomplete="off">
            </div>
            <button type="submit" class="btn-primary" id="recBtn">智能推荐</button>
          </form>
          <div class="md-presets">
            <button type="button" class="md-preset-btn" data-preset="棘手偶现死锁 Bug 需要先复现再查根因并由独立 QA 复核" id="presetBoost">偶现死锁 Bug 复现查根因</button>
            <button type="button" class="md-preset-btn" data-preset="多个独立页面并行改版，各管一片互不踩文件" id="presetSwarm">多个独立页面并行改版</button>
            <button type="button" class="md-preset-btn" data-preset="通宵持续跑单元测试直到全部通过归零为止" id="presetGoal">通宵跑测试直到全绿达标</button>
            <button type="button" class="md-preset-btn" data-preset="打开无参数干净 URL 实测桌面 1440x900 与手机 390x844 截图" id="presetBrowser">实测干净 URL 1440×900 与 390×844</button>
          </div>
          <div class="md-rec-result" id="recommend-result" hidden>
            <div class="md-rec-top">
              <div class="md-rec-mode">
                <span class="md-status-pill is-ok" id="recBadge">推荐模式</span>
                <span class="md-rec-slash" id="recModeSlash">/plan</span>
              </div>
              <button type="button" class="btn-outline btn-sm" id="recJumpBtn">进入工作台 →</button>
            </div>
            <div class="md-rec-reason" id="recReason"></div>
            <div class="md-cmd-grid">
              <div class="md-cmd-box">
                <div class="md-cmd-hd">
                  <span id="recCliLbl">终端 CLI 命令</span>
                  <button type="button" class="btn-outline md-copy-btn" data-copy-target="recCliCode" id="copyCliBtn">复制</button>
                </div>
                <code class="md-cmd-code" id="recCliCode"></code>
              </div>
              <div class="md-cmd-box">
                <div class="md-cmd-hd">
                  <span style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <span id="recDshLbl">DSH 对话指令 / 工具</span>
                    <span class="md-mode-tool" id="recDshToolBadge">tower_modes</span>
                  </span>
                  <button type="button" class="btn-outline md-copy-btn" data-copy-target="recDshCode" id="copyDshBtn">复制</button>
                </div>
                <code class="md-cmd-code" id="recDshCode"></code>
              </div>
            </div>
          </div>
        </section>

        <section class="md-tabs-shell">
          <div class="md-tablist" role="tablist" focusgroup="tablist nomemory" aria-label="Antigravity Native Modes" id="modesTablist">
            <button type="button" class="md-tab" role="tab" id="tab-matrix" data-tab="matrix" aria-selected="true" focusgroupstart>
              <span id="tabLblMatrix">10 大模式矩阵</span>
              <span class="md-tab-count" id="cntMatrix">10</span>
            </button>
            <button type="button" class="md-tab" role="tab" id="tab-plans" data-tab="plans" aria-selected="false">
              <span id="tabLblPlans">方案追问 /plan</span>
              <span class="md-tab-count" id="cntPlans">0</span>
            </button>
            <button type="button" class="md-tab" role="tab" id="tab-goals" data-tab="goals" aria-selected="false">
              <span id="tabLblGoals">死磕目标 /goal</span>
              <span class="md-tab-count" id="cntGoals">0</span>
            </button>
            <button type="button" class="md-tab" role="tab" id="tab-boosts" data-tab="boosts" aria-selected="false">
              <span id="tabLblBoosts">四步排障 /boost</span>
              <span class="md-tab-count" id="cntBoosts">0</span>
            </button>
            <button type="button" class="md-tab" role="tab" id="tab-teamwork" data-tab="teamwork" aria-selected="false">
              <span id="tabLblTeamwork">里程碑 /teamwork</span>
              <span class="md-tab-count" id="cntTeamwork">0</span>
            </button>
            <button type="button" class="md-tab" role="tab" id="tab-schedules" data-tab="schedules" aria-selected="false">
              <span id="tabLblSchedules">定时巡检 /schedule</span>
              <span class="md-tab-count" id="cntSchedules">0</span>
            </button>
            <button type="button" class="md-tab" role="tab" id="tab-browser" data-tab="browser" aria-selected="false">
              <span id="tabLblBrowser">真机验货 /browser</span>
              <span class="md-tab-count" id="cntBrowser">0</span>
            </button>
            <button type="button" class="md-tab" role="tab" id="tab-learn" data-tab="learn" aria-selected="false">
              <span id="tabLblLearn">经验沉淀 /learn</span>
              <span class="md-tab-count" id="cntLearn">0</span>
            </button>
          </div>

          <div class="md-panels-stage">
            <!-- Panel 1: 10-Mode Matrix -->
            <div class="md-tabpanel" role="tabpanel" id="panel-matrix" data-panel="matrix" aria-labelledby="tab-matrix">
              <div class="md-panel-inner">
                <div class="md-matrix-grid" id="matrixGrid"></div>
              </div>
            </div>

            <!-- Panel 2: Plans & Grill -->
            <div class="md-tabpanel" role="tabpanel" id="panel-plans" data-panel="plans" aria-labelledby="tab-plans" hidden="until-found">
              <div class="md-panel-inner">
                <div class="md-workbench">
                  <div class="md-form-stack">
                    <form class="md-box" id="plan-grill-form">
                      <h3 class="md-box-h3" id="planGrillTitle">发起需求边界追问（/grill-me）</h3>
                      <div class="md-field">
                        <label for="pg-title" id="lblPgTitle">标题（可选）</label>
                        <input class="md-input" id="pg-title" name="title" autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="pg-brief" id="lblPgBrief">需求描述</label>
                        <textarea class="md-textarea" id="pg-brief" name="brief" rows="2" required></textarea>
                      </div>
                      <button type="submit" class="btn-primary btn-sm" id="btnGrillSubmit">生成追问单</button>
                    </form>

                    <form class="md-box" id="plan-draft-form">
                      <h3 class="md-box-h3" id="planDraftTitle">起草分步执行方案（/plan draft）</h3>
                      <div class="md-field">
                        <label for="pd-plan-id" id="lblPdPlanId">关联方案单号（可选，如 PL-0001）</label>
                        <input class="md-input" id="pd-plan-id" name="plan_id" placeholder="PL-0001" autocomplete="off" autocorrect="off" autocapitalize="none" spellcheck="false">
                      </div>
                      <div class="md-field">
                        <label for="pd-brief" id="lblPdBrief">需求描述</label>
                        <input class="md-input" id="pd-brief" name="brief" required autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="pd-steps" id="lblPdSteps">分步清单（每行一步）</label>
                        <textarea class="md-textarea" id="pd-steps" name="steps" rows="3" required></textarea>
                      </div>
                      <button type="submit" class="btn-outline btn-sm" id="btnDraftSubmit">保存方案草案</button>
                    </form>
                  </div>

                  <div class="md-list-col">
                    <div class="md-list-hd">
                      <h3 class="md-box-h3" id="planListTitle">方案单列表</h3>
                    </div>
                    <div class="md-list-col" id="plansList"></div>
                  </div>
                </div>
              </div>
            </div>

            <!-- Panel 3: Goals -->
            <div class="md-tabpanel" role="tabpanel" id="panel-goals" data-panel="goals" aria-labelledby="tab-goals" hidden="until-found">
              <div class="md-panel-inner">
                <div class="md-workbench">
                  <div class="md-form-stack">
                    <form class="md-box" id="goal-set-form">
                      <h3 class="md-box-h3" id="goalFormTitle">设立可验证目标（/goal set）</h3>
                      <div class="md-field">
                        <label for="gl-obj" id="lblGoalObj">目标说明</label>
                        <input class="md-input" id="gl-obj" name="objective" required autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="gl-verify" id="lblGoalVerify">客观验证命令（必填，每行一条）</label>
                        <textarea class="md-textarea" id="gl-verify" name="verify_commands" rows="2" placeholder="pytest -q" required></textarea>
                      </div>
                      <div class="md-field">
                        <label for="gl-role" id="lblGoalRole">修复角色（可选，如 backend）</label>
                        <input class="md-input" id="gl-role" name="role" placeholder="backend" autocomplete="off" autocorrect="off" autocapitalize="none" spellcheck="false">
                      </div>
                      <div class="md-field">
                        <label for="gl-iter" id="lblGoalIter">最大修复轮数</label>
                        <input class="md-input tnum" id="gl-iter" name="max_iterations" type="number" min="1" max="20" value="5">
                      </div>
                      <button type="submit" class="btn-primary btn-sm" id="btnGoalSet">创建目标</button>
                    </form>
                  </div>

                  <div class="md-list-col">
                    <div class="md-list-hd">
                      <h3 class="md-box-h3" id="goalListTitle">长期目标单</h3>
                    </div>
                    <div class="md-list-col" id="goalsList"></div>
                  </div>
                </div>
              </div>
            </div>

            <!-- Panel 4: Boost 4-Step Bug Hunt -->
            <div class="md-tabpanel" role="tabpanel" id="panel-boosts" data-panel="boosts" aria-labelledby="tab-boosts" hidden="until-found">
              <div class="md-panel-inner">
                <div class="md-workbench">
                  <div class="md-form-stack">
                    <form class="md-box" id="boost-start-form">
                      <h3 class="md-box-h3" id="boostFormTitle">开启四步深度排障（/boost start）</h3>
                      <div class="md-field">
                        <label for="bs-brief" id="lblBugBrief">缺陷现象描述</label>
                        <textarea class="md-textarea" id="bs-brief" name="bug_brief" rows="2" required></textarea>
                      </div>
                      <div class="md-field">
                        <label for="bs-role" id="lblBoostRole">修复角色（如 backend）</label>
                        <input class="md-input" id="bs-role" name="role" placeholder="backend" autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="bs-rev" id="lblBoostRev">独立复查角色（严禁与修复同人）</label>
                        <input class="md-input" id="bs-rev" name="reviewer" placeholder="qa" autocomplete="off">
                      </div>
                      <button type="submit" class="btn-primary btn-sm" id="btnBoostStart">创建排障单</button>
                    </form>
                  </div>

                  <div class="md-list-col">
                    <div class="md-list-hd">
                      <h3 class="md-box-h3" id="boostListTitle">排障单列表</h3>
                    </div>
                    <div class="md-list-col" id="boostsList"></div>
                  </div>
                </div>
              </div>
            </div>

            <!-- Panel 5: Teamwork & Workflows -->
            <div class="md-tabpanel" role="tabpanel" id="panel-teamwork" data-panel="teamwork" aria-labelledby="tab-teamwork" hidden="until-found">
              <div class="md-panel-inner">
                <div class="md-workbench">
                  <div class="md-form-stack">
                    <form class="md-box" id="teamwork-create-form">
                      <h3 class="md-box-h3" id="twFormTitle">新建多阶段里程碑（/teamwork create）</h3>
                      <div class="md-field">
                        <label for="tw-title" id="lblTwTitle">项目名称</label>
                        <input class="md-input" id="tw-title" name="title" required autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="tw-phases" id="lblTwPhases">阶段划分（每行一个阶段）</label>
                        <textarea class="md-textarea" id="tw-phases" name="phases" rows="3" placeholder="阶段 1：接口与模型契约&#10;阶段 2：前端联调与验收" required></textarea>
                      </div>
                      <button type="submit" class="btn-primary btn-sm" id="btnTwCreate">创建里程碑</button>
                    </form>
                  </div>

                  <div class="md-list-col">
                    <div class="md-list-hd">
                      <h3 class="md-box-h3" id="twListTitle">里程碑项目与流水线记录</h3>
                    </div>
                    <div class="md-list-col" id="teamworkList"></div>
                  </div>
                </div>
              </div>
            </div>

            <!-- Panel 6: Schedules -->
            <div class="md-tabpanel" role="tabpanel" id="panel-schedules" data-panel="schedules" aria-labelledby="tab-schedules" hidden="until-found">
              <div class="md-panel-inner">
                <div class="md-workbench">
                  <div class="md-form-stack">
                    <form class="md-box" id="schedule-add-form">
                      <h3 class="md-box-h3" id="schedFormTitle">新增非阻塞定时任务（/schedule add）</h3>
                      <div class="md-field">
                        <label for="sc-name" id="lblSchedName">任务名称</label>
                        <input class="md-input" id="sc-name" name="name" placeholder="morning-check" required autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="sc-act" id="lblSchedAction">触发动作（inbox / swarm:@all / cmd:...）</label>
                        <input class="md-input" id="sc-act" name="schedule_action" value="inbox" required autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="sc-cron" id="lblSchedCron">Cron 表达式（与倒计时二选一）</label>
                        <input class="md-input" id="sc-cron" name="cron" placeholder="0 9 * * *" autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="sc-delay" id="lblSchedDelay">一次性倒计时（如 15m、2h）</label>
                        <input class="md-input" id="sc-delay" name="delay" placeholder="15m" autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="sc-prompt" id="lblSchedPrompt">提醒文案或消息内容</label>
                        <input class="md-input" id="sc-prompt" name="prompt" placeholder="每日巡检提醒" autocomplete="off">
                      </div>
                      <button type="submit" class="btn-primary btn-sm" id="btnSchedAdd">注册定时任务</button>
                    </form>
                  </div>

                  <div class="md-list-col">
                    <div class="md-list-hd">
                      <h3 class="md-box-h3" id="schedListTitle">定时与倒计时队列</h3>
                      <button type="button" class="btn-outline btn-sm" id="btnSchedTick">立即巡检触发 (Tick)</button>
                    </div>
                    <div class="md-list-col" id="schedulesList"></div>
                  </div>
                </div>
              </div>
            </div>

            <!-- Panel 7: Browser QA -->
            <div class="md-tabpanel" role="tabpanel" id="panel-browser" data-panel="browser" aria-labelledby="tab-browser" hidden="until-found">
              <div class="md-panel-inner">
                <div class="md-workbench">
                  <div class="md-form-stack">
                    <form class="md-box" id="browser-audit-form">
                      <h3 class="md-box-h3" id="brFormTitle">干净 URL 视觉与结构审计（/browser audit）</h3>
                      <div class="md-field">
                        <label for="br-url" id="lblBrUrl">目标页面 URL（自动剥离 UTM / 缓存参数）</label>
                        <input class="md-input" id="br-url" name="url" placeholder="http://127.0.0.1:8787/" required autocomplete="off">
                      </div>
                      <label class="md-check-row">
                        <input type="checkbox" id="br-clean" name="clean_url" checked>
                        <span id="lblBrClean">强制剥离追踪与缓存查询参数</span>
                      </label>
                      <button type="submit" class="btn-primary btn-sm" id="btnBrAudit">执行页面审计</button>
                    </form>
                  </div>

                  <div class="md-list-col">
                    <div class="md-list-hd">
                      <h3 class="md-box-h3" id="brListTitle">浏览器验货报告</h3>
                    </div>
                    <div class="md-list-col" id="browserList"></div>
                  </div>
                </div>
              </div>
            </div>

            <!-- Panel 8: Learn & Context Hygiene -->
            <div class="md-tabpanel" role="tabpanel" id="panel-learn" data-panel="learn" aria-labelledby="tab-learn" hidden="until-found">
              <div class="md-panel-inner">
                <div class="md-workbench">
                  <div class="md-form-stack">
                    <div class="md-box" id="hygieneCard">
                      <h3 class="md-box-h3" id="hygieneCardTitle">150k 上下文卫生巡检（/compact & /learn）</h3>
                      <div class="md-item-meta" id="hygieneSummary">—</div>
                    </div>

                    <form class="md-box" id="learn-add-form">
                      <h3 class="md-box-h3" id="lnFormTitle">沉淀踩坑经验技能卡（/learn add）</h3>
                      <div class="md-field">
                        <label for="ln-title" id="lblLnTitle">经验标题</label>
                        <input class="md-input" id="ln-title" name="title" required autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="ln-prob" id="lblLnProblem">问题现象</label>
                        <textarea class="md-textarea" id="ln-prob" name="problem" rows="2" required></textarea>
                      </div>
                      <div class="md-field">
                        <label for="ln-cause" id="lblLnCause">根因分析（可选）</label>
                        <input class="md-input" id="ln-cause" name="cause" autocomplete="off">
                      </div>
                      <div class="md-field">
                        <label for="ln-fix" id="lblLnFix">解决步骤与防回流规范</label>
                        <textarea class="md-textarea" id="ln-fix" name="fix" rows="2" required></textarea>
                      </div>
                      <div class="md-field">
                        <label for="ln-tags" id="lblLnTags">标签（逗号分隔，可选）</label>
                        <input class="md-input" id="ln-tags" name="tags" placeholder="sqlite, lock, regression" autocomplete="off">
                      </div>
                      <button type="submit" class="btn-primary btn-sm" id="btnLnAdd">写入技能库</button>
                    </form>
                  </div>

                  <div class="md-list-col">
                    <div class="md-list-hd">
                      <h3 class="md-box-h3" id="lnListTitle">共享技能与经验库（.tower/skills/）</h3>
                    </div>
                    <div class="md-list-col" id="lessonsList"></div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>
    </main>

    <nav class="mobile-bottom-nav" aria-label="Mobile navigation">
      <a class="mob-tab" href="/?lang=__QLANG__" data-keep-qs="1">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>
        <span id="mobOverview">工作台</span>
      </a>
      <a class="mob-tab" href="/swarm?lang=__QLANG__" data-keep-qs="1">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.59 13.51 6.83 3.98M15.41 6.51l-6.82 3.98"/></svg>
        <span id="mobSwarm">蜂群</span>
      </a>
      <a class="mob-tab is-active" href="/modes?lang=__QLANG__" data-keep-qs="1" aria-current="page">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
        <span id="mobModes">模式</span>
      </a>
      <button type="button" class="mob-tab" id="mobRecBtn">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
        <span id="mobRec">选型</span>
      </button>
    </nav>
  </div>
</div>

<script>
const $ = (id) => document.getElementById(id);
const L = __LABELS__;
const IS_EN = document.documentElement.lang === "en";
const PROJ_NAME = __PROJ_JSON__;
const QS = new URLSearchParams(location.search);
const THEME_KEY = "tower-hq-theme-v2";
const SB_KEY = "tower-hq-sb-collapsed";

function fmt(tpl, vars) {
  let out = String(tpl ?? "");
  for (const [k, v] of Object.entries(vars || {})) {
    out = out.replaceAll("{" + k + "}", String(v ?? ""));
  }
  return out;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
  }[c]));
}

/* ── Theme Sync (Shared via tower-hq-theme-v2) ──────────────────── */
function applyTheme(choice) {
  const val = (choice === "dark" || choice === "light") ? choice : "light";
  document.documentElement.setAttribute("data-theme", val);
  const mc = document.querySelector('meta[name="color-scheme"]');
  if (mc) mc.content = val;
  document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.themeChoice === val);
  });
}

applyTheme(
  QS.get("theme") ||
  (function () { try { return localStorage.getItem(THEME_KEY); } catch (_) { return ""; } })() ||
  "light"
);

document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const choice = btn.dataset.themeChoice;
    applyTheme(choice);
    try { localStorage.setItem(THEME_KEY, choice); } catch (_) {}
  });
});

window.addEventListener("storage", (ev) => {
  if (ev.key === THEME_KEY && ev.newValue) applyTheme(ev.newValue);
  if (ev.key === SB_KEY) {
    $("appShell").classList.toggle("sb-collapsed", ev.newValue === "1");
  }
});

/* ── Sidebar, Mobile Drawer & Query Preservation ────────────────── */
const appShell = $("appShell");
try {
  if (localStorage.getItem(SB_KEY) === "1") appShell.classList.add("sb-collapsed");
} catch (_) {}

$("sidebarToggleBtn").addEventListener("click", () => {
  const collapsed = appShell.classList.toggle("sb-collapsed");
  try { localStorage.setItem(SB_KEY, collapsed ? "1" : "0"); } catch (_) {}
});

function setMobileMenu(open) {
  appShell.classList.toggle("mobile-open", !!open);
}

$("mobileMenuBtn").addEventListener("click", () => setMobileMenu(true));
$("mobileCloseBtn").addEventListener("click", () => setMobileMenu(false));
$("mobileBackdrop").addEventListener("click", () => setMobileMenu(false));

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && appShell.classList.contains("mobile-open")) {
    setMobileMenu(false);
  }
});

function syncQueryLinks() {
  const proj = QS.get("project");
  const curLang = IS_EN ? "en" : "zh";
  document.querySelectorAll('a[data-keep-qs="1"]').forEach((a) => {
    const u = new URL(a.getAttribute("href"), location.origin);
    u.searchParams.set("lang", curLang);
    if (proj) u.searchParams.set("project", proj);
    a.setAttribute("href", u.pathname + u.search);
  });
  ["zh", "en"].forEach((code) => {
    const link = document.querySelector(`a[data-lang="${code}"]`);
    if (!link) return;
    const p = new URLSearchParams(location.search);
    p.set("lang", code);
    link.setAttribute("href", "?" + p.toString());
  });
}
syncQueryLinks();

/* ── Bilingual Static Labels ────────────────────────────────────── */
function applyStaticLang() {
  document.title = PROJ_NAME + " — " + L.page_title;
  if (!IS_EN) return;
  const textMap = {
    sbBrandName: L.brand_name,
    navGroupMain: L.nav_group_main,
    navOverviewText: L.nav_overview,
    navSwarmText: L.nav_swarm,
    modesText: L.nav_modes,
    mobOverview: L.mob_overview,
    mobSwarm: L.mob_swarm,
    mobModes: L.mob_modes,
    mobRec: L.mob_rec,
    themeLightBtn: L.theme_light,
    themeDarkBtn: L.theme_dark,
    liveText: L.service_ok,
    modesTopTitle: L.topbar_title,
    btnRefresh: L.btn_refresh,
    kpiPgLbl: L.kpi_pg_lbl,
    kpiBtLbl: L.kpi_bt_lbl,
    kpiScLbl: L.kpi_sc_lbl,
    kpiLnLbl: L.kpi_ln_lbl,
    recTitle: L.rec_title,
    recSub: L.rec_sub,
    recBtn: L.rec_btn,
    presetBoost: L.preset_boost,
    presetSwarm: L.preset_swarm,
    presetGoal: L.preset_goal,
    presetBrowser: L.preset_browser,
    recBadge: L.rec_badge,
    recCliLbl: L.rec_cli_lbl,
    recDshLbl: L.rec_dsh_lbl,
    copyCliBtn: L.btn_copy,
    copyDshBtn: L.btn_copy,
    recJumpBtn: L.btn_open_tab,
    tabLblMatrix: L.tab_matrix,
    tabLblPlans: L.tab_plans,
    tabLblGoals: L.tab_goals,
    tabLblBoosts: L.tab_boosts,
    tabLblTeamwork: L.tab_teamwork,
    tabLblSchedules: L.tab_schedules,
    tabLblBrowser: L.tab_browser,
    tabLblLearn: L.tab_learn,
    planGrillTitle: L.plan_grill_title,
    planDraftTitle: L.plan_draft_title,
    planListTitle: L.plan_list_title,
    lblPgTitle: L.lbl_title_opt,
    lblPgBrief: L.lbl_brief,
    lblPdPlanId: L.lbl_plan_id_opt,
    lblPdBrief: L.lbl_brief,
    lblPdSteps: L.lbl_steps,
    btnGrillSubmit: L.btn_grill,
    btnDraftSubmit: L.btn_draft,
    goalFormTitle: L.goal_form_title,
    goalListTitle: L.goal_list_title,
    lblGoalObj: L.lbl_objective,
    lblGoalVerify: L.lbl_verify_cmds,
    lblGoalRole: L.lbl_goal_role,
    lblGoalIter: L.lbl_max_iter,
    btnGoalSet: L.btn_goal_set,
    boostFormTitle: L.boost_form_title,
    boostListTitle: L.boost_list_title,
    lblBugBrief: L.lbl_bug_brief,
    lblBoostRole: L.lbl_role,
    lblBoostRev: L.lbl_reviewer,
    btnBoostStart: L.btn_boost_start,
    twFormTitle: L.tw_form_title,
    twListTitle: L.tw_list_title,
    lblTwTitle: L.lbl_tw_title,
    lblTwPhases: L.lbl_tw_phases,
    btnTwCreate: L.btn_tw_create,
    schedFormTitle: L.sched_form_title,
    schedListTitle: L.sched_list_title,
    lblSchedName: L.lbl_sched_name,
    lblSchedAction: L.lbl_sched_action,
    lblSchedCron: L.lbl_sched_cron,
    lblSchedDelay: L.lbl_sched_delay,
    lblSchedPrompt: L.lbl_sched_prompt,
    btnSchedAdd: L.btn_sched_add,
    btnSchedTick: L.btn_sched_tick,
    brFormTitle: L.br_form_title,
    brListTitle: L.br_list_title,
    lblBrUrl: L.lbl_br_url,
    lblBrClean: L.lbl_br_clean,
    btnBrAudit: L.btn_br_audit,
    hygieneCardTitle: L.hygiene_card_title,
    lnFormTitle: L.ln_form_title,
    lnListTitle: L.ln_list_title,
    lblLnTitle: L.lbl_ln_title,
    lblLnProblem: L.lbl_ln_problem,
    lblLnCause: L.lbl_ln_cause,
    lblLnFix: L.lbl_ln_fix,
    lblLnTags: L.lbl_ln_tags,
    btnLnAdd: L.btn_ln_add,
  };
  for (const [id, val] of Object.entries(textMap)) {
    const el = $(id);
    if (el) el.textContent = val;
  }
  $("recommend-input").placeholder = L.rec_ph;
}
applyStaticLang();

/* ── Toast Helper ───────────────────────────────────────────────── */
let toastTimer = null;
function showToast(text, tone) {
  const box = $("toast");
  const dot = $("toastDot");
  $("toastMsg").textContent = text;
  box.className = "md-toast" + (tone === "ok" ? " is-ok" : tone === "err" ? " is-err" : "");
  dot.className = "status-dot " + (tone === "ok" ? "ok" : tone === "err" ? "err" : "work");
  box.hidden = false;
  if (toastTimer) clearTimeout(toastTimer);
  if (tone !== "err") {
    toastTimer = setTimeout(() => { box.hidden = true; }, 5000);
  }
}
$("toastClose").addEventListener("click", () => { $("toast").hidden = true; });

/* ── Accessible Tabs (hidden="until-found" + beforematch + Arrow keys) */
const tabs = Array.from(document.querySelectorAll(".md-tab[data-tab]"));
const panels = Array.from(document.querySelectorAll(".md-tabpanel[data-panel]"));
const SUPPORTS_UNTIL_FOUND = "onbeforematch" in HTMLElement.prototype;
if (!SUPPORTS_UNTIL_FOUND) {
  for (const p of panels) {
    if (p.getAttribute("hidden") === "until-found") p.hidden = true;
  }
}
let activeTabKey = "matrix";

function selectTab(key, focusTab = false) {
  const targetTab = tabs.find((t) => t.dataset.tab === key) || tabs[0];
  if (!targetTab) return;
  activeTabKey = targetTab.dataset.tab;
  for (const t of tabs) {
    const sel = t === targetTab;
    t.setAttribute("aria-selected", sel ? "true" : "false");
    t.toggleAttribute("focusgroupstart", sel);
    t.tabIndex = sel ? 0 : -1;
  }
  for (const p of panels) {
    if (p.dataset.panel === activeTabKey) {
      p.hidden = false;
    } else {
      p.hidden = SUPPORTS_UNTIL_FOUND ? "until-found" : true;
    }
  }
  targetTab.scrollIntoView({ block: "nearest", inline: "nearest", container: "nearest" });
  if (focusTab) targetTab.focus();
}

if ($("mobRecBtn")) {
  $("mobRecBtn").addEventListener("click", () => {
    setMobileMenu(false);
    const sc = $("mainScroll");
    if (sc) sc.scrollTop = 0;
    const inp = $("recommend-input");
    if (inp) inp.focus();
  });
}

for (const t of tabs) {
  t.tabIndex = t.getAttribute("aria-selected") === "true" ? 0 : -1;
  t.addEventListener("click", () => selectTab(t.dataset.tab, false));
}

$("modesTablist").addEventListener("keydown", (ev) => {
  const idx = tabs.findIndex((t) => t.dataset.tab === activeTabKey);
  if (idx < 0) return;
  let nextIdx = -1;
  if (ev.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
  else if (ev.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
  else if (ev.key === "Home") nextIdx = 0;
  else if (ev.key === "End") nextIdx = tabs.length - 1;
  if (nextIdx >= 0) {
    ev.preventDefault();
    selectTab(tabs[nextIdx].dataset.tab, true);
  }
});

for (const p of panels) {
  p.addEventListener("beforematch", () => selectTab(p.dataset.panel, false));
}

document.querySelectorAll("[data-jump-tab]").forEach((btn) => {
  btn.addEventListener("click", () => selectTab(btn.dataset.jumpTab, false));
});

/* ── Copy Button Helper ─────────────────────────────────────────── */
async function copyText(text, btn) {
  try {
    await navigator.clipboard.writeText(text);
    if (btn) {
      const prev = btn.textContent;
      btn.textContent = L.btn_copied;
      setTimeout(() => { btn.textContent = prev; }, 1400);
    }
  } catch (_) {}
}

document.querySelectorAll("[data-copy-target]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const el = $(btn.dataset.copyTarget);
    if (el) copyText(el.textContent || "", btn);
  });
});

/* ── API Helpers ────────────────────────────────────────────────── */
function apiQuery() {
  const proj = QS.get("project");
  return proj ? "?project=" + encodeURIComponent(proj) : "";
}

async function postAction(payload) {
  const res = await fetch("/api/modes/action" + apiQuery(), {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload),
  });
  let data = {};
  try { data = await res.json(); } catch (_) {}
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || ("HTTP " + res.status));
  }
  return data;
}

/* ── Mode Recommender State & Jump Mapping ──────────────────────── */
let recommendedModeId = "";
let latestData = null;

function modeToTab(modeId) {
  const map = {
    plan: "plans",
    goal: "goals",
    boost: "boosts",
    teamwork: "teamwork",
    workflow: "teamwork",
    schedule: "schedules",
    browser: "browser",
    learn: "learn",
  };
  return map[modeId] || "matrix";
}

function buildDshSlashCommand(modeId, queryText) {
  const q = String(queryText || "").replace(/\s+/g, " ").trim();
  switch (modeId) {
    case "plan":
      return q ? `/plan ${q}` : "/plan";
    case "goal":
      return q ? `/goal ${q}` : "/goal";
    case "swarm":
      return q ? (q.startsWith("@") ? `/swarm ${q}` : `/swarm @all ${q}`) : "/swarm";
    case "boost":
      return q ? `/boost ${q}` : "/boost";
    case "workflow": {
      const py = q.match(/([^\s"'`]+\.py)\b/i);
      return py ? `/run-workflow ${py[1]}` : "/run-workflow";
    }
    case "teamwork":
      return "/teamwork";
    case "schedule":
      return "/schedule";
    case "browser": {
      const u = q.match(/https?:\/\/\S+/i);
      const cleanMatch = u ? u[0].replace(/["'`),.;]+$/, "") : "";
      return cleanMatch ? `/browser ${cleanMatch}` : "/browser";
    }
    case "learn":
      if (/(?:150\s*k|compact|hygiene|token|上下文|压缩|防卡顿)/i.test(q)) {
        return "/compact-check";
      }
      return q ? `/learn ${q}` : "/learn";
    default:
      return q ? `/tower-modes ${q}` : "/tower-modes";
  }
}

function renderRecommendation(rec, queryText) {
  recommendedModeId = rec.recommended || "single";
  const box = $("recommend-result");
  box.hidden = false;
  $("recModeSlash").textContent = `${rec.slash || recommendedModeId} (${recommendedModeId})`;
  const shownReason = IS_EN ? (rec.reason_en || rec.reason || "") : (rec.reason || "");
  $("recReason").textContent = shownReason;
  $("recCliCode").textContent = rec.cli_hint || "";
  if ($("recDshToolBadge")) {
    $("recDshToolBadge").textContent = rec.dsh_tool || "tower_modes";
  }
  $("recDshCode").textContent = buildDshSlashCommand(recommendedModeId, queryText);

  $("recJumpBtn").onclick = () => {
    if (recommendedModeId === "swarm") {
      location.href = $("swarmLink").getAttribute("href") || "/swarm";
      return;
    }
    selectTab(modeToTab(recommendedModeId), false);
  };

  if (latestData) renderMatrix(latestData.modes || []);
}

$("recommend-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const text = $("recommend-input").value.trim();
  try {
    const rec = await postAction({action: "recommend", text, lang: IS_EN ? "en" : "zh"});
    renderRecommendation(rec, text);
  } catch (err) {
    showToast(fmt(L.toast_err, {err: err.message}), "err");
  }
});

document.querySelectorAll("[data-preset]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const text = btn.dataset.preset || "";
    $("recommend-input").value = text;
    try {
      const rec = await postAction({action: "recommend", text, lang: IS_EN ? "en" : "zh"});
      renderRecommendation(rec, text);
    } catch (err) {
      showToast(fmt(L.toast_err, {err: err.message}), "err");
    }
  });
});

/* ── Render Sections (with section diffing & inline draft preservation) ── */
const lastSectionHash = {};

function inlineControlKey(el) {
  if (!el || !el.dataset) return "";
  if (el.dataset.planVia) return "plan-via:" + el.dataset.planVia;
  const bsBox = el.closest("[data-boost-box]");
  if (bsBox) {
    for (const k of ["bsCmd", "bsOut", "bsHyp", "bsFiles", "bsRev", "bsNote", "bsRun"]) {
      if (k in el.dataset) return `bs:${bsBox.dataset.boostBox}:${bsBox.dataset.boostStage || ""}:${k}`;
    }
  }
  const twBox = el.closest("[data-tw-box]");
  if (twBox) {
    for (const k of ["twSummary", "twFiles"]) {
      if (k in el.dataset) return `tw:${twBox.dataset.twBox}:${k}`;
    }
  }
  return "";
}

function captureInlineState(container) {
  const values = new Map();
  let activeKey = "";
  let selStart = null;
  let selEnd = null;
  if (!container) return {values, activeKey, selStart, selEnd};
  const activeEl = document.activeElement;
  container.querySelectorAll("input, select, textarea").forEach((el) => {
    const key = inlineControlKey(el);
    if (!key) return;
    values.set(key, el.type === "checkbox" ? Boolean(el.checked) : el.value);
    if (el === activeEl) {
      activeKey = key;
      try {
        selStart = el.selectionStart;
        selEnd = el.selectionEnd;
      } catch (_) {}
    }
  });
  return {values, activeKey, selStart, selEnd};
}

function restoreInlineState(container, snap) {
  if (!container || !snap || !snap.values.size) return;
  container.querySelectorAll("input, select, textarea").forEach((el) => {
    const key = inlineControlKey(el);
    if (!key || !snap.values.has(key)) return;
    const saved = snap.values.get(key);
    if (el.type === "checkbox") el.checked = Boolean(saved);
    else el.value = String(saved ?? "");
    if (key === snap.activeKey) {
      el.focus({preventScroll: true});
      if (typeof snap.selStart === "number" && typeof snap.selEnd === "number") {
        try { el.setSelectionRange(snap.selStart, snap.selEnd); } catch (_) {}
      }
    }
  });
}

function pillTone(status) {
  const s = String(status || "").toLowerCase();
  if (["approved", "achieved", "verified", "completed", "passed", "executed"].includes(s)) return "is-ok";
  if (["rework", "failed", "blocked", "exhausted"].includes(s)) return "is-err";
  if (["active", "running", "executing", "grilling", "draft", "awaiting_signoff", "reproduced", "root_caused", "fixed"].includes(s)) return "is-warn";
  return "";
}

function renderMatrix(modes) {
  lastSectionHash.modes = JSON.stringify([recommendedModeId, modes]);
  const grid = $("matrixGrid");
  grid.innerHTML = modes.map((m) => {
    const recCls = m.id === recommendedModeId ? " is-recommended" : "";
    const scenario = IS_EN ? (m.scenario_en || m.scenario_zh) : m.scenario_zh;
    const principle = IS_EN ? (m.principle_en || m.principle_zh) : m.principle_zh;
    return `<article class="md-mode-card${recCls}" data-mode-id="${esc(m.id)}">
      <div class="md-mode-hd">
        <span class="md-mode-slash">${esc(m.slash)}</span>
        <span class="md-mode-tool">${esc(m.dsh_tool)}</span>
      </div>
      <div class="md-mode-scenario">${esc(scenario)}</div>
      <div class="md-mode-principle">${esc(principle)}</div>
      <div class="md-mode-cli">
        <code title="${esc(m.cli_hint)}">${esc(m.cli_hint)}</code>
        <button type="button" class="btn-outline md-copy-btn" data-inline-copy="${esc(m.cli_hint)}">${esc(L.btn_copy)}</button>
      </div>
    </article>`;
  }).join("");

  grid.querySelectorAll("[data-inline-copy]").forEach((btn) => {
    btn.addEventListener("click", () => copyText(btn.dataset.inlineCopy || "", btn));
  });
}

function renderPlans(plans) {
  const wrap = $("plansList");
  const snap = captureInlineState(wrap);
  if (!plans.length) {
    wrap.innerHTML = `<div class="md-empty">${esc(L.empty_plans)}</div>`;
    return;
  }
  wrap.innerHTML = plans.slice().reverse().map((p) => {
    const qs = (p.questions || []).map((q) => `<li>${esc(q)}</li>`).join("");
    const stepLines = (p.steps || []).map((s) => s.title || s);
    const steps = stepLines.map((t) => `<li>${esc(t)}</li>`).join("");
    const canApprove = stepLines.length > 0 && !["approved", "executing", "executed"].includes(p.status);
    const canQuickDraft = !["executing", "executed"].includes(p.status);
    const canExecute = p.status === "approved";
    return `<article class="md-item-card">
      <div class="md-item-top">
        <span class="md-item-id">${esc(p.id)}</span>
        <span class="md-status-pill ${pillTone(p.status)}">${esc(p.status)}</span>
      </div>
      <div class="md-item-title">${esc(p.title || p.brief)}</div>
      <div class="md-item-meta">${esc(p.brief)}</div>
      ${qs ? `<ol class="md-steps-list">${qs}</ol>` : ""}
      ${steps ? `<ol class="md-steps-list">${steps}</ol>` : ""}
      <div class="md-actions-row">
        ${canApprove ? `<button type="button" class="btn-primary btn-sm" data-plan-approve="${esc(p.id)}">${esc(L.btn_approve)}</button>` : ""}
        ${canExecute ? `<select class="md-select md-select-sm" data-plan-via="${esc(p.id)}" aria-label="Execution mode"><option value="swarm">swarm</option><option value="dispatch">dispatch</option></select><button type="button" class="btn-primary btn-sm" data-plan-execute="${esc(p.id)}">${esc(L.btn_execute)}</button>` : ""}
        ${canQuickDraft ? `<button type="button" class="btn-outline btn-sm" data-plan-fill="${esc(p.id)}" data-brief="${esc(p.brief)}" data-steps="${esc(stepLines.join("\n"))}">→ Draft</button>` : ""}
      </div>
    </article>`;
  }).join("");

  wrap.querySelectorAll("[data-plan-approve]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await postAction({action: "plan_approve", plan_id: btn.dataset.planApprove});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      }
    });
  });

  wrap.querySelectorAll("[data-plan-execute]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const pid = btn.dataset.planExecute;
      const viaSel = wrap.querySelector(`[data-plan-via="${CSS.escape(pid)}"]`);
      const via = viaSel ? viaSel.value : "swarm";
      btn.disabled = true;
      try {
        await postAction({action: "plan_execute", plan_id: pid, via});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      } finally {
        btn.disabled = false;
      }
    });
  });

  wrap.querySelectorAll("[data-plan-fill]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if ($("pd-plan-id")) $("pd-plan-id").value = btn.dataset.planFill || "";
      $("pd-brief").value = btn.dataset.brief || "";
      if (btn.dataset.steps && !$("pd-steps").value.trim()) {
        $("pd-steps").value = btn.dataset.steps;
      }
      $("pd-steps").focus();
    });
  });
  restoreInlineState(wrap, snap);
}

function renderGoals(goals) {
  const wrap = $("goalsList");
  if (!goals.length) {
    wrap.innerHTML = `<div class="md-empty">${esc(L.empty_goals)}</div>`;
    return;
  }
  wrap.innerHTML = goals.slice().reverse().map((g) => {
    const cmds = (g.verify_commands || []).join(" ; ");
    const roleTag = g.role ? ` · role: ${g.role}` : "";
    return `<article class="md-item-card">
      <div class="md-item-top">
        <span class="md-item-id">${esc(g.id)} · iter ${esc(g.iterations || 0)}/${esc(g.max_iterations || 5)}${esc(roleTag)}</span>
        <span class="md-status-pill ${pillTone(g.status)}">${esc(g.status)}</span>
      </div>
      <div class="md-item-title">${esc(g.objective)}</div>
      <div class="md-item-meta"><code>${esc(cmds)}</code></div>
      <div class="md-actions-row">
        <button type="button" class="btn-primary btn-sm" data-goal-check="${esc(g.id)}">${esc(L.btn_goal_check)}</button>
        ${g.status === "active" ? `<button type="button" class="btn-outline btn-sm" data-goal-run="${esc(g.id)}">${esc(L.btn_goal_run)}</button>` : ""}
        ${g.status === "active" ? `<button type="button" class="btn-outline btn-sm" data-goal-stop="${esc(g.id)}">${esc(L.btn_goal_stop)}</button>` : ""}
      </div>
    </article>`;
  }).join("");

  wrap.querySelectorAll("[data-goal-check]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await postAction({action: "goal_check", goal_id: btn.dataset.goalCheck});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      } finally {
        btn.disabled = false;
      }
    });
  });

  wrap.querySelectorAll("[data-goal-run]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await postAction({action: "goal_run", goal_id: btn.dataset.goalRun});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      } finally {
        btn.disabled = false;
      }
    });
  });

  wrap.querySelectorAll("[data-goal-stop]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await postAction({action: "goal_stop", goal_id: btn.dataset.goalStop, reason: "operator stopped"});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      }
    });
  });
}

function renderBoosts(boosts) {
  const wrap = $("boostsList");
  const snap = captureInlineState(wrap);
  if (!boosts.length) {
    wrap.innerHTML = `<div class="md-empty">${esc(L.empty_boosts)}</div>`;
    return;
  }
  const order = ["created", "reproduced", "root_caused", "fixed", "verified"];
  wrap.innerHTML = boosts.slice().reverse().map((b) => {
    const curIdx = order.indexOf(b.stage);
    const track = order.map((st, idx) => {
      const cls = b.stage === "verified" || (curIdx > idx) ? "is-done" : (b.stage === st ? "is-cur" : "");
      return `<span class="md-stage-node ${cls}">${idx + 1}.${esc(st)}</span>`;
    }).join("");
    const metaParts = [];
    if (b.role) metaParts.push(`role: ${b.role}`);
    if (b.reviewer) metaParts.push(`reviewer: ${b.reviewer}`);
    if (b.root_cause?.hypothesis) metaParts.push(`cause: ${b.root_cause.hypothesis}`);
    if (b.rework_reason) metaParts.push(`rework: ${b.rework_reason}`);

    let stageFormHtml = "";
    if (b.stage === "created") {
      stageFormHtml = `<div class="md-inline-stage" data-boost-box="${esc(b.id)}" data-boost-stage="${esc(b.stage)}">
        <div class="md-inline-row">
          <input class="md-input md-input-sm" data-bs-cmd placeholder="${esc(L.ph_boost_cmd)}" autocomplete="off">
          <input class="md-input md-input-sm" data-bs-out placeholder="${esc(L.ph_boost_out)}" autocomplete="off">
        </div>
        <div class="md-inline-row">
          <label class="md-check-row"><input type="checkbox" data-bs-run checked><span>${esc(L.lbl_run_ws)}</span></label>
          <button type="button" class="btn-primary btn-sm" data-boost-reproduce="${esc(b.id)}">${esc(L.btn_boost_repro)}</button>
        </div>
      </div>`;
    } else if (b.stage === "reproduced" || b.stage === "rework") {
      stageFormHtml = `<div class="md-inline-stage" data-boost-box="${esc(b.id)}" data-boost-stage="${esc(b.stage)}">
        <div class="md-inline-row">
          <input class="md-input md-input-sm" data-bs-hyp placeholder="${esc(L.ph_boost_hyp)}" autocomplete="off">
          <input class="md-input md-input-sm" data-bs-files placeholder="${esc(L.ph_boost_files)}" autocomplete="off">
          <button type="button" class="btn-primary btn-sm" data-boost-rc="${esc(b.id)}">${esc(L.btn_boost_rc)}</button>
        </div>
      </div>`;
    } else if (b.stage === "root_caused") {
      stageFormHtml = `<div class="md-inline-stage" data-boost-box="${esc(b.id)}" data-boost-stage="${esc(b.stage)}">
        <div class="md-inline-row">
          <input class="md-input md-input-sm" data-bs-cmd placeholder="${esc(L.ph_boost_fix_cmd)}" autocomplete="off">
          <input class="md-input md-input-sm" data-bs-files placeholder="${esc(L.ph_boost_files)}" autocomplete="off">
        </div>
        <div class="md-inline-row">
          <input class="md-input md-input-sm" data-bs-out placeholder="${esc(L.ph_boost_out)}" autocomplete="off">
          <label class="md-check-row"><input type="checkbox" data-bs-run checked><span>${esc(L.lbl_run_ws)}</span></label>
          <button type="button" class="btn-primary btn-sm" data-boost-fix="${esc(b.id)}">${esc(L.btn_boost_fix)}</button>
        </div>
      </div>`;
    } else if (b.stage === "fixed") {
      const revPh = b.reviewer ? `reviewer (${b.reviewer})` : (b.role === "qa" ? "reviewer (!= qa)" : "reviewer (qa)");
      stageFormHtml = `<div class="md-inline-stage" data-boost-box="${esc(b.id)}" data-boost-stage="${esc(b.stage)}">
        <div class="md-inline-row">
          <input class="md-input md-input-sm" data-bs-rev placeholder="${esc(revPh)}" autocomplete="off">
          <input class="md-input md-input-sm" data-bs-note placeholder="${esc(L.ph_boost_note)}" autocomplete="off">
        </div>
        <div class="md-inline-row">
          <label class="md-check-row"><input type="checkbox" data-bs-run><span>verify_commands</span></label>
          <button type="button" class="btn-primary btn-sm" data-boost-review="${esc(b.id)}" data-verdict="pass">${esc(L.btn_boost_pass)}</button>
          <button type="button" class="btn-outline btn-sm" data-boost-review="${esc(b.id)}" data-verdict="fail">${esc(L.btn_boost_fail)}</button>
        </div>
      </div>`;
    }

    return `<article class="md-item-card">
      <div class="md-item-top">
        <span class="md-item-id">${esc(b.id)}</span>
        <span class="md-status-pill ${pillTone(b.stage)}">${esc(b.stage)}</span>
      </div>
      <div class="md-item-title">${esc(b.bug_brief)}</div>
      <div class="md-stage-track">${track}</div>
      ${metaParts.length ? `<div class="md-item-meta">${esc(metaParts.join(" · "))}</div>` : ""}
      ${stageFormHtml}
    </article>`;
  }).join("");

  wrap.querySelectorAll("[data-boost-reproduce]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const bid = btn.dataset.boostReproduce;
      const box = btn.closest("[data-boost-box]");
      const cmd = box?.querySelector("[data-bs-cmd]")?.value.trim() || "";
      const output = box?.querySelector("[data-bs-out]")?.value.trim() || "";
      const run = Boolean(box?.querySelector("[data-bs-run]")?.checked);
      btn.disabled = true;
      try {
        await postAction({action: "boost_reproduce", boost_id: bid, cmd, output, run});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      } finally {
        btn.disabled = false;
      }
    });
  });

  wrap.querySelectorAll("[data-boost-rc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const bid = btn.dataset.boostRc;
      const box = btn.closest("[data-boost-box]");
      const hypothesis = box?.querySelector("[data-bs-hyp]")?.value.trim() || "";
      const files = box?.querySelector("[data-bs-files]")?.value.trim() || "";
      btn.disabled = true;
      try {
        await postAction({action: "boost_root_cause", boost_id: bid, hypothesis, files});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      } finally {
        btn.disabled = false;
      }
    });
  });

  wrap.querySelectorAll("[data-boost-fix]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const bid = btn.dataset.boostFix;
      const box = btn.closest("[data-boost-box]");
      const check_cmd = box?.querySelector("[data-bs-cmd]")?.value.trim() || "";
      const files = box?.querySelector("[data-bs-files]")?.value.trim() || "";
      const output = box?.querySelector("[data-bs-out]")?.value.trim() || "";
      const run = Boolean(box?.querySelector("[data-bs-run]")?.checked);
      btn.disabled = true;
      try {
        await postAction({action: "boost_fix", boost_id: bid, check_cmd, files, output, run});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      } finally {
        btn.disabled = false;
      }
    });
  });

  wrap.querySelectorAll("[data-boost-review]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const bid = btn.dataset.boostReview;
      const verdict = btn.dataset.verdict || "pass";
      const box = btn.closest("[data-boost-box]");
      const reviewer = box?.querySelector("[data-bs-rev]")?.value.trim() || "";
      const note = box?.querySelector("[data-bs-note]")?.value.trim() || "";
      const run_verify = Boolean(box?.querySelector("[data-bs-run]")?.checked);
      btn.disabled = true;
      try {
        await postAction({action: "boost_review", boost_id: bid, verdict, reviewer, note, run_verify});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      } finally {
        btn.disabled = false;
      }
    });
  });
  restoreInlineState(wrap, snap);
}

function renderTeamwork(items, workflows) {
  const wrap = $("teamworkList");
  const snap = captureInlineState(wrap);
  if (!items.length && !workflows.length) {
    wrap.innerHTML = `<div class="md-empty">${esc(L.empty_teamwork)}</div>`;
    return;
  }
  const twHtml = items.slice().reverse().map((tw) => {
    const phasesHtml = (tw.phases || []).map((ph) => {
      const awaiting = ph.status === "awaiting_signoff";
      const canSubmit = ph.status === "active" || ph.status === "rework";
      const sumInfo = ph.summary ? ` — ${esc(ph.summary)}` : "";
      const submitInputs = canSubmit ? `<div class="md-inline-row" data-tw-box="${esc(tw.id)}-${esc(ph.index)}" style="width:100%;margin-top:4px;">
          <input class="md-input md-input-sm" data-tw-summary placeholder="${esc(L.ph_tw_summary)}" autocomplete="off">
          <input class="md-input md-input-sm" data-tw-files placeholder="${esc(L.ph_tw_files)}" autocomplete="off">
          <button type="button" class="btn-outline btn-sm" data-tw-submit="${esc(tw.id)}" data-phase="${esc(ph.index)}">${esc(L.btn_tw_submit)}</button>
        </div>` : "";
      return `<div class="md-item-meta" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:6px 0;border-top:1px solid var(--border);">
        <span><strong>P${esc(ph.index)}</strong> ${esc(ph.title)} <span class="md-status-pill ${pillTone(ph.status)}">${esc(ph.status)}</span>${sumInfo}</span>
        <span style="display:inline-flex;gap:6px;">
          ${awaiting ? `<button type="button" class="btn-primary btn-sm" data-tw-signoff="${esc(tw.id)}" data-phase="${esc(ph.index)}" data-verdict="approve">${esc(L.btn_tw_approve)}</button>
          <button type="button" class="btn-outline btn-sm" data-tw-signoff="${esc(tw.id)}" data-phase="${esc(ph.index)}" data-verdict="rework">${esc(L.btn_tw_rework)}</button>` : ""}
        </span>
        ${submitInputs}
      </div>`;
    }).join("");
    return `<article class="md-item-card">
      <div class="md-item-top">
        <span class="md-item-id">${esc(tw.id)} · Phase ${esc(tw.current_phase)}</span>
        <span class="md-status-pill ${pillTone(tw.status)}">${esc(tw.status)}</span>
      </div>
      <div class="md-item-title">${esc(tw.title)}</div>
      ${phasesHtml}
    </article>`;
  }).join("");

  const wfHtml = workflows.slice().reverse().map((wf) => {
    const wfStatus = wf.status || (wf.ok ? "completed" : "failed");
    const wfTone = wf.ok ? "is-ok" : pillTone(wfStatus);
    const wfLabel = wf.ok && wfStatus === "completed" ? "passed" : wfStatus;
    return `
    <article class="md-item-card">
      <div class="md-item-top">
        <span class="md-item-id">${esc(wf.id)} · workflow</span>
        <span class="md-status-pill ${wfTone}">${esc(wfLabel)}</span>
      </div>
      <div class="md-item-title">${esc(wf.name || wf.id)}</div>
      <div class="md-item-meta">${esc(wf.summary || "")}</div>
    </article>`;
  }).join("");

  wrap.innerHTML = twHtml + wfHtml;

  wrap.querySelectorAll("[data-tw-submit]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const box = btn.closest("[data-tw-box]");
      const summary = box?.querySelector("[data-tw-summary]")?.value.trim() || L.default_tw_summary;
      const files = box?.querySelector("[data-tw-files]")?.value.trim() || "";
      try {
        await postAction({
          action: "teamwork_submit",
          tw_id: btn.dataset.twSubmit,
          phase_index: Number(btn.dataset.phase),
          summary,
          files,
        });
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      }
    });
  });

  wrap.querySelectorAll("[data-tw-signoff]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await postAction({
          action: "teamwork_signoff",
          tw_id: btn.dataset.twSignoff,
          phase_index: Number(btn.dataset.phase),
          verdict: btn.dataset.verdict,
        });
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      }
    });
  });
  restoreInlineState(wrap, snap);
}

function renderSchedules(schedules) {
  const wrap = $("schedulesList");
  if (!schedules.length) {
    wrap.innerHTML = `<div class="md-empty">${esc(L.empty_schedules)}</div>`;
    return;
  }
  wrap.innerHTML = schedules.slice().reverse().map((s) => {
    const spec = s.cron ? `cron: ${s.cron}` : `timer: ${s.delay}`;
    return `<article class="md-item-card">
      <div class="md-item-top">
        <span class="md-item-id">${esc(s.id)} · ${esc(spec)}</span>
        <span class="md-status-pill ${pillTone(s.status)}">${esc(s.status)}</span>
      </div>
      <div class="md-item-title">${esc(s.name)} → <code>${esc(s.action)}</code></div>
      <div class="md-item-meta">next: ${esc(s.next_run_at || "—")} · runs: ${esc(s.runs || 0)} ${s.prompt ? "· " + esc(s.prompt) : ""}</div>
      <div class="md-actions-row">
        <button type="button" class="btn-outline btn-sm" data-sched-rm="${esc(s.id)}">${esc(L.btn_sched_rm)}</button>
      </div>
    </article>`;
  }).join("");

  wrap.querySelectorAll("[data-sched-rm]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await postAction({action: "schedule_remove", sched_id: btn.dataset.schedRm});
        showToast(L.toast_ok, "ok");
        await refresh();
      } catch (err) {
        showToast(fmt(L.toast_err, {err: err.message}), "err");
      }
    });
  });
}

function renderBrowserRuns(runs) {
  const wrap = $("browserList");
  if (!runs.length) {
    wrap.innerHTML = `<div class="md-empty">${esc(L.empty_browser)}</div>`;
    return;
  }
  wrap.innerHTML = runs.slice().reverse().map((r) => {
    const seo = r.seo_checks || {};
    const detail = r.mode === "audit"
      ? `HTTP ${r.http_status || 0} · H1: ${seo.h1_count ?? 0} · Missing img src: ${seo.images_missing_src ?? 0}`
      : `Dispatched → ${r.role || ""} (${r.task_id || ""})`;
    return `<article class="md-item-card">
      <div class="md-item-top">
        <span class="md-item-id">${esc(r.id)} · ${esc(r.mode)}</span>
        <span class="md-status-pill ${pillTone(r.status)}">${esc(r.status)}</span>
      </div>
      <div class="md-item-title">${esc(r.clean_url || r.url)}</div>
      <div class="md-item-meta">${esc(detail)}</div>
    </article>`;
  }).join("");
}

function renderLearn(lessons, hygiene) {
  const p = hygiene?.pressure_pct ?? 0;
  const est = hygiene?.estimated_tokens ?? 0;
  const budget = hygiene?.context_budget_tokens ?? 150000;
  const recs = (hygiene?.recommendations || []).join(" ");
  $("hygieneSummary").textContent = `${p}% (~${est} / ${budget} tokens). ${recs || (IS_EN ? "Context window is clean." : "当前会话与消息板压力平稳。")}`;

  const wrap = $("lessonsList");
  if (!lessons.length) {
    wrap.innerHTML = `<div class="md-empty">${esc(L.empty_lessons)}</div>`;
    return;
  }
  wrap.innerHTML = lessons.map((item) => `
    <article class="md-item-card">
      <div class="md-item-top">
        <span class="md-item-id">${esc(item.id)} · v${esc(item.version)}</span>
        <span class="md-status-pill is-ok">${esc(item.role || "shared")}</span>
      </div>
      <div class="md-item-title">${esc(item.title)}</div>
      <div class="md-item-meta">${esc(item.summary || "")}</div>
    </article>`).join("");
}

function renderAll(data) {
  latestData = data;
  const nowStr = new Date().toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"});
  $("clock").textContent = nowStr;
  $("liveDot").className = "status-dot ok";
  $("liveText").textContent = L.service_ok;

  const activeProjName = String(data.display_name || data.project || PROJ_NAME).trim();
  if (activeProjName) {
    document.title = activeProjName + " — " + L.page_title;
    if ($("sbBrandSub")) $("sbBrandSub").textContent = activeProjName;
    if ($("projBadge")) $("projBadge").textContent = activeProjName;
    if ($("mark")) $("mark").textContent = (activeProjName.slice(0, 1) || "T").toUpperCase();
  }

  const k = data.kpis || {};
  const pPct = data.hygiene?.pressure_pct ?? 0;
  const warn = Boolean(data.hygiene?.needs_compact);

  const hPill = $("hygienePill");
  hPill.className = "md-hygiene-pill " + (warn ? "is-warn" : "is-ok");
  $("hygieneDot").className = "status-dot " + (warn ? "warn" : "ok");
  $("hygieneText").textContent = fmt(warn ? L.hygiene_warn : L.hygiene_ok, {p: pPct});

  $("kpiPgVal").textContent = String(k.active_plans_goals ?? 0);
  $("kpiPgSub").textContent = fmt(L.kpi_pg_sub, {p: k.plans_active ?? 0, g: k.goals_active ?? 0, a: k.goals_achieved ?? 0});
  $("kpiBtVal").textContent = String(k.active_boost_teamwork ?? 0);
  $("kpiBtSub").textContent = fmt(L.kpi_bt_sub, {b: k.boosts_active ?? 0, t: k.teamwork_active ?? 0});
  $("kpiScVal").textContent = String(k.active_schedules ?? 0);
  $("kpiScSub").textContent = fmt(L.kpi_sc_sub, {t: k.schedules_total ?? 0, w: k.workflows_total ?? 0});
  $("kpiLnVal").textContent = String(k.saved_lessons ?? 0);
  $("kpiLnSub").textContent = fmt(L.kpi_ln_sub, {p: pPct, b: k.browser_total ?? 0});

  $("cntMatrix").textContent = String((data.modes || []).length);
  $("cntPlans").textContent = String((data.plans || []).length);
  $("cntGoals").textContent = String((data.goals || []).length);
  $("cntBoosts").textContent = String((data.boosts || []).length);
  $("cntTeamwork").textContent = String((data.teamwork || []).length + (data.workflows || []).length);
  $("cntSchedules").textContent = String((data.schedules || []).length);
  $("cntBrowser").textContent = String((data.browser_runs || []).length);
  $("cntLearn").textContent = String((data.lessons || []).length);

  const renderIfChanged = (key, payload, fn) => {
    const h = JSON.stringify(payload);
    if (lastSectionHash[key] === h) return;
    lastSectionHash[key] = h;
    fn();
  };

  renderIfChanged("modes", [recommendedModeId, data.modes || []], () => renderMatrix(data.modes || []));
  renderIfChanged("plans", data.plans || [], () => renderPlans(data.plans || []));
  renderIfChanged("goals", data.goals || [], () => renderGoals(data.goals || []));
  renderIfChanged("boosts", data.boosts || [], () => renderBoosts(data.boosts || []));
  renderIfChanged("teamwork", [data.teamwork || [], data.workflows || []], () => renderTeamwork(data.teamwork || [], data.workflows || []));
  renderIfChanged("schedules", data.schedules || [], () => renderSchedules(data.schedules || []));
  renderIfChanged("browser", data.browser_runs || [], () => renderBrowserRuns(data.browser_runs || []));
  renderIfChanged("learn", [data.lessons || [], data.hygiene || {}], () => renderLearn(data.lessons || [], data.hygiene || {}));
}

/* ── Form Submissions ───────────────────────────────────────────── */
function bindForm(formId, buildPayload) {
  const form = $(formId);
  if (!form) return;
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(form);
    try {
      await postAction(buildPayload(fd, form));
      form.reset();
      showToast(L.toast_ok, "ok");
      await refresh();
    } catch (err) {
      showToast(fmt(L.toast_err, {err: err.message}), "err");
    }
  });
}

bindForm("plan-grill-form", (fd) => ({
  action: "plan_grill",
  title: fd.get("title") || "",
  brief: fd.get("brief") || "",
}));

bindForm("plan-draft-form", (fd) => ({
  action: "plan_draft",
  plan_id: (fd.get("plan_id") || "").toString().trim(),
  brief: fd.get("brief") || "",
  steps: fd.get("steps") || "",
}));

bindForm("goal-set-form", (fd) => ({
  action: "goal_set",
  objective: fd.get("objective") || "",
  verify_commands: fd.get("verify_commands") || "",
  role: (fd.get("role") || "").toString().trim(),
  max_iterations: Number(fd.get("max_iterations") || 5),
}));

bindForm("boost-start-form", (fd) => ({
  action: "boost_start",
  bug_brief: fd.get("bug_brief") || "",
  role: fd.get("role") || "",
  reviewer: fd.get("reviewer") || "",
}));

bindForm("teamwork-create-form", (fd) => ({
  action: "teamwork_create",
  title: fd.get("title") || "",
  phases: fd.get("phases") || "",
}));

bindForm("schedule-add-form", (fd) => ({
  action: "schedule_add",
  name: fd.get("name") || "",
  schedule_action: fd.get("schedule_action") || "inbox",
  cron: fd.get("cron") || "",
  delay: fd.get("delay") || "",
  prompt: fd.get("prompt") || "",
}));

bindForm("browser-audit-form", (fd) => ({
  action: "browser_audit",
  url: fd.get("url") || "",
  clean_url: $("br-clean").checked,
}));

bindForm("learn-add-form", (fd) => ({
  action: "learn_add",
  title: fd.get("title") || "",
  problem: fd.get("problem") || "",
  cause: fd.get("cause") || "",
  fix: fd.get("fix") || "",
  tags: fd.get("tags") || "",
}));

$("btnSchedTick").addEventListener("click", async () => {
  try {
    const res = await postAction({action: "schedule_tick"});
    showToast(`${L.toast_ok} (triggered: ${res.triggered_count ?? 0})`, "ok");
    await refresh();
  } catch (err) {
    showToast(fmt(L.toast_err, {err: err.message}), "err");
  }
});

$("btnRefresh").addEventListener("click", () => refresh());

/* ── Live Polling ───────────────────────────────────────────────── */
let refreshInFlight = false;
async function refresh() {
  if (refreshInFlight) return;
  refreshInFlight = true;
  try {
    const res = await fetch("/api/modes" + apiQuery(), {cache: "no-store"});
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();
    renderAll(data);
  } catch (_) {
    $("liveDot").className = "status-dot err";
    $("liveText").textContent = L.service_down;
  } finally {
    refreshInFlight = false;
  }
}

refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 4000);
</script>
</body>
</html>
"""


def render(cfg: TowerConfig, lang: str = "zh") -> str:
    """渲染模式武器库 `/modes` HTML 页面。"""
    norm_lang = "en" if (lang or "").lower().startswith("en") else "zh"
    html_lang = "en" if norm_lang == "en" else "zh-CN"
    proj_name = _display_name(cfg)
    safe_name = html.escape(proj_name, quote=True)
    mark = html.escape((proj_name[:1] or "T").upper(), quote=True)
    labels_json = json.dumps(LABELS[norm_lang], ensure_ascii=False)
    proj_json = json.dumps(proj_name, ensure_ascii=False)
    return (
        PAGE.replace("__NAME__", safe_name)
        .replace("__MARK__", mark)
        .replace("__LANG__", html_lang)
        .replace("__QLANG__", norm_lang)
        .replace("__LABELS__", labels_json)
        .replace("__PROJ_JSON__", proj_json)
    )
