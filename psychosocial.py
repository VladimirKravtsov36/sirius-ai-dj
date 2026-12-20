ref_file=str(args.reference.resolve(strict=True))
for i,start in enumerate([12,52,80]):
    subprocess.run(['ffmpeg','-loglevel','error','-y','-ss',str(start-2),'-i',ref_file,'-t','14','-map','0:a','-map_metadata','-1','-c:a','copy',f'./in-the-end.psy{i}.mp3'],check=True)
OUT_DIR='./psychosocial'
base=Path(OUT_DIR)
base.mkdir(exist_ok=True)
clips=[Path(f'./in-the-end.psy{i}.mp3') for i in range(3)]
subprocess.run([sys.executable,'-m','demucs','--float32','--two-stems=vocals','-n','htdemucs','-o',OUT_DIR,*map(str,clips)],check=True,capture_output=True)
ref_audio=base/'reference.wav'
refdata=np.concatenate([read(base/'htdemucs'/p.stem/'no_vocals.wav')[2*SR:12*SR] for p in clips])
assert len(refdata)==30*SR
sf.write(ref_audio,refdata,SR,subtype='FLOAT')
print(ref_audio,sf.info(ref_audio).duration)
OUT_DIR='./psychosocial'
Path(OUT_DIR).mkdir(exist_ok=True)
START, END, SEED=0,sf.info(original).duration,20261219
def tracks(target):
    return two['no_vocals'],[two['vocals']]
prompts={
'psychosocial': 'Brutal modern groove metal. Dissonant low guitar slides, pick scrapes and jagged galloping staccato riffs, punishing double kick bursts, tribal floor toms, metallic auxiliary percussion, thick distorted bass locked to the kick. Explosive wall of guitars on the chorus, bleak heavy breakdown.'}
VARIANTS=[dict(name=k,target='instrumental',caption=v+' Instrumental only, no voices. Preserve source structure, melody, chord changes and downbeats, 105 BPM.',cover=.68) for k,v in prompts.items()]


generate()

def export(name,x):
    assert np.isfinite(x).all() and np.max(abs(x))>.001
    out=Path(OUT_DIR)/name
    sf.write(str(out)+'.wav',x/max(1,np.max(abs(x))/.96),SR,subtype='PCM_24')
    subprocess.run(['ffmpeg','-loglevel','error','-y','-i',str(out)+'.wav','-b:a','192k',str(out)+'.mp3'],check=True)
def mix(item,a=0,b=None):
    target=item['target']
    path,others=tracks(target)
    gen=read(item['path'])
    raw=read(path)[a:b]
    print(item['name'],len(gen)/SR,len(raw)/SR)
    assert abs(len(gen)-len(raw))<SR
    gen=np.pad(gen[:len(raw)],((0,max(0,len(raw)-len(gen))),(0,0)))
    gen*=np.sqrt(np.mean(raw**2)/max(1e-10,np.mean(gen**2)))
    export(item['name'],gen+read(others[0])[a:b])

for item in manifest["outputs"]:mix(item)
