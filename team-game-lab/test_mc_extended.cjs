const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const selected=[],held=[],events=[];
const bot={QUICK_BAR_START:36, inventory:{slots:Array(45).fill(null)},quickBarSlot:0,
 setQuickBarSlot(k){this.quickBarSlot=k;selected.push(k)},clearControlStates(){},
 setControlState(k,t){if(t)held.push(k)},blockAtCursor(){return {name:'stone'}},
 entityAtCursor(){return null},canDigBlock(){return false},swingArm(){events.push('LB')},
 async activateBlock(){events.push('RB')},deactivateItem(){events.push('release')}};
const src=fs.readFileSync(__dirname+'/mc_bridge.js','utf8');
const run=vm.runInNewContext(src.slice(src.indexOf('const mapping ='),src.indexOf('function worldState'))+'\nexecute',{bot,setTimeout(fn){fn()},clearTimeout(){}});
(async()=>{
 await run({keys_33ms:[['Digit1'],['9'],['Two'],['KeyW','Control','Space'],['LMB'],['RMB']]});
 assert.deepEqual(selected,[0,8,1]);assert.deepEqual(held,['forward','jump','sprint']);
 assert.deepEqual(events,['LB','RB','release']);
 let r=await run({keys_33ms:[['MMB']]});assert.equal(r.ignored[0],'mb');
 bot.inventory.slots[41]={name:'stone'};
 await run({keys_33ms:[['MB'],['MB'],[]]});assert.deepEqual(selected,[0,8,1,5]);
 await run({keys_33ms:[],mouse:{wheel:-1}});assert.equal(selected.at(-1),6);
 console.log('OK hotbar / pick existing / mouse / controls / release');
})().catch(e=>{console.error(e);process.exitCode=1});
