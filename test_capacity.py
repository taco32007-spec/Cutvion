from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import tempfile
import unittest
import json
import engine
import storage


class Capacity(unittest.TestCase):
    def test_duration_boundary(self):
        for seconds,accepted in [(3601,True),(10800,True),(10800.01,False)]:
            data=dict(streams=[dict(codec_type='video',width=1920,height=1080,duration=seconds)])
            with patch.object(engine,'run',return_value=json.dumps(data)):
                if accepted:
                    self.assertEqual(engine.inspect_video(Path('.'))[0],seconds)
                else:
                    with self.assertRaises(ValueError):
                        engine.inspect_video(Path('.'))

    def test_timestamps_cover_last_hour(self):
        segment=SimpleNamespace(words=[],text='clip',start=1,end=2)
        with patch.object(engine,'run',return_value=bytes(4000)),patch.object(engine,'model') as model:
            model.return_value.transcribe.return_value=([segment],None)
            cues=engine.speech(Path('.'),total=10800)
            self.assertEqual(cues[-1],(10201,10202,'clip'))
            self.assertEqual(len(cues),18)

    def test_disk_reserve(self):
        with patch.object(storage.shutil,'disk_usage',return_value=SimpleNamespace(free=storage.RESERVE+5)):
            storage.require('.',5)
            with self.assertRaises(storage.OutOfSpace):
                storage.require('.',6)
