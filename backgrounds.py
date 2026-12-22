"""Private, per-job background playlists. Never extract user-supplied paths."""
import hashlib
from pathlib import Path
import zipfile

import engine
import loops

import storage
MEDIA = {'.mp4', '.mov', '.webm', '.mkv'}


def collect(folder, uploads):
    if len(uploads)>12:
        raise ValueError('count')
    seen=set()
    remaining=storage.available(folder)
    def add(stream):
        nonlocal remaining
        if len(seen)>=12:
            raise ValueError('count')
        target=folder/f'panel-{len(seen)}'
        digest=hashlib.sha256()
        with target.open('wb') as out:
            while chunk:=stream.read(1024**2):
                remaining-=len(chunk)
                if remaining<0:
                    raise storage.OutOfSpace
                digest.update(chunk)
                storage.write(folder,out,chunk)
        if not target.stat().st_size or digest.digest() in seen:
            target.unlink()
        else:
            seen.add(digest.digest())

    for u in uploads:
        if (u.filename or '').lower().endswith('.zip'):
            with zipfile.ZipFile(u.file) as z:
                if len(z.infolist())>128:
                    raise ValueError('count')
                for item in z.infolist():
                    name=Path(item.filename)
                    if '__MACOSX' in name.parts or name.name.startswith('.') or name.suffix.lower() not in MEDIA:
                        continue
                    if item.file_size>remaining:
                        raise storage.OutOfSpace
                    if item.flag_bits & 1:
                        raise ValueError('archive')
                    with z.open(item) as stream:
                        add(stream)
        else:
            add(u.file)
    if not seen:
        raise ValueError('empty')
    return len(seen)


def prepare(folder,style,length,interval,rotation=0):
    remaining=length
    clips=[]
    files=sorted(folder.glob('panel-*'),key=lambda f:int(f.name.split('-')[1]))
    rotation%=max(1,len(files))
    for path in files[rotation:]+files[:rotation]:
        if remaining<.01:
            break
        seconds,_=engine.inspect_video(folder,path.name)
        take=min(seconds,interval or length,remaining)
        clips.append((path.name,take))
        remaining-=take
    if remaining>.01:
        loops.generate(folder,style,remaining+.15,interval or 10)
        clips.append(('bottom',remaining))
    return clips
