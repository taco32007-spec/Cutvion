"""Private end-to-end render check using a generated source and disposable storage."""
import io
import os
from pathlib import Path
import subprocess
import tempfile
import time
import zipfile


def run():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['CUTVION_HOME']=tmp
        from fastapi.testclient import TestClient
        import app
        import engine
        demo=Path(tmp)/'demo.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=320x180:r=24',
                        '-f','lavfi','-i','sine','-t','4','-threads','2',str(demo)],check=True)
        with TestClient(app.app) as client:
            assert client.get('/health').json()['media']
            assert 'desk.js' in client.get('/').text
            assert 'showServices' in client.get('/desk.js').text
            response=client.post('/split?style=custom&russian=false&captions=false',
                headers={'X-Cutvion':'1'},files={'video':('demo.mp4',demo.read_bytes()),
                                                'bottom':('b.mp4',demo.read_bytes())})
            key=response.raise_for_status().json()['id']
            for _ in range(120):
                job=client.get('/jobs').json()[0]
                if job['stage'] in ('done','error'):
                    break
                time.sleep(.5)
            assert job['stage']=='done',job
            video=client.get(f'/media/{key}/0').raise_for_status().content
            duration,audio=engine.inspect_video(Path(tmp)/key,'0.mp4')
            assert abs(duration-4)<.2 and audio
            with zipfile.ZipFile(io.BytesIO(client.get('/pack/'+key).content)) as z:
                assert z.read('Cutvion-01.mp4')==video
            print('PASS: split MP4 + audio + ZIP',len(video))


if __name__=='__main__':
    run()
