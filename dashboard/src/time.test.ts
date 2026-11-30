import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fmtDuration, monthGrid, monthRange, quietWindows, shiftMonth } from './time.ts'

const at = (day: number, h: number, m = 0) => new Date(2026, 10, day, h, m).getTime() / 1000

test('overnight quiet hours inside a noon-to-noon range', () => {
  assert.deepEqual(quietWindows(at(10, 12), at(11, 12), '22:00', '07:00'), [[at(10, 22), at(11, 7)]])
})

test('overnight quiet hours split across one calendar day', () => {
  assert.deepEqual(quietWindows(at(10, 0), at(11, 0), '22:00', '07:00'), [
    [at(10, 0), at(10, 7)],
    [at(10, 22), at(11, 0)],
  ])
})

test('same-day window, and equal times turn the schedule off', () => {
  assert.deepEqual(quietWindows(at(10, 0), at(11, 0), '13:00', '15:30'), [[at(10, 13), at(10, 15, 30)]])
  assert.deepEqual(quietWindows(at(10, 0), at(11, 0), '22:00', '22:00'), [])
})

test('durations', () => {
  assert.equal(fmtDuration(42), '42 s')
  assert.equal(fmtDuration(59.6), '1 min')
  assert.equal(fmtDuration(125), '2 min 5 s')
  assert.equal(fmtDuration(3720), '1 h 2 min')
})

test('month grid starts on Monday', () => {
  // 1 Nov 2026 is a Sunday: six blanks, then 30 days
  const grid = monthGrid('2026-11')
  assert.equal(grid.indexOf('2026-11-01'), 6)
  assert.equal(grid.at(-1), '2026-11-30')
  assert.equal(grid.length, 36)
  assert.deepEqual(monthRange('2026-02'), ['2026-02-01', '2026-02-28'])
  assert.equal(shiftMonth('2026-01', -1), '2025-12')
})
