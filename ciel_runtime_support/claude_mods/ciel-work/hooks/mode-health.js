// Local host observations survive disconnected MCP. This never writes the board.
let tail = Promise.resolve()
let sequence = 0
const histories = new Map()
const SNAPSHOT = new Set(['snapshot-ok','disabled','router-timeout','router-disconnected',
  'router-auth','router-call','router-error','snapshot-parse','snapshot-paged','snapshot-schema','unknown'])
export function reportModeHealth($, identity, stage, snapshot, durationMs, current = async () => true, establishNonce = null) {
  const ticket = ++sequence
  const observed = Date.now()/1000
  const run = async () => {
    let temporary = null
    try {
      if (!await current()) return
      const root = await $.env.get('CIEL_RUNTIME_WORKSPACE_STATE_DIR')
      const pid = Number(await $.env.get('CIEL_RUNTIME_WORK_LAUNCHER_PID'))
      if (!root || !Number.isSafeInteger(pid) || pid <= 0) return
      const nonce = await $.env.get('CIEL_WORK_HOST_PROCESS_NONCE') || await establishNonce?.()
      if (!/^[0-9a-f]{32}$/.test(nonce || '')) return
      const key = identity + ':' + nonce
      const prior = stage === 'loaded' ? {} : histories.get(key) || {}
      const row = {...prior, schema:1, session_id:identity, launcher_pid:pid, process_nonce:nonce,
        stage, observed_at:observed,
        duration_ms:Number.isFinite(durationMs) ? Math.max(0, Math.round(durationMs)) : null}
      if (SNAPSHOT.has(stage)) {
        row.snapshot_stage = stage; row.snapshot_at = observed
        if (stage === 'snapshot-ok' || stage === 'disabled') {
          row.snapshot_version = Number.isInteger(snapshot?.version) ? snapshot.version : null
          row.last_snapshot_success_at = observed
        } else { row.last_failure_stage = stage; row.last_failure_at = observed }
      }
      if (stage.startsWith('pane-')) { row.pane_stage = stage; row.pane_at = observed }
      if (stage.startsWith('pane-') && stage !== 'pane-opened') { row.last_failure_stage = stage; row.last_failure_at = observed }
      if (stage === 'loaded') row.loaded_at = observed
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(identity)))
      const name = [...hash].map(value => value.toString(16).padStart(2, '0')).join('')
      const target = root.replace(/\\/g, '/') + '/work-mode-health/' + name + '.json'
      const random = crypto.getRandomValues(new Uint32Array(2)).join('-')
      const temp = target + '.' + nonce + '.' + ticket + '.' + random + '.tmp'
      if (!await current()) return
      temporary = temp
      await $.fs.write(temp, JSON.stringify(row))
      if (!await current()) return
      await $.fs.rename(temp, target)
      temporary = null
      histories.set(key, row)
      // Only this module's most recent conversation/process history is needed.
      for (const old of histories.keys()) if (old !== key) histories.delete(old)
    } catch { /* Observation failure never grants execution or blocks Work. */ }
    finally { if (temporary) { try { await $.fs.remove(temporary) } catch {} } }
  }
  const result = tail.then(run, run)
  tail = result.catch(() => {})
  return result
}
