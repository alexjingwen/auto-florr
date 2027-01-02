// Run the real bridge dispatcher against a fake Mineflayer bot and clock.
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');
const source = fs.readFileSync(__dirname + '/mc_bridge.js', 'utf8');
const target = { index: 0, name: 'oak_log' };
const hold = Array(6).fill(['LB']);

function bridge({duration = 1000, changeAt = Infinity, deathAt = Infinity, support = false} = {}) {
  let now = 0, reply;
  const stats = {starts: 0, completed: 0, cancelled: []};
  const pos = {equals: other => other === pos};
  const block = {name: target.name, position: pos};
  const bot = Object.assign(new EventEmitter(), {
    entity: {position: {floored: () => ({offset: () => ({equals: () => support})})}},
    blockAtCursor: () => now < changeAt ? block : {...block, position: {equals: () => false}},
    entityAtCursor: () => null, canDigBlock: () => true,
    clearControlStates() {}, setControlState() {},
    async dig(b) { stats.starts++; this.targetDigBlock = b; },
    stopDigging() { stats.cancelled.push(now); this.targetDigBlock = null; }
  });
  const ctx = vm.createContext({
    bot, pos, Date: {now: () => now}, console: {error() {}},
    process: Object.assign(new EventEmitter(), {argv: [], stdout: {write: s => reply = JSON.parse(s)}}),
    require(name) {
      if (name === 'mineflayer') return {createBot: () => bot};
      if (name === 'fs') return {existsSync: () => false};
      if (name === 'prismarine-viewer') return {};
      if (name === 'readline') return {createInterface: () => new EventEmitter()};
      return require(name);
    },
    setTimeout(fn, ms) {
      now += ms;
      assert.ok(now < 9000, 'dig never terminated');
      if (now >= deathAt) bot.emit('death');
      if (bot.targetDigBlock && now >= duration) {
        stats.completed++;
        bot.targetDigBlock = null;
      }
      fn();
    }
  });
  vm.runInContext(source, ctx);
  vm.runInContext("interactions={}; offers=[{kind:'gather', name:'oak_log', at:pos}]", ctx);
  async function send(keys = hold, gather = target) {
    await ctx.handle({type: 'input', id: 1, gather, action: {keys_33ms: keys}});
    return reply;
  }
  return {send, stats};
}

test('a full model hold finishes exactly one matching dig and releases', async () => {
  const {send, stats} = bridge();
  const receipt = await send();
  assert.deepEqual(stats, {starts: 1, completed: 1, cancelled: []});
  assert.deepEqual(receipt.applied, [{i: 0, lb: 'press', block: 'oak_log'}]);
  assert.deepEqual(receipt.held, []);
});

test('short, mixed and untargeted inputs retain their duration', async () => {
  for (const [keys, goal] of [[hold.slice(0, 2), target], [Array(6).fill(['LB','W']), target], [hold, null]]) {
    const {send, stats} = bridge();
    await send(keys, goal);
    assert.deepEqual(stats.cancelled, [keys.length * 33]);
  }
});

test('stale option, different block, support and missing LB never start a dig', async () => {
  for (const [options, keys, goal] of [[{}, hold, {...target, index: 1}], [{changeAt: 0}, hold, target],
                                      [{support: true}, hold, target], [{}, [], target]]) {
    const {send, stats} = bridge(options);
    const receipt = await send(keys, goal);
    assert.equal(stats.starts, 0);
    assert.equal(receipt.idle, true);
  }
});

test('a target change, timeout or death cancels a long dig', async () => {
  for (const options of [{changeAt: 350}, {duration: Infinity}, {deathAt: 400}]) {
    const {send, stats} = bridge(options);
    if (options.deathAt) await assert.rejects(send(), /input cancelled/);
    else assert.ok((await send()).ignored.length);
    assert.equal(stats.completed, 0);
    assert.equal(stats.cancelled.length, 1);
    const limit = options.changeAt || options.deathAt;
    if (limit) assert.ok(stats.cancelled[0] >= limit && stats.cancelled[0] < limit + 33);
    else assert.equal(stats.cancelled[0], 8000);
  }
});
