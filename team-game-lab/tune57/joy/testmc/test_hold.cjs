const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
let active=new Set(), presses=0, releases=0, timeout;
const bot={entity:{yaw:0,pitch:0},setControlState(k,on){if(on)active.add(k);else active.delete(k)},clearControlStates(){active.clear()},entityAtCursor(){return null},blockAtCursor(){return {name:"sample"}},canDigBlock(){return true},async dig(b){presses++;this.targetDigBlock=b},stopDigging(){releases++;this.targetDigBlock=null}};
const src=fs.readFileSync(__dirname+'/mc_bridge.js','utf8');
const run=vm.runInNewContext(src.slice(src.indexOf("const mapping ="),src.indexOf("function worldState"))+"\nexecute",{bot,setTimeout(fn,t){if(t===33) fn();else timeout=fn;return 1},clearTimeout(){timeout=null}});
const send=(keys,n=6)=>run({continuous:true,keys_33ms:Array(n).fill(keys)});
(async()=>{
 await send(["LB","W"]);assert(active.has("forward"));
 await send(["LB"]);assert(!active.size);assert.equal(presses,1);
 let r=await send([]);assert.equal(releases,1);assert(!r.idle);assert.equal(r.released[0],"lb");
 await send(["W"]);timeout();assert(!active.size);
 assert.equal((await send([])).timedOut[0],"w");
 await send(["W"],2);assert(!active.size);
 await run({continuous:true,keys_33ms:[["LB"],[],[],[],[],[]]});assert.equal(releases,2);
 console.log("OK hold renew release watchdog short packets tap");
})().catch(e=>{console.error(e);process.exitCode=1});
