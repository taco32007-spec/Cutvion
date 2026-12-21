"""Optional, explicit private transfers. No credentials in forms, SQLite or job logs."""
import os
import ttlogin
from urllib.parse import urlsplit


def enabled():
    return [k for k,ok in {
        'youtube':os.getenv('CUTVION_YOUTUBE_TOKEN'),
        'tiktok':ttlogin.active() or os.getenv('CUTVION_TIKTOK_TOKEN'),
        'telegram':os.getenv('CUTVION_BOT_TOKEN') and os.getenv('CUTVION_CHAT_ID','').isdigit()
    }.items() if ok]


def target(raw,domain):
    parsed=urlsplit(raw)
    if parsed.scheme!='https' or not (parsed.hostname or '').endswith('.'+domain) or parsed.username:
        raise ValueError('upload host')
    return raw


def transfer(client,kind,file,post):
    if kind not in enabled():
        raise ValueError('disabled')
    size=file.stat().st_size
    with file.open('rb') as stream:
        if kind=='telegram':
            if size>50_000_000:
                raise ValueError('file size')
            r=client.post('https://api.telegram.org/bot'+os.environ['CUTVION_BOT_TOKEN']+'/sendVideo',
                          data={'chat_id':os.environ['CUTVION_CHAT_ID'],'caption':post[:500]},
                          files={'video':('Cutvion.mp4',stream,'video/mp4')})
            if not r.raise_for_status().json()['ok']:
                raise ValueError('delivery failed')
            return
        token=ttlogin.access() if kind=='tiktok' else os.environ['CUTVION_YOUTUBE_TOKEN']
        auth={'Authorization':'Bearer '+token}
        if kind=='youtube':
            post=post.replace('<','').replace('>','').strip() or 'Cutvion'
            r=client.post('https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status&notifySubscribers=false',
                headers={**auth,'X-Upload-Content-Length':str(size),'X-Upload-Content-Type':'video/mp4'},
                json={'snippet':{'title':post.splitlines()[0][:90],'description':post.encode()[:4900].decode(errors='ignore')},
                      'status':{'privacyStatus':'private'}})
            url=target(r.raise_for_status().headers['location'],'googleapis.com')
            client.put(url,headers={**auth,'Content-Type':'video/mp4','Content-Length':str(size)},
                       content=stream).raise_for_status()
            return
        chunk=min(10_000_000,size)
        count=size//chunk
        result=client.post('https://open.tiktokapis.com/v2/post/publish/inbox/video/init/',
            headers=auth,json={'source_info':{'source':'FILE_UPLOAD','video_size':size,
            'chunk_size':chunk,'total_chunk_count':count}}).raise_for_status().json()
        url=target(result['data']['upload_url'],'tiktokapis.com')
        for n in range(count):
            start=n*chunk
            end=size if n==count-1 else start+chunk
            r=client.put(url,headers={'Content-Type':'video/mp4','Content-Range':f'bytes {start}-{end-1}/{size}'},
                         content=stream.read(end-start))
            if r.status_code!=(201 if end==size else 206):
                raise ValueError('chunk rejected')
