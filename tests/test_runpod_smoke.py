import tempfile
import unittest
from pathlib import Path

from scripts.runpod_smoke import run_case
from test_ravix_browser import live_browser
from test_ravix_cover import Generator, demo


class Acceptance(unittest.TestCase):
    def test_browser_probe_downloads_the_played_version_once(self):
        generator = Generator()
        with tempfile.TemporaryDirectory() as root, live_browser(demo(root, generator)) as login:
            target = Path(root) / "jazz.wav"
            run_case(login(), "jazz", target)
            self.assertEqual(len(generator.releases), 1)
            self.assertEqual(target.read_bytes(), generator.audio)
