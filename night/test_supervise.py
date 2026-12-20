"""Linux integration test. Isolated tmux socket, no access to live sessions."""
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

import supervise as s


class Recovery(unittest.TestCase):
    def test_stalled_and_missing_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            socket = str(root/'test.sock')
            original = s.tmux
            def isolated(*args):
                return original('-S', socket, *args)
            with patch.multiple(s, ROOT=root, DATA=root, tmux=isolated, TIMEOUT=1, GRACE=2, LIMIT=2):
                isolated('new-session','-d','-s','anchor','sleep 60')
                try:
                    (root/'probe.sh').write_text('sleep 60\n')
                    cmd = 'bash probe.sh >>test.log 2>&1'
                    worker = s.Worker('probe', cmd, 'progress')
                    isolated('new-session','-d','-s','probe','-c',tmp,cmd)
                    first = worker.pane()
                    worker.check(True)
                    worker.since -= 10
                    worker.path.touch()
                    worker.check(True)
                    self.assertEqual(first,worker.pane())
                    worker.since -= 10
                    worker.check(False)
                    self.assertEqual(first,worker.pane())
                    worker.since -= 10
                    worker.check(True)
                    self.assertNotEqual(first,worker.pane())
                    self.assertEqual(worker.retries,1)
                    isolated('kill-session','-t','=probe')
                    worker.check(True)
                    self.assertEqual(worker.retries,2)
                    isolated('kill-session','-t','=probe')
                    worker.check(True)
                    self.assertIsNone(worker.pane())
                    isolated('has-session','-t','=anchor')
                finally:
                    isolated('kill-server')


if __name__ == '__main__':
    unittest.main()
