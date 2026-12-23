from typing import Literal
from datetime import datetime
import json
import tempfile
import os
from starlette.background import BackgroundTask
import shutil
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, asynccontextmanager
from pathlib import Path

from fastapi import Form, UploadFile, Body, FastAPI, Request, HTTPException
from fastapi.responses import FileResponse
import engine
import studio
from pydantic import BaseModel,Field
from fastapi import Depends
import backgrounds
import zipfile
import sources
import delivery
import drive
import storage
import uploads
from fastapi.responses import JSONResponse
import ttlogin

@asynccontextmanager
async def lifespan(app):
    restart_series()
    yield


app = FastAPI(docs_url=None, redoc_url=None, lifespan=lifespan)
app.include_router(ttlogin.router)
pool = ThreadPoolExecutor(max_workers=1)
root = Path(os.environ.get('CUTVION_HOME',Path.home()/'.cutvion'))
root.mkdir(mode=0o700, exist_ok=True)
db = root/'jobs.sqlite'
app.include_router(uploads.routes(root))


@app.exception_handler(storage.OutOfSpace)
async def insufficient_space(request, exc):
    return JSONResponse({'detail':'space'},status_code=507)


@app.middleware('http')
async def guard_multipart(request, call_next):
    # FastAPI spools multipart files before split_video runs.
    if request.method=='POST' and request.url.path=='/split':
        length=request.headers.get('content-length','')
        if length.isdigit() and int(length)>storage.available(tempfile.gettempdir()):
            return JSONResponse({'detail':'space'},status_code=507)
    return await call_next(request)


def sql(query, params=()):
    with closing(sqlite3.connect(db)) as conn, conn:
        return conn.execute(query, params).fetchall()


stopping=set()
sql('CREATE TABLE IF NOT EXISTS sends (job TEXT, part INTEGER, mode TEXT, state TEXT, PRIMARY KEY(job,part,mode))')
sql('CREATE TABLE IF NOT EXISTS drafts (job TEXT, part INTEGER, data TEXT, PRIMARY KEY(job,part))')
sql('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, data TEXT)')

def cleanup(path):
    for panel in path.glob('panel-*'):
        panel.unlink(missing_ok=True)
    for tmp in ('source','bottom','audio.mkv','captions.srt','edited.mp4','resume.json','resume.tmp','cancel.request'):
        (path/tmp).unlink(missing_ok=True)


def recover():
    for key, data in sql('SELECT id,data FROM jobs'):
        old = json.loads(data)
        path = root/key
        if (path/'cancel.request').exists() and old['stage'] not in ('done','error'):
            old.update(stage='error',reason='cancelled',progress=0)
        if old['stage'] not in ('done','error') or (
                old['stage']=='error' and old.get('progress') and not old.get('reason')):
            old.update(stage='error',reason='interrupted')
        if old['stage']=='error' and old.get('reason')!='cancelled' and (path/'resume.json').is_file() and (path/'source').is_file():
            old['resumable']=True
        else:
            old.pop('resumable',None)
            cleanup(path)
        if json.dumps(old)!=data:
            sql('UPDATE jobs SET data=? WHERE id=?', (json.dumps(old),key))


recover()


class Options:
    def __init__(self, series:bool=False, hook:bool=False, trim:bool=False, smart:bool=False,
                 color:str='#FFD04A', size:int=12, position:int=172, top:int=640, quality:Literal["tiny","small"]="small", vision:bool=True):
        self.quality,self.vision=quality,vision
        import re
        if not re.fullmatch('#[0-9A-Fa-f]{6}',color) or not 8<=size<=20 or not 15<=position<=235 or top not in (512,640,768):
            raise HTTPException(400)
        self.series,self.hook,self.trim,self.smart=series,hook,trim,smart
        self.color,self.size,self.position,self.top=color,size,position,top


def process(job, start, duration, count, captions, url=None, offset=0, span=180, style=None, russian=False, interval=10, options=None, state=None):
    opt=options or Options()
    path = root/job['id']

    class Cancelled(Exception):
        pass

    def save(stage, progress):
        if job['id'] in stopping and stage not in ('error','done'):
            raise Cancelled
        if stage in ('done','error'):
            if stage=='error' and job.get('reason') not in ('cancelled','silent','language','model','bounds') and (path/'resume.json').is_file():
                job['resumable']=True
        job.update(stage=stage, progress=progress)
        sql('INSERT OR REPLACE INTO jobs VALUES (?,?)', (job['id'],json.dumps(job)))

    try:
        save('queue',1)
        if url:
            save('importing', 3)
            try:
                if job.get('provider')=='Google Drive':
                    drive.download(path,url,storage.available(path))
                    start=offset if start is not None else None
                    offset=0
                else:
                    sources.download(path,url,offset,span)
            except storage.OutOfSpace:
                job['reason']='space'
                return save('error',0)
            except drive.DriveError as exc:
                job['reason']=str(exc)
                return save('error',0)
            except Exception:
                job['reason']='unavailable'
                return save('error',0)
        save('probe', 5)
        total, audio = engine.inspect_video(path)
        if russian:
            engine.select_russian(path)
        if start is not None and not 0 <= start < total-.5:
            job['reason'] = 'bounds'
            return save('error', 0)
        duration = min(duration, total-(start or 0))
        def checkpoint(**changes):
            state.update(changes)
            tmp=path/'resume.tmp'
            tmp.write_text(json.dumps(state),encoding='utf8')
            tmp.replace(path/'resume.json')

        def speech_checkpoint(offset, confirmed, words):
            checkpoint(speech=[offset,confirmed,words])

        if state is None:
            state={}
            if opt.series:
                checkpoint(settings=dict(start=start,duration=duration,count=count,captions=captions,
                           offset=offset,style=style,russian=russian,interval=interval),options=vars(opt))
        if 'windows' in state:
            windows,words=state['windows'],state['words']
        else:
            words = []
            if (captions or russian or opt.hook or opt.smart or opt.series) and audio:
                save('speech', 12)
                try:
                    job['model']=opt.quality
                    if opt.quality=='small':
                        try:
                            engine.model('small')
                        except Exception:
                            job['model']='tiny'
                    words = engine.speech(path,russian,total,lambda f:save('speech',12+int(28*f)),job['model'], state.get('speech'), speech_checkpoint if opt.series else None)
                except Cancelled:
                    raise
                except engine.LanguageError:
                    job['reason']='language'
                    return save('error',0)
                except Exception:
                    job['warning'] = 'model'
            if russian and not words:
                job['reason']=job.get('warning','silent')
                return save('error',0)
            if captions and not words and not job.get('warning'):
                job['warning'] = 'silent'
            save('analysis', 40)
            visuals=[]
            if opt.vision and (opt.series or start is None):
                try:
                    visuals,neural=engine.visual_scores(path,total,lambda f:save('analysis',40+int(4*f)))
                    job['vision']='MobileNet V2' if neural else 'motion'
                except Cancelled:
                    raise
                except Exception:
                    job['vision']='off'
            if opt.series:
                windows=studio.chapters(total,words,opt.smart,visuals)
            elif start is None:
                volume = engine.levels(path,total) if audio else []
                if visuals:
                    volume=[(volume[i] if i<len(volume) else 0)+v for i,v in enumerate(visuals)]
                starts = engine.highlights(volume, words, total, duration, count)
                windows=[(t,studio.smart_end(t,t+duration,words) if opt.smart else t+duration) for t in starts]
            else:
                windows=[(start,start+duration)]
            if opt.series:
                state.pop('speech',None)
                checkpoint(windows=windows,words=words)
        job['parts']=len(windows)
        job['theme']=[opt.color,opt.size,opt.position]
        playlist=[]
        if style:
            save('background',45)
            try:
                playlist=backgrounds.prepare(path,style,max(b-a for a,b in windows)+(3 if opt.hook else 0),interval)
            except Exception:
                job['reason']='background'
                return save('error',0)
        for i,(t,end) in enumerate(windows):
            if i<len(job['clips']):
                continue
            for name in (f'clean-{i}.mp4',f'{i}.mp4'):
                (path/name).unlink(missing_ok=True)
            if shutil.disk_usage(root).free<600*1024**2:
                job['reason']='space'
                return save('error',0)
            job['current']=i+1
            save('render', 50+int(i*48/len(windows)))
            source,seek,length,cues=studio.compose(path,i,t,end-t,words,opt.hook,opt.trim,audio)
            if style=='custom' and i:
                playlist=backgrounds.prepare(path,style,end-t+(3 if opt.hook else 0),interval,i)
            engine.render(path,f'clean-{i}.mp4',seek,length,[],bool(style),playlist,source,opt.top)
            active=cues if captions else []
            studio.burn(path,i,active,*job['theme'])
            job['clips'].append(dict(start=round(offset+t,2),duration=round(length,2),sub=bool(active),
                                    end=round(offset+end,2),cues=active,post=studio.copy_for([w for w in words if t<=w[0]<end],i+1)))
            save('render',50+int((i+1)*48/len(windows)))
        save('done', 100)
    except Cancelled:
        job['reason']='cancelled'
        save('error',0)
    except Exception as exc:
        print(type(exc).__name__, getattr(exc,'stderr',b'')[:500], flush=True)
        save('error', 0)
    finally:
        stopping.discard(job['id'])
        if job['stage'] in ('done','error') and not job.get('resumable'):
            cleanup(path)


@app.post('/resume/{key}')
def resume(key:uuid.UUID,request:Request):
    if request.headers.get('x-cutvion')!='1':
        raise HTTPException(403)
    return queue_resume(key)


def restart_series():
    for key, data in sql('SELECT id,data FROM jobs ORDER BY rowid'):
        job=json.loads(data)
        if job.get('reason')=='interrupted' and job.get('resumable'):
            try:
                queue_resume(uuid.UUID(key))
            except Exception as exc:
                print('Resume failed:', type(exc).__name__, flush=True)


def queue_resume(key):
    job=read_job(key)
    path=root/key.hex
    if job['stage']!='error' or not job.get('resumable') or not (path/'source').is_file():
        raise HTTPException(409)
    previous=json.dumps(job)
    state=json.loads((path/'resume.json').read_text(encoding='utf8'))
    options=Options(**state['options'])
    settings=state['settings']
    job.pop('resumable')
    job.pop('reason',None)
    job.update(stage='queue',progress=1)
    if not sql('UPDATE jobs SET data=? WHERE id=? AND data=? RETURNING id',
               (json.dumps(job),key.hex,previous)):
        raise HTTPException(409)
    pool.submit(process,job,**settings,options=options,state=state)
    return True


@app.get('/')
def home():
    return FileResponse('index.html',headers={'Cache-Control':'no-store'})


@app.get('/desk.js')
def desk():
    return FileResponse('desk.js',media_type='text/javascript',headers={'Cache-Control':'no-store'})


@app.get('/health')
def health():
    return {'transfers':delivery.enabled(),'version':'1.4.2','freeMB':shutil.disk_usage(root).free//1024**2,
            'media':all(shutil.which(x) is not None for x in ('ffmpeg','ffprobe'))}


@app.post('/jobs')
async def upload(request: Request, options:Options=Depends(), duration: int=30, count: int=3,
                 start: float | None=None, captions: bool=False, russian:bool=False):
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
                storage.write(path,f,chunk)
            if not f.tell():
                raise HTTPException(422,'empty')
        job = dict(id=key, stage='queue', progress=1, clips=[])
        sql('INSERT INTO jobs VALUES (?,?)', (key,json.dumps(job)))
    except BaseException:
        shutil.rmtree(path)
        raise
    pool.submit(process, job, start, duration, count, captions,russian=russian,options=options)
    return {'id':key}


@app.post('/import')
def import_video(request:Request, options:Options=Depends(), duration:int=30, count:int=3, captions:bool=False,
                 offset:int=0, span:int=180, manual:bool=False, russian:bool=False, url:str=Body(embed=True,max_length=2048)):
    if request.headers.get('x-cutvion')!='1':
        raise HTTPException(403)
    if not (15<=duration<=90 and 1<=count<=5 and 0<=offset<=604800 and span in (90,180,300,1800,3600,7200,engine.MAX_SECONDS)):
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
                clean,offset,duration if manual else span,russian=russian,options=options)
    return {'id':key}


@app.post('/split')
def split_video(request: Request, style: str, options:Options=Depends(), duration: int=30, count: int=3,
                captions: bool=True, russian: bool=True, start: float | None=None,
                offset: int=0, span: int=180, manual: bool=False,
                url: str=Form('',max_length=2048), video: UploadFile | None=None,
                bottom: list[UploadFile] | None=None, interval: int=10):
    if request.headers.get('x-cutvion')!='1':
        raise HTTPException(403)
    if not (interval in (0,5,10,15) and style in ('rings','waves','custom') and 15<=duration<=90 and 1<=count<=5
            and 0<=offset<=604800 and span in (90,180,300,1800,3600,7200,engine.MAX_SECONDS) and bool(url)!=bool(video)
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
            if not video.size:
                raise HTTPException(422,'empty')
            storage.require(path,video.size)
            with (path/'source').open('wb') as out:
                while chunk:=video.file.read(1024**2):
                    storage.write(path,out,chunk)
        if bottom:
            try:
                job['unique']=backgrounds.collect(path,bottom)
            except (ValueError,RuntimeError,zipfile.BadZipFile,EOFError) as exc:
                raise HTTPException(422,'background') from exc
        sql('INSERT INTO jobs VALUES (?,?)',(key,json.dumps(job)))
    except Exception:
        shutil.rmtree(path,ignore_errors=True)
        raise
    pool.submit(process,job,start,duration,count,captions,clean,offset,span,style,russian,interval,options)
    return {'id':key}


@app.post('/uploads/{session}/finish', dependencies=[Depends(uploads.private)])
def finish_upload(session: uuid.UUID, options:Options=Depends(), style: str | None=None,
                  duration:int=30, count:int=3, captions:bool=False, russian:bool=False,
                  start:float | None=None, offset:int=0, span:int=180, manual:bool=False,
                  interval:int=10, url:str=Body('',embed=True,max_length=2048)):
    from contextlib import ExitStack
    from types import SimpleNamespace
    key=session.hex
    folder=root/'.uploads'/key
    if not folder.is_dir():
        if sql('SELECT 1 FROM jobs WHERE id=?',(key,)):
            return {'id':key}
        raise HTTPException(404)
    batch=uploads.Batch.model_validate_json((folder/'manifest').read_text())
    if not (bool(url)!=bool(batch.video) and (style=='custom')==bool(batch.bottom)
            and style in (None,'rings','waves','custom') and interval in (0,5,10,15)
            and 15<=duration<=90 and 1<=count<=5 and 0<=offset<=604800
            and span in (90,180,300,1800,3600,7200,engine.MAX_SECONDS)):
        raise HTTPException(400)
    job=dict(id=key,stage='queue',progress=1,clips=[])
    if style:
        job['style']=style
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
    for i,asset in enumerate(batch.files()):
        part=folder/str(i)
        if not part.is_file() or part.stat().st_size!=asset.size:
            raise HTTPException(409,'incomplete')
    path=root/key
    try:
        folder.rename(path)
    except OSError as exc:
        raise HTTPException(409) from exc
    try:
        (path/'manifest').unlink()
        if batch.video:
            (path/'0').rename(path/'source')
        if batch.bottom:
            panels=[path/str(i) for i in range(int(bool(batch.video)),len(batch.files()))]
            with ExitStack() as stack:
                items=[SimpleNamespace(filename='bg.zip' if asset.archive else 'bg.mp4',
                         file=stack.enter_context(panel.open('rb')))
                       for panel,asset in zip(panels,batch.bottom)]
                try:
                    job['unique']=backgrounds.collect(path,items)
                except (ValueError,RuntimeError,zipfile.BadZipFile,EOFError) as exc:
                    raise HTTPException(422,'background') from exc
            for panel in panels:
                panel.unlink()
        sql('INSERT INTO jobs VALUES (?,?)',(key,json.dumps(job)))
    except Exception:
        shutil.rmtree(path,ignore_errors=True)
        raise
    pool.submit(process,job,start,duration,count,captions,clean,offset,span,style,russian,interval,options)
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
    if not sql('DELETE FROM jobs WHERE id=? AND data=? RETURNING id',(key.hex,rows[0][0])):
        raise HTTPException(409)
    sql('DELETE FROM drafts WHERE job=?',(key.hex,))
    sql('DELETE FROM sends WHERE job=?',(key.hex,))
    shutil.rmtree(root/key.hex, ignore_errors=True)
    return True


@app.get('/clean/{key}/{i}')
def clean_media(key:uuid.UUID,i:int):
    file=root/key.hex/f'clean-{i}.mp4'
    if not file.is_file():
        raise HTTPException(404)
    return FileResponse(file,media_type='video/mp4')


class Line(BaseModel):
    start:float=Field(ge=0,le=100)
    end:float=Field(ge=0,le=100)
    text:str=Field(max_length=100)


@app.post('/edit/{key}/{i}')
def edit(key:uuid.UUID,i:int,request:Request,lines:list[Line],options:Options=Depends()):
    if request.headers.get('x-cutvion')!='1':
        raise HTTPException(403)
    path=root/key.hex
    job=read_job(key)
    if not 0<=i<len(job['clips']) or not (path/f'clean-{i}.mp4').is_file() or len(lines)>250:
        raise HTTPException(400)
    cues=[]
    for line in lines:
        if not line.text.strip():
            continue
        if line.end>job["clips"][i]["duration"]+.15 or line.end<=line.start or (cues and line.start<cues[-1][1]):
            raise HTTPException(422)
        cues.append((line.start,line.end,' '.join(line.text.split())))
    tmp=tempfile.TemporaryDirectory(dir=path)
    try:
        name=f'clean-{i}.mp4'
        os.link(path/name,Path(tmp.name)/name)
        studio.burn(Path(tmp.name),i,cues,options.color,options.size,options.position)
        return FileResponse(Path(tmp.name)/f'{i}.mp4',media_type='video/mp4',
                            filename=f'Cutvion-edit-{i+1}.mp4',background=BackgroundTask(tmp.cleanup))
    except Exception:
        tmp.cleanup()
        raise


def read_job(key):
    rows=sql('SELECT data FROM jobs WHERE id=?',(key.hex,))
    if not rows:
        raise HTTPException(404)
    return json.loads(rows[0][0])


@app.post('/cancel/{key}')
def cancel(key:uuid.UUID,request:Request):
    if request.headers.get('x-cutvion')!='1':
        raise HTTPException(403)
    if read_job(key)['stage'] in ('done','error'):
        raise HTTPException(409)
    (root/key.hex/'cancel.request').touch()
    stopping.add(key.hex)
    return True




class Draft(BaseModel):
    post:str=Field(max_length=2200)
    state:Literal['draft','ready','published']='draft'
    platform:Literal['TikTok','Shorts','Reels','Telegram','VK']='Shorts'
    planned:datetime|None=None
    views:int|None=Field(default=None,ge=0,le=10**11)
    retention:list[float]=Field(default_factory=list,max_length=100)
    cues:list[Line]|None=Field(default=None,max_length=250)


@app.get('/drafts')
def drafts():
    return {f'{key}/{part}':json.loads(data) for key,part,data in sql('SELECT job,part,data FROM drafts')}


@app.put('/drafts/{key}/{i}')
def save_draft(key:uuid.UUID,i:int,draft:Draft,request:Request):
    if request.headers.get('x-cutvion')!='1':
        raise HTTPException(403)
    job=read_job(key)
    if not 0<=i<len(job['clips']):
        raise HTTPException(404)
    if any(not 0<=p<=100 for p in draft.retention):
        raise HTTPException(422)
    previous=0
    for cue in draft.cues or []:
        if cue.start<previous or cue.end<=cue.start or cue.end>job['clips'][i]['duration']+.15:
            raise HTTPException(422)
        previous=cue.end
    sql('INSERT OR REPLACE INTO drafts VALUES (?,?,?)',(key.hex,i,draft.model_dump_json()))
    return draft


def srt(cues):
    return ''.join(f'{n}\n{engine.stamp(a)} --> {engine.stamp(b)}\n{s}\n\n'
                   for n,(a,b,s) in enumerate(cues,1))


@app.get('/pack/{key}')
def pack(key:uuid.UUID):
    job=read_job(key)
    if job['stage'] not in ('done','error') or not job['clips']:
        raise HTTPException(409)
    folder=root/key.hex
    paths=[folder/f'{i}.mp4' for i in range(len(job['clips']))]
    if not all(p.is_file() for p in paths):
        raise HTTPException(404)
    if sum(p.stat().st_size for p in paths)+512*1024**2>shutil.disk_usage(root).free:
        raise HTTPException(507)
    notes={i:json.loads(d) for i,d in sql('SELECT part,data FROM drafts WHERE job=?',(key.hex,))}
    tmp=tempfile.TemporaryDirectory(dir=root,prefix='pack-')
    out=Path(tmp.name)/'Cutvion.zip'
    try:
        with zipfile.ZipFile(out,'w') as archive:
            for i,c in enumerate(job['clips']):
                name=f'Cutvion-{i+1:02}'
                archive.write(paths[i],name+'.mp4')
                draft=notes.get(i,{})
                archive.writestr(name+'.txt',draft.get('post',c.get('post','')))
                if c.get('cues'):
                    archive.writestr(name+'.srt',srt(c['cues']))
                if draft.get('cues'):
                    archive.writestr(name+'-draft.srt',srt([(r['start'],r['end'],r['text']) for r in draft['cues']]))
            archive.writestr('plan.json',json.dumps(notes,ensure_ascii=False,indent=2))
        return FileResponse(out,media_type='application/zip',filename='Cutvion.zip',
                            background=BackgroundTask(tmp.cleanup))
    except Exception:
        tmp.cleanup()
        raise


@app.post('/transfer/{key}/{i}/{kind}')
def transfer_clip(key:uuid.UUID,i:int,kind:Literal['youtube','tiktok','telegram'],request:Request,
                  post:str=Body(embed=True,max_length=2200)):
    if request.headers.get('x-cutvion')!='1' or request.headers.get('x-confirm-send')!=kind:
        raise HTTPException(403)
    if kind not in delivery.enabled():
        raise HTTPException(409)
    job=read_job(key)
    if job['stage'] not in ('done','error') or not 0<=i<len(job['clips']):
        raise HTTPException(404)
    try:
        import httpx
        with httpx.Client(timeout=120,follow_redirects=False,trust_env=False) as client:
            delivery.transfer(client,kind,root/key.hex/f'{i}.mp4',post)
    except Exception:
        raise HTTPException(502,'Check transfer status before retrying') from None
    return {'accepted':True}


def creator_info(client):
    try:
        token=ttlogin.access()
        return token,delivery.creator(client,token)
    except Exception:
        raise HTTPException(409,'Direct Post unavailable') from None


@app.get('/series/{key}')
def series_status(key:uuid.UUID,request:Request):
    import httpx
    if request.headers.get('x-cutvion')!='1':
        raise HTTPException(403)
    read_job(key)
    creator=None
    if 'tiktok' in delivery.enabled():
        with httpx.Client(timeout=15,trust_env=False) as client:
            try:
                _,creator=creator_info(client)
            except HTTPException:
                pass
    return JSONResponse({'creator':creator,'sent':sql('SELECT part,mode,state FROM sends WHERE job=?',(key.hex,))},
                        headers={'Cache-Control':'no-store'})


class SeriesItem(BaseModel):
    post:str=Field(max_length=2200)
    username:str=''
    privacy:str=''


@app.post('/series/{key}/{i}/{mode}')
def send_part(key:uuid.UUID,i:int,mode:Literal['direct','inbox'],item:SeriesItem,request:Request):
    import httpx
    if request.headers.get('x-cutvion')!='1' or request.headers.get('x-confirm-send')!=mode:
        raise HTTPException(403)
    job=read_job(key)
    if job['stage'] not in ('done','error') or not 0<=i<len(job['clips']):
        raise HTTPException(404)
    if 'tiktok' not in delivery.enabled():
        raise HTTPException(409)
    args=(key.hex,i,mode)
    with httpx.Client(timeout=120,trust_env=False) as client:
        direct=None
        if mode=='direct':
            token,creator=creator_info(client)
            if (item.username!=creator['creator_username'] or item.privacy not in creator['privacy_level_options']
                    or job['clips'][i]['duration']>creator['max_video_post_duration_sec']):
                raise HTTPException(409)
            direct=dict(token=token,privacy=item.privacy)
        try:
            sql("INSERT INTO sends VALUES (?,?,?,'pending')",args)
        except sqlite3.IntegrityError:
            raise HTTPException(409,'Already attempted') from None
        try:
            delivery.transfer(client,'tiktok',root/key.hex/f'{i}.mp4',item.post,direct=direct)
        except delivery.Quota:
            sql('DELETE FROM sends WHERE job=? AND part=? AND mode=?',args)
            raise HTTPException(429) from None
        except Exception:
            raise HTTPException(502,'Check TikTok before retrying') from None
        sql("UPDATE sends SET state='accepted' WHERE job=? AND part=? AND mode=?",args)
    return {'accepted':True}
