"""Panel `/modes` web console, `/api/modes` aggregator, and `/api/modes/action` guard."""

from __future__ import annotations

import contextlib
import json
import re
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from control_tower import registry
from control_tower.config import ensure_layout, parse_config
from control_tower.panel import SOURCE_FILES, make_handler


def _tower(root, name: str = "modes-panel"):
    root.mkdir(parents=True, exist_ok=True)
    config = {
        "name": name,
        "workspace": str(root),
        "verify_commands": [f'"{sys.executable}" -c "print(1)"'],
        "roles": {
            "backend": {
                "description": "server",
                "adapter": "mock",
                "write_scopes": ["roles/backend/"],
            },
            "qa": {
                "description": "verify",
                "adapter": "mock",
                "write_scopes": [],
            },
        },
    }
    path = root / "tower.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    cfg = parse_config(path)
    ensure_layout(cfg)
    return cfg


@pytest.fixture()
def tower(tmp_path):
    return _tower(tmp_path)


@contextlib.contextmanager
def _served(cfg, allow_projects: bool = False):
    httpd = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_handler(cfg, allow_projects=allow_projects),
    )
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _get(port: int, path: str) -> tuple[int, bytes]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as resp:
        return resp.status, resp.read()


def _post(
    port: int,
    path: str,
    body: dict,
    *,
    origin: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if origin is not None:
        headers["Origin"] = origin
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_source_fingerprint_tracks_panel_modes():
    assert "panel_modes.py" in SOURCE_FILES


def test_modes_page_is_offline_zero_cdn_and_bilingual(tower):
    with _served(tower) as port:
        status_zh, body_zh = _get(port, "/modes?lang=zh")
        status_en, body_en = _get(port, "/modes?lang=en")
        _status_hq, body_hq = _get(port, "/?lang=zh")
        _status_sw, body_sw = _get(port, "/swarm?lang=zh")

    html_zh = body_zh.decode("utf-8")
    html_en = body_en.decode("utf-8")
    html_hq = body_hq.decode("utf-8")
    html_sw = body_sw.decode("utf-8")

    assert status_zh == 200 and status_en == 200
    assert '<link rel="stylesheet" href="/assets/pico.css">' in html_zh
    assert '<link rel="stylesheet" href="/assets/hq.css">' in html_zh
    assert "tower-hq-theme-v2" in html_zh
    assert 'rel="icon" type="image/svg+xml" href="data:image/svg+xml,' in html_zh
    assert "模式武器库" in html_zh
    assert "模式智能选型器" in html_zh
    assert '"page_title": "Native Modes Suite"' in html_en
    assert 'role="tablist"' in html_zh
    assert 'hidden="until-found"' in html_zh

    # Zero external CDN or remote scripts/stylesheets
    for page in (html_zh, html_en):
        assert re.search(r'<link[^>]+href="https?://', page) is None
        assert re.search(r'<script[^>]+src="https?://', page) is None
        assert "cdn.jsdelivr" not in page and "unpkg.com" not in page

    # Matte FDE surface discipline: zero shadows & zero gradients
    css = html_zh.split("<style>", 1)[1].split("</style>", 1)[0]
    assert re.search(r"box-shadow:\s*(?!none)", css) is None
    assert "gradient" not in css

    # Sidebar links wired across /, /swarm, and /modes
    assert 'id="modesLink"' in html_hq and 'href="/modes"' in html_hq
    assert 'id="modesLink"' in html_sw and 'href="/modes"' in html_sw
    assert 'id="modesLink"' in html_zh

    # P1-4 / P1-7 / P2-3 / P2-4 UI & JS invariants
    assert "# DSH Tool:" not in html_zh
    assert 'id="pd-plan-id"' in html_zh
    assert "data-plan-execute" in html_zh
    assert 'id="gl-role"' in html_zh
    assert "data-goal-run" in html_zh
    assert "data-boost-reproduce" in html_zh
    assert "data-boost-rc" in html_zh
    assert "data-boost-fix" in html_zh
    assert "data-boost-review" in html_zh
    assert "data-tw-files" in html_zh
    assert "#recBtn" in css and "width: auto !important" in css
    assert "projSuffix" in html_hq and 'id="mobModesLink"' in html_hq


def test_api_modes_returns_initial_matrix_and_kpis(tower):
    with _served(tower) as port:
        status, raw = _get(port, "/api/modes")
    data = json.loads(raw.decode("utf-8"))
    assert status == 200
    assert data["ok"] is True
    assert len(data["modes"]) == 10
    assert {m["id"] for m in data["modes"]} == {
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
    }
    assert data["plans"] == []
    assert data["goals"] == []
    assert data["boosts"] == []
    assert data["teamwork"] == []
    assert data["workflows"] == []
    assert data["schedules"] == []
    assert data["browser_runs"] == []
    assert data["lessons"] == []
    assert data["hygiene"]["ok"] is True
    assert data["kpis"]["active_plans_goals"] == 0


def test_same_origin_modes_actions_round_trip(tower):
    with _served(tower) as port:
        same_origin = f"http://127.0.0.1:{port}"

        # 1. Mode recommender
        code, rec = _post(
            port,
            "/api/modes/action",
            {"action": "recommend", "text": "偶现死锁 Bug 需要先复现再查根因"},
            origin=same_origin,
        )
        assert code == 200 and rec["ok"] is True
        assert rec["recommended"] == "boost"
        assert "/boost" in rec["slash"]

        # 2. Plan grill + draft + approve
        code, grilled = _post(
            port,
            "/api/modes/action",
            {"action": "plan_grill", "brief": "重构订单结算与对账模块", "title": "结算重构"},
            origin=same_origin,
        )
        assert code == 200 and grilled["ok"] is True
        assert grilled["id"] == "PL-0001"
        assert len(grilled["questions"]) == 4

        code, drafted = _post(
            port,
            "/api/modes/action",
            {
                "action": "plan_draft",
                "plan_id": "PL-0001",
                "brief": "重构订单结算与对账模块",
                "steps": "定义结算模型\n补齐回归单测",
            },
            origin=same_origin,
        )
        assert code == 200 and drafted["status"] == "draft"

        code, approved = _post(
            port,
            "/api/modes/action",
            {"action": "plan_approve", "plan_id": "PL-0001", "note": "LGTM"},
            origin=same_origin,
        )
        assert code == 200 and approved["status"] == "approved"

        # 3. Goal set + check
        code, goal = _post(
            port,
            "/api/modes/action",
            {
                "action": "goal_set",
                "objective": "保持核心校验通过",
                "verify_commands": [f'"{sys.executable}" -c "print(42)"'],
                "max_iterations": 3,
            },
            origin=same_origin,
        )
        assert code == 200 and goal["id"] == "GL-0001"

        code, checked = _post(
            port,
            "/api/modes/action",
            {"action": "goal_check", "goal_id": "GL-0001"},
            origin=same_origin,
        )
        assert code == 200 and checked["status"] == "achieved"

        # 4. Boost start + Teamwork signoff
        code, boost = _post(
            port,
            "/api/modes/action",
            {"action": "boost_start", "bug_brief": "高并发锁竞争", "role": "backend", "reviewer": "qa"},
            origin=same_origin,
        )
        assert code == 200 and boost["id"] == "BS-0001"

        code, tw = _post(
            port,
            "/api/modes/action",
            {"action": "teamwork_create", "title": "V2 迁移", "phases": ["阶段1", "阶段2"]},
            origin=same_origin,
        )
        assert code == 200 and tw["id"] == "TW-0001"
        _code_sub, _ = _post(
            port,
            "/api/modes/action",
            {"action": "teamwork_submit", "tw_id": "TW-0001", "phase_index": 1, "summary": "Phase 1 done"},
            origin=same_origin,
        )
        code, signed = _post(
            port,
            "/api/modes/action",
            {"action": "teamwork_signoff", "tw_id": "TW-0001", "phase_index": 1, "verdict": "approve"},
            origin=same_origin,
        )
        assert code == 200 and signed["current_phase"] == 2

        # 5. Learn add
        code, lesson = _post(
            port,
            "/api/modes/action",
            {
                "action": "learn_add",
                "title": "SQLite 锁超时防坑",
                "problem": "并发写库出现 database is locked",
                "fix": "启用 WAL 并串行化写事务",
                "tags": "sqlite, concurrency",
            },
            origin=same_origin,
        )
        assert code == 200 and lesson["ok"] is True
        assert lesson["slug"]

        # 6. Schedule add + tick
        code, sched = _post(
            port,
            "/api/modes/action",
            {
                "action": "schedule_add",
                "name": "daily-digest",
                "schedule_action": "inbox",
                "cron": "0 9 * * *",
                "prompt": "Check morning metrics",
            },
            origin=same_origin,
        )
        assert code == 200 and sched["id"] == "SC-0001"

        code_tick, ticked = _post(
            port,
            "/api/modes/action",
            {"action": "schedule_tick"},
            origin=same_origin,
        )
        assert code_tick == 200 and ticked["ok"] is True

        # Verify aggregated snapshot reflects all writes
        _st, snap_raw = _get(port, "/api/modes")
        snap = json.loads(snap_raw.decode("utf-8"))
        assert len(snap["plans"]) == 1
        assert len(snap["goals"]) == 1
        assert len(snap["boosts"]) == 1
        assert len(snap["teamwork"]) == 1
        assert len(snap["schedules"]) == 1
        assert len(snap["lessons"]) == 1
        assert snap["kpis"]["saved_lessons"] == 1
        assert snap["kpis"]["active_schedules"] == 1


def test_forged_cross_origin_and_unapproved_project_refused_403(tmp_path, monkeypatch):
    monkeypatch.setenv("TOWER_HOME", str(tmp_path / "home"))
    started = _tower(tmp_path / "started", name="started")
    other = _tower(tmp_path / "other", name="other")
    registry.add_project(other.workspace, "other")

    with _served(started) as port:
        # Cross-origin evil domain -> 403
        code1, err1 = _post(
            port,
            "/api/modes/action",
            {"action": "plan_grill", "brief": "hijack plan"},
            origin="http://evil.example",
        )
        assert code1 == 403
        assert "Origin http://evil.example" in err1["error"]

        # Lookalike loopback domain -> 403
        code2, err2 = _post(
            port,
            "/api/modes/action",
            {"action": "learn_add", "title": "bad", "problem": "p", "fix": "f"},
            origin=f"http://127.0.0.1.evil.com:{port}",
        )
        assert code2 == 403
        assert "127.0.0.1.evil.com" in err2["error"]

        # Sec-Fetch-Site cross-site -> 403
        code3, err3 = _post(
            port,
            "/api/modes/action",
            {"action": "schedule_add", "name": "s", "cron": "0 9 * * *"},
            origin=f"http://127.0.0.1:{port}",
            extra_headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert code3 == 403
        assert "Sec-Fetch-Site" in err3["error"]

        # Unapproved ?project=other -> 403
        code4, err4 = _post(
            port,
            "/api/modes/action?project=other",
            {"action": "plan_grill", "brief": "cross-project write"},
            origin=f"http://127.0.0.1:{port}",
        )
        assert code4 == 403
        assert "not enabled for writes" in err4["error"]

        # Verify zero state mutated in both workspaces
        _, snap_started = _get(port, "/api/modes")
        _, snap_other = _get(port, "/api/modes?project=other")

    d_started = json.loads(snap_started.decode("utf-8"))
    d_other = json.loads(snap_other.decode("utf-8"))
    assert d_started["plans"] == [] and d_started["lessons"] == [] and d_started["schedules"] == []
    assert d_other["plans"] == []


def test_non_dict_post_rejected_400_and_project_query_render_and_boost_reviewer_default(tmp_path, monkeypatch):
    monkeypatch.setenv("TOWER_HOME", str(tmp_path / "home"))
    started = _tower(tmp_path / "started", name="alpha-tower")
    other = _tower(tmp_path / "other", name="beta-tower")
    registry.add_project(other.workspace, "beta-tower")

    with _served(started) as port:
        same_origin = f"http://127.0.0.1:{port}"

        # 1. P2-2: Non-dict JSON bodies ([], "str", 123) must return HTTP 400 instead of AttributeError
        for raw_json in (b"[]", b'"hello"', b"123", b"null"):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/modes/action",
                data=raw_json,
                headers={"Content-Type": "application/json", "Origin": same_origin},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(req, timeout=5)
            assert exc_info.value.code == 400
            err_payload = json.loads(exc_info.value.read().decode("utf-8"))
            assert err_payload["ok"] is False

        # 2. P2-3: GET /modes?project=beta-tower and GET /swarm?project=beta-tower render beta-tower via _cfg_for
        st_m, html_m = _get(port, "/modes?project=beta-tower&lang=en")
        st_s, html_s = _get(port, "/swarm?project=beta-tower&lang=en")
        assert st_m == 200 and st_s == 200
        decoded_m = html_m.decode("utf-8")
        assert "beta-tower" in decoded_m
        assert "beta-tower" in html_s.decode("utf-8")
        assert ">B<" in decoded_m
        assert ".md-tabpanel[hidden]" in decoded_m and "pointer-events: none" in decoded_m

        # 3. P1-6: boost_review via panel with omitted reviewer preserves pre-configured reviewer ("auditor") even if role=="qa"
        c1, bs = _post(
            port,
            "/api/modes/action",
            {"action": "boost_start", "bug_brief": "QA script flake", "role": "qa", "reviewer": "auditor"},
            origin=same_origin,
        )
        assert c1 == 200
        bid = bs["id"]
        _post(port, "/api/modes/action", {"action": "boost_reproduce", "boost_id": bid, "cmd": "echo 1", "output": "FAIL"}, origin=same_origin)
        _post(port, "/api/modes/action", {"action": "boost_root_cause", "boost_id": bid, "hypothesis": "race"}, origin=same_origin)
        _post(port, "/api/modes/action", {"action": "boost_fix", "boost_id": bid, "check_cmd": "echo 0", "output": "OK"}, origin=same_origin)
        c_rev, rev = _post(
            port,
            "/api/modes/action",
            {"action": "boost_review", "boost_id": bid, "verdict": "pass"},
            origin=same_origin,
        )
        assert c_rev == 200
        assert rev["stage"] == "verified"
        assert rev["last_review"]["reviewer"] == "auditor"

        # 4. Malformed non-scalar int fields return HTTP 400 JSON (never crash socket), and explicit 0 is preserved
        for bad_body in (
            {"action": "goal_set", "objective": "x", "verify_commands": ["echo 1"], "max_iterations": [1]},
            {"action": "goal_set", "objective": "x", "verify_commands": ["echo 1"], "max_iterations": True},
            {"action": "teamwork_submit", "tw_id": "TW-0001", "phase_index": {}, "summary": "x"},
        ):
            c_bad, err_bad = _post(port, "/api/modes/action", bad_body, origin=same_origin)
            assert c_bad == 400
            assert err_bad["ok"] is False

        c_zero_goal, _ = _post(
            port,
            "/api/modes/action",
            {"action": "goal_set", "objective": "x", "verify_commands": ["echo 1"], "max_iterations": 0},
            origin=same_origin,
        )
        assert c_zero_goal == 409

        _post(port, "/api/modes/action", {"action": "teamwork_create", "title": "ZeroTest", "phases": ["P1"]}, origin=same_origin)
        c_zero_tw, _ = _post(
            port,
            "/api/modes/action",
            {"action": "teamwork_submit", "tw_id": "TW-0001", "phase_index": 0, "summary": "bad phase"},
            origin=same_origin,
        )
        assert c_zero_tw == 409

        c_zero_hyg, hyg_zero = _post(
            port,
            "/api/modes/action",
            {"action": "learn_hygiene", "threshold": 0},
            origin=same_origin,
        )
        assert c_zero_hyg == 200
        assert hyg_zero["threshold_pct"] == 0
        assert hyg_zero["needs_compact"] is True

        # 5. Live polling draft preservation & modern-web-guidance [hidden]:not([hidden="until-found"])
        _, hq_css_raw = _get(port, "/assets/hq.css")
        assert '[hidden]:not([hidden="until-found"])' in hq_css_raw.decode("utf-8")
        assert "captureInlineState" in decoded_m and "restoreInlineState" in decoded_m
        assert "SUPPORTS_UNTIL_FOUND" in decoded_m
