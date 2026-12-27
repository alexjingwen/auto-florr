const assert=require('node:assert/strict');
const {Vec3}=require('vec3');
const build=require('./mc_interactions.js');
const p=new Vec3(0,0,0), a=new Vec3(2,0,0), b=new Vec3(3,0,0);
const name='jungle_log';
const block=position=>({name,position,diggable:true,boundingBox:'block',canHarvest:()=>true});
const items=[], drops=[], visits=[];
let visible=false, dug=false;
const bot={registry:{blocksArray:[]},entities:{},entity:{position:p},inventory:{items:()=>items},
 blockAt:v=>v.equals(a)&&!dug || v.equals(b) ? block(v) : null,
 canDigBlock:()=>true,canSeeBlock:()=>visible,findBlocks:()=>[a,b],
 nearestEntity:f=>drops.find(f),waitForTicks:async()=>{},clearControlStates:()=>{},
 pathfinder:{goto:async goal=>{visits.push(goal);if(goal.constructor.name==='GoalNear')items.push({name,count:1})},setGoal:()=>{}},
 dig:async()=>{dug=true}};
(async()=>{
 const api=build(bot);
 const first=api.actions()[0];
 assert(first.at.equals(a));
 await assert.rejects(api.perform(first),/not in reach/);
 assert(api.actions()[0].at.equals(b));
 visible=true;
 drops.push({name:'item',position:b,getDroppedItem:()=>({name:'stick'})});
 assert.equal(await api.perform(first),'wood pickup unconfirmed');
 assert.equal(visits.length,1);
 dug=false;
 drops.push({name:'item',position:a,getDroppedItem:()=>({name})});
 assert.equal(await api.perform(first),'wood collected');
 assert.equal(visits.at(-1).x,2);
 const skeleton={name:'skeleton',position:new Vec3(12,4,0)};
 bot.nearestEntity=f=>[skeleton].find(f);
 bot.world={raycast:()=>null};
 const n=visits.length;
 await assert.rejects(api.perform({kind:'equip',name:'wooden_axe'}),/nearby hostile/);
 assert.equal(visits.length,n);
 bot.world.raycast=()=>({name:'stone'});
 await assert.rejects(api.perform({kind:'equip',name:'wooden_axe'}),/item no longer/);
 bot.nearestEntity=()=>null;
 dug=false;
 bot.dig=async()=>{throw Error('Block not in view')};
 items.length=0;
 const fresh=build(bot);
 await assert.rejects(fresh.perform(first),/not in view/);
 assert(fresh.actions()[0].at.equals(b));
 const thin=build(bot);
 bot.blockAt=v=>v.equals(a)?{...block(v),shapes:[[.4,0,.4,.6,1,.6]]}:null;
 bot.world.raycast=()=>({position:b});
 assert.equal(thin.actions()[0].visible,false);
 bot.world.raycast=()=>({position:a});
 assert.equal(thin.actions()[0].visible,true);
 let method;
 bot.dig=async (target,force,face)=>{method=face;bot.blockAt=()=>null;items.push({name,count:1})};
 await thin.perform(thin.actions()[0]);
 assert.equal(method,'auto');
 console.log('pickup, cooldown, stale sight and archer line of sight OK');
})().catch(err=>{console.error(err);process.exitCode=1});
