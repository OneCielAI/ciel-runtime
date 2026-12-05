import { expect, mock, test } from 'claude-code/testing'

const T = 'mcp__ciel-runtime-router__'

test('gate check instructions_required appends main instruction request once and main can store instructions', async ($, on) => {
  const clock = mock.clock(on)
  const appends = []
  const hostCalls = []
  let gateCount = 0
  on('session.id', () => ({ value: 'andy-session' }))
  on('env.get', () => ({ value: 'fixture-host-token' }))
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', () => ({ cwd: '/isolated' }))
  on('session.end', () => ({ sessionId: 'andy-session' }))
  on('agent.list', () => ({ value: [] }))
  on('ui.log', () => ({ value: undefined }))
  on('prompt.submit', (_, e) => ({ text: e.text, context: e.context }))
  on('session.append', (_, e, next) => { appends.push(e.message.content[0].text); return next(e) })
  on('tool.call', () => ({ result: 'ok' }))
  on('mcp.call', (_, e) => {
    hostCalls.push(e)
    if (e.tool === 'work_status') {
      return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify({
        enabled: true, phase: 'executing', approval: 'auto', version: 1, active_root: { id: 'g1', title: 'Goal' }, done: 0, total: 1 }) }] } }
    }
    if (e.tool === 'work_side_gate_check') {
      gateCount++
      return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify(
        gateCount === 1
          ? { queued: false, interval_minutes: 10, investigation: { state: 'instructions_required', version: 1, items: [{ item_id: 'n1', item_pin: 'a'.repeat(64) }] } }
          : { queued: false, interval_minutes: 10, investigation: { state: 'awaiting_instructions', version: 1 } }
      ) }] } }
    }
    if (e.tool === 'work_side_texts') {
      return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify({
        texts: { investigation_instructions: 'Main must supply per-item lookup criteria.' }, fingerprint: 'fp1' }) }] } }
    }
    if (e.tool === 'work_side_investigation') {
      return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify({ stored: ['n1'], version: 2 }) }] } }
    }
    return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify({ version: 1, active_device: 0, leases: {}, policy: { max_active: 5, p1_reserved: 1 }, side_inbox_receipts: [], claim: null, settings: {} }) }] } }
  })

  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.advance(60000)
  await clock.advance(60000)
  expect(appends.length).toBe(1)
  expect(appends[0]).toContain('Main must supply per-item lookup criteria.')
  expect(appends[0]).toContain('"item_id":"n1"')

  const saved = await $.tool.call({ tool: T + 'work_side_investigation', operation: 'instructions', expected_version: 1,
    entries: [{ item_id: 'n1', item_pin: 'a'.repeat(64), objective: 'o', lookup: 'l', criteria: 'c', limits: 'read only' }] })
  expect(saved.deny).toBeUndefined()
  expect(hostCalls.some(c => c.tool === 'work_side_investigation' && c.args.session_id === 'claude:andy-session')).toBe(true)
})

test('gate checker, investigator, and side SSE request distinct registered agent types', async ($, on) => {
  const clock = mock.clock(on)
  const registered = []
  const spawned = []
  const workload = { version: 1, truncated: false, nodes: [{ id: 'g1', parent_id: null, title: 'Goal', status: 'in_progress' }] }
  const queue = [
    {
      claim: {
        receipt_id: '1'.repeat(64), generation: 'a'.repeat(32), lease_until: Math.floor(Date.now() / 1000) + 180,
        text: 'gate check payload', route: { source_kind: 'gate_check' }, workload,
      },
      settings: { session: 'fresh', gate_instruction: 'Gate checker instruction' },
    },
    {
      claim: {
        receipt_id: '2'.repeat(64), generation: 'b'.repeat(32), lease_until: Math.floor(Date.now() / 1000) + 180,
        text: 'investigation payload', route: { source_kind: 'turn_investigation', round_id: 'r1' }, workload,
      },
      settings: { session: 'fresh', gate_instruction: 'Investigator instruction' },
    },
    {
      claim: {
        receipt_id: '3'.repeat(64), generation: 'c'.repeat(32), lease_until: Math.floor(Date.now() / 1000) + 180,
        text: 'external sse payload', route: { source_kind: 'walkie' }, workload,
      },
      settings: { session: 'fresh', prompt: 'External side instruction' },
    },
  ]
  let spawnedSeq = 0
  const calls = []
  on('session.id', () => ({ value: 'roles-session' }))
  on('env.get', () => ({ value: 'fixture-host-token' }))
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', () => ({ cwd: '/isolated' }))
  on('session.end', () => ({ sessionId: 'roles-session' }))
  on('agent.list', () => ({ value: [] }))
  on('ui.log', () => ({ value: undefined }))
  on('mcp.connect', () => ({ value: undefined }))
  on('prompt.compose', () => ({ sections: [{ id: 'fixture-system', text: 'System prompt fixture', scope: 'session' }] }))
  on('agent.register', (_, e) => { registered.push(e.name); return { value: undefined } })
  on('agent.spawn', (_, e) => {
    spawnedSeq++
    spawned.push({ subagentType: e.subagentType || e.subagent_type, description: e.description })
    // This hook proves dispatch selection only. Actual actor start/completion
    // is covered by the isolated native CLI loopback E2E, not this stand-in.
    return { deny: 'fixture dispatch observed' }
  })
  const failReasons = []
  on('mcp.call', (_, e) => {
    calls.push(e.tool)
    if (e.tool === 'work_side_fail') failReasons.push(e.args.reason)
    if (e.tool === 'work_status') {
      return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify({
        enabled: true, phase: 'executing', approval: 'auto', version: 1,
        active_root: { id: 'g1', title: 'Goal', status: 'in_progress' }, done: 0, total: 1,
        nodes: [{ id: 'g1', parent_id: null, title: 'Goal', status: 'in_progress', note: '', evidence: '' }],
        queue: [], root_index: [{ id: 'g1', title: 'Goal', status: 'in_progress' }], breakdown: [],
      }) }] } }
    }
    if (e.tool === 'work_side_claim') {
      const next = queue.shift() || { claim: null, settings: {} }
      return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify(next) }] } }
    }
    if (e.tool === 'work_side_texts') {
      return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify({ texts: {}, fingerprint: 'fp1' }) }] } }
    }
    return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify({ version: 1, active_device: 0, leases: {}, policy: { max_active: 5, p1_reserved: 1 }, side_inbox_receipts: [], claim: null, settings: {} }) }] } }
  })

  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  for (let i = 0; i < 6; i++) await clock.advance(2000)
  expect(registered).toEqual(['gate-checker-fresh', 'investigator-fresh', 'side-fresh'])
  // The role names the actor (2026-12-05): the gate reads the prefix to give
  // the checker and the investigator the side-fork model.
  expect(spawned).toEqual([
    { subagentType: 'ciel-work:gate-checker-fresh', description: 'Side gate-check 111111111111' },
    { subagentType: 'ciel-work:investigator-fresh', description: 'Side investigation 222222222222' },
    { subagentType: 'ciel-work:side-fresh', description: 'Side SSE 333333333333' },
  ])
  expect(failReasons.length).toBeGreaterThan(0)
  expect(failReasons.every(reason => reason === 'fixture dispatch observed')).toBe(true)
})
