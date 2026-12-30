"""Read back the observed reconnection, without issuing any live input."""

from live47 import T, TAG, save, route38, digest
from flower47 import policy
from run44 import draw_cursor, parse_action, is_idle
import json, cv2, numpy as np

root = T / "connection"
a, v = policy()
p = json.loads((T / "florr/start1.json").read_text())["end"]
rule = "你指挥游戏角色从普通掉线状态回到场内。画面为正在自动连接或已正常进入场内，均应先等待观察。普通断线有可操作的按钮时才给一句点击具体按钮的中文指令。人机验证不处理。只输出一个动作短语，不给坐标，不解释。"
for i in [0, 4, 8, 9, 16, 23]:
    f = root / f"{i}.png"
    im = cv2.imread(str(f))
    m = im.copy()
    draw_cursor(m, p)
    sm = cv2.resize(
        im, (896, round(896 * im.shape[0] / im.shape[1])), interpolation=cv2.INTER_AREA
    )
    q = route38.ask(cv2.imencode(".png", sm)[1].tobytes(), rule, 26)
    goal = q["answer"].strip()
    z = v.features(im, m)
    act = parse_action(a.decode(*z, goal)[TAG])
    np.savez(f.with_suffix(".npz"), off=z[0], conf=z[1], z=z[2])
    save(
        root / "events.jsonl",
        dict(
            i=i,
            sha=digest(f),
            start=p,
            planner=route38.MODEL,
            instruction=rule,
            goal=goal,
            plan_s=q["seconds"],
            action=act,
            idle=is_idle(act),
            model=TAG,
            source="replay",
        ),
    )
    print(i, goal, is_idle(act), flush=True)
