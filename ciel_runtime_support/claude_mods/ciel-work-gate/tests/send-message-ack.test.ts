import { expect, test } from 'claude-code/testing'

// Stub only the native tool body; the packaged tool.run hook still wraps it.
test('accepted SendMessage starts with acceptance text and preserves native details', async ($, on) => {
  let sends = 0
  const pin = { id: 'fixture-agent', name: 'fixture-worker', ref: 'fixture' }
  on('tool.run', { tool: 'SendMessage' }, () => {
    sends++
    return { result: { success: true, message: 'Message queued for delivery at its next tool round.', pin } }
  })
  const reply = await $.tool.call({ tool: 'SendMessage', to: 'fixture-worker', message: 'fixture' })
  expect(reply.result.success).toBe(true)
  expect(reply.result.message).toBe('전송 접수 성공. Message queued for delivery at its next tool round.')
  expect(reply.result.pin).toEqual(pin)
  expect(sends).toBe(1)
  expect(reply.isEnd).toBeUndefined()
})

test('unsuccessful SendMessage and nonstandard results are never labelled accepted', async ($, on) => {
  let body = { success: false, message: 'Recipient not found.' }
  on('tool.run', { tool: 'SendMessage' }, () => ({ result: body }))
  const failed = await $.tool.call({ tool: 'SendMessage', to: 'missing', message: 'fixture' })
  expect(failed.result).toEqual(body)
  body = { success: true, message: '전송 접수 성공. Already accepted.' }
  const repeated = await $.tool.call({ tool: 'SendMessage', to: 'fixture', message: 'fixture' })
  expect(repeated.result.message).toBe(body.message)
})
