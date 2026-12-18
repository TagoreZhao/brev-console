"""Offline UI smoke; runs on WSLg or Xvfb and skips when no display is available."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import GLib, Gtk

from brev_console import dialogs
from brev_console.store import Store
from brev_console.views import Window


@unittest.skipUnless(Gtk.init_check()[0], 'needs a GTK display')
class GtkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.s = Store(Mock(side_effect=AssertionError), Mock(), offline=True, root=self.root)
        self.w = Window(self.s)
        self.addCleanup(self.w.destroy)

    def test_demo_table_and_language(self):
        self.assertEqual(len(self.w.model), 6)
        self.w.all.set_active(True)
        self.assertEqual(len(self.w.model), 7)
        self.w.search.set_text('sandbox')
        self.assertEqual(len(self.w.model), 1)
        self.w.selection.select_path(Gtk.TreePath.new_first())
        self.assertTrue(self.w.buttons['stop'].get_sensitive())
        self.assertFalse(self.w.buttons['start'].get_sensitive())
        self.w.change_language(Mock(get_active_id=lambda: 'zh'))
        self.assertEqual(self.w.buttons['stop'].get_label(), '停止')
        self.assertFalse(list(self.root.iterdir()))

    def test_demo_dialogs(self):
        for action in ('new', 'download', 'delete'):
            self.w.selection.select_path(Gtk.TreePath.new_first())
            seen = []
            def close():
                for d in Gtk.Window.list_toplevels():
                    if isinstance(d, Gtk.Dialog) and d.get_visible():
                        seen.append(d.get_title())
                        if action == 'delete':
                            self.assertFalse(d.get_widget_for_response(dialogs.OK).get_sensitive())
                        d.response(dialogs.CANCEL)
                        return False
                return False
            GLib.idle_add(close)
            self.w.buttons[action].clicked()
            self.assertTrue(seen, action)
        self.assertFalse(list(self.root.iterdir()))
