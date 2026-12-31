'use strict';
const assert=require('node:assert/strict');
const {Vec3}=require('vec3');
const build=require('./mc_interactions');
const position=new Vec3(0,5,0);
const entity=(name,x)=>({name,position:new Vec3(x,5,0)});
const probe={registry:{},entity:{position,yaw:0},entities:{
  a:entity('zombie',1),b:entity('skeleton',8),c:entity('witch',4),
  d:entity('pillager',12),e:entity('stray',19)
}};
assert.deepEqual(build(probe).sightlines(),[]);
let calls=0;
probe.world={raycast:(origin,ray,length)=>{
  calls++;
  if (calls===3) throw Error('unloaded');
  return ray.z<0?{name:'stone'}:null;
}};
const sight=build(probe).sightlines();
assert.deepEqual(sight.map(x=>x.range),[4,8]);
assert.equal(calls,10);
assert.equal(sight[0].occluded.前,true);
assert.equal(sight[0].occluded.后,undefined);
assert.equal(sight[1].occluded.原地,false);
assert.deepEqual(position,new Vec3(0,5,0));
console.log('OK relative rays, unknown geometry, nearest two, observation only');
// Real goal types, synthetic generators. No connection or path execution.
const tree=new Vec3(8,5,0);
function search(status) {
  const b={entity:{position:new Vec3(.5,5,.5),onGround:true},entities:{},
    game:{gameMode:'survival'},inventory:{items:()=>[]},
    registry:{blocksArray:[{id:2,name:'oak_log'}],blocksByName:{oak_log:{}}},
    findBlocks:()=>[tree],
    blockAt:p=>p.equals(tree)?{position:tree,name:'oak_log',diggable:true,
        boundingBox:'block',canHarvest:()=>true}:{name:'air',diggable:false},
    world:{raycast:()=>({position:tree})},
    pathfinder:{getPathFromTo:function*(_moves,_p,_goal,options){
      assert.ok(options.timeout<=100);
      yield {astarContext:status==='partial'?{closedDataSet:new Set(['0,5,0','1,6,0','1,3,1'])}:null,result:{status,path:[{x:6,y:5,z:0}]}};
    }}
  };
  return build(b).actions().find(x=>x.name==='oak_log').pathCheck;
}
for(const state of ['partial','timeout'])assert.equal(search(state).status,'incomplete');
assert.equal(search('noPath').status,'noPath');
assert.equal(search('unavailable').status,'unknown');
assert.deepEqual(search('success'),{status:'found',steps:1});
console.log('OK partial, timeout, no path, unknown, ray-verified endpoint');
assert.deepEqual(search('partial').explored,{count:3,low:-2,high:1,
  preview:{prefix:[[6,0,0]],dy:0,steps:1}});
const bridge=require('node:fs').readFileSync(__dirname+'/mc_bridge.js','utf8');
const predicted=require('node:vm').runInNewContext(
  bridge.slice(bridge.indexOf('function projectedRanges('),bridge.indexOf('function safety()'))+'\nprojectedRanges');
const east=entity('zombie',5);
assert.equal(predicted(probe.entity,east).右,-1);
assert.equal(predicted(probe.entity,east).左,1);
assert.equal(predicted({...probe.entity,yaw:Math.PI/2},east).前,1);
console.log('OK relative range changes');
