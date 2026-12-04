import assert from 'node:assert/strict'
import { mkdtempSync, writeFileSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import {
  apply,
  boostTool,
  browserTool,
  goalTool,
  learnTool,
  modesTool,
  planTool,
  registerModeCommands,
  scheduleTool,
  swarmTool,
  teamworkTool,
  workflowTool,
} from '../index.js'

/**
 * Create an isolated temporary workspace with a `tower.json` and a stub
 * `towerBin` Node script that records every invocation's argv to `calls.jsonl`
 * and returns realistic JSON (when `--json` is present) or plain text (for
 * slash commands).
 */
function makeStubWorkspace() {
  const dir = mkdtempSync(join(tmpdir(), 'dsh-modes-'))
  const home = mkdtempSync(join(tmpdir(), 'dsh-modes-home-'))
  writeFileSync(join(dir, 'tower.json'), JSON.stringify({ name: 'test', roles: { backend: {}, qa: {} } }))
  const logFile = join(dir, 'calls.jsonl')
  const stubBin = join(dir, 'fake-tower.js')
  writeFileSync(
    stubBin,
    [
      '#!/usr/bin/env node',
      'import { appendFileSync } from "node:fs"',
      `const logFile = ${JSON.stringify(logFile)}`,
      'const argv = process.argv.slice(2)',
      'appendFileSync(logFile, JSON.stringify(argv) + "\\n")',
      'if (argv.includes("--fail-stub") || argv[2] === "__fail__") {',
      '  process.stderr.write("simulated CLI failure\\n")',
      '  process.exit(2)',
      '}',
      'if (argv.includes("__sleep__")) {',
      '  setTimeout(() => process.exit(0), 500)',
      '  await new Promise(() => {})',
      '}',
      'const isJson = argv.includes("--json")',
      'if (!isJson) {',
      '  process.stdout.write("CLI TEXT: " + argv.join(" ") + "\\n")',
      '  process.exit(0)',
      '}',
      'const [cmd, sub] = argv',
      'let payload = { ok: true, argv }',
      'if (cmd === "modes" && sub === "recommend") {',
      '  payload = { ok: true, recommended: "swarm", slash: "/swarm", reason: "多模块并行", cli_hint: "tower swarm add ...", argv }',
      '} else if (cmd === "modes") {',
      '  payload = { ok: true, count: 2, matrix: [{ id: "single", slash: "direct", scenario_zh: "小改动", cli_hint: "direct" }, { id: "swarm", slash: "/swarm", scenario_zh: "并行模块", cli_hint: "tower swarm" }], argv }',
      '} else if (cmd === "plan") {',
      '  payload = { id: "PL-0001", status: sub === "approve" ? "approved" : sub === "execute" ? "executed" : "grilling", title: "Auth Plan", argv }',
      '} else if (cmd === "goal") {',
      '  payload = { id: "GL-0001", status: sub === "run" ? "achieved" : "active", objective: "100% green", argv }',
      '} else if (cmd === "swarm") {',
      '  payload = { title: "Demo Swarm", counts: { working: 1, waiting: 2, stopped: 0, killed: 0, messages: 5 }, argv }',
      '} else if (cmd === "boost") {',
      '  payload = { id: "BS-0001", stage: sub === "review" ? "verified" : "reproduced", argv }',
      '} else if (cmd === "workflow") {',
      '  payload = { id: "WF-0001", status: "completed", ok: true, argv }',
      '} else if (cmd === "teamwork") {',
      '  payload = { id: "TW-0001", status: "active", title: "Q4 Launch", argv }',
      '} else if (cmd === "schedule") {',
      '  payload = { id: "SC-0001", status: "active", argv }',
      '} else if (cmd === "browser") {',
      '  payload = { id: "BR-0001", http_status: 200, argv }',
      '} else if (cmd === "learn" && sub === "hygiene") {',
      '  payload = { ok: true, needs_compact: true, recommendations: ["Run /compact soon"], argv }',
      '} else if (cmd === "learn") {',
      '  payload = { ok: true, slug: "pitfall-1", argv }',
      '}',
      'process.stdout.write(JSON.stringify(payload) + "\\n")',
    ].join('\n'),
  )

  const readCalls = () => {
    try {
      return readFileSync(logFile, 'utf8')
        .trim()
        .split('\n')
        .filter(Boolean)
        .map((line) => JSON.parse(line))
    } catch {
      return []
    }
  }

  const cleanup = () => {
    rmSync(dir, { recursive: true, force: true })
    rmSync(home, { recursive: true, force: true })
  }

  return { dir, home, cfg: { workspace: dir, towerBin: stubBin }, readCalls, cleanup }
}

test('tower_modes builds argv and formats matrix + recommendation', async () => {
  const env = makeStubWorkspace()
  const prevHome = process.env.TOWER_HOME
  try {
    process.env.TOWER_HOME = env.home
    const def = modesTool(env.cfg)

    const matrixRes = await def.execute({})
    assert.deepEqual(matrixRes.data.argv, ['modes', '--json'])
    assert.match(matrixRes.text, /modes \(2\):/)
    assert.match(matrixRes.text, /- swarm \(\/swarm\)/)
    assert.deepEqual(def.output.render({}, matrixRes), [{ type: 'text', text: matrixRes.text }])

    const recRes = await def.execute({ query: '  refactor 4 modules in parallel  ' })
    assert.deepEqual(recRes.data.argv, ['modes', 'recommend', 'refactor 4 modules in parallel', '--json'])
    assert.match(recRes.text, /recommended: swarm \(\/swarm\)/)
    assert.match(recRes.text, /reason: 多模块并行/)
  } finally {
    if (prevHome === undefined) delete process.env.TOWER_HOME
    else process.env.TOWER_HOME = prevHome
    env.cleanup()
  }
})

test('tower_plan maps all 7 actions to exact CLI argv', async () => {
  const env = makeStubWorkspace()
  const prevHome = process.env.TOWER_HOME
  try {
    process.env.TOWER_HOME = env.home
    const def = planTool(env.cfg)

    const g = await def.execute({ action: 'grill', brief: 'Build auth', title: 'Auth' })
    assert.deepEqual(g.data.argv, ['plan', 'grill', 'Build auth', '--title', 'Auth', '--json'])
    assert.match(g.text, /plan PL-0001 \[grilling\] — Auth Plan/)

    const a = await def.execute({ action: 'answer', plan_id: 'PL-0001', answers_json: '{"q1":"JWT"}' })
    assert.deepEqual(a.data.argv, ['plan', 'answer', 'PL-0001', '--answers-json', '{"q1":"JWT"}', '--json'])

    const d = await def.execute({
      action: 'draft',
      brief: 'Build auth',
      steps: ['Step A', 'Step B'],
      title: 'Auth v2',
      plan_id: 'PL-0001',
    })
    assert.deepEqual(d.data.argv, [
      'plan',
      'draft',
      'Build auth',
      '--steps',
      'Step A',
      'Step B',
      '--title',
      'Auth v2',
      '--plan-id',
      'PL-0001',
      '--json',
    ])

    const ap = await def.execute({ action: 'approve', plan_id: 'PL-0001', note: 'LGTM' })
    assert.deepEqual(ap.data.argv, ['plan', 'approve', 'PL-0001', '--note', 'LGTM', '--json'])
    assert.match(ap.text, /plan PL-0001 \[approved\]/)

    const ex = await def.execute({ action: 'execute', plan_id: 'PL-0001', via: 'dispatch', role: 'backend' })
    assert.deepEqual(ex.data.argv, ['plan', 'execute', 'PL-0001', '--via', 'dispatch', '--role', 'backend', '--json'])

    const sh = await def.execute({ action: 'show', plan_id: 'PL-0001' })
    assert.deepEqual(sh.data.argv, ['plan', 'show', 'PL-0001', '--json'])

    const ls = await def.execute({ action: 'list' })
    assert.deepEqual(ls.data.argv, ['plan', 'list', '--json'])

    await assert.rejects(() => def.execute({ action: 'bogus' }), /unknown tower_plan action/)
  } finally {
    if (prevHome === undefined) delete process.env.TOWER_HOME
    else process.env.TOWER_HOME = prevHome
    env.cleanup()
  }
})

test('tower_goal, tower_boost, tower_workflow, and tower_teamwork map all CLI flags cleanly', async () => {
  const env = makeStubWorkspace()
  const prevHome = process.env.TOWER_HOME
  try {
    process.env.TOWER_HOME = env.home

    // 1. tower_goal
    const goal = goalTool(env.cfg)
    assert.deepEqual(
      (
        await goal.execute({
          action: 'set',
          objective: 'Zero failing tests',
          verify: ['pytest -q', 'npm test'],
          role: 'backend',
          max_iter: 4,
        })
      ).data.argv,
      ['goal', 'set', 'Zero failing tests', '--verify', 'pytest -q', 'npm test', '--role', 'backend', '--max-iter', '4', '--json'],
    )
    assert.deepEqual((await goal.execute({ action: 'check', goal_id: 'GL-0001' })).data.argv, [
      'goal',
      'check',
      'GL-0001',
      '--json',
    ])
    const runRes = await goal.execute({ action: 'run', goal_id: 'GL-0001', role: 'backend', max_iter: 3 })
    assert.deepEqual(runRes.data.argv, ['goal', 'run', 'GL-0001', '--role', 'backend', '--max-iter', '3', '--json'])
    assert.match(runRes.text, /goal GL-0001 \[achieved\]/)
    assert.deepEqual((await goal.execute({ action: 'stop', goal_id: 'GL-0001', reason: 'paused' })).data.argv, [
      'goal',
      'stop',
      'GL-0001',
      '--reason',
      'paused',
      '--json',
    ])
    assert.deepEqual((await goal.execute({ action: 'status' })).data.argv, ['goal', 'status', '--json'])

    // 2. tower_boost
    const boost = boostTool(env.cfg)
    assert.deepEqual(
      (await boost.execute({ action: 'start', brief: 'Race bug', role: 'backend', reviewer: 'qa' })).data.argv,
      ['boost', 'start', 'Race bug', '--role', 'backend', '--reviewer', 'qa', '--json'],
    )
    assert.deepEqual(
      (await boost.execute({ action: 'reproduce', boost_id: 'BS-0001', cmd: 'pytest -k race', output: 'FAIL', run: true })).data.argv,
      ['boost', 'reproduce', 'BS-0001', '--cmd', 'pytest -k race', '--output', 'FAIL', '--run', '--json'],
    )
    assert.deepEqual(
      (
        await boost.execute({
          action: 'root-cause',
          boost_id: 'BS-0001',
          hypothesis: 'Missing lock',
          files: ['src/lock.py'],
        })
      ).data.argv,
      ['boost', 'root-cause', 'BS-0001', '--hypothesis', 'Missing lock', '--files', 'src/lock.py', '--json'],
    )
    assert.deepEqual(
      (
        await boost.execute({
          action: 'fix',
          boost_id: 'BS-0001',
          cmd: 'pytest -k race',
          run: true,
          files: ['src/lock.py'],
        })
      ).data.argv,
      ['boost', 'fix', 'BS-0001', '--cmd', 'pytest -k race', '--run', '--files', 'src/lock.py', '--json'],
    )
    const rev = await boost.execute({
      action: 'review',
      boost_id: 'BS-0001',
      verdict: 'pass',
      reviewer: 'qa',
      note: 'Verified clean',
      run: true,
    })
    assert.deepEqual(rev.data.argv, [
      'boost',
      'review',
      'BS-0001',
      '--verdict',
      'pass',
      '--reviewer',
      'qa',
      '--note',
      'Verified clean',
      '--run',
      '--json',
    ])
    assert.match(rev.text, /boost BS-0001 \[verified\]/)
    assert.deepEqual((await boost.execute({ action: 'status', boost_id: 'BS-0001' })).data.argv, [
      'boost',
      'status',
      'BS-0001',
      '--json',
    ])

    // 3. tower_workflow
    const wf = workflowTool(env.cfg)
    assert.deepEqual(
      (await wf.execute({ action: 'run', script: 'flows/audit.py', name: 'nightly' })).data.argv,
      ['workflow', 'run', '--script', 'flows/audit.py', '--name', 'nightly', '--json'],
    )
    assert.deepEqual(
      (await wf.execute({ action: 'run', spec_json: '{"type":"step","name":"s1"}' })).data.argv,
      ['workflow', 'run', '--spec-json', '{"type":"step","name":"s1"}', '--json'],
    )
    assert.deepEqual((await wf.execute({ action: 'status', wf_id: 'WF-0001' })).data.argv, [
      'workflow',
      'status',
      'WF-0001',
      '--json',
    ])

    // 4. tower_teamwork
    const tw = teamworkTool(env.cfg)
    assert.deepEqual(
      (await tw.execute({ action: 'create', title: 'Q4 Launch', phases: ['Design', 'Build', 'QA'] })).data.argv,
      ['teamwork', 'create', 'Q4 Launch', '--phases', 'Design', 'Build', 'QA', '--json'],
    )
    assert.deepEqual(
      (
        await tw.execute({
          action: 'submit',
          tw_id: 'TW-0001',
          phase: 1,
          summary: 'Spec ready',
          files: ['docs/spec.md'],
        })
      ).data.argv,
      ['teamwork', 'submit', 'TW-0001', '--phase', '1', '--summary', 'Spec ready', '--files', 'docs/spec.md', '--json'],
    )
    assert.deepEqual(
      (await tw.execute({ action: 'signoff', tw_id: 'TW-0001', phase: 1, verdict: 'approve', note: 'Ship phase 2' })).data.argv,
      ['teamwork', 'signoff', 'TW-0001', '--phase', '1', '--verdict', 'approve', '--note', 'Ship phase 2', '--json'],
    )
    assert.deepEqual((await tw.execute({ action: 'status' })).data.argv, ['teamwork', 'status', '--json'])
  } finally {
    if (prevHome === undefined) delete process.env.TOWER_HOME
    else process.env.TOWER_HOME = prevHome
    env.cleanup()
  }
})

test('tower_swarm, tower_schedule, tower_browser, and tower_learn map all CLI flags cleanly', async () => {
  const env = makeStubWorkspace()
  const prevHome = process.env.TOWER_HOME
  try {
    process.env.TOWER_HOME = env.home

    // 1. tower_swarm (all 12 subcommands)
    const sw = swarmTool(env.cfg)
    const st = await sw.execute({ action: 'status' })
    assert.deepEqual(st.data.argv, ['swarm', 'status', '--json'])
    assert.match(st.text, /swarm "Demo Swarm" — working=1 waiting=2/)
    assert.deepEqual((await sw.execute({ action: 'title', message: 'Swarm Alpha' })).data.argv, [
      'swarm',
      'title',
      'Swarm Alpha',
      '--json',
    ])
    assert.deepEqual((await sw.execute({ action: 'models' })).data.argv, ['swarm', 'models', '--json'])
    assert.deepEqual(
      (
        await sw.execute({
          action: 'add',
          name: 'coder',
          brief: 'Implement slice',
          model: 'openai:deepseek-chat',
          adapter: 'openai',
          workspace_mode: 'share',
          fork: 'coordinator',
          n: 2,
          tasks: ['auth', 'billing'],
        })
      ).data.argv,
      [
        'swarm',
        'add',
        'coder',
        '--brief',
        'Implement slice',
        '--model',
        'openai:deepseek-chat',
        '--adapter',
        'openai',
        '--workspace',
        'share',
        '--fork',
        'coordinator',
        '--n',
        '2',
        '--tasks',
        'auth',
        'billing',
        '--json',
      ],
    )
    assert.deepEqual((await sw.execute({ action: 'post', message: '@all sync' })).data.argv, [
      'swarm',
      'post',
      '@all sync',
      '--json',
    ])
    assert.deepEqual((await sw.execute({ action: 'board' })).data.argv, ['swarm', 'board', '--json'])
    assert.deepEqual(
      (await sw.execute({ action: 'model', name: 'coder-1', model: 'mock-pro', reason: 'hard task' })).data.argv,
      ['swarm', 'model', 'coder-1', 'mock-pro', '--reason', 'hard task', '--json'],
    )
    assert.deepEqual((await sw.execute({ action: 'verify', name: 'coder-1', land: true })).data.argv, [
      'swarm',
      'verify',
      'coder-1',
      '--land',
      '--json',
    ])
    assert.deepEqual((await sw.execute({ action: 'merge', name: 'coder-2' })).data.argv, [
      'swarm',
      'merge',
      'coder-2',
      '--json',
    ])
    assert.deepEqual((await sw.execute({ action: 'kill', name: 'coder-2', land: true, force: true })).data.argv, [
      'swarm',
      'kill',
      'coder-2',
      '--land',
      '--force',
      '--json',
    ])
    assert.deepEqual((await sw.execute({ action: 'monitor', nudge: true })).data.argv, [
      'swarm',
      'monitor',
      '--nudge',
      '--json',
    ])
    assert.deepEqual((await sw.execute({ action: 'demo' })).data.argv, ['swarm', 'demo', '--json'])

    // 2. tower_schedule
    const sc = scheduleTool(env.cfg)
    assert.deepEqual(
      (
        await sc.execute({
          action: 'add',
          name: 'morning-digest',
          target: 'swarm:@all',
          cron: '0 9 * * *',
          prompt: '@all status check',
        })
      ).data.argv,
      ['schedule', 'add', 'morning-digest', '--action', 'swarm:@all', '--cron', '0 9 * * *', '--prompt', '@all status check', '--json'],
    )
    assert.deepEqual(
      (await sc.execute({ action: 'add', name: 'watchdog', target: 'inbox', delay: '10m' })).data.argv,
      ['schedule', 'add', 'watchdog', '--action', 'inbox', '--in', '10m', '--json'],
    )
    assert.deepEqual((await sc.execute({ action: 'tick' })).data.argv, ['schedule', 'tick', '--json'])
    assert.deepEqual((await sc.execute({ action: 'remove', sched_id: 'SC-0001' })).data.argv, [
      'schedule',
      'remove',
      'SC-0001',
      '--json',
    ])
    assert.deepEqual((await sc.execute({ action: 'list' })).data.argv, ['schedule', 'list', '--json'])

    // 3. tower_browser
    const br = browserTool(env.cfg)
    const auditRes = await br.execute({ action: 'audit', url: 'https://example.com/?utm_source=x', clean_url: true })
    assert.deepEqual(auditRes.data.argv, ['browser', 'audit', 'https://example.com/?utm_source=x', '--clean-url', '--json'])
    assert.match(auditRes.text, /browser BR-0001 \[HTTP 200\]/)
    const rawAuditRes = await br.execute({ action: 'audit', url: 'https://example.com/?utm_source=x', clean_url: false })
    assert.deepEqual(rawAuditRes.data.argv, [
      'browser',
      'audit',
      'https://example.com/?utm_source=x',
      '--no-clean-url',
      '--json',
    ])
    assert.deepEqual(
      (await br.execute({ action: 'dispatch', url: 'https://example.com', brief: 'Check mobile nav', role: 'qa' })).data.argv,
      ['browser', 'dispatch', 'https://example.com', '--brief', 'Check mobile nav', '--role', 'qa', '--json'],
    )
    assert.deepEqual((await br.execute({ action: 'status', br_id: 'BR-0001' })).data.argv, [
      'browser',
      'status',
      'BR-0001',
      '--json',
    ])

    // 4. tower_learn
    const ln = learnTool(env.cfg)
    const addRes = await ln.execute({
      action: 'add',
      title: 'Windows execFile pitfall',
      problem: 'EINVAL on .cmd',
      fix: 'Invoke process.execPath directly',
      cause: 'CVE-2024-27980',
      role: 'backend',
    })
    assert.deepEqual(addRes.data.argv, [
      'learn',
      'add',
      'Windows execFile pitfall',
      '--problem',
      'EINVAL on .cmd',
      '--fix',
      'Invoke process.execPath directly',
      '--cause',
      'CVE-2024-27980',
      '--role',
      'backend',
      '--json',
    ])
    assert.match(addRes.text, /lesson pitfall-1 saved/)
    assert.deepEqual((await ln.execute({ action: 'search', query: 'execFile' })).data.argv, [
      'learn',
      'search',
      'execFile',
      '--json',
    ])
    assert.deepEqual((await ln.execute({ action: 'list' })).data.argv, ['learn', 'list', '--json'])
    const hyg = await ln.execute({ action: 'hygiene', threshold: 60 })
    assert.deepEqual(hyg.data.argv, ['learn', 'hygiene', '--threshold', '60', '--json'])
    assert.match(hyg.text, /hygiene needs_compact=true/)
  } finally {
    if (prevHome === undefined) delete process.env.TOWER_HOME
    else process.env.TOWER_HOME = prevHome
    env.cleanup()
  }
})

test('registerModeCommands mounts, invokes, and disposes all slash commands on ctx.commands', async () => {
  const env = makeStubWorkspace()
  const prevHome = process.env.TOWER_HOME
  try {
    process.env.TOWER_HOME = env.home
    const commandsMap = new Map()
    const disposedNames = []
    const ctx = {
      tools: { register: () => () => {} },
      commands: {
        register(spec) {
          commandsMap.set(spec.name, spec)
          return () => {
            disposedNames.push(spec.name)
            commandsMap.delete(spec.name)
          }
        },
      },
    }

    const dispose = apply(ctx, { ...env.cfg, panel: false, timeoutMs: 120_000 })
    // Wait a microtask so async registerGuideCommand registration settles
    await new Promise((r) => setTimeout(r, 10))

    // 2 guide commands + 14 mode commands = 16 total slash commands
    assert.equal(commandsMap.size, 16, 'must register 16 total slash commands (2 guide + 14 mode)')
    assert.ok(commandsMap.has('tower-guide'))
    assert.ok(commandsMap.has('塔台引导'))
    const expectedModeCommands = [
      'tower-modes',
      '模式选型',
      'plan',
      'grill-me',
      'goal',
      'swarm',
      'boost',
      'run-workflow',
      'teamwork',
      'schedule',
      'automation',
      'browser',
      'learn',
      'compact-check',
    ]
    for (const name of expectedModeCommands) {
      assert.ok(commandsMap.has(name), `slash command /${name} must be registered`)
    }
    assert.equal(commandsMap.has('compact'), false, 'must NOT collide with DSH built-in /compact')

    const invoke = (name, rawInput = '') => commandsMap.get(name).handler({ rawInput })

    assert.equal((await invoke('tower-modes')).text, 'CLI TEXT: modes')
    assert.equal((await invoke('模式选型', 'fix flaky test')).text, 'CLI TEXT: modes recommend fix flaky test')
    assert.equal((await invoke('plan')).text, 'CLI TEXT: plan list')
    assert.equal((await invoke('grill-me', 'Design SSO')).text, 'CLI TEXT: plan grill Design SSO')
    assert.equal((await invoke('goal')).text, 'CLI TEXT: goal status')
    assert.equal((await invoke('goal', 'All tests pass')).text, 'CLI TEXT: goal set All tests pass')
    assert.equal(
      (await invoke('goal', 'All tests pass --verify "pytest -q"')).text,
      'CLI TEXT: goal set All tests pass --verify pytest -q',
    )
    assert.equal((await invoke('swarm')).text, 'CLI TEXT: swarm status')
    assert.equal((await invoke('swarm', 'not a mention')).text, 'CLI TEXT: swarm status')
    assert.equal((await invoke('swarm', '@coder check PR')).text, 'CLI TEXT: swarm post @coder check PR')
    assert.equal((await invoke('boost')).text, 'CLI TEXT: boost status')
    assert.equal((await invoke('boost', '500 on /login')).text, 'CLI TEXT: boost start 500 on /login')
    assert.equal((await invoke('run-workflow')).text, 'CLI TEXT: workflow status')
    assert.equal((await invoke('run-workflow', 'wf.py')).text, 'CLI TEXT: workflow run --script wf.py')
    assert.equal((await invoke('teamwork')).text, 'CLI TEXT: teamwork status')
    assert.equal((await invoke('schedule')).text, 'CLI TEXT: schedule list')
    assert.equal((await invoke('automation')).text, 'CLI TEXT: schedule list')
    assert.equal((await invoke('browser')).text, 'CLI TEXT: browser status')
    assert.equal(
      (await invoke('browser', 'https://furrbby.com/shop')).text,
      'CLI TEXT: browser audit https://furrbby.com/shop --clean-url',
    )
    assert.equal((await invoke('learn')).text, 'CLI TEXT: learn list')
    assert.equal((await invoke('learn', 'sqlite')).text, 'CLI TEXT: learn search sqlite')
    assert.equal((await invoke('compact-check')).text, 'CLI TEXT: learn hygiene')

    // Non-zero CLI exit maps to kind: 'error'
    const failRes = await invoke('plan', '__fail__')
    assert.equal(failRes.kind, 'error')
    assert.match(failRes.text, /simulated CLI failure/)

    // Disposing unregisters every slash command cleanly
    dispose()
    for (const name of expectedModeCommands) {
      assert.ok(disposedNames.includes(name), `disposer must clean up /${name}`)
    }
    assert.equal(commandsMap.size, 0)

    // Slash commands forward cfg.timeoutMs into runTowerText instead of hardcoding 60s
    const shortDispose = registerModeCommands(ctx, { ...env.cfg, timeoutMs: 40 })
    try {
      const startedAt = Date.now()
      const timedOutRes = await commandsMap.get('grill-me').handler({ rawInput: '__sleep__' })
      const elapsedMs = Date.now() - startedAt
      assert.equal(timedOutRes.kind, 'error')
      assert.ok(elapsedMs < 450, `expected timeoutMs=40 to kill before 450ms, got ${elapsedMs}ms`)
    } finally {
      shortDispose()
    }

    // Headless host where accessing ctx.commands throws (Cordis uninjected service)
    const throwingCtx = {
      get commands() {
        throw new Error('cannot get property "commands" without inject')
      },
    }
    const noopDispose = registerModeCommands(throwingCtx, env.cfg)
    assert.equal(typeof noopDispose, 'function')
    noopDispose()
  } finally {
    if (prevHome === undefined) delete process.env.TOWER_HOME
    else process.env.TOWER_HOME = prevHome
    env.cleanup()
  }
})
