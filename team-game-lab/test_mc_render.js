'use strict';
// node --test test_mc_render.js  不需要游戏、模型或 Chrome 实例。
const assert = require('node:assert/strict');
const test = require('node:test');
const zlib = require('node:zlib');
const { voxelFrame } = require('./mc_voxel');
const { BotRenderer } = require('./mc_render');

class Position {
  constructor(x, y, z) { this.set(x, y, z); }
  set(x, y, z) { Object.assign(this, { x, y, z }); }
  clone() { return new Position(this.x, this.y, this.z); }
  offset(x, y, z) { return new Position(this.x + x, this.y + y, this.z + z); }
  floored() { return new Position(Math.floor(this.x), Math.floor(this.y), Math.floor(this.z)); }
}

function fixture() {
  return {
    entity: { position: new Position(0.5, 0, 0.5), yaw: 0, pitch: 0 },
    blockAt(p) {
      if (p.y < 0) return {name: 'stone'};
      if (p.z < -3) return {name: 'oak_leaves'};
      if (p.x > 3) return {name: 'water', boundingBox: 'empty'};
      return {name: 'air', boundingBox: 'empty'};
    },
  };
}

function centerPixel(png) {
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(png.readUInt32BE(16), 1280);
  assert.equal(png.readUInt32BE(20), 720);
  const pixels = zlib.inflateSync(png.subarray(41, 41 + png.readUInt32BE(33)));
  assert.equal(pixels.length, 720 * 3841);
  const start = 360 * 3841 + 640 * 3 + 1;
  return pixels.subarray(start, start + 3);
}

test('朝北看见树叶，向右转 90 度看见水，重新取样而非复用旧帧', () => {
  const bot = fixture();
  const north = centerPixel(voxelFrame(bot));
  assert.ok(north[1] > north[0] && north[1] > north[2]);
  bot.entity.yaw = -Math.PI / 2;
  const east = centerPixel(voxelFrame(bot));
  assert.ok(east[2] > east[0] && east[2] > east[1]);
});

test('眼部区块未加载或全空时拒绝输出空白帧', () => {
  const bot = fixture();
  bot.blockAt = () => null;
  assert.throws(() => voxelFrame(bot), /区块未加载/);
  bot.blockAt = () => ({name: 'air'});
  assert.throws(() => voxelFrame(bot), /未找到可见方块/);
});

test('版本不可用时不启动或遗留浏览器', async () => {
  const viewer = new BotRenderer({ version: 'invalid' }, '/nonexistent');
  await assert.rejects(viewer.open(), /prismarine-viewer/);
  await viewer.close();
  assert.equal(viewer.browser, undefined);
  assert.equal(viewer.io, undefined);
});

// 可选集成测试只需 JS 依赖和 Chrome，用合成区块验证窗口复用与真实画面改变。
// NODE_PATH=.../node_modules MC_TEST_CHROME=1 node --test test_mc_render.js
test('离屏首帧、第二帧和回收', { skip: process.env.MC_TEST_CHROME !== '1' }, async t => {
  const fs = require('node:fs');
  const { createRequire } = require('node:module');
  const fromViewer = createRequire(require.resolve('prismarine-viewer'));
  const { Vec3 } = fromViewer('vec3');
  const version = '1.21.4';
  const Chunk = fromViewer('prismarine-chunk')(version);
  const blocks = fromViewer('minecraft-data')(version).blocksByName;
  const column = new Chunk();
  const bot = new (require('node:events').EventEmitter)();
  for (let x = 0; x < 16; x++) {
    for (let z = 0; z < 16; z++) {
      column.setBlockStateId(new Vec3(x, 63, z), blocks.grass_block.defaultState);
    }
    for (let y = 64; y < 68; y++) {
      column.setBlockStateId(new Vec3(x, y, 2), blocks.oak_log.defaultState);
    }
  }
  Object.assign(bot, {
    username: 'fixture', version, world: {getColumnAt: () => column}, entities: {},
    entity: {position: new Vec3(8, 64, 8), yaw: 0, pitch: -0.2},
  });
  const dir = fs.mkdtempSync(require('node:path').join(require('node:os').tmpdir(), 'test-view-'));
  t.after(() => fs.rmSync(dir, {recursive: true, force: true}));
  const renderer = new BotRenderer(bot, '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome');
  try {
    await renderer.capture(dir + '/first.png');
    const browser = renderer.browser;
    assert.equal(renderer.io.httpServer.address().address, '127.0.0.1');
    bot.entity.yaw = -Math.PI / 2;
    bot.emit('move');
    await renderer.capture(dir + '/second.png');
    assert.equal(renderer.browser, browser);
    assert.notDeepEqual(fs.readFileSync(dir + '/first.png'), fs.readFileSync(dir + '/second.png'));
  } finally {
    await renderer.close();
  }
  assert.equal(bot.listenerCount('move'), 0);
});
