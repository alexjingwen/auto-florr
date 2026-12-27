'use strict';
/*
 * Mineflayer bridge：stdin JSON 行命令 → bot API；stdout 只输出 JSON 行。
 *
 * 视觉输入：prismarine-viewer 在 localhost 起一个无界面渲染服务，
 * 再用本机 Chrome 的 --headless=new 离屏截图 bot 第一人称视角到 PNG。
 * 不打开可见浏览器窗口、不启动 Minecraft 客户端、不占用用户键鼠/桌面。
 * 渲染不可用时采用体素视图，仍失败才由 Python 侧合成状态示意图。
 */
const mineflayer = require('mineflayer');
const { BotRenderer } = require('./mc_render');
const { voxelFrame } = require('./mc_voxel');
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

const bot = mineflayer.createBot({ host, port, username });

function getMcData() {
  if (bot.registry && bot.registry.blocksByName) return bot.registry;
  try { return require('minecraft-data')(bot.version); } catch (e) { return null; }
}

let spawned = false;
function localBlocksReady() {
  if (!spawned || !bot.entity || botDead || shuttingDown) return false;
  try {
    const p = bot.entity.position.floored();
    return [-1, 0, 1].every(dy => !!bot.blockAt(p.offset(0, dy, 0))?.name);
  } catch (_) { return false; }
}
async function ensureChunks() {
  const deadline = Date.now() + 8000;
  while (!localBlocksReady()) {
    if (Date.now() >= deadline || botDead || shuttingDown) return false;
    await delay(100);
  }
  return true;
}

let readySent = false;
let renderer;
let botDead = false;   // bot 断开后 fail-fast：后续命令一律立即返回 error，不再等超时
let deaths = 0;
let awaitingRespawn = false;

function markBotDead(tag, e) {
  if (botDead) return;
  botDead = true;
  try { pauseControl(); } catch (e) { warn('release', e); }
  warn(tag, e);
  send({ type: 'error', message: 'Mineflayer bot 已断开' + (e ? '：' + errText(e) : '') });
}

// 等待出生后再报告就绪，确保坐标和背包已初始化。
bot.on('spawn', () => {
  survey = null;
  spawned = true;
  awaitingRespawn = false;
  if (!readySent) {
    readySent = true;
    send({ type: 'ready' });
  }
});
bot.on('death', () => {
  deaths++;
  awaitingRespawn = true;
  pauseControl();
});
bot.on('end', () => { if (!shuttingDown) markBotDead('bot-end', '连接已结束'); });
bot.on('error', (e) => markBotDead('bot-error', e));

let renderDisabled = null;   // 环境性失败：永久缓存原因，避免每步重复等待 Chrome 超时
let renderFailures = 0;      // 暂时性失败：允许重试，累计到阈值才永久禁用
const RENDER_MAX_FAILURES = 3;
// 环境性：本机缺少依赖/组件，重试无意义；暂时性：服务抖动/截图超时/内容为空，可恢复。
const RENDER_ENV_MARKERS = ['canvas', 'prismarine-viewer', 'puppeteer-core', '未找到 Chrome', 'Cannot find module'];
const RENDER_TRANSIENT_MARKERS = ['服务未就绪', '超时', '内容为空'];

function isEnvRenderFailure(reason) {
  const s = String(reason || '');
  if (RENDER_TRANSIENT_MARKERS.some((k) => s.includes(k))) return false;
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

// 保留已安装的 26.1 本机材质渲染器；其他版本或缺依赖时走内置渲染链路。
const voxelPath = path.resolve('voxel/voxel.js');
function hasLocalRenderer() {
  return bot.version === '26.1' && fs.existsSync(voxelPath) &&
    fs.existsSync(path.join(os.homedir(), '.minecraft/versions/26.1/26.1.jar')) &&
    ['pngjs', 'adm-zip'].every(dep => fs.existsSync(path.resolve('voxel/node_modules', dep)));
}

async function renderHeadless(outPath) {
  if (hasLocalRenderer()) {
    await require(voxelPath)(bot, outPath);
    return;
  }
  if (renderDisabled) throw new Error(renderDisabled);
  if (!renderer) renderer = new BotRenderer(bot, CHROME);
  try {
    await renderer.capture(outPath);
  } catch (e) {
    const failed = renderer;
    renderer = null;
    await failed.close();
    throw e;
  }
}

// {} 仅表示成功读取的空背包。数据缺失或尚未就绪时返回 null，不把手持物再加一遍。
function inventoryCounts() {
  try {
    const items = bot.inventory?.items();
    if (!Array.isArray(items)) return null;
    const counts = Object.create(null);
    for (const item of items) {
      if (typeof item?.name !== 'string' || !item.name ||
          !Number.isSafeInteger(item.count) || item.count <= 0) return null;
      counts[item.name] = (counts[item.name] || 0) + item.count;
      if (!Number.isSafeInteger(counts[item.name])) return null;
    }
    return counts;
  } catch (_) { return null; }
}

function aliveStatus() {
  if (awaitingRespawn || bot.isAlive === false) return false;
  return Number.isFinite(bot.health) ? bot.health > 0 : null;
}

function crosshairState() {
  try {
    const block = targetBlock();
    if (block === null) return { crosshair: null, crosshairReady: true };
    const { x, y, z } = block.position;
    if (block.name && [x, y, z].every(Number.isInteger)) {
      return { crosshair: { name: block.name, position: { x, y, z } }, crosshairReady: true };
    }
  } catch (_) { /* 未加载射线接口时仍可读取方块。 */ }
  return { crosshair: null, crosshairReady: false };
}

// The only source of input is the current model packet.
const mapping = {w:'forward',s:'back',a:'left',d:'right',space:'jump',
  shift:'sneak',lshift:'sneak',rshift:'sneak',ctrl:'sprint',lctrl:'sprint',rctrl:'sprint'};
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
// Sample-and-hold only on the continuous protocol. Never re-issue an edge.
let left=false, right=false, digging=false, held=[], watchdog=null, expired=[], generation=0;
function releaseLeft(){
  if(bot.targetDigBlock) bot.stopDigging();
  digging=false;
}
// 两种控制模式共享取消逻辑，含已发回执但仍在长按的输入。
function pauseControl(){
  generation++;
  if(watchdog) clearTimeout(watchdog);
  watchdog=null;
  bot.clearControlStates();
  releaseLeft();
  if(right || bot.usingHeldItem) bot.deactivateItem();
  left=right=false;
  held=[];
}
async function execute(a) {
  const before=held.slice(), timedOut=expired;
  expired=[];
  if(watchdog) clearTimeout(watchdog);
  watchdog=null;
  const epoch=generation;
  const valid=()=>{ if(epoch!==generation) throw Error("输入已取消"); };
  if(a.continuous===true) watchdog=setTimeout(()=>{
    expired=held.slice();
    pauseControl();
  },8000);
  let done=false;

  const mouse=a.mouse||{}, dx=Number(mouse.dx)||0, dy=Number(mouse.dy)||0;
  const applied=[], ignored=new Set();
  const slices=Array.isArray(a.keys_33ms)?a.keys_33ms.slice(0,6):[];
  try {
    // Drop omitted buttons before applying a camera delta.
    const first=new Set([].concat(slices[0]||[]).map(k=>String(k).toLowerCase()));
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
      valid();
      const keys=new Set((Array.isArray(slice)?slice:[slice]).map(k=>String(k).toLowerCase()));
      const states=new Set();
      for(const k of keys){
        if(Object.hasOwn(mapping,k)) states.add(mapping[k]);
        else if(/^(one|two|three|four|five|six|seven|eight|nine)$/.test(k)){
          bot.setQuickBarSlot('one two three four five six seven eight nine'.split(' ').indexOf(k));
          applied.push({i,slot:k});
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
    if(!done || a.continuous!==true || slices.length!==6 || !held.length) pauseControl();
  }
  const released=before.filter(k=>!held.includes(k));
  return {applied,ignored:[...ignored],held:held.slice(),released,timedOut,
          idle:!applied.length && !released.length && !held.length};
}

// Describe plausible natural trees in loaded chunks. Never dig or change the world.
let survey = null;
function nearbyTrees() {
  const p=bot.entity?.position;
  if (!p || !localBlocksReady() || !bot.registry?.blocksArray || !bot.findBlocks) return [];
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
  const aim = crosshairState();
  const heldItem = bot.heldItem?.name || null;
  return {
    pos: { x: p.x, y: p.y, z: p.z },
    held: held.slice(), timedOut: expired.slice(),
    // Preserve empty slots, armor and off-hand separately from aggregate counts.
    playerSlots: bot.inventory?.slots?.map(item => item ? {
      name: item.name, count: item.count, displayName: item.displayName
    } : null) ?? null,
    hotbarStart: bot.QUICK_BAR_START,
    hotbarIndex: bot.quickBarSlot,
    experience: bot.experience,
    gameMode: bot.game?.gameMode,
    health: Number.isFinite(bot.health) ? bot.health : null,
    food: Number.isFinite(bot.food) ? bot.food : null,
    alive: aliveStatus(), deaths,
    inventory: inventoryCounts(),
    heldItem, selected: heldItem,
    dimension: bot.game?.dimension ?? null,
    gameVersion: bot.version ?? null,
    worldName: bot.game?.levelName || bot.game?.worldName || null,
    ...aim, cursor: aim.crosshair?.name || null,
    yaw: bot.entity ? bot.entity.yaw : 0,
    pitch: bot.entity ? bot.entity.pitch : 0,
    trees:nearbyTrees(),
    blocks, entities,
  };
}

function clampPitch(v) { return Math.max(-1.55, Math.min(1.55, v)); }

// 带采集约束的直控与普通输入单独处理。
const motion = { w: 'forward', s: 'back', a: 'left', d: 'right', space: 'jump',
                 shift: 'sneak', ctrl: 'sprint' };
const collectLogs = new Set(['oak_log', 'birch_log', 'spruce_log', 'jungle_log', 'acacia_log',
                             'dark_oak_log', 'mangrove_log', 'cherry_log', 'pale_oak_log']);
const slots = ['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine'];
const faces = [[0,-1,0], [0,1,0], [0,0,-1], [0,0,1], [-1,0,0], [1,0,0]];
let modelBusy = false;

function targetBlock() {
  // Mineflayer 的某些版本在 yaw 或 pitch 为零时 blockAtCursor 会漏判。
  const { position, eyeHeight, yaw, pitch } = bot.entity;
  if (!Number.isFinite(yaw) || !Number.isFinite(pitch)) throw Error('无效的机器人视角');
  const Vec3 = require('vec3');
  const dir = new Vec3(-Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch),
                       -Math.cos(yaw) * Math.cos(pitch));
  return bot.world.raycast(position.offset(0, eyeHeight || 1.62, 0), dir, 4.5);
}

function rightClick(issues) {
  const item = bot.heldItem;
  if (!item) { issues.push('RB: 手中无物品'); return; }
  if (!getMcData()?.blocksByName?.[item.name]) {
    bot.activateItem();
    return;
  }
  const block = targetBlock();
  const face = faces[block?.face];
  // forceLook:ignore 让指令同步发出，取消后绝不由异步转向补发一次放置。
  if (!face || !bot._placeBlockWithOptions) {
    issues.push('RB: 无有效放置面或当前版本不支持定向放置');
    return;
  }
  const Vec3 = require('vec3');
  return bot._placeBlockWithOptions(block, new Vec3(...face),
    { forceLook: 'ignore', swingArm: 'right' }).catch(e => issues.push('RB: ' + errText(e)));
}

function collectSatisfied(collect) {
  if (aliveStatus() !== true) throw Error('原木采集暂停：角色死亡或生命值不可读');
  const counts = inventoryCounts();
  if (counts === null) throw Error('原木采集暂停：背包不可读');
  return (counts[collect.item] || 0) >= collect.target;
}

async function digOne(first, issues, collect) {
  const b = targetBlock();
  // 仅对准同一原木或普通石头，且不破坏脚下支撑。禁止对朝向之外的方块盲挖。
  if (!first || !b || !first.position.equals(b.position) || first.name !== b.name ||
      (collect && b.name !== collect.item) ||
      !/^(?:stone|[a-z_]+_log)$/.test(b.name) || !bot.canDigBlock(b) ||
      b.position.y < Math.floor(bot.entity.position.y) || !(bot.digTime(b) <= 5000)) {
    issues.push('LB: 目标移动、不可达、非原木/石头或超出挖掘限制');
    return;
  }
  // 延迟拾取可能在本次挖掘中途才同步到背包，及时取消尚未完成的挖掘。
  let timer, interrupted = false;
  const inventory = collect && bot.inventory;
  function onInventoryUpdate() {
    try {
      if (!collectSatisfied(collect)) return;
    } catch (_) { /* 背包读数丢失同样要停止，外层会复查并报错。 */ }
    interrupted = true;
    if (bot.targetDigBlock) bot.stopDigging();
  }
  try {
    inventory?.on?.('updateSlot', onInventoryUpdate);
    await Promise.race([
      bot.dig(b, 'ignore'),
      new Promise((_, reject) => { timer = setTimeout(() => reject(Error('挖掘超时')), 5200); }),
    ]);
    return b.name;
  } catch (e) {
    if (!interrupted || !collectSatisfied(collect)) throw e;
    issues.push('采集目标已达成，取消挖掘');
    return null;
  } finally {
    clearTimeout(timer);
    inventory?.off?.('updateSlot', onInventoryUpdate);
    if (bot.targetDigBlock) bot.stopDigging();
  }
}

async function modelAction(msg) {
  const { keys, dx, dy, wheel, collect } = msg;
  if (!Array.isArray(keys) || keys.length > 6 ||
      keys.some(s => !Array.isArray(s) || s.length > 16 || s.some(k => typeof k !== 'string' || k.length > 24)) ||
      ![dx,dy,wheel].every(Number.isInteger) || Math.abs(dx) > 150 || Math.abs(dy) > 150 || Math.abs(wheel) > 10) {
    throw Error('无效直控动作');
  }
  const held = keys.length === 6 && keys.every(s => s.length === 1 && s[0] === 'lb');
  if (collect !== undefined) {
    if (!collect || !collectLogs.has(collect.item) || Object.keys(collect).length !== 2 ||
        !Number.isInteger(collect.target) || collect.target < 1 || collect.target > 64) {
      throw Error('无效原木采集目标');
    }
    if (wheel || (!held && keys.some(s => s.some(k => !Object.hasOwn(motion, k))))) {
      throw Error('原木采集仅允许转向、移动或连续六片左键挖掘');
    }
  }
  const turn = generation;
  let slices = 0;
  function check() {
    if (turn !== generation || botDead || shuttingDown) throw Error('直控已取消');
    if (!localBlocksReady()) throw Error('world_not_ready');
    return collect && collectSatisfied(collect);
  }
  const reached = () => ({ slices, targetReached: true, issues: ['采集目标已达成，取消剩余动作'] });
  if (check()) return reached();
  const issues = [];
  // Mineflayer 的 yaw 向左为正、pitch 向上为正，默认灵敏度每像素 0.15 度。
  const scale = 0.15 * Math.PI / 180;
  if (dx || dy) await bot.look(bot.entity.yaw - dx * scale, clampPitch(bot.entity.pitch - dy * scale), true);
  if (check()) return reached();
  if (wheel) bot.setQuickBarSlot(((bot.quickBarSlot - wheel) % 9 + 9) % 9);
  const hit = held ? targetBlock() : null;
  // 固定首次命中的方块，避免等待期间可变对象被世界更新覆盖。
  const first = hit && { name: hit.name, position: hit.position.offset(0, 0, 0) };
  if (collect && held && first?.name !== collect.item) {
    return { slices: 0, issues: ['LB: 准星未命中指定树种，跳过挖掘'] };
  }
  let previous = [], placing = null;
  for (const chunk of keys) {
    if (check()) return reached();
    for (const [k, v] of Object.entries(motion)) bot.setControlState(v, chunk.includes(k));
    if (previous.includes('rb') && !chunk.includes('rb') && bot.usingHeldItem) bot.deactivateItem();
    for (const key of new Set(chunk)) {
      if (previous.includes(key) || Object.hasOwn(motion, key)) continue;
      const slot = /^[1-9]$/.test(key) ? Number(key) - 1 : slots.indexOf(key);
      if (slot >= 0) bot.setQuickBarSlot(slot);
      else if (key === 'lb') bot.swingArm();
      else if (key === 'rb' && !placing) placing = rightClick(issues);
      else issues.push('不支持或冲突的按键: ' + key);
    }
    previous = chunk;
    await delay(33);
    slices++;
  }
  if (check()) return reached();
  bot.clearControlStates();
  if (bot.usingHeldItem) bot.deactivateItem();
  if (placing) await placing;
  const dug = held ? await digOne(first, issues, collect) : null;
  const targetReached = check();
  return { slices, dug, issues: [...new Set(issues)], targetReached };
}

async function handle(msg) {
  const id = msg.id;
  // bot 已断开时立即回 error，不再空等到超时。
  // stop 仍允许，保证退出时能正常回收进程。
  if (botDead && msg.type !== 'stop') {
    send({ type: 'error', id, message: 'Mineflayer bot 已断开，无法执行命令' });
    return;
  }
  let turn = generation;
  if (shuttingDown) return;
  if (modelBusy && !['pause', 'stop', 'state'].includes(msg.type)) {
    send({ type: 'error', id, message: '直控动作尚未结束' });
    return;
  }
  if (msg.type === 'state' || msg.type === 'render') {
    const readOnly = msg.type === 'state' && msg.readOnly;
    if (!localBlocksReady()) {
      // 进入未加载区块时先撤销旧动作，等待期间不沿旧路径盲走。
      if (!readOnly) pauseControl();
      turn = generation;
      const ready = await ensureChunks();
      if (generation !== turn || shuttingDown) {
        send({ type: 'cancelled', id, ok: false, reason: '控制已切换' });
        return;
      }
      if (!ready) {
        send({ type: 'error', id, message: 'world_not_ready: 脚下区块未就绪' });
        return;
      }
    }
  }
  switch (msg.type) {
    case 'input': {
      modelBusy = true;
      try {
        const result = await execute(msg.action || {});
        send({ type: 'inputResult', id, ...result });
      } catch (e) {
        send({ type: 'error', id, message: errText(e) });
      } finally {
        modelBusy = false;
      }
      break;
    }
    case 'pause':
      pauseControl();
      send({ type: 'pauseResult', id, ok: true });
      break;
    case 'model': {
      modelBusy = true;
      try {
        pauseControl();
        const result = await modelAction(msg);
        send({ type: 'modelResult', id, ok: true, ...result });
      } catch (e) {
        send({ type: 'modelResult', id, ok: false, reason: errText(e) });
      } finally {
        modelBusy = false;
        pauseControl();
      }
      break;
    }
    case 'render': {
      try {
        await renderHeadless(String(msg.path));
        renderFailures = 0;        // 成功一次即清零，暂时性失败确实可恢复
        send({ type: 'renderResult', id, ok: true, mode: 'offscreen', path: String(msg.path) });
      } catch (e) {
        const reason = errText(e);
        if (!renderDisabled) {
          warn('render', e);
          noteRenderFailure(reason);
        }
        try {
          fs.writeFileSync(String(msg.path), voxelFrame(bot));
          send({ type: 'renderResult', id, ok: true, mode: 'voxel', path: String(msg.path), reason });
        } catch (fallback) {
          fail(id, reason + ' / 体素视图不可用: ' + errText(fallback));
        }
      }
      break;
    }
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

let shuttingDown = false;
async function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  try { pauseControl(); } catch (e) { warn('pause', e); }
  try { bot.end(); } catch (e) { warn('shutdown', e); }
  const guard = setTimeout(() => process.exit(1), 3400);
  try {
    if (renderer) await renderer.close();
  } catch (e) { warn('renderer.close', e); }
  clearTimeout(guard);
  process.exit(0);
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
