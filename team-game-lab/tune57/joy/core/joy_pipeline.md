# JoyTwin 双模型流水线接口

每个任务、角色组合独占一个 `JoyPipeline`。Qwen 只提供目标与阶段，Lumine2 用新画面决定当前动作。规划进行时，角色仍可按现有目标行动。组件只依赖 Python 标准库，模型调用、采集、输入授权和实际操作由适配器实现。

## 接入

```python
from joy_pipeline import Action, Frame, JoyPipeline, Plan

def plan(view):
    goal, phase = qwen(view.frame.data, view.goal, view.reason)
    return Plan(goal, phase) if goal is not None else None

def decide(view):
    packet = lumine(view.frame.data, view.goal, view.frame.urgent)
    return None if packet is None else Action(packet, verify=True)

def apply(view, action):
    if view.cancelled() or not backend.still_current(view.frame):
        raise RuntimeError("stale input")
    return backend.send(action.payload, cancelled=view.cancelled)

def verify(view, action, receipt):
    return backend.check(view.frame.data, action.payload, receipt)

with JoyPipeline(task, role, standing_goal, plan=plan, decide=decide,
                 apply=apply, verify=verify, release=backend.release) as pipe:
    for snap in captures:
        pipe.tick(Frame(task, role, snap.seq, snap.life, snap.screen,
                        snap.data, at=snap.captured_at, urgent=snap.urgent))
```

示例中的模型和后端是适配器提供的同步函数。目标可以是字符串或字典。帧、图像、目标和回执必须是只读快照，后台规划会跨帧持有它们。轮换图像路径时给规划器独立字节快照，避免读到被覆盖的图。规划线程不能操作同步游戏后端。

| 入口 | 语义 |
| --- | --- |
| `tick(frame)` | 在调用线程串行完成决策、输入或复核，仅规划异步。适合 MC。一次只允许一个调用者。 |
| `submit(frame)` | 异步接收。单执行线程处理输入，等待槽仅容纳一帧，新帧覆盖待处理旧帧。 |
| `set_goal(goal, phase="")` | 替换常驻目标，版本递增，撤销旧规划与动作，松键并恢复接收。 |
| `wake(reason="requested")` | 淘汰在途规划和未采纳结果，请求按最新画面重规划。保留动作权限。 |
| `cancel()` | 撤销授权、清空待处理项并暂停。下一次 `set_goal` 才恢复。 |
| `close(timeout=2.)` | 永久关闭，撤销授权、请求松键并按共享时限等待线程退出。可重复调用。 |
| `stats()` | 返回计数及 `version`、`seq`、`queued`、`busy`、`planning`、`ready`、`verifying`、`closed`、`paused`、`release_failed`、`last_error`。未发生的事件计数用 `.get(key, 0)`。 |

同一实例的 `tick` 与 `submit` 互斥。二者返回值只表示接收结果。`applied` 统计正常返回的输入回调次数，实际游戏成果需单独核验。每次提交捕获该线程的 `contextvars`，规划与执行使用独立副本，松键使用对应动作上下文。新建采集线程也要显式传递角色上下文。

## 时序与撤销

- `Frame(task, role, seq, life, screen, data, at, urgent=False, version=None)` 采用本机单调秒。请将 `at` 设为采集开始时刻，默认值是构造时刻。序号从非负整数开始，跨生命也严格递增。时间不允许倒退或来自未来。数字生命号不允许回滚，字符串生命标识由采集端保证来源。界面标识是非空字符串。
- 目标版本从 0 开始。画面若已绑定特定目标，传入 `version=pipe.version` 做接收与执行双重校验。独立视觉快照可省略版本，使用决策开始时的目标。相同序号最多执行一次。不同帧上的合法持续动作可以重复。
- `View` 包含 `frame`、`goal`、`phase`、`version`、`reason` 和 `cancelled()`。同生命、界面、紧急状态的新帧只替换等待帧，在途动作可在时限内完成。生死、界面或紧急状态变化会撤销旧工作、松键并退回常驻目标。紧急期间暂停接纳规划，适配器可按画面直接调用快速决策。
- `plan` 可传 `None` 停用。规划结果仅在动作之间、没有待复核输入时接纳。默认规划间隔 10 秒，按新帧触发。默认规划时限 30 秒，从原始帧采集开始计算，已接纳的阶段同样过期。默认画面时限 1.5 秒。构造参数分别为 `plan_interval`、`plan_ttl`、`frame_ttl`。
- `decide` 返回 `None` 表示主动等待并松开先前按键。需要核验的动作设 `Action(payload, verify=True)`。缺少核验回调时拒绝这类动作。执行返回后先松键，再等待采集时间和序号都满足条件的新画面。正在输入时拍的画面不能用于确认。
- `verify(view, action, receipt)` 返回 `wait` 继续等，`continue` 从下一帧继续当前目标，`done` 或 `blocked` 则撤下已采纳阶段并唤醒规划。复核帧不会重复下发输入。默认 `verify_timeout=5.` 秒，超时后在下一张合格帧按阻塞处理。异步外部输入若仅在 `apply` 内暂存，必须以真正的后端回执为准，由适配器另行复核。
- `release(reason)` 必须幂等且有时限，失败应抛异常。松键失败会暂停管线并记录错误。异步模式空闲时按时限松键。同步模式由调用线程负责持续驱动，停止采集前调用 `cancel` 或 `close`。线程亲和的后端应在同一线程执行这些操作。
- 撤销是协作式的。实际发送前、分段输入间都要检查 `view.cancelled()` 和后端生命、界面、身份。阻塞中的系统调用无法被 Python 安全强制中止，所有回调均需自行设置超时。松键与输入串行，阻塞回调返回后才能执行松键。`close` 返回 `False` 表示尚未彻底停止或松键失败，调用方应保留后端、核查错误并再次检查关闭结果。同步松键本身的耗时由后端控制。

## 复现

在本目录运行以下命令。测试使用事件、线程屏障、模拟时钟和弱引用，不访问游戏或模型。

```sh
python3 -B -m unittest -v test_joy_pipeline
python3 -B test_joy_pipeline.py --stress
```

本机 Python 3.14.6 上单轮 21 项通过。20 轮共 420 项通过，每轮结束均无额外线程，耗时 5.472 秒，整个模拟进程峰值 RSS 为 24.22 MiB。单轮包含 8 个并发生产者提交同帧、阻塞执行中收到 5,000 张带 4 KiB 缓冲区的帧、双角色隔离、复核等待、过期规划、抢占、松键失败和中断关闭。模拟内存数据不包括真实模型、浏览器或游戏。
