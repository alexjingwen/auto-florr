"""Offline checks for the observation boundaries adapted from PR #4."""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import desktop_play as dp
from stage_store import Stages


class ObserveMode(unittest.TestCase):
    def play(self, *flags, fail=False):
        with TemporaryDirectory() as td:
            out = Path(td)
            game = dict(id='minecraft:test', name='Test', kind='minecraft')
            model = dict(id='mlx:lumine2', kind='mlx', name='Lumine2')
            bridge = Mock(last_input={}, _travel=0, _escape_count=0)
            bridge.apply.return_value = [dict(type='inputResult')]
            bridge._request.return_value = dict(data=dict(inventory=[]))
            def render(path):
                if fail:
                    raise TimeoutError('missing frame')
                path.write_bytes(path.name.encode())
                return dict(mode='offscreen', path=str(path), state=dict(inventory=[]))
            bridge.render_view.side_effect = render
            response = dict(raw='prediction', action=dict(keys_33ms=[['W']], mouse=dict(dx=2,dy=3)))
            argv = ['desktop_play.py','--target',game['id'],'--controller','mineflayer',
                    '--run-id','sample','--steps','2','--mc-port','24680',*flags]
            stream = io.StringIO()
            with patch.object(dp, 'RUNS', out), patch.object(sys, 'argv', argv), \
                    patch.dict(os.environ, AUTOPLAY_QWEN='0', AUTOPLAY_RESEARCH='0'), \
                    patch.object(dp.localgames, 'scan', return_value=[game]), \
                    patch.object(dp.models, 'current', return_value=model), \
                    patch.object(dp.models, 'decide', return_value=response), \
                    patch.object(dp.mc_controller, 'available', return_value=dict(ok=True)), \
                    patch.object(dp.mc_controller, 'start', return_value=bridge), redirect_stdout(stream):
                rc = dp.main()
            self.assertEqual(rc, int(fail), stream.getvalue())
            bridge.stop.assert_called_once()
            result, = [json.loads(line[8:]) for line in stream.getvalue().splitlines() if line.startswith('SUMMARY ')]
            log = out / 'sample/steps.jsonl'
            rows = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
            return bridge, result, rows

    def test_dry_run_never_executes_or_treats_predictions_as_history(self):
        bridge, result, rows = self.play('--dry-run','--allow-control','--launch',
                                         '--instruction','[inventory:oak_log=3]')
        bridge.apply.assert_not_called()
        bridge.perform.assert_not_called()
        bridge._request.assert_not_called()
        self.assertTrue(result['dryRun'])
        self.assertEqual((result['commandsSent'], result['steps'], result['modelSteps']), (0,2,0))
        self.assertEqual(result['acceptance']['remaining'], 3)
        for row in rows:
            self.assertEqual(row['executor'], 'observe')
            self.assertEqual(row['modelKeys'], ['W'])
            self.assertEqual(row['commands'], [])
            self.assertTrue(row['observation']['observeOnly'])
            self.assertEqual(row['observation']['recent'], [])
            self.assertNotIn('acceptanceAfter',row)

    def test_failed_observation_reports_no_control(self):
        bridge, result, _ = self.play('--dry-run',fail=True)
        self.assertTrue(result['incomplete'])
        self.assertTrue(result['dryRun'])
        self.assertEqual(result['commandsSent'], 0)
        bridge.apply.assert_not_called()

    def test_normal_protocol_mode_still_dispatches(self):
        bridge, result, rows = self.play()
        self.assertFalse(result['dryRun'])
        self.assertEqual((bridge.apply.call_count, result['commandsSent']), (2,2))
        self.assertEqual(len(rows[1]['observation']['recent']),1)


class WebReview(unittest.TestCase):
    def test_unverified_decision_cannot_advance_even_on_a_changed_frame(self):
        stages = Stages(Path('.'), dict(id='test'), 'adaptive:web:test', 'win')
        for control in ('done', 'wait', 'invalid', None):
            for acceptance in ({}, {'complete':None}, {'complete':False}):
                with self.subTest(control=control,acceptance=acceptance):
                    result = dict(control=control,stage='advance')
                    prior = dict(task='one',criterion='progress')
                    stages.review(result, __file__, dict(acceptance=acceptance), prior)
                    self.assertEqual((result['control'], result['stage']), ('wait','continue'))

    def test_verified_web_result_keeps_completion(self):
        stages = Stages(Path('.'), dict(id='test'), 'adaptive:web:test', 'win')
        result = dict(control='done',stage='advance')
        stages.review(result, __file__, dict(acceptance={'complete':True}),
                      dict(task='one',criterion='progress'))
        self.assertEqual(result, dict(control='done',stage='advance'))
