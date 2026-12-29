"""只重放原始预测。在相同画面、起点和完整动作包相同的条件下复用事件回执。"""

import json
from env37 import HERE, D, LAB, REWARD
from cases37 import setup
import lab36
import replay34
from judge import decode
from recovery37 import proposed, EXTRA
from infer37 import TAGS


def packets(path, tags, uid):
    if not path.exists():
        return {}
    menu = json.loads((D / "menu.json").read_text())
    for line in path.read_text().splitlines(keepends=True):
        if not line.endswith("\n"):
            continue
        row = json.loads(line)
        if row["id"] != uid:
            continue
        raw = row["raw"]
        variants = proposed(raw, menu.get(uid))
        both = {**raw, **variants}
        return {k: decode(both[k]) for k in tags}
    return {}


def driver():
    script = (REWARD / "replay.mjs").read_text()

    def change(a, b):
        nonlocal script
        if script.count(a) != 1:
            raise ValueError("driver changed")
        script = script.replace(a, b)

    change("const pixels =", "let pixels =")
    change("const digest=", "let digest=")
    marker = "if (digest!==item.digest)"
    change(marker, (LAB / "exact36.mjs").read_text() + marker)
    # 隔离像素审查的 readback，避免浏览器将游戏画布自动换成 CPU 光栅化。
    change(
        "const current = ctx.getImageData(0,0,w,h);",
        """
    const copy=document.createElement('canvas');
    copy.width=w;copy.height=h;
    const qc=copy.getContext('2d',{willReadFrequently:true});
    qc.drawImage(canvas,0,0);
    const current=qc.getImageData(0,0,w,h);""",
    )
    change(" const batch=[];", (HERE / "stable37.mjs").read_text())
    change(
        "   if(j){",
        """   const signature=JSON.stringify(cmd);
   if(memo.has(signature)){
     const prior=memo.get(signature);
     batch.push({...prior,tag,shared:prior.tag});
     continue;
   }
   if(j){""",
    )
    change(
        "tag,cmd,status,err,receipt,digest});",
        """tag,cmd,status,err,receipt,digest,observations});
   memo.set(signature,batch.at(-1));""",
    )
    return "cfg.frames=" + json.dumps(str(D / "frames")) + ";\n" + script


def run():
    setup()
    replay34.HERE = D
    replay34.LAB = lab36.arena()
    replay34.commands = packets
    (D / "replay.mjs").write_text(driver())
    cases = json.loads((D / "cases.json").read_text())
    replay34.run("predictions", TAGS + EXTRA, False, cases)


if __name__ == "__main__":
    run()
