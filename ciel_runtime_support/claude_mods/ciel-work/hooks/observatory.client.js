// Terminal-only Work/SSE dashboard. Runs on Claude Code's drawing thread: no
// Node globals, no `$`, and no nested Client/Raster/Image elements.
const C = {
  cyan: '#4de7ee', blue: '#70a5ff', green: '#62e6a7', yellow: '#ffd166',
  red: '#ff647c', pink: '#ff70a6', violet: '#bda0ff', dim: '#6f879a',
  text: '#dbe8f3', panel: '#101820', selected: '#173241', line: '#2a4354',
}

// The pane's control strip above takes Tab/arrows/Enter and these hotkeys without
// a click; a click here adds ↑↓, PgUp/PgDn, Home/End until Esc.
const FOOTER = 'W/S/G tabs · J/K move · I inspect · V 보기 · P P1 · F focus · R refresh · click: ↑↓ PgUp'

// Terminal cells, not characters: Hangul, Han, kana and full-width forms take two.
// Counting characters let Korean rows run past the column and get cut by the
// terminal (the SSE column on Andy, 2026-11-19).
function wide(code) {
  return (code >= 0x1100 && code <= 0x115f) || (code >= 0x2e80 && code <= 0xa4cf) || (code >= 0xac00 && code <= 0xd7a3)
    || (code >= 0xf900 && code <= 0xfaff) || (code >= 0xfe30 && code <= 0xfe4f) || (code >= 0xff00 && code <= 0xff60)
    || (code >= 0xffe0 && code <= 0xffe6) || (code >= 0x1f300 && code <= 0x1faff) || (code >= 0x20000 && code <= 0x3fffd)
}
function cells(value) {
  let total = 0
  for (const ch of String(value ?? '')) total += wide(ch.codePointAt(0)) ? 2 : 1
  return total
}
// The first part of ``text`` that fits ``width`` cells, and the rest.
function take(value, width) {
  const text = String(value ?? '').replace(/[\x00-\x1f\x7f]/g, ' ')
  let used = 0, end = 0
  for (const ch of text) {
    const size = wide(ch.codePointAt(0)) ? 2 : 1
    if (used + size > width) break
    used += size; end += ch.length
  }
  return [text.slice(0, end), text.slice(end), used]
}
function clip(value, width) {
  if (width <= 0) return ''
  const text = String(value ?? '').replace(/[\x00-\x1f\x7f]/g, ' ')
  if (cells(text) <= width) return text
  return take(text, Math.max(0, width - 1))[0] + '…'
}
function pad(value, width) {
  const text = clip(value, width)
  return text + ' '.repeat(Math.max(0, width - cells(text)))
}
// Two-letter stage marks for the narrow SSE column (user 2026-11-19): IN received,
// AI processing, AN answered, WK work, DN done, WT waiting, RT retrying, FL failed,
// DC discarded.
const STAGE_MARK = { received: 'IN', processing: 'AI', answered: 'AN', work: 'WK', failed: 'FL', quarantined: 'FL',
  waiting: 'WT', retrying: 'RT', discarded: 'DC', processed: 'DN', decided: 'DN' }
function stageMark(value) { return STAGE_MARK[value] || '--' }
// The event text without its "[source · event]" prefix when something follows it.
function receiptText(receipt) {
  const text = String(receipt.summary || '').replace(/[\x00-\x1f\x7f]/g, ' ').trim()
  const rest = text.replace(/^\[[^\]]{0,80}\]\s*/, '')
  return rest || text
}
const VIEW_LABEL = { all: '전체', run: '처리중', wait: '블락·대기', done: '완료' }
const EMPTY_WORK = { all: '등록된 항목 없음', run: '처리 중인 항목 없음', wait: '대기·차단 항목 없음', done: '완료된 항목 없음' }
function bar(done, total, width) {
  const ratio = total > 0 ? Math.max(0, Math.min(1, done / total)) : 0
  const filled = Math.round(width * ratio)
  return '█'.repeat(filled) + '░'.repeat(Math.max(0, width - filled))
}
function stage(receipt) {
  if (receipt.actor) return 'processing'
  if (receipt.delivery && !['pending', 'not_sent'].includes(receipt.delivery)) return 'answered'
  if (receipt.action === 'create' || receipt.action === 'update' || receipt.item_id) return 'work'
  // Only a terminal (quarantined) failure is "failed". A failure the router
  // retries is "retrying"; a wait for main's compaction is "waiting".
  // Discarded by the operator (2026-11-18): not retried, not forwarded.
  if (receipt.failure === 'discarded') return 'discarded'
  if (receipt.failure === 'quarantined' || receipt.stage === 'quarantined') return 'failed'
  if (receipt.failure === 'waiting' || receipt.failure === 'retrying') return receipt.failure
  return receipt.stage || 'received'
}
function stageColor(value) {
  if (value === 'processing') return C.cyan
  if (value === 'answered') return C.green
  if (value === 'work') return C.violet
  if (value === 'failed' || value === 'quarantined') return C.red
  if (value === 'waiting') return C.blue
  return C.yellow
}
function statusColor(value) {
  if (value === 'done') return C.green
  if (value === 'blocked') return C.red
  if (value === 'in_progress') return C.cyan
  return C.dim
}
function statusGlyph(value, waiting) {
  if (value === 'done') return '✓'
  if (value === 'blocked') return '!'
  if (waiting) return '◷'
  if (value === 'in_progress') return '▶'
  return '·'
}
function priorityColor(value) {
  return value === 'P0' || value === 'P1' ? C.red : value === 'P2' ? C.yellow : value === 'P3' ? C.violet : C.dim
}

// Use full circles in a fixed three-cell field so the animation cannot
// look like a clipped icon and does not move the title while it pulses.
const FORK_MARK = ['[●]', '[◉]', '[◎]', '[◉]']
function workStatusMark(node, running, hasChildFork, uncertain, frame) {
  return running ? FORK_MARK[frame] : ' ' + (hasChildFork ? '◉' : uncertain ? '?' : statusGlyph(node.status, node.waiting_on)) + ' '
}
const LIVE_SHADE = ['#12301f', '#17402a', '#1d4f33', '#17402a']
const FRAME_MS = 500

export default function Observatory(props, surface) {
  const { Box, Text } = surface.elements
  const width = Math.max(24, surface.columns || 48)
  const height = Math.max(12, surface.rows || 20)
  // Selection and the P1 filter belong to the plugin (props), so the pane's
  // native control strip and this region's click-focused keys move one cursor.
  // Only the scroll offset is local.
  const state = surface.state || { scroll: 0 }
  const p1 = props.p1 === true
  // The urgent filter keeps P0 (a source emergency) with P1.
  const view = VIEW_LABEL[props.view] ? props.view : 'all'
  const urgent = (props.nodes || []).filter(row => !p1 || row.priority === 'P1' || row.priority === 'P0')
  const classCounts = { run: 0, wait: 0, done: 0, todo: 0 }
  for (const row of urgent) classCounts[row.cls] = (classCounts[row.cls] || 0) + 1
  const workRows = urgent.filter(row => view === 'all' || row.cls === view)
  const forkCount = urgent.filter(row => row.fork).length
  const sideRows = (props.receipts || []).filter(row => !p1 || row.priority === 'P1' || row.priority === 'P0')
  const rows = props.tab === 'side' ? sideRows : workRows
  // The item list animates itself: while a Work fork is running now, this
  // instance's frame clock advances a four-frame beat and redraws the module.
  // With nothing running the clock costs no redraw at all, and no host timer
  // invalidates the whole session for it. `live` stays on a box owned by this
  // instance's state so two panes never share a clock or a frame.
  const hasLive = workRows.some(row => row.fork === true)
  const local = surface.state || { scroll: 0, beat: 0, live: { on: hasLive }, armed: false }
  if (local.live) local.live.on = hasLive
  if (!local.armed && typeof surface.every === 'function') {
    const liveRef = local.live || { on: hasLive }
    const next = { scroll: Number(local.scroll) || 0, beat: Number(local.beat) || 0, live: liveRef, armed: true }
    surface.setState(next)
    surface.every(FRAME_MS, () => {
      if (!liveRef.on) return
      const cur = surface.state || next
      surface.setState({ scroll: Number(cur.scroll) || 0, beat: ((Number(cur.beat) || 0) + 1) % 480, live: liveRef, armed: true })
    })
  }
  const frame = (Number(local.beat) || 0) % LIVE_SHADE.length
  const selected = Math.max(0, Math.min(Number(props.selected) || 0, Math.max(0, rows.length - 1)))
  const visible = Math.max(3, height - (props.tab === 'side' ? 13 : 12))
  const scroll = Math.max(0, Math.min(selected, Math.max(state.scroll || 0, selected - visible + 1)))
  const keepState = top => ({ scroll: top, beat: Number(local.beat) || 0, live: local.live || { on: hasLive }, armed: local.armed === true })
  const setSelection = next => {
    const index = Math.max(0, Math.min(next, Math.max(0, rows.length - 1)))
    let top = scroll
    if (index < top) top = index
    if (index >= top + visible) top = index - visible + 1
    surface.setState(keepState(top))
    surface.post({ action: 'select', index })
  }
  surface.onKey(event => {
    if (event.key === 'up' || event.key === 'k') setSelection(selected - 1)
    else if (event.key === 'down' || event.key === 'j') setSelection(selected + 1)
    else if (event.key === 'pageup') setSelection(selected - 8)
    else if (event.key === 'pagedown') setSelection(selected + 8)
    else if (event.key === 'home') setSelection(0)
    else if (event.key === 'end') setSelection(rows.length - 1)
    else if (event.key === 'p') { surface.setState(keepState(0)); surface.post({ action: 'p1' }) }
    else if (event.key === 'v') { surface.setState(keepState(0)); surface.post({ action: 'view' }) }
    else if (event.key === 'w') surface.post({ action: 'tab', tab: 'work' })
    else if (event.key === 's') surface.post({ action: 'tab', tab: 'side' })
    else if (event.key === 'g') surface.post({ action: 'tab', tab: 'settings' })
    else if (event.key === 'r') surface.post({ action: 'refresh' })
    else if (event.key === 'f' && props.tab === 'work' && rows[selected])
      surface.post({ action: 'focus', id: rows[selected].id })
    else if ((event.key === 'return' || event.key === 'i') && rows[selected])
      surface.post({ action: props.tab === 'work' ? 'work' : 'receipt', id: rows[selected].id })
  })

  const hitRows = new Map()
  surface.onPointer(event => {
    if (event.type !== 'down' || event.button !== 'left') return
    // Header hit targets keep the graphical surface mouse-navigable without
    // adding plain Buttons around it (which would recreate the old list UI).
    if (event.y === 0) {
      if (event.x < Math.floor(width / 3)) surface.post({ action: 'tab', tab: 'work' })
      else if (event.x < Math.floor(width * 2 / 3)) surface.post({ action: 'tab', tab: 'side' })
      else surface.post({ action: 'tab', tab: 'settings' })
      return
    }
    const hit = hitRows.get(event.y)
    if (hit && event.x >= hit.left && event.x < hit.right) setSelection(hit.index)
  })

  const line = (key, value, color = C.text, extra = {}) => Text({ key, wrap: 'truncate-end', color, ...extra,
    children: clip(value, width) })
  const boxLine = (key, children, extra = {}) => Box({ key, height: 1, overflow: 'hidden', flexShrink: 0,
    flexDirection: 'row', ...extra, children })
  const children = []
  // An ASCII-space run can become a non-advancing ANSI erase (ECH). In the
  // real dock, consecutive erase rows left old labels on screen. Printable
  // blank cells advance the terminal cursor and overwrite the vacated cells.
  const blankWorkSlot = (listWidth, label = '') => Text({ color: C.dim,
    children: pad(label, listWidth).replace(/ +$/, spaces => '\u00a0'.repeat(spaces.length)) })
  // Keep the same painted slot when a row leaves the filter.
  const workSlot = (key, listWidth, spans, backgroundColor = C.panel) =>
    boxLine(key, spans, { width: listWidth, backgroundColor })

  // Mockup-faithful status header: Work progress and parallel lanes.
  children.push(boxLine('top-labels', [
    Text({ color: props.tab === 'work' ? C.cyan : C.dim, weight: props.tab === 'work' ? 'bold' : undefined,
      children: clip('WORK / BOARD v' + (props.version ?? '?'), Math.max(12, Math.floor(width / 2))) }),
    Text({ color: props.tab === 'side' ? C.cyan : C.dim, weight: props.tab === 'side' ? 'bold' : undefined,
      children: clip('SSE FLOW ' + (props.receipts?.length || 0), 14) }),
    Text({ color: C.dim, children: 'SETTINGS' }),
  ], { justifyContent: 'space-between' }))
  children.push(line('goal', props.active || 'No active goal', C.text, { weight: 'bold' }))
  const progressLabel = ' 보드 ' + (props.done || 0) + '/' + (props.total || 0)
  const progressWidth = Math.max(0, width - cells(progressLabel))
  children.push(boxLine('progress', [
    Text({ color: C.cyan, children: bar(props.done || 0, props.total || 0, progressWidth) }),
    Text({ color: C.text, children: progressLabel }),
  ]))
  // FORKS counts only Work forks a fresh native agent-list observation shows
  // running. DEVICE is lease slots across every session on this machine (it
  // includes reservations, waits and stale leases). Main is never a fork.
  const max = Math.max(1, props.parallel?.max || 1)
  const active = Math.max(0, props.parallel?.active || 0)
  const forks = Math.max(0, props.parallel?.forks || 0)
  const forkText = props.parallel?.evidence === false ? 'FORKS ? ' : 'FORKS ' + forks + ' running '
  const uncertain = Math.max(0, props.parallel?.uncertain || 0)
  children.push(boxLine('lanes', [
    Text({ color: forks > 0 ? C.green : C.blue, weight: forks > 0 ? 'bold' : undefined, children: forkText }),
    ...(uncertain ? [Text({ color: C.red, children: '(?' + uncertain + ') ' })] : []),
    Text({ color: C.dim, children: '· DEVICE ' + active + '/' + max + ' slots · REVIEW ' + (props.parallel?.reviews?.length || 0) + ' · SIDE ' + (props.parallel?.side || 0) }),
  ]))
  // Always show all six priority lanes P0–P5 with confirmed running items so every
  // tier's live status is immediately readable at a glance.
  const laneRows = Array.isArray(props.parallel?.lanes) ? props.parallel.lanes : []
  if (laneRows.length) {
    const laneParts = laneRows.map(l => {
      const cap = l.priority === 'P0' ? (l.confirmed ? '●' + l.confirmed : '0')
        : l.confirmed > 0 ? '●' + l.confirmed + '/' + (l.limit ?? '?')
        : l.uncertain > 0 ? '?' + l.uncertain + '/' + (l.limit ?? '?')
        : l.active + '/' + (l.limit ?? '?')
      const items = l.items?.length ? '[' + l.items.slice(0, 2).join(',') + ']' : ''
      const color = l.confirmed > 0 ? C.green : l.uncertain > 0 ? C.red : l.attention ? C.yellow : C.dim
      return { key: 'lane-' + l.priority, text: l.priority + ' ' + cap + items + ' ', color, bold: l.confirmed > 0 || l.priority === 'P0' && l.active > 0 }
    })
    children.push(boxLine('priority-lanes', laneParts.map(p => Text({ key: p.key, color: p.color, weight: p.bold ? 'bold' : undefined, children: p.text }))))
  }
  // Per priority use/limit and the first priority that needs attention (the
  // router's diagnosis, the same rows web, REST and ctl show; Stage 3).
  const dispatch = props.parallel?.dispatch
  if (dispatch?.line) children.push(line('dispatch', clip('  ⚙ ' + dispatch.line, width),
    dispatch.attention ? C.yellow : C.dim))
  // A Work fork could not start (workspace preparation, last hour): the
  // router's own text, the same one web, REST and ctl show.
  const failure = props.parallel?.failure
  if (failure) {
    const at = typeof failure.at === 'number' ? new Date(failure.at * 1000).toISOString().slice(11, 19) + 'Z' : '?'
    children.push(line('fork-failure', '  History ' + at + ' ' + (failure.count > 1 ? '×' + failure.count + ' ' : '')
      + failure.message, C.dim))
  }
  const reviews = props.parallel?.reviews || []
  for (const [index, review] of reviews.slice(0, 2).entries())
    children.push(line('review-' + index, '  ◆ ' + [review.status, review.priority, review.item, review.title].filter(Boolean).join(' · '), C.yellow))
  if (reviews.length > 2)
    children.push(line('review-more', '  ◆ +' + (reviews.length - 2) + ' more · /work-mode parallel', C.yellow))
  const confirmedList = Array.isArray(props.parallel?.confirmed) ? props.parallel.confirmed : []
  const maxForkLines = Math.max(3, Math.min(8, height - 16))
  for (const [index, fork] of confirmedList.slice(0, maxForkLines).entries()) {
    const age = typeof fork.seen === 'number' ? Math.max(0, Math.round(Date.now() / 1000 - fork.seen)) + 's ago' : ''
    children.push(line('fork-' + index, clip('  ▸ ' + [fork.priority, fork.item, fork.title, fork.agent, fork.status, age]
      .filter(Boolean).join(' · '), width), C.green))
  }
  if (confirmedList.length > maxForkLines)
    children.push(line('fork-more', '  ▸ +' + (confirmedList.length - maxForkLines) + ' more confirmed forks', C.green))
  children.push(line('rule', '─'.repeat(width), C.line))

  const headerLines = children.length
  // At the requested 90-column dock, match the reviewed overview: Work tree
  // and SSE flow are visible together. The active tab only chooses which side
  // owns ↑↓/Enter and the shared inspector; it never hides the other half.
  if (width >= 48) {
    const workWidth = Math.floor(width * .58)
    const sideWidth = width - workWidth - 1
    const bodyRows = Math.max(5, height - headerLines - 6)
    const workChildren = [Box({ key: 'work-head', height: 1, overflow: 'hidden', flexDirection: 'row', children: [
      Text({ color: C.cyan, weight: 'bold', children: 'WORK ' + workRows.length + ' ' }),
      Text({ color: C.yellow, weight: 'bold', children: '[' + VIEW_LABEL[view] + '] ' }),
      Text({ color: C.green, children: '●실행 ' + Math.max(forkCount, forks) + ' ' }),
      Text({ color: C.cyan, children: '▶' + classCounts.run + ' ' }),
      Text({ color: C.red, children: '!' + classCounts.wait + ' ' }),
      Text({ color: C.dim, children: '✓' + classCounts.done }),
    ] })]
    const workPage = workRows.slice(scroll, scroll + bodyRows)
    for (let offset = 0; offset < bodyRows; offset++) {
      const key = 'wide-work-' + offset
      const node = workPage[offset]
      if (!node) {
        workChildren.push(workSlot(key, workWidth, [blankWorkSlot(workWidth, !offset && !workRows.length ? EMPTY_WORK[view] : '')]))
        continue
      }
      const index = scroll + offset
      if (props.tab === 'work') hitRows.set(headerLines + 1 + offset, {index, left: 0, right: workWidth})
      const selectedRow = props.tab === 'work' && index === selected
      const indent = '  '.repeat(Math.min(3, node.depth || 0))
      // An item a Work fork is running now (or an ancestor goal whose child runs in a fork).
      const running = node.fork === true
      const hasChildFork = !running && Number(node.forkChildren) > 0
      const uncertainRow = !running && !hasChildFork && node.forkGroup === 'uncertain'
      const glyph = workStatusMark(node, running, hasChildFork, uncertainRow, frame)
      const left = (selectedRow ? '▸ ' : '  ') + indent + glyph + ' '
      const priority = node.priority || ''
      const count = node.total ? node.done + '/' + node.total : ''
      const tag = running ? ' ●포크실행' : hasChildFork ? ' ●포크×' + node.forkChildren : uncertainRow ? ' ?미확인' : ''
      const room = Math.max(4, workWidth - cells(left) - (priority ? 4 : 0) - cells(count) - cells(tag) - 1)
      workChildren.push(workSlot(key, workWidth, [
          Text({ color: running || hasChildFork ? C.green : uncertainRow ? C.red : statusColor(node.status), weight: running || hasChildFork ? 'bold' : undefined, children: left }),
          ...(priority ? [Text({ color: priorityColor(priority), weight: 'bold', children: priority + ' ' })] : []),
          Text({ color: running ? C.green : selectedRow ? C.cyan : C.text, weight: running ? 'bold' : undefined,
            children: pad(node.title, room) }),
          ...(tag ? [Text({ color: uncertainRow ? C.red : C.green, weight: 'bold', children: tag })] : []),
          Text({ color: C.dim, children: count }),
        ], selectedRow ? C.selected : running ? LIVE_SHADE[frame] : hasChildFork ? '#0f241b' : C.panel))
    }

    const counts = { received: 0, processing: 0, answered: 0, work: 0, failed: 0 }
    for (const receipt of sideRows) counts[stage(receipt)] = (counts[stage(receipt)] || 0) + 1
    // The bordered column draws inside its border and left padding. Text wraps by
    // default, so a row clipped to the outer width wrapped and pushed later rows out
    // (real console, 51-cell dock: summaries and "No active side fork" vanished).
    const inner = Math.max(0, sideWidth - 2)
    const innerRows = Math.max(3, bodyRows - 1)
    // Rows are keyed by position and padded to the full width on a solid background.
    // Content-keyed rows (actor or receipt ids) left a retired row's cells painted in
    // Claude Code 2.1.310 when a fork ended (real console, owned probe).
    const specs = [
      { value: 'SSE FLOW ' + sideRows.length, color: C.cyan, weight: 'bold' },
      { value: 'IN ' + counts.received + ' AI ' + counts.processing + ' AN ' + counts.answered + ' WK ' + counts.work
        + (counts.failed ? ' FL ' + counts.failed : ''), color: C.dim },
      { value: 'IN recv AI proc AN answer WK work', color: C.dim },
      { value: 'DN done WT wait RT retry FL fail', color: C.dim },
    ]
    const activeActors = (props.actors || []).slice(0, 3)
    const actor = activeActors[0]
    // Fixed actor slots keep the first receipt on the same terminal row before,
    // during and after a fork. The header reports the full active count; the full
    // width SSE tab lists up to three actors.
    specs.push({ value: activeActors.length ? 'ACTIVE SSE FORKS ' + activeActors.length : 'No active side fork',
      color: activeActors.length ? C.pink : C.dim, weight: activeActors.length ? 'bold' : undefined })
    specs.push({ value: actor ? '▶ fork ' + actor.id : ' ', color: C.cyan })
    // Two lines per receipt, so the text is read whole instead of cut at the
    // column: priority and stage mark, then the event text and its continuation.
    for (const [index, receipt] of sideRows.entries()) {
      if (specs.length >= innerRows - 1) break
      const selectedRow = props.tab === 'side' && index === selected
      const head = (selectedRow ? '▸' : ' ') + (receipt.priority || '--') + ' ' + stageMark(stage(receipt)) + ' '
      const [first, rest] = take(receiptText(receipt), Math.max(4, inner - cells(head)))
      const background = selectedRow ? C.selected : undefined
      if (props.tab === 'side') hitRows.set(headerLines + 1 + specs.length, {index, left: workWidth, right: width})
      specs.push({ value: head + first, color: stageColor(stage(receipt)), background })
      // The second line only when the text continues: no blank rows between receipts.
      if (rest.trim()) {
        if (props.tab === 'side' && specs.length < innerRows) hitRows.set(headerLines + 1 + specs.length, {index, left: workWidth, right: width})
        specs.push({ value: '     ' + clip(rest, Math.max(4, inner - 5)), color: C.dim, background })
      }
    }
    while (specs.length < innerRows) specs.push({ value: ' ', color: C.dim })
    const sideChildren = specs.slice(0, innerRows).map((spec, index) => Box({ key: 'side-row-' + index, height: 1,
      flexShrink: 0, overflow: 'hidden', backgroundColor: spec.background || C.panel, children: [Text({ wrap: 'truncate-end',
        color: spec.color, weight: spec.weight, children: pad(spec.value, inner) })] }))
    children.push(Box({ key: 'wide-body', height: bodyRows + 1, overflow: 'hidden', flexDirection: 'row', children: [
      Box({ key: 'wide-work', width: workWidth, height: bodyRows + 1, overflow: 'hidden',
        flexDirection: 'column', children: workChildren }),
      Box({ key: 'wide-side', width: sideWidth + 1, height: bodyRows + 1, overflow: 'hidden', backgroundColor: C.panel,
        borderStyle: 'single', borderColor: C.line, paddingLeft: 1, flexDirection: 'column', children: sideChildren }),
    ] }))
    const chosen = props.tab === 'side' ? sideRows[selected] : workRows[selected]
    children.push(line('wide-inspector-rule', '─ INSPECTOR ' + (props.tab === 'side' ? 'SSE ' : 'WORK ')
      + clip(chosen?.id || 'none', 12) + ' ' + '─'.repeat(width), C.line))
    if (chosen) children.push(line('wide-inspector-title', chosen.title || chosen.summary || '', C.text, { weight: 'bold' }))
    if (chosen) children.push(line('wide-inspector-meta', props.tab === 'side'
      ? stage(chosen) + (chosen.actor ? ' · fork ' + chosen.actor : '') + (chosen.item_id ? ' → ' + chosen.item_id : '')
        + (chosen.bounded ? ' · thread bounded: ' + chosen.bounded + ' older replies left out' : '')
      : (chosen.priority || '--') + ' · '
        + (chosen.fork ? '●실행중(포크 ' + (chosen.forkPriority || chosen.priority || '') + (chosen.forkAgent ? ' ' + chosen.forkAgent : '') + ') · '
          : Number(chosen.forkChildren) > 0 ? '◉하위포크 ' + chosen.forkChildren + '개(' + (chosen.forkItems || []).join(',') + ') · '
          : chosen.forkGroup ? '리스(' + chosen.forkGroup + ') · ' : '')
        + chosen.status
        + (chosen.waiting_on ? ' · waiting ' + chosen.waiting_on : ''),
      props.tab === 'side' ? stageColor(stage(chosen)) : chosen.fork || Number(chosen.forkChildren) > 0 ? C.green : statusColor(chosen.status)))
    children.push(line('footer', FOOTER, C.dim))
    return Box({ flexDirection: 'column', backgroundColor: C.panel, children })
  }

  if (props.tab === 'side') {
    const counts = { received: 0, processing: 0, answered: 0, work: 0, failed: 0 }
    for (const row of sideRows) counts[stage(row)] = (counts[stage(row)] || 0) + 1
    children.push(boxLine('side-head', [
      Text({ color: C.cyan, weight: 'bold', children: 'SSE FLOW ' + sideRows.length }),
      Text({ color: p1 ? C.red : C.dim, children: p1 ? ' P1 ONLY' : ' ALL · P P1' }),
    ], { justifyContent: 'space-between' }))
    children.push(boxLine('stage-counts', [
      Text({ color: C.yellow, children: 'IN ' + counts.received + '  ' }),
      Text({ color: C.cyan, children: 'SIDE AI ' + counts.processing + '  ' }),
      Text({ color: C.green, children: 'ANSWER ' + counts.answered + '  ' }),
      Text({ color: C.violet, children: 'WORK ' + counts.work }),
    ]))
    const actors = (props.actors || []).slice(0, 3)
    if (actors.length) {
      children.push(line('fork-title', 'ACTIVE FORKED SSE SESSIONS', C.pink, { weight: 'bold' }))
      for (const actor of actors) children.push(line('actor-' + actor.id,
        '▶ ' + clip(actor.id, 10) + ' · native fork (main context) · ' + clip(actor.receipt, 12), C.cyan))
    } else children.push(line('no-fork', 'No active side fork', C.dim))
    const visible = Math.max(3, height - 13 - actors.length - (sideRows[selected]?.bounded ? 1 : 0))
    const page = sideRows.slice(scroll, scroll + visible)
    children.push(line('receipt-head', 'RECEIPTS · ↑↓ MOVE · ENTER INSPECT', C.dim))
    const rowStart = children.length
    for (const [offset, receipt] of page.entries()) {
      const index = scroll + offset
      const selectedRow = index === selected
      hitRows.set(rowStart + offset, {index, left: 0, right: width})
      const value = (selectedRow ? '▸ ' : '  ') + pad(receipt.priority || '--', 3) + ' '
        + pad(stage(receipt), 10) + ' ' + clip(receipt.summary, Math.max(0, width - 19))
      children.push(boxLine('receipt-' + receipt.id, [Text({ color: stageColor(stage(receipt)), children: clip(value, width) })],
        selectedRow ? { backgroundColor: C.selected } : {}))
    }
    const receipt = sideRows[selected]
    if (receipt) {
      children.push(line('inspect-rule', '─ INSPECTOR ' + clip(receipt.id, 12) + ' ' + '─'.repeat(width), C.line))
      children.push(line('inspect-summary', receipt.summary, C.text))
      children.push(line('inspect-meta', (receipt.actor ? 'fork ' + receipt.actor : stage(receipt))
        + (receipt.action ? ' · ' + receipt.action : '') + (receipt.item_id ? ' → ' + receipt.item_id : ''), stageColor(stage(receipt))))
      if (receipt.bounded) children.push(line('inspect-bounded', 'Source thread bounded: ' + receipt.bounded
        + ' older replies left out', C.yellow))
    }
  } else {
    children.push(boxLine('work-head', [
      Text({ color: C.cyan, weight: 'bold', children: 'WORK ' + workRows.length + ' [' + VIEW_LABEL[view] + '] ●' + forkCount }),
      Text({ color: p1 ? C.red : C.dim, children: p1 ? ' P1 ONLY' : ' ALL · P P1' }),
    ], { justifyContent: 'space-between' }))
    const visible = Math.max(3, height - headerLines - 6)
    const page = workRows.slice(scroll, scroll + visible)
    const rowStart = children.length
    for (let offset = 0; offset < visible; offset++) {
      const key = 'narrow-work-' + offset
      const node = page[offset]
      if (!node) {
        children.push(workSlot(key, width, [blankWorkSlot(width, !offset && !workRows.length ? EMPTY_WORK[view] : '')]))
        continue
      }
      const index = scroll + offset
      const selectedRow = index === selected
      hitRows.set(rowStart + offset, {index, left: 0, right: width})
      const indent = '  '.repeat(Math.min(4, node.depth || 0))
      const running = node.fork === true
      const hasChildFork = !running && Number(node.forkChildren) > 0
      const uncertainRow = !running && !hasChildFork && node.forkGroup === 'uncertain'
      const glyph = workStatusMark(node, running, hasChildFork, uncertainRow, frame)
      const left = (selectedRow ? '▸ ' : '  ') + indent + glyph + ' '
      const priority = node.priority || ''
      const tag = running ? ' 포크' : hasChildFork ? ' 포크×' + node.forkChildren : uncertainRow ? ' ?미확인' : ''
      const count = node.total ? ' ' + node.done + '/' + node.total : ''
      const room = Math.max(3, width - cells(left) - (priority ? 4 : 0) - cells(tag) - Math.min(7, cells(count)))
      children.push(workSlot(key, width, [
        Text({ color: running || hasChildFork ? C.green : uncertainRow ? C.red : statusColor(node.status), children: left }),
        ...(priority ? [Text({ color: priorityColor(priority), weight: 'bold', children: priority + ' ' })] : []),
        Text({ color: running ? C.green : selectedRow ? C.cyan : C.text, weight: running ? 'bold' : undefined, children: pad(node.title, room) }),
        ...(tag ? [Text({ color: uncertainRow ? C.red : C.green, weight: 'bold', children: tag })] : []),
        Text({ color: C.dim, children: clip(count, 7) }),
      ], selectedRow ? C.selected : running ? LIVE_SHADE[frame] : C.panel))
    }
    const node = workRows[selected]
    if (node) {
      children.push(line('inspect-rule', '─ INSPECTOR WORK ' + clip(node.id, 10) + ' ' + '─'.repeat(width), C.line))
      children.push(boxLine('inspect-tags', [
        Text({ color: priorityColor(node.priority), children: (node.priority || '--') + '  ' }),
        Text({ color: node.fork || Number(node.forkChildren) > 0 ? C.green : statusColor(node.status),
          children: (node.fork ? '●포크실행 · ' : Number(node.forkChildren) > 0 ? '◉하위포크×' + node.forkChildren + ' · ' : '')
            + node.status + (node.waiting_on ? ' · waiting' : '') }),
      ]))
      children.push(line('inspect-title', node.title, C.text, { weight: 'bold' }))
      if (node.waiting_on) children.push(line('inspect-wait', 'waiting: ' + node.waiting_on, C.yellow))
    }
  }
  children.push(line('footer', FOOTER, C.dim))
  return Box({ flexDirection: 'column', backgroundColor: C.panel, children })
}
