"""Always run the app with disposable storage, never the active studio database."""
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
import zipfile
from unittest.mock import patch
from fastapi.testclient import TestClient


class Desk(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        spec=importlib.util.spec_from_file_location('release_test_app',Path(__file__).with_name('app.py'))
        self.app=importlib.util.module_from_spec(spec)
        with patch.dict(os.environ,{'CUTVION_HOME':tmp.name}):
            spec.loader.exec_module(self.app)
        self.client=TestClient(self.app.app)
        self.addCleanup(self.client.close)
        self.key=uuid.uuid4().hex
        self.path=Path(tmp.name)/self.key
        self.path.mkdir()
        (self.path/'0.mp4').write_bytes(b'sample')
        self.job=dict(id=self.key,stage='done',clips=[dict(duration=10,cues=[[0,1,'привет']])])
        self.app.sql('INSERT INTO jobs VALUES (?,?)',(self.key,json.dumps(self.job)))
        self.headers={'X-Cutvion':'1'}
        self.url='/drafts/'+self.key+'/0'

    def test_persistence(self):
        data={'post':'тест','retention':[100,30],'cues':[dict(start=1,end=3,text='правка')]}
        self.assertEqual(self.client.put(self.url,json=data).status_code,403)
        self.assertTrue(self.client.put(self.url,json=data,headers=self.headers).is_success)
        self.assertEqual(self.client.get('/drafts').json()[self.key+'/0']['post'],'тест')
        pack=self.client.get('/pack/'+self.key)
        with zipfile.ZipFile(io.BytesIO(pack.content)) as z:
            self.assertIn('правка',z.read('Cutvion-01-draft.srt').decode())
            self.assertEqual(z.read('Cutvion-01.mp4'),b'sample')
        self.assertFalse(list(self.app.root.glob('pack-*')))
        self.client.delete('/jobs/'+self.key,headers=self.headers)
        self.assertFalse(self.client.get('/drafts').json())

    def test_invalid_values(self):
        for d in [dict(retention=[101]),dict(cues=[dict(start=8,end=16,text='x')]),dict(views=-1)]:
            self.assertEqual(self.client.put(self.url,json=dict(post='',**d),headers=self.headers).status_code,422)

    def test_queued_cancel(self):
        self.job['stage']='queue'
        self.app.sql('UPDATE jobs SET data=? WHERE id=?',(json.dumps(self.job),self.key))
        self.assertEqual(self.client.post('/cancel/'+self.key,headers=self.headers).status_code,200)
        self.app.process(self.job,None,30,1,False)
        self.assertEqual(self.job['reason'],'cancelled')

    def test_service_disabled(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(self.client.get('/health').json()['transfers'],[])
            self.assertEqual(self.client.post('/transfer/'+self.key+'/0/youtube',json={'post':'test'},
                headers={**self.headers,'X-Confirm-Send':'youtube'}).status_code,409)
