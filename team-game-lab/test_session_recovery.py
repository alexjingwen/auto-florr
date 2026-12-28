import io
import json
import os
import unittest
import urllib.request
from unittest.mock import Mock, patch

import qwen_planner as qwen
import team_vision


def reply(text, reason='stop'):
    choice = dict(message=dict(content=text), finish_reason=reason)
    return io.BytesIO(json.dumps(dict(choices=[choice])).encode())


class PlanRecovery(unittest.TestCase):
    def setUp(self):
        self.body = dict(max_tokens=460, messages=[])
        self.req = urllib.request.Request('http://localhost', json.dumps(self.body).encode())

    @patch('qwen_planner.urllib.request.urlopen')
    def test_one_new_completion_for_bad_json(self, send):
        for first in (reply('{"A":"unfinished'), reply('{}','length'), io.BytesIO(b'{"choices":')):
            send.reset_mock()
            send.side_effect = [first, reply('{"A": {"text":"ok"}}')]
            result = qwen.request_plan(self.req, role_body=self.body)
            self.assertEqual(result['A']['text'], 'ok')
            self.assertEqual(send.call_count, 2)
            self.assertEqual(json.loads(self.req.data), dict(self.body,max_tokens=920))
            self.assertEqual(self.body['max_tokens'], 460)

    @patch('qwen_planner.urllib.request.urlopen')
    def test_refusal_is_not_retried(self, send):
        send.return_value = reply(None, 'content_filter')
        with self.assertRaises(qwen.InvalidPlan):
            qwen.request_plan(self.req, role_body=self.body)
        self.assertEqual(send.call_count, 1)

    @patch.dict(os.environ, AUTOPLAY_QWEN='1')
    @patch('team_vision.log')
    @patch('qwen_planner.urllib.request.urlopen')
    def test_two_incomplete_plans_wait_then_fresh_round(self, send, log):
        send.side_effect = [reply('{"A":"bad'), reply('{"A":"bad'), reply('{"A":{"task":"play","text":"ok"}}')]
        def plan():
            return team_vision.assignments('minecraft', {'A':__file__}, {'A':{}}, [], '',
                destinations={'A':['ok']})['A']
        with patch.object(qwen,'send_plan',side_effect=lambda body:qwen.request_plan(self.req, role_body=body)):
            first = plan()
            self.assertEqual((first['task'],first['decisionStatus']), ('wait','invalid_response'))
            self.assertEqual(send.call_count,2)
            log.assert_called_once()
            self.assertEqual(plan()['task'],'play')


class LateLobby(unittest.TestCase):
    @patch('florr_status.classify',side_effect=lambda p:p)
    @patch('florr_status.approve',return_value=True)
    @patch('florr_status.publish')
    @patch('florr_status.time.sleep')
    def test_only_one_start_during_slow_load(self,*mocks):
        import florr_status as fs
        start=Mock()
        frames=[dict(A='playing',B=s) for s in ['lobby']*2+['unknown']*12]
        monitor=fs.Monitor(Mock(side_effect=frames),start)
        with self.assertRaises(fs.ReentryPending):
            monitor.check()
        start.assert_called_once_with(['B'])
        self.assertEqual(monitor.attempted,{'B'})


class PointerChecks(unittest.TestCase):
    def test_goal_follows_the_button(self):
        for label in ('开始','继续','Play'):
            for x,y,direction in [(130,10,'右上'),(10,130,'左下'),(130,130,'右下'),(10,10,'左上')]:
                goal=team_vision.button_goal((label,x,y,40,30),[100,100])
                self.assertIn(label,goal)
                self.assertIn(direction,goal)
            self.assertIn('原地',team_vision.button_goal((label,95,85,40,30),[100,100]))

    def test_only_model_click_in_both_frames(self):
        b=('Play',125,10,40,30)
        action=dict(dx=30,dy=-80,keys=[['LB']])
        check=lambda c,a:team_vision.verified_pointer_action(b,c,[100,100],a,[200,200])
        self.assertIs(check(b,action),action)
        self.assertIsNone(check(('Play',180,10,40,30),action))
        self.assertIsNone(check(b,dict(action,dx=0)))
        self.assertIsNone(check(b,None))

    def test_crop_only_contains_whole_control(self):
        for x,y in [(10,10),(360,270),(750,550)]:
            control=('Play',x,y,40,30)
            self.assertIsNone(team_vision.button_view(control,[x-1,y],[800,600]))
            l,t,r,b=team_vision.button_view(control,[x+10,y+10],[800,600])
            self.assertTrue(0<=l<=x<x+40<=r<=800 and 0<=t<=y<y+30<=b<=600)
        self.assertIsNone(team_vision.button_view(('Wide',1,1,700,25),[40,10],[800,600]))

    def test_button_positions(self):
        try:
            import cv2, numpy as np
        except ImportError:
            self.skipTest("OpenCV required")
        import florr_actor as fa, florr_status as fs
        tv=team_vision
        total=0
        for h,w in [(600,800),(853,1384),(865,1396),(1080,1920)]:
            for x in [5,w//2-70,w-150]:
                for y in [10,h//2-24,h-55]:
                    img=np.zeros((h,w,3),dtype=np.uint8)
                    img[y:y+48,x:x+145]=(70,190,80)
                    m=fs.labels()['start']
                    a,b=m.shape
                    img[y+7:y+7+a,x+39:x+39+b][m>0]=255
                    control=fa.named_control(img,'enter','lobby','开始')
                    assert control==('开始',x,y,145,48), (x,y,control)
                    assert tv.button_view(control,[x+70,y+24],[w,h])
                    assert tv.verified_pointer_action(control,control,[x+70,y+24],None,[w,h]) is None
                    total+=1
        self.assertEqual(total,36)
