"""Remote directory listings and interruptible GNU rsync transfers."""
import os
import posixpath
import re
import shlex
import signal
import subprocess as sp
import threading
from dataclasses import dataclass

from .brev_core import tr

SSH = ['ssh', '-T', '-o', 'BatchMode=yes']
LIST = r'''p=$1
case "$p" in ''|'~') p=$HOME;; '~/'*) p=$HOME/${p#\~/};; /*) ;; *) p=$HOME/$p;; esac
f=
if [ ! -d "$p" ] && [ -e "$p" ]; then f=$(basename -- "$p"); p=$(dirname -- "$p"); fi
cd -- "$p" || exit 1
printf '\036%s\0%s\0' "$PWD" "$f"
exec find . -mindepth 1 -maxdepth 1 -printf '%y%Y %s %f\0'
'''


@dataclass(frozen=True)
class RemoteFile:
    name: str
    directory: bool
    link: bool
    size: int


def list_remote(alias, path):
    cmd = [*SSH, alias, shlex.join(['sh', '-c', LIST, 'sh', path])]
    p = sp.run(cmd, capture_output=True, timeout=45, stdin=sp.DEVNULL)
    if p.returncode or b'\x1e' not in p.stdout:
        raise RuntimeError(p.stderr.decode(errors='replace').strip() or 'Unexpected SSH response')
    folder, selected, *entries = os.fsdecode(p.stdout.split(b'\x1e', 1)[1]).split('\0')
    files = []
    for entry in filter(None, entries):
        typ, size, name = entry.split(' ', 2)
        files.append(RemoteFile(name, typ.endswith('d'), typ.startswith('l'), int(size)))
    return folder, selected, sorted(files, key=lambda f: (not f.directory, f.name.casefold()))


def demo_listing(path):
    home = '/home/ubuntu'
    folder = posixpath.normpath(posixpath.join(home, path.removeprefix('~/'))) if path not in ('', '~') else home
    top = [RemoteFile(n, True, False, 4096) for n in ('checkpoints', 'datasets', 'eval-harness', '.cache')]
    top += [RemoteFile(n, False, False, size) for n, size in [('results.jsonl', 48210433), ('run.log', 1204118),
                                                               ('train.py', 18204), ('config.yaml', 1933), ('.bashrc', 3771)]]
    selected = ''
    if posixpath.dirname(folder) == home and any(f.name == posixpath.basename(folder) and not f.directory for f in top):
        selected, folder = posixpath.basename(folder), home
    files = top if folder == home else [RemoteFile('step-1000.safetensors', False, False, 4976698672),
                                        RemoteFile('README.md', False, False, 812)]
    return folder, selected or ('results.jsonl' if folder == home else ''), sorted(files, key=lambda f: (not f.directory, f.name))


class Transfer:
    def __init__(self, alias, sources, destination=None, copy_links=False):
        self.alias, self.sources, self.destination = alias, sources, destination
        self.copy_links = copy_links
        self.lock = threading.Lock()
        self.process = None
        self.cancelled = False

    def cancel(self):
        with self.lock:
            self.cancelled = True
            if self.process and self.process.poll() is None:
                try:
                    os.killpg(self.process.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass

    def args(self, extra):
        # -s protects remote filenames from remote-shell splitting or expansion.
        args = ['rsync', '-rlpts', '--keep-dirlinks', '--exclude=.rsync-partial',
                '--copy-links' if self.copy_links else '--copy-unsafe-links', '-e', shlex.join(SSH)]
        if self.destination is None:
            return args + ['--exclude=.DS_Store', *extra, '--', *self.sources, self.alias + ':./']
        return args + [*extra, '--', *(self.alias + ':' + s for s in self.sources), self.destination + '/']

    def run(self, extra, line):
        with self.lock:
            if self.cancelled:
                raise InterruptedError()
            proc = self.process = sp.Popen(self.args(extra), stdout=sp.PIPE, stderr=sp.STDOUT,
                                           stdin=sp.DEVNULL, start_new_session=True, text=True, errors='replace',
                                           env={**os.environ, 'LC_ALL': 'C'})
        last = []
        try:
            with proc.stdout:
                for s in proc.stdout:  # universal newlines includes rsync's CR progress records
                    last = (last + [s.strip()])[-5:]
                    line(s.rstrip('\r\n'))
            status = proc.wait()
        finally:
            if proc.poll() is None:
                self.cancel()
                proc.wait()
            with self.lock:
                self.process = None
        if self.cancelled:
            raise InterruptedError(tr('已取消', 'Cancelled'))
        if status:
            raise RuntimeError('\n'.join(last) or f'rsync exit {status}')

    def preview(self):
        conflicts = []
        def record(s):
            f = s.split('|', 1)
            if len(f) == 2 and f[0][:2] in ('<f', '>f', 'cL') and '+' not in f[0]:
                conflicts.append(f[1])
        self.run(['-n', '--out-format=%i|%n'], record)
        return conflicts

    def copy(self, skip, progress):
        def record(s):
            match = re.match(r'\s*[\d,]+\s+(\d+)%\s+(\S+)\s+([:\d]+)', s)
            if match:
                progress(int(match[1]), match[2], match[3])
        extra = ['--partial-dir=.rsync-partial', '--info=progress2', '--outbuf=L']
        self.run(extra + (['--ignore-existing'] if skip else []), record)
