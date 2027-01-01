'use strict';
// Exercise the actual dispatch and cancellation logic with a memory-only fake bot.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync(__dirname+'/mc_bridge.js','utf8');
const active=new Set(), messages=[], intervals=[];
const bot={health:20,game:{dimension:'d',gameMode:'survival'},entity:{yaw:0,pitch:0},
  setControlState(k,b){if(b)active.add(k);else active.delete(k)},
  clearControlStates(){active.clear()}};
const ctx={
 bot,require,process,clearTimeout,life:5,username:'AutoTeam_A',
 shuttingDown:false,botDead:false,acting:false,escaping:false,
 interactions:{cancel(){},perform:async()=>{}},errText:e=>String(e.message),
 send:m=>messages.push(m),
 setTimeout:(fn,ms)=>{if(ms===33)intervals.push(ms);return setTimeout(fn,ms);},
 worldState:()=>({held:[...active]})
};
const source=src.slice(src.indexOf('const mapping ='),src.indexOf('function worldState'))+
  src.slice(src.indexOf('let joyOwner ='),src.indexOf('function shutdown()'))+
  '\n({handle,screenKey})';
const {handle,screenKey}=vm.runInNewContext(source,ctx);
const guard={task:'trial',role:'A',version:2,life:5,seq:1,screen:screenKey(),expires:Date.now()+10000};
const packet={type:'input',id:1,joy:guard,announce:true,action:{continuous:true,keys_33ms:Array(6).fill(['W'])}};
(async()=>{
 const pending=handle(packet);
 assert.equal(messages[0].type,'joyStarted');
 await handle({type:'state',id:2});
 assert.deepEqual(messages.at(-1).data.held,['forward']);
 await handle({...packet,id:3});
 assert.equal(messages.at(-1).detail,'busy or retreating');
 const reply=await pending;
 assert.equal(messages.at(-1).id,1);
 assert.equal(messages.at(-1).applied.length,6);
 assert.equal(messages.at(-1).idle,false);
 assert.equal(intervals.length,6);
 const {start,first,end}=messages.at(-1).joyTime;
 assert(first>=start&&end-first>=180);
 assert(active.has('forward'));
 await handle({type:'joyRelease',id:4});
 assert(!active.size);
 for(const wrong of [{seq:1},{role:'B'},{version:1},{life:4},{expires:0},{task:'changed'},{screen:'other'}]){
   await handle({...packet,joy:{...guard,seq:2,...wrong}});
   assert.equal(messages.at(-1).detail,'stale');
   assert(!active.size);
 }
 const interrupted=handle({...packet,joy:{...guard,seq:2}});
 assert(active.has('forward'));
 await handle({type:'joyRelease',id:5});
 await interrupted;
 assert(!active.size);
 assert.match(messages.at(-1).detail,/cancelled/);
 const changed=handle({...packet,joy:{...guard,seq:3}});
 bot.currentWindow={type:'inventory',id:5};
 await changed;
 assert(!active.size);
 assert.match(messages.at(-1).detail,/cancelled/);
 console.log('OK timed six slices, overlap, owner, stale versions, busy, cancellation, window');
})().catch(err=>{console.error(err);process.exitCode=1;});
