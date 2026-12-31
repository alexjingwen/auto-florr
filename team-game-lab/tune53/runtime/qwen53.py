"""Loopback-only inference for paired replays and offline ingestion."""

import json, urllib.request, urllib.error, os

MODEL = "qwen4-35b-a3b"


def post(path, body, timeout=140):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a):
            raise ValueError("redirect")

    port = int(os.environ.get("QWEN_LAB_PORT", "11453"))
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/" + path,
        json.dumps(body, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
    )
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with op.open(req, timeout=timeout) as res:
            return json.loads(res.read(4000000))
    except urllib.error.HTTPError as ex:
        raise ValueError(ex.read(300)) from ex


def generate(body):
    data = post(
        "v1/chat/completions",
        dict(
            body,
            model=MODEL,
            stream=False,
            seed=53,
            chat_template_kwargs=dict(enable_thinking=False),
        ),
    )
    a = data["choices"][0]
    if a["finish_reason"] != "stop":
        raise ValueError("unfinished generation")
    return json.loads(a["message"]["content"])


def schema(props):
    return dict(
        type="object",
        properties=props,
        additionalProperties=False,
        required=list(props),
    )


def request(system, payload, props, limit=280):
    return dict(
        temperature=0,
        max_tokens=limit,
        response_format=dict(
            type="json_schema",
            json_schema=dict(name="plan", strict=True, schema=schema(props)),
        ),
        messages=[
            dict(role="system", content=system),
            dict(
                role="user",
                content=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            ),
        ],
    )
