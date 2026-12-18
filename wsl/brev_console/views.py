"""GTK 3 desktop window, mirroring main.swift's Sidebar and InstancesView."""
import os
import time

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gdk, Gio, GLib, Gtk

from . import brev_core as core, dialogs
from .brev_core import tr
from .ssh import Launcher, output
from .transfers import Transfer, demo_listing, list_remote


def access_text(access):
    return {'mine': tr('我的', 'Mine'), 'shared': tr('共享', 'Shared'), 'other': tr('他人', 'Others')}[access]


class Window(Gtk.Window):
    def __init__(self, store):
        super().__init__(title='Brev Console')
        self.set_default_size(1180, 620)
        self.store, self.launcher = store, Launcher(store.ssh)
        self.jobs = {}
        self.transfer_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.query, self.rendering = '', False
        self.build()
        store.changed = self.render
        self.timer = GLib.timeout_add_seconds(1, store.tick)
        self.connect('destroy', self.closed)
        self.connect('key-press-event', self.shortcut)
        self.render()
        store.tick()

    def demo_sheet(self, name):
        if not self.store.offline:
            return False
        if name == 'transfers':
            samples = [('datasets', .37, '1.28 / 3.42 GB · 46.5 MB/s'),
                       ('results.jsonl', 0, tr('目标文件已存在：替换 / 跳过', 'Destination file exists: Replace / Skip')),
                       ('demo.invalid', 0, tr('SSH 连接失败', 'SSH: connection refused'))]
            for title, fraction, text in samples:
                row = Gtk.Box(spacing=6)
                row.add(dialogs.label(title))
                row.pack_start(Gtk.ProgressBar(show_text=True, fraction=fraction, text=text), True, True, 0)
                self.transfer_box.add(row)
            self.transfer_box.show_all()
        elif name in ('new', 'download', 'delete'):
            self.selection.select_path(Gtk.TreePath.new_first())
            self.buttons[name].clicked()
        return False

    def closed(self, *_):
        GLib.source_remove(self.timer)
        for job in list(self.jobs):
            job.cancel()
        self.store.changed = lambda: None
        if Gtk.main_level():
            Gtk.main_quit()

    def build(self):
        if self.get_child():
            self.transfer_box.get_parent().remove(self.transfer_box)
            self.get_child().destroy()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, border_width=8)
        self.add(outer)
        toolbar = Gtk.Box(spacing=4)
        outer.add(toolbar)
        self.buttons = {}
        actions = [('new', tr('新建', 'New'), self.new), ('start', tr('启动', 'Start'), lambda: self.lifecycle('start')),
                   ('stop', tr('停止', 'Stop'), lambda: self.lifecycle('stop')),
                   ('delete', tr('删除', 'Delete'), lambda: self.lifecycle('delete')),
                   ('terminal', tr('终端', 'Terminal'), lambda: self.open_selected('terminal')),
                   ('vscode', 'VS Code', lambda: self.open_selected('vscode')),
                   ('upload', tr('上传', 'Upload'), self.pick_upload), ('download', tr('下载', 'Download'), self.download),
                   ('refresh', '↻', lambda: self.store.refresh(self.store.org))]
        for key, title, fn in actions:
            b = self.buttons[key] = Gtk.Button(label=title)
            b.connect('clicked', lambda _, fn=fn: fn())
            toolbar.add(b)
        self.all = Gtk.ToggleButton(label=tr('全部', 'All'))
        self.all.set_active(bool(self.store.cfg.get('show_all')))
        self.all.connect('toggled', self.toggle_all)
        toolbar.add(self.all)
        self.search = Gtk.SearchEntry(placeholder_text=tr('搜索名称 / ID / 机型', 'Search name / ID / type'))
        self.search.set_text(self.query)
        self.search.connect('changed', self.search_changed)
        toolbar.pack_start(self.search, True, True, 0)
        pane = Gtk.Paned()
        outer.pack_start(pane, True, True, 0)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, border_width=4)
        pane.pack1(sidebar, False, False)
        pane.set_position(205)
        self.org_model = Gtk.ListStore(str, str)
        self.org_view = Gtk.TreeView(model=self.org_model)
        self.org_view.append_column(Gtk.TreeViewColumn(tr('组织', 'Organizations'), Gtk.CellRendererText(), text=1))
        self.org_view.get_selection().connect('changed', self.org_changed)
        self.org_view.connect('button-press-event', self.org_menu)
        sidebar.pack_start(dialogs.scroll(self.org_view), True, True, 0)
        foot = Gtk.Box(spacing=3)
        sidebar.add(foot)
        add = Gtk.Button(label=tr('+ 添加 Org', '+ Add Org'))
        add.connect('clicked', lambda *_: self.add_org())
        foot.add(add)
        lang = dialogs.combo([('system', tr('系统', 'System')), ('en', 'English'), ('zh', '中文')])
        lang.set_active_id(core.language)
        lang.connect('changed', self.change_language)
        foot.add(lang)
        self.model = Gtk.ListStore(str, str, str, str, str, str, str, float, int)
        self.table = Gtk.TreeView(model=self.model)
        columns = [(tr('名称', 'Name'), 0, 0), (tr('状态', 'Status'), 1, 8), ('GPU', 2, 2),
                   (tr('机型', 'Machine type'), 3, 3), ('$/hr', 4, 7), (tr('所有者', 'Owner'), 5, 5), ('ID', 6, 6)]
        for title, idx, sort_key in columns:
            c = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx)
            c.set_resizable(True)
            c.set_sort_column_id(sort_key)
            self.table.append_column(c)
        self.selection = self.table.get_selection()
        self.selection.set_mode(Gtk.SelectionMode.MULTIPLE)
        self.selection.connect('changed', lambda *_: self.sensitivity())
        self.table.connect('row-activated', lambda *_: self.open_selected('vscode'))
        self.table.connect('button-press-event', self.table_menu)
        self.table.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.table.drag_dest_add_uri_targets()
        self.table.connect('drag-data-received', self.drop)
        pane.pack2(dialogs.scroll(self.table), True, False)
        outer.add(self.transfer_box)
        self.status = dialogs.label('')
        self.status.set_selectable(True)
        outer.add(self.status)
        self.visible_orgs = self.visible_rows = None
        self.show_all()

    def change_language(self, widget):
        core.language = widget.get_active_id()
        self.store.cfg['language'] = core.language
        self.store.save()
        self.build()
        self.render()

    def toggle_all(self, widget):
        self.store.cfg['show_all'] = widget.get_active()
        self.store.save()
        self.render()

    def search_changed(self, entry):
        self.query = entry.get_text()
        self.render()

    def org_changed(self, sel):
        if self.rendering:
            return
        model, it = sel.get_selected()
        if it and self.store.org != model[it][0]:
            self.selection.unselect_all()
            self.store.select(model[it][0])

    def selected(self):
        model, paths = self.selection.get_selected_rows()
        ids = {model[p][6] for p in paths}
        return [i for i in self.store.rows.get(self.store.org, []) if i.id in ids]

    def render(self):
        s = self.store
        self.rendering = True
        try:
            selected = {i.id for i in self.selected()}
            orgs = [(org, sum(i.status == 'RUNNING' and i.access != 'other' for i in s.rows.get(org, []))) for org in s.orgs]
            if self.visible_orgs != (s.org, orgs):
                self.visible_orgs = (s.org, orgs)
                self.org_model.clear()
                for org, count in orgs:
                    it = self.org_model.append((org, f'{org}   {count}' if count else org))
                    if s.org == org:
                        self.org_view.get_selection().select_iter(it)
            rows = s.rows.get(s.org, [])
            q = self.query.casefold()
            values = []
            for i in sorted(rows, key=lambda i: (self.rank(i), i.name)):
                if i.access == 'other' and not self.all.get_active():
                    continue
                if not any(q in text.casefold() for text in (i.name, i.machine, i.gpu, i.id)):
                    continue
                pending = s.pending.get((i.org, i.id))
                status = (i.status + ' → ' + pending[0]) if pending else i.status
                values.append((i.name, status, i.gpu, i.machine, '—' if i.price is None else f'{i.price:.2f}',
                               access_text(i.access), i.id, i.price if i.price is not None else -1, self.rank(i)))
            if values != self.visible_rows:
                self.visible_rows = values
                self.model.clear()
                for data in values:
                    it = self.model.append(data)
                    if data[6] in selected:
                        self.selection.select_iter(it)
            cost = sum(i.price or 0 for i in rows if i.status == 'RUNNING' and i.access != 'other')
            summary = f'{s.org} · {len(self.model)} · ~${cost:.2f}/hr' if s.org else tr('请添加 Org', 'Add an org to get started')
            if s.org in s.last:
                updated = time.time() - (time.monotonic() - s.last[s.org])
                summary += ' · ' + tr('更新于 ', 'Updated ') + time.strftime('%H:%M:%S', time.localtime(updated))
            self.status.set_text('   |   '.join(filter(None, (summary, s.errors.get(s.org), s.message))))
        finally:
            self.rendering = False
        self.sensitivity()

    @staticmethod
    def rank(i):
        return {'RUNNING': 0, 'STOPPED': 2, 'FAILURE': 3}.get(i.status, 1)

    def sensitivity(self):
        if self.rendering:
            return
        rows = self.selected()
        free = [i for i in rows if (i.org, i.id) not in self.store.pending]
        one = rows[0] if len(rows) == 1 else None
        flags = dict(new=bool(self.store.org), refresh=bool(self.store.org),
                     start=any(i.status == 'STOPPED' for i in free), stop=any(i.status == 'RUNNING' for i in free),
                     delete=any(i.status not in ('DEPLOYING', 'DELETING') for i in free),
                     terminal=bool(one), vscode=bool(one), upload=bool(one and one.can_upload),
                     download=bool(one and one.status == 'RUNNING'))
        for key, button in self.buttons.items():
            button.set_sensitive(flags[key])

    def shortcut(self, _, event):
        if not event.state & Gdk.ModifierType.CONTROL_MASK:
            return False
        key = Gdk.keyval_name(event.keyval)
        action = {'n': 'new', 'r': 'refresh', 'BackSpace': 'delete'}.get(key)
        if key == 'f':
            self.search.grab_focus()
        elif action and self.buttons[action].get_sensitive():
            self.buttons[action].clicked()
        else:
            return False
        return True

    def add_org(self):
        key = dialogs.ask(self, tr('添加 Org', 'Add Org'), tr('Brev 组织 API key', 'Brev organization API key (bak-…)'),
                          tr('添加', 'Add'), secret=True)
        if key:
            self.store.add(key)

    @staticmethod
    def menu(event, items):
        m = Gtk.Menu()
        for title, fn, enabled in items:
            item = Gtk.MenuItem(label=title)
            item.connect('activate', lambda _, f=fn: f())
            item.set_sensitive(bool(enabled))
            m.append(item)
        m.show_all()
        m.popup_at_pointer(event)
        return True

    def org_menu(self, tree, event):
        hit = tree.get_path_at_pos(int(event.x), int(event.y))
        if event.button != 3 or not hit:
            return False
        org = self.org_model[hit[0]][0]
        s = self.store
        def remove():
            if dialogs.ask(self, tr('移除 Org：', 'Remove org: ') + org,
                           tr('只移除本应用中的 key，不影响 Brev。', 'Only removes the key from this app; nothing on Brev changes.'),
                           tr('移除', 'Remove')):
                s.remove(org)
        def activate():
            if s.offline:
                return s.pretend()
            s.submit(lambda: output('brev', 'set', org), lambda _: s.note('brev: ' + org), s.note)
        def move(delta):
            idx = list(s.orgs).index(org)
            orgs = s.cfg['orgs']
            orgs.insert(idx + delta, orgs.pop(idx))
            s.save()
            self.render()
        idx = list(s.orgs).index(org)
        return self.menu(event, [(tr('刷新', 'Refresh'), lambda: s.refresh(org), True),
                                 (tr('设为 CLI 当前 org', 'Set as brev CLI Active Org'), activate, True),
                                 (tr('上移', 'Move up'), lambda: move(-1), idx > 0),
                                 (tr('下移', 'Move down'), lambda: move(1), idx < len(s.orgs) - 1),
                                 (tr('移除…', 'Remove…'), remove, True)])

    def table_menu(self, tree, event):
        hit = tree.get_path_at_pos(int(event.x), int(event.y))
        if event.button != 3 or not hit:
            return False
        if not self.selection.path_is_selected(hit[0]):
            self.selection.unselect_all()
            self.selection.select_path(hit[0])
        items = [(b.get_label(), b.clicked, b.get_sensitive()) for k, b in self.buttons.items() if k not in ('new', 'refresh')]
        rows = self.selected()
        if len(rows) == 1:
            i = rows[0]
            def copy(text):
                Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
            def copy_ssh():
                if self.store.offline:
                    return self.store.pretend()
                self.store.submit(lambda: self.store.ssh.upsert(i), lambda alias: copy('ssh ' + alias), self.store.note)
            items.extend([(tr('复制实例 ID', 'Copy Instance ID'), lambda: copy(i.id), True),
                          (tr('复制 SSH 命令', 'Copy SSH Command'), copy_ssh, True),
                          ('brev CLI · Terminal', lambda: self.launch(i, 'terminal', True), True),
                          ('brev CLI · VS Code', lambda: self.launch(i, 'vscode', True), True)])
        return self.menu(event, items)

    def new(self):
        org = self.store.org
        def choose(machines):
            if self.store.org != org:
                return
            self.store.note('')
            choice = dialogs.new_instance(self, org, machines)
            if choice and org in self.store.orgs:
                name, machine, disk, after = choice
                self.store.create(org, name, machine, disk, (lambda i: self.launch(i, after)) if after else None)
        self.store.note(tr('读取机型…', 'Loading machine types…'))
        self.store.machines(org, choose)

    def confirm(self, action, rows, after=''):
        names = ', '.join(i.name for i in rows)
        details = [f'{i.name} · {i.gpu if i.gpu != "—" else i.machine} · {access_text(i.access)}' +
                   (f' · ${i.price:.2f}/hr' if i.price is not None else '') for i in rows]
        if action == 'delete':
            details.append(tr('永久删除实例及其磁盘，文件不可恢复。', 'The instance and disk are permanently deleted. Files cannot be recovered.'))
        elif action == 'stop':
            details.append(tr('磁盘会保留，但进程和内存状态会丢失。', 'The disk is kept, but running processes and in-memory state are lost.'))
            if any((i.org, i.id) in self.jobs.values() for i in rows):
                details.append(tr('正在传输的文件会中断。', 'Active transfers will be interrupted.'))
        if any(i.access == 'other' or (action == 'delete' and i.access == 'shared') for i in rows):
            details.append(tr('⚠ 其中有别人创建的实例。', '⚠ Some were created by someone else.'))
        if after:
            details.append(after)
        button = {'start': tr('启动', 'Start'), 'stop': tr('停止', 'Stop'), 'delete': tr('删除', 'Delete')}[action]
        phrase = (rows[0].name if len(rows) == 1 else f'delete {len(rows)}') if action == 'delete' else None
        return dialogs.ask(self, f'{button}: {names}?', '\n'.join(details), button, phrase=phrase)

    def lifecycle(self, action):
        rows = [i for i in self.selected() if (i.org, i.id) not in self.store.pending and
                (i.status == {'start': 'STOPPED', 'stop': 'RUNNING'}.get(action) or
                 (action == 'delete' and i.status not in ('DEPLOYING', 'DELETING')))]
        if rows and self.confirm(action, rows):
            self.store.lifecycle(action, rows)

    def launch(self, i, kind, cli=False):
        if self.store.offline:
            return self.store.pretend()
        self.store.submit(lambda: self.launcher.open(i, kind, cli), lambda _: self.store.note(i.name + ' · ' + kind), self.store.note)

    def open_selected(self, kind):
        rows = self.selected()
        if len(rows) != 1:
            return
        i = rows[0]
        if i.status == 'FAILURE':
            return self.store.note(i.message or i.status)
        if i.status != 'STOPPED' or self.confirm('start', [i], tr('SSH 就绪后打开：', 'Open when SSH is ready: ') + kind):
            self.store.when_ready(i, lambda ready: self.launch(ready, kind))

    def pick_upload(self):
        rows = self.selected()
        if len(rows) == 1:
            self.upload(rows[0], dialogs.local_files(self, tr('上传文件或文件夹', 'Upload files or folders')))

    def drop(self, tree, context, x, y, data, info, timestamp):
        hit = tree.get_path_at_pos(x, y)
        paths = [Gio.File.new_for_uri(u).get_path() for u in data.get_uris()]
        paths = [p for p in paths if p]
        i = next((i for i in self.store.rows.get(self.store.org, []) if hit and i.id == self.model[hit[0]][6]), None)
        accepted = bool(i and i.can_upload and paths)
        Gtk.drag_finish(context, accepted, False, timestamp)
        if accepted:
            self.upload(i, paths)

    def upload(self, i, paths):
        if not paths or not i.can_upload:
            return
        if i.status != 'STOPPED' or self.confirm('start', [i], tr('SSH 就绪后上传：', 'Upload when SSH is ready: ') + ', '.join(map(os.path.basename, paths))):
            self.store.when_ready(i, lambda ready: self.transfer(ready, paths, None, any(map(os.path.islink, paths))))

    def download(self):
        rows = self.selected()
        if len(rows) != 1:
            return
        i = rows[0]
        def fetch(path, cb, fail):
            if self.store.offline:
                cb(demo_listing(path))
            elif i.direct:
                self.store.submit(lambda: list_remote(self.store.ssh.upsert(i), path), cb, fail)
            else:
                fail(tr('没有 SSH 访问权限', 'No authorized SSH endpoint'))
        files = dialogs.download(self, i, fetch)
        if files:
            folder = dialogs.local_files(self, tr('保存到文件夹', 'Save to folder'), destination=True)
            if folder:
                self.transfer(i, [p for p, _ in files], folder[0], any(link for _, link in files))

    def transfer(self, i, paths, destination, links):
        s = self.store
        if s.offline:
            return s.pretend()
        if not i.direct:
            return s.note(tr('没有 SSH 访问权限：', 'No authorized SSH endpoint: ') + i.name)
        job = Transfer('', paths, destination, links)
        self.jobs[job] = (i.org, i.id)
        row, bar = Gtk.Box(spacing=6), Gtk.ProgressBar(show_text=True)
        row.add(dialogs.label(f'{i.name} · {os.path.basename(paths[0])}'))
        row.pack_start(bar, True, True, 0)
        cancel = Gtk.Button(label='×')
        row.add(cancel)
        self.transfer_box.add(row)
        row.show_all()
        bar.set_text(tr('正在检查…', 'Checking…'))
        def remove():
            self.jobs.pop(job, None)
            row.destroy()
        def stop(*_):
            job.cancel()
            remove()
        cancel.connect('clicked', stop)
        def failed(e):
            if job not in self.jobs:
                return
            bar.set_text(str(e))
            retry = Gtk.Button(label=tr('重试', 'Retry'))
            def again(*_):
                inst = next((r for r in s.rows.get(i.org, []) if r.id == i.id and r.status == 'RUNNING'), None)
                if inst:
                    remove()
                    self.transfer(inst, paths, destination, links)
                else:
                    s.note(tr('实例未运行', 'Instance is not running'))
            retry.connect('clicked', again)
            row.add(retry)
            row.show_all()
            s.note(e)
        def progress(percent, rate, eta):
            def change():
                if job in self.jobs:
                    bar.set_fraction(min(percent, 100) / 100)
                    bar.set_text(f'{percent}% · {rate} · {eta}')
            GLib.idle_add(change)
        def preview():
            job.alias = s.ssh.upsert(i)
            return job.preview()
        def completed(_):
            if job in self.jobs:
                remove()
                s.note(tr('传输完成：', 'Transfer complete: ') + i.name)
        def prepared(conflicts):
            if job not in self.jobs:
                return
            skip = False
            if conflicts:
                d, box, _ = dialogs.sheet(self, tr('目标文件已存在', 'Destination files already exist'), tr('替换', 'Replace'))
                box.add(dialogs.label('\n'.join(conflicts[:12]) + (f'\n… ({len(conflicts)})' if len(conflicts) > 12 else '')))
                d.add_button(tr('跳过', 'Skip'), 1)
                d.show_all()
                response = d.run()
                d.destroy()
                if response not in (dialogs.OK, 1):
                    return stop()
                skip = response == 1
            bar.set_text(tr('传输中…', 'Transferring…'))
            s.submit(lambda: job.copy(skip, progress), completed, failed)
        s.submit(preview, prepared, failed)
