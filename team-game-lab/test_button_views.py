"""Simulate menu inference with local PNGs. No browser, weights or HTTP server."""
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

import action_memory
import florr_actor
import team_runtime


class ButtonViews(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('pathlib.Path.home', return_value=self.home))
        self.raw = self.home/'capture.A.png'
        self.frame = self.raw.with_suffix('.pointer.png')
        self.original = np.full((90, 160, 3), (150, 128, 69), dtype=np.uint8)
        self.overlay = self.original.copy()
        florr_actor.draw_cursor(self.overlay, (34, 33))
        self.assertTrue(cv2.imwrite(str(self.raw), self.original))
        self.assertTrue(cv2.imwrite(str(self.frame), self.overlay))
        self.directory = self.home/'.dsh/team-game/training/visual_actions'
        self.directory.mkdir(parents=True)
        for flag in ('enabled', 'glyph_enabled', 'glyph31_enabled'):
            (self.directory/flag).touch()
        buttons = self.directory.parent/'buttons226'
        buttons.mkdir()
        (buttons/'enabled').touch()
        mlx = ModuleType('mlx')
        mlx.nn = ModuleType('mlx.nn')
        mlx.nn.Module = object
        mlx.core = ModuleType('mlx.core')
        self.link = Mock()
        self.link.predict.return_value = (None, dict(reader='link29', reason='low'))
        self.new, self.old = Mock(), Mock()
        for module, name in [(self.new, 'glyph31'), (self.old, 'glyph30')]:
            module.action.return_value = (dict(act=True, dx=8, dy=2), dict(reader=name))
        self.enterContext(patch.dict(sys.modules, {
            'mlx': mlx, 'mlx.nn': mlx.nn, 'mlx.core': mlx.core, 'mlx_vlm': Mock(),
            'word_actor': self.new, 'glyph_actor': self.old, 'link_reader': self.link,
        }))
        import button_actor
        self.buttons = button_actor
        self.cursor = object()
        self.enterContext(patch.object(button_actor, 'weights', return_value=(None, None, self.cursor)))
        self.enterContext(patch.object(button_actor, 'propose', return_value=None))

    def test_exact_overlay_and_clipped_cursor(self):
        for background in (0, 100, 255):
            raw = np.full_like(self.original, background)
            cv2.imwrite(str(self.raw), raw)
            for pos in [(0, 0), (33, 22), (148, 79), (14, 23)]:
                with self.subTest(background=background, pos=pos):
                    marked = raw.copy()
                    florr_actor.draw_cursor(marked, pos)
                    cv2.imwrite(str(self.frame), marked)
                    view = self.buttons._text_view(self.frame, marked, self.raw)
                    np.testing.assert_array_equal(view, raw)

    def test_mismatch_and_wrong_strokes_keep_single_view(self):
        for y, x in [(0, 0), (32, 33), (40, 43), (89, 159)]:
            marked = self.overlay.copy()
            marked[y,x,0] ^= 1
            cv2.imwrite(str(self.frame), marked)
            self.assertIs(self.buttons._text_view(self.frame, marked, self.raw), marked)
        marked = self.original.copy()
        marked[20:35, 40:54] = 255
        for bad in [marked, self.original, self.overlay[:-1]]:
            self.assertIs(self.buttons._text_view(self.frame, bad, self.raw), bad)
        cv2.imwrite(str(self.frame), self.overlay)
        wrong = self.original.copy()
        wrong[0,0,2] ^= 1
        cv2.imwrite(str(self.raw), wrong)
        _, meta = self.buttons.propose_menu(None, self.frame, '确定', raw_frame=self.raw)
        self.assertFalse(meta['splitFrame'])
        args = self.new.action.call_args.args
        self.assertIs(args[2], args[3])
        self.raw.write_bytes(b'broken')
        self.assertIs(self.buttons._text_view(self.frame, self.overlay, self.raw), self.overlay)

    def test_explicit_sibling_only(self):
        elsewhere = self.home/'other'/self.raw.name
        elsewhere.parent.mkdir()
        elsewhere.write_bytes(self.raw.read_bytes())
        other = self.home/'other.png'
        other.write_bytes(self.raw.read_bytes())
        for wrong in [None, self.home/'missing.png', other, elsewhere, self.frame]:
            self.assertIsNone(team_runtime.paired_button_paths(self.frame, wrong))
            self.assertIs(self.buttons._text_view(self.frame, self.overlay, wrong), self.overlay)
        self.raw.unlink()
        self.raw.symlink_to(elsewhere)
        self.assertIsNone(team_runtime.paired_button_paths(self.frame, self.raw))

    def test_only_new_words_see_verified_clean_capture(self):
        result, meta = self.buttons.propose_menu(None, self.frame, '确定', raw_frame=self.raw)
        self.assertEqual(result['mouse']['dx'], 8)
        self.assertEqual(meta['reader'], 'glyph31')
        self.assertTrue(meta['splitFrame'])
        self.new.load.assert_called_once_with(self.directory/'glyph31.safetensors')
        self.old.load.assert_not_called()
        args = self.new.action.call_args.args
        self.assertIs(args[1], self.cursor)
        self.assertEqual(args[4], '确定')
        self.assertEqual(self.new.action.call_args.kwargs, {'threshold': .995})
        np.testing.assert_array_equal(args[2], self.original)
        np.testing.assert_array_equal(args[3], self.overlay)
        self.assertIs(self.link.predict.call_args.args[1], args[3])
        _, meta = self.buttons.propose_menu(None, self.frame, '确定')
        self.assertFalse(meta['splitFrame'])
        self.assertIs(self.new.action.call_args.args[2], self.new.action.call_args.args[3])

    def test_legacy_and_missing_weights_always_use_marked_image(self):
        self.new.load.side_effect = FileNotFoundError()
        _, meta = self.buttons.propose_menu(None, self.frame, '确定', raw_frame=self.raw)
        self.assertEqual(meta['reader'], 'glyph30')
        self.assertEqual(meta['glyph31Error'], 'FileNotFoundError')
        (self.directory/'glyph31_enabled').unlink()
        _, meta = self.buttons.propose_menu(None, self.frame, '确定', raw_frame=self.raw)
        self.assertEqual(meta['reader'], 'glyph30')
        self.new.load.assert_called_once()
        self.assertEqual(self.old.action.call_count, 2)
        for args, kwargs in self.old.action.call_args_list:
            self.assertIs(args[2], args[3])
            np.testing.assert_array_equal(args[2], self.overlay)
        (self.directory/'glyph_enabled').unlink()
        (self.directory/'glyph31_enabled').touch()
        self.buttons.propose_menu(None, self.frame, '确定', raw_frame=self.raw)
        self.assertEqual(self.old.action.call_count, 2)
        self.new.load.assert_called_once()

    @patch('team_runtime.listener', return_value=123)
    @patch('compact_act_server.check_memory')
    @patch('models.http_json')
    def test_transport_to_worker_and_legacy_single_view(self, http, memory, listener):
        server = SimpleNamespace(infer=Mock(), MODEL=SimpleNamespace(vision_tower=object()))
        action_memory.install(server, None)
        def local_call(url, payload, timeout):
            self.assertEqual(payload['history'], [])
            self.assertEqual(payload['mode'], 'Button226')
            self.assertEqual(payload['instruction'], '确定')
            return server.infer(payload['frames'], payload['instruction'], payload['history'],
                                payload['maxTokens'], payload['mode'], 0)
        http.side_effect = local_call
        token = team_runtime._active.set({'A': dict(port=8909, pid=123, steering=True)})
        self.addCleanup(team_runtime._active.reset, token)
        args = ('A', self.frame, ('确定', 32, 30, 50, 20), [34, 33], [160, 90], False)
        result = florr_actor.menu_step(*args, {}, raw_frame=self.raw)
        expected = [str(self.raw.resolve()), str(self.frame.resolve())]
        self.assertEqual(http.call_args.args[1]['frames'], expected)
        self.assertTrue(result['diagnostics']['splitFrame'])
        self.assertEqual(result['diagnostics']['buttonHead'], 226)
        self.assertTrue(memory.called)
        result = florr_actor.menu_step(*args, {})
        self.assertEqual(http.call_args.args[1]['frames'], expected[1:])
        self.assertFalse(result['diagnostics']['splitFrame'])
        self.raw.unlink()
        result = florr_actor.menu_step(*args, {}, raw_frame=self.raw)
        self.assertEqual(http.call_args.args[1]['frames'], expected[1:])
        self.assertFalse(result['diagnostics']['splitFrame'])

    @patch('team_runtime.infer')
    @patch('team_vision.predict_button')
    def test_alternate_still_needs_menu_verification(self, native, infer):
        bad = dict(mouse=dict(dx=-20, dy=0), keys_33ms=[['LB']])
        self.link.predict.return_value = (bad, dict(reader='link29'))
        packet, info = self.buttons.propose_menu(None, self.frame, '确定', raw_frame=self.raw)
        self.assertIs(packet, bad)
        infer.return_value = dict(action=packet, diagnostics=dict(info,buttonHead=226))
        args = ('A', self.frame, ('确定', 32, 30, 50, 20), [34,33], [160,90], False)
        feedback = {}
        accepted = florr_actor.menu_step(*args, feedback, raw_frame=self.raw)
        self.assertEqual(feedback['reader'], 'glyph31')
        self.assertTrue(feedback['splitFrame'])
        self.assertIs(accepted['action'], info['alternate']['action'])
        for cmd in [bad, dict(keys_33ms=[['RB']]), dict(keys_33ms=[['Shift']])]:
            info['alternate']['action'] = cmd
            self.assertIs(florr_actor.menu_step(*args, {}), native.return_value)
