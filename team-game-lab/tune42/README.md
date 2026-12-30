# 第 42 轮 · 按按钮有效区域训练和评分

## 奖励

有效区域包含所有可点击像素。已确认的单击在区域内一律 +1，贴边和正中同分。点在空白处时，令 d 为到有效区域最近像素的欧氏距离，s 为按钮短边的一半，得分为 `-1.5 × d / (d + s)`。距离越大，惩罚越重。点到另一个已标注的按钮直接记 −1.5。

应点击时空动作 −1，目标不存在时正确等待 +1。误操作 −1.5，协议非法 −2。离线评分检查实际按键切片，移动、按住拖拽、多次点击、混合按键都不能冒充单击。无区域标注的样本保留原评分规则。是否空动作从实际输入判定，避免把恰好得 −1 的偏离点击算作等待。

局部视觉模型以连续落点到目标框的距离训练。框内损失和梯度都为零，框外按 1 减去距离奖励训练。模型只看图像，评分标签不传入提示词或执行器。只有掌握其他按钮标注的整图评分才单独判定误点邻钮。通用动作输出层保留原训练目标，本轮更新的是局部定位权重和带标注的动作评测。

## 结果

校验了四批训练场记录和三批独立布局记录，共 10,890 条。由训练场布局重建的命中与页面计分一致。第三版使用 1,100 张四种布局的截图和 112 张 Florr 历史训练图，共 18,813 个局部视图。Florr 的框来自已有画面识别器，排除了与浏览器回放逐像素相同的图。训练 12 轮，按开发集命中数选择第 11 轮，同分时比较平均奖励。MLX 训练峰值约 1.55 GiB。

| 对照项 | 第 41 轮 | 最终版 |
|---|---:|---:|
| 三种布局开发集，330 张图各 12 个扰动 | 2678/3960 | 3159/3960 |
| 第四种布局 validation，378 张图各 12 个扰动 | 3284/4536 | 4407/4536 |
| 第四种布局 challenge，270 张图各 12 个扰动 | 2326/3240 | 3146/3240 |
| Florr 掉线与连接丢失，可信点击命中 | 37/37 | 37/37 |
| Florr 大厅，可信点击命中 | 8/8 | 8/8 |
| 目标缺失或文字不匹配，未发送动作 | 55/55 | 55/55 |

前 3 行只验证初始定位有误差时的局部修正，包含缩放及位置扰动。多次实验复用了评估集，不能用这些比例估计新游戏成功率。后三行在本机浏览器重放历史截图，两个模型共享画面、文字和随机光标起点，调用安装版的 trained_menu 和 gameInput。回放不含 Qwen 规划、在线验证和服务器重连。

首次只用三种布局训练时，challenge 降到 1627/3240。第二版加入独立的 cabinet 校准批次并降低学习率，validation 升到 4368/4536，但 Florr 断线只命中 13/37。这两版都未部署。第三版混入 Florr 的训练样本后恢复了原有命中率。

另将上轮通用动作日志按新规则重评。51 条有标注的验证单击中，原生模型的有效点击从 0 改判为 1，两个未启用的适配器分别从 10 改判为 15、从 6 改判为 13。这是评分修正，未重新生成动作。

## 复现

使用本机 MLX 环境，在独立工作目录中运行。LAB 指向 team-game-lab，PANELS 指向包含 batch1 至 batch4、calibration、validation、challenge 的本地采集目录，VISUAL 指向 florr.json 所在目录，CASES 包含上一轮的 cases.json 和 frames。DIR 指定实际应用资源目录。此轮用安装版生成 Florr 标签，其他版本的可见区域估计可能略有差异。旧权重、截图、动作记录和标签保留在本地。

```bash
export DIR=/Applications/AutoPlay.app/Contents/Resources
node "$LAB/tune42/labels.mjs" "$PANELS"/{batch1,batch2,batch3,batch4,challenge,calibration,validation} > labels.jsonl
python "$LAB/tune42/replay_labels.py" "$VISUAL/florr.json" "$CASES/frames"
python "$LAB/tune42/fit_region.py" "$PANELS" previous.safetensors --retain florr_train.json
python "$LAB/tune42/compare.py" "$CASES" previous.safetensors region.safetensors
```

compare.py 需要 ego-browser。按使用指南在完成回放后单独结束 AutoPlay-HitRegion42 测试空间。验证通过后，将候选权重放到原 tune41/local.safetensors 路径，新工作进程会读取。应用目录下的模型缓存不会在运行中自动刷新。

若已有第 34 轮的 manifest.json 和 native_buttons 对应的 full.json，可建立离线评分索引。以图像摘要关联样本，本次匹配 294 条单击示范。

```bash
python "$LAB/reward_lab/regions.py" "$LAB/reward_lab/manifest.json" labels.jsonl "$NATIVE/full.json" "$LAB/reward_lab/regions.json"
cd "$LAB/reward_lab"
python -B -m unittest -q test_hit_reward test_reward test_gradient test_sweep35
```
