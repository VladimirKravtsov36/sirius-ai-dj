"""Exploratory audio comparisons on CPU, independent of GPU jobs."""
import os
os.environ.update(CUDA_VISIBLE_DEVICES='',OMP_NUM_THREADS='3',OPENBLAS_NUM_THREADS='1',
                  HF_HOME='/dev/shm/dj-metrics',TOKENIZERS_PARALLELISM='false')
from pathlib import Path
import json,time,traceback
import numpy as np
import torch,soundfile as sf
from scipy.signal import resample_poly, correlate
from huggingface_hub import snapshot_download
from transformers import HubertConfig,HubertModel,ClapModel,ClapProcessor
from plan import jobs

root=Path('/workspace/ai-dj/night')
web=root/'web'
def weights(name,rev):
    return snapshot_download(name,revision=rev,allow_patterns=['*.json','*.txt','pytorch_model.bin'])
name=weights('m-a-p/MERT-v1-95M','12af15fef9d0ac838c3f475bfbbf26d2060dd4f5')
config=HubertConfig.from_pretrained(name)
mert,info=HubertModel.from_pretrained(name,config=config,output_loading_info=True)
assert not any(info.values()),info
name=weights('laion/larger_clap_music_and_speech','195c3a3e68faebb3e2088b9a79e79b43ddbda76b')
processor=ClapProcessor.from_pretrained(name)
clap=ClapModel.from_pretrained(name)
torch.set_grad_enabled(False)
mert.eval()
clap.eval()
cache={}
def unit(x):
    return x/(x.norm(dim=-1,keepdim=True)+1e-8)
def features(key,starts):
    if (key,starts) in cache: return cache[key,starts]
    pieces=[]
    with sf.SoundFile(web/(key+'.mp3')) as f:
        for a in starts:
            f.seek(int(f.samplerate*a))
            pieces.append(resample_poly(f.read(10*f.samplerate,dtype='float32',always_2d=True).mean(1),48000,f.samplerate))
    data=np.stack(pieces)
    y=torch.from_numpy(resample_poly(data,1,2,axis=1))
    y=(y-y.mean(1,keepdim=True))/(y.std(1,keepdim=True)+1e-7)
    music=unit(mert(y).last_hidden_state.mean(1))
    if '-' not in key: cache[key,starts]=(music,data)
    return music,data
def rhythm(x):
    # Positive spectral flux sampled at 100 Hz
    spec=np.abs(np.fft.rfft(x.reshape(-1,480)*np.hanning(480),axis=1))
    flux=np.maximum(np.diff(np.log1p(spec),axis=0),0).mean(1)
    return flux-flux.mean()
def compare(j):
    starts=(j['window'][0],) if 'window' in j else (35,75,120)
    music,data=features(j['id'],starts)
    source,orig=features(j['t'],starts)
    inputs=processor(audio=list(data),sampling_rate=48000,return_tensors='pt')
    # Compare every prompt intervention against the same target caption.
    from plan import styles
    caption=styles[j['target']] if 'target' in j else j['prompt']
    desc=processor(text=[caption],return_tensors='pt',padding=True)
    audio=unit(clap.get_audio_features(**inputs))
    text=unit(clap.get_text_features(**desc))
    out={'clap':float((audio@text.T).mean()),'source':float((music*source).sum(1).mean())}
    if j.get('target') or j['ref']:
        ref,_=features(j.get('target',j['ref']),starts)
        out['reference']=float((music*ref).sum(1).mean())
    corr=[]
    for x,y in zip(orig,data):
        a,b=rhythm(x),rhythm(y)
        corr.append(float(a@b/(np.linalg.norm(a)*np.linalg.norm(b)+1e-8)))
    out['pulse']=float(np.mean(corr))
    return {k:round(v,5) for k,v in out.items() if np.isfinite(v)}
path=root/'scores.json'
scores=json.loads(path.read_text()) if path.exists() else {}
until=time.time()+9*3600
while time.time()<until:
    rows=json.loads((root/'metrics.json').read_text())
    for j in rows:
        key=j['id']
        if not j['ok'] or key in scores: continue
        try:
            scores[key]=compare(j)
            print(key,scores[key],flush=True)
        except Exception:
            traceback.print_exc()
            scores[key]={}
        data=json.dumps(scores)
        for dest,s in [(path,data),(web/'scores.js','window.scores='+data+';')]:
            tmp=dest.with_suffix('.tmp')
            tmp.write_text(s)
            tmp.replace(dest)
    if len(rows)==len(jobs): break
    time.sleep(20)
