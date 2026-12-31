from pathlib import Path
import game_knowledge as kb
import json, sqlite3
import retrieve56
import strategy53


def inspect():
    db = "approved.db"
    snap = kb.snapshot("minecraft", db)
    assert snap["version"] == 46
    out = []
    with sqlite3.connect(db) as c:
        for seq, raw, answer in c.execute(
            "SELECT seq,request,answer FROM revisions WHERE game='minecraft' AND seq>31 ORDER BY seq"
        ):
            ev = json.loads(json.loads(raw)["messages"][1]["content"])["evidence"]
            node = json.loads(answer)["changes"][0]
            source = ev[node["evidence"][0]]
            out.append(
                dict(
                    id=seq,
                    source=source.get("url", "Java 26.1 local recipe"),
                    condition=node["condition"],
                    fact=node["claim"],
                    check=node["verify"],
                )
            )
        Path("results/cards.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2)
        )
    import os

    kb.DB = Path(db)
    s = json.loads(Path("case.json").read_text())
    mission = Path("mission.txt").read_text()
    prev = kb.context(
        "minecraft", query=strategy53.describe(s, [], "A") + "\n" + mission
    )
    later = retrieve56.library({"A": s}, [], mission)
    doc = {
        name: [x["revision"] for x in r["nodes"]]
        for name, r in [("single", prev), ("combined", later)]
    }
    print(doc)
    Path("results/retrieval.json").write_text(json.dumps(doc))


if __name__ == "__main__":
    inspect()
