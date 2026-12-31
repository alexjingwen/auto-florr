'use strict';
// Each call is a single explicit model request. No background collection,
// automatic fuel choice or waiting for the end of a smelt.
const path = require('path'), os = require('os');
function localRecipes(version) {
  if (!/^\d+\.\d+(\.\d+)?$/.test(version)) return new Map();
  const home=os.homedir();
  const root=path.join(home,'.dsh/team-game/minecraft/mineflayer-bridge/voxel');
  const Zip=require(require.resolve('adm-zip',{paths:[root]}));
  const jar=new Zip(path.join(home,'.minecraft/versions',version,version+'.jar'));
  const recipes=new Map();
  const key=x=>typeof x==='string' && x.startsWith('minecraft:') ? x.slice(10) : null;
  for (const file of jar.getEntries()) {
    if (!/^data\/minecraft\/recipe\/[^/]+\.json$/.test(file.entryName)) continue;
    const def=JSON.parse(file.getData().toString('utf8'));
    if(def.type!=='minecraft:smelting') continue;
    const out=key(def.result?.id);
    for(const input of [def.ingredient].flat()) if (out && key(input))
      recipes.set(key(input),{out,ticks:def.cookingtime});
  }
  return recipes;
}
function gear(bot){
  const out={};
  if (!bot.getEquipmentDestSlot) return out;
  for(const slot of ['head','torso','legs','feet','off-hand']){
    const item=bot.inventory.slots[bot.getEquipmentDestSlot(slot)];
    if (item) out[slot]=item.name;
  }
  return out;
}
function build(bot,read=localRecipes) {
  let recipes,seen;
  function furnace(){
    const id=bot.registry?.blocksByName?.furnace?.id;
    if(id===undefined || !bot.openFurnace) return;
    const b=bot.findBlock({matching:id,maxDistance:4});
    return b?.name==='furnace' && bot.canSeeBlock(b)?b:null;
  }
  function status(block) {
    return block && seen && block.position.equals(seen.at) ?
      {...seen.slots,secondsAgo:Math.floor((Date.now()-seen.stamp)/1000)}:null;
  }
  function options() {
    const b=furnace();
    if (!b) return [];
    const at=b.position,prev=status(b),list=[{kind:'inspect',name:'furnace',at}];
    if (!recipes) {
      try { recipes=read(bot.version); }
      catch { recipes=new Map(); }
    }
    const names=new Set(bot.inventory.items().map(i=>i.name));
    for (const name of names) {
      if (recipes.has(name))list.push({kind:'smeltInput',name,at,...recipes.get(name)});
      // Fuel families describe mechanics only. The model chooses the resource.
      if (/^(coal|charcoal|coal_block|blaze_rod|lava_bucket|dried_kelp_block|stick|bamboo)$/.test(name) ||
          (/(?:_log|_wood|_planks|_sapling)$/.test(name) && !/^(crimson|warped)_/.test(name)))
        list.push({kind:'smeltFuel',name,at});
    }
    for (const [slot,kind] of [['input','takeInput'],['fuel','takeFuel'],['output','takeOutput']])
      if (prev?.[slot])list.push({kind,name:prev[slot].name,at});
    return list;
  }
  async function perform(o,valid){
    const block=bot.blockAt(o.at);
    if(!valid() || block?.name!=='furnace' || !bot.canSeeBlock(block) ||
       bot.entity.position.distanceTo(o.at)>4.8) throw Error('furnace changed');
    const f=await bot.openFurnace(block);
    try {
      const current=()=>Object.fromEntries(['input','fuel','output'].map(slot=>{
        const item=f[slot+'Item']();
        return [slot,item?{name:item.name,count:item.count}:null];
      }));
      const check=()=>{if(!valid() || bot.currentWindow!==f)throw Error('expired furnace');};
      await bot.waitForTicks(2);
      check();
      const before=current();
      const kind=o.kind,name=o.name;
      if (kind==='smeltInput'||kind==='smeltFuel') {
        const part=kind==='smeltInput'?'input':'fuel';
        const item=bot.inventory.items().find(i=>i.name===name);
        if (!item || (before[part] && before[part].name!==name)) throw Error('slot or stack changed');
        if (part==='input' && before.output && before.output.name!==o.out)throw Error('output occupied');
        const n=bot.inventory.items().filter(i=>i.name===name).reduce((a,i)=>a+i.count,0);
        if(part==='input')await f.putInput(item.type,item.metadata,1);
        else await f.putFuel(item.type,item.metadata,1);
        await bot.waitForTicks(2);check();
        if (bot.inventory.items().filter(i=>i.name===name).reduce((a,i)=>a+i.count,0)>=n)
          throw Error('transfer unconfirmed');
      } else if (['takeInput','takeFuel','takeOutput'].includes(kind)) {
        const part=kind.slice(4).toLowerCase();
        if(before[part]?.name!==name)throw Error('furnace item changed');
        await f[kind]();await bot.waitForTicks(2);check();
        if(current()[part]?.count>=before[part].count)throw Error('withdrawal unconfirmed');
      } else if (kind!=='inspect')throw Error('unknown furnace operation');
      seen={at:o.at,stamp:Date.now(),slots:current()};
      return JSON.stringify(seen.slots);
    } finally { if (bot.currentWindow===f) f.close(); }
  }
  return {options,perform,get status(){return status(furnace());}};
}
module.exports={build,gear,localRecipes};
