import unittest
from unittest.mock import patch

import florr_actor
import team_live
import team_vision


class ControlTests(unittest.TestCase):
    def test_guard_preserves_only_model_actions(self):
        first=('start',100,130,100,30)
        fresh=('start',101,131,100,30)
        click=dict(dx=5,dy=-4,keys=[['LB'],[]])
        def check(other, action):
            return team_vision.verified_pointer_action(first,other,[151,150],action,[800,600])
        self.assertIs(check(fresh,click),click)
        for other in [None,('cancel',100,130,100,30),('start',120,130,100,30)]:
            self.assertIsNone(check(other,click))
        for bad in [None,dict(click,dx=-51),dict(click,keys=[['Space']]),dict(click,wheel=1),
                    dict(dx=0,dy=0,keys=[])]:
            self.assertIsNone(check(fresh,bad))
        move=dict(dx=200,dy=0,keys=[])
        self.assertIs(check(fresh,move),move)

    @patch('team_live.florr_status.classify',return_value='playing')
    def test_no_continuation_on_modal_or_wait(self, classify):
        frames={'A':'frameA','B':'frameB'}
        plan=dict(roles={k:dict(task='play') for k in frames})
        self.assertTrue(team_live.can_continue(plan,frames))
        for state in ['afk','lobby','offline','unknown']:
            classify.side_effect=['playing',state]
            self.assertFalse(team_live.can_continue(plan,frames))
        classify.side_effect=None
        for task in ['wait','recover','ack','enter']:
            plan['roles']['A']['task']=task
            self.assertFalse(team_live.can_continue(plan,frames))

    def test_label_required_and_no_check_input(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest('actor requires OpenCV')
        import florr_status
        img=np.zeros((853,1384,3),dtype=np.uint8)
        img[440:485,620:765]=(70,190,80)
        self.assertIsNone(florr_actor.named_control(img,'enter','lobby','开始'))
        glyph=florr_status.labels()['start']
        h,w=glyph.shape
        img[445:445+h,640:640+w][glyph>0]=255
        self.assertIsNotNone(florr_actor.named_control(img,'enter','lobby','开始'))
        for state in ['offline','afk','unknown','playing']:
            self.assertIsNone(florr_actor.named_control(img,'enter',state,'开始'))
        self.assertIsNone(florr_actor.named_control(img,'enter','lobby','不要开始'))

    def test_experience_fill_under_overlay(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest('actor requires OpenCV')
        frame=np.zeros((160,250,3),dtype=np.uint8)
        for color in [(95,210,184),(107,239,211)]:
            frame[106:116,90:135]=color
            frame[106:116,110:117]=255
            self.assertEqual(team_live.experience_width(frame),45)

    @patch("florr_actor.menu_guard", new=lambda *args:True)
    @patch("florr_actor.Path.is_file", new=lambda *args:False)
    @patch("florr_actor.log")
    @patch("florr_actor.named_control")
    @patch("florr_status.classify")
    @patch("team_runtime.infer")
    def test_click_only_for_reverified_control(self, infer, classify, control, log):
        from unittest.mock import MagicMock
        import sys
        button=('继续',620,441,145,46)
        infer.return_value=dict(action=dict(mouse=dict(dx=-40,dy=-24),keys_33ms=[['LB'],[]]))
        live=MagicMock(pending={},feedback={},stats={'A':dict(calls=0,moves=0,attacks=0)},
                       plans=1,pointers={'A':[735,490]})
        plan=dict(strategy='solo',brief='进图',roles={'A':dict(task='recover',text='继续')})
        move=MagicMock(return_value={'A':dict(sent=True,cursor=[692,464])})
        image=MagicMock()
        image.imread.return_value.shape=(853,1384,3)
        with patch.dict(sys.modules,cv2=image):
            for state,second in [('afk',None),('unknown',None),('unknown',('继续',667,441,145,46))]:
                classify.side_effect=['unknown',state]
                control.side_effect=[button,second]
                florr_actor.turn(live,{'A':'before'},plan,lambda:{'A':'after'},move)
                move.assert_not_called()
            classify.side_effect=['unknown','unknown']
            control.side_effect=[button,button]
            florr_actor.turn(live,{'A':'before'},plan,lambda:{'A':'after'},move)
            self.assertEqual(move.call_args.args[0]['A'],
                dict(dx=-40,dy=-24,keys=[['LB'],[]],cursor=[735,490],clickOnly=True))
            self.assertEqual(infer.call_count,4)

    def test_steering_has_no_drift(self):
        action=dict(dx=-15,dy=-40,keys=[[]]*6)
        for x,y in [(500,200),(765,710)]:
            cmd=team_vision.radial_motion(action,[x,y],[1000,800])
            self.assertEqual((x+cmd['dx'],y+cmd['dy']),(485,360))
        for other in (None,dict(action,dx=0,dy=0),dict(action,keys=[['LB']])):
            self.assertIs(team_vision.radial_motion(other,[0,0],[1000,800]),other)
