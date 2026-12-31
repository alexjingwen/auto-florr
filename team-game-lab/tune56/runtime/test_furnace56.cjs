'use strict';
const assert=require('node:assert/strict');
const {build,gear}=require('./furnace56');
const at={equals:p=>p===at};
const b={name:'furnace',position:at};
let stack=[{name:'raw_iron',count:2,type:5},{name:'coal',count:1,type:6}],input=null,fuel=null,output=null,calls=[];
let bot={
  registry:{blocksByName:{furnace:{id:5}}},
  entity:{position:{distanceTo:()=>2}},inventory:{items:()=>stack,slots:[{name:'shield'}]},
  getEquipmentDestSlot:slot=>slot==='off-hand'?0:4,
  canSeeBlock:()=>true,findBlock:()=>b,blockAt:()=>b,waitForTicks:async()=>{},
  openFurnace:async()=>{calls.push('open');bot.currentWindow=f;return f;}
};
const f={
 close:()=>{bot.currentWindow=null;calls.push('close');},
 inputItem:()=>input,outputItem:()=>output,fuelItem:()=>fuel,
 putInput:async(type,m,count)=>{assert.equal(count,1);input={name:stack[0].name,count};stack[0].count--;calls.push('input');},
 putFuel:async(type,m,count)=>{assert.equal(count,1);fuel={name:stack[1].name,count};stack[1].count--;calls.push('fuel');},
 takeOutput:async()=>{stack.push(output);output=null;calls.push('take');}
};
const api=build(bot,()=>new Map([['raw_iron',{out:'iron_ingot'}]]));
const get=k=>api.options().find(o=>o.kind===k);
(async()=>{
 assert.deepEqual(gear(bot),{'off-hand':'shield'});
 const o=get('smeltInput');assert.equal(o.out,'iron_ingot');
 assert.equal(get('takeOutput'),undefined);assert.deepEqual(calls,[]);
 await assert.rejects(api.perform(o,()=>false),/changed/);
 await api.perform(o,()=>true);assert.deepEqual(calls,['open','input','close']);
 assert.equal(fuel,null);
 await api.perform(get('smeltFuel'),()=>true);assert.equal(api.status.fuel.name,'coal');
 output={name:'iron_ingot',count:1};input=null;fuel=null;
 assert.equal(get('takeOutput'),undefined);
 await api.perform(get('inspect'),()=>true);
 const take=get('takeOutput');assert.equal(take.name,'iron_ingot');
 await api.perform(take,()=>true);assert.equal(stack[2].name,'iron_ingot');
 await assert.rejects(api.perform(take,()=>true),/changed/);
 assert.equal(bot.currentWindow,null);
 bot.canSeeBlock=()=>false;
 assert.deepEqual(api.options(),[]);
 assert.equal(api.status,null);
 console.log('OK model-selected smelting, observation, stale slot, equipment');
})().catch(err=>{console.error(err);process.exitCode=1;});
