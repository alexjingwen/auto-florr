'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {Vec3}=require('vec3');

async function simulate(t, build, estimate, finish, expireAt, error) {
  t.mock.timers.enable({apis:['setTimeout','setInterval']});
  const at=new Vec3(0,5,1), block={name:'sample',position:at,diggable:true,canHarvest:()=>false};
  let valid=true, cancel, count=0, complete=false, stops=0;
  const bot={registry:{blocksByName:{},blocksArray:[]},
    entity:{position:new Vec3(0,5,0),onGround:true},canDigBlock:()=>true,canSeeBlock:()=>true,
    blockAt:()=>complete?{name:'air'}:block,inventory:{items:()=>[]},
    health:20,oxygenLevel:18,digTime:b=>{assert.equal(b,block);return estimate;},
    dig(b) {
      count++;
      bot.targetDigBlock=b;
      return new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>{complete=true;bot.targetDigBlock=null;resolve();},finish);
        cancel=()=>{stops++;clearTimeout(timer);bot.targetDigBlock=null;reject(Error('Digging aborted'));};
      });
    },
    stopDigging:()=>cancel(),waitForTicks:async()=>{}
  };
  const p=build(bot).perform({kind:'clear',name:block.name,at},()=>valid);
  const check=error?assert.rejects(p,error):p.then(r=>assert.match(r,/obstruction removed/));
  if(expireAt==='air'){t.mock.timers.tick(500);bot.entity.isInWater=true;bot.oxygenLevel=17;} else if(expireAt) {t.mock.timers.tick(expireAt);valid=false;}
  for(let i=0;i<44000 && bot.targetDigBlock;i+=100)t.mock.timers.tick(100);
  await check;
  t.mock.timers.tick(30000);
  assert.equal(count,estimate===1e9?0:1);
  assert.equal(stops,error && count?1:0);
}

const candidate=require(require('node:path').resolve(process.argv[2],'mc_interactions'));
test('10 s action completes',t=>simulate(t,candidate,10000,10000));
test('7.5 s action completes',t=>simulate(t,candidate,7500,7500));
test('expired life interrupts',t=>simulate(t,candidate,10000,10000,600,/expired target/));
test('no estimate still times out',t=>simulate(t,candidate,undefined,25000,0,/dig timeout 8500/));
test('bounded even on a long estimate',t=>simulate(t,candidate,1e9,25000,0,/exceeds remaining/));

test('actual 17.5s with confirmation delay',t=>simulate(t,candidate,17500,18250));
test('air loss invalidates long action',t=>simulate(t,candidate,17500,17500,'air',/air changed/));
test('never finished still leaves time to ack',t=>simulate(t,candidate,36500,41000,0,/dig timeout 37[0-9]{3}ms/));
test('tool change keeps every visible target, side and height without duplicates',()=>{
  const pos=new Vec3(0.5,5,0.5);
  const sides=[new Vec3(0,5,-1),new Vec3(0,6,-1),new Vec3(-1,6,0),new Vec3(0,7,0)];
  let equipped=false;
  const bot={entity:{position:pos,yaw:0},entities:{},registry:{blocksByName:{},blocksArray:[]},
    inventory:{items:()=>[]},canSeeBlock:()=>true,canDigBlock:()=>true,findBlocks:()=>[],
    blockAt:p=>sides.some(q=>q.equals(p))?{name:'sample',position:p,diggable:true,boundingBox:'block',canHarvest:()=>equipped}:
      {name:'air',position:p,boundingBox:'empty',diggable:false}};
  const x=candidate(bot);
  const choices=kind=>x.actions().filter(o=>o.kind===kind).map(o=>o.side+o.level).sort();
  const before=choices('clear');
  assert.deepEqual(before,['前脚边','前头部','左头部','正上方'].sort());
  equipped=true;
  assert.deepEqual(choices('gather'),before);
  assert.deepEqual(choices('clear'),[]);
});
