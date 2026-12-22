from unittest import TestCase
from unittest.mock import patch,Mock
from pathlib import Path
import tempfile
import os
import delivery


class Transfers(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file=Path(tmp.name)/'sample.mp4'
        self.file.write_bytes(b'12345')
        self.client=Mock()
        self.reply=self.client.post.return_value.raise_for_status.return_value

    @patch.dict(os.environ,{},clear=True)
    def test_disabled(self):
        with self.assertRaises(ValueError):
            delivery.transfer(self.client,'telegram',self.file,'')
        self.client.post.assert_not_called()

    @patch.dict(os.environ,{'CUTVION_YOUTUBE_TOKEN':'test'})
    def test_private(self):
        self.reply.headers={'location':'https://www.googleapis.com/upload'}
        delivery.transfer(self.client,'youtube',self.file,'Абв')
        self.assertEqual(self.client.post.call_args.kwargs['json']['status']['privacyStatus'],'private')
        self.reply.headers={'location':'https://www.googleapis.com.evil.example/'}
        with self.assertRaises(ValueError):
            delivery.transfer(self.client,'youtube',self.file,'')
        self.assertEqual(self.client.put.call_count,1)

    @patch.dict(os.environ,{'CUTVION_TIKTOK_TOKEN':'test'})
    def test_last_chunk(self):
        self.reply.json.return_value={'data':{'upload_url':'https://open-upload.tiktokapis.com/upload'}}
        with self.file.open('wb') as f:
            f.truncate(20_000_023)
        self.client.put.side_effect=[Mock(status_code=206),Mock(status_code=201)]
        delivery.transfer(self.client,'tiktok',self.file,'')
        self.assertEqual(self.client.put.call_args.kwargs['headers']['Content-Range'],'bytes 10000000-20000022/20000023')
        self.assertNotIn('Authorization',self.client.put.call_args.kwargs['headers'])

    @patch.dict(os.environ,{'CUTVION_BOT_TOKEN':'test','CUTVION_CHAT_ID':'1234'})
    def test_bot(self):
        self.reply.json.return_value={'ok':True}
        delivery.transfer(self.client,'telegram',self.file,'тест')
        self.assertEqual(self.client.post.call_args.kwargs['data']['chat_id'],'1234')

    @patch.dict(os.environ,{'CUTVION_TIKTOK_TOKEN':'test'})
    def test_direct_post(self):
        self.reply.json.return_value={'data':{'upload_url':'https://open-upload.tiktokapis.com/upload','publish_id':'abc'}}
        self.client.put.return_value.status_code=201
        delivery.transfer(self.client,'tiktok',self.file,'Caption',direct={'token':'test','privacy':'SELF_ONLY'})
        call=self.client.post.call_args
        self.assertTrue(call.args[0].endswith('/publish/video/init/'))
        self.assertEqual(call.kwargs['json']['post_info']['privacy_level'],'SELF_ONLY')
        self.assertEqual(call.kwargs['json']['post_info']['title'],'Caption')
        self.reply.json.return_value={'error':{'code':'spam_risk_too_many_pending_share'}}
        with self.assertRaises(delivery.Quota):
            delivery.transfer(self.client,'tiktok',self.file,'')
