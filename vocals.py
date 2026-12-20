LYRICS_EN = args.lyrics.read_text()
START,END,SEED=15.,35.,20261219
VARIANTS=[
    dict(name=f"{i}_{name}_lyrics",target='vocals',mode='balanced',strength=.5,
         lyrics=LYRICS_EN,caption=prompt)
    for i,(name,prompt) in enumerate([
        ('clean',EXPERIMENTS[0][3]),
        ('female',EXPERIMENTS[1][3]),
        ('jazz','Solo female jazz vocalist, warm intimate smoky contralto singing, supple swing phrasing, precise English diction. A cappella, voice only, no instruments.'),
        ('opera','Solo operatic soprano singing in English, resonant classical projection, legato and dramatic vibrato. A cappella, voice only, no accompaniment.')
    ],15)
]
print([v['name'] for v in VARIANTS], ROOT, OUT_DIR)
