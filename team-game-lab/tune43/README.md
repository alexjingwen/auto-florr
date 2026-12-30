# 第 43 轮 · 通用动作训练复现

[完整实验清单和结果](../TRAINING_RESULTS.md)

## 训练目标

- 自回归组冻结 Lumine2 主干，语言层 4 位、原生输出层 8 位，在输出层加秩 32 的低秩增量。未限制解码词表。训练数据 1,116 条，其中 969 条操作、147 条等待。验证 175 条。权重按游戏操作、按键指令、菜单和真实面板分组。固定训练 24 轮。
- 每个真实单击示范尝试把一个词元替换成另一个词元，保持其他部分不变，按第 42 轮规则计算每个替代的代价。243 个有区域标注的训练单击中，5,549 个替代仍得满分，1,908 个替代被统计为按距离计分的偏离点击。只在已观察到的前缀下计算这项局部风险。保留示范交叉熵及 KL 正则，验证时重新从头自回归解码。单词元替换不能覆盖所有可能的动作。
- ce43 关闭额外惩罚。joint43 的漏动、操作风险、等待风险权重为 0.036、0.55、2。wait43 为 0.012、0.65、6。act43 为 0.095、1.3、1.2。这些是训练损失系数。点击区域内的奖励均为 +1，区域外根据到最近有效像素的距离扣分，误点其他已标注按钮计 −1.5。
- spatial43 和 careful43 用同一批数据，在 Lumine2 前两行固定前缀隐藏状态和任务文字特征上，联合训练操作类别和相对位移。连续位置损失使用第 42 轮区域损失。分别用 1、1 和 0.65、3 作为空包及等待误动成本，训练 32 轮，用开发集奖励选择检查点。此处的离线数据参与选型。
- vision43 和 cautious43 使用 Lumine2 视觉编码、已有 Link29 偏移头、光标模型和整词模型的候选特征。模型对所有位置与训练集中出现过的按键序列联合打分。图像预处理沿用既有文字候选提取，保留各通道分数，不按置信度拦截动作。训练集有 835 条历史记录与 193 条跨场景等待配对。点标注只能提供距离代理，具有按钮有效区域的示范才使用区域奖励。使用不同等待成本训练 40 轮。
- seq43、safe43 添加 231 个已记录拖拽的后半段训练视图，以及多个训练提示改写，合计 1,589 个训练项。transfer43 再对上下文进行随机失活，归一化相对距离特征，辅助学习手势类别的边缘概率。3 个版本各训练 40 轮。拖拽示范拆成先移动、再按住移动两条训练记录，测试时每步独立推理。没有定点操作、补点或游戏名称到按键的映射。实验动作头的按键种类受示范覆盖面影响，未替换生产模型。
- 视觉动作头与前两组使用的特征和训练数据均不同，包含已训练过相关游戏的视觉模块。性能差距不能单独归因于奖励。所有版本在当前游戏内通过同一个 gameInput 协议执行，模型不会收到游戏编号、正确落点、判定框、分数或正确按键。真实起点用于绘制可见光标和派发相对动作。

## 本机复现

使用已有 MLX 环境和本机授权的训练缓存。LAB 指向 team-game-lab，LUMINE_RUNS 指向采集根目录，WORK 是新建的独立输出目录。REWARD_LAB 包含第 34 轮训练脚本、manifest.json 和第 42 轮生成的 regions.json，LINK_LAB 包含视觉交互训练记录及视觉缓存。需要本机 Lumine2、Cursor、Link、Glyph32 等权重。公开仓库只提供代码与汇总结果。按顺序运行以避免多个主干同时驻留。

```bash
export REWARD_LAB="$LUMINE_RUNS/reward34"
export LINK_LAB="$LUMINE_RUNS/link29"
mkdir -p "$WORK"/{direct,visual,sequence,confirm}
cd "$WORK"
python "$LAB/tune43/train.py"
python "$LAB/tune43/eval43.py"
python "$LAB/tune43/packet43.py"
python "$LAB/tune43/games.py"
(cd direct && python "$LAB/tune43/games.py" --direct)
cd visual
python "$LAB/tune43/visual43.py" --extract
python "$LAB/tune43/visual43.py"
python "$LAB/tune43/games.py" --visual
cd ../sequence
ln -s ../visual/cache cache
python "$LAB/tune43/visual43.py" --sequence
python "$LAB/tune43/games.py" --sequence
cd ../confirm
ln -s ../visual/cache cache
python "$LAB/tune43/visual43.py" --confirm
python "$LAB/tune43/games.py" --confirm
cd ..
python "$LAB/tune43/report.py"
```

需要 ego-browser。浏览器测试共享 AutoPlay-Action43 测试空间，全套结束后按其指南单独结束该空间。浏览器日志以独占模式新建。前两组使用 175 个开发样本，浏览器第一组按 56 个任务比较 9 个版本，复测和确认各用 48 个任务。测试设置固定游戏乱数种子和光标起点，模拟页面与实机模型均在本地。画面校验允许可见状态完全相同且少于千分之一颜色通道差 1 级的渲染误差。后续回合按操作结果重新截图。星港早期有一组误把常驻提示当作结束信号，现已修复。旧记录另有 dock 子目录，汇总时须核对重测状态和首步判定，再替换该组。

history.py 从历史归档提取白名单指标。report.py 在当前实验工作目录核对分母、初始状态、回执和分数后写入 results。生成文件会更新仓库内对应的汇总表。若相邻目录没有 tune41/decoded.jsonl，当前实验仍可复核，历史重评行会缺失。
