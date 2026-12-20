LYRICS_EN = args.lyrics.read_text(encoding="utf-8-sig").strip()


# 8. Меняйте промпты и список профилей, затем запускайте 8.2 и 9.
START, END, SEED = 30.30, 59.32, 20261219
PROFILES = {
    'P1': ('conservative', None), 'P2': ('balanced', .75),
    'P3': ('balanced', .50), 'P4': ('balanced', .25), 'P5': ('aggressive', None),
}
# Имя, дорожка, профили, описание. Для нескольких инструментов используйте "guitar+bass".
EXPERIMENTS = [
 ('clean','vocals',['P3'],'Clean melodic male rock vocals, powerful emotional delivery, no screaming, preserve original vocal melody and phrasing. Isolated vocals only.'),
 ('female','vocals',['P3','P5'],'Powerful female alternative metal vocals, expressive melodic singing, slightly raspy texture, preserve original rhythm and phrasing. Isolated vocals only.'),
 ('acoustic','guitar',['P3'],'Steel-string acoustic guitar, warm natural tone, rhythmic strumming, preserve the original riff and timing. Solo guitar only.'),
 ('synth','guitar',['P5'],'Heavy distorted analog synthesizer riff, industrial electronic texture, powerful saw waves. Isolated synth only.'),
 ('breaks','drums',['P3'],'Fast intricate drum and bass breakbeats, punchy kick, sharp snare, rolling percussion. Drums only.'),
 ('kick','drums',['P5'],'Industrial techno drums, heavy four-on-the-floor kick, metallic percussion, driving hi-hats. Drums only.'),
 ('techno','instrumental',['P1','P3','P5'],'Dark industrial hard techno, pounding four-on-the-floor kick, hypnotic distorted synths, warehouse atmosphere, instrumental only.'),
 ('jazz','instrumental',['P5'],'Smooth late-night jazz, walking upright bass, warm piano chords, brushed drums, sophisticated harmony, instrumental only.'),
 ('orchestra','instrumental',['P5'],'Epic cinematic symphonic orchestra, dramatic strings, massive brass, powerful orchestral percussion, instrumental only.'),
 ('joy','instrumental',['P3'],'Uplifting joyful nu metal, bright major-key harmonies, energetic distorted guitars, triumphant atmosphere, instrumental only.'),
 ('sad','instrumental',['P3'],'Deeply melancholic nu metal, sorrowful guitar melodies, emotional harmonies, atmospheric textures, instrumental only.'),
]
ONLY = []  # Например [2,3] для сравнения двух женских вокалов
VARIANTS = []
for label, target, profiles, prompt in EXPERIMENTS:
    for profile in profiles:
        mode, strength = PROFILES[profile]
        if mode == 'balanced' and not 0 <= strength <= 1:
            raise ValueError(profile)
        VARIANTS.append(dict(name=f'{len(VARIANTS)+1:02}_{label}_{profile}',target=target,
                             caption=prompt,mode=mode,strength=strength if strength is not None else .5))
if ONLY:
    VARIANTS = [VARIANTS[i-1] for i in ONLY]
print([v['name'] for v in VARIANTS])

lines=LYRICS_EN.strip().splitlines()
assert len(lines)==12
for v in VARIANTS:
    if v['target']=='vocals':
        v['lyrics']='[Verse]\n'+'\n'.join(lines[:11])+'\n[Chorus]\n'+lines[11]
        v['caption']+=' Fast rhythmic English rap verse with precise articulation, switch to a sustained melodic chorus for the final 5 seconds. Dry a cappella.'
    else:
        v['lyrics']=''


generate()

step("mix")
