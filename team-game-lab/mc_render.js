'use strict';
// 复用 prismarine-viewer 自带的浏览器渲染器和 WorldView。其默认入口会
// 载入原生 canvas，并在所有网卡开服，这里只读所需模块，使用本机随机端口。
const { createRequire } = require('node:module');
const http = require('node:http');
const fs = require('node:fs');

class BotRenderer {
  constructor(bot, chrome) {
    this.bot = bot;
    this.chrome = chrome;
  }

  async open() {
    const bot = this.bot;
    const fromViewer = createRequire(require.resolve('prismarine-viewer'));
    const { supportedVersions } = fromViewer('./viewer/lib/version');
    // 协议不同可能连方块 ID 都不一致。不能把 26.1 的区块当 1.21.4 解码。
    if (!supportedVersions.includes(bot.version)) {
      throw new Error('prismarine-viewer 缺少版本 ' + bot.version + ' 的方块资源');
    }
    if (!fs.existsSync(this.chrome)) throw new Error('未找到 Chrome headless');
    const puppeteer = require('puppeteer-core');
    const { WorldView } = fromViewer('./viewer/lib/worldView');
    const app = fromViewer('express')();
    fromViewer('./lib/common').setupRoutes(app);
    const server = http.createServer(app);
    this.io = fromViewer('socket.io')(server);
    this.io.on('connection', socket => {
      const world = new WorldView(bot.world, 2, bot.entity.position, socket);
      const position = () => {
        const { position: pos, yaw, pitch } = bot.entity;
        socket.emit('position', { pos, yaw, pitch });
        world.updatePosition(pos).catch(e => { this.error = e; });
      };
      socket.emit('version', bot.version);
      world.listenToBot(bot);
      world.init(bot.entity.position).catch(e => { this.error = e; });
      bot.on('move', position);
      position();
      socket.once('disconnect', () => {
        bot.off('move', position);
        world.removeListenersFromBot(bot);
        this.error = new Error('离屏服务已断开');
      });
    });
    await new Promise((resolve, reject) => {
      server.once('error', reject);
      server.listen(0, '127.0.0.1', resolve);
    });
    // 仅通过管道控制专用浏览器，独立临时配置，不访问用户的 Chrome 会话。
    this.abort = new AbortController();
    const browser = await puppeteer.launch({
      signal: this.abort.signal,
      executablePath: this.chrome, headless: true, pipe: true, timeout: 10000,
      protocolTimeout: 12000, handleSIGINT: false, handleSIGTERM: false, handleSIGHUP: false,
      args: ['--mute-audio', '--hide-scrollbars', '--use-gl=angle', '--use-angle=swiftshader',
        '--enable-unsafe-swiftshader', '--disable-background-timer-throttling'],
    });
    if (this.closed) { await browser.close(); throw new Error('离屏服务已停止'); }
    this.browser = browser;
    const page = this.page = await browser.newPage();
    await page.setViewport({ width: 1280, height: 720, deviceScaleFactor: 1 });
    page.on('pageerror', err => { this.error = err; });
    // 只有前端实际绘制了几何体，才能认定首帧就绪；不能凭 PNG 大小判定。
    await page.evaluateOnNewDocument(() => {
      for (const gl of [WebGLRenderingContext, WebGL2RenderingContext]) {
        const draw = gl.prototype.drawElements;
        gl.prototype.drawElements = function (...args) {
          if (args[1] > 0) window.worldDrawn = true;
          return draw.apply(this, args);
        };
      }
    });
    await page.goto('http://127.0.0.1:' + server.address().port + '/', { timeout: 8000 });
    await page.waitForFunction(() => window.worldDrawn, { timeout: 10000 });
  }

  async capture(outPath) {
    if (!this.page) await this.open();
    if (this.error) throw this.error;
    // 等待此轮位姿更新经过浏览器绘制，避免重用上一帧文件。
    await this.page.evaluate(() => new Promise(resolve => {
      requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
    }));
    const bytes = await this.page.screenshot({ type: 'png' });
    if (this.error) throw this.error;
    if (bytes.length < 2048) throw new Error('离屏截图内容为空');
    fs.writeFileSync(outPath, bytes);
  }

  async close() {
    this.closed = true;
    if (this.abort && !this.browser) this.abort.abort();
    if (this.io) this.io.close();
    if (this.browser) {
      const child = this.browser.process();
      const timer = setTimeout(() => child?.kill('SIGKILL'), 2200);
      try { await this.browser.close(); }
      catch { child?.kill('SIGKILL'); }
      finally { clearTimeout(timer); }
    }
  }
}

module.exports = { BotRenderer };
