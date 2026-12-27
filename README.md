# dsh-nuro-control

AutoPlay 的[服务器源码和实验复现说明](team-game-lab/repro/README.md)包含跨游戏训练、空闲调度、配置模板和版本核对步骤。训练数据、权重和密钥需在本机另行准备。

dsh（DeepSeek Harness）的「nuro-sama 式电脑自主控制」能力。**本仓库是完整、可重建的部署存档**——当本机 dsh 崩溃或换机时，可凭此从 0 恢复。

对标 Neuro-sama 的桌面操控范式：感知屏幕 → 本地 LLM 推理 → 执行动作 → 校验，形成全自主闭环。

## 系统总览

仓库有两个独立入口。[florr.io 守护进程](ARCHITECTURE.md)在浏览器中识别画面并执行操作。[AutoPlay](team-game-lab/README.md) 是 macOS 应用，支持网页游戏、本地游戏窗口和 Minecraft 后台控制。

图 1 展示底层控制方式。图 2 展示[千问如何查攻略、规划通关并分派子目标](team-game-lab/docs/minecraft-qwen-lumine.md)。

[![auto-florr 整体架构。上方比较两个运行入口，中间展示 Minecraft 的三种控制模式，下方展示 Lumine 2 的连续画面和按键时序。](team-game-lab/docs/autoplay-architecture.svg)](team-game-lab/docs/autoplay-architecture.svg)

**图 1　从游戏画面到控制指令。**（a）展示各类游戏的输入和执行方式。（b）沿绿色箭头可以看到，只有图像规划和模型直控会通过 Mineflayer 向游戏发送动作。（c）以三帧画面为例，展示 Lumine 2 怎样接收历史动作并输出下一段按键序列。

### Minecraft 通关规划与执行

玩家选择「通关 · 击败末影龙」。**千问 Qwen3.8-Flash-Next** 结合当前存档规划整条路线，按需查阅官方攻略和版本更新，决定每一步要取得什么、需要多少。**Lumine 2** 接收一个完整子目标，根据第一人称画面连续操作。**Mineflayer** 执行动作并回传游戏状态，AutoPlay 根据背包验收。

[![千问主动查询官方攻略和游戏更新，制定通关路线。当前子目标是凑齐 3 块橡木原木。Lumine 2 负责视觉与连续动作，Mineflayer 执行，AutoPlay 验收。](team-game-lab/docs/minecraft-qwen-lumine.svg)](team-game-lab/docs/minecraft-qwen-lumine.svg)

**图 2　从通关目标到游戏动作。** 金色虚线表示资料查询、规划与验收。示例中，背包已有 1 块橡木原木，Lumine 2 需要再收集 2 块。背包从 1 块增至 2 块时继续执行，凑齐 3 块后才报告达标。千问再根据库存安排下一步。

**首版进度**　已接入可选的千问规划、官方资料查询、原木采集与背包验收。图中六个阶段是通关路线示例。遇到制作工具、跨维度探索或战斗等尚未支持的操作时，程序会保存计划并停止。已使用模拟模型服务和渲染测试验证流程，真实模型的采集和通关能力仍待实测。[配置与运行](team-game-lab/README.md#启用千问规划) · [查阅攻略的机制、任务格式与开发计划](team-game-lab/docs/minecraft-qwen-lumine.md)

## 策略决议（已确认）
- **动作执行在本机**（claw 的 Mac）。
- **仅能力**，不包装 Neuro-sama 人设/语气。
- **优先复用现成插件**：核心控制用 **`dsh-tool-computer@0.4.0`**（自带 Playwright provider + `computer_*` 工具），而非从零自研。
  - ⚠️ 原候选 `dsh-ego-browser`（ego lite）经实测**与 dsh `0.1.2-rc.1` 不兼容**，已弃用（见方案 §12.1）。
- **不建 WorkBuddy 定时任务；功能/定时需求一律做成 dsh 插件** ——
  目标是**项目可以在没有 WorkBuddy 的情况下运行**。凡是运行期能力，源码与实现都放在本仓库/dsh 侧，
  不要写成对 `~/.workbuddy/...` 的转发脚本。按此原则自建的插件见 `extras/dsh/florr-guides/`（抓攻略）
  与 `extras/dsh/florr-watchdog/`（进程级看门狗）。
- **路径解析只有一个入口**：`lib/ego-paths.mjs`（Node）与 `lib/ego-paths.sh`（shell）。
  技能目录默认就是仓库自带的 `skills/`（**不再拼 `~/.workbuddy/skills`**），运行数据默认 `florr-runs/`；
  技能内部则一律**相对自身**定位兄弟技能，所以 `skills/` 被拷到哪里都能用。
  想改位置就用环境变量，不用改代码：`EGO_SKILLS_DIR` / `EGO_RUNS_DIR` / `EGO_STATE_PATH`
  / `EGO_NODE` / `EGO_PY` / `EGO_REPO`。
- **本仓库的文档线已并入专家包** `web-game-autoplay` 的 `docs/dsh-deploy/`（保持相对链接），
  并随专家包发布到 GitHub `auto-florr`。本仓库保留为文档线的本地副本。

## 架构
> 📐 **当前真实运行的架构**（分层、一次决策的完整链路、设计原则、路径解析与 `skills/` 的可选同步方式）
> 见 **[ARCHITECTURE.md](ARCHITECTURE.md)**。下面这张表是 dsh 电脑控制方案最初的设计分层，保留作历史记录。

| 层 | 组件 | 作用 |
|---|---|---|
| 规划/推理 | `qwen3.5-122b`（本地端点） | 决定下一步动作；**同时可直接看图** |
| 快速感知 | `qwen2.5vl:3b`（本地 VLM） | 看屏幕、读 UI（可选备用） |
| 控制执行 | `dsh-tool-computer@0.4.0` | 浏览器自动化（`computer_*`）+ 截图观测 |
| 宿主 | dsh（cordis 插件体系） | 编排 + 工具调度 |
| 网关 | `openmac-studio.taila46635.ts.net:3000`（OpenAI 兼容） | 暴露本地模型，token 走 `LOCAL_API_KEY` |

## 从 0 部署
详见 **[docs/DEPLOY.md](docs/DEPLOY.md)** —— 含前置、安装 dsh、配置模型端点、部署 VLM、安装插件、授权、端到端验证、崩溃重建流程。

## 目录
```
README.md                              本文件
LICENSE                                MIT
docs/                                  全部文档（根目录下散落的 .md 已归入此处）
docs/DEPLOY.md                         从 0 部署指南（核心）
docs/PLUGINS.md                        插件清单与说明
docs/dsh-interface-spec.md              dsh 插件接口规范
docs/dsh-nuro-computer-control-plan.md  完整方案/架构/可行性/风险（含 §12 实测修正）
docs/florr-loading-tls-diagnosis.md     「卡 loading」TLS 排障记录
config/settings.yaml.example           dsh 配置样例（token 走环境变量）
config/ego-browser.config.yaml.example 浏览器插件配置样例（legacy：ego-browser 已弃用）
extras/dsh/florr-guides/               dsh 插件：定期抓 florr 攻略写入知识库（自包含 · 自带定时 · 不依赖 WorkBuddy）
extras/dsh/florr-watchdog/             dsh 插件：进程级看门狗，挂机整体死掉时拉起（自包含 · 自带定时）
scripts/deploy-vlm.sh                  部署 VLM
scripts/vision-probe.py                视觉能力验证
scripts/install-plugins.sh             插件安装一键脚本
scripts/github-api-push.py             经 api.github.com 推送（本机 github.com:443 被代理拦，git push 会 502）
                                       ⚠️ 默认 merge 模式；--replace-tree 会删掉未列出的远端文件
team-game-lab/                         macOS 桌面应用 AutoPlay：选模型 → 选本地游戏/网页 → 默认只观察
team-game-lab/README.md                AutoPlay 使用说明、模型输出质量、安全边界与验证记录
```

## 关键事实（实测）
- 本地端点 `http://openmac-studio.taila46635.ts.net:3000/v1`（OpenAI 兼容），token 来自 `LOCAL_API_KEY`。
- 网关暴露 5 个模型：`qwen3.5-122b`、`qwen2.5vl:3b`、`gemma4:latest`、`muse-glimmer`、`nomic-embed-text`。
- **图像能力**：直接对 `/v1/chat/completions` 传同一张真实截图实测，`qwen3.5-122b`、`qwen2.5vl:3b`、`gemma4:latest`
  **三者均接受图像输入**（不会报 `does not support image input`），且**给足 `max_tokens`** 时都能正确读出
  `Example Domain` / `Learn more`。
  - ⚠️ `max_tokens` 过小会导致**空回答**而非报错：实测 `max_tokens=20` 时 `gemma4:latest` 返回空字符串，
    提到 200 后方正常作答。探测/排障时请给足 token。
  - 因此 `qwen3.5-122b` 可同时承担「规划 + 看图」；`qwen2.5vl:3b` 作为更轻量的专用读图备选项。
- **⚠️ 看图的前提：必须声明图像模态**。`dsh-llm-pi-ai` 会做 capability gating，未声明时会抛
  `UNSUPPORTED_CONTENT: pi-ai model "..." does not support image input`，并在发送前把图像块剥掉。
  修复是在 `~/.dsh/settings.yaml` 的 `llm-pi-ai.providers.local` 下加一行：

  ```yaml
  llm-pi-ai:
    providers:
      local:
        defaultInput: ["text", "image"]
  ```

- **⚠️ `dsh-ego-browser@0.8.0` 不可用**：它 `import { settingsNamespace } from "@deepseek-ai/dsh-settings"`，
  而 dsh `0.1.2-rc.1` 内置的 `@deepseek-ai/dsh-settings@0.1.2-rc.1` 并未导出该符号；npm 上仅此一个版本，无从降级。
- **`dsh-tool-computer@0.4.0`**：自身挂载 `ctx.computer` seam + Playwright provider，提供
  `computer_navigate` / `computer_snapshot` / `computer_screenshot` / `computer_click` / `computer_type` / `computer_press` / `computer_scroll` 等；
  `computer_screenshot` 把截图**以图像形式直传模型**。
  - provider 默认 `channel: "chrome"` + `headless: true`，直接拉起**本机 Google Chrome**，
    **无需**下载 Playwright Chromium，也**无需** `EGO_LINUX_CHROME`。
- ⚠️ 踩坑：1×1 等极小 PNG 会被图像加载器拒（与模型能力无关）；感知务必用正常尺寸截图。

## 首个闭环已跑通（实测）
```bash
env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
  dsh --profile headless "Open https://example.com in the browser. Then capture a screenshot of the page.
  IMPORTANT: Look at the screenshot image itself. State clearly whether you can actually SEE the image (yes/no),
  then describe what you visually observe: the colors, text placement, layout, and any heading or link text."
```
模型回答 **"YES, I can clearly SEE the image in the screenshot."**，并给出只能由像素得出的观察
（背景浅灰、链接蓝色带下划线、左对齐单列、正文下方留白），同时产出真实 PNG 截图。详见方案 §12.3。

## 归档
本仓库同步于 GitHub（`auto-florr`），作为 dsh 电脑控制能力的完整备份。
