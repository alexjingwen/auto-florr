"""独立菜单多步实测。python track35.py base --steps 6 --pairs 6"""

import argparse
import base64
import hashlib
import io
import json
import os
import secrets
import subprocess
import threading
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fresh35 import LAB, cases
from judge import HEIGHT, WIDTH, decode, score
from paths34 import APP, HERE

SOURCE = HERE / "round35"
FIRST = ["确定", "确认", "重连", "连接", "重试", "取消"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def select(pairs):
    menus = [r for r in cases("test") if r["scene"] in ("menu", "menu_absent")]
    words = FIRST + sorted({r["icon"] for r in menus} - set(FIRST))
    frozen = {r["id"]: r for r in json.loads((SOURCE / "test.json").read_text())}
    result = []
    for word in words[:pairs]:
        for scene in ("menu", "menu_absent"):
            (row,) = [r for r in menus if r["icon"] == word and r["scene"] == scene]
            item = frozen["test-" + str(row["seed"])]
            if (
                item["scenario"] != row
                or sha(original(item).read_bytes()) != item["digest"]
            ):
                raise ValueError("菜单首帧或任务已变更")
            result.append(item)
    return result


def original(item):
    return SOURCE / (str(item["scenario"]["seed"]) + ".png")


def arena():
    # 固定 seed，随机数使用次序与原版一致，绘制准星时才更新当前位置。
    html = (LAB / "arena.html").read_text()
    marker = " c.strokeStyle='#fff';c.lineWidth=3;"
    signature = "window.setup=({scene,seed,title,icon})=>"
    if html.count(marker) != 1 or html.count(signature) != 1:
        raise ValueError("试场绘图函数已变更")
    return (
        html.replace(signature, "window.setup=({scene,seed,title,icon,next})=>")
        .replace(
            marker,
            """
 window.redraw35=(next)=>window.setup({scene,seed,title,icon,next});
 if(next)p.splice(0,2,...next);
"""
            + marker,
        )
        .encode()
    )


def pixel_check(item, data):
    if sha(data) == item["digest"]:
        return {"changed": 0, "mean_abs": 0}
    from PIL import Image, ImageChops, ImageStat

    with Image.open(original(item)) as a, Image.open(io.BytesIO(data)) as b:
        if a.size != b.size or b.size != (WIDTH, HEIGHT):
            raise ValueError("首帧尺寸变化")
        diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
        r, g, blue = diff.split()
        changed = (
            WIDTH * HEIGHT
            - ImageChops.lighter(ImageChops.lighter(r, g), blue).histogram()[0]
        )
        mean = sum(ImageStat.Stat(diff).mean) / 3
        if changed > WIDTH * HEIGHT * 0.005 or mean > 0.25:
            raise ValueError(f"首帧像素差超限 {changed=} {mean=}")
        return {"changed": changed, "mean_abs": mean}


def summarize(rows):
    totals = Counter()
    for r in rows:
        expected = r["scenario"]["scene"] == "menu"
        group = "present" if expected else "absent"
        items = r["steps"]
        last = items[-1]
        totals[group] += 1
        totals["steps"] += len(items)
        totals[group + "_" + last["status"]] += 1
        if expected:
            totals["closer"] += any(x["closer"] for x in items)
            totals["entered"] += any(x["entered"] for x in items)
            totals["hit"] += last["hit"]
            totals["wrong_click"] += last["clicked"] and not last["hit"]
        else:
            totals["false_click"] += last["clicked"]
            totals["correct_wait"] += len(items) == 1 and last["status"] == "idle"
        totals["first_sha_diff"] += items[0]["rendered"] != r["digest"]
    return dict(totals)


def validate(r, item, tag, steps, model):
    if any(r[k] != v for k, v in item.items()) or (
        r["tag"],
        r["limit"],
        r["model"],
    ) != (tag, steps, model):
        raise ValueError("断点与本次任务不符")
    if not 1 <= len(r["steps"]) <= steps or r["steps"][0]["input"] != item["digest"]:
        raise ValueError("步数或输入不符")
    for j, x in enumerate(r["steps"]):
        if decode(x["raw"]) != x["cmd"] or (
            j and x["start"] != r["steps"][j - 1]["end"]
        ):
            raise ValueError("动作或指针记录不符")
        row = {
            "status": "valid",
            "scenario": item["scenario"],
            "cmd": x["cmd"],
            "receipt": x["receipt"],
        }
        if x["clicked"] != any(
            e["name"] == "mousedown" for e in x["receipt"]["events"]
        ):
            raise ValueError("回执不符")
        if x["hit"] != (x["clicked"] and score(row, "native") == "ok"):
            raise ValueError("命中判据不符")
        if j + 1 < len(r["steps"]) and (x["status"] != "continue" or x["clicked"]):
            raise ValueError("终止后继续执行")


def run(tag, steps, pairs):
    os.umask(0o077)
    if not tag.isidentifier():
        raise ValueError("tag 需要是模型文件名，不含路径和扩展名")
    model = (
        "base" if tag == "base" else sha((HERE / (tag + ".safetensors")).read_bytes())
    )
    items = select(pairs)
    dest = HERE / "track35" / f"{tag}-{steps}"
    dest.mkdir(parents=True, exist_ok=True)

    def reports():
        rows = []
        for i, item in enumerate(items):
            path = dest / (item["id"] + ".json")
            if not path.exists():
                break
            row = json.loads(path.read_text())
            validate(row, item, tag, steps, model)
            rows.append(row)
        print(tag, len(rows), "/", len(items), json.dumps(summarize(rows)), flush=True)
        return len(rows)

    start = reports()
    if start == len(items):
        return
    page = arena()
    token = secrets.token_hex(18)
    predictor = None
    # 首包用同一检查点对同一冻结输入的实际输出。发生新观测时重新推理。
    spec = json.loads((SOURCE / "blind35.lock.json").read_text())
    first = {}
    if tag in spec["models"]:
        if spec["weights"].get(tag, "base") != model:
            raise ValueError("changed weights")
        from rank35 import read_predictions

        first = read_predictions("blind35", 132)[tag]
        for item in items:
            if [item["id"], item["digest"], item["scenario"]["goal"]] not in spec[
                "inputs"
            ]:
                raise ValueError("different task")

    def infer(i, j, pixels):
        nonlocal predictor
        if not (0 <= i < len(items) and 0 <= j < steps):
            raise ValueError("编号越界")
        data = base64.b64decode(pixels, validate=True)
        if data[:8] != b"\x89PNG\r\n\x1a\n" or (
            int.from_bytes(data[16:20], "big"),
            int.from_bytes(data[20:24], "big"),
        ) != (WIDTH, HEIGHT):
            raise ValueError("画面格式或尺寸错误")
        item = items[i]
        rendered = sha(data)
        diff = pixel_check(item, data) if j == 0 else None
        # 首帧无条件使用冻结 PNG。渲染后的指针、正确目标、回执均不作为额外模型输入。
        frame = original(item) if j == 0 else dest / (rendered + ".png")
        if j:
            frame.write_bytes(data)
        if j == 0 and first:
            raw = first[item["id"]]
        else:
            if predictor is None:
                from predict34 import Decoder

                predictor = Decoder([tag])
            raw = predictor.run(str(frame), item["scenario"]["goal"])[tag]
        return {
            "input": sha(frame.read_bytes()),
            "rendered": rendered,
            "diff": diff,
            "raw": raw,
            "cmd": decode(raw),
        }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != "/arena.html":
                return self.send_error(404)
            self.send(page, "text/html; charset=utf-8")

        def do_POST(self):
            if self.path != "/" + token:
                return self.send_error(403)
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= 8_000_000:
                return self.send_error(400)
            try:
                payload = json.loads(self.rfile.read(n))
                output = worker.submit(
                    infer, payload["i"], payload["j"], payload["pixels"]
                ).result()
            except Exception:  # noqa: BLE001  推理异常须明确回报，不能被解释为空动作
                traceback.print_exc()
                return self.send_error(500)
            self.send(json.dumps(output).encode(), "application/json")

    with (
        ThreadPoolExecutor(max_workers=1) as worker,
        ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cfg = {
            "tag": tag,
            "model": model,
            "steps": steps,
            "start": start,
            "items": items,
            "dest": str(dest),
            "token": token,
            "url": f"http://127.0.0.1:{server.server_port}",
            "module": (APP / "ego/adaptive.mjs").as_uri(),
            "bounds": [WIDTH, HEIGHT],
        }
        try:
            subprocess.run(
                [str(Path.home() / ".local/bin/ego-browser"), "nodejs"],
                text=True,
                check=True,
                input="const cfg="
                + json.dumps(cfg)
                + ";\n"
                + (HERE / "track35.mjs").read_text(),
            )
        finally:
            server.shutdown()
    if reports() != len(items):
        raise RuntimeError("未完成，可用同一命令从最近完整题继续")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tag")
    cli.add_argument("--steps", type=int, choices=range(1, 7), default=6)
    cli.add_argument("--pairs", type=int, choices=range(1, 19), default=6)
    run(**vars(cli.parse_args()))
