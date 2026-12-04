"""The HQ page — calm, executive FDE-style control desk.

Business logic follows the 3-second boss principle:
* Left sidebar navigation splits deep data across 4 focused views:
  Overview (今日工作台), Team (团队成员), Analytics (数据复盘), Ledger (操作日志).
* Default landing answers only 3 questions:
  1) Does anything need my decision right now?
  2) Are things moving smoothly? (3 crisp executive KPIs)
  3) How do I delegate a new task / who is actively working right now?
* Inline <style> retains matte baseline tokens for test-contract compatibility;
  /assets/hq.css layers the FDE minimal-white / linear-dark visual system on top.
"""

from __future__ import annotations

from pathlib import Path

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
<title>__NAME__ — 控制塔 HQ</title>
<style>
  :root{--page:#FAFAF8;--section:#F4F3F0;--card:#FFFFFF;--line:#D2CDC2;--ink:#1F1F24;--ink2:#6E6A61;--radius:14px;
    --dim:var(--ink2);--dim2:#8C877C;--orange:#B07A1F;--red:#B3402E;--green:#2F7D4F;--blue:#2F5FA8;--slate:#6B4FA8;
    --mono:ui-monospace,SFMono-Regular,Consolas,monospace;
    --pico-background-color:var(--page);--pico-color:var(--ink);--pico-muted-color:var(--ink2);
    --pico-muted-border-color:var(--line);--pico-card-background-color:var(--card);--pico-card-border-color:var(--line);
    --pico-card-box-shadow:none;--pico-border-radius:var(--radius);--pico-form-element-background-color:var(--card);
    --pico-form-element-border-color:var(--line);--pico-primary:#2F5FA8;--pico-primary-background:#2F5FA8;
    --pico-primary-hover-background:#274F8C}
  [data-theme="dark"]{--page:#1F1F26;--section:#26262F;--card:#2C2C36;--line:#3B3B48;--ink:#ECEAE4;--ink2:#A9A5A0;--dim2:#7C7884;color-scheme:dark}
  *{box-shadow:none!important;text-shadow:none!important}
  html body{background:var(--page);color:var(--ink)}
  main.container{padding-block:24px}
  header{gap:12px;align-items:center;flex-wrap:wrap;background:none;border:0;margin-bottom:8px}
  header h1{font-size:24px;margin:0;color:var(--ink)}
  .kpis{display:flex;gap:8px;flex-wrap:wrap;margin:0}
  .kpi{min-width:72px;padding:8px 12px;background:var(--section);border:1px solid var(--line);border-radius:var(--radius);text-align:center}
  .kpi b{display:block;font-variant-numeric:tabular-nums;color:var(--ink)}
  .kpi span{font-size:11px;letter-spacing:1px;text-transform:uppercase;color:var(--ink2)}
  article{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:16px}
  table{width:100%;font-size:13px;background:var(--card);border:1px solid var(--line);border-radius:var(--radius);border-collapse:separate;border-spacing:0;overflow:hidden}
  th{background:var(--section);color:var(--ink);text-align:left}
  th,td{padding:5px 8px;border-bottom:1px solid var(--line)}
  tr:last-child td{border-bottom:0}
  .tag,.state{display:inline-block;min-height:20px;padding:0 8px;border:0;border-radius:var(--radius);background:var(--section);color:#fff;font:600 11px/20px var(--mono);letter-spacing:.4px;text-transform:uppercase;text-align:center}
  .tag.ready,.tag.accepted,.state.ready{background:#2F7D4F}
  .tag.failed,.tag.blocked,.state.failed,.state.blocked{background:#B3402E}
  .tag.progress,.tag.in_progress,.state.progress,.state.in_progress{background:#2F5FA8}
  .tag.overdue,.tag.late,.tag.restating,.state.overdue,.state.late{background:#B07A1F}
  .tag.reported,.state.reported{background:#6B4FA8}
  .id,.term,.countdown b,.tag,.botrow .tail{font-family:var(--mono)}
  .askbox{display:flex;gap:8px;margin:16px 0 4px;padding:12px;background:var(--card);border:1px solid var(--line);border-radius:var(--radius)}
  .askbox input{flex:1;margin:0;background:var(--page);border:1px solid var(--line);border-radius:var(--radius)}
  .askbox button{width:auto;margin:0;padding-inline:16px;background:#2F5FA8;border:0;border-radius:10px}
  .askbox button:hover{background:#28508D}
  .askbox button:disabled{background:#4A4A55}
  .logochip{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;background:var(--section);border:1px solid var(--line);border-radius:8px;color:var(--ink);font:600 13px/1 var(--mono)}
  .logochip.big{width:32px;height:32px;font-size:14px}
  .seg{display:flex;gap:4px;align-items:center}
  .seg a,.seg button{width:auto;margin:0;padding:2px 8px;background:transparent;border:1px solid var(--line);border-radius:8px;color:var(--ink2);font:600 11px/18px var(--mono);text-decoration:none}
  .seg .on,html[lang^="zh"] .seg a[data-lang="zh"],html[lang="en"] .seg a[data-lang="en"]{background:#2F5FA8;border-color:#2F5FA8;color:#fff}
  .sub,.live,.label,.empty,.how{color:var(--ink2)}
  .label{font-size:11px;letter-spacing:1px;text-transform:uppercase;margin:16px 0 8px;color:var(--ink2)}
  .dot{display:inline-block;width:8px;height:8px;border-radius:var(--radius)}
  .botrow{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:12px;margin-bottom:8px}
  .botrow .body{display:none}
  .botrow[open] .body{display:block}
  .dock{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:24px;padding:16px;background:var(--section);border:1px solid var(--line);border-radius:var(--radius)}
  .line{display:flex;gap:8px;align-items:baseline;font-size:13px;padding:4px 0;border-bottom:1px solid var(--line)}
  .line .what2{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .bar{height:4px;background:var(--line);margin-top:8px}
  .bar i{display:block;height:100%;width:0;background:var(--ink2)}
  [data-theme="dark"] body::before{content:"";position:fixed;inset:0;z-index:1;pointer-events:none;opacity:.3;background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.8' numOctaves='2' stitchTiles='stitch'/%3E%3CfeColorMatrix type='saturate' values='0'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E")}
  main,footer{position:relative;z-index:2}
</style>
<link rel="stylesheet" href="/assets/hq.css">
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

      <div class="sb-ws">
        <div class="sb-group-label" id="sbWsLabel">当前项目</div>
        <select class="fde-select" id="sidebarProject" aria-label="Select project"></select>
      </div>

      <nav class="sb-nav" aria-label="Workspace sections">
        <div class="sb-group">
          <div class="sb-group-label" id="navGroupMain">工作区</div>
          <button type="button" class="sb-item is-active" data-nav="overview">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>
            <span class="sb-label" id="navOverview">今日工作台</span>
            <span class="sb-pill is-alert" id="navOverviewBadge" hidden>0</span>
          </button>
          <button type="button" class="sb-item" data-nav="roles">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>
            <span class="sb-label" id="navRoles">团队成员</span>
            <span class="sb-pill" id="navRolesBadge">0</span>
          </button>
          <button type="button" class="sb-item" data-nav="analytics">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/></svg>
            <span class="sb-label" id="navAnalytics">数据复盘</span>
          </button>
          <button type="button" class="sb-item" data-nav="ledger">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>
            <span class="sb-label" id="navLedger">操作日志</span>
          </button>
        </div>

        <div class="sb-group">
          <div class="sb-group-label" id="navGroupViews">其他视图</div>
          <a class="sb-item" href="/swarm" id="swarmLink">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.59 13.51 6.83 3.98M15.41 6.51l-6.82 3.98"/></svg>
            <span class="sb-label" id="swarmText">蜂群协作</span>
          </a>
          <a class="sb-item" href="/modes" id="modesLink">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
            <span class="sb-label" id="modesText">模式武器库</span>
          </a>
        </div>
      </nav>
    </div>

    <div class="sb-footer">
      <div class="sb-status">
        <span class="status-dot ok" id="liveDot" aria-hidden="true"></span>
        <span id="live">服务正常</span>
        <span class="clock-txt" id="clock">—</span>
        <span class="sr-term" id="term">loading…</span>
      </div>
      <div class="sb-controls">
        <div class="seg" aria-label="Language and theme preferences">
          <div class="seg-group">
            <a href="?lang=zh" data-lang="zh">中文</a>
            <a href="?lang=en" data-lang="en">EN</a>
          </div>
          <span class="seg-sep" aria-hidden="true"></span>
          <div class="seg-group">
            <button type="button" data-theme-choice="light">亮</button>
            <button type="button" data-theme-choice="dark">暗</button>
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
          <span class="tb-crumb-proj" id="title">__NAME__</span>
          <span class="tb-crumb-sep" aria-hidden="true">/</span>
          <span class="tb-crumb-view" id="viewTitle">今日工作台</span>
        </div>
      </div>

      <div class="tb-right">
        <div class="tb-project-wrap">
          <select class="fde-select" id="topbarProject" aria-label="Switch workspace"></select>
        </div>
        <span class="tb-sync-pill" id="syncPill">
          <span class="status-dot ok" aria-hidden="true"></span>
          <span id="syncText">5s 自动同步</span>
        </span>
        <button type="button" class="icon-btn bordered" id="refreshBtn" title="立即刷新" aria-label="Refresh">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/><path d="M16 16h5v5"/></svg>
        </button>
      </div>
    </header>

    <main class="fde-content" id="mainScroll">
      <div class="content-inner">

        <!-- VIEW 1: 今日工作台 (Overview — Boss-First Default) -->
        <section class="view-panel" data-view="overview" aria-labelledby="ovTitle">
          <div class="page-head">
            <div class="page-head-text">
              <h2 class="page-h2" id="ovTitle">今日工作台</h2>
              <p class="page-sub" id="ovSub">一眼看清：是否需要你拍板、团队此刻正在推进什么</p>
            </div>
            <div class="page-head-actions">
              <div id="ovDueWrap"></div>
              <button type="button" class="btn-outline" id="ovJumpRoles">查看全部成员 →</button>
            </div>
          </div>

          <!-- Block 1: Hero Decision Card -->
          <article class="fde-card hero-card" id="heroDecision">
            <div class="hero-top">
              <div class="hero-kicker">
                <span id="heroQuestion">现在需要你拍板吗？</span>
                <span class="hero-kicker-tag" id="heroTag">需要你处理</span>
              </div>
              <span class="fde-badge is-ok" id="heroStatusBadge">
                <span class="status-dot ok"></span>
                <span id="heroStatusText">无需处理</span>
              </span>
            </div>
            <div id="heroBody"></div>
          </article>

          <!-- Block 2: Exactly 3 Business KPIs -->
          <div class="kpi-strip" id="kpiStrip" role="region" aria-label="Key metrics">
            <button type="button" class="kpi-cell" id="kpiNeedsCell">
              <div class="kpi-cell-top">
                <span class="kpi-cell-label" id="kpiNeedsLbl">需要你拍板</span>
                <span class="status-dot ok" id="kpiNeedsDot" aria-hidden="true"></span>
              </div>
              <span class="kpi-cell-val tnum" id="kpiNeedsVal">0</span>
              <span class="kpi-cell-sub" id="kpiNeedsSub">卡住或重试用尽的任务</span>
            </button>
            <button type="button" class="kpi-cell" id="kpiWorkCell">
              <div class="kpi-cell-top">
                <span class="kpi-cell-label" id="kpiWorkLbl">正在干活</span>
                <span class="status-dot work" id="kpiWorkDot" aria-hidden="true"></span>
              </div>
              <span class="kpi-cell-val tnum" id="kpiWorkVal">0</span>
              <span class="kpi-cell-sub" id="kpiWorkSub">进行中 · 塔台自动推进</span>
            </button>
            <button type="button" class="kpi-cell" id="kpiDoneCell">
              <div class="kpi-cell-top">
                <span class="kpi-cell-label" id="kpiDoneLbl">累计已验收</span>
                <span class="status-dot ok" aria-hidden="true"></span>
              </div>
              <span class="kpi-cell-val tnum" id="kpiDoneVal">0</span>
              <span class="kpi-cell-sub" id="kpiDoneSub">验收率 —</span>
            </button>
          </div>

          <!-- Block 3: Quick Command / Delegate -->
          <article class="fde-card ask-card">
            <div class="ask-card-head">
              <span class="ask-card-title" id="askTitle">一句话派活或问塔台</span>
              <span class="ask-card-hint" id="askHint">自然语言交代任务，总控自动分派给对应成员</span>
            </div>
            <form class="askbox" id="askform">
              <input id="asktext" name="text" placeholder="例如：看看谁卡住了？或者帮我检查首页排版…" autocomplete="off" required>
              <button type="submit" id="askbtn">发送</button>
            </form>
            <p class="askmsg" id="askmsg" role="status"></p>
          </article>

          <!-- Block 4: Active Work Only -->
          <div>
            <div class="section-bar">
              <div class="section-title">
                <span id="activeWorkTitle">此刻谁在干活</span>
                <span class="section-sub" id="activeWorkSub">仅展示正在推进的任务</span>
              </div>
              <button type="button" class="btn-outline btn-sm" id="activeJumpRoles">管理团队 →</button>
            </div>
            <div id="activeWorkList"></div>
          </div>
        </section>

        <!-- VIEW 2: 团队成员 (Roles) -->
        <section class="view-panel" data-view="roles" aria-labelledby="botsHeading" hidden>
          <div class="page-head">
            <div class="page-head-text">
              <h2 class="page-h2" id="botsHeading">角色 — 谁在干什么</h2>
              <p class="page-sub" id="botsSub">查看团队成员职责与实时任务队列，点击成员展开任务详情</p>
            </div>
          </div>

          <div class="filter-bar">
            <div class="pill-tabs" id="roleFilterTabs" role="tablist">
              <button type="button" class="pill-tab is-active" data-role-filter="all" id="rfAll">全部</button>
              <button type="button" class="pill-tab" data-role-filter="working" id="rfWorking">干活中</button>
              <button type="button" class="pill-tab" data-role-filter="idle" id="rfIdle">待命中</button>
            </div>
            <div class="search-box">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.35-4.35"/></svg>
              <input type="search" class="search-input" id="roleSearch" placeholder="搜索成员名称或职责…" autocomplete="off">
            </div>
          </div>

          <div class="roles-grid" id="bots"></div>
        </section>

        <!-- VIEW 3: 数据复盘 (Analytics) -->
        <section class="view-panel" data-view="analytics" data-section="STATS" aria-labelledby="analyticsHeading" hidden>
          <div class="page-head">
            <div class="page-head-text">
              <h2 class="page-h2" id="analyticsHeading">数据复盘</h2>
              <p class="page-sub" id="analyticsSub">团队交付效率、验收率与多项目横向对比</p>
            </div>
          </div>

          <div class="kpi-grid-6" id="business"></div>

          <article class="fde-card table-card">
            <div class="table-card-head">
              <span class="ask-card-title" id="projectsHeading">项目总览</span>
              <span class="ask-card-hint" id="projectsHint">点击任意一行快速切换工作区</span>
            </div>
            <div class="table-scroll" tabindex="0" role="region" aria-labelledby="projectsHeading">
              <table class="fde-table">
                <thead>
                  <tr>
                    <th id="thProject">项目</th>
                    <th class="num" id="thBots">成员</th>
                    <th class="num" id="thOpen">未完成</th>
                    <th class="num" id="thNeeds">需要你</th>
                    <th class="num" id="thLate">逾期</th>
                    <th class="num" id="thAccepted">已验收</th>
                  </tr>
                </thead>
                <tbody id="teams"></tbody>
              </table>
            </div>
          </article>

          <article class="fde-card coord-card" id="coord"></article>
        </section>

        <!-- VIEW 4: 操作日志 (Ledger) -->
        <section class="view-panel" data-view="ledger" aria-labelledby="ledgerHeading" hidden>
          <div class="page-head">
            <div class="page-head-text">
              <h2 class="page-h2" id="ledgerHeading">操作日志</h2>
              <p class="page-sub" id="ledgerSub">只读审计时间线 · 来源 .tower/ 任务文件</p>
            </div>
          </div>

          <div class="filter-bar">
            <div class="pill-tabs" id="logFilterTabs" role="tablist">
              <button type="button" class="pill-tab is-active" data-log-filter="all" id="lfAll">全部</button>
              <button type="button" class="pill-tab" data-log-filter="alert" id="lfAlert">异常与阻塞</button>
              <button type="button" class="pill-tab" data-log-filter="done" id="lfDone">验收完成</button>
            </div>
            <div class="search-box">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.35-4.35"/></svg>
              <input type="search" class="search-input" id="logSearch" placeholder="按事件、任务号、角色或备注筛选…" autocomplete="off">
            </div>
          </div>

          <article class="fde-card ledger-card">
            <div id="log"></div>
          </article>

          <details class="rules-details" id="rulesDetails">
            <summary id="rulesSummary">查看状态规则说明</summary>
            <div class="rules-card" id="rulesBody">
              <b>进行中</b>：成员正在执行任务，塔台会自动跟进，无需你干预。<br>
              <b>待总控</b>：已提交报告或打回重试中 —— 塔台会自行验收并收口，<b>不用你动手</b>。<br>
              <b>需要你</b>：仅当任务 <code>blocked</code>（卡住需要你拍板）或 <code>failed</code>（重试耗尽）时才会在工作台首屏提醒。<br>
              <b>已完成</b>：验收通过后计入统计复盘，不再占用当前队列。<br>
              <span>所有数据均来自本机 <code>.tower/</code> 任务文件，看板默认只读，仅在你主动发送指令或拍板回复时写入。</span>
            </div>
          </details>
        </section>

      </div>
    </main>

    <nav class="mobile-bottom-nav" style="grid-template-columns:repeat(6,1fr)" aria-label="Mobile navigation">
      <button type="button" class="mob-tab is-active" data-nav="overview">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>
        <span id="mobOverview">工作台</span>
        <span class="mob-dot" id="mobNeedsDot" hidden></span>
      </button>
      <button type="button" class="mob-tab" data-nav="roles">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/></svg>
        <span id="mobRoles">成员</span>
      </button>
      <button type="button" class="mob-tab" data-nav="analytics">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/></svg>
        <span id="mobAnalytics">复盘</span>
      </button>
      <button type="button" class="mob-tab" data-nav="ledger">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>
        <span id="mobLedger">日志</span>
      </button>
      <a class="mob-tab" href="/swarm" id="mobSwarmLink">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.59 13.51 6.83 3.98M15.41 6.51l-6.82 3.98"/></svg>
        <span id="mobSwarm">蜂群</span>
      </a>
      <a class="mob-tab" href="/modes" id="mobModesLink">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
        <span id="mobModes">模式</span>
      </a>
    </nav>
  </div>
</div>

<script>
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const $ = (id) => document.getElementById(id);
const L = __LABELS__;
const IS_EN = document.documentElement.lang === "en";

window.addEventListener("error", (event) => {
  const el = document.getElementById("term");
  if (el) el.textContent = "panel error: " + (event.message || event.error || "unknown");
});

const QS = new URLSearchParams(location.search);
const THEME = "tower-hq-theme-v2";
const SB_KEY = "tower-hq-sb-collapsed";
const VIEW_KEY = "tower-hq-view";
const VALID_VIEWS = ["overview", "roles", "analytics", "ledger"];

function applyTheme(choice) {
  const value = (choice === "dark" || choice === "light") ? choice : "light";
  document.documentElement.setAttribute("data-theme", value);
  const mc = document.querySelector('meta[name="color-scheme"]');
  if (mc) mc.content = value;
  document.querySelectorAll("[data-theme-choice]").forEach((b) =>
    b.classList.toggle("on", b.dataset.themeChoice === value));
}

applyTheme(QS.get("theme") || (function () { try { return localStorage.getItem(THEME); } catch (_) { return ""; } })() || "light");

document.querySelectorAll("[data-theme-choice]").forEach((b) => {
  b.onclick = () => {
    applyTheme(b.dataset.themeChoice);
    try { localStorage.setItem(THEME, b.dataset.themeChoice); } catch (_) {}
  };
});

window.addEventListener("storage", (event) => {
  if (event.key === THEME && event.newValue) applyTheme(event.newValue);
});

/* Sidebar collapse & mobile drawer */
const appShell = $("appShell");
try {
  if (localStorage.getItem(SB_KEY) === "1") appShell.classList.add("sb-collapsed");
} catch (_) {}

$("sidebarToggleBtn").onclick = () => {
  const collapsed = appShell.classList.toggle("sb-collapsed");
  try { localStorage.setItem(SB_KEY, collapsed ? "1" : "0"); } catch (_) {}
};

function setMobileMenu(open) {
  appShell.classList.toggle("mobile-open", !!open);
}
$("mobileMenuBtn").onclick = () => setMobileMenu(true);
$("mobileCloseBtn").onclick = () => setMobileMenu(false);
$("mobileBackdrop").onclick = () => setMobileMenu(false);

function applyStaticLang() {
  if (!IS_EN) return;
  $("sbBrandName").textContent = L.brand_name;
  $("sbWsLabel").textContent = L.ws_label;
  $("navGroupMain").textContent = L.nav_group_main;
  $("navGroupViews").textContent = L.nav_group_views;
  $("navOverview").textContent = L.view_overview;
  $("navRoles").textContent = L.view_roles;
  $("navAnalytics").textContent = L.view_analytics;
  $("navLedger").textContent = L.view_ledger;
  $("mobOverview").textContent = L.mob_overview;
  $("mobRoles").textContent = L.mob_roles;
  $("mobAnalytics").textContent = L.mob_analytics;
  $("mobLedger").textContent = L.mob_ledger;
  if ($("mobSwarm")) $("mobSwarm").textContent = L.mob_swarm;
  if ($("mobModes")) $("mobModes").textContent = L.mob_modes;
  $("swarmText").textContent = L.nav_swarm;
  $("modesText").textContent = L.nav_modes;
  $("live").textContent = L.service_ok;
  $("syncText").textContent = L.sync_5s;
  $("refreshBtn").title = L.refresh_now;
  const darkBtn = document.querySelector('[data-theme-choice="dark"]');
  const lightBtn = document.querySelector('[data-theme-choice="light"]');
  if (darkBtn) darkBtn.textContent = L.theme_dark;
  if (lightBtn) lightBtn.textContent = L.theme_light;
  $("ovTitle").textContent = L.view_overview;
  $("ovSub").textContent = L.subtitle;
  $("ovJumpRoles").textContent = L.view_all_roles;
  $("heroQuestion").textContent = L.hero_question;
  $("heroTag").textContent = L.now_tag;
  $("kpiNeedsLbl").textContent = L.kpi_needs_lbl;
  $("kpiNeedsSub").textContent = L.kpi_needs_sub;
  $("kpiWorkLbl").textContent = L.kpi_work_lbl;
  $("kpiWorkSub").textContent = L.kpi_work_sub;
  $("kpiDoneLbl").textContent = L.kpi_done_lbl;
  $("askTitle").textContent = L.ask_title;
  $("askHint").textContent = L.ask_hint;
  $("asktext").placeholder = L.ask_placeholder;
  $("askbtn").textContent = L.ask_send;
  $("activeWorkTitle").textContent = L.active_work_title;
  $("activeWorkSub").textContent = L.active_work_sub;
  $("activeJumpRoles").textContent = L.manage_team;
  $("botsHeading").textContent = L.bots_heading;
  $("botsSub").textContent = L.bots_sub;
  $("roleSearch").placeholder = L.role_search_ph;
  $("analyticsHeading").textContent = L.view_analytics;
  $("analyticsSub").textContent = L.analytics_sub;
  $("projectsHeading").textContent = L.projects_hdr;
  $("projectsHint").textContent = L.projects_hint;
  $("thProject").textContent = L.th_project;
  $("thBots").textContent = L.th_bots;
  $("thOpen").textContent = L.th_open;
  $("thNeeds").textContent = L.th_needs;
  $("thLate").textContent = L.th_late;
  $("thAccepted").textContent = L.th_accepted;
  $("ledgerHeading").textContent = L.ledger_heading;
  $("ledgerSub").textContent = L.ledger_sub;
  $("lfAll").textContent = L.filter_all;
  $("lfAlert").textContent = L.filter_alert;
  $("lfDone").textContent = L.filter_done;
  $("logSearch").placeholder = L.log_search_ph;
  $("rulesSummary").textContent = L.rules_summary;
  $("rulesBody").innerHTML = L.rules_html;
}
applyStaticLang();

const DEFAULT_PROJECT = "__PROJECT__";
function initialView() {
  const fromQs = (QS.get("view") || "").toLowerCase();
  if (VALID_VIEWS.includes(fromQs)) return fromQs;
  const fromHash = (location.hash || "").replace(/^#/, "").toLowerCase();
  if (VALID_VIEWS.includes(fromHash)) return fromHash;
  try {
    const saved = sessionStorage.getItem(VIEW_KEY) || "";
    if (VALID_VIEWS.includes(saved)) return saved;
  } catch (_) {}
  return "overview";
}

let state = {
  view: initialView(),
  project: QS.get("project") || DEFAULT_PROJECT,
  projects: [],
  overview: null,
  snapshot: null,
  stats: null,
  instance: "",
  roleFilter: "all",
  roleQuery: "",
  logFilter: "all",
  logQuery: "",
};
const openRoles = new Set();
const replyDrafts = new Map();
const projectCache = new Map();
let loadSeq = 0;
let activeController = null;

function viewDisplayName(v) {
  if (v === "roles") return L.view_roles;
  if (v === "analytics") return L.view_analytics;
  if (v === "ledger") return L.view_ledger;
  return L.view_overview;
}

function setView(view, opts) {
  const next = VALID_VIEWS.includes(view) ? view : "overview";
  state.view = next;
  try { sessionStorage.setItem(VIEW_KEY, next); } catch (_) {}
  if (!opts || opts.updateHash !== false) {
    try {
      const targetUrl = location.pathname + location.search + "#" + next;
      if (location.hash !== "#" + next) history.replaceState(null, "", targetUrl);
    } catch (_) {}
  }
  document.querySelectorAll("[data-view]").forEach((sec) => {
    sec.hidden = sec.dataset.view !== next;
  });
  document.querySelectorAll("[data-nav]").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.nav === next);
  });
  $("viewTitle").textContent = viewDisplayName(next);
  setMobileMenu(false);
  if (!opts || opts.scrollTop !== false) {
    const sc = $("mainScroll");
    if (sc) sc.scrollTop = 0;
  }
}

document.querySelectorAll("[data-nav]").forEach((btn) => {
  btn.onclick = () => setView(btn.dataset.nav);
});

window.addEventListener("hashchange", () => {
  const h = (location.hash || "").replace(/^#/, "").toLowerCase();
  if (VALID_VIEWS.includes(h) && h !== state.view) setView(h, { updateHash: false });
});

setView(state.view, { updateHash: false, scrollTop: false });

$("ovJumpRoles").onclick = () => setView("roles");
$("activeJumpRoles").onclick = () => setView("roles");
$("kpiNeedsCell").onclick = () => {
  const el = $("heroDecision");
  if (el) el.scrollIntoView({ behavior: "smooth", block: "nearest" });
};
$("kpiWorkCell").onclick = () => {
  state.roleFilter = "working";
  syncRoleFilterTabs();
  setView("roles");
  drawBots();
};
$("kpiDoneCell").onclick = () => setView("analytics");
$("refreshBtn").onclick = () => load();

function applyAllOverview(overview) {
  const t = overview?.totals || {};
  state.snapshot = {
    counts: { attention: t.needs_you || 0, in_flight: t.working || 0,
              total: t.tasks || 0, progress: t.working || 0 },
    attention: [], triage: [], in_flight: [], roles: [], recent: [],
  };
  state.stats = null;
  const clk = $("clock");
  if (clk && overview?.generated_at) clk.textContent = overview.generated_at.slice(11);
}

function switchProject(name) {
  if (!name || name === state.project) return;
  state.project = name;
  if (name === "__all__") {
    if (state.overview) {
      applyAllOverview(state.overview);
      renderAll();
    } else {
      drawHeader();
      drawProjectSelectors();
      syncCrossPageLinks();
    }
  } else if (projectCache.has(name)) {
    const cached = projectCache.get(name);
    state.snapshot = cached.snap;
    state.stats = cached.stats;
    renderAll();
  } else {
    state.snapshot = { counts: {}, attention: [], triage: [], in_flight: [], roles: [], recent: [] };
    state.stats = null;
    renderAll();
  }
  load();
}

$("sidebarProject").onchange = (e) => switchProject(e.target.value);
$("topbarProject").onchange = (e) => switchProject(e.target.value);

function syncRoleFilterTabs() {
  document.querySelectorAll("[data-role-filter]").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.roleFilter === state.roleFilter);
  });
}
document.querySelectorAll("[data-role-filter]").forEach((b) => {
  b.onclick = () => {
    state.roleFilter = b.dataset.roleFilter;
    syncRoleFilterTabs();
    drawBots();
  };
});
$("roleSearch").oninput = (e) => {
  state.roleQuery = (e.target.value || "").trim().toLowerCase();
  drawBots();
};

document.querySelectorAll("[data-log-filter]").forEach((b) => {
  b.onclick = () => {
    state.logFilter = b.dataset.logFilter;
    document.querySelectorAll("[data-log-filter]").forEach((x) =>
      x.classList.toggle("is-active", x.dataset.logFilter === state.logFilter));
    drawLog();
  };
});
$("logSearch").oninput = (e) => {
  state.logQuery = (e.target.value || "").trim().toLowerCase();
  drawLog();
};

$("askform").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("asktext").value.trim();
  if (!text) return;
  $("askbtn").disabled = true;
  $("askmsg").textContent = L.asking;
  const q = (state.project && state.project !== "__all__")
    ? "?project=" + encodeURIComponent(state.project) : "";
  try {
    const r = await fetch("/api/ask" + q, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({text}),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
    $("askmsg").textContent = `→ ${data.role} · ${data.task}`;
    $("asktext").value = "";
    load();
  } catch (err) {
    $("askmsg").textContent = L.ask_failed + (err.message || err);
  } finally {
    $("askbtn").disabled = false;
  }
};

const TEAM_COLOURS = ["#52525b", "#059669", "#2563eb", "#7c3aed", "#d97706", "#0891b2", "#dc2626", "#4f46e5"];

function bot(stateName, colour, size) {
  const cls = stateName === "working" ? "st-working" : stateName === "failed" ? "st-failed" : "st-ok";
  const eye = stateName === "failed"
    ? `<path class="xeye" d="M15 19l5 5M20 19l-5 5M29 19l5 5M34 19l-5 5"/>`
    : `<g><rect class="e" x="15" y="17" width="5" height="9" rx="2.5"/>
       <rect class="e" x="28" y="17" width="5" height="9" rx="2.5"/></g>`;
  return `<svg class="bot ${cls}" width="${size}" height="${size}" viewBox="0 0 48 48" style="--c:${colour}" aria-hidden="true">
    <g><line class="ant-l" x1="24" y1="10" x2="24" y2="5"/><circle class="ant" cx="24" cy="4" r="2.8"/>
    <rect class="face" x="7" y="10" width="34" height="31" rx="10"/>
    ${eye}
    <circle class="cheek" cx="13" cy="32" r="2.6"/><circle class="cheek" cx="35" cy="32" r="2.6"/></g></svg>`;
}

async function checkInstance() {
  try {
    const h = await (await fetch("/api/health", { cache: "no-store" })).json();
    if (state.instance && h.instance && h.instance !== state.instance) location.reload();
    state.instance = h.instance || state.instance;
  } catch (err) {
    // mid-restart: next tick picks the new instance up
  }
}

function drawProjectSelectors() {
  const totals = state.overview?.totals || {};
  const opts = [
    `<option value="__all__" data-p="__all__">${esc(L.all)} (${totals.projects ?? state.projects.length})</option>`,
    ...state.projects.map((p) => {
      const alert = p.needs_you > 0 ? ` · !${p.needs_you}` : "";
      return `<option value="${esc(p.name)}">${esc(p.name)}${alert}</option>`;
    }),
  ].join("");
  ["sidebarProject", "topbarProject"].forEach((id) => {
    const sel = $(id);
    if (!sel) return;
    if (sel.innerHTML !== opts) sel.innerHTML = opts;
    sel.value = state.project;
  });
}

function drawHeader() {
  const selected = state.projects.find((p) => p.name === state.project);
  const title = state.project === "__all__" ? L.all : (selected?.name || state.project || "");
  if (title) {
    $("title").textContent = title;
    $("sbBrandSub").textContent = title;
    $("mark").textContent = (title.trim().slice(0, 1) || "T").toUpperCase();
    document.title = title + (IS_EN ? " — Control Tower HQ" : " — 控制塔 HQ");
  }
  const t = state.overview?.totals || {};
  const snap = state.snapshot?.counts || {};
  const all = state.project === "__all__";
  const needs = all ? (t.needs_you ?? 0) : (snap.attention ?? 0);
  const roles = state.snapshot?.roles || [];
  const workingCount = all
    ? (t.working ?? 0)
    : roles.filter((r) => r.doing === "working").length;
  const totalRoles = all ? (t.bots ?? 0) : roles.length;

  const ovBadge = $("navOverviewBadge");
  if (ovBadge) {
    ovBadge.hidden = needs <= 0;
    ovBadge.textContent = String(needs);
  }
  const mobDot = $("mobNeedsDot");
  if (mobDot) mobDot.hidden = needs <= 0;

  const rolesBadge = $("navRolesBadge");
  if (rolesBadge) {
    rolesBadge.textContent = workingCount > 0 ? `${workingCount}/${totalRoles}` : String(totalRoles);
  }
}

function drawTeams() {
  const active = state.project;
  const totals = state.overview?.totals || {};
  const numCell = (v, alert) => `<td class="num tnum ${alert && v > 0 ? "proj-num-alert" : ""}">${v}</td>`;
  const row = (key, colour, label, bots, open, needs, late, accepted, pressed) =>
    `<tr data-p="${esc(key)}"${pressed ? ' aria-selected="true"' : ""}>
      <td><span class="proj-cell"><i class="proj-dot" style="background:${esc(colour)}"></i><span>${label}</span></span></td>
      ${numCell(bots, false)}${numCell(open, false)}${numCell(needs, true)}${numCell(late, true)}${numCell(accepted, false)}</tr>`;
  const rows = state.projects.map((p, i) => row(
    p.name,
    p.color || TEAM_COLOURS[i % TEAM_COLOURS.length],
    p.ok ? esc(p.name) : `${esc(p.name)} <small>(${esc(L.broken)})</small>`,
    p.bots ?? 0, p.open ?? 0, p.needs_you || 0, p.overdue || 0, p.accepted ?? 0,
    p.name === active
  ));
  const allRow = row(
    "__all__", "#71717a", `${esc(L.all)} (${totals.projects ?? 0})`,
    totals.bots ?? 0, totals.open ?? 0, totals.needs_you ?? 0, totals.overdue ?? 0, totals.accepted ?? 0,
    active === "__all__"
  );
  $("teams").innerHTML = allRow + rows.join("");
  $("teams").querySelectorAll("[data-p]").forEach((el) => {
    el.onclick = () => switchProject(el.dataset.p);
  });
}

function nextLine(next) {
  if (!next || !next.due) return "";
  const due = String(next.due);
  const label = (typeof L !== "undefined" && L.next_due) ? L.next_due : "下一次到期";
  return `<div class="countdown"><span>${esc(label)}</span><b>${esc(parseDue(due) ? countdownTo(due) : due)}</b></div>`;
}

function drawCoord() {
  const next = nextDue();
  const dueWrap = $("ovDueWrap");
  if (dueWrap) dueWrap.innerHTML = state.project === "__all__" ? "" : `${nextLine(next)}`;

  const coord = $("coord");
  if (!coord) return;
  if (state.project === "__all__") {
    const t = state.overview?.totals || {};
    coord.innerHTML = `
      <div class="coord-left">
        <span class="logochip big">${esc((L.all || "A").slice(0, 1).toUpperCase())}</span>
        <div>
          <div class="coord-nm">${esc(L.all)} · ${t.projects ?? 0} ${esc(L.projects)}</div>
          <div class="coord-meta">${esc(L.bots)} ${t.bots ?? 0} · ${esc(L.open)} ${t.open ?? 0} · ${esc(L.accepted)} ${t.accepted ?? 0}</div>
        </div>
      </div>
      <div class="countdown"><span>${esc(L.overdue)}</span><b>${t.overdue ?? 0}</b></div>`;
    return;
  }
  const proj = state.projects.find((p) => p.name === state.project);
  coord.innerHTML = `
    <div class="coord-left">
      <span class="logochip big">${esc((state.project || "—").trim().slice(0, 1).toUpperCase())}</span>
      <div>
        <div class="coord-nm">${esc(state.project || "—")}</div>
        <div class="coord-meta">${esc(L.coordinator_meta.replace("{n}", String(proj?.bots ?? 0)))}</div>
        ${proj?.path ? `<div class="coord-path">${esc(proj.path)}</div>` : ""}
      </div>
    </div>
    ${nextLine(next)}`;
}

function parseDue(text) {
  if (!text) return null;
  const m = String(text).match(/(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})/);
  if (!m) return null;
  return new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
}

function countdownTo(due) {
  const d = parseDue(due);
  if (!d) return "—";
  let s = Math.round((d - Date.now()) / 1000);
  const late = s < 0;
  s = Math.abs(s);
  const h = Math.floor(s / 3600), mi = Math.floor((s % 3600) / 60), se = s % 60;
  const text = `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}:${String(se).padStart(2, "0")}`;
  const lateLabel = (typeof L !== "undefined" && L.overdue) ? L.overdue : "逾期";
  return late ? `${lateLabel} ${text}` : text;
}

function allTasks() {
  const s = state.snapshot || {};
  return [...(s.attention || []), ...(s.in_flight || []), ...(s.triage || [])];
}

function nextDue() {
  return allTasks()
    .filter((t) => t.due && !String(t.due).startsWith("overdue"))
    .sort((a, b) => String(a.due).localeCompare(String(b.due)))[0];
}

function tasksFor(role) {
  return allTasks().filter((t) => t.role === role);
}

async function runDecisionAction(action, taskId, note, feedbackEl, btnEl) {
  if (btnEl) btnEl.disabled = true;
  if (feedbackEl) {
    feedbackEl.classList.remove("is-err");
    feedbackEl.textContent = L.submitting;
  }
  const q = (state.project && state.project !== "__all__")
    ? "?project=" + encodeURIComponent(state.project) : "";
  try {
    const r = await fetch("/api/actions" + q, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ action, task: taskId, note: note || "" }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
    replyDrafts.delete(taskId);
    if (feedbackEl) feedbackEl.textContent = L.action_done + (data.outcome || "ok");
    load();
  } catch (err) {
    if (feedbackEl) {
      feedbackEl.classList.add("is-err");
      feedbackEl.textContent = L.action_failed + (err.message || err);
    }
  } finally {
    if (btnEl) btnEl.disabled = false;
  }
}

function drawOverview() {
  const all = state.project === "__all__";
  const t = state.overview?.totals || {};
  const s = state.snapshot || {};
  const attention = s.attention || [];
  const triage = s.triage || [];
  const inFlight = s.in_flight || [];
  const roles = s.roles || [];

  const needsCount = all ? (t.needs_you ?? 0) : attention.length;
  const workingCount = all
    ? (t.working ?? 0)
    : Math.max(inFlight.length, roles.filter((r) => r.doing === "working").length);
  const acceptedCount = all ? (t.accepted ?? 0) : (state.stats?.totals?.accepted ?? 0);
  const verifiedRate = (!all && state.stats?.rates?.verified != null)
    ? Math.round(state.stats.rates.verified * 100) + "%" : "—";

  /* 3 KPI strip */
  $("kpiNeedsVal").textContent = String(needsCount);
  $("kpiNeedsCell").classList.toggle("is-alert", needsCount > 0);
  $("kpiNeedsDot").className = "status-dot " + (needsCount > 0 ? "err" : "ok");

  $("kpiWorkVal").textContent = String(workingCount);
  $("kpiWorkDot").className = "status-dot " + (workingCount > 0 ? "work" : "idle");

  $("kpiDoneVal").textContent = String(acceptedCount);
  $("kpiDoneSub").textContent = all
    ? L.kpi_done_all_sub.replace("{n}", String(t.projects ?? state.projects.length))
    : L.kpi_done_rate_sub.replace("{r}", verifiedRate);

  /* Block 1: Hero Decision Card (skip re-render if boss is typing in a reply input) */
  const heroCard = $("heroDecision");
  const heroBadge = $("heroStatusBadge");
  const heroBody = $("heroBody");
  const focusedInsideHero = heroBody && heroBody.contains(document.activeElement);

  heroCard.classList.toggle("is-alert", needsCount > 0);
  if (needsCount > 0) {
    heroBadge.className = "fde-badge is-err";
    heroBadge.innerHTML = `<span class="status-dot err"></span><span>${esc(L.hero_badge_alert.replace("{n}", String(needsCount)))}</span>`;
  } else {
    heroBadge.className = "fde-badge is-ok";
    heroBadge.innerHTML = `<span class="status-dot ok"></span><span>${esc(L.hero_badge_ok)}</span>`;
  }

  if (!focusedInsideHero) {
    if (all) {
      const alertProjects = state.projects.filter((p) => (p.needs_you || 0) > 0 || (p.overdue || 0) > 0);
      if (!alertProjects.length) {
        heroBody.innerHTML = `
          <div class="hero-calm">
            <span class="hero-calm-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>
            </span>
            <div class="hero-calm-copy">
              <div class="hero-calm-title">${esc(L.hero_calm_title)}</div>
              <div class="hero-calm-sub">${esc(L.hero_calm_all_sub.replace("{n}", String(t.projects ?? state.projects.length)))}</div>
            </div>
          </div>`;
      } else {
        heroBody.innerHTML = `<div class="decision-list">` + alertProjects.map((p) => `
          <div class="decision-item">
            <div class="decision-meta">
              <span class="proj-dot" style="background:${esc(p.color || "#71717a")}"></span>
              <span class="decision-role">${esc(p.name)}</span>
              ${p.needs_you ? `<span class="fde-badge is-err"><span class="status-dot err"></span>${esc(L.needs_you)} ${p.needs_you}</span>` : ""}
              ${p.overdue ? `<span class="fde-badge is-warn"><span class="status-dot warn"></span>${esc(L.overdue)} ${p.overdue}</span>` : ""}
              <button type="button" class="btn-outline btn-sm" style="margin-left:auto" data-focus-proj="${esc(p.name)}">${esc(L.enter_project)}</button>
            </div>
          </div>`).join("") + `</div>`;
        heroBody.querySelectorAll("[data-focus-proj]").forEach((btn) => {
          btn.onclick = () => switchProject(btn.dataset.focusProj);
        });
      }
    } else if (!attention.length) {
      const triageNote = triage.length > 0
        ? `<div class="hero-triage-note"><span class="status-dot warn"></span><span>${esc(L.triage_auto_note.replace("{n}", String(triage.length)))}</span></div>`
        : "";
      heroBody.innerHTML = `
        <div class="hero-calm">
          <span class="hero-calm-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>
          </span>
          <div class="hero-calm-copy">
            <div class="hero-calm-title">${esc(L.hero_calm_title)}</div>
            <div class="hero-calm-sub">${esc(L.hero_calm_sub)}</div>
          </div>
        </div>${triageNote}`;
    } else {
      heroBody.innerHTML = `<div class="decision-list">` + attention.map((item) => {
        const draft = replyDrafts.get(item.id) || "";
        return `<div class="decision-item" data-dec-id="${esc(item.id)}">
          <div class="decision-meta">
            <span class="decision-role">${esc(item.role)}</span>
            <span class="decision-id">${esc(item.id)}</span>
            <span class="fde-badge is-err"><span class="status-dot err"></span>${esc(item.state || item.status)}</span>
            <span class="mono-meta">${esc(item.age)} ${esc(L.ago)}</span>
          </div>
          <div class="decision-brief">${esc(item.brief)}</div>
          ${item.question ? `<div class="decision-question">→ ${esc(item.question)}</div>` : ""}
          <div class="decision-actions">
            <input type="text" class="decision-input" data-reply-input="${esc(item.id)}" value="${esc(draft)}" placeholder="${esc(L.reply_ph)}">
            <button type="button" class="btn-primary btn-sm" data-act="reply" data-task="${esc(item.id)}">${esc(L.btn_reply)}</button>
            <button type="button" class="btn-outline btn-sm" data-act="skip" data-task="${esc(item.id)}">${esc(L.btn_skip)}</button>
          </div>
          <div class="decision-feedback" data-fb="${esc(item.id)}"></div>
        </div>`;
      }).join("") + `</div>`;

      heroBody.querySelectorAll("[data-reply-input]").forEach((inp) => {
        inp.oninput = () => replyDrafts.set(inp.dataset.replyInput, inp.value);
      });
      heroBody.querySelectorAll("[data-act]").forEach((btn) => {
        btn.onclick = () => {
          const tid = btn.dataset.task;
          const act = btn.dataset.act;
          const inp = heroBody.querySelector(`[data-reply-input="${CSS.escape(tid)}"]`);
          const fb = heroBody.querySelector(`[data-fb="${CSS.escape(tid)}"]`);
          const note = inp ? inp.value.trim() : "";
          if (act === "reply" && !note) {
            if (fb) { fb.classList.add("is-err"); fb.textContent = L.reply_empty; }
            if (inp) inp.focus();
            return;
          }
          runDecisionAction(act, tid, note, fb, btn);
        };
      });
    }
  }

  /* Block 4: Active Work Only (NEVER dump idle bots on Overview!) */
  const activeEl = $("activeWorkList");
  if (all) {
    if (!state.projects.length) {
      activeEl.innerHTML = `<div class="quiet-card"><div class="quiet-copy"><span class="status-dot idle"></span><span>${esc(L.no_projects)}</span></div></div>`;
      return;
    }
    activeEl.innerHTML = `<div class="active-list">` + state.projects.map((p, i) => {
      const col = p.color || TEAM_COLOURS[i % TEAM_COLOURS.length];
      return `<div class="active-row clickable" data-ov-proj="${esc(p.name)}">
        <span class="proj-dot" style="background:${esc(col)}"></span>
        <div class="active-row-info">
          <div class="active-row-top">
            <span class="active-row-name">${esc(p.name)}</span>
            <span class="mono-meta">${p.bots ?? 0} ${esc(L.bots)}</span>
          </div>
          <div class="active-row-brief">${p.ok ? esc(p.path || "") : esc(p.error || L.broken)}</div>
        </div>
        <div class="active-row-tail">
          ${p.needs_you ? `<span class="fde-badge is-err"><span class="status-dot err"></span>${esc(L.needs_you)} ${p.needs_you}</span>` : ""}
          <span class="fde-badge is-muted">${esc(L.open)} ${p.open ?? 0}</span>
        </div>
      </div>`;
    }).join("") + `</div>`;
    activeEl.querySelectorAll("[data-ov-proj]").forEach((row) => {
      row.onclick = () => switchProject(row.dataset.ovProj);
    });
    return;
  }

  const activeRoles = roles.filter((r) => r.doing === "working" || r.doing === "waiting" || tasksFor(r.name).length > 0);
  if (!activeRoles.length) {
    activeEl.innerHTML = `
      <div class="quiet-card">
        <div class="quiet-copy">
          <span class="status-dot ok" aria-hidden="true"></span>
          <span>${esc(L.all_idle_summary.replace("{n}", String(roles.length)))}</span>
        </div>
        <button type="button" class="btn-outline btn-sm" id="quietJumpBtn">${esc(L.view_team_n.replace("{n}", String(roles.length)))}</button>
      </div>`;
    const jb = $("quietJumpBtn");
    if (jb) jb.onclick = () => setView("roles");
    return;
  }

  activeEl.innerHTML = `<div class="active-list">` + activeRoles.map((r, i) => {
    const mine = tasksFor(r.name);
    const topTask = mine[0];
    const isWorking = r.doing === "working";
    const badgeCls = isWorking ? "fde-badge" : "fde-badge is-warn";
    const dotCls = isWorking ? "status-dot work" : "status-dot warn";
    const stateLabel = isWorking ? L.state_working : L.state_waiting;
    return `<div class="active-row clickable" data-ov-role="${esc(r.name)}">
      ${bot(isWorking ? "working" : "ok", TEAM_COLOURS[i % TEAM_COLOURS.length], 28)}
      <div class="active-row-info">
        <div class="active-row-top">
          <span class="active-row-name">${esc(r.name)}</span>
          ${topTask ? `<span class="mono-meta">${esc(topTask.id)}</span>` : ""}
        </div>
        <div class="active-row-brief">${esc(topTask?.brief || r.brief || r.description || "")}</div>
      </div>
      <div class="active-row-tail">
        <span class="${badgeCls}"><span class="${dotCls}"></span>${esc(stateLabel)}</span>
        ${topTask?.age ? `<span class="mono-meta">${esc(topTask.age)}</span>` : ""}
      </div>
    </div>`;
  }).join("") + `</div>`;
  activeEl.querySelectorAll("[data-ov-role]").forEach((row) => {
    row.onclick = () => {
      openRoles.add(row.dataset.ovRole);
      setView("roles");
      drawBots();
    };
  });
}

function drawAllProjects() {
  const projects = state.projects || [];
  $("rfAll").textContent = `${L.filter_all} (${projects.length})`;
  $("rfWorking").textContent = L.filter_working;
  $("rfIdle").textContent = L.filter_idle;

  const q = state.roleQuery;
  const filtered = projects.filter((p) => {
    if (state.roleFilter === "working" && !p.working) return false;
    if (state.roleFilter === "idle" && p.working) return false;
    if (q && !(p.name || "").toLowerCase().includes(q) && !(p.path || "").toLowerCase().includes(q)) return false;
    return true;
  });

  $("bots").innerHTML = filtered.map((p, i) => {
    const colour = p.color || TEAM_COLOURS[i % TEAM_COLOURS.length];
    return `<div class="botrow" data-jump="${esc(p.name)}">
      <div class="head">
        ${bot(p.working ? "working" : "ok", colour, 32)}
        <div class="info">
          <div class="top">
            <span class="who">${esc(p.name)}</span>
            <span class="id">${p.bots} ${esc(L.bots)}</span>
          </div>
          <div class="what">${p.ok ? esc(p.path) : esc(p.error)}</div>
        </div>
        <div class="tail">
          ${p.needs_you ? `<span class="fde-badge is-err"><span class="status-dot err"></span>${esc(L.needs)} ${p.needs_you}</span>` : ""}
          <span class="fde-badge is-muted">${p.ok ? `${p.accepted ?? 0} ${esc(L.accepted)}` : esc(L.broken)}</span>
        </div>
      </div>
    </div>`;
  }).join("") || `<div class="empty-state">${esc(L.no_projects)}</div>`;

  $("bots").querySelectorAll("[data-jump]").forEach((row) => {
    row.querySelector(".head").onclick = () => switchProject(row.dataset.jump);
  });
}

function drawBots() {
  if (state.project === "__all__") { drawAllProjects(); return; }
  const s = state.snapshot || {};
  const roles = s.roles || [];
  const workingN = roles.filter((r) => r.doing === "working" || r.doing === "waiting").length;
  const idleN = roles.length - workingN;
  $("rfAll").textContent = `${L.filter_all} (${roles.length})`;
  $("rfWorking").textContent = `${L.filter_working} (${workingN})`;
  $("rfIdle").textContent = `${L.filter_idle} (${idleN})`;

  const q = state.roleQuery;
  const filtered = roles.filter((r) => {
    const active = r.doing === "working" || r.doing === "waiting";
    if (state.roleFilter === "working" && !active) return false;
    if (state.roleFilter === "idle" && active) return false;
    if (q) {
      const hay = `${r.name || ""} ${r.description || ""} ${r.adapter || ""} ${r.brief || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  $("bots").innerHTML = filtered.map((r, i) => {
    const colour = TEAM_COLOURS[i % TEAM_COLOURS.length];
    const mine = tasksFor(r.name);
    const doing = mine[0];
    const working = r.doing === "working";
    const waiting = r.doing === "waiting";
    const isOpen = openRoles.has(r.name) ? " open" : "";
    const statusCls = working ? "fde-badge" : waiting ? "fde-badge is-warn" : "fde-badge is-muted";
    const dotCls = working ? "status-dot work" : waiting ? "status-dot warn" : "status-dot idle";
    const statusText = working ? L.state_working : waiting ? L.state_waiting : L.state_idle;
    const descLine = doing ? doing.brief : (r.description || L.all_quiet);
    const tasks = mine.length
      ? mine.map((t) => {
          const st = t.state || t.status || "";
          const err = st === "blocked" || st === "failed";
          return `<div class="taskline">
            <div class="t1">
              <span class="id">${esc(t.id)}</span>
              <span class="fde-badge ${err ? "is-err" : "is-muted"}">${esc(st)}</span>
              ${t.overdue ? `<span class="fde-badge is-warn">${esc(L.overdue)}</span>` : ""}
              <span class="id">${esc(t.age)} ${esc(L.ago)}</span>
            </div>
            <div class="brief">${esc(t.brief)}</div>
          </div>`;
        }).join("")
      : `<div class="empty-state" style="padding:10px 4px">${esc(L.no_open_tasks)}</div>`;

    return `<div class="botrow" data-role="${esc(r.name)}"${isOpen}>
      <div class="head">
        ${bot(working ? "working" : "ok", colour, 30)}
        <div class="info">
          <div class="top">
            <span class="who">${esc(r.name)}</span>
            ${r.adapter ? `<span class="id">${esc(r.adapter)}</span>` : ""}
          </div>
          <div class="what" title="${esc(descLine)}">${esc(descLine)}</div>
        </div>
        <div class="tail">
          <span class="${statusCls}"><span class="${dotCls}"></span>${esc(statusText)}</span>
          <span class="task-cnt">${mine.length}</span>
          <span class="chev" aria-hidden="true">▾</span>
        </div>
      </div>
      <div class="body">${tasks}</div>
    </div>`;
  }).join("") || `<div class="empty-state">${esc(q || state.roleFilter !== "all" ? L.no_match_roles : L.no_roles)}</div>`;

  $("bots").querySelectorAll(".botrow").forEach((row) => {
    row.querySelector(".head").onclick = () => {
      const role = row.dataset.role;
      const nowOpen = row.toggleAttribute("open");
      if (nowOpen) openRoles.add(role); else openRoles.delete(role);
    };
  });
}

function dur(seconds) {
  if (seconds == null) return "—";
  if (seconds < 60) return Math.round(seconds) + "s";
  if (seconds < 3600) return Math.floor(seconds / 60) + "m";
  if (seconds < 86400) return Math.floor(seconds / 3600) + "h";
  return Math.floor(seconds / 86400) + "d";
}

function drawBusiness() {
  const tile = (value, label) => `<div class="metric-tile"><span>${esc(label)}</span><b class="tnum">${esc(value)}</b></div>`;
  if (state.project === "__all__") {
    const t = state.overview?.totals || {};
    $("business").innerHTML = [
      tile(t.projects ?? 0, L.teams),
      tile(t.bots ?? 0, L.bots),
      tile(t.tasks ?? 0, L.tasks),
      tile(t.accepted ?? 0, L.accepted),
      tile(t.open ?? 0, L.open),
      tile(t.needs_you ?? 0, L.needs_you),
    ].join("");
    return;
  }
  const b = state.stats || {};
  const verified = b.rates?.verified == null ? "—" : Math.round(b.rates.verified * 100) + "%";
  $("business").innerHTML = [
    tile(verified, L.verified),
    tile(dur(b.lead_time?.p50_s), L.lead_p50),
    tile(dur(b.lead_time?.p90_s), L.lead_p90),
    tile(b.totals?.accepted ?? 0, L.accepted),
    tile(b.collaboration?.messages ?? 0, L.messages),
    tile(b.collaboration?.huddles ?? 0, L.huddles),
  ].join("");
}

function drawLog() {
  const recent = state.snapshot?.recent || [];
  const q = state.logQuery;
  const filtered = recent.filter((e) => {
    const ev = (e.event || "").toLowerCase();
    if (state.logFilter === "alert" && !/(fail|block|error|overdue|reject|rework)/.test(ev)) return false;
    if (state.logFilter === "done" && !/(accept|approv|done|verif|resolv)/.test(ev)) return false;
    if (q) {
      const hay = `${e.event || ""} ${e.task || ""} ${e.role || ""} ${e.note || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  $("log").innerHTML = filtered.map((e) => {
    const ev = e.event || "";
    const evLow = ev.toLowerCase();
    const cls = /(fail|block|error|overdue)/.test(evLow) ? "is-err" : /(accept|approv|resolv)/.test(evLow) ? "is-ok" : "";
    return `<div class="logrow">
      <span class="lt">${esc((e.ts || "").replace("T", " ").slice(11, 19) || "—")}</span>
      <span class="lev ${cls}">${esc(ev)}</span>
      <span class="ltask">${esc(e.task || "—")}</span>
      <span class="lrole">${esc(e.role || "—")}</span>
      <span class="lnote" title="${esc(e.note || "")}">${esc((e.note || "").slice(0, 120))}</span>
    </div>`;
  }).join("") || `<div class="empty-state">${esc(recent.length ? L.no_match_events : L.no_events)}</div>`;
}

function drawTerm() {
  const s = state.snapshot || {};
  const t = state.overview?.totals || {};
  const all = state.project === "__all__";
  const attention = all ? (t.needs_you ?? 0) : (s.attention || []).length;
  const flying = all ? (t.working ?? 0) : (s.in_flight || []).length;
  const el = $("term");
  if (el) el.textContent = `${attention} ${L.needs_you} · ${flying} ${L.in_flight}`;
  const liveDot = $("liveDot");
  if (liveDot) liveDot.className = "status-dot ok";
  $("live").textContent = L.service_ok;
}

function syncCrossPageLinks() {
  const langParam = QS.get("lang") || (IS_EN ? "en" : "zh");
  const projSuffix = (state.project && state.project !== "__all__")
    ? "&project=" + encodeURIComponent(state.project)
    : "";
  const swarmHref = "/swarm?lang=" + encodeURIComponent(langParam) + projSuffix;
  const modesHref = "/modes?lang=" + encodeURIComponent(langParam) + projSuffix;
  const swarmLink = $("swarmLink");
  if (swarmLink) swarmLink.href = swarmHref;
  const mobSwarmLink = $("mobSwarmLink");
  if (mobSwarmLink) mobSwarmLink.href = swarmHref;
  const modesLink = $("modesLink");
  if (modesLink) modesLink.href = modesHref;
  const mobModesLink = $("mobModesLink");
  if (mobModesLink) mobModesLink.href = modesHref;
}
syncCrossPageLinks();

function renderAll() {
  drawProjectSelectors();
  drawHeader();
  drawOverview();
  drawTeams();
  drawCoord();
  drawBots();
  drawBusiness();
  drawLog();
  drawTerm();
  syncCrossPageLinks();
}

async function load() {
  const seq = ++loadSeq;
  if (activeController) activeController.abort();
  activeController = new AbortController();
  const signal = activeController.signal;
  checkInstance();

  const isAbort = (err) => signal.aborted || (err && err.name === "AbortError");
  const targetProject = state.project;
  const overviewP = fetch("/api/projects", { cache: "no-store", signal }).then((r) => r.json());
  overviewP.catch(() => {});

  const fetchProjectData = async (projName) => {
    const q = projName ? "?project=" + encodeURIComponent(projName) : "";
    const p1 = fetch("/api/snapshot" + q, { cache: "no-store", signal }).then((r) => r.json());
    const p2 = fetch("/api/stats" + q, { cache: "no-store", signal }).then((r) => r.json());
    p1.catch(() => {});
    p2.catch(() => {});
    const [snap, stats] = await Promise.all([p1, p2]);
    if (seq !== loadSeq || signal.aborted) return;
    state.snapshot = snap;
    state.stats = stats;
    if (projName) projectCache.set(projName, { snap, stats });
    const clk = $("clock");
    if (clk) clk.textContent = (snap.generated_at || "").slice(11);
    renderAll();
  };

  try {
    if (targetProject && targetProject !== "__all__") {
      // Fetch fast snapshot+stats (~140ms) in parallel with slower /api/projects (~1.8s)
      const fastP = fetchProjectData(targetProject);
      fastP.catch(() => {});
      const overview = await overviewP;
      if (seq !== loadSeq || signal.aborted) return;
      state.overview = overview;
      state.projects = overview.projects || [];
      if (!state.projects.some((p) => p.name === state.project)) {
        state.project = overview.active || state.projects[0]?.name || "__all__";
        if (state.project === "__all__") {
          applyAllOverview(overview);
          renderAll();
          return;
        }
        await fetchProjectData(state.project);
        return;
      }
      await fastP;
      if (seq !== loadSeq || signal.aborted) return;
      renderAll();
    } else {
      const overview = await overviewP;
      if (seq !== loadSeq || signal.aborted) return;
      state.overview = overview;
      state.projects = overview.projects || [];
      if (!state.project) {
        state.project = overview.active || state.projects[0]?.name || "__all__";
      }
      if (state.project === "__all__") {
        applyAllOverview(overview);
        renderAll();
        return;
      }
      await fetchProjectData(state.project);
    }
  } catch (err) {
    if (isAbort(err)) return;
    const el = $("term");
    if (el) el.textContent = L.disconnected;
    const liveDot = $("liveDot");
    if (liveDot) liveDot.className = "status-dot err";
    $("live").textContent = L.service_down;
  }
}

load();
setInterval(() => { if (!document.hidden) load(); }, 5000);
setInterval(() => { if (!document.hidden) drawCoord(); }, 1000);
</script>
</body></html>
"""

ZH = {
    "loading…": "加载中…",
}

LABELS = {
    "en": {
        "brand_name": "Control Tower",
        "ws_label": "Project",
        "nav_group_main": "Workspace",
        "nav_group_views": "Views",
        "view_overview": "Overview",
        "view_roles": "Team",
        "view_analytics": "Analytics",
        "view_ledger": "Ledger",
        "mob_overview": "Home",
        "mob_roles": "Team",
        "mob_analytics": "Stats",
        "mob_ledger": "Logs",
        "mob_swarm": "Swarm",
        "mob_modes": "Modes",
        "nav_swarm": "Swarm",
        "nav_modes": "Modes Suite",
        "theme_dark": "Dark",
        "theme_light": "Light",
        "service_ok": "Online",
        "service_down": "Offline",
        "sync_5s": "5s live sync",
        "refresh_now": "Refresh now",
        "subtitle": "See in seconds what needs your decision and what the team is working on",
        "view_all_roles": "View all members →",
        "manage_team": "Manage team →",
        "hero_question": "Does anything need your decision?",
        "now_tag": "Needs you",
        "hero_badge_ok": "All clear",
        "hero_badge_alert": "{n} pending",
        "hero_calm_title": "Everything is on track — no action needed",
        "hero_calm_sub": "The tower advances and verifies tasks automatically. Only true blockers appear here.",
        "hero_calm_all_sub": "All {n} registered workspaces are running smoothly with no pending blockers.",
        "triage_auto_note": "{n} item(s) in tower verification queue — handled automatically.",
        "enter_project": "Open →",
        "reply_ph": "Type your decision or instruction…",
        "btn_reply": "Reply",
        "btn_skip": "Dismiss",
        "reply_empty": "Please enter a reply first.",
        "submitting": "Sending…",
        "action_done": "Done: ",
        "action_failed": "Failed: ",
        "ago": "ago",
        "kpi_needs_lbl": "Needs your decision",
        "kpi_needs_sub": "Blocked or failed tasks",
        "kpi_work_lbl": "Active now",
        "kpi_work_sub": "In flight · auto-managed",
        "kpi_done_lbl": "Accepted",
        "kpi_done_rate_sub": "Verified rate {r}",
        "kpi_done_all_sub": "Across {n} workspaces",
        "ask_title": "Delegate a task or ask the tower",
        "ask_hint": "Write in plain language — the coordinator routes it automatically",
        "ask_placeholder": "e.g. Who is stuck? Or check the homepage layout…",
        "ask_send": "Send",
        "asking": "Routing…",
        "ask_failed": "Failed: ",
        "active_work_title": "Who is working right now",
        "active_work_sub": "Active tasks only",
        "all_idle_summary": "All {n} team members are on standby and ready for new tasks.",
        "view_team_n": "View team ({n}) →",
        "bots_heading": "Team & Roles",
        "bots_sub": "Inspect member responsibilities and live task queues",
        "role_search_ph": "Search member name or role…",
        "filter_all": "All",
        "filter_working": "Active",
        "filter_idle": "Standby",
        "filter_alert": "Errors & Blocked",
        "filter_done": "Accepted",
        "no_match_roles": "No matching members found.",
        "no_open_tasks": "No active tasks in queue.",
        "analytics_sub": "Delivery throughput, verification rate, and workspace comparison",
        "projects_hdr": "Workspaces",
        "projects_hint": "Click any row to switch workspace",
        "th_project": "Workspace",
        "th_bots": "Members",
        "th_open": "Open",
        "th_needs": "Needs you",
        "th_late": "Late",
        "th_accepted": "Accepted",
        "ledger_heading": "Ledger",
        "ledger_sub": "Read-only audit timeline · from .tower/ files",
        "log_search_ph": "Filter by event, task ID, role, or note…",
        "no_match_events": "No matching ledger entries.",
        "rules_summary": "Status rules",
        "rules_html": (
            "<b>In flight</b>: member is actively executing; tower tracks automatically.<br>"
            "<b>Tower queue</b>: reported or retrying — tower verifies and closes without interrupting you.<br>"
            "<b>Needs you</b>: only <code>blocked</code> or exhausted <code>failed</code> tasks surface on the Overview.<br>"
            "<b>Accepted</b>: counted in analytics only. Read-only view of <code>.tower/</code>."
        ),
        "coordinator_meta": "Coordinator · {n} members",
        "state_working": "Working",
        "state_waiting": "Queued",
        "state_idle": "Standby",
        "next_due": "Next due",
        "teams": "Workspaces",
        "bots": "Members",
        "running": "Running",
        "tasks": "Tasks",
        "needs_you": "needs you",
        "overdue": "overdue",
        "open": "Open",
        "broken": "broken",
        "accepted": "Accepted",
        "verified": "Verified rate",
        "lead_p50": "Lead time P50",
        "lead_p90": "Lead time P90",
        "messages": "Messages",
        "huddles": "Huddles",
        "needs": "needs",
        "no_roles": "No roles configured",
        "no_projects": "No projects registered",
        "all_quiet": "Standby — ready for work",
        "no_events": "No ledger events yet",
        "all": "All workspaces",
        "projects": "workspaces",
        "in_flight": "in flight",
        "disconnected": "Panel disconnected — is `tower panel` still running?",
    },
    "zh": {
        "brand_name": "控制塔 HQ",
        "ws_label": "当前项目",
        "nav_group_main": "工作区",
        "nav_group_views": "其他视图",
        "view_overview": "今日工作台",
        "view_roles": "团队成员",
        "view_analytics": "数据复盘",
        "view_ledger": "操作日志",
        "mob_overview": "工作台",
        "mob_roles": "成员",
        "mob_analytics": "复盘",
        "mob_ledger": "日志",
        "mob_swarm": "蜂群",
        "mob_modes": "模式",
        "nav_swarm": "蜂群协作",
        "nav_modes": "模式武器库",
        "theme_dark": "暗",
        "theme_light": "亮",
        "service_ok": "服务正常",
        "service_down": "连接断开",
        "sync_5s": "5s 自动同步",
        "refresh_now": "立即刷新",
        "subtitle": "一眼看清：是否需要你拍板、团队此刻正在推进什么",
        "view_all_roles": "查看全部成员 →",
        "manage_team": "管理团队 →",
        "hero_question": "现在需要你拍板吗？",
        "now_tag": "需要你处理",
        "hero_badge_ok": "无需处理",
        "hero_badge_alert": "{n} 项待拍板",
        "hero_calm_title": "一切平稳，无需你动手",
        "hero_calm_sub": "塔台正在自主推进与验收，遇到真正需要你决定的事才会在这里提醒。",
        "hero_calm_all_sub": "全部 {n} 个项目运转正常，当前没有任何卡点需要你拍板。",
        "triage_auto_note": "另有 {n} 项待总控自动验收，无需你操心。",
        "enter_project": "进入处理 →",
        "reply_ph": "输入你的拍板决定或补充说明…",
        "btn_reply": "回复指令",
        "btn_skip": "暂先忽略",
        "reply_empty": "请先输入回复内容。",
        "submitting": "提交中…",
        "action_done": "已处理：",
        "action_failed": "处理失败：",
        "ago": "前",
        "kpi_needs_lbl": "需要你拍板",
        "kpi_needs_sub": "卡住或重试用尽的任务",
        "kpi_work_lbl": "正在干活",
        "kpi_work_sub": "进行中 · 塔台自动推进",
        "kpi_done_lbl": "累计已验收",
        "kpi_done_rate_sub": "验收率 {r}",
        "kpi_done_all_sub": "共 {n} 个注册项目",
        "ask_title": "一句话派活或问塔台",
        "ask_hint": "自然语言交代任务，总控自动分派给对应成员",
        "ask_placeholder": "例如：看看谁卡住了？或者帮我检查首页排版…",
        "ask_send": "发送",
        "asking": "转发中…",
        "ask_failed": "转发失败：",
        "active_work_title": "此刻谁在干活",
        "active_work_sub": "仅展示正在推进的任务",
        "all_idle_summary": "当前 {n} 位成员全部待命中，随时可派活。",
        "view_team_n": "查看团队成员 ({n}) →",
        "bots_heading": "角色 — 谁在干什么",
        "bots_sub": "查看团队成员职责与实时任务队列，点击成员展开任务详情",
        "role_search_ph": "搜索成员名称或职责…",
        "filter_all": "全部",
        "filter_working": "干活中",
        "filter_idle": "待命中",
        "filter_alert": "异常与阻塞",
        "filter_done": "验收完成",
        "no_match_roles": "没有匹配的团队成员。",
        "no_open_tasks": "当前队列空闲，暂无任务。",
        "analytics_sub": "团队交付效率、验收率与多项目横向对比",
        "projects_hdr": "项目总览",
        "projects_hint": "点击任意一行快速切换工作区",
        "th_project": "项目",
        "th_bots": "成员",
        "th_open": "未完成",
        "th_needs": "需要你",
        "th_late": "逾期",
        "th_accepted": "已验收",
        "ledger_heading": "操作日志",
        "ledger_sub": "只读审计时间线 · 来源 .tower/ 任务文件",
        "log_search_ph": "按事件、任务号、角色或备注筛选…",
        "no_match_events": "没有匹配的日志记录。",
        "rules_summary": "查看状态规则说明",
        "rules_html": "",
        "coordinator_meta": "总控 · 管理 {n} 位成员",
        "state_working": "在干活",
        "state_waiting": "排队中",
        "state_idle": "待命",
        "next_due": "下一次到期",
        "teams": "项目数",
        "bots": "成员",
        "running": "正在跑",
        "tasks": "任务数",
        "needs_you": "需要你",
        "overdue": "逾期",
        "open": "未完成",
        "broken": "已损坏",
        "accepted": "已验收",
        "verified": "验收率",
        "lead_p50": "交付周期 P50",
        "lead_p90": "交付周期 P90",
        "messages": "协作消息",
        "huddles": "群组讨论",
        "needs": "需要",
        "no_roles": "还没有配置角色",
        "no_projects": "还没有注册项目",
        "all_quiet": "待命中 · 随时可派活",
        "no_events": "暂无操作日志",
        "all": "全部项目",
        "projects": "个项目",
        "in_flight": "进行中",
        "disconnected": "面板断开 —— `tower panel` 还在运行吗？",
    },
}


def display_name(cfg) -> str:
    """What this board calls itself: the registered project name, else the config name.

    The tower.toml name is often a scaffold placeholder (my-team); a person
    reading the board wants the project they are actually working in.
    """
    try:
        from . import registry

        target = Path(cfg.workspace).resolve() if hasattr(cfg.workspace, "resolve") else Path(str(cfg.workspace)).resolve()
        for item in registry.load_projects():
            if Path(item["path"]).resolve() == target:
                return item.get("name") or cfg.name
    except Exception:
        pass
    return cfg.name


def render(cfg, lang: str = "en") -> str:
    import json as _json

    page = PAGE.replace("__NAME__", display_name(cfg)).replace("__WS__", str(cfg.workspace))
    page = page.replace("__PROJECT__", display_name(cfg))
    page = page.replace("__MARK__", (display_name(cfg)[:1] or "T").upper())
    page = page.replace("__LANG__", "zh-CN" if lang == "zh" else "en")
    page = page.replace("__LABELS__", _json.dumps(LABELS.get(lang, LABELS["en"]), ensure_ascii=False))
    if lang == "zh":
        for english, chinese in ZH.items():
            page = page.replace(english, chinese)
    return page
