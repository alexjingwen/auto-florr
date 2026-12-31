'use strict';
const assert=require('node:assert/strict');
const {Vec3}=require('vec3');
const build=require('./mc_interactions');
const position=new Vec3(.5,7,.5),p=position.floored();
const head=p.offset(0,1,-1),neighbour=p.offset(0,0,1),support=p.offset(0,-1,0);
const container=p.offset(1,1,0),far=p.offset(0,1,-2);
let visible=true, broken=null, calls=0;
const bot={entity:{position,yaw:0},entities:{},registry:{blocksByName:{},blocksArray:[]},
 inventory:{items:()=>[]},canSeeBlock:()=>visible,canDigBlock:()=>true,findBlocks:()=>[],
 blockAt(v) {
  if([head,neighbour,support,container,far].some(x=>x.equals(v))&&!v.equals(broken||far.offset(0,24,0)))
   return {name:v.equals(container)?'chest':'stone',boundingBox:'block',diggable:true,position:v,canHarvest:()=>false};
  return {name:'air',position:v,boundingBox:'empty',diggable:false};
 },
 digTime:()=>7500,waitForTicks:async()=>{},
 async dig(block){calls++;broken=block.position;}
};
(async()=>{
 const api=build(bot);
 const opts=api.actions().filter(x=>x.kind==='clear');
 assert.equal(opts.length,2);
 const target=opts.find(o=>o.side==='前');
 assert.equal(target.seconds,7.5);assert.equal(target.level,'头部');assert.equal(calls,0);
 visible=false;
 await assert.rejects(api.perform(target),/obstruction changed/);
 assert.equal(calls,0);
 visible=true;
 await assert.rejects(api.perform({...target,at:support}),/obstruction changed/);
 await assert.rejects(api.perform(target,()=>false),/expired/);
 assert.equal(calls,0);
 assert.match(await api.perform(target),/removed/);
 assert.equal(calls,1);assert.ok(head.equals(broken));
 assert.equal(api.actions().filter(x=>x.kind==='clear').length,1);
 console.log('OK visible obstruction, no loot, stale, support, never retarget');
})().catch(err=>{console.error(err);process.exitCode=1});

{
  const fs=require('node:fs'),vm=require('node:vm');
  const src=fs.readFileSync(__dirname+'/mc_interactions.js','utf8');
  const ctx={bot:{entity:{position:new Vec3(.85,5,.25),height:1.8,width:.6}}};
  const overlaps=vm.runInNewContext(src.slice(src.indexOf('function intersectsBody('),src.indexOf('function placement()'))+'\nintersectsBody',ctx);
  for(const y of [5,6]){
    assert.equal(overlaps(new Vec3(1,y,0)),true);
    assert.equal(overlaps(new Vec3(0,y,-1)),true);
    assert.equal(overlaps(new Vec3(0,y,1)),false);
  }
  assert.equal(overlaps(new Vec3(0,4,0)),false);
  assert.equal(overlaps(new Vec3(1,7,0)),false);
  ctx.bot.entity.position=new Vec3(.7,5,.3);
  assert.equal(overlaps(new Vec3(1,5,0)),false);
  console.log('OK placement collisions, height and face contact');
}
