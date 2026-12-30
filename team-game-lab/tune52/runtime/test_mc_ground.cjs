'use strict';
const assert = require('node:assert/strict');
const {Vec3} = require('vec3');
const build = require('./mc_interactions');
const position = new Vec3(.5, 5, .5);
const support = new Vec3(0, 4, 0);
const ordinary = new Vec3(2, 4, 0);
const block = (name, at) => ({name,position:at,diggable:true,boundingBox:'block',canHarvest:()=>true});
let material = 'jungle_leaves';
const bot = {
  entity: {position}, entities: {}, registry: {blocksByName:{},blocksArray:[]},
  inventory: {items:()=>[]}, canSeeBlock:()=>true,canDigBlock:()=>true,findBlocks:()=>[],
  blockAt(p) {
    if (p.equals(support) || p.equals(ordinary)) return block(material,p);
    if (p.equals(support.offset(0,-2,0))) return block('jungle_log',p);
    return {name:'air',position:p,boundingBox:'empty',diggable:false};
  }
};
const options = build(bot).actions();
const standing = options.find(o=>o.support);
assert.equal(standing.name, 'jungle_leaves');
assert.deepEqual(standing.below,{depth:2,name:'jungle_log'});
assert.ok(options.some(o=>o.at.equals(ordinary) && !o.support));
material='crafting_table';
assert.equal(build(bot).actions().find(o=>o.support).name, 'crafting_table');
console.log('OK separate support and lower surfaces');
async function landing(expire) {
  let digs = 0, ticks = 0, valid = true;
  const item = {kind:'gather',name:'crafting_table',at:support,support:true};
  const actor = {
    ...bot,entity:{position,onGround:true,isInWater:false},
    blockAt: () => block(digs ? 'air' : item.name,support),
    async dig() { ++digs; this.entity.onGround=false; },
    async waitForTicks(n) {
      ticks+=n;
      if (ticks>=15) {
        this.entity.onGround=true;
        if (expire) valid=false;
      }
    },
    nearestEntity:()=>null
  };
  const action = build(actor).perform(item,()=>valid);
  if (expire) await assert.rejects(action,/expired target/);
  else assert.equal(await action,'block changed');
  assert.equal(digs,1);
  assert.equal(ticks,15);
}
(async()=>{
  await landing(false);
  await landing(true);
  console.log('OK landing and life change observed after one dig');
})().catch(err=>{console.error(err);process.exitCode=1;});
