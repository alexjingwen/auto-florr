'use strict';
const assert=require('node:assert/strict');
const build=require('./mc_interactions');
async function check(receiveAt,amount,expected,valid=()=>true) {
  let ticks=0, calls=0;
  const bot={
    registry:{itemsByName:{part:{id:5}}},
    inventory:{items:()=>[{name:'part',count:3},{name:'part',count:6+(ticks>=receiveAt?amount:0)}]},
    recipesFor:()=>[{result:{count:4}}],
    async craft(){calls++;},
    async waitForTicks(n){ticks+=n}
  };
  const task=build(bot).perform({kind:'craft',name:'part',count:4},valid);
  if(expected)await assert.rejects(task,expected);
  else assert.equal(await task,'crafted');
  assert.equal(calls,1);
  assert.ok(ticks<=10);
}
(async()=>{
  await check(1,4);
  await check(10,4);
  await check(12,4,/unconfirmed/);
  await check(2,1,/1\/4/);
  await check(0,0,/0\/4/);
  let count=0;await check(6,4,/expired target/,()=>++count<3);
  console.log('OK delayed, missing, partial and cancelled crafting receipts, no reissue');
})().catch(err=>{console.error(err);process.exitCode=1});
