# AutoPlay 进度记录与实验回看

`state.json` 保存单个角色在一次任务中的已观测进展。它不包含游戏世界文件，不能据此恢复方块或玩家。Qwen 在规划时获得一段精简的历史证据，Lumine2 继续依据当前画面行动。记录器不调用输入接口。

## 进度如何更新

- 实时 MC 执行器按游戏、世界、角色和任务隔离。受管理的本地世界用存档目录身份识别。独立服可以提供稳定的 `AUTOPLAY_MC_WORLD_ID`，未知来源默认只在当前父进程及端口内续接。
- `observation` 记录最近一轮完成后的生命、饥饿、重生代次、手持、穿戴和合并同名库存。`changes` 最多保留六次真实变化。仅当成功回执与同名库存增加或新穿戴吻合，才把物品记入 `milestones`，最多保留 24 项。一次历史入包不代表现在还持有。
- `pending` 存上次意图，`failures` 存最近四条失败，`repetitions` 记录重复动作中未发现实效的次数。发生重生、库存或装备不一致、超过一天时，模型不会沿用旧意图。历史变化和经回执核实的物品只用作参考。当前场景、库存、装备和动作菜单优先。
- 实时执行器在内存中逐步更新，磁盘写入间隔至少三秒，正常退出再写一次。先写同目录临时文件，再原子替换。恢复时检查标识和格式，主文件损坏则尝试同一作用域的 `state.previous.json`。普通执行器可用 `AUTOPLAY_PROGRESS=0` 关闭。原有 3900 token 上限不变，超长时先移除进度摘要。
- 实验发布器按完整的逐轮记录写入实验目录的 `state.json`。轮次还没有完整回执时，最新决策记录可能晚于画面或服务器时钟。对照组使用固定版本，旁路记录不会修改当次模型的输入。界面以“本轮仅记录”标示。

## 使用

`game_progress.py` 和 `mc_experiments.py` 只使用 Python 标准库。查看器适用于带有 `turn.jsonl`、`start.json` 及可选 `vision.jsonl`、`clock.jsonl`、`risk.jsonl`、`boundary.json`、`done.json` 的实验目录。登记文件放在 Web 根目录之外，示例路径需要对应本机的实验。

```json
[
  {"id":"example","title":"自然昼夜","path":"/path/to/runs/example","render":"/path/to/active/renderer/v.png"}
]
```

`render` 仅供当前实验最近一次渲染，可省略。它不补作历史画面。历史截图必须能在视觉记录中找到对应的内容摘要，通过 PNG 和 SHA-256 校验后才能显示。每个实验使用不同的 id，历史记录禁止混用同一份渲染目录。

```bash
python3 mc_experiments.py registry.json --output /path/to/AutoPlay/web/mc-runs --follow
```

省略 `--follow` 可只发布一次。持续模式每五秒增量读取，所有登记实验结束后退出。将 `web/` 下的两个静态文件安装在 AutoPlay 的 Web 目录。应用显示“最新实验”后，可在 Minecraft 页面进入，也可用本地服务的 `/#mc-latest` 或 `/#mc-latest/example` 定位。进度、物品和画面只供本机查看。不要将生成的目录上传到公共站点。

`autoplay.patch` 记录本轮本地 AutoPlay 的接入点，包含常规 Qwen、紧凑策略和界面入口。它依赖本轮工作区中的 MC 执行器和界面版本。旧版仓库根目录的执行器与此版本不同，应用前需要核对上下文。实验控制器可通过 `game_progress.experiment(run_dir, start_config)` 加载记录，再用 `context(live_observation)` 获取当前可用的摘要。每个文件只由一个流程写入。

## 验证范围

在与第 60 轮兼容的运行时中，运行以下测试。

```bash
python3 -m unittest test_game_progress test_mc_active test_mc_progress test_game_context test_team_plan test_team_vision test_progress_samples
```

本机 43 项通过，包括连续两次模拟启动、角色隔离、文件损坏、重生、未写完的日志行、旧截图边界和提示长度回退。实际 AutoPlay 页面验证了默认定位、跨组切换、进度刷新时保持回看轮次及 JSON 内容，相关查看操作没有发出 POST 请求。

对和平副本的第 11 轮记录做了一次本地 Qwen4 35B 思考模式读取测试。模型正确指出已核实的石镐，并将铁甲穿戴列为待核实项。耗时 16.783 秒，没有发送游戏输入。这一次测试只验证了信息能传到模型，尚不能说明存活率或采集效率变化。

原始日志、实验登记表、存档、截图、个人路径和运行中的进度文件均留在本地。
