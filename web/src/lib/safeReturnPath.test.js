import test from 'node:test'
import assert from 'node:assert/strict'
import { safeReturnPath } from './safeReturnPath.js'

test('keeps the paths the app itself uses', () => {
  for (const p of ['/qa-reports', '/qa-runs/7', '/session-plans/3?tab=a#b', '/']) assert.equal(safeReturnPath(p), p)
})

test('anything that is not a path on this site is ignored', () => {
  for (const p of [null, undefined, '', 5, 'qa-runs', 'https://example.com', '//example.com', '/\\example.com',
    '/\t/example.com', '/\n/example.com', 'javascript:void(0)', ' /qa-runs']) assert.equal(safeReturnPath(p), null)
})

test('a very long path is shortened', () => assert.equal(safeReturnPath('/' + 'a'.repeat(5000)).length, 2000))
