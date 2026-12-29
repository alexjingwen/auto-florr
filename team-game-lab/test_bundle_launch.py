"""离线检查打包脚本。只执行启动器中的服务探测与日志重定向片段。"""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


BUILD = Path(__file__).with_name("build_app.sh").read_text(encoding="utf-8")


class BundleLaunchTests(unittest.TestCase):
    def test_first_launch_with_a_fresh_home(self):
        block = re.search(r"^if ! curl .*?^fi$", BUILD, re.M | re.S).group()
        with tempfile.TemporaryDirectory(prefix="AutoPlay home ") as folder:
            home = Path(folder)
            fake = home / "fake python"
            fake.write_text('#!/bin/bash\nprintf "%s\\n" "$@"\n', encoding="utf-8")
            fake.chmod(0o700)
            # 首次探测返回未启动，后台模拟进程创建后立刻就绪。
            stub = 'curl() { test -n "$SRV"; }\n'
            result = subprocess.run(
                ["/bin/bash", "-c", stub + block + '\nwait "$SRV"'],
                env={"HOME": folder, "PY": str(fake), "APPRES": str(home / "Resources"),
                     "URL": "offline", "PATH": "/usr/bin:/bin"},
                capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            log = home / ".dsh/team-game/app/webui.log"
            self.assertEqual(log.read_text().splitlines(), ["-S", str(home / "Resources/webui_server.py")])

    def test_build_only_flag_preserves_install_environment_switch(self):
        guard = next(line for line in BUILD.splitlines() if "AUTOPLAY_INSTALL" in line)
        # Only evaluate the guard. None of the build or install commands run.
        for env, args, expected in [({}, [], "install"), ({"AUTOPLAY_INSTALL":"0"}, [], "build"),
                                    ({}, ["--build-only"], "build"),
                                    ({"AUTOPLAY_INSTALL":"1"}, ["--build-only"], "build")]:
            with self.subTest(env=env, args=args):
                code = guard + "\n echo build\nelse\n echo install\nfi"
                result = subprocess.check_output(["/bin/bash", "-c", code, "test", *args],
                                                 env=env, text=True, timeout=5)
                self.assertEqual(result.strip(), expected)


if __name__ == "__main__":
    unittest.main()
