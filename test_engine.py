import tempfile
import unittest
from pathlib import Path
import engine


class TestVideo(unittest.TestCase):
    def test_select(self):
        starts=engine.highlights([0]*20+[12]+[0]*52+ [15]+[0]*26,[],100,20,2)
        self.assertEqual(starts,[11,64])

    def test_clip(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            engine.run('ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=320x180',
                       '-f','lavfi','-i','sine=frequency=340','-t','3','source.mp4',folder=d)
            (folder/'source.mp4').rename(folder/'source')
            self.assertTrue(engine.inspect_video(folder)[1])
            self.assertGreater(max(engine.levels(folder,3)),0)
            self.assertTrue(engine.render(folder,'clip.mp4',1,2,[(1,3,'Проверка')]))
            self.assertIn(b'720x1280',engine.run('ffprobe','-v','error','-show_entries',
                      'stream=width,height','-of','csv=s=x:p=0','clip.mp4',folder=d))

    def test_motion_fallback(self):
        from unittest.mock import patch
        raw=bytes(224*224*3)+bytes([255])*(224*224*3)
        with patch.object(engine,'vision_model',side_effect=ImportError),patch.object(engine,'run',return_value=raw):
            scores,neural=engine.visual_scores('.',2)
            self.assertFalse(neural)
            self.assertEqual(scores,[0.,3.])

    def test_neural_scene(self):
        from unittest.mock import patch
        import numpy as np
        with patch.object(engine,'vision_model') as model,patch.object(engine,'run',return_value=bytes(224*224*3*4)):
            model.return_value.run.side_effect=[[np.array([10.,0.])],[np.array([0.,10.])]]
            scores,neural=engine.visual_scores('.',4)
            self.assertTrue(neural)
            self.assertGreater(scores[3],2.)

    def test_caption_sentence(self):
        from types import SimpleNamespace as S
        words=[S(word=' Да!',start=0,end=.5),S(word=' Правда?',start=.5,end=1)]
        self.assertEqual(len(engine.group_words([S(words=words)])),2)
