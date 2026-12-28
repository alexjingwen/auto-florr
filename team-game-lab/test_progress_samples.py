from unittest import TestCase
from pathlib import Path
import tempfile
import json
import florr_actor
import team_mc
import team_vision


class ProgressTests(TestCase):
    def test_move_requires_same_life_and_health(self):
        before=dict(pos=dict(x=1,z=1),health=20,life=2)
        after=dict(before,pos=dict(x=2,z=1))
        cmd=dict(keys=[['w']])
        self.assertEqual(team_mc.travel_evidence(before,after,cmd)['displacement'],1)
        for end in [before,dict(after,health=19),dict(after,life=3),dict(after,pos=None)]:
            self.assertIsNone(team_mc.travel_evidence(before,end,cmd))
        self.assertIsNone(team_mc.travel_evidence(before,after,dict(keys=[['LB']])))

    def test_menu_requires_actual_change(self):
        check=florr_actor.menu_evidence
        data=dict(insideBefore=False,insideAfter=True,clicked=False)
        self.assertEqual(check('enter',data,'lobby')['kind'],'pointer_entry')
        data.update(clicked=True)
        self.assertIsNone(check('enter',data,'lobby'))
        self.assertIsNone(check('enter',data,'afk'))
        self.assertEqual(check('enter',data,'playing')['kind'],'transition')

    def test_exact_input_is_retained_and_quarantined(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'reused.png'
            path.write_bytes(b'after')
            result=dict(raw='raw',actor_prompt='goal',action=dict(mouse=dict(dx=0,dy=0),keys_33ms=[['W']]))
            for _ in range(2):
                team_vision.review_sample('minecraft','A',{},result,b'before',path,1,
                                          root=Path(temp),evidence=dict(kind='travel'))
            f,=Path(temp).glob('*/sample.json')
            self.assertFalse(json.loads(f.read_text())['eligible_for_imitation'])
            self.assertEqual(f.with_name('actor.png').read_bytes(),b'before')
