import json
import stat
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from brev_console import demo
from brev_console.brev_core import BrevAPI, Instance, Machine, valid_name
from brev_console.ssh import Launcher, SSHEntries
from brev_console.store import Store


class CoreTests(unittest.TestCase):
    def test_payloads(self):
        api = BrevAPI('test')
        api.call = Mock(return_value={'items': [{'type': 'g1', 'cloudCredId': 'c', 'basePrice': {'amount': '2'},
                'supportedStorage': [{'size': '0B', 'pricePerGbHr': {'amount': '.01'}}]}]})
        m, = api.machines('org')
        self.assertEqual(m.hourly(120), 3.2)
        api.create('org', 'work', m, 120)
        method, path, body = api.call.call_args.args
        self.assertEqual((method, path), ('POST', 'api/organizations/org/workspaces'))
        self.assertEqual([body[k] for k in ('name', 'cloudCredId', 'diskStorage', 'instanceType', 'workspaceTemplateId')],
                         ['work', 'c', '120Gi', 'g1', '4nbb4lg2s'])
        for action in ['start', 'stop', 'delete']:
            api.lifecycle(action, 'id')
            api.call.assert_called_with('DELETE' if action == 'delete' else 'PUT',
                                        'api/workspaces/id' + ('' if action == 'delete' else '/' + action))
        self.assertTrue(valid_name('box-2'))
        self.assertFalse(valid_name('box-'))

    def test_access_and_gpu(self):
        w = dict(id='id', name='n', status='RUNNING', createdByUserId='them', dns='direct',
                 environment={'ssh_access': [{'user_id': 'me'}], 'sys_users': [{'key_pairs': [{'public_key': 'ssh-rsa a b'}]}]},
                 instanceTypeInfo={'supported_gpus': [{'name': 'L4', 'count': 2}], 'base_price': {'amount': '.5'}})
        i = Instance.parse(w, 'org', {'id': 'me', 'publicKey': 'ssh-rsa a c'})
        self.assertEqual((i.gpu, i.price, i.access, i.direct, i.authorized), ('2× L4', .5, 'shared', True, True))
        self.assertFalse(Instance.parse(w, 'org', {'id': 'unknown'}).direct)

    def test_demo_is_offline(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Mock(side_effect=AssertionError), Mock(), offline=True, root=Path(d), api=Mock(side_effect=AssertionError))
            store.select(demo.ORGS[1])
            store.tick()
            store.add('test')
            i = store.rows[store.org][0]
            store.when_ready(i, Mock(side_effect=AssertionError))
            store.lifecycle('delete', [i])
            store.machines(store.org, lambda m: self.assertTrue(m))
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_ssh_aliases_sync_and_launch(self):
        with tempfile.TemporaryDirectory() as path:
            home = Path(path)
            ssh = SSHEntries(home / 'console', home)
            old = 'Host previous\n  HostName localhost\n'
            (home / '.ssh').mkdir()
            (home / '.ssh/config').write_text(old)
            i = demo.rows(demo.ORGS[0])[0]
            alias = ssh.upsert(i)
            j = replace(i, id='other', org='org2', host='other.host')
            self.assertNotEqual(ssh.upsert(j), alias)
            self.assertEqual(ssh.upsert(i), alias)
            self.assertEqual((home / '.ssh/config.before-brev-console').read_text(), old)
            self.assertEqual((home / '.ssh/config').read_text().count('Include'), 1)
            self.assertEqual(stat.S_IMODE(ssh.index.stat().st_mode), 0o600)
            ssh.sync([replace(i, port=2222)])
            self.assertIn('Port 2222', ssh.config.read_text())
            with self.assertRaises(ValueError):
                ssh.upsert(replace(i, proxy='server; echo'))
            launcher = Launcher(ssh)
            with patch.dict('os.environ', WSL_DISTRO_NAME='Ubuntu'), patch('brev_console.ssh.output') as cmd:
                launcher.open(i, 'terminal')
                cmd.assert_called_once_with('wt.exe', 'new-tab', 'wsl.exe', '-d', 'Ubuntu', '--exec', '/usr/bin/ssh', alias)
                launcher.open(i, 'vscode', True)
                self.assertIn('--cli-open', cmd.call_args.args)
            with patch.dict('os.environ', WSL_DISTRO_NAME='Ubuntu'), patch.object(launcher, 'vscode_profile', return_value=('Code.exe', 'profile')), patch('brev_console.ssh.sp.Popen') as popen:
                launcher.open(i, 'vscode')
                self.assertEqual(popen.call_args.args[0][-1], f'vscode-remote://ssh-remote+{alias}/home/ubuntu')
            ssh.remove(j.org, j.id)
            self.assertNotIn('other.host', ssh.config.read_text())


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.queue = []
        self.api, self.ssh = Mock(), Mock()
        self.s = Store(lambda *job: self.queue.append(job), self.ssh, root=Path(tmp.name), api=lambda _: self.api)
        self.s.cfg['orgs'] = [dict(name='o', api_key='test')]
        self.i = replace(demo.rows(demo.ORGS[0])[0], org='o', status='STOPPED')
        self.api.organization.return_value = dict(id='oid', name='o')
        self.api.me.return_value = dict(id='me')
        self.api.workspaces.return_value = [dict(id=self.i.id, name='n', dns='host', createdByUserId='me', status='RUNNING')]

    def next(self):
        fn, success, failed = self.queue.pop(0)
        try:
            value = fn()
        except Exception as e:
            failed(e)
        else:
            success(value)

    def test_start_then_open_once_after_probe(self):
        action = Mock()
        self.s.when_ready(self.i, action)
        self.next()  # start
        self.next()  # refresh
        self.assertEqual(self.api.lifecycle.call_args.args, ('start', self.i.id))
        self.s.reconcile('o', self.s.rows['o'])
        self.assertEqual(len(self.queue), 1)
        self.ssh.ready.side_effect = [False, True]
        self.next()
        action.assert_not_called()
        self.s.reconcile('o', self.s.rows['o'])
        self.next()
        self.s.reconcile('o', self.s.rows['o'])
        action.assert_called_once()
        self.assertEqual(self.queue, [])

    def test_failed_start_does_not_launch(self):
        action = Mock()
        self.api.lifecycle.side_effect = RuntimeError('denied')
        self.s.when_ready(self.i, action)
        self.next()
        self.assertEqual(self.s.message, 'denied')
        self.assertFalse(self.s.waiting or self.s.pending)
        action.assert_not_called()

    def test_deleted_alias_removed_after_disappearance(self):
        self.api.workspaces.return_value = []
        self.s.lifecycle('delete', [self.i])
        self.ssh.remove.assert_not_called()
        self.next()
        self.next()
        self.ssh.remove.assert_called_once_with(self.i.org, self.i.id)

    def test_removed_org_drops_pending_refresh(self):
        self.s.refresh('o')
        self.s.remove('o')
        self.next()
        self.assertNotIn('o', self.s.rows)
        self.assertEqual(json.loads(self.s.path.read_text())['orgs'], [])

    def test_catalog_reused_only_within_org(self):
        self.api.machines.return_value = demo.MACHINES
        use = Mock()
        self.s.machines('o', use)
        self.next()
        self.s.machines('o', use)
        self.assertEqual(use.call_count, 2)
        self.api.machines.assert_called_once_with('oid')
        self.s.cfg['orgs'].append(dict(name='second', api_key='separate'))
        self.s.machines('second', use)
        self.assertEqual(len(self.queue), 1)

    def test_create_opens_only_returned_instance(self):
        action = Mock()
        w = self.api.workspaces.return_value[0]
        self.api.create.return_value = dict(w, status='DEPLOYING')
        self.s.create('o', 'box', demo.MACHINES[0], 120, action)
        self.next()
        self.assertEqual(self.s.rows['o'][0].status, 'DEPLOYING')
        action.assert_not_called()
        self.next()
        self.next()
        action.assert_called_once_with(self.s.rows['o'][0])

    def test_polling_intervals(self):
        self.s.org = 'o'
        self.s.cfg['orgs'].append(dict(name='background', api_key='test2'))
        with patch('brev_console.store.time.monotonic', return_value=1000), patch.object(self.s, 'refresh') as refresh:
            self.s.last = {'o': 980, 'background': 900}
            self.s.tick()
            refresh.assert_called_once_with('o')
            refresh.reset_mock()
            self.s.last['o'] = 995
            self.s.rows['o'] = [replace(self.i, status='STARTING')]
            self.s.last['background'] = 880
            self.s.tick()
            self.assertEqual([c.args for c in refresh.call_args_list], [('o',), ('background',)])
