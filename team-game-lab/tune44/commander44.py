import route38, cv2, json, numpy as np


def advice(im, s, prev):
    obs = {k: s[k] for k in ("health", "inventory", "held", "safety")}
    obs["仰角度"] = round(np.degrees(s["pitch"]))
    obs["最近动作反馈"] = prev
    from context44 import surroundings

    obs["附近实体概况"] = surroundings(dict(blocks=s["entities"], yaw=s["yaw"]))
    obs["准星当前实际指向"] = s["cursor"] or "无可触及方块，当前左键只会空挥"
    prompt = (
        """Minecraft 生存采集。你指挥一个看图执行的模型。目标是让背包里自然资源增加，安全第一，不要拆建筑、直挖脚下。上次反馈包含意图、前后准星、实际按键和位移。准星cursor检测比图片可靠。石头徒手不掉落，泥土、草、原木可徒手获取。按住左键超过一秒，松开才有下一次按下。不能把重复长按当作多次挖掘。掉落物要靠近才入包，见到附近item掉落物时优先考虑拾取。水中移动需考虑上浮。调整视角不能位移，前进用W，跳跃或上浮用空格，游泳或跳向前方可按住W和空格。结合附近实体方位决定当前意图，卡住时主动变换方法。"""
        + json.dumps(obs, ensure_ascii=False)
        + """
分析此刻最重要的目标是保命、拾取还是采集。先用一行概括原因，再换行单独写一条具体操作，注明按键或转动视角的方向。第二行限十字。不写坐标和后续计划。"""
    )
    q = route38.ask(cv2.imencode(".png", im)[1].tobytes(), prompt, 82)
    parts = q["answer"].strip().splitlines()
    q["reason"] = " ".join(parts[:-1])
    q["answer"] = (parts or [""])[-1].strip()
    return q
