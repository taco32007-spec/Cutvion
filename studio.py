"""Plan contiguous chapters, then cut and caption using clip-relative times."""
from collections import Counter
import re
from pathlib import Path
import engine


def chapters(total, words, smart=True, visuals=()):
    points=[0.]
    while total-points[-1]>70:
        left=points[-1]
        target=left+60
        if total-target<20:
            target=total-20
        ends=[(abs(b-target)-(5 if s.endswith(('?', '!', '…')) else 0),b)
              for a,b,s in words if left+50<=b<=min(total-15,left+70)
              and s.endswith(('.','?','!','…'))]
        if smart and visuals:
            for sec in range(max(1,int(target)-5),min(len(visuals),int(target)+6)):
                if left+50<=sec<=min(total-15,left+70) and visuals[sec]>1 and not any(a<sec<b for a,b,_ in words):
                    ends.append((abs(sec-target)+2-visuals[sec],sec))
        points.append(min(ends)[1] if smart and ends else target)
    return list(zip(points,points[1:]+[total]))


def smart_end(a,b,words):
    candidates=[(end+(3 if line.endswith(('?', '!', '…')) else 0),end)
                for _,end,line in words if max(a+15,b-6)<=end<=b and line.endswith(('.','?','!','…'))]
    return max(candidates)[1] if candidates else b


def copy_for(words,number):
    text=' '.join(s for _,_,s in words)
    tags=Counter(w for w in re.findall(r'[^\W\d_]{5,}',text.lower()) if w not in
                 {'который','когда','только','чтобы','тогда','сейчас','потому','очень','просто','потом'})
    sentences=re.split(r'(?<=[.!?…])\s+',text)
    def relevance(line):
        keys=set(re.findall(r'[^\W\d_]{5,}',line.lower()))
        return (sum(min(3,tags[k]) for k in keys)/max(1,len(line)**.5)
                +.6*line.endswith(('?','!'))+.4*(18<=len(line)<=140))
    caption=max(sentences,key=relevance)
    if len(caption)>180:
        caption=caption[:180].rsplit(' ',1)[0]+'…'
    return f'Часть {number}'+(' · '+caption if caption else '')+'\n\n#shorts '+ ' '.join('#'+w for w,_ in tags.most_common(3))


def compose(folder,i,start,length,words,hook,trim,audio):
    end=start+length
    cues=[(max(0,a-start),min(length,b-start),s) for a,b,s in words if a<end and b>start]
    # Remove only measured silence. Keep 160 ms either side of the edit.
    cuts=[]
    if trim and audio:
        import subprocess
        log=subprocess.run(['ffmpeg','-hide_banner','-ss',str(start),*engine.INPUT,'-i','source',
                            '-t',str(length),'-vn','-af','silencedetect=n=-38dB:d=1',
                            '-f','null','-'],cwd=folder,stderr=subprocess.PIPE,timeout=120,check=True).stderr.decode(errors='replace')
        a=None
        for kind,ts in re.findall(r'silence_(start|end): ([0-9.]+)',log):
            if kind=='start':
                a=float(ts)
            elif a is not None:
                b=min(length,float(ts))
                if b-a>=1 and not any(x<b and y>a for x,y,_ in cues):
                    cuts.append((a+.16,b-.16))
                a=None
    ranges=[]
    cursor=0
    for a,b in cuts:
        ranges.append((cursor,a))
        cursor=b
    ranges.append((cursor,length))
    if sum(b-a for a,b in ranges)<2:
        ranges=[(0,length)]
    intro=[]
    first=None
    for a,b,s in cues:
        if first is None:
            first=a
        if s.endswith(('!','?','.','…')):
            if first>3 and .65<=b-first<=3:
                intro.append((int(s.endswith(('!','?'))),b-first,first,b))
            first=None
    if hook and intro:
        _,_,a,b=max(intro)
        ranges.insert(0,(a,b))
    if ranges==[(0,length)]:
        return 'source',start,length,cues
    video='edited.mp4'
    graph=[]
    inputs=[]
    elapsed=0.
    mapped=[]
    for n,(a,b) in enumerate(ranges):
        graph.append(f'[0:V:0]trim=start={a}:end={b},setpts=PTS-STARTPTS[v{n}]')
        inputs.append(f'[v{n}]')
        if audio:
            graph.append(f'[0:a:0]atrim=start={a}:end={b},asetpts=PTS-STARTPTS[a{n}]')
            inputs.append(f'[a{n}]')
        mapped.extend((elapsed+max(x,a)-a,elapsed+min(y,b)-a,s) for x,y,s in cues if x<b and y>a)
        elapsed+=b-a
    graph.append(''.join(inputs)+f'concat=n={len(ranges)}:v=1:a={int(audio)}[v]'+('[a]' if audio else ''))
    engine.run('ffmpeg','-v','error','-y','-ss',str(start),'-t',str(length),*engine.INPUT,
               '-i','source','-filter_complex_threads','2','-filter_complex',';'.join(graph),
               '-map','[v]',*(['-map','[a]'] if audio else []),'-c:v','libx264','-preset','veryfast',
               '-threads','2','-crf','18','-c:a','aac',video,folder=folder)
    return video,0,elapsed,mapped


def burn(folder,index,cues,color,size,position):
    master=f'clean-{index}.mp4'
    if not cues:
        import os
        os.link(folder/master,folder/f'{index}.mp4')
        return
    lines=[]
    for a,b,s in cues:
        text=engine.highlight(s.replace('\\','').replace('{','').replace('}','')).replace('#FFD04A',color)
        if text:
            lines.append(f'{len(lines)+1}\n{engine.stamp(a)} --> {engine.stamp(b)}\n{text}\n\n')
    (folder/'captions.srt').write_text(''.join(lines),encoding='utf8')
    vf=("subtitles=captions.srt:force_style='FontName=DejaVu Sans,Bold=1,Outline=1,Shadow=1,"
        f"FontSize={size},MarginV={position},Alignment=2,MarginL=8,MarginR=8'")
    engine.run('ffmpeg','-v','error','-y','-i',master,'-vf',vf,'-c:v','libx264','-preset',
               'veryfast','-threads','2','-c:a','copy','-movflags','+faststart',f'{index}.mp4',folder=folder)
