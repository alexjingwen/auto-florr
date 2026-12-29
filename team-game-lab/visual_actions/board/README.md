# 本地国际象棋吃子练习

浏览器页面提供单步吃子任务。每道题要求依据文字目标，在完整棋盘中识别己方棋子和对方棋子，并用两次点击或按住拖拽完成操作。页面不显示格名或正确走法。棋子按双方同类唯一筛选，排除王、过路吃兵和需要升变的目标。

## 使用

在本目录运行 `npm ci --ignore-scripts --no-audit --no-fund`。棋规由 [chess.js](https://github.com/jhlywa/chess.js) 1.4.0 提供，采用 BSD-2-Clause 许可，原始许可随依赖保存在 `node_modules/chess.js/LICENSE`。通过本地静态 HTTP 服务提供以下文件，JavaScript 模块应返回有效的 JavaScript MIME 类型。

- `index.html`
- `ui.mjs`
- `puzzles.json`
- `node_modules/chess.js/dist/esm/chess.js`

打开 `index.html?i=0`，索引从 0 开始。按 N 切换到下一道题，末题后返回首题。可选参数 `theme=0` 或 `theme=1` 可固定棋盘配色。推荐视口 1396 × 865，使用 macOS 的 Apple Symbols 字体。每格 72 像素。棋盘随题目随机平移，白方始终在下。

`#idx` 是当前索引，`#status` 显示 ready、selected、invalid、wrong 或 success。棋盘外的点击可能保持原状态。合法但错误的着法仍改变棋局，非法着法不改变棋局。`#method` 和 `#fen` 的 textContent 分别记录交互方式和当前棋局，供事后验收。严格成功应同时满足交互方式、状态和预期走子后 FEN。模型只应收到整帧和当前题的 goal 字段，不读取棋盘布局、解答、内部状态或棋盘偏移字段。

## 数据和复验

`npm run generate` 以固定随机种子从标准开局推进合法对局，偏好实战交换以增加残局样本。数据来自程序生成的对局，未使用真人棋谱。题库按原始对局分组，排除相同棋子摆位。合计 520 个独立局面、47 种文字目标，白方行动 257 题，黑方行动 263 题。点击与拖拽使用同一题库进行配对测试时，请保持相同分组。

| 分组 | 索引 | 题数 | 独立对局 | 两套主题各自题数 |
| --- | --- | ---: | ---: | ---: |
| 训练 | 0–379 | 380 | 79 | 190 |
| 验证 | 380–439 | 60 | 13 | 30 |
| 测试 | 440–519 | 80 | 17 | 40 |

`npm test` 从标准初始局面回放每题的 history，检查 FEN、目标唯一性、分组和走法，验证两次点击和拖拽两种事件逻辑。它还检查非法走子和合法但错误的走子。单元测试不会操作浏览器，不能作为实际模型的走子成绩。

## 事后核对

在一轮测试结束后，从本目录运行 `node check_runs.mjs ../chess_test/scores.jsonl`，或将路径替换为相应的采集文件。该工具只读取已记录的动作与题库，独立重建走子并与浏览器回执逐题比对。输出 JSON，若题号、目标、输入、状态、手势、分数或 FEN 存在矛盾，issues 中会列出行号和原因，进程返回退出码 1。失败动作本身不构成记录矛盾。

total、byMethod 和 bySplit 区分全部尝试、不同手势及不同数据分组。success 仅统计通过所有检查的成功行。sourceOnly 表示起点正确但终点错误，targetWrong 包含全部已派发且终点错误的动作。invalid 表示棋规不允许，wrongLegal 表示棋规允许但未达成目标，notSent 表示未派发，incomplete 表示已派发但页面未能记录完整手势。这些诊断指标存在重叠。pairedPuzzles 是两种手势均有记录的题目数，bothMethodsSuccess 为双手势均成功的题目数。记录不完整时请同时核对预期测试总数。

## 换棋盘与连续走子

进入 `ground`，执行 `npm ci --ignore-scripts --no-audit --no-fund`。通过同一个本地服务加载 `/ground/index.html?i=440`。页面调用 [Chessground](https://github.com/lichess-org/chessground) 10.5.0，棋格 68 像素，偶数题白方在下，奇数题黑方在下。允许当局全部合法走法，关闭提示和动画。只统计真实鼠标操作。棋子采用系统文字符号。仓库只提供调用页面和依赖锁定文件，第三方库由 npm 在本机安装。Chessground 的许可为 GPL-3.0-or-later，随包附在 `ground/node_modules/@lichess-org/chessground/LICENSE`。第二界面的记录也可以用 `check_runs.mjs` 复查。

`node line.mjs` 可以重新生成独立的五手演示。访问 `/index.html?i=0&line=1`。本模式用同一个棋局对象保留走子历史，成功后按 N 获取下一条目标，失败即止。运行 `node verify_line.mjs` 核对起始历史、目标唯一性、每一步合法性和最终将死。追加 `../line_test/scores.jsonl` 可验收实测回执。脚本给出双方的吃子任务，无法据此判断棋力。
