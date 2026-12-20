OUT_DIR='./genres'
Path(OUT_DIR).mkdir(exist_ok=True)
START, END, SEED=0,sf.info(original).duration,20261219
def tracks(target):
    return two['no_vocals'],[two['vocals']]
prompts={
'groove': 'Crushing groove metal. Massive low-tuned twin electric guitars, razor-sharp palm-muted stop-start riffs, swaggering syncopated chugs, squealing pinch harmonics, snarling bass, explosive tight kick and cracking snare. A stomping half-time breakdown in the bridge. Dry, raw, heavy, powerful.',
'psych': 'Melancholy psychedelic progressive rock. Spacious clean electric guitar arpeggios with tape echo, warm analog organ, liquid fretless bass, slow soaring blues bends with long reverb tails. Intimate shadowy verses opening into vast bittersweet choruses with layered fuzz guitar. Dreamlike, haunting.',
'impact': 'Brutal modern groove metal. Dissonant low guitar slides, pick scrapes and jagged galloping staccato riffs, punishing double kick bursts, tribal floor toms, metallic auxiliary percussion, thick distorted bass locked to the kick. Explosive wall of guitars on the chorus, bleak heavy breakdown.',
'spiral': 'Dark hypnotic psychedelic progressive metal. Prominent melodic growling bass ostinato, interlocking polyrhythmic tom patterns over a steady four beat pulse, eerie delay guitar swells, phaser textures, mournful suspended chords. Restrained verses rising to huge cathartic distorted choruses.'}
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
