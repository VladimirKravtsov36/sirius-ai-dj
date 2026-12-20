from pathlib import Path

import subprocess
OUT_DIR='./balanced'
Path(OUT_DIR).mkdir(exist_ok=True)
short='./in-the-end.short.mp3'
long='./in-the-end.long.mp3'
if not all(Path(p).exists() for p in (short,long)):
    source=SRC_AUDIO
    for duration,dest in [(70,short),(85,long)]:
        subprocess.run(['ffmpeg','-loglevel','error','-y','-i',source,'-t',str(duration),'-c','copy',dest],check=True)
SRC_AUDIO=short


step("separate")

old_two=two.copy()
SRC_AUDIO=long
step("separate")

prev=read(old_two["no_vocals"])
extended=read(two['no_vocals'])
i,j=64*SR,65*SR
extended[:i]=prev[:i]
extended[i:j]=prev[i:j]+np.linspace(0,1,j-i)[:,None]*(extended[i:j]-prev[i:j])
two={'vocals':old_two['vocals'],'no_vocals':ROOT/'extended.wav'}
sf.write(two['no_vocals'],extended,SR,subtype='FLOAT')
def tracks(target):
    assert target=='instrumental'
    return two['no_vocals'],[two['vocals']]


START, END, SEED = 30.30, 59.32, 20261219
STRENGTHS = [0.0,0.25,0.5,0.75,1.0]
PROMPTS = {'jazz': 'Smooth late-night jazz, walking upright bass, warm piano chords, brushed drums, sophisticated harmony, instrumental only.', 'orchestra': 'Epic cinematic symphonic orchestra, dramatic strings, massive brass, powerful orchestral percussion, instrumental only.'}
VARIANTS = [dict(name=f'{style}_{round(strength*100):03}',target='instrumental',caption=prompt,
                 mode='balanced',strength=strength,start=18.30,end=71.32,seed=SEED)
            for style,prompt in PROMPTS.items() for strength in STRENGTHS]


generate()

step("mix")
