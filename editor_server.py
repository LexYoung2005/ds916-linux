#!/usr/bin/env python3
"""Loopback-only adapter for the existing Theme Builder; no serial-device access."""
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import os
from pathlib import Path
import secrets
import threading
import time

from theme_engine import ACTIVE, DRAFT, BACKUP, DATA, MAX_BODY, ThemeRenderer, atomic_json, flat_sensors, sensor_catalog
from default_theme import editable_ds916

ROOT = Path(__file__).resolve().parent
CACHE = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'ds916-linux'
PORT = 9166
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.Lock()
PREVIEWS = {}


def preview_frames(renderer):
    """Keep one renderer alive so animations and graph history advance."""
    while True:
        started = time.monotonic()
        output = io.BytesIO()
        renderer.render(flat_sensors(current_status()[0])).save(output, format='JPEG', quality=88)
        frame = output.getvalue()
        yield (b'--ds916frame\r\nContent-Type: image/jpeg\r\nContent-Length: ' +
               str(len(frame)).encode() + b'\r\n\r\n' + frame + b'\r\n')
        time.sleep(max(0, 1/6 - (time.monotonic()-started)))


def current_status():
    try:
        state = json.loads((CACHE / 'status.json').read_text())
        if not state.get('connected') or not 0 <= time.time()-state['timestamp'] <= 12:
            return {}, state
        return state.get('telemetry', {}), state
    except (OSError, ValueError, KeyError):
        return {}, {}


def load_draft():
    for path in (DRAFT, ACTIVE):
        if path.exists():
            return json.loads(path.read_text())
    telemetry, _ = current_status()
    return editable_ds916(telemetry)


class Handler(BaseHTTPRequestHandler):
    server_version = 'DS916Editor/1.0'

    def log_message(self, format, *args):
        if len(args) > 1 and str(args[1]) != '200':
            logging.info(format, *args)

    def allowed_host(self):
        return self.headers.get('Host') in (f'127.0.0.1:{PORT}', f'localhost:{PORT}')

    def send(self, body, content_type='application/json', status=200):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed_host():
            return self.send({'error': 'Localhost access only'}, status=403)
        path = self.path.split('?', 1)[0]
        if path.startswith('/api/preview-stream/'):
            with LOCK:
                session = PREVIEWS.pop(path.rsplit('/', 1)[1], None)
            if not session or time.monotonic()-session[0] > 60:
                return self.send({'error': '预览已过期，请重新打开'}, status=404)
            self.send_response(200)
            self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=ds916frame')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            try:
                for packet in preview_frames(session[1]):
                    self.wfile.write(packet)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        try:
            if path == '/':
                return self.send((ROOT / 'theme_builder.html').read_bytes(), 'text/html; charset=utf-8')
            if path == '/linux_editor.js':
                return self.send((ROOT / 'linux_editor.js').read_bytes(), 'application/javascript; charset=utf-8')
            if path == '/api/state':
                telemetry, status = current_status()
                return self.send(dict(token=TOKEN, values=flat_sensors(telemetry), catalog=sensor_catalog(),
                                      connected=bool(telemetry), active_name=status.get('theme_name', '原始 DS916 布局')))
            if path == '/api/draft':
                return self.send(load_draft())
            if path == '/api/default':
                return self.send(editable_ds916(current_status()[0]))
            if path == '/api/export':
                return self.send(load_draft())
            return self.send({'error': 'Not found'}, status=404)
        except (OSError, ValueError) as error:
            return self.send({'error': str(error)}, status=400)

    def do_POST(self):
        origin = self.headers.get('Origin')
        expected = f'http://{self.headers.get("Host")}'
        if not self.allowed_host() or origin != expected or not secrets.compare_digest(self.headers.get('X-DS916-Token', ''), TOKEN):
            return self.send({'error': 'Invalid local editor session'}, status=403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_BODY:
                return self.send({'error': '主题文件超过 24MB 或为空'}, status=413)
            request = json.loads(self.rfile.read(size))
            path = self.path
            with LOCK:
                if path == '/api/restore':
                    if ACTIVE.exists():
                        atomic_json(BACKUP, json.loads(ACTIVE.read_text()))
                        ACTIVE.unlink()
                    return self.send({'ok': True, 'name': '原始 DS916 布局'})
                if path == '/api/undo-apply':
                    if not BACKUP.exists():
                        return self.send({'error': '没有可恢复的上一个主题'}, status=400)
                    theme = json.loads(BACKUP.read_text())
                    ThemeRenderer(theme).render(flat_sensors(current_status()[0]))
                    atomic_json(ACTIVE, theme)
                    atomic_json(DRAFT, theme)
                    return self.send({'ok': True, 'name': theme.get('name', '上一主题')})
                theme = request['theme']
                renderer = ThemeRenderer(theme)
                image = renderer.render(flat_sensors(current_status()[0]))
                if path == '/api/preview-session':
                    now = time.monotonic()
                    for key, (created, _) in list(PREVIEWS.items()):
                        if now-created > 60:
                            del PREVIEWS[key]
                    if len(PREVIEWS) >= 4:
                        return self.send({'error': '请关闭其他预览后重试'}, status=429)
                    session_id = secrets.token_urlsafe(24)
                    PREVIEWS[session_id] = (now, renderer)
                    return self.send({'url': '/api/preview-stream/' + session_id})
                if path == '/api/preview':
                    output = io.BytesIO();image.save(output, format='PNG')
                    return self.send(output.getvalue(), 'image/png')
                if path not in ('/api/draft', '/api/apply'):
                    return self.send({'error': 'Not found'}, status=404)
                atomic_json(DRAFT, theme)
                if path == '/api/apply':
                    if ACTIVE.exists():
                        atomic_json(BACKUP, json.loads(ACTIVE.read_text()))
                    atomic_json(ACTIVE, theme)
                return self.send({'ok': True, 'name': theme.get('name', '自定义主题')})
        except (OSError, ValueError, KeyError, TypeError) as error:
            return self.send({'error': str(error)}, status=400)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    print(f'DS916 Theme Builder: http://127.0.0.1:{PORT}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
