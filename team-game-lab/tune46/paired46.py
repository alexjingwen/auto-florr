from learn44 import Candidate
from run44 import model
import cv2
from pathlib import Path
import sys, json, os, subprocess

sys.argv = ["games", "--confirm"]
import games as G
from concurrent.futures import ThreadPoolExecutor
import threading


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
    original = G.infer

    def capture(i, start, word):
        import shutil

        n = capture.n
        capture.n += 1
        shutil.copyfile(G.RUN / "view.png", G.RUN / f"{n}.png")
        actions = original(i, start, word)
        with (G.RUN / "inputs.jsonl").open("a") as f:
            print(
                json.dumps(
                    dict(
                        i=i, n=n, start=start, seed=G.plans[i]["seed"], actions=actions
                    )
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
            cfg = dict(
                engine=(Path(os.environ["APP"]) / "ego/adaptive.mjs").as_uri(),
                frame=str(G.RUN / "view.png"),
                url="http://127.0.0.1:" + str(server.server_port) + G.token,
                plans=G.plans,
                tags=G.tags,
            )
            try:
                src = (
                    (G.CODE / "sequence.mjs")
                    .read_text()
                    .replace("AutoPlay-Action43", "AutoPlay-46")
                )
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
    names = os.getenv("CANDIDATES", "replay44-anchor-16").split(",")
    offset = int(os.getenv("OFFSET", "15623"))
    main()
