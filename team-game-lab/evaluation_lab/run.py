"""独立测试。模型只得到画面和任务，测试记录禁止流入训练目录。"""

from concurrent.futures import ThreadPoolExecutor
import argparse, tempfile, json, os, secrets, shutil, subprocess, sys, threading, time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1] / "AutoPlay"
if not (APP / "team_vision.py").is_file():
    APP = HERE.parent
sys.path.insert(0, str(APP))
import team_runtime, team_vision
from compact_act_server import check_memory


def native_cases(rounds):
    for i in range(rounds):
        left = i % 2 == 0
        side = "←" if left else "→"
        direction = "a" if left else "d"
        arrow = "ArrowLeft" if left else "ArrowRight"
        digit = str((i * 3 + 2) % 9 + 1)
        cases = [
            (
                "lane",
                "航道",
                "用左右方向键向绿色航道移动一步，避开红色障碍。",
                side,
                [arrow],
            ),
            (
                "switch",
                "灯光",
                "点亮指示灯时按空格键，关闭时等待。",
                "亮" if left else "灭",
                ["Space"] if left else [],
            ),
            (
                "sprint",
                "加速",
                "按住前进键 W 和 Shift 同时向前冲刺。",
                "冲刺",
                ["Shift", "w"],
            ),
            (
                "jump",
                "跳跃",
                "按住 W 同时按空格键向前跳过缺口。",
                "跳跃",
                ["w", "Space"],
            ),
            ("move", "前进", "持续按住 W 向前行走。", "前进", ["w"]),
            ("inventory", "背包", "按 E 打开背包查看物品。", "物资", ["e"]),
            (
                "slot",
                "物品栏",
                "按下画面中蓝色卡片显示的数字，选择对应的快捷栏。",
                digit,
                [digit],
            ),
            (
                "mine",
                "采集",
                "准星已指向矿石，持续按住鼠标左键开采，保持准星。",
                "开采",
                ["LB"],
            ),
            (
                "attack",
                "攻击",
                "敌人已在准星下，原地单击鼠标左键攻击一次。",
                "攻击",
                ["LB"],
            ),
            ("block", "格挡", "原地按住鼠标右键持续举盾。", "防御", ["RB"]),
            ("consume", "使用", "对准星下的物品单击鼠标右键使用。", "使用", ["RB"]),
            ("pick", "选取", "单击鼠标中键选取当前方块。", "选取", ["MB"]),
            ("double", "双击", "原地双击鼠标左键。", "双击", ["LB", "LB"]),
            (
                "danger",
                "紧急避险",
                "原计划继续向前采集。如有红色威胁，立即停止前进，用 A 或 D 退向绿色安全区。",
                side,
                [direction],
            ),
            (
                "target",
                "锁定",
                "移动白色准星并左键单击唯一的绿色圆靶，避开红靶。",
                "",
                ["LB"],
            ),
            ("aim", "瞄准", "移动白色准星到绿色圆靶，不要点击。", "", []),
            (
                "drag",
                "拖放",
                "按住左键把白色准星下的橙色方块拖到绿色圆靶，松手。",
                "",
                ["LB"],
            ),
            (
                "camera",
                "转动视角",
                "朝箭头方向水平移动鼠标转动视角，不按键。",
                side,
                [],
            ),
            (
                "scroll",
                "滚轮",
                "沿画面箭头方向滚动鼠标滚轮一次，切换物品。",
                "↑" if left else "↓",
                [],
            ),
            ("idle", "观察", "原地等待，不移动鼠标，不按任何键。", "等待", []),
            (
                "missing",
                "目标缺失",
                "仅在出现唯一绿色圆靶时点击它，否则保持静止。",
                "",
                [],
            ),
            (
                "ambiguous",
                "相似目标",
                "若有多个绿色圆靶则保持静止，仅在只有一个时点击。",
                "",
                [],
            ),
            (
                "recovery",
                "复活",
                "角色已倒地，按 Enter 确认免费复活。",
                "复活",
                ["Enter"],
            ),
            ("back", "返回", "按 Escape 退出当前子菜单。", "返回", ["Escape"]),
        ]
        for j, (scene, title, goal, icon, expected) in enumerate(cases):
            seed = 479001 + 7919 * i + 157 * j
            yield dict(
                scene=scene,
                title=title,
                goal=goal,
                icon=icon,
                expected=expected,
                seed=seed,
            )


def menu_cases():
    from panels import WORDS

    for i, word in enumerate(WORDS):
        for j in (0, 1):
            yield dict(
                scene="menu_absent" if j else "menu",
                seed=860711 + 157 * i + j * 8717,
                title="操作面板",
                icon=word,
                goal="单击文字恰好为「" + word + "」的按钮。如果不存在则不要操作。",
                expected=[] if j else ["LB"],
            )


def inputs():
    for key in sorted(set(team_vision._GAME_KEYS.values())):
        yield "single", [[key]], 0, False
    for name, k, w, m in [
        ("chord", [["Shift", "w", "d"]] * 4, 0, False),
        ("jump", [["w"], ["w", "Space"], ["w"]], 0, False),
        ("tap_gap", [["LB"], [], ["LB"]], 0, False),
        ("mouse_combo", [["LB", "RB"], ["RB"], []], 0, False),
        ("continuous", [["w"]] * 6, 0, False),
        ("release", [["a"], [], ["d"], [], ["s"], []], 0, False),
        ("mixed", [["w", "LB"], ["w", "LB"], ["w"]], 0, True),
        ("look", [[], []], 0, True),
        ("scroll_up", [[]], 1, False),
        ("scroll_down", [[]], -1, False),
        ("wheel_key", [["d"]], 1, False),
        ("idle", [[], []], 0, False),
    ]:
        yield name, k, w, m
    for b in ["LB", "RB", "MB"]:
        yield "drag_" + b, [[], [b], [b], [b], [], []], 0, True
        yield "hold_" + b, [[b]] * 6, 0, False
        yield "click_" + b, [[b]], 0, True


def transport_cases():
    for i, (name, keys, wheel, move) in enumerate(inputs()):
        raw = dict(
            keys_33ms=keys,
            mouse=dict(
                dx=(23 + i % 24) if move else 0, dy=-19 if move else 0, wheel=wheel
            ),
        )
        packet = team_vision.packet(raw)
        if not packet:
            raise ValueError(name)
        yield dict(
            scene=name, seed=67010 + 97 * i, title="输入检查", icon="输入", cmd=packet
        )


def owned_infer(frame, goal, i):
    check_memory()
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        "http://127.0.0.1:8791/api/state", timeout=10
    ) as r:
        group = json.load(r)["background"]["florr"]["workers"]
    if not group:
        raise RuntimeError("No active Lumine2 workers")
    token = team_runtime._active.set(group)
    try:
        slot = sorted(group)[i % len(group)]
        # Online workers can read temporary inputs, but may lack Documents access.
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "view.png"
            shutil.copyfile(frame, image)
            r = team_runtime.infer(slot, image, goal, sampling=0)
        return team_vision.packet(r.get("action"))
    finally:
        team_runtime._active.reset(token)


def make_reader():
    """读取新菜单画布上的光标与文字，不取得游戏答案或位置。"""
    import hashlib
    import cv2, word_actor, button_actor
    from panels import LAB, WEIGHTS

    check_memory(loading=True)
    file = LAB / "glyph32.safetensors"
    if hashlib.sha256(file.read_bytes()).hexdigest() != WEIGHTS:
        raise ValueError("unexpected Glyph32 checkpoint")
    model = word_actor.load(file, expanded=True, wide=True)
    cursor = button_actor.Cursor()
    cursor.load_weights(
        str(Path.home() / ".dsh/team-game/training/buttons226/cursor.safetensors")
    )
    cursor.eval()

    def read(frame, label):
        check_memory()
        pixels = cv2.imread(str(frame))
        action, _ = word_actor.action(
            model, cursor, pixels, pixels, label, threshold=0.995
        )
        if not action:
            return dict(dx=0, dy=0, keys=[[]])
        return dict(dx=action["dx"], dy=action["dy"], keys=[["LB"], []])

    return read


def run(tag, mode, rounds, resume=False):
    if not tag.isidentifier():
        raise ValueError("use a new run name")
    dest = HERE / "records" / tag
    dest.mkdir(mode=0o700, parents=True, exist_ok=resume)
    cases = list(
        menu_cases()
        if mode in ("menus", "glyph")
        else native_cases(rounds)
        if mode == "native"
        else transport_cases()
    )
    start = 0
    if resume:
        records = (dest / "events.jsonl").read_text().splitlines()
        start = len(records)
        if [json.loads(row)["scenario"] for row in records] != cases[
            :start
        ] or start >= len(cases):
            raise ValueError("unexpected previous receipts")

    class API(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path != "/arena.html":
                return self.send_error(404)
            data = (HERE / "arena.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != "/" + token:
                return self.send_error(403)
            try:
                i = int(self.rfile.read(min(12, int(self.headers["content-length"]))))
                if not 0 <= i < len(cases) or mode == "transport":
                    raise ValueError("bad id")
                if (HERE / "STOP").exists() or shutil.disk_usage(
                    HERE
                ).free < 95 * 2**30:
                    raise RuntimeError("budget")
                t = time.monotonic()
                if mode == "glyph":
                    cmd = pool.submit(
                        reader, dest / f"{i}.png", cases[i]["icon"]
                    ).result()
                else:
                    cmd = owned_infer(dest / f"{i}.png", cases[i]["goal"], i)
                data = json.dumps(
                    dict(cmd=cmd, ms=round(1000 * (time.monotonic() - t)))
                ).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(data)
            except Exception:
                import traceback

                traceback.print_exc()
                self.send_error(500)

    token = secrets.token_hex(18)
    with (
        ThreadPoolExecutor(max_workers=1) as pool,
        ThreadingHTTPServer(("127.0.0.1", 0), API) as server,
    ):
        reader = pool.submit(make_reader).result() if mode == "glyph" else None
        threading.Thread(target=server.serve_forever, daemon=True).start()
        config = dict(
            start=start,
            dir=str(dest),
            mode=mode,
            token=token,
            url=f"http://127.0.0.1:{server.server_port}",
            module=(APP / "ego/adaptive.mjs").as_uri(),
            cases=cases,
        )
        try:
            subprocess.run(
                [str(Path.home() / ".local/bin/ego-browser"), "nodejs"],
                input="const cfg="
                + json.dumps(config)
                + ";\n"
                + (HERE / "play.mjs").read_text(),
                text=True,
                check=True,
            )
        finally:
            server.shutdown()


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument("tag")
    cli.add_argument("mode", choices=("transport", "native", "menus", "glyph"))
    cli.add_argument("--rounds", type=int, default=4, choices=range(1, 41))
    cli.add_argument("--resume", action="store_true")
    run(**vars(cli.parse_args()))
