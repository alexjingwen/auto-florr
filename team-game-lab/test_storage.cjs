const assert=require('node:assert/strict');
const {Vec3}=require('vec3');
const build=require('./mc_interactions');
const at=new Vec3(1,0,1), recent={at,stored:{}};
const items=[{name:'oak_log',count:5,type:1},{name:'wooden_axe',count:1,type:2}];
const contents=[],records=[];
let closed=0;
const bot={game:{dimension:'overworld'},registry:{blocksByName:{chest:{id:3},crafting_table:{id:4}}},
  inventory:{items:()=>items},entity:{position:new Vec3(0,0,0),onGround:true},
  waitForTicks:async()=>{},entities:{},nearestEntity:()=>null,findBlock:()=>null,canSeeBlock:()=>true,
  blockAt:()=>({name:'chest',getProperties:()=>({type:'single'})}),
  openContainer:async()=>({inventoryStart:27,containerItems:()=>contents,close:()=>closed++,
    deposit:async(type,meta,count)=>{assert.equal(type,1);items[0].count-=count;contents.push({name:'oak_log',count})}})};
const api=build(bot);
const run=r=>api.secure(()=>true,e=>records.push(e),r);
(async()=>{
 assert.equal((await run({...recent,at:new Vec3(50,0,0)})).skip,'out of range');
 contents.push({name:'coal',count:1});
 await assert.rejects(run(recent),/contents changed/);
 assert.equal(records.length,0);
 contents.pop();
 await run(recent);
 assert.deepEqual(records[0].stored,{oak_log:4});
 assert.deepEqual(items.map(i=>i.count),[1,1]);
 assert.equal(closed,2);
 console.log('storage ok');
})().catch(e=>{console.error(e);process.exitCode=1});
