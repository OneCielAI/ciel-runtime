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
