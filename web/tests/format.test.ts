import assert from 'node:assert/strict'
import { test } from 'node:test'
import { eventName } from '../src/lib/format.ts'

test('an event is named the way people say it', () => {
  assert.equal(eventName('Demo League - Spring 2026'), 'Demo League Spring 2026')
  assert.equal(eventName('Demo - Demo Cup 2026'), 'Demo Cup 2026')
  assert.equal(eventName('Demo - Demolition Cup 2026'), 'Demo Demolition Cup 2026')
  assert.equal(eventName('Demo Cup'), 'Demo Cup')
})
