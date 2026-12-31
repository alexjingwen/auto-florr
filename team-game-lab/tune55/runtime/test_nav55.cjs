'use strict';
// Bounded preflight over a clustered stand. Synthetic world, real goal geometry.
// Does not load a game client, schedule movement, or change the inventory.
const assert=require('node:assert/strict');
const {Vec3}=require('vec3');
const build=require('./mc_interactions');

function stand(status, lineOfSight) {
  const close=Array.from({length:24},(_,i)=>new Vec3(6+(i%4),5+Math.floor(i/4),0));
  const remote=new Vec3(17,5,0);
  const logs=[...close,remote];
  const end={x:15,y:5,z:0};
  let searches=0, endpoint;
  const bot={
    entity:{position:new Vec3(.5,5,.5),onGround:true},entities:{},
    game:{gameMode:'survival'},inventory:{items:()=>[]},
    registry:{blocksArray:[{id:2,name:'oak_log'}],blocksByName:{oak_log:{}}},
    findBlocks:({count})=>{assert.equal(count,512);return logs;},
    blockAt:p=>logs.some(q=>q.equals(p))?{position:p,name:'oak_log',diggable:true,
        boundingBox:'block',canHarvest:()=>true}:{name:'air',diggable:false},
    world:{raycast:()=>lineOfSight?{position:remote}:null},
    pathfinder:{getPathFromTo:function*(_moves,_p,goal,options){
      searches++;
      assert.ok(options.timeout<=80 && options.tickTimeout<=80);
      assert.ok(options.searchRadius>=17);
      endpoint=goal.isEnd(end);
      yield {result:{status,path:[end]}};
    }}
  };
  const API=build(bot);
  const result=API.actions().find(o=>o.name==='oak_log');
  assert.equal(searches,1);
  assert.equal(endpoint,lineOfSight);
  const survey=API.resourceSurvey;
  assert.equal(survey.checked,25);
  assert.equal(survey.columns,5);
  assert.equal(survey.nearestColumns,4);
  if (status==='success' && lineOfSight) {
    assert.ok(result.at.equals(remote));
    assert.equal(survey.rank,25);
    assert.deepEqual(result.pathCheck,{status:'found',steps:1});
  } else {
    assert.equal(survey.rank,null);
    assert.notEqual(result.pathCheck.status,'found');
    assert.ok(!result.at.equals(remote));
  }
}
stand('success',true);
stand('partial',true);
stand('success',false);
stand('noPath',false);
console.log('OK distant candidate, obstructed ray, prefix and noPath, bounded read-only search');

// Both the close overhead specimen and a lower, farther column remain selectable.
{
  const high = new Vec3(6,15,0), low = new Vec3(24,6,0);
  const logs=[high,low];
  const api=build({
    entity:{position:new Vec3(.5,5,.5),onGround:true},entities:{},
    game:{gameMode:'survival'},inventory:{items:()=>[]},
    registry:{blocksArray:[{id:2,name:'birch_log'}],blocksByName:{birch_log:{}}},
    findBlocks:()=>logs,
    blockAt:p=>logs.some(q=>q.equals(p))?{position:p,name:'birch_log',diggable:true,
        boundingBox:'block',canHarvest:()=>true}:{name:'air',diggable:false},
    pathfinder:{getPathFromTo:function*(){
      yield {result:{status:'partial',path:[]}};
    }}
  });
  const result=api.actions().filter(o=>o.name==='birch_log');
  assert.equal(result.length,2);
  assert.ok(result[0].at.equals(high) && result[1].at.equals(low));
  assert.equal(result[1].variant,'另一列');
  assert.ok(result.every(o=>o.pathCheck.status==='incomplete'));
}
console.log('OK different height column retained without certifying a partial path');
