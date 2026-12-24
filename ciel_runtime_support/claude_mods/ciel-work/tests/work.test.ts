import { expect, mock, test } from 'claude-code/testing'
// User 2026-11-18: Stop no longer injects any message into main; the side
// checks the board at main's turn end instead. These Stop-continuation tests
// describe the retired behavior and are kept only as a record.
// eslint-disable-next-line @typescript-eslint/no-unused-vars
function retiredStop(..._args: unknown[]): void {}
const T = 'mcp__ciel-runtime-router__'
const HOST_REPLIES = {
  work_parallel_status: { version: 1, active_device: 0, leases: {}, policy: { max_active: 5, p1_reserved: 1 },
    capabilities: ['gate_checker'] },
  work_side_claim: { claim: null, settings: {}, handoff_replies: [] },
  work_side_ack: { state: 'not_applicable' },
  work_side_status: { side_inbox_receipts: [] },
  // The fork-gate presence report is display-only; its reply is not read.
  work_parallel_event: { recorded: true },
  // The gate checker's observation at a turn end; nothing waits here.
  work_side_gate_check: { interval_minutes: 5, state: 'no_waiting_items' },
  // Approval workflow: main's queue read (nothing due) and the host-only event tool.
  work_proposal_status: { enabled: false, goals: [], todo: [], counts: {} },
  work_side_workflow_event: { applied: false, decision: 'invalid', reason: 'no workflow request matches this event' },
  // /work-mode discard-failed (2026-11-18): the router's counts.
  work_side_texts: { texts: {}, fingerprint: 'none' },
  work_side_discard_failed: { discarded: 2, skipped_leased: 1, already_terminal: 3, other_category: 0, receipt_ids: [] },
}
function setup(on, extra = {}) {
  const s = { snapshot: { enabled: true, phase: 'planning', approval: 'auto', version: 1,
    active_root: { id: 'g1', title: 'Goal' }, done: 0, total: 2, ...extra },
    sessionId: 'session-a', calls: [], tools: [], registered: null, offline: false, answer: 'Approve', change: false, rendered: null, failText: false,
    waitStatus: null, activeReads: 0, maxReads: 0, nativeVerdict: { decision: 'allow' }, nativeChecks: [], hostCalls: [] }
  on('session.id', () => ({ value: s.sessionId }))
  on('mcp.call', async ($, e) => {
    // Host-phase reads (parallel leases, side inbox) answer an idle host and are
    // kept out of s.calls, which counts board reads; offline refuses them too.
    if (Object.hasOwn(HOST_REPLIES, e.tool)) {
      s.hostCalls.push(e)
      if (s.offline) return { deny: 'offline' }
      if (s.failEvent === e.args?.event && (s.failEventLeft || 0) > 0) { s.failEventLeft--; return { deny: 'router-auth' } }
      // A test may answer the gate check or parallel status itself.
      const reply = e.tool === 'work_side_gate_check' && s.gateReply ? s.gateReply(e.args)
        : e.tool === 'work_side_texts' && s.textReply ? s.textReply
        : e.tool === 'work_parallel_status' && s.parallelStatus ? s.parallelStatus(e.args)
        : e.tool === 'work_parallel_event' && s.parallelEvent ? s.parallelEvent(e.args)
        : HOST_REPLIES[e.tool]
      return { value: reply?.isError === true ? reply : { isError: false, content: [{ type: 'text', text: JSON.stringify(reply) }] } }
    }
    s.calls.push(e)
    if (e.tool === "work_node_update" && s.updateNode) return s.updateNode(e.args)
    s.activeReads++; s.maxReads = Math.max(s.maxReads, s.activeReads)
    const snapshot = JSON.stringify(s.snapshot)
    try {
      if (e.tool === 'work_live_settings' && s.liveSettings) return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify({ settings: s.liveSettings }) }] } }
      if (e.tool === 'work_side_intake' && s.sideReceipt) return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify(s.sideReceipt) }] } }
      if (s.waitStatus) await s.waitStatus()
      if (s.offline || (s.failText && e.args.format === 'text')) return { deny: 'offline' }
      return { value: { isError: false, content: [{ type: 'text', text: e.args.format === 'json'
        ? snapshot : 'Goal -> phase -> task' }] } }
    } finally { s.activeReads-- }
  })
  on('command.register', ($, e) => { s.registered = e; return { value: { command: e.name } } })
  on('session.start', () => ({ cwd: '/isolated' }))
  on('session.end', () => ({ sessionId: s.sessionId }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.complete', (_, e) => ({ text: e.answer }))
  on('prompt.attachment', (_, e) => ({ text: e.text }))
  on('prompt.submit', ($, e) => { s.prompts = (s.prompts || 0) + 1; (s.promptTexts ||= []).push(e.text); return { text: e.text, context: e.context } })
  on('tool.check', (_, e) => { s.nativeChecks.push(e); return s.nativeCheck ? s.nativeCheck(e) : s.nativeVerdict })
  on('ui.render', ($, e) => { s.rendered = e; return s.nativeTree || { type: 'Text', props: {}, children: e.props.modes } })
  // Host values every snapshot read uses: the Work host token (env.get) and the
  // gate's correlation log (ui.log). hints() records ui.log itself.
  on('env.get', ($, e) => ({ value: e.name === 'CIEL_RUNTIME_WORK_LAUNCHER_PID' ? '4242'
    : e.name === 'CIEL_WORK_HOST_PROCESS_NONCE' ? 'a'.repeat(32) : 'fixture-host-token' }))
  // No native agents run in these sessions (the host start phase lists them),
  // unless a test sets s.agents.
  on('agent.list', () => {
    if (s.agentsError) throw s.agentsError
    return { value: s.agents || [] }
  })
  // s.logs holds the transcript rows a person sees; debug-log lines go apart.
  on('ui.log', (_, e) => {
    if (e.to === 'debug') (s.debugLogs ||= []).push(e.text)
    else if (s.logs) s.logs.push(e.text)
    return { value: undefined }
  })
  on('tool.call', ($, e) => {
    s.tools.push(e)
    if (e.tool === 'AskUserQuestion') {
      if (s.change) s.snapshot.version++
      if (s.changeSession) s.sessionId = 'other-session'
      return { result: { answers: { [e.questions[0].question]: s.answer } } }
    }
    if (e.tool === T + 'work_execute') s.snapshot.phase = 'executing'
    if (e.tool === T + 'work_mode_set') s.snapshot.enabled = e.enabled
    return { result: 'ok' }
  })
  return s
}
test('idle host retries an accepted-only durable rework even without a blocked record', async ($, on) => {
  const s = setup(on, { phase: 'executing' }); const clock = mock.clock(on)
  const row = { lease_id: 'predecessor', item_id: 'n30', state: 'deciding', decision: 'rework',
    replacement_lease_id: 'missing-replacement', blocked: null, launch: { state: 'none' },
    stages: { accepted: true, workspace: false, board: false, lease: false, archive: false } }
  let visible = false, spawns = 0
  on('agent.spawn', () => { spawns++; return { deny: 'fixture unexpected spawn' } })
  s.parallelStatus = () => ({ version: 1, active_device: 0, leases: {},
    policy: { enabled: true, paused: false }, review: { version: visible ? 2 : 1, pending: visible ? [row] : [] } })
  s.parallelEvent = args => args.event === 'reserve_next'
    ? { isError: true, content: [{ type: 'text', text: 'no eligible candidate' }] }
    : { recorded: true }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.advance(60000)
  s.hostCalls.length = 0
  visible = true
  await clock.advance(60000)
  expect(s.hostCalls.some(e => e.tool === 'work_parallel_event'
    && e.args.event === 'review_roll_forward' && e.args.lease_id === row.lease_id)).toBe(true)
  // A retry alone proves neither a dispatch nor a fork launch.
  expect(s.hostCalls.some(e => e.args?.event === 'rework_dispatch')).toBe(false)
  expect(spawns).toBe(0)
})

for (const autoAssigned of [true, false]) {
  test('explicit dispatch rereads an exact auto assignment after capacity refusal; assigned=' + autoAssigned, async ($, on) => {
    const s = setup(on, {phase:'executing'})
    const lease = {id:'auto-lease',item_id:'n301',priority:'P3',role:'worker',state:'running',slot:true,
      host_id:'auto-agent',owner_process:'own',native:{status:'running'}}
    let reserved = false, spawns = 0
    s.parallelStatus = () => ({...HOST_REPLIES.work_parallel_status,version:reserved ? 2 : 1,
      leases:reserved && autoAssigned ? {'auto-lease':lease} : {},
      policy:{enabled:true,paused:false}})
    s.parallelEvent = args => {
      if (args.event === 'reserve') {
        reserved = true
        return {isError:true,content:[{type:'text',text:'active slot capacity reached for P3 (1/1)'}]}
      }
      return {recorded:true}
    }
    s.nativeCheck = e => {
      const nonce = e.input?.ciel_work_gate_probe
      return nonce ? {decision:'ask',plugin:'ciel-work-gate',reason:'ciel-work-gate 1 ' + nonce} : {decision:'allow'}
    }
    on('agent.spawn', () => {spawns++; return {agentId:'unexpected'}})
    const result = await $.tool.call({tool:T+'work_parallel_run',item_id:'n301',priority:'P3',role:'worker'})
    if (autoAssigned) {
      expect(result.deny).toBeUndefined()
      const body = JSON.parse(result.result)
      expect(body.dispatch).toBe('already_assigned')
      expect(body.lease_id).toBe('auto-lease')
      expect(body.native.status).toBe('running')
      expect(body.instruction).toContain('did not start another fork')
    } else {
      // Prody 2026-12-23: a full slot is not a tool error ("permission denied").
      expect(result.deny).toBeUndefined()
      const body = JSON.parse(result.result)
      expect(body.dispatch).toBe('not_started')
      expect(body.reason).toContain('capacity reached')
    }
    expect(spawns).toBe(0)
  })
}

// Prody 2026-12-23: main ran work_parallel_run while the only P4 slot was held
// by its own rework reservation, waiting the P4 start delay.
test('a full slot answers with the holding rework lease and its start time, not a denial', async ($, on) => {
  const s = setup(on, {phase:'executing'})
  const clock = mock.clock(on)
  const held = {id:'rework-lease',item_id:'n2120',priority:'P4',role:'resume',state:'reserved',slot:true,owner_process:'own'}
  s.parallelStatus = () => ({...HOST_REPLIES.work_parallel_status,version:1,leases:{[held.id]:held},
    policy:{enabled:true,paused:true}})
  s.parallelEvent = args => args.event === 'reserve'
    ? {isError:true,content:[{type:'text',text:'active slot capacity reached for P4 (1/1)'}]}
    : {recorded:true}
  s.nativeCheck = e => {
    const nonce = e.input?.ciel_work_gate_probe
    return nonce ? {decision:'ask',plugin:'ciel-work-gate',reason:'ciel-work-gate 1 ' + nonce} : {decision:'allow'}
  }
  let spawns = 0
  on('agent.spawn', () => {spawns++; return {agentId:'unexpected'}})
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await clock.settle()
  const result = await $.tool.call({tool:T+'work_parallel_run'})
  expect(result.deny).toBeUndefined()
  const body = JSON.parse(result.result)
  expect(body.dispatch).toBe('not_started')
  expect(body.holders).toEqual([{item_id:'n2120',lease_id:'rework-lease',priority:'P4',role:'resume',state:'reserved'}])
  expect(body.instruction).toContain('오류가 아니라')
  expect(spawns).toBe(0)
})

test('parked recovery reconciles a currently running native fork without claiming delivery', async ($, on) => {
  const s = setup(on)
  const lease = { id:'recovery-live', item_id:'n2', role:'worker', state:'waiting_input', slot:false,
    host_id:'live-agent', agent_name:'work-auto-live', plan_version:1, owner_process:'own' }
  s.parallelStatus = () => ({ version:1, policy:{enabled:true,paused:false}, leases:{[lease.id]:lease},
    forks:{evidence_version:0}, coordination:{runs:[{lease_id:lease.id,agent_id:lease.host_id,
      generation:1,state:'waiting',native_status:'failed',exit:{kind:'question',digest:'a'.repeat(64)}}]} })
  s.agents = [{id:lease.host_id,type:'fork',status:'running',spawnedBy:'ciel-work',name:lease.agent_name}]
  const result = await $.tool.call({tool:T+'work_parallel_event',event:'recover_parked_worker',
    lease_id:lease.id,generation:1,detail_digest:'a'.repeat(64),evidence:'Answer'})
  const body = JSON.parse(result.result)
  expect(body.state).toBe('already_active')
  expect(body.delivered).toBe(false)
  expect(body.native_status).toBe('running')
  expect(s.hostCalls.some(e => e.args?.event === 'native_observation'
    && e.args.rows.some(row => row.agent_id === lease.host_id && row.status === 'running'))).toBe(true)
})

test('main resumes its approved parked worker even when the active goal is planning', async ($, on) => {
  const s = setup(on, { phase: 'planning' })
  const lease = { id:'recovery-lease', item_id:'n2', role:'worker', state:'waiting_input', slot:false,
    host_id:'parked-agent', agent_name:'work-auto-parked', plan_version:1, owner_process:'own',
    wait_clear_now:false, wait_cleared:false }
  s.parallelStatus = () => ({ version:1, policy:{enabled:true,paused:false}, leases:{'recovery-lease':lease},
    coordination:{runs:[{lease_id:lease.id,agent_id:lease.host_id,generation:1,state:'waiting',
      exit:{kind:'question',digest:'a'.repeat(64)}}]} })
  s.parallelEvent = args => {
    if (args.event === 'reacquire') lease.slot = true
    if (args.event === 'resume') lease.state = 'running'
    return {version:2}
  }
  s.updateNode = args => {
    expect(args.id).toBe(lease.item_id)
    expect(args.expected_version).toBe(7)
    expect(args.clear_wait).toBe(true)
    lease.wait_clear_now = true
    return { value: { isError:false, content:[{type:'text',text:'Updated n2'}] } }
  }
  const sends=[]
  on('session.send', (_, e) => { sends.push(e); return {isDelivered:true} })
  const result = await $.tool.call({tool:T+'work_parallel_event',event:'recover_parked_worker',
    lease_id:lease.id,generation:1,detail_digest:'a'.repeat(64),clear_wait:true,expected_board_version:7,evidence:'Main answer: continue original assignment.'})
  expect(result.deny).toBeUndefined()
  expect(JSON.parse(result.result).wait_cleared).toBe(true)
  expect(sends.length).toBe(1)
  expect(lease.state).toBe('running')
  expect(lease.slot).toBe(true)
  expect(s.tools.some(e => e.tool === 'Agent')).toBe(false)
})

for (const delivered of [true, false]) {
  test('session start revives a fork a sweep released while the session was gone; delivered=' + delivered, async ($, on) => {
    // kimbob 2026-12-08: another session's sweep ended n21's running lease while
    // kimbob had no router; its relaunch must resume that fork, not start anew.
    const s = setup(on, { phase:'executing' })
    const clock = mock.clock(on)
    s.agents = []
    const orphan = { lease_id:'orphan-lease', item_id:'n21', priority:'P5', host_id:'agent-21', agent_name:'work-auto-n21' }
    let revivable = [orphan]
    s.parallelStatus = () => ({ ...HOST_REPLIES.work_parallel_status, policy:{enabled:true,paused:false},
      capabilities:['gate_checker','restart_revival'], restart_revivable:revivable })
    const events = []
    s.parallelEvent = args => {
      events.push(args)
      if (args.event === 'revive_orphaned') {
        revivable = []
        return { lease_id:orphan.lease_id, state:'running', revived:true, item_id:'n21', host_id:'agent-21',
          agent_name:'work-auto-n21', plan_version:3, worker_token:'f'.repeat(64) }
      }
      if (args.event === 'revive_end') return { lease_id:orphan.lease_id, state:'orphaned' }
      return HOST_REPLIES.work_parallel_event
    }
    const sends = []
    on('session.send', (_, e) => { sends.push(e); return delivered ? {isDelivered:true} : {isDelivered:false, reason:'unknown agent'} })
    await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
    await clock.settle()
    const revive = events.filter(e => e.event === 'revive_orphaned')
    expect(revive.length).toBe(1)
    expect(revive[0].lease_id).toBe('orphan-lease')
    // Host-internal only, with this process's launch nonce for the owner record.
    const call = s.hostCalls.find(e => e.tool === 'work_parallel_event' && e.args.event === 'revive_orphaned')
    expect(call.args._host.internal).toBe(true)
    expect(sends.length).toBe(1)
    expect(sends[0].to?.agentId ?? sends[0].to).toBe('agent-21')
    expect(sends[0].text).toContain('lease_id orphan-lease')
    expect(sends[0].text).toContain('worker_token ' + 'f'.repeat(64))
    expect(events.filter(e => e.event === 'revive_end').length).toBe(delivered ? 0 : 1)
  })
}
// A running lease of a launcher gone since (a reboot) is owned by restart
// recovery alone: absence never settles it (absentForkSettleable). One failed
// recovery at session.start left it running, holding its slot and fencing its
// item, until the next session.start (2026-12-14 review of parallelRecoverWorkers).
function goneRestartLease(s, policy = () => ({ enabled:true, paused:false })) {
  const lease = { id:'gone-lease', item_id:'n786', priority:'P1', role:'worker', state:'running', slot:true,
    host_id:'agent-gone', agent_name:'work-auto-mxgone-1', plan_version:1, owner_process:'gone' }
  s.agents = []
  s.parallelStatus = () => ({ ...HOST_REPLIES.work_parallel_status, policy:policy(), leases:{ [lease.id]:lease } })
  return lease
}
function restartRecoveries(sends) {
  return sends.filter(e => String(e.text || '').startsWith('Work recovery:'))
}
test('an undelivered restart recovery of a gone owner\'s fork is sent again by the pump, never after delivery', async ($, on) => {
  const s = setup(on, { phase:'executing' })
  const clock = mock.clock(on)
  const lease = goneRestartLease(s)
  const sends = []
  let deliver = false
  on('session.send', (_, e) => { sends.push(e)
    return deliver ? { isDelivered:true } : { isDelivered:false, reason:'agent record not readable yet' } })
  await $.session.start({ surface:'terminal', isInteractive:true, cwd:'/isolated' })
  await clock.settle()
  const undelivered = restartRecoveries(sends).length
  expect(undelivered).toBeGreaterThanOrEqual(1)
  expect(restartRecoveries(sends).every(e => (e.to?.agentId ?? e.to) === lease.host_id)).toBe(true)
  deliver = true
  await clock.advance(60000)
  expect(restartRecoveries(sends).length).toBe(undelivered + 1)
  // Delivered but not listed yet: a delivered recovery is never sent again (X2 criterion 6).
  await clock.advance(60000)
  await clock.advance(60000)
  expect(restartRecoveries(sends).length).toBe(undelivered + 1)
})
test('native delivery resumes the same fork while automatic dispatch is paused', async ($, on) => {
  const s = setup(on, { phase:'executing' })
  const clock = mock.clock(on)
  const lease = goneRestartLease(s, () => ({enabled:true,paused:true}))
  const sends = [], spawns = []
  on('session.send', (_, e) => { sends.push(e); return {isDelivered:true} })
  on('agent.spawn', (_, e) => {
    spawns.push(e)
    s.agents = [{id:lease.host_id,type:'fork',status:'running',spawnedBy:'ciel-work',name:lease.agent_name}]
    return {model:'fixture',agentId:lease.host_id}
  })
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await clock.settle()
  expect(restartRecoveries(sends).length).toBe(1)
  const result = await $.agent.spawn({tool_use_id:'',prompt:'Work recovery',description:'Work n786',
    subagentType:'fork',provider:{plugin:'engine',tier:'core'},parentModel:'fixture',background:true,
    fork:true,resume:{agentId:lease.host_id},name:lease.agent_name})
  expect(result.agentId).toBe(lease.host_id)
  expect(spawns.length).toBe(1)
  await clock.advance(120000)
  expect(restartRecoveries(sends).length).toBe(1)
})
test('a restart recovery send that threw is never resent blind; a listed fork settles it', async ($, on) => {
  const s = setup(on, { phase:'executing' })
  const clock = mock.clock(on)
  const lease = goneRestartLease(s)
  const sends = []
  let throwSend = true
  on('session.send', (_, e) => {
    sends.push(e)
    if (throwSend) throw new Error('transport reset after write')
    return { isDelivered:true }
  })
  await $.session.start({ surface:'terminal', isInteractive:true, cwd:'/isolated' })
  await clock.settle()
  expect(restartRecoveries(sends).length).toBe(1)
  throwSend = false
  await clock.advance(60000)
  await clock.advance(60000)
  expect(restartRecoveries(sends).length).toBe(1)
  s.agents = [{ id:lease.host_id, type:'fork', status:'running', spawnedBy:'ciel-work', name:lease.agent_name }]
  await clock.advance(60000)
  s.agents = []
  await clock.advance(60000)
  expect(restartRecoveries(sends).length).toBe(1)
})
test('the pump leaves a same-launcher lease\'s failed restart recovery to the absent-fork path', async ($, on) => {
  // owner_process 'own' (an earlier claude.exe of this launcher): absence
  // settles it with one nudge, then salvage; the pump sends no recovery again.
  const s = setup(on, { phase:'executing' })
  const clock = mock.clock(on)
  const lease = goneRestartLease(s)
  lease.owner_process = 'own'
  const sends = []
  on('session.send', (_, e) => { sends.push(e); return { isDelivered:false, reason:'agent record not readable yet' } })
  await $.session.start({ surface:'terminal', isInteractive:true, cwd:'/isolated' })
  await clock.settle()
  await clock.advance(60000)
  await clock.advance(60000)
  expect(restartRecoveries(sends).length).toBe(1)
})
test('ordinary native specialist agents are not forced through Work dispatch', async ($, on) => {
  const s = setup(on, {phase:'executing'})
  s.parallelStatus = () => ({version:1,policy:{enabled:true,paused:false},leases:{}})
  let started = false
  on('agent.spawn', () => { started = true; return { model:'fixture' } })
  await $.agent.spawn({tool_use_id:'',prompt:'Read source only',description:'Inspect implementation',
    subagentType:'Explore',provider:{plugin:'engine',tier:'core'},parentModel:'fixture',background:true,
    fork:false})
  expect(started).toBe(true)
})
test('direct resume of a parked fork reaches native with no receipt or slot', async ($, on) => {
  const s = setup(on, {phase:'planning'})
  const lease = {id:'parked-lease',item_id:'n284',state:'waiting_input',slot:false,
    host_id:'parked-fork',agent_name:'work-auto-parked',plan_version:1}
  s.parallelStatus = () => ({version:1,policy:{enabled:true,paused:true},leases:{[lease.id]:lease},
    capabilities:['durable_recovery_attempt']})
  let started = false
  on('agent.spawn', () => { started = true; return {model:'fixture',agentId:lease.host_id} })
  const result = await $.agent.spawn({tool_use_id:'',prompt:'Current status?',description:'Work n284',
    subagentType:'fork',provider:{plugin:'engine',tier:'core'},parentModel:'fixture',background:true,
    fork:true,resume:{agentId:lease.host_id},name:lease.agent_name})
  expect(started).toBe(true)
  expect(result.agentId).toBe(lease.host_id)
  expect(s.hostCalls.some(e => e.args?.event === 'recovery_prepare')).toBe(false)
})
test('main recovers a projected P0 rework through its existing child, not generic durable recovery', async ($, on) => {
  const s = setup(on, { phase: 'executing' })
  const lease = { id:'rework-lease', item_id:'n2', role:'resume', state:'waiting_input', slot:false,
    host_id:'original-agent', agent_name:'work-rework-rework-lease-a1', plan_version:1, owner_process:'own',
    effective_priority:'P0', wait_clear_now:true, wait_cleared:false }
  s.parallelStatus = () => ({ version:1, capabilities:['durable_recovery_attempt'],
    policy:{enabled:true,paused:false}, leases:{[lease.id]:lease},
    coordination:{runs:[{lease_id:lease.id,agent_id:lease.host_id,generation:2,state:'waiting',
      exit:{kind:'question',digest:'a'.repeat(64)}}]} })
  const events=[]
  s.parallelEvent = args => {
    events.push(args.event)
    if (args.event === 'reacquire') {
      lease.slot = true
      return {version:2,state:'slot_acquired',slot_reacquired:true,send_id:'send1',
        parent_intent_id:'intent1',child_generation:1,send_receipt:'b'.repeat(64)}
    }
    if (args.event === 'resume') lease.state = 'running'
    return {version:3}
  }
  const sends=[]
  on('session.send', (_, e) => { sends.push(e); return {isDelivered:true} })
  const result = await $.tool.call({tool:T+'work_parallel_event',event:'recover_parked_worker',
    lease_id:lease.id,generation:2,detail_digest:'a'.repeat(64),evidence:'Resume existing approved assignment only.'})
  expect(result.deny).toBeUndefined()
  expect(sends.length).toBe(1)
  expect(events.includes('recovery_prepare')).toBe(false)
  expect(events.includes('p0_reacquire_complete')).toBe(true)
  expect(lease.state).toBe('running')
  expect(s.tools.some(e => e.tool === 'Agent')).toBe(false)
})

test('live Work settings command works while board is off without model prompt', async ($, on) => {
  const s = setup(on, { enabled: false })
  s.liveSettings = [{ key: 'work_mode', label: 'Work mode', value: true }]
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const result = await $.command.run({ command: 'work-mode', args: 'settings work_mode=on' })
  expect(result.text).toContain('Work mode')
  expect(s.prompts || 0).toBe(0)
})

test('/work-mode discard-failed reaches the host operation, shows the counts, and starts no model turn', async ($, on) => {
  const s = setup(on, { enabled: false })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const before = s.prompts || 0
  const all = await $.command.run({ command: 'work-mode', args: 'discard-failed' })
  expect(all.text).toContain('Side receipts discarded: 2')
  expect(all.text).toContain('skipped (a side actor holds it): 1')
  expect(all.text).toContain('already terminal: 3')
  const one = await $.command.run({ command: 'work-mode', args: 'discard-failed source_context' })
  expect(one.text).toContain('category source_context')
  const calls = s.hostCalls.filter(c => c.tool === 'work_side_discard_failed')
  expect(calls.map(c => c.args.category ?? null)).toEqual([null, 'source_context'])
  expect(calls.every(c => c.args._host?.token === 'fixture-host-token')).toBe(true)
  expect((await $.command.run({ command: 'work-mode', args: 'discard-failed Bad;Name' })).text).toContain('Usage')
  expect((await $.command.run({ command: 'work-mode', args: 'help' })).text).toContain('/work-mode discard-failed [category]')
  expect(s.prompts || 0).toBe(before)
  // A model's call to the host-only tool is refused.
  const denied = await $.tool.call({ tool: 'mcp__ciel-runtime-router__work_side_discard_failed' })
  expect(denied.deny).toContain('called only by the Ciel Work host')
})

test('side intake command calls MCP and keeps main prompt untouched', async ($, on) => {
  const s = setup(on, { enabled: true, phase: 'executing', continuation: { actionable: 1 }, queue: [] })
  s.sideReceipt = { accepted: true, item_id: 'n50', recap: 'request' }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const before = s.prompts || 0
  const result = await $.command.run({ command: 'btw_with_mcp', args: '{"event_key":"source:1","text":"request"}' })
  expect(result.text).toContain('ACK n50')
  expect(s.prompts || 0).toBe(before)
})

test('immediate command, router tree, bounded prompt context', async ($, on) => {
  const s = setup(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  expect(s.registered.immediate).toBe(true)
  expect(s.registered.name).toBe('work-mode')
  expect((await $.command.run({ command: 'work-mode', args: 'tree' })).text).toContain('Goal -> phase')
  const r = await $.prompt.submit({ text: 'Do it', context: ['existing'], wait: false })
  expect(r.context[0]).toBe('existing')
  expect(r.context[1]).toContain('work_plan_set')
  expect(r.context[1].length < 4000).toBe(true)
})
test('ordinary file edits in main and forks never read the Work board or replace native checks', async ($, on) => {
  const s = setup(on)
  for (const phase of ['planning', 'executing', 'malformed']) {
    s.snapshot.phase = phase
    s.offline = phase === 'malformed'
    for (const agentId of [undefined, 'child']) {
      for (const tool of ['Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'apply_patch']) {
        s.nativeVerdict = {decision:'allow'}
        expect((await $.tool.call({ tool, file_path: '/x', agentId })).result).toBe('ok')
        for (const decision of ['allow', 'ask', 'deny']) {
          s.nativeVerdict = { decision, reason:'native file policy' }
          expect(await $.tool.check({tool,input:{file_path:'/x'},agentId})).toEqual(s.nativeVerdict)
        }
      }
    }
  }
  expect(s.calls.length + s.hostCalls.length).toBe(0)
})
test('shells retain native policy and disabling Work hides its prompt context', async ($, on) => {
  const s = setup(on)
  for (const tool of ['Bash', 'PowerShell']) {
    expect((await $.tool.check({ tool, input: {} })).decision).toBe('allow')
    expect((await $.tool.check({ tool, input: {}, isReadOnly: true })).decision).toBe('allow')
  }
  s.snapshot.enabled = false
  expect((await $.tool.call({ tool: 'Write', file_path: '/x', content: 'x' })).deny).toBeUndefined()
  expect((await $.prompt.submit({ text: 'x', wait: false })).context).toBeUndefined()
})
for (const tool of ['Bash', 'PowerShell']) {
  test(tool + ' never depends on Work status or rewrites native permission results', async ($, on) => {
    const s = setup(on)
    for (const state of ['planning', 'executing', 'disabled', 'offline', 'malformed']) {
      s.snapshot.enabled = state !== 'disabled'; s.offline = state === 'offline'
      s.snapshot.phase = state === 'malformed' ? 'bogus' : state === 'executing' ? 'executing' : 'planning'
      for (const agentId of [undefined, 'child']) {
        const input = { tool, command: 'harmless marker', agentId }
        const before = s.calls.length
        s.nativeVerdict = { decision: 'allow' }
        expect((await $.tool.call(input)).result).toBe('ok')
        expect(s.tools.at(-1).tool).toBe(input.tool)
        expect(s.tools.at(-1).command).toBe(input.command)
        expect(s.tools.at(-1).agentId).toBe(input.agentId)
        for (const isReadOnly of [undefined, true, false]) {
          for (const decision of ['allow', 'ask', 'deny']) {
            s.nativeVerdict = { decision, reason: 'native policy' }
            const check = { tool, input: { command: input.command }, agentId, isReadOnly }
            expect(await $.tool.check(check)).toEqual(s.nativeVerdict)
            expect(s.nativeChecks.at(-1).input).toEqual(check.input)
            expect(s.nativeChecks.at(-1).isReadOnly).toBe(isReadOnly)
            expect(s.nativeChecks.at(-1).agentId).toBe(agentId)
          }
        }
        expect(s.calls.length).toBe(before)
      }
    }
  })
}
test('unavailable and malformed status do not prevent edits', async ($, on) => {
  const s = setup(on); s.offline = true
  expect((await $.tool.call({ tool: 'Write', file_path: '/x' })).result).toBe('ok')
  expect((await $.command.run({ command: 'work-mode', args: 'status' })).text).toContain('unavailable')
  expect((await $.tool.call({ tool: 'Read', file_path: '/x' })).deny).toBeUndefined()
  s.offline = false; s.snapshot.phase = 'bogus'
  expect((await $.tool.call({ tool: 'Edit', file_path: '/x' })).result).toBe('ok')
})
test('auto strips forged confirmation and refreshes after result', async ($, on) => {
  const s = setup(on)
  await $.tool.call({ tool: T + 'work_execute', user_confirmed: true })
  expect(s.tools[0].user_confirmed).toBeUndefined()
  expect(s.calls.length).toBe(2)
})
for (const answer of ['Approve', 'Keep planning', 'Other']) {
  test('ask: ' + answer, async ($, on) => {
    const s = setup(on, { approval: 'ask' }); s.answer = answer
    const r = await $.tool.call({ tool: T + 'work_execute', user_confirmed: true })
    // M1: the model's call never goes on; the host records the person's answer
    // itself, attested under _host (register.js work_execute approval branch).
    expect(s.tools.filter(t => t.tool === T + 'work_execute').length).toBe(0)
    const recorded = s.calls.filter(c => c.tool === 'work_execute')
    expect(recorded.length).toBe(answer === 'Approve' ? 1 : 0)
    if (answer === 'Approve') {
      expect(recorded[0].args.user_confirmed).toBe(true)
      expect(recorded[0].args._host.internal).toBe(true)
      expect(recorded[0].args._host.user_confirmed).toBe(true)
      expect(recorded[0].args.expected_version).toBe(1)
      expect(r.deny).toBeUndefined()
    } else expect(r.deny).toContain('not approved')
  })
}
test('approval rejects changed plan', async ($, on) => {
  const s = setup(on, { approval: 'ask' }); s.change = true
  expect((await $.tool.call({ tool: T + 'work_execute' })).deny).toContain('changed')
  expect(s.tools.filter(t => t.tool === T + 'work_execute').length).toBe(0)
})

test('SessionMode planning, progress, off and unavailable are read-only renders', async ($, on) => {
  const s = setup(on)
  const render = async () => {
    const before = s.calls.length
    const ui = await $.ui.mount({ plugin: 'engine', component: 'SessionMode', props: { modes: ['auto', 'work: stale'] }, surface: 'terminal' })
    expect(s.calls.length).toBe(before)
    const modes = s.rendered.props.modes
    await ui.unmount()
    return modes
  }
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect((await render())[1]).toContain('work: plan 0/2')
  s.snapshot.phase = 'executing'; s.snapshot.done = 1
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect((await render())[1]).toContain('work: run 1/2')
  s.offline = true
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect(await render()).toEqual(['auto', 'work: unavailable'])
  s.offline = false; s.snapshot.enabled = false
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect(await render()).toEqual(['auto'])
})
test('offline shells delegate but execute and missing approval tree still fail closed', async ($, on) => {
  const s = setup(on, { approval: 'ask' }); s.offline = true
  expect((await $.tool.call({ tool: 'Bash', command: 'anything' })).deny).toBeUndefined()
  expect((await $.tool.call({ tool: T + 'work_execute' })).deny).toContain('unavailable')
  s.offline = false; s.failText = true
  expect((await $.tool.call({ tool: T + 'work_execute' })).deny).toContain('not obtained')
  expect(s.tools.map(t => t.tool)).toEqual(['Bash'])
})
test('every Work result refreshes; another server is not treated as Work', async ($, on) => {
  const s = setup(on)
  for (const tool of ['work_plan_set', 'work_node_add', 'work_node_update', 'work_node_remove',
    'work_select', 'work_replan', 'work_status']) {
    const before = s.calls.length
    await $.tool.call({ tool: T + tool })
    expect(s.calls.length - before).toBe(1)
  }
  const before = s.calls.length
  await $.tool.call({ tool: 'mcp__other__work_execute', user_confirmed: true })
  expect(s.calls.length).toBe(before)
})

test('agent work_mode_set changes prompt context but never gates native edits', async ($, on) => {
  const s = setup(on)
  expect((await $.tool.call({ tool: 'Edit', file_path: '/x' })).result).toBe('ok')
  const before = s.calls.length
  await $.tool.call({ tool: T + 'work_mode_set', enabled: false })
  expect(s.calls.length - before).toBe(1)
  expect(s.tools.at(-1).session_id).toBe('claude:session-a')
  expect((await $.tool.call({ tool: 'Edit', file_path: '/x' })).deny).toBeUndefined()
  expect((await $.prompt.submit({ text: 'Do it', context: ['existing'], wait: false })).context).toEqual(['existing'])
  await $.tool.call({ tool: T + 'work_mode_set', enabled: true })
  expect((await $.tool.call({ tool: 'Edit', file_path: '/x' })).result).toBe('ok')
  expect((await $.prompt.submit({ text: 'Do it', context: ['existing'], wait: false })).context[1]).toContain('work_plan_set')
})

test('work_storage carries the conversation identity like every other Work tool', async ($, on) => {
  // Celly 2026-12-06: work_storage status/integrity answered "conversation identity is
  // unavailable" because the host did not attach session_id to it.
  const s = setup(on)
  await $.tool.call({ tool: T + 'work_storage', action: 'status', session_id: 'claude:someone-else' })
  const storage = s.tools.filter(row => row.tool === T + 'work_storage')
  expect(storage.length).toBe(1)
  expect(storage[0].session_id).toBe('claude:session-a')
  expect(storage[0].action).toBe('status')
})

test('conversation changes isolate every router read and override forged tool session ids', async ($, on) => {
  const s = setup(on)
  await $.tool.call({ tool: T + 'work_status', session_id: 'claude:someone-else' })
  expect(s.tools[0].session_id).toBe('claude:session-a')
  expect(s.calls.every(c => c.args.session_id === 'claude:session-a')).toBe(true)
  s.sessionId = 'session-b'
  await $.command.run({ command: 'work-mode', args: 'tree' })
  expect(s.calls.at(-1).args.session_id).toBe('claude:session-b')
  expect(s.calls.at(-2).args.session_id).toBe('claude:session-b')
  s.sessionId = ''
  expect((await $.tool.call({ tool: T + 'work_plan_set', goal: 'bad' })).deny).toContain('unavailable')
})

test('approval rejects a conversation switch even when plan counters match', async ($, on) => {
  const s = setup(on, { approval: 'ask' }); s.changeSession = true
  expect((await $.tool.call({ tool: T + 'work_execute' })).deny).toContain('changed')
  expect(s.tools.filter(t => t.tool === T + 'work_execute').length).toBe(0)
})

const STOP = { hook_event_name: 'Stop', session_id: 'session-a', transcript_path: '/isolated/transcript',
  cwd: '/isolated', stop_hook_active: false }
function continuing(on, extra = {}) {
  const s = hints(on, { auto_continue: true, phase: 'executing', continuation: {
    actionable: 1, next: { id: 'leaf', title: 'Verify next' }, waiting: [] }, ...extra })
  s.stopResult = {}
  on('classic.Stop', () => s.stopResult)
  return s
}
test('gate checker observes at a turn end and submits no prompt of its own', { timeoutMs: 30000 }, async ($, on) => {
  const s = continuing(on, { continuation: { actionable: 0, next: null,
    waiting: [{ id: 'n586', waiting_on: 'connector' }], blocked: 0 } })
  const clock = mock.clock(on)
  s.liveSettings = [{ key: 'work_gate_check_minutes', value: 10 }]
  s.parallelStatus = () => ({ ...HOST_REPLIES.work_parallel_status, forks: { available: true, confirmed_count: 0 } })
  const prompts = s.promptTexts = [] as string[]
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.settle()
  await $.turn.start({ turnId: 'first', text: 'Hello' })
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.logs.join(' ')).not.toContain('unfinished items remain but none can run now')
  await $.turn.complete({ ...TURN_DONE, turnId: 'first' })
  await clock.advance(240000)
  expect(prompts).toEqual([])
  await $.turn.start({ turnId: 'second', text: 'Still talking' })
  await $.turn.complete({ ...TURN_DONE, turnId: 'second' })
  await clock.advance(299999)
  expect(prompts).toEqual([])
  await clock.advance(1)
  expect(prompts).toHaveLength(0)
  const polls = s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  expect(polls.length).toBeGreaterThan(0)
  expect(polls.every(e => Array.isArray(e.args.forks) && e.args.forks.length === 0)).toBe(true)
  await clock.advance(360000)
  expect(prompts).toHaveLength(0)
})
// User 2026-12-19: discovery reaches main after the idle interval
// (work_gate_check_minutes), never at the Stop, never without an unfinished item.
const DISCOVERY = { discovery: { enabled: true, instruction: 'search walkie' },
  continuation: { actionable: 0, next: null, waiting: [], blocked: 0 } }
function discoveryFixture(on, extra = {}) {
  const s = continuing(on, { ...DISCOVERY, ...extra })
  const clock = mock.clock(on)
  const appends = [] as string[]
  on('session.append', (_, e, next) => { appends.push(e.message.content[0].text); return next(e) })
  s.agents = []
  s.gateReply = args => args.operation === 'poll' ? { state: 'no_waiting_items', interval_minutes: 5 } : { state: 'main_active' }
  const found = () => appends.filter(text => text.includes('Work 미결 아이템 탐색'))
  return { s, clock, found }
}
async function idleTurn($, clock, turnId) {
  await $.turn.start({ turnId, text: 'work' })
  const stop = await $.classic.Stop(STOP)
  await $.turn.complete({ ...TURN_DONE, turnId })
  await clock.settle()
  return stop
}
test('discovery waits for the idle interval and is not shown at the Stop', { timeoutMs: 30000 }, async ($, on) => {
  const { s, clock, found } = discoveryFixture(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.settle()
  const stop = await idleTurn($, clock, 't1')
  expect(stop.block).toBeUndefined()
  expect(s.logs.join(' ')).not.toContain('미결 아이템 탐색')
  await clock.advance(299000)
  expect(found()).toEqual([])
  await clock.advance(2000)
  expect(found()).toHaveLength(1)
  expect(found()[0]).toContain('Ciel Work 유휴 5분')
  expect(found()[0]).toContain('Work 미결 아이템 탐색: search walkie')
  // The wake's own turn on an unchanged board arms no second delivery.
  await idleTurn($, clock, 't2')
  await clock.advance(1200000)
  expect(found()).toHaveLength(1)
  // A person's input opens the next one, again only after the interval.
  await $.prompt.submit({ text: 'anything new?', wait: false })
  await idleTurn($, clock, 't3')
  await clock.advance(299000)
  expect(found()).toHaveLength(1)
  await clock.advance(2000)
  expect(found()).toHaveLength(2)
})
test('discovery is never sent when no item is unfinished', { timeoutMs: 30000 }, async ($, on) => {
  const { clock, found } = discoveryFixture(on, { active_root: { id: 'g1', title: 'Goal', status: 'done' }, queue: [] })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.settle()
  expect((await idleTurn($, clock, 't1')).block).toBeUndefined()
  await clock.advance(1800000)
  expect(found()).toEqual([])
})
test('activity during the idle interval cancels discovery', { timeoutMs: 30000 }, async ($, on) => {
  const { s, clock, found } = discoveryFixture(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.settle()
  await idleTurn($, clock, 't1')
  await clock.advance(200000)
  await $.prompt.submit({ text: 'person', wait: false })
  await clock.advance(400000)
  expect(found()).toEqual([])
  // A Work fork running when the interval ends also cancels it.
  await idleTurn($, clock, 't2')
  s.agents = [{ agentId: 'f1', name: 'Work n5', status: 'running' }]
  await clock.advance(400000)
  expect(found()).toEqual([])
})
// User 2026-12-10 (Celly): a restarted CLI whose items are all waiting or blocked,
// with main and the forks idle, gets the checker without a person turn.
test('gate checker: a session start arms one deferred check, off the start phase', { timeoutMs: 30000 }, async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  s.agents = []
  s.gateReply = args => args.operation === 'poll' && args.idle
    ? {state:'not_idle_long_enough',due_in:600,interval_minutes:10} : {state:'main_active'}
  const idlePolls = () => s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await clock.settle()
  expect(idlePolls().length).toBe(0)
  await clock.advance(15000)
  expect(idlePolls().length).toBe(1)
  expect(idlePolls()[0].args.forks).toEqual([])
  await clock.advance(599000)
  expect(idlePolls().length).toBe(1)
  await clock.advance(2000)
  expect(idlePolls().length).toBe(2)
  // A turn end re-arms at once.
  await $.turn.start({turnId:'t',text:'work'})
  await clock.settle()
  expect(s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.idle === false).length).toBe(1)
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.settle()
  expect(idlePolls().length).toBe(3)
})
// Ganti 2026-12-09: after a restart the host's epochs count from zero.
const GATE_RESUME_STATUS = { ...HOST_REPLIES.work_parallel_status, capabilities:['gate_checker','gate_resume'] }
test('gate checker: after a restart main is asked for instructions with no person turn', { timeoutMs: 30000 }, async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  const appends = []
  on('session.append', (_,e,next) => { appends.push(e.message.content[0].text); return next(e) })
  s.agents = []
  s.parallelStatus = () => GATE_RESUME_STATUS
  s.textReply = {texts:{gate_idle_instructions:'Read every instruction inventory page.'},fingerprint:'unified'}
  let idle = 0
  s.gateReply = args => {
    if (args.operation !== 'poll' || !args.idle) return {state:'main_active'}
    return ++idle === 1 ? {state:'not_idle_long_enough',due_in:600,interval_minutes:10}
      : {state:'instructions_required',instruction_epoch:0,total:1,version:2,interval_minutes:10}
  }
  const polls = () => s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll')
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await clock.advance(15000)
  expect(polls().length).toBe(1)
  // This process's first poll: its epochs count from zero again.
  expect([polls()[0].args.host_start, polls()[0].args.activity_epoch, polls()[0].args.fork_epoch]).toEqual([true, '1', '0'])
  expect('resume' in polls()[0].args).toBe(false)
  await clock.advance(601000)
  expect(polls().length).toBe(2)
  expect(polls()[1].args.host_start).toBeUndefined()
  expect(appends.filter(text => text.includes('Read every instruction inventory page.')).length).toBe(1)
})
test('gate checker: the start arm keeps a check a resumed main turn already armed', { timeoutMs: 30000 }, async ($, on) => {
  // Celly 2026-12-10 04:55Z: a plugin wake turn ended before the start phase
  // finished; the start phase's arm must not replace that check.
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  s.agents = []
  s.parallelStatus = () => GATE_RESUME_STATUS
  let release = null
  const slowTexts = new Promise(resolve => { release = resolve })
  s.gateReply = args => args.operation === 'poll' && args.idle
    ? {state:'not_idle_long_enough',due_in:600,interval_minutes:10} : {state:'main_active'}
  const idlePolls = () => s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'wake',text:'plugin wake'})
  await $.turn.complete({...TURN_DONE,turnId:'wake'})
  await clock.settle()
  const armed = idlePolls().length
  expect(armed).toBeGreaterThanOrEqual(1)
  release()
  await slowTexts
  await clock.advance(15000)
  // No extra observation from the start phase while the turn end's check is armed.
  expect(idlePolls().length).toBe(armed)
  await clock.advance(586000)
  expect(idlePolls().length).toBe(armed + 1)
})
test('gate checker: a router without gate_resume gets the start check but no host_start', async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  s.agents = []
  s.gateReply = args => args.operation === 'poll' && args.idle
    ? {state:'not_idle_long_enough',due_in:600,interval_minutes:10} : {state:'main_active'}
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await clock.advance(15000)
  const polls = s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll')
  expect(polls.length).toBe(1)
  expect(polls.some(e => 'host_start' in e.args || 'resume' in e.args)).toBe(false)
})
test('gate checker: a queued round starts the side pump without arming another check', { timeoutMs: 30000 }, async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  s.agents = []
  s.gateReply = args => args.operation === 'poll' && args.idle
    ? {state:'ready',queued:true,round_id:'r1',receipt_id:'1'.repeat(64),total:1,interval_minutes:10} : {state:'main_active'}
  const idlePolls = () => s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.settle()
  expect(idlePolls().length).toBe(1)
  expect(s.hostCalls.some(e => e.tool === 'work_side_claim')).toBe(true)
  await clock.advance(10 * 60000 - 1000)
  expect(idlePolls().length).toBe(1)
  await clock.advance(2000)
  // Admission is not completion: even a whole interval cannot retry it.
  expect(idlePolls().length).toBe(1)
})
test('gate checker: person input cancels the deferred check', { timeoutMs: 30000 }, async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  s.agents = []
  s.gateReply = args => args.operation === 'poll' && args.idle
    ? {state:'not_idle_long_enough',due_in:600,interval_minutes:10} : {state:'main_active'}
  const idlePolls = () => s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.settle()
  expect(idlePolls().length).toBe(1)
  const epoch = idlePolls()[0].args.activity_epoch
  await $.prompt.submit({text:'a person types', origin:{kind:'composer'}})
  await clock.advance(20 * 60000)
  expect(idlePolls().length).toBe(1)
  await $.turn.start({turnId:'u',text:'a person types'})
  await $.turn.complete({...TURN_DONE,turnId:'u'})
  await clock.settle()
  expect(idlePolls().length).toBe(2)
  expect(idlePolls()[1].args.activity_epoch).not.toBe(epoch)
})
// Its 20 mocked minutes run every 2 s side tick (600 claims), which outlasts
// the kit's default 5 s of real time on a loaded host (measured 2026-12-18:
// the hook finished, the test was cut at 5,013 ms).
test('gate checker: a compact while main is idle cancels the check and its end starts the idle clock again', { timeoutMs: 30000 }, async ($, on) => {
  // Ganti 2026-12-09: a finished round's compact at 01:37 cancelled the check and
  // no round ran until a person's turn ended at 02:26.
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  const fixture = compactFixture(on)
  s.agents = []
  s.gateReply = args => args.operation === 'poll' && args.idle
    ? {state:'not_idle_long_enough',due_in:600,interval_minutes:10} : {state:'main_active'}
  const idlePolls = () => s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.settle()
  expect(idlePolls().length).toBe(1)
  const epoch = idlePolls()[0].args.activity_epoch
  const compact = $.session.compact({...COMPACT, trigger:'manual'})
  await fixture.entered
  // The compact is activity: the armed check does not fire while it runs.
  await clock.advance(20 * 60000)
  expect(idlePolls().length).toBe(1)
  fixture.release(); await compact
  await clock.settle()
  // Its end re-arms with a new activity epoch, then the next check waits due_in.
  expect(idlePolls().length).toBe(2)
  expect(idlePolls()[1].args.activity_epoch).not.toBe(epoch)
  await clock.advance(599000)
  expect(idlePolls().length).toBe(2)
  await clock.advance(2000)
  expect(idlePolls().length).toBe(3)
})
test('gate checker: a compact inside a running turn leaves the arm to that turn\'s end', { timeoutMs: 30000 }, async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  const fixture = compactFixture(on)
  s.agents = []
  s.gateReply = args => args.operation === 'poll' && args.idle
    ? {state:'not_idle_long_enough',due_in:600,interval_minutes:10} : {state:'main_active'}
  const idlePolls = () => s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  const compact = $.session.compact(COMPACT)
  await fixture.entered
  fixture.release(); await compact
  await clock.advance(20 * 60000)
  expect(idlePolls().length).toBe(0)
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.settle()
  expect(idlePolls().length).toBe(1)
})
test('gate checker: an operator\'s round queued out of band is started by the periodic pump', async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  let manual = false
  s.gateReply = args => args.operation === 'status' ? (manual ? {round_id:'r9',manual:true,total:1} : {round_id:null,manual:false})
    : {state:'main_active'}
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await clock.advance(61000)
  const claims = () => s.hostCalls.filter(e => e.tool === 'work_side_claim').length
  const before = claims()
  manual = true
  await clock.advance(61000)
  expect(claims()).toBeGreaterThan(before)
  // The only poll is the start arm's one observation (main_active here); the
  // operator's round needs none.
  expect(s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll').length).toBe(1)
})
test('gate checker: an older router without the capability gets no gate calls', { timeoutMs: 30000 }, async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  s.parallelStatus = () => ({ version: 1, active_device: 0, leases: {}, policy: { max_active: 5, p1_reserved: 1 } })
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.advance(30 * 60000)
  expect(s.hostCalls.filter(e => e.tool === 'work_side_gate_check').length).toBe(0)
})
test('gate checker: main reads status and stores instructions; observations are the host\'s', async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  s.gateReply = args => args.operation === 'instructions' ? {stored:true,instruction_epoch:0,version:3} : {version:2,instruction_epoch:0}
  const stored = await $.tool.call({tool:T+'work_side_gate_check',operation:'instructions',epoch:0,text:'check CI run',expected_version:2})
  expect(stored.deny).toBeUndefined()
  expect(JSON.parse(stored.result).stored).toBe(true)
  const sent = s.hostCalls.find(e => e.tool === 'work_side_gate_check' && e.args.operation === 'instructions')
  expect(sent.args.session_id).toBe('claude:session-a')
  expect(sent.args._host).toBeDefined()
  const poll = await $.tool.call({tool:T+'work_side_gate_check',operation:'poll',idle:true,forks:[],activity_epoch:'9',fork_epoch:'9'})
  expect(poll.deny).toContain('main uses operation status')
  expect(s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll').length).toBe(0)
})
test('gate checker counts native forks, not stale validating ledger work', async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n446',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  s.liveSettings = [{key:'work_gate_check_minutes',value:10}]
  s.parallelStatus = () => ({...HOST_REPLIES.work_parallel_status,forks:{
    available:true,confirmed_count:0,validating:[{item_id:'n425',state:'accepted',native:{status:'idle'}}],
  }})
  s.agents = []
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.advance(60000)
  const polls = s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  expect(polls.length).toBeGreaterThan(0)
  expect(polls.every(e => Array.isArray(e.args.forks) && e.args.forks.length === 0)).toBe(true)
})
test('gate checker asks main for instructions once per instruction epoch', { timeoutMs: 30000 }, async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  const appends = []
  on('session.append', (_,e,next) => { appends.push(e.message.content[0].text); return next(e) })
  s.liveSettings = [{key:'work_gate_check_minutes',value:10}]
  s.parallelStatus = () => ({...HOST_REPLIES.work_parallel_status,forks:{available:true,confirmed_count:0}})
  s.textReply = {texts:{gate_idle_instructions:'Read every instruction inventory page.'},fingerprint:'unified'}
  let requested = false
  s.gateReply = args => {
    if (args.operation !== 'poll' || !args.idle) return {state:'main_active'}
    const state = requested ? 'awaiting_instructions' : 'instructions_required'
    requested = true
    return {state,instruction_epoch:0,total:501,version:1}
  }
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.advance(60000)
  expect(appends.filter(text => text.includes('Read every instruction inventory page.')).length).toBe(1)
  expect(appends.join(' ')).toContain('"total":501')
  // Main's reply turn without storing instructions must not trigger a second request.
  await $.turn.start({turnId:'reply',text:'reading'})
  await $.turn.complete({...TURN_DONE,turnId:'reply'})
  await clock.advance(600000)
  expect(appends.filter(text => text.includes('Read every instruction inventory page.')).length).toBe(1)
})
test('gate checker withholds idle admission while a native fork is resuming', { timeoutMs: 30000 }, async ($, on) => {
  const s = continuing(on, { continuation: { actionable: 0, waiting: [{id:'n1',waiting_on:'CI'}] } })
  const clock = mock.clock(on)
  s.liveSettings = [{key:'work_gate_check_minutes',value:10}]
  s.parallelStatus = () => ({...HOST_REPLIES.work_parallel_status,forks:{available:true,confirmed_count:0}})
  s.agents = [{id:'native-fork',type:'fork',status:'resuming',spawnedBy:'engine'}]
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.advance(600000)
  const polls = s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  expect(polls.length).toBeGreaterThan(0)
  expect(polls.every(e => e.args.forks === null || e.args.forks.some(f => f.status === 'resuming'))).toBe(true)
  expect(s.promptTexts || []).toEqual([])
})
test('gate checker treats an unknown native status as unknown, not zero', async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  s.liveSettings = [{key:'work_gate_check_minutes',value:10}]
  s.agents = [{id:'future-fork',type:'fork',status:'unrecognized',spawnedBy:'engine'}]
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.advance(60000)
  const polls = s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll' && e.args.idle)
  expect(polls.length).toBeGreaterThan(0)
  expect(polls.every(e => e.args.forks === null)).toBe(true)
})
test('native evidence never marks a listed unsupported-state fork missing', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  s.agents = [{id:'transition-fork',type:'fork',status:'resuming',name:'work-auto-transition'}]
  s.parallelStatus = () => ({...HOST_REPLIES.work_parallel_status,
    leases:{transition:{id:'transition',scope:'claude:session-a',item_id:'n1',state:'running',
      slot:true,host_id:'transition-fork',owner_process:'own'}},
    coordination:{runs:[],receipts:[]}})
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await clock.advance(16000)
  const observations = s.hostCalls.filter(e => e.tool === 'work_parallel_event' && e.args.event === 'native_observation')
  expect(observations.length).toBeGreaterThan(0)
  expect(observations.every(e => e.args.complete === false)).toBe(true)
})
test('periodic native observation retries after a failed list while main is busy', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  s.agents = [{id:'retry-fork',type:'fork',status:'running',name:'work-auto-retry'}]
  s.parallelStatus = () => ({...HOST_REPLIES.work_parallel_status,
    leases:{retry:{id:'retry',scope:'claude:session-a',item_id:'n1',state:'running',
      slot:true,host_id:'retry-fork',owner_process:'own'}},
    coordination:{runs:[],receipts:[]}})
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'busy-native-retry',text:'working'})
  await clock.advance(16000)
  s.agentsError = new Error('temporary native outage')
  await clock.advance(16000)
  const before = s.hostCalls.filter(e => e.tool === 'work_parallel_event' && e.args.event === 'native_observation').length
  s.agentsError = null
  await clock.advance(16000)
  const after = s.hostCalls.filter(e => e.tool === 'work_parallel_event' && e.args.event === 'native_observation').length
  expect(after).toBeGreaterThan(before)
})
test('gate checker reports a failed native list as unknown, never zero', async ($, on) => {
  const s = continuing(on, {continuation:{actionable:0,waiting:[{id:'n1',waiting_on:'CI'}]}})
  const clock = mock.clock(on)
  s.liveSettings = [{key:'work_gate_check_minutes',value:10}]
  s.agentsError = new Error('engine list unavailable')
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'t',text:'work'})
  await $.turn.complete({...TURN_DONE,turnId:'t'})
  await clock.advance(60000)
  const polls = s.hostCalls.filter(e => e.tool === 'work_side_gate_check' && e.args.operation === 'poll')
  expect(polls.some(e => e.args.forks === null)).toBe(true)
  expect(polls.some(e => Array.isArray(e.args.forks) && e.args.forks.length === 0)).toBe(false)
})
test('background work does not suppress one bounded wait reassessment', async ($, on) => {
  continuing(on, { discovery: { enabled: false }, continuation: { actionable: 0, next: null,
    waiting: [{ id: 'n586', waiting_on: 'publish and connector' }], blocked: 0 } })
  const event = { ...STOP, background_tasks: [{ id: 'publish' }] }
  const first = await $.classic.Stop(event)
  expect(first.block).toBeUndefined()
  expect(first.block).toBeUndefined()
  expect((await $.classic.Stop(event)).block).toBeUndefined()
})
retiredStop('normal Stop continues, unchanged plan is bounded, progress and user input reset it', async ($, on) => {
  const s = continuing(on)
  expect((await $.classic.Stop(STOP)).block).toContain('Verify next')
  expect((await $.classic.Stop({ ...STOP, stop_hook_active: true })).block).toContain('last continuation')
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.toasts.length).toBe(1)
  s.snapshot.version++
  expect((await $.classic.Stop(STOP)).block).toContain('approved scope')
  await $.prompt.submit({ text: 'continue', wait: false })
  expect((await $.classic.Stop(STOP)).block).toContain('Verify next')
})
for (const extra of [{ enabled: false }, { auto_continue: false }, { continuation: { actionable: 0 } },
  { phase: 'planning', approval: 'ask', ready: true }]) {
  test('Stop guard ' + JSON.stringify(extra), async ($, on) => {
    continuing(on, extra)
    expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  })
}
retiredStop('Stop continues independent Work despite background tasks; excludes children, other conversations and offline', async ($, on) => {
  const s = continuing(on)
  expect((await $.classic.Stop({ ...STOP, background_tasks: [{ id: 'b' }] })).block).toContain('proceed only with independent Work')
  expect((await $.classic.Stop({ ...STOP, agent_id: 'child' })).block).toBeUndefined()
  expect((await $.classic.Stop({ ...STOP, session_id: 'other' })).block).toBeUndefined()
  s.offline = true
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
})
// .14 ARA: queued goals remained while every runnable step waited or was blocked; the stop was silent.
const STALLED = { continuation: { actionable: 0, next: null, waiting: [{ id: 'n76', title: 'Deploy', waiting_on: 'peer review' }],
  blocked: 8, held: 0 }, queue: [{ id: 'n1', title: 'Queued', status: 'in_progress', done: 22, total: 24 },
  { id: 'n42', title: 'Closed steps', status: 'blocked', done: 5, total: 5 }] }
retiredStop('a stop with unfinished but unrunnable Work explains why, once per state, without continuing', async ($, on) => {
  const s = continuing(on, STALLED)
  const first = await $.classic.Stop(STOP)
  expect(first.block).toBeUndefined()
  expect(s.logs.length).toBe(1)
  expect(s.logs[0]).toContain('none can run now')
  expect(s.logs[0]).toContain('n76 ◷ peer review')
  expect(s.logs[0]).toContain('8 blocked step(s)')
  expect(s.logs[0]).toContain('every step done but goal still open: n42')
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.logs.length).toBe(1)
  await $.prompt.submit({ text: 'injected', isMeta: true, wait: false })
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.logs.length).toBe(1)
  await $.prompt.submit({ text: 'why did it stop?', wait: false })
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.logs.length).toBe(2)
  s.snapshot.continuation = { ...STALLED.continuation, blocked: 9 }
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.logs[2]).toContain('9 blocked step(s)')
  expect(s.toasts.length).toBe(0)
  s.snapshot.continuation = { actionable: 0, next: null, waiting: [], blocked: 0, held: 2 }
  await $.classic.Stop(STOP)
  expect(s.logs[3]).toContain('2 goal(s) held behind the urgent goal')
})
retiredStop('a runnable item is still pushed after an explained stall, with the same no-progress bound', async ($, on) => {
  const s = continuing(on, STALLED)
  await $.classic.Stop(STOP)
  s.snapshot.continuation = { actionable: 1, next: { id: 'n2', title: 'Runnable step' }, waiting: [], blocked: 8, held: 0 }
  s.snapshot.version++
  expect((await $.classic.Stop(STOP)).block).toContain('The next item is n2: Runnable step')
  expect((await $.classic.Stop(STOP)).block).toContain('last continuation')
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.toasts.length).toBe(1)
  expect(s.logs.at(-1)).toContain('paused: the plan did not change')
  expect(s.logs.at(-1)).toContain('n2 Runnable step')
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.logs.filter(l => l.includes('paused')).length).toBe(1)
})
retiredStop('approval, background tasks and an unreadable status explain the stop; finished or off Work stays silent', async ($, on) => {
  const s = continuing(on, { ...STALLED, phase: 'planning', approval: 'ask', ready: true,
    continuation: { actionable: 1, next: { id: 'n2', title: 'Plan' }, waiting: [] } })
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.logs.at(-1)).toContain('waits for your approval')
  s.snapshot.phase = 'executing'
  s.snapshot.continuation = { actionable: 0, next: null, waiting: [{ id: 'n2', waiting_on: 'background result' }] }
  expect((await $.classic.Stop({ ...STOP, background_tasks: [{ id: 'b', type: 'subagent', status: 'running', description: 'x' }] })).block).toBeUndefined()
  expect(s.logs.at(-1)).toContain('n2 ◷ background result')
  s.offline = true
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  expect(s.logs.at(-1)).toContain('could not read the Work status')
  s.offline = false
  const before = s.logs.length
  s.snapshot.active_root = { id: 'g1', title: 'Goal', status: 'done' }; s.snapshot.queue = []
  s.snapshot.continuation = { actionable: 0, next: null, waiting: [], blocked: 0, held: 0 }
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  s.snapshot.active_root = { id: 'g1', title: 'Goal' }; s.snapshot.queue = STALLED.queue
  for (const extra of [{ auto_continue: false }, { enabled: false }]) {
    Object.assign(s.snapshot, extra)
    expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  }
  s.snapshot.enabled = true; s.snapshot.auto_continue = true
  expect((await $.classic.Stop({ ...STOP, agent_id: 'child' })).block).toBeUndefined()
  expect((await $.classic.Stop({ ...STOP, session_id: 'other' })).block).toBeUndefined()
  expect(s.logs.length).toBe(before)
})
retiredStop('background Work continuation reaches the same bounded block path, not person-only log', async ($, on) => {
  const s = continuing(on)
  const e = { ...STOP, background_tasks: [{ id: 'shell', type: 'local_bash', status: 'running' }] }
  const first = await $.classic.Stop(e)
  expect(first.block).toContain('The next item is leaf: Verify next')
  expect(first.block).toContain('Do not duplicate, poll, cancel or mark those tasks done')
  expect(s.logs.length).toBe(0)
  expect((await $.classic.Stop(e)).block).toContain('last continuation')
  expect((await $.classic.Stop(e)).block).toBeUndefined()
  expect(s.logs.at(-1)).toContain('plan did not change')
  s.snapshot.version++
  expect((await $.classic.Stop(e)).block).toContain('Verify next')
})
test('a Stop read superseded by a newer successful read is not reported as unavailable', async ($, on) => {
  const s = continuing(on, STALLED); const clock = mock.clock(on)
  let release
  s.waitStatus = () => new Promise(resolve => { release = resolve })
  const stop = $.classic.Stop(STOP)
  await clock.settle()
  expect(s.activeReads).toBe(1)
  s.waitStatus = null
  expect((await $.command.run({ command: 'work-mode', args: 'status' })).text).toContain('"version": 1')
  release()
  expect((await stop).block).toBeUndefined()
  expect(s.logs.some(l => l.includes('could not read'))).toBe(false)
})
retiredStop('auto planning continues decomposition but never crosses an approval boundary', async ($, on) => {
  continuing(on, { phase: 'planning', approval: 'auto', ready: false })
  expect((await $.classic.Stop(STOP)).block).toContain('No new scope or approval boundary')
})

// Native lifecycle dispatches, not a synthetic prompt or Work mutation.
const COMPACT = { trigger: 'auto', messages: [{ role: 'user', text: 'Owned compact fixture', toolUses: [] }] } as const
function compactFixture(on, outcome = 'complete') {
  let enter, release
  const entered = new Promise(resolve => { enter = resolve })
  const wait = new Promise(resolve => { release = resolve })
  const calls = []
  on('session.compact', async (_, e) => {
    calls.push(e); enter()
    await wait
    if (outcome === 'fail') throw new Error('Owned compact failure')
    return outcome === 'skip' ? { skip: 'Owned compact veto' }
      : { messages: e.messages, tokensBefore: 950, tokensAfter: 100 }
  })
  return { entered, release, calls }
}
for (const extra of [{}, STALLED, { phase: 'planning', approval: 'ask', ready: true }]) {
  retiredStop('main compact suppresses Stop decisions and reads ' + JSON.stringify(extra), async ($, on) => {
    const s = continuing(on, extra); mock.clock(on)
    const fixture = compactFixture(on)
    const compact = $.session.compact(COMPACT)
    await fixture.entered
    const before = s.calls.length
    try {
      for (let i = 0; i < 4; i++) expect((await $.classic.Stop(STOP)).block).toBeUndefined()
      expect(s.calls.length).toBe(before)
      expect(s.logs.length).toBe(0)
      expect(s.toasts.length).toBe(0)
    } finally { fixture.release() }
    const result = await compact
    expect(result.tokensAfter).toBe(100)
    expect(result.messages[0].text).toBe('Owned compact fixture')
    expect(s.tools.length).toBe(0)
    expect(s.snapshot.phase).toBe(extra.phase || 'executing')
    if (!extra.continuation && extra.approval !== 'ask') {
      expect((await $.classic.Stop(STOP)).block).toContain('Verify next')
      expect((await $.classic.Stop(STOP)).block).toContain('last continuation')
      expect((await $.classic.Stop(STOP)).block).toBeUndefined()
    }
  })
}
for (const outcome of ['complete', 'skip', 'fail']) {
  retiredStop('main compact settlement resets no-progress without synthetic continuation: ' + outcome, async ($, on) => {
    const s = continuing(on, { focus: { node_ids: ['leaf'], exhausted: false }, approval: 'ask' }); mock.clock(on)
    const fixture = compactFixture(on, outcome)
    expect((await $.classic.Stop(STOP)).block).toContain('Verify next')
    expect((await $.classic.Stop(STOP)).block).toContain('last continuation')
    expect((await $.classic.Stop(STOP)).block).toBeUndefined()
    const before = s.calls.length
    const compact = $.session.compact(COMPACT).then(value => ({ value }), error => ({ error }))
    await fixture.entered
    try { expect((await $.classic.Stop(STOP)).block).toBeUndefined() }
    finally { fixture.release() }
    const result = await compact
    if (outcome === 'skip') expect(result.value.skip).toBe('Owned compact veto')
    if (outcome === 'fail') expect(Boolean(result.error)).toBe(true)
    expect(s.calls.length).toBe(before)
    expect(s.tools.length).toBe(0)
    expect(s.prompts || 0).toBe(0)
    expect(s.snapshot.focus.node_ids).toEqual(['leaf'])
    expect(s.snapshot.approval).toBe('ask')
    expect((await $.classic.Stop(STOP)).block).toContain('Verify next')
    expect((await $.classic.Stop(STOP)).block).toContain('last continuation')
    expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  })
}
for (const extra of [{ agentId: 'child' }, { trigger: 'precompute' }]) {
  retiredStop('child or precompute compact neither suppresses nor resets main Stop ' + JSON.stringify(extra), async ($, on) => {
    const s = continuing(on); mock.clock(on)
    const fixture = compactFixture(on)
    expect((await $.classic.Stop(STOP)).block).toContain('Verify next')
    const compact = $.session.compact({ ...COMPACT, ...extra })
    await fixture.entered
    try { expect((await $.classic.Stop(STOP)).block).toContain('last continuation') }
    finally { fixture.release() }
    await compact
    expect((await $.classic.Stop(STOP)).block).toBeUndefined()
    expect(s.logs.at(-1)).toContain('plan did not change')
    expect(fixture.calls[0].trigger).toBe(extra.trigger || 'auto')
    expect(fixture.calls[0].agentId).toBe(extra.agentId)
  })
}

for (const settledFirst of [false, true]) {
  retiredStop('compact entering during Stop read invalidates late decision; settled first=' + settledFirst, async ($, on) => {
    const s = continuing(on); mock.clock(on)
    const fixture = compactFixture(on)
    let release, entered
    const readEntered = new Promise(resolve => { entered = resolve })
    s.waitStatus = () => new Promise(resolve => { release = resolve; entered() })
    const stop = $.classic.Stop(STOP)
    await readEntered
    const compact = $.session.compact(COMPACT)
    await fixture.entered
    if (settledFirst) { fixture.release(); await compact }
    try {
      release()
      expect((await stop).block).toBeUndefined()
      expect(s.logs.length).toBe(0)
      expect(s.toasts.length).toBe(0)
    } finally { fixture.release() }
    await compact
    s.waitStatus = null
    expect((await $.classic.Stop(STOP)).block).toContain('Verify next')
    expect((await $.classic.Stop(STOP)).block).toContain('last continuation')
  })
}
for (const offline of [false, true]) {
  retiredStop('compact invalidates an outstanding stalled or failed Stop read without logging; offline=' + offline, async ($, on) => {
    const s = continuing(on, STALLED); const clock = mock.clock(on)
    const fixture = compactFixture(on)
    let release
    s.waitStatus = () => new Promise(resolve => { release = resolve })
    const stop = $.classic.Stop(STOP)
    await clock.settle()
    const compact = $.session.compact(COMPACT)
    await fixture.entered
    s.offline = offline
    fixture.release(); await compact
    release()
    expect((await stop).block).toBeUndefined()
    expect(s.logs.length).toBe(0)
    expect(s.toasts.length).toBe(0)
    s.waitStatus = null; s.offline = false
    await $.classic.Stop(STOP)
    expect(s.logs.at(-1)).toContain('none can run now')
  })
}
retiredStop('session switch during Stop read cannot consume the new session continuation or version floor', async ($, on) => {
  const s = continuing(on); const clock = mock.clock(on)
  let release
  s.snapshot.version = 100
  s.waitStatus = () => new Promise(resolve => { release = resolve })
  const stop = $.classic.Stop(STOP)
  await clock.settle()
  s.sessionId = 'session-b'; s.snapshot.version = 1; s.waitStatus = null
  release()
  expect((await stop).block).toBeUndefined()
  expect(s.logs.length).toBe(0)
  expect((await $.classic.Stop({ ...STOP, session_id: 'session-b' })).block).toContain('Verify next')
  expect((await $.classic.Stop({ ...STOP, session_id: 'session-b' })).block).toContain('last continuation')
})
retiredStop('child and precompute entry during a Stop read do not invalidate it', async ($, on) => {
  const s = continuing(on); const clock = mock.clock(on)
  const fixture = compactFixture(on)
  let release
  s.waitStatus = () => new Promise(resolve => { release = resolve })
  const stop = $.classic.Stop(STOP)
  await clock.settle()
  const child = $.session.compact({ ...COMPACT, agentId: 'child' })
  await fixture.entered
  const precompute = $.session.compact({ ...COMPACT, trigger: 'precompute' })
  await clock.settle()
  fixture.release(); await child; await precompute
  // The post-pump read answers at once; only the first read was held.
  s.waitStatus = null
  release()
  expect((await stop).block).toContain('Verify next')
})
for (const restart of [false, true]) {
  retiredStop('old compact cannot suppress or reset a different session/lifecycle; restart=' + restart, async ($, on) => {
    const s = continuing(on); mock.clock(on)
    const fixture = compactFixture(on)
    const compact = $.session.compact(COMPACT)
    await fixture.entered
    if (restart) {
      await $.session.end({ reason: 'clear' })
      await $.session.start({ surface: null, isInteractive: false, cwd: '/isolated' })
    } else s.sessionId = 'session-b'
    const event = { ...STOP, session_id: s.sessionId }
    try {
      expect((await $.classic.Stop(event)).block).toContain('Verify next')
      expect((await $.classic.Stop(event)).block).toContain('last continuation')
    } finally { fixture.release() }
    await compact
    expect((await $.classic.Stop(event)).block).toBeUndefined()
    expect(s.logs.at(-1)).toContain('plan did not change')
  })
}
test('overlapping main compacts wait for every settlement and preserve native Stop gates', async ($, on) => {
  const s = continuing(on); const clock = mock.clock(on)
  const releases = []
  on('session.compact', async (_, e) => {
    await new Promise(resolve => releases.push(resolve))
    return { messages: e.messages }
  })
  const first = $.session.compact(COMPACT), second = $.session.compact({ ...COMPACT, trigger: 'manual' })
  await clock.settle()
  expect(releases.length).toBe(2)
  releases[0](); await first
  try {
    expect((await $.classic.Stop(STOP)).block).toBeUndefined()
    expect(s.logs.length).toBe(0)
    s.stopResult = { block: 'Native veto', preventContinuation: true }
    expect(await $.classic.Stop(STOP)).toEqual({ block: 'Native veto', preventContinuation: true })
  } finally { releases[1]() }
  await second
  expect(await $.classic.Stop(STOP)).toEqual({ block: 'Native veto', preventContinuation: true })
})
// The Stop read deadline is 10 s (register.js STOP_READ_MS): this test waits it out.
retiredStop('Stop status wall-clock deadline returns native result; late read cannot change Work state', { timeoutMs: 20000 }, async ($, on) => {
  const s = continuing(on); const clock = mock.clock(on)
  const prior = { stopReason: 'Native metadata stays intact' }
  s.stopResult = prior
  let release
  s.snapshot.version = 100
  s.waitStatus = () => new Promise(resolve => { release = resolve })
  let settled = false
  const stop = $.classic.Stop(STOP).then(value => { settled = true; return value })
  await clock.settle()
  expect(s.activeReads).toBe(1)
  await new Promise(resolve => setTimeout(resolve, 100))
  expect(settled).toBe(false)
  const started = Date.now()
  expect(await stop).toEqual(prior)
  expect(Date.now() - started < 11000).toBe(true)
  const before = s.logs.length
  s.waitStatus = null; s.snapshot.version = 1
  release(); await clock.settle()
  expect(s.logs.length).toBe(before)
  expect(s.toasts.length).toBe(0)
  // A stale v100 must not set the gate floor or consume a continuation.
  expect((await $.classic.Stop(STOP)).block).toContain('Verify next')
  expect((await $.classic.Stop(STOP)).block).toContain('last continuation')
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
})
retiredStop('Stop read failure preserves native result and does not consume no-progress', async ($, on) => {
  const s = continuing(on); mock.clock(on)
  s.stopResult = { stopReason: 'Native metadata stays intact' }
  s.offline = true
  expect(await $.classic.Stop(STOP)).toEqual({ stopReason: 'Native metadata stays intact' })
  s.offline = false
  expect((await $.classic.Stop(STOP)).block).toContain('Verify next')
  expect((await $.classic.Stop(STOP)).block).toContain('last continuation')
})

test('native Work rows show priority and item IDs without changing dispatch identity', async ($, on) => {
  const s = inspection(on)
  const name = 'work-p0-' + 'a'.repeat(32)
  s.parallelStatus = () => ({ version: 5, leases: { lease: {
    host_id: 'fork-fixture', agent_name: name, item_id: 'n3018', item_ref: '163544',
    priority: 'P1', effective_priority: 'P0', state: 'running' } } })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await $.command.run({ command: 'work-mode', args: 'view all' })
  const mount = async id => $.ui.mount({ plugin:'ciel-work', component:'AgentRow', requestId:id,
    surface:'terminal', props:{id,name,type:'fork',status:'running',label:'Checking OAuth',rowIds:[id],isHidden:false} })
  await mount('fork-fixture')
  expect(s.rendered.props.body).toBe('p0-[n3018, 163544] - Checking OAuth')
  expect(s.rendered.props.name).toBe(name)
  await mount('unrelated-fork')
  expect(s.rendered.props.body).toBeUndefined()
})

// Prody 2026-12-23: a finished rework fork's row fell back to its raw launch
// name once its lease left the open-lease view.
test('a finished Work row keeps its priority and item ID, with the board reference', async ($, on) => {
  const s = inspection(on)
  const name = 'work-rework-' + 'b'.repeat(31) + '-a1'
  let done = false
  s.parallelStatus = () => ({ version: done ? 6 : 5, leases: done ? {} : { lease: {
    host_id: 'rework-fixture', agent_name: name, item_id: 'n2120', item_ref: '162844', priority: 'P4', role: 'resume', state: 'running' } } })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await $.command.run({ command: 'work-mode', args: 'view all' })
  const mount = async () => (await $.ui.mount({ plugin:'ciel-work', component:'AgentRow', requestId:'rework-fixture',
    surface:'terminal', props:{id:'rework-fixture',name,type:'fork',status:'completed',label:'Submitting report',
      rowIds:['rework-fixture'],isHidden:false} })).unmount()
  await mount()
  expect(s.rendered.props.body).toBe('p4-[n2120, 162844] - Submitting report')
  done = true
  await $.command.run({ command: 'work-mode', args: 'view all' })
  await mount()
  expect(s.rendered.props.body).toBe('p4-[n2120, 162844] - Submitting report')
})

// Eric 2026-12-23: --continue opened a new conversation and its empty board
// said only "no goal" while 19 goals sat in the previous one.
test('an empty board names the conversation that holds the open goals', async ($, on) => {
  const s = setup(on, { phase: 'planning', active_root: null, total: 0, breakdown: [], nodes: [],
    previous_boards: [{ session_id: '313a0903-46a5-4339-a220-53cfdb55a95f', open_goals: 19 }] })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const ui = await $.ui.mount({ ...BAND, viewport: { columns: 160, rows: 40 }, props: { ...BAND.props, bodyColumns: 160 } } as any)
  const text = (await ui.findAll({ type: 'Button' })).map(row => row.props.label).join('\n')
  expect(text).toContain('19 open goals: ciel-runtime --resume 313a0903-46a5-4339-a220-53cfdb55a95f')
  expect(text).not.toContain('no goal')
  await ui.unmount()
})

const BAND = { plugin: 'ciel-work', component: 'AbovePrompt', surface: 'terminal', viewport: { columns: 80, rows: 40 }, props: {
  hasSurvey: false, isWorking: false, maxRows: 16, bodyColumns: 80, scroll: { offset: 0, bodyRows: 15 }, view: {} } } as const
// The Work & SSE observatory (5266982) draws its Work tab as a graphic Client on
// the terminal; the Button rows these tests press are the mobile/narrow render.
const PANE = { plugin: 'ciel-work', component: 'Pane', requestId: 'work-details', surface: 'mobile', props: {
  title: 'Work details', isFocused: true, bodyColumns: 64, placement: 'inline', scroll: { offset: 0, bodyRows: 18 }, view: {} } } as const
function inspection(on) {
  const s = setup(on, { phase: 'executing', breakdown: [
    { id: 'a', title: 'Cache', status: 'in_progress', done: 1, total: 3 },
    { id: 'b', title: 'DAG', status: 'pending', done: 0, total: 2 }], nodes: [
    { id: 'g1', parent_id: null, title: 'Goal', status: 'in_progress' },
    { id: 'a', parent_id: 'g1', title: 'Cache', status: 'in_progress', note: 'TTL policy' },
    { id: 'leaf', parent_id: 'a', title: 'Verify expiry', status: 'done', evidence: 'expiry test passed' },
    { id: 'b', parent_id: 'g1', title: 'DAG', status: 'pending' }] })
  on('ui.open', (_, e) => { s.opened = e; return { value: { isPlaced: true } } })
  on('ui.close', () => ({}))
  return s
}
test('Inspector opens when the first status read times out but its fallback succeeds', async ($, on) => {
  const s = inspection(on)
  let reads = 0
  s.waitStatus = async () => {
    if (++reads === 1) throw new Error('The operation timed out.')
  }
  await $.command.run({ command: 'work-mode', args: 'view all' })
  expect(s.opened?.id).toBe('work-details')
  const pane = await $.ui.mount(PANE)
  expect(await pane.find({ key: 'node-a' })).toBeDefined()
  await pane.unmount()
})

test('three levels display linked ids, waits, urgent holds and green done checks', async ($, on) => {
  const s = inspection(on)
  s.snapshot.active_root.urgent = true
  s.snapshot.breakdown[0].ref = 'A-10'
  s.snapshot.breakdown[0].children = [
    { id: 'leaf', title: 'Verify expiry', status: 'done', ref: 'A-11' },
    { id: 'wait', title: 'Release', status: 'pending', waiting_on: 'CI publish' }]
  s.snapshot.breakdown[0].more = 2
  s.snapshot.queue = [{ id: 'q', title: 'Other goal', status: 'pending', held: true, done: 0, total: 1 }]
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect((await band.find({ key: 'branch-a' }))?.text).toContain('[ A-10 ] Cache')
  expect(await band.find({ key: 'child-leaf' })).toBeUndefined()
  expect((await band.find({ key: 'child-wait' }))?.text).toContain('◷ CI publish')
  // Hierarchy indentation survives the whitespace-collapsing clip.
  expect((await band.find({ key: 'child-wait' }))?.text).toMatch(/^  \[ \] Release/)
  expect((await band.find({ key: 'more-a' }))?.text).toContain('+2 more')
  await band.press({ key: 'work-tab-queue' })
  expect((await band.find({ key: 'queue-q' }))?.text).toContain('Held:')
  await band.press({ key: 'work-tab-completed' })
  expect((await band.find({ key: 'completed-leaf' }))?.text).toContain('[ A-11 ] Verify expiry')
  expect((await band.find({ type: 'Text', text: '✓ ' }))?.props.color).toBe('success')
  expect((await band.find({ type: 'Text', text: /Work running/ }))?.text).toContain('[urgent]')
  await band.unmount()
})
test('root move buttons pin version, identity and explicit user request', async ($, on) => {
  const s = inspection(on)
  s.snapshot.queue = [{ id: 'q', title: 'Queued goal', status: 'pending', done: 0, total: 1 }]
  await $.command.run({ command: 'work-mode', args: 'view all' })
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'up-q' })
  const move = s.calls.find(c => c.tool === 'work_reorder')
  expect(move.args).toEqual({ root_id: 'q', position: 1, user_requested: true,
    expected_version: 1, session_id: 'claude:session-a' })
  await pane.unmount()
})
test('Inspector focus and clear pin exact user intent, version and conversation', async ($, on) => {
  const s = inspection(on)
  await $.command.run({ command: 'work-mode', args: 'view all' })
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'detail-focus' })
  expect(s.calls.find(c => c.tool === 'work_focus').args).toEqual({ node_ids: ['g1'], user_requested: true,
    expected_version: 1, session_id: 'claude:session-a' })
  s.snapshot.focus = { node_ids: ['g1'], exhausted: true }
  await $.command.run({ command: 'work-mode', args: 'view all' })
  await pane.redraw(PANE.props)
  await pane.press({ key: 'detail-unfocus' })
  expect(s.calls.filter(c => c.tool === 'work_focus').at(-1).args).toEqual({ node_ids: [], user_requested: true,
    expected_version: 1, session_id: 'claude:session-a' })
  await pane.unmount()
})
test('Inspector appends an inspected existing item to focus in order', async ($, on) => {
  const s = inspection(on)
  s.snapshot.focus = { node_ids: ['b'], exhausted: false }
  await $.command.run({ command: 'work-mode', args: 'view all' })
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'detail-focus-add' })
  expect(s.calls.find(c => c.tool === 'work_focus').args).toEqual({ node_ids: ['b', 'g1'], user_requested: true,
    expected_version: 1, session_id: 'claude:session-a' })
  await pane.unmount()
})
retiredStop('focus intent reaches model and exhausted focus explains held unrelated Work', async ($, on) => {
  const s = continuing(on, { continuation: { actionable: 0, next: null, held: 2 },
    focus: { node_ids: ['a', 'b'], exhausted: true } })
  const r = await $.prompt.submit({ text: 'AAAA only', wait: false })
  expect(r.context[0]).toContain('call work_focus')
  expect(r.context[0]).toContain('"focus":{"node_ids":["a","b"],"exhausted":true}')
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
  // Focus orders work first and never holds unrelated items (register.js
  // focus guidance); the stop names the focus and the urgent hold instead.
  expect(s.logs.at(-1)).toContain('focus first: a, b')
  expect(s.logs.at(-1)).toContain('2 goal(s) held behind the urgent goal')
  expect(s.logs.at(-1)).not.toContain('until you clear focus')
})
test('compact footer and vertical branch buttons', async ($, on) => {
  inspection(on)
  await $.command.run({ command: 'work-mode', args: 'status' })
  const footer = await $.ui.mount({ plugin: 'ciel-work', component: 'SessionMode', props: { modes: [] }, surface: 'terminal' })
  expect((await footer.drawn()).children).toEqual(['work: run 0/2'])
  await footer.unmount()
  const ui = await $.ui.mount(BAND)
  await ui.press({ key: 'work-expand' })
  expect((await ui.drawn()).props.flexDirection).toBe('column')
  expect((await ui.find({ key: 'branch-a' }))?.text).toContain('Cache')
  expect((await ui.find({ key: 'branch-b' }))?.text).toContain('DAG')
  await ui.unmount()
})
test('branch press opens read-only details with notes and evidence, nested node and parent', async ($, on) => {
  const s = inspection(on)
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  await band.press({ key: 'branch-a' })
  expect(s.opened.id).toBe('work-details')
  const pane = await $.ui.mount(PANE)
  expect((await pane.find({ type: 'Text', text: /TTL policy/ }))?.text).toContain('TTL policy')
  expect(await pane.find({ type: 'Text', text: /expiry test passed/ })).toBeUndefined()
  // Completed descendants are reachable only through the separate Completed list.
  expect(await pane.find({ key: 'node-leaf' })).toBeUndefined()
  s.snapshot.completed_active = [{ id: 'leaf', title: 'Verify expiry', status: 'done' }]
  await $.command.run({ command: 'work-mode', args: 'status' })
  await pane.press({ key: 'detail-tab-completed' })
  await pane.press({ key: 'detail-completed-leaf' })
  expect((await pane.find({ type: 'Text', text: /expiry test passed/ }))?.text).toContain('expiry test passed')
  expect((await pane.find({ key: 'node-leaf' }))?.text).toContain('Verify expiry')
  expect(await pane.find({ key: 'node-a' })).toBeUndefined()
  await pane.press({ key: 'detail-parent' })
  expect((await pane.find({ key: 'node-a' }))?.text).toContain('Cache')
  // Reads only: board status and the observatory's live settings view (no key, no write).
  expect(s.calls.every(c => c.tool === 'work_status' || (c.tool === 'work_live_settings' && !c.args.key))).toBe(true)
  expect(s.tools.length).toBe(0)
  await pane.unmount(); await band.unmount()
})
test('detail state is hidden after version or conversation changes and offline', async ($, on) => {
  const s = inspection(on)
  await $.command.run({ command: 'work-mode', args: 'view all' })
  const pane = await $.ui.mount(PANE)
  s.snapshot.version++
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect((await pane.find({ type: 'Text', text: /Plan changed/ }))?.text).toContain('refresh')
  await pane.press({ key: 'detail-refresh' })
  expect((await pane.find({ key: 'node-a' }))?.text).toContain('Cache')
  // 2026-11-19: a pane with no board loads the conversation's own board by
  // itself. The other conversation's detail is never shown: with the router
  // unreachable nothing can be loaded, and the old rows are gone.
  s.offline = true
  s.sessionId = 'another'
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect(await pane.find({ key: 'node-a' })).toBeUndefined()
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect(await pane.find({ key: 'node-a' })).toBeUndefined()
  await pane.unmount()
})
function hints(on, extra = {}) {
  const s = setup(on, extra); s.logs = []; s.toasts = []
  on('ui.toast', (_, e) => { s.toasts.push(e.text); return { value: undefined } })
  return s
}
test('interactive start logs one person-facing notice; -p and off do not', async ($, on) => {
  // KOBE hotfix 2026-11-18: the start's board read runs after the hook returns.
  const s = hints(on); const clock = mock.clock(on)
  await $.session.start({ surface: null, isInteractive: false, cwd: '/isolated' })
  await clock.settle()
  expect(s.logs.length).toBe(0)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.settle()
  expect(s.logs.length).toBe(1)
  expect(s.logs[0]).toContain('/work-mode help')
  expect(s.logs[0]).toContain('LLM options → Work mode')
  s.snapshot.enabled = false
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.settle()
  expect(s.logs.length).toBe(1)
})
test('a router still connecting at start is read again; band and notice follow once it answers', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  s.offline = true
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect(await band.find({ text: /Work unavailable/ })).toBeDefined()
  expect(s.logs.length).toBe(0)
  await clock.advance(750)
  expect(s.logs.length).toBe(0)
  s.offline = false
  await clock.advance(1000)
  expect(s.logs.length).toBe(1)
  expect(await band.find({ type: 'Text', text: /no plan yet|Work planning/ })).toBeDefined()
  const reads = s.calls.length
  await clock.advance(20000)
  expect(s.calls.length > reads).toBe(true)
  expect(s.logs.length).toBe(1)
  await band.unmount()
})
test('start retries stop after a bounded window, on a new session start and when Work is off', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  s.offline = true
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.advance(16000)
  const reads = s.calls.length
  await clock.advance(60000)
  // X2 (d69ca83): the backoff stops growing at 8 s and never ends while this
  // start is current; one read per capped step, never more.
  expect(s.calls.length - reads).toBe(7)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  s.offline = false; s.sessionId = 'session-b'
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.settle()
  expect(s.logs.length).toBe(1)
  await clock.advance(16000)
  expect(s.logs.length).toBe(1)
  s.offline = true
  await $.session.start({ surface: null, isInteractive: false, cwd: '/isolated' })
  // KOBE hotfix 2026-11-18: this start's own board read runs after the hook returns.
  await clock.settle()
  const quiet = s.calls.length
  await clock.advance(16000)
  expect(s.calls.length).toBe(quiet)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  s.offline = false; s.snapshot.enabled = false
  await clock.advance(16000)
  expect(s.logs.length).toBe(1)
})
const TURN_DONE = { turnId: 'turn-1', answer: 'done', durationMs: 1, isAborted: false, reason: 'answer' } as const
test('idle refresh reflects out-of-band edits, backs off and never starts a model turn', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  s.snapshot.active_root.title = 'Updated over HTTP'; s.snapshot.version++
  await clock.advance(1000)
  expect((await band.find({ type: 'Text', text: /Updated over HTTP/ }))?.text).toContain('Updated over HTTP')
  const reads = s.calls.length
  await clock.advance(31000)
  expect(s.calls.length - reads).toBe(5)
  await clock.advance(29999)
  expect(s.calls.length - reads).toBe(5)
  await clock.advance(1)
  expect(s.calls.length - reads).toBe(6)
  expect(s.tools.length).toBe(0)
  expect(s.calls.every(c => c.tool === 'work_status' && c.args.session_id === 'claude:session-a')).toBe(true)
  expect(s.logs.length).toBe(1)
  await band.unmount()
})
test('idle refresh pauses in a main turn but not a child turn, and stops at end or disabled', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await $.turn.start({ turnId: 'child-turn', text: 'child', agentId: 'child' })
  await clock.advance(1000)
  expect(s.calls.length).toBe(2)
  await $.turn.start({ turnId: 'turn-1', text: 'run' })
  const busy = s.calls.length
  await clock.advance(120000)
  expect(s.calls.length).toBe(busy)
  await $.turn.complete({ ...TURN_DONE, agentId: 'child' })
  await clock.advance(1000)
  expect(s.calls.length).toBe(busy + 1) // reconciliation checks live Work enablement
  await $.turn.complete(TURN_DONE)
  await clock.advance(1000)
  expect(s.calls.length).toBe(busy + 3) // live check and resumed refresh
  s.snapshot.enabled = false
  await clock.advance(2000)
  const disabled = s.calls.length
  await clock.advance(120000)
  expect(s.calls.length).toBe(disabled)
  s.snapshot.enabled = true
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await $.session.end({ reason: 'clear' })
  const ended = s.calls.length
  await clock.advance(120000)
  expect(s.calls.length).toBe(ended)
})
test('idle refresh never overlaps a slow poll and discards its late response after end', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  let release
  s.waitStatus = () => new Promise(resolve => { release = resolve })
  await clock.advance(1000)
  expect(s.activeReads).toBe(1)
  const reads = s.calls.length
  await clock.advance(120000)
  expect(s.calls.length).toBe(reads)
  expect(s.maxReads).toBe(1)
  await $.session.end({ reason: 'clear' })
  s.waitStatus = null; release()
  await clock.settle()
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect(await band.find({ text: /Work unavailable/ })).toBeDefined()
  await clock.advance(120000)
  expect(s.calls.length).toBe(reads)
  await band.unmount()
})
test('late old-session poll cannot overwrite new-session state or spawn another timer', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  let release
  s.waitStatus = () => new Promise(resolve => { release = resolve })
  await clock.advance(1000)
  s.waitStatus = null; s.sessionId = 'session-b'; s.snapshot.version = 2; s.snapshot.active_root.title = 'Session B'
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  release(); await clock.settle()
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect(await band.find({ type: 'Text', text: /Session B/ })).toBeDefined()
  const reads = s.calls.length
  await clock.advance(1000)
  expect(s.calls.length).toBe(reads + 1)
  expect(s.calls.at(-1).args.session_id).toBe('claude:session-b')
  await band.unmount()
})
test('offline idle refresh backs off and recovers without a prompt; startup retries stop at end', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  s.offline = true
  await clock.advance(31000)
  expect(s.calls.length).toBe(6)
  expect(await band.find({ text: /Work unavailable/ })).toBeDefined()
  s.offline = false; s.snapshot.active_root.title = 'Recovered'; s.snapshot.version++
  await clock.advance(30000)
  expect(await band.find({ type: 'Text', text: /Recovered/ })).toBeDefined()
  await $.session.end({ reason: 'clear' })
  s.offline = true
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await $.session.end({ reason: 'clear' })
  const ended = s.calls.length
  await clock.advance(120000)
  expect(s.calls.length).toBe(ended)
  await band.unmount()
})
test('silent identity changes stop the idle poll before any cross-session router read', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  // KOBE hotfix 2026-11-18: the start phase runs after the hook returns; let it
  // finish for session-a first, as the hook itself used to.
  await clock.settle()
  s.sessionId = 'session-b'
  const reads = s.calls.length
  await clock.advance(120000)
  expect(s.calls.length).toBe(reads)
})
test('help, readable bare command and raw status', async ($, on) => {
  const s = hints(on, { breakdown: [{ id: 'p1', title: '1. Parser', status: 'pending', done: 0, total: 2 }],
    next: { id: 'n1', title: 'Write tokenizer', status: 'pending' } })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  expect(s.registered.argumentHint).toContain('help')
  const help = (await $.command.run({ command: 'work-mode', args: 'help' })).text
  expect(help).toContain('its own numbered item')
  expect(help).toContain('added under that item')
  expect(help).toContain('Ctrl+X Tab')
  expect(help).toContain('LLM options')
  // 2026-11-19: /work-mode alone opens the pane; the one-line summary is /work-mode summary.
  const bare = (await $.command.run({ command: 'work-mode', args: 'summary' })).text
  expect(bare).toContain('planning · 0/2 steps')
  expect(bare).toContain('[ ] 1. Parser 0/2')
  expect(bare).toContain('Next: Write tokenizer')
  expect(bare.includes('{')).toBe(false)
  expect((await $.command.run({ command: 'work-mode', args: 'status' })).text).toContain('"version": 1')
  expect((await $.command.run({ command: 'work-mode', args: 'bogus' })).text).toContain('summary|expand|compact|help|tree|status')
  s.snapshot.enabled = false
  expect((await $.command.run({ command: 'work-mode', args: 'summary' })).text).toContain('LLM options → Work mode')
  expect(s.tools.length).toBe(0)
})
test('band shows a hint while no plan exists and the phase once one does', async ($, on) => {
  const s = inspection(on)
  s.snapshot.active_root = null; s.snapshot.breakdown = []; s.snapshot.total = 0
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect((await band.find({ type: 'Text', text: /no plan yet/ }))?.text).toContain('/work-mode help')
  s.snapshot.active_root = { id: 'g1', title: 'Goal' }; s.snapshot.phase = 'planning'; s.snapshot.total = 2
  await $.command.run({ command: 'work-mode', args: 'status' })
  await band.redraw(BAND.props)
  expect((await band.find({ type: 'Text', text: /Work planning 0\/2/ }))?.text).toContain('Goal')
  await band.unmount()
})
test('triage guidance reaches the model; queue tab is read-only and summary keeps root order', async ($, on) => {
  const s = inspection(on)
  const r = await $.prompt.submit({ text: 'new request', wait: false })
  expect(r.context[0]).toContain('새 사용자 요청은 먼저 분류합니다')
  expect(r.context[0]).toContain('그 아이템의 자식으로 넣습니다')
  s.snapshot.queue = Array.from({ length: 5 }, (_, i) => ({ id: 'q' + i, title: (i + 2) + '. Queued ' + i, status: 'pending', done: 0, total: 2 }))
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect(await band.find({ key: 'queue-q0' })).toBeUndefined()
  const reads = s.calls.length
  await band.press({ key: 'work-tab-queue' })
  expect((await band.find({ key: 'queue-q0' }))?.text).toContain('2. Queued 0 0/2')
  expect((await band.find({ key: 'queue-q4' }))?.text).toContain('6. Queued 4')
  expect(s.calls.length).toBe(reads)
  expect(s.tools.length).toBe(0)
  await band.unmount()
  const summary = (await $.command.run({ command: 'work-mode', args: 'summary' })).text
  expect(summary).toContain('Queue (next first):')
  expect(summary).toContain('[ ] 6. Queued 4 0/2')
})
test('survey yields, disabled hides, long branch list retains every item', async ($, on) => {
  const s = inspection(on)
  s.snapshot.breakdown = Array.from({ length: 20 }, (_, i) => ({ id: 'b'+i, title: 'Branch '+i, status: 'pending', done: 0, total: 1 }))
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  const found = []
  for (let i = 0; i < 4; i++) {
    for (let j = 0; j < 20; j++) if (await band.find({ key: 'branch-b' + j })) found.push(j)
    if (i < 3) await band.press({ key: 'work-next' })
  }
  expect(found.length).toBe(20)
  expect(new Set(found).size).toBe(20)
  await band.redraw({ ...BAND.props, hasSurvey: true })
  expect((await band.findAll({ type: 'Button' })).length).toBe(0)
  s.snapshot.enabled = false
  await $.command.run({ command: 'work-mode', args: 'status' })
  await band.redraw(BAND.props)
  expect((await band.findAll({ type: 'Button' })).length).toBe(0)
  await band.unmount()
})

test('hybrid prompt keeps bounded valid active summary without queued title note or subtree', async ($, on) => {
  const s = setup(on, { phase: 'executing',
    active_root: { id: 'active', title: 'a'.repeat(10000), note: 'ACTIVE-NOTE' },
    breakdown: [{ id: 'branch', title: 'ACTIVE-BRANCH-NOTE' }],
    queue: Array.from({ length: 20 }, (_, i) => ({ id: 'q' + i, title: 'QUEUED-PRIVATE-TITLE',
      note: 'QUEUED-PRIVATE-NOTE', children: [{ title: 'QUEUED-PRIVATE-STEP' }] })) })
  const text = (await $.prompt.submit({ text: 'RAW-USER-REQUEST', wait: false })).context.at(-1)
  expect(text).toContain('메인은 계획자이자 검수자입니다')
  expect(text).toContain('네이티브 Plan Mode가 아닙니다')
  expect(text).toContain('within_scope=true')
  expect(text).toContain('사용자 원문은 네이티브 기록에 남습니다')
  expect(text).not.toContain('QUEUED-PRIVATE')
  expect(text).not.toContain('ACTIVE-NOTE')
  const data = JSON.parse(text.slice(text.lastIndexOf(String.fromCharCode(10)) + 1))
  expect(data.phase).toBe('executing')
  expect(data.active_root.title.length <= 180).toBe(true)
  expect(data.queue_count).toBe(20)
  expect(data.queued_ids.length).toBe(5)
  expect(text.length < 4400).toBe(true)
})
test('ask approval reads exact active goal only and never overrides native edit denial', async ($, on) => {
  const s = setup(on, { approval: 'ask', phase: 'executing' })
  s.nativeVerdict = { decision: 'deny', reason: 'native policy' }
  expect(await $.tool.check({ tool: 'Write', input: { file_path: '/x' } })).toEqual(s.nativeVerdict)
  s.snapshot.phase = 'planning'
  await $.tool.call({ tool: T + 'work_execute' })
  expect(s.calls.find(c => c.args.format === 'text').args.root_id).toBe('g1')
})

retiredStop('Stop moves on to the runnable queued goal when every active step waits', async ($, on) => {
  continuing(on, { active_root: { id: 'g1', title: 'waiting goal', status: 'in_progress' },
    continuation: { actionable: 1, next: { id: 'q-leaf', title: 'Queued step', root_id: 'q1', phase: 'planning' },
      waiting: [{ id: 'g1-leaf', title: 'Review', waiting_on: 'external review' }] } })
  const block = (await $.classic.Stop(STOP)).block
  expect(block).toContain('call work_select with root_id q1')
  expect(block).toContain('call work_execute before changing files')
  expect(block).not.toContain('user-priority rule')
})
retiredStop('Stop keeps the active goal when its own step is next', async ($, on) => {
  continuing(on, { active_root: { id: 'g1', title: 'active', status: 'in_progress' },
    continuation: { actionable: 1, next: { id: 'g1-leaf', title: 'Active step', root_id: 'g1', phase: 'executing' }, waiting: [] } })
  const block = (await $.classic.Stop(STOP)).block
  expect(block).toContain('Active step')
  expect(block).not.toContain('work_select')
})
test('queued planning target cannot inherit active approval during continuation', async ($, on) => {
  continuing(on, { phase: 'executing', approval: 'ask', auto_continue: true,
    continuation: { actionable: 1, next: { id: 'queued-leaf', title: 'private', root_id: 'q1', phase: 'planning' } } })
  expect((await $.classic.Stop(STOP)).block).toBeUndefined()
})

test('tabs classify by status not ratios and completion counts follow the latest snapshot', async ($, on) => {
  const s = inspection(on)
  s.snapshot.breakdown = [
    { id: 'open', title: 'Open despite ratio', status: 'in_progress', done: 1, total: 1 },
    { id: 'empty', title: 'Empty open', status: 'pending', done: 0, total: 0 },
    { id: 'done', title: 'Verified branch', status: 'done', done: 0, total: 0 }]
  s.snapshot.completed_active = [{ id: 'done', title: 'Verified branch', status: 'done' },
    { id: 'deep', title: 'Deep completed leaf', status: 'done' }]
  s.snapshot.root_index = [{ id: 'g1', title: 'Goal', status: 'in_progress' },
    { id: 'past', title: 'Completed root', status: 'done' }]
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect(await band.find({ key: 'branch-open' })).toBeDefined()
  expect(await band.find({ key: 'branch-empty' })).toBeDefined()
  expect(await band.find({ key: 'branch-done' })).toBeUndefined()
  expect((await band.find({ key: 'work-tab-completed' }))?.text).toContain('Completed 3')
  const reads = s.calls.length
  await band.press({ key: 'work-tab-completed' })
  expect(await band.find({ key: 'finished-past' })).toBeDefined()
  expect(await band.find({ key: 'completed-deep' })).toBeDefined()
  expect(s.calls.length).toBe(reads)
  s.snapshot.version++; s.snapshot.completed_active = []; s.snapshot.root_index = [s.snapshot.root_index[0]]
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect((await band.find({ key: 'work-tab-completed' }))?.text).toContain('Completed 0')
  expect(await band.find({ key: 'completed-deep' })).toBeUndefined()
  s.offline = true
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect(await band.find({ key: 'finished-past' })).toBeUndefined()
  expect(await band.find({ text: /Work unavailable/ })).toBeDefined()
  await band.unmount()
})
test('bounded root index pages every queued/history root; details only read the pressed root', async ($, on) => {
  const s = inspection(on)
  const queue = Array.from({ length: 25 }, (_, i) => ({ id: 'q' + i, title: 'Queued ' + i, status: 'pending', children: [{ title: 'NO SUBTREE' }] }))
  const history = Array.from({ length: 24 }, (_, i) => ({ id: 'h' + i, title: 'Finished ' + i, status: 'done' }))
  s.snapshot.root_index = [s.snapshot.active_root, ...queue, ...history]
  s.snapshot.queue = queue.slice(0, 20)
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  const reads = s.calls.length
  await band.press({ key: 'work-tab-queue' })
  const found = []
  for (let page = 0; page < 5; page++) {
    for (let i = 0; i < 25; i++) if (await band.find({ key: 'queue-q' + i })) found.push(i)
    if (page < 4) await band.press({ key: 'work-next' })
  }
  expect(new Set(found).size).toBe(25)
  expect(s.calls.length).toBe(reads)
  expect(await band.find({ text: /NO SUBTREE/ })).toBeUndefined()
  await band.press({ key: 'work-tab-completed' })
  for (let i = 0; i < 4; i++) await band.press({ key: 'work-next' })
  expect(await band.find({ key: 'finished-h23' })).toBeDefined()
  // The exact-goal detail mock returns only this root; no queued nodes are fetched.
  s.snapshot.nodes = [{ id: 'h23', parent_id: null, title: 'Finished 23', status: 'done', evidence: 'archived proof' }]
  await band.press({ key: 'finished-h23' })
  expect(s.calls.filter(c => c.args.detail).at(-1).args).toEqual({ format: 'json', detail: true, root_id: 'h23', session_id: 'claude:session-a' })
  const pane = await $.ui.mount(PANE)
  expect(await pane.find({ text: /archived proof/ })).toBeDefined()
  // Reads only: board status and the observatory's live settings view (no key, no write).
  expect(s.calls.every(c => c.tool === 'work_status' || (c.tool === 'work_live_settings' && !c.args.key))).toBe(true)
  await pane.unmount(); await band.unmount()
})
// Claude Code 2.1.311 refuses an engine node under a Box with display, overflow, position, a size
// or an offset; the AbovePrompt hook is then skipped and no Work row shows (actual CLI fixture).
const CONCEALING = ['display', 'overflow', 'position', 'width', 'height', 'minWidth', 'minHeight', 'top', 'left', 'right', 'bottom']
function enginePath(node, path = []) {
  if (!node || typeof node !== 'object') return null
  if (node.type === 'engine') return [...path, node]
  for (const child of node.children || []) {
    const found = enginePath(child, [...path, node])
    if (found) return found
  }
  return null
}
test('whole band cap follows host maxRows and viewport; only Work rows are bounded, native follows', async ($, on) => {
  const s = inspection(on)
  s.snapshot.breakdown = Array.from({ length: 20 }, (_, i) => ({ id: 'b' + i, title: 'Branch ' + i, status: 'pending', done: 0, total: 1 }))
  s.nativeTree = { type: 'Box', props: { flexDirection: 'column' }, children: Array.from({ length: 25 }, (_, i) =>
    ({ type: 'Text', props: {}, children: ['TEAM/NATIVE ' + i] })) }
  await $.command.run({ command: 'work-mode', args: 'status' })
  // [maxRows, viewport rows, Work panel rows]: a quarter of the viewport, at most ten, two kept for the rest.
  for (const [maxRows, viewportRows, expected] of [[16, 40, 8], [12, 32, 6], [8, 24, 1], [4, 12, 1], [2, 8, 0]]) {
    const band = await $.ui.mount({ ...BAND, viewport: { columns: 80, rows: viewportRows }, props: { ...BAND.props, maxRows } })
    if (expected) {
      if (expected > 1 && await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
      const drawn = await band.drawn()
      expect(drawn.props.height).toBeUndefined()
      expect((await band.find({ key: 'work-panel' }))?.props.height).toBe(expected)
      expect(drawn.children.length).toBe(2)
    } else expect((await band.drawn()).children).toEqual(s.nativeTree.children)
    expect(await band.find({ text: 'TEAM/NATIVE 24' })).toBeDefined()
    await band.unmount()
  }
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  const reads = s.calls.length
  // Paging and the inspector have letter hotkeys while the band holds the focus (never digits).
  expect((await band.find({ key: 'work-next' }))?.props.hotkey).toBe('n')
  expect((await band.find({ key: 'work-all' }))?.props.hotkey).toBe('w')
  for (const key of ['work-tab-queue', 'work-tab-completed', 'work-tab-progress', 'work-next']) {
    await band.press({ key })
    expect(await band.find({ text: 'TEAM/NATIVE 24' })).toBeDefined()
  }
  expect((await band.find({ key: 'work-prev' }))?.props.hotkey).toBe('p')
  expect(await band.find({ key: 'work-native-open' })).toBeUndefined()
  expect(s.calls.length).toBe(reads)
  await band.redraw({ ...BAND.props, hasSurvey: true })
  expect((await band.drawn()).children).toEqual(s.nativeTree.children)
  await band.unmount()
})
test('the host accepts the band around an engine-drawn native element and a companion tree', async ($, on) => {
  const s = inspection(on)
  s.snapshot.breakdown = Array.from({ length: 20 }, (_, i) => ({ id: 'b' + i, title: 'Branch ' + i, status: 'pending', done: 0, total: 1 }))
  s.nativeTree = { type: 'engine', ref: 0 }
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  // A refused tree is skipped by the host: the tabs would be absent and only the engine node drawn.
  expect(await band.find({ key: 'work-tab-progress' })).toBeDefined()
  for (const key of [null, 'work-tab-queue', 'work-tab-completed', 'work-tab-progress', 'work-next']) {
    if (key) await band.press({ key })
    const path = enginePath(await band.drawn())
    expect(path).not.toBeNull()
    for (const ancestor of path.slice(0, -1)) {
      expect(Object.keys(ancestor.props || {}).filter(name => CONCEALING.includes(name))).toEqual([])
    }
  }
  await band.redraw({ ...BAND.props, hasSurvey: true })
  // Only the engine node is drawn. Its ref is the host's own handle (the 2.1.327
  // test host returns 2 after this redraw), so the shape is compared.
  expect(await band.drawn()).toEqual({ type: 'engine', ref: expect.any(Number) })
  await band.unmount()
  s.nativeTree = { type: 'Box', props: { flexDirection: 'column' }, children: [{ type: 'engine', ref: 0 },
    { type: 'Text', props: {}, children: ['COMPANION-ROW'] }] }
  const composed = await $.ui.mount(BAND)
  if (await composed.find({ key: 'work-expand' })) await composed.press({ key: 'work-expand' })
  expect(await composed.find({ key: 'work-tab-progress' })).toBeDefined()
  expect(await composed.find({ text: 'COMPANION-ROW' })).toBeDefined()
  expect(enginePath(await composed.drawn())).not.toBeNull()
  await composed.unmount()
})
test('tiny band opens inspector with all tab lists and exact details on demand', async ($, on) => {
  const s = inspection(on)
  s.snapshot.queue = Array.from({ length: 13 }, (_, i) => ({ id: 'q' + i, title: 'Queued ' + i, status: 'pending' }))
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount({ ...BAND, viewport: { columns: 42, rows: 20 }, props: { ...BAND.props, bodyColumns: 42, maxRows: 8 } })
  expect(await band.find({ key: 'work-tab-progress' })).toBeUndefined()
  expect(await band.find({ key: 'work-expand' })).toBeDefined()
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  const pane = await $.ui.mount(PANE)
  const reads = s.calls.length
  await pane.press({ key: 'detail-tab-queue' })
  expect(await pane.find({ key: 'detail-queue-q0' })).toBeDefined()
  await pane.press({ key: 'obs-next' })
  expect(await pane.find({ key: 'detail-queue-q12' })).toBeDefined()
  expect(s.calls.length).toBe(reads)
  await pane.press({ key: 'obs-prev' })
  expect(await pane.find({ key: 'detail-queue-q0' })).toBeDefined()
  await pane.unmount(); await band.unmount()
})
test('tab and paging state resets at conversation change and end; no work mutations', async ($, on) => {
  const s = inspection(on)
  s.snapshot.queue = Array.from({ length: 20 }, (_, i) => ({ id: 'q' + i, title: 'Queued ' + i, status: 'pending' }))
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  await band.press({ key: 'work-tab-queue' }); await band.press({ key: 'work-next' })
  s.sessionId = 'session-b'
  // Before a new snapshot lands, the old session tree is not drawn.
  await band.redraw(BAND.props)
  expect(await band.find({ key: 'queue-q5' })).toBeUndefined()
  await $.command.run({ command: 'work-mode', args: 'status' })
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect((await band.find({ key: 'work-tab-progress' }))?.text).toContain('[Progress')
  expect(await band.find({ key: 'branch-a' })).toBeDefined()
  await band.press({ key: 'work-tab-queue' })
  await $.session.end({ reason: 'clear' })
  await $.command.run({ command: 'work-mode', args: 'status' })
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect((await band.find({ key: 'work-tab-progress' }))?.text).toContain('[Progress')
  expect(s.tools.length).toBe(0)
  expect(s.calls.every(c => c.tool === 'work_status')).toBe(true)
  await band.unmount()
})
test('inspector bounds long notes and trees with paging; every note chunk stays reachable', async ($, on) => {
  const s = inspection(on)
  s.snapshot.nodes = [{ id: 'g1', parent_id: null, title: 'Goal', status: 'in_progress', note: 'x'.repeat(1950) + 'END OF NOTE' },
    ...Array.from({ length: 40 }, (_, i) => ({ id: 'leaf' + i, parent_id: 'g1', title: 'Leaf ' + i, status: 'pending' }))]
  await $.command.run({ command: 'work-mode', args: 'view all' })
  const pane = await $.ui.mount(PANE)
  let end = false; let last = false; let pages = 0
  do {
    if (await pane.find({ text: /END OF NOTE/ })) end = true
    if (await pane.find({ key: 'node-leaf39' })) last = true
    expect((await pane.findAll({ type: 'Button' })).length <= 18).toBe(true)
    pages++
    if (!await pane.find({ key: 'obs-next' })) break
    await pane.press({ key: 'obs-next' })
  } while (pages < 20)
  expect(end).toBe(true); expect(last).toBe(true)
  expect(pages < 20).toBe(true)
  await pane.unmount()
})
test('exact wide-character detail is paged without losing text and snapshot shrink clamps pages', async ($, on) => {
  const s = inspection(on)
  const note = '한글'.repeat(100) + '\n마지막 줄'
  s.snapshot.nodes[1].note = note
  s.snapshot.breakdown = Array.from({ length: 22 }, (_, i) => ({ id: 'b' + i, title: 'Branch ' + i, status: 'pending' }))
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  for (let i = 0; i < 4; i++) await band.press({ key: 'work-next' })
  s.snapshot.version++; s.snapshot.breakdown = [{ id: 'a', title: 'Cache', status: 'in_progress' }]
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect(await band.find({ key: 'branch-a' })).toBeDefined()
  expect(await band.find({ key: 'work-next' })).toBeUndefined()
  await band.press({ key: 'branch-a' })
  const pane = await $.ui.mount({ ...PANE, props: { ...PANE.props, bodyColumns: 30 } })
  let captured = ''
  for (let i = 0; i < 12; i++) {
    for (const row of await pane.findAll({ type: 'Text' })) {
      if (row.text.startsWith('Note:') || /한|글|마지막/.test(row.text)) captured += row.text
    }
    if (!await pane.find({ key: 'obs-next' })) break
    await pane.press({ key: 'obs-next' })
  }
  expect(captured).toBe('Note: ' + note.replace('\n', ''))
  await pane.unmount(); await band.unmount()
})

test('default compact uses one Work row, counts and current leaf; expanded mode and completion remain separate', async ($, on) => {
  const s = inspection(on)
  s.snapshot.next = { id: 'now', title: 'Run current smoke', status: 'in_progress' }
  s.snapshot.done = 7; s.snapshot.total = 40
  s.snapshot.completed_active = [{ id: 'finished', title: 'Archived result', status: 'done' }]
  s.snapshot.breakdown.push({ id: 'finished', title: 'Archived result', status: 'done' })
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  expect((await band.find({ key: 'work-expand' }))?.text).toContain('7/40 [~] Run current smoke')
  expect((await band.find({ key: 'work-panel' }))?.props.height).toBe(1)
  expect(await band.find({ key: 'branch-a' })).toBeUndefined()
  expect(await band.find({ text: /Archived result/ })).toBeUndefined()
  const reads = s.calls.length
  if (await band.find({ key: 'work-expand' })) await band.press({ key: 'work-expand' })
  expect(await band.find({ key: 'branch-a' })).toBeDefined()
  expect(await band.find({ key: 'branch-finished' })).toBeUndefined()
  await band.press({ key: 'work-tab-completed' })
  expect(await band.find({ key: 'completed-finished' })).toBeDefined()
  await band.press({ key: 'work-collapse' })
  expect((await band.find({ key: 'work-panel' }))?.props.height).toBe(1)
  expect(await band.find({ key: 'completed-finished' })).toBeUndefined()
  expect(s.calls.length).toBe(reads)
  expect(s.tools.length).toBe(0)
  await band.unmount()
})

test('explicit expand and compact commands only change display state', async ($, on) => {
  const s = inspection(on)
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  expect(await band.find({ key: 'work-expand' })).toBeDefined()
  expect((await $.command.run({ command: 'work-mode', args: 'expand' })).text).toContain('Work expanded')
  expect(await band.find({ key: 'work-tab-progress' })).toBeDefined()
  expect((await $.command.run({ command: 'work-mode', args: 'compact' })).text).toContain('Work compact')
  expect((await band.find({ key: 'work-panel' }))?.props.height).toBe(1)
  expect(s.calls.every(c => c.tool === 'work_status')).toBe(true)
  expect(s.tools.length).toBe(0)
  await band.unmount()
})

test('external /btw is bridged to the native command and never enters as a prompt', async ($, on) => {
  const s = setup(on)
  const clock = mock.clock(on)
  const runs = []
  on('command.run', ($, e) => { runs.push({ command: e.command, args: e.args }); return { text: 'btw-panel' } })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const dropped = await $.prompt.submit({ text: '/btw what changed?', origin: { kind: 'peer' }, wait: false })
  expect(dropped.drop).toContain('native side question')
  expect(s.prompts || 0).toBe(0)
  await clock.advance(100)
  expect(runs).toEqual([{ command: 'btw', args: 'what changed?' }])
  const typed = await $.prompt.submit({ text: '/btw typed locally', origin: { kind: 'composer' }, wait: false })
  expect(typed.drop).toBeUndefined()
  expect(runs.length).toBe(1)
  const prose = await $.prompt.submit({ text: 'quoted /btw text', origin: { kind: 'peer' }, wait: false })
  expect(prose.drop).toBeUndefined()
  expect(runs.length).toBe(1)
})

test('compact display follows runnable selector and makes ancestor holds visible', async ($, on) => {
  const s = inspection(on)
  s.snapshot.next = { id: 'stale', title: 'Pending under blocked parent', status: 'pending' }
  s.snapshot.display_current = { id: 'run', title: 'Actual runnable leaf', status: 'in_progress', runnable: true }
  await $.command.run({ command: 'work-mode', args: 'status' })
  const band = await $.ui.mount(BAND)
  expect((await band.find({ key: 'work-expand' }))?.text).toContain('Actual runnable leaf')
  expect(await band.find({ text: /Pending under blocked parent/ })).toBeUndefined()
  s.snapshot.version++
  s.snapshot.display_current = { id: 'stale', title: 'Pending check', status: 'blocked',
    waiting_on: 'official read access', runnable: false, held_by: 'parent' }
  await $.command.run({ command: 'work-mode', args: 'status' })
  expect((await band.find({ key: 'work-expand' }))?.text).toContain('[!] Pending check ◷ official read access')
  expect((await band.find({ key: 'work-panel' }))?.props.height).toBe(1)
  expect(s.tools.length).toBe(0)
  await band.unmount()
})

test('a host call refused after a router restart re-attaches this CLI once and retries', async ($, on) => {
  // Betty 2026-12-02: after the router was replaced, the running CLI was no
  // longer attached, so every host read failed until the CLI restarted.
  const s = setup(on, { phase: 'executing' })
  const events: string[] = []
  s.parallelEvent = args => { events.push(args.event); return { ok: true } }
  s.parallelStatus = () => ({ version: 1, policy: { enabled: true, paused: false } })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  s.failEvent = 'main_takeover'
  s.failEventLeft = 1
  const result = await $.tool.call({ tool: T + 'work_parallel_event', event: 'main_takeover',
    lease_id: 'lease-1', reason: 'router restarted' })
  expect(result.deny).toBeUndefined()
  expect(events).toContain('host_attach')
  expect(events.filter(e => e === 'main_takeover').length).toBe(1)
})

test('main can message a running fork while automatic dispatch is paused', async ($, on) => {
  const s = setup(on, { phase: 'planning' })
  s.agents = [{ id: 'live-fork', name: 'work-auto-live', status: 'running', type: 'fork' }]
  s.parallelStatus = () => ({ version: 1, policy: { enabled: true, paused: true }, leases: {
    l1: { id: 'l1', item_id: 'n1', state: 'running', slot: true, host_id: 'live-fork', agent_name: 'work-auto-live' },
  } })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const result = await $.tool.call({ tool: 'SendMessage', to: 'live-fork', message: 'Report current status' })
  expect(result.deny).toBeUndefined()
  expect(s.tools.some(row => row.tool === 'SendMessage')).toBe(true)
  expect(s.hostCalls.some(row => ['reacquire', 'recovery_prepare'].includes(row.args?.event))).toBe(false)
})

test('native SendMessage is delivered before a stale parked lease slot refusal', async ($, on) => {
  const s = setup(on)
  const clock = mock.clock(on)
  const lease = {id:'parked-lease',item_id:'n2',state:'waiting_input',slot:false,
    host_id:'parked-fork',agent_name:'work-auto-parked',plan_version:1}
  s.agents = [{id:lease.host_id,name:lease.agent_name,status:'idle',type:'fork'}]
  s.parallelStatus = () => ({version:1,policy:{enabled:true,paused:true},leases:{[lease.id]:lease},
    capabilities:['durable_recovery_attempt']})
  const order = []
  s.parallelEvent = args => {
    if (args.event === 'reacquire') {
      order.push('reacquire')
      return {isError:true,content:[{type:'text',text:'active slot capacity reached'}]}
    }
    return {version:2}
  }
  const send = {to:lease.host_id,text:'Continue the original work',origin:{kind:'model'}}
  on('session.send', (_, e) => {
    order.push('native-delivery')
    expect(e.to).toBe(send.to)
    expect(e.text).toBe(send.text)
    return {isDelivered:true}
  })
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await clock.settle()
  const result = await $.session.send(send)
  await clock.settle()
  expect(result).toEqual({isDelivered:true})
  expect(order).toEqual(['native-delivery','reacquire'])
  expect(s.hostCalls.some(e => e.args?.event === 'recovery_prepare')).toBe(false)
  expect(lease.state).toBe('waiting_input')
})

test('ended fork recovery forwards the ledger version and reloads the host view', async ($, on) => {
  const s = setup(on, { phase: 'executing' })
  s.parallelEvent = () => ({ state: 'main_takeover', version: 8 })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const result = await $.tool.call({ tool: T + 'work_parallel_event', event: 'recover_ended_fork',
    lease_id: 'lease-1', expected_version: 7, reason: 'finish unreported work' })
  expect(result.deny).toBeUndefined()
  const calls = s.hostCalls
  const index = calls.findIndex(row => row.args?.event === 'recover_ended_fork')
  expect(calls[index]?.args.expected_version).toBe(7)
  expect(calls.slice(index + 1).some(row => row.tool === 'work_parallel_status')).toBe(true)
})

test('recovery context names the queued next goal, the active goal waits and the live fork', async ($, on) => {
  const s = setup(on, { phase: 'executing',
    continuation: { actionable: 1, next: { id: 'q2', title: 'Queued step', status: 'pending', root_id: 'g2' },
      waiting: [] },
    active_goal_waits: [{ id: 'p1', title: 'Held phase', status: 'pending', waiting_on: 'review reply' }] })
  const clock = mock.clock(on)
  s.parallelStatus = () => ({ version: 1, policy: { enabled: true, paused: false },
    takeovers: [{ lease_id: 'lease-9', item_id: 'n9', workspace: 'C:/w/ciel  barcode-rust' }] })
  s.parallelEvent = () => ({ agent_id: 'fork-a', native_status: 'failed' })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.settle()
  const text = (await $.prompt.submit({ text: 'continue', wait: false })).context.at(-1)
  const data = JSON.parse(text.slice(text.lastIndexOf(String.fromCharCode(10)) + 1))
  expect(data.next.root_id).toBe('g2')
  expect(data.active_goal_waits[0].waiting_on).toBe('review reply')
  expect(data.active_takeovers[0].workspace).toBe('C:/w/ciel  barcode-rust')
  expect(data.active_takeovers[0].read_item).toEqual({ tool: 'work_status', item_id: 'n9' })
  s.agents = [{ id: 'fork-a', name: 'work-n9', type: 'fork', status: 'running' }]
  const diagnosed = await $.tool.call({ tool: T + 'work_parallel_event', event: 'fork_diagnose', lease_id: 'lease-9' })
  expect(JSON.parse(diagnosed.result).native_now).toEqual({ agent_id: 'fork-a', listed: true, status: 'running' })
  // A finished takeover leaves the next prompt's summary at once.
  s.parallelStatus = () => ({ version: 2, policy: { enabled: true, paused: false }, takeovers: [] })
  await $.tool.call({ tool: T + 'work_parallel_event', event: 'main_takeover_done', lease_id: 'lease-9', reason: 'done' })
  const after = (await $.prompt.submit({ text: 'next', wait: false })).context.at(-1)
  expect(JSON.parse(after.slice(after.lastIndexOf(String.fromCharCode(10)) + 1)).active_takeovers).toBeUndefined()
})

test('ledger takeover forwards the exact main reservation and reason', async ($, on) => {
  const s = setup(on, { phase: 'executing' })
  s.parallelEvent = args => ({ released: args.event === 'ledger_takeover' })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  const result = await $.tool.call({ tool: T + 'work_parallel_event', event: 'ledger_takeover',
    lease_id: 'lease-1', reason: 'recover stranded reservation' })
  expect(result.deny).toBeUndefined()
  const call = s.hostCalls.find(row => row.args?.event === 'ledger_takeover')
  expect(call?.args.lease_id).toBe('lease-1')
  expect(call?.args.reason).toBe('recover stranded reservation')
  expect(call?.args._host.internal).toBe(true)
})

test('pane preserves same-session items and auto-recovers after transient router drop; foreign session stays isolated', async ($, on) => {
  const s = inspection(on); const clock = mock.clock(on)
  s.snapshot.nodes = [
    { id: 'g1', parent_id: null, title: 'Goal', status: 'in_progress' },
    { id: 't1', parent_id: 'g1', title: 'Preserved work item', status: 'in_progress' },
  ]
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await $.command.run({ command: 'work-mode', args: 'view all' })
  const pane = await $.ui.mount(PANE)
  // Drop router transiently so cached becomes null while detailView still holds session-a.
  s.offline = true
  await $.command.run({ command: 'work-mode', args: 'status' })
  // Must NOT blank into permanent red "unavailable for this conversation"; must keep item visible and indicate reconnect.
  expect(await pane.find({ text: /Work & SSE unavailable for this conversation\./ })).toBeUndefined()
  expect(await pane.find({ text: /Work router reconnecting/ })).toBeDefined()
  expect(await pane.find({ text: /Preserved work item/ })).toBeDefined()
  // Router recovers -> bounded clock retry auto-reloads the pane without manual Refresh press.
  s.offline = false
  await clock.advance(5500)
  await clock.settle()
  expect(await pane.find({ text: /Work router reconnecting/ })).toBeUndefined()
  expect(await pane.find({ text: /WORK 1/ })).toBeDefined()
  await pane.unmount()
  // Different conversation must NEVER reuse or overwrite session-a's board (even before refresh clears detailView).
  s.offline = true
  s.sessionId = 'session-other'
  const foreignPane = await $.ui.mount(PANE)
  expect(await foreignPane.find({ text: /Preserved work item/ })).toBeUndefined()
  expect(await foreignPane.find({ text: /Work & SSE unavailable for this conversation\./ })).toBeDefined()
  await foreignPane.unmount()
})

test('fork transient API error holds host_salvage, retries 1m×10 then 10m interval, and clears on recovery', { timeoutMs: 30000 }, async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  const sends = []
  const salvages = []
  on('session.send', (_, e) => { sends.push(e); return { isDelivered: true } })
  let apiError = {
    agent_id: 'fork-api-1', retryable: true, error_uuid: 'err-1',
    last_progress_uuid: 'prog-1', kind: 'server_error 503', compaction: false, record_at: 1000,
  }
  s.agents = [{ id: 'fork-api-1', type: 'fork', status: 'failed', name: 'work-auto-f1' }]
  s.parallelStatus = () => ({
    version: 5, active_device: 1, policy: { enabled: true, max_active: 5, p1_reserved: 1 },
    leases: {
      'lease-api-1': {
        id: 'lease-api-1', scope: 'claude:session-a', item_id: 'n1', priority: 'P1',
        state: 'running', host_id: 'fork-api-1', slot: true, owner_process: 'own',
        agent_name: 'work-auto-f1',
      },
    },
    coordination: { runs: [], receipts: [] },
    fork_api_errors: apiError ? { 'lease-api-1': apiError } : {},
  })
  s.parallelEvent = args => {
    if (args.event === 'host_salvage') { salvages.push(args); return { salvaged: true, receipt_digest: 'd'.repeat(64) } }
    return { recorded: true }
  }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await $.turn.start({ turnId: 't-busy', text: 'working' })
  await clock.advance(16000)
  expect(salvages.length).toBe(0)
  expect(sends.length).toBe(0)
  // First 10 retries: 1 minute apart.
  for (let i = 1; i <= 10; i++) {
    await clock.advance(60000)
    expect(sends.length).toBe(i)
    expect(sends[i - 1].text).toContain(`[ciel-runtime 포크 재시도 ${i}/20]`)
    expect(salvages.length).toBe(0)
  }
  // 11th retry waits 10 minutes (not 1 minute).
  await clock.advance(60000)
  expect(sends.length).toBe(10)
  await clock.advance(540000)
  expect(sends.length).toBe(11)
  expect(sends[10].text).toContain('[ciel-runtime 포크 재시도 11/20]')
  // Fork recovers -> chain clears and stops retrying.
  apiError = null
  s.agents = [{ id: 'fork-api-1', type: 'fork', status: 'running', name: 'work-auto-f1' }]
  await clock.advance(120000)
  expect(sends.length).toBe(11)
  expect(s.logs.some(l => l.includes('Work fork API retry recovered'))).toBe(true)
  // Fresh auto-compaction failure on new progress UUID starts a fresh compact retry chain.
  s.agents = [{ id: 'fork-api-1', type: 'fork', status: 'failed', name: 'work-auto-f1' }]
  apiError = {
    agent_id: 'fork-api-1', retryable: true, error_uuid: 'err-cmp-1',
    last_progress_uuid: 'prog-2', kind: 'auto_compact_failed', compaction: true, record_at: 2000,
  }
  await clock.advance(16000)
  await clock.advance(60000)
  expect(sends.filter(x => x.text.includes('자동 컴팩트 실패')).length).toBe(1)
  expect(salvages.length).toBe(0)
})

test('fork API failures reach main with status and alternatives once per cause, including permanent 402', async ($, on) => {
  const s = hints(on); const clock = mock.clock(on); const notices = []
  on('session.append', async (_, e, next) => { notices.push(e); return next(e) })
  let error = {agent_id:'api-fork',retryable:false,automatic_retry:false,status_code:402,
    reason:'upstream_payment_required',kind:'api_error',record_at:1000,last_progress_at:900,last_progress_uuid:'p1'}
  s.agents = [{id:'api-fork',type:'fork',status:'running',name:'work-auto-api'}]
  s.parallelStatus = () => ({version:1,policy:{enabled:true,paused:false},leases:{l1:{id:'l1',item_id:'n1558',
    scope:'claude:session-a',state:'running',slot:true,host_id:'api-fork',agent_name:'work-auto-api',owner_process:'own'}},
    coordination:{runs:[],receipts:[]},fork_api_errors:{l1:error}})
  await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
  await $.turn.start({turnId:'busy-api',text:'working'})
  await clock.advance(16000)
  const blocked = () => notices.filter(e => JSON.stringify(e).includes('Work 포크 응답 장애'))
  expect(blocked().length).toBe(1)
  expect(JSON.stringify(blocked()[0])).toContain('HTTP=402')
  expect(JSON.stringify(blocked()[0])).toContain('대안:')
  await clock.advance(32000)
  expect(blocked().length).toBe(1)
  error = {...error,status_code:502,reason:'upstream_unavailable'}
  await clock.advance(16000)
  expect(blocked().length).toBe(2)
})

// Celly n1267 (2026-11-22): the fork's completion receipt was durable, then a
// background task it owned held it waiting, so no idle row came and its review
// never opened. The owning host stops it after a minute, once, and asks no one.
test('a submitted fork held waiting after its receipt is stopped by the host once, with no question', { timeoutMs: 30000 }, async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  s.agents = [{ id: 'fork-held-1', type: 'fork', status: 'waiting', spawnedBy: 'ciel-work', name: 'work-p0-' + 'a'.repeat(32) }]
  const observed = []
  s.parallelStatus = () => ({
    version: 5, active_device: 0, policy: { enabled: true, max_active: 5, p1_reserved: 1 },
    leases: {
      'lease-held-1': {
        id: 'lease-held-1', scope: 'claude:session-a', item_id: 'n1267', priority: 'P1',
        state: 'submitted', host_id: 'fork-held-1', slot: false, owner_process: 'own',
        agent_name: 'work-p0-' + 'a'.repeat(32),
      },
    },
    coordination: { runs: [{ lease_id: 'lease-held-1', generation: 1, agent_id: 'fork-held-1',
      exit: { kind: 'completion', digest: '8'.repeat(64) } }], receipts: [] },
    review: { version: 1, pending: [] },
  })
  s.parallelEvent = args => {
    if (args.event === 'native_observation') observed.push(args.rows.map(r => r.lease_id + ':' + r.status).join(','))
    return { evidence_version: 2, changed: [], skipped: [], observed_terminal: [], reviews_published: [] }
  }
  const stops = () => s.tools.filter(e => e.tool === 'TaskStop' && e.task_id === 'fork-held-1').length
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.advance(16000)
  await clock.advance(16000)
  expect(stops()).toBe(0)
  await clock.advance(61000)
  expect(stops()).toBe(1)
  s.agents = [{ id: 'fork-held-1', type: 'fork', status: 'killed', spawnedBy: 'ciel-work', name: 'work-p0-' + 'a'.repeat(32) }]
  await clock.advance(16000)
  await clock.advance(120000)
  expect(stops()).toBe(1)
  expect(observed.some(row => row.includes('lease-held-1:killed'))).toBe(true)
  expect(s.tools.some(e => e.tool === 'AskUserQuestion')).toBe(false)
  expect(s.logs.some(l => l.includes('stopped after its completion receipt'))).toBe(true)
})

// Twenty retry rounds on the mocked clock take about 5 s of real time, the
// runner's default budget: 2 of 3 runs of 249a99c timed out at 5003-5057 ms.
test('fork transient API error exhausts at 20/20 and hands off to exit contract', { timeoutMs: 30000 }, async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  const sends = []
  const salvages = []
  on('session.send', (_, e) => { sends.push(e); return { isDelivered: true } })
  s.gateReply = () => ({ interval_minutes: 999, queued: false, reason: 'no_gates' })
  const apiError = {
    agent_id: 'fork-api-2', retryable: true, error_uuid: 'err-ex-1',
    last_progress_uuid: 'prog-ex', kind: 'overloaded_error 529', compaction: false, record_at: 1000,
  }
  s.agents = [{ id: 'fork-api-2', type: 'fork', status: 'failed', name: 'work-auto-f2' }]
  s.parallelStatus = () => ({
    version: 5, active_device: 1, policy: { enabled: false, max_active: 5, p1_reserved: 1 },
    leases: {
      'lease-api-2': {
        id: 'lease-api-2', scope: 'claude:session-a', item_id: 'n2', priority: 'P1',
        state: 'running', host_id: 'fork-api-2', slot: true, owner_process: 'own',
        agent_name: 'work-auto-f2',
      },
    },
    coordination: { runs: [], receipts: [] },
    fork_api_errors: { 'lease-api-2': apiError },
  })
  s.parallelEvent = args => {
    if (args.event === 'host_salvage') { salvages.push(args); return { salvaged: true, receipt_digest: 'd'.repeat(64) } }
    return { recorded: true }
  }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await $.turn.start({ turnId: 't-busy', text: 'working' })
  await clock.advance(16000)
  for (let i = 1; i <= 10; i++) await clock.advance(60000)
  for (let i = 11; i <= 20; i++) await clock.advance(600000)
  expect(sends.filter(x => x.text.includes('[ciel-runtime 포크 재시도')).length).toBe(20)
  expect(salvages.length).toBe(0)
  // After final 60s grace expires, exhausted -> no 21st API retry, hands off to exit contract.
  await clock.advance(65000)
  expect(sends.filter(x => x.text.includes('[ciel-runtime 포크 재시도')).length).toBe(20)
  expect(s.logs.some(l => l.includes('exhausted (20/20)'))).toBe(true)
})

// Celly 2026-11-24 21:02Z (n1510 ae5774b3, n1299 a8b0ad35, n1420 a71f327b):
// the salvage pass sent a second exit-contract message right before host_salvage
// + unreported + TaskStop, reviving already-revoked forks as zombies for 8-9 min.
test('exit-contract salvage never sends a second message that revives a revoked fork', { timeoutMs: 30000 }, async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  const sends: Array<{ to?: string; text?: string }> = []
  const events: string[] = []
  on('session.send', (_, e) => { sends.push(e); return { isDelivered: true } })
  s.gateReply = () => ({ interval_minutes: 999, queued: false, reason: 'no_gates' })
  let leaseState = 'running'
  s.agents = [{ id: 'fork-salv-1', type: 'fork', status: 'running', name: 'work-auto-s1' }]
  s.parallelStatus = () => ({
    version: 5, active_device: 1, policy: { enabled: false, max_active: 5, p1_reserved: 1 },
    leases: {
      'lease-salv-1': {
        id: 'lease-salv-1', scope: 'claude:session-a', item_id: 'n1510', priority: 'P1',
        state: leaseState, host_id: 'fork-salv-1', slot: leaseState === 'running', owner_process: 'own',
        agent_name: 'work-auto-s1',
      },
    },
    coordination: { runs: [], receipts: [] },
    fork_api_errors: {},
  })
  s.parallelEvent = args => {
    events.push(String(args.event || ''))
    if (args.event === 'host_salvage') return { salvaged: true, receipt_digest: 'e'.repeat(64) }
    if (args.event === 'unreported') { leaseState = 'unreported'; return { state: 'unreported' } }
    return { recorded: true }
  }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  // Let deferred sessionStartHost hydrate parallelBound and arm native observation.
  await clock.advance(1)
  s.agents = [{ id: 'fork-salv-1', type: 'fork', status: 'failed', name: 'work-auto-s1' }]
  // First observation tick sends 1 exit-contract nudge and keeps lease running.
  await clock.advance(16000)
  expect(sends.filter(x => x.to === 'fork-salv-1').length).toBe(1)
  expect(events.includes('host_salvage')).toBe(false)
  expect(leaseState).toBe('running')
  // The same worker can emit another terminal callback before the next poll.
  // Neither that callback nor the next poll may bypass the nudge grace.
  await $.turn.complete({ ...TURN_DONE, agentId: 'fork-salv-1' })
  expect(events.includes('host_salvage')).toBe(false)
  await clock.advance(16000)
  expect(events.includes('host_salvage')).toBe(false)
  expect(sends.filter(x => x.to === 'fork-salv-1').length).toBe(1)
  // Wait past the 30 s grace: salvage commits host_salvage + unreported + TaskStop
  // with NO second send to fork-salv-1.
  await clock.advance(20000)
  expect(events.filter(e => e === 'host_salvage').length).toBe(1)
  expect(events.filter(e => e === 'unreported').length).toBe(1)
  expect(leaseState).toBe('unreported')
  expect(sends.filter(x => x.to === 'fork-salv-1').length).toBe(1)
  expect(s.tools.some(e => e.tool === 'TaskStop' && e.task_id === 'fork-salv-1')).toBe(true)
})

test('nonretryable exact failed fork is salvaged without reviving its session', { timeoutMs: 30000 }, async ($, on) => {
  // Prody n1749 2026-12-11: its own local patch, adopted officially.
  const s = hints(on); const clock = mock.clock(on)
  const sends: Array<{ to?: string }> = []; const events: string[] = []
  on('session.send', (_, e) => { sends.push(e); return { isDelivered: true } })
  s.gateReply = () => ({ interval_minutes: 999, queued: false, reason: 'no_gates' })
  let state = 'running'; let failed = false
  s.agents = [{ id: 'fork-n1749', type: 'fork', status: 'running', name: 'work-auto-n1749' }]
  s.parallelStatus = () => ({ version: 5, active_device: 1, policy: { enabled: false },
    leases: { L: { id: 'L', item_id: 'n1749', state, host_id: 'fork-n1749', owner_process: 'own', slot: state === 'running' } },
    coordination: { runs: [], receipts: [] },
    fork_api_errors: failed ? { L: { agent_id: 'fork-n1749', retryable: false, status: 400, message: 'invalid request' } } : {} })
  s.parallelEvent = args => {
    events.push(String(args.event || ''))
    if (args.event === 'host_salvage') return { salvaged: true, receipt_digest: 'a'.repeat(64) }
    if (args.event === 'unreported') { state = 'unreported'; return { state } }
    return { recorded: true }
  }
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.advance(1)
  failed = true
  s.agents = [{ id: 'fork-n1749', type: 'fork', status: 'failed', name: 'work-auto-n1749' }]
  await clock.advance(16000)
  expect(sends.filter(x => x.to === 'fork-n1749').length).toBe(0)
  expect(events.includes('host_salvage')).toBe(false)
  await clock.advance(40000)
  expect(events.filter(e => e === 'host_salvage').length).toBe(1)
  expect(state).toBe('unreported')
  expect(sends.filter(x => x.to === 'fork-n1749').length).toBe(0)
  expect(s.tools.some(e => e.tool === 'TaskStop' && e.task_id === 'fork-n1749')).toBe(true)
})

// Celly 2026-12-09: every fork round left "Prompt dropped by a hook: Owned Work
// notification retained outside main conversation" in the console. An owned
// fork's or side actor's report is taken at agent.report, before the engine
// queues a notification; another agent's report goes on unchanged.
test('an owned Work fork report is consumed before it becomes a notification; others pass', { timeoutMs: 30000 }, async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  // The engine beneath delivers the report text unchanged.
  on('agent.report', (_, e) => ({ text: e.text }))
  s.gateReply = () => ({ interval_minutes: 999, queued: false, reason: 'no_gates' })
  s.agents = [{ id: 'fork-own-1', type: 'fork', status: 'running', name: 'work-auto-o1' }]
  s.parallelStatus = () => ({
    version: 5, active_device: 1, policy: { enabled: false, max_active: 5, p1_reserved: 1 },
    leases: { 'lease-own-1': { id: 'lease-own-1', scope: 'claude:session-a', item_id: 'n456', priority: 'P1',
      state: 'running', host_id: 'fork-own-1', slot: true, owner_process: 'own', agent_name: 'work-auto-o1' } },
    coordination: { runs: [], receipts: [] }, fork_api_errors: {},
  })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.advance(1)
  const report = { subagentType: 'fork', provider: { plugin: 'engine', tier: 'core' }, status: 'completed', text: 'Blocked: tools missing' }
  const owned = await $.agent.report({ ...report, agentId: 'fork-own-1' })
  expect(owned.consumed).toBe('Owned Work report retained outside main conversation')
  const other = await $.agent.report({ ...report, agentId: 'user-explore-7', subagentType: 'Explore' })
  expect(other.consumed).toBeUndefined()
  expect(other.text).toBe('Blocked: tools missing')
})

// Andy 2026-12-02 (n3244 353d1ea7): a failed result at max_rework (2/2) stays
// pending because main cannot approve it and rework is refused. Stop must not
// loop across turns or unrelated finalization_version bumps, while normal
// pending reviews still gate Stop.
test('legacy rework exhaustion metadata cannot suppress pending review wakes', { timeoutMs: 30000 }, async ($, on) => {
  const s = hints(on); const clock = mock.clock(on)
  on('classic.Stop', () => ({}))
  s.gateReply = () => ({ interval_minutes: 999, queued: false, reason: 'no_gates' })
  let finVersion = 5448
  const pin = 'rp1:' + 'a'.repeat(64)
  let reworkLimitReached = true
  let extraPending = false
  const wakes: string[] = []
  s.parallelEvent = args => {
    if (args.event === 'review_wake') wakes.push(String(args.lease_id || ''))
    return { recorded: true }
  }
  s.parallelStatus = () => ({
    version: 11482, active_device: 0, policy: { enabled: true, paused: false, max_rework: 2 },
    leases: {}, coordination: { runs: [], receipts: [] }, fork_api_errors: {},
    review: {
      version: finVersion,
      pending: [
        {
          lease_id: '353d1ea71a275a9bd22d77398f4a60a1', item_id: 'n3244', priority: 'P1',
          state: 'pending', decision: null, artifact: 'b'.repeat(64), receipt_digest: 'c'.repeat(64),
          summary: 'Q14 failed', review_pin: pin, wake: { state: 'pending' },
          ...(reworkLimitReached ? { rework_limit_reached: true } : {}),
        },
        ...(extraPending ? [{
          lease_id: '99999999999999999999999999999999', item_id: 'n3317', priority: 'P1',
          state: 'pending', decision: null, artifact: 'd'.repeat(64), receipt_digest: 'e'.repeat(64),
          summary: 'ready for review', review_pin: 'rp1:' + 'f'.repeat(64), wake: { state: 'appended' },
        }] : []),
      ],
    },
  })
  await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/isolated' })
  await clock.advance(1)
  // Legacy exhaustion metadata must no longer suppress a review wake or gate.
  expect(wakes).toEqual(['353d1ea71a275a9bd22d77398f4a60a1'])
  const stop1 = await $.classic.Stop(STOP)
  expect(stop1.block).toContain('n3244')
  await $.turn.start({ turnId: 'turn-2', text: 'next' })
  finVersion = 5457
  const stop2 = await $.classic.Stop(STOP)
  expect(stop2.block).toContain('n3244')
  extraPending = true
  const stop3 = await $.classic.Stop(STOP)
  expect(stop3.block).toContain('n3317')
  expect(stop3.block).toContain('n3244')
  reworkLimitReached = false
  finVersion = 5460
  const stop4 = await $.classic.Stop(STOP)
  expect(stop4.block).toContain('n3244')
})

for (const delivered of [true, false]) {
  test('manual message tracking attests only a proven exact native delivery: ' + delivered, async ($, on) => {
    const s = setup(on)
    const clock = mock.clock(on)
    const lease = {id:'manual-lease',item_id:'n2',state:'waiting_input',slot:false,
      host_id:'parked-fork',agent_name:'work-auto-parked',plan_version:1}
    s.agents = [{id:lease.host_id,name:lease.agent_name,status:'idle',type:'fork'}]
    s.parallelStatus = () => ({version:1,policy:{enabled:true,paused:false},leases:{[lease.id]:lease},
      capabilities:['durable_recovery_attempt']})
    s.parallelEvent = args => { if (args.event === 'resume') lease.state = 'running'; return {version:2} }
    on('session.send', () => delivered ? {isDelivered:true} : {isDelivered:false,reason:'native refusal'})
    await $.session.start({surface:'terminal',isInteractive:true,cwd:'/isolated'})
    await clock.settle()
    await $.session.send({to:lease.host_id,text:'Status update',origin:{kind:'model'}})
    await clock.settle()
    const events = s.hostCalls.filter(e => ['reacquire','resume'].includes(e.args?.event))
    expect(events.length).toBe(delivered ? 2 : 0)
    for (const event of events) {
      expect(event.args._host.internal).toBe(true)
      expect(event.args._host.state).toBe('native_resume_delivered')
      expect(event.args._host.host_id).toBe(lease.host_id)
    }
    expect(lease.state).toBe(delivered ? 'running' : 'waiting_input')
  })
}

test('SendMessage and terminal questions in forks preserve native arguments without Work reads', async ($, on) => {
  const s = setup(on)
  s.offline = true
  const message = {type:'plan_approval_response',request_id:'fixture',approve:true}
  expect((await $.tool.call({tool:'SendMessage',to:'peer',message,agentId:'worker'})).result).toBe('ok')
  expect(s.tools.at(-1).message).toEqual(message)
  expect((await $.tool.call({tool:'AskUserQuestion',agentId:'worker',questions:[{question:'Continue?'}]})).deny).toBeUndefined()
  expect(s.hostCalls.length + s.calls.length).toBe(0)
})


test('completion is a full update plus guidance, never a parallel-ledger veto', async ($, on) => {
  const s = setup(on)
  s.parallelStatus = () => { throw new Error('parallel ledger unavailable') }
  const result = await $.tool.call({tool:T+'work_node_update',id:'n2',status:'done',
    clear_wait:true,evidence:'Verified by local QA',note:'Manual completion'})
  expect(result.deny).toBeUndefined()
  expect(result.result).toContain('ok')
  expect(s.tools.at(-1).status).toBe('done')
  expect(s.tools.at(-1).clear_wait).toBe(true)
  expect(s.tools.at(-1).evidence).toBe('Verified by local QA')
  expect(s.hostCalls.some(e => e.tool === 'work_parallel_status')).toBe(false)
})
