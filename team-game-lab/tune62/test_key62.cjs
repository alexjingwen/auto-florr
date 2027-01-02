'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const src=fs.readFileSync(path.join(process.argv[2],'mc_bridge.js'),'utf8');
const task=src.slice(src.indexOf('const mapping ='),src.indexOf('// Describe plausible natural trees'));
const ticks=[];
const bot={clearControlStates(){},setControlState(name,v){if(v)ticks.push(name);}};
const fn=[...task.slice(0,task.indexOf('  const before=held.slice(), timedOut=expired;')).matchAll(/async function (\w+)\(/g)].at(-1)[1];
const bridge=vm.runInNewContext(task+';({apply:'+fn+',releaseAll})',{bot,performance,setTimeout,clearTimeout,errText:String});
(async()=>{
 for(const [k,control] of Object.entries({Up:'forward',Right:'right',Down:'back',Left:'left'})){
   for(const key of [k,'Arrow'+k]){
    ticks.length=0;
    const a=await bridge.apply({continuous:true,keys_33ms:[[key],[],[],[],[],[]]});
    assert.deepEqual(ticks,[control]);
    assert.equal(a.held.length,0);
    assert.equal(a.applied.length,1);
    assert.equal(a.applied[0].i,0);
    assert.equal(a.ignored.length,0);
   }
 }
 const idle=await bridge.apply({continuous:true,keys_33ms:[['unsupported'],[],[],[],[],[]]});
 assert.ok(idle.idle && idle.ignored.includes('unsupported'));bridge.releaseAll();
 console.log('PASS 8 direction aliases, no extension of tap, unknown key reported');
})().catch(e=>{console.error(e);process.exitCode=1;bridge.releaseAll();});
