import unittest
from unittest.mock import patch
import florr_actor

class ButtonTests(unittest.TestCase):
    @patch('florr_actor.Path.is_file',return_value=True)
    @patch('florr_actor.team_vision.predict_button')
    @patch('florr_actor.team_runtime.infer')
    def test_only_verified_model_packet(self,infer,native,enabled):
        control=('开始',60,20,40,30)
        for dx,key,expected in [(40,'LB',True),(10,'LB',False),(40,'RB',False),(40,'',False)]:
            p=dict(action=dict(mouse=dict(dx=dx,dy=0),keys_33ms=[[key] if key else []]),diagnostics=dict(buttonHead=226))
            infer.return_value=p
            native.reset_mock()
            feedback={}
            out=florr_actor.menu_step('A','full.png',control,[30,30],[160,90],True,feedback)
            infer.assert_called_with('A','full.png','开始',button=True)
            if expected:
                native.assert_not_called()
                self.assertIs(out['action'],p['action'])
            else:
                native.assert_called_once_with('A','full.png','开始',retry=True)
    @patch('florr_actor.Path.is_file',return_value=True)
    @patch('florr_actor.team_vision.predict_button')
    @patch('florr_actor.team_runtime.infer',side_effect=TimeoutError())
    def test_unavailable_head_falls_back(self,infer,native,enabled):
        result=florr_actor.menu_step('A','full.png',('继续',1,1,20,20),[2,2],[60,60],False,{})
        self.assertIs(result,native.return_value)
