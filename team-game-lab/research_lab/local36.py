"""只访问本机正在运行的多模态服务，无重定向、代理或工具调用。"""

import base64
import json
import time
import urllib.request

import cv2

MODEL = "qwen4-35b-a3b"


class LocalOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("redirect")


def ask(image, prompt, limit=64):
    ok, png = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("png")
    url = "data:image/png;base64," + base64.b64encode(png).decode()
    content = [
        dict(type="image_url", image_url=dict(url=url)),
        dict(type="text", text=prompt),
    ]
    payload = dict(
        model=MODEL,
        messages=[dict(role="user", content=content)],
        temperature=0,
        max_tokens=limit,
        stream=False,
        chat_template_kwargs=dict(enable_thinking=False),
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), LocalOnly())
    req = urllib.request.Request(
        "http://127.0.0.1:11439/v1/chat/completions",
        json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    start = time.monotonic()
    with opener.open(req, timeout=40) as res:
        data = json.load(res)
    text = data["choices"][0]["message"]["content"]
    return dict(answer=(text or "").strip(), seconds=time.monotonic() - start)


def whole(im, word):
    return ask(
        im,
        f"在这张游戏图上找文字完全等于「{word}」的唯一按钮。排除相似字和更长的词。另找白色圆环十字指针中心。"
        "只输出JSON对象，字段button和cursor分别给出各自中心点的[x,y]，均以整幅图片左上角为原点按千分比表示。缺失或不唯一的字段填null，不解释。",
    )


if __name__ == "__main__":
    from lab36 import ARTIFACTS, guard

    guard()
    dev = ARTIFACTS / "round35"
    r = next(
        s["scenario"]
        for s in json.loads((dev / "dev.json").read_text())
        if s["scenario"]["scene"] == "menu"
    )
    im = cv2.imread(str(dev / (str(r["seed"]) + ".png")))
    print(r["icon"], whole(im, r["icon"]))
