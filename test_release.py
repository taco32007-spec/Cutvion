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

    def test_chunked(self):
        with patch.object(self.app.pool,'submit') as submit:
            def create(data):
                r=self.client.post('/uploads',json=data,headers=self.headers)
                self.assertEqual(r.status_code,200,r.text)
                return '/uploads/'+r.json()['id']
            def part(base,index,offset,data):
                return self.client.put(f'{base}/{index}?offset={offset}',content=data,headers=self.headers)
            def finish(base,query='',url=''):
                return self.client.post(base+'/finish?'+query,headers=self.headers,json={'url':url})
            self.assertEqual(self.client.post('/uploads',json={'video':{'size':6}}).status_code,403)
            for style in ('','rings','custom'):
                custom=style=='custom'
                base=create(dict(video=dict(size=6),bottom=[dict(size=3)] if custom else []))
                query='style='+style if style else ''
                self.assertEqual(part(base,0,1,b'bad').status_code,409)
                for _ in range(2):
                    self.assertEqual(part(base,0,0,b'abc').json(),{'next':3})
                self.assertEqual(part(base,0,0,b'bad').status_code,409)
                self.assertEqual(finish(base,query).status_code,409)
                self.assertEqual(part(base,0,3,b'def').status_code,200)
                if custom:
                    self.assertEqual(part(base,1,0,b'xyz').status_code,200)
                r=finish(base,query)
                self.assertEqual(r.status_code,200,r.text)
                folder=self.app.root/r.json()['id']
                self.assertEqual((folder/'source').read_bytes(),b'abcdef')
                if custom:
                    self.assertEqual((folder/'panel-0').read_bytes(),b'xyz')
                self.assertEqual(finish(base,query).json(),r.json())
            self.assertEqual(submit.call_count,3)
            base=create(dict(bottom=[dict(size=3)]))
            self.assertEqual(part(base,0,0,b'xyz').status_code,200)
            self.assertEqual(finish(base,'style=custom','https://youtu.be/abcdefghijk').status_code,200)
            base=create(dict(video=dict(size=5000000)))
            self.assertEqual(part(base,0,0,bytes(4194305)).status_code,413)
            self.client.delete(base,headers=self.headers)
            self.assertEqual(part(base,0,0,b'abc').status_code,404)

    def test_interrupted_series(self):
        app=self.app
        (self.path/'source').write_bytes(b'original')
        self.job.update(stage='queue',clips=[])
        url='/resume/'+self.key
        calls=[]
        def render(folder,name,*args):
            calls.append(name)
            (folder/name).write_bytes(b'clip')
            if len(calls)==2:
                raise KeyboardInterrupt
        with patch.object(app.engine,'inspect_video',return_value=(5400,False)), \
             patch.object(app.engine,'render',side_effect=render):
            with self.assertRaises(KeyboardInterrupt):
                app.process(self.job,None,30,1,False,options=app.Options(series=True,smart=True,vision=False))
            app.recover()
            app.recover()
            data=self.client.get('/jobs').json()[0]
            self.assertEqual((data['parts'],len(data['clips']),data['reason']),(90,1,'interrupted'))
            self.assertEqual(self.client.post(url).status_code,403)
            with patch.object(app.pool,'submit') as submit:
                self.assertEqual(self.client.post(url,headers=self.headers).status_code,200)
                self.assertEqual(self.client.post(url,headers=self.headers).status_code,409)
                fn,*args=submit.call_args.args
                with patch.object(app.studio,'chapters',side_effect=AssertionError):
                    fn(*args,**submit.call_args.kwargs)
            done=self.client.get('/jobs').json()[0]
            self.assertEqual((done['stage'],len(done['clips'])),('done',90))
            self.assertEqual(calls.count('clean-0.mp4'),1)
            self.assertEqual(calls.count('clean-1.mp4'),2)
            self.assertFalse((self.path/'source').exists())
            self.assertFalse((self.path/'resume.json').exists())

    def test_auto_restart_only_interrupted(self):
        app=self.app
        (self.path/'source').write_bytes(b'original')
        (self.path/'resume.json').write_text(json.dumps(dict(options={'series':True},
            settings=dict(start=None,duration=30,count=1,captions=False))))
        def restart(stage,reason):
            self.job.update(stage=stage,reason=reason)
            app.sql('UPDATE jobs SET data=? WHERE id=?',(json.dumps(self.job),self.key))
            app.recover()
            with patch.object(app.pool,'submit') as submit:
                with TestClient(app.app):
                    app.restart_series()
                return submit.call_count
        self.assertEqual(restart('error','space'),0)
        self.assertEqual(restart('render',None),1)
        self.assertEqual(app.read_job(uuid.UUID(self.key))['stage'],'queue')
        (self.path/'cancel.request').touch()
        self.assertEqual(restart('speech',None),0)
        self.assertEqual(app.read_job(uuid.UUID(self.key))['reason'],'cancelled')
