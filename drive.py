"""Public Google Drive files only. A shared URL never becomes an arbitrary HTTP target."""
import re
import time
from urllib.parse import parse_qs, urlencode, urlsplit, urljoin
import httpx
import storage

class DriveError(Exception):
    pass


def canonical(u):
    query=parse_qs(u.query)
    match=re.fullmatch(r'/file/(?:u/\d+/)?d/([\w-]+)(?:/view|/preview|/edit)?/?',u.path)
    if match:
        ident=match[1]
    elif u.path.rstrip('/') in ('/open','/uc'):
        ident=query.get('id',[''])[0]
    else:
        raise ValueError
    if not re.fullmatch('[a-zA-Z0-9_-]{10,180}',ident):
        raise ValueError
    params={'export':'download','id':ident}
    resource=query.get('resourcekey',[''])[0]
    if resource:
        if not re.fullmatch('[a-zA-Z0-9_-]{1,200}',resource):
            raise ValueError
        params['resourcekey']=resource
    return 'Google Drive','https://drive.usercontent.google.com/download?'+urlencode(params)


def download(folder,url,limit,transport=None):
    until=time.monotonic()+3*3600
    try:
        with httpx.Client(timeout=25,trust_env=False,transport=transport) as client:
            for _ in range(5):
                u=urlsplit(url)
                if (u.scheme!='https' or u.netloc not in ('drive.google.com','drive.usercontent.google.com')
                        and not re.fullmatch(r'[a-z0-9.-]+\.googleusercontent\.com',u.netloc)):
                    raise DriveError('driveAccess')
                with client.stream('GET',url) as r:
                    if r.is_redirect:
                        url=urljoin(url,r.headers['location'])
                        continue
                    if r.status_code!=200 or 'html' in r.headers.get('content-type','').lower():
                        raise DriveError('driveAccess')
                    if int(r.headers.get('content-length',0))>limit:
                        raise DriveError('driveSize')
                    with (folder/'source').open('wb') as out:
                        for chunk in r.iter_bytes(256*1024):
                            if time.monotonic()>until:
                                raise DriveError('driveTimeout')
                            if out.tell()+len(chunk)>limit:
                                raise DriveError('driveSize')
                            storage.write(folder,out,chunk)
                        if not out.tell():
                            raise DriveError('driveAccess')
                    return
    except (httpx.HTTPError,ValueError,KeyError) as exc:
        raise DriveError('driveAccess') from exc
    raise DriveError('driveAccess')
