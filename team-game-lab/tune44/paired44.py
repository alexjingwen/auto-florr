from learn44 import Candidate
from run44 import D, model
import cv2
from pathlib import Path
import sys, json, os, subprocess

sys.argv = ["games", "--confirm"]
import games as G
from concurrent.futures import ThreadPoolExecutor
import threading


def main():
    G.RUN = D / sys_arg
    G.RUN.mkdir()
    G.tags = ["transfer43", *names]
    if os.getenv("PRECISE"):
        G.tags.append("precision44")
    for row in G.plans:
        row["seed"] += offset

    class Pair:
        def __init__(self):
            self.m = model()
            self.other = Candidate(self.m, names)
            if os.getenv("PRECISE"):
                from precision44 import Precision

                self.precise = Precision(self.m)

        def run(self, frame, goal):
            im = cv2.imread(str(G.RUN / "view.png"))
            f = self.m.vision.features(im, cv2.imread(frame))
            result = self.m.decode(*f, goal) | self.other.decode(*f, goal)
            if os.getenv("PRECISE"):
                f2 = self.precise.corrected(im, cv2.imread(frame), f)
                result["precision44"] = self.other.decode(*f2, goal)[names[0]]
            return result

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
                    .replace("AutoPlay-Action43", "AutoPlay-Transfer44")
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
    names = os.getenv("CANDIDATES", "robust44-22,joint44-22").split(",")
    offset = int(os.getenv("OFFSET", "15623"))
    main()
