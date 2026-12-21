import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import engine
import loops
import backgrounds
import zipfile
import io


class SplitTests(unittest.TestCase):
    def test_loops(self):
        for style in ('rings','waves'):
            self.assertEqual(len(next(loops.frames(style))),360*288*3)

    def test_language_gate(self):
        with patch.object(engine,'run',return_value=bytes(4000)), patch.object(engine,'model') as model:
            model.return_value.transcribe.return_value=([],SimpleNamespace(language='ja',language_probability=.98))
            with self.assertRaises(engine.LanguageError):
                engine.speech(Path('.'),True)

    def test_bottom_sequence_without_audio(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            for name,duration in [('source',3),('panel-0',1),('panel-1',2)]:
                engine.run('ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=320x180',
                           '-f','lavfi','-i','sine','-t',str(duration),'-f','mp4',name,folder=d)
            playlist=backgrounds.prepare(folder,'custom',3,0)
            self.assertEqual(playlist,[('panel-0',1),('panel-1',2)])
            self.assertTrue(engine.render(folder,'split.mp4',0,3,[(0,2,'Проверка')],True,playlist))
            tracks=json.loads(engine.run('ffprobe','-v','error','-show_streams','-of','json',
                                        'split.mp4',folder=d))['streams']
            self.assertEqual(len(tracks),2)
            self.assertEqual((tracks[0]['width'],tracks[0]['height']),(720,1280))
            self.assertAlmostEqual(float(tracks[0]['duration']),3,delta=.1)

    def test_zip_skips_duplicates_and_never_uses_member_paths(self):
        data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as archive:
            archive.writestr('../outside.mp4',b'one')
            archive.writestr('folder/double.mov',b'one')
            archive.writestr('__MACOSX/._thumb.mp4',b'junk')
            archive.writestr('two.MP4',b'two')
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            item=SimpleNamespace(size=data.tell(),filename='mix.zip',file=data)
            self.assertEqual(backgrounds.collect(folder,[item]),2)
            self.assertEqual((folder/'panel-1').read_bytes(),b'two')

    def test_fill(self):
        with tempfile.TemporaryDirectory() as d, patch.object(loops,'generate') as create:
            folder=Path(d)
            (folder/'panel-0').touch()
            with patch.object(engine,'inspect_video',return_value=(25,True)):
                self.assertEqual(backgrounds.prepare(folder,'custom',15,10),
                                 [('panel-0',10),('bottom',5)])
            create.assert_called_once()

    def test_colors(self):
        self.assertIn('#FF5151',engine.highlight('стой!'))
        self.assertIn('#FFD04A',engine.highlight('74-й слайд'))
