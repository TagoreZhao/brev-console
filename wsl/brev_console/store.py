"""UI-thread state. submit(work, success, failure) delivers callbacks on the UI thread."""
import json
import os
import time

from . import brev_core as core, demo
from .brev_core import BrevAPI, Instance, tr


class Store:
    def __init__(self, submit, ssh, *, offline=False, root=core.CONFIG, api=BrevAPI):
        self.submit, self.ssh, self.offline, self.api = submit, ssh, offline, api
        self.path = root / 'config.json'
        self.cfg = ({'orgs': [dict(name=o, api_key='demo') for o in demo.ORGS]} if offline
                    else core.load_json(self.path, {'orgs': []}))
        core.language = (os.getenv('BREV_CONSOLE_LANG') if offline else None) or self.cfg.get('language') or 'system'
        self.org = self.cfg.get('last_org')
        if self.org not in self.orgs:
            self.org = next(iter(self.orgs), None)
        self.rows = {o: demo.rows(o) for o in self.orgs} if offline else {}
        self.meta, self.last, self.catalog, self.errors = {}, {}, {}, {}
        self.loading, self.pending, self.waiting, self.probing = set(), {}, {}, set()
        self.generation = {}
        self.message = ''
        self.changed = lambda: None

    @property
    def orgs(self):
        return {o['name']: o['api_key'] for o in self.cfg['orgs']}

    def save(self):
        self.cfg['last_org'] = self.org
        if not self.offline:
            core.private_write(self.path, json.dumps(self.cfg, indent=2))

    def note(self, message):
        self.message = str(message)
        self.changed()

    def pretend(self):
        self.note(tr('演示模式：不会执行此操作', 'Demo mode: no action was taken'))

    def select(self, org):
        self.org = org
        self.save()
        self.changed()
        self.refresh(org)

    def invalidate(self, org):
        self.generation[org] = self.generation.get(org, 0) + 1
        for d in (self.rows, self.meta, self.last, self.catalog, self.errors):
            d.pop(org, None)
        self.loading.discard(org)
        self.probing = {k for k in self.probing if k[0] != org}
        for d in (self.pending, self.waiting):
            for key in list(d):
                if key[0] == org:
                    del d[key]

    def add(self, key):
        if self.offline:
            return self.pretend()

        def added(data):
            name = data['name']
            entries = self.cfg['orgs']
            for entry in entries:
                if entry['name'] == name:
                    entry['api_key'] = key
                    break
            else:
                entries.append(dict(name=name, api_key=key))
            self.invalidate(name)
            self.select(name)
        self.submit(self.api(key).organization, added, self.note)

    def remove(self, org):
        self.invalidate(org)
        self.cfg['orgs'] = [o for o in self.cfg['orgs'] if o['name'] != org]
        self.select(next(iter(self.orgs), None) if org == self.org else self.org)

    def work(self, org, fn, success, failure=None):
        """Discard stale results after an org or its credential was removed/replaced."""
        epoch = self.generation.get(org, 0)
        def guarded(cb):
            def deliver(result):
                if org in self.orgs and epoch == self.generation.get(org, 0):
                    cb(result)
            return deliver
        self.submit(fn, guarded(success), guarded(failure or self.note))

    def tick(self):
        for org in self.orgs:
            busy = any(i.transitional for i in self.rows.get(org, [])) or any(
                k[0] == org for d in (self.waiting, self.pending) for k in d)
            interval = 5 if busy else 20 if org == self.org else 120
            if time.monotonic() - self.last.get(org, -1e9) >= interval:
                self.refresh(org)
        return True

    def refresh(self, org):
        if self.offline or org not in self.orgs or org in self.loading:
            return
        self.loading.add(org)
        api, meta = self.api(self.orgs[org]), self.meta.get(org)

        def fetch():
            oid, me = meta or (api.organization()['id'], api.me())
            return (oid, me), [Instance.parse(w, org, me) for w in api.workspaces(oid)]

        def finish():
            self.loading.discard(org)
            self.last[org] = time.monotonic()

        def loaded(result):
            finish()
            self.meta[org], rows = result
            self.rows[org] = rows
            self.errors.pop(org, None)
            self.ssh.sync(rows)
            self.reconcile(org, rows)
            self.changed()

        def failed(error):
            finish()
            self.errors[org] = str(error)
            self.changed()
        self.work(org, fetch, loaded, failed)

    def reconcile(self, org, rows):
        by_id = {i.id: i for i in rows}
        for k, (goal, since) in list(self.pending.items()):
            if k[0] != org:
                continue
            i = by_id.get(k[1])
            if goal == 'DELETED' and not i:
                self.ssh.remove(*k)
                del self.pending[k]
            elif (i and i.status in (goal, 'FAILURE')) or time.monotonic() - since > 1800:
                del self.pending[k]
        for k, (callback, since) in list(self.waiting.items()):
            if k[0] != org:
                continue
            i = by_id.get(k[1])
            if (i and (i.status in ('FAILURE', 'DELETING') or (i.status == 'STOPPED' and k not in self.pending))) or time.monotonic() - since > 1800:
                self.waiting.pop(k)
                self.note(tr('未就绪', 'Instance did not become ready') + ': ' + k[1])
            elif i and i.status == 'RUNNING' and k not in self.probing:
                self.probing.add(k)
                def done(ready, key=k, inst=i):
                    self.probing.discard(key)
                    if ready and key in self.waiting:
                        action, _ = self.waiting.pop(key)
                        action(inst)
                def failed(e, key=k):
                    self.probing.discard(key)
                    self.note(e)
                self.work(org, lambda i=i: self.ssh.ready(i), done, failed)

    def lifecycle(self, action, items):
        if self.offline:
            return self.pretend()
        for i in items:
            k = (i.org, i.id)
            if k in self.pending:
                continue
            if action == 'delete' and i.status in ('DEPLOYING', 'DELETING'):
                continue
            if action != 'start':
                self.waiting.pop(k, None)
            self.pending[k] = ({'start': 'RUNNING', 'stop': 'STOPPED', 'delete': 'DELETED'}[action], time.monotonic())
            api = self.api(self.orgs[i.org])
            def failed(error, k=k):
                self.waiting.pop(k, None)
                self.pending.pop(k, None)
                self.note(error)
            self.work(i.org, lambda api=api, i=i: api.lifecycle(action, i.id),
                      lambda _, i=i: self.refresh(i.org), failed)
        self.changed()

    def when_ready(self, i, action):
        if self.offline:
            return self.pretend()
        if i.status == 'RUNNING':
            return action(i)
        self.waiting[i.org, i.id] = (action, time.monotonic())
        if i.status == 'STOPPED':
            self.lifecycle('start', [i])
        self.note(tr('正在等待 SSH：', 'Waiting for SSH: ') + i.name)

    def machines(self, org, callback):
        if self.offline:
            return callback(demo.MACHINES)
        cached = self.catalog.get(org)
        if cached and time.monotonic() - cached[0] < 600:
            return callback(cached[1])
        api, meta = self.api(self.orgs[org]), self.meta.get(org)
        def save(rows):
            self.catalog[org] = (time.monotonic(), rows)
            callback(rows)
        self.work(org, lambda: api.machines(meta[0] if meta else api.organization()['id']), save)

    def create(self, org, name, machine, disk, ready):
        if self.offline:
            return self.pretend()
        api, meta = self.api(self.orgs[org]), self.meta.get(org)
        def create():
            oid, me = meta or (api.organization()['id'], api.me())
            return Instance.parse(api.create(oid, name, machine, disk), org, me)
        def created(i):
            if i.id not in {r.id for r in self.rows.get(org, [])}:
                self.rows.setdefault(org, []).append(i)
            if ready:
                self.waiting[org, i.id] = (ready, time.monotonic())
            self.note(tr('已创建：', 'Created: ') + name)
            self.refresh(org)
        self.work(org, create, created)
