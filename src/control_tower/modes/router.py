"""10 模式选型矩阵与确定性启发式路由器（Mode Selector & Router）。

将单智能体与 9 大原生高级协作模式统一收口为结构化目录与零外部依赖的选型分类器，
防止“小改动盲目开集群白耗额度”或“复杂工程漏用门禁模式”。
"""

from __future__ import annotations

import re
from typing import Any

MODES_MATRIX: list[dict[str, str]] = [
    {
        "id": "single",
        "slash": "direct (单智能体直连)",
        "scenario_zh": "小改动、单文件修复、紧耦合逻辑",
        "principle_zh": "单智能体直接做；开集群只会更慢、白耗额度",
        "scenario_en": "Small edits, single-file fixes, tightly coupled logic",
        "principle_en": "Handle directly with one agent; spinning up a cluster is slower and wastes tokens",
        "cli_hint": 'tower dispatch <role> "<brief>"',
        "dsh_tool": "tower_dispatch",
    },
    {
        "id": "plan",
        "slash": "/plan / /grill-me",
        "scenario_zh": "复杂需求先对齐边界与分步方案",
        "principle_zh": "先把设计边界问透、出方案签字（approve）再动手执行",
        "scenario_en": "Ambiguous scope or architecture needing boundary alignment first",
        "principle_en": "Clarify design boundaries, draft numbered steps, and get approval before execution",
        "cli_hint": 'tower plan grill "<brief>"; tower plan draft "<brief>" --steps ...; tower plan approve PL-0001',
        "dsh_tool": "tower_plan",
    },
    {
        "id": "goal",
        "slash": "/goal",
        "scenario_zh": "长期目标自动死磕到完全达标（如通宵交付）",
        "principle_zh": "设定明确可验证目标（verify_commands），绝不中途停工直到全部归零达标",
        "scenario_en": "Long-running or overnight objectives converging until green",
        "principle_en": "Require objective verify_commands and loop repairs until every check exits 0",
        "cli_hint": 'tower goal set "<objective>" --verify "<cmd>"; tower goal run GL-0001',
        "dsh_tool": "tower_goal",
    },
    {
        "id": "swarm",
        "slash": "/swarm",
        "scenario_zh": "多个独立页面 / 模块并行改版或审查",
        "principle_zh": "第一轮只读摸底划边界 → 第二轮独立工位并行改（各管一片不撞文件）→ 独立验证者签字",
        "scenario_en": "Parallel overhauls or audits across multiple independent modules/pages",
        "principle_en": "Read-only boundary scan first -> isolated share worktrees in parallel -> independent verify gate",
        "cli_hint": 'tower swarm add <name> --brief "<brief>" --tasks "<切片1>" "<切片2>" --workspace share',
        "dsh_tool": "tower_swarm",
    },
    {
        "id": "boost",
        "slash": "/boost",
        "scenario_zh": "单个棘手 Bug、深度排障、上线前严审",
        "principle_zh": "严格四步闭环：复现（reproduce）→ 查根因（root-cause）→ 修复（fix）→ 异体独立复查（review）",
        "scenario_en": "Stubborn bugs, race conditions, deep debugging, or pre-release audits",
        "principle_en": "Strict 4-stage loop: reproduce -> root-cause -> fix -> independent review (reviewer != author)",
        "cli_hint": 'tower boost start "<bug>"; tower boost reproduce BS-0001 --cmd "<cmd>" --run',
        "dsh_tool": "tower_boost",
    },
    {
        "id": "workflow",
        "slash": "/run-workflow",
        "scenario_zh": "固定多步批处理 / 扇出流水线",
        "principle_zh": "Python 确定性编排 parallel() / pipeline() / phase() 扇出与阶段门禁",
        "scenario_en": "Deterministic multi-stage batch processing and fan-out pipelines",
        "principle_en": "Compose Python step() / parallel() / pipeline() / phase() blocks with hard shell gates",
        "cli_hint": "tower workflow run --script <workflow.py>",
        "dsh_tool": "tower_workflow",
    },
    {
        "id": "teamwork",
        "slash": "/teamwork",
        "scenario_zh": "跨多天、有阶段里程碑的大型研发",
        "principle_zh": "分阶段推进与产物审计，每阶段汇报签字（signoff）后才解锁下一阶段",
        "scenario_en": "Multi-day engineering roadmaps with phased milestones",
        "principle_en": "Keep later phases locked until claimed files are verified on disk and signed off",
        "cli_hint": 'tower teamwork create "<title>" --phases "阶段1" "阶段2"',
        "dsh_tool": "tower_teamwork",
    },
    {
        "id": "schedule",
        "slash": "/schedule / /automation",
        "scenario_zh": "定时巡检、早晚报、一次性倒计时",
        "principle_zh": "非阻塞 Cron 周期任务或一次性倒计时提醒（严禁使用 shell sleep 阻塞）",
        "scenario_en": "Recurring inspections, daily digests, or one-shot countdown timers",
        "principle_en": "Non-blocking 5-field Cron or countdown schedules ticked by worker (never shell sleep)",
        "cli_hint": 'tower schedule add <name> --cron "0 9 * * *" --action inbox --prompt "<msg>"',
        "dsh_tool": "tower_schedule",
    },
    {
        "id": "browser",
        "slash": "/browser",
        "scenario_zh": "网页交互操作、登录态页面、视觉验货",
        "principle_zh": "打开无参数干净 URL，实测桌面（1440×900）+ 手机（390×844）截图与真实交互悬停校验",
        "scenario_en": "Live webpage interaction, authenticated pages, and dual-viewport visual QA",
        "principle_en": "Audit clean URLs without tracking params across Desktop 1440x900 + Mobile 390x844 and hover states",
        "cli_hint": "tower browser audit <url> --clean-url",
        "dsh_tool": "tower_browser",
    },
    {
        "id": "learn",
        "slash": "/learn / /compact-check",
        "scenario_zh": "长会话防卡顿 & 踩坑经验固化",
        "principle_zh": "接近 ~150k token 主动提醒 /compact 减负；解决棘手难题后用 /learn 持久化技能卡",
        "scenario_en": "150k context-window hygiene & reusable pitfall playbook persistence",
        "principle_en": "Check ~150k token pressure via /compact-check before bloat and persist verified lessons via /learn",
        "cli_hint": 'tower learn add "<title>" --problem "..." --fix "..."; tower learn hygiene',
        "dsh_tool": "tower_learn",
    },
]

_MODES_BY_ID: dict[str, dict[str, str]] = {entry["id"]: entry for entry in MODES_MATRIX}

# 确定性加权信号规则：(模式 ID, 正则表达式, 权重, 命中说明词)
_RULES: list[tuple[str, re.Pattern[str], int, str]] = [
    # 10. learn / compact-check
    ("learn", re.compile(r"(?:150\s*k|compact|hygiene|context\s*(?:window|limit|bloat|full|overflow)|token\s*(?:limit|budget))", re.I), 6, "长会话上下文治理"),
    ("learn", re.compile(r"(?:\b(?:lesson|lessons|pitfall|pitfalls|postmortem|playbook)\b|/learn|/compact(?:-check)?|踩坑|经验固化|沉淀技能|上下文过长|防卡顿|压缩会话)", re.I), 6, "踩坑经验沉淀与防卡顿"),
    # 8. schedule / automation
    ("schedule", re.compile(r"(?:\bcron\b|/\*\d+|\bevery\s+(?:morning|evening|night|day|monday|tuesday|wednesday|thursday|friday|hour|week|minute)\b)", re.I), 7, "Cron 周期触发"),
    ("schedule", re.compile(r"(?:\b(?:timer|countdown|recurring|scheduled|daily\s+report)\b|/schedule|/automation|定时|周期巡检|每天早上|每周|早晚报|早报|晚报|倒计时|闹钟)", re.I), 6, "定时巡检或倒计时提醒"),
    # 9. browser
    ("browser", re.compile(r"(?:1440\s*[x×*]\s*900|390\s*[x×*]\s*844|\b1440\b|\b390\b)", re.I), 7, "双端标准视口验货（1440/390）"),
    ("browser", re.compile(r"(?:\b(?:webpage|screenshot|screenshots|playwright|headless|viewport|dom)\b|/browser|https?://)", re.I), 6, "真实浏览器与截图验证"),
    ("browser", re.compile(r"(?:\blogin\b|网页|浏览器|登录态|登录页|视觉验货|截图|裂图|横向溢出|悬停)", re.I), 4, "网页登录态与交互视觉审查"),
    # 7. teamwork
    ("teamwork", re.compile(r"(?:\b(?:multi-day|multiday|phased\s+roadmap|roadmap|milestone|milestones|sign-off|signoff)\b|/teamwork)", re.I), 7, "跨多天里程碑与阶段签字"),
    ("teamwork", re.compile(r"(?:跨多天|阶段里程碑|分阶段研发|里程碑签字|阶段门禁|大型研发)", re.I), 7, "跨多天分阶段审计推进"),
    # 6. workflow
    ("workflow", re.compile(r"(?:\b(?:fan-out|fanout|pipeline|batch\s+process\w*|batch\s+job\w*|batch\s+audit|batch)\b|/run-workflow)", re.I), 6, "固定多步扇出或批处理流水线"),
    ("workflow", re.compile(r"(?:扇出|流水线|批处理|批量跑|多阶段管道|固定多步)", re.I), 6, "确定性编排扇出流水线"),
    # 3. goal
    ("goal", re.compile(r"(?:\b(?:overnight|until\s+green|until\s+(?:all\s+)?(?:tests?\s+)?pass\w*|keep\s+going|unattended)\b|/goal)", re.I), 7, "长期目标持续死磕直到达标"),
    ("goal", re.compile(r"(?:通宵|死磕|一直跑|全绿为止|不达标不停|自动收敛)", re.I), 7, "可验证长期目标闭环"),
    # 4. swarm
    ("swarm", re.compile(r"(?:\b(?:parallel\s+(?:modules?|pages?|files?|workers?|agents?)|independent\s+(?:modules?|pages?)|sharded|worktree|swarm)\b|/swarm)", re.I), 7, "多独立模块/页面并行推进"),
    ("swarm", re.compile(r"(?:\bparallel\b|多个独立页面|多模块并行|并行改版|并行审查|蜂群|各管一片)", re.I), 5, "独立分片并行协作"),
    # 5. boost
    ("boost", re.compile(r"(?:\b(?:root\s*cause|regression|reproduce|flaky|segfault|deadlock|race\s+condition|bug\s*hunt)\b|/boost)", re.I), 7, "复现与根因排障严审"),
    ("boost", re.compile(r"(?:\b(?:bug|crash|broken|defect)\b|棘手\s*bug|深度排障|查根因|复现|上线前严审|偶现报错)", re.I), 5, "棘手缺陷四步闭环排障"),
    # 2. plan
    ("plan", re.compile(r"(?:\b(?:ambiguous|architecture|design\s+boundary|design\s+doc|clarify|scope\s+alignment|rfc|grill)\b|/plan|/grill-me)", re.I), 6, "架构设计与需求边界对齐"),
    ("plan", re.compile(r"(?:方案对齐|边界不清|需求模糊|先出方案|架构设计|拆解澄清|问透)", re.I), 6, "编码前先对齐边界并签字"),
    # 1. single
    ("single", re.compile(r"(?:\b(?:single-file|single\s+file|typo|small\s+fix|one-line|one\s+liner|minor\s+fix|trivial|tightly\s+coupled|rename\s+variable)\b)", re.I), 8, "单文件/小改动/紧耦合修复"),
    ("single", re.compile(r"(?:单文件|小改动|改一行|拼写错误|紧耦合|微调文案|顺手修)", re.I), 8, "轻量单点修改"),
]

_REASON_TEMPLATES: dict[str, str] = {
    "single": "识别为{signals}场景：建议单智能体直接完成，切勿盲目开启多代理集群（开集群只会更慢、白耗额度）。",
    "plan": "识别为{signals}场景：需求边界或架构尚需拍板，建议先用 `/plan` / `/grill-me` 问透边界、获批（approve）后再动手。",
    "goal": "识别为{signals}场景：适合用 `/goal` 绑定客观 `verify_commands`，自动循环修复校验直至 100% 达标。",
    "swarm": "识别为{signals}场景：各切片边界独立，适合用 `/swarm` 分配独立工位（`share`）并行推进，最后由独立验证者签字。",
    "boost": "识别为{signals}场景：建议启用 `/boost` 强制走完「复现 → 查根因 → 修复 → 异体独立复查」四步铁律。",
    "workflow": "识别为{signals}场景：步骤结构固定，适合用 `/run-workflow` 编排 `parallel()` / `pipeline()` / `phase()`。",
    "teamwork": "识别为{signals}场景：周期跨多天且有阶段依赖，建议用 `/teamwork` 逐阶段校验落盘产物并人工签字放行。",
    "schedule": "识别为{signals}场景：建议用 `/schedule` / `/automation` 注册非阻塞 Cron 或倒计时任务（严禁 shell sleep）。",
    "browser": "识别为{signals}场景：建议用 `/browser` 打开无参数干净 URL，实测桌面 1440×900 与手机 390×844 双端截图与真实交互。",
    "learn": "识别为{signals}场景：建议用 `/compact-check` 检查长会话水位（配合宿主 `/compact` 减负），或用 `/learn` 将排障经验沉淀入技能库。",
}

_REASON_TEMPLATES_EN: dict[str, str] = {
    "single": "Detected single-point/tightly coupled work: handle directly with one agent rather than spinning up a cluster.",
    "plan": "Scope or architecture boundaries need alignment first: use `/plan` / `/grill-me` and approve before executing.",
    "goal": "Long-running verifiable objective: bind objective `verify_commands` with `/goal` and iterate until green.",
    "swarm": "Independent parallel slices detected: fan out isolated `share` worktrees via `/swarm` and verify before landing.",
    "boost": "Deep debugging or audit scenario: enforce the 4-stage `/boost` loop (reproduce -> root-cause -> fix -> independent review).",
    "workflow": "Structured multi-step pipeline: orchestrate deterministic `parallel()` / `pipeline()` / `phase()` stages via `/run-workflow`.",
    "teamwork": "Multi-day milestone roadmap: use `/teamwork` to gate later phases on verified disk deliverables and operator sign-off.",
    "schedule": "Scheduled or countdown trigger: register a non-blocking Cron or timer task with `/schedule` (never shell sleep).",
    "browser": "Live web/UI verification: audit the clean URL across Desktop 1440x900 + Mobile 390x844 and interactive states with `/browser`.",
    "learn": "Context hygiene or pitfall capture: check ~150k token pressure via `/compact-check` and persist verified lessons via `/learn`.",
}


def list_modes() -> dict[str, Any]:
    """返回完整 10 模式选型矩阵。"""
    return {
        "ok": True,
        "count": len(MODES_MATRIX),
        "matrix": [dict(item) for item in MODES_MATRIX],
    }


def recommend_mode(text: str, lang: str = "zh") -> dict[str, Any]:
    """根据任务描述确定性推荐最匹配的协作模式，并附中英文理由与命令提示。"""
    cleaned = (text or "").strip()
    is_en = (lang or "").strip().lower().startswith("en")
    if not cleaned:
        chosen = _MODES_BY_ID["single"]
        reason_zh = "未提供复杂多模块特征描述，默认采用单智能体直接执行（避免盲目开启集群白耗额度；若需求边界未定可改用 /plan）。"
        reason_en = "No multi-module or long-running signals provided; defaulting to direct single-agent execution (use /plan if scope is ambiguous)."
        return {
            "ok": True,
            "query": cleaned,
            "recommended": chosen["id"],
            "slash": chosen["slash"],
            "reason": reason_en if is_en else reason_zh,
            "reason_zh": reason_zh,
            "reason_en": reason_en,
            "cli_hint": chosen["cli_hint"],
            "dsh_tool": chosen["dsh_tool"],
            "scenario_zh": chosen["scenario_zh"],
            "principle_zh": chosen["principle_zh"],
            "scenario_en": chosen["scenario_en"],
            "principle_en": chosen["principle_en"],
            "matrix": [dict(item) for item in MODES_MATRIX],
        }

    scores: dict[str, int] = {entry["id"]: 0 for entry in MODES_MATRIX}
    matched_labels: dict[str, list[str]] = {entry["id"]: [] for entry in MODES_MATRIX}

    for mode_id, pattern, weight, label in _RULES:
        if pattern.search(cleaned):
            scores[mode_id] += weight
            if label not in matched_labels[mode_id]:
                matched_labels[mode_id].append(label)

    best_id = "single"
    best_score = 0
    # 按稳定优先级挑选最高分模式
    priority_order = [
        "single",
        "learn",
        "schedule",
        "browser",
        "teamwork",
        "workflow",
        "goal",
        "swarm",
        "boost",
        "plan",
    ]
    for candidate in priority_order:
        if scores[candidate] > best_score:
            best_score = scores[candidate]
            best_id = candidate

    chosen = _MODES_BY_ID[best_id]
    if best_score == 0:
        reason_zh = (
            "未检测到跨模块并行、长期通宵跑批或复杂里程碑特征，建议优先用单智能体直接完成"
            "（小改动开集群只会更慢且白耗额度）。"
        )
        reason_en = (
            "No parallel multi-module, overnight loop, or phased milestone signals detected; "
            "prefer direct single-agent execution to avoid wasting cluster quota."
        )
    else:
        signals = "、".join(matched_labels[best_id]) or chosen["scenario_zh"]
        reason_zh = _REASON_TEMPLATES[best_id].format(signals=signals)
        reason_en = _REASON_TEMPLATES_EN[best_id]

    return {
        "ok": True,
        "query": cleaned,
        "recommended": chosen["id"],
        "slash": chosen["slash"],
        "reason": reason_en if is_en else reason_zh,
        "reason_zh": reason_zh,
        "reason_en": reason_en,
        "cli_hint": chosen["cli_hint"],
        "dsh_tool": chosen["dsh_tool"],
        "scenario_zh": chosen["scenario_zh"],
        "principle_zh": chosen["principle_zh"],
        "scenario_en": chosen["scenario_en"],
        "principle_en": chosen["principle_en"],
        "scores": scores,
        "matrix": [dict(item) for item in MODES_MATRIX],
    }
