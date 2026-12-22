import unittest
from unittest.mock import patch
import progress


class Progress(unittest.TestCase):
    def test_idle(self):
        for jobs in ([], [{'stage':'done'}, {'stage':'error','resumable':True}]):
            self.assertIsNone(progress.status(jobs))

    def test_render(self):
        jobs=[dict(stage='queue',progress=1),dict(stage='render',progress=50,
              parts=99,clips=[{'post':'secret'}])]
        self.assertEqual(progress.status(jobs),'Монтаж · 50% · готово 1 из 99 · заданий 2')

    def test_slow_stage_then_idle(self):
        active=[dict(stage='speech',progress=12)]
        with patch.object(progress,'build_opener'), patch('builtins.print') as output, \
             patch.object(progress.json,'load',side_effect=[[],active,active,active,[],[]]), \
             patch.object(progress.time,'monotonic',side_effect=[0,20,40,140,160,180]), \
             patch.object(progress.time,'sleep',side_effect=[None]*5+[KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                progress.monitor()
            self.assertEqual(output.call_count,4)
            self.assertEqual(output.call_args_list[1].args[1],output.call_args_list[2].args[1])
