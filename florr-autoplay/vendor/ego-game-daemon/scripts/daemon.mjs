// ego-game-daemon —— 常驻后台自动游玩：截图 → VLM 决策 → 鼠标动作 → 循环。
//
// 与"让模型在脚本里自由循环"不同：这里的循环是**固定结构的脚本循环**，
// 模型只被问一次"下一步怎么走"，返回 JSON 后由脚本执行。节奏与停止条件
// 全部由脚本掌控，所以不会因为模型跑偏而挂起。
//
// 依赖（都是独立插件）：
//   ego-browser-core    浏览器 / 任务空间 / 截图 / 坐标
//   ego-game-registry   游戏定义与控制模型
//   ego-vlm-decide      提示词生成 + VLM 调用 + 动作解析

const SELF = decodeURIComponent(import.meta.url.replace(/^file:\/\//, ""));
const SCRIPTS_DIR = SELF.slice(0, SELF.lastIndexOf("/"));
export const SKILL_DIR = SCRIPTS_DIR.slice(0, SCRIPTS_DIR.lastIndexOf("/"));
const SKILLS_ROOT = SKILL_DIR.slice(0, SKILL_DIR.lastIndexOf("/"));

const core = await import(`${SKILLS_ROOT}/ego-browser-core/scripts/core.mjs`);
const pixels = await import(`${SKILLS_ROOT}/ego-browser-core/scripts/pixels.mjs`);
const { registry, resolveGame } = await import(`${SKILLS_ROOT}/ego-game-registry/scripts/registry.mjs`);
const vlm = await import(`${SKILLS_ROOT}/ego-vlm-decide/scripts/decide.mjs`);
const uiLoc = await import(`${SKILLS_ROOT}/ego-ui-locate/scripts/targets.mjs`);
const uiLayoutMod = await import(`${SKILLS_ROOT}/ego-ui-locate/scripts/layout.mjs`);
const afk = await import(`${SCRIPTS_DIR}/afk.mjs`);
const mon = await import(`${SCRIPTS_DIR}/monitor.mjs`);
// 专用文字识别（macOS Vision）：读卡名用。装不上也不影响跑 —— ocrAvailable() 为假就整条跳过。
const ocr = await import(`${SCRIPTS_DIR}/ocr.mjs`);
const { ReloadGate, loadingKickoffMs } = await import(`${SCRIPTS_DIR}/reload-gate.mjs`);
const planner = await import(`${SCRIPTS_DIR}/planner.mjs`);
// 经验曲线（等级 ↔ 经验值换算）：把经验条的"本级进度"翻译成绝对经验点数与速率。
// 没有它，"涨了 1% 经验条"在不同等级上值的经验差 120 倍，RSI 的进度没法横向比。
const xpCurve = await import(`${SCRIPTS_DIR}/xp.mjs`);
const instruct = await import(`${SCRIPTS_DIR}/instruct.mjs`);
const { createSideQueue } = await import(`${SCRIPTS_DIR}/sidetasks.mjs`);
// betterflorr 式**旁路读数**（2026-10-04）：照它插件的读数面板接一条只读旁路 ——
//   ① window.WebSocket  → 服务端推来的协议帧（在线人数 / 服时 / 顶号状态 / super ping / 服号）
//   ② canvas fillText   → 画布文字流（等级「29级」，当下降准；旧版 "Lvl" 已经没了）
// 与 betterflorr 的区别：它是 Tampermonkey 用户脚本、装进浏览器全局、AGPL 二创；
// 这里不装任何脚本、不改游戏一行代码，只走 CDP 的 Page.addScriptToEvaluateOnNewDocument
// 在**文档创建前**挂一个监听器 —— 游戏自己的处理链一个字符都没动。
// 装不上（CDP 不可用 / 页面刚崩）就当没这条旁路，主循环照走：installBfHooks 绝不抛错。
const bfRead = await import(`${SCRIPTS_DIR}/bfread.mjs`);

const fs = await import("node:fs/promises");
const os = await import("node:os");

const isCentered = (def) =>
  (def?.controls?.move || "cursor") === "cursor" && def?.controls?.characterCentered !== false;

/**
 * 补齐一份**历史** stats.json 条目里缺的字段。
 *
 * 上面那个默认值只在"这个游戏第一次跑"时生效；已经跑过的游戏会直接命中历史条目，
 * 里面没有后来才加的字段。不补的话 `gameStats.petalChanges.push(...)` 会在
 * **第一次卡组变化**时抛 TypeError，把那条 petal_change 事件整个吞掉
 * （真机第 34 步实测踩到，日志里只留一条 hud_error 和一次 deckChanges 计数）。
 *
 * 按"缺什么补什么"过一遍，并且**保留已有值** —— 别用一份干净默认值把历史覆盖掉。
 */
export function normalizeGameStats(g) {
  g.totals = {
    runs: 0, playMs: 0, steps: 0, deaths: 0, respawns: 0, restarts: 0,
    antiIdle: 0, afkSeen: 0, afkSolved: 0, petalChanges: 0,
    ...(g.totals || {}),
  };
  g.best = g.best || { level: null };
  g.levelUps = Array.isArray(g.levelUps) ? g.levelUps : [];
  g.petalChanges = Array.isArray(g.petalChanges) ? g.petalChanges : [];
  g.deathCauses = g.deathCauses || {};
  g.runs = Array.isArray(g.runs) ? g.runs : [];
  if (g.petals === undefined) g.petals = null;
  return g;
}

/**
 * 底部「花瓣栏」占比 —— 判断这一帧是不是"人已经在局内、能动"。
 *
 * **为什么需要它**：daemon 把 loading 当"等"处理（等完再截图问模型），而原来的等法是
 * `waitForTimeout(loadingWaitMs)` **无脑睡满 45 秒**。于是"模型把正常游戏画面叫成 loading"
 * 就从一个小毛病变成了大出血 —— 2026-09-19 实测某轮 27 个 loading 帧里 **22 个其实是
 * 画着角色/花瓣栏/怪物的正常画面**（见 docs 里的帧拼图），每帧白站 45 秒，
 * 整轮 loading 累计吃掉 1059 秒 = 36% 的墙钟时间（27 段，每段中位 39 秒）。
 *
 * **为什么用"花瓣栏"这个特征**：
 *   · 那是游戏自绘的 HUD（底部一排黄框花瓣槽），人在局内就一定有；标题页、加载页、
 *     连接浮层上都不存在。
 *   · **与语言无关** —— 中英文客户端一样（跟 afk.mjs 的面板闸门同一套思路，那里踩过的
 *     "别把阈值写成视口的函数"这个坑这里也避开了：条带按**比例**取，不按绝对像素）。
 *   · 跨三轮 502 帧实测分布：真·非局内帧（标题页 0.0000 / 连接中 / 黑屏）**最大 0.0259**，
 *     真·局内帧**最小 ~0.050** —— 0.030~0.050 是一段空谷，阈值落在谷底即可。
 *
 * 🔴 **取样窗在 2026-09-24 被下移过（y 0.70-0.92 → 0.80-1.00），因为卡组栏又往下挪了**。
 *    实锤过程：`petal_names` 在局内**每一帧都被跳过**，事件里 `hudFrac:0.0144 / min:0.03`
 *    而且连着三次一模一样 —— 判据已经退化成常数了。把真帧逐行扫"黄框在哪"才看清：
 *    黄框现在落在 y≈695..800（H=842，即 0.83H~0.95H），旧窗只盖到 0.92H 的上沿一点点，
 *    于是 89 帧里只有 1 帧过得了 0.03 的闸。
 *    下移后同一批真帧的分布（窗口 x0.34-0.68 / y0.80-1.00）：
 *      局内且有卡组 **0.0143 ~ 0.0393**（中位 0.0254）；标题页 **0.0000**；
 *      卡组被面板遮住 / 死亡页整页压暗（卡组还在但暗罩压低了黄）**≤ 0.0084**。
 *    谷底 = 0.0084~0.0143 → 阈值当时取 **0.011**。原来是 0.04，
 *    在新窗下 0.04 比**所有**真·局内帧都高 —— 那正是"局内也被判成不在局内"的根因。
 *
 * 🔴🔴 **2026-09-25 第二次失效，0.011 已作废 → 默认值改成 0.002。** 这是同一个坑的第三次。
 *    实锤过程（跟上次一样是"先看事件里读数连着几次一模一样"）：
 *      · 逐轮 `petal_names` 触发数 **13 → 12 → 8 → 3 → 1 → 0**，
 *        `petal_names_skipped` 同期 **3 → 33**；
 *      · 130 帧真帧按 `screen` 分组：ingame **0.0029~0.0079**（26 帧，全部低于 0.011）、
 *        loading 0.0029 —— **一个局内帧都没过闸**；
 *      · 交叉验证 `deckGeometry().probed`：ingame 里照样有 10 帧 `probed=false`，
 *        且 hudFrac 在 probed 真/假两组之间**完全重叠** → 这个判据跟"卡组栏可见"无关了；
 *      · 全屏扫暖色像素：黄框只剩屏幕左边缘和顶部，卡组栏窗内 22% 是史诗紫底色
 *        (96,32,160)、主色是草地绿 —— **槽的边框颜色/样式在 florr 更新后变了**，
 *        `c[0]>185 && c[1]>165 && c[2]<155` 这条判据在窗内几乎命中不到（0.29%）。
 *    为什么改成 0.002 而不是重修颜色判据：① 重修需要知道 florr 现在的框色，而那只能靠
 *      看图确认，我这边读图受限；② 这道闸现在的收益本来就可疑 —— `reload` 0 次、
 *      `menu_misread` 1 次/118 步，认名的防糊帧另有 `petalnames` 的多帧投票兜底（糊帧
 *      只是投票表里的一张少数派票，下一帧正常帧会赢者通吃纠正）；③ 而它的损害是确定的。
 *    0.002 只挡"窗内连一点暖色都没有"的页（记忆里标题页 = 0.0000）。
 *    ⚠️ 四条教训（累积）：① 阈值是跟着 UI 量出来的，UI 一动就得重量（别信常数）；
 *    ② 判据退化成"读数连着几次一模一样"时，先怀疑取样窗**和颜色判据**，别急着调阈值；
 *    ③ 阈值**别贴着数据下限量取**（0.011 就是照 0.0107 那几帧贴出来的，第二批帧一来就全崩）；
 *    ④ 夹具文件名里的数字（`hudbar-ingame-min-0542`）是**旧窗**下的历史值，改窗后不再复现，
 *       测试只认 `hudbar-`/`nobar-` 前缀，别拿名字里的数字当当前读数。
 *
 * 它**只回答"要不要继续傻等"**，绝不替代模型决策：醒来后照旧由模型判 screen，模型说是
 * loading 下一轮还会进 loading 分支（所以不存在"用像素判据抢模型的方向盘"的风险）。
 *
 * @returns 0~1：条带内符合"花瓣槽黄框"颜色的像素占比。
 */
export function hudBarFrac(im, opts = {}) {
  if (!im || !im.data || !im.width || !im.height) return 0;
  const W = im.width;
  const H = im.height;
  const x0 = Math.round((opts.x0 ?? 0.34) * W);
  const x1 = Math.round((opts.x1 ?? 0.68) * W);
  const y0 = Math.round((opts.y0 ?? 0.80) * H);
  const y1 = Math.round((opts.y1 ?? 1.00) * H);
  if (x1 <= x0 || y1 <= y0) return 0;
  let n = 0;
  for (let y = y0; y < y1; y++) {
    for (let x = x0; x < x1; x++) {
      const c = pixels.rgbAt(im, x, y);
      // 花瓣槽的**黄框**：R 高、G 次高、B 明显低。刻意不写"接近某个具体黄色(±tol)"——
      // 槽里画的是五颜六色的花瓣，只有框是这个颜色，用区间比用中心色稳。
      if (c && c[0] > 185 && c[1] > 165 && c[2] < 155) n++;
    }
  }
  return n / ((x1 - x0) * (y1 - y0));
}

/**
 * 纯函数：判断"这一次从非对局切回对局"要不要**重置生命计时**（lifeStartAt）。
 *
 * 抽出来的原因（2026-09-21 实测根因）：florr.io 切区域会频繁 loading，而老逻辑只要
 * 上一帧不是 ingame（loading/menu/dead 都算）就在下一帧 ingame 时把 lifeStartAt 归零。
 * 于是"刚复活还脆、需活过 panelAfterRespawnMs 才敢开面板"的窗口永远走不完 →
 * 天赋被无限期推迟（整轮 allocated:0，面板一直报"才活 0 秒"）。
 *
 * 判定：
 *   · 必须真的切回了 ingame 且之前不在对局（screen==="ingame" && !inLife）；
 *   · 且是**一条新命**才重置——genuineLifeEnd=true（真的死过一条命，dead 分支置位）
 *     或 lifeStartAt 还没起算过（首条命）。
 *   · 切区域的 loading、误判的 menu 这类**临时离开**→ 不重置，生命计时延续。
 *
 * 抽成纯函数是为了能脱离浏览器做单测（见 test-daemon.mjs）。
 */
export function isFreshLife({ screen, inLife, genuineLifeEnd, lifeStartAt }) {
  return screen === "ingame" && !inLife && (genuineLifeEnd || !lifeStartAt);
}

/**
 * 纯函数：这一帧是不是"面板/弹窗打开"（blocking）——
 * 决定要不要走关面板分支，以及**下一步要不要跳过挂机解除**（`lastPanelLikely`）。
 *
 * 为什么必须把"挂机检测浮层"从 blocking 里摘出来（2026-09-21 修）：
 * 那道闸的原始用途是"别把背包/合成面板的 UI 误判成挂机走廊"（见 handleAfk 注释）。
 * 但**挂机检测浮层本身就是个弹窗** —— 模型在 note 里写「挂机检测弹窗」完全合理，
 * 于是 `popup` 正则会命中 → lastPanelLikely=true → 下一步 `afk_skipped_panel` →
 * **跳过解除 → 超时被踢下线**。这正是"提示词与代码耦合"的一个实例：
 * 只要提示词开始让模型描述这层浮层，这条路就会被撞上。
 * 所以：note 里一旦提到挂机检测，一律**不判 blocking**，交回 afk.mjs 处理。
 * （缺一次关面板的代价是"面板多开一步"；误跳过挂机解除的代价是"被踢下线"，两者不对称。）
 *
 * @returns {{blocking:boolean, big:boolean}} big = 大面板（背包/合成/天赋/设置），用于选关闭兜底策略
 */
export function classifyPanel({ screen, note } = {}) {
  const s = typeof screen === "string" ? screen : "";
  const n = typeof note === "string" ? note : "";
  if (/挂机检测|AFK[\s_-]*Check|拖动到终点|将圆球拖动/i.test(n)) return { blocking: false, big: false };
  const big = /背包界面|背包打开|打开背包|合成界面|天赋(树)?界面|设置菜单|面板(打开|遮挡)|打开面板/.test(n);
  const popup = /弹窗|公告|教程|引导/.test(n);
  return { blocking: s === "panel" || big || popup, big };
}

/**
 * Bandit 的三个探索旋钮（RL 层在 farm↔explore 间做 ε-greedy 择优）。
 *
 * 🔴 口径：cfg 里**没给 / 给 0 都表示"用代码默认"**，所以这里按 `> 0 ? … : 默认` 解析。
 *    别改回 `??`：shell 侧没法表达"没给这个键"，未给的项一律写成 0，而 `0 ?? 默认` 取到
 *    的是 0 自己 —— eps=0 意味着**一次都不探索**，比默认还保守；而且它不报错，Bandit
 *    照常跑、日志照常出，只是再也不会试新打法。要发现"整条线看着活着却从不探索"，
 *    只能靠这里的回归测试（test-daemon.mjs 里那几条专钉这个）。
 *
 * @returns {{lr:number, eps:number, minN:number}}
 */
export function rlKnobs(cfg = {}) {
  return {
    lr: cfg.rlLr > 0 ? cfg.rlLr : 0.2,      // 学习率
    eps: cfg.rlEps > 0 ? cfg.rlEps : 0.15,  // 探索率：以 eps 的概率去试非最优打法
    minN: cfg.rlMinN > 0 ? cfg.rlMinN : 5,  // 每种打法至少采这么多样本才允许 Bandit 偏置
    learnEveryMs: cfg.rlLearnEveryMs > 0 ? cfg.rlLearnEveryMs : 300000,  // 周期学习节奏：默认 5 分钟，把屏幕经验条增量持续灌进 Q
  };
}

export async function runDaemon(cfg) {
  // 后台任务可能在 autopilot 退出后才获得执行机会。
  const deadlineMs = cfg.deadlineMs ?? Infinity;
  if (Date.now() >= deadlineMs) return { stopReason: "time_cap", steps: 0 };
  const reg = await registry();
  const { key, def } = resolveGame(reg, cfg.game);
  // spaceSuffix：多挂机路（基线 / RSI）并存时必须各自一个浏览器空间，见 core.ensureSpace
  const { task, page, reused, hygiene, urlFix } = await core.ensureSpace(key, def, { suffix: cfg.spaceSuffix });
  // 游戏站点 origin：主循环的「跑偏自愈」拿它比对当前页面 URL。解析失败就关掉这项自检
  // （宁可少一层保险，也不要因为一条坏 URL 把整轮跑挂）。
  let gameOrigin = "";
  try { gameOrigin = new URL(def.url).origin; } catch { gameOrigin = ""; }
  // 界面语言在游戏 localStorage 里的键名（2026-09-23 事故后新增）。
  // 为什么这个键必须能被代码直接写：florr.io 的界面语言**不在浏览器里**，就存在这个键里。
  // 它被外部改成 pt_BR 之后整副卡组都成了葡语名，而 `loadout.mjs::ROLE_WORDS` 只认中文+英文 →
  // 所有卡退化成"输出"、`minHeal` 这条唯一硬约束被**静默架空**（不报错），死亡率 0.64→3.05/小时。
  // 默认值是 florr 的实测键名；别的游戏在 def.storage.langKey 里写自己的（不写也不会出错）。
  const langKey = def?.storage?.langKey || "florrio_lang";
  const langWant = def?.storage?.langDefault || "zh_CN";
  // 视口一开始就钉死。见 core.pinViewport 的长注释：ego lite 的视口会随时间**减半塌缩**
  // （1910x842→955x421→478x211…），塌了以后 at() 的绝对坐标跟游戏热区对不上 ——
  // 起名页点「确定」点空、换装拖拽"没落地"。钉不住也继续跑，主循环每步还会再补一次。
  const vpPin = await core.pinViewport(page);
  console.log(`[daemon] 视口钉死 ${vpPin.ok ? `${vpPin.w}x${vpPin.h}` : `失败：${vpPin.why}`}`);

  // ---- 旁路读数：立刻装钩子（两份都装）----
  // ⚠️ 不能调 emit：emit 要到本函数后半段才定义（同样的取舍见 505 行那段注释）。
  //    所以先取结果、存进 bfInstall，等 start 事件那一段再补一条 bf_readout_install。
  // 为什么装在 ensureSpace 之后而不是主循环里：钩子必须**早于游戏建 WebSocket**才抓得到
  // 那条连接（socket 实例在页面里不可达，`window.florrio` 只有 utils）；文档级注入又只管
  // 之后的文档，所以"起空间时先注入 → 之后第一次导航自动生效"是唯一稳的路。
  // 实测活页直接 evaluate 装钩 = 0 帧（已连好的 socket 抓不到），重载后 5 条新连接全接住。
  let bfInstall = { ok: false, why: "未执行", docStart: null };
  try {
    bfInstall = await bfRead.installBfHooks(page);
    if (!bfInstall.ok) console.log(`[daemon] 旁路读数没装上：${bfInstall.why}`);
  } catch (err) {
    bfInstall = { ok: false, why: "旁路注入异常: " + String((err && err.message) || err).slice(0, 120), docStart: null };
  }

  const runId = String(Date.now());
  const dir = `${core.RUNS_DIR}/${core.safeName(key)}`;
  await fs.mkdir(dir, { recursive: true });
  const logPath = `${dir}/daemon-${runId}.jsonl`;
  const summaryPath = `${dir}/daemon-${runId}.summary.json`;
  const learnedPath = `${core.RUNS_DIR}/learned.json`;
  const statsPath = `${core.RUNS_DIR}/stats.json`;
  // ---- UI 定位的学习缓存 ----
  // 界面元素的位置（开始按钮、复活按钮、背包/天赋/合成按钮、卡组槽位…）不再只靠
  // 注册表里事先量好的数字：由 ego-ui-locate 现找（模型说"是哪个东西"、像素说"在哪"），
  // **验过的位置写进这个文件**，下次先看缓存并在它附近再校正一次。
  // 于是"这个游戏我量过一遍"这件事由 dsh 自己完成，换新游戏不必人工量坐标。
  const uiCachePath = `${core.RUNS_DIR}/ui-cache.json`;
  const uiCtx = uiLoc.makeContext({
    def, key, vlm, provider: cfg.provider, cachePath: uiCachePath,
    cache: await uiLoc.loadCacheFrom(uiCachePath),   // 上一轮学到的位置，这轮接着用
  });

  // ---- UI 区域分类（2026-09-26）----
  //
  // 像素识别的**搜索带**原来是写死的常量（探卡组："屏幕底部 y 0.76~0.995、x 0.30~0.78W"；
  // 读经验条："左上那块 0~0.26W × 0.09~0.26H"）。这些数字是某一天某一版 UI 上量的，
  // **UI 一挪就全部失手，而且是静默失手**：探不到就回落兜底常数、读不到就报 no_bar，
  // 两边都不报错，只会一直读错位置。
  //
  // 现在改成：模型先把画面切成几个**大块**（区域描述在 games.json::ui.regions），像素只在
  // 块内做细活。采信顺序是 **模型稳票 → 注册表 fallback（就是原来那段常量）→ 旧默认**，
  // 所以"模型一次都没答对"时行为与今天完全相同 —— 这是这一层敢上线的唯一理由。
  // ⚠️ `deckCells` 是**槽位几何**型区域（模型给的是每格中心点，不是 4 元组框），
  //    所以它不在 `regionSpecsFromDef` 那条表里（`sanitizeBox` 会把点列当框 → 假几何）。
  //    单独 register 一次，走 `proposeDeckCells` 那条独立通道。
  const CELLS_REGION = "deckCells";
  const cellsSpec = uiLayoutMod.deckCellsSpecFromDef(def);
  if (cellsSpec) cellsSpec.name = CELLS_REGION;
  const layout = new uiLayoutMod.LayoutTracker({
    path: `${core.RUNS_DIR}/ui-layout.json`,
    fs,
    need: Number(cfg.regionVotes) > 0 ? Number(cfg.regionVotes) : 2,
  }).register(uiLayoutMod.regionSpecsFromDef(def))
    .register(cellsSpec ? [cellsSpec] : []);
  await layout.load();
  // 🔴 配额是**每次运行**的，不是"永久"的。`attempts` 会落盘（重启后继续数），如果只累加不清零，
  //    那么历史上问满 `regionMaxAttempts` 次之后，这一整层就**再也不问模型**了 —— UI 之后真的
  //    变了也救不回来，而且日志里没有任何提示（又一个静默失效）。所以每次拉起都把配额给满。
  layout.state.attempts = 0;
  // 🔴 分组配额（`groupAttempts`）**必须一起清零**，否则它是上面这个坑的翻版、而且更狠：
  //    `attemptsIn("panel")` 会从 `ui-layout.json` 里读回上一次运行攒下的 2 →
  //    这一组的闸门从此永远为假 → 面板类区域**跨重启永久静默失效**。
  //    注意上面那条断言只钉了 `state.attempts`，钉不到这里 —— 所以这行必须有它自己的断言。
  layout.state.groupAttempts = {};
  // 两组提问**各花各的**节流时间戳（键对应 `ensureLayoutGroup` 的 `markKey`）。为什么不能共用一个：
  //   `state.lastAt` 是全局的，共用的话"刚问过 ingame"会让 minimap 那组的 TTL 分支永远命中。
  const askState = { ingame: 0, minimap: 0, talent: 0, petals: 0 };

  // 区域分类可以**单独用一个更强的模型**（2026-09-26 用户定调：「降低使用频率，提高模型大小」）。
  //
  // 为什么这一次调用值得换模型：它是全流程里**唯一**允许慢的调用 ——
  //   一轮 60 分钟只问 `regionMaxAttempts` 次（默认 2 次，间隔 `regionRetryMs`），
  //   而主决策链每一步都要等模型（那才是 122B 被移出池子的原因：106s/次 + 全局 429 放大器）。
  //   实测 3b 定位区域 **0~1/4 正确、方差极大**（`tools/probe-region-layout.mjs` 量出来的），
  //   靠投票永远攒不够票 —— 与其用弱模型问 8 次，不如用强模型问 2 次。
  //
  // ⚠️ 走单独的 provider 就是**隔离**：这条慢路绝不会占用主决策链的并发额度。
  //    名字解析不到就**回落主 provider**（并且要说出来，不许静默降级成"用错模型还看不出来"）。
  //    `none` / `off` / `-` = 显式要求"不指定"（走主 provider）。为什么需要这个：
  //    daemon.sh 那一侧用 `${REGION_PROVIDER:-local-region}` 生成 cfg，受限 shell 的 `:-`
  //    **会把空串也换成默认值** —— 所以"我要退回主 provider"只能靠一个非空哨兵值表达。
  const regionProviderRaw = String(cfg.regionProvider || "").trim();
  const regionProviderName = /^(none|off|-)$/i.test(regionProviderRaw) ? "" : regionProviderRaw;
  let regionProvider = cfg.provider;
  let regionProviderNote = "same-as-decide";
  if (regionProviderName) {
    try {
      const p = await vlm.resolveProvider(regionProviderName);
      regionProvider = { ...p, key: cfg.provider.key };   // key 只走内存，不从 providers.json 读
      regionProviderNote = p.model;
    } catch (e) {
      regionProviderNote = `resolve_failed:${regionProviderName}`;
      await emit({ event: "ui_layout_provider", ok: false, want: regionProviderName, error: String(e.message || e) });
    }
  }

  // 「连接中」可能持续很久（用户确认过），耐心值从 registry 的 timing 取，不够就兜底
  const loadingWaitMs = cfg.loadingWaitMs || def.timing?.connectMs || 25000;
  const afterStartMs = cfg.afterStartMs || def.timing?.afterStartMs || 20000;
  const loadingRestartAfter = cfg.loadingRestartAfter || 12; // 12 × 25s ≈ 5 分钟耐心

  // ---- 整页重载的限流闸门（实现见 reload-gate.mjs）----
  // 「连接中」是**等**，不是**错**。服务端繁忙/不可达时反复刷新既解决不了问题，又让日志
  // 失去信噪比（一夜实测：7 轮刷了 35 次页面、进局 0 次，真正的原因被满屏 restart 淹没）。
  // 所以所有"整页重来"统一收口到这道闸：首次放行，其后 5→10→20→40→60 分钟退避封顶。
  // 探活（probeAlive）单独负责"页面真卡死"，那条路不靠计时器。
  // 用 `> 0` 而不是 `??`：daemon.sh 会把这些键一并透传，shell 侧缺省是 0，0 表示"没配"。
  const loadingFirstReloadMs =
    Number(cfg.loadingFirstReloadMs) > 0
      ? Number(cfg.loadingFirstReloadMs)
      : loadingKickoffMs({ loadingRestartAfter, loadingWaitMs });
  const reloadGate = new ReloadGate({
    firstDelayMs: Number(cfg.reloadBackoffMs) > 0 ? Number(cfg.reloadBackoffMs) : 300000,
    maxDelayMs: Number(cfg.reloadBackoffMaxMs) > 0 ? Number(cfg.reloadBackoffMaxMs) : 3600000,
  });
  // 被闸门拦下时每次最多等这么久再回来"看一眼"（否则退避到 60 分钟时中间完全失明）
  const reloadWaitTickMs = Number(cfg.reloadWaitTickMs) > 0 ? Number(cfg.reloadWaitTickMs) : 180000;

  // 主线程探活超时。比 loadingRestartAfter 那条路快两个数量级：3s 就能判出"页面挂了"，
  // 而等模型连判 12 次 loading 要 ~5 分钟。
  // 用 `> 0` 而不是 `?? 3000`：daemon.sh 会透传这个键，shell 侧缺省是 0
  // （见 daemon.sh 里"新增任何 cfg 默认值都要一并透传"那条约定），0 表示"没配"而不是"0 毫秒"。
  const hungProbeMs = Number(cfg.hungProbeMs) > 0 ? Number(cfg.hungProbeMs) : 3000;

  // ---- 加载期的"边等边看"（判据实现见 hudBarFrac 的长注释）----
  // 阈值 0.04 是**量出来**的，不是拍的：跨三轮 502 帧汇总，非局内帧最大 0.0259、
  // 局内帧最小 ~0.050，0.030~0.050 是空谷，0.04 落在谷底。
  // 一律用 `Number(...) > 0` 而不是 `??`：daemon.sh 会把键透传过来，shell 侧缺省是 0。
  // 默认值 = 实测谷底（见 hudBarFrac 的长注释）：卡组可见 ≥0.0143 / 看不见或被压暗 ≤0.0084。
  // 取 0.011 落在谷里。⚠️ 别再用 0.04 —— 那是旧窗（y0.70-0.92）时代的数，在新窗下它比
  // **一切**真·局内帧都高，会把认名在局内整段跳过（2026-09-24 就这么白跑了一轮）。
  const hudBarMin = Number(cfg.hudBarMin) > 0 ? Number(cfg.hudBarMin) : 0.002;
  // 连续覆盖多少次"模型判 loading 但画面明明是局内"之后放弃覆盖、退回原来的长等。
  // 防的是"模型死活坚持说 loading"时被打成热循环（每次覆盖都要多一次模型往返）。
  const loadingOverrideCap =
    Number(cfg.loadingOverrideCap) > 0 ? Number(cfg.loadingOverrideCap) : 8;
  // 真·加载页的轮询间隔：醒来只为看一眼花瓣栏在不在，在就立刻交回主循环。
  const loadingPollMs = Number(cfg.loadingPollMs) > 0 ? Number(cfg.loadingPollMs) : 3000;
  //
  // ---- 专用文字识别（OCR）的开关 ----
  // ⚠️ 这里一律用 `??`（null/undefined = 没配 = 用默认），**不要**学上面那几个用
  //     `Number(...) > 0 ? ... : ...`：这三个值的"零值"本身有含义 ——
  //       · `ocrSingleConf: 0` = 不接受任何单票采信（不是"用默认 0.9"）；
  //       · `ocrScales: []`   = 只跑原尺寸一档（不是"用默认四档"）；
  //     用 `Number(...) > 0` 会把 0 和空数组一律吞成默认值，开关就永远关不掉。
  //     默认值与 ocr.mjs 内部默认**必须一致**（改一处就要改两处，两边都写了注释）。
  const ocrOn = cfg.hudOcr !== false && ocr.ocrAvailable();
  const ocrScales = cfg.ocrScales && cfg.ocrScales.length ? cfg.ocrScales : [3, 4, 5, 6];
  const ocrMinVotes = cfg.ocrMinVotes ?? 2;
  const ocrSingleConf = cfg.ocrSingleConf ?? 0.9;
  // 等级数字的识别器读数（见 monitor.readLevel 与下方记账块的长注释）——**等级的真值来源**。
  // 单独一个开关、不复用 `hudOcr`：`hudOcr` 管的是"认卡名"，关掉它是为了省一次 56 张裁剪的
  // 大开销；而这一次只要 3 张、修掉的却是 43% 的等级误报 —— 两者的取舍完全不同，不该捆一起。
  // 两个写法都认（`false` 来自 JS 调用方，`"off"` 来自 daemon.sh 的字符串插值）。
  const levelOcrOn = cfg.levelOcr !== false && cfg.levelOcr !== "off" && ocr.ocrAvailable();

  // 提示词由 vlm.decide() 每步现拼（因为要带上随时在变的知识块），这里不再预先构建一份。
  const learned = await core.readJson(learnedPath, {});

  // ---- 进阶功能：天赋树 ----
  // 天赋点是"白给"的永久属性（实测点完后花朵生命值 232 -> 302），不花掉就是浪费。
  // 所以默认开着，每 talentEveryMs 检查一次（打开面板 -> 像素找可点节点 -> 点掉 -> 关掉）。
  // 没点数时它会自己快速收手，成本很低，所以不需要更聪明的触发条件。
  const talents = await import("./talents.mjs");

  // 天赋检查间隔 300000(5 分钟) → 120000(2 分钟) → **60000(1 分钟)**。
  // 升级那一刻会立刻触发一次（见下方 level_up 分支），不必干等轮询。
  //
  // 但**轮询间隔不该是一根直线**。实测一轮下来 34 次尝试里：
  //   19 次是"没有可用天赋点"（纯空转，却付了完整的开→读→关代价）
  //   14 次是"按到已分配节点→停手"（还剩点数没花完，却要白等满一整轮）
  // 也就是说"查得更勤"本身收益很小 —— 点数只可能从升级来，没升级时勤查就是白开面板。
  // 真正要快的是**有存货没花完**的时候。所以按上一次的结果分三档：
  //
  //   talentBusyMs 上次还剩点数（没花完）→ 30 秒后就再来（这才是"提高刷新频率"该发力的地方）
  //   talentEveryMs 常规 / 读不到点数 → 60 秒
  //   talentIdleMs  上次确认 0 点且这期间没升级 → 180 秒（没货源，不必常开面板）
  //
  // ⚠️ busy 档有次数上限：连着 N 次都没花完就退回常规档。否则遇到"某节点反复误判"
  // 会每 30 秒开一次面板，把角色一直钉在原地 —— 这比漏点一次严重得多。
  const talentEveryMs = cfg.talentEveryMs ?? 60000;
  const talentIdleMs = cfg.talentIdleMs ?? Math.max(talentEveryMs * 3, 180000);
  const talentBusyMs = cfg.talentBusyMs ?? 30000;
  const talentBusyCap = cfg.talentBusyCap ?? 3;
  // 面板**没打开**时的重试间隔。实测第一轮很容易撞在"刚进对局、画面还没稳定"的时候
  // （上一次挂在 ms=10s 时 [X] 点下去面板没起来），这属于瞬时问题。要是照样把计时器
  // 推满一整轮，就得白等 5 分钟才重试 —— 所以失败时用这个短间隔。
  const talentRetryMs = cfg.talentRetryMs ?? 30000;
  let lastTalentAt = 0;
  let talentsTotal = 0;
  // 连续"还剩点数没花完"的次数（busy 档的熔断计数）。
  // 另需知道"上次确认 0 点之后有没有升过级" —— 复用下面已有的 lastLevelUpAt
  // （本条命没升级时它是 null），避免重复声明。
  let talentBusyStreak = 0;
  // "天赋流程整段抛异常"的连击数。和 talentBusyStreak 是**两件事**：
  // busy 是"面板开对了但没花完"，这个是"流程本身挂了"（例如点到禁区被判定位错误）。
  // 后者必须退避，否则会每 30 秒撞一次、把整轮步数烧光（真机踩过：56 次 / 一轮）。
  let talentFailStreak = 0;
  let lastTalentZeroAt = 0;   // 上一次**确认**背包里 0 天赋点的时刻
  let lastTalentPoints = null; // 上一次从面板里读到的天赋点数（喂给规划层当背景，null=还不知道）
  let lastBagAt = 0;          // 上一次真正"看过背包"的时刻（换装/读数值成功才记）

  // ---- 知识体系：自己的实战经验 + 外部攻略 ----
  // 提示词不再只有 games.json 里那条**手写的静态 policy**：每跑一条命就写一条经验，
  // 聚合出"升级速度基线 / 哪个等级段最容易死在哪 / 存活基线"，再和攻略一起注入每步决策。
  // 为什么强调"自己的经验"：攻略是给人类写的，写着"远离蚂蚁"但没说**你**在几级、
  // 用什么花瓣时最危险；实测数据才有这个上下文。
  const know = await import("./knowledge.mjs");
  const strategy = await import("./strategy.mjs");
  const rl = await import("./rl.mjs");        // 定量强化学习层（奖励 + 安全钉死 Bandit）
  const zones = await import("./zones.mjs");  // 地图/区域目录（给操控层注入"当前区域"上下文）
  const zonenav = await import("./zonenav.mjs");  // 区域迁移导航（overleveled 时强制走出当前区）
  // 知识块每次刷新有成本（读文件 + 聚合），不必每步都重算
  const knowledgeEveryMs = cfg.knowledgeEveryMs ?? 60000;
  let knowledgeAt = 0;
  let knowledgeBlock = "";
  let knowledgeSummary = null;      // 策略层用它算"停滞基线"
  const refreshKnowledge = async () => {
    try {
      knowledgeSummary = await know.loadSummary(key);
      knowledgeBlock = await know.buildKnowledgeBlock(key, { def });
      knowledgeAt = Date.now();
    } catch {
      knowledgeBlock = "";   // 知识层坏掉不能拖垮主循环
    }
  };

  // ---- 反思循环：让**模型自己**把这一局的教训写成一条经验（玩家 2026-09-22「让大模型积累经验」）----
  // 与"知识体系"的分工：引擎记"发生了什么"，模型写"为什么 / 下次怎么办"（见 reflection.mjs 文件头）。
  // 只在**死亡**节点反思（代价最大、信息量最密、频率天然低），再叠节流 + 本轮预算 → 对步频几乎无影响。
  // 默认开：它**只读**（只多一次模型调用 + 写一个本地文件），不改游戏里任何状态，风险低。
  const reflect = await import("./reflection.mjs");
  const reflectOn = cfg.reflect !== false;
  const reflectMinGapMs = cfg.reflectMinGapMs ?? 120000;   // 两次反思至少隔 2 分钟
  const reflectBudget = cfg.reflectBudget ?? 8;            // 每轮最多反思几次（daemon 进程 = 一轮）
  let reflectSpent = 0;
  let lastReflectAt = 0;
  let lessonCount = 0;

  // ---- 策略状态机：把"经验"变成"现在该换打法了" ----
  // 只把结论告诉模型是没用的（实测它会照一种打法打到底），所以这里显式切模式，
  // 并把模式指令放到提示词**最末尾**（注意力最强的位置）。
  const strategyDeathWindowMs = cfg.strategyDeathWindowMs ?? 600000;
  let activeMode = null;
  let modeSince = 0;
  let lastLevelUpAt = null;         // 上次升级时刻；本条命还没升过级就等于本条命起点
  const deathAt = [];               // 死亡时刻表，用来算"近期死亡次数"
  let strategyBlock = "";
  // —— 作战计划（planner.mjs）：决策层 122B 低频定，操控层每步注入 ——
  //  at = 计划制定/上次尝试的时刻（兼当失败退避）；life/mode = 计划归属的命与打法，
  //  换了任何一个都要重定（旧计划是给上一具尸体/旧打法定的）。
  let planState = { plan: null, at: 0, life: -1, mode: null, planText: "" };
  let lastScreen = null;        // 上一步模型报的 screen：只有确认在局内才谈得上"目标地点"
  let lastStrategyRes = null;   // 上一步的策略结果（给规划提示词当背景：当前打法 + 原因）
  const strategyHistory = [];       // 本局依次用过哪些打法（收尾汇报用）

  // ---- 定量强化学习（rl.mjs）：奖励 + 安全钉死 Bandit ----
  // 两条奖励信号：等级提升（每命可观测） + 卡牌效率（每次背包扫描可观测）。
  // Bandit 只学 farm↔explore 哪个赚的奖励多；cautious/rebuild/濒危 由策略层按"安全>效率"独占。
  const rlPath = `${core.RUNS_DIR}/rl.json`;
  let rlState = null;              // { Q, n }，持久化到 rl.json（跨重启不丢学习）
  let rlLastEff = null;            // 上一次观察到的效率，算扫描增量用
  let rlLastEffGain = null;        // 最近一次背包扫描的效率增量（给 planner 判"攒卡是否还在增长"）
  let rlLastEffSaturated = false;  // 上次扫描的 Δeff 是否因饱和而没计奖（只推进基线，见扫描那段）
  const rlWeights = { alpha: cfg.rlAlpha ?? 1, beta: cfg.rlBeta ?? 1, gamma: cfg.rlGamma ?? null };
  // 死亡惩罚的时间口径 γ（推导见 rl.mjs::deathGamma）。
  // 旧值 γ=4 建立在"死亡清零等级+花瓣"这条**被实测推翻**的前提上：2000 条命实测死亡→复活
  // 等级比值中位数 = 1.000（99 次里 48 次完全相同），官方 Wiki 也写明 PVE 死亡不掉花瓣。
  // 真实代价只有停机时间（实测 death→life_start 中位 46s），于是按
  //   γ = 死亡停机 60s ÷ 当局升一级的中位时长
  // 折算成"少刷几级"。等级越高、一级越慢 → γ 越小，正是"高级别不该过度保守"的数学表达。
  const rlDeathGammaFor = (level) => {
    if (Number.isFinite(rlWeights.gamma)) return rlWeights.gamma;   // 显式配置优先（--rl-gamma）
    let levelMs = null;
    try {
      // 先试"就近等级"的基线；取不到（该等级样本 <2，实测等级 27 就是这种）
      // 就退到"按样本量加权的代表值" —— 否则 γ 会掉回兜底 1，等于把旧假设请回来。
      levelMs = strategy.baselineLevelMs(knowledgeSummary, level)?.ms
        ?? strategy.representativeLevelMs(knowledgeSummary)
        ?? null;
    } catch {}
    return rl.deathGamma({ downtimeMs: cfg.deathDowntimeMs, levelMs });
  };
  // 探索旋钮：shell 层用 RL_EPS / RL_MIN_N / RL_LR / RL_LEARN_EVERY_MS 透传（见 daemon.sh 的 cfg 段）。
  const { lr: rlLr, eps: rlEps, minN: rlMinN, learnEveryMs: rlLearnEveryMs } = rlKnobs(cfg);
  let lastRlLearnAt = Date.now();   // 周期学习（经验条增量）的节奏闸门
  // 载入持久化 Q 表时先做**口径迁移/离群清洗**（rl.mjs::migrateQ）：
  //   · 口径变了（本次引入效率归一 → RL_SCHEMA 2）→ 旧 Q 与新 Q 不可比，必须重置。
  //     实测旧 rl.json 是 Q.farm=18.99 / Q.explore=17.96 / Q.cautious=−2.76e32 —— 前两个是被
  //     未归一化的 Δeff 撑起来的，最后一个是一次 3.37e33 离群读数留下的。它们既会让 Bandit
  //     比错数，又会被 describeReward 拼进提示词误导决策模型。
  //   · 口径没变 → 只把 |Q| 离谱的单臂归零，不牵连健康臂。
  let rlLoaded = null;
  try { rlLoaded = JSON.parse(await fs.readFile(rlPath, "utf8")); } catch { rlLoaded = null; }
  // ⚠️ 这里**不能**直接 `await emit(...)`：`emit` 要到本函数后半段（"逐行实时可见"那段）才定义，
  //    在它之前调用会抛 `ReferenceError: Cannot access 'emit' before initialization`（TDZ），
  //    daemon 直接起不来 —— 2026-10-01 真踩过，日志里只有一行 ReferenceError + "exited with code 1"。
  //    所以先攒成事件对象，等 emit 定义好再补发（见下面 flushRlMigration）。
  let rlMigrationEvent = null;
  {
    const mig = rl.migrateQ(rlLoaded);
    if (mig.reset || mig.dropped.length) {
      rlMigrationEvent = {
        event: "rl_q_sanitized", reset: mig.reset, reason: mig.reason, dropped: mig.dropped,
        before: rlLoaded && rlLoaded.Q ? rlLoaded.Q : null, after: mig.state.Q, schema: rl.RL_SCHEMA,
      };
    }
    rlState = mig.state;
  }
  const persistRl = async () => { try { await fs.writeFile(rlPath, JSON.stringify(rlState)); } catch {} };
  // 一条命结束（死亡或活到收尾）→ 用「等级增量 + 经验条级内进度 − 死亡惩罚」更新 Q[activeMode]
  //
  // 🔴 为什么必须把经验条接进来（2026-10-02 实测，这是"RSI 在学空气"的根因）：
  //    28 级升一级要 2600 经验，而实测速率只有 33~71 经验/小时 → 升一级要 **40~78 小时**。
  //    于是 `Δlevel`（整数级）在一条命里恒为 0（stats 里 `levelUps: []`、整轮 0 条 level_up），
  //    γ = 60s ÷ 52h ≈ 0.0003 也几乎为 0 → reward 恒为 0 → 两条臂 Q 都是 0 →
  //    Bandit 完全分辨不出 farm / explore 哪个更好。
  //    经验条是**连续**的（一条命能读出 0.01~0.03 级），把它接进来才有可学的信号。
  const rlOnLifeEnd = async (level, levelStart, died) => {
    // ⚠️ `levelStart` 可能是 null（这条命还没读到过等级，比如刚进对局就死了）。
    //    裸 `Number(null) || 0` 会把它当 0，于是"28 级 − 0 级 = 涨了 28 级"，
    //    一条 +28 的奖励直接把 Q 洗掉。取不到就从经验读数那边的整数级跳变补。
    const haveStart = Number.isFinite(Number(levelStart));
    const xd = xpCurve.xpDelta({ level: xpLifeStartLevel, pct: xpLifeStartPct },
                          { level: run.lastLevel, pct: run.xpPct });
    const lg = haveStart ? (Number(level) || 0) - Number(levelStart) : (xd.ok ? xd.levelGain : 0);
    const gamma = rlDeathGammaFor(level);   // 时间口径的死亡惩罚（不是那个被推翻的常数 4）
    const rate = xpCurve.xpRate(xd, Date.now() - lifeStartAt);
    // 用滚动基线 xpLifeStart（被下方周期学习段持续推进）作"起点"：死亡时只结算上次计奖以来的
    // 剩余增量，和周期学习段不重复计奖。无周期学习段时 xpLifeStart 仍是整条命起点，行为完全不变。
    const R = rl.lifeReward(
      { levelGain: xd.ok ? xd.levels : lg, xpGain: 0, effGain: 0, deaths: died ? 1 : 0 },
      { ...rlWeights, gamma });
    rlState = rl.updateQ(rlState, activeMode, R, rlLr);
    // gamma / 经验三件套单独落盘：奖励口径变了要能事后复算，
    // 不然"Q 为什么变负""这条命到底涨没涨经验"都没法追溯。
    await emit({
      ...rl.rewardEvent("life", activeMode, R, {
        levelGain: lg,
        xpGain: xd.ok ? xd.pctGain : 0,
        xpPoints: xd.ok ? xd.xp : null,
        xpPerHour: rate.xpPerHour,
        deaths: died ? 1 : 0,
      }, rlState),
      gamma: Number(gamma.toFixed(4)),
      xpOk: xd.ok,
      xpLevels: xd.ok ? Number(xd.levels.toFixed(5)) : null,
      xpFrom: { level: xpLifeStartLevel, pct: xpLifeStartPct },
      xpTo: { level: run.lastLevel, pct: run.xpPct },
      lifeMs: Date.now() - lifeStartAt,
    });
    await persistRl();
    // 这条命的账结完了，基线挪到当下 —— 下一条命从这儿起算。
    xpLifeStartLevel = run.lastLevel;
    xpLifeStartPct = run.xpPct;
  };
  // —— 玩家指令（instruct.mjs）：dsh 对话 → 决策模型的写方向 ——
  //  玩家在外面看着画面，可以随时插一句"去沙漠刷""别捡 Rose 了"；daemon 每步取一次，
  //  注入提示词最末尾，并回写状态（面板/CLI 看得到"已生效"回执）。
  //  ⚠️ 指令有 TTL（默认 3 分钟）：过期自动失效，避免一条忘了撤的话把模型永久拧住。
  const instructDir = instruct.instructDir(core.RUNS_DIR, key);
  let instructBlock = "";
  const instructTtlMs = Number(cfg.instructTtlMs) || instruct.DEFAULT_TTL_MS;

  // ---- 进阶功能：自动换装（选卡）----
  // 用户划的边界：**合成交给玩家，选哪 5 张上场交给 dsh**。
  // 为什么默认关：换装会改掉玩家自己的搭配，而且"拖错"不可回滚（把好卡顶掉就没了），
  // 所以必须显式 --loadout on 才做。开了之后也只做 chooseLoadout 判定为"确实更好"的改动，
  // 并且有 maxChanges 上限 —— 一轮最多动几张，避免一次把整套搭配洗掉。
  const loadoutMod = await import("./loadout.mjs");
  const petalStatsMod = await import("./petalstats.mjs");
  const review = await import("./review.mjs");
  // 换装（卡组）检查间隔：600000(10 分钟) → 240000(4 分钟)。
  // 注意下面还有"只在刚复活时换"的门槛，所以查得勤不等于换得勤 —— 不会站着挨打。
  const loadoutEveryMs = cfg.loadoutEveryMs ?? 240000;
  // 和天赋一样的"短重试"思路：失败时别把计时器推满一整轮，30s 后再来
  const loadoutRetryMs = cfg.loadoutRetryMs ?? 30000;
  let lastLoadoutAt = 0;
  let rlDecisionNo = 0;       // 强化学习/反局部最优：单调步计数，供 chooseMode 周期性强制探索
  let loadoutTotal = 0;
  let loadoutWaiting = false;   // 已经提示过"在等新的一条命"，避免每步都刷日志

  // ---- 进阶：读花瓣战斗数值（点开每朵的详情面板，让模型读 伤害/生命 等）----
  // 和配装同源的"站着不动开背包"窗口：挑刚复活、附近怪最少时做。
  // 只读不改 —— 它只点击（不拖拽），绝不动玩家的卡组，所以风险远低于配装。
  // 默认**关**：要显式 --petal-stats on。feature 还没在真帧上验证过点击序列，开着会多一轮
  // 开背包 + 每朵一次点击 + 一次 VLM 读数，先小范围确认详情面板位置再长期开。
  const petalStatsEveryMs = cfg.petalStatsEveryMs ?? 600000;   // 默认 10 分钟扫一次
  const petalStatsRetryMs = cfg.petalStatsRetryMs ?? 60000;
  let lastPetalStatsAt = 0;
  let petalStatsTotal = 0;

  // ---- 进阶：统计背包里所有卡牌的数量 + 稀有度（只读、不动卡组）----
  // 比 petal-stats 更轻：只认每格"名字 + 稀有度"，不点开详情面板、不逐张读数。
  // 默认**关**：要显式 --bag-inventory on。它仍要开背包、站着不动读图，且消耗 VLM 认名。
  // 时机纪律 2026-10-01 改：不再追"刚复活"（无死亡惩罚，见 3060 那段长注释），
  // 只保 panelSafe + 死亡宽限 —— 判定抽在 petalstats.bagInventoryDue（纯函数、可单测）。
  const bagInventoryEveryMs = cfg.bagInventoryEveryMs ?? 600000;   // 默认 10 分钟扫一次
  const bagInventoryRetryMs = cfg.bagInventoryRetryMs ?? 60000;
  let lastBagInventoryAt = 0;
  let bagInventoryTotal = 0;
  // 🔴 规划层连续说"本阶段不查看背包"的次数。不传进 bagInventoryDue 的话，
  //    BAG_REFUSAL_CAP 那道升级闸永远读不到 refusals（恒 0），抬闸逻辑形同虚设 ——
  //    现场 50 分钟 0 次扫描就是这个原因（旧码只传了 bagWant/bagWhy，没传计数）。
  //    只在 kind === "planner" 时累加，扫成功立刻清零；danger/death_page/not_yet 不算决策层的锅。
  let bagRefusals = 0;
  // 上一次「扫了但没读到」的时刻（背包没开 / 读不出格子）。用它走 retryMs 退避重扫，
  // 而不是把 10 分钟节奏整体顺延 —— 否则一次失败就是十分钟的静默黑窗。
  let lastBagFailAt = 0;

  // ---- 区域地图：认出"现在在哪个区域"，按区域累计停留/升级/死亡 ----
  //
  // 分工（2026-09-26 改版）：**像素判"变没变"，专用识别器判"叫什么"，模型只兜底**。
  //   ① 像素指纹**从没**用来聚区域 —— 实测同一区域名的多次渲染会亚像素抖动（字重/抗锯齿/缩放），
  //      同区域 IoU 从 50% 到 100% 都有，而不同区域之间最高能到 87%：
  //      **簇内簇间分布重叠，不存在干净阈值**（详见 zone.mjs 文件头）。它只用来**省一次读数**。
  //   ② 命名先走 `readZoneName`（ocr.mjs 的 macOS Vision，多尺度投票）——
  //      屏幕上印着的那几个字是**位置类事实**，就在 `zoneProbe` 探到的那 68×15 里。
  //      2026-09-26 七张真帧实测识别器 6/6 全对；而旧路径（每步都问模型）线上有 **82% 答 null**。
  //   ③ 识别器读不出才**退回模型**（`nameZone`，旧行为逐字保留）= 退化等价的开关。
  //   再加**周期复核**（默认 10 分钟强制重读一次），把像素去重的误判关进 10 分钟的笼子里。
  const zoneMod = await import("./zone.mjs");
  const zoneTracker = zoneMod.zoneTracker({ sameMin: cfg.zoneSameMin ?? 0.92 });
  const zoneLedger = zoneMod.zoneLedger();
  // ★ 区域层里"小地图面板"那一条的名字（`games.json::ui.regions.minimap`）。
  //   为什么要把它交给模型（2026-09-26 用户定调"先交个模型来和代码投票，后面换地图后就会有变化"）：
  //   那两个写死的名字框是**照着今天这套 UI 量的**，地图/UI 一挪家就双双落空（`no_name_row`），
  //   而那时候只能靠人来改常数。多一个模型框当候选 = 那时候有路可走。
  //   🔴 但**它不是决定权**：`zoneProbe` 拿它推出名字行之后还要过墨迹闸，不合格就落回写死候选 ——
  //      "模型答错"退化成本层不存在，只是没有这一层。代价为 0 是它敢上线的唯一理由。
  const ZONE_REGION = "minimap";
  // ★ 面板类区域的两条名字（`games.json::ui.regions`）。**按需问**的那一对，理由与 ZONE_REGION
  //   同类但更极端：这两块只在**面板开着的那一帧**才可能被模型答对，而天赋面板一局只开几分钟、
  //   详情面板只在扫描那几秒存在。放进主循环随同一次提问发出去，就等于"在游戏里 99% 的时间
  //   问一个屏幕上不存在的东西" → 永远攒不到票 → 见 `games.json` 里每条面板区域的 `$groupComment`。
  //
  //   为什么这两条可以交给模型（对比 `minimap` 那条的判据是一样的：模型答错 → 退化成本层不存在）：
  //     · `TALENT_REGION` → 天赋**节点搜索带**：`findNodeBlobs` 只把它当搜索范围，框大只是多扫
  //       一点、框小只是少几个候选，两边都不会静默读错位置；
  //     · `PETAL_REGION`  → 详情面板**裁剪框**：框错的表现是模型读到 null、`petals.json` 一直空，
  //       而那本来就是"位置没量准"时的既有失败模式，扫描下一轮会再试。
  //   ⚠️ 反过来，`def.talents.panel.box` / `def.backpack.panel.box` **不在这批里**：它们参与的是
  //      "面板开没开"的**判定**，把框交给模型意味着把判定口径也交出去 —— 而"采纳一个更大的框"
  //      会放大颜色计数口径，2026-09-18 背包那条就是这么在海水中翻车的（详见 games.json 里的
  //      `$tolWhy`）。那条路要动的是"minPx 也从绝对像素变成相对占比"，得单独标定一轮真帧。
  const TALENT_REGION = "talentNodes";
  const PETAL_REGION = "petalStats";
  // 跨轮累计：上一轮去过的区域 + 待了多久，读进来接着算
  const zonePath = `${dir}/zones.json`;
  try {
    const prev = JSON.parse(await fs.readFile(zonePath, "utf8"));
    zoneLedger.load(prev.zones || []);
  } catch { /* 第一次跑没有文件，正常 */ }
  const zoneEveryMs = cfg.zoneEveryMs ?? 15000;
  const zoneRecheckMs = cfg.zoneRecheckMs ?? 600000;   // 周期复核：10 分钟
  let zoneAt = 0;
  let zoneNamedAt = 0;
  let zoneCurrent = null;       // 当前区域名（null = 还没认出来）
  // ---- 区域迁移导航（2026-10-07）----
  // 决策层已经会判出「29 级在花园是 overleveled、该搬去沙漠」，但 3B **走不出去**：
  // 它要么原地待机，要么被下面的 anti-idle 随机打向中心附近（半径 0.32、每步换方向）。
  // 这里补一层：进入迁移后**连续多步把 aim 顶到同一方向的边缘**，让角色一路走出边界，
  // 直到 zoneCurrent 变成另一个具体区域才收工。纯逻辑在 zonenav.mjs（有离线套件）。
  let zoneNav = null;           // 当前迁移计划（null = 没在迁移）
  let zoneNavAttempt = 0;       // 第几次尝试（超时/放弃后换下一个罗盘方向）
  // 2026-10-09：区域名识别彻底失效（只剩匿名 区域#N）→ zoneCurrent 永远 null → planExit 永返回
  // null → 区域迁移导航永不触发 → bot 卡在 0-XP 区。这里加一条"不依赖区域名"的兜底：
  // run.xpPct 连续冻结（没创新高）超过阈值 → 判定卡在 0-XP 区 → 按等级强制搬迁。
  let maxXpPct = null;          // 见过的最高 xpPct —— 任何进展都会刷新
  let lastXpProgressAt = Date.now();  // 上次"有任何进展"的时刻（升级/换花瓣/XP 创新高都算）；开局即现在，8 分钟无进展倒计时从启动算
  let xpFreezeMs = 0;           // 距上次进展的时长
  let xpGainingNow = false;      // 本帧 xpPct 是否创了新高（喂给 advance 作到达信号）
  const STUCK_RELOCATE_MS = cfg.stuckRelocateMs ?? 8 * 60 * 1000;  // 8 分钟 XP 不动 → 强制搬迁
  let zoneCalls = 0;            // 这一轮**为认区域**问了模型几次（识别器优先之后 = 兜底次数，成本可见）
  // ---- 区域名识别器的对账表（2026-09-26 加：识别器优先，模型只在识别器读不出时兜底）----
  // 🔴 声明必须与用处**同批**落地：这几个计数器曾经"只有使用没有声明"过一次（见 levelOcr 那段的注释），
  //    而 ES module 是严格模式，`zoneOcrTried += 1` 会抛 ReferenceError → 外面 try 吞掉 → **整步失败**。
  //    `test-layout.mjs` 里有静态守卫按"复合赋值的目标"逐个回查声明，别再让它漂。
  let zoneOcrTried = 0, zoneOcrOk = 0, zoneOcrMiss = 0, zoneOcrErrors = 0;
  const zoneKnown = new Set();  // 见过的区域名，喂给模型当参考（帮它认字）
  // 死亡也要记到"死在哪个区域" —— 但死亡那一刻**不在**那个区域了（画面已经是结算页），
  // 所以要记住"死之前最后待的区域"，由死亡分支去 bump。
  let zoneBeforeLeave = null;

  // ---- 「模型看一眼」：**纯诊断，绝不参与分支** ----
  //
  // 与 talents/loadout 里那层"复核"刻意不同：复核层会**改结论**（冲突时以模型为准），
  // 这一层**只记证据** —— 它返回什么都不改变 bot 的行为，所以它答得再离谱也不会让 bot 变瘸。
  //
  // 为什么需要（2026-09-19）：自愈链上最贵的动作是**整页重载**（直接作废这一轮），
  // 而重载前后手上只有像素判据 + 我们自己的屏幕分类，**没有第二意见**。
  // 那一轮 4 份日志里 `level_up_rejected` 66 次（屏幕跑偏后从别的网页上读 HUD）、`restart` 10 次，
  // 全都只有结论、没有证据。这一条补的就是证据：事后能直接看到"重载前模型看到的是什么"。
  //
  // 预算：每轮最多 `diagBudget` 次（默认 8，设 0 即关闭）、两次之间至少隔 `diagMinGapMs`（默认 5s）。
  // 为什么必须封顶：主循环本来就是 **14.4s/步，而且那个节奏是被模型延迟撑出来的**——
  // 往高频路径上再塞模型调用只会让每一轮都变慢，不会让它更稳（见 SKILL.md 的选点依据）。
  const diagBudget = Number(cfg.diagBudget) >= 0 ? Number(cfg.diagBudget) : 8;
  const diagMinGapMs = Number(cfg.diagMinGapMs) > 0 ? Number(cfg.diagMinGapMs) : 5000;
  let diagUsed = 0;
  let diagAt = 0;
  const diagnoseFrame = async (why, i, { img: pre } = {}) => {
    if (diagBudget <= 0 || diagUsed >= diagBudget) return null;
    if (Date.now() - diagAt < diagMinGapMs) return null;
    diagAt = Date.now();
    diagUsed += 1;
    try {
      let im = pre || null;
      if (!im) {
        const s2 = await core.shot(page, key, `diag${i}`);
        im = pixels.decodePng(await fs.readFile(s2.screenshot));
      }
      const r = await review.reviewScreenKind(vlm, cfg.provider, im, {});
      await emit({
        event: "frame_diag", i, why,
        kind: r?.kind ?? null, answered: r ? 1 : 0,
        used: diagUsed, budget: diagBudget,
      });
      return r;
    } catch (err) {
      // 诊断自己绝不能变成故障源：任何异常都只记一条，不冒泡、不影响主循环
      try {
        await emit({ event: "frame_diag_error", i, why, error: String(err?.message || err).slice(0, 160) });
      } catch { /* 连记账都失败就算了 */ }
      return null;
    }
  };

  const t0 = Date.now();
  const endAt = Math.min(t0 + (cfg.maxMs ?? Infinity), deadlineMs);
  let restarts = 0;
  let steps = 0;
  let menuStreak = 0;
  let deadStreak = 0;
  let loadingStreak = 0;
  let dismissStreak = 0;
  let loadingSince = 0;                   // 本轮「连接中」从何时开始（0 = 不在 loading）；用来攒"耐心"
  let loadingOverrideStreak = 0;          // 连续"判 loading 但画面明明是局内"的次数，用来封顶防热循环
  let hungStreak = 0;                     // 连续"主线程挂死"次数；连着重载也救不回来时按它退避
  const dismissCap = cfg.dismissCap || 8; // 同一个浮层最多点 8 次，防死循环
  const inertClicks = [];                 // 试过、确认点不动的浮层坐标（跨轮持久化，见下方预置）
  const inertCap = 32;                    // 上限：预置+新增都不能无限涨，否则误伤面越来越大
  let lastClickAt = null;
  let clickRepeat = 0;
  let centerStreak = 0;                   // 连续多少步 aim 贴在中心（站着不动）
  let prevLevel = null;                   // 上一个观测到的等级，用来判定升级
  // 鼠标当前位置（0..1）—— 给模型一个"看得见"的已知参照点，它才能发现自己坐标的系统性偏移
  // （实测：缓存的开始按钮 [0.4613,0.3646] 与模型自述的 [0.53,0.51] 差了约 15%）。
  let cursorAt = [0.5, 0.5];
  let dangerStreak = 0;                   // 连续多少步被模型判定为"几秒内会死"
  const hazardDanger = cfg.hazardDanger ?? 0.7;   // danger 到多少算"紧急、必须停手"
  let lastDanger = 0;                     // 上一步模型报的危险度（开面板前拿它判断安不安全）
  // 开"天赋/背包"这类面板时人是站着不动、而且看不见战场的，比正常打架更脆弱。
  // 所以门槛比 hazardDanger 更严：模型只要说"有点危险"就不开，等它说安全了再说。
  const panelDanger = cfg.panelDanger ?? 0.35;
  // ---- 每条命（life）的口径 ----
  // 踩过的坑：死亡事件原来用 `Date.now() - t0`，也就是**距本轮运行起点**的时间。
  // 一局死两次时，第二条命的"存活时长"会把第一条命的时间也算进去，越死越长。
  // 而"存活多久 / 多久升一级"正是策略要依赖的核心指标，必须在每次复活时重置。
  let lifeStartAt = t0;
  lastLevelUpAt = t0;   // 本条命还没升过级时，"距上次升级"从本条命起点算起
  let lifeStartLevel = null;              // 本条命开始时的等级（升级速度的分母）
  // ★ 本条命开始时的**经验条读数**（等级 + 本级进度）。RL 的经验增量 = 这条命的
  //   「现在 − 起点」，所以每条命结束结算后必须把基线挪到当下（见 rlOnLifeEnd 末尾），
  //   否则第二条命会把第一条命涨过的经验再算一遍 —— 重复计奖，Q 被一路抬高。
  let xpLifeStartLevel = null;
  let xpLifeStartPct = null;
  // "这一条命"有没有真正开始计时（角色已经站进对局里）。
  // 踩过的坑（真机 50 分钟一轮、配装一次都没跑起来）：lifeStartAt 原来只在
  //   ① 本轮运行起点 ② 死亡页面点复活 ③ 死亡页取消后的整页重开
  // 三处赋值，**唯独漏了"启动 → 加载 → 登录 → 主菜单点开始"这条路**。
  // 而这一串走完轻松超过 loadoutFreshMs(90s)：真机日志里第一条命的配装判定是
  //   loadout_wait {lifeMs: 276561}  ← 把守护进程启动后的 276 秒全算成了"这条命"
  // 于是配装永远只走"等新的一条命"分支，**一次都没真正换过装**。
  // 现在改为由**对局入口**统一计时：只要从非对局切回对局，就是新的一条命。
  let inLife = false;
  // 这条命是否"真正结束过"——只有**死亡/复活**（dead 分支会置 true）才认。
  // 切区域时的 loading、误判的 menu 这些都只是**临时离开对局**，不代表死亡或开新局，
  // 不该把"刚复活还脆（需活过 panelAfterRespawnMs 才敢开面板）"的计时清零。
  // 否则 florr 频繁切区域 loading 会把 lifeStartAt 反复归零 → 天赋被无限期推迟
  // （实测：约 60% 时间在 loading，整轮 allocated:0，面板一直报"才活 0 秒"）。
  // 初值 true = 让"本轮第一次真正进对局"照旧起算这一条命。
  let genuineLifeEnd = true;
  const clickGiveUpAfter = cfg.clickGiveUpAfter || 2;
  let consecutiveFail = 0;
  let stopReason = "step_cap";

  // ---- 成果统计 ----
  // 两类来源：① 引擎自己就能数准的硬指标（步数/死亡/复活/重开/时长）；
  //            ② 只有画面才知道的指标（等级、死因），由 VLM 每步回报。
  // 硬指标永远可信；VLM 的指标按"宁缺勿错"处理（看不清必须填 null）。
  const stats = await core.readJson(statsPath, {});
  const gameStats = (stats[key] = stats[key] || {
    createdAt: new Date().toISOString(),
    totals: { runs: 0, playMs: 0, steps: 0, deaths: 0, respawns: 0, restarts: 0, antiIdle: 0, afkSeen: 0, afkSolved: 0 },
    best: { level: null },
    deathCauses: {},
    levelUps: [],
    petalChanges: [],          // 卡组变化史（像素发现的那一次，附模型认出的名字）
    petals: null,              // 最近一次认出来的卡组内容
    runs: [],
  });
  normalizeGameStats(gameStats);
  const run = {
    runId,
    startedAt: new Date().toISOString(),
    steps: 0, deaths: 0, respawns: 0, restarts: 0, antiIdle: 0, ingameSteps: 0,
    afkSeen: 0, afkSolved: 0, afkFails: 0, afkReadyClicks: 0,
    startLevel: null, bestLevel: null, lastLevel: null,
    // 等级读数改由识别器提供后新增的记账字段（同批 Edit 覆盖过一次，见上方计数器注释）：
    //   barBox = 经验条框（等级数字画在它**正中**，所以缓存一次就够；readHud 每次读到条的刷新它）；
    //   levelSeen / levelSeenSrc = 上一次**采信过的**读数与它的来源（`ocr`/`model`）—— 排障先看这两个；
    //   levelReads / levelWeakLogged = 三档倍率的原始读数串 + "已经记过一次弱票"的标记
    //   （只在"读法变了"或"第一次读不出"时写日志，否则每步都刷屏）。
    levelSeen: null, levelSeenSrc: null, levelReads: null, levelWeakLogged: false, barBox: null,
    xpPct: null, xpStartPct: null, xpSamples: 0, xpSeries: [],
    deckChanges: 0, deck: null, deckSig: null,
    deckCount: null,            // { cards, cardsRead, cardsTrust } —— 卡牌数的口径见读卡那一段
    bf: null,                   // betterflorr 式旁路读数（/ 在线人数·服时·顶号·等级），见下方 bfEveryMs
    deathCauses: {},
    endedAt: null, playMs: 0, stopReason: null, model: cfg.provider.model,
  };
  /** 把本次运行的成果合并进累计文件。跑的过程中也定期落盘（写进 current），中途被杀也不丢。 */
  let lastStatWrite = 0;
  const flushStats = async (final = false) => {
    run.playMs = Date.now() - t0;
    if (run.lastLevel != null && (gameStats.best.level == null || run.lastLevel > gameStats.best.level)) {
      gameStats.best.level = run.lastLevel;
    }
    if (final) {
      run.endedAt = new Date().toISOString();
      run.stopReason = stopReason;
      gameStats.totals.runs += 1;
      gameStats.totals.playMs += run.playMs;
      gameStats.totals.steps += run.steps;
      gameStats.totals.deaths += run.deaths;
      gameStats.totals.respawns += run.respawns;
      gameStats.totals.restarts += run.restarts;
      gameStats.totals.antiIdle += run.antiIdle;
      gameStats.totals.afkSeen += run.afkSeen;
      gameStats.totals.afkSolved += run.afkSolved;
      gameStats.totals.petalChanges = (gameStats.totals.petalChanges || 0) + run.deckChanges;
      gameStats.runs.push(run);
      gameStats.runs = gameStats.runs.slice(-50); // 只留最近 50 轮
      delete gameStats.current;
    } else {
      gameStats.current = run; // 进行中的那一轮，统计脚本会单独显示
    }
    gameStats.updatedAt = new Date().toISOString();
    await core.writeJson(statsPath, stats);
  };

  // console.log 在重定向到文件时是块缓冲的，进程结束才落盘 —— 排障时会误以为卡死。
  // 所以轨迹同时用 fs.appendFile 写一份，保证**逐行实时**可见。
  const emit = async (obj) => {
    const line = JSON.stringify({ ms: Date.now() - t0, ...obj });
    await fs.appendFile(logPath, `${line}\n`);
    if (cfg.logFile) {
      try {
        await fs.appendFile(cfg.logFile, `${line}\n`);
      } catch {
        /* 日志写不进去不该影响游玩 */
      }
    }
    console.log(line);
  };
  // rl 口径迁移事件在这里补发（初始化时 emit 还没定义，见上面 rlMigrationEvent 的说明）。
  // 同时**立刻落盘一次**：面板读的是 rl.json 而不是内存里的 Q —— 不落盘的话，洗干净的 Q 要等到
  // 第一次计奖才出现，中间这段时间面板还在显示被污染的那份（Q.cautious = −2.76e32）。
  if (rlMigrationEvent) { await emit(rlMigrationEvent); rlMigrationEvent = null; await persistRl(); }

  /**
   * 重放入口步骤 —— **4 处重启路径统一走这里，永不冒泡**。
   *
   * 为什么必须兜住：`def.entry` 里带 `retry` + `probe`（见 games.json），页面真挂着时
   * 最后一次重试会抛 `PageHungError`。那个信息由**每步开头的廉价探活**（`probeAlive`）负责消费，
   * 不该在这里被冒泡：否则会落进外层的 `step_error`，一路逼近 `stepErrorCap`（默认 8）
   * 把好端端的一轮以 `step_error_cap` **判死** —— 而它其实只是"页面又挂了"，不是步骤写错。
   */
  const replayEntry = async (where, i) => {
    try {
      await core.runSteps(page, def.entry || []);
      return true;
    } catch (err) {
      await emit({
        event: "entry_error", i, where, hung: !!err?.hung,
        error: String(err?.message || err).slice(0, 120),
      });
      return false;
    }
  };

  /**
   * 受闸门管制的整页重载。**所有**"整页重来"都必须走这里，不要再直接调 page.reload()。
   *
   * 返回 true = 真的重载了（可以接着 replayEntry）；false = 被退避拦下，本步只等了一会儿。
   * 被拦下时按 reloadWaitTickMs 睡一觉，调用方 continue 即可 —— 等价于"耐心等下一次窗口"。
   */
  const reloadIfAllowed = async (why, i) => {
    const gate = reloadGate.check();
    if (!gate.allowed) {
      const tick = Math.min(gate.waitMs, reloadWaitTickMs);
      await emit({
        event: "reload_throttled", i, why,
        nextReloadInMs: gate.waitMs, tick,
        reloads: reloadGate.used, lastDelayMs: reloadGate.lastDelayMs,
      });
      await page.waitForTimeout(tick);
      return false;
    }
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForTimeout(def.loadMs || 15000);
    const delay = reloadGate.recordUse();
    restarts += 1;
    run.restarts += 1;
    await emit({
      event: "reload", i, why,
      reloads: reloadGate.used, nextReloadInMs: delay,
    });
    return true;
  };

  await emit({
    event: "start", game: key, spaceId: task.spaceId, reused,
    model: cfg.provider.model, steps: cfg.steps, maxMs: Math.max(0, endAt - t0),
    loadingWaitMs, afterStartMs, loadingRestartAfter, hungProbeMs,
    loadingFirstReloadMs, reloadWaitTickMs,
    hudBarMin, loadingOverrideCap, loadingPollMs,
    reloadBackoffMs: reloadGate.firstDelayMs, reloadBackoffMaxMs: reloadGate.maxDelayMs,
    hygieneClosed: hygiene?.closedSpaces || [], hygieneKept: hygiene?.kept || [],
    // 本次启动是否**把跑偏的页面导航回游戏**了（见 core.ensureSpace 的 URL 守卫）。
    // 有值就说明上一轮留下的标签不在游戏站点上 —— 这是"静默跑偏"的唯一线索，必须进日志。
    urlFix: urlFix || null,
    // 本次启动的**功能开关快照**。为什么必须记：
    //   ① 这些开关（尤其 reflex/petalStats）改动后**必须重启才生效**，而"重启后到底带没带新功能"
    //      以前只能靠读代码推断 —— 现在是"静默不生效"最容易发生的场景（漏一个 flag 就是功能没开）；
    //   ② `--petal-stats` 默认 off、`--reflect` 默认 on，两者的默认值相反，不记下来根本分不清
    //      "没生效" 和 "没触发"（例如 reflect 只在死亡时触发，deaths=0 时看不到任何 lesson 事件）。
    flags: {
      loadout: cfg.loadout !== false,
      talents: cfg.talents !== false,
      afk: cfg.afk !== false,
      hud: cfg.hud !== false,
      petalStats: cfg.petalStats === true,
      reflect: cfg.reflect !== false,
      // OCR 记的是**这一轮真的会用专用识别器**（`hudOcr` 没关 + 识别器二进制在位且可执行），
      // 不是"代码里写了一段 OCR"。理由和上面 flags 一样的"开关快照"纪律：
      // 想确认"重启后到底带没带 OCR"，看 start 事件里的 `flags.ocr` 就行，别去读代码。
      ocr: ocrOn,
      // ⚠️ 放在 ocr 之后不是随手排的：test-daemon 用"`flags:` 起 400 字符内必须出现 `ocr: ocrOn`"
      //    来防这个字段被删（见 test-daemon.mjs 的 start 事件断言）。往中间插字段会把 ocr 挤出
      //    那个窗口、让闸门变红 —— 新字段一律往 `ocr: ocrOn` **后面**加。
      bagInventory: cfg.bagInventory === true,
      // 🔴 2026-10-02 补：等级读数的真值来源是**专用识别器**（不是模型），这个开关决定了它
      //    有没有真的起来。实测（日志 1790913320）一轮下来 `level_model_mismatch` 恒为 0、
      //    `level_up_rejected` 却有 2 条 `from=14 → to=28` —— 说明识别器压根没产出过值、
      //    等级全程由会抖的 3B 模型喂（`14/15/28` 三种），而 14 还被 `init` 出口拿去建了基线，
      //    之后真值 28 一律被"跳级"栅栏拒掉。这里记 `levelOcrOn`（不是 cfg.levelOcr）：
      //    它才是"这一轮真的会用识别器"的判据（cfg 是字符串 "on"，看不出二进制在不在位）。
      levelOcr: levelOcrOn,
    },
  });
  // 旁路读数到底有没有起来 —— "静默没生效"最容易发生的场景，必须进日志（理由见 flags 那段）。
  // 装不上也不报错：这是一条旁路，不该把整轮拖死。
  await emit({ event: "bf_readout_install", ok: bfInstall.ok, why: bfInstall.why, docStart: bfInstall.docStart ?? null });
  if (urlFix) {
    console.log(`[daemon] URL 守卫：${urlFix.ok ? "已导航回游戏" : "导航失败"} ${urlFix.from} → ${urlFix.to}${urlFix.error ? ` (${urlFix.error})` : ""}`);
  }

  // 模型调度器接线情况：日志里要能一眼看出"到底有没有用上多模型切换"。
  // 接上了就把模型池打出来；没接上也明说，免得排障时靠猜。
  const routerInfo = await vlm.routerInfo().catch((e) => ({ ok: false, reason: String(e?.message || e) }));
  await emit({ event: "router", ...routerInfo });

  // ---- 点击禁区（玩家明令禁止：不许点进商店）----
  // 放这里而不是声明处，是因为要用 emit 记一条事件（同样的取舍见下面 inert_seeded）。
  // florr.io 左上角那排有「商店」和「退出」：退出会直接回主菜单，商店会弹出购买面板
  // 把整套无人值守流程卡在读不懂的弹窗上。以前完全靠"模型应该不会指到那儿"，
  // 而模型是会指错的。现在按 def.ui 装**坐标级禁区**，之后所有 core.clickAt 先过这一关。
  // 一个禁区都没装上也要写进日志 —— "这次没有护栏"本身是必须知道的事。
  try {
    const zones = talents.installUiClickGuard(core, def);
    const list = talents.noClickZones(def).map((z) => `${z.group}.${z.name}`);
    await emit({
      event: "click_guard", zones, names: list,
      reason: zones > 0
        ? `已挡住 ${zones} 处 UI（${list.join("、")}），全部禁止点击`
        : "注册表里没识别出禁区项，本轮没有护栏",
    });
  } catch (err) {
    await emit({ event: "click_guard_fail", error: String(err.message || err) });
  }

  // ---- 旁路任务队列（实现见 sidetasks.mjs，2026-09-24「任务拆分 + 模型并行」改造）----
  // 认名 / 区域命名这类**只读**任务原来排在决策后面的 await 链上，等于每一步都要
  // 额外等一次模型往返（实测 ≈9s），而它们和"这一步往哪走"没有任何因果关系。
  // 现在登记成旁路任务，和决策**同帧并发**出去，关键路径（点击/攻击）只等决策。
  //
  // ⚠️ 并发上限默认 2，不是拍的：当前模型池（dsh auto-model 的 providers.json）里
  //    有视觉能力的只有一个 qwen2.5vl:3b，maxConcurrency=2。并发路数超过它，
  //    多余的请求不会"更快"，只会在 router 里排队，超过 queueTimeoutMs 就被
  //    当成"没有可用模型"打回来。想开更大的并发，得先给模型池加一个真能看图的模型。
  const sideLimit = Number(cfg.sideLimit) > 0 ? Number(cfg.sideLimit) : 2;
  const side = createSideQueue({
    emit,
    limit: sideLimit,
    budgetMs: Number(cfg.sideBudgetMs) > 0 ? Number(cfg.sideBudgetMs) : 90000,
    totalMs: Number(cfg.sideTotalMs) > 0 ? Number(cfg.sideTotalMs) : 45000,
  });

  let vlmMeta = null;      // 每步实际是哪个模型答的（由 decide 的 onMeta 回填）
  let lastModelName = null; // 上一次的模型名 —— 变了就说明发生了切换（降级/恢复）
  let stepErrors = 0;      // 连续异常步数：无人值守时靠它区分"偶发一下"和"真的坏了"
  let stepErrorTotal = 0;  // 累计异常步数（收尾 summary 里要看，判断这轮到底稳不稳）
  // HUD 报出"不可能跳级"（不是 +1）而被拒掉的次数。见下方 level_up 分支的长注释：
  // >0 就是"这一轮读到的等级数字不可信"的硬证据，比事后看曲线猜要可靠得多。
  let levelRejects = 0;
  // 等级读数改由识别器提供后的记账计数（判据见 monitor.readLevel / LEVEL_RESYNC_MAX）。单位都是"次"：
  //   tried/ok/miss/err = 识别器试过 / 读到 / 读不出 / 抛异常；
  //   mismatch = 识别器与模型读数不一致；resyncs = 真值跳级重新对齐；
  //   suspects = "还没有基线 + 三位数 + 没有右边界证据 + 模型不认"被退回模型的次数。
  //
  // ⚠️ 这几个变量 2026-09-26 曾经**声明丢失**（同一批里两次 Edit 相互覆盖，见用户级 MEMORY.md）：
  //    局内每步的 `levelOcrTried += 1` 抛 `ReferenceError`，被外面的 try 吞掉、catch 里
  //    `levelOcrErrors += 1` 再抛一次 → 整步失败。而当时 229 项源码级断言 + 18 套离线闸门**全绿**
  //    （它们一行都不执行这段代码）。现在 test-layout.mjs 有一条"累加变量必须在本文件声明过"的静态检查盯着它。
  let levelOcrTried = 0, levelOcrOk = 0, levelOcrMiss = 0, levelOcrErrors = 0;
  let levelModelMismatch = 0, levelResyncs = 0, levelSuspects = 0;
  // ★ 基线自锁出口的**跨帧**状态（2026-09-26 晚，判据见 monitor.classifyLevelRead 的函数头）：
  //   `{ value, count }` = "这个读数连续被拒了几次"。**值一变就归零** —— 出口正是靠
  //   "识别器反复说同一句话"来证明错的是基线；单帧的异常读数永远攒不到 `LEVEL_RESYNC_REPEATS`。
  //   为什么要有它：那一轮基线被模型的 14 建立、真值 23 的跳幅 9 > `LEVEL_RESYNC_MAX` →
  //   115 条 `level_up_rejected`、`level_up` 只记到 1 次，**没有出口就再也不会恢复**。
  let levelRejectStreak = { value: null, count: 0 };
  // 「模型判 loading 但画面明明是局内」被覆盖掉、免掉一轮长等的次数（判据见 hudBarFrac）。
  // 粗略收益 = loadingOverrides × loadingWaitMs —— 这是事后复核"这次改动到底值多少"的硬数字。
  let loadingOverrides = 0;
  // 挂机检测的失败退避：连着解不开就冷却一段时间（不然每步都在面板上乱拖）
  let afkFailStreak = 0;
  let afkCooldownUntil = 0;
  let panelStreak = 0;          // 连续把"面板/弹窗"当 blocking 处理的步数（用于退避上限）
  let lastPanelLikely = false;  // 上一步是否判定为"面板/弹窗打开" —— 供 AFK 检测跳过，避免把面板 UI 误判成挂机走廊

  // ---- HUD 进度监控：等级（经验条）+ 花瓣（卡组）----
  // 为什么要有这一层：等级原来只有 VLM 每步回报的**整数级**，看不出"这一级打到多少了"；
  // 而经验条本身就是一条纯像素的进度条，读它几乎零成本，还能给出一条连续的进度曲线。
  // 卡组同理：槽位底色编码稀有度、图标编码"是哪张卡"，像素判"变没变"、模型只在**真变了**时
  // 认一次"变的是什么"。所以这一层既是读表，也是一个很省的"花瓣进度"哨兵。
  //
  // 用 deckTracker 而不是单帧比较：冷却暗罩/特效会让个别格子单帧读错（见 monitor.mjs），
  // 单帧比较会在打架时疯狂误报"卡组变了"。投票 + 连续确认之后，实测真机 8 帧零误报。
  const hudEveryMs = cfg.hudEveryMs ?? 4000;
  // 颜色向量空间的**长出来的锚点**（2026-09-27）：跨 run 持久化，否则重启就退回种子锚点，
  // "越跑越全"等于没说。装载时**重过一遍准入闸**（盘上的老锚点可能与后来新长的打架）。
  const colorAnchorsPath = `${core.RUNS_DIR}/hud-color-anchors.json`;
  const anchorsLoaded = await mon.loadAnchors(colorAnchorsPath, fs);
  if (anchorsLoaded.card || anchorsLoaded.dropped?.length) {
    await emit({
      event: "color_anchors_loaded", card: anchorsLoaded.card, n: anchorsLoaded.n,
      dropped: (anchorsLoaded.dropped || []).slice(0, 6).map((r) => r.why),
      overflow: anchorsLoaded.overflow || 0, why: anchorsLoaded.why || null,
    });
  }
  let hudAt = 0;
  let hudTracker = mon.deckTracker();
  // （`hud-colors.json` 那条「色号→稀有度」的字典已于 2026-09-27 删除 —— 它是判错的污染源，
  //   替代它的是下面这个锚点文件：从认出身份的卡牌身上长出来，进门过三道闸。）
  // 认名投票表（petalnames.mjs）：**跨 run 持久化**，所以重启之后已有结论不会丢，
  // 新一局开局读到同一副卡组能直接复用 —— 这正是"认名稳定性"和"别重复花模型调用"两头都要的。
  const petalNamesPath = `${core.RUNS_DIR}/petal-names.json`;
  // ⚠️ 必须 await：loadReg 是 async（daemon 传的是 `node:fs/promises`，没有 readFileSync）。
  //    漏掉 await 会拿到 Promise，`.names` 恒 undefined —— 又是一例静默失效。
  const petalNames = await (await import("./petalnames.mjs")).loadReg(petalNamesPath, fs);
  let deckNamedAt = 0;
  // "这一帧不在局内 → 不认名"的日志节流（避免每一步都刷一条 skip）
  let deckSkipLogAt = 0;
  let xpLogAt = 0;
  // 上一次发 xp 心跳时的读数 + 时刻。用来算"这一段涨了多少 / 多快" ——
  // 没有它，事件里只有一个绝对 pct，面板要算速率得自己翻历史，算错还没处对账。
  let xpLastEmit = null;
  let hudErr = 0;
  // ---- betterflorr 式旁路读数的抽干节流 ----
  // 为什么隔一段时间才抽一次、不是每步：缓冲在**页面里**（上限 3000 条），抽得勤只是多几次
  // IPC；抽得懒样本也不丢（没满就一直攒着）。20 秒够稳 —— 协议帧本来就几秒一条
  // （活体实测：一次重载 + 90 秒 = 1174 条、5 条新连接）。
  const bfEveryMs = Number(cfg.bfEveryMs) > 0 ? Number(cfg.bfEveryMs) : 20000;
  let bfReadAt = 0;
  let bfReads = 0;   // 累计抽到过几条样本 —— "这条旁路到底有没有在动"的判据
  let bfReadErrs = 0;

  // ---- 跨轮避坑记忆：预置"死按钮" ----
  // 以前学到的"点不动的界面位置"先塞进 inertClicks，省得每一轮都对着同一个死浮层从头再试。
  // 放这里（而非声明处）是因为要用 emit 记一条事件，而 emit 在上面才定义。
  try {
    for (const [fx, fy] of await know.loadDeadSpots(key)) {
      if (inertClicks.length >= inertCap) break;
      inertClicks.push([fx, fy]);
    }
    if (inertClicks.length) await emit({ event: "inert_seeded", count: inertClicks.length });
  } catch { /* 记忆层坏掉不能拖垮主循环 */ }

  // 「跑偏自愈」的两笔账：上次检查的时刻、这一轮一共救回来几次。
  // 节流到 30 秒：page.url() 是 IPC，没必要每步都问。driftFixes 进收尾汇总。
  let urlCheckAt = 0;
  const urlCheckMs = cfg.urlCheckMs ?? 30000;
  let driftFixes = 0;

  // ---- 开局核对界面语言（2026-09-23 事故）----
  //
  // ⚠️ 为什么**必须在这里显式跑一次**，而不是只写在 `def.entry` 里：
  //   `def.entry` 只被 `replayEntry` 调用，而 `replayEntry` 只挂在**5 条重启路径**上
  //   （url_drift / page_hung / loading_restart / dead_restart / menu_restart）。
  //   正常开局——这一轮页面本来就好好的、直接就在局内——**一次都不会执行**。
  //   实测踩到：把语言钉死加到 entry 之后重启，新实例第一帧就 `screen=ingame`，
  //   于是整轮没跑过 entry，localStorage 里的 `florrio_lang` 还是 `pt_BR`。
  //   而语言恰恰是"每轮开局都该核对一次"的东西，不能指望"这轮恰好又挂了"。
  //
  // 代价说明：`ensureStorage` 幂等 —— 已经是目标值就整步跳过，**不写、不重载**（稳态零成本）；
  // 真被改过才会写一次并重载（florr 的设置只在新页面生效），这一次重载会打断当前这一局，
  // 但换来的是"卡组能重新认出保命卡"，值。entry 里那份保留：让 5 条重启路径也顺手核对。
  if (langKey && langWant) {
    try {
      const pinLog = await core.runSteps(
        page,
        [{ type: "ensureStorage", items: { [langKey]: langWant }, settleMs: 8000 }],
        {},
      );
      const changed = (pinLog || []).some((l) => /已重载生效/.test(l));
      if (changed) {
        await emit({ event: "lang_pinned", key: langKey, want: langWant, where: "round_start" });
      } else {
        await emit({ event: "lang_ok", key: langKey, want: langWant });
      }
    } catch (err) {
      // 读/写设置失败绝不能拖垮整轮（可能是页面正在加载、主线程忙）—— 只记账
      await emit({ event: "lang_pin_failed", key: langKey, error: String(err?.message || err).slice(0, 120) });
    }
  }
  // 模型侧语言修复的节流状态（见主循环里那段）：streak 要求连续报告，act 保证一轮只重载一次。
  let langStreak = 0;
  let langActed = false;

  for (let i = 0; i < cfg.steps; i++) {
    if (Date.now() >= endAt) { stopReason = "time_cap"; break; }
    if (cfg.stopFile && (await core.exists(cfg.stopFile))) { stopReason = "stop_file"; break; }

    // —— 跑偏自愈：确认这一轮驱动的标签**还在游戏站点上** ——
    //
    // 为什么必须在循环里也查一遍（2026-09-19 实测）：入口只在**开跑那一刻**校验一次 URL，
    // 而页面跑偏可能发生在任意时刻 —— 我们的截图里就抓到过整轮 43 分钟都停在一个
    // 本地服务的后台页（`http://…:3000/`）上。那期间入口步骤全部通过、每步照常出画面、
    // 决策器还在认真分析那张网页、AFK 检测器把网页面板上的浅色条当成"通道"，
    // **没有任何一处会报错**。所以这层自检不是锦上添花，是"能不能发现自己在瞎玩"的唯一手段。
    //
    // 每 30 秒才查一次：page.url() 是一次 IPC，没必要每步都问。
    if (gameOrigin && Date.now() - urlCheckAt >= urlCheckMs) {
      urlCheckAt = Date.now();
      let u = "";
      try { u = String((await page.url()) || ""); } catch { /* 页面真挂时由 probeAlive 负责报 */ }
      if (u && !u.startsWith(gameOrigin)) {
        await emit({ event: "url_drift", i, url: u.slice(0, 200), want: gameOrigin });
        // 跑偏这一帧按定义就是"不该看到的东西"，正是最该留证据的时刻（重载前先问一句）。
        await diagnoseFrame("url_drift", i);
        try {
          await page.goto(def.url, { waitUntil: "commit", timeout: cfg.urlFixTimeoutMs ?? 45000 });
          driftFixes++;
          await replayEntry("url_drift", i);
        } catch (err) {
          await emit({ event: "url_drift_error", i, error: String(err?.message || err).slice(0, 160) });
        }
      }
    }

    // —— 每一步单独兜住：**无人值守长跑时，一次意外异常不该让整轮挂掉**。
    //    记一条 step_error 继续跑；连续失败到上限才收手（否则就成了无限刷屏的假活）。
    try {

    // 知识块按 knowledgeEveryMs 刷新一次（读经验库 + 聚合 + 攻略排序，不必每步重算）
    if (cfg.knowledge !== false && Date.now() - knowledgeAt >= knowledgeEveryMs) await refreshKnowledge();

    // 策略每步都算：decideStrategy 是纯函数、很便宜，但"停滞多久了"这类数字要够新鲜。
    // 只在模式真的变了时才记账 —— 否则日志会被同一种模式刷屏。
    if (cfg.strategy !== false) {
      const now = Date.now();
      // 强化学习：Bandit 在 farm↔explore 间 ε-greedy 选一个建议（样本不足时 enough=false → 不偏置）
      // decisionNo 单调递增，供反局部最优的"周期性强制探索"命中（绕过贪心锁死，硬破局部最优）
      rlDecisionNo += 1;
      const rlChoice = rlState ? rl.chooseMode(rlState, { minN: rlMinN, eps: rlEps, decisionNo: rlDecisionNo }) : null;
      const res = strategy.decideStrategy({
        now,
        lifeMs: now - lifeStartAt,
        level: run.lastLevel,
        levelStart: lifeStartLevel,
        sinceLevelUpMs: lastLevelUpAt == null ? null : now - lastLevelUpAt,
        recentDeaths: deathAt.filter((t) => now - t <= strategyDeathWindowMs).length,
        activeMode,
        modeSince,
        // 上一~几步被模型判定为"几秒内会死" → 让慢层立刻转保守求生、绕过 90 秒滞回。
        // 用的是**上一步**的值：策略在每步开头算，而 danger 要等模型回话后才有。
        imminentDanger: dangerStreak >= 2,
      }, knowledgeSummary, { minDwellMs: cfg.strategyMinDwellMs ?? 90000 }, rlChoice);

      if (res.mode !== activeMode) {
        await emit({
          event: "strategy_change", i, from: activeMode, to: res.mode,
          label: res.label, reason: res.reason, stalled: res.stalled,
        });
        activeMode = res.mode;
        modeSince = now;
        strategyHistory.push(res.mode);
      }
      strategyBlock = strategy.buildStrategyBlock({ ...res, mode: activeMode, label: strategy.MODE_LABEL[activeMode] });
      // 强化学习：把"哪种打法奖励更高"这句定量结论拼进策略块（提示词末位 = 注意力最强）
      const rlHint = rlState ? rl.describeReward(rlState, { minN: rlMinN }) : null;
      if (rlHint) strategyBlock += "\n" + rlHint;
      // 提醒 RSI 主动审视并调整卡组（进入新区域 / 距上次自动换装接近一个周期时触发）
      const deckReminder = strategy.deckReviewReminder({
        mode: activeMode, now, lastLoadoutAt,
        loadoutEveryMs: cfg.loadoutEveryMs ?? 240000,
      });
      if (deckReminder) strategyBlock += "\n" + deckReminder;
      lastStrategyRes = res;   // 规划层要拿"当前打法 + 为什么"当背景（planner.buildPlannerPrompt）
    }

    // 每步开头按需重钉视口：塌了就补一发，正常则什么都不做（只多一次 info()，本来也躲不掉）。
    const vp = await core.ensureViewport(page);
    if (vp.repinned) await emit({ event: "viewport_repinned", i, w: vp.w, h: vp.h });

    const s = await core.shot(page, key, `d${i}`);

    // 本步截图的两种形态，都**懒加载**：
    //   b64 —— 喂给 VLM 决策（每步都要）
    //   img —— 解开的像素图，只有真要"像素定位/校正"时才解（zlib 解 1910×842 不便宜）
    let b64 = null;
    let img = null;
    const shotPix = async () => {
      if (!b64) b64 = (await fs.readFile(s.screenshot)).toString("base64");
      if (!img) img = pixels.decodePng(await fs.readFile(s.screenshot));
      return { img, b64 };
    };
    // ─────────────────────────────────────────────────────────────────────────────────
    // 区域层「按需提问」的入口。定义在这层、**不是** readHud 里，因为调用点在 readHud 之外 ——
    //   步骤主循环里天赋面板、花瓣面板那两步会上来喊 `ensurePanelLayout` / `defWithRegion`。
    //   ⚠️ 以后往这个方向加助手，务必确认调用点与定义在**同一层块**：
    //      定义在 readHud 里会让 daemon 每步抛 `xxx is not defined`，而 node --check 照不出来
    //      （2026-09-26 事故）。回归闸门里有 acorn 作用域扫描专盯此事。
    // ─────────────────────────────────────────────────────────────────────────────────

    // ---- 区域分类：只在"需要"时问一次模型 ----
    // 需要 = 还没稳稳认出过 / 被判 stale（消费者在框里认不出东西）/ 超过 TTL / 换了视口。
    // 一次调用拿回全部区域；**一帧的答案只算一票**，要 `need` 票 IoU 一致才生效（见 layout.mjs）。
    // 节流兜底：`regionRetryMs`（失败重试间隔）与 `regionMaxAttempts`（一轮最多问几次）——
    // 模型要是始终答不出，就让它安静地一直走兜底，而不是每帧烧一次调用。
    // ⚠️ 用 `> 0 ? … : 默认` 而不是 `?? 默认`：daemon.sh 会把没设的项**透传成 0**
    //    （字符串插值只能给具体值），而 `0 ?? 90000` 是 0 → 变成"每帧都问一次模型"。
    //    本文件其它数值型开关也都是这个写法，别改成 ??。
    // 🔴 默认值按"低频 + 大模型"定（2026-09-26 用户定调）：**2 次 / 10 分钟**。
    //    实测 3b 的答案方差极大，问 8 次和问 2 次的期望收益一样（都是攒不够票），
    //    但 8 次里有一半是把调用烧在"注定攒不够票"的尝试上；换大模型后单次更贵，
    //    更不该用次数去换质量。想调回去就传 --region-max / --region-retry。
    const regionRetryMs = Number(cfg.regionRetryMs) > 0 ? Number(cfg.regionRetryMs) : 600000;
    const regionMaxAttempts = Number(cfg.regionMaxAttempts) > 0 ? Number(cfg.regionMaxAttempts) : 2;
    // 大模型单次可能 100s+，超时必须能单独放大（不然会被 45s 默认值掐死 →
    // 表现为"每次都失败"，看着像模型不可用）
    const regionTimeoutMs = Number(cfg.regionTimeout) > 0 ? Number(cfg.regionTimeout) : 0;
    // 这一轮"局内常驻区域"问的是哪一组。`deck`/`hudXp` 都不带 group → 落在这里。
    // ⚠️ 以后往 `ui.regions` 加**面板类**区域时必须同时给它 `"group":"panel"` 之类，
    //    否则它会混进这一组：面板不在屏幕上时它永远拿不到票 → `needsRefresh` 永远为真、
    //    两次就把上面那个 `regionMaxAttempts` 配额耗光 → **连局内这两组也一起停**，
    //    而且日志里只剩一个 `attempts: 2`，看起来像"问过了没答对"。
    //    闸门必须按组分，理由见 layout.mjs 的 `groupOf` 注释。
    const UI_GROUP = uiLayoutMod.DEFAULT_GROUP;
    // ★ 小地图**单独一次提问**（2026-09-26，理由见 games.json 里 `minimap.$groupComment`）：
    //   标题页那块小面板与局内那块大面板是**两套几何**，塞进同一次提问里模型会在两个框之间
    //   反复横跳 → 永远攒不够票 → 顺手把 `ingame` 那 2 次配额耗光，`deck`/`hudXp` 一起停问。
    //   拆成两次的代价只是"每 10 分钟多一次调用"，而省下的正是"一个区域卡死整组"这个坑。
    const ZONE_GROUP = ZONE_REGION;                 // = "minimap"，这一组只装这一条区域
    /**
     * 问**一组**区域。
     *
     * 🔴 一次只问一组，不是省事：3b 一次被要求写满 3 个框时明显更容易写崩（那个 `unanswered`
     *    字段就是为这种"问了但一个都没落到"准备的），拆开只是多花每 10 分钟一次的一次调用。
     *
     * `markKey` = 节流时间戳存在 `askState` 里的哪个键。两组**各花各的**节流：`state.lastAt`
     *   是全局的（TTL 分支），共用一个时间戳会让"刚问过 ingame"把 minimap 那组的闸门压住。
     */
    const ensureLayoutGroup = async (group, markKey) => {
      const askSpecs = layout.specsIn(group);
      if (cfg.regionClassify === "off" || !askSpecs.length) return;
      layout.setViewport([img.width, img.height]);
      if (!layout.needsRefresh(group)) return;
      const now = Date.now();
      if (now - askState[markKey] < regionRetryMs) return;
      if (layout.attemptsIn(group) >= regionMaxAttempts) return;
      askState[markKey] = now;
      layout.noteAttempt(group);
      const askNames = askSpecs.map((s) => s.name);
      try {
        const r = await uiLayoutMod.proposeLayout(vlm, regionProvider, b64, askSpecs, img, {
          context: def.ui?.regionsContext || "",
          // 换了大模型就**绕开决策链的路由**（router）直连：那个 router 是给每步决策调的，
          // 它不认识这个大模型，让它参与只会引入新的失败面。
          callOpts: { router: !regionProviderName, ...(regionTimeoutMs > 0 ? { timeoutMs: regionTimeoutMs } : {}) },
        });
        // 🔴 把**这一帧实际观察到的框**也记下来（2026-09-26 线上教训）：只记 `got` 的名字时，
        //    "deck 连着答对两次却一直 `votes:0`"完全没法解释 —— 是两帧的框对不上（IoU 不够），
        //    还是压根没投进去？两种原因的处理方式完全不同，而当时的日志一个都答不了。
        const observed = {};
        for (const [name, box] of Object.entries(r.regions)) {
          const v = layout.observe(name, box);
          observed[name] = { box: box.map((n) => +n.toFixed(4)), votes: v.votes, promoted: v.promoted };
        }
        await layout.save();
        await emit({
          // ⚠️ `ok` 要跟着**解析结果**走（`r.ok`），不能恒为 true：模型整段没输出 JSON 时
          //    事件里会是 `got: []`, `rejected: [{…unparsable}]` —— 恒 true 的话，"模型没答好"
          //    与"答了但一个都没被采信"在日志里就分不开了。`asked` 用来对账收没收到全。
          event: "ui_layout", i, src: "model", ok: !!r.ok, group, asked: askNames.length,
          // ⚠️ 记下**是哪个模型答的**：区域分类允许单独用大模型（见 regionProvider），
          //    不记这个字段就没法回答"这次烂答案是小模型还是大模型给的"，改配置等于盲改。
          model: regionProvider.model, providerNote: regionProviderNote,
          viewport: [img.width, img.height],
          got: Object.keys(r.regions), rejected: r.rejected, unknown: r.unknown,
          // ★ 完整性信号（2026-09-26）：这次提问**问全了没有** —— 列出问了但一个答案都没落到的名字。
          //   为什么必须是显式字段：`parseLayout`/`salvagePairs` 会把**被截断的回复**里
          //   "已经写完整的那几项"救出来 → "模型只答了前两个"于是表现成
          //   `got:[deck,hudXp]` + `ok:true` + 没有任何错误，**看起来完全正常**。
          //   唯一能揭穿它的是"答上来的名字数 < 问的名字数"，而那正好就是这一列。
          //   区域越加越多，这个信号越重要（一次问 7 个当然比一次问 2 个更容易被写满）。
          //   → 一旦 `unanswered` 长期非空，就该把这一类区域拆成两次提问（分 `group`）。
          //   ⚠️ 被**拒**的（`rejected`）要算"答过了"：那说明模型答了、只是框不合格，
          //      跟"压根没写到这一项"是两码事（前者改判据，后者拆提问），别混进来。
          unanswered: askNames.filter((n) => !(n in r.regions)
            && !(r.rejected || []).some((x) => x && x.name === n)),
          observed,
          // 模型的原话（截断）。没它就只能在"unparsable / missing / unknown"三个词之间猜 ——
          // 而这三者的处置分别是改格式约束、改提示词、防自造名字，猜错方向等于白改一轮。
          raw: String(r.text ?? "").slice(0, 200),
          regions: layout.snapshot().regions,
        });
      } catch (e) {
        await emit({ event: "ui_layout", i, src: "model", ok: false, error: String(e.message || e) });
      }
    };

    // ★ 卡组槽位几何：**单独一次提问**（2026-10-01 用户定调「不要根据像素识别」）。
    //   不走 `ensureLayoutGroup` 的理由与 minimap 那条同源，但更硬：
    //   「每格中心点」和「4 元组框」根本不是同一种答案形状，`parseLayout` 会把它当框
    //   → 要么静默产出假几何、要么整条被判 missing。**两套通道必须分开。**
    //   它独占一个组（group = "deckcells"）：攒不到票只影响卡组自己，不占 `ingame` 那 2 次配额。
    //
    //   🔴「不占 ingame 配额」这件事**在节流键上也要兑现**（2026-10-01 线上实测）：
    //     deckcells 排在 ensureUiLayout **前面**，若两者共用 `askState.ingame`，那么每次
    //     该问 ingame 的时刻，闸门都被前面那一个刚写进的时间戳压住（`regionRetryMs` = 10min），
    //     等 10 分钟闸门松开时 deckcells 的 TTL 也刚好到期、又排在前面把它抢走 —— 两边 TTL
    //     相同、顺序固定，结果就是**永久互斥**：ingame 组一次都问不出来（实测 6 分钟 0 次）。
    //     所以给它一个**自己的**节流键（与 minimap 那条同源的做法），两门互不占位。
    const DECK_CELLS_GROUP = cellsSpec ? cellsSpec.group || "deckcells" : null;
    const DECK_CELLS_KEY = "deckcells";                  // 节流键：只服务于槽位这一门
    const ensureDeckCells = async () => {
      if (cfg.regionClassify === "off" || !cellsSpec || !DECK_CELLS_GROUP) return;
      layout.setViewport([img.width, img.height]);
      if (!layout.needsRefresh(DECK_CELLS_GROUP)) return;
      const now = Date.now();
      if (now - (askState[DECK_CELLS_KEY] || 0) < regionRetryMs) return;
      if (layout.attemptsIn(DECK_CELLS_GROUP) >= regionMaxAttempts) return;
      askState[DECK_CELLS_KEY] = now;
      layout.noteAttempt(DECK_CELLS_GROUP);
      try {
        const r = await uiLayoutMod.proposeDeckCells(vlm, regionProvider, b64, cellsSpec, img, {
          context: def.ui?.regionsContext || "",
          callOpts: { router: !regionProviderName, ...(regionTimeoutMs > 0 ? { timeoutMs: regionTimeoutMs } : {}) },
        });
        const v = r.ok ? layout.observeCells(CELLS_REGION, r.rows) : { promoted: false, votes: 0 };
        await layout.save();
        await emit({
          event: "ui_layout", i, src: "model", ok: !!r.ok, group: DECK_CELLS_GROUP,
          asked: 1, model: regionProvider.model, providerNote: regionProviderNote,
          viewport: [img.width, img.height],
          got: r.ok ? [CELLS_REGION] : [], rejected: r.rowsRejected || [], unknown: [],
          // 🔴 把模型**给的原始点**也记下来：解析/配排/落点那几道闸一旦拒了，
          //    没有原话就只能对着 `too_few_cells` 这种词猜（是模型少报，还是我这道闸太严）。
          raw: String(r.text ?? "").slice(0, 300),
          cells: r.rows ? r.rows.map((row) => ({ y: +row.y.toFixed(4), cells: row.cells.map((x) => +x.toFixed(4)) })) : null,
          observed: { votes: v.votes, promoted: v.promoted },
          regions: layout.snapshot().regions,
        });
      } catch (e) {
        await emit({ event: "ui_layout", i, src: "model", ok: false, group: DECK_CELLS_GROUP, error: String(e.message || e) });
      }
    };

    const ensureUiLayout = () => ensureLayoutGroup(UI_GROUP, "ingame");
    const ensureZoneLayout = () => ensureLayoutGroup(ZONE_GROUP, "minimap");
    // 面板类区域：由消费者（天赋 / 花瓣数值那两步）在**要用它之前**喊一声，这里才去问。
    // 两个参数分开传是因为 `markKey` 是"节流用的键"（与 `askState` 一一对应），
    // 而 `group` 是"配额 / 闸门算哪一组" —— 两者在面板区这里恰好同名，但语义不是一回事。
    const ensurePanelLayout = (group, markKey) => ensureLayoutGroup(group, markKey);

    /**
     * 把区域层采信的框**写进 def 的副本**，再交给面板类子系统。
     *
     * 为什么是"改一份 def 副本"而不是给 talents / petalstats 各加一个参数：
     * 那两个子系统都是把 `def` 里那串数字当**唯一数据源**读的（`def.talents.node.box` /
     * `def.loadout.petalStatsBox`），所以"覆盖 def 的这一格"是它们唯一认识的注入方式。
     * 而这样做的好处恰恰也是退化等价由构造保证 —— **没有模型票时 `boxOf` 返回的正是注册表里
     * 那条 fallback，也就是它们今天在用的那串常量**，写回去等于什么都没写。
     *
     * ⚠️ 必须返回新对象，**绝不能就地改原 def**：def 在这一步还要给关闭面板、`uiCtx`、
     *    点击守卫用，就地改会让"这一帧用的是模型框还是兜底框"变成跨调用的隐藏状态，
     *    而出错的那一帧往往正是出事的那一帧。
     *
     * @param region 区域名
     * @param pick   拿到归一化框，返回要写进 def 的内容（可以返回 null 表示"这次不改"）
     */
    const defWithRegion = (region, pick) =>
      uiLayoutMod.defWithRegionBox(def, pick, layout.boxOf(region));


    /**
     * 把"鼠标现在在哪"画成青色十字，再连同位置一起喂给模型。
     *
     * 为什么：截图**拍不到系统光标**，模型只能盲猜自己上一枪打在哪，于是会反复提交
     * 同一个偏掉的坐标（实测缓存点 [0.4613,0.3646] 和模型自述的 [0.53,0.51] 差约 15%）。
     * 给一个画面上看得见的已知参照点，模型才有机会自己发现并修正这个偏移。
     *
     * ⚠️ 必须画在**副本**上：img 是 shotPix 缓存的，直接改会污染后面
     *    detectDeathRespawn / 卡组识别那些纯像素判定。
     * ⚠️ 画失败就原样返回原图 —— 加标注只是锦上添花，绝不能因此把整步搞挂。
     */
    const withCursor = (im, origB64, at) => {
      try {
        if (!im || !at || !im.data) return origB64;
        const copy = { ...im, data: Buffer.from(im.data) };
        const cx = Math.round(at[0] * im.width);
        const cy = Math.round(at[1] * im.height);
        const arm = Math.max(6, Math.round(im.width * 0.012));
        const CYAN = [0, 255, 255];
        pixels.drawPolyline(copy, [[cx - arm, cy], [cx + arm, cy]], CYAN, 2);
        pixels.drawPolyline(copy, [[cx, cy - arm], [cx, cy + arm]], CYAN, 2);
        return pixels.encodePng(copy).toString("base64");
      } catch {
        return origB64;
      }
    };

    /**
     * 加载期等待：**边等边看一眼**，而不是无脑睡满 loadingWaitMs。
     *
     * 原来是无条件 `waitForTimeout(loadingWaitMs)`。在真·加载页上这么等没错，但有两种白等：
     *   ① 游戏在这 45 秒中间就绪了 —— 剩下的时间纯属白站（实测 loading 段中位 39 秒，
     *      而紧随其后的下一帧往往早就不在加载了）；
     *   ② 模型把**正常游戏画面**叫成 loading —— 这是大头，由调用方用 hudBarFrac 直接覆盖。
     *
     * 这里只处理 ①：每隔 loadingPollMs 拍一张截图判一次花瓣栏，一出现就立刻返回 true，
     * 把控制权交回主循环（由模型在新的一帧上重新判 screen）。
     *
     * 截图走临时文件而不是内存：ego lite 的 `page.screenshot` 文档口径就是 "Capture this
     * Page to a PNG file"，不带 path 到底回不回 Buffer 没有明确保证 —— 不赌它。
     * 整个等待期**复用同一个临时文件名**，既不会堆文件，也不会往 runs 的截图序列里塞垃圾。
     */
    const waitLoadingReady = async (i) => {
      const tmp = `${os.tmpdir()}/ego-daemon-loading-poll.png`;
      const deadline = Date.now() + loadingWaitMs;
      let ticks = 0;
      while (Date.now() < deadline) {
        await page.waitForTimeout(Math.min(loadingPollMs, Math.max(0, deadline - Date.now())));
        ticks += 1;
        try {
          await page.screenshot({ path: tmp });
          const frac = hudBarFrac(pixels.decodePng(await fs.readFile(tmp)));
          if (frac >= hudBarMin) {
            await emit({
              event: "loading_ready", i, ticks, frac: +frac.toFixed(4),
              waitedMs: loadingWaitMs - Math.max(0, deadline - Date.now()),
            });
            return true;
          }
        } catch (err) {
          // 轮询本身坏掉不能拖垮"等待"这件事：记一次，然后退回"睡满"的老行为。
          if (ticks === 1) {
            await emit({ event: "loading_poll_error", i, error: String(err.message || err) });
            await page.waitForTimeout(Math.max(0, deadline - Date.now()));
            return false;
          }
        }
      }
      return false;
    };

    /**
     * 挂机检测（AFK Check）：游戏会不定期弹一个"把圆球拖到终点"的浮层，不解除就等着被踢。
     *
     * 放在**模型决策之前**，两个原因：
     *   ① 面板有时限，先花 1~3 秒问一次模型可能就来不及了；
     *   ② 面板挡着画面时模型容易把它误判成 ingame，然后对着面板按住左键乱打（有代价）。
     * 判定连拍两帧、要求两帧算出的通道/端点一致才认（见 afk.detectStable），误报压得很低；
     * 万一还是误报，代价也只是"点一下/拖一下"，可接受。
     *
     * @returns true 表示这一步已经用来处理面板了，主循环应当 continue 去重新截图。
     */
    const handleAfk = async () => {
      if (cfg.afk === false || Date.now() < afkCooldownUntil) return false;
      // 上一步画面里有面板/弹窗 → 这一帧别去跑挂机走廊检测。实测（2026-09-19）：背包/合成面板
      // 的 UI 会被 detectStable 误判成"把圆球拖到终点"的走廊，于是对着面板反复拖、还拖不开
      // （afk_afk_failed / still_there / failStreak 一路叠到冷却）。面板挡着时角色本来就动不了、
      // 也不该被踢，所以直接跳过，交给下面的 panel 分支去关面板。
      if (lastPanelLikely) {
        await emit({ event: "afk_skipped_panel", i, reason: "panel_or_popup_open_last_frame" });
        return false;
      }
      const det = await afk.detectStable(page, core, pixels, { screenshot: s.screenshot });
      if (!det.found) return false;
      // 死亡结算页短路（dsh 视觉模型复核确认：AFK 走廊/圆点判据会把死亡页的
      // 白色尸体+十字+花瓣光点误判成"拖球到终点"面板）。命中就别当 AFK 处理，
      // 直接交回主循环 —— 下方死亡分支会用像素定位绿「继续」按钮复活。
      { const dImg = (await shotPix()).img; if (mon.detectDeathRespawn(dImg).found) { await emit({ event: "afk_skipped_death", i, reason: "death_screen_masquerading_as_afk" }); return false; } }
      run.afkSeen += 1;
      const an = det.analysis || {};
      // 留一份样本：真机上"面板长什么样"是稀缺素材，而回归测试要靠真图才敢改判据
      // （这次就是缺一张全屏正样本）。只留最近 20 张，且**不影响主流程**。
      let sample = null;
      try {
        const sdir = `${dir}/afk-samples`;
        await fs.mkdir(sdir, { recursive: true });
        sample = `${sdir}/afk-${runId}-${i}.png`;
        await fs.copyFile(s.screenshot, sample);
        const old = (await fs.readdir(sdir)).filter((f) => f.endsWith(".png")).sort();
        for (const f of old.slice(0, Math.max(0, old.length - 20))) await fs.unlink(`${sdir}/${f}`);
      } catch { sample = null; }
      await emit({ event: "afk_detected", i, ok: det.ok, reason: an.reason, thickness: an.corridorThickness,
        lenRatio: an.lenRatio, dot: an.dot, endFrom: an.endFrom, frames: det.frames, ms: det.ms, sample });
      if (det.ok) {
        const res = await afk.solve(page, core, pixels, {
          analysis: det.analysis, screenshot: det.shot,
          onEvent: async (e) => { const { event, ...rest } = e; await emit({ event: `afk_${event}`, i, ...rest }); },
        });
        if (res.solved) {
          run.afkSolved += 1; afkFailStreak = 0;
          await emit({ event: "afk_result", i, solved: true, tries: res.tries, dragMs: res.dragMs, ms: res.ms });
        } else {
          run.afkFails += 1; afkFailStreak += 1;
          await emit({ event: "afk_result", i, solved: false, tries: res.tries, reason: res.reason, failStreak: afkFailStreak });
          // 连着解不开就别硬拖了（每拖一次都是在面板上乱点）—— 冷却一段时间再试
          if (afkFailStreak >= (cfg.afkFailCap ?? 3)) {
            afkCooldownUntil = Date.now() + (cfg.afkCooldownMs ?? 90000);
            await emit({ event: "afk_cooldown", i, ms: cfg.afkCooldownMs ?? 90000 });
          }
        }
      } else {
        // 像面板但解不出来：多半是上一次拖失败之后卡在"Ready/被踢"那种状态。
        // 绿色「继续」按钮能点就点一下重新进服；点不到就交给正常流程处理。
        const r = await afk.clickReady(page, core, pixels, (await shotPix()).img);
        if (r.ok) run.afkReadyClicks += 1;
        await emit({ event: "afk_ready", i, ok: r.ok, reason: r.reason, at: r.at });
      }
      return true;
    };

    /**
     * 读一次 HUD：经验条（等级进度）+ 卡组（花瓣）。
     *
     * 节奏：每 hudEveryMs 读一次（默认 4s）。**不是每步都读**，因为读它要解一次
     * 1910×842 的 PNG（几十毫秒），没必要跟着每一步跑；而等级/卡组的变化尺度是"秒~分钟"。
     *
     * 成本控制的核心在卡组这一侧：
     *   ① 像素先判"变没变"（几乎零成本，且已用多帧投票把误报压到实测 0）；
     *   ② **只有真变了**才调模型认一次"这几个格子是什么花瓣"，而且认完之后
     *      **可以**从这批观测里长颜色锚点（`mergeCardAnchors`，2026-09-27 起）——
     *      必须认得出是哪张卡、同色见过 ≥2 次、且向量空间不反对，才落进
     *      `hud-color-anchors.json`，下次直接用。
     *      （更早的做法是把「底色 → 稀有度」直接落盘成字典 hud-colors.json，
     *        已于 2026-09-27 删除：它没有任何反对意见的来源，越跑越脏。）
     */
    const readHud = async () => {
      const { img } = await shotPix();
      // 认出"这几天卡分别是什么"。限频：卡组可能连着报几次变化，模型不必跟着连跑。
      // 除了"变了"要认，**每轮首次读出**也要认一次 —— 否则一趟下来卡组没变过，
      // 用户就永远看不到花瓣清单（面板上会是空的）。
      const nameDeckNow = async (deck, rec) => {
        if (cfg.hudVlm === false) return;
        if (Date.now() - deckNamedAt < (cfg.hudVlmMinMs ?? 30000)) return;
        //
        // ⚠️ 认名之前先确认**这一帧真的在局内**（2026-09-24 加）：
        //    修完格数写死的 bug 之后又取了 5 个样本，其中 **1 次整块 12 格全被读成「基本」**
        //     —— 那一帧压根不是正常局内画面（背包/设置面板挡住了卡组栏，或正在加载/切区域），
        //    模型看到一片糊，就**全都答最常见的那个名字**（提示词里还专门说过"基本"最常见，
        //    等于给它递了一根最顺手的拐杖）。
        //    判据用 hudBarFrac（底部花瓣栏黄框占比，与界面语言无关）：面板一开它就被遮住，
        //    正好把这批"不该读"的帧一起挡掉。
        //    ⚠️ 挡掉只是**这一次不认**，下一轮 / 下一次卡组变化仍会再试，不会永久丢名字。
        const hfDeck = hudBarFrac(img);
        if (hfDeck < hudBarMin) {
          if (Date.now() - deckSkipLogAt >= 60000) {
            deckSkipLogAt = Date.now();
            await emit({
              event: "petal_names_skipped", i,
              hudFrac: +hfDeck.toFixed(4), min: hudBarMin,
              reason: "这一帧不在局内（卡组栏被遮住或还在加载），本次不认名",
            });
          }
          return;
        }
        //
        // 🔴 **第二道闸：这一帧的卡组栏到底看没看清**（2026-09-25 加）。
        //    第一道闸（hudBarFrac）判的是"底部花瓣栏在不在"，但 florr 改了槽框样式之后那条
        //    判据已经基本失效（详见 hudBarFrac 的长注释），阈值只能放到 0.002 —— 等于不拦。
        //    于是真机上出现了这样的帧：`ocrRead 6/14`，上排 4 格底色全是 `#503020`（暗棕，
        //    不是任何稀有度配色，是图标色/遮罩），模型把整排顺手答成「花粉/玻璃/玫瑰」——
        //    正是 2026-09-24 那次"整块全读成「基本」"的同一个坑，只是换了个马甲。
        //    这道闸不看黄框，看**更本质的东西**：这一帧有多少格真的读到了**合法的稀有度底色**。
        //    卡组栏被面板盖住 / 卡片正在淡入 / 整排压暗 → 底色读不到 → 比例掉下去 → 不认名。
        //    （配合 isJunkBg：草地背景、图标色这类冒牌货现在会被判成"读不到"，所以它们
        //     不会反过来把比例撑起来 —— 两处是同一件事的两半。）
        const deckTotal = Math.max((deck.slots || []).length, 1);
        const deckSeen = (deck.slots || []).filter((s) => s.ok).length;
        const deckSeenFrac = deckSeen / deckTotal;
        // 0.7 意味着 10 格里至少 7 格读到底色。分母是 `deck.slots.length`，会随游戏改版走：
        // 旧 UI 是 7+7=14（实测能读满 14/14），2026-10-01 天赋刷新改版后是 2×5=10，
        // 于是同一条 0.7 变成「读到 ≥7 格」—— 比例口径不变，别照着旧日志里的 `deckSeen:"10/14"`
        // 去反推阈值，那个分母已经不存在了。
        // ⚠️ 用 `??` 兜底：0 是"永远不挡"的合法值，不能被 Number(...) > 0 吞掉。
        const deckSeenMin = cfg.hudDeckSeenMin ?? 0.7;
        if (deckSeenFrac < deckSeenMin) {
          if (Date.now() - deckSkipLogAt >= 60000) {
            deckSkipLogAt = Date.now();
            await emit({
              event: "petal_names_skipped", i,
              deckSeen: `${deckSeen}/${deckTotal}`, seenFrac: +deckSeenFrac.toFixed(3), min: deckSeenMin,
              hudFrac: +hfDeck.toFixed(4),
              reason: "这一帧卡组栏没看清（读到底色的格子太少：整排被盖住/在淡入/压暗），本次不认名",
            });
          }
          return;
        }
        deckNamedAt = Date.now();
        try {
          //
          // ⚠️ 认名走**多帧投票**（petalnames.nameRound），不是单次 `mon.nameDeck`。
          //    单帧的单次印象 ≈ 噪声：真机上同一帧里两个相同图标被念成「玫瑰」和「花粉」，
          //    跨帧还会「花粉→基本」地抖。投票表用「像素稀有度|图标指纹」当主键，
          //    赢者通吃、平票确定性、冲突双方各扣一票；**票数 ≥2 才叫 stable**
          //    （stable 的才允许占决策位，1 票的只显示，0 票的照样留 null）。
          //    顺带把没认出来的格子用一次**补扫**（只问那几格）救回来，而不是整帧作废。
          const pn = (await import("./petalnames.mjs"));
          //
          // 专用文字识别先跑一遍，把卡面上的字**逐字**读出来（见 ocr.mjs 的注释：
          // 多尺度投票、不二值化、conf 只在平票时参考）。
          // 好处有两层：① 名字的来源从"模型猜"变成"认字"，不再污染按指纹分组的投票表；
          //            ② 整副卡组都读到时，这一轮**一次模型都不调**（省 11~31s）。
          // ⚠️ 读不到/识别器缺失一律 fail-soft：ocr 为空时行为与旧版完全一致，不要在这里抛。
          let ocrRes = null;
          if (ocrOn) {
            try {
              ocrRes = ocr.readDeckText(img, mon.slotBoxes(img), pixels, {
                scales: ocrScales, minVotes: ocrMinVotes, singleConf: ocrSingleConf,
              });
            } catch (e) {
              await emit({ event: "ocr_error", why: String(e?.message || e).slice(0, 200) });
            }
          }
          const round = await pn.nameRound(vlm, cfg.provider, img, deck, petalNames, {
            refine: cfg.hudRefine !== false,
            ocr: ocrRes,
          });
          if (!round.named.ok) { await emit({ event: "petal_names", ok: false, raw: round.named.raw }); return; }
          // （这里原来是 `mergeColors` 把「色号→稀有度」写进 hud-colors.json，2026-09-27 删除：
          //   它没有任何反对意见的来源，模型把黄/蓝/紫全学成"普通"就是这么来的。
          //   现在"认不出"靠下面 `mergeCardAnchors` 补 —— 先看清楚是哪张卡，再建锚点。）
          // ⚠️ 落盘结果必须**看得见**：以前是 `try {...} catch {}`，写失败也一声不响 →
          //    日志上"投票在跑"，盘上却一个字节都没有，排查时完全无从下手。
          //    2026-09-24 实锤过一次：`saveReg(路径, 表)` 少传了 fs → `FsLike(undefined)` →
          //    直接 `return false`，而且**旧代码把它吞进 catch 当"没得存"**，谁也看不出来。
          //    现在用 `saveRegDetailed` 把失败原因分门别类带出来（no-fs / write-threw:EACCES …），
          //    面板上一眼能看出是"没传 fs"还是"盘不让写"。
          let namesSaved = false, namesEntries = Object.keys(petalNames.names || {}).length, namesWhy = "ok";
          try {
            const sr = await pn.saveRegDetailed(petalNamesPath, petalNames, fs);
            namesSaved = sr.ok; namesWhy = sr.why;
          } catch (e) { namesSaved = false; namesWhy = `throw:${e?.code || e?.message || "err"}`; }
          if (!namesSaved) namesEntries = -1;   // -1 = 写失败（面板上直接显示"未落盘"）
          // 每个格子的名字是**谁给的**：ocr（专用识别器，跨尺度投票一致）/ model（VLM）/ table（只有历史票）。
          // 出了"认错卡"先把这一列看清楚，不要去猜模型。
          const srcOf = (row, i) => {
            const n = (round.named?.slots || []).find((x) => x.row === row && x.i === i);
            if (n?.source) return n.source;
            return (ocrRes?.slots || []).some((x) => x.row === row && x.i === i && x.name) ? "ocr" : "table";
          };
          const slots = (round.resolved || []).map((r) => ({
            row: r.row, i: r.i, name: r.name, rarity: r.rarity,
            bg: mon.hexOf(deck.slots.find((s) => s.row === r.row && s.i === r.i)?.bg) || null,
            icon: r.icon, votes: r.votes, stable: r.stable, why: r.why, isNew: !!r.isNew,
            src: srcOf(r.row, r.i),
          }));
          if (rec) rec.names = slots;
          gameStats.petals = { at: new Date().toISOString(), runId, slots };
          // ── 颜色的向量空间：**从认出来的卡牌身上长锚点**（2026-09-27 用户定调）──
          //   一条观测 =（这一格的底色向量 + 卡名 + 稀有度 + 图标指纹）。卡名来自"看那张卡"
          //   （识别器读字 / 模型看卡图），颜色来自像素，两边在同一格对齐 —— 于是
          //   "什么颜色对应什么稀有度"是**从卡牌数据里长出来的**，不是人写的枚举。
          //   进门要过两道闸（见 colorvec.anchorsFromCards）：① 必须认出是哪张卡（否则
          //   图标色会混进来当底色）；② 同一条"颜色+卡名+稀有度"要见过 ≥2 次。
          //   ⚠️ 落事件：长了几条、拒了几条、拒的原因，一眼能看出"颜色空间有没有在长"。
          const anchorCards = slots
            .filter((s) => s.bg && s.name && s.stable)
            .map((s) => ({ bg: mon.vecOfHex(s.bg), rarity: s.rarity, name: s.name, icon: s.icon, stable: s.stable }))
            .filter((c) => c.bg);
          const anchorRes = anchorCards.length
            ? mon.mergeCardAnchors(anchorCards)
            : { added: 0, rejected: [], n: mon.anchorSnapshot().length };
          if (anchorRes.added) {
            // 落盘：失败要看得见（这个项目栽过太多次"写失败被 try{}catch{} 吞掉"）。
            const sv = await mon.saveAnchors(colorAnchorsPath, fs);
            await emit({
              event: "color_anchors", added: anchorRes.added, n: anchorRes.n,
              saved: sv.ok, savedN: sv.n, saveWhy: sv.why || null,
              cards: anchorCards.slice(0, 6).map((c) => `${c.name}:${c.rarity}`),
            });
          }
          if (anchorRes.rejected.length) {
              await emit({
                event: "color_anchor_rejected", n: anchorRes.rejected.length,
                why: anchorRes.rejected.slice(0, 6).map((r) => `${r.why}${r.got ? `(${r.got}≠${r.want})` : ""}`),
              });
              // 同上：交给 RSI 的观测口。HUD 颜色锚点反复不匹配 = 识别侧在飘，不修正，只记账。
              await know.recordReadIssue("florr.io", {
                type: "hud_anchor", runId,
                detail: anchorRes.rejected.slice(0, 3)
                  .map((r) => `${r.why}${r.got ? `(${r.got}≠${r.want})` : ""}`).join(" | "),
                screen: action.screen,
              });
          }
          await emit({
            event: "petal_names", slots,
            votes: round.votes, refined: round.refined, conflicts: round.conflicts || [],
            stable: slots.filter((s) => s.stable).length,
            // 🔴 「查不到＝新卡」必须看得见：这张卡是不是**这一轮才第一次认出来**，
            //    光看 name/votes 分不清"认新了"和"早认了"。`why=new-petal/borrowed` 就是它。
            fresh: slots.filter((s) => s.isNew).length,
            suspects: (round.suspects || []).map((s) => `${s.row}:${s.i}=${s.name}`),
            namesSaved, namesEntries, namesWhy,
            // 专用文字识别的结果要能一眼看见：读了几格 / 有没有走到"全靠 OCR、不调模型"/
            // 它跟模型读法打架的格子（打架说明有东西要查，不是随便打个日志）。
            ocrRead: round.ocrRead ?? 0, ocrTotal: round.ocrTotal ?? 0,
            ocrOnly: !!round.ocrOnly,
            ocrWeak: (ocrRes?.weak || []).map((w) => `${w.row}:${w.i}=${w.name}(${w.conf})`),
            ocrConflicts: (round.ocrConflicts || []).map((c) => `${c.row}:${c.i} ocr=${c.ocr} model=${c.model}`),
            src: slots.map((s) => `${s.row}:${s.i}=${s.src}`).filter((v) => !v.endsWith("=table")),
            // ⚠️ `hudFrac` 打进**成功**路径（当初只在 skipped 那条路上记）：2026-09-25 为了
            //    搞清楚"为什么 petal_names 越跑越少"，得把真帧离线重跑一遍 hudBarFrac 才看
            //    出 ingame 帧全在 0.0029~0.0079。以后**别再离线重算** —— 这里会现成带上。
            //    下次 UI 一动，先看这个字段的分布，再决定要不要动 `hudBarMin`。
            hudFrac: +hfDeck.toFixed(4), hudBarMin,
            ocrOn,
            // 卡组栏看清了多少格 —— 与上面那道 skipped 闸同一个量，成功路径也记一份，
            // 这样"认名准不准"能直接对上"那一帧看没看清"。
            deckSeen: `${deckSeen}/${deckTotal}`, seenFrac: +deckSeenFrac.toFixed(3),
            // 卡组这一帧的搜索框是谁给的：`model`（区域分类赢）/ `fallback`（模型框没读出、
            // 同帧退回常量带）/ `registry`（压根没有稳的模型框）。UI 挪位置时先看这个字段。
            regionSrc: deck.regionSrc, regionRoi: deck.geoRoi === true, geoBand: deck.geoBand,
          });
        } catch (e) {
          await emit({ event: "petal_names", ok: false, error: String(e.message || e) });
        }
      };

    // ↑ 上面这几行注释（区域分类的来龙去脉 + regionRetryMs / regionMaxAttempts / regionTimeout
    //   几个开关的取值理由）说明的**定义**已搬到本文件更靠前处（shotPix 之后）：
    //   ensureLayoutGroup / ensureUiLayout / ensureZoneLayout / ensurePanelLayout / defWithRegion。
    //   搬出去的理由：调用点在 readHud 之外（天赋面板 / 花瓣面板），定义必须与调用点同层。

      /**
       * 同一帧里"先按模型框读、读不到就退回兜底框再读一次"。
       *
       * 为什么不直接等 `maxFails` 帧再判 stale：像素扫描很便宜（一次几十毫秒量级），
       * 而模型框偶尔会偏 —— 与其先白读 6 帧，不如此刻就退一次，**当帧拿到正确读数**，
       * 同时把"模型框这一帧没成"记进闭环，票自然会被扣掉。
       * 返回值里带 `regionSrc`（`model` / `fallback`），直接进事件 —— 排查时一眼能看到
       * "这块到底是谁给的框、这一帧又是谁读出来的"。
       */
      const readRegion = (name, fn, isOk = (r) => !!r.ok) => {
        const model = layout.boxOf(name);
        const used = layout.usedModel(name);
        const a = fn(model);
        // 🔴 模型框"这一帧算成功"必须意味着**读数真的来自这个框**（2026-09-26 真帧实测）：
        //    `readDeck` 在 roi 里探不到卡组时会**静默回落静态常数**，照样读出 14 格 →
        //    于是一个"框住半屏、压根没框到卡组"的粗框会被记成成功，闭环从此再也纠不动它
        //    （`probed:false` 是唯一的破绽；实测那个粗框在 4 张局内帧上全是 probed=false 而 valid=14）。
        //    readXp 没有 probed 字段 → 对它无影响。
        const okA = isOk(a) && (!used || a?.probed !== false);
        if (okA || !used) {
          layout.reportOutcome(name, okA);
          return { ...a, regionSrc: used ? "model" : layout.sourceOf(name) };
        }
        const fb = layout.fallbackOf(name);
        if (!fb) { layout.reportOutcome(name, false); return { ...a, regionSrc: "model" }; }
        const b = fn(fb);
        layout.reportOutcome(name, false);        // 模型框这一帧没成 → 记一笔（够了就重新投票）
        return isOk(b) ? { ...b, regionSrc: "fallback" } : { ...a, regionSrc: "model" };
      };

      // ★ `ensureDeckCells` 放在 `ensureUiLayout` **前面**：卡组是这一帧唯一"几何错了就整排读错"的
      //   区域（首个采样框压草地 → 其余 4 格读到左邻格，一次错 5 格），而 `ingame` 那组是"框宽一点
      //   窄一点都无所谓"的普通框 —— 抢同一轮那一次提问时，先救代价大的那边。
      //   两者**各自的节流键**（`DECK_CELLS_KEY` vs `"ingame"`），所以谁问都不占对方闸门：
      //   本轮问槽位不耽误下一轮问区域框。共用一键的写法看着更"省"，实际是永久互斥（见上面那段）。
      await ensureDeckCells();
      await ensureUiLayout();
      await ensureZoneLayout();          // 小地图单独一次（分组的理由见 games.json 的 $groupComment）

      const xp = readRegion("hudXp", (roi) => mon.readXp(img, { roi }));
      if (xp.ok) {
        // 🔴 精度别截：这里曾经是 toFixed(3)（= 0.1 个百分点一档）。而实测一条命能跑几十分钟、
        //    本级经验也才涨零点几个百分点 —— 一截就全成同一个数，面板上"经验提升速度"
        //    恒为 0（看着像坏了，其实是读数被自己砍掉了）。条长本身是像素连续的，
        //    没必要压到 0.1%，留 5 位给细化速率留出余量。
        run.xpPct = Number(xp.ratio.toFixed(5));
        // 经验条位置缓存给"等级识别"当锚点（等级数字画在条正中）。条的位置会跟着区域分类
        // 给的框走，所以这里每次**真读到**都刷新一次 —— 缓存里永远是最新一次读出来的那个框。
        if (xp.barBox) run.barBox = xp.barBox;
        if (run.xpStartPct == null) run.xpStartPct = run.xpPct;
        // 本条命的基线还没起算就先锚在第一次真读到的位置上（开局第一次读到经验条时）。
        // 不锚的话第一条命的起点是 null → xpDelta 判 no_reading → 那条命的经验奖励白丢。
        if (xpLifeStartPct == null) { xpLifeStartPct = run.xpPct; xpLifeStartLevel = run.lastLevel; }
        run.xpSamples += 1;
        // 曲线按时间抽稀（每 20s 一条），长跑几百步也不会把 run 记爆
        const last = run.xpSeries[run.xpSeries.length - 1];
        if (!last || Date.now() - t0 - last.ms >= 20000) {
          run.xpSeries.push({ ms: Date.now() - t0, level: run.lastLevel, pct: run.xpPct });
          if (run.xpSeries.length > 400) run.xpSeries.splice(0, run.xpSeries.length - 400);
        }
        // 心跳事件：面板要能实时显示"这一级打到多少了"，不能只等 stats.json 落盘
        if (Date.now() - xpLogAt >= (cfg.xpLogMs ?? 30000)) {
          // 速率拿"距上次心跳"这段算（没上次的就退到本条命起点）。
          // ⚠️ 只发绝对 pct 是不够的：不同等级升一级要的经验差 120 倍，
          //    光看 pct 会把"高等级涨得慢"误读成"打法变差"。所以经验点数、速率、
          //    还要多久升级一并带上 —— 这三个才是能横向比的数字。
          const xd = xpCurve.xpDelta(
            xpLastEmit ? { level: xpLastEmit.level, pct: xpLastEmit.pct }
                       : { level: xpLifeStartLevel, pct: xpLifeStartPct },
            { level: run.lastLevel, pct: run.xpPct });
          const rate = xpCurve.xpRate(xd, xpLastEmit ? Date.now() - xpLastEmit.at : Date.now() - lifeStartAt);
          const etaMs = xpCurve.xpEtaMs({ level: run.lastLevel, pct: run.xpPct, levelsPerHour: rate.levelsPerHour });
          // 🔴 只在这一跳**真的动过**之后才把基线挪到当下（原来无条件挪）。
          //    为什么必须改：心跳是 30s 一次（`xpLogMs`），而 28 级本级要 2600 点经验、
          //    实测一条命只涨 ~2%/小时 —— 30s 内的增量约 0.002 个百分点。往 5 位小数一舍
          //    （`toFixed(5)`），每一次 dPct / xpPoints 都变成 0，于是 62 条心跳里 59 条 dPct=0，
          //    面板"经验/小时"恒为 0，看着像坏了。
          //    不挪基线的话增量一路攒着，等到"下一次真的动了"那一条一次性报出来，
          //    而 rate 用的窗口也跟着变长（xpRate 取的是 `now - xpLastEmit.at`），水到渠成。
          //    真·跨级（xd.levels !== 0）本来就会立刻挪，不受影响。
          if (xd.ok && xd.levels !== 0) xpLastEmit = { level: run.lastLevel, pct: run.xpPct, at: Date.now() };
          xpLogAt = Date.now();
          await emit({ event: "xp", i, level: run.lastLevel, pct: run.xpPct, samples: run.xpSamples,
                       dPct: xd.ok ? Number(xd.pctGain.toFixed(5)) : null,
                       xpPoints: xd.ok ? Math.round(xd.xp) : null,
                       xpNeed: xpCurve.xpToNext(run.lastLevel),
                       lvPerHour: rate.levelsPerHour == null ? null : Number(rate.levelsPerHour.toFixed(4)),
                       xpPerHour: rate.xpPerHour == null ? null : Math.round(rate.xpPerHour),
                       etaLevelMs: etaMs == null ? null : Math.round(etaMs),
                       regionSrc: xp.regionSrc, regionRoi: xp.roi === true });
        }
      } else if (xp.why) {
        hudErr += 1;
      }

      // 卡组同理：模型给的"底部那两排"框 → 读不到就退回注册表那段常量带。
      // ⚠️ 判"成没成"用 `valid > 0` 而不是 `ok`：`ok` 要求 ≥7 格（决策门槛），
      //    而"框选对了没有"这件事只要**读出了格子**就算成立 —— 门槛不同，别混用。
      //    `roi` 那条路只作兜底 —— 像素缝探测在新 UI 下会把整排钉在过期常量上（见 monitor.mjs
      //    的 `modelRowsToGeometry` 长注释），宁可用常量几何也不要用"缝探测 + 常量互校"。
      // ⚠️ 判"成没成"用 `valid > 0` 而不是 `ok`：`ok` 还带着"≥7 格"这种**时代门槛**，
      //    而"几何选对了没有"这件事只要**读出了格子**就算成立 —— 门槛不同，别混用。
      const cells = layout.cellsOf(CELLS_REGION);
      const deck = readRegion("deck", (roi) => mon.readDeck(img, { roi, ...(cells ? { cells } : {}) }),
        (r) => !!r.probed || r.valid > 0);
      // 闭环：只在这一帧**真的用了模型几何**时才回报 —— 用了模型几何却在错位置采不到底色，
      // 说明模型给的是"看着像槽位的另一处"，该撤票重攒（否则它会一直稳着不动）。
      if (cells) layout.reportOutcomeCells(CELLS_REGION, deck.valid > 0);
      // ---- 卡牌数的三个数（口径 2026-10-02 定死）----
      //   `cards`      = 几何给出的**槽位总数**（这局解锁了几格）
      //   `cardsRead`  = 这一帧**真读到底色**的格数（`valid`）—— 真正可信的那部分
      //   `cardsTrust` = 几何是探出来的（true）还是回落静态常数的（false）
      // 🔴 为什么必须带 `cardsTrust`：`readDeck` 在 roi 里探不到卡组时会**静默回落静态
      //    常数**，照样读出 14 格（见上面 readRegion 的注释）—— 于是"卡牌数 = 14"
      //    有可能只是个常量在说话，画面上压根没框到卡组。不带这个标记，面板和 RL
      //    就会把假读数当真；而卡牌数正是"衡量 RSI 的第二重要指标"。
      const deckCount = {
        cards: Array.isArray(deck.slots) ? deck.slots.length : null,
        cardsRead: Number.isFinite(Number(deck.valid)) ? Number(deck.valid) : null,
        cardsTrust: deck.probed === true,
      };
      run.deckCount = deckCount;
      const st = hudTracker.push(deck);
      if (st.first) {
        run.deck = st.stable;
        run.deckSig = st.vector;
        await emit({ event: "hud_deck", i, first: true, vector: st.vector, rarityCounts: deck.rarityCounts,
                     ...deckCount,
                     regionSrc: deck.regionSrc, probed: deck.probed, geoWhy: deck.geoWhy });
        await nameDeckNow(deck, null);
      }
      if (st.changed) {
        const a = String(st.from).split("|"), b = String(st.to).split("|");
        const diff = a.map((x, k) => (x === b[k] ? null : k)).filter((k) => k !== null);
        run.deckChanges += 1;
        run.deck = st.stable;
        run.deckSig = st.vector;
        // **先发事件、再记账**。反过来试过：记账那句抛异常会把事件一起吞掉，
        // 于是"卡组确实变了"这件事在日志里彻底消失（真机第 34 步踩到）。事件是信号，
        // 记账是衍生品 —— 信号永远不该因为衍生品出错而丢失。
        lastXpProgressAt = Date.now();   // 换花瓣也算进展：刷新"卡死"基线，避免误判强制搬迁
        await emit({ event: "petal_change", i, diff, level: run.lastLevel, rarityCounts: deck.rarityCounts,
                     ...deckCount, vector: st.to });
        const rec = { at: new Date().toISOString(), runId, level: run.lastLevel, diff, from: st.from, to: st.to,
                      cards: deckCount.cards };
        gameStats.petalChanges.push(rec);
        gameStats.petalChanges = gameStats.petalChanges.slice(-100);
        await nameDeckNow(deck, rec);
      } else if (Date.now() - deckNamedAt >= (cfg.hudVlmRefreshMs ?? 600000)) {
        // 周期性兜底重认（2026-09-22 加）。原来只在"首次读出"和"真变化"时才认名字，
        // 于是这一趟里**头一次认失败**（模型抽风 / 帧太糊 / 卡槽压根没读出来）就会让面板
        // 一直停在旧数据 —— 实测事故：连续 6 轮 `hud_deck`/`petal_names` 0 次，面板卡槽
        // 卡片停在 8 小时前。根因（`slotBg` 亮度地板滤掉紫/蓝系底色）已修，这里再加一道
        // **周期性兜底**：不靠"事件恰好发生"来刷新，认失败下一轮也能自己恢复。
        // 间隔默认 10 分钟（一次 VLM 调用，可忽略），且仍受 hudVlmMinMs 的 30 秒地板约束。
        await nameDeckNow(deck, null);
      }
      return { xp, deck, st };
    };

    /**
     * 区域地图：认出"现在在哪个区域"，并把它记到账本上。
     *
     * 四步，**模型只在第 3 步兜底**：
     *   ① 像素：这一帧有没有区域名文字行（不在局内 / 纯色 → null，直接返回）；
     *   ② 像素说"跟上次读数时不一样"→ **专用识别器**读这行字（多尺度投票）；
     *      没变 → 复用上次的名字，连识别器都不跑；
     *   ③ 识别器读不出（没编 / 投票不够 / 报错）→ 才**问模型**这行字是什么；
     *   ④ 把名字喂给账本，换了区域就发 `zone_enter` 事件。
     *
     * ⚠️ 整段兜住：识别器崩溃 / 模型抽风 / 网关超时只是"这帧没名字"，绝不能拖垮主循环。
     */
    const readZone = async () => {
      const { img } = await shotPix();
      // ★ 区域层给的 `minimap` 框 → 推出名字行（见 zone.mjs 的 `nameRowFor`）。
      //   ⚠️ 只有**模型真答对过**才把它当候选排在最前：`boxOf` 没票时返回的是注册表那条
      //      `fallback`，而它就是面板本身的框、推出来的名字行与写死候选**逐像素相同** ——
      //      无条件传的话每一帧都顶着 `src:"model"`（日志骗人），闭环还会把它记成一次成功。
      //      "模型没答对 → 一个候选都不加"这道闸由 `sourceOf === "model"` 保证，
      //      逐像素退化等价由 `test-zone.mjs` 钉住。
      const panelBox = layout.sourceOf(ZONE_REGION) === "model" ? layout.boxOf(ZONE_REGION) : null;
      const p = zoneTracker.push(img, { panelBox });
      if (!p.sig) return null;                 // 不在局内（menu/loading/结算页）

      // 闭环：模型框**这一帧被墨迹闸采信**（`src === "model"`）才算成功，否则记一笔；
      // 记够 `maxFails` 次 `LayoutTracker` 会把框撤掉、退回注册表并重新攒票。
      // 🔴 **只在局内帧上评价**（读代码时发现的必然坑，不是保险）：标题页的小地图是另一套几何
      //    （面板边长 99 vs 298），那一帧模型框**永远不可能**赢 → 每读一次就记一笔失败 →
      //    攒够就被撤 → 回局内重新攒票 → 在"局内没错、标题页全错"之间**反复横跳**，
      //    而日志上看起来只是"模型不太行"。判据用 `p.side`：只有这一帧选中的是**局内大面板**
      //    时，模型框输了才算真的输了。
      if (p.src === "model") layout.reportOutcome(ZONE_REGION, true);
      else if (p.src === "candidate" && p.side === zoneMod.zoneBoxes(img)[0].side) {
        layout.reportOutcome(ZONE_REGION, false);
      }

      const now = Date.now();
      let name = p.id;                          // 像素说"没变"时这里带着上次的名字
      let asked = false;
      if (!p.same) {
        asked = true;
        // ★ 识别器优先：印在屏幕上的字交给专用识别器，这一路 0 次模型调用。
        //   2026-09-26 七张真帧实测 6/6 全对（含死亡页的灰遮罩那张）；同一时期旧路径 82% 答 null。
        zoneOcrTried += 1;
        const zn = zoneMod.readZoneName(img, { panelBox });
        // `err` 与 `miss` 分开记：`err` 是**机器坏了**（没编/被删/抛异常），
        // `miss` 只是**这一帧没读出来**（画面问题）。两者的修法完全不同，混成一个数就白记了。
        const ocrBroken = zn.why === "no_ocr" || zn.why === "ocr_error";
        if (ocrBroken) zoneOcrErrors += 1;
        if (zn.name) {
          zoneOcrOk += 1;
          name = zoneTracker.settle(p.sig, zn.name);
          zoneKnown.add(zn.name);              // 也喂给模型的参考表，帮它的兜底认字
          await emit({
            event: "zone_named", i, name: zn.name, ok: true, src: "ocr",
            // ⚠️ `src` 说的是"这个名字是谁读的"，`boxSrc` 说的是"这一帧的**框**是谁给的"
            //    （`"model"` = 区域层那条 minimap 框，`"candidate"` = 写死候选）。
            //    两个字段混成一个就没法回答"这次读错，是名字读错还是框给错"。
            boxSrc: p.src,
            agree: zn.agree, votes: zn.votes, reads: zn.reads, asked: zoneCalls,
          });
        } else {
          // 识别器没读出来 —— **先留痕，再退回模型**。
          // 为什么必须留痕：识别器坏掉和"这一帧真没有名字"在**结果上完全一样**（都退模型、
          // 都可能拿 null），不留痕就没人知道该去查识别器还是该去查画面。
          // 但也不能每次刷（`zoneEveryMs` 15s 一次，坏一小时就是 240 行）：前 5 次逐条报，
          // 之后每 50 次报一条；总数永远在 summary 的 `zoneOcr.miss` 里，一条都不会丢。
          zoneOcrMiss += 1;
          if (zoneOcrMiss <= 5 || zoneOcrMiss % 50 === 0) {
            await emit({
              event: "zone_ocr_miss", i, why: zn.why || "unknown", broken: ocrBroken,
              reads: zn.reads || null, err: zn.error || null, total: zoneOcrMiss,
            });
          }
          zoneCalls += 1;
          const hint = [...zoneKnown].slice(-6).join("、");
          const r = await zoneMod.nameZone(vlm, cfg.provider, img, { hint, panelBox });
          name = zoneTracker.settle(p.sig, r.name);
          if (r.name) {
            zoneKnown.add(r.name);
            await emit({ event: "zone_named", i, name: r.name, ok: true, src: "model", asked: zoneCalls });
          } else {
            // 读不出也要落个事件：否则"一直读不出"会变成静默退化（面板上什么都没有，
            // 谁也不知道是模型瞎了还是压根没在跑）。
            await emit({
              event: "zone_named", i, name: null, ok: false, src: "model",
              ocrWhy: zn.why || null, fallback: name, raw: r.raw || r.error || null,
            });
          }
        }
      } else if (name && now - zoneNamedAt >= zoneRecheckMs) {
        // ★ 周期复核：像素去重偶尔会把"其实换了区域"误判成"没变"（同区域渲染抖动），
        //   所以不管像素怎么说，到点就强制重读一次。这是唯一能纠正记账错误的闸门。
        zoneTracker.invalidate();
        zoneNamedAt = now;
        return readZone();
      }
      if (asked) zoneNamedAt = now;

      const moved = zoneLedger.tick(name);
      // ★ 2026-10-04 修：zoneCurrent 只对「具体区域名」推进，绝不接受 OCR/VLM 失败的匿名记账名
      //   （区域#N）。原因：overleveled 危险闸门靠 zoneCurrent 判定「bot 是否在该区等级过高」，
      //   而花园的识别器约一半帧读不出名字 → zoneCurrent 长期抖到 区域#N → 闸门永远 isOverleveled=false
      //   → 平凡怪（工蚁/瓢虫/幼蚁）的 VLM 误读把 danger 顶到 0.7+ → hazard_avoid 永久后撤死循环。
      //   具体区域名才推进；匿名兜底保留在 ledger（供 zone map 统计）但绝不污染 zoneCurrent。
      if (zones.isConcreteZone(name)) {
        zoneBeforeLeave = name;           // 死亡时画面已经是结算页，得靠它记"死在哪个区域"
        if (moved && moved.to) zoneCurrent = moved.to;
      }
      if (moved && moved.to) {
        await emit({ event: "zone_enter", i, from: moved.from, to: moved.to,
          zones: zoneLedger.export().length, sticky: !zones.isConcreteZone(name) });
      }
      return name;
    };

    /**
     * 拿一个界面元素的精确位置。三种来源**按可靠性排序**逐个试：
     *   ① 注册表里的实测坐标（有的话）—— 它只是"提示"，交给像素再校正一次；
     *   ② 模型在这一步给出的坐标 —— 用像素**免费**校正（snapPoint），不额外调模型；
     *   ③ 让模型现找（新游戏、没有注册表数据时走这条）。
     * 全部失败才返回 ok:false —— 调用方必须放弃这一步，而不是"随便点一下"。
     */
    const locateButton = async (kind, modelAt, expectSize, extraHint) => {
      const { img: im, b64: bb } = await shotPix();
      const c = { ...uiCtx, img: im, b64: bb };
      // ⚠️ extraHint 为 null 时**不要**传 { hint: null } ——
      //    resolveTarget 用 `extra.hint !== undefined` 判覆盖，null 会把注册表里
      //    实测坐标一并清掉，于是白白退到"逐级二分"（实测一次 44 秒）。
      const r0 = await uiLoc.findOn(page, core, c, kind, extraHint ? { hint: extraHint } : {});
      if (r0.ok && r0.source !== "model") return r0;   // 高置信度来源，直接用
      if (modelAt) {
        // 模型坐标不可信，但"像素免费校正一下"值得一试（不额外调模型）
        const fix = uiLoc.correctPoint(im, modelAt, { expectSize });
        if (fix.ok) return { ok: true, at: fix.at, box: fix.box, source: "model+pixel", why: fix.why };
        if (r0.ok) return r0;
        return { ok: true, at: fix.at, box: fix.box, source: "model", why: fix.why };
      }
      return r0;
    };

    let action = null;

    // ---- 廉价挂死快判：主线程卡住时，后面的 AFK 检测/模型决策/点击全是白费 ----
    // 实测（florr.io 卡在「连接中……」）：**截图照常能拍**（截图不走页面 JS），画面看着也
    // 像个正常界面，但 `page.evaluate` 一直不返回 —— 光看截图永远看不出"卡了"。
    // 旧流程只能等模型连续判 loading（默认 12×25s ≈ 5 分钟）才触发重载，白烧几分钟 + 十几次调用。
    // 这里 3 秒探一次：挂了就立刻重载 + 重放入口步骤。
    if (!(await core.probeAlive(page, hungProbeMs))) {
      hungStreak += 1;
      // 连着重载也挂 → 说明不是"偶发卡顿"而是服务端/网络侧的问题。此时**退避**而不是猛刷：
      // 30s → 1min → 2min …（上限 15min）。既不空转烧资源，也不至于把整轮挂机判死。
      if (hungStreak > 1) {
        const backoffMs = Math.min(30000 * 2 ** (hungStreak - 2), 15 * 60 * 1000);
        await emit({ event: "page_hung_backoff", i, hungStreak, backoffMs });
        await page.waitForTimeout(backoffMs);
      }
      await emit({ event: "page_hung", i, streak: hungStreak, probeMs: hungProbeMs });
      // ⚠️ 这一处**故意不走 reloadGate**：它治的是"页面 JS 冻死"（evaluate 3 秒不返回），
      //    与"服务端繁忙、一直连接中"是两种病。冻死时页面不会再自己好起来，越早重载越好，
      //    而且这里本来就有自己的退避（30s→1min→2min…上限 15min，见上面 hungStreak）。
      //    反过来说：三个节点繁忙时页面是**活的**（probeAlive 通过），根本不会走到这里。
      await page.reload({ waitUntil: "domcontentloaded" });
      await page.waitForTimeout(def.loadMs || 15000);
      await replayEntry("page_hung_replay", i);
      restarts += 1;
      run.restarts += 1;
      loadingStreak = 0;
      dismissStreak = 0;
      inLife = false;
      await know.recordRestart(key, { screen: "hung", reason: "page_hung", runId });
      await emit({ event: "restart", i, screen: "page_hung", restarts });
      continue;
    }
    hungStreak = 0;   // 探活通过 = 页面是活的，连续挂死计数清零

    // 挂机检测优先于模型决策：面板有时限，而且挡着画面时模型会误判
    try {
      if (await handleAfk()) continue;
    } catch (err) {
      // 挂机解除失败绝不能拖垮主循环；冷一下再试，别每步都去戳面板
      afkFailStreak += 1;
      await emit({ event: "afk_error", i, error: String(err.message || err), failStreak: afkFailStreak });
      afkCooldownUntil = Date.now() + 15000;
    }
    try {
      // 把准星画在截图上再问模型 —— 它才看得见"自己现在指在哪"，从而校准坐标
      const sp = await shotPix();

      // ── 作战计划（决策层 → 操控层，2026-09-27）─────────────────────────────
      // 玩家定调：**决策这种频率不高的都用 122B**。这一层每 ~3 分钟问一次（换命/换打法会提前），
      // 定出「目标地点 / 优先攻击 / 优先收集」，然后**每一步**都注入操控提示词（3B 会把
      // 几步没再提的目标忘掉，所以每步都注入，哪怕内容没变）。
      // ⚠️ 这是一次**阻塞调用**（15~20s，和区域分类同款代价）；只有上一帧确认在局内才问。
      //    失败不清空旧计划、且把 lastAttemptAt 顶到现在 —— 否则失败会在**每一步**都重试，
      //    把 122B 打成常驻阻塞（regionMaxAttempts 那个教训在这里同样适用）。
      if (cfg.planner !== false && lastScreen === "ingame") {
        const pNow = Date.now();
        const wantPlan = planner.shouldReplan({
          plan: planState.plan, lastPlanAt: planState.at, lastAttemptAt: planState.at,
          planLife: planState.life, planMode: planState.mode,
          lifeStartAt, mode: activeMode, now: pNow,
        }, { everyMs: cfg.planEveryMs });
        if (wantPlan) {
          const pt0 = Date.now();
          try {
            const planTimeout = Number(cfg.planTimeoutMs) > 0 ? Number(cfg.planTimeoutMs)
              : (regionTimeoutMs > 0 ? regionTimeoutMs : 90000);
            const raw = await vlm.call(regionProvider, sp.b64, planner.buildPlannerPrompt({
              level: run.lastLevel,
              modeLabel: lastStrategyRes?.label,
              modeReason: lastStrategyRes?.reason,
              topCause: knowledgeSummary?.topCause,
              // 点天赋 / 查背包这两件事 2026-09-27 起也交给决策模型 —— 把它需要的账给它：
              // 天赋点还剩多少（上次面板读数）、背包多久没看了。null = 不知道，别让它瞎猜。
              talentPoints: lastTalentPoints,
              bagMsSince: lastBagAt > 0 ? Date.now() - lastBagAt : null,
              lastPlanText: planState.planText || "",
              // 地图 / 区域（2026-09-30）：当前所在区域 + 等级 → planner 生成"能去哪 / 还差几级解锁"。
              zoneRaw: zoneCurrent,
              // 阶段目标（升级 vs 攒卡）的判据：是否停滞、停滞多久、卡牌效率最近是否还在增长、RL 的 Q 表。
              stalled: lastStrategyRes?.stalled === true,
              sinceLevelUpMs: lastLevelUpAt == null ? null : Date.now() - lastLevelUpAt,
              effGain: rlLastEffGain,
              rl: rlState,
            }), { router: false, timeoutMs: planTimeout });
            const plan = planner.normalizePlan(JSON.parse(vlm.extractJson(String(raw || ""))));
            if (!plan) throw new Error("plan shape invalid");
            planState = {
              plan, at: Date.now(), life: lifeStartAt, mode: activeMode,
              planText: planner.planBlock(plan, Date.now(), { madeAt: Date.now() }),
            };
            await emit({
              event: "plan", i, model: regionProvider.model, ms: Date.now() - pt0,
              madeAt: planState.at,
              target: plan.target, attack: plan.attack, collect: plan.collect,
              // 卡组构筑思路 / 点天赋思路：planner 给决策模型的"为什么"，面板要呈现（见 dashboard.py）。
              // 整组可选 —— 模型答不出来就是 null，不影响计划其它部分。
              build: plan.build, talent: plan.talent,
              // 本阶段目标（升级/攒卡/均衡，2026-09-30）；null = 模型没表态。
              focus: plan.focus,
            });
          } catch (err) {
            // 失败：旧计划照旧生效（如果有），只是把下次尝试推迟一个周期 —— 别每步都撞 122B。
            planState.at = Date.now();
            await emit({ event: "plan_error", i, ms: Date.now() - pt0, error: String(err.message || err).slice(0, 160) });
          }
        }
      }

      // ---- 玩家指令：每步取一次（pending→active / active→过期收尾） ----
      // 取指令失败绝不能拖垮决策：这里出任何岔子都当作"没有指令"，照旧跑。
      try {
        const ins = instruct.take(instructDir, { now: Date.now(), ttlMs: instructTtlMs });
        instructBlock = instruct.block(ins.rec, Date.now(), ins.rec?.ttlMs || instructTtlMs);
        if (ins.kind === "activated" || ins.kind === "expired") {
          await emit({
            event: "instruct", i, state: ins.kind === "activated" ? "active" : "expired",
            id: ins.rec?.id || null, text: ins.rec?.text || null,
            ttlMs: ins.rec?.ttlMs || instructTtlMs,
          });
        }
      } catch (err) {
        instructBlock = "";
        await emit({ event: "instruct_error", i, error: String(err.message || err).slice(0, 160) });
      }

      vlmMeta = null;
      if (Date.now() >= endAt) { stopReason = "time_cap"; break; }
      action = await vlm.decide(cfg.provider, withCursor(sp.img, sp.b64, cursorAt), def, {
        knowledge: knowledgeBlock, strategy: strategyBlock,
        // 地图/区域短提示（2026-09-30）：只讲"当前区域适不适配"，免得 3B 把"等级过高导致画面变暗"
        // 误判成死亡/加载。认不出区域时 buildZoneHint 返回空串 → 等于没有这一块。
        map: zones.buildZoneHint({ level: run.lastLevel, currentRaw: zoneCurrent }),
        // 作战计划每步都注入（玩家定的节奏）：哪怕内容没变也要再提一遍 ——
        // 3B 会在几步之内把没再提的目标忘掉。只有上一帧确认在局内才注入。
        plan: lastScreen === "ingame" ? planner.planBlock(planState.plan, Date.now(), { madeAt: planState.at }) : "",
        // 玩家指令放最末尾（越靠后执行越坚决）；块内自带保命让位条款。
        instruct: instructBlock,
        cursorAt,
        onMeta: (m) => { vlmMeta = m; },
      });
      // 模型调用可能跨过截止时间，迟到的动作不能再下发。
      if (Date.now() >= endAt) { stopReason = "time_cap"; break; }
      lastScreen = action?.screen || null;
      consecutiveFail = 0;
      // 死亡结算页兜底（dsh 视觉模型复核确认）：决策模型偶尔把死亡页误判成 ingame/loading，
      // 于是对着结算页按住左键乱打或空等。用纯像素"绿「继续」+灰「关闭」"配对纠正，
      // 避免误判；精度在近千张真机帧上验证为 100%（命中全部落在 (0.499,0.61)）。
      if (action.screen !== "dead") {
        const dr = mon.detectDeathRespawn(img);
        if (dr.found) {
          await emit({ event: "death_corrected", i, from: action.screen, at: dr.at, source: dr.source });
          action = {
            ...action, screen: "dead", clickAt: dr.at,
            stats: { ...(action.stats || {}), deathCause: action.stats?.deathCause || null },
          };
        }
      }

      // ---- 模型危险预判 → 秒级避险 ----
      // 每步都会问模型"接下来几秒会不会死"（danger 0..1 + 威胁名），这里兜两件事：
      //  ① 立刻停手：提示词已要求 danger 超阈值时 hold=0，但模型常有"再打一下"的惯性，
      //     这里强制归零 —— 贪刀是主要死因之一，而游戏加载慢，死一次的代价不低。
      //  ② 连续高危累加 dangerStreak，交给策略层绕过 90 秒滞回立刻转"保守求生"。
      const dangerRaw = Number(action.danger) || 0;
      let dangerNow = dangerRaw;
      // betterflorr 画布直读等级（run.bf.level）是「当前真实等级」的权威来源：
      // 若该区已 overleveled（等级远超区的攻击上限），VLM 把平凡怪误读成高危是已知现象，
      // 这种危险度必须压为 0，否则会陷入「蚜虫判 0.7 → 永久后撤」的死循环。
      const bfLv = run.bf && typeof run.bf.level === "number" ? run.bf.level : null;
      if (bfLv != null && zoneCurrent != null && action.screen === "ingame" && dangerRaw >= hazardDanger) {
        if (zones.isOverleveledForZone(bfLv, zoneCurrent)) {
          dangerNow = 0;
          await emit({ event: "hazard_suppressed", i, danger: dangerRaw, threat: action.threat,
            level: bfLv, zone: zoneCurrent,
            why: "overleveled：betterflorr 数据闸门判定 VLM 误读（平凡怪），危险度压为 0" });
        }
      }
      // 非 ingame 画面（死亡页/菜单/加载）谈不上危险，别把上一命的危险度带过来
      lastDanger = action.screen === "ingame" ? dangerNow : 0;
      if (action.screen === "ingame" && dangerNow >= hazardDanger) {
        dangerStreak += 1;
        if (action.hold > 0) {
          await emit({
            event: "hazard_avoid", i, danger: dangerNow, threat: action.threat,
            wasHold: action.hold, streak: dangerStreak, note: "高危：强制停手撤离",
          });
          action = { ...action, hold: 0 };
        }
      } else {
        dangerStreak = 0;
      }
    } catch (err) {
      consecutiveFail += 1;
      await emit({ event: "vlm_fail", i, consecutive: consecutiveFail, error: String(err.message || err) });
      if (consecutiveFail >= 5) { stopReason = "vlm_fail_cap"; break; }
      await page.waitForTimeout(5000);
      continue;
    }

    // ★ `st` = 模型这一帧回报的现场数据（= `action.stats`），必须在**步骤作用域**里绑一次。
    //   ⚠️ 2026-09-26 事故（新起的 daemon **每步都抛** `ReferenceError: st is not defined`，
    //      连续 6 次；而 315 步的老进程一点事都没有 —— 它不是老代码有问题，是老进程跑在
    //      "抽取之前"那版代码上）：等级识别器那一路引用 `st.level`，可 `const st` 只存在于
    //      `readHud` 内部 —— 2026-09-24 把 `readHud` 挪进旁路队列（`side.schedule`）时把 `st`
    //      **一起带走了**，步骤主循环里再引用就是未绑定标识符。
    //      `node --check` 照不出来（这是作用域问题，不是语法问题），只能靠真机跑起来才曝光。
    //      教训：**把函数搬进回调里，别把它内部的局部量留在调用方**。
    const st = action.stats || {};

    // 模型发生了切换（主模型挂了降级 / 冷却结束恢复）就单独记一条：
    // 静默降级和"表面在跑其实一直在用备胎"是无人值守最难发现的问题。
    if (vlmMeta?.model && vlmMeta.model !== lastModelName) {
      if (lastModelName) {
        await emit({
          event: "model_switch", i, from: lastModelName, to: vlmMeta.model,
          tries: vlmMeta.attempts, via: vlmMeta.via,
        });
      }
      lastModelName = vlmMeta.model;
    }

    // ---- 界面语言：模型报"界面语言不对" → **由代码修**（写设置 + 重载），不让模型碰设置菜单 ----
    // 分工的理由和别处一致：模型只负责"我看不懂这屏的字"这个**语义判断**（它比像素可靠），
    // 至于"怎么改"是**确定性动作**，交给代码 —— 写 localStorage（游戏自己就存那儿）+ 重载页面
    // （florr 只在加载时读这个设置，不重载改了也不生效），不点设置菜单（canvas 界面点错会改坏别的设置）。
    //
    // 为什么要**连续 2 步都报**才动手：3b 模型很弱，会在看不懂的画面上把这个字段当占位符复述
    // （本轮实测踩到：界面明明已经是中文，它连着 3 步都填 "zh_CN"）。而修一次要整页重载 ——
    // florr 加载慢、还会丢掉当前这一局，代价不对称，所以要求佐证（同 menuStreak/dangerStreak 的思路）。
    // 再加 `langActed` 一轮一次：重载之后界面就对了，同一轮里没必要来第二遍。
    if (action.lang) langStreak += 1; else langStreak = 0;
    if (action.lang && langStreak === 2 && !langActed) {
      langActed = true;
      // 落盘的值**永远是注册表里的目标值**，不是模型挑的那个：模型这个字段是"信号"（界面不对），
      // 不是"设定"。否则模型今天说 en 明天说 zh_CN，会和每轮开局的钉死互相打架。
      await emit({ event: "lang_request", i, want: action.lang, apply: langWant, key: langKey });
      try {
        // ⚠️ 为什么用 `ensureStorage`（幂等）而不是 setStorage 自己配一次重载 —— 两个理由，都是踩过的：
        //
        // ① **"写"和"重载"必须原子，不能拆开**。第一版是 `setStorage`（无条件写）+ 随后走
        //    `reloadIfAllowed` 闸门重载。可闸门是会**退避拒绝**的：一旦被拒，就留下一个半成品状态 ——
        //    localStorage 已经是 zh_CN、页面还渲染着葡语。而下一轮开局那次核对读到"已是目标值"
        //    → 记 `lang_ok` → **再也不修**。原事故顺着另一扇门回来了。
        //    `ensureStorage` 是"先读 → 真不一致才写 → 写完自己重载"，不存在这个中间态。
        //    （round_start 那次钉死用的也是它；它的重载是原语自带的，不归 reloadGate 管。）
        //
        // ② **3b 的误报在这里零代价**。提示词里 `lang` 的唯一合法取值就是 `zh_CN`（= 目标值），
        //    所以它其实只表达一件事："这屏的字我读不懂"。界面本来就对时它也会照抄（实测），
        //    而 ensureStorage 读到"已是目标值"就**整步跳过：不写、不重载** —— 不会白丢一局。
        //    实测旧版 9 分钟里被误报骗了 6 次整页重载（白丢 6 局）。
        const fixLog = await core.runSteps(
          page,
          [{ type: "ensureStorage", items: { [langKey]: langWant }, settleMs: 8000 }],
          {},
        );
        const changed = (fixLog || []).some((l) => /已重载生效/.test(l));
        if (changed) {
          await replayEntry("lang_fix", i);   // 重载后回到开始页，得重走入门口才拿得回对局
          await emit({ event: "lang_applied", i, want: action.lang, key: langKey, apply: langWant });
        } else {
          // 界面本来就是目标语言 → 模型误报（3b 常见）。不重载、不写，只留痕供排障。
          await emit({ event: "lang_false_positive", i, want: action.lang, key: langKey });
        }
      } catch (err) {
        // 修语言失败不能拖垮整轮 —— 只记账，下一步照常跑（界面将就着也能跑，只是保命卡分类会退化）
        await emit({ event: "lang_apply_failed", i, want: action.lang, error: String(err?.message || err).slice(0, 120) });
      }
      continue;   // 这一步已经用来修语言了，重新截图再决策
    }

    steps += 1;
    await emit({
      event: "decision", i, ...action,
      model: vlmMeta?.model || null, via: vlmMeta?.via || null, tries: vlmMeta?.attempts || null,
      screenshot: s.screenshot,
    });

    // ---- 命的口径：**对局入口**统一计时（务必在下面读等级之前执行）----
    // 一条命从"角色真的站在对局里"那一刻开始算：首次进游戏、每次复活后回到对局，都在这里起算。
    // 放在这个位置（而不是"点开始/点复活"那两处）的原因，真机上都踩过：
    //   ① 点开始之后要等 afterStartMs(20s)，加载慢时更久 —— 在那里起算，等真的进游戏时，
    //      配装"刚复活 90 秒内"的窗口已经过期；
    //   ② 点复活之后画面还会停在结算页/主菜单好几步（实测 4 步 ≈ 2 分钟）——
    //      在那里起算，窗口同样被等待吃光。
    // 而且必须排在下面"记账"之前：lifeStartLevel 要在这里清空，紧接着由这一步的读数重新种下，
    // 否则死的会是**上一条命**的起始等级。
    // 附带好处：死亡事件里的 livedMs（这条命活了多久）从此只算"真的在对局里"的时间，
    // 不再把加载/菜单的等待算进去 —— 策略层赖以决策的存活时长才准。
    if (action.screen === "ingame" && !inLife) {
      // 只在"真的是一条新命"时才重置计时：切区域时的 loading、误判的 menu 都是临时离开，
      // 不重置生命计时（否则天赋"需活过 30 秒"的窗口永远走不完，见 genuineLifeEnd 注释）。
      if (isFreshLife({ screen: action.screen, inLife, genuineLifeEnd, lifeStartAt })) {
        lifeStartAt = Date.now();
        lifeStartLevel = null;
        // 新的一条命 → 经验基线跟着挪到当下（RL 要的是"这条命涨了多少"，不是"这轮涨了多少"）
        xpLifeStartLevel = run.lastLevel;
        xpLifeStartPct = run.xpPct;
        lastLevelUpAt = lifeStartAt;
        await emit({ event: "life_start", i, reason: "回到对局，这条命开始计时" });
      }
      inLife = true;
      genuineLifeEnd = false;
      // 真的回到对局 = 服务端这一轮是好的，退避时钟从头开始。
      // 这样"曾经繁忙过一晚上"不会连累一次偶发掉线的恢复速度：
      // 下次再卡住时，第一刷仍是"攒够耐心就刷"，而不是接着昨晚的 60 分钟慢慢磨。
      const usedReloads = reloadGate.reset();
      if (usedReloads > 0) await emit({ event: "reload_gate_reset", i, usedReloads });
    }

    // ---- 等级：读**屏幕上的那个数字**，不是问模型（2026-09-26，判据见 monitor.readLevel）----
    // 模型回报的 `stats.level` 有一个**系统性误读**：florr 的等级是像素风字体，那个 `8` 在 3B
    // 眼里就是 `3` —— 真值 `28级` 被稳定答成 `23级`/`23`（8 轮日志 899 次 = 全部等级回报的 43%）。
    // 而下面那道"只能 +1"的跳级护栏，本意是挡"画面跑偏到别的网页上读 HUD"，结果被这堆误读喂成了
    // **230 次误杀**：拦下的其实是**正确值**。代价是 `level_up` 事件、升级时刻（天赋点数的排期就
    // 靠它）、`gameStats.best.level`、经验曲线里的 `level` 字段全是错的 —— 测量口径一旦会撒谎，
    // 后面所有基于它的判断都白做。
    // 所以真值改由**专用识别器**读，模型读数降级成兜底（识别器没编/关掉时）与对照。
    let ocrLevel = null;
    // `closed` = 这条读数里有几票带"数字右边界证据"（识别器认出了那个「级」）。见 monitor.levelReadClosed：
    // 它决定"还没有基线时的三位数"能不能被采信 —— `20级` 被读成 `204` 正是"没有右边界证据"的形状。
    let lvClosed = 0;
    if (levelOcrOn && action.screen === "ingame") {
      try {
        // 锚点 = 经验条（等级数字画在它**正中**）。条不会动，所以缓存一次就够；
        // 缓存由下方 readHud 每次成功读到经验条时刷新（区域分类若把 hudXp 挪了，缓存跟着挪）。
        if (!run.barBox) {
          const probe = mon.readXp(img);
          if (probe.ok && probe.barBox) run.barBox = probe.barBox;
        }
        if (run.barBox) {
          const lv = mon.readLevel(img, { barBox: run.barBox, prev: prevLevel });
          levelOcrTried += 1;
          lvClosed = lv.closed || 0;
          if (lv.ok) { ocrLevel = lv.level; levelOcrOk += 1; } else { levelOcrMiss += 1; }
          // 留痕只在"读法变了"或"读不出"时：这张数字每帧读到的都是同一串，每步都记会把日志淹掉。
          const reads = (lv.reads || []).join(" ");
          if (!lv.ok && (reads !== run.levelReads || !run.levelWeakLogged)) {
            run.levelReads = reads;
            run.levelWeakLogged = true;
            await emit({ event: "level_ocr_weak", i, reads: lv.reads, prev: prevLevel, why: lv.why });
          } else if (lv.ok && reads !== run.levelReads) {
            run.levelReads = reads;
            run.levelWeakLogged = false;
          }
        }
      } catch (e) {
        levelOcrErrors += 1;
        // 只报前 3 次：识别器坏了的话每步都会抛，全记等于刷屏。
        if (levelOcrErrors <= 3) {
          await emit({ event: "level_ocr_error", i, error: String(e?.message || e).slice(0, 140) });
        }
      }
    }
    const modelLevel = mon.parseLevelText(st.level);
    // 真值优先；识别器这一帧没有可信读数时才用模型的（**退化等价**：没编识别器、或 `--level-ocr off`
    // 时，行为与本改动前完全一致）。注意 `parseLevelText` 也吃模型那侧：实测 3b 多数时候回的是
    // **字符串** `"14级"`（一份日志 99 次），旧代码用 `typeof === "number"` 把它整个静默丢掉了。
    // ⚠️ 唯一的例外（本轮第二个实证，代价是**整轮等级记账卡死**）：**还没有基线** + 三位数 +
    //    没有右边界证据 + 模型也不认这个数 → 退回模型。有基线时"真值 20 被读成 204"会以"跳级"
    //    的形式被记账层拦下（`LEVEL_RESYNC_MAX`：实测误读是 +183~+194，真漏读是个位数），
    //    但**一开始就没有基线**时没有任何东西能指出它在撒谎：它会被写进 `startLevel`/`bestLevel`/
    //    `prevLevel`，之后所有真实读数（20…28）全部变成"回退"被拒。模型虽然会犯 8→3 的错（43%），
    //    但它**不会把「级」吃成数字**，量级可信 —— 两害相权取其轻。
    // 2026-10-04：betterflorr 画布直读等级（run.bf.level）是「游戏数据」的权威来源，比模型
    // （8→3 的 28→23 误读）和 HUD 像素 OCR 都稳。若有，覆盖 ocrLevel，让 pickLevelRead 优先采信它
    // （src:"ocr"），从而修正 29↔"38级" 这类误读残留在 run.lastLevel 上的问题。run.bf 在上一次 bf
    // 抽干时写入（summarizeReadings 的单调非降护栏已确保其稳定），这里取上一轮的可靠值即可。
    if (run.bf && typeof run.bf.level === "number") {
      ocrLevel = run.bf.level;
      lvClosed = Math.max(lvClosed, 1);  // 给「右边界证据」一票，确保「无基线三位数」场景也能被采信
    }
    const pick = mon.pickLevelRead({ ocr: ocrLevel, model: modelLevel, closed: lvClosed, from: prevLevel });
    if (pick.suspect) {
      levelSuspects += 1;
      await emit({ event: "level_ocr_suspect", i, ocr: ocrLevel, model: modelLevel, closed: lvClosed,
                   reads: run.levelReads, total: levelSuspects,
                   why: "还没有基线，而这条三位数读数没有右边界证据、模型也不认它 —— 退回模型" });
    }
    const seen = pick.level;
    const seenSrc = pick.src;
    // 🔴 一次性探针（2026-10-02）：「识别器到底跑没跑」在日志里**平时完全看不见** ——
    //    `level_ocr_weak` 只在读失败时记、`level_model_mismatch` 只在双方都有值且不等时记，
    //    于是"识别器压根没生效"与"识别器每帧都读对"在日志里长得一模一样（实测日志 1790913320
    //    整轮 `level_model_mismatch=0`，正好掩盖了识别器一次都没产出值）。这条只在前两帧打一次，
    //    把 `levelOcrOn` / `ocrAvail` / 实际用的 `barBox` / 采信来源 `seenSrc` 一次摊开：
    //    重启后看这一条就能判定整条等级链路有没有真的接上，平时零噪音。
    if (i <= 1) {
      await emit({ event: "level_ocr_probe", i, levelOcrOn, screen: action.screen,
                   ocrAvail: ocr.ocrAvailable(), barBox: run.barBox || null,
                   ocr: ocrLevel, model: modelLevel, seen, seenSrc });
    }
    if (ocrLevel != null && modelLevel != null && ocrLevel !== modelLevel) {
      levelModelMismatch += 1;
      // 这类分歧每步都会发生（模型把 28 读成 23）→ 只记前 20 次，够看出来就行。
      if (levelModelMismatch <= 20) {
        await emit({ event: "level_model_mismatch", i, ocr: ocrLevel, model: modelLevel,
                     raw: String(st.level ?? "").slice(0, 20), total: levelModelMismatch });
      }
    }
    // 🔴 2026-10-02：**只有对局帧才有等级数字可看**。上面那段 OCR 已经用 `screen === "ingame"` 的
    //    门槛把菜单/加载页跳过了（那里 HUD 不在画面上，读不到东西是对的）—— 但下面这段**记账**
    //    当时还是照样跑，于是只剩模型一个来源，而实测 3B 在死亡结算页会回报一个完全不同的数
    //    （`daemon-1790914925.log` i=4：`screen:"menu"` 且 `stats.level:14`，对局里一直是 28）：
    //      · 每死一次就白记一条 `level_up_rejected` + 一次 `diagnoseFrame`（真 VLM 调用，有预算）；
    //      · 更糟的是它可能发生在**还没有基线**时 —— 旧形态 `from=14 → to=28`（基线先被菜单帧的
    //        14 建起来，之后所有真值 28 全变成"跳级"）走的正是这条路径。
    //    所以非对局帧直接不参与记账：基线原样沿用上一帧，也不发任何事件（零噪音）。
    //    代价检查：`seen` 在这段之后没有任何消费者（已逐行核过 2278~2384），跳过不会漏掉别的逻辑。
    const inGameFrame = action.screen === "ingame";
    if (seen != null && inGameFrame) {
      // ⚠️ `run.lastLevel` **只在这个读数被采信时才写**（旧代码是无条件写的）：一次 `28→14` 的
      //    误读会把曲线上的等级悄悄改小，比"少记一次升级"更难被发现。
      // ⚠️ 三个"本轮的起点/最佳"字段**只在读数被采信时**才写（下面 `if (!reject)` 里）。
      //    旧代码把它们放在合理性校验之前**无条件**写 —— 于是**一次误读就能把"本轮最佳等级"
      //    抬到三位数**（历史日志里 `bestLevel=151`、`709` 就是这么来的），而且它会一直留在
      //    summary 与经验曲线里，事后没人能判断那个数字是真是假。
      // ★ 合理性校验：florr 的等级只会**一级一级**涨，所以"升级"必须满足 to === from + 1。
      //
      // 为什么要在记账处拦一道（2026-09-19 实测，代价是一个假结论）：
      //   页面跑偏到一张网页后台（`http://…:3000/`）时，HUD 是**从那网页上**读"等级/经验条"的，
      //   于是日志里出现了 `from=0→to=8`、`from=1→to=9` 这种物理上不可能的跳级。
      //   我当轮直接把 `level_up` 事件当成了"第一次真的在升级"写进试跑结论 —— 是错的，
      //   数字本身就自证了它不可能。测量口径比功能更怕被污染：数字一旦会撒谎，后面所有判断都白做。
      //   所以这里只认 +1；跳级算一次"读数不可信"，只记事件、不进统计。
      //
      // 🔴 2026-09-26：**这条护栏必须区分"读数来自谁"**。它原来只有一个来源（模型），于是一次
      //    "跳级"既可能是"画面跑偏"、也可能是"模型又读错了"，两者混在一起没法分。现在真值来自
      //    识别器，跳级的含义变了 —— 那是**中间有几步没读到**（面板挡住经验条、或那几帧没凑够票）：
      //      · `src="ocr"` → 真值不会骗人 → 按新值**重新对齐**（记 `level_resync`，不记 rejects）；
      //      · `src="model"`（识别器不可用）→ 保持原判：当噪声拒掉（`level_up_rejected`）。
      //    另加一路"读数变小"：同一账号等级**只增不减**，变小必然是不可信读数 —— 旧代码没拦它，
      //    于是一次 `28→14` 的误读会把 `run.lastLevel` 悄悄改小，升级曲线跟着错。
      // 记账策略抽成一个纯函数（`monitor.classifyLevelRead`）—— 抽出来的理由不是好看，而是
      // **"一次误读污染整轮"这条链只有抽成纯函数才能用离线真帧复现**（纯函数测试照不到这里）。
      // 它返回 5 种动作：init / same / step / resync / reject（判据全在那边，这里只做副作用）。
      const from = prevLevel;                    // ★ 先留一份旧值：下面会推进基线
      // ★ 「连续说了同一句话」的计数（含本次）：同一个 `seen` 被拒过多少次。值变了就从 1 起算。
      //   它是"基线才是错的那一个"的唯一证据 —— 判据与理由都在 monitor.classifyLevelRead。
      const streak = seen != null && levelRejectStreak.value === seen ? levelRejectStreak.count + 1 : 1;
      const cls = mon.classifyLevelRead({ from, seen, src: seenSrc, repeats: streak });
      const resync = cls.action === "resync";
      const reject = cls.action === "reject";
      const levelStepOk = cls.action === "step";
      const rejectWhy = cls.why;
      levelRejectStreak = reject ? { value: seen, count: streak } : { value: null, count: 0 };
      if (!reject) {
        // 只有**采信过的**读数才推进基线、才写进 run（含"本轮的起点/最佳"）—— 被拒的值不参与任何后续判断。
        if (run.startLevel == null) run.startLevel = seen;
        if (lifeStartLevel == null) lifeStartLevel = seen;   // 本条命第一次看到等级，作为起点
        if (run.bestLevel == null || seen > run.bestLevel) run.bestLevel = seen;
        prevLevel = seen;
        run.lastLevel = seen;
        run.levelSeenSrc = seenSrc;
        run.levelSeen = seen;
      }
      if (resync) {
        levelResyncs += 1;
        const lifeMs = Date.now() - lifeStartAt;
        await emit({ event: "level_resync", i, from, to: seen, lifeMs, total: levelResyncs,
                     src: seenSrc,
                     // `forced` = 走的是"基线自锁"那条出口（同一个读数连续被拒 N 次），而不是
                     // 常规的"跳幅在 maxJump 以内"。两者事后要能分开看：常规 resync 说明漏读了几步，
                     // forced 说明**之前的基线整个是错的** —— 它一出现就该去查基线当初怎么建立的。
                     forced: cls.forced === true,
                     why: cls.forced
                       ? (cls.down
                         // 往下对齐 = 基线当初被模型带高了（那一帧识别器弱票、模型回了个偏大的数）
                         // —— 没有这条出口，真值再也不进来，只能等一次死亡把 run 重置。
                         ? `同一个识别器读数连续被拒 ${streak} 次 —— 错的是基线（它被模型带高了），往下对齐`
                         : `同一个识别器读数连续被拒 ${streak} 次 —— 错的是基线，按它对齐`)
                       : "识别器读出的真值跳级（中间漏读），按新值对齐" });
        // 跳级没法知道"是哪一步升的"，但**升级这件事确实发生过**，而且刚拿到的天赋点是真实的。
        // 所以照常记进 levelUps（带 `resync:true`，让事后统计能把它们与 +1 的精确升级分开），
        // 也照常触发天赋点：宁可能多开一次面板（代价很小），也别把点数压着不用。
        gameStats.levelUps.push({ at: new Date().toISOString(), from, to: seen, runId, lifeMs, resync: true });
        gameStats.levelUps = gameStats.levelUps.slice(-100);
        if (zoneBeforeLeave || zoneCurrent) zoneLedger.bump("levelUps", zoneBeforeLeave || zoneCurrent);
        lastLevelUpAt = Date.now();
        lastTalentAt = 0;
        talentBusyStreak = 0;
        await know.recordLevelUp(key, { runId, from, to: seen, lifeMs, resync: true });
      } else if (reject) {
        levelRejects += 1;
        // 被拒的读数**不推进 prevLevel、也不写 run.lastLevel** —— 基线只跟着"采信过的值"走。
        await emit({
          event: "level_up_rejected", i, from, to: seen, src: seenSrc,
          // `why` 与跳幅都来自 classifyLevelRead。实测两种成因的跳幅相差两个数量级
          // （误读 +183~+194 / 真漏读个位数），所以 `jump` 这个字段让日志一眼就能分开它们。
            why: rejectWhy, jump: from != null ? seen - from : null, total: levelRejects,
          });
          // 🔴 交给 RSI 的观测口（只记，不改行为）：等级读数被拒是识别侧的事，由 RSI 自己练；
          //    但 mistakes 原来只认 inert/stall/restart，全都没有"眼"的错 —— 不记这条，
          //    RSI 连"自己的等级读数在飘"都看不见，所谓"全部靠 RSI"就是空话。
          await know.recordReadIssue("florr.io", {
            type: "level_read", runId,
            detail: from != null ? `from=${from} to=${seen} why=${rejectWhy}` : `from=null to=${seen}`,
            screen: action.screen,
          });
        // 这是 4 份日志里出现最多的错误（66 次/4 轮），而它的成因只有推测（"屏幕跑偏了"）。
        // 在这里问一句"这一帧到底是什么"，就能把推测变成证据 —— 且不改变任何行为。
        await diagnoseFrame("level_up_rejected", i, { img });
      } else if (levelStepOk) {
        const lifeMs = Date.now() - lifeStartAt;
        gameStats.levelUps.push({ at: new Date().toISOString(), from, to: seen, runId, lifeMs });
        gameStats.levelUps = gameStats.levelUps.slice(-100);
        // 升级那一刻这一级打到了多少（经验条读数），一起记下来：
        // "升到 5 级时经验条才走了 3%"这种异常说明读数或对局有问题，事后能查。
        // 升级记到"在哪个区域升的"（面板据此出"各区域收益"）
        if (zoneBeforeLeave || zoneCurrent) zoneLedger.bump("levelUps", zoneBeforeLeave || zoneCurrent);
        // ⚠️ `from` 必须是上面那份**旧值快照**，不能写 `prevLevel`：基线在本段之前就被推进成 `seen` 了，
        //    写 `prevLevel` 会得到 `from === to === seen`（"21 级升到 21 级"）—— 旧代码正是这么写的，
        //    所以历史上所有 `level_up` 事件都看不出"从几级升上来的"。`from` 是同一函数里的局部快照，安全。
        lastXpProgressAt = Date.now();   // 升级是最强进展信号：刷新"卡死"基线
        await emit({ event: "level_up", from, to: seen, lifeMs, xpPct: run.xpPct, zone: zoneBeforeLeave || zoneCurrent });
        lastLevelUpAt = Date.now();
        // 升级 = 刚拿到天赋点 —— 下一步立刻去点掉，比干等轮询更准、也更及时。
        // （置 0 让下面的 interval 判定立即成立；真正执行完会由 talentRetryMs 重新排期）
        lastTalentAt = 0;
        // 新货源到了，busy 档的熔断计数也该清零：上一轮"卡在某节点反复花不完"
        // 不代表这一轮还会卡，不清零的话 busy 档一旦熔断就再也回不来了。
        talentBusyStreak = 0;
        // 升级速度是策略层的另一个核心信号：记下"从 X 级升到 Y 级花了多久"
        await know.recordLevelUp(key, { runId, from, to: seen, lifeMs });
      }
    }
    // HUD 进度监控：等级（经验条）+ 花瓣（卡组）。坏了不能拖垮游玩，所以整段兜住。
    //
    // ⚠️ 2026-09-24：这里原来是 `await readHud()`（外加一层 try/catch）。改成**旁路登记**，
    //    真正执行被推迟到这一步的 hold 等待期间（在循环末尾统一 drain）——
    //    认名只截图 + 问模型 + 记账，**不碰页面**，和"这一步往哪走"也没有因果关系。
    //    于是这一步的墙钟从 `决策 + 认名` 变成 `max(决策, 认名)`。
    //    排期表：登记 → 点击/hold（模型那边同时在跑）→ 末尾 drain。
    if (cfg.monitor !== false && cfg.hud !== false && action.screen === "ingame" && Date.now() - hudAt >= hudEveryMs) {
      hudAt = Date.now();
      // hud_error 这条信号不能因为搬进旁路就丢（面板上"最近一次读到等级"靠它）。
      side.schedule("hud", async () => {
        try {
          await readHud();
        } catch (err) {
          hudErr += 1;
          if (hudErr <= 3) await emit({ event: "hud_error", i, error: String(err.message || err) });
        }
      });
    }
    // ---- 区域地图（只在局内查，坏了不影响游玩）----
    // 同上：与认名同批并发（旁路队列的并发上限由 sideLimit 管）。
    if (cfg.zone !== false && action.screen === "ingame" && Date.now() - zoneAt >= zoneEveryMs) {
      zoneAt = Date.now();
      side.schedule("zone", async () => {
        try {
          await readZone();
        } catch (err) {
          // 只报前 3 次：这类错误一旦持续，刷屏反而淹没真正有用的信号
          if (zoneCalls <= 3) await emit({ event: "zone_error", i, error: String(err.message || err) });
        }
      });
    }
    // ---- betterflorr 式旁路读数：抽干 → 压成几条读数 → 写进日志 + 存进 stats ----
    // 全程包在 try 里且**不抛错**：旁路是观测用的，绝不能影响"这一步往哪走"。
    if (Date.now() - bfReadAt >= bfEveryMs) {
      bfReadAt = Date.now();
      try {
        const entries = await bfRead.drainBfReadings(page);
        if (entries.length) bfReads += entries.length;
        // prevLevel：等级只涨不跌，跨轮守住单调（真机实测不传它，level 会在
        // 29 / 57 / 170 之间乱跳 —— 170 是路上飘过的别人的等级，max() 必中它）
        const r = bfRead.summarizeReadings(entries, {
          prevLevel: run.bf ? (run.bf.level ?? null) : null,
        });
        run.bf = r;
        await flushStats(false);
        await emit({
          event: "bf_readout", i, frames: r.frames, reads: bfReads,
          // 🔴 sock/msgs 两个数必须跟着打出来：真机上「游戏没建 ws」和「建了但没推消息」
          //    在 byType={} / online=null 面前长得一模一样，没有计数就只能猜。
          socks: r.socks, msgs: r.msgs,
          online: r.online, serverTime: r.serverTime, serverCode: r.serverCode,
          superPing: r.superPing ? r.superPing.content : null, needUpdate: r.needUpdate,
          multiLogin: r.multiLogin, level: r.level, levelReads: r.levelReads.slice(0, 6),
          byType: r.byType, unknownFrames: r.unknownFrames, malformedFrames: r.malformedFrames,
          malformedSample: r.malformedSample,
          chatTail: r.chat.slice(-2),
        });
      } catch (err) {
        // 只报前 3 次：持续报错刷屏会淹没真正有用的信号
        if (bfReadErrs < 3) {
          bfReadErrs += 1;
          await emit({ event: "bf_readout_error", i, error: String((err && err.message) || err).slice(0, 140) });
        }
      }
    }
    if (Date.now() - lastStatWrite > 20000) {
      lastStatWrite = Date.now();
      await flushStats(false);
    }

    // ---- loading：默认只等，别点。点空气既无效又会把正常的等待打成重启风暴 ----
    // 例外：画面上有可关闭的浮层（教程『继续』、公告『关闭』）时必须点掉它，
    // 否则浮层会一直挡着「开始」按钮，等到天荒地老也进不去。
    if (action.screen === "loading") {
      inLife = false;   // 加载页不在对局里；真正回到对局时再重新起算这条命
      // 已知点不掉的浮层还挡着 → 多半是把"常驻浮层"误判成了 loading。
      // 真加载时点不点都一样，但按加载路径每次要等 loadingWaitMs（45s 级），代价太大；
      // 所以命中黑名单就只做短等，也不计入 loadingStreak（避免误触发整页重来）。
      const bx = action.clickAt;
      if (bx && inertClicks.some((p) => Math.hypot(p[0] - bx[0], p[1] - bx[1]) < 0.02)) {
        await emit({ event: "click_skipped", i, at: bx, reason: "浮层已知点不掉（loading 分支，只短等）" });
        await page.waitForTimeout(1500);
        continue;
      }

      if (action.clickAt) {
        dismissStreak += 1;
        if (dismissStreak <= dismissCap) {
          // 模型给的坐标常常差几十像素（实测），而"按钮就在这个点附近"是像素能免费验证的：
          // 就地做一次 snapPoint，找得到就用像素质心，找不到就原样用模型坐标。
          const { img: im } = await shotPix();
          const fix = uiLoc.correctPoint(im, action.clickAt, { expectSize: 52 });
          const at = fix.ok ? fix.at : action.clickAt;
          const [cx, cy] = await core.at(page, at[0], at[1]);
          await page.mouse.click(cx, cy, { label: (action.note || "关闭浮层").slice(0, 40) });
          await emit({
            event: "loading_dismiss", i, at, streak: dismissStreak, note: action.note,
            fixed: fix.ok, moved: fix.moved, atModel: fix.ok ? action.clickAt : undefined,
          });
          await page.waitForTimeout(1500);
          continue;
        }
        await emit({ event: "loading_dismiss_cap", i, streak: dismissStreak });
      }

      loadingStreak += 1;
      if (!loadingSince) loadingSince = Date.now();
      const loadingMs = Date.now() - loadingSince;
      // 模型说 loading，但**画面可能明明是局内**。就用模型刚看见的这一帧判（不再截图），
      // 并把结果一并落进事件里 —— 万一判据将来失灵，日志自己能自证。
      const hudFrac = hudBarFrac((await shotPix()).img);
      await emit({
        event: "loading", i, streak: loadingStreak, note: action.note,
        loadingMs, reloads: reloadGate.used, hudFrac: +hudFrac.toFixed(4),
      });

      // 「连接中」只是**等**，不是**错**。先攒够耐心（loadingFirstReloadMs）再考虑整页重来；
      // 耐心够不上的时候一律只等，绝不刷新 —— 这正是"服务端繁忙时静候"的那条路。
      if (loadingMs < loadingFirstReloadMs) {
        // ① 误判覆盖：花瓣栏就在画面里 = 人已经在局内能动，这一帧根本不是加载页。
        //    不睡，立刻回去让模型在**新的一帧**上重新判 —— 模型看到正常画面就会给 ingame，
        //    相当于把 45 秒白等换成一次模型往返（~5 秒）。这是实测里最大的一笔浪费：
        //    某轮 27 个 loading 帧里 22 个是这种误判，累计白站 1059 秒（占墙钟 36%）。
        if (hudFrac >= hudBarMin) {
          if (loadingOverrideStreak < loadingOverrideCap) {
            loadingOverrideStreak += 1;
            loadingOverrides += 1;
            await emit({
              event: "loading_overridden", i, streak: loadingOverrideStreak,
              hudFrac: +hudFrac.toFixed(4), note: action.note, savedMs: loadingWaitMs,
            });
            continue;
          }
          // 覆盖到上限了它还是判 loading：不再硬顶（不然就是热循环），
          // 落一条日志然后退回原来的长等。只在**刚好到上限**那一次记，避免每轮都刷。
          if (loadingOverrideStreak === loadingOverrideCap) {
            loadingOverrideStreak += 1;
            await emit({
              event: "loading_override_capped", i, streak: loadingOverrideStreak,
              hudFrac: +hudFrac.toFixed(4),
            });
          }
        } else {
          // ② 真·加载页：边等边看，花瓣栏一出现就结束等待（不必干等到 45 秒的整点）。
          await waitLoadingReady(i);
          continue;
        }
        await page.waitForTimeout(loadingWaitMs);
        continue;
      }
      // 耐心够了才走闸门：能不能刷由退避决定，被拦下就只等一会儿再回来（见 reloadIfAllowed）。
      // 注意 loadingSince **不重置**：这样第一次刷新之后的节奏完全由退避决定，
      // 不会"退避 5 分钟 + 再重新攒 9 分钟耐心"两笔叠加。
      if (await reloadIfAllowed("loading_timeout", i)) {
        await replayEntry("loading_restart", i);
        loadingStreak = 0;
        dismissStreak = 0;
        await know.recordRestart(key, { screen: "loading", reason: "loading_timeout", runId });
        await emit({ event: "restart", i, screen: "loading_timeout", restarts });
      }
      continue;
    }
    loadingStreak = 0;
    dismissStreak = 0;
    loadingSince = 0;
    loadingOverrideStreak = 0;

    // ---- dead：点绿色「继续」复活。**千万别整页刷新** —— 刷新会丢掉这局攒的花瓣/等级 ----
    if (action.screen === "dead") {
      deadStreak += 1;
      inLife = false;   // 死亡结算页不在对局里；复活后由"判出 ingame"那一步重新起算
      genuineLifeEnd = true;   // 真死了一条命：复活后那条命才重新计时（区别于切区域的临时 loading）
      // 只在**首次**发现死亡时记一次账，否则死亡页停留几步就会把一次死亡数成好几次
      if (deadStreak === 1) {
        const cause = st.deathCause || "未知";
        run.deaths += 1;
        run.deathCauses[cause] = (run.deathCauses[cause] || 0) + 1;
        gameStats.deathCauses[cause] = (gameStats.deathCauses[cause] || 0) + 1;
        const livedMs = Date.now() - lifeStartAt;
        // 死在哪个区域：结算页上没有区域名了，用"死之前最后待的区域"
        if (zoneBeforeLeave) zoneLedger.bump("deaths", zoneBeforeLeave);
        await emit({
          event: "death", cause, level: run.lastLevel,
          levelStart: lifeStartLevel, livedMs, strategy: activeMode,
          zone: zoneBeforeLeave,
          // 旧字段名保留，老看板/老统计还能读；但口径已修正为"本条命"
          survivalsMs: livedMs,
        });
        deathAt.push(Date.now());
        // 死一条命就落一条经验（这是策略层唯一的学习信号来源）。
        // 带上当时用的打法，之后才能评估"哪种打法真的更有效"。
        await know.recordLife(key, {
          runId, cause, level: run.lastLevel, levelStart: lifeStartLevel, livedMs,
          strategy: activeMode,
        });
        // 强化学习：这条命以死亡结束 → 等级增量 − 死亡惩罚 更新 Bandit Q[activeMode]
        await rlOnLifeEnd(run.lastLevel, lifeStartLevel, true);

        // 反思循环：让模型对**这一局**写一条可复用经验（跨轮注入后续决策）。
        // 答不出 / 重复 / 写成空话 → reflectOnLife 返回 null，这里跳过，**绝不硬塞一条垃圾进库**。
        if (reflectOn && reflect.reflectEligible({
          now: Date.now(), lastAt: lastReflectAt, minGapMs: reflectMinGapMs, spent: reflectSpent, budget: reflectBudget,
        })) {
          reflectSpent += 1;
          lastReflectAt = Date.now();
          try {
            const prior = await know.loadLessons(key);
            const facts = `等级 ${run.lastLevel ?? "?"}；这条命活了 ${Math.round(livedMs / 1000)} 秒；`
              + `死因「${cause}」；区域「${zoneBeforeLeave || "未知"}」；当时打法 ${activeMode || "默认"}。`;
            // ⚠️ 必须 `(await shotPix()).img`，不能直接用循环里的 `img`：
            //    `img` 是**懒加载**缓存，这一步如果只走了模型决策（用 b64）而没做像素判定，
            //    它就还是 null → reflectOnLife 会因 `img?.width` 缺失直接返回 null，
            //    表现是"反思永远没产出"却不报错（静默退化）。死亡帧本来就要整帧给模型，解一次不亏。
            const L = await reflect.reflectOnLife(vlm, cfg.provider, (await shotPix()).img, {
              facts, known: prior.map((r) => r.text),
            });
            if (L) {
              await know.recordLesson(key, {
                text: L.text, tag: L.tag, level: run.lastLevel, zone: zoneBeforeLeave,
                cause, strategy: activeMode, runId,
              });
              lessonCount += 1;
              knowledgeAt = 0;   // 经验库变了 → 下一步重算知识块，把新经验带进决策
              await emit({ event: "lesson", i, text: L.text, tag: L.tag, level: run.lastLevel, zone: zoneBeforeLeave });
            } else {
              await emit({ event: "lesson_none", i, reason: "模型没反思出新经验（答不出/重复/空话）" });
            }
          } catch (err) {
            await emit({ event: "lesson_fail", i, error: String(err.message || err) });
          }
        }
      }
      // 页面上通常有两个按钮：绿色「继续」（复活）和灰色「关闭」（关掉弹窗，不能复活）。
      // 「复活按钮长什么样」写在目标词表里（并且**显式排除**灰色的「关闭」），
      // 注册表的 deadRespawnAt 只当提示 —— 所以流程是：
      //   注册表提示 → 模型这一步给的坐标（像素免费校正）→ 让模型现找。
      let respawn = null;
      let source = null;
      let respawnWhy = null;
      try {
        // 像素优先：直接用检测到的绿「继续」按钮中心，避免模型 clickAt / correctPoint
        // 把复活点打歪（真机曾点中尸体/十字，连点 4 次失败才整页刷新，丢掉这局进度）。
        const dr = mon.detectDeathRespawn(img);
        if (dr.found) { respawn = dr.at; source = "pixel-death"; }
        else {
          const r = await locateButton("deadRespawn", action.clickAt, 110);
          if (r.ok && r.at) { respawn = r.at; source = r.source; respawnWhy = r.why || null; }
        }
      } catch (err) {
        respawnWhy = String(err.message || err);
      }
      // 想整页重来只有两种理由：① 复活点根本没定位到；② 连点 4 次都点不中。
      // 但**能不能重来由闸门说了算** —— 服务端繁忙时（三个节点都在发半截证书）重来一次
      // 只是把"连接中"原样再走一遍，白白丢掉这局攒的花瓣/等级。
      const wantRestart = !respawn || deadStreak >= 4;
      // 重载前留一份"模型看到的帧"：整页重载会**作废这一轮**，而想重来的两个理由
      // （复活点没定位到 / 连点 4 次没中）都可能是"像素判据这次不灵"，不是"真该重来"。
      // 复用这一步已经解好的 img，不额外截图。
      if (wantRestart) await diagnoseFrame("dead_restart", i, { img });
      const didRestart = wantRestart ? await reloadIfAllowed("dead_restart", i) : false;

      if (didRestart) {
        await replayEntry("dead_restart", i);
        // restarts / run.restarts 由 reloadIfAllowed 统一记账（真刷了才加），这里不要再加一遍
        deadStreak = 0;
        // 这里**不**给 lifeStartAt 赋值：整页重开后还要走 loading/menu，
        // 真要过好几分钟才回到对局。统一由"判出 ingame"那一步起算。
        await know.recordRestart(key, { screen: "dead", reason: "dead", runId });
        await emit({ event: "restart", i, screen: "dead", restarts, respawn, source, why: respawnWhy });
      } else if (respawn) {
        // 闸门不放行 → 退回点击。原来 deadStreak>=4 的含义是"点了 4 次都没中"，
        // 既然不许刷新，就把这个计数器归零，让点击这条路继续走下去：
        // 点一次的代价只有 20 秒，比空等一轮退避（默认 5 分钟起）划算得多，也没有副作用。
        if (deadStreak >= 4) deadStreak = 0;
        const [dx, dy] = await core.at(page, respawn[0], respawn[1]);
        await page.mouse.click(dx, dy, { label: "复活" });
        cursorAt = [respawn[0], respawn[1]];
        await page.waitForTimeout(afterStartMs);
        await emit({ event: "dead_respawn", i, at: respawn, source, streak: deadStreak, why: respawnWhy });
        run.respawns += 1;
      } else {
        // 既没定位到复活点、闸门又不放行 → 什么都不做，静候下一轮重新判读画面。
        // （reloadIfAllowed 被拦下时已经等过一个 tick，所以这里不会变成死循环空转。）
        await emit({ event: "dead_wait", i, streak: deadStreak, note: "重载在退避中，静候下一轮再试" });
      }
      // ⚠️ 这段"整页重来/点击复活"的代码里**不要**给 lifeStartAt 赋值。
      //    原来是配装跑不起来的元凶之一：真机实测点了绿色「继续」之后，画面连着 4 步
      //    都被判成 menu，要再等 2 分多钟才真的回到对局。若在这里起算，配装"刚复活
      //    90 秒内"的窗口会被这段等待吃光。统一由下面"判出 ingame"那一步起算。
      continue;
    }
    deadStreak = 0;

    // ---- menu：优先只点一下「开始」，别动不动整页重来 ----
    if (action.screen === "menu") {
      menuStreak += 1;
      inLife = false;   // 主菜单上还没开始这条命
      // ---- 但先看这是不是「起名页」（"这朵美丽的小花叫做……"）----
      // 为什么第一件事就查它：这一页长得也像"菜单"，可它**没有「开始」按钮**，
      // 只有一条输入框 + 一个「确定」。老逻辑会拿 ui-cache 里标题页「开始」的坐标去
      // snap，点在**空白草地**上；而且日志会一直报 `menu_click source="cache"`、坐标纹丝
      // 不动 —— 看着像"在正常工作"，实际整轮 0% 在局内（2026-09-18 20:27 起实测 10 步
      // menu、0 步 ingame，直到人工发现）。
      // 为什么不把它并进 locateButton 的降级阶梯：那里回答的是"某个元素在哪"，
      // 这里要回答的是"当前是哪一页"，是两个问题；混在一起会让两边都变模糊。
      // loginIfAsked 自带自检（不是起名页就整步跳过），所以对标题页是零成本。
      try {
        const lr = await core.loginIfAsked(page, def.login || {}, { key });
        if (lr.asked) {
          await emit({
            event: "login_fill", i, ok: !!lr.ok, name: lr.name || null,
            tried: lr.tried || [], why: lr.why || null,
          });
          // 成不成都要 continue：这一页唯一的出路就是填名字，回头再去点「开始」没有意义。
          // 成功 → 清零 streak，让下一轮重新判断页面；失败 → streak 继续涨，
          // 涨到 4 就交给重载闸门（重载会重放进入口，入口里同样有这一步）。
          if (lr.ok) menuStreak = 0;
          await page.waitForTimeout(afterStartMs);
          continue;
        }
      } catch (err) {
        await emit({ event: "login_error", i, error: String((err && err.message) || err).slice(0, 120) });
      }
      // 「开始」按钮的位置：**先纯像素自己找**，再退到"模型坐标 + 像素校正"，最后才是定位阶梯。
      //
      // ⚠️ 顺序为什么改成"像素优先"（2026-09-20 实测）：
      //   原设计假定"模型对这颗按钮的坐标是准的（~[0.555,0.54]）"，只拿它做一次 snapPoint 精修。
      //   该假定只在某一段时间成立：同一模型先后给出 [0.6,0.4] 和 [0.8,0.2]，纵向偏 100px 以上，
      //   而 correctPoint 只开 90×90 的搜索窗，够不着 100px 外的真按钮（fix.ok=false）；
      //   代码按"失败也保留模型原坐标"设计落地 → 点在按钮上方的空白草地上 → 日志留下
      //   `menu_click source="model"`、坐标纹丝不动 → streak 涨到 4 → 整页 reload（这游戏
      //   加载极慢，一次白等好几分钟）→ 回标题页 → 再点空 …… **整轮 0% 在局内**。
      //   而按钮的颜色签名极干净：真机 3 帧实测按钮绿 (67,156,49)、草地绿 (69,154,92)，
      //   两者只在蓝通道分开（G-B：107 vs 62），`mon.detectMenuStart` 零模型调用就把中心
      //   定到 [0.5592,0.5416]，每帧只命中一个块、bbox 稳定。**位置不该让模型猜** ——
      //   模型只负责判"这是哪一页"（和 detectDeathRespawn 的分工完全一致）。
      const learnedAt = learned[key]?.menuStartAt || null;
      let startAt = null;
      let source = null;
      try {
        // ① 纯像素：标题页那颗绿「开始 ▶」。零成本（复用本步的 shotPix 缓存）、零模型调用。
        const pm = mon.detectMenuStart((await shotPix()).img);
        if (pm.found) { startAt = pm.at; source = pm.source; }
        // ② 模型这一步亲眼看到的 decision.startAt → 用 90px 方块模板做一次免费像素精修。
        //    ⚠️ 实测 2026-09-19 / 09-20 两条经验都保留：
        //      · expectSize 必须降到 90：用 110 的方块模板去 snap 这个**宽矩形大按钮**时，
        //        面积/长宽比打分判"不像目标"而失败（实测分 -2.20 < -2 门槛）；
        //      · 校正失败也要**保留模型原坐标**，绝不退回可能已被污染的缓存 ——
        //        退回毒缓存会让"点偏 → 写回错误坐标 → 下轮更偏"自我强化。
        if (!startAt && action.startAt) {
          const fix = uiLoc.correctPoint((await shotPix()).img, action.startAt, { expectSize: 90 });
          startAt = fix.ok ? fix.at : action.startAt;
          source = fix.ok ? "model+pixel" : "model";
        }
        if (!startAt) {
          // ③ 模型没给坐标、或像素校正没 snap 上 → 退回定位阶梯。连点不中时才短暂信任缓存，
          // 避免连点 3 次不中触发整页 reload。
          const trustCache = menuStreak < 2;
          const r = await locateButton("menuStart", null, 110, trustCache ? learnedAt : null);
          if (r.ok && r.at) { startAt = r.at; source = r.source; }
        }
      } catch (err) {
        startAt = action.startAt || learnedAt || def.menuStartAt || null;
        source = "fallback";
      }

      // ---- 像素反证：**没被像素确证**是标题页时，不许整页重来、也不许乱点 ----
      //
      // 为什么必须有这道闸（2026-09-20 实测，代价是"白丢一局 + 几分钟"）：
      //   模型会把**游戏内帧**叫成 menu（实测同一轮 7 个决策里报了 2 次，画面分别是
      //   "背包开着"和"设置面板开着"的局内帧；另有一次是"角色站在草地上打蜜蜂"的普通局内帧）。
      //   那种帧上根本没有「开始」按钮，于是：
      //     · 若模型没给 startAt → `wantRestart = !startAt || …` 为真 → **整页 reload**；
      //     · 若模型随手给了个坐标（实测给过 [0.6,0.4] / [0.1,0.5]）→ 点在局内某处，
      //       而且 menuStreak 会一路涨到 4 再触发 reload。
      //   两条路都会白丢一局 + 等这游戏极慢的加载。而"这一帧到底是不是局内"像素上有
      //   **极干净**的判据：底部花瓣栏黄框占比 hudBarFrac（标题页/加载页上不存在）。
      //   2026-09-20 真机实测：
      //     真标题页 d52/d53/d54、旧布局 entry 帧 → hudFrac **0.0000**（且 detectMenuStart 都命中）
      //     局内帧（含背包/设置面板打开）7 张 → hudFrac **0.085 ~ 0.111**
      //   阈值 0.04（= hudBarMin，沿用 loading 分支同一套）落在 0.000~0.085 的空谷正中。
      //
      // ⚠️ 触发条件刻意写成 `source !== "pixel-menu"`（而不是原来的 `!startAt`）：
      //    判据是"**像素有没有确证这是标题页**"。只写 `!startAt` 会留下一个洞 ——
      //    模型只要每次随便给个坐标就能绕过闸，streak 攒到 4 照样 reload。
      //    注意即使像素命中了按钮，也要先确认按钮**真的在**才算确证（pm 命中时 source 就是 pixel-menu）。
      //
      // ⚠️ 只挡"重载 + 照模型坐标乱点"这两个动作，**不改判 screen** ——
      //    和 loading 分支那条 `hudFrac >= hudBarMin` 覆盖是同一个分工：像素只回答
      //    "要不要下这一刀"，不替模型改页面类型。
      let menuLooksInGame = false;
      if (source !== "pixel-menu") {
        const mhud = hudBarFrac((await shotPix()).img);
        menuLooksInGame = mhud >= hudBarMin;
        if (menuLooksInGame) {
          // 归零 streak：一次误读不该在计数器上累积，攒到 4 就会把 reload 放出来。
          menuStreak = 0;
          // ⚠️ 关键：把 inLife 恢复成 true。本步开头（menu 分支）刚把它置 false——
          // 这帧其实是对局内的帧被模型误读成 menu，玩家这条命**一直活着**。
          // 如果不恢复，下一帧模型判回 ingame 时会走 `!inLife → ingame` 分支，
          // 把 lifeStartAt 重置成"现在"，于是 lifeAliveMs 永远 < panelAfterRespawnMs(30s)，
          // talentSafe 恒假，天赋被无限期推迟（日志里一直报"刚复活还脆"）。
          // 恢复 inLife 后，下一帧 genuine ingame 不会重置 lifeStartAt，30 秒窗口顺理成章地走完。
          inLife = true;
          await emit({
            event: "menu_misread", i, hudFrac: +mhud.toFixed(4),
            startAt, source, note: action.note, inLife: true,
            why: "模型报 menu 但底部花瓣栏在画面里 → 这是局内帧，既不整页重载也不照它的坐标点；恢复 inLife 以免天赋被误判'刚复活还脆'",
          });
        }
      }

      const wantRestart = (!startAt || menuStreak >= 4) && !menuLooksInGame;
      const didRestart = wantRestart ? await reloadIfAllowed("menu_restart", i) : false;

      if (didRestart) {
        await replayEntry("menu_restart", i);
        // restarts / run.restarts 由 reloadIfAllowed 统一记账（真刷了才加），这里不要再加一遍
        menuStreak = 0;
        await know.recordRestart(key, { screen: "menu", reason: "menu", runId });
        await emit({ event: "restart", i, screen: action.screen, restarts, startAt, source });
      } else if (startAt && !menuLooksInGame) {
        // 闸门不放行 → 宁可再点一次「开始」，也别空等。menuStreak>=4 的语义是
        // "点了 4 次都没进去"，既然不许刷新就把它归零，让点击继续试。
        if (menuStreak >= 4) menuStreak = 0;
        const [x, y] = await core.at(page, startAt[0], startAt[1]);
        await page.mouse.click(x, y, { label: "点击开始" });
        cursorAt = [startAt[0], startAt[1]];
        await page.waitForTimeout(afterStartMs);
        await emit({ event: "menu_click", i, at: startAt, source, streak: menuStreak });
      } else {
        // 三种"什么都不做"的静候，日志要能分开（排障时一眼看出是等渲染还是等模型改口）：
        //   · 花瓣栏在画面里 → 模型误读，**同时也不照它的坐标点**（那坐标是给标题页用的，
        //     在局内点到哪儿都只是白费一步，还可能碰到 UI）
        //   · 真标题页但按钮还没定位到 → 等它渲染
        //   · 闸门在退避 → 等闸门
        await emit({
          event: "menu_wait", i, streak: menuStreak, source,
          note: menuLooksInGame
            ? "模型报 menu 但画面是局内（花瓣栏在）→ 不点也不刷，下一步重新判"
            : "重载在退避中，静候下一轮再试",
        });
      }
      continue;
    }

    menuStreak = 0;

    // ---- 面板/弹窗遮挡：模型有时报 screen=panel（2026-09-19 新规则），有时仍报 ingame 只在 note 里说"背包打开" ----
    // 两种情况都要能关掉，否则角色会被面板挡死、原地卡住（真机见 i=33~34 背包、i=38 设置、i=40 公会弹窗）。
    // 玩家其实还"在对局里"（角色没死、没到菜单），所以**不要**动 life 计时、也**不要**整页重载。
    // 关法：优先用模型给的 clickAt（关闭按钮坐标）；点不掉 / 没给坐标时，大面板（背包/合成/天赋/设置）
    // 用缓存的 closePanel 坐标兜底（talents.closePanel 自带 closeAt 注册表兜底），小弹窗（成就/公会/公告）
    // 多半自动消失，强行点缓存坐标反而误触，先等它自己走。
    // 只要 note 里出现"面板/弹窗打开"的明确信号就判定为 blocking —— **不要求** clickAt 为 null。
    // 实测模型在面板打开时常常仍会给一个无用的 [0.5,0.5] 中心点；若要求 clickAt 为 null 就会漏判，
    // 结果面板一直开着、bot 卡死（真机 i=0 就挂着个天赋树界面、clickAt=[0.5,0.5]）。screen=panel 是新规则也要覆盖。
    const { blocking: panelLikely, big: panelBig } = classifyPanel(action);
    lastPanelLikely = panelLikely;
    if (panelLikely) {
      panelStreak += 1;
      const bx = action.clickAt;
      if (bx) {
        // 模型给了关闭按钮坐标 → 先点它（复用 loading 分支的"免费像素校正 + 禁区 + 失能黑名单"逻辑）
        const near = (p) => p && Math.hypot(p[0] - bx[0], p[1] - bx[1]) < 0.02;
        if (inertClicks.some(near)) {
          await emit({ event: "panel_click_skipped", i, at: bx, reason: "关闭按钮已知点不掉（panel 分支，转缓存兜底）" });
        } else {
          const { img: im } = await shotPix();
          const fix = uiLoc.correctPoint(im, bx, { expectSize: 52 });
          const at = fix.ok ? fix.at : bx;
          const [cx, cy] = await core.at(page, at[0], at[1]);
          await page.mouse.click(cx, cy, { label: (action.note || "关闭面板").slice(0, 40) });
          await emit({ event: "panel_dismiss", i, at, streak: panelStreak, source: "model", fixed: fix.ok, moved: fix.moved });
          await page.waitForTimeout(800);
          stepErrors = 0;
          continue;
        }
      }
      // 模型没给坐标 / 给的坐标点不掉：
      if (panelBig) {
        // 大面板（背包/合成/天赋/设置）→ 缓存 closePanel 兜底是稳的（这几类面板共享那颗 ×，见 talents.mjs）
        try {
          const r = await talents.closePanel(page, def, core, {
            ctx: uiCtx, vlm, provider: cfg.provider, cachePath: uiCachePath, label: "关闭面板(兜底)",
          });
          await emit({ event: "panel_close", i, ok: r.ok, source: r.source, at: r.at, blocked: r.blocked });
        } catch (err) {
          await emit({ event: "panel_close_error", i, error: String(err.message || err) });
        }
      } else {
        // 小弹窗（成就/公会/公告）→ 一般会自动消失；等它自己走，别拿大面板的 × 去戳它
        await emit({ event: "panel_wait", i, note: action.note, reason: "小弹窗无关闭坐标，等它自动消失" });
      }
      // 连着关不掉 → 退避一下，别每步都去戳（避免把弹窗当面板反复点、还拖出 AFK）
      if (panelStreak >= (cfg.panelCloseCap ?? 4)) {
        await emit({ event: "panel_close_cap", i, streak: panelStreak, note: "连续关不掉面板，退避 15s 再试" });
        await page.waitForTimeout(15000);
        panelStreak = 0;
      }
      stepErrors = 0;
      continue;
    }
    panelStreak = 0;

    // ---- 进阶：定期把天赋点花掉 ----
    // 插在"确认在对局中"这个位置：loading / dead / menu 三段都已经 continue 走了。
    // 这点很重要 —— 左下角那三个方块在别的界面含义完全不同，在主菜单上乱点会点出别的东西。
    // 分配成功后直接 continue：面板刚开合过，画面状态得重新判读，不拿这一步去打架。
    // 安全门槛：**开面板 = 站着不动 + 看不见战场**，比打架时更脆。
    // 真机踩到过：新一轮第 0 步就弹天赋面板占了约 34 秒，紧接着被蜜蜂打死，
    // 这条命只活了 45 秒（livedMs=45668）。所以条件同时满足才开：
    //   ① 模型上一步说安全（danger 低于更严的 panelDanger）；
    //   ② 没有连续高危（dangerStreak==0）；
    //   ③ 天赋额外要求"这条命已经活过 30 秒" —— 刚复活还很脆时别停下来点面板。
    // 两道门槛要分开，别混用（混用会把配装锁死，见下面 panelSafe 的注释）：
    const lifeAliveMs = Date.now() - lifeStartAt;
    // panelSafe：只看模型说危不危险。配装必须用**这一道**。
    const panelSafe = lastDanger < panelDanger && dangerStreak === 0;
    // talentSafe：在 panelSafe 之上再要求"这条命已经活过一阵"。
    const talentSafe = panelSafe && lifeAliveMs >= (cfg.panelAfterRespawnMs ?? 30000);
    const talentDue = cfg.talents !== false && Date.now() - lastTalentAt >= talentEveryMs;
    // ── 是否点天赋 = **决策模型**说了算（2026-09-27）──────────────────────────
    // 计划里 talent.want === false → 本阶段整个跳过（最多持续到下一次重规划，≤3 分钟）。
    // 模型没表态（字段缺失 / planner 关着 / 还没有计划）→ 沿用下面的旧节奏，行为不变。
    // ⚠️ 这只是"要不要做"的决定权交给模型；"能不能安全地做"（panelSafe / 刚复活 30 秒）
    //    仍然是代码的 —— 模型的 want=true 不会绕过安全闸。
    const planTalent = planState.plan?.talent || null;
    // 🔴 认"模型说不点"这一票的**唯一**凭据，是 `lastTalentPoints === 0`
    //    （那才是面板里读出来的事实）。原来是**无条件**认 —— 线上真日志
    //    （daemon-1790923572.log）坐实了这是死锁：71 次推迟里 69 次是 source="planner"、
    //    理由是「当前无未分配天赋点，等级 28 距下一解锁点（35 级）尚有差距」，
    //    可那一整轮**面板一次都没开过** ⇒ lastTalentPoints 一直是 null ⇒ 模型手里
    //    根本没有点数数据，那句是它照着"等级没涨"**推**出来的。
    //    于是一个未知状态被当成"确定 0 点"：不去开面板 ⇒ 永远读不到点数 ⇒ 永远停在未知。
    //    ⚠️ 不能反过来"未知时听模型的"：未知恰恰说明我们**没看过**，那就该看一眼。
    //       ground truth 永远在面板里，而能不能开还有 talentSafe（危险度 / 刚复活 30 秒）
    //       那道闸兜着，不会白撞。
    const planVeto = planTalent?.want === false && lastTalentPoints === 0;
    if (talentDue && planVeto) {
      lastTalentAt = Date.now() - talentEveryMs + talentRetryMs;
      await emit({
        event: "talents_deferred", i, source: "planner", mode: activeMode,
        reason: "决策模型本阶段不去点天赋" + (planTalent.why ? `：${planTalent.why}` : ""),
      });
    } else if (talentDue && !talentSafe) {
      lastTalentAt = Date.now() - talentEveryMs + talentRetryMs;
      // 把**具体是哪一条**不满足写出来。踩过：原来统一写"当前不安全"，
      // 而实际是"刚复活不满 30 秒"（danger=0），日志读起来自相矛盾、白排一遍障。
      const why = dangerStreak > 0 ? `连续 ${dangerStreak} 步高危`
        : lastDanger >= panelDanger ? `模型报危险度 ${lastDanger}`
        : `这条命才活 ${Math.round(lifeAliveMs / 1000)} 秒（刚复活还脆）`;
      await emit({
        event: "talents_deferred", i, danger: lastDanger, streak: dangerStreak,
        mode: activeMode, reason: `开面板要站着不动，但${why}，推迟 30 秒`,
      });
    } else if (talentDue) {
      // 先把计时器推到"短重试"档：这样万一这整段抛异常（或者面板没打开），
      // 也只是 30 秒后再来一次，而**不会每一步都去点 [X]**。
      // 面板真的打开了，下面再把它推满一整轮。
      lastTalentAt = Date.now() - talentEveryMs + talentRetryMs;
      // 面板类区域**按需问**：天赋面板就要开这一刻才问区域，不开就不问
      // （它不在屏幕上时问了也答不对，只会把这一组的配额白白耗掉）。
      await ensurePanelLayout("talent", "talent");
      const talentDef = defWithRegion(TALENT_REGION, (box) => ({
        talents: { ...def.talents, node: { ...def.talents.node, boxNorm: box } },
      }));
      try {
        const r = await talents.allocateTalents(page, talentDef, core, {
          key, vlm, provider: cfg.provider, cachePath: uiCachePath, ctx: uiCtx,
          // 培养目标：喂给"让模型挑下一个该投资的天赋节点"（build-aware 决策，见 review.mjs）。
          // 打法模式是模型最该知道的上下文（保守求生时优先生存向天赋，正常刷怪时优先输出向）。
          goal: `当前打法模式：${strategy.MODE_LABEL[activeMode] || activeMode || "正常刷怪"}；`
            + "优先补能提升当前生存与输出的**核心**天赋，低等级阶段先打基础（攻/防/回复），别点冷门、边缘节点",
        });
        if (r.points != null) lastTalentPoints = r.points;   // 规划层要的账：天赋点还剩多少
        // 面板真打开了 → 按结果重新排期（而不是一律推满一整轮）。
        // 排期公式：`lastTalentAt = now - talentEveryMs + X` ⇒ 恰好 X 毫秒后再次到期。
        // 决策逻辑抽到了 planTalentRetry（纯函数，有单测）。
        if (r.opened) {
          const plan = talents.planTalentRetry(r, {
            everyMs: talentEveryMs, idleMs: talentIdleMs, busyMs: talentBusyMs,
            busyCap: talentBusyCap, lastLevelUpAt, lastTalentZeroAt, busyStreak: talentBusyStreak,
          });
          if (plan.hint === "确认 0 点且未升级" || plan.hint === "确认 0 点（中间升过级，按常规间隔）") {
            lastTalentZeroAt = Date.now();
          }
          talentBusyStreak = plan.busyStreak;
          lastTalentAt = Date.now() - talentEveryMs + plan.waitMs;
          r.nextInMs = plan.waitMs;
          r.nextHint = plan.hint;
        }
        if (r.attempted) {
          talentsTotal += r.allocated;
          talentFailStreak = 0;                 // 这次没抛异常 = 流程本身是通的
          // 闭环：这一步到底在区域层给的框里认出东西没有。`reportOutcome` 只在 `source==="model"`
          // 时才有动作 —— 用兜底框时它有一行 `if (!r || r.source !== "model") return` 直接退掉，
          // 所以这里无条件报也不会污染局内那两组。连着 6 次失败会把模型框判 stale、退回兜底。
          layout.reportOutcome(TALENT_REGION, r.nodesHow === "color" && r.nodesSeen > 0);
          await emit({ event: "talents", i, ...r, regionSrc: layout.sourceOf(TALENT_REGION) });
          await flushStats(false);
          if (r.allocated > 0) continue;
        }
      } catch (err) {
        // 抛异常 = 整段流程被打断，这时**绝不能**把计时器留在 30 秒的"busy 补刀"档上：
        // 那是为"还剩点数没花完、值得马上再试"准备的，而抛异常恰恰说明"再试也没用"。
        // 真机踩到（2026-09-18）：缓存把「天赋按钮」学成了「成就」奖杯，于是每 30 秒
        // 失败一次、连续 56 次，吃掉整轮 42% 的步数，而每一分钱都没有产出。
        // 所以按失败次数指数退避，封顶 talentIdleMs（3 分钟）—— 仍然会自己好起来，
        // 但不会再把整轮的步数烧在一件确定做不成的事上。
        talentFailStreak += 1;
        const failBackoffMs = talents.talentFailBackoffMs(talentFailStreak, {
          busyMs: talentBusyMs, idleMs: talentIdleMs,
        });
        lastTalentAt = Date.now() - talentEveryMs + failBackoffMs;
        await emit({
          event: "talents_fail", i, error: String(err.message || err),
          failStreak: talentFailStreak, retryInMs: failBackoffMs,
        });
      }
    }

    // ---- 进阶：定期换装（只换"确实更强"的几张）----
    // 时机很关键：换装要打开背包、站着不动读图认卡，前后可能几十秒 ——
    // 挑**刚复活**的那一刻做（新一条命刚开始，附近怪最少），绝不在打了一半的时候开面板。
    // 代价是"要等到下一次复活才换"，而 dsh 本来就死得勤，这点延迟无所谓。
    if (cfg.loadout === true && Date.now() - lastLoadoutAt >= loadoutEveryMs) {
      const lifeMsNow = Date.now() - lifeStartAt;
      const freshMs = cfg.loadoutFreshMs ?? 90000;
      // 是否查看背包 = 决策模型说了算（2026-09-27，与点天赋同一套语义）：
      // bag.want === false → 本阶段跳过；没表态 → 沿用旧节奏；want=true 也不绕安全闸
      //（"刚复活 90 秒内才开面板"这条时机规则仍然是代码的）。
      const planBag = planState.plan?.bag || null;
      if (planBag?.want === false) {
        lastLoadoutAt = Date.now() - loadoutEveryMs + loadoutRetryMs;
        await emit({
          event: "loadout_deferred", i, source: "planner",
          reason: "决策模型本阶段不查看背包" + (planBag.why ? `：${planBag.why}` : ""),
        });
      } else if (lifeMsNow > freshMs) {
        if (!loadoutWaiting) {
          loadoutWaiting = true;
          await emit({ event: "loadout_wait", i, lifeMs: lifeMsNow, reason: "不是刚复活，等新的一条命再换装（换装要站着不动开面板）" });
        }
      } else if (!panelSafe) {
        // ⚠️ 这里只能用 panelSafe，**不能**用 talentSafe（踩过的坑）：
        // 配装的窗口是"复活后 90 秒内"（故意挑怪最少的时刻），而这段时间策略模式
        // 一定是 rebuild（复活 25 秒内触发 + 90 秒滞回锁住）。若把"不是 rebuild"
        // 也算进来，配装会被永久挡掉、一次都跑不起来。配装只看模型说危不危险。
        lastLoadoutAt = Date.now() - loadoutEveryMs + loadoutRetryMs;
        await emit({
          event: "loadout_deferred", i, danger: lastDanger, streak: dangerStreak,
          mode: activeMode, reason: "开背包要站着不动，当前不安全，推迟 30 秒",
        });
      } else {
        loadoutWaiting = false;
        // 先推到短重试档：万一这一段抛异常/没打开背包，也只是 30s 后再来
        lastLoadoutAt = Date.now() - loadoutEveryMs + loadoutRetryMs;
        try {
          const r = await loadoutMod.autoEquip(page, def, core, {
            key, vlm, provider: cfg.provider, cachePath: uiCachePath,
            // HUD 侧那套认名（petalnames 投票表）的结果塞进来，给"模型这轮认不出名字"
            // 的槽位做回填 —— 见 autoEquip 里的说明（2026-09-24：「主槽一号位装的
            // 还是黄色石头」的直接修复：那格被永久跳过，就是因为换装侧认不出名字）。
            petalNames: gameStats.petals?.slots || null,
          });
          if (r.scanned) { lastLoadoutAt = Date.now(); lastBagAt = Date.now(); }   // 规划层的账：背包刚看过
          if (r.attempted) {
            loadoutTotal += r.applied;
            await emit({ event: "loadout", i, ...r });
            await flushStats(false);
            if (r.applied > 0) continue;   // 刚开合过面板，这一步不拿去打架
          }
        } catch (err) {
          await emit({ event: "loadout_fail", i, error: String(err.message || err) });
        }
      }
    }

    // ---- 进阶：读花瓣战斗数值（点开每朵的详情面板，让模型读 伤害/生命 等）----
    // 和配装同窗口（刚复活、panelSafe），但**只读不改**——它只点击不拖拽，不会动卡组。
    // 默认关（cfg.petalStats），开着会每 petalStatsEveryMs 开一次背包逐朵点开读数。
    if (cfg.petalStats === true && Date.now() - lastPetalStatsAt >= petalStatsEveryMs) {
      const lifeMsNow = Date.now() - lifeStartAt;
      const freshMs = cfg.petalStatsFreshMs ?? cfg.loadoutFreshMs ?? 90000;
      const planBag = planState.plan?.bag || null;
      if (planBag?.want === false) {
        // 同上：是否查看背包由决策模型表态（读数值也要开背包，所以同受 bag.want 管）
        lastPetalStatsAt = Date.now() - petalStatsEveryMs + petalStatsRetryMs;
        await emit({
          event: "petal_stats_deferred", i, source: "planner",
          reason: "决策模型本阶段不查看背包" + (planBag.why ? `：${planBag.why}` : ""),
        });
      } else if (lifeMsNow > freshMs || !panelSafe) {
        lastPetalStatsAt = Date.now() - petalStatsEveryMs + petalStatsRetryMs;
        await emit({
          event: "petal_stats_deferred", i, reason:
            lifeMsNow > freshMs ? "不是刚复活，等新的一条命再扫描（扫描要站着不动开背包）"
              : "当前不安全，推迟 60 秒",
        });
      } else {
        lastPetalStatsAt = Date.now() - petalStatsEveryMs + petalStatsRetryMs;
        // 详情面板只在扫描的那几秒存在 → 同样按需问（理由见 TALENT_REGION 处那段长注释）。
        await ensurePanelLayout("petals", "petals");
        const petalDef = defWithRegion(PETAL_REGION, (box) => ({
          loadout: { ...def.loadout, petalStatsBox: box },
        }));
        try {
          const r = await petalStatsMod.scanPetalStats(page, petalDef, core, vlm, cfg.provider, {
            key, cachePath: uiCachePath,
          });
          if (r.attempted) {
            layout.reportOutcome(PETAL_REGION, r.scanned > 0);
            petalStatsTotal += r.scanned;
            if (r.scanned > 0) lastBagAt = Date.now();   // 刚翻过背包
            await emit({ event: "petal_stats", i, ...r });
            await flushStats(false);
          }
        } catch (err) {
          await emit({ event: "petal_stats_fail", i, error: String(err.message || err) });
        }
      }
    }

    // ---- 进阶：统计背包里所有卡牌的数量 + 稀有度（只读、不动卡组）----
    // 比 petal-stats 轻：只认每格"名字 + 稀有度"，不点开详情面板。
    //
    // ⚠️ 时机纪律（2026-10-01 改）：**不再追"刚复活"窗口**，只保两道闸。
    //   旧纪律要 `lifeMsNow <= freshMs`（复活 90 秒内才肯开背包），再配 10 分钟一次的重扫
    //   节奏 —— 这两个窗口几乎撞不上：真机一轮里 bag_inventory 只 fired **1 次**、
    //   bag_inventory_deferred **41 次**，统计等于没跑。
    //   根因是纪律本身想错了：florr.io **没有死亡惩罚**（死了不掉卡、不回退进度，
    //   只是原地重开一条命），所以「死亡后必须重新统计一次」是个无效动作 ——
    //   背包内容不会因为死亡而变化，真正需要的只是**不断刷新**到最新一帧。
    //   于是这里只留：① 模型说当前安全（panelSafe，开背包要站着不动）；
    //   ② 死亡后宽限 bagInventoryGraceMs（死亡页 / 复活过渡页上根本开不了背包面板，
    //   见 petal-census SKILL.md「点了没开，但那不是点击失效，是不在能开背包的画面上」）。
    //   代价：扫描时可能正在打架 → 但没惩罚，死了原地重生，代价只是那几十秒。
    //   统计本身仍受决策模型 bag.want 管（读背包要开背包，同 loadout 那套语义）。
    //
    //   "到底扫不扫" 这套判定抽在 petalstats.bagInventoryDue（纯函数，test-petalstats 盯着）：
    //   这里只负责调它、写回计时器、发光标事件。
    if (cfg.bagInventory === true) {
      const due = petalStatsMod.bagInventoryDue({
        now: Date.now(), lastAt: lastBagInventoryAt, everyMs: bagInventoryEveryMs,
        retryMs: bagInventoryRetryMs,
        panelSafe, deathAt: deathAt[deathAt.length - 1] || 0,
        graceMs: cfg.bagInventoryGraceMs,
        bagWant: planState.plan?.bag?.want ?? null,
        bagWhy: planState.plan?.bag?.why || "",
        refusals: bagRefusals,
        lastFailAt: lastBagFailAt,
      });
      if (!due.scan) {
        // 🔴 写回的是 **anchor**（上次真的读到的时刻），不是 nextAt（下次该问的时刻）。
        //    nextAt 在推迟/重试用途上是「退避多久再问」，把它当锚点写回 ⇒ 节奏被整体重置，
        //    现场症状就是「一次失败 = 背包统计静默 10 分钟」。
        lastBagInventoryAt = due.anchor ?? due.nextAt;
        if (due.kind === "planner") bagRefusals++;
        await emit({
          event: "bag_inventory_deferred", i, kind: due.kind,
          danger: lastDanger, streak: dangerStreak,
          source: due.kind === "planner" ? "planner" : undefined,
          reason: due.reason,
        });
      } else {
        try {
          // ⚠️ 读清单要用**强模型**（regionProvider，默认 qwen3.5-122b）：3B 读不出格子右上角的
          //    数量徽标（实测全读成 x0）。这里传的是**克隆**，readBagPanel 会再把 maxTokens 拉到
          //    4000 —— providers.json 里 local-region 只有 512，30 格的 JSON 会被截断成坏 JSON。
          //    克隆的意义：绝不动共享的 regionProvider（它还要服务区域分类与规划）。
          const r = await petalStatsMod.scanBagInventory(page, def, core, vlm, cfg.provider, {
            key, cachePath: uiCachePath,
            bagProvider: { ...regionProvider },
            timeoutMs: cfg.bagReadTimeoutMs ?? 150000,
            // 清单是**可滚动**的，一屏只是切片（真帧实测：滑块在 y381/366/435 之间移动，
            // 同一天 22:14 看得见 3 行史诗、22:50 只剩 1 行）。所以默认**回到顶 + 逐屏翻到底**，
            // 把整包读完再报数。maxViews 上限 3：翻屏期间 bot 是停着的，不能无限翻。
            scroll: cfg.bagScroll !== false,
            maxViews: cfg.bagMaxViews ?? 3,
          });
          if (r.attempted) {
            bagInventoryTotal += r.total || 0;
            if (r.opened) lastBagAt = Date.now();   // 刚翻过背包
            bagRefusals = 0;   // 真扫到了 → 记一次"决策层其实没在挡"，计数清零重新起算
            // ⚠️ **只有真的读到了才推进锚点**（lastAt 的语义就是"上次真扫过的时刻"）。
            //    没读到（背包没开 / 读不出格子）时**绝不能把锚点推到 now** —— 那等于
            //    把这次失败记成一次成功，接下来 10 分钟一条 bag 事件都不再产生，
            //    而日志里连个错误都没有。这里只推进退避计时器，让它按 retryMs 再试。
            //  只有真的拿到清单（背包开了 + 数到东西）才算"扫过" ⇒ 才推进锚点；
            //  失败时**一个字节都不许推进**（把失败记成成功 ⇒ 接下来一整个节奏静默），
            //  改为只推退避计时器 → petalstats 的 retry_wait 分支按 retryMs(60s) 重扫。
            const bagRead = !!r.opened && (Number(r.total) > 0);
            if (bagRead) {
              lastBagInventoryAt = due.anchor ?? due.nextAt;
              lastBagFailAt = 0;
            } else {
              lastBagFailAt = Date.now();
              await emit({ event: "bag_inventory_failed", i,
                at: Date.now(), reason: r.reason || "没读到背包（背包没开 / 一张数不出来）",
                opened: !!r.opened, via: r.via || null });
            }
            // ⚠️ emit 里的 `ms` 是**相对 t0 的耗时**（见 emit 定义），不是 epoch；面板要算"几秒前"
            //    就必须有绝对时间。用 `at`（与 afk_ready 同约定）带 epoch 毫秒。
            await emit({ event: "bag_inventory", i, at: Date.now(), ...r });
            await flushStats(false);
            // 强化学习：每次背包扫描是效率可观测点（仅 panel-read 真数量可信）。
            // 效率增量 → 更新 Bandit Q[activeMode]；等级/死亡已在每命那条流里计过，这里只算效率。
            if (r.via === "panel-read") {
              const effNow = Number(r.efficiency) || 0;
              if (rlLastEff != null && Number.isFinite(effNow)) {
                const eg = effNow - rlLastEff;
                // 🔴🔴 2026-10-05：整包读取下 Δeff~10⁴，用 baseline（上一次整包总量）作 effScale 做
                //   相对归一；baseline≤0 时退化为原绝对尺度，保证首次/异常扫描不崩。
                const effScale = (Number.isFinite(rlLastEff) && rlLastEff > 0) ? rlLastEff : rl.EFF_SCALE_DEFAULT;
                // 物理可能性门：|Δeff| 超过 EFF_DELTA_MAX(5000) 判为**读数异常**，整条观测丢弃。
                // 实测相邻扫描 Δeff = 11/88/114；而 3.37e33 那种量级（weightOf 的 2^99 bug 产物）
                // 曾直接落进 Q 表留下 Q.cautious=−6.74e32。**只钳制不做拒绝是不够的** ——
                // 把一个 3.37e33 钳到 +10 等于凭空注满一次满分奖励。
                // 丢弃时仍推进基线 rlLastEff（自愈：坏基线最多再制造一次被拒的差分，不会永久锁死）。
                //
                // 🔴🔴 2026-10-04：**必须把基线传进去**。这道门现在是「相对容差 + 硬顶 + 绝对下限」三段，
                //    不传 baseline 就永远只走绝对下限（EFF_DELTA_MAX=5000），而整包扫描（complete:true）
                //    的正当 Δeff 实测 22684~30304（12368→42672 这种一包涨 3 万）⇒ 每次 scan 奖励
                //    100% 被拒，scan 流 Q 恒为 0。现场证据：一轮 3 条 rl_scan_rejected、0 条
                //    rl_reward kind=scan。
                const deltaOk = rl.effDeltaCheck(eg, { baseline: rlLastEff });
                if (!deltaOk.ok) {
                  await emit({ event: "rl_scan_rejected", reason: "delta_out_of_range",
                    effNow: effNow, effPrev: rlLastEff, deltaEff: eg, limit: deltaOk.limit,
                    gate: deltaOk.gate });
                } else if (rl.effDeltaSaturated(eg, { baseline: effScale })) {
                  // 🔴🔴 2026-10-04：**饱和了就不计奖**。上面那道门放行之后，一个大 Δeff 会走
                  //    `effToLevels` 的钳制域 —— 钳到 ±EFF_LEVELS_MAX(10) 再进 Q，等于凭空注入
                  //    一次"满分/满分罚"。这跟代码里 3.37e33 那次是**同一类污染**，只是换了个来源：
                  //    不是量级爆炸，而是"这一包长得太多/太少，信号已经饱和、根本分不出好坏"。
                  //    实测（daemon 1791092039 换码后第一条 scan 奖励）：仓库里 `Q.farm 0.722`
                  //    **一次性被打到 −1.422** —— 一次饱和观测就改写两条臂的对比格局。
                  //    所以这里计数、推进基线、**不更新 Q**；另发一条 `rl_scan_saturated` 让它可见，
                  //    免得"没报错"被当成"学得很好"。
                  //    注意：饱和不等于错 —— 它更可能是**稀有度分类在漂**把 efficiency 打反了
                  //    （实测 total 7926→8508 在涨、efficiency 35065→12388 却跌了 22677）。
                  //    那条是识别侧问题，交给 RSI；这里只保证它污染不了 Q。
                  rlLastEffSaturated = true;
                    await emit({ event: "rl_scan_saturated", i,
                      effNow, effPrev: rlLastEff, deltaEff: eg,
                      norm: rl.effToLevels(eg, { baseline: effScale }), maxNorm: rl.EFF_LEVELS_MAX,
                      why: "Δeff 归一后打满上下限 —— 信号已饱和，分不出好坏，不计奖（只推进基线）" });
                    // 观测口：效率读数漂到饱和（实测 35104→12401 而 total 在涨）多半是稀有度
                    // 分类在漂，属识别侧；这里不碰它，只让 RSI 看得见。
                    await know.recordReadIssue("florr.io", {
                      type: "eff_saturated", runId,
                      detail: `effNow=${effNow} effPrev=${rlLastEff} delta=${eg}`,
                      screen: action.screen,
                    });
                } else {
                  rlLastEffSaturated = false;
                  // 🔴🔴 2026-10-05：整包读取下 Δeff~10⁴，必须用 baseline（上一次整包总量）作 effScale
                  //   做相对归一，否则奖励永远 ±10 上限、扫描流学不到东西（见 rl.mjs::effToLevels）。
                  const R = rl.lifeReward({ levelGain: 0, effGain: eg, deaths: 0 }, { ...rlWeights, effScale });
                  rlState = rl.updateQ(rlState, activeMode, R, rlLr);
                  rlLastEffGain = eg;   // 记最近一次效率增量 → planner 据此判"攒卡是否还在增长"
                  await emit(rl.rewardEvent("scan", activeMode, R, { effGain: eg }, rlState,
                    { effScale }));
                  await persistRl();
                }
              }
              rlLastEff = effNow;
            }
          }
        } catch (err) {
          await emit({ event: "bag_inventory_fail", i, error: String(err.message || err) });
        }
      }
    }

    // ---- 周期性强化学习（2026-10-05，推进策略学习）----
    // 经验条是**连续**信号；但原学习循环只在「死亡 / 扫包完成」两个离散事件上更新 Q，
    // bot 一旦进入「不死、不扫包、经验条也不动」的死循环，Q 表就永久冻结（实测 22h 零更新）。
    // 这里按固定节奏把「屏幕识别出的经验条增量」持续灌进 Q，复用 xpLifeStart 作滚动基线，
    // 计完即推进基线；rlOnLifeEnd 在死亡时只结算「上次计奖→死前」的剩余增量，不重复计奖。
    try {
      if (Date.now() - lastRlLearnAt >= rlLearnEveryMs) {
        lastRlLearnAt = Date.now();
        const baseOk = Number.isFinite(xpLifeStartLevel) && Number.isFinite(xpLifeStartPct);
        const curOk = Number.isFinite(run.lastLevel) && Number.isFinite(run.xpPct);
        if (baseOk && curOk) {
          const xd = xpCurve.xpDelta(
            { level: xpLifeStartLevel, pct: xpLifeStartPct },
            { level: run.lastLevel, pct: run.xpPct });
          if (xd.ok && Math.abs(Number(xd.levels) || 0) >= 0.0005) {  // 噪声门槛，避免 OCR 抖动当信号
            const R = rl.lifeReward(
              { levelGain: xd.levels, xpGain: 0, effGain: 0, deaths: 0 },
              { ...rlWeights });
            rlState = rl.updateQ(rlState, activeMode, R, rlLr);
            await emit(rl.rewardEvent("learn", activeMode, R, { xpGain: xd.levels }, rlState, {}));
            await persistRl();
            xpLifeStartLevel = run.lastLevel;   // 推进滚动基线，避免与 rlOnLifeEnd 重复计奖
            xpLifeStartPct = run.xpPct;
          }
        }
      }
    } catch (err) {
      await emit({ event: "rl_learn_tick_fail", error: String((err && err.message) || err).slice(0, 200) });
    }

    // 点掉界面元素（教程弹窗等）—— 不点掉它会一直挡着画面。
    // 但有些浮层是「死」的：按钮画出来了却不响应（florr.io 的教程『继续』实测如此，
    // 39×19px 的小按钮，点正中心也没反应）。那就别再一遍遍点它 —— 记进 inertClicks
    // 在后续步骤里忽略，把步数留给真正的游玩，而不是耗在一个点不动的浮层上。
    if (action.clickAt) {
      // 同样先做一次免费校正：模型说"点这里"，但按钮的真实位置由像素定。
      const { img: im } = await shotPix();
      const fix = uiLoc.correctPoint(im, action.clickAt, { expectSize: 52 });
      const at = fix.ok ? fix.at : action.clickAt;
      const [ax, ay] = at;
      const near = (p) => p && Math.hypot(p[0] - ax, p[1] - ay) < 0.02;
      if (inertClicks.some(near)) {
        await emit({ event: "click_skipped", i, at, reason: "浮层已知点不掉，忽略" });
      } else {
        clickRepeat = near(lastClickAt) ? clickRepeat + 1 : 1;
        lastClickAt = at;
        if (clickRepeat > clickGiveUpAfter) {
          inertClicks.push([ax, ay]);
          if (inertClicks.length > inertCap) inertClicks.splice(0, inertClicks.length - inertCap);
          // 写进跨轮记忆：下一轮开局就把这个位置预置成"点不动"，不再重试
          await know.recordInert(key, { fx: ax, fy: ay, tries: clickRepeat, screen: action.screen, runId });
          await emit({ event: "click_ineffective", i, at, tries: clickRepeat });
        } else {
          const [cx, cy] = await core.at(page, ax, ay);
          await page.mouse.click(cx, cy, { label: (action.note || "点击界面").slice(0, 40) });
          await emit({ event: "click_ui", i, at, tries: clickRepeat, fixed: fix.ok, moved: fix.moved });
          await page.waitForTimeout(600);
        }
      }
    }

    // ── 区域迁移导航（2026-10-07 / 2026-10-09）─────────────────────────────
    // 决策层（buildZoneHint / focus 强推 level）已经会判出"在花园等级过高、该搬去沙漠"，
    // 但 3B 走不出去：aim 贴中心站着不动，或只被下面的 anti-idle 随机打向中心附近
    // （半径 0.32、每步换方向 ⇒ 在中心打转，永远到不了边界）。
    // 这里**连续多步把 aim 顶到同一方向的边缘**，让角色一路走出去，直到 zoneCurrent
    // 变成另一个具体区域才收工。兜底：非 ingame / 危险过高立刻放弃，绝不困住 bot。
    //
    // 2026-10-09：区域识别彻底失效（只剩匿名 区域#N）→ zoneCurrent 永远 null → planExit 永返回
    // null → 导航永不触发 → bot 卡在 0-XP 区。加一条"不依赖区域名"的兜底：用 betterflorr 等级
    // + run.xpPct（权威）检测"XP 连续冻结"，冻结超阈值就按等级强制搬迁（nearestFitZone(level,null)
    // 直接挑当前等级最适合的区作去向）。到达信号也改用"XP 开始涨"，不再等区域名变化。
    const pctNow = typeof run.xpPct === "number" ? run.xpPct : null;
    xpGainingNow = false;
    if (pctNow != null) {
      // 任何进展（xpPct 创新高）都刷新基线；用"创新高"而非"相等"判定冻结：
      // 死亡/升级会让 pct 回落，但不算进展，计时继续走。
      if (maxXpPct == null || pctNow > maxXpPct + 1e-4) {
        maxXpPct = pctNow;
        lastXpProgressAt = Date.now();
        xpGainingNow = true;
      }
    }
    // 🔴 关键：xpFreezeMs 必须**无条件**累计，不能只写在 `if (pctNow != null)` 里。
    //   实测 XP 条读不到（bot 在死亡循环里来不及采样 HUD）时 run.xpPct 恒为 null，
    //   若只在 xp 可读时累计冻结，则冻结计时永远停在 0 → 强制搬迁永不触发 → 卡死无解。
    //   现在即使 xp 全 null，只要 8 分钟没有任何进展（升级/换花瓣/XP 涨）就按等级强制走出去。
    xpFreezeMs = Date.now() - lastXpProgressAt;
    if (!zoneNav && action.screen === "ingame") {
      const navLv = run.lastLevel ?? (run.bf && typeof run.bf.level === "number" ? run.bf.level : null);
      // 强制搬迁：认不出区域、但等级已知且 XP 冻结太久 → 按等级挑一个 fit 区走出去。
      // 正常路径（zoneCurrent 是具体区且 overleveled）仍走 planExit 的常规闸门。
      const forced = navLv != null && xpFreezeMs >= STUCK_RELOCATE_MS;
      zoneNav = zonenav.planExit({ level: navLv, zoneRaw: zoneCurrent, attempt: zoneNavAttempt,
        opts: forced ? { force: true } : {} });
      if (zoneNav) {
        await emit({ event: "zone_nav_start", i, from: zoneNav.fromZone, fromId: zoneNav.fromId,
          target: zoneNav.target?.id, dir: zoneNav.dirKey, attempt: zoneNav.attempt,
          maxSteps: zoneNav.maxSteps, forced: zoneNav.forced,
          reason: zoneNav.forced
            ? `XP 冻结 ${Math.round(xpFreezeMs / 1000)}s，区域识别失效，按等级强制搬迁去 ${zoneNav.target?.name}`
            : undefined });
      }
    }
    if (zoneNav?.active) {
      const navDanger = Number(action.danger) || 0;
      // ignoreDanger：迁移计划全部来自 overleveled，边缘危险是假高（决策层已 hazard_suppressed），
      // 若按原始危险度放弃会被卡在区边界、永远跨不过去。只保留"非 ingame"兜底。
      if (zonenav.shouldAbort(zoneNav, { danger: navDanger, screen: action.screen, ignoreDanger: zoneNav.ignoreDanger })) {
        await emit({ event: "zone_nav_abort", i, from: zoneNav.fromZone, target: zoneNav.target?.id,
          danger: navDanger, screen: action.screen, step: zoneNav.step });
        zoneNavAttempt += 1;
        zoneNav = null;
      } else {
        action.aim = zonenav.exitAim(zoneNav);
        action.note = `${action.note} [区域迁移：往${zoneNav.dirLabel}走，离开${zoneNav.fromName}去${zoneNav.target?.name}]`.trim();
        centerStreak = 0;   // 迁移中不算"原地空转"，别让 anti-idle 把方向又随机掉
        await emit({ event: "zone_nav_step", i, step: zoneNav.step, dir: zoneNav.dirKey,
          target: zoneNav.target?.id });
      }
    }

    // 空转保护：角色居中类游戏里，aim 贴着中心 = 站着不动。
    // 模型有很强的"原地待机"倾向（实测连续 21 步全给 [0.5,0.5]），
    // 而原地不动既不长经验、也躲不开怪，所以连续贴中心就强制随机改向探索。
    // 注意：**攻击键 hold 要保留** —— 之前只在 hold===0 时才改向，
    // 结果模型一边按住攻击一边站桩，一直待在原地。
    if (isCentered(def) && action.aim) {
      const dx = action.aim[0] - 0.5;
      const dy = action.aim[1] - 0.5;
      if (Math.hypot(dx, dy) < 0.08) {
        centerStreak += 1;
        if (centerStreak >= 2) {
          const ang = Math.random() * Math.PI * 2;
          action.aim = [core.clamp01(0.5 + 0.32 * Math.cos(ang)), core.clamp01(0.5 + 0.32 * Math.sin(ang))];
          action.note = `${action.note} [连续 ${centerStreak} 步原地，已改向探索]`.trim();
          // 只在一次"原地不动"事件刚触发时（streak===2）记一条，避免每个后续步都写一条刷爆记忆
          if (centerStreak === 2) {
            await know.recordStall(key, { streak: centerStreak, screen: action.screen, runId });
          }
          await emit({ event: "anti_idle", i, to: action.aim, streak: centerStreak });
          run.antiIdle += 1;
        }
      } else {
        centerStreak = 0;
      }
    }

    if (action.aim) {
      const [x, y] = await core.at(page, action.aim[0], action.aim[1]);
      await page.mouse.move(x, y, { label: (action.note || "aim").slice(0, 40) });
      cursorAt = [action.aim[0], action.aim[1]];   // 记下准星位置，下一步给模型当参照
    }

    // 迁移推进：区域变成**另一个具体区域**= 穿过边界，收工；走到步数上限 = 换方向重试。
    // 放在 aim 落盘之后 —— zoneCurrent 是旁路任务异步更新的，这里读到的就是最新值。
    if (zoneNav?.active) {
      const adv = zonenav.advance(zoneNav, { zoneRaw: zoneCurrent, xpGaining: xpGainingNow });
      if (adv.arrived) {
        await emit({ event: "zone_nav_done", i, from: zoneNav.fromZone, to: zoneCurrent,
          target: zoneNav.target?.id, steps: adv.plan?.step, dir: zoneNav.dirKey });
        zoneNav = null;
        zoneNavAttempt = 0;      // 成功出去，方向计数归零（下次迁移从头试）
      } else if (adv.timedOut) {
        await emit({ event: "zone_nav_timeout", i, from: zoneNav.fromZone,
          target: zoneNav.target?.id, steps: adv.plan?.step, dir: zoneNav.dirKey });
        zoneNavAttempt += 1;     // 这个方向走不通，下一步换下一个罗盘方向
        zoneNav = null;
      } else {
        zoneNav = adv.plan;
      }
    }
    if (action.hold > 0) {
      await page.mouse.down(); // down/up 不接受 label
      await page.waitForTimeout(action.hold);
      await page.mouse.up();
    }
      // ⚠️ 旁路任务在这里才收 —— **位置很要紧**：必须在 hold 之后。
      //    放在点击之前等于没有并行（等于把 await 搬了个地方），放在 hold 之后，
      //    认名/区域命名的模型往返就和"按住攻击"这段等待重叠掉了。
      await side.drain();
      await page.waitForTimeout(cfg.intervalMs);
      stepErrors = 0;   // 完整走完一步 → 连续失败计数清零
    } catch (err) {
      // 单步异常：绝不让它把整轮带走。可能是页面刚好在切场景、鼠标落在了不可点的地方、
      // 或者浏览器短暂掉线 —— 这些歇一下就会自己好。
      stepErrors += 1;
      stepErrorTotal += 1;
      await emit({ event: "step_error", i, consecutive: stepErrors, error: String(err?.message || err) });
      if (stepErrors >= (cfg.stepErrorCap ?? 8)) { stopReason = "step_error_cap"; break; }
      // 出错那一步也不能把旁路任务落下：它们挂在队列上，下一轮会照跑，
      // 但"这一轮到底登记了几个旁路任务"的可观测性就断了。这里补收一次
      // （drain 内部每个任务都自带兜底，不会二次抛错）。
      await side.drain().catch(() => {});
      await page.waitForTimeout(cfg.stepErrorWaitMs ?? 3000).catch(() => {});
    }
  }

  // 收尾：这一条命如果**没死**（时间到/用户叫停），也要记一笔 —— 否则只有"怎么死的"，
  // 缺了"活下来时能撑多久、升了几级"，经验库里就只剩负面样本，策略会越学越怂。
  if (run.ingameSteps > 0) {
    await know.recordLife(key, {
      runId, cause: null, level: run.lastLevel, levelStart: lifeStartLevel,
      livedMs: Date.now() - lifeStartAt, survived: true, strategy: activeMode,
    });
    // 强化学习：这条命活到了收尾（没死）→ 等级增量（无死亡惩罚）更新 Bandit Q[activeMode]
    await rlOnLifeEnd(run.lastLevel, lifeStartLevel, false);
  }
  await know.prune(key, cfg.experienceMax ?? 2000);
  await know.pruneMistakes(key, cfg.mistakeMax ?? 3000);
  await know.pruneLessons(key, cfg.lessonMax ?? 400);   // 模型自己写的经验，同样只留最近 N 条

  // ---- 区域地图收尾：跨轮累计落盘 + 发一条汇总事件 ----
  // 落盘是为了跨轮累计（"这周去过哪些区域"不该因为重启 daemon 就清零）；
  // 事件是为了让面板**当轮**就能看到，不必等下一个轮次。
  const zoneRows = zoneLedger.export();
  if (zoneRows.length) {
    try {
      await fs.writeFile(zonePath, JSON.stringify({ updatedAt: Date.now(), game: key, zones: zoneRows }, null, 2));
    } catch { /* 落盘失败不影响收尾 */ }
    await emit({ event: "zone_summary", zones: zoneRows, calls: zoneCalls, current: zoneCurrent });
  }

  // 旁路任务收尾：主循环里 `continue` 掉的那几步（loading / 语言修复 / 浮层）会跳过末尾的
  // drain，队列里可能还压着任务。收工前必须清干净，否则"登记了但没跑"会变成静默丢失。
  await side.drain().catch(() => {});

  await flushStats(true);

  // 整轮经验速率：**RSI 好坏的第一指标**。
  // 只看 `Δlevel`（整数级）在高级别上恒为 0（28 级升一级要 40~78 小时），等于没指标；
  // 只看 `pct` 又不分等级（28 级 1% = 26 经验，100 级 1% = 3130 经验）。
  // 所以两个都给：`levels` 是级当量（可横向比），`points` 是绝对经验（看真实产出）。
  const runMs = run.playMs > 0 ? run.playMs : Date.now() - t0;
  const xpRunDelta = xpCurve.xpDelta({ level: run.startLevel, pct: run.xpStartPct },
                                { level: run.lastLevel, pct: run.xpPct });
  const xpRunRate = xpCurve.xpRate(xpRunDelta, runMs);
  const xpSummary = {
    ok: xpRunDelta.ok,
    from: { level: run.startLevel, pct: run.xpStartPct },
    to: { level: run.lastLevel, pct: run.xpPct },
    levels: xpRunDelta.ok ? Number(xpRunDelta.levels.toFixed(5)) : null,
    points: xpRunDelta.ok ? Math.round(xpRunDelta.xp) : null,
    ms: runMs,
    levelsPerHour: xpRunRate.levelsPerHour == null ? null : Number(xpRunRate.levelsPerHour.toFixed(4)),
    xpPerHour: xpRunRate.xpPerHour == null ? null : Math.round(xpRunRate.xpPerHour),
    etaLevelMs: xpCurve.xpEtaMs({ level: run.lastLevel, pct: run.xpPct, levelsPerHour: xpRunRate.levelsPerHour }),
    xpNeed: xpCurve.xpToNext(run.lastLevel),
  };

  const summary = {
    game: key, spaceId: task.spaceId, runId, stopReason, steps, restarts,
    // 旁路任务跑了多少 —— 如果 steps 很大而 sideTaskScheduled 很小，说明这一轮根本没到
    // 过"局内 + 到期"的分支（一直在 loading/面板里挣扎），不是并行没生效。
    sideTasks: side.stats(),
    elapsedMs: Date.now() - t0, logPath, summaryPath, latestScreenshot: `${dir}/latest.png`,
    // 本轮成果
    deaths: run.deaths, respawns: run.respawns, antiIdle: run.antiIdle,
    // 挂机检测：seen=弹了几次面板，solved=真解开了几次，fails=试了没解开，readyClicks=点绿「继续」重进服几次
    afkSeen: run.afkSeen, afkSolved: run.afkSolved, afkFails: run.afkFails, afkReadyClicks: run.afkReadyClicks,
    stepErrors: stepErrorTotal,   // 这轮一共踩了几次单步异常（0 = 全程顺畅）
    startLevel: run.startLevel, bestLevel: run.bestLevel, lastLevel: run.lastLevel,
    // HUD 进度监控：等级这一级打到了多少（经验条比例）+ 卡组（花瓣）换过几次
    xpStartPct: run.xpStartPct, xpLastPct: run.xpPct, xpSamples: run.xpSamples,
    xpRate: xpSummary,          // 整轮经验速率（级当量 + 绝对经验 + 还要多久升级）
    deckChanges: run.deckChanges, deck: run.deck, deckSig: run.deckSig, petals: gameStats.petals,
    deckCount: run.deckCount,   // 卡牌数（槽位总数 / 真读到的格数 / 几何可不可信）
    ingameSteps: run.ingameSteps, deathCauses: run.deathCauses, statsPath,
    talentsAllocated: talentsTotal,
    loadoutApplied: loadoutTotal,
    // 区域地图：这轮去过哪些区域、各待了多久；zoneCalls = 为认区域问了模型几次（成本可见）
    zones: zoneRows, zoneCurrent, zoneCalls,
    // 区域名的对账表（识别器优先之后加）：`ok + miss === tried`；`err` 是 miss 里
    // **机器坏了**的那一部分（识别器没编/被删/抛异常）—— 它 >0 该去修识别器，不是去查画面。
    // 旧路径（每步都问模型）时期这几个数恒为 0，而 `zoneCalls` 一路涨、`ok:false` 占 82%。
    zoneOcr: { tried: zoneOcrTried, ok: zoneOcrOk, miss: zoneOcrMiss, err: zoneOcrErrors },
    // 反思循环：这轮模型自己写下了几条经验（累计库见 lessons.jsonl）
    lessonsWritten: lessonCount,
    // 策略层的落点：跑完能直接看到"这局用了哪些打法、最后停在哪个"
    strategyModes: [...new Set(strategyHistory)], finalStrategy: activeMode,
    // 跑偏自愈：>0 就说明这一轮页面**跑偏过**（被本层导航回来）。这是"整轮在瞎玩"的
    // 唯一事后线索，所以必须进汇总 —— 否则只能靠事后翻 43 分钟的日志才发现。
    urlDriftFixes: driftFixes, urlFixAtStart: urlFix || null,
    // HUD 读出来的"不可能跳级"被拒了几次。>0 = 画面上没有真游戏 HUD 的强证据。
    levelRejects,
    // 等级识别的对账表（见记账块）：`tried/ok/miss` = 识别器这一轮的表现，
    // `mismatch` = "识别器 vs 模型读数不一致"的次数，`resyncs` = 真值跳级重新对齐的次数，
    // `suspects` = "还没有基线 + 三位数 + 无右边界证据 + 模型不认它"被退回模型的次数
    //   （识别器把「级」当数字吃时的止损；>0 = 拦下过一次"本可污染整轮"的读数）。
    // 判"这一轮的等级数还可不可信"现在看这几个数字；以前只有一个 `levelRejects`，
    // 它把"模型读错了"和"画面跑偏了"混成一个数，看不出该往哪边修。
    levelOcr: {
      tried: levelOcrTried, ok: levelOcrOk, miss: levelOcrMiss, err: levelOcrErrors,
      mismatch: levelModelMismatch, resyncs: levelResyncs, suspects: levelSuspects,
    },
    // 「判 loading 但画面明明是局内」被覆盖了几次（判据见 hudBarFrac）。
    // >0 说明这一轮 loading 里有大量误判，覆盖直接省掉了 loadingOverrides × loadingWaitMs 的白等。
    loadingOverrides,
    // UI 区域分类（2026-09-26）：这轮每块区域**最终采信的是谁给的框**（model/registry/none）。
    // `asks` = 为区域分类问了模型几次（成本可见）。全 registry 就说明模型一次都没答对 ——
    // 那时行为与"没有这一层"完全相同，但"为什么没生效"必须一眼看得出来。
    uiRegions: layout.snapshot(), regionAsks: layout.state.attempts || 0,
  };
  await fs.writeFile(summaryPath, JSON.stringify(summary, null, 2));
  await emit({ event: "end", ...summary });
  return summary;
}
