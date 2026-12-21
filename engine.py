"""Media operations. Run in a private working directory per job."""
import array
import json
import math
import subprocess
import textwrap
from functools import lru_cache


def run(*args, folder, timeout=600):
    return subprocess.run(args, cwd=folder, check=True, timeout=timeout,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


INPUT = ['-protocol_whitelist', 'file', '-format_whitelist', 'mov,matroska,webm']


def inspect_video(folder):
    info = json.loads(run('ffprobe', '-v', 'error', *INPUT, '-show_streams',
                          '-show_format', '-of', 'json', 'source', folder=folder, timeout=30))
    track = next(t for t in info['streams'] if t['codec_type'] == 'video'
                 and not t.get('disposition', {}).get('attached_pic'))
    length = float(track.get('duration') or info['format']['duration'])
    if not 1 <= length <= 3600 or track['width'] * track['height'] > 9000000:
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
def model():
    from faster_whisper import WhisperModel
    return WhisperModel('tiny', device='cpu', compute_type='int8', cpu_threads=2)


def speech(folder):
    segments, _ = model().transcribe(str(folder/'source'), beam_size=1, vad_filter=True)
    return [(s.start, s.end, s.text.strip()) for s in segments]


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


def render(folder, name, start, length, words):
    lines = []
    for a, b, line in words:
        a, b = max(0, a-start), min(length, b-start)
        if b <= a or not line:
            continue
        chunks = textwrap.wrap(line, 36)
        for i, part in enumerate(chunks):
            step = (b-a)/len(chunks)
            lines.append(f'{len(lines)+1}\n{stamp(a+i*step)} --> {stamp(a+(i+1)*step)}\n{part}\n\n')
    vf = ('split[bg][fg];[bg]scale=180:320:force_original_aspect_ratio=increase,'
          'crop=180:320,boxblur=9:2,eq=brightness=-0.16,scale=720:1280[b];'
          '[fg]scale=720:1280:force_original_aspect_ratio=decrease:force_divisible_by=2[f];'
          '[b][f]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30')
    if lines:
        (folder/'captions.srt').write_text(''.join(lines), encoding='utf8')
        vf += ",subtitles=captions.srt:force_style='FontName=DejaVu Sans,FontSize=14,Bold=1,Outline=1,MarginV=45,MarginL=8,MarginR=8'"
    run('ffmpeg', '-v', 'error', '-y', '-filter_threads', '2', '-ss', str(start),
        *INPUT, '-i', 'source', '-t', str(length), '-map', '0:V:0', '-map', '0:a:0?',
        '-vf', vf, '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast',
        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-movflags', '+faststart', name, folder=folder)
    return bool(lines)
