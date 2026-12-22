import unittest
import tempfile
from pathlib import Path
import studio
import engine


class TestStudio(unittest.TestCase):
    def test_series(self):
        for total in (16,71,120,125,1440,3600,10800):
            spans=studio.chapters(total,[])
            self.assertEqual(spans[0][0],0)
            self.assertEqual(spans[-1][1],total)
            self.assertTrue(all(0<b-a<=70 for a,b in spans))
            self.assertTrue(all(x[1]==y[0] for x,y in zip(spans,spans[1:])))
        self.assertEqual(studio.chapters(120,[(57,59,'Почему?')])[0],(0,59))

    def test_cut(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            engine.run('ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=160x90',
                       '-f','lavfi','-i',"aevalsrc=if(between(t\\,1\\,3)\\,0\\,sin(440*2*PI*t))",
                       '-t','6','-f','mp4','source',folder=d)
            src,_,length,cues=studio.compose(folder,0,0,6,[(0,.8,'Старт.'),(4,5,'Что?')],True,True,True)
            self.assertEqual(cues[0],(0,1,'Что?'))
            self.assertAlmostEqual(length,5.32,delta=.1)
            self.assertAlmostEqual(engine.inspect_video(folder,src)[0],length,delta=.15)
            self.assertAlmostEqual(cues[-1][0],3.32,delta=.1)
