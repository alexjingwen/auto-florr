"""Re-review tool conditions. Carry forward only independently reviewed Qwen additions."""

import os, sqlite3, json, copy
from pathlib import Path
import game_knowledge as kb
from learn53 import grounded
from topics53 import create
from contextlib import closing


def run():
    os.environ["QWEN_LAB_PORT"] = "11439"
    with (
        sqlite3.connect("vetted.db") as candidate,
        closing(create("approved.db")) as out,
    ):
        kb.history(candidate, "minecraft")
        for seq, raw, response in candidate.execute(
            "select seq,request,answer from revisions where game='minecraft' and seq>=32 order by seq"
        ):
            request = json.loads(raw)
            v = json.loads(request["messages"][1]["content"])
            ev = v["evidence"]
            answer = json.loads(response)
            if seq in (32, 37):
                source = next(iter(ev.values()))
                line = source["text"]
                if seq == 32:
                    source.update(
                        text=line[
                            line.index("The stone pick") : line.index(
                                ", which can be smelted"
                            )
                        ],
                        focus="石镐能开采哪种矿石。只核实能不能开采，不写入包物品或冶炼。",
                    )
                else:
                    source.update(
                        text=line[
                            line.index("an iron pick,") : line.index(
                                " and make a diamond pick"
                            )
                        ],
                        focus="铁镐能开采哪种矿物。只核实能不能开采，不写用途或掉落物。",
                    )
                producer = grounded
            else:
                # Preserve the existing model-generated answer verbatim. It does not
                # depend on an ID from another revision. Validate against the same evidence.
                change = answer["changes"][0]
                assert change["op"] == "add" and not change["related"]
                producer = lambda body: copy.deepcopy(answer)
            try:
                print(
                    seq,
                    kb.maintain(
                        out, "minecraft", ev, model=request["model"], planner=producer
                    ),
                    flush=True,
                )
            except ValueError as ex:
                print("skip", seq, str(ex)[:100], flush=True)


if __name__ == "__main__":
    run()
