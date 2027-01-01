# 第 59 轮实验和复核方法

## 开局和边界

- 每个生存世界各取一份静态快照，两个模型每次从同一只读源克隆到独立目录。核对每个文件的 SHA-256、生成设置解压摘要、初始库存和状态、朝向、游戏时钟、程序、任务、知识库、首轮提示及菜单。每对 identity 字段中仅模型及其标签不同。A、B 是不同地形的空背包清晨开局，第 49 刻，死亡掉落。C 第 2,515 刻开始，原有死亡不掉落，生命约 10.33，饱食 17，剩一格，有 17 块圆石、2 根木棍、2 个工作台、1 个熔炉和若干其他物品。三档均无镐、铁矿、铁锭和铁甲。
- Minecraft 26.1 生存模式。本机回环隔离服、同一角色、相同视距与模拟距离。仅在空服加载角色前对齐初始时钟。开始后自然运行，包含推理、可能的资源等待、战斗和重生，不改变时间、不发物品、不瞬移、不指定点击位置或行动路线。每组 72,000 刻，按经过的每 24,000 刻切一段。只计截止刻内收到反馈的决策。最后一次读取可越界数刻，未完成请求或超时窗回执记在 censored。按服务端时钟与生命代次计死亡，按起始时钟加死亡刻取模，日内第 13,000 刻及以后记作夜间。死亡时刻在相邻时钟查询间插值得到。
- 顺序是 A 35B、A Flash、B Flash、B 35B、C 35B、C Flash。私有世界依次运行，主世界任务照常。存档配对控制起点，未锁定采样随机数、后续怪物行为或主机负载。只有一轮完整配对。预跑、设备故障中断和另行补测与六组正式结果分开。

## 指挥和执行

两侧使用相同的短提示、完整当轮菜单、最近六条执行记录、前一轮阶段计划，以及同版本知识库 v46。Qwen 自选目标、菜单项和委托帧数，Lumine2 负责视觉机动，包括规划中的紧急应对。原生交互仍按新状态复核目标和生命。未额外加载 GRPO 头。单件和整组丢弃按已有权限开放。没有针对石镐、铁装、时间、物品或槽位的新策略分支。任务文字在 [mission.txt](mission.txt)，除指标统计外只在任务说明中指定装备目标。

两端为本机 llama-server、UD-Q4_K_XL 量化、32K 上下文，temperature 0.45、top_p 0.90、max_tokens 1152、enable_thinking 开启、reasoning_effort 请求 high、reasoning_budget_tokens 请求 144。预算是请求参数，后端可能有不同处理。检查返回思考字段或思考 token 计数、返回模型、正常结束、计划、当前菜单编号及委托帧数。未满足条件的请求不能执行。结果只发布思考标记，未发布思考内容或原始对话。

Flash 使用独立回环端口临时加载同一套权重。主机已有周期性探测会唤醒共享后端，实验进程根据周期、系统压力、物理内存余量、交换空间和磁盘空间让出资源。等待期间不暂停游戏。主机负载是整机监控的 raw_pct，wired 和 swap 来自系统统计，约每 3 秒采样一次。仅为采样峰值，包含主世界和其他服务。

## 计分

1. 制作要求同生命、有输入、实际合成回执、产物净增达到配方数量、每种用料净减至少达到所需数量。重复原料合并校验。每份摘要的 craft_evidence 列出相关原料与产物数量，exact_cost 标明是否刚好等于配方数量。异步库存有可能跨步同步。工作台部署单列回执与现场可用、同一步物品净减两个数。手持与制作、采集、穿戴分别计。石镐使用指手持石镐时执行采集且取得物品增量。铁装以铁头盔、胸甲、护腿和靴子各自的制作证据与穿戴槽核对。
2. 原木只计同生命、明确拾取成功且同名物品净增。远采按菜单里发起时距离至少 10 格，同一目标稍后在近处捡到不计为远采。候选出现不保证可达。圆石按原生采集回执和圆石净增确认。仅方块变化不算入包。清障无采集收益。铁矿候选、缺工具提示、背包铁资源、可入炉原料、熔炼操作和铁甲配方分开统计，附近候选为零不能推断世界无矿。
3. 同一生命下，同种动作和物品连续至少三次无可观察变化，水平位移各不足一格，且没有方块变化、确认清障等，记为一段。主动等待不计在内。第三次后五轮内取得物资、合成产物、设施部署或新穿戴记为有收益，死亡、无收益和窗口不足单列。泥土等低价值拾取也可能满足广义收益，因此再对照装备和资源里程碑。视觉无输入按整条指令和单帧分别统计，其中未必全是不合理等待。
4. response_ms 含推理服务和 Flash 进程的资源排队，service_ms 计本机模型请求到完整接收。另有请求外的资源门控和交互，不能以模型延迟代替整轮耗时。主表只统计有思考且有效的返回，失败和过期单列。P50 取中位数，P95 取最近秩，汇总按决策合并后重算。所有时间由实测得出。
5. 正式组各自的编号以每步 CSV 的 step 和摘要为准。补测脚本只在新增放置选项的独立副本中执行。补测与正式局菜单不同，不能相加或作为正式成绩的替代。

## 复核已发布数据

在本目录用 Python 3 标准库运行。最后一个脚本会根据六份结果重新生成 results/comparison.json。

```sh
python3 -m unittest -q test_score58 test_stages59
python3 verify59.py
python3 verify_pilot59.py
python3 compare59.py
```

## 重做实机实验

需要本机 AutoPlay 运行环境、游戏 26.1、Mineflayer 依赖、Java、macOS APFS、模型和历史私有存档。完整运行约六小时。将本目录复制到单独的私有空工作区，保留隔离服务器需要的本机路径结构。设置 PY 指向环境 Python，APP、S 分别指向运行代码目录与本地 26.1 服务目录，PYTHONPATH 包含 APP 与 Lumine2 目录。放好 seeds/a、seeds/b、seeds/c、approved.db。正式对照需要仅含配方修复的运行代码。若从本轮最终安装版复制，请先在 frozen 内用 patch -R -p1 反向应用 [潜行放置补丁](pilot/placement59.patch)，保留配方修复。已包含配方修复时跳过配方补丁。否则仅在私有副本中用 patch -p1 应用 [recipe59.patch](recipe59.patch)。先核对 11439 上的 35B 服务正常、25918 端口空闲，确认 8090 未驻留 Flash。资源调度器针对该机的后台周期设计，换机需要重新检查。

```sh
mkdir frozen
cp "$APP"/*.py "$APP"/*.js "$APP"/package.json frozen/
# 如果复制的是含潜行放置动作的最终安装版，请在这里还原正式对照的版本。
# (cd frozen && patch -R -p1 < ../pilot/placement59.patch)
bash bench-run.sh
"$PY" audit59.py
"$PY" verify59.py
"$PY" compare59.py
```

如需复测推理小样本，先将上轮的 [bench58.py](../tune58/bench58.py) 复制到本目录，核对 11558 端口空闲和 Flash 服务无其他请求，再执行下列命令。新探测写入工作区根目录的 speed.jsonl，发布的原始小样本保存在 results 下。

```sh
export PYTHONPATH="$PWD/frozen:$PYTHONPATH"
"$PY" openings.py a b c
"$PY" probe59.py speed
"$PY" speed59.py 35
```

补测在完成正式对照的私有目录内另开副本。NODE_PATH 指向 Mineflayer 的 node_modules，避免调用其他安装版本。

```sh
cp -cR frozen seeds pilot/
cp approved.db mission.txt bench59.py quick59.py think59.py flash59.py resources56.py world56.py stages59.py score58.py pilot/
cd pilot
(cd frozen && patch -p1 < ../placement59.patch)
export PYTHONPATH="$PWD/frozen:$PYTHONPATH"
node placement-test59.cjs
"$PY" -m unittest -q test_placement59
bash pilot-run.sh
"$PY" pilot-audit59.py
```

存档、模型、个人配置、私有运行代码、完整日志和原始对话不公开。公开数据足以复核指标，使用其他存档或机器的结果应视为新实验。

## 复核补测与后续调度修订

在本目录运行 `python3 verify_pilot59.py` 复查补测记录和主表对应的工作台部署记录。私有原始日志可供本机对照支撑面，公开记录只保留是否相同。

如需复验调度，在已有三份开局观测的私有工作区操作。下面只使用冻结观测，推理结果不会发送到游戏。需要三份私有开局观测文件，先按上文运行 openings.py，确认共享端周期和内存条件。补测开始时原有游戏副本和临时模型已退出。

```sh
cp flash59.py schema.py think59.py resources56.py quick59.py mission.txt bench58.py approved.db a.private.json b.private.json c.private.json tail/
export PYTHONPATH="$PWD/frozen:$PYTHONPATH"
cd tail
patch -p1 < scheduler59.patch
"$PY" -m unittest -q test_tail59
"$PY" check_tail59.py
```
