"""Private, sequential upload sessions for the single-process studio."""
import os
import shutil
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
import storage

MAX_PART = 4 * 1024**2
TTL = 24 * 3600


class Asset(BaseModel):
    size: int = Field(gt=0)
    archive: bool = False


class Batch(BaseModel):
    video: Asset | None = None
    bottom: list[Asset] = Field(default_factory=list, max_length=12)

    def files(self):
        return ([self.video] if self.video else []) + self.bottom


async def private(request: Request):
    if request.headers.get('x-cutvion') != '1':
        raise HTTPException(403)


def routes(root: Path):
    router = APIRouter(prefix='/uploads', dependencies=[Depends(private)])
    staging = root / '.uploads'
    staging.mkdir(exist_ok=True, mode=0o700)

    def expire():
        for path in staging.iterdir():
            if path.is_dir() and time.time()-path.stat().st_mtime > TTL:
                shutil.rmtree(path, ignore_errors=True)

    expire()

    @router.post('')
    async def begin(batch: Batch):
        expire()
        if not batch.files() or (batch.video and batch.video.archive):
            raise HTTPException(422)
        storage.require(root, sum(x.size for x in batch.files()))
        session = staging / uuid.uuid4().hex
        session.mkdir()
        (session/'manifest').write_text(batch.model_dump_json())
        return {'id': session.name}

    @router.put('/{session}/{index}')
    async def part(request: Request, session: uuid.UUID, index: int, offset: int):
        # Buffer just one bounded request. A disconnect cannot leave half a part.
        data = bytearray()
        async for chunk in request.stream():
            if len(data)+len(chunk) > MAX_PART:
                raise HTTPException(413)
            data.extend(chunk)
        if not data or offset < 0:
            raise HTTPException(400)
        folder = staging/session.hex
        if not folder.is_dir():
            raise HTTPException(404)
        files = Batch.model_validate_json((folder/'manifest').read_text()).files()
        if not 0 <= index < len(files) or offset + len(data) > files[index].size:
            raise HTTPException(422)
        # No await between offset validation and append.
        path = folder/str(index)
        with path.open('a+b') as out:
            if offset == out.tell():
                try:
                    storage.write(folder, out, data)
                    out.flush()
                except OSError:
                    out.truncate(offset)
                    raise HTTPException(507)
            elif offset+len(data) == out.tell():
                out.seek(offset)
                if out.read() != data:
                    raise HTTPException(409)
            else:
                raise HTTPException(409)
        os.utime(folder, None)
        return {'next':offset+len(data)}

    @router.delete('/{session}')
    async def discard(session: uuid.UUID):
        shutil.rmtree(staging/session.hex, ignore_errors=True)
        return {'removed':True}

    return router
