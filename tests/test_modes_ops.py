"""Unit & integration tests for `control_tower.ops_modes` (`workflow`, `schedule`, `browser`, `learn`)."""

from __future__ import annotations

import contextlib
import inspect
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from control_tower import ops_modes, skills, swarm
from control_tower.board import Board, STATUS_REWORK
from control_tower.config import ensure_layout, parse_config
from control_tower.ops_modes import (
    WorkflowGateError,
    add_schedule,
    audit_url,
    browser_mode,
    check_context_hygiene,
    clean_url_str,
    cron_matches,
    dispatch_browser,
    list_browser_runs,
    list_lessons,
    list_schedules,
    list_workflows,
    next_cron_time,
    parallel,
    parse_cron,
    parse_duration,
    phase,
    pipeline,
    record_lesson,
    remove_schedule,
    run_workflow_script,
    run_workflow_spec,
    schedule_mode,
    search_lessons,
    show_browser_run,
    show_workflow,
    step,
    tick_schedules,
)


def _make_tower(root: Path, *, roles: dict | None = None) -> object:
    root.mkdir(parents=True, exist_ok=True)
    default_roles = {
        "coder": {"description": "developer", "adapter": "mock", "write_scopes": ["src/"]},
        "frontend": {"description": "frontend ui", "adapter": "mock", "write_scopes": ["web/"]},
        "qa": {"description": "qa verifier", "adapter": "mock", "write_scopes": []},
    }
    cfg_data = {
        "name": "ops-modes-test",
        "workspace": str(root),
        "roles": default_roles if roles is None else roles,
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


# ===========================================================================
# 1. Workflow Mode (`/run-workflow`)
# ===========================================================================


def test_workflow_parallel_preserves_order_and_pipeline_formats_prev(tmp_path: Path):
    cfg = _make_tower(tmp_path)

    def slow_first(_cfg):
        time.sleep(0.05)
        return "branch-A"

    def fast_second(_cfg):
        return {"ok": True, "summary": "branch-B"}

    wf = pipeline(
        parallel(
            step("a", fn=slow_first),
            step("b", fn=fast_second),
            step("c", brief="run swarm slice"),
            max_workers=3,
        ),
        step("dispatch-consumer", brief="Consume upstream: {prev}", role="coder", via="dispatch"),
        step("swarm-followup", brief="Follow up after: {prev}", role="c", via="swarm"),
    )

    script = tmp_path / "fanout_pipe.py"
    script.write_text("WORKFLOW = None\n", encoding="utf-8")
    # Also test run_workflow_spec directly with in-memory callables + persistence sanitization
    rec = run_workflow_spec(cfg, wf, name="fanout-pipeline")
    assert rec["ok"] is True
    assert rec["id"] == "WF-0001"
    assert rec["status"] == "completed"

    par_res = rec["trace"]["results"][0]
    assert par_res["type"] == "parallel"
    assert [r["name"] for r in par_res["results"]] == ["a", "b", "c"]
    assert par_res["results"][0]["summary"] == "branch-A"
    assert par_res["results"][1]["summary"] == "branch-B"
    assert "branch-A | branch-B" in par_res["summary"]

    disp_res = rec["trace"]["results"][1]
    assert disp_res["mode"] == "dispatch"
    assert "branch-A | branch-B" in disp_res["brief"]
    dispatched_task = Board(cfg).load(disp_res["task_id"])
    assert "branch-A | branch-B" in dispatched_task.brief

    # Existing worker 'c' should be woken via post_message on the 3rd stage
    swarm_res = rec["trace"]["results"][2]
    assert swarm_res["mode"] == "swarm"
    assert swarm_res["worker"] == "c"
    assert disp_res["summary"] in swarm_res["brief"]

    saved = show_workflow(cfg, "WF-0001")
    assert saved["id"] == "WF-0001"
    assert saved["ok"] is True
    listed = list_workflows(cfg)
    assert listed["count"] == 1


def test_workflow_phase_gate_halts_downstream_stages(tmp_path: Path):
    cfg = _make_tower(tmp_path)
    ran_stages: list[str] = []

    spec = pipeline(
        phase(
            "phase-1-ok",
            step("build", fn=lambda _cfg: (ran_stages.append("p1") or "built-ok")),
            gate_cmd='python -c "import sys; print(\'gate1-pass\'); sys.exit(0)"',
        ),
        phase(
            "phase-2-bad-gate",
            step("lint", fn=lambda _cfg: (ran_stages.append("p2") or "lint-ran")),
            gate_cmd='python -c "import sys; sys.stderr.write(\'gate2-boom\\n\'); sys.exit(3)"',
        ),
        phase(
            "phase-3-never",
            step("deploy", fn=lambda _cfg: (ran_stages.append("p3") or "deployed")),
        ),
    )

    rec = run_workflow_spec(cfg, spec, name="gated-release")
    assert rec["ok"] is False
    assert rec["status"] == "failed"
    assert rec["halted"] is True
    assert rec["halted_phase"] == "phase-2-bad-gate"
    assert ran_stages == ["p1", "p2"]  # phase 3 was strictly halted!
    assert rec["trace"]["results"][1]["gate"]["returncode"] == 3
    assert "gate2-boom" in rec["trace"]["results"][1]["gate"]["output"]

    # Also verify raise_on_fail=True raises WorkflowGateError carrying the persisted record
    with pytest.raises(WorkflowGateError) as exc_info:
        run_workflow_spec(cfg, spec, name="gated-strict", raise_on_fail=True)
    assert exc_info.value.record["ok"] is False
    assert show_workflow(cfg, exc_info.value.record["id"])["status"] == "failed"


def test_workflow_script_runner_supports_workflow_var_and_inline_run(tmp_path: Path):
    cfg = _make_tower(tmp_path)

    script_a = tmp_path / "wf_var.py"
    script_a.write_text(
        "target = args.get('module', 'core')\n"
        "WORKFLOW = pipeline(\n"
        "    step('prep', fn=lambda c: f'prepared:{target}'),\n"
        "    step('verify', brief='Check {prev}', via='swarm'),\n"
        ")\n",
        encoding="utf-8",
    )
    rec_a = run_workflow_script(cfg, script_a, args={"module": "billing"})
    assert rec_a["ok"] is True
    assert "prepared:billing" in rec_a["trace"]["results"][1]["brief"]

    script_b = tmp_path / "wf_inline.py"
    script_b.write_text(
        "run(parallel(step('s1', fn=lambda c: 'ok1'), step('s2', fn=lambda c: 'ok2')), name='inline-job')\n",
        encoding="utf-8",
    )
    rec_b = run_workflow_script(cfg, script_b)
    assert rec_b["ok"] is True
    assert rec_b["name"] == "inline-job"
    assert rec_b["summary"] == "ok1 | ok2"
    assert list_workflows(cfg)["count"] == 2


def test_workflow_declarative_json_spec_and_error_edges(tmp_path: Path):
    cfg = _make_tower(tmp_path)
    raw_json = json.dumps(
        {
            "name": "json-spec-flow",
            "type": "pipeline",
            "stages": [
                {
                    "type": "parallel",
                    "max_workers": 2,
                    "items": [
                        {"type": "step", "name": "mod-a", "brief": "Audit module A"},
                        {"type": "step", "name": "mod-b", "brief": "Audit module B"},
                    ],
                },
                {
                    "type": "phase",
                    "name": "qa-gate",
                    "body": {
                        "type": "step",
                        "name": "qa-summary",
                        "brief": "Summarize findings: {prev}",
                        "role": "qa",
                        "via": "dispatch",
                    },
                    "gate_cmd": 'python -c "import sys; sys.exit(0)"',
                },
            ],
        }
    )
    rec = run_workflow_spec(cfg, json.loads(raw_json))
    assert rec["ok"] is True
    assert rec["name"] == "json-spec-flow"
    assert rec["trace"]["results"][1]["ok"] is True

    # Child failure inside phase skips gate_cmd and halts workflow
    child_fail = phase(
        "broken-body",
        step("explode", fn=lambda _c: (_ for _ in ()).throw(RuntimeError("boom"))),
        gate_cmd='python -c "import sys; sys.exit(0)"',
    )
    failed_rec = run_workflow_spec(cfg, child_fail)
    assert failed_rec["ok"] is False
    assert failed_rec["trace"]["gate"]["skipped"] == "phase body failed before gate_cmd"

    with pytest.raises(KeyError):
        show_workflow(cfg, "WF-9999")
    with pytest.raises(FileNotFoundError):
        run_workflow_script(cfg, tmp_path / "missing.py")
    empty_script = tmp_path / "empty_wf.py"
    empty_script.write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        run_workflow_script(cfg, empty_script)

    # Uncaught error inside _exec_node persists status="failed" instead of leaving WF stuck in "running"
    with pytest.raises(ValueError, match="unknown workflow node type"):
        run_workflow_spec(cfg, {"type": "nonexistent-node-kind"}, name="bad-node-wf")
    persisted_wfs = list_workflows(cfg)["workflows"]
    bad_wf = next(w for w in persisted_wfs if w["name"] == "bad-node-wf")
    assert bad_wf["status"] == "failed"
    assert bad_wf["ok"] is False

    # Gate command subprocess.TimeoutExpired -> returncode 124 + halted
    import subprocess
    from control_tower.ops_modes import workflow_mode

    orig_run = subprocess.run

    def fake_gate_timeout(*a, **kw):
        if "TIMED_OUT_GATE" in str(a[0]):
            raise subprocess.TimeoutExpired(cmd=a[0], timeout=1, output="half-done")
        return orig_run(*a, **kw)

    wf_timeout_spec = phase("timeout-gate-phase", step("ok-step", fn=lambda _c: "ok"), gate_cmd="TIMED_OUT_GATE")
    orig_wf_run = workflow_mode.subprocess.run
    workflow_mode.subprocess.run = fake_gate_timeout
    try:
        t_rec = run_workflow_spec(cfg, wf_timeout_spec, name="gate-timeout-wf")
    finally:
        workflow_mode.subprocess.run = orig_wf_run
    assert t_rec["ok"] is False
    assert t_rec["status"] == "failed"
    assert t_rec["trace"]["gate"]["returncode"] == 124
    assert t_rec["trace"]["gate"]["timed_out"] is True


# ===========================================================================
# 2. Schedule Mode (`/schedule` & `/automation`)
# ===========================================================================


def test_cron_parser_next_time_duration_and_zero_sleep_guarantee():
    src = inspect.getsource(schedule_mode)
    assert "time.sleep" not in src

    spec = parse_cron("*/15 9-17 1,15 * 1-5")
    assert spec["minute"] == {0, 15, 30, 45}
    assert spec["hour"] == set(range(9, 18))
    assert spec["dom"] == {1, 15}
    assert spec["dow"] == {1, 2, 3, 4, 5}

    tz = timezone.utc
    start = datetime(2026, 12, 4, 9, 15, 30, tzinfo=tz)  # Friday 09:15:30
    nxt = next_cron_time("*/15 9-17 * * 1-5", after=start)
    assert nxt == datetime(2026, 12, 4, 9, 30, 0, tzinfo=tz)
    assert cron_matches("*/15 9-17 * * 1-5", nxt) is True

    # Friday 17:45 -> rolls over weekend to Monday 09:00
    fri_end = datetime(2026, 12, 4, 17, 45, 0, tzinfo=tz)
    mon_morning = next_cron_time("0 9 * * 1-5", after=fri_end)
    assert mon_morning == datetime(2026, 12, 7, 9, 0, 0, tzinfo=tz)

    # Sunday=0 and Sunday=7 equivalence
    sat_night = datetime(2026, 12, 5, 23, 50, 0, tzinfo=tz)
    assert next_cron_time("0 8 * * 0", after=sat_night) == datetime(2026, 12, 6, 8, 0, 0, tzinfo=tz)
    assert next_cron_time("0 8 * * 7", after=sat_night) == datetime(2026, 12, 6, 8, 0, 0, tzinfo=tz)

    assert parse_duration("30s") == timedelta(seconds=30)
    assert parse_duration("15m") == timedelta(minutes=15)
    assert parse_duration("2h") == timedelta(hours=2)
    assert parse_duration("1d") == timedelta(days=1)
    assert parse_duration("1h30m") == timedelta(minutes=90)

    for bad_cron in ("* * *", "60 * * * *", "*/0 * * * *", "* 25 * * *", "a b c d e"):
        with pytest.raises(ValueError):
            parse_cron(bad_cron)

    for bad_dur in ("", "0s", "10w", "abc", "-5m"):
        with pytest.raises(ValueError):
            parse_duration(bad_dur)


def test_schedule_add_tick_all_actions_and_remove(tmp_path: Path):
    cfg = _make_tower(tmp_path)
    swarm.add_workers(cfg, "ops", "Monitor production", auto_wake=False)

    t0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)

    # Reject missing or conflicting cron/delay
    with pytest.raises(ValueError):
        add_schedule(cfg, "bad", "inbox")
    with pytest.raises(ValueError):
        add_schedule(cfg, "bad", "inbox", cron="* * * * *", delay="5m")

    s_inbox = add_schedule(cfg, "Timer Reminder", "inbox", delay="10m", prompt="Check queue", now=t0)
    s_cron = add_schedule(cfg, "Quarter Poll", "swarm:@ops", cron="*/15 * * * *", prompt="Sync metrics", now=t0)
    s_disp = add_schedule(cfg, "Auto Fix", "dispatch:coder", delay="5m", prompt="Run daily lint", now=t0)
    s_cmd = add_schedule(
        cfg,
        "Health Probe",
        'cmd:python -c "print(\'probe-green\')"',
        delay="2m",
        now=t0,
    )

    assert [s_inbox["id"], s_cron["id"], s_disp["id"], s_cmd["id"]] == [
        "SC-0001",
        "SC-0002",
        "SC-0003",
        "SC-0004",
    ]

    # At t0 + 1m: nothing due yet
    tick1 = tick_schedules(cfg, now=t0 + timedelta(minutes=1))
    assert tick1["triggered_count"] == 0

    # At t0 + 10m: SC-0001 (10m), SC-0003 (5m), SC-0004 (2m) fire and complete; SC-0002 waits for 10:15
    tick2 = tick_schedules(cfg, now=t0 + timedelta(minutes=10))
    assert {t["id"] for t in tick2["triggered"]} == {"SC-0001", "SC-0003", "SC-0004"}
    by_id = {s["id"]: s for s in tick2["schedules"]}
    assert by_id["SC-0001"]["status"] == "completed"
    assert by_id["SC-0001"]["runs"] == 1
    assert by_id["SC-0003"]["status"] == "completed"
    assert by_id["SC-0003"]["last_result"]["task_id"].startswith("T-")
    assert by_id["SC-0004"]["status"] == "completed"
    assert "probe-green" in by_id["SC-0004"]["last_result"]["output"]

    inbox_items = Board(cfg).inbox()
    assert any(i.get("event") == "schedule_notice" and "Check queue" in i.get("summary", "") for i in inbox_items)
    assert any(i.get("event") == "schedule_cmd" and "probe-green" in i.get("output", "") for i in inbox_items)

    # At t0 + 15m (10:15): Cron schedule SC-0002 fires, wakes @ops, stays active, advances to 10:30!
    tick3 = tick_schedules(cfg, now=t0 + timedelta(minutes=15))
    assert [t["id"] for t in tick3["triggered"]] == ["SC-0002"]
    cron_after = {s["id"]: s for s in tick3["schedules"]}["SC-0002"]
    assert cron_after["status"] == "active"
    assert cron_after["runs"] == 1
    assert cron_after["next_run_at"] == "2026-12-04T10:30:00+00:00"
    assert "ops" in cron_after["last_result"]["woken"]

    # Re-ticking at 10:16 triggers 0 (one-shots stayed completed, cron advanced to 10:30)
    assert tick_schedules(cfg, now=t0 + timedelta(minutes=16))["triggered_count"] == 0

    removed = remove_schedule(cfg, "SC-0002")
    assert removed["id"] == "SC-0002"
    assert list_schedules(cfg)["count"] == 3
    with pytest.raises(KeyError):
        remove_schedule(cfg, "SC-9999")


def test_schedule_naive_datetime_and_invalid_action_refusal(tmp_path: Path):
    cfg = _make_tower(tmp_path)
    naive_now = datetime(2026, 12, 4, 8, 0, 0)
    add_schedule(cfg, "Naive Timer", "inbox", delay="30s", prompt="Naive ok", now=naive_now)
    res = tick_schedules(cfg, now=naive_now + timedelta(seconds=30))
    assert res["triggered_count"] == 1

    for bad_action in ("unknown", "swarm:", "dispatch:", "dispatch:ghost", "cmd:"):
        with pytest.raises(ValueError):
            add_schedule(cfg, "Invalid", bad_action, delay="5m")


def test_schedule_atomic_claim_prevents_double_fire_and_async_dispatch_and_cmd_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    import subprocess

    cfg = _make_tower(tmp_path)
    t0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=timezone.utc)
    add_schedule(cfg, "One-Shot Critical", "inbox", delay="1m", prompt="fire-once", now=t0)

    # Simulate slow action so two concurrent threads call tick_schedules at the same instant
    real_exec = schedule_mode._execute_action
    exec_calls: list[str] = []
    entered = threading.Event()
    proceed = threading.Event()

    def slow_exec(c, sched, **kw):
        exec_calls.append(sched["id"])
        entered.set()
        proceed.wait(timeout=3)
        return real_exec(c, sched, **kw)

    monkeypatch.setattr(schedule_mode, "_execute_action", slow_exec)

    results: list[dict] = []
    t1 = threading.Thread(
        target=lambda: results.append(tick_schedules(cfg, now=t0 + timedelta(minutes=2)))
    )
    t1.start()
    assert entered.wait(timeout=3)

    # While t1 is mid-action outside tower_lock, t2 runs tick_schedules concurrently
    res2 = tick_schedules(cfg, now=t0 + timedelta(minutes=2))
    proceed.set()
    t1.join(timeout=3)

    assert exec_calls == ["SC-0001"]  # Strictly executed ONCE!
    assert res2["triggered_count"] == 0
    assert results[0]["triggered_count"] == 1
    assert list_schedules(cfg)["schedules"][0]["status"] == "completed"

    # Restore _execute_action and verify non-blocking async_dispatch enqueue in worker_tick_scope
    monkeypatch.setattr(schedule_mode, "_execute_action", real_exec)
    s_async = add_schedule(cfg, "Worker Async Dispatch", "dispatch:coder", delay="1m", prompt="async lint", now=t0)
    with schedule_mode.worker_tick_scope():
        tick_async = tick_schedules(cfg, now=t0 + timedelta(minutes=5))
    trig = next(x for x in tick_async["triggered"] if x["id"] == s_async["id"])
    assert trig["last_result"]["status"] == "queued"
    assert trig["last_result"]["job_id"].startswith("Q-")

    # Verify cmd: TimeoutExpired returns exit 124 cleanly
    s_to = add_schedule(cfg, "Timeout Cmd", "cmd:HANG_CMD", delay="1m", now=t0)
    orig_sub_run = subprocess.run

    def fake_timeout_run(*a, **kw):
        if a and a[0] == "HANG_CMD":
            raise subprocess.TimeoutExpired(cmd="HANG_CMD", timeout=60, output="stuck")
        return orig_sub_run(*a, **kw)

    monkeypatch.setattr(subprocess, "run", fake_timeout_run)
    tick_to = tick_schedules(cfg, now=t0 + timedelta(minutes=10))
    trig_to = next(x for x in tick_to["triggered"] if x["id"] == s_to["id"])
    assert trig_to["status"] == "completed"
    assert trig_to["last_result"]["returncode"] == 124
    assert trig_to["last_result"]["ok"] is False


# ===========================================================================
# 3. Browser Mode (`/browser`)
# ===========================================================================


@contextlib.contextmanager
def _local_html_server(pages: dict[str, tuple[int, str]]):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            path_only = self.path.split("?", 1)[0]
            code, html = pages.get(path_only, (404, "<html><body>not found</body></html>"))
            body = html.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_browser_audit_url_clean_strip_seo_jsonld_and_mock_runner(tmp_path: Path, monkeypatch):
    cfg = _make_tower(tmp_path)

    good_html = """<!doctype html>
    <html>
      <head>
        <title>Furrbby Smart Feeder — Official Store</title>
        <script type="application/ld+json">
          {"@context": "https://schema.org", "@type": "Organization", "name": "Furrbby"}
        </script>
        <script type="application/ld+json">
          {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
              {"@type": "Question", "name": "Q1"},
              {"@type": "Question", "name": "Q2"}
            ]
          }
        </script>
      </head>
      <body>
        <h1>Smart Pet Care Built for Busy Homes</h1>
        <img src="/assets/hero.webp" alt="Hero">
      </body>
    </html>
    """

    bad_html = """<!doctype html>
    <html>
      <head>
        <title>   </title>
        <script type="application/ld+json">
          {"@context": "https://schema.org", "@type": "Organization", "name": "Dup1"}
        </script>
        <script type="application/ld+json">
          {"@context": "https://schema.org", "@graph": [{"@type": "Organization", "name": "Dup2"}]}
        </script>
      </head>
      <body>
        <img alt="missing-src">
        <img src="">
      </body>
    </html>
    """

    seen_runner_urls: list[str] = []

    def fake_runner(target_url: str, out_dir: Path) -> None:
        seen_runner_urls.append(target_url)
        (out_dir / "desktop-1440x900.png").write_bytes(b"\x89PNG\r\n\x1a\nmock-desktop")
        (out_dir / "mobile-390x844.png").write_bytes(b"\x89PNG\r\n\x1a\nmock-mobile")

    with _local_html_server({"/good": (200, good_html), "/bad": (200, bad_html)}) as (base, _):
        dirty_good = f"{base}/good?utm_source=ig&nocache=12345&variant=black"
        cleaned, stripped = clean_url_str(dirty_good)
        assert cleaned == f"{base}/good?variant=black"
        assert set(stripped) == {"utm_source", "nocache"}

        res_good = audit_url(cfg, dirty_good, clean_url=True, runner=fake_runner)
        assert res_good["ok"] is True
        assert res_good["id"] == "BR-0001"
        assert res_good["clean_url"] == f"{base}/good?variant=black"
        assert seen_runner_urls == [f"{base}/good?variant=black"]
        assert res_good["http_status"] == 200
        assert Path(res_good["desktop_screenshot"]).exists()
        assert Path(res_good["mobile_screenshot"]).exists()
        assert res_good["seo_checks"]["h1_count"] == 1
        assert res_good["seo_checks"]["duplicate_jsonld_types"] == []
        assert res_good["problems"] == []

        # Audit /bad without runner and with no browser binary installed -> graceful skip + catches all 4 HTML/SEO defects
        monkeypatch.setattr(browser_mode, "discover_browser_binary", lambda: None)
        res_bad = audit_url(cfg, f"{base}/bad", clean_url=True)
        assert res_bad["ok"] is False
        assert res_bad["id"] == "BR-0002"
        assert res_bad["screenshots_skipped_reason"] != ""
        probs = " | ".join(res_bad["problems"])
        assert "missing or empty <title>" in probs
        assert "missing <h1>" in probs
        assert "2 <img> tag(s) missing src" in probs
        assert "duplicate JSON-LD @type: Organization" in probs

        # HTTP 404 and clean_url=False warning checks
        res_404 = audit_url(cfg, f"{base}/missing?utm_medium=cpc", clean_url=False)
        assert res_404["ok"] is False
        assert res_404["http_status"] == 404
        assert res_404["clean_url"] == f"{base}/missing"
        assert res_404["audited_url"] == f"{base}/missing?utm_medium=cpc"
        assert any("dirty URL audited" in w for w in res_404["warnings"])


def test_browser_dispatch_contract_and_run_listing(tmp_path: Path):
    cfg = _make_tower(tmp_path)
    res = dispatch_browser(
        cfg,
        "https://furrbby.example.com/product?fbclid=xyz987&nocache=1",
        "Verify gallery carousel, add-to-cart drawer, and button hover contrast.",
    )
    assert res["ok"] is True
    assert res["id"] == "BR-0001"
    assert res["role"] == "frontend"  # auto-picked from ('browser', 'frontend', 'qa')
    assert res["clean_url"] == "https://furrbby.example.com/product"
    assert res["task_id"].startswith("T-")
    assert "1440×900" in res["contract"]
    assert "390×844" in res["contract"]
    assert ":hover" in res["contract"]

    persisted = show_browser_run(cfg, "BR-0001")
    assert persisted["task_id"] == res["task_id"]
    assert list_browser_runs(cfg)["count"] == 1

    with pytest.raises(ValueError):
        dispatch_browser(cfg, "https://furrbby.example.com", "check", role="nonexistent")
    with pytest.raises(KeyError):
        show_browser_run(cfg, "BR-9999")

    # Strictly reject file://, javascript:, ftp://, and hostless URLs
    for forbidden_url in (
        "file:///C:/Windows/win.ini",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.com/file",
        "http:///missing-host",
    ):
        with pytest.raises(ValueError):
            clean_url_str(forbidden_url)
        with pytest.raises(ValueError):
            audit_url(cfg, forbidden_url)


# ===========================================================================
# 4. Learn Mode (`/learn` & `/compact` Hygiene)
# ===========================================================================


def test_record_lesson_compatible_with_skills_and_bumps_version(tmp_path: Path):
    cfg = _make_tower(tmp_path)

    r1 = record_lesson(
        cfg,
        "Avoid Windows msvcrt Reentrant Lock Deadlock",
        problem="Nested tower_lock(cfg) calls on the same thread deadlocked on Windows.",
        cause="Opening a second handle to .tower/.lock cannot re-lock byte 0 under msvcrt.",
        fix="1. Hold tower_lock only around short disk writes.\n2. Never call swarm/dispatch inside tower_lock.",
        role="coder",
        tags=["windows", "locks", "concurrency"],
    )
    assert r1["ok"] is True
    assert r1["version"] == 1
    assert Path(r1["path"]).exists()
    assert Path(r1["role_path"]).exists()

    # Immediately discoverable via control_tower.skills.search AND role skill index!
    skill_hits = skills.search(cfg, "msvcrt deadlock")
    assert len(skill_hits) >= 1
    assert any("avoid-windows-msvcrt" in h["id"] for h in skill_hits)
    role_idx = skills.skill_index_lines(cfg, "coder")
    assert any("avoid-windows-msvcrt" in line for line in role_idx)

    # Recording again with the same title bumps version to 2 and archives v1.md
    r2 = record_lesson(
        cfg,
        "Avoid Windows msvcrt Reentrant Lock Deadlock",
        problem="Nested tower_lock(cfg) calls on the same thread deadlocked on Windows.",
        fix="Pair threading.RLock with short-lived tower_lock sections only.",
        role="coder",
        tags=["windows", "locks"],
    )
    assert r2["version"] == 2
    history_v1 = cfg.skills_dir / ".history" / "coder" / r2["slug"] / "v1.md"
    assert history_v1.exists()

    # Role lesson must NOT double-write shared/<slug> or break skills.resolve() / INDEX.md count!
    resolved = skills.resolve(cfg, r2["slug"])
    assert resolved["id"] == f"coder/{r2['slug']}"
    index_text = (cfg.skills_dir / "INDEX.md").read_text(encoding="utf-8")
    assert "共 1 条" in index_text

    # Unknown role must raise ValueError instead of silently dropping role binding
    with pytest.raises(ValueError, match="unknown role"):
        record_lesson(cfg, "Bad Role Lesson", problem="p", fix="f", role="ghost-role")

    # Shared lesson (role="") backs up under .history/shared/<slug>/v1.md and 1-char search is exact
    s1 = record_lesson(cfg, "死锁排查手册", problem="锁竞争超时", fix="缩短持锁范围")
    s2 = record_lesson(cfg, "死锁排查手册", problem="锁竞争超时", fix="先落盘再释放锁")
    assert s2["version"] == 2
    assert (cfg.skills_dir / ".history" / "shared" / s2["slug"] / "v1.md").exists()
    assert s1["id"].startswith("shared/")

    # 1-char CJK query ("锁") matches ONLY the lock lesson, and unmatched 1-char ("!", "港") returns 0!
    one_char_lock = search_lessons(cfg, "锁")
    assert one_char_lock["count"] == 1
    assert one_char_lock["lessons"][0]["slug"] == s2["slug"]
    assert search_lessons(cfg, "!")["count"] == 0
    assert search_lessons(cfg, "港")["count"] == 0
    # 1-char Markdown/path symbols must NOT match structural headings/slashes on lessons without those symbols
    for sym_q in ("#", ">", ":"):
        assert search_lessons(cfg, sym_q)["count"] == 0

    searched = search_lessons(cfg, "msvcrt")
    assert searched["count"] == 1
    assert searched["lessons"][0]["version"] == 2
    assert list_lessons(cfg)["count"] == 2

    # Distinct role lessons with the SAME slug must NOT be collapsed or dropped, and skills.patch syncs role INDEX.md
    record_lesson(cfg, "Deploy Gate", problem="API health check", fix="Verify /healthz", role="coder")
    record_lesson(cfg, "Deploy Gate", problem="Mobile CLS check", fix="Verify 390px", role="frontend")
    assert list_lessons(cfg)["count"] == 4
    gate_hits = search_lessons(cfg, "Deploy Gate")
    assert gate_hits["count"] == 2
    assert {h["id"] for h in gate_hits["lessons"]} == {"coder/deploy-gate", "frontend/deploy-gate"}
    skills.patch(cfg, "coder/deploy-gate", "# Deploy Gate\n\n> Patched API health summary\n\nSteps")
    assert any("Patched API health summary" in ln for ln in skills.skill_index_lines(cfg, "coder"))


def test_schedule_corrupt_entry_does_not_block_healthy_schedules(tmp_path: Path):
    cfg = _make_tower(tmp_path)
    t0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=timezone.utc)
    add_schedule(cfg, "Bad Entry", "inbox", delay="1m", prompt="bad", now=t0)
    add_schedule(cfg, "Good Entry", "inbox", delay="1m", prompt="good", now=t0)
    sched_path = cfg.state_dir / "schedules.json"
    raw_store = json.loads(sched_path.read_text(encoding="utf-8"))
    raw_store["schedules"][0]["next_run_at"] = "NOT-A-TIMESTAMP"
    sched_path.write_text(json.dumps(raw_store), encoding="utf-8")

    tick_res = tick_schedules(cfg, now=t0 + timedelta(minutes=2))
    assert [t["id"] for t in tick_res["triggered"]] == ["SC-0002"]
    by_id = {s["id"]: s for s in tick_res["schedules"]}
    assert by_id["SC-0001"]["status"] == "failed"
    assert by_id["SC-0002"]["status"] == "completed"


def test_check_context_hygiene_detects_rework_and_context_pressure(tmp_path: Path):
    cfg = _make_tower(tmp_path)

    # 1. Clean tower -> healthy, no compact needed
    clean = check_context_hygiene(cfg, threshold_pct=50)
    assert clean["needs_compact"] is False
    assert clean["recommendations"] == []

    # 2. Multi-round rework task -> suggests /learn even before /compact threshold
    board = Board(cfg)
    t = board.create("coder", "Fix subtle cache bug")
    t.round = 2
    board.transition(t, STATUS_REWORK, note="first attempt missed edge case")
    rework_check = check_context_hygiene(cfg, threshold_pct=50)
    assert rework_check["needs_compact"] is False
    assert any("/learn" in rec for rec in rework_check["recommendations"])

    # 3. High context pressure on Swarm board -> triggers needs_compact + /compact & /learn advice
    swarm.append_message(cfg, "coordinator", "X" * 320_000)  # ~80k tokens (> 50% of 150k budget)
    bloated = check_context_hygiene(cfg, threshold_pct=50)
    assert bloated["needs_compact"] is True
    assert bloated["estimated_tokens"] >= 75_000
    assert any("/compact" in rec for rec in bloated["recommendations"])
    assert any("/learn" in rec for rec in bloated["recommendations"])

    # Verify top-level __all__ exports are all importable
    for sym in ops_modes.__all__:
        assert hasattr(ops_modes, sym)


def test_cjk_lesson_slug_and_conversation_worker_hygiene_metrics(tmp_path: Path):
    cfg = _make_tower(tmp_path)
    lesson = record_lesson(
        cfg,
        "LiteSpeed 三层缓存清除防回流",
        problem="清理 wp-content/cache 后干净 URL 仍命中 X-LiteSpeed-Cache hit。",
        fix="通过临时桥接触发 litespeed_purge_all 并核验 miss。",
        tags=["litespeed", "cache"],
    )
    assert lesson["ok"] is True
    assert search_lessons(cfg, "LiteSpeed")["count"] == 1

    # Populate a conversation thread + active Swarm worker history
    swarm.add_workers(cfg, "fe", "Check layout")
    conv_file = cfg.conversations_dir / "C-0001.json"
    conv_file.write_text(
        json.dumps({"id": "C-0001", "messages": [{"from": "coder", "to": "qa", "body": "ready"}]}),
        encoding="utf-8",
    )
    hyg = check_context_hygiene(cfg, threshold_pct=50)
    assert hyg["metrics"]["active_swarm_workers"] == 1
    assert hyg["metrics"]["total_worker_turns"] >= 2
    assert hyg["metrics"]["conversation_threads"] == 1
    assert hyg["metrics"]["conversation_messages"] == 1
