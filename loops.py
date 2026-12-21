"""Generate evolving, silent lower panels locally without external assets."""
import subprocess
import numpy as np


def frames(style, seconds=5, interval=10):
    y,x=np.mgrid[-144:144,-180:180]
    radius=np.hypot(x,y)
    angle=np.arctan2(y,x)
    yy,xx=np.mgrid[-20:21,-25:26]
    first=1 if style=='waves' else 0
    for k in range(int(np.ceil(seconds*24))):
        phase=k//(24*interval)
        t=k*np.pi/60 + .39*phase
        if (first+phase)%2==0:
            r=radius+5*np.sin(angle*(5+phase%4)-t*1.73)+2*np.sin(angle*9+t*3)
            d=np.abs((r-t*38/(2*np.pi))%38-19)
            glow=np.exp(-d/4)*(0.65+0.35*np.cos(angle*3+t*2+radius*.05))
            core=np.exp(-d**2/1.6)
            shade=np.clip((162-radius)/42,0,1)
            img=np.stack([300*glow+160*core,108*glow+156*core,24*glow+110*core],2)
            img=img*shade[:,:,None]+[10,5,21]
        else:
            img=np.zeros((288,360,3),dtype=float)+[4,9,24]
            wave=np.sin(np.hypot(xx,yy)*(.52+.025*phase)-1.77*t)+.5*np.cos(xx*.35+t)
            cx=180+xx*8+3*np.cos(yy*.22+t)
            cy=144+yy*6+13*wave
            light=(wave+1.5)/3
            color=np.stack([50+150*light,92+152*light,225+30*light],2)
            for dx in range(-3,4):
                for dy in range(-3,4):
                    if dx*dx+dy*dy>10:
                        continue
                    a,b=cx.astype(int)+dx,cy.astype(int)+dy
                    mask=(a>=0)&(a<360)&(b>=0)&(b<288)
                    shine=np.exp(-((dx+1)**2+(dy+1)**2)/3)
                    img[b[mask],a[mask]]=color[mask]*(.65-.09*dy)+80*shine
        if phase>=2:
            img=np.roll(img,(phase//2)%3,axis=2)
        yield np.clip(img,0,255).astype('uint8').tobytes()


def generate(folder,style,seconds=5,interval=10):
    with subprocess.Popen(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-s','360x288',
                           '-pix_fmt','rgb24','-r','24','-i','-','-c:v','libx264','-threads','2',
                           '-preset','veryfast','-crf','15','-pix_fmt','yuv420p','-f','mp4','bottom'],
                          cwd=folder,stdin=subprocess.PIPE) as proc:
        for frame in frames(style,seconds,interval):
            proc.stdin.write(frame)
        proc.stdin.close()
        if proc.wait(timeout=45):
            raise RuntimeError('background')
