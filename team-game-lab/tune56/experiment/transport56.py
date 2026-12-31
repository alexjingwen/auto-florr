"""Generate paired data-plane diagnostics. Neither variant supplies an action."""

from pathlib import Path

insert = """    // Path completion can precede landing. Dig time is sampled by Mineflayer
    // at dispatch. Observe settling without adding any input or retrying.
    if (approached && bot.entity.onGround===false && !bot.entity.isInWater) {
      for (let i=0;i<8 && !bot.entity.onGround && !bot.entity.isInWater;i++) {
        checkCurrent();
        await bot.waitForTicks(1);
      }
      checkCurrent();
      block=bot.blockAt(at);
      if (block?.name!==name || !reachable(block)) throw Error('target changed while settling');
      if (bot.entity.position.floored().offset(0,-1,0).equals(at)!==!!option.support)
        throw Error('support position changed');
    }
"""


def patch(s, rev, diag):
    s = s.replace(
        "    if (!reachable(block)) {\n      const goal=harvestGoal(at);",
        "    const approached=!reachable(block);\n    if (approached) {\n      const goal=harvestGoal(at);",
    )
    marker = "    const validityTimer=setInterval(()=>{"
    before = (
        "    const read=()=>({ms:bot.digTime(block),ground:bot.entity.onGround,water:bot.entity.isInWater}); const old=read();\n"
        if diag
        else ""
    )
    after = "    const times=JSON.stringify({old,now:read()});\n" if diag else ""
    s = s.replace(marker, before + (insert if rev else "") + after + marker)
    if diag:
        s = s.replace(
            "      throw err;\n    }\n    finally { clearInterval(validityTimer);",
            "      throw Error(err.message+' '+times);\n    }\n    finally { clearInterval(validityTimer);",
        )
        s = s.replace("wood ? 'wood collected' :", "wood ? 'wood collected '+times :")
    return s


if __name__ == "__main__":
    s = Path("src/mc_interactions.js").read_text().replace(insert, "")
    for path, rev, diag in (
        ("baseline", False, True),
        ("candidate", True, True),
        (".", True, False),
    ):
        Path(path).mkdir(exist_ok=True)
        (Path(path) / "mc_interactions.js").write_text(patch(s, rev, diag))
