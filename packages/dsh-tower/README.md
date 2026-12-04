# dsh-tower

DeepSeek Harness bundle for [agent-control-tower](../../README.md): drive a control tower and all 10
orchestration modes directly from inside a DSH session.

Registers **29 tools** on the harness tool registry (`ctx.tools`) plus **16 chat slash commands**
(2 guide + 14 mode commands) on `ctx.commands`. The tools shell out to the Python CLI (`tower`), so Python remains the single
implementation. **No runtime dependencies.**

## Registered Tools (29)

### Core Control-Tower Tools (19)

| Tool | What it does |
|---|---|
| `tower_kickoff` | open a task group & package (plan / assignments / acceptance / deps) before dispatching |
| `tower_dispatch` | dispatch a brief to a role, return that role's report (`summary` / `files` / `checks` / `open issues`) and the task id |
| `tower_restate_ok` | accept a task's restatement (`restate: true`) and dispatch the work |
| `tower_compact` | force manual context compaction on a DSH session or `role:<name>` (in-process or via gateway RPC) |
| `tower_inbox` | list the reports roles have filed, optionally mark them read |
| `tower_accept` | verify a reported task (files exist, checks carry results, `verify_commands` pass) and accept it — or get the rejection reasons |
| `tower_rework` | send a task back with feedback and re-dispatch it (round + 1) |
| `tower_status` | list the task board |
| `tower_say` | send a bot-to-bot note queued into the peer's session and filed with the lead |
| `tower_relay` | deliver a message to any DSH session (or `'tower'`), optionally watching for a receipt |
| `tower_review` | queue an independent adversarial "break it" review pass over a task |
| `tower_huddle` | open a bounded two-round role huddle and write minutes under `.tower/huddles/` |
| `tower_supervise` | chase every open task past its deadline and recover or nudge overdue roles |
| `tower_skill_save` | distil an accepted (verified) task into `roles/<role>/skills/<slug>.md` |
| `tower_projects` | list registered control-tower projects and show which one is active |
| `tower_use` | switch the active control-tower project pointer without restarting DSH |
| `tower_roles` | list the roles (bots) with their write scope, round budget and wired DSH session id |
| `tower_role_add` | create a role (bot): appends `tower.toml`, writes `roles/<name>/AGENT.md`, wires the session id |
| `tower_role_remove` | unregister a role (bot), optionally deleting its charter directory |

### Native Orchestration & Verification Mode Tools (10)

| Tool | What it does |
|---|---|
| `tower_modes` | list the 10-mode selector matrix or recommend the best mode for a task (`query`) |
| `tower_plan` | `/plan` & `/grill-me` workflow: `grill` -> `answer` -> `draft` -> `approve` -> `execute` (`show`, `list`) |
| `tower_goal` | `/goal` verifiable objective loop: `set` (with `--verify`), `check`, `run` until exit 0, `stop`, `status` |
| `tower_swarm` | `/swarm` hybrid mode: `status`, `title`, `models`, `add` (`inherit`/`share`/`branch`, `--tasks`, `--fork`), `post`, `board`, `model`, `verify` (`--land`), `merge`, `kill`, `monitor` (`--nudge`), `demo` |
| `tower_boost` | `/boost` strict 4-stage debugging & audit gate: `start` -> `reproduce` -> `root-cause` -> `fix` -> independent `review` (`status`) |
| `tower_workflow` | `/run-workflow` Python script (`--script`) or JSON spec (`--spec-json`) fan-out / pipeline / phase runner (`run`, `status`) |
| `tower_teamwork` | `/teamwork` phased roadmap with hard sign-off gates: `create`, `submit` (verifies disk files), `signoff` (`approve`/`rework`), `status` |
| `tower_schedule` | `/schedule` & `/automation` non-blocking Cron & countdown timers: `add`, `tick`, `remove`, `list` |
| `tower_browser` | `/browser` clean-URL dual-viewport (`1440x900` + `390x844`) audit & interactive QA role dispatch (`audit`, `dispatch`, `status`) |
| `tower_learn` | `/learn` reusable Markdown playbook persistence (`add`, `search`, `list`) & context compaction check (`hygiene`) |

## Chat Slash Commands (16: 2 Guide + 14 Mode Commands)

Mounted automatically on hosts that expose `ctx.commands` (degrades to a clean no-op in headless environments):

| Slash Command | CLI Mapping |
|---|---|
| `/tower-guide` · `/塔台引导` | `tower doctor` live 4-binding checklist |
| `/tower-modes [text]` · `/模式选型 [text]` | `tower modes` (or `tower modes recommend <text>`) |
| `/plan [brief]` · `/grill-me [brief]` | `tower plan grill <brief>` if non-empty, else `tower plan list` |
| `/goal [objective]` | `tower goal set <objective>` if non-empty, else `tower goal status` |
| `/swarm [@msg]` | `tower swarm post <@msg>` when starting with `@`, else `tower swarm status` |
| `/boost [brief]` | `tower boost start <brief>` if non-empty, else `tower boost status` |
| `/run-workflow [script]` | `tower workflow run --script <script>` if non-empty, else `tower workflow status` |
| `/teamwork` | `tower teamwork status` |
| `/schedule` · `/automation` | `tower schedule list` |
| `/browser [url]` | `tower browser audit <url> --clean-url` for `http(s)://...`, else `tower browser status` |
| `/learn [query]` | `tower learn search <query>` if non-empty, else `tower learn list` |
| `/compact-check` | `tower learn hygiene` (avoids colliding with DSH built-in `/compact`) |

## Install

### Prerequisites

- **DSH 0.2.1-rc.5 or newer**, desktop app or CLI. The bundle declares `engines.dsh`, so an
  incompatible harness now refuses it with an explicit message instead of failing at mount time.
- **The Python package on the `PATH` of the process that runs DSH.** Every tool shells out to
  `tower`; installing it into a virtualenv you never activate for DSH makes every call fail with
  `spawn tower ENOENT`.

  ```sh
  python -m pip install agent-control-tower     # or: pip install -e /path/to/agent-control-tower
  tower init .                                  # once, in your project
  ```

### DSH desktop app

The desktop app owns its profile: `dsh plugin --profile desktop ...` refuses with
`profile "desktop" is managed exclusively by the Electron application`. Two working routes:

1. **Plugins page (preferred).** Install the bundle from this checkout through the app's plugin
   manager, then restart the app.
2. **Hand-install into `~/.dsh/profiles/desktop`**:
   - copy the package to `~/.dsh/profiles/desktop/node_modules/dsh-tower` as a **real directory**
     (the loader resolves bundles through the profile's `node_modules`; do not leave a symlink),
   - add `"dsh-tower"` to `dsh.profile.bundles` in the profile's `package.json`, plus a
     `"dsh-tower": "file:..."` entry under `dependencies` so a later `pnpm install` keeps resolving
     the local checkout,
   - restart the app and check the tool list for the 29 `tower_*` tools.

### DSH CLI profiles

```sh
dsh plugin --profile <name> add ./packages/dsh-tower
```

The bundle row is inserted by [`cordis.patch.yml`](cordis.patch.yml) as `id: tower`.

### If the tools never appear

A bundle that throws inside `apply()` — for example a tool schema the harness rejects — fails to
mount **silently**: no tools, no dialog. Boot the profile from a terminal and read stderr, which is
where the harness prints `tower (dsh-tower): ...`:

```sh
deepseek-harness/resources/runtime/cli/bin/dsh.cmd --profile <profile>
```

To inspect one profile in isolation, copy its `package.json` + `cordis.patch.yml` into a scratch
`DSH_HOME`, boot it there and keep the terminal output.

## Configuration

All optional; set them in the profile's `cordis.patch.yml` as a later layer targeting `id: tower`:

```yaml
- id: tower
  config:
    workspace: C:/abs/path/to/project   # default: process.cwd()
    towerBin: tower                     # default: "tower"
    # python: python3                   # with towerBin: "__python__" -> python -m control_tower
    timeoutMs: 1800000                  # per-call timeout (30 min)
```

The desktop app hot-reloads `cordis.patch.yml`, so configuration changes apply without a restart;
changes to the bundle list itself (or to this package's code) need one.

If no `tower.toml` / `tower.yaml` / `tower.json` is found in `workspace`, workspace-bound tools fail
with an actionable error instead of inventing results.

## Example: a lease-style loop from a DSH session

1. `tower_modes { query: "parallel refactor across 4 independent modules" }` — check which mode fits.
2. `tower_plan { action: "grill", brief: "Refactor auth & billing modules" }` — surface boundary questions first.
3. `tower_dispatch { role: "frontend", brief: "Rework the hero: two-column, image frame, proof band. Deliver before/after screenshots at 1440 and 390." }`
4. `tower_inbox {}` — see what came back.
5. `tower_accept { task: "T-0001" }` — verifies; if it fails you get the reasons.
6. `tower_rework { task: "T-0001", note: "Checks list no results; re-run the suite" }` — when it is not good enough.

The DSH session never has to paste briefs between windows, and "done" has to survive verification.

## Why a bundle and not a skill

The value here is *state*, not prompts: tasks, plans, goals, swarm worktrees, boost stages,
schedules, browser reports, and a verifier. Skins/skills cannot hold that between sessions; a bundle
can, because the tools below it are plain files.

## License

MIT
