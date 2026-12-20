"""Resumable single-GPU sweep. Run with launch.sh."""
from pathlib import Path
import gc, json, os, shutil, subprocess, sys, time, traceback, hashlib
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
import torch
from acestep.handler import AceStepHandler
from acestep.inference import GenerationConfig, GenerationParams, generate_music
from plan import jobs
from contextlib import nullcontext
from steps import step_trial

home=Path('/workspace/ai-dj/night')
work,web,state=[home/k for k in ('work','web','state')]
tmp=Path('/dev/shm/dj-night')
tmp.mkdir(exist_ok=True)
sr=44100
def read(p):
    x,r=sf.read(p,dtype='float32',always_2d=True)
    if r!=sr:
        from math import gcd
        g=gcd(r,sr)
        x=resample_poly(x,sr//g,r//g,axis=0)
    return x
def wav(p,x):
    sf.write(p.with_suffix('.tmp.wav'),x,sr,subtype='FLOAT')
    p.with_suffix('.tmp.wav').replace(p)
def atom(p,s):
    p.with_suffix('.part').write_text(s)
    p.with_suffix('.part').replace(p)
def sh(*args):
    subprocess.run(args,check=True,stdin=subprocess.DEVNULL,timeout=420)
def stem(t,key):
    return work/('htdemucs' if key in ['no_vocals','vocals'] else 'htdemucs_6s')/t/(key+'.wav')
def refpath(r,k):
    if not r: return None
    if k=='full': return work/(r+'.wav')
    if k=='instrumental': return stem(r,'no_vocals')
    p=work/f'ref-{r}-{k}.wav'
    if p.exists(): return p
    if k.startswith('loop-'):
        from loops import loop
        x=loop(work,r,k)
    elif k.startswith('hook'):
        a={'du':85,'psy':80}[r]*sr
        x=read(work/(r+'.wav') if k=='hook' else stem(r,'no_vocals'))[a:a+30*sr]
    else:
        keys={'montage':['no_vocals'],'band':['guitar','drums','bass']}.get(k,[k])
        y=sum(read(stem(r,key)) for key in keys)
        cuts={'du':[19,47,85],'psy':[12,52,80],'max':[25,60,95],'link':[15,45,65]}[r]
        x=np.concatenate([y[a*sr:(a+10)*sr] for a in cuts])
    if rms(x)<1e-6: raise ValueError('silent reference')
    wav(p,x)
    return p
def rms(x):
    return float(np.mean(x*x)**.5)
def match(x,base):
    if not np.isfinite(x).all() or rms(x)<1e-6: raise ValueError('silent or invalid')
    return x*(rms(base)/rms(x))
def fit(x,n):
    if abs(len(x)-n)>=sr: raise ValueError('duration mismatch')
    return np.pad(x[:n],((0,max(0,n-len(x))),(0,0)))
def run(j):
    t,m,i=j['t'],j['mode'],j['id']
    full=m in ['joint','replace']
    raw=read(work/(t+'.wav'))
    source=work/(t+'.wav') if full else stem(t,'no_vocals' if m in ['backing','blend'] else m)
    if j.get('parent'): source=work/(j['parent']+'.wav')
    x=read(source)
    local='window' in j
    if local:
        a,b=[n*sr for n in j['window']]
        l=max(0,a-j['pad']*sr)
        h=min(len(x),b+j['pad']*sr)
        source=tmp/'window.wav'
        wav(source,x[l:h])
    ref=refpath(j['ref'],j['kind'])
    vocal=full
    suffix=' Preserve the vocal melody, phrasing and original lyrics.' if vocal else ' Instrumental only, no voices. Preserve timing, downbeats and chord changes.'
    caption=j['prompt']+suffix
    params=GenerationParams(task_type='repaint' if local else 'cover',
        instruction='Fill the audio semantic mask based on the given conditions:' if local else 'Generate audio semantic tokens based on the given conditions:',
        src_audio=str(source),reference_audio=str(ref) if ref else None,
        audio_cover_strength=1. if local else j['strength'],caption=caption,
        instrumental=not vocal,lyrics='',vocal_language=('ru' if t=='max' else 'de' if t=='du' else 'en') if vocal else 'unknown',
        duration=-1.,bpm=None,chunk_mask_mode='explicit',
        repainting_start=(a-l)/sr if local else 0.,repainting_end=(b-l)/sr if local else -1.,
        repaint_mode='balanced',repaint_strength=j.get('repaint',.5),repaint_latent_crossfade_frames=10,
        repaint_wav_crossfade_sec=.05,inference_steps=j.get('steps',8),guidance_scale=1.,shift=j.get('shift',3.),cover_noise_strength=j.get('noise',0.),infer_method='ode',
        seed=j['seed'],thinking=False,use_cot_caption=False,use_cot_metas=False,use_cot_language=False)
    config=GenerationConfig(batch_size=1,use_random_seed=False,seeds=[j['seed']],audio_format='wav')
    torch.cuda.reset_peak_memory_stats()
    reuse={'replace':'A','blend':'B'}.get(m)
    cache=work/(i+'.wav')
    start=time.monotonic()
    counts={}
    if reuse:
        y=read(work/f'1-{t}-{reuse}.wav')
    else:
        with (step_trial(handler.model,j["steps"]) if j["group"]==7 else nullcontext({})) as counts:
            result=generate_music(dit_handler=handler,llm_handler=None,params=params,config=config,save_dir=str(tmp))
            if not result.success: raise RuntimeError(result.error or 'ACE')
        path=Path(result.audios[0]['path'])
        y=read(path)
        if path.parent==tmp: path.unlink()
        del result
    sec=round(time.monotonic()-start,2)
    if local:
        new=fit(y,h-l)[a-l:b-l]
        old=x[a:b]
        delta=match(new,old)-old
        n=round(.05*sr)
        ramp=np.linspace(0,1,n,dtype=np.float32)[:,None]
        delta[:n]*=ramp
        delta[-n:]*=ramp[::-1]
        mixed=raw.copy()
        mixed[a:b]+=delta
        mixed[a:b]/=max(1,np.max(abs(mixed[a:b]))/.98)
        if not np.array_equal(raw[:a],mixed[:a]) or not np.array_equal(raw[b:],mixed[b:]):
            raise ValueError('PCM mismatch')
    else:
        y=fit(y,len(raw))
        if j['group']==1 and j['tag'] in 'AB' and j['seed']==42: wav(cache,y)
        if m=='replace':
            src=work/f'1-{t}-A.wav'
            sh(sys.executable,'-m','demucs','--float32','--two-stems=vocals','-n','htdemucs','-o',tmp,src)
            y=read(tmp/'htdemucs'/src.stem/'no_vocals.wav')
        if m=='joint':
            mixed=match(y,raw)
        else:
            base=read(stem(t,'no_vocals'))
            music=match(y,base)
            if m=='blend': music=match(.75*music+.25*base,base)
            if j['group']==6 and j['tag'].startswith('seq'): wav(cache,music)
            mixed=music+read(stem(t,'vocals'))
        mixed/=max(1,np.max(abs(mixed))/.98)
    if not np.isfinite(mixed).all() or rms(mixed)<1e-5: raise ValueError('invalid mix')
    path=tmp/'mix.wav'
    wav(path,mixed)
    out=web/(i+'.mp3')
    sh('ffmpeg','-nostdin','-loglevel','error','-y','-i',path,'-b:a','192k',tmp/'out.mp3')
    shutil.copyfile(tmp/'out.mp3',web/(i+'.part'))
    (web/(i+'.part')).replace(out)
    if j['group']==5 or (j['group']==1 and j['seed']==42) or i in ['3-max-D','3-link-D']:
        shutil.copyfile(path,work/(i+'-mix.wav'))
    chunks=mixed[:len(mixed)//sr*sr].reshape(-1,sr,2)
    return dict(**counts,seconds=sec,peakGB=round(torch.cuda.max_memory_allocated()/1e9,2),
        duration=round(len(mixed)/sr,3),rms=round(rms(mixed),5),delta=round(rms(mixed-raw),5),
        quietSeconds=int((np.mean(chunks**2,axis=(1,2))<1e-8).sum()),pcm=local,
        sha256=hashlib.sha256(out.read_bytes()).hexdigest())

def publish():
    records=[json.loads((state/(j['id']+'.json')).read_text()) for j in jobs if (state/(j['id']+'.json')).exists()]
    data=json.dumps(records,ensure_ascii=False)
    atom(web/'results.js','window.results='+data+';')
    atom(home/'metrics.json',data)

if __name__=='__main__':
    publish()
    handler=AceStepHandler()
    msg,ok=handler.initialize_service(project_root=os.getcwd(),config_path='acestep-v15-turbo',device='cuda',
        use_flash_attention=False,compile_model=False,offload_to_cpu=True,offload_dit_to_cpu=False,
        quantization=None,prefer_source='huggingface')
    if not ok: raise RuntimeError(msg)
    for j in jobs:
        path=state/(j['id']+'.json')
        if path.exists() and json.loads(path.read_text())['ok'] and (web/(j['id']+'.mp3')).exists(): continue
        if shutil.disk_usage(home).free<2_000_000_000: raise RuntimeError('disk reserve')
        print('START',j['id'],flush=True)
        for t in (j['t'],j['ref']):
            if not t: continue
            flag='.six' if j['group'] in (4,5,9,11,14) else '.done'
            for _ in range(600):
                if (work/(t+flag)).exists(): break
                time.sleep(1)
        started=time.monotonic()
        try:
            row=dict(j,**run(j),ok=True)
        except Exception as e:
            traceback.print_exc()
            row=dict(j,ok=False,error=type(e).__name__)
        row['wall']=round(time.monotonic()-started,2)
        print('RESULT',row,flush=True)
        atom(path,json.dumps(row))
        publish()
        gc.collect()
        torch.cuda.empty_cache()
