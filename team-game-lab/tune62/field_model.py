"""本机 Florr 野外图像推理。独立 Python 环境，只返回观测数据。"""

import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from transformers import Dinov2Model, Sam2Model, Sam2Processor

# R50 同类/异类最近邻分数的分界。未见类别可以拒识。
MIN_SCORE = {"color": 0.96038, "fixed": 0.85129, "segment": 0.83337}
CLASSES = ("A", "B", "D", "L", "P")
MAX_TARGETS = 4


def histogram(tiles):
    h = np.stack(
        [
            cv2.calcHist(
                [cv2.cvtColor(t, cv2.COLOR_BGR2HSV)],
                [0, 1, 2],
                None,
                [18, 4, 4],
                [0, 180, 0, 256, 0, 256],
            ).flatten()
            for t in tiles
        ]
    )
    return np.sqrt(h / h.sum(1, keepdims=True))


class Encoder:
    def __init__(self, root):
        import os
        self.device = "mps" if os.getenv("AUTOPLAY_VISION_CPU")!="1" and torch.backends.mps.is_available() else "cpu"
        self.dino = (
            Dinov2Model.from_pretrained(root / "dinov2-small", local_files_only=True)
            .eval()
            .to(self.device)
        )
        self.sam_path = root / "sam2.1-hiera-tiny"
        self.sam = None
        self.mean = torch.tensor([0.485, 0.456, 0.406])[None, :, None, None]
        self.std = torch.tensor([0.229, 0.224, 0.225])[None, :, None, None]

    @torch.inference_mode()
    def encode(self, tiles):
        batch = np.stack(
            [cv2.resize(t, (224, 224), interpolation=cv2.INTER_CUBIC) for t in tiles]
        )
        rgb = (
            torch.from_numpy(batch[:, :, :, ::-1].copy())
            .permute(0, 3, 1, 2)
            .float()
            .div_(255.0)
        )
        x = ((rgb - self.mean) / self.std).to(self.device)
        y = self.dino(pixel_values=x).last_hidden_state[:, 0]
        return torch.nn.functional.normalize(y).cpu().numpy()

    @torch.inference_mode()
    def segment(self, image, boxes, *, masks_only=False):
        if self.sam is None:
            self.processor = Sam2Processor.from_pretrained(self.sam_path, local_files_only=True)
            self.sam = Sam2Model.from_pretrained(self.sam_path,local_files_only=True).eval().to(self.device)
        args = self.processor(
            images=cv2.cvtColor(image, cv2.COLOR_BGR2RGB),
            input_boxes=[boxes],
            return_tensors="pt",
        )
        size = args.pop("original_sizes")
        output = self.sam(**args.to(self.device), multimask_output=False)
        masks = self.processor.post_process_masks(output.pred_masks.cpu(), size)[0][
            :, 0
        ].numpy()
        if masks_only:
            return masks,output.iou_scores.float().cpu().numpy().reshape(-1)
        rects = []
        for mask in masks:
            x, y, w, h = cv2.boundingRect(mask.astype("uint8"))
            rects.append([x, y, x + w, y + h])
        return rects


def crops(im, boxes):
    return [im[t:b, l:r] for l, t, r, b in boxes]


def proposals(image, bars):
    h, w = image.shape[:2]
    radius = round(h * 32 / 853)
    result = []
    for dx, dy, dist in bars[:MAX_TARGETS]:
        x, y = round(w / 2 + dx * dist * h), round(h / 2 + dy * dist * h)
        if radius <= x <= w - radius and radius <= y <= h - radius:
            result.append([x - radius, y - radius, x + radius, y + radius])
    return result


def plausible(box, prior):
    x, y, r, b = box
    l, t, u, v = prior
    side = u - l
    return (
        0.2 * side <= min(r - x, b - y)
        and max(r - x, b - y) <= 1.9 * side
        and abs((x + r) - (l + u)) <= side
        and abs((y + b) - (t + v)) <= side
    )


def match(bank, mode, z):
    scores = z @ bank[mode].T
    ranked = np.stack([scores[:, bank["labels"] == c].max(1) for c in CLASSES], axis=1)
    best = ranked.argmax(1)
    return [
        (CLASSES[i], float(row[i]), float(row[i] - np.partition(row, -2)[-2]))
        for row, i in zip(ranked, best)
    ]


def confident(mode, result):
    return result[1] >= MIN_SCORE[mode] and result[2] >= 0.025


def decide(color, fixed, refined=None):
    # 两条证据须一致。玩家冲突、未知目标不传递攻击判断。
    votes = [
        v[0]
        for mode, v in (("color", color), ("fixed", fixed), ("segment", refined))
        if v is not None and confident(mode, v)
    ]
    if len(set(votes)) == 1 and len(votes) >= 2:
        return votes[0]
    return "?"


class Detector:
    def __init__(self, root):
        with np.load(root / "reference.npz", allow_pickle=False) as data:
            self.bank = dict(data)
        if set(self.bank["labels"]) != set(CLASSES):
            raise ValueError("incomplete reference library")
        self.encoder = Encoder(root)
        self.last_segment = -math.inf

    def infer(self, image, bars):
        boxes = proposals(image, bars)
        if not boxes:
            return []
        tiles = crops(image, boxes)
        colors = match(self.bank, "color", histogram(tiles))
        fixed = match(self.bank, "fixed", self.encoder.encode(tiles))
        # 同一帧共享一次图像编码。首次和每 30 秒采样一次，其余只细分疑难目标。
        sample = time.monotonic() - self.last_segment >= 30
        pending = [
            i
            for i, (c, d) in enumerate(zip(colors, fixed))
            if sample or decide(c, d) == "?"
        ]
        refined = {}
        if pending:
            rects = self.encoder.segment(image, [boxes[i] for i in pending])
            keep = [(i, r) for i, r in zip(pending, rects) if plausible(r, boxes[i])]
            if keep:
                feats = self.encoder.encode(crops(image, [r for _, r in keep]))
                for (i, r), result in zip(keep, match(self.bank, "segment", feats)):
                    refined[i] = result
                    boxes[i] = r
            self.last_segment = time.monotonic()
        rows = []
        for i, (c, d) in enumerate(zip(colors, fixed)):
            s = refined.get(i)
            rows.append(
                {
                    "label": decide(c, d, s),
                    "box": boxes[i],
                    "color": round(c[1], 4),
                    "dino": round(d[1], 4),
                    "sam": i in pending,
                    "refined": s is not None,
                    "refinedDino": round(s[1], 4) if s else None,
                }
            )
        return rows


def serve():
    torch.set_num_threads(4)
    cv2.setNumThreads(1)
    root = Path(sys.argv[1])
    scene_only = "--scene" in sys.argv[2:]
    detector = Encoder(root) if scene_only else Detector(root)
    # 只对本进程内构造的数据预热，不持有上一帧的目标或位置。
    image = np.full((853, 1384, 3), 100, np.uint8)
    if scene_only:
        detector.encode([image])
    else:
        detector.infer(image, [[1, 0, 0.25]])
        detector.infer(image, [[1, 0, 0.25], [0, 1, 0.3], [-1, 0, 0.35], [0, -1, 0.4]])
        detector.last_segment = -math.inf
    del image
    print("ready", flush=True)
    source = sys.stdin.buffer
    while line := source.readline(2048):
        req = json.loads(line)
        h, w = req["shape"]
        if not (
            320 <= h <= 1440 and 320 <= w <= 2560 and len(req["bars"]) <= MAX_TARGETS
        ):
            raise ValueError("invalid input")
        raw = source.read(h * w * 3)
        if len(raw) != h * w * 3:
            break
        image = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
        if req.get("scene"):
            encoder = detector if scene_only else detector.encoder
            values = encoder.encode([image])[0].astype("<f4").tobytes().hex()
            result={"seq":req["seq"],"vector":values}
            if req.get("region"):
                x,y,r,b=req["region"]
                if not (0<=x<r<=w and 0<=y<b<=h):
                    raise ValueError("invalid proposal")
                try:
                    masks,quality=encoder.segment(image,[[x,y,r,b]],masks_only=True)
                    mask=masks[0].astype(bool)
                    area=int(mask.sum())
                    inter=int(mask[y:b,x:r].sum())
                    size=(b-y)*(r-x)
                    union=area+size-inter
                    score=float(quality[0])
                    result["region"]=dict(accepted=False)
                    if (math.isfinite(score) and score>=0.7 and inter/max(union,1)>=0.25
                            and 0<area<h*w/2):
                        result["region"]=dict(accepted=True,area=round(area/(h*w),4),
                                              confidence=round(min(score,1),3))
                except (ValueError,RuntimeError,OSError) as exc:
                    result["region"]=dict(accepted=False,error=type(exc).__name__)
            print(json.dumps(result,allow_nan=False), flush=True)
            continue
        rows = detector.infer(image, req["bars"])
        print(
            json.dumps({"seq": req["seq"], "objects": rows}, allow_nan=False),
            flush=True,
        )


if __name__ == "__main__":
    serve()
