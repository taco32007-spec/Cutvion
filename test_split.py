import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import engine
import loops


class SplitTests(unittest.TestCase):
    def test_loops(self):
        for style in ('rings','waves'):
            self.assertEqual(len(next(loops.frames(style))),360*288*3)

    def test_language_gate(self):
        with patch.object(engine,'run',return_value=bytes(4000)), patch.object(engine,'model') as model:
            model.return_value.transcribe.return_value=([],SimpleNamespace(language='ja',language_probability=.98))
            with self.assertRaises(engine.LanguageError):
                engine.speech(Path('.'),True)

    def test_bottom_loops_without_audio(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            for name,duration in [('source',3),('bottom',1)]:
                engine.run('ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=320x180',
                           '-f','lavfi','-i','sine','-t',str(duration),'-f','mp4',name,folder=d)
            self.assertTrue(engine.render(folder,'split.mp4',0,3,[(0,2,'Проверка')],True))
            tracks=json.loads(engine.run('ffprobe','-v','error','-show_streams','-of','json',
                                        'split.mp4',folder=d))['streams']
            self.assertEqual(len(tracks),2)
            self.assertEqual((tracks[0]['width'],tracks[0]['height']),(720,1280))
            self.assertAlmostEqual(float(tracks[0]['duration']),3,delta=.1)
