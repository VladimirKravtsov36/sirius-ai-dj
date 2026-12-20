# 7. Кеш по содержимому. В двухдорожечном режиме объединяем всё, кроме вокала.
import hashlib, pathlib, numpy as np, soundfile as sf, subprocess, json
from pathlib import Path
KEY = hashlib.sha256(Path(SRC_AUDIO).read_bytes()).hexdigest()[:16]
ROOT = Path(SEP_DIR)/KEY
ROOT.mkdir(exist_ok=True,parents=True)
SR = 44100
original = ROOT/'original.wav'
if not original.exists():
    sh(['ffmpeg','-loglevel','error','-y','-i',SRC_AUDIO,'-ar',str(SR),'-ac','2','-c:a','pcm_f32le',str(original)])
def read(path):
    x, rate = sf.read(path,always_2d=True,dtype='float32')
    if rate!=SR:
        from scipy.signal import resample_poly
        x=resample_poly(x,SR,rate,axis=0)
    return x
def separate(model, names):
    paths={key:ROOT/model/'original'/(key+'.wav') for key in names}
    if not all(p.exists() and sf.info(p).frames==sf.info(original).frames for p in paths.values()):
        flags=['--two-stems=vocals'] if model=='htdemucs' else []
        sh([sys.executable,'-m','demucs','--float32','--clip-mode','clamp',*flags,'-n',model,'-o',str(ROOT),str(original)])
    return paths
two=separate('htdemucs',['vocals','no_vocals'])
six={} if args.recipe not in ('scratch','stems') else separate('htdemucs_6s',['vocals','drums','bass','guitar','piano','other'])
def tracks(target):
    if target in ('vocals','instrumental'):
        key='vocals' if target=='vocals' else 'no_vocals'
        return two[key], [p for k,p in two.items() if k!=key]
    keys=target.split('+')
    if not set(keys)<=set(six) or len(set(keys))!=len(keys) or len(keys)==6:
        raise ValueError(target)
    path=ROOT/(target+'.wav')
    if not path.exists():
        sf.write(path,sum(read(six[k]) for k in keys),SR,subtype='FLOAT')
    return path,[p for k,p in six.items() if k not in keys]
print(ROOT, list(two), list(six))
