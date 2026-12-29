from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import team_runtime as rt
import team_web


class RuntimeTests(unittest.TestCase):
    def test_parallel_and_isolated(self):
        barrier = threading.Barrier(3,timeout=3)
        def decide(frames, prompt, endpoint, **kwargs):
            barrier.wait()
            return Path(frames[0]).name,endpoint
        with tempfile.TemporaryDirectory() as tmp, patch('team_runtime.Path.home',return_value=Path(tmp)), \
                patch('team_runtime.listener',side_effect=lambda port:port+100), \
                patch('models.http_json',return_value=dict(ok=True,loaded=True)), \
                patch('models.decide_mlx',side_effect=decide):
            with rt.session('ABC') as workers:
                with rt.session('AB') as other:
                    self.assertEqual(other['A']['port'],8912)
                result = rt.parallel('ABC',lambda k:rt.infer(k,k+'.png','play'))
                self.assertEqual(len({v['pid'] for v in workers.values()}),3)
                for i,k in enumerate('ABC'):
                    self.assertEqual(result[k],(k+'.png',f'http://127.0.0.1:{8909+i}/act'))
            with rt.session('AB') as again:
                self.assertEqual(again['A']['port'],8909)

    def test_shared_process_refused(self):
        with tempfile.TemporaryDirectory() as tmp, patch('team_runtime.Path.home',return_value=Path(tmp)), \
                patch('team_runtime.listener',return_value=100), \
                patch('models.http_json',return_value=dict(ok=True,loaded=True)):
            with self.assertRaises(RuntimeError):
                with rt.session('AB'):
                    self.fail('duplicate worker')

    @patch('team_web.qwen.send_plan',return_value={k:dict(task='wait' if k=='B' else 'play',text=k) for k in 'ABC'})
    def test_all_views_one_request(self, request):
        with tempfile.TemporaryDirectory() as d:
            frames = {k:Path(d)/k for k in 'ABC'}
            for k,p in frames.items():
                p.write_bytes(k.encode())
            self.assertEqual(team_web.plan('lights',frames)['B']['task'],'wait')
            request.assert_called_once()
            content = request.call_args.args[0]['messages'][1]['content']
            self.assertEqual(sum(c['type']=='image_url' for c in content),3)

    def test_unrelated_keys_rejected(self):
        self.assertIsNone(team_web.command('lights',dict(action=dict(keys_33ms=[['Ctrl','w']]))))
        self.assertEqual(team_web.command('lights',dict(action=dict(mouse=dict(dx=50,dy=5)))),dict(dx=50,dy=5,keys=[]))
