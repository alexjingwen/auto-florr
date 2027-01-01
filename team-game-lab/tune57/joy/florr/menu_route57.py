"""Local Qwen planner for the isolated guest experiment."""

from pathlib import Path
import re
import base64
import json
import time
import urllib.request



MODEL = "qwen4-35b-a3b"


class LocalOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("redirect")


def ask(png, prompt, limit=30):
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
    with opener.open(req, timeout=10) as res:
        data = json.loads(res.read(65536))
    text = data["choices"][0]["message"]["content"]
    return dict(answer=(text or "").strip(), seconds=time.monotonic() - start)
