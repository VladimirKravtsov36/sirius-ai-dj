"""Bounded recovery for the two private tmux workers on the Linux GPU host."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

ROOT = Path.cwd()
DATA = ROOT / 'night'
GPU = 'bash sirius-ai-dj/night/launch.sh >>night/gpu.log 2>&1'
CPU = 'HF_HUB_OFFLINE=1 ACE-Step-1.5/.venv/bin/python -u sirius-ai-dj/night/analyze.py >>night/scores.log 2>&1'
INTERVAL, TIMEOUT, GRACE, LIMIT = 30, 360, 15, 12


def log(*args):
    print(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), *args, flush=True)


def tmux(*args):
    return subprocess.check_output(['tmux', *args], text=True, timeout=10).strip()


class Worker:
    def __init__(self, name, command, filename):
        self.name, self.command = name, command
        self.path = DATA / filename
        self.previous = None
        self.since = time.monotonic()
        self.retries = 0

    def pane(self):
        rows = [line.split('|', 3) for line in tmux(
            'list-panes', '-a', '-F', '#S|#{session_id}|#{pane_pid}|#{pane_start_command}'
        ).splitlines() if line.startswith(self.name+'|')]
        if not rows:
            return None
        if len(rows) != 1 or rows[0][3].strip('"') != self.command:
            raise RuntimeError('Unexpected pane in '+self.name)
        _, session, pid, _ = rows[0]
        return session, int(pid)

    def stamp(self):
        try:
            return self.path.stat().st_mtime_ns
        except FileNotFoundError:
            return None

    def stop(self, pane, stamp):
        # Only signal the verified, dedicated process group, never the tmux server.
        session, pid = pane
        if self.pane() != pane or self.stamp() != stamp:
            return
        if os.getpgid(pid) != pid or os.getsid(pid) != pid or Path(f'/proc/{pid}/cwd').resolve() != ROOT:
            raise RuntimeError('Unexpected process identity for '+self.name)
        log(self.name, 'stalled', session, 'pid', pid, 'SIGTERM')
        os.killpg(pid, signal.SIGTERM)
        for _ in range(GRACE):
            time.sleep(1)
            try:
                os.killpg(pid, 0)
            except ProcessLookupError:
                return
        # The pane shell may already be gone while a child still owns the GPU.
        if self.pane() in (None, pane) and self.stamp() == stamp:
            log(self.name, 'SIGKILL remaining group', pid)
            os.killpg(pid, signal.SIGKILL)

    def check(self, pending):
        now = time.monotonic()
        pane = self.pane()
        stamp = self.stamp()
        if not pending or self.previous != (pane, stamp):
            self.since = now
            self.previous = pane, stamp
        if not pending or self.retries >= LIMIT:
            return
        if pane:
            if now-self.since < TIMEOUT:
                return
            self.stop(pane, stamp)
            self.since = time.monotonic()
            if self.pane() or self.stamp() != stamp:
                return
        if self.command == GPU and shutil.disk_usage(DATA).free < 2_000_000_000:
            log(self.name, 'disk reserve, waiting')
            return
        tmux('new-session', '-d', '-s', self.name, '-c', str(ROOT), self.command)
        self.retries += 1
        self.previous = None
        log(self.name, 'restart', self.retries, 'of', LIMIT)


def main():
    ids = {j['id'] for j in json.loads((ROOT/'sirius-ai-dj/night/plan.json').read_text())}
    gpu = Worker('djnight', GPU, 'metrics.json')
    cpu = Worker('djscores', CPU, 'scores.json')
    deadline = time.monotonic()+15*3600
    log('monitor started', len(ids), 'jobs', TIMEOUT, 'seconds', LIMIT, 'restarts per worker')
    while time.monotonic() < deadline:
        try:
            rows = json.loads(gpu.path.read_text()) if gpu.path.exists() else []
            done = {r['id'] for r in rows if r['ok']}
            scores = json.loads(cpu.path.read_text()) if cpu.path.exists() else {}
            if ids <= done and ids <= scores.keys():
                log('all jobs processed')
                return
            for worker, pending in ((gpu, ids-done), (cpu, done-scores.keys())):
                try:
                    worker.check(pending)
                except Exception as exc:
                    log(worker.name, repr(exc))
            log('generated', len(done), 'scored', len(scores), 'restarts', gpu.retries, cpu.retries)
        except Exception as exc:
            log('monitor error', repr(exc))
        time.sleep(INTERVAL)
    log('monitor deadline reached')


if __name__ == '__main__':
    main()
