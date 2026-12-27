'use strict';

// One model-selected interaction per request. No background policy.
module.exports = function interactions(bot) {
  let recipeCache, resources, melons;
  const blocked=new Map();
  const keyOf=at=>[at.x,at.y,at.z].join(',');
  function table() {
    return bot.findBlock({matching:bot.registry.blocksByName.crafting_table.id,maxDistance:4});
  }

  function placement() {
    const p=bot.entity.position.floored();
    for (const dy of [0,-1,1]) for (const r of [1,2]) {
      for (let x=-r;x<=r;x++) for (let z=-r;z<=r;z++) {
        if (Math.max(Math.abs(x),Math.abs(z))!==r) continue;
        const floor=bot.blockAt(p.offset(x,dy-1,z));
        if (floor?.boundingBox==='block' && bot.blockAt(p.offset(x,dy,z))?.name==='air'
            && bot.canSeeBlock(floor)) return floor;
      }
    }
  }

  function itemOptions() {
    const options=[];
    const floor=placement();
    for (const name of new Set(bot.inventory.items().map(item=>item.name))) {
      if (floor && bot.registry.blocksByName[name])
        options.push({kind:'place',name,at:floor.position});
      if (bot.registry.foodsByName[name]) options.push({kind:'eat',name});
      if (bot.heldItem?.name!==name) options.push({kind:'equip',name});
      for (const [suffix,slot] of Object.entries({helmet:'head',chestplate:'torso',leggings:'legs',boots:'feet',shield:'off-hand'}))
        if (name.endsWith(suffix)) options.push({kind:'wear',name,slot});
    }
    return options;
  }

  function craftOptions() {
    const stock=bot.inventory.items().map(i=>[i.type,i.count,i.metadata]);
    if (!stock.length) return [];
    const station=table();
    const key=JSON.stringify([stock,!!station]);
    if (key!==recipeCache?.key) {
      const options=[];
      for (const id of Object.keys(bot.registry.recipes || {}).map(Number)) {
        const recipe=bot.recipesFor(id,null,1,station)[0];
        if (!recipe) continue;
        const cost=recipe.delta.filter(d=>d.count<0).map(d=>bot.registry.items[d.id].name+'×'+(-d.count));
        options.push({kind:'craft',table:recipe.requiresTable,name:bot.registry.items[id].name,cost,count:recipe.result.count});
      }
      recipeCache={key,options};
    }
    return recipeCache.options;
  }

  // Compute possible uses from the installed game's recipe data, including modded items.
  const uses=new Map();
  for (const recipes of Object.values(bot.registry.recipes || {})) {
    for (const recipe of recipes) {
      const ids=new Set(recipe.ingredients || recipe.inShape?.flat() || []);
      if (ids.size!==1) continue;
      const ingredient=bot.registry.items[[...ids][0]]?.name;
      const output=bot.registry.items[recipe.result.id]?.name;
      if (!ingredient || !output) continue;
      if (!uses.has(ingredient)) uses.set(ingredient,new Set());
      uses.get(ingredient).add(output);
    }
  }

  const hostiles=new Set(['zombie','husk','drowned','skeleton','creeper','spider','witch','zombie_villager']);
  const ranged=new Set(['skeleton','stray','bogged','pillager','witch']);
  for (const name of ranged) hostiles.add(name);
  function threat(distance) {
    return bot.nearestEntity(e=>{
      if (!hostiles.has(e.name) || !e.position) return false;
      const p=bot.entity.position;
      const d=e.position.distanceTo(p);
      if (Math.abs(e.position.y-p.y)<4 && d<(e.name==='creeper'?Math.max(distance,13):distance)) return true;
      if (!ranged.has(e.name) || d>16) return false;
      // Ignore archers behind terrain. Only flee if the torso is exposed.
      const eye=e.position.offset(0,1.5,0);
      const ray=p.offset(0,1,0).minus(eye);
      const length=ray.norm();
      return !bot.world.raycast(eye,ray.normalize(),length);
    });
  }

  // For partial blocks the centre of a unit cube face may miss the shape.
  // Mineflayer's auto look aims at the centre. Require a real first hit there.
  function centreHit(block) {
    const eye=bot.entity.position.offset(0,bot.entity.eyeHeight||1.62,0);
    const ray=block.position.offset(.5,.5,.5).minus(eye);
    return ray.norm()>0 && ray.norm()<=4.5 &&
      !!bot.world.raycast(eye,ray.normalize(),4.5)?.position.equals(block.position);
  }
  function partial(block) {
    return block.shapes?.length>0 && (block.shapes.length!==1 ||
      block.shapes[0].some((v,i)=>v!==(i<3?0:1)));
  }
  function reachable(block) {
    return bot.canDigBlock(block) && bot.canSeeBlock(block) &&
      (!partial(block) || centreHit(block));
  }

  function actions() {
    const now=Date.now();
    for (const [key,until] of blocked) if (until<=now) blocked.delete(key);
    const p=bot.entity.position;
    const targets=new Map();
    const danger=Object.values(bot.entities).filter(e=>hostiles.has(e.name) && e.position &&
      e.position.distanceTo(p)<40);
    function add(block) {
      if (/chest|barrel|shulker_box|hopper|furnace|crafting_table|spawner/.test(block?.name)) return;
      if (!block?.diggable || block.boundingBox!=='block' || !block.canHarvest(bot.heldItem?.type ?? null)) return;
      const at=block.position;
      if (blocked.has(keyOf(at))) return;
      if (at.y<p.floored().y && at.x===Math.floor(p.x) && at.z===Math.floor(p.z)) return;
      const distance=Math.round(p.distanceTo(at.offset(.5,.5,.5))*10)/10;
      const visible=distance<5 && reachable(block);
      const unsafe=danger.some(e=>e.position.distanceTo(at)<5);
      const prior=targets.get(block.name);
      if (prior && prior.unsafe!==unsafe) {
        if (unsafe) return;
      } else if (prior && (prior.visible && !visible || prior.visible===visible && prior.distance<=distance)) return;
      targets.set(block.name,{kind:'gather',name:block.name,at,distance,visible,unsafe,
                              uses:[...(uses.get(block.name)||[])]});
    }
    for (let x=-3;x<=3;x++) for (let y=0;y<=3;y++) for (let z=-3;z<=3;z++)
      add(bot.blockAt(p.floored().offset(x,y,z)));
    if (!resources || (!resources.spots.length && Date.now()-resources.time>1500) || p.distanceTo(resources.origin)>8 || Date.now()-resources.time>45000) {
      const ids=bot.registry.blocksArray.filter(b=>/_(log|stem)$/.test(b.name)).map(b=>b.id);
      resources={origin:p.clone(),time:Date.now(),spots:bot.findBlocks({matching:ids,maxDistance:80,count:256})};
    }
    for (const at of resources.spots) add(bot.blockAt(at));
    const melon=bot.registry.blocksByName?.melon;
    if (melon && bot.food<20) {
      if (!melons || now-melons.time>15000 || p.distanceTo(melons.origin)>6)
        melons={time:now,origin:p.clone(),spots:bot.findBlocks({matching:melon.id,maxDistance:18,count:12})};
      for (const at of melons.spots) {
        const block=bot.blockAt(at);
        if (block?.name==='melon') add(block);
      }
    }
    return [...craftOptions(),...targets.values(),...itemOptions()];
  }

  async function approach(goal, fleeing=false) {
    if (!bot.pathfinder) {
      const {pathfinder,Movements}=require('mineflayer-pathfinder');
      bot.loadPlugin(pathfinder);
      const moves=new Movements(bot);
      moves.allow1by1towers=false;
      moves.allowParkour=false;
      moves.maxDropDown=1;
      moves.canDig=false;
      moves.scafoldingBlocks=[];
      for (const block of bot.registry.blocksArray) {
        if (/chest|barrel|shulker_box|hopper|crafting_table/.test(block.name)) moves.blocksCantBreak.add(block.id);
      }
      moves.entityCost=12;
      moves.liquidCost=100;
      moves.infiniteLiquidDropdownDistance=false;
      moves.blocksToAvoid.add(bot.registry.blocksByName.water.id);
      moves.exclusionAreasStep.push(block=>block?.liquid || block?.name==='water' ? 100 : 0);
      for(const name of hostiles) moves.entitiesToAvoid.add(name);
      bot.pathfinder.setMovements(moves);
    }
    const moves=bot.pathfinder.movements;
    const canDig=moves?.canDig;
    if (moves && fleeing) moves.canDig=false;
    const interrupt=fleeing ? null : setInterval(()=>{
      if (threat(8) || bot.health<=0) bot.pathfinder.setGoal(null);
    },200);
    const timer=setTimeout(()=>bot.pathfinder.setGoal(null),fleeing ? 3500 : 8500);
    try { await bot.pathfinder.goto(goal); }
    finally {
      clearTimeout(timer);
      clearInterval(interrupt);
      if (moves && fleeing) moves.canDig=canDig;
      bot.pathfinder.setGoal(null);
      bot.clearControlStates();
      if (bot.targetDigBlock) bot.stopDigging();
    }
  }

  async function perform(option, valid=()=>true) {

    const {kind,name,at}=option;
    const {goals}=require('mineflayer-pathfinder');
    async function avoidThreat() {
      if (!valid()) throw Error('expired target');
      const enemy=threat(5);
      if (!enemy) return;
      throw Error('nearby hostile; refresh target');
    }
    await avoidThreat();

    if (['place','equip','wear','eat'].includes(kind)) {
      const item=bot.inventory.items().find(i=>i.name===name);
      if (!item) throw Error('item no longer available');
      await bot.equip(item,option.slot || 'hand');
      if (kind==='eat') {
        if (!valid() || !(bot.food<20)) throw Error('food no longer needed');
        await bot.consume();
      }
      if (kind==='place') {
        await bot.placeBlock(bot.blockAt(at),at.scaled(0).offset(0,1,0));
        await bot.waitForTicks(5);
        if (bot.blockAt(at.offset(0,1,0))?.name!==name)
          throw Error('placement unconfirmed');
      }
      return kind;
    }
    if (kind==='craft') {
      const station=option.table ? table() : null;
      const recipe=bot.recipesFor(bot.registry.itemsByName[name].id,null,1,station)[0];
      if (!recipe) throw Error('recipe no longer available');
      await bot.craft(recipe,1,recipe.requiresTable ? station : null);
      return 'crafted';
    }
    if (option.unsafe) throw Error('hostile near target');
    let block=bot.blockAt(at);
    if (block?.name!==name) throw Error('target changed');
    if (!reachable(block)) {
      // A visible edge alone does not satisfy canSeeBlock, which checks
      // the ray to the centre. Route to a position that satisfies both.
      const goal=new goals.GoalLookAtBlock(at,bot.world,{reach:4});
      const end=goal.isEnd.bind(goal);
      goal.isEnd=n=>{
        if (!end(n)) return false;
        const eye=at.scaled(0).offset(n.x+.5,n.y+(bot.entity.eyeHeight||1.62),n.z+.5);
        const ray=at.offset(.5,.5,.5).minus(eye);
        return ray.norm()<=4 && bot.world.raycast(eye,ray.normalize(),ray.norm())?.position.equals(at);
      };
      try { await approach(goal); }
      catch (err) {
        blocked.set(keyOf(at),Date.now()+30000);
        throw err;
      }
    }
    await avoidThreat();
    block=bot.blockAt(at);
    if (block?.name!==name || !reachable(block)) {
      blocked.set(keyOf(at),Date.now()+30000);
      throw Error('target not in reach');
    }
    if (bot.entity.position.floored().offset(0,-1,0).equals(at)) throw Error('standing on target');
    if (/_log$/.test(name) && !bot.heldItem?.name.endsWith('_axe')) {
      const axe=bot.inventory.items().find(i=>i.name.endsWith('_axe'));
      if (axe) {
        await bot.equip(axe,'hand');
        await avoidThreat();
        if (bot.blockAt(at)?.name!==name || !reachable(block))
          throw Error('target changed while equipping');
      }
    }
    const dangerTimer=setInterval(()=>{
      if (bot.targetDigBlock && (!valid() || threat(3))) bot.stopDigging();
    },200);
    const timer=setTimeout(()=>bot.stopDigging(),8500);
    const wood=/_(log|stem)$/.test(name);
    const count=()=>bot.inventory.items().reduce((n,i)=>n+(i.name===name ? i.count : 0),0);
    const before=wood ? count() : 0;
    try { await bot.dig(block,true,partial(block)?'auto':'raycast'); }
    catch (err) {
      // Preserve the actual error and temporarily exclude only this stale location.
      if (/not in view|not in reach/i.test(err.message)) blocked.set(keyOf(at),Date.now()+30000);
      throw err;
    }
    finally { clearInterval(dangerTimer); clearTimeout(timer); }

    await bot.waitForTicks(12);
    if (bot.blockAt(at)?.name===name) throw Error('block unchanged');
    await avoidThreat();
    const nearby=e=>e.name==='item' && e.position.distanceTo(at.offset(.5,.5,.5))<2.5;
    const findDrop=()=>bot.nearestEntity(e=>nearby(e) && (!wood || e.getDroppedItem?.()?.name===name));
    let drop=findDrop();
    if (wood && !drop && count()===before) {
      await bot.waitForTicks(8);
      await avoidThreat();
      drop=findDrop();
    }
    if (wood && count()>before) return 'wood collected';
    if (drop) {
      const d=drop.position.floored();
      if (d.y>=bot.entity.position.y-2 && d.distanceTo(bot.entity.position)<=6)
        await approach(new goals.GoalNear(d.x,d.y,d.z,1));
      await bot.waitForTicks(10);
    }
    if (wood) return count()>before ? 'wood collected' : 'wood pickup unconfirmed';
    return 'block changed';
  }

  // Only use our freshly placed chest or the exact recorded deposit site.
  async function secure(valid,record,recent) {
    const count=name=>bot.inventory.items().filter(i=>i.name===name).reduce((n,i)=>n+i.count,0);
    const total=re=>bot.inventory.items().filter(i=>re.test(i.name)).reduce((n,i)=>n+i.count,0);
    const planks=()=>total(/_planks$/), logs=()=>total(/_log$/);
    const check=()=>{
      if (!valid() || threat(10) || bot.entity.isInWater || !bot.entity.onGround)
        throw Error('unsafe to store');
    };
    check();
    const registry=bot.registry.blocksByName;
    if (!registry.chest || (!recent && bot.findBlock({matching:registry.chest.id,maxDistance:18})))
      return {skip:'nearby storage'};
    const station=table();
    const needed=(count('chest') ? 0 : 8)+(station || count('crafting_table') || count('chest') ? 0 : 4);
    if (planks()+logs()*4<(recent?14:needed+12)) return {skip:'reserve'};
    async function craft(name,desk=null) {
      check();
      const id=bot.registry.itemsByName[name]?.id;
      if (!id) throw Error('unknown recipe '+name);
      const recipe=bot.recipesFor(id,null,1,desk)[0];
      if (!recipe) throw Error('missing recipe '+name);
      const n=count(name);
      await bot.craft(recipe,1,recipe.requiresTable?desk:null);
      if (count(name)<=n) throw Error('unconfirmed recipe '+name);
    }
    function sites() {
      const p=bot.entity.position.floored(), result=[];
      for (const dy of [0,1,-1]) for (const r of [2,1]) for (let x=-r;x<=r;x++) for (let z=-r;z<=r;z++) {
        if (Math.max(Math.abs(x),Math.abs(z))!==r) continue;
        const pos=p.offset(x,dy,z), floor=bot.blockAt(pos.offset(0,-1,0));
        if (floor?.boundingBox!=='block' || /leaves|log|chest|sand|gravel|table|magma|cactus/.test(floor.name)) continue;
        if (bot.blockAt(pos)?.name!=='air' || bot.blockAt(pos.offset(0,1,0))?.name!=='air') continue;
        if (bot.canSeeBlock(floor)) result.push(pos);
      }
      return result;
    }
    async function place(name) {
      check();
      const pos=sites()[0];
      if (!pos) throw Error('no safe placement');
      const item=bot.inventory.items().find(i=>i.name===name);
      await bot.equip(item,'hand');
      check();
      if (bot.blockAt(pos)?.name!=='air') throw Error('placement changed');
      await bot.placeBlock(bot.blockAt(pos.offset(0,-1,0)),pos.scaled(0).offset(0,1,0));
      await bot.waitForTicks(4);
      const block=bot.blockAt(pos);
      if (block?.name!==name) throw Error('placement not confirmed');
      return block;
    }
    let chest,result;
    if (recent) {
      const {x,y,z}=recent.at;
      if (![x,y,z].every(Number.isInteger)) return {skip:'invalid site'};
      const pos=bot.entity.position.scaled(0).offset(x,y,z);
      if (pos.distanceTo(bot.entity.position)>24 || Math.abs(y-bot.entity.position.y)>5)
        return {skip:'out of range'};
      if (Object.values(bot.entities).some(e=>hostiles.has(e.name) && e.position?.distanceTo(pos)<14))
        return {skip:'unsafe site'};
      chest=bot.blockAt(pos);
      if (chest?.name!=='chest' || chest.getProperties().type!=='single')
        return {skip:'site changed'};
      if (pos.distanceTo(bot.entity.position)>3.6 || !bot.canSeeBlock(chest)) {
        if (bot.health<12 || bot.food<12 || bot.time?.isDay===false) return {skip:'unsafe journey'};
        const {goals}=require('mineflayer-pathfinder');
        await approach(new goals.GoalLookAtBlock(pos,bot.world,{reach:3.5}));
      }
      check();
      chest=bot.blockAt(pos);
      if (chest?.name!=='chest' || chest.getProperties().type!=='single' ||
          pos.distanceTo(bot.entity.position)>4.3 || !bot.canSeeBlock(chest)) return {skip:'not accessible'};
      result={at:pos,dimension:bot.game.dimension,stored:{...recent.stored}};
    } else {
      if (sites().length<(station || count('chest') ? 1 : 2)) return {skip:'no ground'};
      for (let n=0;n<3 && planks()<needed;n++) {
        const log=bot.inventory.items().find(i=>i.name.endsWith('_log'));
        if (!log) break;
        await craft(log.name.replace(/_log$/,'_planks'));
      }
      if (!count('chest')) {
        if (!station && !count('crafting_table')) await craft('crafting_table');
        const desk=station || await place('crafting_table');
        await craft('chest',desk);
      }
      check();
      if (bot.findBlock({matching:registry.chest.id,maxDistance:18})) throw Error('container nearby');
      chest=await place('chest');
      result={at:chest.position,dimension:bot.game.dimension,stored:{}};
      record(result);
    }
    check();
    const win=await bot.openContainer(chest);
    try {
      const expected=result.stored;
      const actual={};
      for (const i of win.containerItems()) actual[i.name]=(actual[i.name]||0)+i.count;
      if (win.inventoryStart!==27 || Object.keys(actual).length!==Object.keys(expected).length ||
          Object.keys(actual).some(n=>actual[n]!==expected[n])) throw Error('storage contents changed');
      const keep={logs:1,planks:4,stick:2};
      for (const name of new Set(bot.inventory.items().map(i=>i.name))) {
        const group=name.endsWith('_log')?'logs':name.endsWith('_planks')?'planks':name==='stick'?'stick':null;
        if (!group) continue;
        const before=count(name), reserve=Math.min(keep[group],before), amount=before-reserve;
        keep[group]-=reserve;
        if (amount<1) continue;
        check();
        const item=bot.inventory.items().find(i=>i.name===name);
        await win.deposit(item.type,null,amount);
        await bot.waitForTicks(3);
        const saved=win.containerItems().filter(i=>i.name===name).reduce((n,i)=>n+i.count,0);
        if (saved!==(result.stored[name]||0)+amount || count(name)!==reserve) throw Error('unconfirmed deposit');
        result.stored[name]=saved;
        record(result);
      }
    } finally {win.close();}
    return result;
  }

  function cancel() {
    if (bot.pathfinder) bot.pathfinder.setGoal(null);
    if (bot.targetDigBlock) bot.stopDigging();
  }
  return {actions,perform,table,cancel,threat,secure};
};
