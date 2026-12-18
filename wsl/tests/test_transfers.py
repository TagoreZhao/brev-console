"""Real rsync sender/receiver; replace just the network hop with a local rsh fixture."""
import os
import shlex
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from brev_console import transfers as t


class TransferTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.remote, self.src, self.dst = [root / s for s in ('remote', 'src', 'dst')]
        for d in (self.remote, self.src, self.dst):
            d.mkdir()
        ssh = root / 'fixture-ssh'
        # rsync invokes rsh as HOST rsync --server ...; listing uses HOST 'sh -c ...'.
        ssh.write_text('#!/bin/sh\nset -eu\n[ "$1" = fixture ]; shift\nexport HOME=' + shlex.quote(str(self.remote)) +
                       '\ncd "$HOME"\nif [ "$#" -eq 1 ]; then exec sh -c "$1"; fi\nexec "$@"\n')
        ssh.chmod(0o700)
        patcher = patch.object(t, 'SSH', [str(ssh)])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_listing_replace_skip_and_download(self):
        paths = [self.src / "a file's $name", self.src / 'dir with spaces']
        paths[0].write_text('new contents')
        paths[1].mkdir()
        (paths[1] / 'a').write_text('nested')
        conflict = self.remote / paths[0].name
        conflict.write_text('old')
        job = t.Transfer('fixture', list(map(str, paths)))
        self.assertEqual(job.preview(), [paths[0].name])
        job.copy(True, lambda *_: None)
        self.assertEqual(conflict.read_text(), 'old')
        job.copy(False, lambda *_: None)
        self.assertEqual(conflict.read_text(), 'new contents')
        folder, preselected, files = t.list_remote('fixture', '~/'+paths[0].name)
        self.assertEqual((folder, preselected), (str(self.remote), paths[0].name))
        download = t.Transfer('fixture', [folder + '/' + f.name for f in files], str(self.dst))
        self.assertEqual(download.preview(), [])
        download.copy(False, lambda *_: None)
        self.assertEqual((self.dst / paths[0].name).read_text(), 'new contents')
        self.assertEqual((self.dst / paths[1].name / 'a').read_text(), 'nested')

    def test_cancel_then_resume(self):
        src = self.src / 'large'
        src.write_bytes(os.urandom(2 * 1024 * 1024))
        class Slow(t.Transfer):
            def args(self, extra):
                return super().args(['--bwlimit=512', *extra])
        slow = Slow('fixture', [str(src)])
        errors = []
        def copy():
            try:
                slow.copy(False, lambda *_: None)
            except InterruptedError as e:
                errors.append(e)
        thread = threading.Thread(target=copy)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not list(self.remote.glob('.large.*')) and time.monotonic() < deadline:
                time.sleep(.02)
            time.sleep(.35)
        finally:
            slow.cancel()
            thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertTrue(errors)
        self.assertTrue((self.remote / '.rsync-partial/large').is_file())
        resumed = t.Transfer('fixture', [str(src)])
        self.assertEqual(resumed.preview(), [])
        resumed.copy(False, lambda *_: None)
        self.assertEqual(src.read_bytes(), (self.remote / 'large').read_bytes())
