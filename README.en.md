<div align="center">

# agent-control-tower

**One agent to talk to. Many agents doing the work. Evidence before "done".**

A local control tower for role-based AI agent teams — dispatch, report, verify, accept or rework.
DSH-first, adapter-portable, no SaaS, no database, no daemon.

[![简体中文](https://img.shields.io/badge/lang-%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-red.svg)](README.md) [![English](https://img.shields.io/badge/lang-English-blue.svg)](README.en.md)

[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white)](pyproject.toml)
[![License](https://img.shields.io/badge/license-MIT-2EA44F?style=flat)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-CI%20green-brightgreen?style=flat)](https://github.com/evolution301/agent-control-tower/actions/workflows/ci.yml)
[![CI](https://github.com/evolution301/agent-control-tower/actions/workflows/ci.yml/badge.svg)](https://github.com/evolution301/agent-control-tower/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/evolution301/agent-control-tower?style=flat&label=release)](https://github.com/evolution301/agent-control-tower/releases)
[![Dependencies](https://img.shields.io/badge/runtime%20deps-PyYAML%20only-lightgrey?style=flat)](pyproject.toml)
[![DeepSeek Harness](https://img.shields.io/badge/DeepSeek%20Harness-plugin-D97757?style=flat)](packages/dsh-tower)

</div>

![architecture](docs/assets/architecture.png)

## What this is (30 seconds)

`agent-control-tower` is a local control tower for AI agent teams. You talk to one secretary agent; it hands the work to the role bots in your sidebar, collects their reports, verifies every claim against the real filesystem and real test runs, and gives you a conclusion with evidence. Rule #1 is evidence before "done" — not a SaaS, not a database, no daemon: a directory of files, one CLI and a DSH plugin, git-friendly, and it works when you carry it to another machine.

## What it solves

1. **Bots trample each other's files.** → role lanes with write scopes; the runtime physically cannot let one role edit another role's files.
2. **A bot says "done" but the files do not exist.** → accept is refused unless the reported files exist AND the declared check commands re-run green in an isolated git-worktree snapshot.
3. **Work vanishes into a sidebar and nobody knows who is stuck.** → due times, heartbeats, `tower worker --status` shows every in-flight job, and overdue tasks are chased automatically.
4. **Adding a bot needs a DSH restart and hand-edited registry.** → the session pool: claim a pre-registered session and it is visible immediately (`adapters.dsh.pool_size`).
5. **You review your own work, and everything passes 100%.** → a dedicated qa reviewer runs adversarial review; every finding must carry a reproducible command and its output, or it does not count.

## What it does

1. **Meet, decide, then work.** `tower kickoff --discuss` gives each lane lead two rounds: positions and questions first, then decisions and commitments. The resulting plan — assignments, acceptance bar, merge order — is written into the task package, and every task dispatched into that group inherits it. Each round has a hard 90-second timeout; an absent lead is recorded as `absent`, so the meeting can never hang. Minutes and package are stored under `.tower/` and can be replayed.
2. **Self-improvement, three closed loops.** Review loop: a dedicated qa reviewer tries to break each change; a finding without a reproducible command and its output does not count, and a proven finding sends the work back automatically with the evidence. Metrics loop: verified rate and rework rate are real counts, not a comfortable 100%. Record loop: task history, minutes and verdicts all land on disk and stay auditable.
3. **It learns skills.** Once a task is verified and accepted, `tower skill save` distills the approach into a playbook — steps, output format, acceptance commands — under `roles/<role>/skills/`. Later tasks for the same role get the skill index injected, so a problem solved once stays solved for the team.

## How it works

```
you → tower dispatch → .tower/tasks/ + .tower/queue/ → worker (heartbeat, deadline)
    → the role's DSH session → the bot works, writes a report (## Status / Summary / Files / Checks)
    → the tower verifies (files exist? commands green? worktree snapshot)
    → pass: qa reviewer tries to break the change (findings need a command + output)
    → accept; proven finding: rework; failed verify: automatic rework with the original words
```

Each arrow, one line:

- **you → `tower dispatch`**: your brief becomes a contract with write scope, deadline and report requirements.
- **`tower dispatch` → `.tower/tasks/` + `.tower/queue/`**: the task is a file on disk and the job is a queue entry; nothing lives only in a chat.
- **queue → worker**: one worker process claims jobs atomically, runs a pool (default 4), records heartbeats and enforces the deadline.
- **worker → the role's DSH session**: the job is queued into that role's long-lived session, so the bot keeps its own context.
- **session → bot + report**: the bot does the work and files the contract: `## Status`, `## Summary`, `## Files`, `## Checks`.
- **report → verify**: the tower stats every reported file and re-runs the declared commands in a clean worktree snapshot; any claim without a run does not pass.
- **verify → qa**: once the report verifies, a reviewer role gets an adversarial pass whose findings must include the command and its output.
- **qa → accept or rework**: a clean pass is accepted; a proven finding goes back as a rework with the exact evidence; a failed verify is reworked automatically with the original words.

`tower.toml` declares roles → sessions, write scopes, deadlines and review roles — that file IS the org chart. The DSH plugin registers the `tower_*` tools inside sessions, so the secretary dispatches without leaving the chat. And meetings happen before work: `tower kickoff --discuss` makes the lane leads agree the plan, assignments and acceptance bar before any bot starts.

## 60-second demo (no model, no network, no API key)

```bash
tower demo
```

```
[1] dispatched T-0001 -> reported
[2] verify: PASS
[3] accepted T-0001
[4] ledger lines: 5
```

The `mock` adapter writes a placeholder artifact and a real report, so the entire
dispatch → report → verify → accept loop is deterministic and CI-friendly.

## Use it with DSH (primary)

The pattern was extracted from a real [DeepSeek Harness](https://github.com/) deployment: one lead
session steering several long-lived role sessions through a multi-week build, verifying every
delivery.

```yaml
# tower.toml
roles:
  frontend:
    description: Layout, components, styling, browser verification.
    adapter: dsh
    write_scopes: ["web/"]

adapters:
  dsh:
    base_url: "http://127.0.0.1:65163"
    sessions:
      frontend: "session-acc99990-..."
```

→ Full walkthrough: **[docs/dsh-quickstart.md](docs/dsh-quickstart.md)** — create role sessions, wire
config, run the loop, plus the five failure modes the reference project hit and how the code prevents
them.

### Drive it from inside DSH: `packages/dsh-tower`

A companion bundle registers 29 tools on the harness tool registry, so the session never leaves the
conversation. The five you reach for first:

```bash
dsh plugin --profile <name> add ./packages/dsh-tower
```

`tower_dispatch` · `tower_inbox` · `tower_accept` · `tower_rework` · `tower_status`
→ [packages/dsh-tower](packages/dsh-tower/README.md)

## The loop

![demo](docs/assets/demo.gif)

<p align="center"><sub>Real output: <code>tower demo</code> → <code>tower dispatch</code> → <code>tower accept</code> → <code>tower status</code> / <code>tower log</code></sub></p>

| Dispatch | Verify &amp; accept |
|---|---|
| ![dispatch](docs/assets/terminal-dispatch.png) | ![accept](docs/assets/terminal-accept.png) |

| Audit trail — just files |
|---|
| ![status](docs/assets/terminal-status.png) |

```bash
tower dispatch frontend "Rework the home layout. Deliver before/after screenshots at 1440 and 390."
tower inbox                      # what came back
tower accept T-0001              # files exist? checks carry results? verify_commands pass?
tower rework T-0001 --note "Checks list no results; re-run the suite"
```

## Who it is for

**Good fit**

- You already run **2–8 agent sessions** (DSH, Claude Code, Codex, Cursor, Aider, plain API) and you are the one copy-pasting between them.
- **Indie devs / small teams** building something multi-part: an app (backend + frontend + QA), a content site (research → copy → design → SEO), a data pipeline.
- **Agencies / freelancers** who must show a client *what was done and how it was verified* — the ledger and reports are that answer.
- **Anyone burned** by an agent saying "done" when it was not.
- **CI / automation** that wants reproducible agent work: `tower demo` runs the loop offline in under a second.

**Not a good fit**

- One-shot tasks ("rename this variable") — a single prompt is faster.
- You want agents to talk to each other freely — this design is deliberately hub-and-spoke.
- You want a hosted dashboard / multi-tenant service — this is a local CLI with adapters.

## What you get

| Without the tower | With the tower |
|---|---|
| You paste briefs between windows | `tower dispatch <role> "<brief>"` — contract and write scope included |
| "Done ✅", no evidence | Reports must list **Files** (must exist) and **Checks** (must carry a result); `verify_commands` run for real |
| Deliverables live in chat | Deliverables in `roles/<role>/`, reports in `<task>-REPORT.md` |
| Nobody knows who changed what | Append-only `.tower/ledger.jsonl`, timestamped |
| Rounds loop forever | `round` counter + `max_rounds` → the tower stops and tells you to escalate |
| Two agents overwrite each other | `write_scopes` per role, one directory per role |
| Work lost after compaction | State on disk; `tower rework T-0012` resumes with the note attached |
| Can't hand the project over | `git log` of reports and tasks *is* the handover doc |
| You re-read every report to see if a human is needed | `tower attention` lists only `ready` / `blocked` / `failed` |
| A retry or a double-click creates duplicate work | `tower dispatch --key <id>` returns the existing task |

## What's new in 0.20: All 10 Antigravity Native Modes

Brings all 10 Antigravity-style orchestration and verification modes into the local Control Tower CLI, the `dsh-tower` plugin (expanded to **29 tools + 14 new mode `/slash` commands, 16 chat `/slash` commands total**), and a dedicated offline `/modes` web console — all persisted as plain Git-friendly files under `.tower/` with hard verification gates:

![modes-panel](docs/assets/modes-panel.png)

- **Mode Selector & Deterministic Router (`tower modes` / `/tower-modes`).** Unifies single-agent direct work and all 9 advanced modes into a 10-mode matrix; `tower modes recommend "<task>"` classifies tasks deterministically and warns against wasting multi-agent cluster quota on single-file fixes.
- **Plan & Boundary Grill Gate (`tower plan` / `/plan` · `/grill-me`).** Generates 4 concrete architecture/scope/edge-case/acceptance questions (`PL-XXXX`), records answers and numbered drafts, and enforces a strict `status == "approved"` sign-off gate before `execute` (`--via swarm` with isolated `share` worktrees or `--via dispatch`).
- **Autonomous Verifiable Goal Loop (`tower goal` / `/goal`).** Refuses goals without objective `verify_commands`; executes real verification runs in `cfg.workspace` and loops repair dispatches until `achieved`, `stopped`, or `exhausted` (`GL-XXXX`).
- **4-Stage Boost Bug Hunt (`tower boost` / `/boost`).** Enforces `created -> reproduced -> root_caused -> fixed -> verified` (`BS-XXXX`) with real reproduction output, exit-0 regression checks, and the independent reviewer iron law (`reviewer != role`).
- **Deterministic Workflows & Phased Teamwork (`tower workflow` · `tower teamwork` / `/run-workflow` · `/teamwork`).** Python `step()`, `parallel()`, `pipeline()`, and `phase(..., gate_cmd=...)` runners (`WF-XXXX`) halt downstream stages on failure; multi-day Teamwork roadmaps (`TW-XXXX`) keep Phases `2..N` locked until claimed files are verified on disk and signed off (`approve` / `rework`).
- **Non-Blocking Schedules, Clean-URL Browser QA & Lesson Hygiene (`tower schedule` · `tower browser` · `tower learn`).** Pure-Python 5-field Cron & countdown scheduler (`SC-XXXX`, zero `sleep`, auto-ticked by `tower worker`); clean-URL browser audit & `1440×900` + `390×844` dual-viewport QA contract (`BR-XXXX`); versioned `.tower/skills/` lesson playbooks plus 150k context pressure checks (`/learn` & `/compact-check`).
- **Offline `/modes` FDE Web Console.** `tower panel` now serves `/modes` alongside `/` HQ and `/swarm` (vendored CSS, zero CDN, light/dark sync, loopback/same-origin write guard) with a 4-KPI strip, an interactive Mode Recommender with copyable CLI & DSH `/slash` commands, and 8 live tabbed workbenches.

Quickstart (copy-pasteable):

```bash
# 1. Get a deterministic mode recommendation for any task
tower modes recommend "Reproduce a flaky deadlock bug and verify with an independent QA reviewer"

# 2. Boundary grill -> numbered draft -> operator approval -> execution
tower plan grill "Refactor multi-currency billing settlement" --title "Billing v2"
tower plan draft "Refactor multi-currency billing settlement" --plan-id PL-0001 --steps "Define schema" "Implement settlement" "Add regression tests"
tower plan approve PL-0001 --note "Boundaries clear, approved to execute"

# 3. Set an objective, verifiable goal and run checks
tower goal set "Keep full test suite green" --verify "python -m pytest -q" --role backend --max-iter 5
tower goal check GL-0001

# 4. Add a non-blocking Cron schedule & persist a reusable lesson card
tower schedule add morning-digest --cron "0 9 * * *" --action inbox --prompt "Review blocked tasks"
tower learn add "SQLite lock timeout fix" --problem "Concurrent writer lock contention" --fix "Enable WAL and serialize write transactions"

# 5. Launch the offline /modes web console
tower panel   # Visit http://127.0.0.1:8787/modes
```

→ Full guide to all 10 modes, state machines, DSH `/slash` commands, and `.tower/` layout: **[docs/antigravity-modes.md](docs/antigravity-modes.md)**.

## What's new in 0.19: Hybrid Swarm Mode

Combines an open shared-board swarm workflow — `@mention` wakeup, dynamic sharding, isolated workspaces, and lossless model switching — with Control Tower's evidence-before-done verification gate. Everything persists as plain Git-friendly files under `.tower/swarm/` and mirrors key lifecycle events into `.tower/ledger.jsonl`; existing `tower.toml` files work with zero edits.

![swarm-panel](docs/assets/swarm-panel.png)

- **Shared message board, `@mention` wakeup & automatic revival.** Briefs, replies, model switches, verifications, and nudges all land on `.tower/swarm/board.jsonl`. Idle workers rest in `waiting` at zero cost and wake on `@<name>` or `@all`; `stopped` workers automatically revive when mentioned.
- **Dynamic spawning, sharding, history forking & helper-adds-helper.** No need to hardcode every worker in `tower.toml`: `tower swarm add` supports `--n N` homogeneous copies, `--tasks ...` sharded fan-out, `--fork <member>` to branch an existing conversation history, and `--by <worker>` so live workers can recruit and manage their own helpers.
- **Workspace isolation + safe merge & cleanup.** Pick the right isolation per worker: `inherit` (shared repo for read-only reviewers/QA), `share` (`git worktree` working copy with safe directory-copy fallback for non-git repos so parallel coders never trample each other), or `branch` (isolated local clone). Land work with `merge`; `kill` retires a worker and cleans up its workspace while guarding against unmerged changes unless `--land` or `--force`.
- **Per-worker multi-backend model routing & lossless switching.** Assign each worker to `mock`, `cli`, `openai`, or `dsh` (`--model adapter:model` or `--adapter`). When quota runs low or a task gets harder, `tower swarm model <name> <new_model> --reason "..."` switches models in place while keeping full conversation history and workspace state, then resumes work automatically.
- **Control Tower `verify --land` gate & `monitor --nudge` watchdog.** `tower swarm verify <name> --land` verifies claimed files on disk and runs `verify_commands` inside the worker's workspace — landing changes only on PASS and bouncing real failure output back to `@<name>` on FAIL. `tower swarm monitor --nudge` catches stalled `working` workers and unanswered `@mentions`, nudging and resetting stuck states automatically.
- **Offline real-time `/swarm` web panel.** `tower panel` serves `/swarm` alongside `/` HQ and `/modes` (vendored matte UI, zero CDN, light/dark toggle, loopback/same-origin write guard) with live 4-state worker lamps, workspace and unmerged-file badges, one-click spawn/model-switch/verify/merge/kill controls, and an interactive `@mention` composer.

Quickstart (copy-pasteable):

```bash
# 1. Run the 1-second offline demo (no model, no network, no API key)
tower swarm demo

# 2. Spawn sharded workers with isolated git-worktree workspaces
tower swarm add coder --brief "Implement module and unit tests" --tasks "auth" "billing" --workspace share --model openai:gpt-4.1-mini

# 3. Fork an existing worker's memory for a read-only QA reviewer
tower swarm add qa --brief "Review coder-1 changes" --fork coder-1 --workspace inherit

# 4. Post to the shared board to wake @worker or @all
tower swarm post "@coder-1 Add edge-case tests and re-run the suite"

# 5. Switch model losslessly without dropping history or workspace
tower swarm model coder-1 claude-sonnet-4 --reason "Need stronger reasoning for edge cases"

# 6. Verify with the Control Tower gate and auto-land on PASS
tower swarm verify coder-1 --land

# 7. Open the offline real-time Swarm panel
tower panel   # Visit http://127.0.0.1:8787/swarm
```

→ Full architecture, disk layout, and permission rules: **[docs/swarm.md](docs/swarm.md)**.

## What's new in 0.18

- **Kickoff before the first dispatch.** `tower kickoff "<brief>" --role backend --role qa` writes a package with the plan, assignments, acceptance bar and merge order; with `[kickoff].require = true`, `dispatch` refuses to start until that package is complete.
- **Meetings that fill the package.** `--discuss` adds one huddle round (90 s per round; absent roles are recorded), and `--json` reports `discuss: {state, absent, seconds}` alongside `package.discuss`.
- **A review gate with teeth.** When a review role exists, `tower accept` refuses a task with no qa verdict; `--no-review` records an explicit waiver instead of passing silently.
- **A session pool.** Set `adapters.dsh.pool_size`, check it with `tower dsh pool list`, and `tower role add` claims a free session — the new bot is visible without restarting DSH.
- **Real worker concurrency.** `tower worker --concurrency N` sizes the pool (default `workers`, else 4), `tower worker --status` lists every in-flight job, and a second worker refuses to start and names the pid holding the lock.
- **An honest lifecycle.** Late and incomplete reports are recorded as such; a verification that cannot trust its inputs becomes `verify-deferred`; a settlement arriving after a human accept is dropped with `settle_ignored`, and accepting cancels the in-flight job.
- **Panel writes are guarded.** A write needs a loopback `Host`, an absent or same-origin `Origin`, and `Sec-Fetch-Site` absent or `same-origin`; `?project=` cannot reach a tower the panel was not started for.
- **Guided teams.** `tower role add --guided --template b2b-site` writes the roles, sessions, charters and sidebar registry together.
- **One task, one room.** Every dispatch attaches to a group that walks `created → discussing → working → reviewing → closed` and is archived on accept.
- **One skill library.** `.tower/skills` is shared across roles: search, show, patch (with history) and stats.

## Deploy guard: never overwrite a live file that drifted

A bot edited a theme file **on the server**; the local working copy never got the
change, and the next normal upload silently erased it (2026-11-11). The tower now
carries the check that makes that impossible to do by accident:

```bash
tower deploy check generatepress-child/functions.php --remote ./functions.php
# in_sync       → nothing to upload
# local_changed → safe to upload (only local moved)
# remote_drift  → REFUSE: pull first (`tower deploy pull ...`)
```

`init` accepts the current server state as baseline, `pull` brings the server copy
into local (local file backed up under `.tower/deploy/backup/`), `done` verifies an
upload landed and advances the baseline. Every action is ledgered, a receipt is
written under `.tower/deploy/receipts/`, and `--role <role>` also appends to
`roles/<role>/DEPLOY-SYNC.md`. How the remote file is read is one config line:

```yaml
deploy:
  fetch: ["{python}", "-m", "control_tower.deploy_fetch",
          "--cwd", "<site>/generatepress-child", "--remote", "{remote}"]
```

`--remote` is theme-relative with a `./` prefix (`./functions.php`); `wp-content/themes/<theme>/…` is accepted and normalised. `control_tower.deploy_fetch` imports the project's `w.py` and reads the file via
`w.sync_request({"action": "read_file", …})` — generic for w.py-based sites. Put the
protocol in `docs/deploy-rules.md` and it rides every dispatch prompt.

## Install

```bash
git clone https://github.com/evolution301/agent-control-tower.git
cd agent-control-tower
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
```

Python 3.10+. One runtime dependency (`PyYAML`).

Releases are tagged `v0.18.0`, `v0.18.5` through `v0.19.0` on [GitHub Releases](https://github.com/evolution301/agent-control-tower/releases).

## Panel: what needs me, and is this team working well

`tower panel` serves one read-only page on `127.0.0.1` (default 8787, `--port` to
move it). It answers three questions in the order a person asks them:

1. **now** — what needs you (only person-states get red), what is in flight;
2. **who** — one robot per role, its face *is* its state (blinking = idle, hopping =
   working, X eyes shaking = failed);
3. **history** — the ledger, plus a business strip: verified rate, lead time p50/p90,
   throughput, per-role numbers, overdue and nudges.

**Several projects, one switcher.** Each project keeps its own `tower.toml` and
`.tower/`; `tower projects add <path>` (or `scan`) registers them and the page grows
project pills plus an **all projects** view. `tower projects use <name>` marks the
active one — the panel defaults to it, and the DSH bundle's `tower_*` tools follow it
(`tower_use` switches it from inside a session, no restart).

Deep links: `?lang=zh`, `?theme=dark`, `?project=<name>`, `?project=__all__`.

### Async dispatch & relay (0.9.0)

`tower dispatch --async` queues the task and returns its id in under a second; a
background `tower worker` process (started automatically on first use) runs the
adapter, relays peer messages and runs auto-triage, then lands an `async_settled`
notice in `tower inbox`. Set `dispatch_mode: async` in `tower.toml` (or
`roles.<name>.dispatch_mode`) to make it the default; `--no-auto` and every other
flag behave as in sync mode.

`tower relay --to <target> -m "..."` delivers a message to **any** DSH session —
a session id, a unique session-title substring, or the alias `tower` (this
tower's own inbox). With `--await-receipt`, a worker watches for a reply carrying
the relay id (the peer answers with `tower relay --to tower --reply <id> -m
"..."`) and lands a `relay_receipt` — or `relay_timeout` — in the inbox.

In the DSH plugin this is `tower_dispatch {async: true}` and the new
`tower_relay` tool.

#### Async knobs (0.9.1)

```yaml
dispatch_mode: async      # tower default (per-role: roles.<name>.dispatch_mode)
workers: 4                # threads inside one `tower worker` process
notify:
  kind: lead_session      # inbox (default) | lead_session — one message pushed to the lead's session
  session: session-…
async_roles: [seo, ops]   # role-level override as a list
```

Relay flags: `--to role:<name>` targets a role's session; `--wait <file>` uses a
file as the receipt (its content, once it appears); `--timeout 45m` uses the same
duration grammar as `--due`. Settlement notices read
`[tower] T-00xx settled: accepted | role=… | summary=…`, land in `tower inbox`,
and — with `notify.kind: lead_session` — are also pushed to the lead's session.
`.tower/.lock` serialises board writes; `.tower/events.jsonl` is the
enqueued→settled→notified audit trail.


`tower panel` serves three offline views from the same `.tower/` files: `/` HQ (with inline `/api/ask` delegation and `/api/actions` approve / reply / skip / repair recorded in `.tower/ledger.jsonl`), `/swarm` (live shared board and worker controls), and `/modes` (the 10-mode recommender and 8 mode workbenches), all protected by loopback/same-origin write guards.

`tower panel` keeps a **stable URL**: it reuses the port this workspace used last
time (`.tower/panel-port`), else 8787, else the next free port — and remembers the
choice, so a bookmarked page keeps working. Two panels can no longer share one port.
When the installed code changes (a plugin update), the running panel detects it and
**restarts itself**, and the page reloads once the new instance answers — no more
"the board is silently showing yesterday's build".

**Every number has a written formula.** The board is for people, so the model is
specified once — [docs/board-model.md](docs/board-model.md) — and the page, the CLI
and the panel all read the same decisions:

| Queue | Who owns it |
|---|---|
| 需要你 / *needs you* | a person: only `blocked` or `failed` (retries exhausted) |
| 待总控 / *tower queue* | the tower: verify → accept, or rework with the failure reasons |
| 进行中 / *in flight* | the bot |
| 已完成 / *done* | nobody: accepted tasks never occupy a queue |

`tower triage` closes that loop; `tower dispatch` runs it automatically after a
report (`--no-auto` opts out), so an accepted-by-verifier job never waits for a human.

Two renderings of the same snapshot — the terminal (`tower board`) and a local read-only web panel
(`tower panel`). Person-states first, healthy work takes no space.

![panel](docs/assets/panel.png)

```bash
tower board            # print once
tower board --watch    # refresh in place (tmux/ssh friendly)
tower panel            # http://127.0.0.1:8787/  (read-only, auto-refresh 2s)
```

The panel shows **needs you** (ready / blocked / failed, each with its one question), then what is in
flight, then what every role is doing right now, then the tail of the ledger. It reads the same files
the CLI does — no database, no daemon, no writes.

## Which tower does a command talk to?

Resolution is exactly: **`--workspace <dir>` > a `tower.toml` found by walking up
from the cwd > an error**. The CLI deliberately does **not** fall back to the
global active-project pointer (`tower projects use`): with several towers alive
that silently routed `say` / `dispatch` / `accept` into the wrong tower
(2026-11-10 field report). The pointer only steers the GUI panel.

Every write command (`dispatch`, `accept`, `rework`, `relay`, `say`, `escalate`,
`batch`, `restate`, `review`, `attention claim|resolve`) prints
`resolved workspace = <path>` on stderr first, so the caller can see the target
even when stdout is machine-readable (`--json`).

```bash
tower --workspace G:/projects/tower-a dispatch ops "deploy"
```

## Adapters

An adapter is the only component that knows how to make an agent act. Same contract for all four:

| Adapter | Drives | Use when |
|---|---|---|
| `dsh` | a live DeepSeek Harness session (`session/prompt`, queued) | **primary**: long-lived roles with browser + shell tools |
| `cli` | any agent binary that takes a prompt (`claude -p`, `codex exec`, Aider, your script) | you already run agent CLIs |
| `openai` | any OpenAI-compatible `/chat/completions` with a small `run_shell` loop | hosted models, vLLM, Ollama |
| `mock` | nothing (writes a placeholder artifact) | tests, demos, CI |

Adding one is ~40 lines → [docs/adapters.md](docs/adapters.md).

## The report contract (and why the verifier exists)

```markdown
## Status         → progress | waiting | ready | blocked | failed | dropped
## Summary        → 2–5 sentences
## Files          → - <path> — <what changed>          (must exist on disk)
## Checks         → - <command run> → <result seen>    (a bare command fails)
## Open issues    → anything unfinished, or "none"
## Attention      → only when status is blocked/failed: one concrete question
```

The status vocabulary is a closed set, borrowed from DeepSeek's
[dsh-superagent](https://github.com/deepseek-ai/dsh-superagent-prototype) research prototype: the
lead routes on a state, not on prose, and `tower attention` shows only the tasks that are actually
waiting for a person. See [docs/superagent-ideas.md](docs/superagent-ideas.md) for what we borrowed
and what we deliberately left out.

`tower accept` mechanically rejects: a missing/empty section · a check line without a result · a
listed file that does not exist · any failing entry in `verify_commands`.

```yaml
verify_commands:
  - "pytest -q"
  - "npm run build"
```

That is the difference between *"the agent said it works"* and *"the tower checked"*.

## Commands

| Command | Purpose |
|---|---|
| `tower init <dir>` | scaffold config + role folders |
| `tower dispatch <role> "<brief>" [--due 90m]` | create and run one task (idempotent with `--key`, deadline with `--due`) |
| `tower dispatch <role> "<brief>" --restate` | restatement gate: the role first says back what the brief means; no work runs |
| `tower restate ok <task>` | accept that restatement, then dispatch the work |
| `tower say <from> <to> "…"` | bot-to-bot note: queued into the peer's session + filed for the lead, fire-and-forget |
| `tower huddle role1 role2 … --topic "…"` | up to six roles, two bounded rounds; minutes land in `.tower/huddles/` |
| `tower kickoff "<brief>" --role a --role b [--discuss]` | agree plan/assignments/acceptance before any dispatch; `--discuss` adds one huddle round |
| `tower stats [--all] [--days 14]` | business view: verified rate, lead time, throughput, per-role stats |
| `tower projects list` / `scan` / `add` / `remove` / `use` | many towers, one switcher: what the panel and `tower_*` tools follow |
| `tower dsh pool list` | pooled DSH sessions: free, or claimed by which role |
| `tower supervise` | chase every open task past its deadline in its own session |
| `tower notify test` | push one message to the resolved notify target |
| `tower batch role1 role2 --brief "…"` | fan one brief out to several roles |
| `tower worker [--concurrency N] [--status]` | async queue worker: size the pool, or list every in-flight job |
| `tower inbox [--all] [--read]` | reports filed by roles (the full log) |
| `tower attention` | **only** the tasks waiting on a person |
| `tower board [--watch]` / `tower panel` | the same picture, in a terminal or a local web page |
| `tower accept <task>` | verify, then accept (auto-rejects to rework; refuses without a qa verdict unless `--no-review`) |
| `tower review <task>` | run one adversarial review pass over a reported task |
| `tower rework <task> --note "…"` | send back with reasons and re-dispatch |
| `tower status [--json]` | task board |
| `tower swarm <add\|post\|status\|board\|model\|verify\|merge\|kill\|monitor\|demo>` | **Hybrid Swarm mode**: shared board `@mention` wakeup, dynamic sharding, isolated workspaces, lossless model switching, and verified landing |
| `tower modes [recommend "<query>"]` | **10-Mode Selector & Router**: inspect the 10-mode matrix or get a deterministic mode recommendation |
| `tower plan <grill\|answer\|draft\|approve\|execute\|show\|list>` | **Plan & Grill gate (`/plan` · `/grill-me`)**: boundary interview, numbered steps, and mandatory `approve` gate before execution |
| `tower goal <set\|check\|run\|stop\|status>` | **Autonomous Goal loop (`/goal`)**: objective `verify_commands` required; repair-and-recheck loop until green |
| `tower boost <start\|reproduce\|root-cause\|fix\|review\|status>` | **4-Stage Boost bug hunt (`/boost`)**: reproduce → root-cause → fix → independent reviewer gate |
| `tower workflow <run\|status>` | **Deterministic Workflow (`/run-workflow`)**: Python `parallel()` / `pipeline()` / `phase()` orchestration with gate checks |
| `tower teamwork <create\|submit\|signoff\|status>` | **Phased Teamwork gate (`/teamwork`)**: multi-milestone tracker locking later phases until file check + operator sign-off |
| `tower schedule <add\|tick\|remove\|list>` | **Non-blocking Scheduler (`/schedule`)**: 5-field Cron & countdown timers auto-ticked by `tower worker` without `sleep` |
| `tower browser <audit\|dispatch\|status>` | **Clean-URL Browser QA (`/browser`)**: strip dirty params, audit HTTP/H1/images/JSON-LD, and run 1440×900 + 390×844 QA |
| `tower learn <add\|search\|list\|hygiene>` | **Lesson Playbooks & Hygiene (`/learn` · `/compact-check`)**: versioned `.tower/skills/` lessons + 150k context pressure check |
| `tower show <task>` / `tower log` | inspect one task / tail the ledger |
| `tower demo` | offline end-to-end demo |
| `tower doctor` | validate config, adapter options, keys, sessions |

`--restate` buys one cheap turn before an expensive one. The role answers with only
`## Restatement` / `## Assumptions` / `## Done looks like`; the task waits in `restating`, shows up under
**needs you**, and cannot be accepted — no report exists yet. `tower restate ok <task>` copies the
accepted text into the work prompt as `## Confirmed understanding`, then dispatches. The gate fails
closed: a non-zero exit or a missing section leaves the task `failed`, never `restating`.

## What's on disk

```
my-project/
├── tower.toml              # roles, adapters, verify commands
├── roles/
│   ├── backend/            # this role's only write area
│   │   ├── AGENT.md
│   │   └── T-0001-REPORT.md
│   ├── frontend/
│   └── qa/
└── .tower/
    ├── tasks/T-0001.json   # materialised task view
    ├── ledger.jsonl        # append-only event log (source of truth)
    └── inbox.jsonl         # reports + unread flag
```

## How it compares

|  | single agent | agent framework (graph/DSL) | **agent-control-tower** |
|---|---|---|---|
| Who routes the work | the one agent, in its head | the graph you wrote | the lead, explicitly, per task |
| Deliverable | chat text | node outputs | files + a four-section report |
| "Done" means | the agent said so | the node finished | the tower verified it |
| Audit trail | scrollback | framework logs | `ledger.jsonl` you can `git diff` |
| Setup | prompt | graph + runtime + infra | `pip install` + one YAML |
| Runs offline / in CI | no | sometimes | yes (`tower demo`) |

## FAQ

**Do I need DSH to use it?** No. DSH is the primary adapter because that is where the pattern came
from; `cli`, `openai` and `mock` follow the same contract.

**Does it run the agents itself?** No. It renders the prompt, calls your adapter, and checks what came
back. The agent runtime stays yours.

**Can agents talk to each other?** No. Hub-and-spoke on purpose: the lead routes, so the task tree
stays inspectable and two roles cannot silently converge on the same file.

**What if a role keeps failing?** `round` increments on every `rework`; when `round > max_rounds` the
tower stops and tells you to escalate instead of looping.

**Is the ledger safe to commit?** Yes — append-only JSONL; committing it puts the audit trail in
`git log`. Add `.tower/` to `.gitignore` if you only want deliverables.

**Where does it write?** Only inside the tower workspace: `roles/<role>/` for deliverables and
`.tower/` for state.

## Docs

| Doc | What's inside |
|---|---|
| [Antigravity 10 Native Modes](docs/antigravity-modes.md) | 10-mode selector matrix, `/plan`, `/goal`, `/boost`, `/run-workflow`, `/teamwork`, `/schedule`, `/browser`, `/learn` & `/modes` web console |
| [Hybrid Swarm mode](docs/swarm.md) | shared board `@mention` wakeup, dynamic sharding, workspace isolation, lossless model switching & verify gate |
| [DSH quickstart](docs/dsh-quickstart.md) | the primary setup, end to end, plus five failure modes it prevents |
| [Architecture](docs/architecture.md) | components, state machine, why files instead of a queue |
| [Adapters](docs/adapters.md) | mock / cli / dsh / openai, and how to add your own |
| [Room, team, deadline](docs/v3-org.md) | guided teams, kickoff, groups, org chart, deadlines, skill library |
| [Borrowed from dsh-superagent](docs/superagent-ideas.md) | the five ideas we adopted, and what we left out |
| [Contributing](CONTRIBUTING.md) | ground rules, PR checklist, adapter guide |

## License

MIT — see [LICENSE](LICENSE).

## Acknowledgements

- The pattern was extracted from a real long-running build on [DeepSeek Harness](https://github.com/),
  then generalised so it works without it.
- The `dsh-tower` bundle follows the harness bundle conventions from the
  [DeepSeek Harness docs](https://github.com/deepseek-ai/deepseek-harness): `dsh.bundle` +
  `cordis.patch.yml` + `ctx.tools.register`.
- Terminal frames in this README are **real command output**, rendered by
  [`docs/assets/build_assets.py`](docs/assets/build_assets.py) — no mock-ups.

## Star History

[![Star History Chart](https://api.star-history.com/svg?repos=evolution301/agent-control-tower&type=Date)](https://star-history.com/#evolution301/agent-control-tower&Date)


Context hygiene: `tower ctx` prints each session's contextPressure (⚠ at ≥50%, John's rule) and the DSH plugin's `tower_compact { session }` forces the native /compact machinery in-process — no extra turn.

DSH ships built-in auto-compaction (`@deepseek-ai/dsh-compaction-basic`, mounted by default). Its threshold lives in `compaction-basic.thresholdRatio` (default **0.8**); set it to **0.5** in your cordis patch for a global auto-compact-at-50% rule — no plugin needed:
```yaml
- id: compaction-basic
  config:
    thresholdRatio: 0.5
```
The plugin's `tower_compact { session }` tool remains the manual one-shot trigger; `tower ctx` still prints live pressure per session.
