"""Invariant checks on toy rows, no game input."""
import unittest
from reward55 import credit, potential
class RewardCheck(unittest.TestCase):
    def row(self,t,**kwargs):
        return dict(dict(seconds=t,action='move',input=1,error=0,receipt='',move=1,gain=0,spent=0,
                    empty_packet=0,enemy_after=None,wood_before=20,wood_after=20),**kwargs)

    def test_respawn_does_not_cancel_death(self):
        rows=[self.row(0,enemy_after=1),self.row(10,wood_after=200,receipt='respawn')]
        self.assertLess(credit(rows,1,30)['reward'],0)
        self.assertFalse(credit(rows,0,30)['clear'])

    def test_repeat_and_wait_are_distinct(self):
        idle=[self.row(t,input=0,move=0,empty_packet=1) for t in (0,10,20)]
        self.assertLess(credit(idle,0,30)['reward'],0)
        self.assertEqual(credit([dict(r,action='wait') for r in idle],0,30)['reward'],0)
        self.assertEqual(credit([dict(r,move=1) for r in idle],0,30)['reward'],0)

    def test_consume_and_recollect_is_not_progress(self):
        rows=[self.row(0,wood_after=19,spent=1),self.row(10,wood_before=19,gain=1)]
        self.assertEqual(credit(rows,0,30)['reward'],0)
        self.assertGreater(potential(21),potential(20))
        self.assertAlmostEqual(potential(21)-potential(20)+potential(20)-potential(21),0)

    def test_motion_without_evidence_is_neutral(self):
        self.assertEqual(credit([self.row(t) for t in range(10)],0,30)['reward'],0)
        rows=[self.row(2,enemy_after=1),self.row(10,enemy_after=6),self.row(15,enemy_after=7)]
        self.assertTrue(credit(rows,0,30)['clear'])
        self.assertFalse(credit(rows,1,30)['clear'])
        self.assertFalse(credit(rows[:2],0,30)['clear'])
