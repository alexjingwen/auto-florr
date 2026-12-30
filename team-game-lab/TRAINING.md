# Lumine2 单帧动作数据

[训练清单与历轮实测对比](TRAINING_RESULTS.md)

## 空动作偏好训练

[奖励组合搜索](reward_lab/SEARCH35.md)分别检验漏操作、其他错误词元与等待误动的成本。[53 种配置的实测对比](reward_lab/RESULTS35.md)包含跨游戏首包、多步菜单及不同初始化的复训结果。

[训练与复测脚本](reward_lab/README.md)按任务判据降低无意义空包的收益，同时保留目标缺失和等待。按钮权重为 60%。[本轮结果](reward_lab/REPORT.md)分开列出正确动作、空包、误操作和等待。候选未部署。

## 综合回归

训练优先补充按钮、相似文字、视觉定位和拒点数据。评测范围按[综合测试集](evaluation_lab/README.md)检查，覆盖键鼠组合、长按和松开、移动、战斗、采集、棋盘、紧急响应、断线和死亡恢复。按钮专测与全场景回归分别报告，空动作分为应该停手和应当出手两类。

测试数据单独保存在本机，不进入训练、早停或示范检索。标记为历史回归的内容可能与早期训练重合。缺少回执的场景单列为观察记录。见[本轮测试结果](evaluation_lab/REPORT.md)。

## 游戏样本采集

连续研究使用 [空闲调度器](server/training/autoresearch/ongoing/idle/README.md)。早期的六小时调度仅用于历史对照。见[环境导出、实验入口与 001 复跑](repro/README.md)。只在本机保留样本、模型输出、验证记录、权重和通知身份。

在服务器的 AutoPlay 源码目录运行。每轮使用本地游戏和独立的 Ego Lite 任务空间，结束后关闭该空间。不要把数据目录放在 Git 仓库中。

```sh
ROOT="$HOME/.dsh/team-game/training/$(date +%Y%m%d-%H%M%S)"
PY="$HOME/modelscope-env/bin/python"
"$PY" collect_games.py "$ROOT" --rounds 3 --steps 28
"$PY" probe_games.py "$ROOT" --limit 4
"$PY" play_samples.py "$ROOT" --steps 2
"$PY" export_games.py "$ROOT"
```

- `collect_games.py` 使用本地可见状态策略执行游戏。每局的 `episode.json` 记录操作、前后可见状态和耗时。每步配套 `N.png` 和 `N-after.png`。可以追加局数，追加后须重新导出。
- `probe_games.py` 在每款最早一局的有动作帧上运行本地 Lumine2 Instant 模式。`predictions.jsonl` 保存预测，动作未发送。该文件已存在时拒绝覆盖。此项用于诊断，不作独立测试集。
- `play_samples.py` 直接让本地 Lumine2 以 Adaptive Thinking 模式玩六款游戏。`live/每局/attempts.jsonl` 记录原始键鼠预测、适配器转换后的指令、实际发送标志和页面结果。发送成功不代表命中。两种模型记录都不自动进入训练集。
- `export_games.py` 依赖 Pillow 和上游 Lumine2 源码，支持 `--upstream` 指定路径。按游戏整局留出验证数据，固定坐标题仅用于训练，按输入画面像素去重。仅保留命中、停靠、成功关灯或接近亮灯、移至更安全的跑道，以及根据相邻已知零格能确定安全且成功翻开的扫雷步骤。

## 使用限制

`train.jsonl` 和 `valid.jsonl` 含 messages、images、game、episode、step。图片路径相对于数据根目录。系统提示采用上游 Instant 模板。训练时保留原有视觉模板与动作特殊词元，仅计算 assistant 动作的损失。按所选训练器适配图片字段，避免重复加入视觉占位符。

这是策略生成的单帧模仿数据。浏览器操作按意图转换为 6 段动作标签，未按 33 毫秒采样真人输入。点击统一标在最后一段，拖拽以飞船中心为光标起点，按住左键移动到港口，释放由执行端完成。方向键为一次短按。位移以原始视口的 CSS 像素计，缩放坐标时须保持执行端一致。验证集用于检查相同小游戏上的表现。它无法代表 Florr 重进、三维导航或长程协作能力。

## 离线量化与小样本 LoRA 对照

在服务器上新建实验目录，使用独立进程串行运行。脚本读取既有 batch01，模型只在内存中量化，保留视觉与嵌入层精度，语言模型块中的适配线性层用 4、6 或 8 位，输出头用 8 位。各模型使用同一输入分辨率上限 768×448，单张预热图不计时。它们是从本地 BF16 转换的混合精度配置。第三方量化权重需要另行评测。

```sh
APP="$HOME/.dsh/team-game/app"
PY="$HOME/modelscope-env/bin/python"
mkdir -p "$HOME/.dsh/team-game/training"
cd "$(mktemp -d "$HOME/.dsh/team-game/training/compare.XXXXXX")" || exit
for variant in 4-base 6-base 8-base 4-adapter 4-conservative 6-guided 4-pilot
do
    "$PY" "$APP/bench_lumine.py" "${variant%-*}" "${variant#*-}" || break
done
"$PY" "$APP/score_lumine.py"
```

adapter 和 conservative 使用已有的 training/lora1 权重，缺失时可跳过。pilot 使用固定种子从训练集抽取 40 帧，对冻结模型的输出头训练秩 8、缩放系数 1 的残差矩阵，6 轮后保存。该实验权重格式是 A、B 两个矩阵，推理计算为 head(x) + (x @ A) @ B。不能直接替换原模型。实验目录有 STOP 文件时，在下一次资源检查时中止。脚本的内存压力与交换空间阈值针对当前 Mac 设置，换机器需重新评估。

metrics.csv 的 match 指键盘按键集合匹配，或左键动作终点与示范相差不超过 20 像素，拖拽额外要求六段持续按住。exact 指完整动作匹配。direction 只统计方向偏差不超过 45 度的鼠标位移。keyboard.jsonl 单独评估已知必须按键的画面，比较合法按键的候选分数，不能拿来估计自由操作成功率。所有指标都是离线比较，示范之外的其他可行解可能被计为不匹配。

### Minecraft 低内存模式

服务器上存在 `~/.dsh/team-game/mc-4bit` 标记文件时，新开的并行 Minecraft 回合使用 `compact_act_server.py`。每个角色独占一个子进程，在内存中将语言模型块量化到 4 位，输出头为 8 位，不加载试训 LoRA。每轮结束释放进程。移除标记后下轮恢复默认精度。仅在内存压力正常、可用比例不低于 13%、交换空间已用不超过 18360 MiB 且磁盘可用不低于 45 GiB 时加载。阈值适用于本机，其他机器应先复核。

### 自主操作待复核样本

服务器把 Florr 实时挂机、内置网页并行任务和 Minecraft 探索中的部分模型空动作保存在 `~/.dsh/team-game/training/actor-review/`。有左键回执的网页和 Florr 样本也可进入复核队列。每个目录含 `actor.png`（模型输入）、`after.png`（后续完整观测）和 `sample.json`（目标、实际提示、模型原文、解析输入、回执和图像摘要）。Florr 的局部视野与后续全屏画面尺度可能不同。历史 `initial-traces.jsonl` 如存在，只用于排查，不包含完整画面。

`empty` 表示模型没有输出有效输入，合理等待也可能属于此类。`check_click_outcome` 表示需要根据后续状态验证点击结果。所有记录均标记为 `eligible_for_imitation=false`。不能把错误操作或未经核实的点击当作正确示范。后续训练应先核对阶段是否可执行、是否确有误操作、是否有同场景经验证的正确动作，再独立划分训练和留出数据。原始画面与轨迹只保存在本机，不随代码发布。

按输入图、游戏、角色和原始动作去重。最多保留 256 组候选，图像总量上限 96 MiB，剩余磁盘不足 45 GiB 时跳过。多个并发写入时容量检查为近似值。达到上限后停止采集，不自动覆盖已有样本。
