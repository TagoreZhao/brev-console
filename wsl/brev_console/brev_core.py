"""Platform-neutral counterparts of main.swift's config, Brev API, and models."""
import json
import locale
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

CONFIG = Path.home() / '.config/brev-console'
language = 'system'


def tr(zh, en):
    system = locale.getlocale()[0] or 'en'
    return zh if (system if language == 'system' else language).startswith('zh') else en


def private_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as f:
        try:
            f.write(text)
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def key_body(s):
    parts = (s or '').split()
    return parts[1] if len(parts) >= 2 else (s or '')


@dataclass(frozen=True)
class Instance:
    org: str
    id: str
    name: str
    status: str
    machine: str
    gpu: str
    price: float | None
    access: str
    host: str = ''
    port: int = 22
    user: str = 'ubuntu'
    proxy: str = ''
    authorized: bool = False
    message: str = ''

    @classmethod
    def parse(cls, w, org, me):
        uid, key = me['id'], key_body(me.get('publicKey'))
        info, env = w.get('instanceTypeInfo') or {}, w.get('environment') or {}
        gpu = next(iter(info.get('supported_gpus') or []), None)
        cost = (info.get('base_price') or {}).get('amount')
        shared = uid in (w.get('additionalUsers') or []) or any(
            x.get('user_id') == uid for x in env.get('ssh_access') or [])
        access = 'mine' if w.get('createdByUserId') == uid else 'shared' if shared else 'other'
        authorized = bool(key and any(key_body(k.get('public_key')) == key
                              for u in env.get('sys_users') or [] for k in u.get('key_pairs') or []))
        return cls(org, w['id'], w['name'], w.get('status') or 'UNKNOWN', w.get('instanceType') or '',
                   (f"{gpu.get('count', 1)}× {gpu['name']}" if gpu.get('name') else 'GPU') if gpu else '—',
                   float(cost) if cost not in (None, '') else None, access, w.get('dns') or '',
                   int(w.get('sshPort') or 22), w.get('sshUser') or 'ubuntu', w.get('sshProxyHostname') or '',
                   authorized, w.get('statusMessage') or '')

    @property
    def direct(self):
        return bool((self.proxy or self.host not in ('', '-')) and (self.access != 'other' or self.authorized))

    @property
    def transitional(self):
        return self.status not in ('RUNNING', 'STOPPED', 'FAILURE')

    @property
    def can_upload(self):
        return self.status not in ('STOPPING', 'DELETING', 'FAILURE')


@dataclass(frozen=True)
class Machine:
    type: str
    cred: str
    price: float
    gpu: str = ''
    count: int = 0
    vram: str = ''
    vcpu: int = 0
    memory: str = ''
    provider: str = ''
    stoppable: bool = True
    disk: str = ''
    disk_rate: float = 0
    deploy: str = ''

    @classmethod
    def parse(cls, j):
        gpu = next(iter(j.get('supportedGpus') or []), {})
        storage = next(iter(j.get('supportedStorage') or []), {})
        size = storage.get('size') or ''
        return cls(j['type'], j['cloudCredId'], float((j.get('basePrice') or {}).get('amount') or 0),
                   gpu.get('name', ''), gpu.get('count', 0), gpu.get('memory', ''), j.get('vcpu', 0),
                   j.get('memory', ''), j.get('provider', ''), bool(j.get('stoppable')),
                   '' if size == '0B' else size, float((storage.get('pricePerGbHr') or {}).get('amount') or 0),
                   j.get('estimatedDeployTime', ''))

    def hourly(self, disk):
        return self.price + (0 if self.disk else disk * self.disk_rate)


def valid_name(name):
    return bool(re.fullmatch(r'[a-z][a-z0-9-]{0,62}', name) and not name.endswith('-'))


class NoRedirect(HTTPRedirectHandler):
    # Never forward a bearer token to a redirected origin.
    def redirect_request(self, *args):
        return None


class BrevAPI:
    base = 'https://brevapi.us-west-2-prod.control-plane.brev.dev/'
    catalog = 'https://api.brev.dev/devplaneapi.v1.InstanceService/ListOrganizationAvailableInstanceTypes'

    def __init__(self, key):
        self.key = key

    def call(self, method, path, body=None):
        req = Request(path if path == self.catalog else self.base + path, method=method,
                      data=None if body is None else json.dumps(body).encode(),
                      headers={'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json'})
        try:
            with build_opener(NoRedirect()).open(req, timeout=30) as resp:
                data = resp.read()
                return json.loads(data) if data.strip() else None
        except HTTPError as e:
            with e:
                msg = e.read(400).decode(errors='replace').replace(self.key, '…')
            raise RuntimeError(f'Brev HTTP {e.code}: {msg or e.reason}') from None

    def organization(self):
        orgs = self.call('GET', 'api/organizations')
        if not orgs:
            raise ValueError(tr('这个 API key 看不到任何 org', "This API key can't see any org"))
        return orgs[0]

    def me(self):
        return self.call('GET', 'api/me')

    def workspaces(self, oid):
        return self.call('GET', f'api/organizations/{quote(oid, safe="")}/workspaces')

    def lifecycle(self, action, iid):
        path = 'api/workspaces/' + quote(iid, safe='')
        if action == 'delete':
            return self.call('DELETE', path)
        if action not in ('start', 'stop'):
            raise ValueError(action)
        return self.call('PUT', f'{path}/{action}')

    def machines(self, oid):
        res = self.call('POST', self.catalog, {'organizationId': oid, 'options': {
            'includeUnavailable': False, 'includePreemptible': False, 'includeCpu': True,
            'uniqueInstanceType': True, 'skipAccessFilter': False}})
        return sorted((Machine.parse(x) for x in res.get('items', []) if x.get('isAvailable', True)
                       and x.get('type') and x.get('cloudCredId')), key=lambda m: (m.price, m.type))

    def create(self, oid, name, machine, disk):
        body = dict(name=name, cloudCredId=machine.cred, workspaceClassId='2x8',
                    workspaceTemplateId='4nbb4lg2s', description='', isStoppable=False,
                    primaryApplicationId='', applications=None, startupScript='', gitRepo='',
                    initBranch='', startupScriptPath='', dotBrevPath='', ideConfig=None, repos=None,
                    execs=None, reposV1={}, execsV1={}, instanceType=machine.type, diskStorage=f'{disk}Gi',
                    baseImage='', vmOnlyMode=False, vmBuild={'forceJupyterInstall': True}, portMappings={},
                    files=None, labels=None, workspaceVersion='v1', launchJupyterOnStart=False)
        return self.call('POST', f'api/organizations/{quote(oid, safe="")}/workspaces', body)
