"""Offline regression tests for HUD and Mineflayer evidence from PR #4."""
import os
import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import game_context
import team_mc as mc
import web_agent as web


@patch.dict(os.environ, AUTOPLAY_QWEN='1', AUTOPLAY_RESEARCH='0')
class WebProgressTests(unittest.TestCase):
    def play(self, frames, controls, goal='达到100分'):
        hud = iter(frames)
        def observe(space, request, env):
            Path(request['frame']).write_bytes(b'same frame')
            sent = ['LB'] if request.get('action') else []
            return dict(cursor=[20,20], applied=sent, ignored=[], hud=next(hud))

        plans = [dict(system='观察画面', task='点亮目标', mission='提高得分', assessment='待核实',
                      evidence='分数增加', stage=stage, control=control, answer='无',
                      route='点亮目标', sources='无') for control, stage in controls]
        action = dict(keys_33ms=[['LB']], mouse=dict(dx=1,dy=2,wheel=1))
        with TemporaryDirectory() as folder, patch('qwen_planner.CACHE', Path(folder)), \
                patch('qwen_planner.send_plan', side_effect=plans) as planner, \
                patch('web_agent.browser_step', side_effect=observe) as browser, \
                patch('models.decide', return_value=dict(action=action)) as actor:
            result = web.play(dict(name='test',id='test'), 'https://example.invalid',
                              len(controls), goal, 'test', {}, Path(folder))
            self.actions = [call.args[1]['action'] for call in browser.call_args_list[1:]]
            self.planner = planner
            self.actor = actor
            return result

    def test_only_unique_absolute_scores(self):
        for goal in ('再得100分', '躲避30秒，得100分', '100分或以上再继续', 'score > 100'):
            self.assertIsNone(web.score_acceptance(goal, 'SCORE 100'))
        for hud in ('HIGH SCORE 100', 'HITS 100', 'SCORE 100\nSCORE 0', 'SCORE 100.5',
                    'SCORE 100 / 200', 'SCORE 100%', 'SCORE 100秒', '最高得分100'):
            with self.subTest(hud=hud):
                self.assertIsNone(web.score_acceptance('达到100分', hud)['complete'])
        self.assertTrue(web.score_acceptance('得分至少100分', 'TIME 5\xa0 SCORE 102')['complete'])
        self.assertTrue(web.score_acceptance('score >= 100', '积分：100')['complete'])
        self.assertTrue(web.score_acceptance('达到100分', '得分：102分')['complete'])
        self.assertFalse(web.score_acceptance('100分', 'SCORE: 0 remaining time 119')['complete'])

    def test_initial_frame_can_finish_without_actor_or_planner(self):
        result = self.play(['SCORE 100'], [('native','start')], '[save=first] 达到100分')
        self.assertEqual((result['stopped'], result['steps'], result['inputs']), ('得分目标已达成',0,0))
        self.actor.assert_not_called()
        self.planner.assert_not_called()

    def test_done_and_wait_do_not_authorize_input_even_if_advance_is_rejected(self):
        result = self.play(['SCORE 0']*4, [('done','start'), ('wait','advance'), ('native','continue')])
        self.assertEqual(self.actions[:2], [{},{}])
        self.assertEqual(self.actions[2], dict(keys_33ms=[['LB']], mouse=dict(dx=1,dy=2,wheel=1)))
        self.actor.assert_called_once()
        self.assertEqual((result['stopped'], result['nativeSteps'], result['inputs']), ('steps',1,1))
        prompt = self.planner.call_args_list[0].args[0]['messages'][-1]['content'][0]['text']
        self.assertIn('"acceptance":{"target":100,"observed":0,"complete":false}', prompt)

    def test_final_frame_distinguishes_loss_from_pass(self):
        for hud, reason, complete in [('SCORE 100','得分目标已达成',True),
                                      ('SCORE 20\nGAME OVER','GAME OVER',False)]:
            with self.subTest(hud=hud):
                result = self.play(['SCORE 0\nAvoid game over!', hud], [('native','start')])
                self.assertEqual((result['stopped'], result['nativeSteps']), (reason,1))
                self.assertIs(result['acceptance']['complete'], complete)

    def test_bundled_game_endings(self):
        for hud in ('BOOM — 踩到雷了', 'CLEAR — 全部安全格已翻开', 'ALL CLEAR — 全部关灯', '全部停靠完成'):
            with self.subTest(hud=hud):
                self.assertNotEqual(self.play([hud], [], '通关')['stopped'], 'steps')
        self.assertEqual(self.play(['全部关卡完成后领奖'], [], '通关')['stopped'], 'steps')


class RouteProgressTests(unittest.TestCase):
    def test_requires_matching_applied_movement(self):
        for direction, key in zip('前后左右', ('forward','back','left','right')):
            receipts = [dict(applied=[dict(look=[0,5]),dict(held=['jump',key])])]
            self.assertTrue(mc.route_attempted(dict(direction=direction), receipts))
        for route in (None, {}, dict(kind='gather'), dict(direction='未知')):
            self.assertFalse(mc.route_attempted(route, receipts))
        for failed in (None, [None], [dict(applied=None)], [dict(ok=False,applied=[dict(held=['forward'])])]):
            self.assertFalse(mc.route_attempted(dict(direction='前'), failed))
        for applied in ([], [dict(look=[8,0])], [dict(held=['back'])],
                        [dict(held=['forward','back'])], [dict(held='forward')]):
            self.assertFalse(mc.route_attempted(dict(direction='前'), [dict(applied=applied)]))

    def test_only_acknowledged_attempts_block_the_same_bot(self):
        pos = dict(x=2,y=4,z=1)
        state = dict(pos=pos, yaw=0)
        role = dict(task='play', route=dict(direction='前',climb=False))
        event = dict(start=dict(A=pos), end=dict(A=pos), heading=dict(A=0),
                     roles=dict(A=role), inputs=dict(A=1))
        attempted = dict(event, attempted=dict(A=True))
        for unconfirmed in (event, dict(event,attempted=dict(B=True)), dict(event,attempted=dict(A=False))):
            self.assertEqual(mc.blocked_directions([attempted,unconfirmed], 'A', state), set())
            self.assertIsNone(mc.last_direction([dict(unconfirmed,end=dict(A=dict(pos,z=0)))], 'A'))
        self.assertEqual(mc.blocked_directions([attempted]*2, 'A', state), {'前'})
        moved = dict(attempted, end=dict(A=dict(pos,z=0)))
        self.assertEqual(mc.last_direction([moved], 'A', 0), '前')
        self.assertIsNone(mc.last_direction([moved], 'A', 1))

    def test_walk_reuse_and_saved_evidence_come_from_receipts(self):
        role = dict(task='play',text='前方连续3格空地',route=dict(direction='前',climb=False))
        blocks = [dict(x=0,y=y,z=z,name='air' if y>=0 else 'stone')
                  for z in (-1,-2,-3) for y in (-1,0,1)]
        def capture(path):
            path.write_bytes(b'frame')
            state = dict(pos=dict(x=0,y=64,z=next(positions)), yaw=next(headings), health=20, blocks=blocks)
            return dict(path=str(path),state=state)

        for item, attempted, yaw in ((dict(look=[1,0]),False,0), (dict(held=['forward']),True,0),
                                     (dict(held=['forward']),True,.12)):
            positions = iter([0,-1,-2])
            headings = iter([0,yaw,yaw])
            bot = Mock()
            bot.render_view.side_effect = capture
            bot.apply.return_value = [dict(applied=[item])]
            with self.subTest(item=item,yaw=yaw), patch('team_runtime.session', return_value=nullcontext({})), \
                    patch('team_runtime.check_memory'), patch('mc_controller.start',return_value=bot), \
                    patch('mc_guide.guide_snapshot', return_value=None), patch('team_mc.publish_view'), \
                    patch('team_mc.visited', return_value=[]), patch('team_vision.log') as log, \
                    patch('team_vision.predict',return_value=dict(action=dict(keys_33ms=[['w']]))), \
                    patch('team_mc.plan',return_value=dict(A=role)) as plan, patch.dict(os.environ,{game_context.ENV:'{}'}):
                result = mc.run(1,2,12345)
                self.assertEqual(plan.call_count, 1 if attempted and not yaw else 2)
                self.assertEqual(log.call_args.args[0]['attempted'], dict(A=attempted))
                self.assertEqual((result['inputs'], result['perRole']), (2,dict(A=2)))
                context = game_context.GameContext('minecraft')
                context.remember(result)
                with patch.dict(os.environ, context.environment({})):
                    saved, = game_context.previous('minecraft')
                self.assertEqual(saved['attempted'], dict(A=attempted))
                self.assertEqual((saved['start']['A']['z'], saved['end']['A']['z']), (-1,-2))
                self.assertEqual(saved['heading'], dict(A=yaw))
                bot.stop.assert_called_once()
