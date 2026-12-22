import os
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
import drive
import sources
import ttlogin


class Drive(TestCase):
    def test_large_drive(self):
        url=sources.canonical('https://drive.google.com/open?id=abcdefghijk&resourcekey=foo')[1]
        html="""File is too large for Google to scan for viruses.
        <form id="download-form" action="https://drive.usercontent.google.com/download" method="get">
        <input type="hidden" name="id" value="abcdefghijk"><input type="hidden" name="export" value="download">
        <input type="hidden" name="confirm" value="t"><input type="hidden" name="uuid" value="example"></form>"""
        def handle(req):
            if 'confirm' in req.url.params:
                self.assertEqual(req.url.params['resourcekey'],'foo')
                self.assertEqual(req.url.params['uuid'],'example')
                return httpx.Response(200,content=b'MP4')
            return httpx.Response(200,html=html)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            for bad in [html.replace('abcdefghijk','other'),html.replace('drive.usercontent.google.com','example.org'),
                        html.replace('too large','infected'),html+' '*270000]:
                with self.assertRaises(drive.DriveError):
                    drive.download(folder,url,10,httpx.MockTransport(lambda req:httpx.Response(200,html=bad) if 'confirm' not in req.url.params else httpx.Response(200,content=b'x')))
            with self.assertRaisesRegex(drive.DriveError,'driveSize'):
                drive.download(folder,url,2,httpx.MockTransport(handle))
            drive.download(folder,url,10,httpx.MockTransport(handle))
            self.assertEqual((folder/'source').read_bytes(),b'MP4')

    def test_links(self):
        for suffix in ['file/d/abcdefghijk/view?usp=sharing','open?id=abcdefghijk','uc?export=download&id=abcdefghijk']:
            self.assertEqual(sources.canonical('https://drive.google.com/'+suffix),
                ('Google Drive','https://drive.usercontent.google.com/download?export=download&id=abcdefghijk'))
        self.assertIn('resourcekey=0-test',sources.canonical('https://drive.google.com/file/d/abcdefghijk/view?resourcekey=0-test')[1])
        for url in ['https://drive.google.com/drive/folders/abcdefghijk','https://drive.google.com.example/open?id=abcdefghijk',
                    'https://drive.google.com/open?id=abcdefghijk%2Ffoo']:
            with self.assertRaises(ValueError):
                sources.canonical(url)

    def test_stream(self):
        url=sources.canonical('https://drive.google.com/open?id=abcdefghijk')[1]
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            for reply,reason in [(httpx.Response(200,headers={'content-type':'text/html'},text='login'),'driveAccess'),
                 (httpx.Response(302,headers={'location':'https://example.com/'}),'driveAccess'),
                 (httpx.Response(200,content=b'x'*32),'driveSize')]:
                with self.assertRaisesRegex(drive.DriveError,reason):
                    drive.download(folder,url,20,httpx.MockTransport(lambda req:reply))
            drive.download(folder,url,20,httpx.MockTransport(lambda req:httpx.Response(200,content=b'MP4')))
            self.assertEqual((folder/'source').read_bytes(),b'MP4')


class Login(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,dict(CUTVION_HOME=tmp.name,CUTVION_ORIGIN='https://studio.example.com',
            CUTVION_TIKTOK_KEY='test',CUTVION_TIKTOK_SECRET='test-secret'),clear=True)
        env.start()
        self.addCleanup(env.stop)
        app=FastAPI()
        app.include_router(ttlogin.router)
        self.client=TestClient(app,base_url='https://studio.example.com',follow_redirects=False)
        self.addCleanup(self.client.close)
        self.prefix='/auth/tiktok/'
        self.auth={'X-Cutvion':'1'}

    def start(self):
        response=self.client.post(self.prefix+'start',headers=self.auth)
        self.assertNotIn('test-secret',response.text)
        return parse_qs(urlsplit(response.json()['url']).query)['state'][0]

    def callback(self,state):
        return self.client.get(self.prefix+'callback',params={'state':state,'code':'test-code'}).headers['location']

    @patch.object(ttlogin,'post')
    def test_login(self,post):
        self.assertEqual(self.client.post(self.prefix+'start').status_code,403)
        self.assertIn('failed',self.callback('wrong'))
        post.assert_not_called()
        state=self.start()
        post.return_value=dict(scope='video.upload',access_token='abc',refresh_token='def',expires_in=10,refresh_expires_in=9999)
        self.assertIn('ok',self.callback(state))
        self.assertIn('failed',self.callback(state))
        self.assertTrue(ttlogin.active())
        self.assertEqual(ttlogin.store().stat().st_mode&0o777,0o600)
        post.return_value=dict(scope='video.upload',access_token='new',refresh_token='xyz',expires_in=3600,refresh_expires_in=9999)
        self.assertEqual(ttlogin.access(),'new')
        self.assertEqual(ttlogin.read()['refresh_token'],'xyz')
        self.assertNotIn('xyz',self.client.get(self.prefix+'status').text)
        self.client.post(self.prefix+'disconnect',headers=self.auth)
        self.assertFalse(ttlogin.active())

    @patch.object(ttlogin,'post')
    def test_denial(self,post):
        post.return_value={'scope':'user.info.basic'}
        self.assertIn('failed',self.callback(self.start()))
        self.assertFalse(ttlogin.active())
        with patch.dict(os.environ,{'CUTVION_TIKTOK_SECRET':''}):
            self.assertEqual(self.client.post(self.prefix+'start',headers=self.auth).status_code,409)

    def test_direct_is_opt_in(self):
        for suffix,direct in [('',False),('?direct=true',True)]:
            data=self.client.post(self.prefix+'start'+suffix,headers=self.auth).json()
            scope=parse_qs(urlsplit(data['url']).query)['scope'][0].split(',')
            self.assertEqual('video.publish' in scope,direct)
