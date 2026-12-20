"""Validate a remote snapshot against the local, fixed experiment plan."""
import math
from plan import jobs

def clean(rows):
    if not isinstance(rows,list) or len(rows)>len(jobs): raise ValueError()
    by_id={j['id']:j for j in jobs}
    result=[]
    for r in rows:
        key=r['id']
        if key not in by_id or type(r['ok']) is not bool: raise ValueError()
        j=by_id.pop(key).copy()
        j['ok']=r['ok']
        for field in ('actual_steps','seconds','wall','peakGB','duration','delta','rms','quietSeconds','pcm'):
            if field in r:
                v=r[field]
                if not isinstance(v,(bool,float,int)) or not math.isfinite(v) or not 0<=v<=100000: raise ValueError()
                j[field]=v
        for metric in ('clap','source','reference','pulse'):
            if metric in r:
                v=r[metric]
                if not isinstance(v,(float,int)) or not -1.001<=v<=1.001: raise ValueError()
                j[metric]=v
        if j['ok']:
            if j['group']==7 and j.get('actual_steps')!=j['steps']: raise ValueError('step mismatch')
            digest=r['sha256']
            if len(digest)!=64 or any(c not in 'abcdef0123456789' for c in digest): raise ValueError()
            j['sha256']=digest
        result.append(j)
    return result
