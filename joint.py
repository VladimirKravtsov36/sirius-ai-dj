LYRICS_EN = args.lyrics.read_text(encoding="utf-8-sig").strip()


# 6. Профили для 14 полных миксов
START, END, SEED = 40., 60., 20261219
PROFILES = {
    'P1': ('conservative', None), 'P2': ('balanced', .75),
    'P3': ('balanced', .50), 'P4': ('balanced', .25), 'P5': ('aggressive', None),
}
# Имя, дорожка, профили, описание. Дорожка задаёт акцент промпта.
EXPERIMENTS = [
 ('clean','vocals',['P3'],'Clean melodic male rock vocals, powerful emotional delivery, no screaming, preserve original vocal melody and phrasing.'),
 ('female','vocals',['P3','P5'],'Powerful female alternative metal vocals, expressive melodic singing, slightly raspy texture, preserve original rhythm and phrasing.'),
 ('acoustic','guitar',['P3'],'Steel-string acoustic guitar, warm natural tone, rhythmic strumming, preserve the original riff and timing.'),
 ('synth','guitar',['P5'],'Heavy distorted analog synthesizer riff, industrial electronic texture, powerful saw waves.'),
 ('breaks','drums',['P3'],'Fast intricate drum and bass breakbeats, punchy kick, sharp snare, rolling percussion.'),
 ('kick','drums',['P5'],'Industrial techno drums, heavy four-on-the-floor kick, metallic percussion, driving hi-hats.'),
 ('techno','instrumental',['P1','P3','P5'],'Dark industrial hard techno, pounding four-on-the-floor kick, hypnotic distorted synths, warehouse atmosphere.'),
 ('jazz','instrumental',['P5'],'Smooth late-night jazz, walking upright bass, warm piano chords, brushed drums, sophisticated harmony.'),
 ('orchestra','instrumental',['P5'],'Epic cinematic symphonic orchestra, dramatic strings, massive brass, powerful orchestral percussion.'),
 ('joy','instrumental',['P3'],'Uplifting joyful nu metal, bright major-key harmonies, energetic distorted guitars, triumphant atmosphere.'),
 ('sad','instrumental',['P3'],'Deeply melancholic nu metal, sorrowful guitar melodies, emotional harmonies, atmospheric textures.'),
]
ONLY = []  # Например [2,3] для сравнения двух женских вокалов
directions={'clean':'Nu metal band backing.','female':'Nu metal band backing.',
 'jazz':'Intimate jazz lead vocal, clear fast swing phrasing.',
 'orchestra':'Dramatic sung and rhythmic spoken male lead, precise diction.',
 'acoustic':'Replace electric riffs with acoustic guitar, keep rap and drums.',
 'synth':'Replace guitar with synth, keep rap and drums.'}
VARIANTS = []
for label, target, profiles, prompt in EXPERIMENTS:
    for profile in profiles:
        mode, strength = PROFILES[profile]
        if mode == 'balanced' and not 0 <= strength <= 1:
            raise ValueError(profile)
        VARIANTS.append(dict(name=f'{len(VARIANTS)+1:02}_{label}_{profile}',target=target,
                             lyrics=LYRICS_EN, caption=prompt+" "+directions.get(label,"Clear rhythmic English rap vocals, melodic rock hook.")+" Full band mix, fit all English lines in 20 seconds, keep the original pulse.",mode=mode,strength=strength if strength is not None else .5))
if ONLY:
    VARIANTS = [VARIANTS[i-1] for i in ONLY]
print([v['name'] for v in VARIANTS])


generate()

# 8. Сохранение и прослушивание без дополнительного сведения

import shutil
folder=Path('./In-the-End-14')
folder.mkdir(exist_ok=True)
for name,path in [('00-original',original)]+[(x['name'],x['path']) for x in manifest['outputs']]:
    dest=folder/(name+'.wav')
    subprocess.run(['ffmpeg','-loglevel','error','-y','-i',str(path),'-ss',str(START),'-t',str(END-START),'-ar','44100',str(dest)],check=True)
    assert sf.info(dest).frames==round((END-START)*44100)
    print(name)

(folder/'settings.json').write_text(json.dumps(VARIANTS,indent=2))
