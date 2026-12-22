"""Media operations. Run in a private working directory per job."""
import array
import html
import numpy as np
import json
import math
import subprocess
import textwrap
from functools import lru_cache


def run(*args, folder, timeout=600):
    return subprocess.run(args, cwd=folder, check=True, timeout=timeout,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


MAX_SECONDS = 3 * 60 * 60
SPEECH_WINDOW = 600

INPUT = ['-protocol_whitelist', 'file', '-format_whitelist', 'mov,matroska,webm']


def inspect_video(folder, filename='source'):
    info = json.loads(run('ffprobe', '-v', 'error', *INPUT, '-show_streams',
                          '-show_format', '-of', 'json', filename, folder=folder, timeout=30))
    track = next(t for t in info['streams'] if t['codec_type'] == 'video'
                 and not t.get('disposition', {}).get('attached_pic'))
    length = float(track.get('duration') or info['format']['duration'])
    if not 1 <= length <= MAX_SECONDS or track['width'] * track['height'] > 9000000:
        raise ValueError('limit')
    return length, any(t['codec_type'] == 'audio' for t in info['streams'])


def levels(folder, total):
    samples = run('ffmpeg', '-v', 'error', *INPUT, '-i', 'source', '-vn',
                  '-t', str(total), '-ac', '1', '-ar', '2000', '-f', 's16le', '-',
                  folder=folder)
    pcm = array.array('h', samples)
    return [math.log1p(sum(x*x for x in pcm[i:i+2000])/2000)
            for i in range(0, len(pcm), 2000)]


@lru_cache(maxsize=1)
def model(name="small"):
    from faster_whisper import WhisperModel
    return WhisperModel(name, device='cpu', compute_type='int8', cpu_threads=2)


def select_russian(folder):
    tracks = json.loads(run('ffprobe','-v','error',*INPUT,'-select_streams','a',
                            '-show_entries','stream=index:stream_tags=language','-of','json',
                            'source',folder=folder))['streams']
    if len(tracks)<2:
        return
    chosen=next((x for x in tracks if x.get('tags',{}).get('language','').lower() in
                 ('rus','ru','ru-ru')),None)
    if chosen:
        run('ffmpeg','-v','error','-y',*INPUT,'-i','source','-map','0:V:0','-map',
            '0:'+str(chosen['index']),'-c','copy','audio.mkv',folder=folder)
        (folder/'audio.mkv').replace(folder/'source')


class LanguageError(Exception):
    pass


def speech(folder, russian=False, total=MAX_SECONDS, progress=None, quality="small", resume=None, checkpoint=None):
    # Bound Whisper memory independently of the length of the recording.
    start,confirmed,result=resume or (0,False,[])
    for offset in range(start,math.ceil(min(total,MAX_SECONDS)),SPEECH_WINDOW):
        if progress:
            progress(offset/total)
        span=min(SPEECH_WINDOW,total-offset)
        raw=run('ffmpeg','-v','error',*INPUT,'-ss',str(offset),'-i','source','-map','0:a:0',
                '-t',str(span),'-ar','16000','-ac','1','-f','f32le','-',folder=folder)
        if not raw:
            break
        segments,info=model(quality).transcribe(np.frombuffer(raw,dtype=np.float32), beam_size=5 if quality=="small" else 3,
            condition_on_previous_text=False,
            vad_filter=True, word_timestamps=True, language='ru' if confirmed else None)
        groups=group_words(segments)
        if russian and not confirmed:
            if info.language=='ru' and info.language_probability>=.55:
                confirmed=True
            elif groups or len(raw)<span*16000*4:
                raise LanguageError
        result.extend((offset+a,offset+min(b,span),s) for a,b,s in groups if a<span)
        if checkpoint:
            checkpoint(offset+SPEECH_WINDOW,confirmed,result)
    return result


def group_words(segments):
    groups=[]
    for segment in segments:
        if not segment.words:
            groups.append((segment.start,segment.end,segment.text.strip()))
            continue
        chunk=[]
        for w in segment.words:
            if chunk and (len(''.join(i.word for i in chunk)+w.word)>19
                          or chunk[-1].word.rstrip().endswith((".","!","?","…")) or w.start-chunk[-1].end>.45 or len(chunk)>=4):
                groups.append((chunk[0].start,chunk[-1].end,''.join(i.word for i in chunk).strip()))
                chunk=[]
            chunk.append(w)
        if chunk:
            groups.append((chunk[0].start,chunk[-1].end,''.join(i.word for i in chunk).strip()))
    return groups


def highlights(volume, words, total, length, count):
    scores = list(volume[:math.ceil(total)])
    scores.extend([0.] * (math.ceil(total)-len(scores)))
    for a, b, line in words:
        bonus = 1 + 2 * any(x in line.lower() for x in ('!', '?', 'ого', 'жесть', 'wow', 'ахах'))
        for i in range(max(0, int(a)), min(math.ceil(b), len(scores))):
            scores[i] += bonus
    if not any(scores) or max(scores)-min(scores) < .01:
        return [i*length for i in range(count) if (i+1)*length <= total+.001]
    ranked = sorted(range(len(scores)), key=lambda i: scores[i] + .2*sum(scores[max(i-1,0):i+2]), reverse=True)
    starts = []
    for i in ranked:
        start = min(total-length, max(0, i-length*.45))
        if all(abs(start-other) >= length-.001 for other in starts):
            starts.append(start)
            if len(starts) == count:
                break
    return sorted(starts)


def stamp(t):
    m, ms = divmod(round(t*1000), 60000)
    return f'{m//60:02}:{m%60:02}:{ms//1000:02},{ms%1000:03}'


def highlight(text):
    tokens=text.upper().split()
    if not tokens:
        return ''
    idx=max(range(len(tokens)),key=lambda i:(any(c.isdigit() for c in tokens[i]),len(tokens[i])))
    color='#FF5151' if '!' in text else '#FFD04A'
    tokens=[html.escape(w,quote=False) for w in tokens]
    if len(tokens[idx])>=4 or '!' in text or any(c.isdigit() for c in text):
        tokens[idx]=f'<font color="{color}">{tokens[idx]}</font>'
    return ' '.join(tokens)


def render(folder, name, start, length, words, split=False, playlist=None, source="source", top=640):
    lines = []
    for a, b, line in words:
        a, b = max(0, a-start), min(length, b-start)
        if b <= a or not line:
            continue
        chunks = textwrap.wrap(line, 23 if split else 36)
        for i, part in enumerate(chunks):
            if split:
                part=highlight(part)
            step = (b-a)/len(chunks)
            lines.append(f'{len(lines)+1}\n{stamp(a+i*step)} --> {stamp(a+(i+1)*step)}\n{part}\n\n')
    vf = ('split[bg][fg];[bg]scale=180:320:force_original_aspect_ratio=increase,'
          'crop=180:320,boxblur=9:2,eq=brightness=-0.16,scale=720:1280[b];'
          '[fg]scale=720:1280:force_original_aspect_ratio=decrease:force_divisible_by=2[f];'
          '[b][f]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30')
    extra=[]
    if split:
        panels=[]
        for i,(filename,seconds) in enumerate(playlist or [('bottom',length)],1):
            extra.extend([*INPUT,'-threads','1','-t',str(seconds),'-i',filename])
            panels.append(f'[{i}:V:0]setpts=PTS-STARTPTS,fps=30,'
                          f'scale=720:{1280-top}:force_original_aspect_ratio=increase,crop=720:{1280-top},'
                          f'format=yuv420p,setsar=1[panel{i}]')
        inputs=''.join(f'[panel{i+1}]' for i in range(len(panels)))
        vf=('[0:V:0]split[bg][fg];[bg]scale=180:160:force_original_aspect_ratio=increase,'
            'crop=180:160,boxblur=9:2,eq=brightness=-0.16,scale=720:640[b];'
            '[fg]scale=720:640:force_original_aspect_ratio=decrease:force_divisible_by=2[f];'
            '[b][f]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,setpts=PTS-STARTPTS[top];'
            +';'.join(panels)+';'+inputs+f'concat=n={len(panels)}:v=1:a=0,'
            'fps=30,tpad=stop_mode=clone:stop_duration=0.5[low];'
            '[top][low]vstack=shortest=1')
        head,tail=vf.split(';'+panels[0],1)
        vf=head.replace('720:640',f'720:{top}').replace('180:160',f'180:{top//4}')+';'+panels[0]+tail
    if lines:
        (folder/'captions.srt').write_text(''.join(lines), encoding='utf8')
        vf += ",subtitles=captions.srt:force_style='FontName=DejaVu Sans,FontSize=14,Bold=1,Outline=1,MarginV=45,MarginL=8,MarginR=8'"
        if split:
            vf=vf.split(',subtitles=')[0]+(",subtitles=captions.srt:force_style='FontName=DejaVu Sans,"
                "FontSize=12,Bold=1,Outline=1,Shadow=1,Alignment=2,MarginV=172,MarginL=8,MarginR=8'")
    mapping=['-filter_complex_threads','2','-filter_complex',vf+'[out]','-map','[out]'] if split else ['-map','0:V:0','-vf',vf]
    run('ffmpeg', '-v', 'error', '-y', '-filter_threads', '2', '-ss', str(start),
        *INPUT, '-i', source, *extra, '-t', str(length), *mapping, '-map', '0:a:0?',
        '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast',
        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-movflags', '+faststart', name, folder=folder)
    return bool(lines)


@lru_cache(maxsize=1)
def vision_model():
    import onnxruntime as ort
    from huggingface_hub import hf_hub_download
    options=ort.SessionOptions()
    options.intra_op_num_threads=2
    path=hf_hub_download('onnx-community/mobilenet_v2_1.0_224','onnx/model.onnx')
    return ort.InferenceSession(path,options,providers=['CPUExecutionProvider'])


def visual_scores(folder,total,progress=None):
    """Compare successive frames and MobileNet class distributions, in bounded batches."""
    try:
        net=vision_model()
    except Exception:
        net=None
    last=previous=None
    scores=[]
    for offset in range(0,math.ceil(total),60):
        if progress:
            progress(offset/total)
        span=min(60,total-offset)
        raw=run('ffmpeg','-v','error','-threads','2',*INPUT,'-ss',str(offset),'-i','source',
                '-t',str(span),'-an','-vf','fps=1,scale=224:224','-pix_fmt','rgb24',
                '-f','rawvideo','-',folder=folder,timeout=180)
        frames=np.frombuffer(raw,np.uint8).reshape(-1,224,224,3)
        for i in range(math.ceil(span)):
            if i>=len(frames):
                scores.append(0.)
                continue
            frame=frames[i].astype(np.float32)/127.5-1
            delta=0. if last is None else float(np.mean(np.abs(frame-last)))
            last=frame
            novelty=0.
            if net is not None and (offset+i)%3==0:
                try:
                    logits=net.run(None,{net.get_inputs()[0].name:frame.transpose(2,0,1)[None]})[0].flatten()
                    p=np.exp(logits-logits.max())
                    p/=p.sum()
                    if previous is not None:
                        novelty=float(np.abs(p-previous).sum())/2
                    previous=p
                except Exception:
                    net=None
            scores.append(min(delta*6,3.)+3*novelty)
    return scores,net is not None
