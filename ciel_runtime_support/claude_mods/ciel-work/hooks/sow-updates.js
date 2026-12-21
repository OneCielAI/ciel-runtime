import { T } from './texts.generated.js'

// One last-delivered revision per exact lease/generation/native-agent binding.
// Module lifetime only: after reload send the current reference once, so a change
// made while the host was offline cannot silently become the fork's baseline.
const delivered = new Map()
const inFlight = new Set()
const keyOf = lease => JSON.stringify([lease.scope || '', lease.id || lease.lease_id,
  lease.generation ?? null, lease.host_id])
const revisionOf = lease => typeof lease.item_sow_revision === 'string' ? lease.item_sow_revision : null

export function seedSowUpdate(lease) {
  const revision = revisionOf(lease)
  if (lease.host_id && revision !== null) delivered.set(keyOf(lease), revision)
}

export function pendingSowUpdates(leases, agents, owns) {
  const open = leases.filter(lease => lease.state === 'running' && lease.host_id && owns(lease))
  const live = new Set(open.map(keyOf))
  for (const key of delivered.keys()) if (!live.has(key)) delivered.delete(key)
  const updates = []
  for (const lease of open) {
    const native = agents.find(row => row.id === lease.host_id)
    // Do not wake parked/ended/unknown workers merely to deliver an advisory.
    if (!native || !['pending', 'running'].includes(native.status)) continue
    const revision = revisionOf(lease)
    if (revision === null) continue // Older/offline router: unknown, not removal.
    const key = keyOf(lease)
    if (delivered.get(key) === revision || inFlight.has(key)) continue
    // A newly observed fork with no SOW has no reference to resynchronize.
    if (!delivered.has(key) && !lease.item_sow) { delivered.set(key, revision); continue }
    inFlight.add(key)
    updates.push({ key, revision, agentId:lease.host_id,
      text:T('mod_fork_sow_changed', { item:lease.item_id, lease:lease.id,
        reference:JSON.stringify(lease.item_sow || null), revision,
        addendum:JSON.stringify(lease.sow_addendum || null) }) })
  }
  return updates
}

export function settleSowUpdate(update, isDelivered) {
  inFlight.delete(update.key)
  if (isDelivered) delivered.set(update.key, update.revision)
}

export function resetSowUpdates() {
  delivered.clear()
  inFlight.clear()
}
