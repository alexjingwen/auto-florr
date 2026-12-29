"""检查运行模块的本地依赖，包括函数内延迟加载的模块，无需导入 MLX。"""
import ast
from pathlib import Path
import shlex
import unittest

SOURCE = Path(__file__).resolve().parent


def manifest():
    script = (SOURCE / "build_app.sh").read_text()
    block = script.split("\nresources=(\n", 1)[1].split("\n)\n", 1)[0]
    return shlex.split(block)


class BundleResources(unittest.TestCase):
    def test_only_existing_production_files(self):
        names = manifest()
        self.assertIn("webui_server.py", names)
        self.assertIn("compact_act_server.py", names)
        self.assertEqual(len(names), len(set(names)))
        for name in names:
            self.assertFalse(name.startswith("test_"), name)
            self.assertTrue((SOURCE / name).is_file(), name)

    def test_no_missing_local_imports(self):
        names = manifest()
        local = {file.stem for file in SOURCE.glob("*.py")}
        missing = []
        for name in names:
            if not name.endswith(".py"):
                continue
            tree = ast.parse((SOURCE / name).read_text(), filename=name)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports = [i.name for i in node.names]
                elif isinstance(node, ast.ImportFrom):
                    imports = [node.module or ""]
                else:
                    continue
                for module in imports:
                    key = module.split(".")[0]
                    if key in local and key + ".py" not in names:
                        missing.append((name, key))
        self.assertEqual(missing, [])
