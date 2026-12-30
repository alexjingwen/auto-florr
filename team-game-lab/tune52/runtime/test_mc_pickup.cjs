'use strict';
const assert = require('node:assert/strict');
const {Vec3} = require('vec3');
const build = require('./mc_interactions');

async function attempt(pickedUp, name='oak_log') {
  const at = new Vec3(2, 0, 0);
  const items = [];
  let digs = 0, paths = 0;
  const drop = {name: 'item', position: at, getDroppedItem: () => ({name})};
  const bot = {
    registry: {}, health: 1, entity: {position: new Vec3(0, 0, 0)},
    inventory: {items: () => items}, heldItem: null,
    blockAt: () => ({name: digs ? 'air' : name}),
    canDigBlock: () => true, canSeeBlock: () => true,
    async dig() { ++digs; },
    waitForTicks: async () => {},
    nearestEntity: match => match(drop) ? drop : null,
    pathfinder: {
      setGoal() {},
      async goto(goal) {
        ++paths;
        assert.equal(goal.entity, drop);
        if (pickedUp) items.push({name, count: 1});
        throw Error('path ended');
      }
    },
    clearControlStates() {}
  };
  const detail = await build(bot).perform({kind: 'gather', name, at});
  assert.equal(digs, 1);
  assert.equal(paths, 1);
  assert.equal(detail, pickedUp ? (name === 'oak_log' ? 'wood collected' : 'block changed, same item gained') : 'block changed, pickup unconfirmed: path ended');
}

(async () => {
  await attempt(false);
  await attempt(true);
  await attempt(true, 'bamboo');
  console.log('OK broken block and pickup verified separately');
})().catch(e => { console.error(e); process.exitCode = 1; });
