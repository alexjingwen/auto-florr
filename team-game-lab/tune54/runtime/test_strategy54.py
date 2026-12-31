"""Model-facing information, reversible display labels and ownership. No live input."""
import copy
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import strategy53
import strategy54 as s
import team_mc
import team_vision


class Strategy54(unittest.TestCase):
    def setUp(self):
        self.target = dict(kind="gather", at=dict(x=0, y=8, z=-3), distance=5,
                           name="oak_log", visible=False, pathCheck={"status":"noPath"})
        self.state = dict(pos=dict(x=.5,y=4,z=.5), yaw=0, options=[self.target])

    def test_local_search_is_not_a_global_conclusion(self):
        info, = s.approach_info(self.state)
        self.assertEqual((info["方位"],info["相对高度"],info["预检"]), ("前",4,"局部搜索未找到路线"))
        for status, label in [("incomplete","预算内未搜完"),("unknown","未证实"),("found","搜到抵达路线")]:
            self.target["pathCheck"] = dict(status=status,steps=6)
            info, = s.approach_info(dict(self.state, yaw=math.pi/2))
            self.assertEqual((info["方位"], info["预检"]), ("右",label))
            self.assertEqual(info.get("路径段数"), 6 if status=="found" else None)
        self.target["visible"]=True
        self.assertFalse(s.approach_info(self.state))

    def test_bijection(self):
        options=["手持 x（背包已有3）","手持 x","采集 oak_log 距离5格需接近","等待观察"]
        facts=dict(s.geometry(self.state),可选目的地=options[:-1],inventory={"x":3})
        definition={"properties":{"text":{"enum":options}}}
        display=s.presentation(facts,definition)
        self.assertEqual(list(display.values()),options)
        self.assertEqual(list(display),definition["properties"]["text"]["enum"])
        self.assertIn("高差+4格",list(display)[2])
        self.assertIn("局部搜索未找到路线",list(display)[2])
        self.assertEqual(len(facts["可选目的地"]),3)

    def test_citation_and_decoding(self):
        dest="采集 oak_log 距离5格需接近"
        node=dict(id="n11.0",condition="test",claim="example",goal="goal")
        state=dict(s.geometry(self.state),gameMode="survival",health=7,
                   知识库参考=dict(nodes=[node]),可选目的地=[dest])
        source=copy.deepcopy(state)
        with tempfile.TemporaryDirectory() as td, patch.object(team_vision,"log"), patch.dict(os.environ,AUTOPLAY_QWEN="1"):
            frame=Path(td)/"test"
            frame.touch()
            for reference,expected in [("n11.0","n11.0"),("n11.0 | test → goal","n11.0"),
                                       ("none","none"),("n11.00","none")]:
                def propose(body, **kwargs):
                    props=body["response_format"]["json_schema"]["schema"]["properties"]["A"]["properties"]
                    self.assertEqual(props["node"]["enum"],["none","n11.0"])
                    label=props["text"]["enum"][0]
                    self.assertIn("高差",label)
                    return {"A":dict(text=label,evidence="test",node=reference,verify="v",fallback="f")}
                with patch("qwen_planner.send_plan",side_effect=propose):
                    role=team_vision.assignments("minecraft",{"A":frame},{"A":state},[],
                                                 "test",destinations={"A":[dest]})["A"]
                self.assertEqual((role["text"],role["node"]),(dest,expected))
        self.assertEqual(source,state)

    def test_motion_and_life(self):
        def event(x1,x2):
            return dict(start={"A":dict(x=x1,z=1)},end={"A":dict(x=x2,z=1)},inputs={"A":1})
        there,back=event(0,2),event(2,0)
        data=s.movement_feedback([there,back],"A")
        self.assertEqual((data["水平净位移"],data["累计水平位移"]),(0,4))
        self.assertEqual(s.movement_feedback([there,event(3,4)],"A")["步数"],1)
        back["results"]={"A":{"status":"respawned"}}
        self.assertFalse(s.movement_feedback([there,back],"A"))

    def test_options_do_not_choose_a_direction(self):
        choices=s.walking_choices(dict(前=["净空"]*3,右=["可下台阶"],左=["未知"],后=["净空","头部受阻"]))
        self.assertEqual(set(choices),{"前方连续3格空地","右方低一格平台","后方连续1格空地"})
        state=dict(safety=dict(enemy="zombie",enemyDistance=7),options=[self.target])
        query=strategy53.describe(state)
        self.assertIn("7",query)
        self.assertNotIn("近身",query)
        self.assertIn("寻路",query)

    def test_actor_owns_input(self):
        role=dict(task="play",text=s.MANEUVER,verify="重新获得位移")
        with patch.object(team_vision,"assignments",return_value={"A":role}):
            chosen=team_mc.plan({"A":dict(path="unused",state=self.state)},previous=[],knowledge={})["A"]
        self.assertTrue(chosen["delegated"])
        with patch.object(team_vision,"infer_step",return_value={"action":None}) as actor:
            for image in ("one","two"):
                self.assertIsNone(team_mc.predict_step("A",dict(path=image,state=self.state),chosen,[])["action"])
            self.assertEqual([x.args[1] for x in actor.call_args_list],["one","two"])
            self.assertIn("重新获得位移",actor.call_args.args[2])

    def test_proximity_is_a_measurement(self):
        old=dict(health=15,safety=dict(enemy="test",enemyDistance=7.6))
        new=dict(health=14,safety=dict(enemy="test",enemyDistance=8.1))
        row=dict(observedRisk={"A":old},start={"A":dict(x=0,z=1)},end={"A":dict(x=1,z=1)})
        summary=s.movement_feedback([row],"A",new)
        self.assertIn(.5,summary.values())
        self.assertEqual(summary["生命变化"],-1)
        new["safety"]["enemy"]="other"
        self.assertNotIn(.5,s.movement_feedback([row],"A",new).values())

    def test_interaction_geometry(self):
        self.target["visible"]=True
        state=dict(self.state, options=[self.target,dict(self.target,kind="place")])
        observed=s.landmarks(state)
        self.assertEqual(observed["放置后的方块"]["相对脚部高度"],5)
        self.assertEqual(observed["oak_log"]["相对脚部高度"],4)
        self.assertEqual(observed["oak_log"]["向前"],3)
        self.assertNotIn("at",str(observed))

    def test_preserve_units_and_scope(self):
        node=dict(id="n2.0",condition="test",claim="example",support="observation")
        for value in (0,17,18,20):
            info=s.compact(dict(food=value,知识库参考=dict(nodes=[node])))
            self.assertEqual(info["饱食度图标数（food为点数，这里已换算）"],value/2)
            self.assertEqual(info["food"],value)
            self.assertEqual(info["知识库参考"]["n2.0"],{"前提":"test","结论":"example"})
            self.assertEqual(info["仅限本机样本的编号"],["n2.0"])

    def test_relative_route_is_observation_only(self):
        preview=dict(prefix=[[0,1,-1],[1,0,-1]],steps=21,dy=4)
        self.assertEqual(s.relative_prefix(preview,0)["开头各段"],["前 高差+1格","右前 高差+0格"])
        self.assertEqual(s.relative_prefix(preview,math.pi/2)["开头各段"][0],"右 高差+1格")
        self.target["pathCheck"]["explored"]=dict(count=45,low=-3,high=5,preview=preview)
        old=copy.deepcopy(self.state)
        facts=s.geometry(self.state)
        self.assertIn("末端相对高度",str(facts))
        self.assertIn("局部搜索未找到路线",str(facts))
        self.assertEqual(old,self.state)

    def test_occupancy_and_mode_retrieval(self):
        points = [{"A":dict(x=.2,z=-.3)},{"B":dict(x=.2,z=-.3)}]
        self.assertEqual(s.visit_counts(self.state,points,"A")["前"],1)
        self.assertEqual(s.visit_counts(dict(self.state,yaw=math.pi/2),points,"A")["右"],1)
        action=dict(text="左方连续1格空地",route=dict(direction="左"))
        query=strategy53.describe(self.state,[dict(roles={"A":action})],"A")
        self.assertNotIn("自主短时机动",query)
        self.assertIn(action["text"],query)

    def test_hold_is_model_owned_and_life_scoped(self):
        for role in (dict(urgent=True),dict(delegated=True)):
            held=dict(held=["moving"])
            self.assertTrue(s.continuing_intent(role,1,held,2,2))
            self.assertFalse(s.continuing_intent(role,1,held,2,3))
            self.assertFalse(s.continuing_intent(role,0,held,2,2))
            self.assertFalse(s.continuing_intent(role,"RuntimeError",held,2,2))
            self.assertFalse(s.continuing_intent(role,1,dict(held=[]),2,2))
            self.assertFalse(s.continuing_intent(role,1,dict(held,timedOut=True),2,2))
            self.assertFalse(s.continuing_intent(dict(task="play"),1,held,2,2))

    def test_horizontal_progress_does_not_imply_climbing(self):
        def step(y,z):
            return dict(start={"A":dict(x=0,z=1,y=y)},end={"A":dict(x=0,z=1,y=z)})
        info=s.movement_feedback([step(2,3.2),step(3.2,2)],"A")
        self.assertEqual(info["各步高度变化（可能在空中）"],[1.2,-1.2])
        self.assertEqual(info["高度净变化"],0.0)

    def test_keep_observations(self):
        data={"pos":{"x":5},"inventory":{"a":1},"当前可采原木":["test"],"共用攻略":{"summary":"abc"}}
        compact=s.compact(data)
        self.assertNotIn("pos",compact)
        self.assertNotIn("当前可采原木",compact)
        self.assertEqual(compact["inventory"],data["inventory"])
        self.assertEqual(s.history([dict(inventory={},results={"A":"ok"})]),[{"results":{"A":"ok"}}])


if __name__=="__main__":
    unittest.main()
