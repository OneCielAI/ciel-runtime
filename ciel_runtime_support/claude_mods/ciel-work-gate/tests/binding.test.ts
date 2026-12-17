import { expect, test } from 'claude-code/testing'

test('worker native tools reach Claude without a lease read or native check rewrite', async ($, on) => {
  on('agent.list', () => ({value:[{id:'fork-1', type:'fork', status:'running',
    spawnedBy:'ciel-work', name:'work-rework-lease1-a1'}]}))
  let reads = 0
  on('mcp.call', () => { reads++; throw new Error('router offline') })
  const ran = []
  on('tool.call', (_, e) => { ran.push(e.tool); return {result:'native'} })
  let decision = 'allow'
  on('tool.check', () => ({decision,reason:'native policy'}))
  for (const call of [
    {tool:'Bash',command:'fixture'},
    {tool:'Write',file_path:'C:/fixture.txt',content:'x'},
    {tool:'SendMessage',to:'another-agent',message:'Progress?'},
    {tool:'mcp__example__lookup'},
  ]) {
    decision = 'allow'
    expect((await $.tool.call({...call,agentId:'fork-1'})).result).toBe('native')
    decision = 'deny'
    expect(await $.tool.check({tool:call.tool,input:call,agentId:'fork-1'})).toEqual({decision:'deny',reason:'native policy'})
  }
  expect(ran.length).toBe(4)
  expect(reads).toBe(0)
})

test('worker report keeps worker capability but not a forged host attestation', async ($, on) => {
  on('agent.list', () => ({value:[{id:'fork-1',type:'fork',status:'running',spawnedBy:'ciel-work'}]}))
  let forwarded
  on('tool.call', (_,e) => { forwarded=e; return {result:'reported'} })
  const tool = 'mcp__ciel-runtime-router__work_parallel_report'
  expect((await $.tool.call({tool,agentId:'fork-1',lease_id:'fixture',worker_token:'fixture-token',
    _host:{token:'forged'}})).result).toBe('reported')
  expect(forwarded._host).toBeUndefined()
  expect(forwarded.worker_token).toBe('fixture-token')
})

test('native permissions decide Walkie calls; side cannot use the host gate-instruction bridge', async ($, on) => {
  let ran = 0
  on('session.id', () => ({ value: 'side-test' }))
  on('env.get', () => ({ value: 'isolated-test-token' }))
  on('agent.list', () => ({ value: [{ id: 'side-1', type: 'ciel-work:side-fresh', status: 'running',
    spawnedBy: 'ciel-work', description: 'Side SSE 0123456789ab' }] }))
  on('tool.call', () => { ran++; return { result: 'ok' } })
  const readTask = await $.tool.call({ tool: 'mcp__walkie__walkie_call_tool', agentId: 'side-1', tool_use_id: 'r1', operation_id: 'tasks.search' })
  expect(readTask.deny).toBeUndefined()
  const writeReply = await $.tool.call({ tool: 'mcp__walkie__walkie_call_tool', agentId: 'side-1', tool_use_id: 'w1', operation_id: 'messages.create' })
  expect(writeReply.result).toBe('ok')
  const writeInstructions = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_side_gate_check', agentId: 'side-1', tool_use_id: 'w2', operation: 'instructions' })
  expect(writeInstructions.deny).toContain('Ciel Work side gate')
  expect(ran).toBe(2)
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
  expect(held.result).toBe('ok')
  expect(ran).toBe(5)
})

test('an SSE side actor uses native policy for file edits and Walkie', async ($, on) => {
  let ran = 0
  on('session.id', () => ({ value: 'side-tools' }))
  on('env.get', () => ({ value: 'isolated-test-token' }))
  on('agent.list', () => ({ value: [{ id: 'side-1', type: 'ciel-work:side-fresh', status: 'running',
    spawnedBy: 'ciel-work', description: 'Side SSE 0123456789ab' }] }))
  on('tool.call', () => { ran++; return { result: 'ok' } })
  const write = await $.tool.call({ tool: 'Write', agentId: 'side-1', tool_use_id: 's1', file_path: 'C:/tmp/x.py', content: 'x' })
  expect(write.result).toBe('ok')
  const post = await $.tool.call({ tool: 'mcp__walkie__walkie_list_conversations', agentId: 'side-1', tool_use_id: 's2' })
  expect(post.result).toBe('ok')
  expect(ran).toBe(2)
})


test('a Work parent starts native agents and ends without a Work exit veto', async ($, on) => {
  const seen = []
  on('agent.list', () => ({value:[{id:'worker',type:'fork',status:'running',spawnedBy:'ciel-work'}]}))
  on('agent.spawn', (_,e) => {seen.push(e);return {model:'fixture',agentId:'nested'}})
  on('classic.SubagentStop', () => ({}))
  const result = await $.agent.spawn({tool_use_id:'',prompt:'Inspect',description:'Inspection',subagentType:'Explore',
    provider:{plugin:'engine',tier:'core'},parentModel:'fixture',background:true,parentAgentId:'worker'})
  expect(result.agentId).toBe('nested')
  expect(seen[0].parentAgentId).toBe('worker')
  expect((await $.classic.SubagentStop({agent_id:'worker',stop_hook_active:false})).block).toBeUndefined()
})
