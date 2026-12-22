import { expect, test } from 'claude-code/testing'

// Prody 2026-12-22: the Settings tab read "router host bridge not reachable" before
// any read had failed, the settings read waited behind the whole native observation,
// and Refresh held its press for that chain ("did not answer within 10000ms").
const SNAPSHOT = { enabled: true, phase: 'executing', approval: 'auto', version: 3, done: 1, total: 3,
  active_root: { id: 'g1', title: 'Goal', status: 'in_progress', priority: 'P1' }, focus: { node_ids: [] },
  continuation: { actionable: 1, waiting: [] }, queue: [], root_index: [{ id: 'g1', title: 'Goal', status: 'in_progress' }],
  breakdown: [] }
const DETAIL = { version: 3, root_id: 'g1', nodes: [
  { id: 'g1', parent_id: null, title: 'Goal', status: 'in_progress', note: '', evidence: '' }] }
const SETTINGS = [{ key: 'work_mode', label: 'Work mode', value: true, kind: 'boolean' }]

function host(on, held: { parallel?: Promise<void>, settings?: Promise<void>, failSettings?: string }) {
  on('session.id', () => ({ value: 'session-a' }))
  on('env.get', (_, e) => ({ value: e.key === 'CLAUDE_CODE_SUBAGENT_MODEL_FORCE' ? '0' : 'fixture-host-token' }))
  on('mcp.call', async (_, e) => {
    let value: unknown = {}
    if (e.tool === 'work_status') value = e.args.detail ? DETAIL : SNAPSHOT
    if (e.tool === 'work_live_settings') {
      await held.settings
      if (held.failSettings) return { value: { isError: true, content: [{ type: 'text', text: held.failSettings }] } }
      value = { settings: SETTINGS, provider: 'p' }
    }
    if (e.tool === 'work_parallel_status') {
      await held.parallel
      value = { version: 1, active_device: 0, leases: {}, policy: { max_active: 5 } }
    }
    if (e.tool === 'work_side_status') value = { side_inbox_receipts: [] }
    if (e.tool === 'work_side_claim') value = { claim: null, settings: {}, handoff_replies: [] }
    return { value: { isError: false, content: [{ type: 'text', text: JSON.stringify(value) }] } }
  })
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.close', () => ({}))
  on('session.start', () => ({ cwd: '/isolated' }))
}
const pane = { plugin: 'ciel-work', component: 'Pane', requestId: 'work-details', surface: 'vscode',
  viewport: { columns: 100, rows: 40 }, props: { title: 'Work & SSE', isFocused: true, bodyColumns: 100,
    placement: 'inline', scroll: { offset: 0, bodyRows: 24 }, view: {} } }
const gate = () => { let open = () => {}; const wait = new Promise<void>(resolve => { open = resolve }); return { wait, open } }
const settle = () => new Promise(resolve => setTimeout(resolve, 60))
const shown = async ui => (await ui.findAll({ type: 'Text' })).map(row => row.text).join('\n')

async function settingsTab($) {
  await $.session.start({ surface: 'vscode', isInteractive: true, cwd: '/isolated' })
  await $.command.run({ command: 'work-mode', args: 'view all' })
  await settle()
  const ui = await $.ui.mount(pane as any)
  await ui.press({ key: 'obs-settings' })
  return ui
}

test('settings show while the native observation is still waiting on the router', async ($, on) => {
  const parallel = gate()
  host(on, { parallel: parallel.wait })
  try {
    const ui = await settingsTab($)
    expect((await ui.find({ key: 'setting-work_mode' }))?.text).toContain('Work mode = true')
    await ui.unmount()
  } finally { parallel.open() }
})

test('settings not read yet are not reported as an unreachable router', async ($, on) => {
  const settings = gate()
  host(on, { settings: settings.wait })
  try {
    const ui = await settingsTab($)
    const text = await shown(ui)
    expect(text).toContain('Reading settings from the router')
    expect(text).not.toContain('not reachable')
    await ui.unmount()
  } finally { settings.open() }
})

test('a failed settings read shows the router error', async ($, on) => {
  host(on, { failSettings: 'ledger storage unavailable' })
  const ui = await settingsTab($)
  expect(await shown(ui)).toMatch(/Settings unavailable: .*ledger storage unavailable/)
  await ui.unmount()
})

test('Refresh answers its press while the observation is still waiting', async ($, on) => {
  const held: { parallel?: Promise<void> } = {}
  host(on, held)
  const ui = await settingsTab($)
  const parallel = gate()
  held.parallel = parallel.wait
  try {
    let answered = false
    const press = ui.press({ key: 'detail-refresh' }).then(() => { answered = true })
    await Promise.race([press, new Promise(resolve => setTimeout(resolve, 1500))])
    expect(answered).toBe(true)
  } finally { parallel.open() }
  await ui.unmount()
})
