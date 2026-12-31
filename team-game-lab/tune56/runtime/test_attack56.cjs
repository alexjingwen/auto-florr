'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
let hit, sent=[];
const bot={entity:{id:5,yaw:0,pitch:0},entities:{},setControlState(){},clearControlStates(){},
  entityAtCursor(){return hit},blockAtCursor(){return {name:'stone'}},canDigBlock(){throw Error('retarget')},
  swingArm(){sent.push('swing')},attack(target){assert.equal(target,hit);sent.push('attack')}};
const src=fs.readFileSync(__dirname+'/mc_bridge.js','utf8');
const run=vm.runInNewContext(src.slice(src.indexOf('const mapping ='),src.indexOf('function worldState'))+'\nexecute',{bot,setTimeout});
async function press(target,result,seen=target){
  hit=target;bot.entities[hit.id]=seen;
  const answer=await run({keys_33ms:[['lb'],[]]});
  assert.deepEqual(sent.splice(0),[result]);
  assert.equal(answer.applied[0].lb,result);
}
(async()=>{
  for(const name of ['arrow','spectral_arrow','trident','item','minecraft:item','experience_orb'])await press({id:9,name},'swing');
  await press(bot.entity,'swing');
  await press({id:5,name:'player'},'swing');
  await press({id:11,name:'zombie',isValid:false},'swing');
  await press({id:12,name:'zombie'},'swing',{id:12,name:'pig'});
  for(const name of ['zombie','skeleton','pig','player','fireball','wind_charge','breeze_wind_charge'])await press({id:9,name},'attack');
  console.log('OK server packet validity and intended clicks, no retargeting');
})().catch(err=>{console.error(err);process.exitCode=1});
