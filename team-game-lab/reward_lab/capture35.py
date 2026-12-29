"""只生成给模型的输入。开发与测试在源任务、种子和图片上分别核对。"""

import json, threading, subprocess, hashlib, os, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from paths34 import HERE, SOURCE, guard
from fresh35 import cases, check, LAB


def capture():
    os.umask(0o077)
    guard()
    check()
    dest = HERE / "round35"
    dest.mkdir(exist_ok=True)
    records = {s: cases(s) for s in ("dev", "test")}
    needed = [
        {k: r[k] for k in ("scene", "title", "seed", "icon")}
        for rows in records.values()
        for r in rows
        if not (dest / (str(r["seed"]) + ".png")).exists()
    ]
    if needed:

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/arena.html":
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write((LAB / "arena.html").read_bytes())

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cfg = dict(
                url=f"http://127.0.0.1:{server.server_port}/arena.html",
                scenes=needed,
                dir=str(dest),
            )
            try:
                subprocess.run(
                    [str(HERE.home() / ".local/bin/ego-browser"), "nodejs"],
                    input="const cfg="
                    + json.dumps(cfg)
                    + ";\n"
                    + (HERE / "capture35.mjs").read_text(),
                    text=True,
                    check=True,
                )
            finally:
                server.shutdown()
    with zipfile.ZipFile(SOURCE / "scope33/snapshot/evaluation.zip") as archive:
        block = {
            HERE.joinpath(n).stem for n in archive.namelist() if n.endswith(".png")
        }
    block.update(r["sha256"] for r in json.loads((HERE / "manifest.json").read_text()))
    for split, rows in records.items():
        out = []
        for r in rows:
            frame = dest / (str(r["seed"]) + ".png")
            sha = hashlib.sha256(frame.read_bytes()).hexdigest()
            if sha in block:
                raise ValueError("overlap")
            block.add(sha)
            out.append(dict(id=split + "-" + str(r["seed"]), scenario=r, digest=sha))
        path = dest / (split + ".json")
        text = json.dumps(out, ensure_ascii=False)
        if path.exists() and path.read_text() != text:
            raise ValueError("changed split")
        path.write_text(text)


if __name__ == "__main__":
    capture()
