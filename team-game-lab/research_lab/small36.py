"""用另一独立、未微调的本地 8B 级视觉模型复核同样的候选。"""

import json
import os
import time
from pathlib import Path

import cv2

from lab36 import DATA, guard, inputs
from query36 import goal_word
from regions36 import PROMPT, proposals, sheet


def run():
    import mlx.core as mx
    from mlx_vlm import generate, load
    from mlx_vlm.prompt_utils import apply_chat_template
    from PIL import Image

    guard(True)
    mx.set_memory_limit(24 * 2**30)
    mx.set_cache_limit(220 * 2**20)
    model_path = Path.home() / ".ego-game/runs/models/Qwen3-VL-8B-Instruct"
    if not (model_path / "config.json").is_file():
        raise ValueError("local model missing")
    model, processor = load(str(model_path))
    prompt = apply_chat_template(processor, model.config, PROMPT, num_images=1)
    f = DATA / "small.jsonl"
    seen = (
        {r["id"] for r in map(json.loads, f.read_text().splitlines())}
        if f.exists()
        else set()
    )
    for i, (uid, png, goal) in enumerate(inputs()):
        if uid in seen or not goal_word(goal):
            continue
        guard()
        im = cv2.imread(str(png))
        boxes = proposals(im)
        if not boxes:
            raise ValueError("no crops")
        image = Image.fromarray(cv2.cvtColor(sheet(im, boxes), cv2.COLOR_BGR2RGB))
        t = time.monotonic()
        result = generate(
            model,
            processor,
            prompt,
            image=[image],
            max_tokens=64,
            temperature=0,
            verbose=False,
        )
        row = dict(
            id=uid,
            boxes=boxes,
            model=model_path.name,
            answer=result.text.strip(),
            seconds=time.monotonic() - t,
        )
        with f.open("a") as out:
            print(json.dumps(row, ensure_ascii=False), file=out)
        print(
            i + 1,
            round(row["seconds"], 3),
            round(mx.get_peak_memory() / 2**30, 3),
            flush=True,
        )


if __name__ == "__main__":
    os.umask(0o077)
    run()
