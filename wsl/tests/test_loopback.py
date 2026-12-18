"""Optional real OpenSSH/rsync smoke with an ephemeral, key-only loopback peer.

Run with BREV_TEST_LOOPBACK=1 and python3-asyncssh. Add BREV_TEST_WINDOWS=1
on WSL2 to compile and exercise the native Remote-SSH adapter in a temp dir.
No deployed instance, network service install, or user SSH config is needed.
"""
import asyncio
import os
import shlex
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from brev_console import transfers
from brev_console.ssh import Launcher, SSHEntries, simple, output


@unittest.skipUnless(os.getenv('BREV_TEST_LOOPBACK') == '1', 'opt-in loopback SSH fixture')
class LoopbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_ssh_and_rsync(self):
        import asyncssh
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            peer = root / 'peer'
            peer.mkdir()
            private = asyncssh.generate_private_key('ssh-ed25519')
            private.write_private_key(root / 'id')
            (root / 'id').chmod(0o600)
            (root / 'authorized_keys').write_bytes(private.export_public_key())

            terminal_reached = threading.Event()

            async def serve(session):
                cmd = shlex.split(session.command or '')
                if cmd in (['hostname'], ['hostname', '-s']):
                    if cmd == ['hostname', '-s']:
                        terminal_reached.set()
                    session.stdout.write(b'fixture-instance\n')
                    session.exit(0)
                    return
                if cmd[:2] != ['rsync', '--server']:
                    session.exit(1)
                    return
                proc = await asyncio.create_subprocess_exec(*cmd, cwd=peer, stdin=-1, stdout=-1, stderr=-1)
                await session.redirect(stdin=proc.stdin, stdout=proc.stdout, stderr=proc.stderr)
                session.exit(await proc.wait())

            async with await asyncssh.create_server(asyncssh.SSHServer, '127.0.0.1', 0,
                    server_host_keys=[asyncssh.generate_private_key('ssh-ed25519')],
                    authorized_client_keys=str(root / 'authorized_keys'), process_factory=serve, encoding=None) as server:
                port = server.sockets[0].getsockname()[1]
                cfg = root / 'fixture config'
                cfg.write_text(f'Host fixture\n HostName 127.0.0.1\n Port {port}\n User fixture\n'
                               f' IdentityFile "{root}/id"\n IdentitiesOnly yes\n BatchMode yes\n StrictHostKeyChecking accept-new\n'
                               f' UserKnownHostsFile "{root}/known_hosts"\n')
                ssh = ['ssh', '-F', str(cfg)]
                def check():
                    def host(cmd):
                        p = subprocess.run([*cmd, '-F', str(cfg), 'fixture', 'hostname'], capture_output=True, timeout=30)
                        self.assertEqual((p.returncode, p.stdout.strip()), (0, b'fixture-instance'), p.stderr)
                    host(['ssh'])
                    if os.getenv('BREV_TEST_WINDOWS') == '1':
                        distro = os.environ['WSL_DISTRO_NAME']
                        temp_drive = output('wslpath', '-u', output('cmd.exe', '/d', '/c', 'echo %TEMP%').splitlines()[-1])
                        with tempfile.TemporaryDirectory(dir=temp_drive) as windows_temp:
                            local = Path(windows_temp)
                            Launcher(SSHEntries()).vscode_profile(distro, local=local)
                            # Start it from Windows like Remote-SSH (rather than
                            # asking WSL binfmt to launch a newly created PE).
                            exe = output('wslpath', '-w', str(local / 'BrevConsole' / simple(distro) / 'ssh.exe'))
                            script = "& '{}' -F '{}' fixture hostname; exit $LASTEXITCODE".format(
                                exe.replace("'", "''"), str(cfg).replace("'", "''"))
                            p = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                                               capture_output=True, timeout=30)
                            self.assertEqual((p.returncode, p.stdout.strip()), (0, b'fixture-instance'), p.stderr)
                    if os.getenv('BREV_TEST_TERMINAL') == '1':
                        Launcher.terminal('/usr/bin/ssh', '-F', str(cfg), 'fixture', 'hostname', '-s')
                        self.assertTrue(terminal_reached.wait(15), 'Windows Terminal did not reach the SSH peer')
                    path = root / 'file with spaces'
                    path.write_text('sent using real ssh')
                    with patch.object(transfers, 'SSH', ssh):
                        job = transfers.Transfer('fixture', [str(path)])
                        self.assertEqual(job.preview(), [])
                        job.copy(False, lambda *_: None)
                    self.assertEqual((peer / path.name).read_text(), path.read_text())
                await asyncio.to_thread(check)
