import json
import os
import subprocess
import sys
from pathlib import Path

import cv2
from learn44 import Candidate
from run44 import model

sys.argv = ["games", "--confirm"]
import threading
from concurrent.futures import ThreadPoolExecutor

import games as G


def main():
    G.RUN = Path(os.environ["T"]) / sys_arg
    G.RUN.mkdir()
    G.tags = names
    if os.getenv("SHORT"):
        G.goals.update(
            target="点击青色圆点得分",
            dock="按住青色飞船移向绿色圆圈",
            mine="点击一个未翻开的暗色方块",
            lights="按方向键移到亮灯处，按空格熄灯",
        )
    import hashlib

    import route38
    from plan46 import request
    from run44 import save

    feedback = os.getenv("FEEDBACK") == "1"
    if feedback and not os.getenv("ALL_FEEDBACK"):
        G.plans = [r for r in G.plans if r["game"] in G.goals]
    original = G.infer
    plans = {}

    def capture(i, start, word):
        import shutil

        n = capture.n
        capture.n += 1
        shutil.copyfile(G.RUN / "view.png", G.RUN / f"{n}.png")
        capture.info = word if feedback else None
        actions = original(i, start, word if not feedback else word["word"])
        with (G.RUN / "inputs.jsonl").open("a") as f:
            print(
                json.dumps(
                    {
                        "i": i,
                        "n": n,
                        "start": start,
                        "seed": G.plans[i]["seed"],
                        "actions": actions,
                    }
                ),
                file=f,
            )
        return actions

    capture.n = 0
    G.infer = capture
    for row in G.plans:
        row["seed"] += offset

    class Pair:
        def __init__(self):
            self.m = model()
            self.other = Candidate(self.m, names)
            from precision44 import Precision

            self.precise = Precision(self.m)

        def run(self, frame, goal):
            im = cv2.imread(str(G.RUN / "view.png"))
            h, w = im.shape[:2]
            k = (goal, hashlib.sha256(im.tobytes()).hexdigest())
            rule = (
                "你指挥游戏中的视觉动作模型。只写一条具体、简短的中文操作目标。先看当前图像，键盘请说明键名和按法，拖动请说明起点物体和目的物，按钮引用完整原文。没有同名目标时回答等待。不要提供坐标、行列或解释。当前任务为"
                + goal
            )
            if feedback:
                info = capture.info
                rule = (
                    "你指挥游戏角色，请把任务化成此刻唯一一个输入，不能把多个先后动作合在一起。键盘只说一个具体键的按法，鼠标只用一个动词和视觉目标原名，拖拽只写起点物体到终点物体。不要描述位置、行列、编号、坐标或后续步骤。等待时仅写等待。目标缺失时不要操作。若上次是空包或没进展，先根据实际输入检查任务，尝试换简洁明确的说法；必要的持续动作可以继续。最多十二字，不解释。当前任务："
                    + goal
                    + "。上一操作："
                    + json.dumps(info, ensure_ascii=False)
                )
                if os.getenv("CLARIFY"):
                    rule = (
                        "请给看图操作的模型一条可立即执行的游戏指令。若任务明确要求等待，回答等待。要求点名按钮时，只在看到完全一致的按钮时才点击，否则等待。对有目标的操作任务，距离远或还未对准代表需要先接近，不能误当成目标缺失。判断这一刻怎样获得下一步进展；先移动才能达到条件时，只给移动动作。一次一个输入，键盘用具体键名，鼠标用动词和可见目标名。若上次指令没有生效，看图重新决定表达方式。禁用坐标、编号、行列或解释。只输出一个简短的动作短语。任务："
                        + goal
                        + "。前一步实际结果："
                        + json.dumps(info, ensure_ascii=False)
                    )
                if os.getenv("OBSERVE"):
                    rule = (
                        "任务："
                        + goal
                        + "。上一操作实际反馈："
                        + json.dumps(info, ensure_ascii=False)
                        + "。仔细看当前画面，先确认当前选中对象或焦点所在物体是否已经满足互动条件，已对准时完成交互，避免重复移动错过目标。任务明确要求等待则回答等待。第一行仅写当前焦点的可见状态，不超过十二字。第二行仅写给执行模型的单个中文动作短语，键盘说明具体键名，鼠标说明目标名。不要写坐标、行列、编号、解释或后续步骤。"
                    )
                k = (rule, k[1])
            reused = k in plans
            if not reused:
                small = cv2.resize(
                    im, (896, round(896 * h / w)), interpolation=cv2.INTER_AREA
                )
                png = cv2.imencode(".png", small)[1].tobytes()

                def decide(hint):
                    ans = route38.ask(
                        png,
                        (
                            rule + hint
                            if not hint
                            else "请给视觉游戏执行模型一句最简操作。任务："
                            + goal
                            + "。不要描述位置，直接引用目标类别或原文。"
                            + hint
                        ),
                        54 if os.getenv("OBSERVE") else 32,
                    )
                    if os.getenv("OBSERVE"):
                        ans["answer"] = (ans["answer"].splitlines() or [""])[-1].strip()
                    return ans

                plans[k] = request(decide, "")
            q = plans[k]
            save(
                G.RUN / "joint_plans.jsonl",
                {
                    "planner": route38.MODEL,
                    "source": goal,
                    "rule": rule,
                    "goal": q["answer"],
                    "reused": reused,
                    "seconds": q["seconds"],
                },
            )
            goal = q["answer"]
            return self.other.decode(
                *self.precise.features(im, cv2.imread(frame)), goal
            )

    with (
        ThreadPoolExecutor(1) as G.worker,
        (G.RUN / "trace.jsonl").open("x") as G.trace,
        (G.RUN / "events.jsonl").open("x") as G.events,
    ):
        G.policy = G.worker.submit(Pair).result()
        with G.ThreadingHTTPServer(("127.0.0.1", 0), G.Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cfg = {
                "engine": (Path(os.environ["APP"]) / "ego/adaptive.mjs").as_uri(),
                "frame": str(G.RUN / "view.png"),
                "url": "http://127.0.0.1:" + str(server.server_port) + G.token,
                "plans": G.plans,
                "tags": G.tags,
            }
            try:
                src = (
                    (G.CODE / "sequence.mjs")
                    .read_text()
                    .replace(
                        "AutoPlay-Action43", os.environ.get("TEST_SPACE", "AutoPlay-47")
                    )
                )
                if os.getenv("RASTER") == "1":
                    raster = Path(__file__).with_name("raster48.mjs").read_text()
                    src = src.replace(
                        "const state=()", raster + "\nconst state=()"
                    ).replace("await p.screenshot({path:cfg.frame})", "await raster()")
                if feedback:
                    src = (
                        src.replace(
                            "let start=origin,after=before;",
                            "let start=origin,after=before,prev=null;",
                        )
                        .replace(
                            "i,start,word:before.word",
                            'i,start,word:{word:before.word??"",previous:prev}',
                        )
                        .replace(
                            "steps.push(result);",
                            "prev={result,pressed:cmd?.keys[0]??[],moved:!!(cmd?.dx||cmd?.dy)};steps.push(result);",
                        )
                    )
                horizon = int(os.getenv("HORIZON", "2"))
                if not 1 <= horizon <= 8:
                    raise ValueError("invalid trial length")
                src = src.replace("j<(r.wait?1:2)", "j<(r.wait?1:" + str(horizon) + ")")
                subprocess.run(
                    ["ego-browser", "nodejs"],
                    input="const cfg=" + json.dumps(cfg) + ";\n" + src,
                    text=True,
                    check=True,
                )
            finally:
                server.shutdown()


if __name__ == "__main__":
    sys_arg = os.getenv("TEST_NAME", "pair")
    names = os.getenv(
        "CANDIDATES", "replay44-46-16,replay44-47-j48,replay44-47-s48"
    ).split(",")
    offset = int(os.getenv("OFFSET", "471940"))
    main()
