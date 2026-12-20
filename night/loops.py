"""Series 9: equal-length, matched-RMS references from fixed stereo stems."""
from pathlib import Path
import numpy as np
import soundfile as sf

SR=44100
# riff start, chorus start, riff period (seconds)
CUTS={'du':(20,94,7.68),'psy':(25,65,7.10)}
KINDS=('loop-guitar','loop-duo','loop-chorus','loop-level')

def loop(work,track,kind):
    riff,chorus,seconds=CUTS[track]
    start=(chorus if kind=='loop-chorus' else riff)*SR
    length=round(seconds*SR)
    fade=round(.012*SR)
    def part(model,key):
        x,rate=sf.read(work/model/track/(key+'.wav'),start=start,
                       frames=length+fade,dtype='float32',always_2d=True)
        if rate!=SR or x.shape!=(length+fade,2):
            raise ValueError('Unexpected stem format')
        return x
    if kind=='loop-chorus':
        x=part('htdemucs','no_vocals')
    else:
        x=part('htdemucs_6s','guitar')
        if kind=='loop-duo':
            x+=part('htdemucs_6s','drums')
    w=np.linspace(0,1,fade,dtype='float32')[:,None]
    x[:fade]=x[-fade:]*(1-w)+x[:fade]*w
    x=x[:length]
    if kind=='loop-level':
        # Smooth shared stereo gain over a circular 250 ms window.
        from scipy.ndimage import uniform_filter1d
        env=np.sqrt(np.maximum(1e-10,uniform_filter1d((x*x).mean(1),SR//4,mode='wrap')))
        x*=np.clip(np.median(env)/env,.5,2)[:,None]
    y=np.tile(x,((30*SR+length-1)//length,1))[:30*SR]
    rms=np.sqrt(np.mean(y*y))
    if not np.isfinite(rms) or rms<1e-5:
        raise ValueError('Invalid reference')
    return y*(.06/rms)

if __name__=='__main__':
    work=Path('/workspace/ai-dj/night/work')
    for track in CUTS:
        for kind in KINDS:
            y=loop(work,track,kind)
            path=work/f'ref-{track}-{kind}.wav'
            sf.write(path,y,SR,subtype='FLOAT')
            check,rate=sf.read(path,dtype='float32')
            assert rate==SR and check.shape==(30*SR,2) and np.array_equal(check,y)
            print(track,kind,round(float(np.max(abs(y))),3),round(float(np.sqrt(np.mean(y*y))),4))
