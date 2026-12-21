import json
import shutil
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from fastapi import Form, UploadFile, Body, FastAPI, Request, HTTPException
from fastapi.responses import FileResponse
import engine
import backgrounds
import zipfile
import sources

app = FastAPI(docs_url=None, redoc_url=None)
pool = ThreadPoolExecutor(max_workers=1)
root = Path.home()/'.cutvion'
root.mkdir(mode=0o700, exist_ok=True)
db = root/'jobs.sqlite'


def sql(query, params=()):
    with closing(sqlite3.connect(db)) as conn, conn:
        return conn.execute(query, params).fetchall()


sql('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, data TEXT)')
for key, data in sql('SELECT id,data FROM jobs'):
    old = json.loads(data)
    if old['stage'] not in ('done','error'):
        old['stage'] = 'error'
        sql('UPDATE jobs SET data=? WHERE id=?', (json.dumps(old),key))
    for stale in (root/key).glob('panel-*'):
        stale.unlink(missing_ok=True)
    for tmp in ('source','bottom','audio.mkv','captions.srt'):
        (root/key/tmp).unlink(missing_ok=True)


def process(job, start, duration, count, captions, url=None, offset=0, span=180, style=None, russian=False, interval=10):
    path = root/job['id']

    def save(stage, progress):
        job.update(stage=stage, progress=progress)
        sql('INSERT OR REPLACE INTO jobs VALUES (?,?)', (job['id'],json.dumps(job)))

    try:
        if url:
            save('importing', 3)
            try:
                sources.download(path,url,offset,span)
            except Exception:
                job['reason']='unavailable'
                return save('error',0)
        save('probe', 5)
        if russian:
            engine.select_russian(path)
        total, audio = engine.inspect_video(path)
        if start is not None and not 0 <= start < total-.5:
            job['reason'] = 'bounds'
            return save('error', 0)
        duration = min(duration, total-(start or 0))
        words = []
        if (captions or russian) and audio:
            save('speech', 12)
            try:
                words = engine.speech(path,russian)
            except engine.LanguageError:
                job['reason']='language'
                return save('error',0)
            except Exception:
                job['warning'] = 'model'
        if (russian or (style and captions)) and not words:
            job['reason']=job.get('warning','silent')
            return save('error',0)
        if captions and not words and not job.get('warning'):
            job['warning'] = 'silent'
        save('analysis', 40)
        if start is None:
            volume = engine.levels(path,total) if audio else []
            starts = engine.highlights(volume, words, total, duration, count)
        else:
            starts = [start]
        playlist=[]
        if style:
            save('background',45)
            try:
                playlist=backgrounds.prepare(path,style,duration,interval)
            except Exception:
                job['reason']='background'
                return save('error',0)
        for i, t in enumerate(starts):
            save('render', 50+int(i*48/len(starts)))
            name = f'{i}.mp4'
            sub = engine.render(path, name, t, duration, words if captions else [],bool(style),playlist)
            job['clips'].append(dict(start=round(offset+t,2), duration=round(duration,2), sub=sub))
        save('done', 100)
    except Exception as exc:
        print(type(exc).__name__, getattr(exc,'stderr',b'')[:500], flush=True)
        save('error', 0)
    finally:
        for panel in path.glob('panel-*'):
            panel.unlink(missing_ok=True)
        for tmp in ('source','bottom','audio.mkv','captions.srt'):
            (path/tmp).unlink(missing_ok=True)


@app.get('/')
def home():
    return FileResponse('index.html')


@app.post('/jobs')
async def upload(request: Request, duration: int=30, count: int=3,
                 start: float | None=None, captions: bool=False):
    if request.headers.get('x-cutvion') != '1' or not 1<=count<=5 or not 15<=duration<=90:
        raise HTTPException(400)
    if shutil.disk_usage(root).free < 2*1024**3:
        raise HTTPException(507)
    key = uuid.uuid4().hex
    path = root/key
    path.mkdir()
    try:
        with (path/'source').open('wb') as f:
            async for chunk in request.stream():
                if f.tell()+len(chunk)>200*1024**2:
                    raise HTTPException(413)
                f.write(chunk)
        job = dict(id=key, stage='queue', progress=1, clips=[])
        sql('INSERT INTO jobs VALUES (?,?)', (key,json.dumps(job)))
    except Exception:
        shutil.rmtree(path)
        raise
    pool.submit(process, job, start, duration, count, captions)
    return {'id':key}


@app.post('/import')
def import_video(request:Request, duration:int=30, count:int=3, captions:bool=False,
                 offset:int=0, span:int=180, manual:bool=False, url:str=Body(embed=True,max_length=2048)):
    if request.headers.get('x-cutvion')!='1':
        raise HTTPException(403)
    if not (15<=duration<=90 and 1<=count<=5 and 0<=offset<=604800 and span in (90,180,300)):
        raise HTTPException(400)
    try:
        provider,clean=sources.canonical(url.strip())
    except ValueError:
        raise HTTPException(400)
    if shutil.disk_usage(root).free<2*1024**3:
        raise HTTPException(507)
    key=uuid.uuid4().hex
    (root/key).mkdir()
    job=dict(id=key,stage='queue',progress=1,clips=[],provider=provider)
    sql('INSERT INTO jobs VALUES (?,?)',(key,json.dumps(job)))
    pool.submit(process,job,0 if manual else None,duration,count,captions,
                clean,offset,duration if manual else span)
    return {'id':key}


@app.post('/split')
def split_video(request: Request, style: str, duration: int=30, count: int=3,
                captions: bool=True, russian: bool=True, start: float | None=None,
                offset: int=0, span: int=180, manual: bool=False,
                url: str=Form('',max_length=2048), video: UploadFile | None=None,
                bottom: list[UploadFile] | None=None, interval: int=10):
    if request.headers.get('x-cutvion')!='1':
        raise HTTPException(403)
    if not (interval in (0,5,10,15) and style in ('rings','waves','custom') and 15<=duration<=90 and 1<=count<=5
            and 0<=offset<=604800 and span in (90,180,300) and bool(url)!=bool(video)
            and (style=='custom')==bool(bottom)):
        raise HTTPException(400)
    if shutil.disk_usage(root).free<2*1024**3:
        raise HTTPException(507)
    key=uuid.uuid4().hex
    job=dict(id=key,stage='queue',progress=1,clips=[],style=style)
    clean=None
    if url:
        try:
            job['provider'],clean=sources.canonical(url.strip())
        except ValueError:
            raise HTTPException(400)
        start=0 if manual else None
        if manual:
            span=duration
    else:
        offset=0
    path=root/key
    path.mkdir()
    try:
        if video:
            if not video.size or video.size>sources.LIMIT:
                raise HTTPException(413)
            with (path/'source').open('wb') as out:
                shutil.copyfileobj(video.file,out)
        if bottom:
            try:
                job['unique']=backgrounds.collect(path,bottom)
            except (ValueError,RuntimeError,zipfile.BadZipFile,EOFError) as exc:
                raise HTTPException(422,'background') from exc
        sql('INSERT INTO jobs VALUES (?,?)',(key,json.dumps(job)))
    except Exception:
        shutil.rmtree(path,ignore_errors=True)
        raise
    pool.submit(process,job,start,duration,count,captions,clean,offset,span,style,russian,interval)
    return {'id':key}


@app.get('/jobs')
def history():
    return [json.loads(d) for d, in sql('SELECT data FROM jobs ORDER BY rowid DESC')]


@app.get('/media/{key}/{i}')
def media(key:uuid.UUID, i:int, download:bool=False):
    file = root/key.hex/f'{i}.mp4'
    if not file.is_file():
        raise HTTPException(404)
    return FileResponse(file, media_type='video/mp4', filename=f'Cutvion-{i+1}.mp4' if download else None)


@app.delete('/jobs/{key}')
def remove(key:uuid.UUID,request:Request):
    if request.headers.get('x-cutvion') != '1':
        raise HTTPException(403)
    rows=sql('SELECT data FROM jobs WHERE id=?',(key.hex,))
    if not rows or json.loads(rows[0][0])['stage'] not in ('error','done'):
        raise HTTPException(409)
    sql('DELETE FROM jobs WHERE id=?',(key.hex,))
    shutil.rmtree(root/key.hex, ignore_errors=True)
    return True
