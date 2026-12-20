"""One row per listening result. A/C and B/D intentionally share generations."""
import json

styles = {
    'jazz':'Intimate acoustic jazz trio, brushed snare, walking upright bass, warm syncopated grand piano, relaxed swing.',
    'psych':'Melancholy psychedelic progressive rock, echoing arpeggios, warm organ, fretless bass, slow guitar bends, cathartic fuzz chorus.',
    'funk':'Joyful vintage disco funk, bouncy slap bass, bright brass stabs, wah guitar and playful syncopated drums.',
    'du':'Industrial metal, mechanical four-on-the-floor stomp, cold sequencer, tightly gated distorted low guitars in unison, hammering snare.',
    'psy':'Modern groove metal, syncopated down-tuned staccato riffs, punishing double kick bursts, tribal toms, bleak massive chorus.',
    'max':'Tender pop ballad, delicate acoustic picking, lyrical piano and gentle strumming, warm melodic bass, emotional swelling chorus.',
    'link':'Melodic nu metal, repeating bright piano motif, turntable scratches, tight hip hop drums, broad distorted guitar choruses.',
    'orch':'Epic symphonic orchestra, dramatic staccato strings, massive brass harmonies, rolling timpani and cinematic percussion.'
}
pairs = [('max','du','psy'),('link','psy','du'),('du','max','link'),('psy','link','max')]
short = dict(du='Industrial metal.',psy='Groove metal.',max='Tender pop ballad.',link='Melodic nu metal.')
jobs=[]
def add(group,t,tag,prompt,strength=.5,ref=None,kind='montage',mode='backing',seed=42,**extra):
    jobs.append(dict(id=f'{group}-{t}-{tag}',group=group,t=t,tag=tag,prompt=prompt,
                     strength=strength,ref=ref,kind=kind if ref else None,mode=mode,seed=seed,**extra))

for t,s in [('max','jazz'),('link','psych'),('du','funk')]:
    for k,m in zip('ABCD',['joint','backing','replace','blend']):
        add(1,t,k,styles[s],mode=m)
for t,r,other in pairs:
    for k,p,f in zip('ABCDEF',[short[r],short[r],styles[r],styles[r],styles[r],short[r]],
                     [None,r,None,r,other,other]):
        add(3,t,k,p,ref=f)
for t,r,_ in pairs[:2]:
    for k,kind in zip('ABCDEFGH',['full','instrumental','hook','hook-inst','montage','guitar','drums','band']):
        add(4,t,k,styles[r],ref=r,kind=kind)
for t,s in [('max','jazz'),('link','psy'),('du','funk'),('wait','orch')]:
    for strength in [.2,.35,.45,.6,.75,.9]:
        add(2,t,str(round(strength*100)),styles[s],strength)
for t,a,b,target,p in [('max',32,48,'other','Add a spacious analog synth melody.'),
                       ('link',30,59,'piano','Replace the piano motif with melodic electric guitar.'),
                       ('du',15,23,'bass','Replace the bass with deep modulated electronic synth bass.'),
                       ('wait',15,35,'drums','Fast drum and bass breakbeats, rolling snares, intricate kicks.')]:
    for k,(m,pad) in zip('ABCDEF',[(m,pad) for m in ['joint','backing',target] for pad in [4,12]]):
        add(5,t,k,p,mode=m,window=[a,b],pad=pad)
for t,r,_ in pairs[:2]:
    for chain in ['seq','base']:
        edits=['','Soften the guitars.','Add more pulsing electronics.','Epic explosive chorus.']
        for n in range(4):
            add(6,t,f'{chain}{n+1}', ' '.join([styles[r]]+edits[1:n+1]).strip(),ref=r,
                parent=f'6-{t}-seq{n}' if chain=='seq' and n else None)
for seed in [43,44]:
    for j in jobs[:116]:
        if (j['group']==1 and j['tag']=='B') or (j['group']==3 and j['tag'] in 'CD') or (j['group']==4 and j['tag'] in 'AFH'):
            jobs.append(dict(j,id=j['id']+'-s'+str(seed),seed=seed))
for t,r,_ in pairs[:2]:
    for k,kind in zip('ABCD',['loop-guitar','loop-duo','loop-chorus','loop-level']):
        add(9,t,k,styles[r],ref=r,kind=kind)
for t,r,_ in pairs[:2]:
    for strength in (.25,.50,.75):
        for steps in (4,8,12,16,20):
            add(7,t,f's{steps:02}-c{int(strength*100)}',styles[r],strength,ref=r,steps=steps)
assert len(jobs)==len({j['id'] for j in jobs})==188
from ablations import extend
extend(jobs,add,pairs,styles,short)
assert len(jobs)==len({j['id'] for j in jobs})==1688
if __name__=='__main__':
    print(json.dumps(jobs,indent=2))
