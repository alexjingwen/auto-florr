import unittest, tempfile,json
from unittest.mock import patch
from pathlib import Path
import qwen_planner as q

class TestRoute(unittest.TestCase):
 def test_cite(self):
    hits=["Move adjacent tiles to merge them."]
    self.assertEqual(q.guide_evidence(hits,"1|Move adjacent tiles"),([1],"Move adjacent tiles"))
    for claim in ("无","1","2|Move adjacent tiles","1|fabricated quote","1|Move"):
        self.assertEqual(q.guide_evidence(hits,claim),([], ""))
 def test_continuity(self):
    with tempfile.TemporaryDirectory() as d, patch.object(q,"CACHE",Path(d)):
        for view in ("adaptive:web:1","adaptive:window:2","agent-v1.2:3"):
            p=q.Planner(dict(name="陌生游戏",id="1"),dict(id="mlx:lumine2"),"得分",view)
            p.profile=dict(game="陌生游戏",system="规则")
            frame = q.CACHE / "frame"
            frame.write_bytes(b"fixture")
            if p.stages: p.stages.bind(p, {})
            ans=dict(control="native",route="取得目标后结算",sources="无",mission="得分",assessment="未知",task="靠近目标",evidence="距离变小")
            with patch.object(q,"ask",side_effect=[ans,dict(ans,task="转向目标")]) as ask:
                p._refresh(frame,"{}")
                p._refresh(frame,json.dumps(dict(recent=[dict(idle=True)])))
                self.assertEqual(p.version,2)
                self.assertIn("推断",p.profile["route"])
                prompt=ask.call_args.args[0]
                self.assertIn("取得目标后结算",prompt)
                self.assertIn("尚未尝试",prompt)
                self.assertNotIn("【制定路线】",prompt)
                self.assertNotIn("取得目标后结算",p.current)
 def test_fields(self):
    with patch.object(q,"_request_json",side_effect=[dict(task="试"),dict(task="试",mission="分",assessment="未知",evidence="变化",route="路线",sources="无")]) as fn:
        q.ask("评估上一任务【制定路线】","frame")
        self.assertEqual(fn.call_count,2)
