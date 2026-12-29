# Lumine2 空动作偏好训练

训练目标是减少有动作依据时的空包，同时保留等待与拒点。只训练量化 Lumine2 的输出投影 LoRA，模型输入为图片和文字。代码不写线上配置。[实验结果](REPORT.md)

## 奖励组合搜索

后续实验在同一份训练清单上比较 53 种配置。详见[搜索和复现步骤](SEARCH35.md)与[实测结果](RESULTS35.md)。

## 训练目标

- 每个可执行样本有通过规则核验的动作或明确指令标签。按动作协议解析，鼠标位移、滚轮和六个按键切片都为零才算空包。有效点击不要求同时位移。缺少可靠标签的观测不计分。
- 完全匹配示范得 +1。应操作却输出空包得 −1。其余不匹配的动作得 −1.5，格式错误得 −2。等待、松键或目标缺失时，正确的空包得 +1。这个精确匹配标准只适用于已知示范。其他可行解可能被判错。
- 使用离线偏好损失。正确动作与候选空包共享相同前缀，仅在首个不同词元比较。正确等待时在位移、滚轮和六个按键位置分别压低最强竞争词元。正确与错误的收益差为偏好损失加权，同时保留全序列交叉熵与 KL 正则。协议分隔符保持冻结。训练没有对所有可能的错误动作进行在线探索，格式错误的得分只用于诊断。
- 原生按钮历史标签和部分游戏键名前的空格不同，按原词元保留并同时训练两类列。视觉与语言主干冻结。训练重用相同帧、文本和标签的已有隐藏特征，新增样本用同一 Instant 模板生成。重建数据时应清空实验目录或使用独立副本，防止混用旧特征。

## 复现

需要 Apple Silicon、MLX、mlx-vlm、OpenCV、ego-browser、本机 Lumine2 和历史实验目录。在此目录运行前，把环境变量 `LUMINE_RUNS` 指向含 native28、scale28、link32 和 scope33 的本机数据根目录。脚本与项目中的 native_buttons、evaluation_lab 共用代码。采样清单中的绝对路径须在这台机器上可读。图像、日志、权重均留本地。资源检查会读取本机内存压力、交换空间和磁盘余量。实验目录放入 STOP 文件可请求中止。

```sh
python samples34.py
python extract34.py
python train34.py --cached-only --epochs 12
python train34.py --epochs 22
python train34.py --balanced --epochs 26
python predict34.py test --tags base control reward balanced
python replay34.py test
python audit34.py > summary.json
python judge.py test.jsonl --evaluation "$LUMINE_RUNS/scope33/snapshot/evaluation.jsonl" --baseline --details > results.json
python -m unittest test_reward test_gradient
```

每次重训使用新目录或新的预测名称。模型解码按同一组图片和文字共享冻结前缀，分歧时复制缓存。测试归档中的图像摘要只供隔离和评分，不参与损失、选轮次或推理提示。浏览器回放核验画布摘要，逐组重置指针和事件，再通过 gameInput 执行。浏览器试场不连接玩家游戏。按浏览器技能说明，在回放结束后另开一轮释放任务空间。audit34 使用真实回执和历史动作相似性。judge 的离线模拟以每片 33 毫秒估算，持续时间接近阈值时应以浏览器实测为准。
