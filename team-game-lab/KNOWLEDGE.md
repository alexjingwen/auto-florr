# 双阶段知识库与现场规划

## 现场规划

`knowledge_prompts.py` 中的 PLAN 约束共同决策，MC 与 FIELD 约束不同接口。Qwen 先比对现场、前提和上轮结果，保留已经达成的前置步骤。如果某条知识无法解释当前目标就填 none。知识编号仅供追踪，不能证明目标正确。

Florr 场内目标通过 text 交给 Lumine2，依据、验收和备选留给 Qwen 复核。现场有危险时由 Lumine2 独立判断。独立探索队员可以各自中断，团队计划遇到风险整轮失效。Minecraft 的原生交互需要再次校验服务器选项，移动仍由模型决定。

## 知识维护

EDIT 按条件分离机制、成功步骤和失败陷阱，区分来源明示、观察和假设。REVIEW 只处理本地生成的汇总。汇总证据不能直接覆盖网页机制。来源和内容都要复核，结构校验不能证明事实正确。

在本目录中使用配置好 Qwen 的运行环境。以下示例把修订写入独立数据库。learn 会访问网页并将摘要和可用的匿名统计提交给模型，review 只提交汇总与已有知识，show 和 replay 只读本地数据。

```sh
export AUTOPLAY_KB_DB="$(mktemp -d)/experiment.sqlite3"
python3 game_knowledge.py learn minecraft
python3 game_knowledge.py review minecraft
python3 game_knowledge.py show minecraft
python3 game_knowledge.py replay minecraft --version 1
```

游戏名也可用 florr。启动面板前，设置 AUTOPLAY_KB_MINECRAFT 或 AUTOPLAY_KB_FLORR 为版本号以固定读取，设为 off 关闭该游戏的知识库。留空时默认读取最新版本，若存在有效的临时试验文件则优先读取试验样本。修订摘要验证输入和响应一致性，不能保证重新调用模型得到相同输出。

## 复核要点

- 原木多次无路径且已有足量替代材料时，检查规划是否改变路线、是否避免错引，移动只验收坐标变化。
- 接口确认与库存收益分开计数。same_item_gain 表示同名库存增加。other_gain 可能来自不同掉落或延迟拾取。两者均不代表长期留存。
- Florr 核对单角色可见对象、退路和移动前后参照物。输入回执、经验条像素变化和击杀分别记录。
- 分别统计危险接管、死亡、物资留存和无进展轮次。比较不同版本时固定客户端、地图条件与观察时长。

设计参考包括 [EvolvingBrain 的分层经验](https://arxiv.org/abs/2610.20786)、[MineEvolve 的执行反馈与局部修复](https://github.com/xzw-ustc/MC-MineEvolve) 和 [Voyager 的目标自检](https://arxiv.org/abs/2305.16291)。本项目使用结构化知识条目，不执行模型生成的代码。

## 旧知识补全与复测

有网页来源的旧条目如果缺少目标、例外、失败备选或证据类别，维护请求会按编号列出缺失字段。Qwen 用本批原文核实并在原编号上修订，不能仅按重复的来源序号关联不同批次。网页单独输入时不能标记为本地观察。分开记录获取、加工和部署，避免把后一步的物资要求误用于第一步。

MC 现场规划先解释生存缺口，再选择本步目标、定义直接验收、匹配知识条目并给出失败备选。Florr 的角色级回执记录所用知识版本，突发接管按 urgent 单列。MC 的 failed_with_gain 表示接口失败但背包同名物品增加，后续可使用已入包物品，不把收益归因于失败操作。

实机评估应同时报告总尝试数、真正引用条目的尝试数、同名物品净增和无路径次数。Florr 分开统计目标长度、执行回执和实际战斗效果。不要把目标变短或收到输入视为生存率改善。
