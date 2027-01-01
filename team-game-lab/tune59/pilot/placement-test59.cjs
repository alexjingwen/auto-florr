'use strict';
// Exercise the ordinary and alternate input paths entirely in memory.
const assert=require('node:assert/strict');
const Vec3=require('vec3').Vec3;
const actions=require('./frozen/mc_interactions.js');
async function run({alt=false,was=false,abort=false,fail=false,changed=false}={}) {
  const pos=new Vec3(0,0,0);
  const name='example_block';
  let air=true,active=was;
  const calls=[];
  const bot={registry:{recipes:{},blocksByName:{},itemsByName:{}},
    entity:{position:new Vec3(4,2,3)},
    inventory:{items:()=>[{name}]},equip:async item=>{bot.heldItem=item;},
    blockAt:p=>({name:p.y===0 ? (changed?'other_base':'base') : (air?'air':name),position:p}),
    setControlState:(k,v)=>{assert.equal(k,'sneak');active=v;calls.push(v);},
    getControlState:k=>active,
    waitForTicks:async()=>{},
    placeBlock:async()=>{calls.push('place');assert.equal(active,alt||was);if(fail) throw Error('rejected');air=false;}
  };
  const make=()=>actions(bot).perform({kind:'place',name,at:pos,baseBlock:'base',sneak:alt},()=>!abort||!active);
  if (fail||changed||abort)await assert.rejects(make,changed?/support changed/:abort?/expired target/:/rejected/);
  else assert.equal(await make(),'place');
  assert.equal(active,was);
  return calls;
}
(async()=>{
  assert.deepEqual(await run(),['place']);
  assert.deepEqual(await run({alt:true}),[true,'place',false]);
  assert.deepEqual(await run({alt:true,was:true}),['place']);
  assert.deepEqual(await run({alt:true,abort:true}),[true,false]);
  assert.deepEqual(await run({alt:true,fail:true}),[true,'place',false]);
  assert.deepEqual(await run({alt:true,changed:true}),[]);
  console.log('6 placement checks passed');
})().catch(err=>{console.error(err);process.exitCode=1;});
