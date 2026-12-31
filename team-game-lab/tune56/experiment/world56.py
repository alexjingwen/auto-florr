"""Private, localhost-only snapshot harness. Never issue commands to an existing server."""

import os, time, subprocess, shutil, tempfile, threading, queue, json, re
from pathlib import Path
from compact_act_server import check_memory
import mc_controller


class World:
    def __init__(self, src, i=0, fresh=False):
        self.fresh = fresh
        self.src = Path(src).resolve()
        assert self.src.is_relative_to(Path("seeds").resolve()) and (
            (self.src / "level.dat").exists() if not fresh else not self.src.exists()
        )
        self.port = 25910 + i
        self.proc = self.bot = None
        self.log = []
        self.dir = None

    def __enter__(self):
        check_memory()
        try:
            self.dir = Path(tempfile.mkdtemp(dir=".", prefix="trial-")).resolve()
            s = Path(os.environ["S"])
            if not self.fresh:
                subprocess.run(["cp", "-cR", self.src, self.dir / "world"], check=True)
            for f in ("libraries", "versions", "server.jar", "eula.txt"):
                (self.dir / f).symlink_to(s / f)
            props = dict(
                l.split("=", 1)
                for l in (s / "server.properties").read_text().splitlines()
                if "=" in l and not l.startswith("#")
            )
            assert props["gamemode"] == "survival" and props["level-name"] == "world"
            cfg = {
                k: props[k]
                for k in (
                    "gamemode",
                    "difficulty",
                    "online-mode",
                    "spawn-protection",
                    "hardcore",
                    "pvp",
                    "generate-structures",
                )
                if k in props
            }
            cfg.update(
                {
                    "server-port": self.port,
                    "server-ip": "127.0.0.1",
                    "enable-rcon": "false",
                    "enable-query": "false",
                    "enable-status": "true",
                    "view-distance": 6,
                    "simulation-distance": 6,
                    "max-players": 1,
                    "pause-when-empty-seconds": 60,
                    "management-server-enabled": "false",
                    "sync-chunk-writes": "true",
                }
            )
            (self.dir / "server.properties").write_text(
                "".join(f"{k}={v}\n" for k, v in cfg.items())
            )
            self.proc = subprocess.Popen(
                [
                    "/usr/bin/java",
                    "-XX:ActiveProcessorCount=3",
                    "-Xms256M",
                    "-Xmx1500M",
                    "-jar",
                    "server.jar",
                    "nogui",
                ],
                cwd=self.dir,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            threading.Thread(
                target=lambda: self.log.extend(iter(self.proc.stdout.readline, "")),
                daemon=True,
            ).start()
            self.until("done (", 55)
            self.send("tick freeze")
            self.until("frozen", 10)
            import gzip

            data = (
                gzip.open(self.src / "data/minecraft/world_clocks.dat").read()
                if not self.fresh
                else b"total_ticks" + bytes(8)
            )
            clock = int.from_bytes(data.split(b"total_ticks", 1)[1][:8], "big")
            tick = clock % 24000

            def save():
                off = len(self.log)
                self.send("save-all flush")
                for _ in range(600):
                    if any("Saved the game" in line for line in self.log[off:]):
                        raw = gzip.open(
                            self.dir / "world/data/minecraft/world_clocks.dat"
                        ).read()
                        return (
                            int.from_bytes(raw.split(b"total_ticks", 1)[1][:8], "big")
                            % 24000
                        )
                    time.sleep(0.05)
                raise RuntimeError("missing clock response")

            self.save = save

            def query():
                off = len(self.log)
                self.send("time query time")
                for _ in range(450):
                    for line in self.log[off:]:
                        found = re.search(r"Clock .*? is at ([0-9,]+) tick", line)
                        if found:
                            return int(found[1].replace(",", "")) % 24000
                    time.sleep(0.04)
                raise RuntimeError("missing server clock")

            # Let only the empty replica's ordinary ticks run up to an identical
            # clock reading before loading the player. Never set game time.
            now = query()
            if self.fresh:
                tick = now
            remaining = 24 - (now - tick) % 24000
            if not 0 <= remaining <= 24:
                raise ValueError((now, tick))
            if remaining:
                self.send(f"tick step {remaining}")
                time.sleep(0.45 + remaining / 20)
            if query() != (tick + 24) % 24000:
                raise ValueError("tick mismatch")
            self.query = query
            self.bot = mc_controller.start(
                "127.0.0.1", self.port, "AutoTeam_A", survival=True
            )
            time.sleep(0.65)
            self.view = self.bot.render_view(self.dir / "v.png")
            self.start = self.view["state"]
            self.start["safety"]["tick"] = query()
            if self.start["safety"]["tick"] != (tick + 24) % 24000:
                raise ValueError("clock advanced")
            assert self.start["gameMode"] == "survival"
            return self
        except BaseException:
            Path(f"failure-{self.port}.log").write_text("".join(self.log))
            self.close()
            raise

    def send(self, s):
        assert s in (
            "tick freeze",
            "tick unfreeze",
            "stop",
            "save-all flush",
            "time query time",
        ) or re.fullmatch("tick step [0-9]+", s)
        self.proc.stdin.write(s + "\n")
        self.proc.stdin.flush()

    def until(self, txt, limit):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if any(txt in l.lower() for l in self.log):
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.1)
        raise RuntimeError(f"not ready {txt}")

    def state(self):
        return self.bot._request({"type": "state"}, timeout=8)["data"]

    def close(self):
        if self.bot:
            try:
                self.bot.stop()
            except Exception:
                pass
        if self.proc and self.proc.poll() is None:
            try:
                self.send("stop")
                self.proc.wait(timeout=20)
            except (BrokenPipeError, subprocess.TimeoutExpired):
                self.proc.terminate()
                self.proc.wait(timeout=10)
        if self.dir and self.dir.name.startswith("trial-"):
            shutil.rmtree(self.dir)

    def __exit__(self, *args):
        self.close()


if __name__ == "__main__":
    import sys

    with World(sorted(Path("seeds").iterdir())[int(sys.argv[1])]) as w:
        s = w.start
        print(
            s["health"],
            s["food"],
            s["safety"],
            s["inventory"][:6],
            len(s["options"]),
            s["life"],
            flush=True,
        )
        print([o["name"] for o in s["options"] if o["kind"] == "gather"])
        Path("case.json").write_text(json.dumps(s))
        w.send("tick unfreeze")
        time.sleep(2)
        print(w.state()["safety"])
