from pathlib import Path
import cv2
import florr_growth
import florr_status
from growth50 import digest, invoke, pointer, record, risk
from coach51 import observed, request, choice, details
from inspect51 import proof, save
from equip50 import idle


def evaluate(live, k, path, im, obs, capture, move, cfg):
    if cfg.get("step") != "inspectNext":
        from adjust51 import apply

        return apply(live, k, path, im, obs, capture, move, cfg)
    info, src, slots = observed(obs)
    if not slots or not src:
        return idle(live, cfg, "等待新的背包观察")
    folder = Path(cfg["dir"])
    seen = proof(folder)
    options = {n: n for n in src if n not in seen}
    for slot, name in info["主栏"].items():
        if name not in seen:
            options[slot] = name
    if not options:
        return idle(live, cfg, "已经查完说明")
    plan = request(
        path,
        """根据此前说明，先核实主栏回复机制、库存里尚未核实的最高品质成品。给出最重要的待核实品种的查看次序，首选当前尚未核实的高阶续航用品，穿插主栏物品。区分当前主栏和背包物品。提供比较基准格名。不得给坐标。""",
        dict(**info, 已核实=list(seen), 还需核实=options),
        dict(
            compare=choice(slots),
            order=dict(
                type="array",
                minItems=min(len(options), 5),
                maxItems=min(len(options), 7),
                items=choice(list(options)),
            ),
        ),
        280,
    )
    record("survey3", plan=plan, file=digest(path))
    for target in dict.fromkeys(plan["order"]):
        if live.cancel.is_set():
            return
        item = options[target]
        if item in seen:
            continue
        cur = capture("recheck")[k]
        current = florr_growth.read(cur)
        if (
            florr_status.classify(str(cur)) != "playing"
            or current.get("main") != obs.get("main")
            or risk(live, k, cv2.imread(cur))
        ):
            return idle(live, cfg, "场景或风险变化")
        cmd = invoke(live, k, cur, [target, plan["compare"]])
        if (
            not cmd
            or any(cmd["keys"])
            or not pointer(live, k, cmd, cv2.imread(cur), move, cfg)
        ):
            continue
        live.cancel.wait(0.58)
        latest = capture("hover")[k]
        if florr_status.classify(str(latest)) != "playing":
            return idle(live, cfg, "界面改变")
        data = details(latest)
        if save(folder, item, data, latest):
            seen[item] = data
    idle(live, cfg, "补充说明完毕")
