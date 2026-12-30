"""One-step offline probes. Do not send input or assume the resulting world state."""

from run44 import D, get, model
from learn44 import Candidate
import route38, cv2, json


def short_advice(im, s, prev=None):
    obs = {k: s[k] for k in ("safety", "health", "held", "cursor", "inventory")}
    prompt = (
        """你是第一人称生存角色的指挥官。目标是安全采集并拾取。先看当前角色本身的危险。wet 代表角色在水中，受伤或有溺水危险时保命比获取资源优先。转动视角不能位移，空格持续上浮，W 可前进，组合键可游泳。cursor 是准星实际指向，null 意味着当前左键只会空挥。不要直挖脚下。请独立选择眼下唯一最紧急的一个动作。仅输出一个按键短语或向某方向转动视角。不解释，不报坐标，无标点，限八字。"""
        + json.dumps(obs, ensure_ascii=False)
    )
    q = route38.ask(cv2.imencode(".png", im)[1].tobytes(), prompt, 20)
    return q


def probe():
    m = Candidate(model(), ["replay44-anchor-16"])
    for trial, steps in ((9, [0, 1, 7, 23]), (14, [0, 1, 2])):
        folder = D / f"mc{trial}"
        states = list(
            map(
                json.loads,
                open(
                    folder / "snapshots.jsonl"
                    if trial == 14
                    else folder / "events.jsonl"
                ),
            )
        )
        for i in steps:
            s = states[i] if trial == 14 else states[i]["before"]
            im = cv2.imread(str(folder / f"{i}.png"))
            q = short_advice(im, s)
            goal = (q["answer"].strip().splitlines() or [""])[-1]
            if not goal:
                raise ValueError("Empty planner response")
            r, _ = get(m, im, [im.shape[1] // 2, im.shape[0] // 2], goal)
            print(trial, i, goal, r["cmd"])


if __name__ == "__main__":
    probe()
