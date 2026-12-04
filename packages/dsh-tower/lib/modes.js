/**
 * Native orchestration & verification mode tools + slash commands for dsh-tower.
 *
 * Wraps the 10 Antigravity-style modes exposed by the `tower` CLI:
 *   tower_modes     mode selector matrix & deterministic recommendation
 *   tower_plan      /plan & /grill-me boundary interview, draft, approval & execution
 *   tower_goal      /goal autonomous verify-loop until green
 *   tower_swarm     /swarm shared board, dynamic sharding, worktree isolation & verify gate
 *   tower_boost     /boost 4-stage bug reproduction, root-cause, fix & independent review
 *   tower_workflow  /run-workflow parallel / pipeline / phase orchestration
 *   tower_teamwork  /teamwork multi-phase milestone tracker with sign-off gates
 *   tower_schedule  /schedule & /automation non-blocking Cron & countdown timers
 *   tower_browser   /browser dual-viewport (1440x900 + 390x844) clean-URL QA & dispatch
 *   tower_learn     /learn reusable playbook lessons & context compaction hygiene
 *
 * Every tool is built via `tool({...})` from `../index.js` so parameter and
 * output schemas strictly satisfy DSH's `assertSupportedJsonSchema` contract.
 *
 * @module
 */

import {
  assertWorkspace,
  recordBinding,
  runTower,
  runTowerText,
  targetWorkspace,
  textOut,
  tool,
  workspaceLine,
} from '../index.js'

const TEXT_OUTPUT_SCHEMA = {
  type: 'object',
  additionalProperties: true,
  properties: {
    text: { type: 'string', required: true },
  },
}

function stringList(value) {
  return Array.isArray(value) ? value.map((item) => String(item)).filter(Boolean) : []
}

function formatJsonFallback(aim, headline, data) {
  if (typeof data === 'string') {
    return [aim, headline, data].filter(Boolean).join('\n')
  }
  const body = data !== undefined ? JSON.stringify(data, null, 2) : ''
  return [aim, headline, body].filter(Boolean).join('\n')
}

/** 1. `tower_modes`: mode selector matrix & task-to-mode recommendation. */
export function modesTool(cfg) {
  return tool({
    name: 'tower_modes',
    description:
      'List the 10 orchestration modes in the selector matrix, or pass `query` to get a deterministic mode recommendation (single vs /plan vs /goal vs /swarm vs /boost vs /run-workflow vs /teamwork vs /schedule vs /browser vs /learn) before spinning up agents.',
    parameters: {
      query: {
        type: 'string',
        description: 'Optional task description; when provided runs `tower modes recommend <query> --json`.',
      },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      const query = typeof args.query === 'string' ? args.query.trim() : ''
      const argv = query ? ['modes', 'recommend', query, '--json'] : ['modes', '--json']
      const { data } = await runTower(cfg, argv)
      if (typeof data === 'string') return { ok: true, data, text: data }
      if (data?.recommended) {
        const lines = [
          `recommended: ${data.recommended}${data.slash ? ` (${data.slash})` : ''}`,
          data.reason ? `reason: ${data.reason}` : '',
          data.cli_hint ? `cli: ${data.cli_hint}` : '',
        ].filter(Boolean)
        return { ok: true, data, text: lines.join('\n') }
      }
      if (Array.isArray(data?.matrix)) {
        const lines = [
          `modes (${data.count ?? data.matrix.length}):`,
          ...data.matrix.map(
            (m) => `- ${m.id} (${m.slash ?? ''}): ${m.scenario_zh ?? m.principle_zh ?? ''} -> ${m.cli_hint ?? ''}`,
          ),
        ]
        return { ok: true, data, text: lines.join('\n') }
      }
      return { ok: true, data, text: JSON.stringify(data, null, 2) }
    },
    presentCall(args = {}) {
      return {
        card: 'command',
        title: args.query ? `tower modes recommend` : 'tower modes',
        kind: 'other',
      }
    },
  })
}

/** 2. `tower_plan`: `/plan` & `/grill-me` design interview, step plan, sign-off & execution. */
export function planTool(cfg) {
  return tool({
    name: 'tower_plan',
    description:
      'Manage `/plan` and `/grill-me` workflows: clarify design boundaries (`grill` -> `answer`), draft ordered steps (`draft`), require explicit approval (`approve`), and execute an approved plan (`execute` via swarm or dispatch), or inspect plans (`show`, `list`).',
    parameters: {
      action: {
        type: 'string',
        required: true,
        description: "Plan action: 'grill' | 'answer' | 'draft' | 'approve' | 'execute' | 'show' | 'list'.",
      },
      brief: { type: 'string', description: 'Task or architecture brief (used by grill and draft).' },
      plan_id: { type: 'string', description: 'Plan identifier, e.g. PL-0001.' },
      title: { type: 'string', description: 'Optional short plan title (used by grill and draft).' },
      steps: {
        type: 'array',
        items: { type: 'string' },
        description: 'Ordered step titles (used by draft -> `--steps ...`).',
      },
      answers_json: {
        type: 'string',
        description: 'JSON string mapping or listing answers to grill questions (used by answer -> `--answers-json`).',
      },
      via: {
        type: 'string',
        description: "Execution backend for execute: 'swarm' | 'dispatch'.",
      },
      role: { type: 'string', description: 'Target role name when executing with via="dispatch".' },
      note: { type: 'string', description: 'Optional approval note (used by approve -> `--note`).' },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      assertWorkspace(cfg)
      const aim = workspaceLine(cfg)
      const action = String(args.action ?? '').trim()
      const steps = stringList(args.steps)
      let argv
      switch (action) {
        case 'grill':
          argv = ['plan', 'grill', String(args.brief ?? '')]
          if (args.title) argv.push('--title', String(args.title))
          argv.push('--json')
          break
        case 'answer':
          argv = [
            'plan',
            'answer',
            String(args.plan_id ?? ''),
            '--answers-json',
            String(args.answers_json ?? '{}'),
            '--json',
          ]
          break
        case 'draft':
          argv = ['plan', 'draft', String(args.brief ?? '')]
          if (steps.length) argv.push('--steps', ...steps)
          if (args.title) argv.push('--title', String(args.title))
          if (args.plan_id) argv.push('--plan-id', String(args.plan_id))
          argv.push('--json')
          break
        case 'approve':
          argv = ['plan', 'approve', String(args.plan_id ?? '')]
          if (args.note) argv.push('--note', String(args.note))
          argv.push('--json')
          break
        case 'execute':
          argv = ['plan', 'execute', String(args.plan_id ?? '')]
          if (args.via) argv.push('--via', String(args.via))
          if (args.role) argv.push('--role', String(args.role))
          argv.push('--json')
          break
        case 'show':
          argv = ['plan', 'show', String(args.plan_id ?? ''), '--json']
          break
        case 'list':
          argv = ['plan', 'list', '--json']
          break
        default:
          throw new Error(
            `unknown tower_plan action '${action}'; expected grill|answer|draft|approve|execute|show|list`,
          )
      }
      recordBinding(targetWorkspace(cfg), 'plan')
      const { data } = await runTower(cfg, argv)
      const plan = data?.plan ?? data
      const headline =
        plan?.id && plan?.status ? `plan ${plan.id} [${plan.status}]${plan.title ? ` — ${plan.title}` : ''}` : ''
      return { ok: true, data, text: formatJsonFallback(aim, headline, data) }
    },
    presentCall(args = {}) {
      return { card: 'command', title: `tower plan ${args.action ?? ''}`.trim(), kind: 'other' }
    },
  })
}

/** 3. `tower_goal`: `/goal` verifiable autonomous convergence loop. */
export function goalTool(cfg) {
  return tool({
    name: 'tower_goal',
    description:
      'Drive `/goal` long-running verifiable objectives: define a goal with mandatory verification commands (`set`), run verification checks (`check`), iterate role fixes until all checks exit 0 (`run`), halt a goal (`stop`), or inspect status (`status`).',
    parameters: {
      action: {
        type: 'string',
        required: true,
        description: "Goal action: 'set' | 'check' | 'run' | 'stop' | 'status'.",
      },
      objective: { type: 'string', description: 'Concrete objective description (for set).' },
      goal_id: { type: 'string', description: 'Goal identifier, e.g. GL-0001.' },
      verify: {
        type: 'array',
        items: { type: 'string' },
        description: 'Verification shell commands that must exit 0 (`--verify ...`).',
      },
      role: { type: 'string', description: 'Role dispatched to repair failing checks (`--role`).' },
      max_iter: { type: 'integer', description: 'Maximum repair iterations (`--max-iter`).' },
      reason: { type: 'string', description: 'Stop reason (`--reason`).' },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      assertWorkspace(cfg)
      const aim = workspaceLine(cfg)
      const action = String(args.action ?? '').trim()
      const verify = stringList(args.verify)
      let argv
      switch (action) {
        case 'set':
          argv = ['goal', 'set', String(args.objective ?? '')]
          if (verify.length) argv.push('--verify', ...verify)
          if (args.role) argv.push('--role', String(args.role))
          if (args.max_iter !== undefined && args.max_iter !== null) {
            argv.push('--max-iter', String(args.max_iter))
          }
          argv.push('--json')
          break
        case 'check':
          argv = ['goal', 'check']
          if (args.goal_id) argv.push(String(args.goal_id))
          argv.push('--json')
          break
        case 'run':
          argv = ['goal', 'run']
          if (args.goal_id) argv.push(String(args.goal_id))
          if (args.role) argv.push('--role', String(args.role))
          if (args.max_iter !== undefined && args.max_iter !== null) {
            argv.push('--max-iter', String(args.max_iter))
          }
          argv.push('--json')
          break
        case 'stop':
          argv = ['goal', 'stop']
          if (args.goal_id) argv.push(String(args.goal_id))
          if (args.reason) argv.push('--reason', String(args.reason))
          argv.push('--json')
          break
        case 'status':
          argv = ['goal', 'status']
          if (args.goal_id) argv.push(String(args.goal_id))
          argv.push('--json')
          break
        default:
          throw new Error(`unknown tower_goal action '${action}'; expected set|check|run|stop|status`)
      }
      recordBinding(targetWorkspace(cfg), 'goal')
      const { data } = await runTower(cfg, argv)
      const goal = data?.goal ?? data
      const headline =
        goal?.id && goal?.status ? `goal ${goal.id} [${goal.status}]${goal.objective ? ` — ${goal.objective}` : ''}` : ''
      return { ok: true, data, text: formatJsonFallback(aim, headline, data) }
    },
    presentCall(args = {}) {
      return { card: 'command', title: `tower goal ${args.action ?? ''}`.trim(), kind: 'other' }
    },
  })
}

/** 4. `tower_swarm`: `/swarm` shared message board, worker sharding, worktree isolation & verify gate. */
export function swarmTool(cfg) {
  return tool({
    name: 'tower_swarm',
    description:
      'Drive Hybrid `/swarm` mode: inspect roster & board (`status`, `board`, `models`), set swarm title (`title`), spawn isolated/sharded workers (`add`), post `@mention`/`@all` messages (`post`), switch worker models keeping history (`model`), verify & land branches (`verify`, `merge`), dismiss workers (`kill`), run stall watchdog (`monitor`), or run the offline `demo`.',
    parameters: {
      action: {
        type: 'string',
        required: true,
        description:
          "Swarm action: 'status' | 'title' | 'models' | 'add' | 'post' | 'board' | 'model' | 'verify' | 'merge' | 'kill' | 'monitor' | 'demo'.",
      },
      name: { type: 'string', description: 'Worker name (for add, model, verify, merge, kill) or title fallback.' },
      brief: { type: 'string', description: 'Public worker assignment brief (for add -> `--brief`).' },
      message: { type: 'string', description: 'Board message with @mentions (for post, or title text for title).' },
      model: { type: 'string', description: 'Model identifier, e.g. openai:deepseek-chat (for add or model switch).' },
      adapter: { type: 'string', description: 'Backend adapter: mock | cli | openai | dsh (for add -> `--adapter`).' },
      workspace_mode: {
        type: 'string',
        description: "Workspace isolation mode for add (`--workspace`): 'inherit' | 'share' | 'branch'.",
      },
      fork: { type: 'string', description: 'Existing member name or "coordinator" to fork history from (`--fork`).' },
      n: { type: 'integer', description: 'Number of homogeneous worker copies to spawn (`--n`).' },
      tasks: {
        type: 'array',
        items: { type: 'string' },
        description: 'Per-worker slice targets for sharded add (`--tasks ...`).',
      },
      reason: { type: 'string', description: 'Reason recorded when switching models (`--reason`).' },
      land: { type: 'boolean', description: 'Auto-merge isolated workspace on verify or kill (`--land`).' },
      force: { type: 'boolean', description: 'Force kill even with unmerged changes (`--force`).' },
      nudge: { type: 'boolean', description: 'Auto-nudge stalled workers during monitor (`--nudge`).' },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      assertWorkspace(cfg)
      const aim = workspaceLine(cfg)
      const action = String(args.action ?? '').trim()
      const tasks = stringList(args.tasks)
      let argv
      switch (action) {
        case 'status':
          argv = ['swarm', 'status', '--json']
          break
        case 'title':
          argv = ['swarm', 'title', String(args.message ?? args.brief ?? args.name ?? ''), '--json']
          break
        case 'models':
          argv = ['swarm', 'models', '--json']
          break
        case 'add':
          argv = ['swarm', 'add', String(args.name ?? ''), '--brief', String(args.brief ?? '')]
          if (args.model) argv.push('--model', String(args.model))
          if (args.adapter) argv.push('--adapter', String(args.adapter))
          if (args.workspace_mode) argv.push('--workspace', String(args.workspace_mode))
          if (args.fork) argv.push('--fork', String(args.fork))
          if (args.n !== undefined && args.n !== null) argv.push('--n', String(args.n))
          if (tasks.length) argv.push('--tasks', ...tasks)
          argv.push('--json')
          break
        case 'post':
          argv = ['swarm', 'post', String(args.message ?? ''), '--json']
          break
        case 'board':
          argv = ['swarm', 'board', '--json']
          break
        case 'model':
          argv = ['swarm', 'model', String(args.name ?? ''), String(args.model ?? '')]
          if (args.reason) argv.push('--reason', String(args.reason))
          argv.push('--json')
          break
        case 'verify':
          argv = ['swarm', 'verify', String(args.name ?? '')]
          if (args.land) argv.push('--land')
          argv.push('--json')
          break
        case 'merge':
          argv = ['swarm', 'merge', String(args.name ?? ''), '--json']
          break
        case 'kill':
          argv = ['swarm', 'kill', String(args.name ?? '')]
          if (args.land) argv.push('--land')
          if (args.force) argv.push('--force')
          argv.push('--json')
          break
        case 'monitor':
          argv = ['swarm', 'monitor']
          if (args.nudge) argv.push('--nudge')
          argv.push('--json')
          break
        case 'demo':
          argv = ['swarm', 'demo', '--json']
          break
        default:
          throw new Error(
            `unknown tower_swarm action '${action}'; expected status|title|models|add|post|board|model|verify|merge|kill|monitor|demo`,
          )
      }
      recordBinding(targetWorkspace(cfg), 'swarm')
      const { data } = await runTower(cfg, argv)
      let headline = ''
      if (data && typeof data === 'object' && data.counts) {
        const c = data.counts
        headline = `swarm "${data.title ?? ''}" — working=${c.working ?? 0} waiting=${c.waiting ?? 0} stopped=${c.stopped ?? 0} killed=${c.killed ?? 0} messages=${c.messages ?? 0}`
      }
      return { ok: true, data, text: formatJsonFallback(aim, headline, data) }
    },
    presentCall(args = {}) {
      return { card: 'command', title: `tower swarm ${args.action ?? ''}`.trim(), kind: 'other' }
    },
  })
}

/** 5. `tower_boost`: `/boost` strict 4-stage bug reproduction, root-cause, fix & independent review. */
export function boostTool(cfg) {
  return tool({
    name: 'tower_boost',
    description:
      'Enforce the `/boost` 4-stage deep debugging & pre-release audit state machine: `start` -> `reproduce` (with real command output) -> `root-cause` (hypothesis) -> `fix` (verified command exit 0) -> independent `review` (reviewer != author), or check `status`.',
    parameters: {
      action: {
        type: 'string',
        required: true,
        description: "Boost action: 'start' | 'reproduce' | 'root-cause' | 'fix' | 'review' | 'status'.",
      },
      boost_id: { type: 'string', description: 'Boost session id, e.g. BS-0001.' },
      brief: { type: 'string', description: 'Bug description or audit target (for start).' },
      role: { type: 'string', description: 'Author role owning reproduction & fix (`--role`).' },
      reviewer: { type: 'string', description: 'Independent reviewer role, must differ from author (`--reviewer`).' },
      cmd: { type: 'string', description: 'Reproduction or fix verification command (`--cmd`).' },
      output: { type: 'string', description: 'Captured command output (`--output`).' },
      hypothesis: { type: 'string', description: 'Confirmed root-cause explanation (`--hypothesis`).' },
      files: {
        type: 'array',
        items: { type: 'string' },
        description: 'Files implicated or modified (`--files ...`).',
      },
      verdict: { type: 'string', description: "Independent review verdict: 'pass' | 'fail' (`--verdict`)." },
      note: { type: 'string', description: 'Review note or rework reason (`--note`).' },
      run: { type: 'boolean', description: 'Execute `cmd` / `verify_commands` live in workspace (`--run`).' },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      assertWorkspace(cfg)
      const aim = workspaceLine(cfg)
      const action = String(args.action ?? '').trim()
      const files = stringList(args.files)
      let argv
      switch (action) {
        case 'start':
          argv = ['boost', 'start', String(args.brief ?? '')]
          if (args.role) argv.push('--role', String(args.role))
          if (args.reviewer) argv.push('--reviewer', String(args.reviewer))
          argv.push('--json')
          break
        case 'reproduce':
          argv = ['boost', 'reproduce', String(args.boost_id ?? '')]
          if (args.cmd) argv.push('--cmd', String(args.cmd))
          if (args.output) argv.push('--output', String(args.output))
          if (args.run) argv.push('--run')
          argv.push('--json')
          break
        case 'root-cause':
          argv = ['boost', 'root-cause', String(args.boost_id ?? '')]
          if (args.hypothesis) argv.push('--hypothesis', String(args.hypothesis))
          if (files.length) argv.push('--files', ...files)
          argv.push('--json')
          break
        case 'fix':
          argv = ['boost', 'fix', String(args.boost_id ?? '')]
          if (args.cmd) argv.push('--cmd', String(args.cmd))
          if (args.output) argv.push('--output', String(args.output))
          if (args.run) argv.push('--run')
          if (files.length) argv.push('--files', ...files)
          argv.push('--json')
          break
        case 'review':
          argv = ['boost', 'review', String(args.boost_id ?? '')]
          if (args.verdict) argv.push('--verdict', String(args.verdict))
          if (args.reviewer) argv.push('--reviewer', String(args.reviewer))
          if (args.note) argv.push('--note', String(args.note))
          if (args.run) argv.push('--run')
          argv.push('--json')
          break
        case 'status':
          argv = ['boost', 'status']
          if (args.boost_id) argv.push(String(args.boost_id))
          argv.push('--json')
          break
        default:
          throw new Error(
            `unknown tower_boost action '${action}'; expected start|reproduce|root-cause|fix|review|status`,
          )
      }
      recordBinding(targetWorkspace(cfg), 'boost')
      const { data } = await runTower(cfg, argv)
      const boost = data?.boost ?? data
      const stage = boost?.stage ?? boost?.status
      const headline = boost?.id && stage ? `boost ${boost.id} [${stage}]` : ''
      return { ok: true, data, text: formatJsonFallback(aim, headline, data) }
    },
    presentCall(args = {}) {
      return { card: 'command', title: `tower boost ${args.action ?? ''}`.trim(), kind: 'other' }
    },
  })
}

/** 6. `tower_workflow`: `/run-workflow` deterministic Python script or JSON spec fan-out/pipeline runner. */
export function workflowTool(cfg) {
  return tool({
    name: 'tower_workflow',
    description:
      'Execute `/run-workflow` multi-stage pipelines and parallel fan-outs from a Python workflow script (`--script`) or declarative JSON spec (`--spec-json`), or inspect workflow execution traces (`status`).',
    parameters: {
      action: {
        type: 'string',
        required: true,
        description: "Workflow action: 'run' | 'status'.",
      },
      script: { type: 'string', description: 'Path to a Python workflow script (`--script`).' },
      spec_json: {
        type: 'string',
        description: 'Inline JSON workflow specification with step/parallel/pipeline/phase nodes (`--spec-json`).',
      },
      name: { type: 'string', description: 'Optional human-readable workflow run label (`--name`).' },
      wf_id: { type: 'string', description: 'Workflow run id for status lookup, e.g. WF-0001.' },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      assertWorkspace(cfg)
      const aim = workspaceLine(cfg)
      const action = String(args.action ?? '').trim()
      let argv
      switch (action) {
        case 'run':
          argv = ['workflow', 'run']
          if (args.script) argv.push('--script', String(args.script))
          if (args.spec_json) argv.push('--spec-json', String(args.spec_json))
          if (args.name) argv.push('--name', String(args.name))
          argv.push('--json')
          break
        case 'status':
          argv = ['workflow', 'status']
          if (args.wf_id) argv.push(String(args.wf_id))
          argv.push('--json')
          break
        default:
          throw new Error(`unknown tower_workflow action '${action}'; expected run|status`)
      }
      recordBinding(targetWorkspace(cfg), 'workflow')
      const { data } = await runTower(cfg, argv)
      const wf = data?.workflow ?? data
      const headline = wf?.id ? `workflow ${wf.id} [${wf.status ?? (wf.ok ? 'ok' : 'failed')}]` : ''
      return { ok: true, data, text: formatJsonFallback(aim, headline, data) }
    },
    presentCall(args = {}) {
      return { card: 'command', title: `tower workflow ${args.action ?? ''}`.trim(), kind: 'other' }
    },
  })
}

/** 7. `tower_teamwork`: `/teamwork` phased delivery with hard milestone sign-off gates. */
export function teamworkTool(cfg) {
  return tool({
    name: 'tower_teamwork',
    description:
      'Coordinate `/teamwork` multi-phase roadmaps: `create` phases (Phase 1 active, Phase 2..N locked), `submit` phase deliverables (verifies claimed files exist on disk), `signoff` to approve & unlock the next phase or send back for rework, and check `status`.',
    parameters: {
      action: {
        type: 'string',
        required: true,
        description: "Teamwork action: 'create' | 'submit' | 'signoff' | 'status'.",
      },
      tw_id: { type: 'string', description: 'Teamwork project id, e.g. TW-0001.' },
      title: { type: 'string', description: 'Project title (for create).' },
      phases: {
        type: 'array',
        items: { type: 'string' },
        description: 'Ordered phase titles for create (`--phases ...`).',
      },
      phase: { type: 'integer', description: '1-based phase index for submit and signoff (`--phase`).' },
      summary: { type: 'string', description: 'Phase deliverable summary for submit (`--summary`).' },
      files: {
        type: 'array',
        items: { type: 'string' },
        description: 'Delivered workspace files verified on disk during submit (`--files ...`).',
      },
      verdict: { type: 'string', description: "Sign-off decision: 'approve' | 'rework' (`--verdict`)." },
      note: { type: 'string', description: 'Sign-off review note (`--note`).' },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      assertWorkspace(cfg)
      const aim = workspaceLine(cfg)
      const action = String(args.action ?? '').trim()
      const phases = stringList(args.phases)
      const files = stringList(args.files)
      let argv
      switch (action) {
        case 'create':
          argv = ['teamwork', 'create', String(args.title ?? '')]
          if (phases.length) argv.push('--phases', ...phases)
          argv.push('--json')
          break
        case 'submit':
          argv = ['teamwork', 'submit', String(args.tw_id ?? '')]
          if (args.phase !== undefined && args.phase !== null) argv.push('--phase', String(args.phase))
          if (args.summary) argv.push('--summary', String(args.summary))
          if (files.length) argv.push('--files', ...files)
          argv.push('--json')
          break
        case 'signoff':
          argv = ['teamwork', 'signoff', String(args.tw_id ?? '')]
          if (args.phase !== undefined && args.phase !== null) argv.push('--phase', String(args.phase))
          if (args.verdict) argv.push('--verdict', String(args.verdict))
          if (args.note) argv.push('--note', String(args.note))
          argv.push('--json')
          break
        case 'status':
          argv = ['teamwork', 'status']
          if (args.tw_id) argv.push(String(args.tw_id))
          argv.push('--json')
          break
        default:
          throw new Error(`unknown tower_teamwork action '${action}'; expected create|submit|signoff|status`)
      }
      recordBinding(targetWorkspace(cfg), 'teamwork')
      const { data } = await runTower(cfg, argv)
      const tw = data?.teamwork ?? data
      const headline = tw?.id && tw?.status ? `teamwork ${tw.id} [${tw.status}]${tw.title ? ` — ${tw.title}` : ''}` : ''
      return { ok: true, data, text: formatJsonFallback(aim, headline, data) }
    },
    presentCall(args = {}) {
      return { card: 'command', title: `tower teamwork ${args.action ?? ''}`.trim(), kind: 'other' }
    },
  })
}

/** 8. `tower_schedule`: `/schedule` & `/automation` non-blocking Cron & countdown timers. */
export function scheduleTool(cfg) {
  return tool({
    name: 'tower_schedule',
    description:
      'Manage `/schedule` and `/automation` non-blocking recurring Cron jobs and one-shot countdown timers (never sleeps in shell): `add` a schedule targeting inbox/swarm/dispatch/cmd, `tick` due jobs, `remove` a schedule, or `list` schedules.',
    parameters: {
      action: {
        type: 'string',
        required: true,
        description: "Schedule action: 'add' | 'tick' | 'remove' | 'list'.",
      },
      name: { type: 'string', description: 'Schedule label (for add).' },
      target: {
        type: 'string',
        description: 'Execution target (`--action`): "inbox", "swarm:@all", "dispatch:<role>", or "cmd:<shell>".',
      },
      cron: { type: 'string', description: '5-field Cron expression for recurring runs (`--cron`).' },
      delay: { type: 'string', description: 'Relative delay for one-shot timer, e.g. "10m", "2h" (`--in`).' },
      prompt: { type: 'string', description: 'Message or brief delivered when triggered (`--prompt`).' },
      sched_id: { type: 'string', description: 'Schedule id to remove, e.g. SC-0001.' },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      assertWorkspace(cfg)
      const aim = workspaceLine(cfg)
      const action = String(args.action ?? '').trim()
      let argv
      switch (action) {
        case 'add':
          argv = ['schedule', 'add', String(args.name ?? '')]
          if (args.target) argv.push('--action', String(args.target))
          if (args.cron) argv.push('--cron', String(args.cron))
          if (args.delay) argv.push('--in', String(args.delay))
          if (args.prompt) argv.push('--prompt', String(args.prompt))
          argv.push('--json')
          break
        case 'tick':
          argv = ['schedule', 'tick', '--json']
          break
        case 'remove':
          argv = ['schedule', 'remove', String(args.sched_id ?? ''), '--json']
          break
        case 'list':
          argv = ['schedule', 'list', '--json']
          break
        default:
          throw new Error(`unknown tower_schedule action '${action}'; expected add|tick|remove|list`)
      }
      recordBinding(targetWorkspace(cfg), 'schedule')
      const { data } = await runTower(cfg, argv)
      const sc = data?.schedule ?? data
      const headline = sc?.id && sc?.status ? `schedule ${sc.id} [${sc.status}]` : ''
      return { ok: true, data, text: formatJsonFallback(aim, headline, data) }
    },
    presentCall(args = {}) {
      return { card: 'command', title: `tower schedule ${args.action ?? ''}`.trim(), kind: 'other' }
    },
  })
}

/** 9. `tower_browser`: `/browser` dual-viewport (1440x900 + 390x844) clean-URL QA & interactive dispatch. */
export function browserTool(cfg) {
  return tool({
    name: 'tower_browser',
    description:
      'Run `/browser` visual & SEO verification: `audit` a clean URL (HTTP status, H1/img/duplicate JSON-LD checks + headless Desktop 1440x900 & Mobile 390x844 screenshots), `dispatch` an interactive browser-QA contract to a role, or inspect `status`.',
    parameters: {
      action: {
        type: 'string',
        required: true,
        description: "Browser action: 'audit' | 'dispatch' | 'status'.",
      },
      url: { type: 'string', description: 'Target page URL (for audit and dispatch).' },
      brief: { type: 'string', description: 'Interactive browser verification brief (`--brief`).' },
      role: { type: 'string', description: 'Role to receive browser QA dispatch (`--role`).' },
      clean_url: {
        type: 'boolean',
        description: 'Strip UTM/cache-busting query params before auditing (`--clean-url` when true, `--no-clean-url` when false).',
      },
      br_id: { type: 'string', description: 'Browser run id for status lookup, e.g. BR-0001.' },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      assertWorkspace(cfg)
      const aim = workspaceLine(cfg)
      const action = String(args.action ?? '').trim()
      let argv
      switch (action) {
        case 'audit':
          argv = ['browser', 'audit', String(args.url ?? '')]
          if (args.clean_url === false) argv.push('--no-clean-url')
          else if (args.clean_url) argv.push('--clean-url')
          argv.push('--json')
          break
        case 'dispatch':
          argv = ['browser', 'dispatch', String(args.url ?? '')]
          if (args.brief) argv.push('--brief', String(args.brief))
          if (args.role) argv.push('--role', String(args.role))
          argv.push('--json')
          break
        case 'status':
          argv = ['browser', 'status']
          if (args.br_id) argv.push(String(args.br_id))
          argv.push('--json')
          break
        default:
          throw new Error(`unknown tower_browser action '${action}'; expected audit|dispatch|status`)
      }
      recordBinding(targetWorkspace(cfg), 'browser')
      const { data } = await runTower(cfg, argv)
      const br = data?.report ?? data
      const headline =
        br?.id ? `browser ${br.id}${br.http_status ? ` [HTTP ${br.http_status}]` : ''}` : ''
      return { ok: true, data, text: formatJsonFallback(aim, headline, data) }
    },
    presentCall(args = {}) {
      return { card: 'command', title: `tower browser ${args.action ?? ''}`.trim(), kind: 'other' }
    },
  })
}

/** 10. `tower_learn`: `/learn` pitfall persistence & `/compact` context hygiene check. */
export function learnTool(cfg) {
  return tool({
    name: 'tower_learn',
    description:
      'Persist pitfalls and fixes via `/learn` (`add` writes a reusable Markdown playbook card into the tower/role skill library, `search` and `list` query lessons) and inspect context pressure (`hygiene` recommends when to `/compact` around ~150k tokens).',
    parameters: {
      action: {
        type: 'string',
        required: true,
        description: "Learn action: 'add' | 'search' | 'list' | 'hygiene'.",
      },
      title: { type: 'string', description: 'Lesson title (for add).' },
      problem: { type: 'string', description: 'Symptom or pitfall encountered (`--problem`).' },
      fix: { type: 'string', description: 'Verified resolution or rule (`--fix`).' },
      cause: { type: 'string', description: 'Underlying root cause (`--cause`).' },
      role: { type: 'string', description: 'Optional role whose skill index should also receive this lesson (`--role`).' },
      query: { type: 'string', description: 'Search keyword (for search).' },
      threshold: { type: 'integer', description: 'Context pressure warning threshold percent (`--threshold`).' },
    },
    output: {
      schema: TEXT_OUTPUT_SCHEMA,
      render: (_args, value) => textOut(value.text),
    },
    async execute(args = {}) {
      assertWorkspace(cfg)
      const aim = workspaceLine(cfg)
      const action = String(args.action ?? '').trim()
      let argv
      switch (action) {
        case 'add':
          argv = ['learn', 'add', String(args.title ?? '')]
          if (args.problem) argv.push('--problem', String(args.problem))
          if (args.fix) argv.push('--fix', String(args.fix))
          if (args.cause) argv.push('--cause', String(args.cause))
          if (args.role) argv.push('--role', String(args.role))
          argv.push('--json')
          break
        case 'search':
          argv = ['learn', 'search']
          if (args.query) argv.push(String(args.query))
          argv.push('--json')
          break
        case 'list':
          argv = ['learn', 'list', '--json']
          break
        case 'hygiene':
          argv = ['learn', 'hygiene']
          if (args.threshold !== undefined && args.threshold !== null) {
            argv.push('--threshold', String(args.threshold))
          }
          argv.push('--json')
          break
        default:
          throw new Error(`unknown tower_learn action '${action}'; expected add|search|list|hygiene`)
      }
      recordBinding(targetWorkspace(cfg), 'learn')
      const { data } = await runTower(cfg, argv)
      const headline =
        data?.slug ? `lesson ${data.slug} saved` : data?.needs_compact !== undefined ? `hygiene needs_compact=${data.needs_compact}` : ''
      return { ok: true, data, text: formatJsonFallback(aim, headline, data) }
    },
    presentCall(args = {}) {
      return { card: 'command', title: `tower learn ${args.action ?? ''}`.trim(), kind: 'other' }
    },
  })
}

export const MODE_TOOL_FACTORIES = [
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
]

function makeCliCommandHandler(cfg, label, buildArgv) {
  return async (invocation) => {
    const raw = String(invocation?.rawInput ?? '').trim()
    const argv = buildArgv(raw)
    try {
      const run = await runTowerText(cfg, argv, cfg.timeoutMs)
      if (run.code !== 0) {
        return {
          kind: 'error',
          text: run.stderr || run.stdout || `${label} failed (exit ${run.code})`,
        }
      }
      return {
        kind: 'success',
        text: run.stdout || run.stderr || `${label}: ok`,
      }
    } catch (error) {
      return { kind: 'error', text: `${label} failed: ${error?.message ?? error}` }
    }
  }
}

/**
 * Register user-facing slash commands on `ctx.commands` for all 10 modes.
 * Degrades cleanly to a no-op disposer on headless hosts without `commands`.
 */
export function registerModeCommands(ctx, cfg) {
  let commands = null
  try {
    commands = ctx?.commands
  } catch {
    return () => {}
  }
  if (!commands || typeof commands.register !== 'function') {
    return () => {}
  }

  const specs = [
    {
      definitionId: 'dsh-tower/tower-modes',
      names: ['tower-modes', '模式选型'],
      description: '查看 10 大模式选型矩阵，或输入任务描述自动推荐最佳模式',
      argv: (raw) => (raw ? ['modes', 'recommend', raw] : ['modes']),
    },
    {
      definitionId: 'dsh-tower/plan',
      names: ['plan', 'grill-me'],
      description: '方案边界追问与分步规划（无参数查看列表，带描述发起 grill）',
      argv: (raw) => (raw ? ['plan', 'grill', raw] : ['plan', 'list']),
    },
    {
      definitionId: 'dsh-tower/goal',
      names: ['goal'],
      description: '设定可验证长期目标并持续验收直至全绿（无参数查看状态）',
      argv: (raw) => {
        if (!raw) return ['goal', 'status']
        const flagIdx = raw.indexOf(' --verify ')
        if (flagIdx > 0) {
          const obj = raw.slice(0, flagIdx).trim()
          const verifyCmd = raw.slice(flagIdx + ' --verify '.length).trim().replace(/^["']|["']$/g, '')
          if (obj && verifyCmd) return ['goal', 'set', obj, '--verify', verifyCmd]
        }
        return ['goal', 'set', raw]
      },
    },
    {
      definitionId: 'dsh-tower/swarm',
      names: ['swarm'],
      description: '蜂群共享消息板状态，或以 @工蜂 / @all 发送消息唤醒成员',
      argv: (raw) => (raw.startsWith('@') ? ['swarm', 'post', raw] : ['swarm', 'status']),
    },
    {
      definitionId: 'dsh-tower/boost',
      names: ['boost'],
      description: '启动复现→查根因→修复→独立复查四阶排障（无参数查看状态）',
      argv: (raw) => (raw ? ['boost', 'start', raw] : ['boost', 'status']),
    },
    {
      definitionId: 'dsh-tower/run-workflow',
      names: ['run-workflow'],
      description: '运行 Python 编排流水线脚本（无参数查看流水线状态）',
      argv: (raw) => (raw ? ['workflow', 'run', '--script', raw] : ['workflow', 'status']),
    },
    {
      definitionId: 'dsh-tower/teamwork',
      names: ['teamwork'],
      description: '查看多阶段里程碑研发进度与签字门禁状态',
      argv: () => ['teamwork', 'status'],
    },
    {
      definitionId: 'dsh-tower/schedule',
      names: ['schedule', 'automation'],
      description: '查看非阻塞 Cron 定时巡检与倒计时任务列表',
      argv: () => ['schedule', 'list'],
    },
    {
      definitionId: 'dsh-tower/browser',
      names: ['browser'],
      description: '双端视口（1440×900 + 390×844）干净 URL 验收（无参数查看状态）',
      argv: (raw) => (/^https?:\/\//i.test(raw) ? ['browser', 'audit', raw, '--clean-url'] : ['browser', 'status']),
    },
    {
      definitionId: 'dsh-tower/learn',
      names: ['learn'],
      description: '检索或列出沉淀的踩坑经验卡片（带关键词搜索，无参数列出全部）',
      argv: (raw) => (raw ? ['learn', 'search', raw] : ['learn', 'list']),
    },
    {
      definitionId: 'dsh-tower/compact-check',
      names: ['compact-check'],
      description: '检查会话与消息板上下文水位，给出 /compact 与 /learn 建议',
      argv: () => ['learn', 'hygiene'],
    },
  ]

  const disposers = []
  try {
    for (const spec of specs) {
      for (const cmdName of spec.names) {
        disposers.push(
          commands.register({
            definitionId: spec.definitionId,
            name: cmdName,
            description: spec.description,
            handler: makeCliCommandHandler(cfg, cmdName, spec.argv),
          }),
        )
      }
    }
  } catch {
    for (const dispose of disposers) dispose?.()
    return () => {}
  }

  return () => {
    for (const dispose of disposers) dispose?.()
  }
}
