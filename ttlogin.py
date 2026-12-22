"""Login Kit for a private single-owner Cutvion instance."""
import json
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlencode,urlsplit
import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse,JSONResponse

router=APIRouter(prefix='/auth/tiktok')
lock=threading.RLock()
pending={}
cookie='__Host-cutvion-state'
endpoint='https://open.tiktokapis.com/v2/oauth/'


def store():
    return Path(os.getenv('CUTVION_HOME',Path.home()/'.cutvion'))/'tiktok.json'


def redirect_uri():
    origin=os.getenv('CUTVION_ORIGIN','').rstrip('/')
    space=os.getenv('CODESPACE_NAME')
    if not origin and space:
        origin='https://'+space+'-8501.app.github.dev'
    u=urlsplit(origin)
    if u.scheme!='https' or not u.hostname or u.username or u.query or u.fragment or u.path:
        return ''
    return origin+'/auth/tiktok/callback'


def config():
    return dict(client_key=os.getenv('CUTVION_TIKTOK_KEY',''),client_secret=os.getenv('CUTVION_TIKTOK_SECRET',''))


def configured():
    return bool(redirect_uri() and all(config().values()))


def read():
    try:
        return json.loads(store().read_text())
    except (OSError,ValueError):
        return {}


def active():
    d=read()
    return bool(configured() and d.get('key')==config()['client_key'] and d.get('refresh_until',0)>time.time())


def post(method,data):
    with httpx.Client(timeout=18,trust_env=False) as client:
        return client.post(endpoint+method+'/',data={**config(),**data}).raise_for_status().json()


def exchange(**params):
    data=post('token',params)
    if 'video.upload' not in data.get('scope','').split(',') or not data.get('refresh_token') or not data.get('access_token'):
        raise ValueError('missing scope or token')
    data.update(key=config()['client_key'],expires=time.time()+int(data['expires_in']),
                refresh_until=time.time()+int(data['refresh_expires_in']))
    with tempfile.NamedTemporaryFile(mode='w',dir=store().parent,delete=False) as tmp:
        json.dump(data,tmp)
    os.replace(tmp.name,store())
    return data['access_token']


def access():
    with lock:
        if not active():
            return os.getenv('CUTVION_TIKTOK_TOKEN')
        d=read()
        if d['expires']>time.time()+120:
            return d['access_token']
        return exchange(grant_type='refresh_token',refresh_token=d['refresh_token'])


@router.get('/status')
def status():
    return JSONResponse(dict(ready=configured(),connected=active(),direct=active() and 'video.publish' in read().get('scope','').split(','),manual=bool(os.getenv('CUTVION_TIKTOK_TOKEN')),
                             callback=redirect_uri()),headers={'Cache-Control':'no-store'})


def validate(req):
    if req.headers.get('x-cutvion')!='1':
        raise HTTPException(403)


@router.post('/start')
def start(request:Request,direct:bool=False):
    validate(request)
    if not configured():
        raise HTTPException(409)
    state=secrets.token_urlsafe(32)
    with lock:
        for k in list(pending):
            if pending[k]<time.time():
                del pending[k]
        pending[state]=time.time()+600
    args=dict(client_key=config()['client_key'],response_type='code',scope='user.info.basic,video.upload'+(',video.publish' if direct or os.getenv('CUTVION_DIRECT')=='1' else ''),
              redirect_uri=redirect_uri(),state=state)
    res=JSONResponse({'url':'https://www.tiktok.com/v2/auth/authorize/?'+urlencode(args)},
                     headers={'Cache-Control':'no-store'})
    res.set_cookie(cookie,state,max_age=600,secure=True,httponly=True,samesite='lax',path='/')
    return res


@router.get('/callback')
def callback(request:Request,state:str='',code:str=''):
    outcome='failed'
    with lock:
        if state and state==request.cookies.get(cookie) and pending.pop(state,0)>time.time() and code and configured():
            try:
                exchange(grant_type='authorization_code',code=code,redirect_uri=redirect_uri())
                outcome='ok'
            except Exception:
                pass
    res=RedirectResponse('/?tiktok='+outcome,status_code=303,
                         headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})
    res.delete_cookie(cookie,path='/',secure=True,httponly=True,samesite='lax')
    return res


@router.post('/disconnect')
def disconnect(request:Request):
    validate(request)
    with lock:
        pending.clear()
        revoked=False
        try:
            if active():
                result=post('revoke',{'token':access()})
                revoked=not result.get('error')
        except Exception:
            pass
        store().unlink(missing_ok=True)
        return {'revoked':revoked}
