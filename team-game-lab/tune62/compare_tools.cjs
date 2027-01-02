'use strict';
const assert=require('node:assert/strict'),path=require('node:path');
const root=path.resolve(process.argv[2]),build=require(path.join(root,'mc_interactions'));
const registry=require('prismarine-registry')('26.1'),Block=require('prismarine-block')(registry);
const {Vec3}=require('vec3');
const p=new Vec3(.5,10,.5),at=new Vec3(0,10,-1);
const names=['stone_pickaxe','wooden_pickaxe','dirt'];
const tools=names.map(name=>({type:registry.itemsByName[name].id,name,enchants:[]}));
let water=false;
const sample=(name,loc)=>Object.assign(Block.fromStateId(registry.blocksByName[name].defaultState,0),{position:loc});
for(const name of ['stone','diorite','andesite','smoker']) {
 const b=sample(name,at);
 const bot={entity:{position:p,onGround:true,yaw:0,effects:{}},entities:{},
 registry:{blocksByName:{crafting_table:registry.blocksByName.crafting_table,[name]:registry.blocksByName[name]},blocksArray:[],items:registry.items},
 inventory:{items:()=>tools},heldItem:tools[2],canSeeBlock:()=>true,canDigBlock:()=>true,findBlock:()=>null,findBlocks:()=>[],recipesFor:()=>[],recipesAll:()=>[],
 blockAt:q=>q.equals(at)?b:sample('air',q),
 _getBlockAtEyeLevel:()=>({name:water?'water':'air'}),
 digTime:o=>o.digTime(tools[2].type,false,water,false,[],{})};
 const sense=build(bot);
 for(water of [false,true]){
  const option=sense.actions().find(o=>o.kind==='clear' && o.name===name);
  assert.equal(option.toolSeconds.length,2);
  for(const [tool,seconds] of option.toolSeconds) {
   assert.ok(b.canHarvest(registry.itemsByName[tool].id));
   assert.equal(seconds*1000,b.digTime(registry.itemsByName[tool].id,false,water,false,[],{}));
  }
  assert.equal(bot.heldItem,tools[2]);
  console.log(name,water,option.seconds,option.toolSeconds);
 }
}
