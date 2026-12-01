import assert from 'node:assert/strict';
import test from 'node:test';
import { routeOutdatedReason } from '../src/utils/routeFreshness.ts';

const valid = { routeReady: true, online: true, noRecentPoll: false, expired: false,
  dataSufficient: true, floodVersion: 'v1', routeFloodVersion: 'v1' };

test('fresh route is invalidated immediately by changed flood data', () => {
  assert.equal(routeOutdatedReason(valid), null);
  assert.match(routeOutdatedReason({ ...valid, floodVersion: 'v2' })!, /đã thay đổi/);
});
test('loss of valid data is visible even for a newly computed route', () => {
  for (const change of [{ online: false }, { noRecentPoll: true }, { expired: true },
    { dataSufficient: false }, { floodVersion: null }]) {
    assert.match(routeOutdatedReason({ ...valid, ...change })!, /không còn đủ mới/);
  }
});
test('idle route has no stale warning and restored matching data clears warning', () => {
  assert.equal(routeOutdatedReason({ ...valid, routeReady: false, online: false }), null);
  assert.equal(routeOutdatedReason(valid), null);
});
