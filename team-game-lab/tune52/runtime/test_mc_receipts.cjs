'use strict';
const assert = require('node:assert/strict');
const interactions = require('./mc_interactions');

async function run() {
  const item = {name: 'rotten_flesh', count: 2};
  let ticks = 0, calls = 0;
  const bot = {
    registry: {},
    health: 1, food: 16,
    inventory: {items: () => [item], slots: []},
    async equip(value) { this.heldItem = value; },
    async consume() { ++calls; this.food = 20; },
    async waitForTicks(n) {
      assert.equal(n, 1);
      if (++ticks === 2) --item.count;
    }
  };
  const api = interactions(bot);
  const eat = {kind: 'eat', name: item.name};
  assert.equal(await api.perform(eat), 'eat');
  assert.equal(calls, 1);
  assert.equal(ticks, 2);
  assert.equal(item.count, 1);
  await assert.rejects(api.perform(eat), /food no longer needed/);
  assert.equal(calls, 1);
  bot.food = 16;
  bot.consume = async () => { ++calls; };
  await assert.rejects(api.perform(eat), /unconfirmed/);
  assert.equal(calls, 2);
  assert.equal(ticks, 12);
  item.name = 'wooden_sword';
  const equip = {kind: 'equip', name: item.name};
  assert.equal(await api.perform(equip), 'equip');
  assert.equal(bot.heldItem.name, equip.name);
  bot.heldItem = null;
  bot.equip = async () => {};
  await assert.rejects(api.perform(equip), /equip unconfirmed/);
  item.name = 'iron_helmet';
  const wear = {kind: 'wear', name: item.name, slot: 'head'};
  bot.getEquipmentDestSlot = slot => { assert.equal(slot, 'head'); return 3; };
  await assert.rejects(api.perform(wear), /wear unconfirmed/);
  bot.equip = async (value, slot) => { bot.inventory.slots[bot.getEquipmentDestSlot(slot)] = value; };
  assert.equal(await api.perform(wear), 'wear');
  console.log('OK eat / equip / wear / delayed receipt');
}
run().catch(e => { console.error(e); process.exitCode = 1; });
