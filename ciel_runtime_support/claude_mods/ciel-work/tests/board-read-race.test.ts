import { expect, mock, test } from 'claude-code/testing'
const T = 'mcp__ciel-runtime-router__'
const HOST = { work_parallel_status: { version: 1, active_device: 0, leases: {}, policy: { max_active: 5, p1_reserved: 1 } },
  work_side_claim: { claim: null, settings: {}, handoff_replies: [] }, work_side_status: { side_inbox_receipts: [] },
  work_side_texts: { texts: {}, fingerprint: 'none' }, work_parallel_event: { recorded: true },
  work_side_gate_check: { queued: false, reason: 'no_gates' }, work_proposal_status: { enabled: false, goals: [], todo: [], counts: {} } }
// Celly 2026-12-07: the prompt's board read succeeded, was superseded by a
// newer successful read, and main still got "Work status unavailable".
test('a prompt board read superseded by a newer successful read is not reported as unavailable', async ($, on) => {
  const snapshot = { enabled: true, phase: 'executing', approval: 'auto', version: 3, active_root: { id: 'g1', title: 'Goal' }, done: 0, total: 2 }
  let gate = null, entered = null, reads = 0
  on('session.id', () => ({ value: 'probe' }))
  on('env.get', () => ({ value: 'fixture-host-token' }))
  on('command.register', () => ({ value: { command: 'x' } }))
  on('agent.list', () => ({ value: [] }))
  on('ui.log', () => ({ value: undefined }))
  on('tool.call', () => ({ result: 'ok' }))
  on('mcp.call', async (_, e) => {
    if (Object.hasOwn(HOST, e.tool)) return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify(HOST[e.tool]) }] } }
    if (e.tool === 'work_status' && e.args.format === 'json') {
      reads++
      if (gate) { const wait = gate; gate = null; entered?.(); await wait }
      return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify(snapshot) }] } }
    }
    return { value: { isError: false, content: [{ type: 'text', text: 'ok' }] } }
  })
  on('prompt.submit', (_, e) => ({ text: e.text, context: e.context }))
  mock.clock(on)
  let release
  gate = new Promise(resolve => { release = resolve })
  const started = new Promise(resolve => { entered = resolve })
  const prompt = $.prompt.submit({ text: 'hello', wait: false })
  await started
  // Another read finishes while the prompt's read is still in flight.
  await $.tool.call({ tool: T + 'work_status', format: 'text' })
  release()
  const r = await prompt
  const text = (r.context || []).join('\n')
  expect(reads).toBeGreaterThan(1)
  expect(text).not.toContain('Work status unavailable')
  expect(text).toContain('"version":3')
})
