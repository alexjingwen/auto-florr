# 本地按钮动作微调

仓库只包含脚本。训练权重、回放、特征和本机清单保留在本地。实验流程和局限见 REPORT.md。

环境沿用相邻 button_lab 的 Apple Silicon、MLX、mlx-vlm、OpenCV 与本地 Lumine2 安装。先完成 button_lab 的混合背景步骤，保留其 backgrounds.json、recent.json 及对应的已授权本机回放。训练进程顺序运行，每个进程只装载一个模型。需预留至少 95 GiB 磁盘余量。新实验使用干净目录，勿跨数据版本复用缓存。在本目录运行以下命令。

```sh
python make.py
python real_split.py
python extract.py
python all_actions.py
python extract.py --real
python all_actions.py --real
python evaluate.py
python stats.py
```

训练需要本机回放中另有至少 24 条可核验的真实按钮记录，建议再保留 10 条以上独立测试。真实回放目录会随使用改变，旧组回放数或顺序变化时请检查 evaluate.py 中缺失目标对照的索引。除相同图像哈希检查外，同一关卡的不同时间帧可能高度相似。回放由本机文件提供，结果不保证在其他机器上相同。所有训练及评测都不调用游戏操作接口。适配器输出到本目录，仅供离线研究。
