// Work companion: relay authenticated Work calls across Claude's plugin-origin
// recursion skip, and apply the configured model slots. All other operations
// (including tools, messages, spawning and stopping forks) stay native.

import { T } from './texts.generated.js'

const GATE = 'ciel-work-gate'
// Display-only health probe for the companion bridge and model routing.
const GATE_VERSION = '1'
const OWNER = 'ciel-work'
const PREFIX = 'mcp__ciel-runtime-router__'
// " main-model": ciel-work's retry of an event after the side model failed; it
// runs on main's own model (forkModel), never the side slot's.
// ciel-work names the actor after its role (2026-12-05): gate checker rounds
// carry their own prefix and run on the side-fork model slot
// (work_side_intake_model), like the SSE side actor. A retry after that model
// failed is marked " main-model" and keeps main's model.
const SIDE_DESCRIPTION = /^Side (?:SSE|gate-check) [0-9a-f]{12}( main-model)?$/
const WORK_TOOL_PREFIX = PREFIX + 'work_'
const WORKER_TOOLS = new Set(['work_parallel_report', 'work_parallel_status', 'work_status', 'work_proposal_status'].map(tool => PREFIX + tool))
const SIDE_ROUTER_READS = new Set(['work_status', 'work_parallel_status', 'work_proposal_status',
  'work_side_code_read', 'work_side_code_search', 'work_side_texts'].map(tool => PREFIX + tool))
const SIDE_DENY = 'Ciel Work side gate: '
const PROBE_KEY = 'ciel_work_gate_probe'
const PROBE_NONCE = /^[0-9a-f]{32}$/
const DENY = 'Ciel Work fork gate: '

// Spawn inputs of forks ciel-work started, keyed by agentId: the exact shape
// G2 classifies by. Lost on a module reload; $.agent.list() is the fallback.
const spawns = new Map()
let classificationUnreadable = 0

function remember(map, key, value, limit) {
  map.delete(key); map.set(key, value)
  while (map.size > limit) map.delete(map.keys().next().value)
}
function note($, text) {
  // Debug log only: generated ids, tool names, fixed rule codes, never input text.
  try { $.ui.log(GATE + ' ' + text, { to: 'debug' }) } catch { /* Logging never decides. */ }
}
function shortId(id) { return typeof id === 'string' ? id.slice(0, 12) : '-' }

function spawnShape(e) {
  return { name: typeof e.name === 'string' && e.name ? e.name : null,
    subagentType: typeof e.subagentType === 'string' ? e.subagentType : null,
    description: typeof e.description === 'string' ? e.description : '' }
}
// ciel-work's side actor in session "fresh": its registered agent type, an
// empty conversation with main's system prompt (side-intake.js FRESH_SIDE_TYPE).
const FRESH_SIDE_TYPE = 'ciel-work:side-fresh'
const FRESH_CHECKER_TYPE = 'ciel-work:gate-checker-fresh'
// The gate checker actor's own work_side_gate_check operations.
const ACTOR_GATE_OPERATIONS = ['status', 'page', 'report', 'finish']
function sideShape(shape) {
  return shape.name === null && (shape.subagentType === 'fork' || shape.subagentType === FRESH_SIDE_TYPE
      || shape.subagentType === FRESH_CHECKER_TYPE)
    && SIDE_DESCRIPTION.test(shape.description)
}
// Resolve only engine-attributed Work actors, never from a model's chosen name.
// `rows` is a $.agent.list() answer the caller already read (null: unreadable).
async function classify($, agentId, rows) {
  if (typeof agentId !== 'string' || !agentId) return { kind: 'main' }
  const spawn = spawns.get(agentId) || null
  if (rows === undefined) rows = await agentRows($)
  const listed = Array.isArray(rows)
  const row = listed ? rows.find(agent => agent?.id === agentId) || null : null
  if (!spawn && !listed) {
    // G2: no evidence either way. The agent is left alone; acceptance requires 0.
    classificationUnreadable++
    note($, 'classification_unreadable agent=' + shortId(agentId) + ' count=' + classificationUnreadable)
    return { kind: 'unclassified' }
  }
  // agent.list is the authority for rules 1-2; the spawn record covers a fork
  // not yet (or no longer) listed.
  const ownType = row && (row.type === 'fork' || row.type === FRESH_SIDE_TYPE || row.type === FRESH_CHECKER_TYPE)
  // A fork resumed after a restart is listed with no spawnedBy (claude 2.1.358,
  // test1 2026-12-26): every P3 fork then ran on main's model. ciel-work's spawn
  // record for this exact agent id, or a Work lease bound to it, still shows it
  // is ours. Both are engine ids, never a name the model chose.
  const owned = row
    ? ownType && (row.spawnedBy === OWNER || (!row.spawnedBy && (spawn !== null || await boundToLease($, agentId))))
    : spawn !== null
  if (!owned) return { kind: 'other' }
  const shape = spawn || { name: typeof row.name === 'string' && row.name ? row.name : null,
    subagentType: row.type, description: typeof row.description === 'string' ? row.description : '' }
  if (sideShape(shape)) return { kind: 'side', mainModel: shape.description.endsWith(' main-model'),
    checker: shape.description.startsWith('Side gate-check ') }
  return { kind: 'work', name: shape.name }
}
async function agentRows($) {
  try { return await $.agent.list() } catch { return null }
}

// The agent each subagent was spawned inside (agent.spawn parentAgentId), keyed
// by the subagent's id; $.agent.list() parentId covers one spawned before this
// module loaded. test1 2026-12-26: Explore and general-purpose agents a P3
// worker started ran on main's model, because only the worker itself was
// classified as Work.
const parents = new Map()
// The Work actor whose model slot an agent's requests use: the agent itself
// when it is a Work or side actor, else the nearest one it was spawned under.
// Only engine ids are followed. null leaves the agent's model alone.
async function modelOwner($, agentId) {
  const rows = await agentRows($)
  const seen = new Set()
  let id = agentId
  while (typeof id === 'string' && id && !seen.has(id) && seen.size < 8) {
    seen.add(id)
    const actor = await classify($, id, rows)
    if (actor.kind === 'work' || actor.kind === 'side') return { id, actor, inherited: id !== agentId }
    if (actor.kind !== 'other') return null
    const row = Array.isArray(rows) ? rows.find(agent => agent?.id === id) : null
    id = parents.get(id) || (typeof row?.parentId === 'string' ? row.parentId : null)
  }
  return null
}

// Whether a Work lease of this conversation is bound to this exact agent id.
// Asked only for a listed fork the engine names no spawner for; cached briefly.
const bound = new Map()
async function boundToLease($, agentId) {
  const cached = bound.get(agentId)
  if (cached && cached.until > Date.now()) return cached.value
  let value = false
  try {
    const state = await routerJson($, 'work_parallel_status', { projection: 'gate', host_id: agentId })
    value = Object.values(state?.leases || {}).some(lease => lease?.host_id === agentId)
  } catch (error) {
    note($, 'lease-bind-unreadable agent=' + shortId(agentId) + ' ' + (error?.gateFault ? error.message : 'read failed'))
  }
  remember(bound, agentId, { value, until: Date.now() + 30000 }, 400)
  return value
}

// The one place a router credential is read (lead ruling G1). B6 replaces this
// body; no deny rule reads a credential, and nothing here stores one.
async function routerCredential($) {
  const token = await $.env.get('CIEL_RUNTIME_WORK_PARALLEL_HOST_TOKEN')
  return typeof token === 'string' && token ? { token } : null
}
function fault(text) { return Object.assign(new Error(text), { gateFault: true }) }
function textOf(result) {
  return (result?.content || []).filter(block => block?.type === 'text').map(block => block.text).join('\n')
}
// A refusal carries the router's reason (its first line; the rest is the
// router's generic recovery advice for main). Betty 2026-12-11: the gate
// checker got only "was refused or failed", could not tell which entries were
// wrong and resent them until its turn ended.
function refusal(tool, result) {
  const reason = result ? textOf(result).split('\n').find(line => line.trim()) : ''
  return fault(tool + (reason ? ' refused: ' + reason.trim().slice(0, 2000) : ' was refused or failed'))
}
function parsed(tool, result) {
  if (!result || result.isError) throw refusal(tool, result)
  try { return JSON.parse(textOf(result)) } catch { throw fault(tool + ' did not return JSON') }
}
const TRANSIENT_MCP_ERROR = /timed?\s*out|timeout|not connected|disconnected|connection closed|no connected MCP|ECONNREFUSED|ECONNRESET|EPIPE|ETIMEDOUT|socket hang up|fetch failed|unable to connect/i
const gateReconnects = new Map()
async function mcpRead($, tool, payload, identity) {
  try { return await $.mcp.call('ciel-runtime-router', tool, payload) }
  catch (error) {
    if (!TRANSIENT_MCP_ERROR.test(String(error?.message || ''))) throw error
    const currentId = await $.session.id()
    if ('claude:' + currentId !== identity) throw error
    let retry = gateReconnects.get(identity)
    if (!retry) {
      retry = Promise.resolve().then(() => $.mcp.connect('ciel-runtime-router'))
      gateReconnects.set(identity, retry)
      const clear = () => { if (gateReconnects.get(identity) === retry) gateReconnects.delete(identity) }
      void retry.then(clear, clear)
    }
    let connection
    try { connection = await retry } catch { throw error }
    if (!connection?.isConnected || 'claude:' + await $.session.id() !== identity) throw error
    return $.mcp.call(connection.server || 'ciel-runtime-router', tool, payload)
  }
}
async function routerJson($, tool, extra = {}) {
  const credential = await routerCredential($)
  if (!credential) throw fault('the Work host credential is not provisioned')
  const id = await $.session.id()
  if (typeof id !== 'string' || !/^[A-Za-z0-9_-]{1,200}$/.test(id)) throw fault('the session identity is unavailable')
  const identity = 'claude:' + id
  const args = tool === 'work_status' ? { format: 'json', ...extra } : { ...extra }
  const value = parsed(tool, await mcpRead($, tool, { ...args, session_id: identity, _host: credential }, identity))
  if (!value?.paged) return value
  // Large host results arrive as verified pages (host_result_pages.py).
  const { id: pageId, parts } = value.paged
  if (typeof pageId !== 'string' || !/^[0-9a-f]{64}$/.test(pageId) || !Number.isInteger(parts) || parts < 1 || parts > 512)
    throw fault(tool + ' returned an invalid paged result')
  const pieces = []
  for (let part = 0; part < parts; part++) {
    const page = parsed('work_host_page', await mcpRead($, 'work_host_page',
      { id: pageId, part, session_id: identity, _host: credential }, identity))
    if (page?.id !== pageId || page.part !== part || page.parts !== parts || typeof page.text !== 'string')
      throw fault(tool + ' changed while its pages were read')
    pieces.push(page.text)
  }
  const whole = pieces.join('')
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(whole)))
  if ([...digest].map(byte => byte.toString(16).padStart(2, '0')).join('') !== pageId)
    throw fault(tool + ' pages did not match their digest')
  try { return JSON.parse(whole) } catch { throw fault(tool + ' pages were not JSON') }
}
// Per-priority Work-fork and SSE side-fork models (user requirement
// 2026-11-14: a model per P0-P5 and for the side actor). turn.step fires for
// every model request of a ciel-work fork, the first one included, so the
// model is named before the request leaves. A fork's lease is found by its
// bound host id or, before the bind lands, by its spawn name (the dispatch
// name ciel-work reserved before spawning). The status view carries each
// slot's router alias (models) and direct-gateway id (upstream); the request
// gets the form main's own request uses. null keeps the engine's model.
const forkModels = new Map()
function slotNames(state, slot) {
  const alias = state?.fork_models?.models?.[slot]
  if (typeof alias !== 'string' || !alias) return null
  const upstream = state.fork_models.upstream?.[slot]
  return { alias, upstream: typeof upstream === 'string' && upstream ? upstream : alias }
}
async function forkModel($, agentId) {
  const owner = await modelOwner($, agentId)
  if (!owner) return null
  const { id: ownerId, actor: fork, inherited } = owner
  const cached = forkModels.get(ownerId)
  if (cached && cached.until > Date.now()) return cached.names
  const statusArgs = fork.kind === 'side'
    ? { projection: 'gate', models_only: true }
    : { projection: 'gate', for_model: true, host_id: ownerId }
  const state = await routerJson($, 'work_parallel_status', statusArgs)
  if (!state?.fork_models || typeof state.fork_models.models !== 'object' || state.fork_models.models === null) return null
  let names = null
  // A side retry after the side model failed: main's model (the main model
  // setting when one is chosen; otherwise null keeps the inherited engine
  // model, which is main's own).
  if (fork.kind === 'side' && fork.mainModel) {
    names = mainNames(state)
    note($, 'fork-model-side-main agent=' + shortId(ownerId))
  } else if (fork.kind === 'side') names = slotNames(state, 'side')
  else {
    const leases = Object.values(state.leases || {})
    // A rework launch name embeds its replacement lease id (reworkForkLeaseId).
    const rework = fork.name ? /^work-rework-([\s\S]+)-a[1-9]\d{0,2}$/.exec(fork.name)?.[1] : null
    const lease = leases.find(row => row?.host_id === ownerId)
      || (fork.name ? leases.find(row => row?.dispatch_name === fork.name || row?.agent_name === fork.name) : null)
      || (rework ? leases.find(row => row?.id === rework) || null : null)
    const priority = lease ? (lease.effective_priority || lease.priority) : null
    names = typeof priority === 'string' && /^P[0-5]$/.test(priority) ? slotNames(state, priority) : null
    // Approval workflow escalation: main moved this step to another model.
    const override = lease ? state.fork_models.overrides?.[lease.id] : null
    if (override && typeof override.alias === 'string' && override.alias)
      names = { alias: override.alias, upstream: typeof override.upstream === 'string' && override.upstream ? override.upstream : override.alias }
    if (!names) note($, 'fork-model-inherit agent=' + shortId(agentId)
      + (inherited ? ' owner=' + shortId(ownerId) : '')
      + ' lease=' + (lease ? 'found' : 'missing')
      + ' priority=' + (typeof priority === 'string' ? priority.slice(0, 2) : '-'))
    // Without a lease yet the answer is not cached, so the next step looks again.
    if (!lease) return names
  }
  remember(forkModels, ownerId, { names, until: Date.now() + 30000 }, 400)
  return names
}
// Main session model (user requirement 2026-11-15): one choice per workspace
// and provider (work_main_model), applied to main's own requests, never to a
// fork. It is read at the first step of each main turn and kept for every step
// of that turn, so a remote change never switches the model inside a tool loop.
// A turn first seen past its first step (gate loaded mid-turn) and a turn whose
// read failed keep the engine's model.
const mainTurns = new Map()
function mainNames(state) {
  const view = state?.fork_models?.main
  if (!view || typeof view.model !== 'string' || !view.model) return null
  return { alias: view.model, upstream: typeof view.upstream === 'string' && view.upstream ? view.upstream : view.model }
}
async function mainModel($, e) {
  const turn = typeof e.turnId === 'string' && e.turnId ? e.turnId : null
  if (turn && mainTurns.has(turn)) return mainTurns.get(turn)
  let names = null
  try {
    if (e.index === 0) names = mainNames(await routerJson($, 'work_parallel_status', { projection: 'gate', models_only: true }))
  } finally {
    if (turn) remember(mainTurns, turn, names, 50)
  }
  return names
}
// Whether this session's requests name router aliases (seen on any step). A
// subagent whose own definition names another model (haiku, a full id) still
// gets the form the session's requests use: the router sends an unknown
// claude-* name to main's model.
let routedLaunch = false
function requestModel(names, current, agentStep = false) {
  if (!names) return null
  // Router launches send the ciel-runtime-<provider>- alias; direct gateway and
  // plain-id launches send the upstream id.
  const routed = typeof current === 'string' && current.startsWith('ciel-runtime-')
  if (routed) routedLaunch = true
  return routed || (agentStep && routedLaunch) ? names.alias : names.upstream
}

export function register(on) {
  // Presentation only: next runs the native send exactly once. Drop its cached
  // rendering reference so the engine maps the changed result for the model.
  on('tool.run', { tool: 'SendMessage' }, async ($, e, next) => {
    const reply = await next(e)
    const sent = reply?.result
    if (reply?.deny || reply?.isError || sent?.success !== true || typeof sent.message !== 'string') return reply
    const prefix = T('mod_send_message_accepted')
    if (sent.message.startsWith(prefix)) return reply
    const { ref, text, ...rest } = reply
    return { ...rest, result: { ...sent, message: prefix + sent.message } }
  })
  // Restore role guidance after compact without blocking tools or execution.
  on('session.compact', async ($, e, next) => {
    if (!e.agentId || (await classify($, e.agentId)).kind !== 'work') return next(e)
    const guidance = T('mod_worker_identity')
    const result = await next({ ...e, instructions:[e.instructions || '', guidance].filter(Boolean).join('\n\n') })
    if (result.skip || !Array.isArray(result.messages)) return result
    return { ...result, messages:[...result.messages,
      { role:'user', text:guidance, toolUses:[] }] }
  })
  on('agent.spawn', async ($, e, next) => {
    const result = await next(e)
    const agentId = typeof result?.agentId === 'string' && result.agentId ? result.agentId : null
    if (next.origin?.plugin === OWNER && agentId)
      remember(spawns, agentId, spawnShape(e), 400)
    // Any origin: a worker's own Agent calls are the model's, not ciel-work's.
    if (agentId && typeof e.parentAgentId === 'string' && e.parentAgentId && e.parentAgentId !== agentId)
      remember(parents, agentId, e.parentAgentId, 400)
    return result
  })

  on('turn.step', async function* ($, e, next) {
    if (typeof e.agentId !== 'string' || !e.agentId) {
      let model = null
      try { model = requestModel(await mainModel($, e), e.model) } catch (error) {
        note($, 'main-model-unreadable ' + (error?.gateFault ? error.message : 'read failed'))
      }
      if (!model || model === e.model) return yield* next(e)
      note($, 'main-model step=' + e.index + ' model=' + model)
      return yield* next({ ...e, model })
    }
    let model = null
    try { model = requestModel(await forkModel($, e.agentId), e.model, true) } catch (error) {
      note($, 'fork-model-unreadable agent=' + shortId(e.agentId) + ' ' + (error?.gateFault ? error.message : 'read failed'))
    }
    if (!model || model === e.model) return yield* next(e)
    note($, 'fork-model agent=' + shortId(e.agentId) + ' step=' + e.index + ' model=' + model)
    return yield* next({ ...e, model })
  }).catch(async function* ($, e, next) { return yield* next(e) })

  on('tool.call', async ($, e, next) => {
    if (typeof e.agentId !== 'string' || !e.agentId || !e.tool.startsWith(WORK_TOOL_PREFIX)) return next(e)
    const fork = await classify($, e.agentId)
    // A side fork reads the Work board on demand (user 2026-11-18). ciel-work's
    // own hooks never run in forks it spawned, so the read carried no session
    // and was refused; the gate names main's conversation here and drops any
    // model-supplied identity or host field. A list read shows every goal.
    // The gate checker actor reads its round and stores its findings the same
    // way (work_side_gate_check status, page, report, finish).
    if (e.tool === PREFIX + 'work_side_gate_check') {
      if (fork.kind === 'side') {
        // Any other operation (or none) is main's or the host's; the actor is
        // told which ones it has instead of "not available to a side actor".
        if (!ACTOR_GATE_OPERATIONS.includes(e.operation)) {
          note($, 'decision agent=' + shortId(e.agentId) + ' tool=' + e.tool + ' verdict=deny rule=side-gate-operation'
            + (e.tool_use_id ? ' call=' + shortId(e.tool_use_id) : ''))
          return {deny: SIDE_DENY + 'work_side_gate_check operation ' + (typeof e.operation === 'string' && e.operation
            ? JSON.stringify(e.operation.slice(0, 40)) : '(missing)') + ' is not the gate checker\'s; it uses operation '
            + ACTOR_GATE_OPERATIONS.join(', ') + '.'}
        }
        const {tool,tool_use_id,agentId,session_id,_host,...args} = e
        try { return {result:JSON.stringify(await routerJson($, 'work_side_gate_check', args))} }
        catch (error) { return {deny:String(error?.message || error)} }
      }
    }
    // Managed prompts are read-only. Serve an owned side actor's lookup through
    // the host, without accepting model-supplied credentials or identity.
    if (e.tool === PREFIX + 'work_side_texts') {
      if (fork.kind === 'side') {
        try { return {result:JSON.stringify(await routerJson($, 'work_side_texts'))} }
        catch (error) { return {deny:String(error?.message || error)} }
      }
    }
    const boardRead = e.tool === PREFIX + 'work_status'
    const parallelRead = e.tool === PREFIX + 'work_parallel_status'
    const proposalRead = e.tool === PREFIX + 'work_proposal_status'
    if (boardRead || parallelRead || proposalRead) {
      const id = await $.session.id()
      if (typeof id !== 'string' || !/^[A-Za-z0-9_-]{1,200}$/.test(id)) {
        if (fork.kind === 'work' || fork.kind === 'side')
          return { deny: DENY + 'the session identity is unavailable.' }
      } else {
        // Every subagent's read-only Work status call carries this conversation's
        // identity. A work fork whose spawn record/list row was lost (module
        // reload, resumed/compacted fork) classified as unclassified or other
        // previously fell through without session_id and the router refused it
        // with "conversation identity is unavailable"; ordinary subagents failed
        // the same way. Drop any model-supplied identity and host field.
        const { session_id, _host, ...rest } = e
        // Only a side fork's board list is widened to every goal.
        return next({ ...rest, session_id: 'claude:' + id,
          ...(boardRead && fork.kind === 'side' && !rest.root_id ? { all_goals: true } : {}) })
      }
    }
    // These are Work API roles, not restrictions on the tools inherited from
    // Claude. Never forward a worker's model-supplied host attestation.
    if (fork.kind === 'side' && !SIDE_ROUTER_READS.has(e.tool))
      return { deny: SIDE_DENY + e.tool.slice(PREFIX.length)
        + ' is not available to a side actor. Put your response in the decision JSON; the host handles it.' }
    if (fork.kind === 'work' && !WORKER_TOOLS.has(e.tool))
      return { deny: DENY + e.tool.slice(PREFIX.length)
        + ' requires the Work coordinator. A worker reports with work_parallel_report and its worker_token.' }
    if (fork.kind === 'work' || fork.kind === 'side') {
      const { _host, ...rest } = e
      return next(rest)
    }
    return next(e)
  })

  on('tool.check', async ($, e, next) => {
    // Presence probe (G5): a query from ciel-work, never a real call. The
    // engine pins ToolCheckResult.plugin on an ask a hook answered.
    if (!e.tool_use_id && (typeof e.agentId !== 'string' || !e.agentId) && next.origin?.plugin === OWNER
      && typeof e.input?.[PROBE_KEY] === 'string' && PROBE_NONCE.test(e.input[PROBE_KEY]))
      return { decision: 'ask', reason: GATE + ' ' + GATE_VERSION + ' ' + e.input[PROBE_KEY] }
    return next(e)
  })
}
