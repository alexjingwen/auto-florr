'use strict';
/*
 * 被动读取已加载方块，以机器人的眼睛为原点逐像素投射射线。
 * 适用于 viewer 尚不支持的协议版本。颜色只表示材质类别，没有实体、
 * HUD、客户端纹理或精细碰撞形状；日志中始终单独记作 voxel。
 */
const zlib = require('node:zlib');

function color(block) {
  const name = block.name;
  if (name.includes('water')) return 0x386abd;
  if (name.includes('lava')) return 0xed641c;
  if (block.boundingBox === 'empty' || /^(air|cave_air|void_air)$/.test(name)) return 0;
  if (/leaves|moss|grass/.test(name)) return 0x6ca045;
  if (/log|wood/.test(name)) return 0x75512b;
  if (/planks|crafting_table/.test(name)) return 0xbc945e;
  if (/dirt|mud|podzol/.test(name)) return 0x916344;
  if (/sand/.test(name)) return 0xe5da9e;
  if (/snow|ice/.test(name)) return 0xd7ecee;
  return 0x888787;
}

function chunk(tag, bytes) {
  const result = Buffer.alloc(12 + bytes.length);
  result.writeUInt32BE(bytes.length);
  result.write(tag, 4);
  bytes.copy(result, 8);
  result.writeUInt32BE(zlib.crc32(result.subarray(4, -4)), result.length - 4);
  return result;
}

// 640 × 360 条射线，每个采样点写入 2 × 2 像素，模型输入仍为 1280 × 720。
const W = 640, H = 360;
function voxelFrame(bot) {
  const { position: pos, yaw, pitch } = bot.entity;
  if (!Number.isFinite(yaw) || !Number.isFinite(pitch)) throw new Error('无效的机器人视角');
  const eye = pos.offset(0, bot.entity.eyeHeight || 1.62, 0);
  if (!bot.blockAt(eye, false)) throw new Error('眼部区块未加载');
  const sy = Math.sin(yaw), cy = Math.cos(yaw), sp = Math.sin(pitch), cp = Math.cos(pitch);
  const stride = 1 + W * 6;
  const rgb = Buffer.alloc(stride * H * 2);
  // 每帧只查询一次各体素。最多穿越 30 个格子边界，索引不会越界。
  const origin = eye.floored();
  const blockPos = origin.clone();
  const cache = new Int32Array(64 ** 3);
  let visible = 0;
  for (let j = 0; j < H; j++) {
    const v = (H - 1 - 2 * j) * 0.767 / H; // 垂直视场角 75 度
    const dy = sp + cp * v, horizontal = cp - sp * v;
    let index = 2 * j * stride + 1;
    for (let i = 0; i < W; i++) {
      const u = (2 * i + 1 - W) * 0.767 / H;
      // Mineflayer: yaw=0 朝 -Z，右侧为 +X，pitch 正值向上。
      const dx = -sy * horizontal + cy * u;
      const dz = -cy * horizontal - sy * u;
      const sx = Math.sign(dx), syStep = Math.sign(dy), sz = Math.sign(dz);
      const ax = Math.abs(1 / dx), ay = Math.abs(1 / dy), az = Math.abs(1 / dz);
      let tx = dx === 0 ? Infinity : (dx > 0 ? 1 + origin.x - eye.x : eye.x - origin.x) * ax;
      let ty = dy === 0 ? Infinity : (dy > 0 ? 1 + origin.y - eye.y : eye.y - origin.y) * ay;
      let tz = dz === 0 ? Infinity : (dz > 0 ? 1 + origin.z - eye.z : eye.z - origin.z) * az;
      let x = 0, y = 0, z = 0, shade = 1, value = 0x95c6ff;
      for (let step = 0; step < 30; step++) {
        if (tx <= ty && tx <= tz) { x += sx; tx += ax; shade = 0.76; }
        else if (ty <= tz) { y += syStep; ty += ay; shade = dy > 0 ? 0.56 : 1; }
        else { z += sz; tz += az; shade = 0.88; }
        const k = (x + 32) * 4096 + (y + 32) * 64 + z + 32;
        if (!cache[k]) {
          blockPos.set(origin.x + x, origin.y + y, origin.z + z);
          const block = bot.blockAt(blockPos, false);
          cache[k] = block ? 1 + color(block) : -1;
        }
        if (cache[k] === -1) { shade = 1; break; }
        if (cache[k] > 1) {
          value = cache[k] - 1;
          visible++;
          shade *= 1 - step * 0.009;
          break;
        }
        shade = 1;
      }
      for (let shift = 16; shift >= 0; shift -= 8) {
        rgb[index + 3] = rgb[index] = ((value >> shift) & 255) * shade;
        index++;
      }
      index += 3;
    }
    rgb.copy(rgb, (2 * j + 1) * stride, 2 * j * stride, (2 * j + 1) * stride);
  }
  if (!visible) throw new Error('视野中未找到可见方块');
  const header = Buffer.alloc(13);
  header.writeUInt32BE(W * 2);
  header.writeUInt32BE(H * 2, 4);
  header[8] = 8;
  header[9] = 2;
  return Buffer.concat([Buffer.from('89504e470d0a1a0a', 'hex'), chunk('IHDR', header),
    chunk('IDAT', zlib.deflateSync(rgb, { level: 1 })), chunk('IEND', Buffer.alloc(0))]);
}

module.exports = { voxelFrame };
