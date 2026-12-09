import { expect, mock, test } from 'claude-code/testing'

test('gate checker and SSE actors use separate types and role prefixes', async ($, on) => {
  const clock = mock.clock(on)
  const registered = []
  const spawned = []
  const workload = { version: 1, truncated: false, nodes: [{ id: 'g1', parent_id: null, title: 'Goal', status: 'in_progress' }] }
  const queue = [
    {
      claim: {
        receipt_id: '1'.repeat(64), generation: 'a'.repeat(32), lease_until: Math.floor(Date.now() / 1000) + 180,
        text: 'gate check payload', route: { source_kind: 'gate_check', round_id: 'r1' }, workload,
      },
      settings: { session: 'fresh', gate_instruction: 'Gate checker instruction' },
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
  expect(registered).toEqual(['gate-checker-fresh', 'side-fresh'])
  // The role names the actor (2026-12-05): the gate reads the prefix to give
  // the checker the side-fork model.
  expect(spawned).toEqual([
    { subagentType: 'ciel-work:gate-checker-fresh', description: 'Side gate-check 111111111111' },
    { subagentType: 'ciel-work:side-fresh', description: 'Side SSE 333333333333' },
  ])
  expect(failReasons.length).toBeGreaterThan(0)
  expect(failReasons.every(reason => reason === 'fixture dispatch observed')).toBe(true)
})
