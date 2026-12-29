"""将汇总数字内嵌到本地结果页，离线查看不同评估扣分下的排名。"""

import json, csv
from rank35 import D, HERE


def build():
    def read(name):
        return json.loads((D / name).read_text())

    def grid(name):
        with (D / name).open(encoding="utf-8-sig") as file:
            return list(csv.DictReader(file))

    evidence = read("evidence.json")
    data = dict(
        chosen=read("selection.json")["preselected"],
        browser=grid("browser.csv"),
        grid=grid("search.csv"),
        history=grid("history.csv"),
        track={
            k: {key: x for key, x in v.items() if key != "details"}
            for k, v in evidence["track"].items()
        },
    )
    page = (HERE / "comparison35.html").read_text()
    (D / "comparison.html").write_text(
        page.replace(
            "/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
        )
    )


if __name__ == "__main__":
    build()
