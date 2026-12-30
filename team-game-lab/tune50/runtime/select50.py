"""Re-evaluate a previous planner proposal from appearance only."""

from node50 import ask, number, note, choice, choose
from pathlib import Path
import cv2


def select(im, cfg):
    prior = Path(cfg["dir"]) / "candidate.png"
    if not prior.is_file():
        return choose(im)
    tile = cv2.imread(str(prior))
    ans = ask(
        [im, cv2.resize(tile, (240, 240))],
        """第一张是当前天赋树，第二张是你上轮提出查看的候选。请在图中寻找相同图标、颜色、标价的节点，只根据本张截图判断是否仍可考虑。核对总余额、该图标自己的数字（不要混淆旁边其他节点的费用），能否从已经点亮的邻居或起点直接到达。对于非灰色、非红价、可负担且适合安全打怪的低费节点，先悬浮获取学习状态。图标底色有不同的品质，单凭颜色不能判定学习状态。只有提示框可确认学过与否。仅决定是否查看说明，不消费。找不到、危险或价格不明确则放弃。不要给出坐标。""",
        dict(
            balance=number(),
            symbol=note(),
            cost=number(),
            connection=note(),
            reason=note(58),
            code=choice("查看", "放弃"),
        ),
    )
    return ans, tile if ans["code"] == "查看" and 0 < ans["cost"] <= ans[
        "balance"
    ] else None
