import { expect, mock, test } from 'claude-code/testing'

const reply = value => ({ value: { isError: false, content: [{ type: 'text', text: JSON.stringify(value) }] } })
const BASE = {
  work_side_claim: { claim: null, settings: {}, handoff_replies: [] }, work_side_status: { side_inbox_receipts: [] },
  work_side_texts: { texts: {}, fingerprint: 'none' }, work_side_gate_check: { queued: false, reason: 'no_gates' },
  work_proposal_status: { enabled: false, goals: [], todo: [], counts: {} },
}

function host(on, lease) {
  const sends = []
  let delivered = true
  on('session.id', () => ({ value: 'session-a' }))
  on('env.get', (_, e) => ({ value: e.name === 'CIEL_RUNTIME_WORK_LAUNCHER_PID' ? '4242'
    : e.name === 'CIEL_WORK_HOST_PROCESS_NONCE' ? 'a'.repeat(32) : 'fixture-host-token' }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('agent.list', () => ({ value: [{ id: lease.host_id, name: 'fork-a', status: 'running', type: 'fork' }] }))
  on('ui.log', () => ({ value: undefined }))
  on('session.send', (_, e) => { sends.push(e); return delivered ? { isDelivered: true } : { isDelivered: false, reason: 'busy' } })
  on('mcp.call', (_, e) => {
    if (e.tool === 'work_parallel_status') return reply({ version: 1, active_device: 0, leases: { [lease.id]: lease },
      policy: { enabled: true, paused: false }, capabilities: ['gate_checker'], forks: { evidence_version: 0 } })
    if (e.tool === 'work_parallel_event') return reply({ recorded: true })
    if (Object.hasOwn(BASE, e.tool)) return reply(BASE[e.tool])
    if (e.tool === 'work_status') return reply({ enabled: true, phase: 'executing', approval: 'auto', version: 1,
      active_root: { id: 'g1', title: 'Goal' }, done: 0, total: 1 })
    return reply({})
  })
  on('session.start', () => ({ cwd: '/isolated' }))
  on('turn.complete', () => ({ text:'ready' }))
  return { sends, setDelivered: value => { delivered = value } }
}

test('running fork receives SOW reference, content and removal updates through host observation', async ($, on) => {
  const lease = { id: 'lease-1', item_id: 'n7', scope: 'session-a', generation: 1, state: 'running', slot: true,
    host_id: 'agent-1', owner_process: 'own', item_sow: { path: 'SOW/n7.md', item_id: 'n7' }, item_sow_revision: 'sow1:a' }
  const s = host(on, lease)
  const clock = mock.clock(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.settle()
  await $.turn.complete({ turnId:'bootstrap', reason:'answer', answer:'ready' })
  await clock.advance(16000)
  // Restart: an unknown baseline gets the current reference once.
  expect(s.sends.length).toBe(1)
  expect(s.sends[0].to).toBe('agent-1')
  expect(s.sends[0].text).toContain('SOW/n7.md')
  await clock.advance(16000)
  expect(s.sends.length).toBe(1)
  lease.item_sow_revision = 'sow1:b'
  await clock.advance(16000)
  expect(s.sends.length).toBe(2)
  expect(s.sends[1].text).toContain('sow1:b')
  s.setDelivered(false)
  lease.item_sow = null
  lease.item_sow_revision = 'sow1:none'
  await clock.advance(16000)
  expect(s.sends.length).toBe(3)
  s.setDelivered(true)
  await clock.advance(16000)
  expect(s.sends.length).toBe(4)
  expect(s.sends[3].text).toContain('Current reference: null')
  await clock.advance(16000)
  expect(s.sends.length).toBe(4)
})
