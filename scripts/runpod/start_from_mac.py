"""Start RAVIX over SSH using the encrypted credentials on the team volume."""

import hashlib
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys


REMOTE = """
import hashlib
import json
import os
from pathlib import Path
import sys

try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:
    sys.exit("Install python3-cryptography on the Pod first.")

if not os.path.ismount("/workspace"):
    sys.exit("Mount the RAVIX volume at /workspace.")
root = Path("/workspace/ravix-team")
launcher = (root / "start.sh").read_bytes()
if hashlib.sha256(launcher).hexdigest() != sys.argv[1]:
    sys.exit("Local and deployed start.sh differ. Check the release.")

try:
    key = Fernet(sys.stdin.buffer.read())
    data = json.loads(key.decrypt((root / "credentials.fernet").read_bytes()))
except (InvalidToken, ValueError):
    sys.exit("Unable to authenticate the RAVIX backup.")
names = {"RAVIX_PASSWORD", "OPENROUTER_API_KEY", "YANDEX_MUSIC_TOKEN"}
if set(data) != names or not all(isinstance(v, str) and v.strip() for v in data.values()):
    sys.exit("Incomplete RAVIX credentials.")
print("RAVIX credentials verified.", flush=True)
os.execve("/bin/bash", ["bash", "-c", launcher.decode(), "start.sh"], {**os.environ, **data})
"""


def main():
    if not sys.argv[1:]:
        sys.exit("Usage: python3 scripts/runpod/start_from_mac.py -p PORT root@IP")
    key = Path.home() / ".config/ravix/volume.key"
    digest = hashlib.sha256(Path(__file__).with_name("start.sh").read_bytes()).hexdigest()
    command = shlex.join(["/usr/bin/python3", "-I", "-c", REMOTE, digest])
    with os.fdopen(os.open(key, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size != 44):
            sys.exit("Check the owner, permissions (0600) and size of volume.key.")
        return subprocess.run(
            ["ssh", "-T", "-o", "StrictHostKeyChecking=yes", *sys.argv[1:], command],
            stdin=stream,
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
