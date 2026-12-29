'use strict';
/*
 * Mineflayer bridge：stdin JSON 行命令 → bot API；stdout 只输出 JSON 行。
 *
 * 视觉输入：prismarine-viewer 在 localhost 起一个无界面渲染服务，
 * 再用本机 Chrome 的 --headless=new 离屏截图 bot 第一人称视角到 PNG。
 * 不打开可见浏览器窗口、不启动 Minecraft 客户端、不占用用户键鼠/桌面。
 * 渲染不可用时返回 ok:false，由 Python 侧用结构化世界状态合成示意图。
 */
const mineflayer = require('mineflayer');
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

function arg(name, def) {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : def;
}
const host = arg('host', '127.0.0.1');
const port = parseInt(arg('port', '25565'), 10);
const username = arg('username', 'AutoPlayBot');
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

function send(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
}
function fail(id, reason) {
  send({ type: id === undefined ? 'error' : 'renderResult', id, ok: false,
         reason: String(reason && reason.message ? reason.message : reason).slice(0, 300) });
}
function errText(e) { return String(e && e.message ? e.message : e).split('\n')[0].slice(0, 300); }
// 统一错误出口：只写 stderr，绝不污染 stdout 的 JSON 行协议
function warn(tag, e) {
  console.error('[bridge] ' + tag + ': ' + errText(e));
}
// 需要让 Python 侧知晓的失败才用它发 error JSON 行
function warnSend(tag, e) {
  warn(tag, e);
  send({ type: 'error', where: tag, message: errText(e) });
}

let viewerFactory = null;
const voxelPath = path.resolve('voxel/voxel.js');
const useVoxel = fs.existsSync(voxelPath) && fs.existsSync(path.join(os.homedir(),'.minecraft/versions/26.1/26.1.jar'));
if (!useVoxel) try { viewerFactory = require('prismarine-viewer').mineflayer; }
catch (e) { viewerFactory = null; warn('viewer-require', e); }

const bot = mineflayer.createBot({ host, port, username });
let interactions=null;
let offers=[];

let chunksReady = false;
async function ensureChunks() {
  if (chunksReady) return true;
  try {
    if (typeof bot.waitForChunksToLoad === 'function') {
      await Promise.race([
        bot.waitForChunksToLoad(),
        new Promise((resolve) => setTimeout(resolve, 8000)),
      ]);
    }
    chunksReady = true;
  } catch (e) { warn('waitForChunksToLoad', e); }
  return chunksReady;
}


let readySent = false;
let viewerPort = 38000 + (process.pid % 5000);
let viewerStarted = false;
let botDead = false;   // bot 断开后 fail-fast：后续命令一律立即返回 error，不再等超时
let shuttingDown = false;

function markBotDead(tag, e) {
  if (botDead) return;
  botDead = true;
  try {releaseAll();} catch(e) {warn('release',e);}
  warn(tag, e);
  send({ type: 'error', message: 'Mineflayer bot 已断开' + (e ? '：' + errText(e) : '') });
}

function markReady() {
  if (readySent) return;
  readySent = true;
  if (viewerFactory) {
    try {
      viewerFactory(bot, { port: viewerPort, firstPerson: true, viewDistance: 2 });
      viewerStarted = true;
    } catch (e) {
      warn('viewer-start', e);
      send({ type: 'warn', message: 'viewer 启动失败: ' + errText(e) });
    }
  }
  send({ type: 'ready' });
}
// Wait for spawn so pose and inventory are available.
let life=0;
bot.on('death',()=>{
  life++;
  offers=[];
  releaseAll();
  interactions?.cancel();
});
bot.once('spawn', () => {
  if (host === '127.0.0.1' && process.argv.includes('--survival'))
    interactions=require('./mc_interactions')(bot);
  ensureChunks().then(markReady).catch(e=>warnSend("chunks",e));
});
bot.on('end', () => { if (!shuttingDown) markBotDead('bot-end', '连接已结束'); });
bot.on('error', (e) => markBotDead('bot-error', e));

function httpAlive(url) {
  return new Promise((resolve) => {
    try {
      const http = require('http');
      const req = http.get(url, (res) => { res.resume(); resolve(res.statusCode === 200); });
      req.setTimeout(1500, () => { req.destroy(); resolve(false); });
      req.on('error', (e) => { warn('httpAlive.request', e); resolve(false); });
    } catch (e) { warn('httpAlive', e); resolve(false); }
  });
}

let renderDisabled = null;   // 环境性失败：永久缓存原因，避免每步重复等待 Chrome 超时
let renderFailures = 0;      // 暂时性失败：允许重试，累计到阈值才永久禁用
const RENDER_MAX_FAILURES = 3;
// 环境性：本机缺少依赖/组件，重试无意义；暂时性：服务抖动/截图超时/内容为空，可恢复。
const RENDER_ENV_MARKERS = ['Chrome', 'canvas', 'prismarine-viewer', '未找到'];
const RENDER_TRANSIENT_MARKERS = ['服务未就绪', '超时', '内容为空'];

function isEnvRenderFailure(reason) {
  const s = String(reason || '');
  return RENDER_ENV_MARKERS.some((k) => s.includes(k));
}

function noteRenderFailure(reason) {
  if (isEnvRenderFailure(reason)) {
    renderDisabled = reason;
    return;
  }
  // 暂时性（含未列出的未知原因）先重试，不立即永久禁用。
  renderFailures += 1;
  if (renderFailures >= RENDER_MAX_FAILURES) renderDisabled = reason;
}

async function renderHeadless(outPath) {
  if (useVoxel) {
    await ensureChunks();
    require(voxelPath)(bot,outPath);
    return;
  }
  if (renderDisabled) throw new Error(renderDisabled);
  if (!viewerFactory || !viewerStarted) throw new Error('prismarine-viewer 不可用');
  if (!fs.existsSync(CHROME)) throw new Error('未找到 Chrome headless');
  const url = `http://127.0.0.1:${viewerPort}/`;
  if (!await httpAlive(url)) throw new Error('离屏渲染服务未就绪');
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'mcview-'));
  const args = [
    '--headless=new', '--no-first-run', '--no-default-browser-check',
    '--disable-extensions', '--mute-audio', '--hide-scrollbars',
    '--enable-unsafe-swiftshader', '--use-gl=angle', '--use-angle=swiftshader',
    `--user-data-dir=${profile}`, '--window-size=1280,720',
    '--virtual-time-budget=1800', `--screenshot=${outPath}`, url,
  ];
  try {
    await new Promise((resolve, reject) => {
      const child = spawn(CHROME, args, { stdio: 'ignore' });
      const timer = setTimeout(() => { child.kill('SIGKILL'); reject(new Error('headless 截图超时')); }, 12000);
      child.on('error', (e) => { clearTimeout(timer); reject(e); });
      child.on('exit', () => { clearTimeout(timer); resolve(); });
    });
    const st = fs.statSync(outPath);
    if (st.size < 2048) throw new Error('离屏截图内容为空');
  } finally {
    try { fs.rmSync(profile, { recursive: true, force: true }); }
    catch (e) { warn('render-cleanup-profile', e); }
  }
}

// The only source of input is the current model packet.
const mapping = {w:'forward',s:'back',a:'left',d:'right',space:'jump',
  shift:'sneak',lshift:'sneak',rshift:'sneak',ctrl:'sprint',lctrl:'sprint',rctrl:'sprint',control:'sprint',shiftleft:'sneak',shiftright:'sneak',ctrlright:'sprint'};
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
// Sample-and-hold only on the continuous protocol. Never re-issue an edge.
let left=false, right=false, digging=false, held=[], watchdog=null, expired=[], generation=0;
function releaseLeft(){
  if(digging && bot.targetDigBlock) bot.stopDigging();
  digging=false;
}
function releaseAll(){
  generation++;
  if(watchdog) clearTimeout(watchdog);
  watchdog=null;
  bot.clearControlStates();
  releaseLeft();
  if(right) bot.deactivateItem();
  left=right=false;
  held=[];
}
function mcKey(token) {
  const k=String(token).toLowerCase();
  if (/^(?:digit)?[1-9]$/.test(k)) return 'one two three four five six seven eight nine'.split(' ')[Number(k.at(-1))-1];
  if (/^key[wasd]$/.test(k)) return k.slice(3);
  return k==='lmb'?'lb':k==='rmb'?'rb':k==='mmb'?'mb':k;
}
async function execute(a) {
  const before=held.slice(), timedOut=expired;
  expired=[];
  if(watchdog) clearTimeout(watchdog);
  watchdog=null;
  const epoch=generation;
  const valid=()=>{ if(epoch!==generation) throw Error("input cancelled"); };
  if(a.continuous===true) watchdog=setTimeout(()=>{
    expired=held.slice();
    releaseAll();
  },8000);
  let done=false;

  const mouse=a.mouse||{}, dx=Number(mouse.dx)||0, dy=Number(mouse.dy)||0;
  const applied=[], ignored=new Set();
  const slices=Array.isArray(a.keys_33ms)?a.keys_33ms.slice(0,6):[];
  try {
    // Drop omitted buttons before applying a camera delta.
    const first=new Set([].concat(slices[0]||[]).map(mcKey));
    if(left && !first.has('lb')) {releaseLeft();left=false;}
    if(right && !first.has('rb')) {bot.deactivateItem();right=false;}
    if(dx||dy) {
      await bot.look(bot.entity.yaw-dx*Math.PI/1200,clampPitch(bot.entity.pitch-dy*Math.PI/1200),true);
      applied.push({look:[dx,dy]});
    }
    valid();
    if(mouse.wheel) {
      bot.setQuickBarSlot(((bot.quickBarSlot-Math.trunc(mouse.wheel))%9+9)%9);
      applied.push({wheel:mouse.wheel});
    }
    for(const [i,slice] of slices.entries()){
      const keys=new Set((Array.isArray(slice)?slice:[slice]).map(mcKey));
      const states=new Set();
      for(const k of keys){
        if(Object.hasOwn(mapping,k)) states.add(mapping[k]);
        else if(/^(one|two|three|four|five|six|seven|eight|nine)$/.test(k)){
          bot.setQuickBarSlot('one two three four five six seven eight nine'.split(' ').indexOf(k));
          applied.push({i,slot:k});
        } else if (k==='mb') {
          // Survival pick-block only selects an existing hotbar item.
          if ((i===0?before:slices[i-1].map(mcKey)).includes('mb')) continue;
          const name=bot.blockAtCursor(4.5)?.name;
          const slots=bot.inventory?.slots;
          const start=bot.QUICK_BAR_START;
          const match=name&&Number.isInteger(start)&&slots ? slots.slice(start,start+9).findIndex(item=>item?.name===name) : -1;
          if(match<0) ignored.add(k);
          else {bot.setQuickBarSlot(match);applied.push({i,mb:'pick',slot:match});}
        } else if(k!=='lb' && k!=='rb') ignored.add(k);
      }
      for(const name of new Set(Object.values(mapping))) bot.setControlState(name,states.has(name));
      if(states.size) applied.push({i,held:[...states]});
      if(keys.has('lb')&&!left){
        const entity=bot.entityAtCursor(3);
        const block=bot.blockAtCursor(4.5);
        if(entity) {bot.attack(entity);applied.push({i,lb:'attack'});}
        else if(block && bot.canDigBlock(block)){
          digging=true;
          bot.dig(block,'ignore').catch(e=>{if(digging) ignored.add(errText(e));});
          applied.push({i,lb:'press',block:block.name});
        } else { bot.swingArm(); applied.push({i,lb:'swing'}); }
      }
      if(left&&!keys.has('lb')) releaseLeft();
      if(keys.has('rb')&&!right){
        const b=bot.blockAtCursor(4.5);
        if(b) await bot.activateBlock(b);
        else bot.activateItem();
        valid();
        applied.push({i,rb:b?.name||'use'});
      }
      if(right&&!keys.has('rb')) bot.deactivateItem();
      left=keys.has('lb'); right=keys.has('rb');
      held=[...keys].filter(k=>Object.hasOwn(mapping,k)||k==='lb'||k==='rb');
      await delay(33);
      valid();
    }
    done=true;
  } finally {
    if(!done || a.continuous!==true || slices.length!==6 || !held.length) releaseAll();
  }
  const released=before.filter(k=>!held.includes(k));
  return {applied,ignored:[...ignored],held:held.slice(),released,timedOut,
          idle:!applied.length && !released.length && !held.length};
}
// Describe plausible natural trees in loaded chunks. Never dig or change the world.
let survey = null;
function nearbyTrees() {
  const p=bot.entity?.position;
  if (!p || !chunksReady) return [];
  if (survey && Date.now()-survey.time<30000 && p.distanceTo(survey.origin)<5) return survey.trees;
  const ids=bot.registry.blocksArray.filter(b=>b.name.endsWith('_log') && !b.name.startsWith('stripped_')).map(b=>b.id);
  const trees=[];
  if (ids.length) {
    for (const at of bot.findBlocks({matching:ids,maxDistance:48,count:128})) {
      const base=bot.blockAt(at);
      if (!base || !['grass_block','dirt','podzol','coarse_dirt','rooted_dirt'].includes(bot.blockAt(at.offset(0,-1,0))?.name)) continue;
      if (bot.blockAt(at.offset(0,1,0))?.name!==base.name || bot.blockAt(at.offset(0,2,0))?.name!==base.name) continue;
      let leaves=0;
      for (let dy=2;dy<=7;dy++) {
        for (const [dx,dz] of [[1,0],[-1,0],[0,1],[0,-1]]) {
          if (bot.blockAt(at.offset(dx,dy,dz))?.name.endsWith('_leaves')) leaves++;
        }
      }
      if (leaves>=3) trees.push({name:base.name,x:at.x,y:at.y,z:at.z});
      if (trees.length>=6) break;
    }
  }
  survey={time:Date.now(),origin:p.clone(),trees};
  return trees;
}

function worldState() {

  const p = bot.entity ? bot.entity.position : { x: 0, y: 0, z: 0 };
  const base = Math.floor(p.y);
  const Vec3 = bot.vec3 ? bot.vec3 : require('vec3');
  const blocks = [];
  for (let dz = -4; dz <= 4; dz++) {
    for (let dx = -4; dx <= 4; dx++) {
      // y=+1 是齐头障碍（一格高的墙/树干），必须采样，否则示意图看起来像可通行空气。
      for (const dy of [-2, -1, 0, 1, 2]) {
        try {
          const b = bot.blockAt(new Vec3(Math.floor(p.x) + dx, base + dy, Math.floor(p.z) + dz));
          if (b && b.name) blocks.push({ x: dx, y: dy, z: dz, name: b.name });
        } catch (e) { warn('worldState.blockAt', e); }
      }
    }
  }
  const entities = [];
  for (const e of Object.values(bot.entities || {})) {
    if (!e.position || (e === bot.entity)) continue;
    const dx = e.position.x - p.x, dz = e.position.z - p.z;
    if (Math.abs(dx) > 10 || Math.abs(dz) > 10) continue;
    entities.push({ name: e.name || e.displayName || e.type || 'entity',
                    x: Math.round(dx), y: Math.round(e.position.y - base), z: Math.round(dz) });
  }
  return {
    safety:safety(),life, pos: { x: p.x, y: p.y, z: p.z },
    gameVersion: bot.version || null, worldName: bot.game?.worldName || null,
    health: bot.health === undefined ? 0 : bot.health,
    food: bot.food === undefined ? 0 : bot.food,
    yaw: bot.entity ? bot.entity.yaw : 0,
    pitch: bot.entity ? bot.entity.pitch : 0,
    trees:nearbyTrees(),
    workstation:interactions?.table()?.name || null,
    options:interactions ? (offers=interactions.actions()) : [],
    blocks, entities, held:held.slice(), timedOut:expired.slice(),
    // Preserve empty slots, armor and off-hand separately from the legacy item list.
    playerSlots: bot.inventory.slots.map(item => item ? {
      name: item.name, count: item.count, displayName: item.displayName
    } : null),
    hotbarStart: bot.QUICK_BAR_START,
    hotbarIndex: bot.quickBarSlot,
    experience: bot.experience,
    gameMode: bot.game?.gameMode,
    inventory: bot.inventory.items().map(i=>[i.name,i.count]),
    selected: bot.heldItem?.name || null,
    cursor: bot.blockAtCursor(4.5)?.name || null,
  };
}

function clampPitch(v) { return Math.max(-1.55, Math.min(1.55, v)); }

// Navigation may be interrupted for safety. No autonomous movement here.
let acting=false, escaping=false;
function safety() {
  const enemy=interactions?.threat(10);
  return {escaping,enemy:enemy?.name||null,night:bot.time?.isDay===false,tick:bot.time?.timeOfDay,wet:!!bot.entity?.isInWater};
}
async function handle(msg) {
  if (!interactions || !['input','perform','secure'].includes(msg.type)) return handleRequest(msg);
  if (escaping || acting || (msg.type==='input' && msg.urgent!==true && interactions.threat(9))) {
    if (msg.type!=='input') send({type:'receipt',id:msg.id,ok:false,detail:'busy or retreating'});
    else send({type:'inputResult',id:msg.id,idle:true,detail:'busy or retreating'});
    return;
  }
  acting=true;
  try { return await handleRequest(msg); }
  finally { acting=false; }
}

async function handleRequest(msg) {
  const id = msg.id;
  // bot 已断开：control/look/jump/chat/state/render 立即回 error，不再空等到超时。
  // stop 仍允许，保证退出时能正常回收进程。
  if (botDead && msg.type !== 'stop') {
    send({ type: 'error', id, message: 'Mineflayer bot 已断开，无法执行命令' });
    return;
  }
  switch (msg.type) {
    case 'secure': {
      try {
        if (!interactions || bot.game.gameMode!=='survival') throw Error('requires local survival');
        offers=[];
        const started=life;
        const folder=path.join(os.homedir(),'.dsh','team-game','logs');
        const history=path.join(folder,'mc-reserves.jsonl');
        let recent;
        if (fs.existsSync(history)) {
          const fd=fs.openSync(history,'r');
          try {
            const size=fs.fstatSync(fd).size;
            const buf=Buffer.alloc(Math.min(size,65536));
            const length=fs.readSync(fd,buf,0,buf.length,size-buf.length);
            const rows=buf.toString('utf8',0,length).trim().split('\n').slice(size>buf.length?1:0)
              .filter(Boolean).map(line=>JSON.parse(line)).filter(r=>r.port===port &&
                r.username===username && r.dimension===bot.game.dimension &&
                (r.world??null)===(bot.game.worldName??null) &&
                Date.now()-Date.parse(r.time)<3600000);
            const p=bot.entity.position;
            const distance=r=>Math.hypot(p.x-r.at.x,p.y-r.at.y,p.z-r.at.z);
            const sites=[...new Map(rows.map(r=>[JSON.stringify(r.at),r])).values()];
            recent=sites.sort((a,b)=>distance(a)-distance(b))[0];
            if (recent && distance(recent)>24 && sites.length<2 &&
                Date.now()-Date.parse(recent.time)>300000) recent=undefined;
          } finally {fs.closeSync(fd);}
        }
        const data=await interactions.secure(()=>started===life && bot.health>0 && !shuttingDown,entry=>{
          const folder=path.join(os.homedir(),'.dsh','team-game','logs');
          fs.mkdirSync(folder,{recursive:true});
          fs.appendFileSync(path.join(folder,'mc-reserves.jsonl'),JSON.stringify({
            time:new Date().toISOString(),port,username,world:bot.game.worldName,...entry})+'\n');
        },recent);
        send({type:'receipt',id,ok:true,data});
      } catch(e) {send({type:'receipt',id,ok:false,detail:errText(e)});}
      break;
    }
    case 'perform': {
      const option=Number.isInteger(msg.index) && offers[msg.index];
      offers=[];
      try {
        if (!interactions || !option || !(bot.health>0) || bot.game.gameMode!=='survival')
          throw Error('invalid or stale survival option');
        const startedLife=life;
        releaseAll();
        const detail=await interactions.perform(option,()=>life===startedLife && bot.health>0);
        if (life!==startedLife) throw Error('respawned during action');
        survey=null;
        send({type:'receipt',id,ok:true,detail});
      } catch(e) { send({type:'receipt',id,ok:false,detail:errText(e)}); }
      break;
    }
    case 'input': {
      const result=await execute(msg.action||{});
      send({type:'inputResult',id,...result});
      break;
    }
    case 'render': {
      try {
        await renderHeadless(String(msg.path));
        renderFailures = 0;        // 成功一次即清零，暂时性失败确实可恢复
        send({ type: 'renderResult', id, ok: true, path: String(msg.path) });
      } catch (e) {
        const reason = errText(e);
        warn('render', e);
        noteRenderFailure(reason); // 环境性永久禁用；暂时性最多重试 3 次
        fail(id, reason);
      }
      break;
    }
    case 'risk':
      send({type:'risk',id,data:{health:bot.health,food:bot.food,life,gameMode:bot.game.gameMode,
        safety:safety(),inventory:bot.inventory.items().map(i=>[i.name,i.count])}});
      break;
    case 'state':
      send({ type: 'stateResult', id, ok: true, data: worldState() });
      break;
    case 'stop':
      shutdown();
      break;
    default:
      break;
  }
}

function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  interactions?.cancel();
  try {releaseAll();} catch(e) {warn("release",e);}
  try {
    if (bot.viewer && typeof bot.viewer.close === 'function') bot.viewer.close();
    bot.end();
  } catch (e) { warn('shutdown', e); }
  setTimeout(() => process.exit(0), 300);
}

const readline = require('readline');
const rl = readline.createInterface({ input: process.stdin });
rl.on('line', (line) => {
  if (!line.trim()) return;
  let msg;
  try { msg = JSON.parse(line); }
  catch (e) { warnSend('bad-json', e); return; }   // warnSend 已发一条 error，不再重复
  Promise.resolve(handle(msg)).catch((e) => warnSend('handle', e));
});
rl.on('close', shutdown);
process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
