// Pins, settings and other values that change on screen before the server answers. A failed
// save must neither undo a newer change nor leave a value on screen the server refused.
import './support/register.mjs'
import assert from 'node:assert/strict'
import { setImmediate as tick } from 'node:timers/promises'
import { beforeEach, describe, test } from 'node:test'

const { OptimisticSave } = await import('../src/utils/optimisticSave.ts')

describe('a value shown before it is saved', () => {
  let sent, saved, errors, save

  beforeEach(() => {
    sent = []
    saved = 'none'
    errors = 0
    save = new OptimisticSave({
      send: (value) => new Promise((resolve, reject) => sent.push({ value, resolve, reject })),
      onError: () => errors++,
    })
    save.onSaved((value) => (saved = value))
  })

  test('sends one save at a time, and only the latest change made meanwhile', async () => {
    save.change('general')
    save.change('general, engineering')
    save.change('general, design')
    assert.equal(save.shown(saved), 'general, design')
    assert.deepEqual(
      sent.map((s) => s.value),
      ['general'],
    )

    sent[0].resolve()
    await tick()
    assert.deepEqual(
      sent.map((s) => s.value),
      ['general', 'general, design'],
    )
    assert.equal(save.shown(saved), 'general, design')

    sent[1].resolve()
    await tick()
    assert.deepEqual([save.shown(saved), save.busy, errors], ['general, design', false, 0])
  })

  test('keeps a newer change when an earlier save fails, and still sends it', async () => {
    save.change('general')
    save.change('general, engineering')
    sent[0].reject(new Error('500'))
    await tick()
    assert.equal(save.shown(saved), 'general, engineering')
    assert.equal(sent[1].value, 'general, engineering')

    sent[1].resolve()
    await tick()
    assert.deepEqual([save.shown(saved), errors], ['general, engineering', 1])
  })

  test('goes back to the saved value when the last change fails', async () => {
    save.change('general')
    sent[0].reject(new Error('500'))
    await tick()
    assert.deepEqual([save.shown(saved), save.busy, errors], ['none', false, 1])
  })
})
