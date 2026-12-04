"""End-to-end integration tests for `modes_cli`, `worker` schedule ticks, `plugin_install`,
and cross-language Node (`packages/dsh-tower`) <-> Python (`control_tower`) CLI execution.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from control_tower import cli, plugin_install, worker
from control_tower.board import Board
from control_tower.config import ensure_layout, parse_config
from control_tower.ops_modes import browser_mode
from control_tower.ops_modes.schedule_mode import add_schedule, list_schedules

REPO_ROOT = Path(__file__).resolve().parents[1]
DSH_BUNDLE_DIR = REPO_ROOT / "packages" / "dsh-tower"


@pytest.fixture()
def isolated_tower(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a real temporary tower workspace with mock roles (`backend`, `qa`, `frontend`)."""
    tower_home = tmp_path / "tower_home"
    tower_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TOWER_HOME", str(tower_home))

    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    cfg_data = {
        "name": "modes-e2e-tower",
        "workspace": str(ws),
        "roles": {
            "backend": {
                "description": "Backend mock engineer",
                "adapter": "mock",
                "write_scopes": ["src/"],
                "max_rounds": 3,
            },
            "frontend": {
                "description": "Frontend mock engineer",
                "adapter": "mock",
                "write_scopes": ["web/"],
                "max_rounds": 3,
            },
            "qa": {
                "description": "Independent QA verifier",
                "adapter": "mock",
                "write_scopes": [],
                "max_rounds": 2,
            },
        },
        "verify_commands": [],
    }
    (ws / "tower.json").write_text(json.dumps(cfg_data, indent=2), encoding="utf-8")
    for role in ("backend", "frontend", "qa"):
        rdir = ws / "roles" / role
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "AGENT.md").write_text(f"# {role}\nMock charter.\n", encoding="utf-8")

    cfg = parse_config(ws / "tower.json")
    ensure_layout(cfg)
    return ws


def _run_cli(
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    *,
    expect_code: int = 0,
) -> tuple[int, str, str]:
    code = cli.main(argv)
    captured = capsys.readouterr()
    assert code == expect_code, (
        f"argv={argv!r} exited {code} (expected {expect_code})\n"
        f"STDOUT:\n{captured.out}\nSTDERR:\n{captured.err}"
    )
    return code, captured.out, captured.err


def _run_cli_json(
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    *,
    expect_write_banner: bool = False,
) -> dict:
    _, out, err = _run_cli(capsys, [*argv, "--json"], expect_code=0)
    if expect_write_banner:
        assert "resolved workspace =" in err
    return json.loads(out)


# ===========================================================================
# 1. Modes Router CLI (works even outside a tower workspace)
# ===========================================================================


def test_cli_modes_matrix_and_recommend_json_and_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Run from an empty directory with NO tower.toml to prove router needs no workspace
    empty_dir = tmp_path / "nowhere"
    empty_dir.mkdir()
    monkeypatch.chdir(empty_dir)

    matrix = _run_cli_json(capsys, ["modes"])
    assert matrix["ok"] is True
    assert matrix["count"] == 10
    ids = [m["id"] for m in matrix["matrix"]]
    assert ids == [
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

    rec = _run_cli_json(capsys, ["modes", "recommend", "重构 4 个独立页面并行改版"])
    assert rec["recommended"] == "swarm"
    assert "/swarm" in rec["slash"]

    # Text mode
    _, out_list, _ = _run_cli(capsys, ["modes"])
    assert "10" in out_list and "/swarm" in out_list
    _, out_rec, _ = _run_cli(capsys, ["modes", "recommend", "改一行拼写错误"])
    assert "single" in out_rec


# ===========================================================================
# 2. Plan, Goal, Boost, Teamwork CLI (--json + text + gates + flag aliases)
# ===========================================================================


def test_cli_plan_full_lifecycle_and_approval_gate(
    isolated_tower: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ws = str(isolated_tower)

    grilled = _run_cli_json(
        capsys,
        ["--workspace", ws, "plan", "grill", "重构订单结算与退款模块", "--title", "结算重构"],
        expect_write_banner=True,
    )
    plan_id = grilled["id"]
    assert plan_id == "PL-0001"
    assert grilled["status"] == "grilling"
    assert len(grilled["questions"]) == 4

    answered = _run_cli_json(
        capsys,
        [
            "--workspace",
            ws,
            "plan",
            "answer",
            plan_id,
            "--answers-json",
            json.dumps({"Q1": "保持 REST 契约不变", "Q2": "严禁触碰旧账单表"}, ensure_ascii=False),
        ],
        expect_write_banner=True,
    )
    assert answered["status"] == "answered"

    drafted = _run_cli_json(
        capsys,
        [
            "--workspace",
            ws,
            "plan",
            "draft",
            "重构订单结算与退款模块",
            "--plan-id",
            plan_id,
            "--steps",
            "梳理退款状态机",
            "补齐幂等校验测试",
            "--title",
            "结算重构 v2",
        ],
        expect_write_banner=True,
    )
    assert drafted["status"] == "draft"
    assert len(drafted["steps"]) == 2

    # Unapproved execute MUST fail with exit code 2
    _, _, err = _run_cli(
        capsys,
        ["--workspace", ws, "plan", "execute", plan_id, "--via", "dispatch", "--role", "backend", "--json"],
        expect_code=2,
    )
    assert "approved" in err

    approved = _run_cli_json(
        capsys,
        ["--workspace", ws, "plan", "approve", plan_id, "--note", "架构评审通过"],
        expect_write_banner=True,
    )
    assert approved["status"] == "approved"

    executed = _run_cli_json(
        capsys,
        ["--workspace", ws, "plan", "execute", plan_id, "--via", "dispatch", "--role", "backend"],
        expect_write_banner=True,
    )
    assert executed["status"] == "executed"
    assert len(executed["execution"]["tasks"]) == 2

    shown = _run_cli_json(capsys, ["--workspace", ws, "plan", "show", plan_id])
    assert shown["id"] == plan_id
    listed = _run_cli_json(capsys, ["--workspace", ws, "plan", "list"])
    assert listed["count"] == 1

    # Human text mode for show & list
    _, text_show, _ = _run_cli(capsys, ["--workspace", ws, "plan", "show"])
    assert plan_id in text_show and "executed" in text_show
    _, text_list, _ = _run_cli(capsys, ["--workspace", ws, "plan", "list"])
    assert plan_id in text_list


def test_cli_goal_optional_ids_and_overrides(
    isolated_tower: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ws = str(isolated_tower)
    pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
    fail_cmd = f'"{sys.executable}" -c "import sys; sys.exit(1)"'

    # Empty verify_commands rejected
    _run_cli(capsys, ["--workspace", ws, "goal", "set", "空头目标"], expect_code=2)

    g1 = _run_cli_json(
        capsys,
        ["--workspace", ws, "goal", "set", "先建一个必过目标", "--verify", pass_cmd, "--max-iter", "2"],
        expect_write_banner=True,
    )
    assert g1["id"] == "GL-0001"

    # Omit goal_id on `goal check` -> checks latest active goal (GL-0001) and marks achieved!
    chk1 = _run_cli_json(capsys, ["--workspace", ws, "goal", "check"], expect_write_banner=True)
    assert chk1["id"] == "GL-0001"
    assert chk1["status"] == "achieved"

    # Create a second active goal with a failing check, test `goal run` with `--role` & `--max-iter` override
    g2 = _run_cli_json(
        capsys,
        ["--workspace", ws, "goal", "set", "待修复目标", "--verify", fail_cmd],
        expect_write_banner=True,
    )
    assert g2["id"] == "GL-0002"

    ran2 = _run_cli_json(
        capsys,
        ["--workspace", ws, "goal", "run", "--role", "backend", "--max-iter", "1"],
        expect_write_banner=True,
    )
    assert ran2["id"] == "GL-0002"
    assert ran2["status"] == "exhausted"
    assert ran2["iterations"] == 1

    # Stop & status (with and without ID, JSON + text)
    stopped = _run_cli_json(
        capsys,
        ["--workspace", ws, "goal", "stop", "GL-0002", "--reason", "人工暂停"],
        expect_write_banner=True,
    )
    assert stopped["status"] == "stopped"

    st_all = _run_cli_json(capsys, ["--workspace", ws, "goal", "status"])
    assert st_all["count"] == 2
    _, text_st, _ = _run_cli(capsys, ["--workspace", ws, "goal", "status"])
    assert "GL-0001" in text_st and "GL-0002" in text_st


def test_cli_boost_four_stage_machine_and_both_flag_aliases(
    isolated_tower: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ws = str(isolated_tower)
    ok_cmd = f'"{sys.executable}" -c "print(\'FIXED_OK\')"'
    fail_cmd = f'"{sys.executable}" -c "import sys; print(\'BOOM_TRACE\'); sys.exit(1)"'

    b1 = _run_cli_json(
        capsys,
        ["--workspace", ws, "boost", "start", "并发写锁偶现死锁", "--role", "backend", "--reviewer", "qa"],
        expect_write_banner=True,
    )
    bid = b1["id"]
    assert bid == "BS-0001"

    # Skipping straight to fix MUST fail
    _run_cli(capsys, ["--workspace", ws, "boost", "fix", bid, "--cmd", ok_cmd], expect_code=2)

    rep = _run_cli_json(
        capsys,
        ["--workspace", ws, "boost", "reproduce", bid, "--cmd", fail_cmd, "--run"],
        expect_write_banner=True,
    )
    assert rep["stage"] == "reproduced"
    assert "BOOM_TRACE" in rep["reproduction"]["output"]

    rc = _run_cli_json(
        capsys,
        [
            "--workspace",
            ws,
            "boost",
            "root-cause",
            bid,
            "--hypothesis",
            "锁顺序反转导致死锁",
            "--files",
            "src/lock.py",
        ],
        expect_write_banner=True,
    )
    assert rc["stage"] == "root_caused"

    # Alias 1: `--check-cmd` on `boost fix`
    fx = _run_cli_json(
        capsys,
        ["--workspace", ws, "boost", "fix", bid, "--check-cmd", ok_cmd, "--run", "--files", "src/lock.py"],
        expect_write_banner=True,
    )
    assert fx["stage"] == "fixed"

    # Self-review (reviewer == author role 'backend') MUST be rejected!
    _run_cli(
        capsys,
        ["--workspace", ws, "boost", "review", bid, "--verdict", "pass", "--reviewer", "backend"],
        expect_code=2,
    )

    # Alias 2: `--run-verify` on `boost review` (first reject to test `--cmd` & `--run` on round 2!)
    rework = _run_cli_json(
        capsys,
        ["--workspace", ws, "boost", "review", bid, "--verdict", "fail", "--reviewer", "qa", "--note", "补边界用例", "--run-verify"],
        expect_write_banner=True,
    )
    assert rework["stage"] == "rework"

    # Re-enter root-cause -> fix (using `--cmd` alias) -> review (using `--run` alias)
    _run_cli_json(
        capsys,
        ["--workspace", ws, "boost", "root-cause", bid, "--hypothesis", "补充空超时分支"],
        expect_write_banner=True,
    )
    _run_cli_json(
        capsys,
        ["--workspace", ws, "boost", "fix", bid, "--cmd", ok_cmd, "--run"],
        expect_write_banner=True,
    )
    verified = _run_cli_json(
        capsys,
        ["--workspace", ws, "boost", "review", bid, "--verdict", "pass", "--reviewer", "qa", "--run"],
        expect_write_banner=True,
    )
    assert verified["stage"] == "verified"

    _, text_out, _ = _run_cli(capsys, ["--workspace", ws, "boost", "status", bid])
    assert bid in text_out and "verified" in text_out
    _, list_out, _ = _run_cli(capsys, ["--workspace", ws, "boost", "status"])
    assert bid in list_out


def test_cli_workflow_and_teamwork_json_and_text(
    isolated_tower: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ws = str(isolated_tower)

    # 1. workflow (--spec-json & --script & status)
    spec = {
        "type": "pipeline",
        "stages": [
            {"type": "step", "name": "slice-a", "brief": "Analyze module A", "via": "dispatch", "role": "backend"},
            {"type": "step", "name": "slice-b", "brief": "Follow up on {prev}", "via": "dispatch", "role": "qa"},
        ],
    }
    wf1 = _run_cli_json(
        capsys,
        ["--workspace", ws, "workflow", "run", "--spec-json", json.dumps(spec), "--name", "spec-pipe"],
        expect_write_banner=True,
    )
    assert wf1["id"] == "WF-0001"
    assert wf1["ok"] is True

    wf_script = isolated_tower / "sample_wf.py"
    wf_script.write_text(
        "WORKFLOW = phase('gate-phase', step('check-step', fn=lambda cfg, prev: 'STEP_GREEN'), "
        f"gate_cmd=r'\"{sys.executable}\" -c \"import sys; sys.exit(0)\"')\n",
        encoding="utf-8",
    )
    wf2 = _run_cli_json(
        capsys,
        ["--workspace", ws, "workflow", "run", "--script", str(wf_script), "--name", "py-flow"],
        expect_write_banner=True,
    )
    assert wf2["id"] == "WF-0002"
    assert wf2["status"] == "completed"

    _, wf_text, _ = _run_cli(capsys, ["--workspace", ws, "workflow", "status"])
    assert "WF-0001" in wf_text and "WF-0002" in wf_text

    # 2. teamwork (create -> locked check -> submit -> signoff -> complete)
    tw = _run_cli_json(
        capsys,
        ["--workspace", ws, "teamwork", "create", "跨阶段官网改版", "--phases", "架构设计", "前端落地"],
        expect_write_banner=True,
    )
    tw_id = tw["id"]
    assert tw_id == "TW-0001"

    # Submitting locked phase 2 fails
    _run_cli(
        capsys,
        ["--workspace", ws, "teamwork", "submit", tw_id, "--phase", "2", "--summary", "抢跑"],
        expect_code=2,
    )

    # Create real deliverable on disk for phase 1 & phase 2
    (isolated_tower / "design.md").write_text("# Design\n", encoding="utf-8")
    (isolated_tower / "index.html").write_text("<h1>Ready</h1>\n", encoding="utf-8")

    _run_cli_json(
        capsys,
        ["--workspace", ws, "teamwork", "submit", tw_id, "--phase", "1", "--summary", "设计定稿", "--files", "design.md"],
        expect_write_banner=True,
    )
    s1 = _run_cli_json(
        capsys,
        ["--workspace", ws, "teamwork", "signoff", tw_id, "--phase", "1", "--verdict", "approve", "--note", "通过"],
        expect_write_banner=True,
    )
    assert s1["current_phase"] == 2
    assert s1["phases"][1]["status"] == "active"

    _run_cli_json(
        capsys,
        ["--workspace", ws, "teamwork", "submit", tw_id, "--phase", "2", "--summary", "页面上线", "--files", "index.html"],
        expect_write_banner=True,
    )
    s2 = _run_cli_json(
        capsys,
        ["--workspace", ws, "teamwork", "signoff", tw_id, "--phase", "2", "--verdict", "approve"],
        expect_write_banner=True,
    )
    assert s2["status"] == "completed"

    _, tw_text, _ = _run_cli(capsys, ["--workspace", ws, "teamwork", "status"])
    assert tw_id in tw_text and "completed" in tw_text


def test_cli_schedule_browser_and_learn_modes(
    isolated_tower: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ws = str(isolated_tower)

    # 1. schedule
    sc1 = _run_cli_json(
        capsys,
        ["--workspace", ws, "schedule", "add", "daily-digest", "--cron", "0 9 * * *", "--action", "inbox", "--prompt", "早报巡检"],
        expect_write_banner=True,
    )
    assert sc1["id"] == "SC-0001"
    sc2 = _run_cli_json(
        capsys,
        ["--workspace", ws, "schedule", "add", "quick-timer", "--in", "15m", "--action", "inbox", "--prompt", "倒计时提醒"],
        expect_write_banner=True,
    )
    assert sc2["id"] == "SC-0002"

    tick_res = _run_cli_json(capsys, ["--workspace", ws, "schedule", "tick"], expect_write_banner=True)
    assert tick_res["ok"] is True

    _, sc_text, _ = _run_cli(capsys, ["--workspace", ws, "schedule", "list"])
    assert "SC-0001" in sc_text and "SC-0002" in sc_text

    rm_res = _run_cli_json(capsys, ["--workspace", ws, "schedule", "remove", "SC-0002"], expect_write_banner=True)
    assert rm_res["id"] == "SC-0002"

    # 2. browser (local HTTP server + clean URL stripping + dispatch)
    monkeypatch.setattr(browser_mode, "discover_browser_binary", lambda: None)

    html_payload = (
        "<!doctype html><html><head><title>Tower Product</title>"
        '<script type="application/ld+json">{"@type":"Organization","name":"Tower"}</script>'
        "</head><body><h1>Clean Hero</h1><img src='/logo.png'></body></html>"
    ).encode("utf-8")

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html_payload)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        dirty_url = f"http://127.0.0.1:{port}/landing?utm_source=fb&nocache=1&lang=zh"
        audit_res = _run_cli_json(
            capsys,
            ["--workspace", ws, "browser", "audit", dirty_url, "--clean-url"],
            expect_write_banner=True,
        )
        assert audit_res["id"] == "BR-0001"
        assert audit_res["ok"] is True
        assert audit_res["http_status"] == 200
        assert audit_res["audited_url"] == f"http://127.0.0.1:{port}/landing?lang=zh"
        assert set(audit_res["dirty_params_stripped"]) == {"utm_source", "nocache"}
    finally:
        srv.shutdown()
        srv.server_close()

    disp_res = _run_cli_json(
        capsys,
        ["--workspace", ws, "browser", "dispatch", "https://example.com/shop?fbclid=123", "--brief", "验移动端抽屉菜单", "--role", "qa"],
        expect_write_banner=True,
    )
    assert disp_res["id"] == "BR-0002"
    assert disp_res["clean_url"] == "https://example.com/shop"

    _, br_text, _ = _run_cli(capsys, ["--workspace", ws, "browser", "status"])
    assert "BR-0001" in br_text and "BR-0002" in br_text

    # 3. learn (add, search, list, hygiene)
    ln_add = _run_cli_json(
        capsys,
        [
            "--workspace",
            ws,
            "learn",
            "add",
            "PowerShell 5.1 管道编码踩坑",
            "--problem",
            "中文 JSON 经默认编码输出出现乱码",
            "--fix",
            "强制 UTF-8 流或 ensure_ascii=True",
            "--cause",
            "cp936 代码页",
            "--role",
            "backend",
        ],
        expect_write_banner=True,
    )
    assert ln_add["ok"] is True
    assert ln_add["version"] == 1

    ln_search = _run_cli_json(capsys, ["--workspace", ws, "learn", "search", "PowerShell"])
    assert ln_search["count"] >= 1

    _, ln_list_text, _ = _run_cli(capsys, ["--workspace", ws, "learn", "list"])
    assert ln_add["slug"] in ln_list_text

    hyg = _run_cli_json(capsys, ["--workspace", ws, "learn", "hygiene", "--threshold", "80"])
    assert hyg["ok"] is True
    assert isinstance(hyg["needs_compact"], bool)
    _, hyg_text, _ = _run_cli(capsys, ["--workspace", ws, "learn", "hygiene"])
    assert "tokens" in hyg_text


# ===========================================================================
# 3. Worker Periodic Loop Schedule Hook (throttled + crash-proof)
# ===========================================================================


def test_worker_loop_ticks_due_schedules_and_survives_errors(
    isolated_tower: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = parse_config(isolated_tower / "tower.json")
    past = datetime.now().astimezone().replace(microsecond=0) - timedelta(minutes=20)
    sched = add_schedule(
        cfg,
        "overdue-inbox-ping",
        "inbox",
        delay="1m",
        prompt="worker auto-triggered schedule",
        now=past,
    )
    assert sched["status"] == "active"

    # Running worker --once triggers the due schedule automatically
    assert worker.run_worker(cfg, once=True) == 0

    schedules = list_schedules(cfg)["schedules"]
    assert schedules[0]["status"] == "completed"
    assert schedules[0]["runs"] == 1
    inbox_items = Board(cfg).inbox(unread_only=False)
    assert any("worker auto-triggered schedule" in str(it.get("summary", "")) for it in inbox_items)

    # Throttling check: immediate second call within 5s window is a no-op
    calls: list[int] = []
    monkeypatch.setattr(worker, "tick_schedules", lambda _c: calls.append(1) or {"ok": True})
    worker._last_schedule_tick = 0.0
    worker._tick_schedules(cfg)
    worker._tick_schedules(cfg)
    assert len(calls) == 1

    # Defensive try/except check: worker never crashes even if tick_schedules raises
    def _boom(_c: object) -> None:
        raise RuntimeError("corrupt schedule store")

    monkeypatch.setattr(worker, "tick_schedules", _boom)
    assert worker.run_worker(cfg, once=True) == 0

    # Non-blocking re-entry check: if _schedule_tick_lock is already held, _tick_schedules returns immediately
    worker._last_schedule_tick = 0.0
    reentered: list[int] = []
    monkeypatch.setattr(worker, "tick_schedules", lambda _c: reentered.append(1) or {"ok": True})
    assert worker._schedule_tick_lock.acquire(blocking=False) is True
    try:
        worker._tick_schedules(cfg)
        assert reentered == []
    finally:
        worker._schedule_tick_lock.release()

    # Live config reload check: adding a new role to tower.json after boot lets due dispatch:<new_role> enqueue
    from control_tower.ops_modes import schedule_mode as real_sched_mod

    monkeypatch.setattr(worker, "tick_schedules", real_sched_mod.tick_schedules)
    monkeypatch.setattr(worker, "ensure_worker", lambda _c: False)
    cfg_raw = json.loads((isolated_tower / "tower.json").read_text(encoding="utf-8"))
    cfg_raw["roles"]["ops"] = {"description": "Ops", "adapter": "mock", "write_scopes": []}
    (isolated_tower / "tower.json").write_text(json.dumps(cfg_raw), encoding="utf-8")
    fresh_cfg = parse_config(isolated_tower / "tower.json")
    add_schedule(fresh_cfg, "ops-live-reload", "dispatch:ops", delay="1m", prompt="ping ops", now=past)
    worker._last_schedule_tick = 0.0
    worker._tick_schedules(cfg)  # pass boot-time `cfg` (which lacked 'ops')
    ops_sched = next(s for s in list_schedules(fresh_cfg)["schedules"] if s["name"] == "ops-live-reload")
    assert ops_sched["status"] == "completed"
    assert ops_sched["last_result"]["ok"] is True
    assert ops_sched["last_result"]["status"] == "queued"


def test_modes_cli_catches_timeout_and_runtime_errors_and_repo_hygiene(
    isolated_tower: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from control_tower import modes_cli

    ws = str(isolated_tower)

    def _raise_timeout(*_a: object, **_kw: object) -> dict:
        raise TimeoutError("simulated lock timeout")

    def _raise_runtime(*_a: object, **_kw: object) -> dict:
        raise RuntimeError("simulated adapter runtime failure")

    monkeypatch.setattr(modes_cli, "grill", _raise_timeout)
    _, _, err_to = _run_cli(capsys, ["--workspace", ws, "plan", "grill", "test"], expect_code=2)
    assert "simulated lock timeout" in err_to

    monkeypatch.setattr(modes_cli, "set_goal", _raise_runtime)
    _, _, err_rt = _run_cli(capsys, ["--workspace", ws, "goal", "set", "obj", "--verify", "echo 1"], expect_code=2)
    assert "simulated adapter runtime failure" in err_rt

    # Verify `tower browser audit --no-clean-url` preserves query params end-to-end
    monkeypatch.setattr(browser_mode, "discover_browser_binary", lambda: None)

    class _RawHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<!doctype html><html><head><title>Raw</title></head><body><h1>Raw</h1></body></html>")

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    raw_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RawHandler)
    raw_port = raw_srv.server_address[1]
    raw_t = threading.Thread(target=raw_srv.serve_forever, daemon=True)
    raw_t.start()
    try:
        dirty_url = f"http://127.0.0.1:{raw_port}/landing?utm_source=fb&nocache=1&lang=zh"
        raw_audit_res = _run_cli_json(
            capsys,
            ["--workspace", ws, "browser", "audit", dirty_url, "--no-clean-url"],
            expect_write_banner=True,
        )
        assert raw_audit_res["audited_url"] == dirty_url
        assert any("dirty URL audited" in w for w in raw_audit_res["warnings"])
    finally:
        raw_srv.shutdown()
        raw_srv.server_close()

    # Verify .gitignore ignores .v2c/ and .video_agent/, and docs have zero stale /scene references
    gitignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".v2c/" in gitignore_text
    assert ".video_agent/" in gitignore_text

    for doc_rel in ("README.md", "README.en.md", "docs/board-model.md"):
        doc_text = (REPO_ROOT / doc_rel).read_text(encoding="utf-8")
        assert "/scene" not in doc_text, f"stale /scene reference found in {doc_rel}"

    cordis_text = (DSH_BUNDLE_DIR / "cordis.patch.yml").read_text(encoding="utf-8")
    assert "/塔台引导" in cordis_text and "16 chat slash commands" in cordis_text

    # Verify scripts/release.py stages new modules/tests in an isolated temporary git repository
    if shutil.which("git"):
        fake_repo = tmp_path / "release_git_repo"
        fake_repo.mkdir()
        (fake_repo / "scripts").mkdir()
        (fake_repo / "src" / "control_tower").mkdir(parents=True)
        (fake_repo / "packages" / "dsh-tower").mkdir(parents=True)
        shutil.copy2(REPO_ROOT / "scripts" / "release.py", fake_repo / "scripts" / "release.py")
        shutil.copy2(
            REPO_ROOT / "scripts" / "check-release-consistency.mjs",
            fake_repo / "scripts" / "check-release-consistency.mjs",
        )
        (fake_repo / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0.20.0"\n', encoding="utf-8")
        (fake_repo / "src" / "control_tower" / "__init__.py").write_text('__version__ = "0.20.0"\n', encoding="utf-8")
        (fake_repo / "packages" / "dsh-tower" / "package.json").write_text('{"version": "0.20.0"}\n', encoding="utf-8")
        (fake_repo / "packages" / "dsh-tower" / "index.js").write_text("export const VERSION = '0.20.0'\n", encoding="utf-8")
        (fake_repo / "CHANGELOG.md").write_text("# Changelog\n\n## [0.20.0] - 2026-12-04\n\n- Ship modes\n", encoding="utf-8")
        (fake_repo / "README.md").write_text("# R\n", encoding="utf-8")
        (fake_repo / "README.en.md").write_text("# R EN\n", encoding="utf-8")

        subprocess.run(["git", "init"], cwd=fake_repo, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=fake_repo, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=fake_repo, check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=fake_repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=fake_repo, check=True, capture_output=True)

        # Add a brand-new module and test file untracked before cutting 0.20.0
        (fake_repo / "src" / "control_tower" / "new_mod.py").write_text("X = 1\n", encoding="utf-8")
        (fake_repo / "tests").mkdir()
        (fake_repo / "tests" / "test_new_mod.py").write_text("def test_x(): assert True\n", encoding="utf-8")

        utf8_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        rel_proc = subprocess.run(
            [sys.executable, str(fake_repo / "scripts" / "release.py"), "--version", "0.20.0", "--skip-tests", "--no-push"],
            cwd=fake_repo,
            env=utf8_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert rel_proc.returncode == 0, rel_proc.stdout + rel_proc.stderr
        tagged_files = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", "v0.20.0"],
            cwd=fake_repo,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        ).stdout.splitlines()
        assert "src/control_tower/new_mod.py" in tagged_files
        assert "tests/test_new_mod.py" in tagged_files

        # Second attempt on an existing tag v0.20.0 must refuse with exit code 1
        dup_proc = subprocess.run(
            [sys.executable, str(fake_repo / "scripts" / "release.py"), "--version", "0.20.0", "--skip-tests", "--dry-run"],
            cwd=fake_repo,
            env=utf8_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert dup_proc.returncode == 1


# ===========================================================================
# 4. Plugin Install Bundle Verification (`lib/modes.js`)
# ===========================================================================


def test_plugin_install_includes_lib_modes_js(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    dsh_home = tmp_path / "dsh_home"
    profile_dir = dsh_home / "profiles" / "desktop"
    profile_dir.mkdir(parents=True)
    (profile_dir / "package.json").write_text(
        json.dumps({"name": "desktop-profile", "dependencies": {}, "dsh": {"profile": {"bundles": []}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("DSH_HOME", str(dsh_home))

    dry = plugin_install.install(profile="desktop", source=DSH_BUNDLE_DIR, dry_run=True)
    assert dry["dry_run"] is True
    assert "lib/modes.js" in dry["files"]
    assert "lib/client.js" in dry["files"]

    # Also verify via CLI `tower plugin install --source packages/dsh-tower`
    cli_res = _run_cli_json(
        capsys,
        ["plugin", "install", "--profile", "desktop", "--source", str(DSH_BUNDLE_DIR)],
    )
    assert "lib/modes.js" in cli_res["files"]
    installed_modes_js = profile_dir / "node_modules" / "dsh-tower" / "lib" / "modes.js"
    assert installed_modes_js.is_file()
    assert "export function modesTool" in installed_modes_js.read_text(encoding="utf-8")


# ===========================================================================
# 5. Real Cross-Language Node (`packages/dsh-tower`) -> Python CLI Test
# ===========================================================================


@pytest.mark.skipif(shutil.which("node") is None, reason="node binary required for cross-language test")
def test_cross_language_node_dsh_tower_to_python_cli(
    isolated_tower: Path,
    tmp_path: Path,
) -> None:
    """Invoke real `packages/dsh-tower/index.js` tools & slash commands with `towerBin: '__python__'`."""
    (isolated_tower / "deliverable.txt").write_text("shipped phase 1\n", encoding="utf-8")
    index_url = (DSH_BUNDLE_DIR / "index.js").as_uri()
    pass_verify = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

    runner_mjs = tmp_path / "cross_lang_runner.mjs"
    runner_mjs.write_text(
        f"""
import assert from 'node:assert/strict';
import {{
  apply,
  modesTool,
  planTool,
  goalTool,
  swarmTool,
  boostTool,
  workflowTool,
  teamworkTool,
  scheduleTool,
  browserTool,
  learnTool,
}} from {json.dumps(index_url)};

const cfg = {{
  workspace: {json.dumps(str(isolated_tower))},
  towerBin: '__python__',
  python: {json.dumps(sys.executable)},
  panel: false,
}};

// 1. tower_modes
const modes = modesTool(cfg);
const mList = await modes.execute({{}});
assert.equal(mList.data.count, 10);
const mRec = await modes.execute({{ query: '棘手 bug 复现与查根因' }});
assert.equal(mRec.data.recommended, 'boost');

// 2. tower_plan
const plan = planTool(cfg);
const pGrill = await plan.execute({{ action: 'grill', brief: 'Cross-lang plan', title: 'XPlan' }});
assert.equal(pGrill.data.id, 'PL-0001');
await plan.execute({{ action: 'answer', plan_id: 'PL-0001', answers_json: '{{"Q1":"Yes"}}' }});
await plan.execute({{ action: 'draft', brief: 'Cross-lang plan', plan_id: 'PL-0001', steps: ['Step 1'] }});
await plan.execute({{ action: 'approve', plan_id: 'PL-0001', note: 'Approved from JS' }});
const pExec = await plan.execute({{ action: 'execute', plan_id: 'PL-0001', via: 'dispatch', role: 'backend' }});
assert.equal(pExec.data.status, 'executed');
const pList = await plan.execute({{ action: 'list' }});
assert.equal(pList.data.count, 1);

// 3. tower_goal
const goal = goalTool(cfg);
const gSet = await goal.execute({{
  action: 'set',
  objective: 'JS-to-Python goal convergence',
  verify: [{json.dumps(pass_verify)}],
  role: 'backend',
  max_iter: 2,
}});
assert.equal(gSet.data.id, 'GL-0001');
const gCheck = await goal.execute({{ action: 'check' }});
assert.equal(gCheck.data.status, 'achieved');
const gStatus = await goal.execute({{ action: 'status', goal_id: 'GL-0001' }});
assert.equal(gStatus.data.id, 'GL-0001');

// 4. tower_swarm
const swarm = swarmTool(cfg);
await swarm.execute({{ action: 'title', message: 'JS Swarm' }});
await swarm.execute({{ action: 'add', name: 'helper', brief: 'Check slice', adapter: 'mock' }});
await swarm.execute({{ action: 'post', message: '@helper ping' }});
const swStatus = await swarm.execute({{ action: 'status' }});
assert.equal(swStatus.data.title, 'JS Swarm');

// 5. tower_boost
const boost = boostTool(cfg);
const bStart = await boost.execute({{ action: 'start', brief: 'Null ref on checkout', role: 'backend', reviewer: 'qa' }});
const bid = bStart.data.id;
await boost.execute({{ action: 'reproduce', boost_id: bid, cmd: 'pytest -k checkout', output: 'AssertionError: null' }});
await boost.execute({{ action: 'root-cause', boost_id: bid, hypothesis: 'Missing guard', files: ['src/cart.py'] }});
await boost.execute({{ action: 'fix', boost_id: bid, cmd: {json.dumps(pass_verify)}, run: true, files: ['src/cart.py'] }});
const bRev = await boost.execute({{ action: 'review', boost_id: bid, verdict: 'pass', reviewer: 'qa', run: true }});
assert.equal(bRev.data.stage, 'verified');

// 6. tower_workflow
const wf = workflowTool(cfg);
const wfRun = await wf.execute({{
  action: 'run',
  spec_json: JSON.stringify({{ type: 'step', name: 'js-step', brief: 'Run from JS', via: 'dispatch', role: 'backend' }}),
  name: 'js-wf',
}});
assert.equal(wfRun.data.ok, true);
const wfSt = await wf.execute({{ action: 'status' }});
assert.equal(wfSt.data.count, 1);

// 7. tower_teamwork
const tw = teamworkTool(cfg);
const twCreate = await tw.execute({{ action: 'create', title: 'JS Milestone', phases: ['P1'] }});
await tw.execute({{ action: 'submit', tw_id: twCreate.data.id, phase: 1, summary: 'Done P1', files: ['deliverable.txt'] }});
const twSign = await tw.execute({{ action: 'signoff', tw_id: twCreate.data.id, phase: 1, verdict: 'approve', note: 'Ship it' }});
assert.equal(twSign.data.status, 'completed');

// 8. tower_schedule
const sc = scheduleTool(cfg);
const scAdd = await sc.execute({{ action: 'add', name: 'js-timer', target: 'inbox', delay: '30m', prompt: 'Ping' }});
assert.equal(scAdd.data.status, 'active');
await sc.execute({{ action: 'tick' }});
const scList = await sc.execute({{ action: 'list' }});
assert.equal(scList.data.count, 1);
await sc.execute({{ action: 'remove', sched_id: scAdd.data.id }});

// 9. tower_browser (dispatch + status)
const br = browserTool(cfg);
const brDisp = await br.execute({{ action: 'dispatch', url: 'https://example.com/?utm_medium=cpc', brief: 'Check header', role: 'qa' }});
assert.equal(brDisp.data.clean_url, 'https://example.com/');
const brSt = await br.execute({{ action: 'status', br_id: brDisp.data.id }});
assert.equal(brSt.data.id, brDisp.data.id);

// 10. tower_learn + slash commands via apply()
const ln = learnTool(cfg);
const lnAdd = await ln.execute({{
  action: 'add',
  title: 'JS Python Bridge Verified',
  problem: 'Mismatched CLI flags break runtime',
  fix: 'Run real Node-to-Python integration tests',
  role: 'backend',
}});
assert.equal(lnAdd.data.ok, true);
const lnSearch = await ln.execute({{ action: 'search', query: 'Bridge' }});
assert.ok(lnSearch.data.count >= 1);
const lnHyg = await ln.execute({{ action: 'hygiene', threshold: 50 }});
assert.equal(lnHyg.data.ok, true);

// Also verify slash commands (text mode via runTowerText)
const slashMap = new Map();
const dispose = apply(
  {{
    tools: {{ register: () => () => {{}} }},
    commands: {{ register: (spec) => {{ slashMap.set(spec.name, spec); return () => slashMap.delete(spec.name); }} }},
  }},
  cfg,
);
const slashModes = await slashMap.get('tower-modes').handler({{ rawInput: '' }});
assert.equal(slashModes.kind, 'success');
const slashCompact = await slashMap.get('compact-check').handler({{ rawInput: '' }});
assert.equal(slashCompact.kind, 'success');
const slashGoalVerify = await slashMap.get('goal').handler({{ rawInput: `All green --verify ${{JSON.stringify({json.dumps(pass_verify)})}}` }});
assert.equal(slashGoalVerify.kind, 'success');
dispose();

console.log('ALL_NODE_TO_PYTHON_CHECKS_GREEN');
""",
        encoding="utf-8",
    )

    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    src_str = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = f"{src_str}{os.pathsep}{existing_pp}" if existing_pp else src_str
    env["TOWER_HOME"] = str(tmp_path / "node_tower_home")

    proc = subprocess.run(
        ["node", str(runner_mjs)],
        cwd=str(isolated_tower),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc.returncode == 0, f"Node-to-Python test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "ALL_NODE_TO_PYTHON_CHECKS_GREEN" in proc.stdout
