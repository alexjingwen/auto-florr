'use strict';
// 不依赖 Mineflayer 安装，真实执行桥接命令分发和切片计时，模拟机器人及 stdin/stdout。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');

class Vec3 {
  constructor(x, y, z) { Object.assign(this, { x, y, z }); }
  offset(x, y, z) { return new Vec3(this.x + x, this.y + y, this.z + z); }
  clone() { return this.offset(0, 0, 0); }
  distanceTo(v) { return Math.hypot(this.x - v.x, this.y - v.y, this.z - v.z); }
  floored() { return this; }
  equals(v) { return this.x === v.x && this.y === v.y && this.z === v.z; }
}

const logs = [], keys = {}, replies = [];
const block = { position: new Vec3(1, 64, -2), name: 'oak_log', face: 1 };
const bot = Object.assign(new EventEmitter(), {
  entity: { position: new Vec3(1, 64, 0), yaw: 0, pitch: 0, eyeHeight: 1.62 },
  heldItem: { name: 'dirt' }, registry: { blocksByName: { dirt: {} } },
  world: { raycast: () => block },
  blockAt: () => ({ name: 'air' }),
  setControlState(k, v) { if (v) logs.push(k); keys[k] = v; },
  clearControlStates() { for (const k in keys) keys[k] = false; },
  look(yaw, pitch) { Object.assign(this.entity, { yaw, pitch }); },
  setQuickBarSlot(i) { this.quickBarSlot = i; },
  swingArm() { logs.push('swing'); },
  async _placeBlockWithOptions(b, face) { logs.push('place:' + face.y); },
  canDigBlock: () => true, digTime: () => 2000,
  async dig() { logs.push('dig'); },
});

const context = vm.createContext({
  setTimeout, clearTimeout, console: { error() {} }, Date,
  process: Object.assign(new EventEmitter(), { argv: [], env: {}, stdout: {
    write: s => replies.push(JSON.parse(s)) } }),
  require(name) {
    if (name === 'mineflayer') return { createBot: () => bot };
    if (name === 'vec3') return Vec3;
    if (name === 'readline') return { createInterface: () => new EventEmitter() };
    if (name === 'fs') return { existsSync: () => false };
    return require(name);
  },
});
vm.runInContext(fs.readFileSync(path.join(__dirname, 'mc_bridge.js'), 'utf8'), context);
bot.emit('login');
assert.equal(replies.length, 0);
bot.emit('spawn');
assert.equal(replies.at(-1).type, 'ready');
const action = (keys, mouse = {}) => context.handle({ type: 'model', keys, dx: 0, dy: 0, wheel: 0, ...mouse });

async function snapshot() {
  await context.handle({ type: 'state', readOnly: true });
  assert.equal(replies.at(-1).type, 'stateResult');
  return replies.at(-1).data;
}

async function exerciseCollection(hold) {
  const goal = { item: 'oak_log', target: 3 };
  const collect = (keys, params) => action(keys, { collect: goal, ...params });
  const before = logs.length;
  const empty = await snapshot();
  assert.equal(empty.alive, null);
  assert.equal(empty.inventory, null);
  assert.equal(empty.dimension, null);
  assert.deepEqual(empty.trees, []);
  // Supplying tree-search data must not change inventory or actor control.
  const oldBlockAt = bot.blockAt;
  bot.registry.blocksArray = [{ name: 'oak_log', id: 1 }];
  bot.findBlocks = () => [block.position];
  bot.blockAt = p => ({ name: p.y < 64 ? 'dirt' : p.y < 67 ? 'oak_log' : 'oak_leaves' });
  assert.deepEqual((await snapshot()).trees, [{ name: 'oak_log', x: 1, y: 64, z: -2 }]);
  bot.blockAt = oldBlockAt;
  delete bot.registry.blocksArray;
  delete bot.findBlocks;
  const inventory = bot.inventory = new EventEmitter();
  inventory.items = () => [];
  bot.version = '26.1';
  bot.game = { dimension: 'overworld', levelName: 'sample' };
  bot.health = 20;
  bot.heldItem = { name: 'oak_log', count: 1 };
  const state = await snapshot();
  assert.deepEqual(state.inventory, {});
  assert.equal(state.alive, true);
  assert.equal(state.gameVersion, bot.version);
  assert.equal(state.worldName, 'sample');
  assert.equal(state.dimension, 'overworld');
  assert.equal(state.selected, state.heldItem);
  assert.equal(state.cursor, 'oak_log');
  assert.deepEqual(state.crosshair, { name: 'oak_log', position: { x: 1, y: 64, z: -2 } });
  bot.world.raycast = () => null;
  assert.equal((await snapshot()).crosshairReady, true);
  assert.equal((await snapshot()).crosshair, null);
  bot.world.raycast = () => { throw Error('ray unavailable'); };
  assert.equal((await snapshot()).crosshairReady, false);
  bot.world.raycast = () => block;
  inventory.items = () => [{ name: 'oak_log', count: -1 }];
  assert.equal((await snapshot()).inventory, null);
  inventory.items = () => { throw Error('inventory unavailable'); };
  await collect([['w']]);
  assert.match(replies.at(-1).reason, /背包不可读/);
  let count = 2;
  inventory.items = () => [bot.heldItem, { name: 'oak_log', count }, { name: 'stone', count: 12 }];
  const full = await snapshot();
  assert.equal(full.heldItem, 'oak_log');
  assert.deepEqual(full.inventory, { oak_log: 3, stone: 12 });
  await collect(hold);
  assert.equal(replies.at(-1).targetReached, true);
  assert.equal(replies.at(-1).slices, 0);
  count = 1;
  const oldYaw = bot.entity.yaw;
  for (const bad of [[['rb']], [['two']], [['1']], [['lb']], [['w', 'lb']], [['e']]]) {
    await collect(bad, { dx: 40 });
    assert.equal(replies.at(-1).ok, false);
  }
  await collect([['w']], { wheel: 1 });
  assert.equal(replies.at(-1).ok, false);
  await collect(hold, { collect: { item: 'stone', target: 1 } });
  assert.equal(replies.at(-1).ok, false);
  assert.equal(bot.entity.yaw, oldYaw);
  block.name = 'birch_log';
  await collect(hold);
  assert.match(replies.at(-1).issues[0], /树种/);
  block.name = 'oak_log';
  bot.health = 0;
  assert.equal((await snapshot()).alive, false);
  await collect(hold);
  assert.match(replies.at(-1).reason, /死亡/);
  bot.health = 20;
  assert.equal(logs.length, before, '失效目标和禁用动作不得写入');

  const reached = collect([['w'], ['d']]);
  count = 2;
  await reached;
  assert.equal(replies.at(-1).targetReached, true);
  assert.equal(replies.at(-1).slices, 1);
  assert.ok(!keys.forward);
  assert.deepEqual(logs.slice(before), ['forward']);
  count = 1;
  const changed = collect(hold);
  block.position.z--;
  await changed;
  assert.match(replies.at(-1).issues[0], /目标移动/);
  block.position.z++;
  const pending = collect(hold);
  count = 2;
  await pending;
  assert.equal(replies.at(-1).targetReached, true);
  assert.ok(!logs.slice(before).includes('dig'), '迟到的拾取应阻止多挖一块');
  count = 1;
  await collect(hold);
  assert.equal(replies.at(-1).dug, 'oak_log');
  assert.equal(replies.at(-1).targetReached, false, '挖掘回执不能证明入包');
  assert.equal(inventory.listenerCount('updateSlot'), 0);

  const interrupted = collect([['w'], ['d']]);
  bot.emit('death');
  assert.equal((await snapshot()).alive, false);
  bot.emit('spawn');
  assert.equal((await snapshot()).deaths, 1);
  await interrupted;
  assert.equal(replies.at(-1).ok, false);
  assert.equal(Object.values(keys).some(Boolean), false);
}

async function exercise() {
  await action([['w'], ['a'], ['lb'], ['rb'], ['two'], ['mb']], { dx: 1, dy: 1 });
  assert.deepEqual(logs, ['forward', 'left', 'swing', 'place:1']);
  assert.equal(Object.values(keys).some(Boolean), false);
  assert.equal(bot.quickBarSlot, 1);
  assert.ok(bot.entity.yaw < 0 && bot.entity.pitch < 0);
  assert.match(replies.at(-1).issues[0], /mb/);
  const hold = Array(6).fill(['lb']);
  await action(hold);
  assert.equal(replies.at(-1).dug, 'oak_log');
  block.position.y--;
  await action(hold);
  assert.equal(logs.filter(x => x === 'dig').length, 1, '禁止挖掘脚下支撑');
  block.position.y++;
  const run = action([['w'], ['d']]);
  await context.handle({ type: 'pause' });
  await run;
  assert.ok(!logs.includes('right'));
  assert.ok(!keys.forward);
  assert.match(replies.at(-1).reason, /已取消/);
  const input = keys => context.handle({ type: 'input', action: { keys_33ms: keys } });
  await input([]);
  assert.equal(replies.at(-1).idle, true);
  await input([['W'], [], ['MB']]);
  assert.equal(replies.at(-1).type, 'inputResult');
  assert.deepEqual(replies.at(-1).applied, [{ i: 0, held: ['forward'] }]);
  assert.deepEqual(replies.at(-1).ignored, ['mb']);
  const interrupted = input([['W'], ['D']]);
  await action([['d']]);
  assert.equal(replies.at(-1).type, 'error');
  await context.handle({ type: 'pause' });
  await interrupted;
  assert.match(replies.at(-1).message, /输入已取消/);
  assert.ok(!logs.includes('right'));
  assert.ok(!keys.forward);
  await exerciseCollection(hold);
  // 挖掘中途停止必须主动调用 stopDigging，不能等下一个模型动作才松开。
  let started, abort;
  const digging = new Promise(resolve => { started = resolve; });
  bot.dig = target => new Promise((_, reject) => {
    bot.targetDigBlock = target;
    abort = reject;
    started();
  });
  bot.stopDigging = () => { bot.targetDigBlock = null; abort(Error('dig aborted')); };
  const mining = action(hold);
  await digging;
  await context.handle({ type: 'pause' });
  await mining;
  assert.equal(bot.targetDigBlock, null);
  assert.match(replies.at(-1).reason, /dig aborted/);
  // 挖掘已开始，此时背包同步达标。应马上停止，且不留下监听器。
  const startedAgain = new Promise(resolve => { started = resolve; });
  const late = action(hold, { collect: { item: 'oak_log', target: 3 } });
  await startedAgain;
  bot.inventory.items = () => [{ name: 'oak_log', count: 3 }];
  bot.inventory.emit('updateSlot');
  await late;
  assert.equal(replies.at(-1).targetReached, true);
  assert.equal(replies.at(-1).dug, null);
  assert.equal(bot.targetDigBlock, null);
  assert.equal(bot.inventory.listenerCount('updateSlot'), 0);
  bot.blockAt = () => null;
  let now = 0;
  context.Date = { now: () => (now += 9000) };
  await context.handle({ type: 'state', readOnly: true });
  assert.match(replies.at(-1).message, /world_not_ready/);
}
// 单独一个未决 Promise 不会阻止 Node 以成功状态退出。
const deadline = setTimeout(() => { throw Error('模拟挖掘未开始或无法取消'); }, 8000);
exercise().catch(e => { console.error(e); process.exitCode = 1; })
  .finally(() => clearTimeout(deadline));
