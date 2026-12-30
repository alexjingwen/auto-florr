from learn44 import Candidate
from run44 import D, model, get
import cv2
import json
import route38

m = model()
p = Candidate(m, ["replay44-22"])
for i in [0, 1, 2]:
    path = D / "mc14"
    s = list(map(json.loads, open(path / "snapshots.jsonl")))[i]
    im = cv2.imread(str(path / (str(i) + ".png")))
    obs = {k: s[k] for k in ("safety", "health", "held", "cursor", "inventory")}
    q = route38.ask(
        cv2.imencode(".png", im)[1].tobytes(),
        """你指挥第一人称生存角色。安全优先于采集，若生命下降，先看角色自身的危险来源，判断是否处于水中或窒息。wet 表示身体在水中，不能依靠转动视角获得位移。空格可以持续上浮，W 可前进，组合键可游泳。挖掘时不能直挖脚下。请独立选择眼下最紧急的一项行动。仅用按键名和操作方式给出一句简短指令，不输出解释和坐标。状态"""
        + json.dumps(obs, ensure_ascii=False),
        20,
    )
    r, _ = get(p, im, [im.shape[1] // 2, im.shape[0] // 2], q["answer"])
    print(i, q["answer"], r["cmd"])
