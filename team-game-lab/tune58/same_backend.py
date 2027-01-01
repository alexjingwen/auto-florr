"""Start the exact same model files on a private llama-server, close that process on exit."""

import json, os, signal, subprocess, sys, time, urllib.request, runpy, threading, socket
from pathlib import Path
import think58
from compact_act_server import resource_issue


def read(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/" + path, timeout=4) as r:
        return json.load(r)


def occupied():
    try:
        return any(x.get("resident") for x in read(8090, "v1/models")["data"])
    except Exception:
        return False


def main():
    os.umask(0o077)
    m = Path.home() / "models/qwen3.8-flash-next"
    exe = Path.home() / ".local/ollama-qwen4/bin/llama-server"
    port = 11558
    assert not occupied()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
    while resource_issue(loading=True):
        time.sleep(5)
    model = think58.models["flash"][1]
    args = [
        exe,
        "-m",
        next(m.glob("*-UD-Q4_K_XL-00001-of-00004.gguf")),
        "--alias",
        model,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--mmproj",
        m / "mmproj-F16.gguf",
        "-c",
        "32768",
        "-np",
        "1",
        "-fa",
        "on",
        "-b",
        "512",
        "-ub",
        "512",
        "--jinja",
    ]
    with open("backend.private.log", "ab") as log:
        proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(240):
                if proc.poll() is not None:
                    raise RuntimeError("private server stopped at startup")
                try:
                    if read(port, "health").get("status") == "ok":
                        break
                except Exception:
                    pass
                time.sleep(1)
            else:
                raise RuntimeError("health timeout")
            assert read(port, "v1/models")["data"][0]["id"] == model
            think58.models["flash"] = (port, model)

            def monitor():
                while proc.poll() is None:
                    if occupied():
                        print(
                            "Stopping private model to avoid duplicate residency",
                            flush=True,
                        )
                        proc.terminate()
                        return
                    time.sleep(4)

            threading.Thread(target=monitor, daemon=True).start()
            out, meta = think58.ask(
                "flash",
                [
                    dict(
                        role="user",
                        content="一排9棵树，每两棵间隔7米。首尾相距多少米？最后只回答数值。",
                    )
                ],
                limit=1152,
            )
            print("probe", meta, "correct", out == "56", flush=True)
            if not meta["think"] or meta["finish"] != "stop":
                raise ValueError("missing thinking")
            if "--probe" in sys.argv:
                return
            os.environ["REFERENCE58"] = "m35"
            sys.argv = ["bench58.py", "flash", "mflash", "72000"]
            runpy.run_path("bench58.py", run_name="__main__")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    main()
