import os
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
from contextlib import closing

import game_knowledge as kb
import strategy53 as s
import topics53 as t
import observations53 as obs
from knowledge_intake53 import article
from publish53 import publish
from learn53 import grounded


class Strategy(unittest.TestCase):
    @patch("team_runtime.check_memory")
    def test_inventory_and_site(self, _memory):
        from unittest.mock import Mock
        import team_mc as mc

        item = dict(kind="place", name="furnace", at=dict(x=1, y=5, z=2))
        st = dict(
            options=[item],
            inventory=[["furnace", 1]],
            workstation="crafting_table",
            health=4,
            gameMode="survival",
            life=2,
        )
        text, route = next(iter(mc.planning_offers(st).items()))
        role = dict(task="play", text=text, route=route)
        bot = Mock()
        for fresh in (
            dict(st, inventory=[]),
            dict(st, options=[dict(item, at={"x": 2})]),
            dict(st, life=3),
        ):
            bot._request.return_value = {"data": fresh}
            self.assertIsNone(mc.verified_interaction(bot, st, role))
            bot.perform.assert_not_called()
        bot._request.return_value = {"data": st}
        mc.verified_interaction(bot, st, role)
        bot.perform.assert_called_once_with(0)
        self.assertFalse(mc.planning_offers(dict(st, inventory=[])))
        self.assertFalse(mc.planning_offers(dict(st, options=[dict(item, at=None)])))

    def test_capacity_statement(self):
        import team_mc as mc

        st = dict(
            options=[dict(kind="place", name="block", at={"x": 2})],
            capacity=dict(free=0),
        )
        for pairs, expected in [
            ([1], "可空一格"),
            ([6], "不腾空格"),
            ([2, 4], "不腾空格"),
        ]:
            st["inventory"] = [["block", n] for n in pairs]
            self.assertIn(expected, next(iter(mc.interactions(st))))
        st["inventory"] = [["block", 1], ["block", 12]]
        self.assertNotIn("可空一格", next(iter(mc.interactions(st))))

    def test_failures(self):
        fail = dict(
            plannerSeconds=4.2,
            results={
                "A": dict(
                    status=dict(
                        kind="gather",
                        name="wood",
                        ok=False,
                        detail="Took to long to decide path to goal!",
                    ),
                    delta={},
                )
            },
        )
        self.assertEqual(
            s.prior_outcome([fail], "A")["未获收益的尝试"][0]["回执"], "寻路决策超时"
        )
        self.assertEqual(s.prior_outcome([fail], "B"), {"近期规划耗时秒": 4.2})
        self.assertNotIn(
            "未获收益的尝试",
            s.prior_outcome([fail, dict(results={"A": {"status": "respawned"}})], "A"),
        )
        fail["results"]["A"]["delta"] = {"wood": 1}
        self.assertNotIn("未获收益的尝试", s.prior_outcome([fail], "A"))

    def test_selective(self):
        old = {"condition": "高处坠落", "claim": "落地可能受伤"}
        other = {"condition": "丢失食物", "claim": "等待"}
        state = {"options": [{"support": True, "below": {"depth": 23}}]}
        self.assertEqual(s.rank([other, old], s.describe(state)), [old])
        self.assertEqual(s.rank([old], "  "), [])
        self.assertEqual(s.rank([old], "木材"), [])

    def test_parallel_needs(self):
        nodes = [
            dict(condition=c, claim="")
            for c in [
                "近身攻击",
                "近身攻击",
                "近身攻击",
                "近身攻击",
                "饱食度恢复",
                "食物来源",
                "物品栏堆叠",
            ]
        ]
        query = s.describe(
            dict(safety={"enemy": "zombie"}, food=17, health=4.3, capacity={"free": 0})
        )
        self.assertEqual(
            [x["condition"] for x in s.rank(nodes, query, 4)],
            ["近身攻击", "饱食度恢复", "食物来源", "物品栏堆叠"],
        )

    def test_state(self):
        state = dict(capacity=dict(free=0), safety=dict(enemy="skeleton"))
        q = s.describe(state, [dict(inputs=0, perRole={"A": 0})], "A")
        for token in ("零输入", "骷髅", "堆叠"):
            self.assertIn(token, q)
        self.assertNotIn("零输入", s.describe(state, [dict(inputs=0)], "A"))

    def test_window(self):
        rows = [
            dict(
                time=i,
                game="minecraft",
                scope="g",
                roles={"A": dict(task="play", text="x")},
                inputs={"A": 0},
                start={"A": {"x": 1}},
                end={"A": {"x": 1}},
            )
            for i in range(3)
        ]
        self.assertEqual(len(list(obs.windows(rows))), 1)
        rows[1]["inputs"]["A"] = 1
        self.assertEqual(list(obs.windows(rows)), [])

    def test_body(self):
        a = "first official paragraph about mechanics"
        b = "the actual answer appears late in the article"
        html = f"<nav><p>{b}</p></nav><main><p>{a}</p><p>{b}</p></main><footer><p>{a}</p></footer>"
        self.assertEqual(article(html), [a, b])
        with patch.object(
            t,
            "fetch",
            return_value=[a] * 200 + ["Use a pickaxe to collect cobblestone."],
        ):
            self.assertIn("p201", t.paragraph("stone", None))
        with patch.object(t, "fetch", return_value=[a]):
            with self.assertRaises(ValueError):
                t.paragraph("stone", None)

    def test_reject(self):
        body = kb.request("minecraft", {}, dict(e=dict(kind="web", text="a")), "q")

        def reject(*args):
            if reject.write:
                reject.write = False
                return dict(
                    source="e",
                    claim="claim",
                    condition="condition",
                    goal="移动一个单位",
                    verify="changed",
                )
            reject.write = True
            return dict(reason="insufficient", verdict="unsupported")

        reject.write = True
        with patch("learn53.generate", side_effect=reject) as gen:
            with self.assertRaises(ValueError):
                grounded(body)
            self.assertEqual(gen.call_count, 4)

    def test_publish(self):
        with tempfile.TemporaryDirectory() as d:
            live = Path(d) / "live"
            stage = Path(d) / "stage"

            def append(db, g, name):
                source = {"a": dict(kind="web", text=name)}

                def plan(_):
                    return dict(
                        assessment="ok",
                        changes=[
                            dict(
                                op="add",
                                claim=name,
                                target="",
                                evidence=["a"],
                                related=[],
                                condition="cond",
                                verify="v",
                                goal="goal",
                                fallback="none",
                                exception="none",
                                support="documented",
                            )
                        ],
                    )

                kb.maintain(db, g, source, planner=plan, model="q")

            with closing(kb.connect(live)) as db:
                append(db, "florr", "florr")
            with closing(kb.connect(stage)) as db:
                append(db, "minecraft", "first")
            self.assertEqual(publish(stage, live)["version"], 1)
            self.assertEqual(publish(stage, live)["previous"], 1)
            self.assertEqual(kb.snapshot("florr", live)["version"], 1)
            with closing(kb.connect(live)) as db:
                append(db, "minecraft", "live2")
            with closing(kb.connect(stage)) as db:
                append(db, "minecraft", "unrelated2")
            with self.assertRaises(ValueError):
                publish(stage, live)
            self.assertEqual(
                kb.snapshot("minecraft", live)["nodes"]["n2.0"]["claim"], "live2"
            )


if __name__ == "__main__":
    unittest.main()
