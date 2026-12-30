"""Model-planning regression tests. No game connection is made."""

import unittest
from contextlib import ExitStack
from unittest.mock import patch, Mock

import team_mc as mc


class ActiveSession(unittest.TestCase):
    def setUp(self):
        self.target = dict(
            kind="gather",
            name="oak_log",
            distance=12,
            visible=False,
            at=dict(x=1, y=5, z=9),
            unsafe=True,
        )
        self.state = dict(
            gameMode="survival",
            health=0.023852,
            food=17,
            life=0,
            inventory=[["oak_log", 4], ["dirt", 5]],
            pos=dict(x=0, y=0, z=0),
            yaw=0,
            options=[self.target],
            safety=dict(enemy="skeleton", wet=False, escaping=False, night=True),
        )
        self.prior = dict(safety=dict(A=self.state["safety"]), health=dict(A=0.023852))

    def test_persistent_danger_returns_to_planner(self):
        self.assertIsNone(mc.new_emergency(dict(A=self.state), self.prior))
        self.assertIsNone(
            mc.new_emergency(dict(A=dict(self.state, health=0.01)), self.prior)
        )

    def test_new_threat_only_interrupts_on_change(self):
        first = mc.new_emergency(dict(A=self.state), {})
        self.assertTrue(first["A"]["urgent"])
        self.assertTrue(
            mc.new_emergency(
                dict(
                    A=dict(
                        self.state, safety=dict(self.state["safety"], enemy="zombie")
                    )
                ),
                self.prior,
            )
        )

    def test_death_no_longer_ends_the_batch(self):
        before = self.state
        after = dict(
            before,
            life=1,
            health=20,
            safety=dict(before["safety"], enemy=None, night=False),
        )
        actor = Mock()
        actor.render_view.side_effect = [
            dict(state=s, path="unused") for s in (before, after, after)
        ]

        def request(msg, timeout):
            return {"data": after if actor.render_view.call_count > 1 else before}

        actor._request.side_effect = request
        plan = {"A": dict(task="wait", text="复查状态")}
        with ExitStack() as stack:

            def substitute(obj, key, value=None):
                return stack.enter_context(patch.object(obj, key, return_value=value))

            substitute(mc, "admission", (False, 0))
            substitute(mc.mc_controller, "start", actor)
            substitute(mc, "publish_view")
            substitute(mc.team_runtime, "check_memory")
            substitute(mc.game_context, "previous", [self.prior])
            substitute(mc, "recent_feedback", [self.prior])
            substitute(mc, "visited", [])
            substitute(mc.qwen, "BackgroundGuide")
            substitute(mc.mc_guide, "guide_snapshot")
            substitute(mc.game_knowledge, "context", {})
            substitute(mc.game_skill, "load", ("test",))
            choose = substitute(mc, "plan", plan)
            log = substitute(mc.team_vision, "log")
            never = substitute(mc, "shelter_now", True)
            result = mc.run(1, 2, 25565)
            never.assert_not_called()
            self.assertEqual(choose.call_count, 2)
            events = [c.args[0] for c in log.call_args_list if "scope" in c.args[0]]
            self.assertEqual(events[0]["results"]["A"]["status"], "respawned")
            self.assertTrue(events[0]["results"]["A"]["inventoryUnchanged"])
            self.assertEqual(result["inventory"]["A"], before["inventory"])
            self.assertNotIn("保护", result["scoreLabel"])
        actor.stop.assert_called_once()

    @patch("team_runtime.check_memory")
    def test_inventory_operations_follow_the_live_offer(self, _):
        for action in [
            dict(kind="equip", name="wooden_sword"),
            dict(kind="equip", name="wooden_pickaxe"),
            dict(kind="wear", name="iron_helmet", slot="head"),
            dict(kind="eat", name="rotten_flesh"),
        ]:
            with self.subTest(action=action):
                state = dict(
                    self.state,
                    inventory=[[action["name"], 1]],
                    selected="wooden_axe",
                    options=[self.target, action],
                )
                label, route = next(
                    (k, r)
                    for k, r in mc.planning_offers(state).items()
                    if r["kind"] == action["kind"]
                )
                self.assertEqual(route["index"], 1)
                role = dict(task="play", text=label, route=route)
                self.assertTrue(mc.native_option(role))
                bot = Mock()
                fresh = dict(state, options=[action, self.target])
                bot._request.return_value = {"data": fresh}
                mc.verified_interaction(bot, state, role)
                bot.perform.assert_called_once_with(0)

                for changed in (
                    dict(fresh, life=1),
                    dict(fresh, inventory=[]),
                    dict(fresh, options=[self.target]),
                    dict(fresh, options=[action, action]),
                    dict(fresh, options=[dict(action, slot="other")]),
                ):
                    bot._request.return_value = {"data": changed}
                    self.assertIsNone(mc.verified_interaction(bot, state, role))
                bot.perform.assert_called_once_with(0)

    def test_inventory_offers_require_actual_stock(self):
        item = "wooden_sword"
        opts = [dict(kind="equip", name=item), dict(kind="eat", name="apple")]
        state = dict(self.state, options=opts)
        self.assertFalse(mc.planning_offers(state))
        state.update(selected=item, food=20, inventory=[[item, 1], ["apple", 1]])
        self.assertFalse(mc.planning_offers(state))
        state.update(selected=None, food=16)
        self.assertEqual(len(mc.planning_offers(state)), 2)

    def test_observed_drops_and_food_reach_planner(self):
        state = dict(
            self.state,
            inventory=[["rotten_flesh", 1]],
            options=[
                dict(self.target, name="grass_block", drops=["dirt"]),
                dict(kind="eat", name="rotten_flesh", foodPoints=4),
            ],
        )
        with patch.object(mc.team_vision, "assignments", return_value={}) as ask:
            mc.plan({"A": dict(path="unused", state=state)}, previous=[], knowledge={})
            facts = ask.call_args.args[2]["A"]
            self.assertEqual(facts["本版本可能掉落物"], {"grass_block": ["dirt"]})
            self.assertEqual(facts["背包可食物及饥饿回复点数"], {"rotten_flesh": 4})
            self.assertIn("grass_block", facts["路径或目标附近发现敌人"])

    def test_night_and_damage_do_not_disable_shore(self):
        state = dict(self.state, food=2, safety=dict(self.state["safety"], wet=True))
        option = dict(
            kind="shore",
            name="dry_land",
            dx=1,
            dz=0,
            distance=2,
            at=dict(x=2, y=0, z=0),
        )
        self.assertTrue(mc.shore_ready(state, option))
        self.assertFalse(mc.shore_ready(state, dict(option, dx=-1)))
        self.assertFalse(mc.shore_ready(dict(state, health=0), option))

    def test_free_action_has_window_state_and_feedback(self):
        for window in (None, "minecraft:crafting"):
            state = dict(
                self.state,
                workstation="crafting_table",
                cursor="crafting_table",
                activeWindow=window,
            )
            history = [
                dict(inputs={"A": 0}, roles={"A": dict(task="play", text="关闭界面")})
            ]
            intent = dict(task="play", text="自由操作", evidence="查看附近环境")
            with patch.object(
                mc.team_vision,
                "assignments",
                side_effect=[{"A": intent}, {"A": dict(task="play", text="观察周围")}],
            ) as ask:
                mc.plan(
                    {"A": dict(path="unused", state=state)},
                    previous=history,
                    knowledge={},
                )
                self.assertEqual(ask.call_count, 2)
                for call in ask.call_args_list:
                    facts = call.args[2]["A"]
                    self.assertEqual(
                        facts["当前打开的交互窗口"], window or "无，当前为世界视角"
                    )
                    self.assertEqual(call.args[3][0]["inputs"]["A"], 0)
                    self.assertEqual(call.args[3][0]["goals"]["A"], "关闭界面")
                self.assertEqual(
                    ask.call_args.args[2]["A"]["本步依据"], intent["evidence"]
                )

    def test_urgent_model_can_use_native_packet(self):
        state = dict(
            self.state,
            safety=dict(self.state["safety"], enemyDirection="左后", enemyDistance=3.4),
        )
        role = mc.new_emergency(dict(A=state), {})["A"]
        packet = dict(mouse=dict(dx=8, dy=-3, wheel=1), keys_33ms=[["LB"]])
        idle = dict(action=dict(mouse={}, keys_33ms=[[] for _ in range(6)]))
        with patch.object(
            mc.team_runtime, "infer", side_effect=[idle, dict(action=packet)]
        ) as infer:
            result = mc.predict_step("A", dict(path="unused", state=state), role, [])
            self.assertEqual(infer.call_count, 2)
            self.assertIn("左后", infer.call_args.args[2])
            self.assertEqual(result["action"], packet)
            for call in infer.call_args_list:
                self.assertNotIn("steering", call.kwargs)
            self.assertEqual(mc.team_vision.packet(packet)["wheel"], 1)

    def test_urgent_invalid_reply_not_retried_as_idle(self):
        role = mc.new_emergency(dict(A=self.state), {})["A"]
        with patch.object(
            mc.team_runtime, "infer", return_value=dict(parseError=True, action=None)
        ) as infer:
            result = mc.predict_step(
                "A", dict(path="unused", state=self.state), role, []
            )
            self.assertEqual(infer.call_count, 1)
            self.assertIsNone(result["action"])

    @patch("team_runtime.check_memory")
    def test_ground_option_lists_the_surface_and_rechecks_it(self, _):
        lower = dict(name="jungle_leaves", depth=2)
        ground = dict(
            self.target,
            name="crafting_table",
            distance=0.5,
            visible=True,
            support=True,
            below=lower,
        )
        state = dict(
            self.state, options=[ground, self.target], workstation="crafting_table"
        )
        label, route = next(
            (k, r)
            for k, r in mc.planning_offers(state).items()
            if r["name"] == "crafting_table"
        )
        self.assertIn("脚下支撑", label)
        self.assertIn("2格为jungle_leaves", label)
        role = dict(task="play", text=label, route=route)
        bot = Mock()
        bot._request.return_value = {
            "data": dict(state, options=[dict(ground, below=None), self.target])
        }
        self.assertIsNone(mc.verified_interaction(bot, state, role))
        bot.perform.assert_not_called()
        bot._request.return_value = {"data": state}
        mc.verified_interaction(bot, state, role)
        bot.perform.assert_called_once_with(0)

    def test_option_and_free_control_reach_qwen(self):
        with patch.object(mc.team_vision, "assignments", return_value={}) as ask:
            mc.plan(
                {"A": dict(path="unused", state=self.state)}, previous=[], knowledge={}
            )
            goals = ask.call_args.kwargs["destinations"]["A"]
            self.assertTrue(any("oak_log" in label for label in goals))
            self.assertIn("自由操作", goals)
            self.assertNotIn("生存限制", ask.call_args.args[2]["A"])


if __name__ == "__main__":
    unittest.main()
