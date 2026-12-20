"""One-way pull to a Mac. Never stage remote files or audio in git."""
import argparse, fcntl, hashlib, json, os, shlex, shutil, subprocess, sys, time
from pathlib import Path
from metrics import clean
from plan import jobs

repo=Path(__file__).resolve().parents[1]
os.chdir(repo)
parser=argparse.ArgumentParser()
parser.add_argument('host')
parser.add_argument('port',type=int)
parser.add_argument('folder',type=Path)
parser.add_argument('--hours',type=float,default=0)
parser.add_argument('--push',action='store_true')
args=parser.parse_args()
folder=args.folder.resolve()
folder.mkdir(exist_ok=True)
lock=(folder/'sync.lock').open('w')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
ssh=['/usr/bin/ssh','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
     '-o','ConnectTimeout=12','-o','ServerAliveInterval=12','-o','ServerAliveCountMax=3','-p',str(args.port)]
if (folder/'known_hosts').exists(): ssh+=['-o','UserKnownHostsFile=./known_hosts']
remote='/workspace/ai-dj/night/'
os.environ['GIT_SSH_COMMAND']='ssh -o BatchMode=yes -o ConnectTimeout=15'
def run(*a,timeout=90,cwd=None):
    return subprocess.check_output(a,timeout=timeout,cwd=cwd)
def push():
    if run('git','branch','--show-current').strip()!=b'vova_experiments':
        raise RuntimeError('wrong branch')
    run(sys.executable,'night/report.py',folder/'snapshot.json')
    paths=['night/report/README.md','night/report/progress.json']
    if run('git','status','--porcelain','--',*paths):
        run('git','add','--',*paths)
        run('git','commit','--only','-m','Update night experiment measurements','--',*paths)
    run('git','push','origin','refs/heads/vova_experiments:refs/heads/vova_experiments')
verified={}
def update():
    raw=run(*ssh,args.host,'cat '+remote+'metrics.json',cwd=folder)
    records=json.loads(raw)
    scores=json.loads(run(*ssh,args.host,'cat '+remote+'scores.json || echo "{}"',cwd=folder))
    for r in records:
        for key in ('clap','source','reference','pulse'):
            if key in scores.get(r['id'],{}):
                r[key]=scores[r['id']][key]
    rows=clean(records)
    (folder/'snapshot.json').write_text(json.dumps(rows))
    pushed=not args.push
    if args.push:
        try:
            push()
            pushed=True
        except Exception as e: print('Push failed',e,flush=True)
    shutil.copyfile('night/index.html',folder/'index.html')
    requested=['max.mp3','du.mp3','link.mp3','psy.mp3','wait.mp3']+[r['id']+'.mp3' for r in rows if r['ok']]
    # Publish partial downloads after wake-up even with a large backlog.
    missing=[name for name in requested if not (folder/name).is_file()]
    backlog=len(missing)>30 and args.hours>0
    if backlog:
        requested=[name for name in requested if (folder/name).is_file()]+missing[:30]
    (folder/'files.txt').write_text('\n'.join(requested)+'\n')
    run('/usr/bin/rsync','-t','--timeout=90','--files-from='+str(folder/'files.txt'),
        '-e',shlex.join(ssh),args.host+':'+remote+'web/',str(folder)+'/',timeout=2400,cwd=folder)
    local=[]
    for r in rows:
        if r['ok']:
            mp3=folder/(r['id']+'.mp3')
            if not mp3.is_file(): continue
            stat=mp3.stat()
            stamp=(stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns,r['sha256'])
            if verified.get(mp3)!=stamp and hashlib.sha256(mp3.read_bytes()).hexdigest()!=r['sha256']:
                mp3.replace(mp3.with_suffix('.bad'))
                continue
            verified[mp3]=stamp
        local.append(r)
    p=folder/'results.tmp'
    p.write_text('window.results='+json.dumps(local)+';')
    p.replace(folder/'results.js')
    print(time.ctime(),len(local),'of',len(jobs),'synced',pushed,flush=True)
    if backlog: return None
    return len(local)==len(jobs) and pushed and all(not r['ok'] or r['id'] in scores for r in local)
end=time.time()+3600*args.hours
while True:
    try:
        done=update()
        if done: break
        if done is None and time.time()<end: continue
    except Exception as e:
        print(time.ctime(),e,flush=True)
        if not args.hours: raise
    if time.time()>=end: break
    time.sleep(180)
