"""Dual-mode browser verification (`/browser`, stored in `.tower/browser/BR-XXXX/report.json`).

Mode A (`audit_url`): strips UTM/cache-busting query params to audit the clean URL,
fetches HTML to inspect HTTP status, `<title>`, `<h1>` count, `<img>` missing `src`,
and duplicate JSON-LD `@type` blocks, and captures Desktop (`1440x900`) + Mobile
(`390x844`) screenshots via headless Edge/Chrome (or an injected test `runner`).

Mode B (`dispatch_browser`): renders the strict Dual-Viewport & Real-Interaction
Verification Contract and dispatches a browser verification task to a configured role.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from .. import dispatch as dispatch_mod
from ..board import Board, now_ts
from ..config import TowerConfig, unknown_role_message
from ..locks import tower_lock

_LOCK = threading.RLock()
_BR_ID_RE = re.compile(r"^BR-(\d{4,})$")
_JSONLD_SCRIPT_RE = re.compile(
    r"<script\b[^>]*\btype\s*=\s*['\"]?application/ld\+json['\"]?[^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)

_DIRTY_QUERY_EXACT = {
    "fbclid",
    "gclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "nocache",
    "no_cache",
    "cachebust",
    "cache_bust",
    "cb",
    "_",
    "_t",
    "ts",
    "timestamp",
    "ver",
}

_WINDOWS_BROWSER_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)

_PATH_BROWSER_NAMES = (
    "msedge",
    "microsoft-edge",
    "chrome",
    "google-chrome",
    "chromium",
    "chromium-browser",
)

BROWSER_VERIFICATION_CONTRACT = """## Browser Visual & Interaction QA Contract (`/browser`)

Target Clean URL: `{clean_url}`
Browser Run ID: `{br_id}`

Mandatory verification rules (DO NOT mark `ready` without completing every check):
1. **Clean URL Only**: Open `{clean_url}` directly with zero query/cache-busting parameters (`?nocache=`, `?utm_*`, etc.).
2. **Dual Viewport Full-Height Scan**:
   - **Desktop (`1440×900`)**: Inspect from `0px` top to the bottom footer.
   - **Mobile (`390×844`)**: Inspect from `0px` top to the bottom footer.
   - Confirm zero unexpected white margins, zero horizontal overflow (`document.documentElement.scrollWidth <= window.innerWidth`), and zero broken images (`img.complete && img.naturalWidth > 0`).
3. **Real Interactive Verification**:
   - Click navigation menus, carousels/sliders, modals/drawers, FAQ accordions, and cart/inquiry forms.
   - Hover (`:hover`), `:focus`, and `:active` check on primary/secondary buttons: verify text contrast and layout position stay locked without disappearing text or layout shift.
4. **SEO & Structured Data Sanity**:
   - Verify `<title>`, single clear `<h1>`, intact FAQ/copy, and zero duplicate JSON-LD `@type` entities.

### Specific Verification Brief
{brief}
"""


def _browser_root(cfg: TowerConfig) -> Path:
    path = cfg.state_dir / "browser"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _normalize_br_id(br_id: str) -> str:
    raw = (br_id or "").strip().upper()
    if raw.isdigit():
        return f"BR-{int(raw):04d}"
    return raw


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_suffix(f".json.tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)


def _reserve_browser_run(cfg: TowerConfig, mode: str, url: str, clean_url: str) -> tuple[str, Path]:
    with _LOCK:
        with tower_lock(cfg):
            root = _browser_root(cfg)
            highest = 0
            for child in root.glob("BR-*"):
                m = _BR_ID_RE.match(child.name)
                if m:
                    highest = max(highest, int(m.group(1)))
            br_id = f"BR-{highest + 1:04d}"
            out_dir = root / br_id
            out_dir.mkdir(parents=True, exist_ok=True)
            placeholder = {
                "id": br_id,
                "mode": mode,
                "status": "running",
                "ok": False,
                "url": url,
                "clean_url": clean_url,
                "created_at": now_ts(),
            }
            _atomic_write_json(out_dir / "report.json", placeholder)
            return br_id, out_dir


def _save_browser_report(cfg: TowerConfig, out_dir: Path, report: dict[str, Any]) -> Path:
    report_path = out_dir / "report.json"
    with _LOCK:
        with tower_lock(cfg):
            _atomic_write_json(report_path, report)
    return report_path


def clean_url_str(url: str) -> tuple[str, list[str]]:
    """Strip UTM, tracking, and cache-busting query parameters from `url`."""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("url cannot be empty")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"unsupported URL scheme in {raw!r}; expected http:// or https://")
    if not parsed.netloc:
        raise ValueError(f"missing host in URL {raw!r}; expected http:// or https://")

    if not parsed.query:
        return raw, []

    kept_pairs: list[tuple[str, str]] = []
    stripped_keys: list[str] = []
    for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
        kl = k.lower()
        if kl.startswith("utm_") or kl in _DIRTY_QUERY_EXACT:
            stripped_keys.append(k)
        else:
            kept_pairs.append((k, v))

    new_query = urllib.parse.urlencode(kept_pairs, doseq=True)
    cleaned = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_query, ""))
    return cleaned, stripped_keys


# ---------------------------------------------------------------------------
# HTML & JSON-LD Inspector
# ---------------------------------------------------------------------------


class _AuditHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_title = False
        self._in_h1 = False
        self.title_parts: list[str] = []
        self._current_h1: list[str] = []
        self.h1_texts: list[str] = []
        self.total_images = 0
        self.images_missing_src = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = True
        elif t == "h1":
            self._in_h1 = True
            self._current_h1 = []
        elif t == "img":
            self.total_images += 1
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            src = attr_map.get("src", "").strip()
            if not src:
                self.images_missing_src += 1

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
        elif t == "h1" and self._in_h1:
            self._in_h1 = False
            self.h1_texts.append(" ".join("".join(self._current_h1).split()))

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._in_h1:
            self._current_h1.append(data)


def _normalize_schema_type(raw_type: Any) -> str:
    if isinstance(raw_type, str):
        return raw_type.strip()
    if isinstance(raw_type, list):
        parts = sorted(str(x).strip() for x in raw_type if str(x).strip())
        return "+".join(parts)
    return ""


def _extract_jsonld_types(html: str) -> tuple[int, list[str], list[str], list[str]]:
    blocks = _JSONLD_SCRIPT_RE.findall(html or "")
    seen_types: list[str] = []
    parse_errors: list[str] = []

    def _collect_entity(obj: Any) -> None:
        if isinstance(obj, list):
            for item in obj:
                _collect_entity(item)
            return
        if not isinstance(obj, dict):
            return
        if isinstance(obj.get("@graph"), list):
            for g_item in obj["@graph"]:
                if isinstance(g_item, dict):
                    norm = _normalize_schema_type(g_item.get("@type"))
                    if norm:
                        seen_types.append(norm)
            return
        norm = _normalize_schema_type(obj.get("@type"))
        if norm:
            seen_types.append(norm)

    for idx, raw_block in enumerate(blocks, start=1):
        snippet = raw_block.strip()
        if not snippet:
            continue
        try:
            parsed = json.loads(snippet)
            _collect_entity(parsed)
        except ValueError as exc:
            parse_errors.append(f"invalid JSON-LD in block #{idx}: {exc}")

    counts: dict[str, int] = {}
    for t in seen_types:
        counts[t] = counts.get(t, 0) + 1
    duplicates = sorted(t for t, c in counts.items() if c > 1)
    return len(blocks), seen_types, duplicates, parse_errors


def inspect_html(html: str) -> tuple[dict[str, Any], list[str], list[str]]:
    """Inspect HTML string for `<title>`, `<h1>`, `<img>` missing `src`, and duplicate JSON-LD."""
    parser = _AuditHTMLParser()
    parser.feed(html or "")
    parser.close()

    title = " ".join("".join(parser.title_parts).split())
    h1_count = len(parser.h1_texts)
    block_count, jsonld_types, duplicate_types, jsonld_errors = _extract_jsonld_types(html or "")

    problems: list[str] = []
    warnings: list[str] = []

    if not title:
        problems.append("missing or empty <title>")
    if h1_count == 0:
        problems.append("missing <h1> heading")
    elif h1_count > 1:
        warnings.append(f"multiple <h1> headings found ({h1_count})")
    if parser.images_missing_src > 0:
        problems.append(f"{parser.images_missing_src} <img> tag(s) missing src attribute")
    if jsonld_errors:
        problems.extend(jsonld_errors)
    if duplicate_types:
        problems.append(f"duplicate JSON-LD @type: {', '.join(duplicate_types)}")

    seo_checks = {
        "title": title,
        "h1_count": h1_count,
        "h1_texts": parser.h1_texts,
        "total_images": parser.total_images,
        "images_missing_src": parser.images_missing_src,
        "jsonld_blocks": block_count,
        "jsonld_types": jsonld_types,
        "duplicate_jsonld_types": duplicate_types,
    }
    return seo_checks, problems, warnings


# ---------------------------------------------------------------------------
# Headless Browser Discovery & Dual-Viewport Screenshot Capture
# ---------------------------------------------------------------------------


def discover_browser_binary() -> str | None:
    """Locate local headless Edge or Chrome binary on PATH or standard install paths."""
    for name in _PATH_BROWSER_NAMES:
        found = shutil.which(name)
        if found:
            return found
    for candidate in _WINDOWS_BROWSER_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def _capture_headless_screenshots(binary: str, url: str, out_dir: Path) -> tuple[str, str, str]:
    desktop_path = out_dir / "desktop-1440x900.png"
    mobile_path = out_dir / "mobile-390x844.png"
    viewports = (
        ("1440,900", desktop_path),
        ("390,844", mobile_path),
    )
    errors: list[str] = []
    for size, target in viewports:
        cmd = [
            binary,
            "--headless",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--hide-scrollbars",
            f"--window-size={size}",
            f"--screenshot={target}",
            url,
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
            )
            if proc.returncode != 0 and not target.exists():
                errors.append(f"{size} exit={proc.returncode}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(f"{size} {type(exc).__name__}: {exc}")

    d_str = str(desktop_path) if desktop_path.exists() else ""
    m_str = str(mobile_path) if mobile_path.exists() else ""
    skipped_reason = "; ".join(errors) if (not d_str or not m_str) and errors else ""
    return d_str, m_str, skipped_reason


# ---------------------------------------------------------------------------
# Public Mode A (Audit) & Mode B (Dispatch) & Queries
# ---------------------------------------------------------------------------


def audit_url(
    cfg: TowerConfig,
    url: str,
    *,
    clean_url: bool = True,
    runner: Callable[[str, Path], Any] | None = None,
) -> dict[str, Any]:
    """Mode A: Audit clean URL HTML/JSON-LD and capture Desktop + Mobile screenshots."""
    cleaned_target, stripped_params = clean_url_str(url)
    audited_url = cleaned_target if clean_url else (url or "").strip()

    br_id, out_dir = _reserve_browser_run(cfg, mode="audit", url=url, clean_url=cleaned_target)

    warnings: list[str] = []
    problems: list[str] = []
    if stripped_params:
        if clean_url:
            warnings.append(
                f"stripped dirty query parameters before audit: {', '.join(stripped_params)}"
            )
        else:
            warnings.append(
                f"dirty URL audited with query parameters ({', '.join(stripped_params)}); clean URL is {cleaned_target}"
            )

    http_status = 0
    html_body = ""
    req = urllib.request.Request(
        audited_url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "ControlTowerBrowserVerifier/1.0"
            )
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - intentional URL audit
            code = getattr(resp, "status", None) or resp.getcode()
            http_status = int(code if code is not None else 200)
            raw_bytes = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
            html_body = raw_bytes.decode(charset, errors="replace")
    except urllib.error.HTTPError as exc:
        http_status = int(exc.code)
        problems.append(f"HTTP error status {http_status}")
        try:
            html_body = exc.read().decode("utf-8", errors="replace")
        except OSError:
            html_body = ""
    except (urllib.error.URLError, OSError, ValueError) as exc:
        http_status = 0
        problems.append(f"failed to fetch URL: {exc}")

    if html_body:
        seo_checks, html_problems, html_warnings = inspect_html(html_body)
        problems.extend(html_problems)
        warnings.extend(html_warnings)
    else:
        seo_checks = {
            "title": "",
            "h1_count": 0,
            "h1_texts": [],
            "total_images": 0,
            "images_missing_src": 0,
            "jsonld_blocks": 0,
            "jsonld_types": [],
            "duplicate_jsonld_types": [],
        }

    desktop_shot = ""
    mobile_shot = ""
    screenshots_skipped_reason = ""

    if runner is not None:
        runner_res = runner(audited_url, out_dir)
        d_default = out_dir / "desktop-1440x900.png"
        m_default = out_dir / "mobile-390x844.png"
        if isinstance(runner_res, dict):
            desktop_shot = str(runner_res.get("desktop_screenshot") or runner_res.get("desktop") or "")
            mobile_shot = str(runner_res.get("mobile_screenshot") or runner_res.get("mobile") or "")
            screenshots_skipped_reason = str(runner_res.get("screenshots_skipped_reason") or "")
        if not desktop_shot and d_default.exists():
            desktop_shot = str(d_default)
        if not mobile_shot and m_default.exists():
            mobile_shot = str(m_default)
    else:
        binary = discover_browser_binary()
        if binary is None:
            screenshots_skipped_reason = (
                "no local headless browser binary (msedge/chrome) found on PATH or standard paths"
            )
        else:
            desktop_shot, mobile_shot, screenshots_skipped_reason = _capture_headless_screenshots(
                binary, audited_url, out_dir
            )

    ok = (200 <= http_status < 400) and len(problems) == 0
    report: dict[str, Any] = {
        "ok": ok,
        "id": br_id,
        "mode": "audit",
        "status": "passed" if ok else "failed",
        "url": url,
        "clean_url": cleaned_target,
        "audited_url": audited_url,
        "dirty_params_stripped": stripped_params,
        "http_status": http_status,
        "desktop_screenshot": desktop_shot,
        "mobile_screenshot": mobile_shot,
        "screenshots_skipped_reason": screenshots_skipped_reason,
        "seo_checks": seo_checks,
        "problems": problems,
        "warnings": warnings,
        "created_at": now_ts(),
        "report_path": str(out_dir / "report.json"),
    }
    _save_browser_report(cfg, out_dir, report)
    Board(cfg).log(
        "browser_audit",
        id=br_id,
        url=audited_url,
        ok=ok,
        http_status=http_status,
        problems=len(problems),
    )
    return report


def _select_browser_role(cfg: TowerConfig, requested_role: str = "") -> str:
    cleaned = (requested_role or "").strip()
    if cleaned:
        if cleaned not in cfg.roles:
            raise ValueError(unknown_role_message(cfg, cleaned))
        return cleaned
    for preferred in ("browser", "frontend", "qa"):
        if preferred in cfg.roles:
            return preferred
    if cfg.roles:
        return next(iter(cfg.roles))
    raise ValueError("no roles configured in tower for browser dispatch")


def dispatch_browser(
    cfg: TowerConfig,
    url: str,
    brief: str = "",
    *,
    role: str = "",
) -> dict[str, Any]:
    """Mode B: Render Dual-Viewport & Real-Interaction QA Contract and dispatch to a role."""
    target_role = _select_browser_role(cfg, role)
    cleaned_url, stripped_params = clean_url_str(url)
    br_id, out_dir = _reserve_browser_run(cfg, mode="dispatch", url=url, clean_url=cleaned_url)

    effective_brief = (brief or "").strip() or (
        f"Verify {cleaned_url} on Desktop (1440x900) and Mobile (390x844), including all "
        "interactive elements and button hover/focus/active states."
    )
    contract_prompt = BROWSER_VERIFICATION_CONTRACT.format(
        clean_url=cleaned_url,
        br_id=br_id,
        brief=effective_brief,
    )

    board = Board(cfg)
    with _LOCK:
        with tower_lock(cfg):
            task = board.create(target_role, contract_prompt, batch=br_id)
    dispatched = dispatch_mod.dispatch(cfg, board, task)

    if isinstance(dispatched, dict):
        task_id = str(dispatched.get("id") or task.id)
        task_status = str(dispatched.get("status") or "reported")
    else:
        task_id = dispatched.id
        task_status = dispatched.status

    ok = task_status not in ("failed", "rework")
    report: dict[str, Any] = {
        "ok": ok,
        "id": br_id,
        "mode": "dispatch",
        "status": task_status,
        "role": target_role,
        "task_id": task_id,
        "url": url,
        "clean_url": cleaned_url,
        "dirty_params_stripped": stripped_params,
        "brief": effective_brief,
        "contract": contract_prompt,
        "created_at": now_ts(),
        "report_path": str(out_dir / "report.json"),
    }
    _save_browser_report(cfg, out_dir, report)
    board.log(
        "browser_dispatched",
        id=br_id,
        role=target_role,
        task=task_id,
        clean_url=cleaned_url,
        status=task_status,
    )
    return report


def show_browser_run(cfg: TowerConfig, br_id: str) -> dict[str, Any]:
    """Load `BR-XXXX/report.json` from `.tower/browser/`."""
    norm = _normalize_br_id(br_id)
    path = _browser_root(cfg) / norm / "report.json"
    if not path.exists():
        raise KeyError(f"unknown browser run {br_id!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def list_browser_runs(cfg: TowerConfig) -> dict[str, Any]:
    """List all browser verification runs (`BR-XXXX`) sorted by ID."""
    root = cfg.state_dir / "browser"
    runs: list[dict[str, Any]] = []
    if root.exists():
        for child in sorted(root.glob("BR-*")):
            report_path = child / "report.json"
            if not report_path.exists():
                continue
            try:
                runs.append(json.loads(report_path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    runs.sort(key=lambda r: str(r.get("id") or ""))
    return {
        "ok": True,
        "count": len(runs),
        "runs": runs,
    }
