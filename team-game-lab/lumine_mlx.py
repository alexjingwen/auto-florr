#!/usr/bin/env python3
"""AutoPlay 的本地 Lumine 2 /act 适配器。使用 mlx-vlm 0.8.2，始终以 Instant 模式推理。

权重及协议示例 https://huggingface.co/VisualInference/Lumine2-MLX-6bit#use
短历史按 LumineResearch/Lumine2 的 server/sash/server.py 交替排列图片与动作。
只做推理，不下载权重、不截屏、不执行输入，也不实现官方的 SASH 缓存。
"""
import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from pathlib import Path

RUNS = Path.home() / ".dsh" / "team-game" / "app" / "runs"
MAX_FRAMES = 4
START, SEP, END = "<|action_start|>", "<|action_sep|>", "<|action_end|>"
DIGITS = dict(zip("Zero One Two Three Four Five Six Seven Eight Nine".split(), "0123456789"))
KEYS = set("LB RB MB Space Shift Ctrl Alt Esc Enter Tab Backspace Left Right Up Down".split())


class BadRequest(ValueError):
    pass


def parse_action(raw):
    """仅允许完整的一段原生动作。保留同时按键、空切片与六段次序。"""
    if not isinstance(raw, str) or len(raw) > 2048:
        raise ValueError("invalid action")
    body = raw.strip().removesuffix("<|im_end|>").strip()
    if not (body.startswith(START) and body.endswith(END)):
        raise ValueError("missing action tokens")
    header, *slots = body[len(START):-len(END)].split(SEP)
    if len(slots) != 6 or not re.fullmatch(r"-?[0-9]{1,6}( +-?[0-9]{1,6}){2}", header.strip()):
        raise ValueError("expected mouse x y wheel and six action slices")
    dx, dy, wheel = map(int, header.split())
    if abs(dx) > 150 or abs(dy) > 150 or abs(wheel) > 10:
        raise ValueError("mouse outside controller limits")
    keys = []
    for slot in slots:
        chunk = []
        for key in slot.split():
            key = DIGITS.get(key, key)
            if len(chunk) >= 16 or (key not in KEYS and not re.fullmatch("[A-Za-z0-9]", key)):
                raise ValueError("unsupported key")
            chunk.append(key)
        keys.append(chunk)
    return {"thought": "", "mouse": {"dx": dx, "dy": dy, "wheel": wheel},
            "keys_33ms": keys}


def frame_image(name, runs):
    from PIL import Image
    if not isinstance(name, str):
        raise BadRequest("invalid frame")
    path = Path(name)
    if (not path.is_absolute() or path.parent.parent != runs or path.parent.name == ".."
            or not re.fullmatch(r"frame-[0-9]+\.png", path.name)):
        raise BadRequest("expected local AutoPlay game PNG")
    try:
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size > 16 << 20:
            raise BadRequest("invalid frame path or size")
        with Image.open(path, formats=["PNG"]) as im:
            if im.width * im.height > 4096 * 2160:
                raise BadRequest("frame too large")
            return im.convert("RGB").resize((800, 448), Image.Resampling.BILINEAR)
    except (OSError, RuntimeError, ValueError, Image.DecompressionBombError) as err:
        raise BadRequest("invalid game PNG") from err


def prepare(data, runs):
    if not isinstance(data, dict):
        raise BadRequest("expected JSON object")
    frames, history = data.get("frames"), data.get("history", [])
    if (not isinstance(frames, list) or not isinstance(history, list)
            or not 1 <= len(frames) <= MAX_FRAMES or len(frames) != len(history) + 1):
        raise BadRequest("history/frames mismatch")
    instruction = data.get("instruction")
    if (not isinstance(instruction, str) or not instruction.strip() or len(instruction) > 4096
            or "<|" in instruction):
        raise BadRequest("invalid instruction")
    tokens = data.get("maxTokens", 48)
    if type(tokens) is not int or tokens < 1:
        raise BadRequest("invalid maxTokens")
    system = ("你正在操作一款游戏。W A S D 移动，Space 跳跃。鼠标控制视角，LB 左键，RB 右键。"
              "\n\n**运行模式**\nInstant\n\n**当前目标**\n" + instruction.strip())
    messages = [{"role": "system", "content": system}]
    for i in range(len(frames)):
        messages.append({"role": "user", "content": [{"type": "image"}]})
        if i < len(history):
            try:
                parse_action(history[i])
            except ValueError as err:
                raise BadRequest("history/frames mismatch: expected raw Instant action") from err
            messages.append({"role": "assistant", "content": history[i].strip().removesuffix("<|im_end|>").strip()})
    images = [frame_image(name, runs) for name in frames]
    return messages, images, min(tokens, 96)


def load_engine(directory):
    """仅允许由启动参数指定的本地 checkpoint。HTTP 请求无法覆盖模型位置。"""
    directory = directory.resolve(strict=True)
    if not (directory / "config.json").is_file() or not any(directory.glob("*.safetensors")):
        raise RuntimeError("缺少 Lumine 2 MLX 配置或权重")
    cfg = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    if cfg.get("model_type") != "qwen3_5" or cfg.get("model_file"):
        raise RuntimeError("需要标准 qwen3_5 格式的 Lumine 2 权重")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from mlx_vlm import load, generate
    model, processor = load(str(directory), trust_remote_code=False)
    tokenizer = getattr(processor, "tokenizer", processor)
    for token in (START, SEP, END):
        if len(tokenizer.encode(token, add_special_tokens=False)) != 1:
            raise RuntimeError("缺少 Lumine 2 动作词表")

    def infer(messages, images, limit):
        # 避免基础 Qwen 模板在 assistant 开头插入通用 <think>。
        prompt = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=False)
        prompt += "<|im_start|>assistant\n"
        result = generate(model, processor, prompt, image=images, max_tokens=limit,
                          temperature=0.0, skip_special_tokens=False)
        return result.text.strip().removesuffix("<|im_end|>").strip()
    return infer


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def reply(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/":
            return self.reply(404, {"error": "not found"})
        self.reply(200, {"loaded": True, "model": "lumine2", "mode": "Instant", "maxFrames": MAX_FRAMES})

    def do_POST(self):
        if self.path != "/act":
            return self.reply(404, {"error": "not found"})
        host = self.headers.get("Host", "")
        if (self.headers.get("Origin") or host != f"127.0.0.1:{self.server.server_port}"
                or self.headers.get_content_type() != "application/json"):
            return self.reply(403, {"error": "local JSON client required"})
        if not self.server.busy.acquire(blocking=False):
            return self.reply(503, {"error": "MLX busy"})
        try:
            self.act()
        finally:
            self.server.busy.release()

    def act(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise BadRequest("invalid body size")
            args = prepare(json.loads(self.rfile.read(size)), self.server.runs)
        except BadRequest as err:
            return self.reply(400, {"error": str(err)})
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "invalid JSON request"})
        try:
            raw = self.server.gpu.submit(self.server.infer, *args).result()
        except Exception as err:
            print(f"[MLX] {err}", file=sys.stderr, flush=True)
            return self.reply(500, {"error": "MLX generation failed"})
        try:
            action, error = parse_action(raw), None
        except ValueError as err:
            action, error = None, str(err)
        self.reply(200, {"action": action, "parseError": error, "raw": raw, "rawLen": len(raw), "mode": "Instant"})


class Server(ThreadingHTTPServer):
    """推理期间仍可检查健康状态，不排队积压旧画面。"""
    def __init__(self, port, runs, engine_factory):
        super().__init__(("127.0.0.1", port), Handler)
        self.runs = runs.resolve()
        self.busy = Lock()
        self.gpu = ThreadPoolExecutor(max_workers=1)
        try:
            # MLX 的加载与生成始终使用同一个线程。
            self.infer = self.gpu.submit(engine_factory).result()
        except BaseException:
            self.server_close()
            raise

    def server_close(self):
        super().server_close()
        if hasattr(self, "gpu"):
            self.gpu.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8909)
    parser.add_argument("--runs-dir", type=Path, default=RUNS)
    args = parser.parse_args()
    with Server(args.port, args.runs_dir, lambda: load_engine(args.model_dir)) as server:
        print(f"[MLX] Lumine 2 Instant 已就绪，端口 {server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
