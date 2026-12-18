import base64
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .brev_core import CONFIG, load_json


def cli_open(encoded_org, iid, kind):
    """Private entry point for the new Windows Terminal tab, not the GUI process."""
    org = base64.urlsafe_b64decode(encoded_org).decode()
    keys = {r['name']: r['api_key'] for r in load_json(CONFIG / 'config.json', {'orgs': []})['orgs']}
    brev = shutil.which('brev') or str(Path.home() / '.local/bin/brev')
    args = ['open', iid, 'code'] if kind == 'vscode' else ['shell', iid]
    os.execve(brev, [brev, *args], {**os.environ, 'BREV_API_KEY': keys[org]})


def main():
    offline = 'BREV_CONSOLE_DEMO' in os.environ
    if not offline and len(sys.argv) == 5 and sys.argv[1] == '--cli-open':
        cli_open(*sys.argv[2:])
    if len(sys.argv) != 1:
        raise SystemExit('Usage: ./run-wsl.sh')
    if offline:
        os.environ['GSETTINGS_BACKEND'] = 'memory'
    try:
        import gi
        gi.require_version('Gtk', '3.0')
        from gi.repository import GLib, Gtk
    except (ImportError, ValueError) as e:
        raise SystemExit('Install GTK bindings: sudo apt install python3-gi gir1.2-gtk-3.0') from e
    if not Gtk.init_check()[0]:
        raise SystemExit('No graphical display. Run ./run-wsl.sh in a WSL2 Ubuntu shell with WSLg.')
    from .ssh import SSHEntries
    from .store import Store
    from .views import Window

    pool = ThreadPoolExecutor(max_workers=12, thread_name_prefix='brev-console')
    def submit(fn, success, failure):
        def done(future):
            try:
                callback, value = success, future.result()
            except Exception as e:
                callback, value = failure, e
            def deliver():
                try:
                    callback(value)
                except Exception as e:
                    store.note(e)
                return False
            GLib.idle_add(deliver)
        pool.submit(fn).add_done_callback(done)
    store = Store(submit, SSHEntries(), offline=offline)
    if offline and os.getenv('BREV_CONSOLE_APPEARANCE') in ('light', 'dark'):
        Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', os.environ['BREV_CONSOLE_APPEARANCE'] == 'dark')
    window = Window(store)
    if offline:
        GLib.idle_add(window.demo_sheet, os.getenv('BREV_CONSOLE_DEMO_SHEET'))
    window.show_all()
    try:
        Gtk.main()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


if __name__ == '__main__':
    main()
