import { expect, test } from 'claude-code/testing'

function setup(on, bindAfter: number, host = 'fork-1') {
  let elapsed = 0
  let ran = 0
  on('session.id', () => ({ value: 'binding-test' }))
  on('env.get', () => ({ value: 'isolated-test-token' }))
  on('agent.list', () => ({ value: [{ id: 'fork-1', type: 'fork', status: 'running',
    spawnedBy: 'ciel-work', name: 'work-rework-lease1-a1', description: 'Work test' }] }))
  on('clock.sleep', (_, e) => { elapsed += e.ms; return { value: undefined } })
  on('mcp.call', () => ({ value: { content: [{ type: 'text', text: JSON.stringify({
    leases: elapsed >= bindAfter ? { lease1: { id: 'lease1', host_id: host, state: 'running' } } : {}
  }) }] } }))
  on('tool.call', () => { ran++; return { result: 'binding-test-ran' } })
  return { elapsed: () => elapsed, ran: () => ran }
}

test('native hooks wait for the exact delayed host binding', async ($, on) => {
  const state = setup(on, 714)
  const result = await $.tool.call({ tool: 'Bash', agentId: 'fork-1', tool_use_id: 'late', command: 'fixture' })
  expect(result.deny).toBeUndefined()
  expect(state.ran()).toBe(1)
  expect(state.elapsed()).toBe(750)
})

test('native hooks do not admit a different bound agent', async ($, on) => {
  const state = setup(on, 0, 'fork-other')
  const result = await $.tool.call({ tool: 'Bash', agentId: 'fork-1', tool_use_id: 'wrong', command: 'fixture' })
  expect(result.deny).toContain('lease binding yet')
  expect(state.ran()).toBe(0)
  expect(state.elapsed()).toBe(2000)
})

test('native terminal lease refusal names exact recovery and honors managed text', async ($, on) => {
  on('session.id', () => ({value:'terminal-test'}))
  on('env.get', () => ({value:'isolated-test-token'}))
  on('agent.list', () => ({value:[{id:'fork-1',type:'fork',status:'running',spawnedBy:'ciel-work',
    name:'work-rework-lease1-a1',description:'Work test'}]}))
  let custom = false
  on('mcp.call', () => ({ value: { content: [{ type:'text', text:JSON.stringify({
    leases:{lease1:{id:'lease1',host_id:'fork-1',state:'submitted'}},
    ...(custom ? {managed_texts:{mod_fork_gate_recovery:'managed native recovery fixture'}} : {})
  }) }] } }))
  const denied = await $.tool.call({tool:'Bash',agentId:'fork-1',tool_use_id:'terminal',command:'fixture'})
  expect(denied.deny).toContain('fork_diagnose')
  expect(denied.deny).toContain('main_takeover_release')
  custom = true
  const managed = await $.tool.call({tool:'Bash',agentId:'fork-1',tool_use_id:'managed',command:'fixture'})
  expect(managed.deny).toContain('managed native recovery fixture')
})

test('side investigator may call read-only Walkie lookups but never write tools or work_side_investigation', async ($, on) => {
  let ran = 0
  on('session.id', () => ({ value: 'side-test' }))
  on('env.get', () => ({ value: 'isolated-test-token' }))
  on('agent.list', () => ({ value: [{ id: 'side-1', type: 'ciel-work:side-fresh', status: 'running',
    spawnedBy: 'ciel-work', description: 'Side SSE 0123456789ab' }] }))
  on('tool.call', () => { ran++; return { result: 'ok' } })
  const readTask = await $.tool.call({ tool: 'mcp__walkie__walkie_call_tool', agentId: 'side-1', tool_use_id: 'r1', operation_id: 'tasks.search' })
  expect(readTask.deny).toBeUndefined()
  const writeReply = await $.tool.call({ tool: 'mcp__walkie__walkie_call_tool', agentId: 'side-1', tool_use_id: 'w1', operation_id: 'messages.create' })
  expect(writeReply.deny).toContain('Ciel Work side gate')
  const writeInv = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_side_investigation', agentId: 'side-1', tool_use_id: 'w2', operation: 'instructions' })
  expect(writeInv.deny).toContain('Ciel Work side gate')
  expect(ran).toBe(1)
})
