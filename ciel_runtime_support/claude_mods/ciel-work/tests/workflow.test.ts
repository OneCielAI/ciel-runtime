import { expect, mock, test } from 'claude-code/testing'
// Approval workflow (spec 6) and the KOBE 2026-11-18 start fix.
const T = 'mcp__ciel-runtime-router__'
const HOST_REPLIES = {
  work_parallel_status: { version: 1, active_device: 0, leases: {}, policy: { max_active: 5, p1_reserved: 1 } },
  work_side_claim: { claim: null, settings: {}, handoff_replies: [] },
  work_side_ack: { state: 'not_applicable' },
  work_side_status: { side_inbox_receipts: [] },
  work_parallel_event: { recorded: true },
  work_side_gate_check: { interval_minutes: 5, state: 'no_waiting_items' },
  work_proposal_status: { enabled: true, goals: [], todo: [], counts: {} },
  work_side_workflow_event: { applied: false, decision: 'pending', reason: 'no complete approval' },
}
function setup(on) {
  const s = { snapshot: { enabled: true, phase: 'planning', approval: 'auto', version: 1,
    active_root: { id: 'g1', title: 'Goal' }, done: 0, total: 2 }, sessionId: 'session-a', calls: [], hostCalls: [],
    replies: { ...HOST_REPLIES }, holdStatus: null, appends: [], spawns: [], prompts: [], logs: [] }
  on('session.id', () => ({ value: s.sessionId }))
  on('mcp.call', async ($, e) => {
    if (Object.hasOwn(s.replies, e.tool)) {
      s.hostCalls.push(e)
      if (e.tool === 'work_parallel_status' && s.holdStatus) await s.holdStatus
      const reply = typeof s.replies[e.tool] === 'function' ? s.replies[e.tool](e) : s.replies[e.tool]
      return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify(reply) }] } }
    }
    s.calls.push(e)
    return { value: { isError: false, content: [{ type: 'text', text: e.args.format === 'json' ? JSON.stringify(s.snapshot) : 'Goal' }] } }
  })
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', () => ({ cwd: '/isolated' }))
  on('session.end', () => ({ sessionId: s.sessionId }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.complete', (_, e) => ({ text: e.answer }))
  on('prompt.submit', ($, e) => { s.prompts.push(e.text); return { text: e.text, context: e.context } })
  on('env.get', () => ({ value: 'fixture-host-token' }))
  on('agent.list', () => ({ value: [] }))
  // The engine stand-in: a fork runs on the parent's (main's) model unless a model is named.
  on('agent.spawn', ($, e, next) => { s.spawns.push(e); return next(e) })
  on('session.append', ($, e, next) => { s.appends.push(e.message.content[0].text); return next(e) })
  on('ui.log', (_, e) => { s.logs.push(e.text); return { value: undefined } })
  on('tool.call', () => ({ result: 'ok' }))
  return s
}
test('a slow start host phase does not hold session.start or commands', async ($, on) => {
  const s = setup(on); const clock = mock.clock(on)
  let release
  s.holdStatus = new Promise(resolve => { release = resolve })
  // KOBE 2026-11-18: session.start held the hooks worker 172 s paging the host status.
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const command = await $.command.run({ command: 'work-mode', args: 'help' })
  expect(String(command.text)).toContain('work-mode')
  await clock.advance(60000)
  expect(s.hostCalls.some(c => c.tool === 'work_parallel_status')).toBe(true)
  // No gate check starts from session start (user 2026-12-09: main's turn end is the trigger).
  expect(s.hostCalls.some(c => c.tool === 'work_side_gate_check')).toBe(false)
  release()
  await clock.settle()
})

test('main hears of its first workflow item once, woken only when idle', async ($, on) => {
  const s = setup(on); const clock = mock.clock(on)
  let claimed = 0
  s.replies.work_proposal_status = e => e.args.claim_notice
    ? { todo: [{ root_id: 'n7', state: 'proposal_due' }], next_for_main: { root_id: 'n7', state: 'proposal_due', key: 'n7:proposal_due:0:1',
        text: 'Ciel Work workflow: goal n7 (CSV export) [P1] is proposal_due and waits for main.', claimed: claimed++ === 0 } }
    : { goals: [], todo: [] }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.advance(60000)
  expect(s.appends.filter(text => text.startsWith('Ciel Work workflow: goal n7')).length).toBe(1)
  expect(s.prompts.some(text => text.startsWith('Ciel Work workflow wake'))).toBe(true)
  // A router that names the wake text: the idle main's prompt carries the item itself.
  await clock.advance(120000)
  expect(s.appends.filter(text => text.startsWith('Ciel Work workflow: goal n7')).length).toBe(1)
})

test('a workflow notice appended while main works wakes main once it is idle', async ($, on) => {
  const s = setup(on); const clock = mock.clock(on)
  let claimed = 0
  s.replies.work_proposal_status = e => e.args.claim_notice
    ? { next_for_main: { root_id: 'n8', state: 'proposal_due', key: 'n8:proposal_due:0:1',
        text: 'Ciel Work workflow: goal n8 (Export) [P2] is proposal_due and waits for main.', claimed: claimed++ === 0 } }
    : { goals: [], todo: [] }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await $.turn.start({ turnId: 'busy', text: 'long work' })
  await clock.advance(60000)
  // Appended at once (main reads it at its next step); no wake while busy.
  expect(s.appends.filter(text => text.startsWith('Ciel Work workflow: goal n8')).length).toBe(1)
  expect(s.prompts.some(text => text.startsWith('Ciel Work workflow wake'))).toBe(false)
  await $.turn.complete({ turnId: 'busy', answer: 'done', durationMs: 1, isAborted: false, reason: 'answer' })
  await clock.advance(60000)
  expect(s.prompts.filter(text => text.startsWith('Ciel Work workflow wake')).length).toBe(1)
  expect(s.appends.filter(text => text.startsWith('Ciel Work workflow: goal n8')).length).toBe(1)
  await clock.advance(120000)
  expect(s.prompts.filter(text => text.startsWith('Ciel Work workflow wake')).length).toBe(1)
})

test('/work-mode workflow lists stage, owner, proposal and request', async ($, on) => {
  const s = setup(on)
  s.replies.work_proposal_status = { enabled: true, todo: [{ root_id: 'n7', title: 'CSV export', state: 'awaiting_review', priority: 'P1' }],
    goals: [{ root_id: 'n7', title: 'CSV export', state: 'awaiting_approval', owner: 'requester', blocked_text: 'goal n7 waits for the requester',
      proposal: { version: 2, code: '[proposal n7 v2 abc]' }, approval_request: { message_id: '9100' }, steps: {}, reworks: 0 }],
    metrics: { models: [{ model: 'cheap', first_pass_rate: 0.5, mean_reworks: 1, final_pass_rate: 1 }] } }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const view = String((await $.command.run({ command: 'work-mode', args: 'workflow' })).text)
  expect(view).toContain('MAIN NEXT: n7 CSV export · awaiting_review')
  expect(view).toContain('awaiting_approval · owner requester')
  expect(view).toContain('proposal v2 [proposal n7 v2 abc]')
  expect(view).toContain('request 9100')
  expect(view).toContain('MODEL cheap: first pass 50%')
})
