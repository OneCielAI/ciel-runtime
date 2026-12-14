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

test('a side actor may call read-only Walkie lookups but never write tools or main\'s gate instructions', async ($, on) => {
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
  const writeInstructions = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_side_gate_check', agentId: 'side-1', tool_use_id: 'w2', operation: 'instructions' })
  expect(writeInstructions.deny).toContain('Ciel Work side gate')
  expect(ran).toBe(1)
})

test('side parallel status receives the parent identity and no forged host', async ($, on) => {
  on('session.id', () => ({ value: 'side-read-test' }))
  on('agent.list', () => ({ value: [{ id: 'side-read', type: 'ciel-work:side-fresh', status: 'running',
    spawnedBy: 'ciel-work', description: 'Side SSE 0123456789ab' }] }))
  let seen
  on('tool.call', (_, e) => { seen = e; return { result: 'status read' } })
  const result = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_parallel_status',
    agentId: 'side-read', session_id: 'claude:forged', _host: { token: 'forged' } })
  expect(result.deny).toBeUndefined()
  expect(seen.session_id).toBe('claude:side-read-test')
  expect(seen._host).toBeUndefined()
})

test('owned side actors read managed texts through the authenticated host bridge', async ($, on) => {
  const routed = []
  on('session.id', () => ({ value: 'texts-test' }))
  on('env.get', () => ({ value: 'isolated-test-token' }))
  on('agent.list', () => ({ value: [{ id: 'checker-texts', type: 'ciel-work:gate-checker-fresh',
    status: 'running', spawnedBy: 'ciel-work', description: 'Side gate-check 0123456789ab' }] }))
  on('mcp.call', (_, e) => {
    routed.push(e)
    return { value: { content: [{ type: 'text', text: JSON.stringify({ texts: { fixture: 'managed' }, fingerprint: 'fixture' }) }] } }
  })
  on('tool.call', () => ({ result: 'engine call must not run' }))
  const result = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_side_texts',
    agentId: 'checker-texts', tool_use_id: 'texts', session_id: 'claude:forged', _host: { token: 'forged' } })
  expect(result.deny).toBeUndefined()
  expect(JSON.parse(result.result).texts.fixture).toBe('managed')
  const call = routed.find(e => e.tool === 'work_side_texts')
  expect(call.args.session_id).toBe('claude:texts-test')
  expect(call.args._host.token).toBe('isolated-test-token')
})

test('the gate checker actor reads and reports its round through the host bridge', async ($, on) => {
  const routed = []
  on('session.id', () => ({ value: 'checker-test' }))
  on('env.get', () => ({ value: 'isolated-test-token' }))
  on('agent.list', () => ({ value: [{ id: 'checker-1', type: 'ciel-work:gate-checker-fresh', status: 'running',
    spawnedBy: 'ciel-work', description: 'Side gate-check 0123456789ab' }] }))
  on('mcp.call', (_, e) => {
    routed.push(e)
    return { value: { content: [{ type: 'text', text: JSON.stringify({ round_id: 'r1', items: [], next_offset: null, total: 0 }) }] } }
  })
  on('tool.call', () => ({ result: 'engine call must not run' }))
  const page = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_side_gate_check', agentId: 'checker-1', tool_use_id: 'p1',
    operation: 'page', round_id: 'r1', offset: 0, session_id: 'claude:forged', _host: { token: 'forged' } })
  expect(page.deny).toBeUndefined()
  expect(JSON.parse(page.result).round_id).toBe('r1')
  const call = routed.find(e => e.tool === 'work_side_gate_check')
  expect(call.args.operation).toBe('page')
  expect(call.args.session_id).toBe('claude:checker-test')
  expect(call.args._host.token).not.toBe('forged')
})

function checker(on, routed) {
  on('session.id', () => ({ value: 'checker-test' }))
  on('env.get', () => ({ value: 'isolated-test-token' }))
  on('agent.list', () => ({ value: [{ id: 'checker-1', type: 'ciel-work:gate-checker-fresh', status: 'running',
    spawnedBy: 'ciel-work', description: 'Side gate-check 0123456789ab' }] }))
  on('tool.call', () => ({ result: 'engine call must not run' }))
  on('mcp.call', (_, e) => {
    routed.push(e)
    return { value: { isError: true, content: [{ type: 'text', text:
      "gate report refused, nothing stored: n2199: not in this round's manifest; n1373: already reported in this "
      + 'round with different content. Resend only items from this round\'s manifest that are not reported yet, each once.'
      + '\nrouter recovery advice for main\nRecovery tool: work_status {}' }] } }
  })
}

test('the gate checker sees the router\'s refusal reason, not a bare "refused"', async ($, on) => {
  const routed = []
  checker(on, routed)
  const report = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_side_gate_check', agentId: 'checker-1',
    tool_use_id: 'r1', operation: 'report', round_id: 'r1',
    entries: [{ item_id: 'n2199', finding: 'f', evidence: 'e' }] })
  expect(report.result).toBeUndefined()
  expect(report.deny).toContain("n2199: not in this round's manifest")
  expect(report.deny).toContain('n1373: already reported in this round with different content')
  expect(report.deny).not.toContain('was refused or failed')
  expect(report.deny).not.toContain('recovery advice for main')
  expect(routed.filter(e => e.tool === 'work_side_gate_check').length).toBe(1)
})

test('the gate checker is told its operations when it sends another or none', async ($, on) => {
  const routed = []
  checker(on, routed)
  const missing = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_side_gate_check', agentId: 'checker-1',
    tool_use_id: 'm1', round_id: 'r1', entries: [] })
  expect(missing.deny).toContain('operation (missing)')
  expect(missing.deny).toContain('status, page, report, finish')
  const other = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_side_gate_check', agentId: 'checker-1',
    tool_use_id: 'm2', operation: 'report-page', round_id: 'r1' })
  expect(other.deny).toContain('operation "report-page"')
  expect(routed.length).toBe(0)
})

test('the gate checker reads and writes what main can; only Work board changes stay in its decision', async ($, on) => {
  // User 2026-12-11: the gate checker sees and writes what main can see.
  let ran = 0
  on('session.id', () => ({ value: 'checker-tools' }))
  on('env.get', () => ({ value: 'isolated-test-token' }))
  on('agent.list', () => ({ value: [{ id: 'checker-1', type: 'ciel-work:gate-checker-fresh', status: 'running',
    spawnedBy: 'ciel-work', description: 'Side gate-check 0123456789ab' }] }))
  let phase = 'executing'
  on('mcp.call', () => ({ value: { content: [{ type: 'text', text: JSON.stringify({ enabled: true, phase }) }] } }))
  on('tool.call', () => { ran++; return { result: 'ok' } })
  for (const call of [
    { tool: 'Write', file_path: 'C:/tmp/render.py', content: 'x' },
    { tool: 'Edit', file_path: 'C:/tmp/render.py', old_string: 'a', new_string: 'b' },
    { tool: 'mcp__walkie__walkie_list_conversations' },
    { tool: 'mcp__walkie__walkie_call_tool', operation_id: 'messages.create' },
  ]) {
    const result = await $.tool.call({ ...call, agentId: 'checker-1', tool_use_id: 'c-' + call.tool })
    expect(result.deny).toBeUndefined()
  }
  const board = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_node_update', agentId: 'checker-1',
    tool_use_id: 'b1', node_id: 'n1', status: 'done' })
  expect(board.deny).toContain('Ciel Work side gate')
  phase = 'planning'
  const held = await $.tool.call({ tool: 'Write', file_path: 'C:/tmp/render.py', content: 'y', agentId: 'checker-1', tool_use_id: 'planning-write' })
  expect(held.deny).toContain('Work mode is planning')
  expect(ran).toBe(4)
})

test('an SSE side actor still may not write files or post to Walkie', async ($, on) => {
  let ran = 0
  on('session.id', () => ({ value: 'side-tools' }))
  on('env.get', () => ({ value: 'isolated-test-token' }))
  on('agent.list', () => ({ value: [{ id: 'side-1', type: 'ciel-work:side-fresh', status: 'running',
    spawnedBy: 'ciel-work', description: 'Side SSE 0123456789ab' }] }))
  on('tool.call', () => { ran++; return { result: 'ok' } })
  const write = await $.tool.call({ tool: 'Write', agentId: 'side-1', tool_use_id: 's1', file_path: 'C:/tmp/x.py', content: 'x' })
  expect(write.deny).toContain('Ciel Work side gate')
  const post = await $.tool.call({ tool: 'mcp__walkie__walkie_list_conversations', agentId: 'side-1', tool_use_id: 's2' })
  expect(post.deny).toContain('Ciel Work side gate')
  expect(ran).toBe(0)
})
