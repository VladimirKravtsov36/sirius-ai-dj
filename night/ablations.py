"""One complete round per seed. The detailed, matched cover is a shared control."""
def extend(jobs, add, pairs, styles, short):
    windows = [j for j in jobs if j['group']==5 and j['pad']==12]
    for seed in range(45,50):
        for src in windows:
            for amount in (.1,.5,.9):
                add(14,src['t'],f"{src['mode']}-{int(amount*100)}-s{seed}",
                    src['prompt'],1.,mode=src['mode'],window=src['window'],pad=12,
                    seed=seed,repaint=amount)
        for strength in (.50,.25,.75):
            for t,r,other in pairs:
                suffix=f"-c{int(strength*100)}-s{seed}"
                def trial(group,variant,prompt=styles[r],ref=r,**kw):
                    add(group,t,variant+suffix,prompt,strength,ref=ref,seed=seed,
                        variant=variant,target=r,**kw)
                for label,text in [('neutral','Instrumental arrangement.'),('genre',short[r]),
                                   ('detail',styles[r]),('conflict',styles[other])]:
                    for audio,ref in [('none',None),('match',r),('alt',other)]:
                        trial(10,label+'-'+audio,text,ref)
                for kind in ('guitar','drums','bass','band'):
                    trial(11,kind,kind=kind)
                for shift in (1,2,5):
                    trial(12,'shift'+str(shift),shift=shift)
                for noise in (.15,.35,.60):
                    trial(13,'noise'+str(int(noise*100)),noise=noise)


def paired_report(good):
    from collections import defaultdict
    from statistics import median

    def key(r):
        return r['t'],r['seed'],r['strength'],r['mode']

    controls={key(r):r for r in good if r.get('variant')=='detail-match' or r.get('repaint')==.5}
    buckets=defaultdict(list)
    fields=('clap','source','reference','pulse','seconds')
    for r in good:
        if r['group']<10: continue
        base=controls.get(key(r))
        if not base or base is r or not all('clap' in x for x in (base,r)): continue
        mode=r['mode'] if r['mode'] in ('joint','backing') else 'target stem'
        label=r.get('variant') or f"{mode} / {r['repaint']}"
        buckets[r['group'],label,r['strength']].append((r,base))
    lines=['','## Парные сравнения серий 10–14','',
           'Медиана разности «вариант минус контроль» по готовым парам с тем же треком, seed, режимом и силой Cover. Для 10–13 контроль detail-match, для 14 — repaint 0.5. В серии 14 колонка Cover не применяется. Ноль по хешам означает, что все MP3 в сравнении различаются с контролем.',
           '','| Серия | Вариант | Cover | Пар | Совпало хешей | Δ CLAP | Δ исходник | Δ цель | Δ ритм | Δ секунд |',
           '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for (group,label,strength),pairs in sorted(buckets.items()):
        row=[group,label,strength if group!=14 else '—',len(pairs),
             sum(a['sha256']==b['sha256'] for a,b in pairs)]
        for field in fields:
            diffs=[a[field]-b[field] for a,b in pairs if field in a and field in b]
            row.append(round(median(diffs),5) if diffs else '—')
        lines.append('| '+' | '.join(map(str,row))+' |')
    return lines
