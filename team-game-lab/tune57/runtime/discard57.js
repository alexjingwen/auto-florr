'use strict';
// Direct inventory actions for the survival bridge. Never choose an item for the player.
const fs=require('fs'), os=require('os'), path=require('path'), crypto=require('crypto');
function enabled(){
  if(process.env.AUTOPLAY_MC_DISCARD!==undefined)return process.env.AUTOPLAY_MC_DISCARD==='1';
  try{return fs.readFileSync(path.join(os.homedir(),'.dsh','team-game','mc-discard-enabled'),'utf8').trim()==='1';}
  catch{return false;}
}
function identity(item){
  return crypto.createHash('sha256').update(JSON.stringify([item.name,item.type,item.metadata,item.count,
    item.nbt,item.components,item.durabilityUsed],(_,v)=>typeof v==='bigint'?v.toString():v)).digest('hex');
}
function ready(bot){
  return enabled() && bot.game?.gameMode==='survival' && bot.health>0 && !bot.currentWindow &&
    !!bot.inventory && !bot.inventory.selectedItem && typeof bot.clickWindow==='function';
}
function options(bot){
  if(!ready(bot))return [];
  const out=[],seen=new Set();
  for(const item of bot.inventory.items()){
    if(!Number.isInteger(item.slot)||!Number.isInteger(item.count)||item.count<1)continue;
    const token=identity(item);
    if(seen.has(token))continue;
    seen.add(token);
    const offer={kind:'discard',name:item.name,count:item.count,slot:item.slot,token};
    out.push({...offer,amount:1});
    if (item.count>1)out.push({...offer,amount:item.count});
  }
  return out;
}
async function discard(bot,option,valid){
  if(!valid() || !ready(bot)) throw Error('discard no longer available');
  const {name,count,slot,token,amount}=option;
  const item=bot.inventory.slots[slot];
  if(!item||item.name!==name||item.count!==count||!Number.isInteger(amount)||
      !Number.isInteger(slot)||!(amount===1||amount===count)||identity(item)!==token||
      !bot.inventory.items().some(x=>x.slot===slot)) throw Error('discard target changed');
  const total=()=>bot.inventory.items().reduce((n,i)=>n+(i.name===name?i.count:0),0);
  const old=total();
  // Vanilla THROW mode. The server may reconcile optimistic client inventory.
  // Emit a single vanilla action and never retry on disagreement.
  await bot.clickWindow(slot,amount===1?0:1,4);
  await bot.waitForTicks(6);
  if(!valid()||!ready(bot)) throw Error('discard interrupted');
  const now=bot.inventory.slots[slot];
  if ((amount===count?now?.name===name:now?.name!==name||now.count!==count-amount)||old-total()!==amount)
    throw Error('discard change unconfirmed');
  return 'discard observed '+name+' x'+amount+(amount===count&&now?' slot refilled with '+now.name:'');
}
async function held(bot,whole,valid){
  const item=bot.heldItem;
  if(!item||!ready(bot))return false;
  await discard(bot,{name:item.name,count:item.count,slot:item.slot,token:identity(item),amount:whole?item.count:1},valid);
  return true;
}
module.exports={options,discard,held,enabled};
