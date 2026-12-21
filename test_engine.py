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
