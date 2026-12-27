import os
import unittest
from unittest.mock import patch

import team_web
import team_vision


class WebLibrary(unittest.TestCase):
    @patch.dict(os.environ, AUTOPLAY_QWEN='1', AUTOPLAY_KB_OTHER='off')
    @patch('team_web.qwen.send_plan')
    @patch('team_web.game_knowledge.context')
    def test_isolation(self, context, send):
        context.side_effect = [{'nodes': [{'id':'n1.0','claim':'private to planner'}]}, {}]
        state = {'A': {'score':0}}
        send.return_value = {'A': dict(task='play', text='接近目标', node='n1.0',
                                       verify='距离缩短', fallback='绕开障碍')}
        for expected in ('n1.0','none'):
            role = team_web.plan('other', {'A': __file__}, state, [])['A']
            self.assertEqual(role['node'], expected)
            self.assertEqual(team_vision.objective(role), '接近目标')
            request = send.call_args.args[0]
            schema = request['response_format']['json_schema']['schema']['properties']['A']
            self.assertEqual(set(schema['required']), set(schema['properties']))
            self.assertEqual('n1.0' in schema['properties']['node']['enum'], expected!='none')
            self.assertEqual('private to planner' in str(request['messages'][-1]), expected!='none')
        self.assertEqual(state, {'A': {'score':0}})
        self.assertEqual(send.return_value['A']['node'], 'n1.0')

    def test_cursor_on_grid(self):
        before = dict(done=False, cell=0, score=1, cursor=[1, 2], lit=[2])
        after = dict(before, cursor=[9, 3])
        self.assertEqual(team_web.stalled_steps(1, before, after, False), 2)
        for key, value in [('cell',1), ('lit',[1]), ('score',0), ('done',True)]:
            self.assertEqual(team_web.stalled_steps(1, before, dict(after, **{key:value}), True), 0)

    @patch.dict(os.environ, AUTOPLAY_QWEN='1', clear=True)
    @patch('team_web.game_knowledge.context', return_value={'nodes':[]})
    @patch('team_web.qwen.send_plan', return_value={'A':dict(task='play', text='接近目标')})
    def test_unconfigured(self, send, context):
        team_web.plan('other', {'A': __file__}, {}, [])
        schema=send.call_args.args[0]['response_format']['json_schema']['schema']
        self.assertEqual(set(schema['properties']['A']['required']), {'task','text'})
