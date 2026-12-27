# AutoPlay — 自动玩游戏

[服务器同步与复现](repro/README.md) · [训练流程](TRAINING.md) · [空闲训练条件](server/training/autoresearch/ongoing/idle/README.md)

本目录对应服务器的 `app/`，`server/` 下的目录与 `app/` 同级。构建时会打包阶段记录、训练状态和网页资源。部署前请先导出到新目录，避免把实验工具装进运行中的应用。

## 浮窗与并行挂机

主窗口和浮窗的「并行挂机」每款游戏占一行。选择人数后点「挂机」，点游戏名展开角色详情。Minecraft 和六款内置网页游戏共用 3 个游戏名额，Florr 有独立入口。并行栏的单人和多人任务使用相同的视觉规划与输入流程。

每款游戏的团队单独请求 Qwen，同一队的角色共同规划。每个任务仅保留本游戏最近三轮的结果摘要，暂停后继续保留，停止再启动时清空。不同游戏可共用模型服务，但不共享对话历史。

Minecraft 这一行支持 1–6 名角色，使用内置本地服务器和 Mineflayer 离屏视角，无需 Ego Lite。每轮以 AutoTeam_A 到 AutoTeam_F 中对应的名称加入，默认执行 3 步后退出。Qwen 分配探索、跟随、观察或等待，每个角色有独立的 Lumine2 进程。移动距离包含被动位移，请结合有效输入次数判断。并行 Minecraft 与 Minecraft 主任务互斥。

- 「暂停」等当前局结算，保留名额和累计数据。「继续」恢复开局。「停止」立即请求结束并释放名额。「重开」从第 1 局重新计数。
- 「全部停止」只影响并行栏。「停止主任务」只影响原来的单局、轮换或 Minecraft。单个任务异常会保留错误提示，其余游戏继续。
- 拖动浮窗顶栏移动位置，可切换置顶、收起为状态条、返回主窗口。关闭浮窗时主窗口仍开着，任务继续。退出应用会清理任务，重启后不会自动恢复。
- `background_games.py` 负责进程与局间等待。`web/background.js` 是两处共享的控制面板。运行 `python3 -m unittest test_background` 可验证并发上限、暂停恢复、异常隔离和退出清理。

### 多角色挂机

主窗口和浮窗按游戏合并，每行选人数再点「挂机」，点游戏名展开角色详情。内置小游戏可选 1–6 人，多人每局 5 步，所有角色的游戏画面通过同一条请求交给 Qwen 统筹。每位角色各用一个 Ego Lite 任务空间和一个独立的 Lumine2 进程。内置六款小游戏使用独立关卡，不共享地图。部分游戏会在推理完成前结束，空动作、未通过校验的操作不会计入输入次数。

`team_runtime.py` 为并发队伍分配端口并加锁，从 8909 起检查监听进程，缺少时用服务器上的 `~/modelscope-env/bin/python` 和 `~/.dsh/team-game/lumine2/act_server.py` 启动。只回收本轮创建的进程。每个进程会加载一份模型，占用额外内存。请按可用统一内存选择并发人数。

```sh
# 单独测试一局三个角色
python3 team_web.py lights --roles 3 --steps 2
```

## 双人协作 · Qwen 分工，Lumine2 操作

`team_plan.py` 把两张游戏画面放进同一条 Qwen 请求。默认模式中模型只选择双方会合、A 留守、B 留守或一起等待，并判断各自状态。输出协议不含坐标、方向、按键或自由文本指令。若任一方掉线、登录中或无法确认共同任务，双方都等待。

`team_motion.py` 并行调用各角色独占的本地 Lumine2 服务。每次只给需要移动的角色看自己的游戏画面。Florr 视觉检测提供自身和另一朵黄花的位置，Lumine2 输出相对鼠标位移。方向偏离、非法输入或空动作最多重试一次，仍不合格则整组不执行。两路必须能相互核对位置，距离进入约 90 像素的会合范围时停止，阈值随画面高度缩放。

服务器已配置 describe-image，截图会发送到该服务。回放和 Ego Lite 命令会自动补齐缺少的进程。以下命令在应用源码目录中执行，使用装有 OpenCV 的 Python。

```sh
# 用自己的两张同时刻 PNG 回放，不打开浏览器
~/modelscope-env/bin/python team_plan.py A.png B.png
# 接管同一个 Ego Lite 中指定的两个页面，重新截图，只输出建议
~/modelscope-env/bin/python team_ego.py
# 明确允许执行一次短移动，随后让鼠标回到画面中心
~/modelscope-env/bin/python team_ego.py --move
```

Ego Lite 入口要求 `Florr A` 和 `Florr B` 分别对应 `Duo A` 和 `Duo B`，每个空间仅打开一个已进入训练场的 Florr 页面。运行结束后保留页面。Qwen 返回后重新抓帧，移动前再复核一次，发现角色换边、过近、视口改变或目标不明确就取消。黄花检测适用于标准训练场外观，无法凭颜色辨认多名玩家。该命令独立于浮窗的并行挂机，不会自动续跑。

`python3 -m unittest test_team_plan` 检查模型分工、位置校验和两路停止逻辑。旧版 `team_probe.cjs` 是单独的本地键盘互助实验，使用 Chrome 和 playwright-core，方向提示交给 Lumine2 读取。

### Florr 训练场双人实测

双人命令运行期间会检测中文 1384×853 画面的挂机检测、游客大厅、断线和游戏状态。主窗口与浮窗显示最近一次检测的角色和时间。状态文件只记录状态与时间，不含截图，24 小时后不再展示。命令结束后显示上次记录。

### Florr 多人挂机与监控

在「并行挂机」的 Florr 行选择 2–6 人，点击「挂机」会同时启动监控。已有监控时可直接切换。每个角色需要独立的 Ego Lite 配置和任务空间。按人数从 A 起准备，例如 3 人用 Florr A、Florr B、Florr C，分别对应 Duo A、Duo B、Duo C。每个空间仅打开一个 florr.io 游戏页。人数变更前点「停止」交还空间。

每轮 Qwen 结合角色画面与上轮回执，分别给出一个目标和完成标志。各角色的 Lumine2 只接收本人的任务与画面。支持独立战斗、等待和恢复。普通游戏内复活、断线确认和大厅进场也需要模型自主输出输入。验证、账号和付费提示应等待。单个角色阵亡、等待、空动作或推理异常不会取消其他角色的有效动作。所有角色共享一次 Qwen 规划和一轮推理屏障，慢请求仍会影响整轮用时。

场内任务明确区分躲避、接近、攻击和探索。只有 `attack` 允许攻击。角色等待、需要换位或意图无效时不会发出攻击指令。`hold` 让全员暂停。多人 Minecraft 探索保留各角色的路线、朝向、输入回执与净位移。没有发出对应方向的移动时，该路线仍算未尝试。

「监控」只读画面。「停挂」停止挂机并保留监控。「停止」交还该行的游戏页面。点击 Florr 展开角色目标和输入反馈。浏览器截图没有指针时，模型视图从窗口中心初始化虚拟指针，随后按最近一次页面回执更新。执行器不选择目标、不补攻击、不替模型复活。输入回执只说明页面收到了指令，需通过后续画面确认进度。

本机日志 `~/.dsh/team-game/logs/actor-turns.jsonl` 记录逐轮目标和输入结果，超过 1 MiB 后轮转并保留上一份。日志可能含游戏画面中的文字，不保存截图。该策略用于 Florr 实时挂机、并行 Minecraft 安全探索及内置网页游戏。Minecraft 探索仍只允许移动与观察。下述旧版命令行实验有独立的执行路径。

在 `--hunt` 模式下，出现 AFK Check 后两路暂停输入，最多观察 120 秒，并受本轮剩余时长限制。弹窗不会被自动操作。若画面回到普通游客大厅，共享的 Qwen 确认后再复核一次，仅对已退回大厅的角色点击“开始”，每个角色每轮限一次。断线或画面不明时停止。恢复后清空旧动作并核对队友位置，不能互见时结束本轮。只读和单次移动模式不会点击开始。

同一专用配置只保留一个 Florr 页面。后台单人挂机和看门狗也可能用默认配置打开游戏，即使空间名称不同仍会把同一游客挤下线。启动及操作前，程序会检查同一配置下其他空间的名称和最近标签标题。发现 florr.io 时会报告冲突空间编号并停止，不自动关闭其他任务。标题不可见的页面或另一台设备上的登录无法通过此检查发现。

两名游客先在同一服务器的训练场互相看见，两个游戏视口均为 1384×853。用上面的两个专用配置，执行 `~/modelscope-env/bin/python team_ego.py --hunt 120`。这个选项会实际移动和攻击。Qwen 看一次双人画面，选择结伴打怪或等待。选择打怪后开始计时，允许 1–180 秒，已开始的推理或短动作可能稍晚结束。

- 当画面有其他玩家时，只接受唯一一组相互匹配的角色相对位置。这不能保证身份识别始终正确。根据双方可见的血条或蒲公英外形筛选共同目标。两路 Lumine2 各自根据本角色画面和目标位置输出位移，独立校验后短移，游戏适配器用空格攻击。推理后重新截图，方向仍匹配才允许在 8 秒内复用。没有目标时原地短暂攻击。
- 间距超过 125 像素时，双方独立尝试靠近队友。超过 350 像素、视角不匹配或角色被遮挡时停止。结束时保留两个页面。
- 输出中的 attacks 和 moves 是发出的双人操作轮数。samples 每次记录间距、共同候选数和 A/B 的经验条像素宽度。血条和花朵识别可能误判，经验条会在升级后重置。应核对等级和掉落，不能用操作次数推断击杀数或共同贡献。

## 在其他游戏中使用 Minecraft 的规划流程

网页中选择「自主规划 · Qwen」，填写可选目标，建议先试 3 步。轮换时目标会用于每一款内置游戏，留空即可让模型自行识别规则。切换游戏会清空目标。默认策略仍适合实时游戏，逐帧规划可能需要数秒甚至更久。

```sh
python3 autoplay.py play lights --adaptive --steps 3 --goal '减少亮灯数量'
python3 autoplay.py play url --url http://127.0.0.1:8080/ --adaptive --steps 3
python3 autoplay.py auto --adaptive --steps 3
```

1. `adaptive_loop.py` 收集画面、环境状态和最近四步输入。只有任务版本相同、动作已执行且画面有变化时，才把上一次原生动作和对应画面一起交给 Lumine2。
2. `qwen_planner.py` 根据目标、可见规则和上次结果更新短任务与验收条件。网页和本地窗口每局重新判断规则。Minecraft 继续沿用库存、位置、攻略与任务存档。
3. `web_agent.py` 在每步核对页面状态。像「达到 100 分」这样的单一分数目标，需要页面显示唯一且达标的分数。明确的终局提示可以结束本局，胜负与得分目标分开记录。没有可核实依据时，Qwen 返回 `done` 只会消耗一个观察步，期间不发送输入。连续操控由 Lumine2 生成输入。
4. `desktop_play.py` 在选用 Lumine2 且有窗口 ID 时启用窗口规划，默认只观察，实际控制仍需明确勾选。Minecraft 使用 Mineflayer。其他本地模型沿用单帧判断。

Minecraft 图像规划按当前渲染器区分第一人称区块渲染、体素简图与俯视示意图。切换后从新画面重新规划，丢弃上一视图的短期动作历史。

自主网页需要 Ego Lite 和下文的 describe-image 配置。游戏画面、可见文字及目标会送给所配置的 Qwen 服务，连续操控还需启动本机 Lumine2。请只使用可信且没有敏感内容的游戏页。仅支持 HTTP(S)，跨站跳转、密码框等会中止操作。暂不支持跨域内嵌游戏、锁定指针或需要精确时序的长按组合。3D 射击仍走 Hybrid。

## 网页游戏与 Ego Lite（默认策略）

在「网页游戏」选好卡片和步数，点「开始自动玩」运行一局。右侧分别显示观察步数、实际输入次数和游戏指标。跑酷在安全时等待下一帧，所以输入数可能小于步数。扫雷踩雷属于游戏结束，退出码只表示驱动是否正常完成。

- 本地轮换包括灭灯、扫雷、精准点击、跑酷、坐标归位、星港。默认使用 `ego/local.mjs` 读取可见棋盘、画布像素或计分板，通过 Ego Lite 实际发送按键、点击和拖拽。每局建立独立的回环服务与浏览器任务，无需模型网关。
- 自定义网页和在线 2048 使用 `ego/run.mjs` 探测输入方式并请求本机 3000 端口的视觉模型。只添加可信的游戏页。模型会收到页面文本及画面，浏览器可能保留登录状态与存档。运行记录位于 `~/.dsh/team-game/v2/runs`。3D 射击仍依赖独立的 Hybrid 环境。
- 从本目录执行 `python3 autoplay.py play dock --steps 8` 可检查拖拽。在 `PATH` 或 `~/.local/bin` 中安装 ego-browser。测试版本为 0.6.5.39。
- 运行 `python3 -m unittest discover`、`node test_geometry.mjs` 和 `node test_inputs.cjs` 检查回归。Python 环境需要 tkinter。

## 本地模式与构建

「图像规划」沿用原来的 Qwen 规划器（`qwen_planner.py`）。在这个模式和本地游戏窗口中，Lumine 2 默认会把游戏画面发给 `~/.dsh/profiles/desktop/cordis.patch.yml` 中配置的 describe-image 服务，并可能使用 Bing 检索攻略。设置 `AUTOPLAY_QWEN=0` 可关闭这个规划器。单窗口录制见 [VanillaCapture](vanilla-capture/README.md)。

「只观察」和「模型直控」不调用上述图像规划器。「模型直控」下可单独开启本文的千问通关规划器（`mc_planner.py`）。这个规划器接收游戏状态摘要，使用独立的服务地址和资料查询设置。

- 在 macOS 上用 `AUTOPLAY_INSTALL=0 bash build_app.sh` 从当前源码构建，输出到 `~/.dsh/team-game/app/AutoPlay.app`。也可用 `./build_app.sh --build-only`。不指定这两项时会同时安装到 /Applications。启动器默认从 PATH 查找 Python，可通过 `AUTOPLAY_PYTHON` 指定解释器。

> 接手入口：先看 [HANDOFF.md](HANDOFF.md)（历史运行记录及原环境说明），最新接入与验证见下文。

AutoPlay 是一款 macOS 桌面应用。**选模型 → 选游戏对象和控制方式 → 开始 → 看结果**。

游戏类型（棋盘 / 网页 / 3D 射击 / 本地 3D）属于内部性能细分，界面上不出现引擎名与分类，
只体现在"用哪条链路把这一局跑完"。

## Lumine 2 与 Minecraft

图 1 展示当前控制方式。图 2 说明[千问怎样查询资料并向 Lumine 2 分派子目标](docs/minecraft-qwen-lumine.md)。

[![AutoPlay 架构与 Minecraft 控制流程。机器人视图和指令进入 Lumine 2，当前模式决定是否通过 Mineflayer 执行动作。](docs/autoplay-architecture.svg)](docs/autoplay-architecture.svg)

**图 1　AutoPlay 的 Minecraft 控制流程。**（a）定位 Minecraft 在仓库中的入口。（b）视图按从上到下的顺序尝试，只有离屏 3D 和体素简图可以用于模型直控。（c）`o` 表示一帧画面，`a` 表示两帧间已执行的动作。右侧色块表示按住按键，示例中机器人前进时在第 3、4 个切片同时按下空格键。

### 千问制定通关计划，Lumine 2 执行子目标

**Qwen3.8-Flash-Next** 在图 1（b）的「指令」入口提供全局规划。玩家选择「通关 · 击败末影龙」后，千问根据游戏版本、库存、周围的原木和已完成阶段制定路线，也可以主动查询官方攻略。AutoPlay 保存计划，每次向 Lumine 2 下发一个有明确完成条件的子目标。

[![千问核对官方攻略和版本更新，规划从采集木材到击败末影龙的路线。Lumine 2 连续控制，Mineflayer 执行。背包从 1 块增至 3 块时本地报告达标。](docs/minecraft-qwen-lumine.svg)](docs/minecraft-qwen-lumine.svg)

**图 2　一个子目标可以包含多轮动作。** 千问决定先凑齐 3 块橡木原木。Lumine 2 自主选择要走向哪棵树、何时转向、挖掘和拾取。Mineflayer 回传背包变化。通关模式下，达标或持续受阻才需要再做规划。[查看资料来源、任务格式与验收计划](docs/minecraft-qwen-lumine.md)

### 启用千问规划

首版已用模拟千问和 Lumine 2 服务验证采集流程。**实际可执行的子目标限于按背包总量收集指定原木。** 选择通关目标可以规划整条路线，遇到缺少的合成、导航和战斗能力时会保存计划并显示「受阻」。真实模型尚未实测。

1. 准备下文的 Lumine 2 本地服务、Mineflayer 依赖和测试存档。为千问准备兼容 `/v1/chat/completions` 的服务。使用远端服务时需 HTTPS，服务会接收任务进度和游戏状态摘要。
2. 在启动 AutoPlay 的终端设置环境变量。将示例地址换成实际服务地址，模型标识须与服务返回的 `model` 一致。需要鉴权时通过环境变量 `AUTOPLAY_QWEN_API_KEY` 提供密钥。Finder 启动的应用可能读不到终端变量，可在同一终端运行解压后的 `./AutoPlay.app/Contents/MacOS/launcher`。
3. 选择 **本地游戏 → Lumine 2 → Minecraft 后台玩 → 模型直控 → 千问规划**，选择「凑齐橡木原木」或「通关 · 击败末影龙」。千问规划默认关闭。启用后默认勾选「自动查攻略和版本更新」，可独立关闭。

从 `team-game-lab` 目录使用命令行也可以启动。以下命令会向测试服发送游戏动作。

```bash
export AUTOPLAY_QWEN_BASE_URL=http://127.0.0.1:8000/v1
export AUTOPLAY_QWEN_MODEL=Qwen/Qwen3.8-Flash-Next
python3 desktop_play.py --target minecraft:default --controller mineflayer \
  --model mlx:lumine2 --mc-policy model --mc-planner qwen \
  --mc-goal collect_oak --mc-goal-count 3 --steps 50
```

通关规划使用 `--mc-goal defeat_ender_dragon`，省略 `--mc-goal-count`。用 `--mc-no-research` 可关闭千问的联网资料查询。它不影响与千问服务的连接。每段步数用完后保存进度，点「继续上次任务」或在相同命令后加 `--mc-resume-id <missionId>` 续跑。任务记录保存在 `~/.dsh/team-game/app/missions/`。

### 当前运行方式

在「Minecraft 后台玩」中选择控制方式。首次验证建议使用「只观察」，确认上轮的模型名、画面类型、非空动作数和延迟，再在测试存档中选择「模型直控」。所有模式都用 Mineflayer 连接服务器，不占用系统键鼠。

| 模式 | 谁在控制 | 超时与模型故障 |
|---|---|---|
| 图像规划 `legacy` | 沿用原有模型规划与输入转发。命令行省略 `--mc-policy` 时使用，界面中可自动续跑。 | 失败后有限重试，保留原模型。 |
| 只观察 `observe` | 单轮记录画面和模型输出。`--dry-run` 也走此路径。bot 会登录服务器，不发送移动、视角或交互指令。 | 不自动切换模型。 |
| 模型直控 `model` | 单轮运行。按顺序执行每个约 33 毫秒的按键切片，执行后释放按键。 | 空动作、过期或无有效画面时停下。只有状态图时拒绝直控，不自动换模型。 |

**本地模型服务**　使用原有 `~/.dsh/team-game/lumine2/workflow.py serve --port 8909`。缺少该脚本时，AutoPlay 可用随包的 `lumine_mlx.py` 加载同一目录中已配置的 MLX Lumine 2 权重。兼容入口要求标准 `qwen3_5` 配置、分词器、图像处理配置和完整的权重分片，使用 `mlx-vlm==0.8.2` 与 Pillow。默认优先用 `~/modelscope-env/bin/python`，也可通过 `AUTOPLAY_MLX_PY` 指定解释器路径。适配器只在本机提供 Instant 推理，不负责下载模型或实现官方 SASH 缓存。

**模型直控的连续画面**　默认一帧配零条历史。选中直控与 MLX 后可以改为 2–4 帧。仅保留连续执行成功、没有报告问题的原生动作，N 帧对应 N−1 条历史。格式不匹配时清空历史，以当前单帧重试一次。切换视图或模型时清空上下文。MLX 不再收到示意图专用的 JSON 输出要求。

**直控边界**　默认丢弃从开始渲染到返回决策超过 1,000 ms 的动作。可用 `--mc-max-age-ms` 调整。它是过期保护，和 200 ms 的目标控制周期是两项独立指标。支持移动、转向、数字键与滚轮切栏。右键支持使用手持物品或定向放置。短按左键挥手，连续六片只按左键才尝试挖掘准星下可达的原木或普通石头，禁止挖脚下支撑。挖掘超时约 5 秒。不支持的输入记在回执的 `issues` 中。启用千问规划后，采集仅允许移动、转向和定向挖掘指定原木，并按背包数量验收。尚未实现自动合成。

**日志**　打开 `~/.dsh/team-game/app/runs/<runId>/steps.jsonl`，核对 `requestedModel`、`actualModel`、`viewMode`、`viewReason`、`frameCount`、`historyCount`、`decision`、`actionAgeMs` 及 `commands`。`ageP95Ms` 是从开始渲染到决策返回的第 95 百分位耗时。`commandsSent` 包括暂停，`modelActions` 单列已下发的直控动作数，均不能代替游戏任务成功率。

**从源码验证**　在 `team-game-lab` 目录下运行。前两行只用测试替身，完整的图像与 HTTP 测试需要 Pillow。第三行使用专用无头 Chrome 和合成区块，需先在运行目录准备可选的渲染依赖。最后一行仅生成应用包，不安装到系统应用目录。

```bash
python3 -m unittest discover
node --test test_mc_render.js test_mc_model_control.js
NODE_PATH="$HOME/.dsh/team-game/minecraft/mineflayer-bridge/node_modules" MC_TEST_CHROME=1 node --test test_mc_render.js test_mc_model_control.js
./build_app.sh --build-only
```

**命令行示例**　仅在已有测试服和模型服务的环境中使用。第一条命令检查返回值，不执行游戏动作。第二条命令会实际操作游戏。

```bash
python3 desktop_play.py --target minecraft:default --controller mineflayer --model mlx:lumine2 --mc-policy observe --steps 20
python3 desktop_play.py --target minecraft:default --controller mineflayer --model mlx:lumine2 --mc-policy model --mc-mlx-frames 2 --steps 20
```

## 启动

- 应用：`/Applications/AutoPlay.app`（**原生 macOS 窗口**：Swift `NSWindow + WKWebView` 启动器，零 Chrome 依赖）
- 源码与重建在仓库的 `team-game-lab/` 目录下。可写运行数据在 `~/.dsh/team-game/app/`
  - `mac_launcher.swift` — 原生启动器：主窗口用 WKWebView 加载本地服务；后台浮窗是原生置顶 `NSWindow`；
    通过 JS 桥接（`window.webkit.messageHandlers`）与页面双向通信；关窗时 POST `/api/shutdown` 回收服务
  - `webui_server.py` — Web UI 后端：本地 HTTP 服务（标准库），**直接复用 console_app 的纯函数与子进程逻辑**
    （命令 argv 构造、host 校验、健康探测同源），对外提供 `/api/*` + 静态资源
  - `web/index.html` / `web/style.css` / `web/app.js` — 现代深色控制台界面（原生 HTML/CSS/JS，零前端依赖）
  - `web/float.html` — 原生浮窗内容页：自包含样式，轮询 `/api/state` 显示状态，拖动/关闭/回主界面经桥接交给原生层
  - `console_app.py` — 逻辑底座 + CLI 自检（`--selfcheck`）；其 GUI 已被 Web UI 取代，但命令构造/健康/服务等纯函数仍是被复用与单测的单一来源
  - `models.py` — 模型库：扫描 MLX 权重 / Ollama 模型，统一决策接口
  - `localgames.py` — 本地游戏检测（.app / Minecraft / Steam / 手动添加）
  - `webgames.py` — 网页游戏库（内置 + 用户添加网址，持久化）
  - `desktop_play.py` — 本地游戏视觉驱动（窗口抓帧 → 模型决策 → 可选键鼠执行 / Mineflayer 协议控制）
  - `mc_controller.py` 负责机器人连接、视图获取、输入转发和直控约束。
  - `mc_server.py` 管理本地 26.1 离线服务端，复用已运行的服务，只回收应用启动的进程。
  - `mc_stats.py` 保存每轮统计，`mc_guide.py` 根据渲染方式调整视觉提示。
  - `mc_bridge.js` 通过 Mineflayer 执行输入和读取状态，`mc_render.js` 与 `mc_voxel.js` 提供第一人称画面。
  - `mc_tasks.py` 维护通关计划与背包验收，`mc_research.py` 按版本查询和缓存官方资料。
  - `autoplay.py` — 网页游戏引擎（v2 探测 / 3D 射击确定性瞄准）
  - `static_server.py` — 本地网页多线程静态服务
  - `build_app.sh` — 重新构建 `.app`（改完运行 `./build_app.sh`，再复制到 /Applications）

## 界面

界面为现代深色控制台（Web 技术，无 tkinter 观感）：左侧主区是状态大卡 + 四项子状态 + 游戏卡片 + 运行控制，
右侧独立日志栏带时间戳与语义色。后端逻辑与原先完全一致，界面仅负责展示与调用 `/api/*`。

- **后台浮窗**（顶栏「▣」按钮，再点关闭）：开启后是**原生置顶窗口**（`NSWindow`，`level = .floating`），
  主窗口最小化后仍可见，方便后台挂机时盯状态。拖动顶部按全局鼠标位置 1:1 跟随（不回弹、不选中文字）；
  关闭、回主界面都经 JS 桥接交给原生层处理（窗口 `isReleasedWhenClosed=false`，开关/关闭不崩溃、关窗即停服务）；
  浮窗自己轮询 `/api/state`：运行中显示任务状态（「后台自动玩中…」等）而不是健康态，附带当前游戏、步数、
  最近两条日志与「回主界面」「停止」按钮，数据与控制台一致。点「回主界面」会把主窗真正置前
  （浮窗退出置顶并退到主窗后面，不消失；再点顶栏「▣」可重新置顶或关闭），并弹出「已回到主界面」提示。
  整套不依赖 Chrome 的画中画能力。

- **运行状态大卡**：`运行正常`（绿）/ `可运行 · 模型未就绪`（黄）/ `模型不可用 · 不能看图`（黄）/
  `环境异常`（红）；顶栏「⟳」按钮重新检测，MLX 模型未加载时出现「启动模型」，
  服务已在运行时该按钮切换为「停止模型」（红色，按进程存活性判断）。
  MLX 服务优先启动原有 workflow，未提供时使用内置的本地适配器，
  权重预加载最长等待 180 秒；Ollama 掉线时大卡显示「Ollama 未运行」，本地游戏启动前即被明确拒绝，
  游戏网页仍可正常自动玩。
  网页分区在浏览器通道正常时，即使选纯文本模型也显示「运行正常」：网页游戏不依赖当前模型，
  但四项子状态里的推理模型仍如实显示「不能看图」。
- **分区状态**：网页区检查 Ego Lite、内置资源和网页模型网关。本地区检查推理模型、本地驱动和 MC 服务。
- **使用的模型**：下拉列出本机全部可用模型，并标注来源、参数量、体积和能否看图：
  - `MLX 本地` — 原生动作协议，可直接驱动游戏；
  - `Ollama` — 带视觉的给结构化意图（宿主转成动作），纯文本的会明确提示"不能看图"。
- **游戏对象**：两个分区。
  - `本地游戏` — 自动扫描已安装游戏（按 Info.plist 分类 / 发行商标识 / 名称线索 / Minecraft 版本 /
    Steam 库），提取真实图标显示；「添加应用…」可手动指定任意 `.app` 或目录。
  - `游戏网页` — 提供 8 个入口（灭灯、扫雷、精准点击、跑酷、坐标归位、星港、3D 射击、2048），
    「添加网址…」可加任意网页游戏并持久保存。
- **🟢 后台自动玩**（控制区的「开始轮换」）：真正零占用的自动挂机路径。
  点一次后，后端用 `autoplay.py auto --v2-only` 在 ego-browser 独立浏览器进程里**持续轮转网页游戏**
  （灭灯/扫雷/精准点击/跑酷/坐标/星港），一回合结束后自动开下一回合，
  直到点「停止轮换」。全程不占用键鼠、不弹前台、不截用户桌面；也不需要视觉模型。
  这是默认推荐路径——应用启动即选中「游戏网页」标签。
- **🟣 Minecraft 后台玩**（控制区蓝色 banner 的「开始 MC 后台玩」）：把此前需要手工敲命令的整条
  MC 后台链路做进软件，一键启动、自动续跑、一键停止：
  - 自动确保本地 `server-26.1` 离线服务端在线（`online-mode=false`，已在线则复用；由软件启动的服在
    关窗退出时回收，外部自建服不受影响）；也可点「本地服：在线/未启动」单独启停。
  - 图像规划模式兼容原有攻略刷新和输入转发。观察与直控每次运行一段。千问通关任务可以在步数用完后手动续跑。
  - 游戏画面来自机器人视角。三种后台模式均不使用系统键鼠、不启动客户端窗口。
  - 每轮统计保存在 `~/.dsh/team-game/app/mc-rounds.jsonl`，通关任务进度保存在 `~/.dsh/team-game/app/missions/`。
  - 需要带视觉的模型（Ollama 视觉模型或 MLX 模型）；运行时优先尝试离屏 3D，其次体素视图，最后才使用状态图。
  - 对应 API：`POST /api/play {"mode":"mc","steps":20,...}`、`POST /api/mc/server {"action":"start|stop"}`、
    `GET /api/mc/stats?limit=20`（累计统计 + 最近轮次明细）、
    `GET /api/mc/guides`（图像规划器状态）、
    `POST /api/mc/guides/refresh {"force":true}`（请求图像规划器刷新资料）；
    `/api/state` 新增 `mcLoop`、`mcStats`、`mcGuides`、`mcServer` 字段。
- **▶ 开始自动玩**：手动跑当前标签选中的一款（默认只观察截图 + 模型判读 + 写日志，不移动鼠标、不按键、
  不启动游戏）。勾选「允许接管键鼠」后才会真实操作，并在日志用黄色标出。本地游戏若未开窗口，
  默认禁止全屏回退以免截到用户桌面：会明确提示「请先启动游戏或切到游戏网页标签」，且一步未执行时
  以退出码 2 结束、状态如实显示失败（不会误报绿色「上次成功」）——需要后台自动玩请用上面的绿色按钮。
- **停止**：运行中/回合间隙点停止都会把状态置为中性「已停止」，不再把主动停止误报成红色「上次失败」；
  停止会连带结束正在跑的任务子进程，关窗退出时也会清理任务进程组（不留孤儿）。
- **运行方式**（本地游戏分区、行动区下方第二行，网页分区隐藏）：下拉两项，内部值与显示文本固定为：
  - `原链路（可观察/可授权接管）` → `--controller input`（默认），勾选「允许接管键鼠」才追加
    `--allow-control --launch --wait 12`；
  - `Minecraft 免占用（零键鼠/零桌面）` → `--controller mineflayer --mc-host <host> --mc-port <port>`，
    出现 `MC 服地址` / `端口` 输入框（默认 `127.0.0.1` / `25565`），并自动禁用「允许接管键鼠」。
- **步数**：`/api/steps` 为单一数据源（只接受 1-100 的整数，`7.9` / `true` / 空 / 缺字段都会被拒，
  校验失败不改状态与 `mode` / `autoLoop`）；未手动设过时选游戏会回填该游戏默认步数，
  手动改过之后选游戏不再静默覆盖，不会被轮询覆盖。

## 两条内部链路

| 对象 | 链路 | 是否用所选模型 |
|---|---|---|
| 本地游戏（NTE / Minecraft / 手动添加 / Steam） | `desktop_play.py`：截图 → 所选模型决策 → （授权后）cliclick 执行 | 是 |
| 网页游戏 | `autoplay.py`：本地策略 / 通用模型 / Hybrid | 在线及自定义页面需要网页模型 |

网页游戏走浏览器内部事件，不占用物理鼠标键盘；本地游戏默认链路需要视觉模型 + 系统级键鼠，
Minecraft 额外提供零物理键鼠、零桌面占用的协议链路。

## 免占用键鼠 / 免占用桌面（Minecraft 专用）

`desktop_play.py --controller` 决定链路，**只覆盖 Minecraft 这类协议型对象**；
这不是“通用后台键鼠方案”，其它本地游戏仍走原链路。

| 模式 | 视觉输入 | 动作输出 | 桌面占用 |
|---|---|---|---|
| `--controller input`（默认） | `screencapture -l <windowId>` 抓目标窗口，经 ctypes + CoreGraphics 枚举窗口；窗口抓帧失败**默认不回退**，该步记 `frameError` 并跳过；只有显式 `--allow-fullscreen-fallback` 才可能全屏截图。截图用 `sips -Z 1280` 等比缩放，按实际宽高分别换算 x/y 坐标 | observe 只判读；显式 `--allow-control` 后 cliclick | 不 open、不激活、不切前台；显式回退全屏时**可能截到前台用户桌面**（日志会醒目告警） |
| `--controller mineflayer` | prismarine-viewer + 无头 Chrome 离屏渲染 bot 第一人称视角；不可用时按顺序尝试第一人称体素简图、状态图 | Mineflayer 协议命令（bot.setControlState / look / jump），绝不调用 cliclick | **零占用**：不截图、不启动/激活客户端、不显示浏览器窗口、不碰用户桌面 |

GUI 接入（本地游戏分区的「运行方式」选 `Minecraft 免占用（零键鼠/零桌面）`）：

- 开始前先跑 `python3 mc_controller.py probe`（`available()` 的 JSON，查 node + mineflayer，
  `offscreenReady` 表示渲染依赖是否齐全，游戏版本是否兼容需在连接后判定）；缺依赖弹窗给出
  `npm install mineflayer` 命令并中止。只支持 `kind:minecraft` 的游戏对象，端口须为 1-65535；
  MC 服地址只接受字母、数字、点、连字符、冒号（IPv6），含空格/引号/斜杠会被拒绝。
- 该模式强制关闭并禁用「允许接管键鼠」，不追加 `--allow-control` / `--launch` / `--wait`，
  不调用 `iconify()`；日志写 `[安全] 免占用模式：不截屏、不动键鼠、不启动客户端、不占桌面`，
  实际使用的渲染方式以每步的 `viewMode` 为准。

关键约束：

- `--controller mineflayer` 即使传了 `--allow-control` / `--launch` 也会被忽略并打印 `[safe]` 提示；
  不调用 `execute()`、`cliclick`、`localgames.launch()`、`capture_window()`、`screencapture`。
- 该模式不依赖可见/前台的 Minecraft 客户端窗口；它连接的是 `localhost:25565` 上的原版 MC 服务器。
- `offscreen` 使用独立无头 Chrome 渲染机器人的第一人称 3D 画面，同一轮复用浏览器。该视图不包含完整客户端 HUD。
- `voxel` 使用已加载方块和机器人视角生成第一人称体素简图，不含原生材质、实体或 HUD。当前 26.1 走这个路径。
- `schematic` 是带方向图例的状态图。离屏或体素渲染失败时记录 `viewReason`。世界采样无效时停止，不截取用户桌面。
- `steps.jsonl` 每行新增 `windowId`（input 模式可为具体值，mineflayer 固定 null）；
  mineflayer 行额外含 `controller:"mineflayer"`、`viewMode`、`viewReason`、`commands`；
  `SUMMARY` 额外含 `controller`、`commandsSent`、`viewModes`，原有字段全部保留。
- `--window-id INT` 只影响 input 链路，用于手动覆盖自动匹配；不激活窗口。

前置条件：

1. 本机运行一个原版 Java 版 Minecraft 服务器（默认 `127.0.0.1:25565`，可用 `--mc-host/--mc-port/--mc-username` 覆盖）。
   应用可复用本地服，或从已配置的 `~/.dsh/team-game/minecraft/server-26.1/server.jar` 启动。仓库和应用包均不附带游戏服务端。
2. 在 `~/.dsh/team-game/minecraft/mineflayer-bridge/` 使用 Node.js 22 和 `npm install mineflayer`。体素视图无需 Chrome。
3. 如需离屏 3D，在该目录运行 `npm install --ignore-scripts prismarine-viewer@1.33.0 puppeteer-core@26.3.0`，并使用本机 Google Chrome。
   此渲染器不使用原生 canvas。仅当 viewer 支持该协议版本时启用，测试用的 1.21.4 在支持列表中，26.1 不在其中。
4. `desktop_play.py` 默认**不回退全屏截图**：无窗口 ID 或窗口抓帧失败时跳过该步并记 `frameError`；
   只有显式传 `--allow-fullscreen-fallback` 才可能调用全屏 `screencapture`（可能截到前台用户桌面，
   日志会醒目告警）；input 链路窗口抓帧还需要 macOS 屏幕录制权限。mineflayer 链路两者都不需要，
   且完全不调用 `capture()` / `capture_window()`。依赖缺失时 mineflayer 模式打印安装命令并以退出码 2 结束。

从当前目录运行 `python3 -S mc_controller.py probe` 检查依赖。完整测试命令见本文开头。

## 安全默认值

1. **不接管键鼠**：`desktop_play.py` 的本地窗口控制默认只观察，不调用 cliclick、不 `open` 游戏；
   必须显式 `--allow-control` 才真实操作，`--launch` 也只在接管模式下由界面传入。
2. **不启动全屏游戏**：未授权时不会拉起 Minecraft 之类的全屏程序，避免抢走当前桌面。
3. **不占物理输入**：网页游戏通过浏览器内部事件驱动，不会移动你的光标。
4. **不截用户桌面**：input 链路抓帧失败默认跳过该步；`--allow-fullscreen-fallback` 是唯一的全屏截图入口。
5. **命令不经 shell**：GUI 生成的子进程命令是 argv list（含空格的 id、IPv6 地址都作为独立参数传递），
   `_worker()` 对 list 使用 `shell=False`；只有高级窗口内部的硬编码 str 命令保留 `shell=True`，
   日志用 `shlex.join` 显示。
6. **日志有上限**：运行日志最多保留最近 2000 行，超出自动裁剪最早的行，避免长时间挂机无限增长。
7. **免占用链路 fail-fast**：Mineflayer bot 断线时 bridge 立即回 error，控制器不再空等到超时，
   本轮运行直接失败退出；离屏渲染的暂时性失败（服务未就绪/超时/内容为空）允许重试 3 次，
   环境性失败（缺少 Chrome、viewer 或渲染依赖）才永久禁用。

## 进程判断（防止多开 / 进程堆积）

1. **单实例锁** — `fcntl.flock` + PID 校验（`.app.lock`）；连续 `open` 只保留 1 个进程，第二实例激活已有窗口后退出，死 PID 残留锁自动恢复。
2. **命令互斥 + 孤儿清理** — 运行进程 PID + PGID 以 JSON 落盘（`.command-pgid`，兼容旧纯 int 格式），
   下次启动先确认 PID 仍属于该进程组、且命令行属于本项目脚本，才清理遗留进程组；PGID 被系统重用
   导致无法确认时跳过并写日志，绝不误杀无关进程。
3. **退出回收** — 关窗口时若仍有任务在跑，询问并终止进程组。

状态文件（`.app.lock`、`.service-state.json`、`.active-model.json`、`.local-games.json`、
`.webgames.json`、`runs/`）统一写 `~/.dsh/team-game/app/`，不写进 `.app` bundle。

## 已验证

- 自检 8/8：引擎、本地驱动、node、ego-browser、cliclick、:3000、:8899、:8909。
- 界面：模型下拉 5 项、本地游戏 2 张卡（NTE / Minecraft 26.4，真实图标）、网页游戏 7 张卡、
  模式切换与卡片选择正常、高级窗口可开、布局不再反复重建。
- 状态语义：本地游戏选纯文本模型时大卡翻黄并提示"不能看图"，不再误报"可以开始自动玩"；
  网页分区浏览器通道正常时仍显示"运行正常"（网页不依赖模型），子状态如实显示模型能力。
- 网页闭环：GUI 内跑 3D 射击 3 步 → 2 命中、退出码 0。
- 本地闭环（观察模式）：GUI 内跑 Minecraft 1 步 → `control:false`、无 cliclick 调用、窗口不最小化、退出码 0。
- 免占用单测：22 项（窗口抓帧命令/默认不回退/显式回退、等比缩放与 image_size、x/y 分轴倍率、
  无窗口跳过且零截屏、窗口匹配、全部动作映射、依赖缺失与 offscreenReady 提示、
  离屏失败走状态示意图、mineflayer 模式零截屏/零 cliclick/零 execute）。
- GUI 命令单测 7 项：argv list 构造、含空格 id/IPv6 作为独立参数、mineflayer 不含 `--allow-control`、
  MC 地址白名单校验、字符串命令兼容判断。
- 路径锚点：bundle 内跑自检仍能正确找到 5 个模型与 2 个本地游戏（数据写项目目录而非 bundle）。
- 静态服务多线程 + `-S` 启动，连续请求稳定 200。

## 边界

- 本地游戏能否真的被玩起来，取决于所选视觉模型的能力与游戏本身（联网 3D 游戏需要先完成登录/新手引导）。
  当前可验证的是"能判读画面并给出合法动作"，效果强弱属于模型能力问题。
- 自定义网页依赖网关 :3000 与 ego-browser；3D 射击不依赖模型服务。
- 自定义网址能否玩通，取决于站点是否为单页、按键/点击可操作（iframe、需登录的站点不支持）。
