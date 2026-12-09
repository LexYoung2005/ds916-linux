#!/usr/bin/env python3
"""Small native control window for the headless DS916 display service."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GdkPixbuf, Gio, GLib

ROOT = Path(__file__).resolve().parent
CACHE = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'ds916-linux'


class Control(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='io.local.DS916Monitor')
        self.window = None
        self.preview_stamp = None

    def do_activate(self):
        if self.window is None:
            self.window = Gtk.ApplicationWindow(application=self, title='DS916 副屏 · Linux')
            self.window.set_default_size(1000, 400)
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=20)
            self.window.add(body)
            title = Gtk.Label(xalign=0)
            title.set_markup('<span size="x-large" weight="bold">DS916 · DS916 双显卡监控</span>')
            body.pack_start(title, False, False, 0)
            self.status = Gtk.Label(xalign=0)
            body.pack_start(self.status, False, False, 0)
            self.image = Gtk.Image()
            body.pack_start(self.image, True, True, 0)
            buttons = Gtk.Box(spacing=10)
            for text, action in [('主题编辑器', self.open_editor), ('开始监控', lambda: self.service('start')), ('停止监控', lambda: self.service('stop')),
                                 ('授权 CPU 功耗读取', self.authorize)]:
                button = Gtk.Button(label=text)
                button.connect('clicked', lambda _, callback=action: callback())
                buttons.pack_start(button, False, False, 0)
            body.pack_start(buttons, False, False, 0)
            self.note = Gtk.Label(label='关闭此窗口不会停止副屏；后台服务会在登录后自动启动。', xalign=0)
            body.pack_start(self.note, False, False, 0)
            GLib.timeout_add(166, self.refresh)
            self.refresh()
        self.window.show_all()
        self.window.present()

    def refresh(self):
        if not self.window:
            return False
        try:
            data = json.loads((CACHE / 'status.json').read_text())
            connected = data.get('connected') and 0 <= time.time() - data['timestamp'] < 12
            self.status.set_text(f'● 已连接 {data.get("port", "DS916")} · 已发送 {data.get("frames_sent", 0)} 帧' if connected else '● 监控已停止或屏幕暂未连接')
            if data.get('telemetry', {}).get('cpu_power_note'):
                self.note.set_text('CPU 封装功耗需要一次读取授权；其他数据与副屏显示不受影响。')
            else:
                self.note.set_text('关闭此窗口不会停止副屏；后台服务会在登录后自动启动。')
            preview = Path(os.environ.get('XDG_RUNTIME_DIR', CACHE)) / 'ds916-live-preview.jpg'
            if not preview.exists():
                preview = CACHE / 'last-landscape-frame.jpg'
            stamp = preview.stat().st_mtime_ns if preview.exists() else None
            if stamp is not None and stamp != self.preview_stamp:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(preview), 960, 231, True)
                self.image.set_from_pixbuf(pixbuf)
                self.preview_stamp = stamp
        except (OSError, ValueError, KeyError, GLib.Error):
            self.status.set_text('等待副屏服务启动…')
        return True

    def service(self, action):
        def run():
            subprocess.run(['systemctl', '--user', action, 'ds916-monitor.service'], timeout=12, check=False)
            GLib.idle_add(self.refresh)
        threading.Thread(target=run, daemon=True).start()

    def authorize(self):
        subprocess.Popen(['gnome-terminal', '--title=DS916 · CPU 功耗读取授权', '--',
                          '/bin/bash', str(ROOT / 'authorize_cpu_power.sh'), str(os.getuid())])

    def open_editor(self):
        def run():
            subprocess.run(['systemctl', '--user', 'start', 'ds916-editor.service'], timeout=8, check=True)
            def open_browser():
                Gio.AppInfo.launch_default_for_uri('http://127.0.0.1:9166', None)
                return False
            GLib.idle_add(open_browser)
        threading.Thread(target=run, daemon=True).start()


if __name__ == '__main__':
    GLib.set_application_name('DS916 副屏')
    raise SystemExit(Control().run())
