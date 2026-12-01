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
