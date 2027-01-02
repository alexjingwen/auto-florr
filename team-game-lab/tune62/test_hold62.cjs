'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const src=fs.readFileSync(path.join(process.argv[2],'mc_bridge.js'),'utf8');
const task=src.slice(src.indexOf('const mapping ='),src.indexOf('// Describe plausible natural trees'));
let started=0,stops=0;
const sample={name:'sample'};
const bot={clearControlStates(){},setControlState(){},entityAtCursor(){return null;},
blockAtCursor(){return sample;},canDigBlock(){return true;},dig(b){this.targetDigBlock=b;started++;return Promise.resolve();},
stopDigging(){this.targetDigBlock=null;stops++;}};
const context={bot,performance,setTimeout,clearTimeout,errText:String};
const code=task.slice(0,task.indexOf('  const before=held.slice(), timedOut=expired;'));
const fn=[...code.matchAll(/async function (\w+)\(/g)].at(-1)[1];
const bridge=vm.runInNewContext(task+';({apply:'+fn+',releaseAll})',context);
const hold={continuous:true,keys_33ms:Array.from({length:6},()=>['LB'])};
(async()=>{
 const a=await bridge.apply(hold);
 assert.ok(a.held.includes('lb'));
 const b=await bridge.apply(hold);
 assert.ok(b.held.includes('lb'));assert.equal(stops,0);assert.equal(started,1);
 const c=await bridge.apply({continuous:true,keys_33ms:Array.from({length:6},()=>[])});
 assert.equal(c.held.length,0);assert.equal(stops,1);
 const tap=await bridge.apply({continuous:true,keys_33ms:[['LB'],[],[],[],[],[]]});
 assert.equal(tap.held.length,0);assert.equal(stops,2);
 await bridge.apply(hold);bridge.releaseAll();
 assert.equal(started,3);assert.equal(stops,3);assert.equal(bot.targetDigBlock,null);
 console.log('PASS held left mouse spans independent model decisions with one press, idle/tap/cancel release');
})().catch(e=>{console.error(e);process.exitCode=1;bridge.releaseAll();});
