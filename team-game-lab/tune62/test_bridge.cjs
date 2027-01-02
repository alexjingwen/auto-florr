// Exercise the actual input handler, not a second game or a second client.
'use strict';
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const path=require('node:path');
const base=process.argv[2] || path.join(__dirname,'stage');
const src=fs.readFileSync(path.join(base,'mc_bridge.js'),'utf8');
const task=src.slice(src.indexOf('const mapping ='),src.indexOf('// Describe plausible natural trees'));
const chunk=src.slice(src.indexOf("    case 'input': {"),src.indexOf("    case 'render': {"));
const responses=[],ticks=[];
let held=false,loadMs=0,frame,done,reads=0;
const env={
 performance,setTimeout,clearTimeout, useVoxel:true,voxelPath:'render',
 bot:{setControlState(k,v){if(k==='forward'){held=v;ticks.push(performance.now());}},
      clearControlStates(){held=false;}},
 worldState(){return {life:1};},require:(m)=>{assert.equal(m,'render');return ()=>{
    ++reads;
    const at=performance.now();
    while(performance.now()-at<loadMs){}
 };},
 send(o){
    if(o.type==='preview'){frame=performance.now();assert(held);}
    if(o.type==='inputResult')done=performance.now();
    responses.push(o);
 },errText:e=>String(e)
};
const run=vm.runInNewContext(task+
 "async function request(msg){const id=msg.id;switch(msg.type){"+chunk+"}};({request,releaseAll})",env);
async function press(preview,cost){
    responses.length=ticks.length=reads=0;
    frame=done=undefined;loadMs=cost;
    const start=performance.now();
    await run.request({type:'input',id:9,preview,action:{continuous:true,keys_33ms:Array.from({length:6},()=>['w'])}});
    const elapsed=done-start;
    assert.equal(ticks.length,6);
    assert(elapsed>=191);
    assert(held);
    assert.equal(reads,preview?1:0);
    assert.deepEqual(responses.map(r=>r.type),preview?['preview','inputResult']:['inputResult']);
    if(preview){assert(frame<done);assert(frame-start>=60)}
    run.releaseAll();assert(!held);
    return {elapsed,lead:preview?done-frame:null,preview:preview?frame-start:null};
}
(async()=>{
 const result=[];
 for(let i=0;i<4;i++){
    result.push({base:await press(null,0),pipelined:await press('tmp.png',8)});
 }
 const input=run.request({id:10,type:'input',preview:'tmp.png',action:{continuous:true,keys_33ms:Array(6).fill(['w'])}});
 setTimeout(()=>run.releaseAll(),45);
 await assert.rejects(input,/cancelled/);
 assert(!held);
 console.log(JSON.stringify(result));
})().catch(e=>{console.error(e);process.exitCode=1;run.releaseAll();});
