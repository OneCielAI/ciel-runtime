import { expect, test } from 'claude-code/testing'

test('Work worker compaction restores advisory role and submitted-stop guidance without blocking', async ($, on) => {
  on('agent.list', () => ({ value:[{ id:'worker', type:'fork', status:'running', spawnedBy:'ciel-work' }] }))
  let instructions = ''
  on('session.compact', (_, e) => {
    instructions = e.instructions || ''
    return { messages:[{ role:'user', text:'Summary forgot worker role', toolUses:[] }] }
  })
  const result = await $.session.compact({ agentId:'worker', trigger:'auto', messages:[{ role:'user', text:'Original Work assignment n7', toolUses:[] }] })
  expect(instructions).toContain('NOT main')
  expect(result.messages[result.messages.length - 1].text).toContain('slot_released=true')
  expect(result.messages[result.messages.length - 1].text).toContain('external SSE messages')
  expect(result.skip).toBeUndefined()
})
