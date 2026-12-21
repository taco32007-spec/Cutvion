import unittest
from yt_dlp.extractor import gen_extractor_classes
import sources


class TestLinks(unittest.TestCase):
    def test_extractors(self):
        for url,name in [
            ('vkvideo.ru/video-123_456?list=test','vk'),
            ('m.vk.com/video123_456','vk'),
            ('rutube.ru/video/44a91a97173677838beb62036d8510a5/','rutube'),
            ('m.twitch.tv/videos/123456?t=30s','twitch:vod'),
            ('www.twitch.tv/channel/clip/Example_2-X?ref=mobile','twitch:clips'),
            ('clips.twitch.tv/ExampleSlug','twitch:clips'),
            ('animationdigitalnetwork.com/video/558-fruits-basket/9841-episode-1','ADN'),
            ('www.bilibili.tv/en/play/34613/341736','BiliIntl'),
            ('youtu.be/abcdefghijk?feature=shared','youtube'),
            ('youtube.com/watch?v=abcdefghijk&list=xx','youtube')]:
            _,clean=sources.canonical('https://'+url)
            self.assertNotIn('ref=',clean)
            self.assertTrue(any(ie.IE_NAME==name and ie.suitable(clean)
                                for ie in gen_extractor_classes()),clean)

    def test_youtube(self):
        for link in ['m.youtube.com/watch?v=abcdefghijk&t=45', 'youtu.be/abcdefghijk?si=x',
                     'www.youtube.com/shorts/abcdefghijk', 'youtube.com/live/abcdefghijk?list=x',
                     'youtube.com/embed/abcdefghijk?start=50','music.youtube.com/watch?v=abcdefghijk']:
            self.assertEqual(sources.canonical('https://'+link),
                             ('YouTube','https://www.youtube.com/watch?v=abcdefghijk'))
        for link in ['youtube.com/live/abcdefghijk/other','youtube.com/@creator/live',
                     'youtu.be/short','youtube.com.evil/watch?v=abcdefghijk']:
            with self.assertRaises(ValueError):
                sources.canonical('https://'+link)

    def test_reject(self):
        for url in ['https://vk.com/video123_456/next','https://vkvideo.ru.evil/video123_456','http://localhost','https://twitch.tv/streamer',
                    'https://twitch.tv@localhost/videos/1','https://clips.twitch.tv.evil/ab',
                    'https://youtube.com/playlist?list=a','file:///etc/hosts']:
            with self.assertRaises(ValueError):
                sources.canonical(url)
