"""蜂群实时网页看板：`/swarm`。

采用与控制塔 HQ（`/`）完全一致的 FDE 极简视觉体系（Minimal-White 默认亮色 +
Linear-Dark 暗色，共享 `tower-hq-theme-v2` 主题与离线 `/assets/hq.css`、
`/assets/pico.css`，零 CDN、零阴影、零渐变、零 404 favicon）：
- 统一 228px 左侧导航栏（`<=860px` 自动切换为滑出抽屉 + 底部导航栏）；
- 48px 顶栏：页面标题、项目徽章、健康巡检状态胶囊 + 巡检按钮、主 CTA「+ 召唤工蜂」；
- 3 格 Stripe 分隔 KPI 条（正在干活 / 待命与暂停 / 消息与待合并）；
- 双栏工作区（左侧 360px 工蜂花名册 + 右侧自适应公开共享消息板）。
"""

from __future__ import annotations

import html
import json
from pathlib import Path

from .config import TowerConfig

LABELS: dict[str, dict[str, str]] = {
    "zh": {
        "page_title": "蜂群实时看板",
        "brand_name": "控制塔 HQ",
        "nav_group_main": "工作区",
        "nav_overview": "今日工作台",
        "nav_swarm": "蜂群协同",
        "nav_modes": "模式武器库",
        "mob_overview": "工作台",
        "mob_swarm": "蜂群",
        "mob_modes": "模式",
        "mob_summon": "召唤",
        "theme_light": "亮",
        "theme_dark": "暗",
        "service_ok": "服务正常",
        "service_down": "连接断开",
        "topbar_title": "蜂群实时看板",
        "health_checking": "巡检中…",
        "health_ok": "巡检正常",
        "health_alert": "发现异常",
        "health_alert_detail": "发现异常 · 卡死 {s} / 未回 {u}",
        "btn_monitor": "巡检",
        "btn_summon": "+ 召唤工蜂",
        "summon_title": "召唤工蜂",
        "summon_sub": "创建单只工蜂或分片并行协作，派活说明会同步发布到共享消息板",
        "lbl_name": "工蜂名称",
        "ph_name": "如 frontend、qa-1",
        "lbl_workspace": "工位隔离模式",
        "opt_share": "share（独立 worktree 工位）",
        "opt_inherit": "inherit（共享主目录 / 只读）",
        "opt_branch": "branch（完全独立分支）",
        "lbl_model": "模型（可选）",
        "ph_model": "留空用默认，如 gpt-4.1-mini",
        "lbl_adapter": "执行后端",
        "opt_adapter_default": "默认后端",
        "opt_adapter_mock": "mock（离线演示）",
        "opt_adapter_cli": "cli（本地代理 CLI）",
        "opt_adapter_openai": "openai（兼容 API）",
        "opt_adapter_dsh": "dsh",
        "lbl_fork": "克隆记忆自（可选）",
        "ph_fork": "如 coder-1 或 coordinator",
        "lbl_n": "并行分身数",
        "lbl_brief": "派活说明",
        "ph_brief": "写清这只工蜂负责什么、验收标准是什么…",
        "btn_cancel": "取消",
        "btn_summon_submit": "召唤并发布到消息板",
        "kpi_working_lbl": "正在干活",
        "kpi_working_sub": "共 {n} 名在岗工蜂",
        "kpi_working_empty": "暂无执行中的工蜂",
        "kpi_standby_lbl": "待命与暂停",
        "kpi_standby_sub": "待命 {w} · 暂停 {s} · 已解散 {k}",
        "kpi_board_lbl": "消息与待合并",
        "kpi_board_unmerged": "{n} 个文件待合并",
        "kpi_board_clean": "所有工位均已合入或无改动",
        "roster_title": "工蜂花名册",
        "roster_empty_title": "当前没有工蜂在岗",
        "roster_empty_sub": "点右上角「+ 召唤工蜂」即可开始多智能体协作",
        "board_title": "公开共享消息板",
        "board_hint": "@名字 自动唤醒休眠工蜂",
        "board_empty": "公开消息板暂无消息。召唤工蜂或直接在下方发言即可开始协作。",
        "post_ph": "输入消息，用 @工蜂名 或 @all 唤醒成员…",
        "btn_send": "发送",
        "state_working": "干活中",
        "state_waiting": "待命中",
        "state_stopped": "已暂停",
        "state_killed": "已解散",
        "chip_verified": "已质检",
        "chip_failed": "质检未通过",
        "chip_unmerged": "{n} 待合并",
        "chip_merged": "已合并",
        "act_mention": "@它",
        "act_verify": "质检验收",
        "act_merge": "合并",
        "act_wake": "唤醒",
        "act_model": "换模型",
        "act_kill": "解散",
        "kind_brief": "派活",
        "kind_reply": "回复",
        "kind_verify": "质检",
        "kind_model_switch": "换模型",
        "kind_monitor": "巡检",
        "kind_system": "系统",
        "kind_chat": "消息",
        "modal_model_title": "切换工蜂模型",
        "modal_model_sub": "为 {name} 无损切换模型（保留全部历史记忆与工位）",
        "modal_model_lbl": "目标模型",
        "modal_model_ph": "例如 mock-pro、gpt-4.1",
        "modal_reason_lbl": "切换原因（可选）",
        "modal_reason_ph": "例如：按任务复杂度升级模型",
        "modal_model_ok": "确认切换",
        "modal_kill_title": "确认解散工蜂",
        "modal_kill_sub": "确定永久解散工蜂 {name} 并清理其临时工位吗？解散后无法再次唤醒。",
        "modal_kill_ok": "永久解散",
        "toast_summoning": "正在召唤 {name}…",
        "toast_summoned": "已召唤 {name} 并发布到消息板",
        "toast_summon_err": "召唤失败：{err}",
        "toast_posting": "正在发送消息并唤醒提及的工蜂…",
        "toast_posted_woken": "消息已发布，已唤醒：{list}",
        "toast_posted": "消息已发布到共享消息板",
        "toast_post_err": "发送失败：{err}",
        "toast_monitoring": "正在执行蜂群巡检…",
        "toast_monitor_ok": "巡检通过：全员健康",
        "toast_monitor_nudged": "巡检完成，已自动处理 {n} 项",
        "toast_monitor_err": "巡检失败：{err}",
        "toast_switching": "正在为 {name} 切换模型到 {model}…",
        "toast_switched": "已为 {name} 无损切换到 {model}",
        "toast_switch_err": "切换模型失败：{err}",
        "toast_verifying": "正在运行控制塔质检门核查 {name}…",
        "toast_verify_ok": "质检通过：{name}",
        "toast_verify_fail": "质检未通过：{msg}",
        "toast_verify_err": "质检失败：{err}",
        "toast_merging": "正在合并 {name} 的独立工位…",
        "toast_merged": "合并完成：{detail}",
        "toast_merge_err": "合并失败：{err}",
        "toast_killing": "正在解散 {name}…",
        "toast_killed": "已解散 {name}",
        "toast_kill_err": "解散失败：{err}",
        "toast_waking": "正在唤醒 {name}…",
        "toast_woken": "已唤醒 {name}",
        "wake_ping": "请恢复工作并汇报当前进展。",
        "loading": "加载中…",
        "refresh_prefix": "刷新 ",
    },
    "en": {
        "page_title": "Live Swarm Board",
        "brand_name": "Control Tower",
        "nav_group_main": "Workspace",
        "nav_overview": "Today's Desk",
        "nav_swarm": "Swarm Board",
        "nav_modes": "Modes Suite",
        "mob_overview": "Desk",
        "mob_swarm": "Swarm",
        "mob_modes": "Modes",
        "mob_summon": "Summon",
        "theme_light": "Light",
        "theme_dark": "Dark",
        "service_ok": "Live",
        "service_down": "Offline",
        "topbar_title": "Live Swarm Board",
        "health_checking": "Checking…",
        "health_ok": "Healthy",
        "health_alert": "Alert",
        "health_alert_detail": "Alert · {s} stalled / {u} unanswered",
        "btn_monitor": "Check",
        "btn_summon": "+ Summon Worker",
        "summon_title": "Summon Worker",
        "summon_sub": "Spawn a worker or parallel replicas; the brief is posted to the shared board",
        "lbl_name": "Worker name",
        "ph_name": "e.g. frontend, qa-1",
        "lbl_workspace": "Workspace isolation",
        "opt_share": "share (isolated git worktree)",
        "opt_inherit": "inherit (shared root / read-only)",
        "opt_branch": "branch (dedicated branch)",
        "lbl_model": "Model (optional)",
        "ph_model": "Default if empty, e.g. gpt-4.1-mini",
        "lbl_adapter": "Adapter",
        "opt_adapter_default": "Default adapter",
        "opt_adapter_mock": "mock (offline demo)",
        "opt_adapter_cli": "cli (local agent CLI)",
        "opt_adapter_openai": "openai (compatible API)",
        "opt_adapter_dsh": "dsh",
        "lbl_fork": "Fork memory from (optional)",
        "ph_fork": "e.g. coder-1 or coordinator",
        "lbl_n": "Replicas (n)",
        "lbl_brief": "Assignment brief",
        "ph_brief": "Describe what this worker owns and what done looks like…",
        "btn_cancel": "Cancel",
        "btn_summon_submit": "Summon & Post Brief",
        "kpi_working_lbl": "Working",
        "kpi_working_sub": "{n} active workers",
        "kpi_working_empty": "No workers running",
        "kpi_standby_lbl": "Standby & Paused",
        "kpi_standby_sub": "{w} standby · {s} paused · {k} dismissed",
        "kpi_board_lbl": "Messages & Unmerged",
        "kpi_board_unmerged": "{n} unmerged files",
        "kpi_board_clean": "All workspaces merged or clean",
        "roster_title": "Worker Roster",
        "roster_empty_title": "No workers on duty",
        "roster_empty_sub": "Click “+ Summon Worker” above to spin up parallel collaboration",
        "board_title": "Shared Message Board",
        "board_hint": "@mention wakes standby workers",
        "board_empty": "No messages yet. Summon a worker or post below to start coordinating.",
        "post_ph": "Post a message — use @worker or @all to wake…",
        "btn_send": "Send",
        "state_working": "Working",
        "state_waiting": "Standby",
        "state_stopped": "Paused",
        "state_killed": "Dismissed",
        "chip_verified": "Verified",
        "chip_failed": "Verify failed",
        "chip_unmerged": "{n} unmerged",
        "chip_merged": "Merged",
        "act_mention": "@Mention",
        "act_verify": "Verify",
        "act_merge": "Merge",
        "act_wake": "Wake",
        "act_model": "Model",
        "act_kill": "Dismiss",
        "kind_brief": "Brief",
        "kind_reply": "Reply",
        "kind_verify": "Verify",
        "kind_model_switch": "Model",
        "kind_monitor": "Monitor",
        "kind_system": "System",
        "kind_chat": "Post",
        "modal_model_title": "Switch Worker Model",
        "modal_model_sub": "Switch model for {name} while preserving full history & workspace",
        "modal_model_lbl": "Target model",
        "modal_model_ph": "e.g. mock-pro, gpt-4.1",
        "modal_reason_lbl": "Reason (optional)",
        "modal_reason_ph": "e.g. upgrade for complex task",
        "modal_model_ok": "Switch Model",
        "modal_kill_title": "Dismiss Worker",
        "modal_kill_sub": "Permanently dismiss {name} and clean up its isolated workspace? Dismissed workers cannot be revived.",
        "modal_kill_ok": "Dismiss Permanently",
        "toast_summoning": "Summoning {name}…",
        "toast_summoned": "Summoned {name} and posted brief",
        "toast_summon_err": "Summon failed: {err}",
        "toast_posting": "Posting message and waking mentioned workers…",
        "toast_posted_woken": "Posted — woken: {list}",
        "toast_posted": "Posted to shared board",
        "toast_post_err": "Send failed: {err}",
        "toast_monitoring": "Running swarm health check…",
        "toast_monitor_ok": "Health check passed: all clear",
        "toast_monitor_nudged": "Check complete — nudged {n} item(s)",
        "toast_monitor_err": "Health check failed: {err}",
        "toast_switching": "Switching {name} to {model}…",
        "toast_switched": "Switched {name} to {model}",
        "toast_switch_err": "Model switch failed: {err}",
        "toast_verifying": "Running verification gate for {name}…",
        "toast_verify_ok": "Verified: {name}",
        "toast_verify_fail": "Verification failed: {msg}",
        "toast_verify_err": "Verify error: {err}",
        "toast_merging": "Merging workspace for {name}…",
        "toast_merged": "Merged: {detail}",
        "toast_merge_err": "Merge failed: {err}",
        "toast_killing": "Dismissing {name}…",
        "toast_killed": "Dismissed {name}",
        "toast_kill_err": "Dismiss failed: {err}",
        "toast_waking": "Waking {name}…",
        "toast_woken": "Woke {name}",
        "wake_ping": "Please resume and share a status update.",
        "loading": "Loading…",
        "refresh_prefix": "Sync ",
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
<title>__NAME__ — 蜂群实时看板</title>
<style>
  *, *::before, *::after {
    box-shadow: none !important;
    text-shadow: none !important;
  }

  .swarm-inner {
    max-width: 1180px;
    margin: 0 auto;
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 18px;
    min-width: 0;
  }

  /* ── Topbar Extensions ─────────────────────────────────────────── */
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

  .sw-health-pill {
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

  .sw-health-pill.is-ok {
    border-color: var(--ok-border);
    background: var(--ok-bg);
    color: var(--dot-ok);
  }

  .sw-health-pill.is-warn {
    border-color: var(--warn-border);
    background: var(--warn-bg);
    color: var(--dot-warn);
  }

  .sw-btn-cta {
    height: 30px !important;
    padding: 0 12px !important;
    font-size: 12.5px !important;
  }

  /* ── Toast Feedback Banner ─────────────────────────────────────── */
  .sw-toast {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 9px 14px;
    border-radius: var(--r-md);
    border: 1px solid var(--border);
    background: var(--muted);
    color: var(--fg);
    font-size: 12.5px;
    line-height: 1.4;
  }

  .sw-toast[hidden] {
    display: none !important;
  }

  .sw-toast.is-ok {
    border-color: var(--ok-border);
    background: var(--ok-bg);
  }

  .sw-toast.is-err {
    border-color: var(--destructive-border);
    background: var(--destructive-bg);
    color: var(--destructive);
  }

  .sw-toast-msg {
    flex: 1 1 auto;
    min-width: 0;
    word-break: break-word;
  }

  .sw-toast-close {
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
    flex-shrink: 0;
  }

  .sw-toast-close:hover {
    background: var(--accent) !important;
    color: var(--fg) !important;
  }

  /* ── Collapsible Summon Composer Card ──────────────────────────── */
  .sw-summon-card {
    padding: 18px 20px !important;
  }

  .sw-summon-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 14px;
  }

  .sw-summon-title {
    font-size: 14px;
    font-weight: 600;
    color: var(--fg);
    line-height: 1.3;
  }

  .sw-summon-sub {
    font-size: 12px;
    color: var(--muted-fg);
    margin-top: 2px;
  }

  .sw-form-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 12px 14px;
  }

  .sw-field {
    display: flex;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
  }

  .sw-field.is-full {
    grid-column: 1 / -1;
  }

  .sw-field label {
    font-size: 12px;
    font-weight: 500;
    color: var(--muted-fg);
    margin: 0 !important;
    line-height: 1.2;
  }

  .sw-input,
  .sw-select,
  .sw-textarea {
    width: 100% !important;
    margin: 0 !important;
    border-radius: var(--r-sm) !important;
    border: 1px solid var(--input) !important;
    background: var(--bg) !important;
    color: var(--fg) !important;
    font: 400 13px/1.4 var(--sans) !important;
    transition: border-color 140ms var(--ease);
  }

  .sw-input,
  .sw-select {
    height: 34px !important;
    padding: 0 10px !important;
  }

  .sw-textarea {
    padding: 8px 10px !important;
    min-height: 70px;
    resize: vertical;
  }

  .sw-input::placeholder,
  .sw-textarea::placeholder {
    color: var(--muted-fg);
    opacity: 0.9;
  }

  .sw-input:focus,
  .sw-select:focus,
  .sw-textarea:focus {
    border-color: var(--ring) !important;
  }

  .sw-form-foot {
    grid-column: 1 / -1;
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    padding-top: 4px;
  }

  /* ── KPI Strip Tuning ──────────────────────────────────────────── */
  .sw-kpi-cell {
    cursor: default !important;
  }

  .sw-kpi-cell:hover {
    background: var(--card) !important;
  }

  /* ── 2-Column Workspace (360px Roster + 1fr Board) ─────────────── */
  .sw-workspace {
    display: grid;
    grid-template-columns: 360px minmax(0, 1fr);
    gap: 16px;
    align-items: start;
    min-width: 0;
  }

  .sw-panel {
    background: var(--card) !important;
    border: 1px solid var(--border) !important;
    border-radius: var(--r-md) !important;
    display: flex;
    flex-direction: column;
    min-width: 0;
    overflow: hidden;
  }

  .sw-sec-hd {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 13px 16px;
    border-bottom: 1px solid var(--border);
    background: var(--card);
    min-width: 0;
  }

  .sw-sec-title-wrap {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }

  .sw-sec-hd h2 {
    font-size: 13.5px !important;
    font-weight: 600 !important;
    color: var(--fg) !important;
    line-height: 1.3 !important;
    white-space: nowrap;
  }

  .sw-count-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 20px;
    height: 19px;
    padding: 0 6px;
    border-radius: 5px;
    border: 1px solid var(--border);
    background: var(--muted);
    color: var(--muted-fg);
    font: 600 11px/1 var(--mono);
    font-variant-numeric: tabular-nums;
  }

  .sw-sec-meta {
    font-size: 11.5px;
    color: var(--muted-fg);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  /* ── Left: Worker Roster ───────────────────────────────────────── */
  .sw-roster-body {
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    min-width: 0;
  }

  .sw-empty {
    padding: 28px 18px;
    text-align: center;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
  }

  .sw-empty-icon {
    width: 36px;
    height: 36px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--muted);
    color: var(--muted-fg);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    margin-bottom: 2px;
  }

  .sw-empty-icon svg {
    width: 17px;
    height: 17px;
  }

  .sw-empty-title {
    font-size: 13.5px;
    font-weight: 600;
    color: var(--fg);
  }

  .sw-empty-sub {
    font-size: 12.5px;
    color: var(--muted-fg);
    line-height: 1.5;
    max-width: 260px;
  }

  .sw-empty-cta {
    margin-top: 6px !important;
  }

  .sw-worker {
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--card);
    padding: 12px 13px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 0;
    transition: border-color 140ms var(--ease);
  }

  .sw-worker:hover {
    border-color: var(--input);
  }

  .sw-worker.is-killed {
    opacity: 0.56;
    background: var(--muted);
  }

  .sw-w-head {
    display: flex;
    align-items: center;
    gap: 7px;
    min-width: 0;
    flex-wrap: wrap;
  }

  .sw-w-name {
    font: 600 13.5px/1.2 var(--mono);
    color: var(--fg);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .sw-w-state {
    font-size: 11.5px;
    font-weight: 500;
    color: var(--muted-fg);
  }

  .sw-w-model {
    margin-left: auto;
    font: 500 11px/1 var(--mono);
    color: var(--muted-fg);
    background: var(--muted);
    border: 1px solid var(--border);
    border-radius: 5px;
    padding: 3px 6px;
    max-width: 165px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .sw-w-chips {
    display: flex;
    align-items: center;
    gap: 5px;
    flex-wrap: wrap;
  }

  .sw-chip {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    height: 20px;
    padding: 0 7px;
    border-radius: 5px;
    border: 1px solid var(--border);
    background: var(--muted);
    color: var(--muted-fg);
    font: 500 11px/1 var(--mono);
    white-space: nowrap;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .sw-chip.is-ok {
    border-color: var(--ok-border);
    background: var(--ok-bg);
    color: var(--dot-ok);
  }

  .sw-chip.is-warn {
    border-color: var(--warn-border);
    background: var(--warn-bg);
    color: var(--dot-warn);
  }

  .sw-chip.is-err {
    border-color: var(--destructive-border);
    background: var(--destructive-bg);
    color: var(--destructive);
  }

  .sw-w-brief {
    font-size: 12.5px;
    color: var(--muted-fg);
    line-height: 1.5;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    word-break: break-word;
  }

  .sw-w-acts {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    padding-top: 2px;
  }

  .sw-act {
    display: inline-flex !important;
    align-items: center;
    justify-content: center;
    height: 26px !important;
    padding: 0 9px !important;
    margin: 0 !important;
    width: auto !important;
    border-radius: var(--r-sm) !important;
    border: 1px solid var(--input) !important;
    background: var(--card) !important;
    color: var(--fg) !important;
    font: 500 11.5px/1 var(--sans) !important;
    white-space: nowrap;
    transition: background-color 120ms var(--ease), border-color 120ms var(--ease);
  }

  .sw-act:hover:not(:disabled) {
    background: var(--accent) !important;
  }

  .sw-act.is-primary {
    background: var(--primary) !important;
    border-color: var(--primary) !important;
    color: var(--primary-fg) !important;
  }

  .sw-act.is-primary:hover:not(:disabled) {
    background: var(--primary-hover) !important;
    border-color: var(--primary-hover) !important;
  }

  .sw-act.is-danger {
    color: var(--destructive) !important;
    border-color: var(--destructive-border) !important;
    background: var(--destructive-bg) !important;
  }

  .sw-act.is-danger:hover:not(:disabled) {
    border-color: var(--destructive) !important;
  }

  .sw-act:disabled {
    opacity: 0.45 !important;
    cursor: not-allowed !important;
  }

  .status-dot.is-pulse {
    animation: swPulse 1.8s ease-in-out infinite;
  }

  @keyframes swPulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.35; }
  }

  /* ── Right: Shared Message Board ───────────────────────────────── */
  .sw-stream {
    padding: 14px 16px;
    min-height: 360px;
    max-height: 540px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 10px;
    background: var(--bg);
  }

  .sw-board-empty {
    margin: auto;
    padding: 32px 16px;
    text-align: center;
    font-size: 13px;
    color: var(--muted-fg);
    max-width: 360px;
    line-height: 1.55;
  }

  .sw-msg {
    border: 1px solid var(--border);
    border-left-width: 2px;
    border-radius: var(--r-md);
    background: var(--card);
    padding: 11px 13px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
  }

  .sw-msg.kind-brief { border-left-color: var(--fg); }
  .sw-msg.kind-verify { border-left-color: var(--dot-ok); }
  .sw-msg.kind-monitor { border-left-color: var(--dot-warn); }
  .sw-msg.kind-model_switch { border-left-color: var(--muted-fg); }

  .sw-m-hd {
    display: flex;
    align-items: center;
    gap: 7px;
    min-width: 0;
    flex-wrap: wrap;
  }

  .sw-avatar {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 22px;
    height: 22px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--muted);
    color: var(--fg);
    font: 600 10.5px/1 var(--mono);
    text-transform: uppercase;
    flex-shrink: 0;
  }

  .sw-avatar.is-coord {
    background: var(--primary);
    border-color: var(--primary);
    color: var(--primary-fg);
  }

  .sw-m-author {
    font: 600 12.5px/1.2 var(--mono);
    color: var(--fg);
  }

  .sw-m-kind {
    display: inline-flex;
    align-items: center;
    height: 18px;
    padding: 0 6px;
    border-radius: 4px;
    border: 1px solid var(--border);
    background: var(--muted);
    color: var(--muted-fg);
    font: 500 10.5px/1 var(--sans);
  }

  .sw-m-kind.is-ok {
    border-color: var(--ok-border);
    background: var(--ok-bg);
    color: var(--dot-ok);
  }

  .sw-m-kind.is-warn {
    border-color: var(--warn-border);
    background: var(--warn-bg);
    color: var(--dot-warn);
  }

  .sw-m-id {
    font: 500 11px/1 var(--mono);
    color: var(--muted-fg);
  }

  .sw-m-ts {
    margin-left: auto;
    font: 500 11px/1 var(--mono);
    font-variant-numeric: tabular-nums;
    color: var(--muted-fg);
  }

  .sw-m-body {
    font-size: 13.5px;
    line-height: 1.58;
    color: var(--fg);
    white-space: pre-wrap;
    word-break: break-word;
  }

  .sw-mention {
    display: inline-block;
    padding: 0 5px;
    border-radius: 4px;
    border: 1px solid var(--border);
    background: var(--secondary);
    color: var(--fg);
    font: 600 12px/1.45 var(--mono);
  }

  /* ── Bottom Message Composer ───────────────────────────────────── */
  .sw-composer {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 12px 14px;
    border-top: 1px solid var(--border);
    background: var(--card);
  }

  .sw-composer input {
    flex: 1 1 auto !important;
    min-width: 0 !important;
    height: 40px !important;
    padding: 0 13px !important;
    margin: 0 !important;
    border-radius: var(--r-sm) !important;
    border: 1px solid var(--input) !important;
    background: var(--bg) !important;
    color: var(--fg) !important;
    font: 400 13.5px/1.3 var(--sans) !important;
    transition: border-color 140ms var(--ease);
  }

  .sw-composer input::placeholder {
    color: var(--muted-fg);
    opacity: 0.92;
  }

  .sw-composer input:focus {
    border-color: var(--ring) !important;
  }

  .sw-composer button {
    height: 40px !important;
    padding: 0 18px !important;
    margin: 0 !important;
    width: auto !important;
    flex-shrink: 0;
  }

  /* ── Lightweight In-Page Modal ─────────────────────────────────── */
  .sw-modal-backdrop {
    position: fixed;
    inset: 0;
    z-index: 80;
    background: rgba(0, 0, 0, 0.36);
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }

  .sw-modal-backdrop[hidden] {
    display: none !important;
  }

  .sw-modal {
    width: 100%;
    max-width: 420px;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    padding: 18px 20px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .sw-modal-title {
    font-size: 15px;
    font-weight: 600;
    color: var(--fg);
  }

  .sw-modal-sub {
    font-size: 13px;
    color: var(--muted-fg);
    line-height: 1.5;
  }

  .sw-modal-actions {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    padding-top: 2px;
  }

  .btn-danger-solid {
    display: inline-flex !important;
    align-items: center;
    justify-content: center;
    height: 32px !important;
    padding: 0 14px !important;
    margin: 0 !important;
    border-radius: var(--r-sm) !important;
    border: 1px solid var(--destructive) !important;
    background: var(--destructive) !important;
    color: #ffffff !important;
    font: 500 12.5px/1 var(--sans) !important;
    white-space: nowrap;
  }

  .btn-danger-solid:hover:not(:disabled) {
    opacity: 0.9;
  }

  /* ── Responsive Breakpoints (Unified <=860px Mobile Shell) ──────── */
  @media (max-width: 1040px) {
    .sw-workspace {
      grid-template-columns: 1fr;
    }
    .sw-form-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  @media (max-width: 860px) {
    .app-shell.sb-collapsed aside.fde-sidebar,
    aside.fde-sidebar {
      position: fixed;
      inset: 0 auto 0 0;
      width: 264px;
      flex-basis: 264px;
      transform: translateX(-100%);
      z-index: 60;
      padding: 14px 12px 14px !important;
    }

    .app-shell.mobile-open aside.fde-sidebar {
      transform: translateX(0);
    }

    .app-shell.mobile-open .mobile-backdrop {
      display: block;
    }

    .sb-mobile-close {
      display: inline-flex !important;
    }

    .tb-desktop-toggle {
      display: none !important;
    }

    .tb-mobile-menu {
      display: inline-flex !important;
    }

    header.fde-topbar {
      padding: 0 12px !important;
      gap: 6px;
    }

    .tb-divider,
    .tb-proj-chip,
    .sw-health-pill {
      display: none !important;
    }

    .tb-crumb-view {
      font-size: 13.5px;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    main.fde-content {
      padding: 16px 12px 78px !important;
    }

    .kpi-strip {
      grid-template-columns: 1fr;
    }

    .kpi-cell {
      border-right: 0 !important;
      border-bottom: 1px solid var(--border) !important;
      padding: 13px 16px !important;
    }

    .kpi-cell:last-child {
      border-bottom: 0 !important;
    }

    .kpi-cell-val {
      font-size: 24px;
    }

    .sw-form-grid {
      grid-template-columns: 1fr;
    }

    .sw-stream {
      min-height: 280px;
      max-height: 440px;
    }

    .sw-sec-meta {
      display: none;
    }

    nav.mobile-bottom-nav {
      display: grid !important;
      grid-template-columns: repeat(3, 1fr);
      position: fixed;
      inset: auto 0 0 0;
      height: 56px;
      background: var(--card) !important;
      border-top: 1px solid var(--border) !important;
      z-index: 35;
      padding: 4px 6px calc(4px + env(safe-area-inset-bottom, 0px)) !important;
    }

    .mob-tab {
      display: flex !important;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 3px;
      border: 0 !important;
      background: transparent !important;
      color: var(--muted-fg) !important;
      font: 500 10.5px/1 var(--sans) !important;
      border-radius: var(--r-sm) !important;
      padding: 4px 2px !important;
      margin: 0 !important;
      text-decoration: none !important;
    }

    .mob-tab svg {
      width: 17px;
      height: 17px;
    }

    .mob-tab.is-active {
      color: var(--fg) !important;
      font-weight: 600 !important;
    }
  }

  @media (max-width: 440px) {
    .sw-composer {
      flex-direction: column;
      align-items: stretch;
    }

    .sw-composer button {
      width: 100% !important;
    }

    .sw-btn-cta {
      padding: 0 10px !important;
      font-size: 12px !important;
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
          <a class="sb-item is-active" href="/swarm?lang=__QLANG__" id="navSwarmLink" data-keep-qs="1" aria-current="page">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.59 13.51 6.83 3.98M15.41 6.51l-6.82 3.98"/></svg>
            <span class="sb-label" id="navSwarmText">蜂群协同</span>
            <span class="sb-pill" id="navSwarmBadge">0</span>
          </a>
          <a class="sb-item" href="/modes" id="modesLink" data-keep-qs="1">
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
          <span class="tb-crumb-view" id="swarmTitle">蜂群实时看板</span>
          <span class="tb-proj-chip" id="projBadge">__NAME__</span>
        </div>
      </div>

      <div class="tb-right">
        <span class="sw-health-pill" id="healthPill">
          <span class="status-dot" id="healthDot" aria-hidden="true"></span>
          <span id="healthText">巡检中…</span>
        </span>
        <button type="button" class="btn-outline btn-sm" id="btn-monitor">巡检</button>
        <button type="button" class="btn-primary sw-btn-cta" id="btnOpenSummon" aria-expanded="false" aria-controls="summonDrawer">+ 召唤工蜂</button>
      </div>
    </header>

    <main class="fde-content" id="mainScroll">
      <div class="swarm-inner">
        <div class="sw-toast" id="toast" role="status" aria-live="polite" hidden>
          <span class="status-dot" id="toastDot" aria-hidden="true"></span>
          <span class="sw-toast-msg" id="toastMsg"></span>
          <button type="button" class="sw-toast-close" id="toastClose" aria-label="Dismiss">×</button>
        </div>

        <section class="fde-card sw-summon-card" id="summonDrawer" hidden>
          <div class="sw-summon-head">
            <div>
              <div class="sw-summon-title" id="summonTitle">召唤工蜂</div>
              <div class="sw-summon-sub" id="summonSub">创建单只工蜂或分片并行协作，派活说明会同步发布到共享消息板</div>
            </div>
            <button type="button" class="icon-btn bordered" id="btnCloseSummon" aria-label="Close">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>
            </button>
          </div>
          <form id="add-form" class="sw-form-grid">
            <div class="sw-field">
              <label for="f-name" id="lblName">工蜂名称</label>
              <input class="sw-input" id="f-name" name="name" placeholder="如 frontend、qa-1" autocomplete="off" required>
            </div>
            <div class="sw-field">
              <label for="f-ws" id="lblWorkspace">工位隔离模式</label>
              <select class="sw-select" id="f-ws" name="workspace">
                <option value="share" id="optShare">share（独立 worktree 工位）</option>
                <option value="inherit" id="optInherit">inherit（共享主目录 / 只读）</option>
                <option value="branch" id="optBranch">branch（完全独立分支）</option>
              </select>
            </div>
            <div class="sw-field">
              <label for="f-model" id="lblModel">模型（可选）</label>
              <input class="sw-input" id="f-model" name="model" placeholder="留空用默认，如 gpt-4.1-mini" autocomplete="off">
            </div>
            <div class="sw-field">
              <label for="f-adapter" id="lblAdapter">执行后端</label>
              <select class="sw-select" id="f-adapter" name="adapter">
                <option value="" id="optAdapterDefault">默认后端</option>
                <option value="mock" id="optAdapterMock">mock（离线演示）</option>
                <option value="cli" id="optAdapterCli">cli（本地代理 CLI）</option>
                <option value="openai" id="optAdapterOpenai">openai（兼容 API）</option>
                <option value="dsh" id="optAdapterDsh">dsh</option>
              </select>
            </div>
            <div class="sw-field">
              <label for="f-fork" id="lblFork">克隆记忆自（可选）</label>
              <input class="sw-input" id="f-fork" name="fork" placeholder="如 coder-1 或 coordinator" autocomplete="off">
            </div>
            <div class="sw-field">
              <label for="f-n" id="lblN">并行分身数</label>
              <input class="sw-input tnum" id="f-n" name="n" type="number" min="1" max="8" value="1">
            </div>
            <div class="sw-field is-full">
              <label for="f-brief" id="lblBrief">派活说明</label>
              <textarea class="sw-textarea" id="f-brief" name="brief" rows="2" placeholder="写清这只工蜂负责什么、验收标准是什么…" required></textarea>
            </div>
            <div class="sw-form-foot">
              <button type="button" class="btn-outline btn-sm" id="btnCancelSummon">取消</button>
              <button type="submit" class="btn-primary btn-sm" id="btnSummonSubmit">召唤并发布到消息板</button>
            </div>
          </form>
        </section>

        <section class="kpi-strip" aria-label="Swarm KPIs">
          <div class="kpi-cell sw-kpi-cell">
            <div class="kpi-cell-top">
              <span class="kpi-cell-label" id="kpiWorkLbl">正在干活</span>
              <span class="status-dot" id="kpiWorkDot" aria-hidden="true"></span>
            </div>
            <div class="kpi-cell-val tnum" id="kpiWorkVal">0</div>
            <div class="kpi-cell-sub" id="kpiWorkSub">暂无执行中的工蜂</div>
          </div>

          <div class="kpi-cell sw-kpi-cell">
            <div class="kpi-cell-top">
              <span class="kpi-cell-label" id="kpiStandbyLbl">待命与暂停</span>
              <span class="status-dot" id="kpiStandbyDot" aria-hidden="true"></span>
            </div>
            <div class="kpi-cell-val tnum" id="kpiStandbyVal">0</div>
            <div class="kpi-cell-sub" id="kpiStandbySub">待命 0 · 暂停 0 · 已解散 0</div>
          </div>

          <div class="kpi-cell sw-kpi-cell">
            <div class="kpi-cell-top">
              <span class="kpi-cell-label" id="kpiBoardLbl">消息与待合并</span>
              <span class="status-dot ok" id="kpiBoardDot" aria-hidden="true"></span>
            </div>
            <div class="kpi-cell-val tnum" id="kpiBoardVal">0</div>
            <div class="kpi-cell-sub" id="kpiBoardSub">所有工位均已合入或无改动</div>
          </div>
        </section>

        <div class="sw-workspace">
          <section class="sw-panel" aria-label="Worker Roster">
            <div class="sw-sec-hd">
              <div class="sw-sec-title-wrap">
                <h2 id="rosterTitle">工蜂花名册</h2>
                <span class="sw-count-pill" id="rosterCount">0</span>
              </div>
              <span class="sw-sec-meta tnum" id="rosterSync">—</span>
            </div>
            <div class="sw-roster-body" id="workers">
              <div class="sw-board-empty" id="workersLoading">加载中…</div>
            </div>
          </section>

          <section class="sw-panel" aria-label="Shared Message Board">
            <div class="sw-sec-hd">
              <div class="sw-sec-title-wrap">
                <h2 id="boardTitle">公开共享消息板</h2>
                <span class="sw-count-pill" id="boardCount">0</span>
              </div>
              <span class="sw-sec-meta" id="boardHint">@名字 自动唤醒休眠工蜂</span>
            </div>
            <div class="sw-stream" id="board">
              <div class="sw-board-empty" id="boardLoading">加载中…</div>
            </div>
            <form class="sw-composer" id="post-form">
              <input id="post-input" placeholder="输入消息，用 @工蜂名 或 @all 唤醒成员…" autocomplete="off" required>
              <button type="submit" class="btn-primary" id="postSubmitBtn">发送</button>
            </form>
          </section>
        </div>
      </div>
    </main>

    <nav class="mobile-bottom-nav" aria-label="Mobile navigation">
      <a class="mob-tab" href="/?lang=__QLANG__" data-keep-qs="1">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>
        <span id="mobOverview">工作台</span>
      </a>
      <a class="mob-tab is-active" href="/swarm?lang=__QLANG__" data-keep-qs="1" aria-current="page">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.59 13.51 6.83 3.98M15.41 6.51l-6.82 3.98"/></svg>
        <span id="mobSwarm">蜂群</span>
      </a>
      <a class="mob-tab" href="/modes?lang=__QLANG__" data-keep-qs="1">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
        <span id="mobModes">模式</span>
      </a>
      <button type="button" class="mob-tab" id="mobSummonBtn">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>
        <span id="mobSummon">召唤</span>
      </button>
    </nav>
  </div>
</div>

<div class="sw-modal-backdrop" id="modalBackdrop" hidden>
  <div class="sw-modal" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
    <div>
      <div class="sw-modal-title" id="modalTitle"></div>
      <div class="sw-modal-sub" id="modalSub"></div>
    </div>
    <form id="modalForm" style="display:flex;flex-direction:column;gap:12px;">
      <div id="modalFields" style="display:flex;flex-direction:column;gap:10px;"></div>
      <div class="sw-modal-actions">
        <button type="button" class="btn-outline btn-sm" id="modalCancelBtn">取消</button>
        <button type="submit" class="btn-primary btn-sm" id="modalConfirmBtn">确认</button>
      </div>
    </form>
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

function highlightMentions(text) {
  return esc(text).replace(
    /(^|[^A-Za-z0-9_.-])(@[a-z0-9][a-z0-9_-]{0,23})/g,
    '$1<span class="sw-mention">$2</span>'
  );
}

/* ── Theme Sync (Shared with / HQ via tower-hq-theme-v2) ────────── */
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

/* ── Sidebar Collapse, Mobile Drawer & Query Preservation ───────── */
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

/* ── Bilingual Static UI Application ────────────────────────────── */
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
    mobSummon: L.mob_summon,
    themeLightBtn: L.theme_light,
    themeDarkBtn: L.theme_dark,
    liveText: L.service_ok,
    swarmTitle: L.topbar_title,
    healthText: L.health_checking,
    "btn-monitor": L.btn_monitor,
    btnOpenSummon: L.btn_summon,
    summonTitle: L.summon_title,
    summonSub: L.summon_sub,
    lblName: L.lbl_name,
    lblWorkspace: L.lbl_workspace,
    optShare: L.opt_share,
    optInherit: L.opt_inherit,
    optBranch: L.opt_branch,
    lblModel: L.lbl_model,
    lblAdapter: L.lbl_adapter,
    optAdapterDefault: L.opt_adapter_default,
    optAdapterMock: L.opt_adapter_mock,
    optAdapterCli: L.opt_adapter_cli,
    optAdapterOpenai: L.opt_adapter_openai,
    optAdapterDsh: L.opt_adapter_dsh,
    lblFork: L.lbl_fork,
    lblN: L.lbl_n,
    lblBrief: L.lbl_brief,
    btnCancelSummon: L.btn_cancel,
    btnSummonSubmit: L.btn_summon_submit,
    kpiWorkLbl: L.kpi_working_lbl,
    kpiWorkSub: L.kpi_working_empty,
    kpiStandbyLbl: L.kpi_standby_lbl,
    kpiBoardLbl: L.kpi_board_lbl,
    kpiBoardSub: L.kpi_board_clean,
    rosterTitle: L.roster_title,
    boardTitle: L.board_title,
    boardHint: L.board_hint,
    postSubmitBtn: L.btn_send,
    workersLoading: L.loading,
    boardLoading: L.loading,
  };
  for (const [id, val] of Object.entries(textMap)) {
    const el = $(id);
    if (el) el.textContent = val;
  }
  const phMap = {
    "f-name": L.ph_name,
    "f-model": L.ph_model,
    "f-fork": L.ph_fork,
    "f-brief": L.ph_brief,
    "post-input": L.post_ph,
  };
  for (const [id, val] of Object.entries(phMap)) {
    const el = $(id);
    if (el) el.placeholder = val;
  }
}
applyStaticLang();

/* ── Toast & Summon Drawer ──────────────────────────────────────── */
let toastTimer = null;
function showToast(text, tone) {
  const box = $("toast");
  const dot = $("toastDot");
  const msg = $("toastMsg");
  msg.textContent = text;
  box.className = "sw-toast" + (tone === "ok" ? " is-ok" : tone === "err" ? " is-err" : "");
  dot.className = "status-dot " + (tone === "ok" ? "ok" : tone === "err" ? "err" : "work");
  box.hidden = false;
  if (toastTimer) clearTimeout(toastTimer);
  if (tone !== "err") {
    toastTimer = setTimeout(() => { box.hidden = true; }, 6000);
  }
}

$("toastClose").addEventListener("click", () => { $("toast").hidden = true; });

function setSummonOpen(open) {
  const drawer = $("summonDrawer");
  const btn = $("btnOpenSummon");
  drawer.hidden = !open;
  btn.setAttribute("aria-expanded", open ? "true" : "false");
  if (open) {
    setMobileMenu(false);
    const nameInput = $("f-name");
    if (nameInput) nameInput.focus();
  }
}

$("btnOpenSummon").addEventListener("click", () => {
  setSummonOpen($("summonDrawer").hidden);
});
$("btnCloseSummon").addEventListener("click", () => setSummonOpen(false));
$("btnCancelSummon").addEventListener("click", () => setSummonOpen(false));
$("mobSummonBtn").addEventListener("click", () => {
  setSummonOpen(true);
  const sc = $("mainScroll");
  if (sc) sc.scrollTop = 0;
});

/* ── Lightweight Modal (Switch Model & Dismiss) ─────────────────── */
let modalSubmitHandler = null;
function closeModal() {
  $("modalBackdrop").hidden = true;
  modalSubmitHandler = null;
}

function openModal(opts) {
  $("modalTitle").textContent = opts.title || "";
  $("modalSub").textContent = opts.sub || "";
  $("modalFields").innerHTML = opts.fieldsHtml || "";
  $("modalCancelBtn").textContent = L.btn_cancel;
  const okBtn = $("modalConfirmBtn");
  okBtn.textContent = opts.confirmText || "OK";
  okBtn.className = opts.danger ? "btn-danger-solid" : "btn-primary btn-sm";
  modalSubmitHandler = opts.onConfirm || null;
  $("modalBackdrop").hidden = false;
  const firstInput = $("modalFields").querySelector("input");
  if (firstInput) {
    firstInput.focus();
    firstInput.select();
  } else {
    okBtn.focus();
  }
}

$("modalCancelBtn").addEventListener("click", closeModal);
$("modalBackdrop").addEventListener("click", (ev) => {
  if (ev.target === $("modalBackdrop")) closeModal();
});
$("modalForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (!modalSubmitHandler) return;
  const fn = modalSubmitHandler;
  const fd = new FormData(ev.target);
  const values = Object.fromEntries(fd.entries());
  closeModal();
  try {
    await fn(values);
  } catch (err) {
    showToast(err.message || String(err), "err");
  }
});

document.addEventListener("keydown", (ev) => {
  if (ev.key !== "Escape") return;
  if (!$("modalBackdrop").hidden) closeModal();
  else if (!$("summonDrawer").hidden) setSummonOpen(false);
  else if (appShell.classList.contains("mobile-open")) setMobileMenu(false);
});

/* ── API Helpers ────────────────────────────────────────────────── */
function apiQuery() {
  const proj = QS.get("project");
  return proj ? "?project=" + encodeURIComponent(proj) : "";
}

async function postJSON(url, body) {
  const res = await fetch(url + apiQuery(), {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body),
  });
  let data = {};
  try { data = await res.json(); } catch (_) {}
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || ("HTTP " + res.status));
  }
  return data;
}

/* ── State & Label Helpers ──────────────────────────────────────── */
function stateLabel(st) {
  if (st === "working") return L.state_working;
  if (st === "waiting") return L.state_waiting;
  if (st === "stopped") return L.state_stopped;
  if (st === "killed") return L.state_killed;
  return st || "";
}

function stateDotClass(st) {
  if (st === "working") return "work is-pulse";
  if (st === "waiting") return "ok";
  if (st === "stopped") return "warn";
  return "";
}

function kindLabel(kind) {
  const map = {
    brief: L.kind_brief,
    reply: L.kind_reply,
    verify: L.kind_verify,
    model_switch: L.kind_model_switch,
    monitor: L.kind_monitor,
    system: L.kind_system,
  };
  return map[kind] || L.kind_chat;
}

function kindBadgeClass(kind) {
  if (kind === "verify") return "is-ok";
  if (kind === "monitor") return "is-warn";
  return "";
}

function avatarGlyph(name) {
  const raw = String(name || "?").trim();
  return (raw.slice(0, 2) || "?").toUpperCase();
}

/* ── Render Snapshot ────────────────────────────────────────────── */
let lastRenderHash = "";

function render(data) {
  const nowStr = new Date().toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"});
  $("clock").textContent = nowStr;
  $("rosterSync").textContent = L.refresh_prefix + nowStr;

  const liveDot = $("liveDot");
  liveDot.className = "status-dot ok";
  $("liveText").textContent = L.service_ok;

  const activeProjName = String(data.display_name || data.project || PROJ_NAME).trim();
  if (activeProjName) {
    document.title = activeProjName + " — " + L.page_title;
    if ($("sbBrandSub")) $("sbBrandSub").textContent = activeProjName;
    if ($("projBadge")) $("projBadge").textContent = activeProjName;
    if ($("mark")) $("mark").textContent = (activeProjName.slice(0, 1) || "T").toUpperCase();
  }

  const hash = JSON.stringify({
    p: activeProjName,
    t: data.title,
    c: data.counts,
    h: data.health,
    w: data.workers,
    b: data.board,
  });
  if (hash === lastRenderHash) return;
  lastRenderHash = hash;

  const c = data.counts || {};
  const working = c.working || 0;
  const waiting = c.waiting || 0;
  const stopped = c.stopped || 0;
  const killed = c.killed || 0;
  const activeWorkers = working + waiting + stopped;
  const messagesTotal = c.messages || 0;
  const workers = Array.isArray(data.workers) ? data.workers : [];
  const board = Array.isArray(data.board) ? data.board : [];

  const totalUnmerged = workers.reduce(
    (acc, w) => acc + ((w.state !== "killed" && Array.isArray(w.unmerged_files)) ? w.unmerged_files.length : 0),
    0
  );

  $("navSwarmBadge").textContent = String(activeWorkers);
  $("rosterCount").textContent = String(workers.length);
  $("boardCount").textContent = String(messagesTotal);

  /* KPI Strip (3 cells) */
  $("kpiWorkVal").textContent = String(working);
  $("kpiWorkDot").className = "status-dot " + (working > 0 ? "work is-pulse" : "");
  $("kpiWorkSub").textContent = activeWorkers > 0
    ? fmt(L.kpi_working_sub, {n: activeWorkers})
    : L.kpi_working_empty;

  $("kpiStandbyVal").textContent = String(waiting + stopped);
  $("kpiStandbyDot").className = "status-dot " + (stopped > 0 ? "warn" : waiting > 0 ? "ok" : "");
  $("kpiStandbySub").textContent = fmt(L.kpi_standby_sub, {w: waiting, s: stopped, k: killed});

  $("kpiBoardVal").textContent = String(messagesTotal);
  $("kpiBoardDot").className = "status-dot " + (totalUnmerged > 0 ? "warn" : "ok");
  $("kpiBoardSub").textContent = totalUnmerged > 0
    ? fmt(L.kpi_board_unmerged, {n: totalUnmerged})
    : L.kpi_board_clean;

  /* Health Pill */
  const h = data.health || {};
  const pill = $("healthPill");
  const hDot = $("healthDot");
  const hText = $("healthText");
  if (h.healthy !== false) {
    pill.className = "sw-health-pill is-ok";
    hDot.className = "status-dot ok";
    hText.textContent = L.health_ok;
    pill.title = L.health_ok;
  } else {
    const sLen = (h.stalled || []).length;
    const uLen = (h.unanswered || []).length;
    pill.className = "sw-health-pill is-warn";
    hDot.className = "status-dot warn";
    hText.textContent = L.health_alert;
    pill.title = fmt(L.health_alert_detail, {s: sLen, u: uLen});
  }

  /* Left: Worker Roster */
  const workersEl = $("workers");
  if (!workers.length) {
    workersEl.innerHTML = `
      <div class="sw-empty">
        <span class="sw-empty-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.59 13.51 6.83 3.98M15.41 6.51l-6.82 3.98"/></svg>
        </span>
        <div class="sw-empty-title">${esc(L.roster_empty_title)}</div>
        <div class="sw-empty-sub">${esc(L.roster_empty_sub)}</div>
        <button type="button" class="btn-primary btn-sm sw-empty-cta" data-action="open-summon">${esc(L.btn_summon)}</button>
      </div>`;
  } else {
    workersEl.innerHTML = workers.map((w) => {
      const alive = w.state !== "killed";
      const wsLabel = w.branch_name
        ? `${w.workspace_mode} · ${w.branch_name}`
        : (w.workspace_mode || "inherit");
      const vChip = w.verified === true
        ? `<span class="sw-chip is-ok">${esc(L.chip_verified)}</span>`
        : w.verified === false
          ? `<span class="sw-chip is-err">${esc(L.chip_failed)}</span>`
          : "";
      const unm = Array.isArray(w.unmerged_files) ? w.unmerged_files.length : 0;
      const uChip = unm > 0
        ? `<span class="sw-chip is-warn">${esc(fmt(L.chip_unmerged, {n: unm}))}</span>`
        : w.merged
          ? `<span class="sw-chip is-ok">${esc(L.chip_merged)}</span>`
          : "";
      const modelTxt = [w.adapter, w.model].filter(Boolean).join(":");
      const acts = alive ? `
        <div class="sw-w-acts">
          <button type="button" class="sw-act is-primary" data-action="verify" data-name="${esc(w.name)}">${esc(L.act_verify)}</button>
          ${w.workspace_mode !== "inherit" ? `<button type="button" class="sw-act" data-action="merge" data-name="${esc(w.name)}">${esc(L.act_merge)}</button>` : ""}
          ${w.state === "stopped" ? `<button type="button" class="sw-act" data-action="wake" data-name="${esc(w.name)}">${esc(L.act_wake)}</button>` : `<button type="button" class="sw-act" data-action="mention" data-name="${esc(w.name)}">${esc(L.act_mention)}</button>`}
          <button type="button" class="sw-act" data-action="model" data-name="${esc(w.name)}" data-model="${esc(w.model || "")}">${esc(L.act_model)}</button>
          <button type="button" class="sw-act is-danger" data-action="kill" data-name="${esc(w.name)}">${esc(L.act_kill)}</button>
        </div>` : "";
      return `
        <article class="sw-worker ${alive ? "" : "is-killed"}">
          <div class="sw-w-head">
            <span class="status-dot ${stateDotClass(w.state)}" aria-hidden="true"></span>
            <span class="sw-w-name">${esc(w.name)}</span>
            <span class="sw-w-state">${esc(stateLabel(w.state))}</span>
            ${modelTxt ? `<span class="sw-w-model" title="${esc(modelTxt)}">${esc(modelTxt)}</span>` : ""}
          </div>
          <div class="sw-w-chips">
            <span class="sw-chip" title="${esc(wsLabel)}">${esc(wsLabel)}</span>
            ${vChip}${uChip}
          </div>
          ${w.brief ? `<div class="sw-w-brief">${esc(w.brief)}</div>` : ""}
          ${acts}
        </article>`;
    }).join("");
  }

  /* Right: Shared Message Board */
  const boardEl = $("board");
  if (!board.length) {
    boardEl.innerHTML = `<div class="sw-board-empty">${esc(L.board_empty)}</div>`;
  } else {
    const wasAtBottom = boardEl.scrollHeight - boardEl.scrollTop - boardEl.clientHeight < 64;
    boardEl.innerHTML = board.map((m) => {
      const isCoord = m.author === "coordinator" || m.author === "monitor";
      const kClass = kindBadgeClass(m.kind);
      return `
        <article class="sw-msg kind-${esc(m.kind || "chat")}">
          <div class="sw-m-hd">
            <span class="sw-avatar ${isCoord ? "is-coord" : ""}" aria-hidden="true">${esc(avatarGlyph(m.author))}</span>
            <span class="sw-m-author">${esc(m.author)}</span>
            <span class="sw-m-kind ${kClass}">${esc(kindLabel(m.kind))}</span>
            <span class="sw-m-id">${esc(m.id)}</span>
            <span class="sw-m-ts">${esc(m.ts)}</span>
          </div>
          <div class="sw-m-body">${highlightMentions(m.body)}</div>
        </article>`;
    }).join("");
    if (wasAtBottom) boardEl.scrollTop = boardEl.scrollHeight;
  }
}

/* ── Worker Actions (Event Delegation) ──────────────────────────── */
$("workers").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("button[data-action]");
  if (!btn) return;
  const act = btn.dataset.action;
  const name = btn.dataset.name || "";

  if (act === "open-summon") {
    setSummonOpen(true);
    return;
  }
  if (act === "mention") {
    const inp = $("post-input");
    inp.value = `@${name} ` + inp.value.replace(new RegExp(`^@${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*`), "");
    inp.focus();
    return;
  }
  if (act === "wake") {
    btn.disabled = true;
    showToast(fmt(L.toast_waking, {name}), "info");
    try {
      await postJSON("/api/swarm/post", {body: `@${name} ${L.wake_ping}`});
      showToast(fmt(L.toast_woken, {name}), "ok");
      await refresh();
    } catch (err) {
      showToast(fmt(L.toast_post_err, {err: err.message}), "err");
    } finally {
      btn.disabled = false;
    }
    return;
  }
  if (act === "verify") {
    btn.disabled = true;
    showToast(fmt(L.toast_verifying, {name}), "info");
    try {
      const r = await postJSON("/api/swarm/action", {action: "verify", name, land: true});
      if (r.ok) {
        showToast(fmt(L.toast_verify_ok, {name}), "ok");
      } else {
        showToast(fmt(L.toast_verify_fail, {msg: (r.problems || []).join("; ")}), "err");
      }
      await refresh();
    } catch (err) {
      showToast(fmt(L.toast_verify_err, {err: err.message}), "err");
    } finally {
      btn.disabled = false;
    }
    return;
  }
  if (act === "merge") {
    btn.disabled = true;
    showToast(fmt(L.toast_merging, {name}), "info");
    try {
      const r = await postJSON("/api/swarm/action", {action: "merge", name});
      showToast(fmt(L.toast_merged, {detail: r.detail || name}), "ok");
      await refresh();
    } catch (err) {
      showToast(fmt(L.toast_merge_err, {err: err.message}), "err");
    } finally {
      btn.disabled = false;
    }
    return;
  }
  if (act === "model") {
    const curModel = btn.dataset.model || "mock-pro";
    openModal({
      title: L.modal_model_title,
      sub: fmt(L.modal_model_sub, {name}),
      confirmText: L.modal_model_ok,
      fieldsHtml: `
        <div class="sw-field">
          <label for="m-model">${esc(L.modal_model_lbl)}</label>
          <input class="sw-input" id="m-model" name="model" value="${esc(curModel)}" placeholder="${esc(L.modal_model_ph)}" required>
        </div>
        <div class="sw-field">
          <label for="m-reason">${esc(L.modal_reason_lbl)}</label>
          <input class="sw-input" id="m-reason" name="reason" placeholder="${esc(L.modal_reason_ph)}">
        </div>`,
      onConfirm: async (vals) => {
        const next = (vals.model || "").trim();
        if (!next) return;
        showToast(fmt(L.toast_switching, {name, model: next}), "info");
        try {
          await postJSON("/api/swarm/action", {
            action: "model",
            name,
            model: next,
            reason: (vals.reason || "").trim(),
          });
          showToast(fmt(L.toast_switched, {name, model: next}), "ok");
          await refresh();
        } catch (err) {
          showToast(fmt(L.toast_switch_err, {err: err.message}), "err");
        }
      },
    });
    return;
  }
  if (act === "kill") {
    openModal({
      title: L.modal_kill_title,
      sub: fmt(L.modal_kill_sub, {name}),
      confirmText: L.modal_kill_ok,
      danger: true,
      fieldsHtml: "",
      onConfirm: async () => {
        showToast(fmt(L.toast_killing, {name}), "info");
        try {
          await postJSON("/api/swarm/action", {action: "kill", name, force: true});
          showToast(fmt(L.toast_killed, {name}), "ok");
          await refresh();
        } catch (err) {
          showToast(fmt(L.toast_kill_err, {err: err.message}), "err");
        }
      },
    });
  }
});

/* ── Forms & Monitor Button ─────────────────────────────────────── */
$("add-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const submitBtn = $("btnSummonSubmit");
  const fd = new FormData(ev.target);
  const payload = Object.fromEntries(fd.entries());
  payload.n = parseInt(payload.n || "1", 10) || 1;
  submitBtn.disabled = true;
  showToast(fmt(L.toast_summoning, {name: payload.name}), "info");
  try {
    await postJSON("/api/swarm/add", payload);
    ev.target.reset();
    setSummonOpen(false);
    showToast(fmt(L.toast_summoned, {name: payload.name}), "ok");
    await refresh();
  } catch (err) {
    showToast(fmt(L.toast_summon_err, {err: err.message}), "err");
  } finally {
    submitBtn.disabled = false;
  }
});

$("post-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const inp = $("post-input");
  const submitBtn = $("postSubmitBtn");
  const body = inp.value.trim();
  if (!body) return;
  submitBtn.disabled = true;
  inp.value = "";
  showToast(L.toast_posting, "info");
  try {
    const r = await postJSON("/api/swarm/post", {body});
    if (r.woken && r.woken.length) {
      showToast(fmt(L.toast_posted_woken, {list: r.woken.join(", ")}), "ok");
    } else {
      showToast(L.toast_posted, "ok");
    }
    await refresh();
  } catch (err) {
    inp.value = body;
    showToast(fmt(L.toast_post_err, {err: err.message}), "err");
  } finally {
    submitBtn.disabled = false;
  }
});

$("btn-monitor").addEventListener("click", async () => {
  const btn = $("btn-monitor");
  btn.disabled = true;
  showToast(L.toast_monitoring, "info");
  try {
    const r = await postJSON("/api/swarm/action", {action: "monitor", nudge: true});
    if (r.healthy) {
      showToast(L.toast_monitor_ok, "ok");
    } else {
      showToast(fmt(L.toast_monitor_nudged, {n: (r.nudged || []).length}), "ok");
    }
    await refresh();
  } catch (err) {
    showToast(fmt(L.toast_monitor_err, {err: err.message}), "err");
  } finally {
    btn.disabled = false;
  }
});

/* ── Live Polling ───────────────────────────────────────────────── */
let refreshInFlight = false;
async function refresh() {
  if (refreshInFlight) return;
  refreshInFlight = true;
  try {
    const res = await fetch("/api/swarm" + apiQuery(), {cache: "no-store"});
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();
    render(data);
  } catch (_) {
    $("liveDot").className = "status-dot err";
    $("liveText").textContent = L.service_down;
  } finally {
    refreshInFlight = false;
  }
}

refresh();
setInterval(refresh, 2500);
</script>
</body>
</html>
"""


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


def render(cfg: TowerConfig, lang: str = "zh") -> str:
    """渲染蜂群实时看板 HTML 页面。"""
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
