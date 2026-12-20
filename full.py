OUT_DIR = str(WORK / "full")
Path(OUT_DIR).mkdir()
START,END,SEED=0,sf.info(original).duration,20261219
def tracks(target):
    return (two['vocals'],[two['no_vocals']]) if target=='vocals' else (two['no_vocals'],[two['vocals']])
EN=args.lyrics.read_text().strip().split('\n\n')
lyrics='\n\n'.join('['+part+']\n'+text for part,text in zip(['Verse','Verse','Verse','Pre-Chorus','Chorus','Verse','Verse','Verse','Pre-Chorus','Chorus','Bridge','Chorus'],EN))
assert len(EN)==12,len(EN)
prompts={
'jazz':'Smooth late-night jazz, walking upright bass, warm piano chords, brushed drums, sophisticated harmony, instrumental only.',
'orchestra':'Epic cinematic symphonic orchestra, dramatic strings, massive brass, powerful orchestral percussion, instrumental only.',
'joy':'Uplifting joyful nu metal, bright ringing guitar harmonies, energetic distorted guitars, triumphant atmosphere, instrumental only.',
'sad':'Deeply melancholic nu metal, sorrowful guitar melodies, emotional harmonies, atmospheric textures, instrumental only.',
'female':'Isolated dry female vocals, a cappella. Female rhythmic rap verses with crisp consonants, powerful soaring raspy female rock belting on the chorus, natural female alto, original melody, exact phrasing and pauses. Vocals alone, studio vocal stem.'}
VARIANTS=[dict(name=k,target='vocals' if k=='female' else 'instrumental',caption=v+' Preserve the original timing, 105 BPM.',lyrics=lyrics if k=='female' else '',cover=.53 if k=='female' else .68) for k,v in prompts.items()]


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


RU=args.russian.read_text()
a,b=round(36*SR),round(73.5*SR)
for src,dest in [(original,'ref'),(two['vocals'],'rap')]:
    export(dest,read(src)[a:b])
prompt='Russian language, 105 BPM. Start immediately with 8 bars of tightly rhythmic fast male Russian rap, crisp diction. At 18.5 seconds switch to 8 bars of soaring high emotional male rock singing, sustained vowels, powerful gritty melodic chorus. Clear Russian pronunciation.'
VARIANTS=[dict(name=k,target='vocals',input=str(Path(OUT_DIR)/(src+'.wav')),caption=prompt+(' Dry isolated male voice only, a cappella vocal stem, silence behind voice.' if src=='rap' else ' Full nu metal mix, iconic piano ostinato, heavy distorted guitars and punchy drums.'),lyrics=RU,lang='ru',cover=val,end=37.5) for k,src,val in [('ru_voice','rap',.32),('ru_band','ref',.30),('ru_free','ref',.10)]]


generate()

for it in json.loads(Path(MANIFEST_PATH).read_text())['outputs']:
    if it['name']=='ru_voice':mix(it,a,b)
    else:
        y=read(it['path'])
        assert abs(len(y)-(b-a))<SR
        export(it['name'],np.pad(y[:b-a],((0,max(0,b-a-len(y))),(0,0))))


cuts=[36,45.55,54.7,73.5]
sections=[RU.split('\n\n')[0],'[Rap Verse]\n'+RU.split('\n\n')[1],RU.split('\n\n')[2]]
VARIANTS=[]
for i in range(3):
    left,right=round(cuts[i]*SR),round(cuts[i+1]*SR)
    export('part'+str(i),read(two['vocals'])[left:right])
    for lab,val in [('A',.28),('B',.58)]:
        cap='Russian male a cappella vocal stem, 105 BPM. '+('Fast percussive Russian rap, very tight rhythm, articulate rapid speech, start immediately, no singing.' if i<2 else 'High powerful male rock tenor belting a soaring emotional chorus in Russian, raspy sustained notes. Start singing immediately.')+' Dry solo voice only. No instruments.'
        VARIANTS.append(dict(name=f'part{i}{lab}',target='vocals',input=str(Path(OUT_DIR)/f'part{i}.wav'),caption=cap,lyrics=sections[i],lang='ru',cover=val,end=cuts[i+1]-cuts[i]))


generate()

first=json.loads(Path(OUT_DIR,'last_result_ru_voice.json').read_text())['outputs'][0]['path']
subprocess.run(['ffmpeg','-loglevel','error','-y','-i',first,'-af','atrim=end=17.88,atempo=1.88','-ar',str(SR),OUT_DIR+'/fast.wav'],check=True)
def joinparts(keys,name):
    outs={x['name']:x['path'] for x in json.loads(Path(MANIFEST_PATH).read_text())['outputs']}
    clip=[]
    for i,k in enumerate(keys):
        left,right=round(cuts[i]*SR),round(cuts[i+1]*SR)
        x=read(OUT_DIR+'/fast.wav' if i==0 else outs['part'+str(i)+k])
        n=right-left
        x=np.pad(x[:n],((0,max(0,n-len(x))),(0,0)))
        x*=np.sqrt(np.mean(read(two['vocals'])[left:right]**2)/max(1e-10,np.mean(x**2)))
        ramp=np.linspace(0,1,440)[:,None]
        x[:440]*=ramp
        x[-440:]*=ramp[::-1]
        clip.append(x)
    export('joined',np.concatenate(clip))
    subprocess.run([sys.executable,'-m','demucs','--float32','--two-stems=vocals','-n','htdemucs','-o',OUT_DIR,OUT_DIR+'/joined.wav'],check=True,capture_output=True)
    mix(dict(name=name,target='vocals',path=OUT_DIR+'/htdemucs/joined/vocals.wav'),a,b)

joinparts('-AB','ru_final')

formants=f'''import parselmouth as pm
from parselmouth.praat import call
x=pm.Sound("{two['vocals']}").convert_to_mono()
y=call(x,'Change gender',80,500,1.18,0,1.0,1.0)
y.scale_peak(0.95)
y.save('./full/formants.wav','WAV')
'''
subprocess.run([sys.executable,'-c',formants],check=True)
mix(dict(name='timbre',path='./full/formants.wav',target='vocals'))

START,END,SEED=0,sf.info(original).duration,20261219
def tracks(target):
    return (two['vocals'],[two['no_vocals']]) if target=='vocals' else (two['no_vocals'],[two['vocals']])
EN=args.lyrics.read_text().strip().split('\n\n')
lyrics='\n\n'.join('['+part+']\n'+text for part,text in zip(['Verse','Verse','Verse','Pre-Chorus','Chorus','Verse','Verse','Verse','Pre-Chorus','Chorus','Bridge','Chorus'],EN))
assert len(EN)==12,len(EN)
prompts={
'jazz':'Smooth late-night jazz, walking upright bass, warm piano chords, brushed drums, sophisticated harmony, instrumental only.',
'orchestra':'Epic cinematic symphonic orchestra, dramatic strings, massive brass, powerful orchestral percussion, instrumental only.',
'joy':'Uplifting joyful nu metal, bright ringing guitar harmonies, energetic distorted guitars, triumphant atmosphere, instrumental only.',
'sad':'Deeply melancholic nu metal, sorrowful guitar melodies, emotional harmonies, atmospheric textures, instrumental only.',
'female':'Isolated dry female vocals, a cappella. Female rhythmic rap verses with crisp consonants, powerful soaring raspy female rock belting on the chorus, natural female alto, original melody, exact phrasing and pauses. Vocals alone, studio vocal stem.'}
VARIANTS=[dict(name=k,target='vocals' if k=='female' else 'instrumental',caption=v+' Preserve the original timing, 105 BPM.',lyrics=lyrics if k=='female' else '',cover=.53 if k=='female' else .68) for k,v in prompts.items()]

VARIANTS=[dict(VARIANTS[-1],name=k,cover=v,caption='Isolated a cappella all-female voice only, bright clear feminine soprano, female rap in verses and soaring powerful female pop rock singing in choruses, unaccompanied dry vocal, 105 BPM. Preserve every pause and rhythmic detail.') for k,v in [('soprano',.87),('soprano2',.74)]]


generate()

sopfile=Path(manifest['outputs'][0]['path'])
subprocess.run([sys.executable,'-m','demucs','--float32','--two-stems=vocals','-n','htdemucs','-o',OUT_DIR,str(sopfile)],check=True)
sv=Path(OUT_DIR)/'htdemucs'/sopfile.stem/'vocals.wav'
mix(dict(name='soprano',target='vocals',path=sv))
