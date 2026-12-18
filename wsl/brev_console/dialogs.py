"""GTK counterparts of the desktop sheets. Dialogs return choices, not API calls."""
import posixpath

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

from .brev_core import tr, valid_name

OK = Gtk.ResponseType.OK
CANCEL = Gtk.ResponseType.CANCEL


def label(text):
    w = Gtk.Label(label=text, xalign=0)
    w.set_line_wrap(True)
    return w


def sheet(parent, title, accept):
    d = Gtk.Dialog(title=title, transient_for=parent, modal=True, destroy_with_parent=True)
    d.add_button(tr('取消', 'Cancel'), CANCEL)
    button = d.add_button(accept, OK)
    box = d.get_content_area()
    box.set_spacing(8)
    box.set_border_width(12)
    return d, box, button


def ask(parent, title, text, accept, *, phrase=None, secret=False):
    d, box, button = sheet(parent, title, accept)
    box.add(label(text))
    entry = None
    if phrase is not None or secret:
        entry = Gtk.Entry(visibility=not secret, width_chars=44, activates_default=True)
        if phrase is not None:
            box.add(label(tr('输入以确认：', 'Type to confirm: ') + phrase))
        entry.connect('changed', lambda e: button.set_sensitive(
            e.get_text() == phrase if phrase is not None else e.get_text().strip().startswith('bak-')))
        button.set_sensitive(False)
        box.add(entry)
        d.set_default_response(OK)
    d.show_all()
    accepted = d.run() == OK
    result = entry.get_text().strip() if accepted and secret else accepted
    d.destroy()
    return result


def combo(items):
    w = Gtk.ComboBoxText()
    for key, text in items:
        w.append(key, text)
    w.set_active(0)
    return w


def scroll(widget, height=None):
    w = Gtk.ScrolledWindow()
    w.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    w.add(widget)
    if height:
        w.set_min_content_height(height)
    return w


def new_instance(parent, org, machines):
    d, box, create = sheet(parent, tr('新建实例', 'New Instance') + ' · ' + org, tr('创建', 'Create'))
    d.set_default_size(740, 480)
    name = Gtk.Entry(placeholder_text=tr('实例名', 'Instance name'))
    search = Gtk.SearchEntry(placeholder_text=tr('搜索机型', 'Search machine types'))
    kind = combo([('gpu', 'GPU'), ('cpu', 'CPU')])
    gpu = combo([('all', tr('全部 GPU', 'All GPUs'))] + [(g, g) for g in sorted({m.gpu for m in machines if m.gpu})])
    bar = Gtk.Box(spacing=6)
    for w in (kind, gpu, search):
        bar.add(w)
    box.add(name)
    box.add(bar)
    model = Gtk.ListStore(int, str, str, str, int, str, str, float)
    table = Gtk.TreeView(model=model)
    for col, title in enumerate([tr('机型', 'Machine type'), 'GPU', 'VRAM', 'vCPU', 'RAM', tr('提供商', 'Provider'), '$/hr'], 1):
        c = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=col)
        c.set_sort_column_id(col)
        table.append_column(c)
    model.set_sort_column_id(7, Gtk.SortType.ASCENDING)
    box.pack_start(scroll(table, 180), True, True, 0)
    options = Gtk.Box(spacing=6)
    disk = Gtk.SpinButton.new_with_range(20, 16000, 20)
    disk.set_value(120)
    after = combo([('', tr('什么都不做', 'Do nothing')), ('vscode', 'VS Code'), ('terminal', tr('终端', 'Terminal'))])
    for w in (label(tr('磁盘 (GiB)', 'Disk (GiB)')), disk, label(tr('就绪后', 'When ready')), after):
        options.add(w)
    box.add(options)
    info = label('')
    box.add(info)

    def chosen():
        _, it = table.get_selection().get_selected()
        return machines[model[it][0]] if it else None

    def update(*_):
        m = chosen()
        disk.set_sensitive(not m or not m.disk)
        create.set_sensitive(bool(m and valid_name(name.get_text().strip())))
        create.set_label(tr('创建', 'Create') + (f' · ${m.hourly(disk.get_value_as_int()):.2f}/hr' if m else ''))
        if not m:
            info.set_text(tr('选择机型', 'Pick a machine type'))
            return
        text = ' · '.join(filter(None, [m.deploy, m.disk + tr('（自带）', ' included') if m.disk else '']))
        if not m.stoppable:
            text += '\n⚠ ' + tr('这个机型不能停止，在删除之前会一直计费。', "This type can't be stopped: it bills until deleted.")
        info.set_text(text.strip())

    def filter_rows(*_):
        model.clear()
        is_gpu = kind.get_active_id() == 'gpu'
        gpu.set_sensitive(is_gpu)
        for n, m in enumerate(machines):
            if (bool(m.gpu) != is_gpu or (is_gpu and gpu.get_active_id() not in ('all', m.gpu))
                    or search.get_text().lower() not in f'{m.type} {m.provider} {m.gpu}'.lower()):
                continue
            model.append((n, m.type, f'{m.count}× {m.gpu}' if m.gpu else 'CPU', m.vram,
                          m.vcpu, m.memory, m.provider, m.price))
        update()
    for w, sig in ((search, 'changed'), (kind, 'changed'), (gpu, 'changed')):
        w.connect(sig, filter_rows)
    name.connect('changed', update)
    disk.connect('value-changed', update)
    table.get_selection().connect('changed', update)
    filter_rows()
    d.show_all()
    result = (name.get_text().strip(), chosen(), disk.get_value_as_int(), after.get_active_id()) if d.run() == OK else None
    d.destroy()
    return result


def local_files(parent, title, *, destination=False):
    d = Gtk.FileChooserDialog(title=title, transient_for=parent, modal=True,
                              action=Gtk.FileChooserAction.SELECT_FOLDER if destination else Gtk.FileChooserAction.OPEN)
    d.set_select_multiple(not destination)
    d.add_button(tr('取消', 'Cancel'), CANCEL)
    if not destination:
        # Gtk's OPEN mode navigates directories rather than returning them.
        d.add_button(tr('选择文件夹…', 'Choose folders…'), 1)
    d.add_button(tr('选择', 'Select'), OK)
    reply = d.run()
    if reply == 1:
        d.set_action(Gtk.FileChooserAction.SELECT_FOLDER)
        d.get_widget_for_response(1).hide()
        reply = d.run()
    paths = d.get_filenames() if reply == OK else []
    d.destroy()
    return paths


def download(parent, inst, fetch):
    d, box, choose = sheet(parent, tr('下载文件', 'Download Files') + ' · ' + inst.name, tr('下载到…', 'Download to…'))
    d.set_default_size(590, 420)
    bar, path = Gtk.Box(spacing=5), Gtk.Entry(text='~')
    up, go = Gtk.Button(label='↑'), Gtk.Button(label=tr('前往', 'Go'))
    for w in (up, path, go):
        bar.pack_start(w, w is path, w is path, 0)
    box.add(bar)
    model = Gtk.ListStore(str, bool, bool, str)
    view = Gtk.TreeView(model=model)
    for title, col in ((tr('名称', 'Name'), 0), (tr('大小', 'Size'), 3)):
        view.append_column(Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=col))
    selection = view.get_selection()
    selection.set_mode(Gtk.SelectionMode.MULTIPLE)
    selection.connect('changed', lambda s: choose.set_sensitive(s.count_selected_rows() > 0))
    box.pack_start(scroll(view), True, True, 0)
    status = label('')
    box.add(status)
    folder, generation = '~', 0

    def navigate(target):
        nonlocal generation
        generation += 1
        epoch = generation
        model.clear()
        choose.set_sensitive(False)
        status.set_text(tr('加载中…', 'Loading…'))
        def loaded(data):
            nonlocal folder
            if epoch != generation:
                return
            folder, selected, files = data
            path.set_text(folder)
            status.set_text('')
            for f in files:
                it = model.append((f.name, f.directory, f.link, tr('文件夹', 'Folder') if f.directory else str(f.size)))
                if f.name == selected:
                    selection.select_iter(it)
        fetch(target, loaded, lambda e: epoch == generation and status.set_text(str(e)))

    def enter(_, p, col):
        name, is_dir, _, _ = model[p][:]
        if is_dir:
            navigate(posixpath.join(folder, name))
    view.connect('row-activated', enter)
    path.connect('activate', lambda *_: navigate(path.get_text()))
    go.connect('clicked', lambda *_: navigate(path.get_text()))
    up.connect('clicked', lambda *_: navigate(posixpath.dirname(folder) or '/'))
    navigate('~')
    d.show_all()
    selected = []
    if d.run() == OK:
        selected = [(posixpath.join(folder, model[p][0]), model[p][2]) for p in selection.get_selected_rows()[1]]
    generation += 1  # ignore any worker still listing a closed dialog
    d.destroy()
    return selected
