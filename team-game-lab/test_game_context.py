import os
import unittest
from unittest.mock import patch

import game_context
import team_mc
import team_web


class TestGameContext(unittest.TestCase):
    def test_history_is_bounded_and_job_local(self):
        job = game_context.GameContext('minecraft')
        for n in range(5):
            job.remember(dict(game='minecraft', inputs=n, image='private'))
        with self.assertRaises(ValueError):
            job.remember(dict(game='florr'))
        base = {'FOO':'1'}
        with patch.dict(os.environ, job.environment(base)):
            self.assertEqual(game_context.previous('minecraft'), [dict(inputs=n) for n in (2,3,4)])
            self.assertEqual(game_context.previous('florr'), [])
        self.assertEqual(base, {'FOO':'1'})
        self.assertEqual(game_context.GameContext('minecraft').rounds, [])

    @patch('team_mc.qwen.send_plan')
    def test_one_request_per_game(self, send):
        job = game_context.GameContext('minecraft')
        job.remember(dict(game='minecraft', score='mc-only'))
        frames = dict.fromkeys('ABCDEF', __file__)
        send.side_effect = [dict.fromkeys(frames,'explore'), {'A':'hold','B':'play'}]
        with patch.dict(os.environ, job.environment({'AUTOPLAY_QWEN':'1'})):
            team_mc.plan({k:dict(path=v,mode='offscreen',state={}) for k,v in frames.items()})
            team_web.plan('lights', {'A':__file__, 'B':__file__})
        self.assertEqual(send.call_count, 2)
        mc, web = [c.args[0]['messages'][-1]['content'] for c in send.call_args_list]
        self.assertIn('mc-only', mc[0]['text'])
        self.assertNotIn('mc-only', web[0]['text'])
        self.assertEqual(sum(x['type']=='image_url' for x in mc), 6)
        self.assertEqual(sum(x['type']=='image_url' for x in web), 2)
