"""Public single-video imports. Never forward arbitrary URLs or account cookies."""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

LIMIT = 200 * 1024**2


def canonical(raw):
    if not raw or len(raw)>2048 or any(ord(c)<33 for c in raw):
        raise ValueError
    u=urlsplit(raw)
    host=u.netloc.lower().removeprefix('www.')
    path=u.path.rstrip('/')
    if u.scheme!='https':
        raise ValueError
    if host=='drive.google.com':
        import drive
        return drive.canonical(u)
    if host in ('twitch.tv','m.twitch.tv'):
        if re.fullmatch(r'/videos/[0-9]+',path):
            return 'Twitch', 'https://www.twitch.tv'+path
        clip=re.fullmatch(r'/[A-Za-z0-9_]+/clip/([a-zA-Z0-9_-]+)',path)
        if clip:
            return 'Twitch','https://clips.twitch.tv/'+clip[1]
    if host=='clips.twitch.tv' and re.fullmatch('/[a-zA-Z0-9_-]+',path):
        return 'Twitch','https://clips.twitch.tv'+path
    if host=='animationdigitalnetwork.com' and re.fullmatch(
            r'/(?:de/)?video/[\w-]+/[0-9]+(?:-[\w-]+)?',path):
        return 'ADN','https://animationdigitalnetwork.com'+path
    if host=='bilibili.tv' and re.fullmatch(
            r'/(?:[a-zA-Z]{2}/)?(?:play/[0-9]+/[0-9]+|video/[0-9]+)',path):
        return 'Bilibili','https://www.bilibili.tv'+path
    if host in ('vk.com','m.vk.com','vkvideo.ru','m.vkvideo.ru'):
        if re.fullmatch(r'/video-?[0-9]{1,14}_[0-9]{1,14}',path):
            return 'VK Video','https://vkvideo.ru'+path
    if host=='rutube.ru' and re.fullmatch(r'/video/[0-9a-fA-F]{32}',path):
        return 'RUTUBE','https://rutube.ru'+path+'/'
    vid=''
    if host in ('youtube.com','m.youtube.com','music.youtube.com'):
        if path=='/watch':
            vid=parse_qs(u.query).get('v',[''])[0]
        elif path.startswith(('/shorts/','/live/','/embed/')):
            vid=path.split('/',2)[2]
    if host=='youtu.be':
        vid=path[1:]
    if re.fullmatch('[a-zA-Z0-9_-]{11}',vid):
        return 'YouTube','https://www.youtube.com/watch?v='+vid
    raise ValueError


def download(folder,url,offset,span):
    with tempfile.TemporaryDirectory(dir=folder,prefix='import-') as tmp:
        args=[sys.executable,'-m','yt_dlp','--ignore-config','--no-plugin-dirs',
              '--js-runtimes','node','--no-playlist','--no-progress','--quiet','--no-cache-dir',
              '--match-filters','!is_live','--socket-timeout','15',
              '--retries','1','--extractor-retries','1','--fragment-retries','1',
              '--download-sections',f'*{offset}-{offset+span}',
              '-f','b[height<=720]/bv[height<=720]+ba/b[height<=?1080]',
              '--force-keyframes-at-cuts','--merge-output-format','mp4',
              '-o','media.%(ext)s','--',url]
        env={k:os.environ[k] for k in ('PATH','HOME','LANG','SSL_CERT_FILE','VIRTUAL_ENV','PYTHONUSERBASE') if k in os.environ}
        with subprocess.Popen(args,cwd=tmp,env=env,start_new_session=True,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as p:
            deadline=time.monotonic()+360
            try:
                while p.poll() is None:
                    if time.monotonic()>deadline or sum(f.stat().st_size for f in Path(tmp).glob('*') if f.is_file())>LIMIT:
                        raise TimeoutError
                    time.sleep(.4)
            finally:
                if p.poll() is None:
                    try:
                        os.killpg(p.pid,signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        files=list(Path(tmp).glob('media.*'))
        if p.returncode or len(files)!=1 or not 0<files[0].stat().st_size<=LIMIT:
            raise ValueError
        files[0].replace(folder/'source')
