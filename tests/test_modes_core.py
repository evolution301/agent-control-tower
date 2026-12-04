"""核心协作模式（Router / Plan / Goal / Boost / Teamwork）全链路单元测试与门禁拒绝测试。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import control_tower.dispatch as dispatch_mod
from control_tower import modes
from control_tower.config import ensure_layout, parse_config


def _make_tower(root: Path, *, verify_commands: list[str] | None = None):
    root.mkdir(parents=True, exist_ok=True)
    cfg_data = {
        "name": "modes-core-test",
        "workspace": str(root),
        "verify_commands": verify_commands if verify_commands is not None else [],
        "roles": {
            "coder": {"description": "developer", "adapter": "mock", "write_scopes": ["src/"]},
            "qa": {"description": "verifier", "adapter": "mock", "write_scopes": []},
        },
        "swarm": {
            "default_adapter": "mock",
            "default_model": "mock-default",
        },
    }
    cfg_path = root / "tower.json"
    cfg_path.write_text(json.dumps(cfg_data), encoding="utf-8")
    cfg = parse_config(cfg_path)
    ensure_layout(cfg)
    return cfg


# ---------------------------------------------------------------------------
# 1. router.py: 10-Mode Matrix + Heuristic Classifier
# ---------------------------------------------------------------------------


def test_list_modes_has_all_ten_modes_and_fields():
    res = modes.list_modes()
    assert res["ok"] is True
    assert res["count"] == 10
    expected_ids = [
        "single",
        "plan",
        "goal",
        "swarm",
        "boost",
        "workflow",
        "teamwork",
        "schedule",
        "browser",
        "learn",
    ]
    assert [m["id"] for m in res["matrix"]] == expected_ids
    for item in res["matrix"]:
        for key in (
            "id",
            "slash",
            "scenario_zh",
            "principle_zh",
            "scenario_en",
            "principle_en",
            "cli_hint",
            "dsh_tool",
        ):
            assert item.get(key), f"missing {key} in {item}"
    learn_entry = next(m for m in res["matrix"] if m["id"] == "learn")
    assert learn_entry["slash"] == "/learn / /compact-check"

    rec_en = modes.recommend_mode("reproduce flaky bug and find root cause", lang="en")
    assert rec_en["recommended"] == "boost"
    assert "4-stage" in rec_en["reason"]
    assert rec_en["scenario_en"] and rec_en["principle_en"]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("", "single"),
        ("single-file typo small fix in README.md", "single"),
        ("单文件改一行拼写错误", "single"),
        ("ambiguous architecture and design boundary alignment", "plan"),
        ("复杂需求先出方案对齐边界", "plan"),
        ("overnight run keep going until green", "goal"),
        ("通宵死磕一直跑到测试全绿为止", "goal"),
        ("refactor 4 independent parallel modules at once", "swarm"),
        ("多个独立页面并行改版", "swarm"),
        ("hunt down flaky regression bug and find root cause", "boost"),
        ("棘手 Bug 复现并查根因", "boost"),
        ("run a staged fan-out batch pipeline over 50 files", "workflow"),
        ("固定多步扇出批处理流水线", "workflow"),
        ("multi-day phased roadmap with milestone sign-off", "teamwork"),
        ("跨多天阶段里程碑研发", "teamwork"),
        ("every morning 9am cron summary and 15m countdown timer", "schedule"),
        ("每天早上定时巡检早报", "schedule"),
        ("audit webpage login screenshot at 1440 and 390 viewports", "browser"),
        ("打开浏览器验证登录态页面并截图视觉验货", "browser"),
        ("context reached 150k tokens, compact and record pitfall lesson", "learn"),
        ("长会话压缩防卡顿并把踩坑经验固化", "learn"),
    ],
)
def test_recommend_mode_deterministic_classification(query: str, expected: str):
    rec = modes.recommend_mode(query)
    assert rec["ok"] is True
    assert rec["recommended"] == expected
    assert rec["slash"]
    assert rec["reason"]
    assert rec["cli_hint"]
    assert len(rec["matrix"]) == 10
    if expected == "single":
        assert "集群" in rec["reason"]


# ---------------------------------------------------------------------------
# 2. plan_mode.py: /plan & /grill-me + Approval Hard Gate
# ---------------------------------------------------------------------------


def test_plan_mode_grill_answer_draft_approve_and_swarm_execution(tmp_path):
    cfg = _make_tower(tmp_path)

    with pytest.raises(ValueError):
        modes.grill(cfg, "   ")

    pl = modes.grill(cfg, "重构订单支付回调幂等与对账模块", title="支付幂等改造")
    assert pl["id"] == "PL-0001"
    assert pl["status"] == "grilling"
    assert len(pl["questions"]) == 4
    assert all("支付" in q for q in pl["questions"])
    assert (cfg.state_dir / "plans" / "PL-0001.json").exists()

    # Refuses execution before approval
    with pytest.raises(ValueError, match="approved"):
        modes.execute_plan(cfg, "PL-0001")

    # Refuses approval before steps exist
    with pytest.raises(ValueError, match="steps"):
        modes.approve_plan(cfg, "PL-0001")

    answered = modes.answer_grill(cfg, "PL-0001", {"scope": "仅改 src/pay/", "db": "SQLite"})
    assert answered["status"] == "answered"
    assert answered["answers"]["scope"] == "仅改 src/pay/"

    with pytest.raises(ValueError, match="approved"):
        modes.execute_plan(cfg, "PL-0001")

    with pytest.raises(ValueError):
        modes.draft_plan(cfg, "", [], plan_id="PL-0001")

    drafted = modes.draft_plan(
        cfg,
        "重构订单支付回调幂等与对账模块",
        steps=["实现幂等锁仓储", "补齐回调签名校验"],
        plan_id="PL-0001",
        files=["src/pay/idempotency.py"],
        verify_commands=["pytest -q"],
    )
    assert drafted["status"] == "draft"
    assert drafted["steps"] == [
        {"index": 1, "title": "实现幂等锁仓储", "status": "pending"},
        {"index": 2, "title": "补齐回调签名校验", "status": "pending"},
    ]

    # Draft still refused until approve_plan!
    with pytest.raises(ValueError, match="approved"):
        modes.execute_plan(cfg, "PL-0001", via="swarm")

    approved = modes.approve_plan(cfg, "PL-0001", by="tech-lead", note="边界清晰，准予开工")
    assert approved["status"] == "approved"
    assert approved["approved_by"] == "tech-lead"
    assert approved["approved_at"]

    # Re-drafting after approval invalidates prior sign-off and resets to draft!
    redrafted = modes.draft_plan(
        cfg,
        "重构订单支付回调幂等与对账模块",
        steps=["实现幂等锁仓储", "补齐回调签名校验", "对账巡检"],
        plan_id="PL-0001",
    )
    assert redrafted["status"] == "draft"
    assert redrafted["approved_by"] == ""
    with pytest.raises(ValueError, match="approved"):
        modes.execute_plan(cfg, "PL-0001", via="swarm")

    modes.approve_plan(cfg, "PL-0001", by="tech-lead")

    ledger_lines = [
        json.loads(line)
        for line in cfg.ledger_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert any(ev["event"] == "plan_approved" and ev["plan_id"] == "PL-0001" for ev in ledger_lines)

    executed = modes.execute_plan(cfg, "PL-0001", via="swarm")
    assert executed["status"] == "executed"
    assert executed["execution"]["via"] == "swarm"
    assert executed["execution"]["workers"] == ["plan-1", "plan-2", "plan-3"]
    assert all(s["status"] == "done" for s in executed["steps"])

    # Already-executed plan cannot be re-executed
    with pytest.raises(ValueError, match="approved"):
        modes.execute_plan(cfg, "PL-0001", via="swarm")


def test_plan_mode_dispatch_execution_and_multi_plan_swarm_safety(tmp_path):
    cfg = _make_tower(tmp_path)

    # First plan via dispatch (defaulting to first configured role when role="")
    p1 = modes.draft_plan(cfg, "清理过期日志归档", steps=["归档脚本", "单元测试"], title="日志归档")
    assert p1["id"] == "PL-0001"
    modes.approve_plan(cfg, "PL-0001")
    res_disp = modes.execute_plan(cfg, "PL-0001", via="dispatch")
    assert res_disp["status"] == "executed"
    assert res_disp["execution"]["via"] == "dispatch"
    assert res_disp["execution"]["role"] == "coder"
    assert len(res_disp["execution"]["tasks"]) == 2

    # Two plans executed via swarm in same tower do not collide on worker names
    p2 = modes.draft_plan(cfg, "模块 A 拆分", steps=["接口层", "实现层"])
    p3 = modes.draft_plan(cfg, "模块 B 拆分", steps=["仓储层"])
    modes.approve_plan(cfg, p2["id"])
    modes.approve_plan(cfg, p3["id"])
    r2 = modes.execute_plan(cfg, p2["id"], via="swarm")
    r3 = modes.execute_plan(cfg, p3["id"], via="swarm")
    assert r2["status"] == "executed"
    assert r3["status"] == "executed"
    assert modes.show_plan(cfg, p3["id"])["status"] == "executed"
    assert modes.list_plans(cfg)["count"] == 3


# ---------------------------------------------------------------------------
# 3. goal_mode.py: /goal Verifiable Loop + Budget Exhaustion + Stop
# ---------------------------------------------------------------------------


def test_goal_mode_refuses_empty_verify_and_inherits_config_verify(tmp_path):
    cfg_empty = _make_tower(tmp_path / "empty", verify_commands=[])
    with pytest.raises(ValueError, match="verify_commands"):
        modes.set_goal(cfg_empty, "不可验证空头目标")

    py = f'"{sys.executable}"'
    cfg_with_default = _make_tower(
        tmp_path / "default_verify",
        verify_commands=[f'{py} -c "print(\'ok\')"'],
    )
    g = modes.set_goal(cfg_with_default, "继承默认校验命令")
    assert g["id"] == "GL-0001"
    assert len(g["verify_commands"]) == 1
    assert (cfg_with_default.state_dir / "goals" / "GL-0001.json").exists()

    checked = modes.check_goal(cfg_with_default, "GL-0001")
    assert checked["status"] == "achieved"
    assert checked["passed"] is True


def test_goal_mode_repair_loop_exhaustion_and_stop(tmp_path, monkeypatch):
    cfg = _make_tower(tmp_path, verify_commands=[])
    py = f'"{sys.executable}"'
    flag_cmd = f'{py} -c "import pathlib, sys; sys.exit(0 if pathlib.Path(\'ready.flag\').exists() else 1)"'

    # 1. Failing check + real MockAdapter dispatch that never creates ready.flag -> exhausted after max_iterations
    g_exhaust = modes.set_goal(
        cfg,
        "等待不存在的 ready.flag",
        verify_commands=[flag_cmd],
        role="coder",
        max_iterations=2,
    )
    res_exhaust = modes.run_goal(cfg, g_exhaust["id"])
    assert res_exhaust["status"] == "exhausted"
    assert res_exhaust["iterations"] == 2

    # 2. Repair loop succeeds on 2nd iteration -> achieved!
    g_win = modes.set_goal(
        cfg,
        "自动修复生成 ready.flag",
        verify_commands=[flag_cmd],
        role="coder",
        max_iterations=4,
    )
    calls: list[tuple[str, str]] = []

    def fake_dispatch(c, board, role_name, brief_text):
        calls.append((role_name, brief_text))
        if len(calls) >= 2:
            (Path(c.workspace) / "ready.flag").write_text("ok\n", encoding="utf-8")
        return {"id": f"T-FIX-{len(calls)}"}

    monkeypatch.setattr(dispatch_mod, "dispatch", fake_dispatch)
    achieved = modes.run_goal(cfg, g_win["id"])
    assert achieved["status"] == "achieved"
    assert len(calls) == 2
    assert "Fix failing checks" in calls[0][1]

    # 3. Already achieved goal exits immediately on first check (0 dispatches)
    calls.clear()
    g_fast = modes.set_goal(cfg, "复验 ready.flag", verify_commands=[flag_cmd], role="coder")
    fast_res = modes.run_goal(cfg, g_fast["id"])
    assert fast_res["status"] == "achieved"
    assert len(calls) == 0

    # 4. Stop goal -> stopped; running stopped goal -> blocked
    fail_cmd = f'{py} -c "import sys; sys.exit(3)"'
    g_stop = modes.set_goal(cfg, "人工停止测试", verify_commands=[fail_cmd], role="coder")
    stopped = modes.stop_goal(cfg, g_stop["id"], reason="暂停通宵任务")
    assert stopped["status"] == "stopped"
    assert stopped["stop_reason"] == "暂停通宵任务"
    blocked = modes.run_goal(cfg, g_stop["id"])
    assert blocked["status"] == "blocked"
    assert modes.show_goal(cfg, g_stop["id"])["status"] == "blocked"
    assert modes.list_goals(cfg)["count"] == 4


# ---------------------------------------------------------------------------
# 4. boost_mode.py: Strict 4-Stage State Machine + Independent Review Iron Law
# ---------------------------------------------------------------------------


def test_boost_mode_state_gates_and_independent_reviewer_law(tmp_path):
    py = f'"{sys.executable}"'
    verify_flag_cmd = (
        f'{py} -c "import pathlib, sys; sys.exit(0 if pathlib.Path(\'suite.ok\').exists() else 1)"'
    )
    cfg = _make_tower(tmp_path, verify_commands=[verify_flag_cmd])

    bs = modes.start_boost(cfg, "高并发下订单状态偶现回退", role="coder")
    assert bs["id"] == "BS-0001"
    assert bs["stage"] == "created"
    assert (cfg.state_dir / "boosts" / "BS-0001.json").exists()

    # Cannot jump stages from `created`
    with pytest.raises(ValueError, match="reproduced"):
        modes.record_root_cause(cfg, "BS-0001", "猜测是缓存未刷新")
    with pytest.raises(ValueError, match="root_caused"):
        modes.record_fix(cfg, "BS-0001", check_cmd="pytest")
    with pytest.raises(ValueError, match="fixed"):
        modes.record_review(cfg, "BS-0001", verdict="pass", reviewer="qa")

    # Reproduce requires non-empty cmd and output
    with pytest.raises(ValueError):
        modes.record_reproduce(cfg, "BS-0001", cmd="", output="err")
    with pytest.raises(ValueError):
        modes.record_reproduce(cfg, "BS-0001", cmd="echo bug", output="", run=False)

    repro = modes.record_reproduce(
        cfg,
        "BS-0001",
        cmd=f'{py} -c "print(\'AssertionError: stale order status\')"',
        run=True,
    )
    assert repro["stage"] == "reproduced"
    assert "stale order status" in repro["reproduction"]["output"]

    # Still cannot skip root_cause straight to fix or review
    with pytest.raises(ValueError, match="root_caused"):
        modes.record_fix(cfg, "BS-0001", check_cmd="pytest")
    with pytest.raises(ValueError, match="fixed"):
        modes.record_review(cfg, "BS-0001", verdict="pass", reviewer="qa")

    rc = modes.record_root_cause(
        cfg,
        "BS-0001",
        hypothesis="异步回调缺少版本号乐观锁判断",
        files=["src/order/service.py"],
    )
    assert rc["stage"] == "root_caused"

    # Fix with run=True refuses non-zero exit code!
    with pytest.raises(ValueError, match="exit code"):
        modes.record_fix(
            cfg,
            "BS-0001",
            check_cmd=f'{py} -c "import sys; print(\'still broken\'); sys.exit(1)"',
            run=True,
        )
    assert modes.show_boost(cfg, "BS-0001")["stage"] == "root_caused"

    fx = modes.record_fix(
        cfg,
        "BS-0001",
        check_cmd=f'{py} -c "print(\'1 passed\')"',
        files=["src/order/service.py"],
        run=True,
    )
    assert fx["stage"] == "fixed"

    # Independent Review Iron Law: reviewer cannot equal author role ("coder")!
    with pytest.raises(ValueError, match="independent review"):
        modes.record_review(cfg, "BS-0001", verdict="pass", reviewer="coder")

    # run_verify=True flips verdict to fail (`rework`) when cfg.verify_commands exits non-zero
    rev_fail = modes.record_review(
        cfg,
        "BS-0001",
        verdict="pass",
        reviewer="qa",
        note="初步检查",
        run_verify=True,
    )
    assert rev_fail["status"] == "rework"
    assert rev_fail["stage"] == "rework"
    assert "verify command failed" in rev_fail["rework_reason"]

    # Rework loop: root_cause is allowed from `rework` -> fix -> independent review pass -> verified!
    modes.record_root_cause(cfg, "BS-0001", hypothesis="补齐回归夹具 suite.ok", files=["suite.ok"])
    (tmp_path / "suite.ok").write_text("green\n", encoding="utf-8")
    modes.record_fix(cfg, "BS-0001", check_cmd=verify_flag_cmd, files=["suite.ok"], run=True)

    rev_pass = modes.record_review(
        cfg,
        "BS-0001",
        verdict="pass",
        reviewer="qa",
        note="独立复核全绿通过",
        run_verify=True,
    )
    assert rev_pass["status"] == "verified"
    assert rev_pass["stage"] == "verified"
    assert modes.list_boosts(cfg)["count"] == 1


def test_boost_upfront_self_review_guard_preserved_reviewer_and_toctou_timeout(tmp_path, monkeypatch):
    import subprocess
    import control_tower.modes.boost_mode as boost_mod

    cfg = _make_tower(tmp_path)

    # 1. Upfront role != reviewer validation in start_boost
    with pytest.raises(ValueError, match="independent review"):
        modes.start_boost(cfg, "自审冲突缺陷", role="coder", reviewer="coder")

    # 2. Pre-configured custom reviewer ("auditor") is preserved when reviewer="" (even if role=="qa")
    bs = modes.start_boost(cfg, "QA 脚本自身缺陷由 auditor 复查", role="qa", reviewer="auditor")
    bid = bs["id"]
    modes.record_reproduce(cfg, bid, cmd="echo fail", output="FAIL")
    modes.record_root_cause(cfg, bid, hypothesis="断言漏判")

    # Stage regression guard: record_reproduce must reject once in root_caused
    with pytest.raises(ValueError, match="record_reproduce requires stage"):
        modes.record_reproduce(cfg, bid, cmd="echo regress", output="regress")

    modes.record_fix(cfg, bid, check_cmd="echo ok", output="OK")
    rev = modes.record_review(cfg, bid, verdict="pass")  # reviewer omitted -> must use "auditor", not "qa"!
    assert rev["stage"] == "verified"
    assert rev["last_review"]["reviewer"] == "auditor"

    # 3. TOCTOU guard inside tower_lock in record_reproduce + TimeoutExpired -> exit 124
    bs2 = modes.start_boost(cfg, "并发推进与超时验证", role="coder", reviewer="qa")
    bid2 = bs2["id"]

    orig_run_shell = boost_mod._run_shell

    def advancing_shell(c, cmd_str, timeout=300):
        # Simulate concurrent advancement to root_caused while shell command runs
        modes.record_reproduce(c, bid2, cmd="echo fast", output="FAST_REPRO", run=False)
        modes.record_root_cause(c, bid2, hypothesis="已在另一线程定根因")
        return 1, "LATE_REPRO"

    monkeypatch.setattr(boost_mod, "_run_shell", advancing_shell)
    with pytest.raises(ValueError, match="record_reproduce requires stage"):
        modes.record_reproduce(cfg, bid2, cmd="echo slow", run=True)
    assert modes.show_boost(cfg, bid2)["stage"] == "root_caused"

    # Restore _run_shell and verify subprocess.TimeoutExpired maps to exit 124
    monkeypatch.setattr(boost_mod, "_run_shell", orig_run_shell)

    def timeout_subprocess(*_a, **_kw):
        raise subprocess.TimeoutExpired(cmd="sleep 999", timeout=1, output="partial-out")

    monkeypatch.setattr(subprocess, "run", timeout_subprocess)
    with pytest.raises(ValueError, match="exit code 124"):
        modes.record_fix(cfg, bid2, check_cmd="sleep 999", run=True)


# ---------------------------------------------------------------------------
# 5. teamwork_mode.py: Multi-Phase Milestone Lock & File Existence Gates
# ---------------------------------------------------------------------------


def test_teamwork_mode_phase_locks_file_verification_and_signoff(tmp_path):
    cfg = _make_tower(tmp_path)

    tw = modes.create_teamwork(
        cfg,
        "CRM 多租户权限重构",
        phases=[
            "阶段一：数据模型与迁移脚本",
            {"title": "阶段二：接口鉴权中间件", "description": "RBAC 拦截与审计"},
        ],
    )
    assert tw["id"] == "TW-0001"
    assert tw["status"] == "active"
    assert tw["phases"][0]["status"] == "active"
    assert tw["phases"][1]["status"] == "locked"
    assert (cfg.state_dir / "teamwork" / "TW-0001.json").exists()

    # Gate 1: Cannot submit locked phase 2
    with pytest.raises(ValueError, match="locked"):
        modes.submit_phase(cfg, "TW-0001", 2, "提前交阶段二")

    # Gate 2: Cannot sign off phase 1 before submission
    with pytest.raises(ValueError, match="awaiting_signoff"):
        modes.signoff_phase(cfg, "TW-0001", 1, "approve")

    # Gate 3: Claimed file must actually exist on disk under cfg.workspace
    with pytest.raises(ValueError, match="does not exist"):
        modes.submit_phase(cfg, "TW-0001", 1, "交假文件", files=["migrations/001.sql"])

    # Gate 4: Claimed file escaping workspace is refused
    outside = tmp_path.parent / "outside_escape_test.txt"
    outside.write_text("x", encoding="utf-8")
    try:
        with pytest.raises(ValueError, match="escapes workspace"):
            modes.submit_phase(cfg, "TW-0001", 1, "越界文件", files=["../outside_escape_test.txt"])
    finally:
        outside.unlink(missing_ok=True)

    # Real deliverable for Phase 1
    mig = tmp_path / "migrations" / "001_tenant.sql"
    mig.parent.mkdir(parents=True, exist_ok=True)
    mig.write_text("CREATE TABLE tenants (id INT PRIMARY KEY);\n", encoding="utf-8")

    sub1 = modes.submit_phase(
        cfg,
        "TW-0001",
        1,
        "完成租户表结构迁移脚本",
        files=["migrations/001_tenant.sql"],
    )
    assert sub1["phases"][0]["status"] == "awaiting_signoff"

    # Rework keeps Phase 2 locked
    reworked = modes.signoff_phase(cfg, "TW-0001", 1, "rework", by="architect", note="需补充索引")
    assert reworked["phases"][0]["status"] == "rework"
    assert reworked["phases"][1]["status"] == "locked"

    # Re-submit Phase 1 and approve -> unlocks Phase 2 to active!
    modes.submit_phase(cfg, "TW-0001", 1, "已补齐租户索引", files=["migrations/001_tenant.sql"])
    approved1 = modes.signoff_phase(cfg, "TW-0001", 1, "approve", by="architect", note="通过")
    assert approved1["phases"][0]["status"] == "approved"
    assert approved1["phases"][1]["status"] == "active"
    assert approved1["current_phase"] == 2

    # Gate 5: Cannot re-submit an already approved phase
    with pytest.raises(ValueError, match="already approved"):
        modes.submit_phase(cfg, "TW-0001", 1, "重复提交")

    # Submit & approve final Phase 2 -> marks entire project `completed`
    mw = tmp_path / "src" / "rbac.py"
    mw.parent.mkdir(parents=True, exist_ok=True)
    mw.write_text("def check_role(user): return True\n", encoding="utf-8")

    modes.submit_phase(cfg, "TW-0001", 2, "RBAC 鉴权中间件已落盘", files=["src/rbac.py"])
    done = modes.signoff_phase(cfg, "TW-0001", 2, "approve", by="architect", note="全阶段收官")
    assert done["phases"][1]["status"] == "approved"
    assert done["status"] == "completed"
    assert done["completed_at"]
    assert modes.show_teamwork(cfg, "TW-0001")["status"] == "completed"
    assert modes.list_teamwork(cfg)["count"] == 1
