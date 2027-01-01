'use strict';
const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const drop=require('./discard57');
const events=[];
const bot={game:{gameMode:'survival'},health:20,entity:{id:5,yaw:0,pitch:0},inventory:{slots:[],items(){return this.slots.filter(Boolean)}},
 get heldItem(){return this.inventory.slots[36]},setControlState(){},clearControlStates(){},waitForTicks:async()=>{},
 async clickWindow(i,button,mode){
  assert.equal(mode,4);events.push([i,button]);
  if(button===1||--this.inventory.slots[i].count===0)this.inventory.slots[i]=null;
 }};
function reset(){bot.inventory.slots[36]={slot:36,name:'a',count:8,metadata:0};bot.inventory.slots[12]={slot:12,name:'b',count:3,metadata:2};}
const src=fs.readFileSync(__dirname+'/mc_bridge.js','utf8');
const press=vm.runInNewContext(src.slice(src.indexOf('const mapping ='),src.indexOf('function worldState'))+'\nexecute',{bot,setTimeout,clearTimeout,life:1,shuttingDown:false,require});
(async()=>{
 reset();process.env.AUTOPLAY_MC_DISCARD='0';
 assert.equal(drop.options(bot).length,0);
 await press({keys_33ms:[['q'],[]]});assert.equal(events.length,0);
 process.env.AUTOPLAY_MC_DISCARD='1';
 const offers=drop.options(bot);
 assert.equal(offers.length,4);
 const one=offers.find(x=>x.name==='a'&&x.amount===1);
 await drop.discard(bot,one,()=>true);assert.equal(bot.heldItem.count,7);
 await assert.rejects(drop.discard(bot,one,()=>true));
 const full=offers.find(x=>x.name==='b'&&x.amount===3);
 await assert.rejects(drop.discard(bot,full,()=>false));
 bot.inventory.slots[12].metadata=4;
 await assert.rejects(drop.discard(bot,full,()=>true));
 bot.inventory.slots[12].metadata=2;
 bot.currentWindow={};await assert.rejects(drop.discard(bot,full,()=>true));bot.currentWindow=null;
 await drop.discard(bot,full,()=>true);assert.equal(bot.inventory.slots[12],null);
 assert.deepEqual(events.splice(0),[[36,0],[12,1]]);
 reset();await press({keys_33ms:[['KeyQ'],['Q'],['q'],[]]});assert.equal(bot.heldItem.count,7);
 await press({keys_33ms:[['Ctrl','Q'],['Ctrl','Q'],[]]});
 assert.equal(bot.heldItem,null);assert.deepEqual(events.splice(0),[[36,0],[36,1]]);
 reset();bot.clickWindow=async()=>events.push(1);
 await assert.rejects(drop.held(bot,true,()=>true),/unconfirmed/);
 assert.equal(events.length,1);
 console.log('OK single, whole stack, stale state, held key edges, no retry');
})().catch(err=>{console.error(err);process.exitCode=1});
