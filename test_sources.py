import unittest
from yt_dlp.extractor import gen_extractor_classes
import sources


class TestLinks(unittest.TestCase):
    def test_extractors(self):
        for url,name in [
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

    def test_reject(self):
        for url in ['http://localhost','https://twitch.tv/streamer',
                    'https://twitch.tv@localhost/videos/1','https://clips.twitch.tv.evil/ab',
                    'https://youtube.com/playlist?list=a','file:///etc/hosts']:
            with self.assertRaises(ValueError):
                sources.canonical(url)
