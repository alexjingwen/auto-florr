"""只在相同画布上重放模型输出。按键回执由浏览器给出。"""

import argparse, json, os, secrets, subprocess, threading, time
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from paths34 import HERE, APP, SOURCE, guard
from judge import LAB, load_cases, decode, score


def get_cases():
    cases = load_cases(SOURCE / "scope33/snapshot/evaluation.jsonl")
    return [
        dict(id=k, scenario=r["detail"]["case"], digest=Path(r["frame"]).stem)
        for k, r in cases.items()
        if r["domain"] != "reference"
    ]


def commands(path, tags, uid):
    if not path.is_file():
        return {}
    with path.open() as f:
        rows = [json.loads(line) for line in f if line.endswith("\n")]
    mapping = {r["tag"]: decode(r["raw"]) for r in rows if r["id"] == uid}
    return {k: mapping[k] for k in tags if k in mapping}


def check(path, tags, cases):
    groups = defaultdict(Counter)
    n = 0
    if path.exists():
        for i, batch in enumerate(read_batches(path)):
            item = cases[i]
            if [r["tag"] for r in batch] != tags:
                raise ValueError("tag mismatch")
            for r in batch:
                if any(r[k] != v for k, v in item.items()):
                    raise ValueError("case mismatch")
                s = r["scenario"]
                label = "menu" if s["scene"].startswith("menu") else "native"
                label += (
                    "_act"
                    if s["expected"] or s["scene"] in ("scroll", "camera", "aim")
                    else "_wait"
                )
                groups[r["tag"] + "/" + label][score(r, "native")] += 1
            n += 1
    print(n, dict(groups), flush=True)
    return n


def read_batches(path):
    with path.open() as f:
        for l in f:
            yield json.loads(l)


def run(name, tags, check_only, cases=None):
    os.umask(0o077)
    if cases is None:
        cases = get_cases()
    log = HERE / (name + "-events.jsonl")
    start = check(log, tags, cases)
    if start == len(cases) or check_only:
        return
    token = secrets.token_hex(18)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path != "/arena.html":
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write((LAB / "arena.html").read_bytes())

        def do_POST(self):
            if self.path != "/" + token:
                return self.send_error(403)
            i = int(self.rfile.read(min(12, int(self.headers["content-length"]))))
            if not 0 <= i < len(cases):
                return self.send_error(400)
            for _ in range(120):
                guard()
                data = commands(HERE / (name + ".jsonl"), tags, cases[i]["id"])
                if len(data) == len(tags):
                    break
                time.sleep(1)
            else:
                return self.send_error(408)
            self.send_response(200)
            self.send_header("Content-type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cfg = dict(
            start=start,
            cases=cases,
            log=str(log),
            url=f"http://127.0.0.1:{server.server_port}",
            token=token,
            module=(APP / "ego/adaptive.mjs").as_uri(),
        )
        try:
            subprocess.run(
                [str(Path.home() / ".local/bin/ego-browser"), "nodejs"],
                input="const cfg="
                + json.dumps(cfg)
                + ";\n"
                + (HERE / "replay.mjs").read_text(),
                text=True,
                check=True,
            )
        finally:
            server.shutdown()
    if check(log, tags, cases) != len(cases):
        raise RuntimeError("partial replay")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("name")
    cli.add_argument(
        "--tags", nargs="+", default=["base", "control", "reward", "balanced"]
    )
    cli.add_argument("--check-only", action="store_true")
    args = cli.parse_args()
    assert args.name.isidentifier()
    run(**vars(args))
