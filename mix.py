# 9. Сводим только выбранный отрезок, сохраняем исходную и новую партии отдельно.
from scipy.signal import correlate
OUT=Path(OUT_DIR)/KEY
OUT.mkdir(exist_ok=True)
a,b=round(START*SR),round(END*SR)
def rms(x):
    return float(np.mean(x*x)**.5)
def save(name,x):
    assert len(x)==b-a and np.isfinite(x).all() and rms(x)>1e-6,name
    wav=OUT/(name+'.wav')
    sf.write(wav,x/max(1,np.max(abs(x))/.97),SR,subtype='PCM_24')
    subprocess.run(['ffmpeg','-loglevel','error','-y','-i',str(wav),'-b:a','192k',str(wav.with_suffix('.mp3'))],check=True)
save('00-original',read(original)[a:b])
for item in manifest['outputs']:
    name,target=item['name'],item['target']
    path,others=tracks(target)
    raw,gen=read(path),read(item['path'])
    # По неизменённому фрагменту перед маской оцениваем задержку кодека.
    lag=0
    if a>3*SR:
        ref=raw[a-3*SR:a-SR].mean(1)
        pad=SR//4
        test=gen[a-3*SR-pad:a-SR+pad].mean(1) if a>=3*SR+pad else None
        if test is not None:
            corr=correlate(test,ref,'valid',method='fft')
            j=int(corr.argmax())
            if corr[j]>0.25*np.linalg.norm(ref)*np.linalg.norm(test[j:j+len(ref)]):
                lag=j-pad
    old=raw[a:b]
    new=gen[a+lag:b+lag].copy()
    new*=rms(old)/max(rms(new),1e-8)
    base=sum(read(p)[a:b] for p in others)
    save('source-'+target,old)
    save(name+'-solo',new)
    save(name,base+new)
    print(name,lag,round(rms(new-old),4))
(OUT/('manifest-lyrics.json' if manifest['outputs'][0]['name'].endswith('_lyrics') else 'manifest.json')).write_text(json.dumps(manifest,indent=2))

# Дополнительные миксы с минусами из первого раунда.
pairs={'17_jazz_lyrics':'11_jazz_P5','18_opera_lyrics':'12_orchestra_P5'}
for item in manifest['outputs']:
    name=item['name']
    if name not in pairs: continue
    backing=OUT/(pairs[name]+'-solo.wav')
    if backing.exists():
        music=read(backing)
        voice=read(OUT/(name+'-solo.wav'))
        music*=rms(read(two['no_vocals'])[a:b])/rms(music)
        voice*=rms(read(two['vocals'])[a:b])/rms(voice)
        save(name+'-paired',music+voice)
        print('Paired',name)
