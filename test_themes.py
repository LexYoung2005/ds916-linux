"""Theme format, runtime fallback and local editor transaction checks."""
import io
import datetime
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

from PIL import Image, ImageChops
import editor_server
import theme_engine
from theme_engine import ActiveTheme, ThemeRenderer, flat_sensors
from default_theme import editable_ds916
from linux_sensors import cpu_frequency


def simple_theme():
    return dict(name='Test theme', width=1920, height=462, background='#123456', elements=[])


class ThemeTests(unittest.TestCase):
    def test_clock_seconds_change_without_moving_first_digits(self):
        theme = simple_theme()
        theme['elements'] = [dict(id='el_1', type='clock', x=20, y=20, w=300, h=60,
                                 clockFormat='24h', clockSeconds=True, fontSize=40,
                                 fontFamily='DejaVu Sans', color='#ffffff')]
        renderer = ThemeRenderer(theme)
        stamp = datetime.datetime(2026, 12, 9, 12, 34, 10).timestamp()
        first, second = renderer.render({}, stamp), renderer.render({}, stamp+1)
        self.assertEqual(first.crop((0, 0, 170, 100)).tobytes(), second.crop((0, 0, 170, 100)).tobytes())
        self.assertIsNotNone(ImageChops.difference(first, second).getbbox())

    def test_editable_ds916_renders_all_existing_layers(self):
        theme = editable_ds916({})
        self.assertEqual(len(theme['elements']), 53)
        self.assertEqual(ThemeRenderer(theme).render({}).size, (1920, 462))

    def test_dual_gpu_units_and_unavailable_values(self):
        values = flat_sensors(dict(cpu_frequency=5300, gpus=[
            dict(index=0, power=80, used=8192, total=16384, fan=None),
            dict(index=1, power=160, used=4096, total=16384, fan=30)]))
        self.assertEqual(values['CPU_FREQ'], 5300)
        self.assertEqual(values['GPU0_POWER'], 80)
        self.assertEqual(values['GPU1_POWER'], 160)
        self.assertEqual(values['GPU0_VRAM_USED'], 8)
        self.assertEqual(values['GPU1_VRAM_USAGE'], 25)
        self.assertIsNone(values['GPU0_FAN'])

    def test_frequency_reads_kernel_khz_as_mhz(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, khz in enumerate([5000000, 5400000]):
                path = root / f'cpu{index}/cpufreq/scaling_cur_freq'
                path.parent.mkdir(parents=True);path.write_text(str(khz))
            self.assertEqual(cpu_frequency(root), 5200)

    def test_bad_canvas_ids_parameters_and_external_assets_rejected(self):
        valid = dict(id='el_1', type='static', w=100, h=30)
        variants = [dict(width=800), dict(backgroundImage='file:///etc/passwd'),
                    dict(elements=[dict(valid, id='bad')]),
                    dict(elements=[dict(valid, fontSize=float('nan'))]),
                    dict(elements=[valid, valid]),
                    dict(elements=[dict(valid, type='image', data='https://example.com/image.png')])]
        for changes in variants:
            theme = simple_theme();theme.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ThemeRenderer(theme)

    def test_invalid_edit_keeps_last_picture_and_restore_uses_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            active = Path(directory) / 'active.json'
            with patch.object(theme_engine, 'ACTIVE', active):
                theme_engine.atomic_json(active, simple_theme())
                runtime = ActiveTheme()
                fallback = lambda: Image.new('RGB', (462, 1920), 'red')
                first = runtime.render({}, fallback)
                self.assertEqual(first.size, (462, 1920))
                self.assertEqual(first.getpixel((0, 0)), (18, 52, 86))
                active.write_text('{invalid');runtime.last_check = 0
                self.assertEqual(runtime.render({}, fallback).getpixel((0, 0)), (18, 52, 86))
                active.unlink();runtime.last_check = 0
                self.assertEqual(runtime.render({}, fallback).getpixel((0, 0)), (255, 0, 0))


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.paths = {name:root/f'{name}.json' for name in ('ACTIVE', 'DRAFT', 'BACKUP')}
        self.patches = [patch.object(editor_server, name, path) for name, path in self.paths.items()]
        self.patches.append(patch.object(editor_server, 'current_status', return_value=({}, {})))
        for p in self.patches:p.start()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), editor_server.Handler)
        self.portpatch = patch.object(editor_server, 'PORT', self.server.server_port);self.portpatch.start()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True);self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
        self.portpatch.stop()
        for p in self.patches:p.stop()
        self.temp.cleanup()

    def post(self, endpoint, theme=None, headers=None):
        auth = {'Origin':self.base, 'Content-Type':'application/json', 'X-DS916-Token':editor_server.TOKEN}
        if headers:auth.update(headers)
        request = Request(self.base+endpoint, data=json.dumps({'theme':theme} if theme else {}).encode(), headers=auth)
        return urlopen(request, timeout=5)

    def test_preview_save_apply_reject_restore_transaction(self):
        theme = simple_theme()
        with self.post('/api/preview', theme) as response:
            self.assertEqual(Image.open(io.BytesIO(response.read())).size, (1920, 462))
        self.assertFalse(self.paths['ACTIVE'].exists())
        self.post('/api/draft', theme).close()
        self.assertTrue(self.paths['DRAFT'].exists())
        self.assertFalse(self.paths['ACTIVE'].exists())
        self.post('/api/apply', theme).close()
        before = self.paths['ACTIVE'].read_bytes()
        with self.assertRaises(HTTPError):self.post('/api/apply', dict(theme, width=1))
        self.assertEqual(self.paths['ACTIVE'].read_bytes(), before)
        self.post('/api/restore').close()
        self.assertFalse(self.paths['ACTIVE'].exists())
        self.assertTrue(self.paths['DRAFT'].exists())
        self.assertEqual(self.paths['BACKUP'].read_bytes(), before)
        self.post('/api/undo-apply').close()
        self.assertEqual(self.paths['ACTIVE'].read_bytes(), before)

    def test_foreign_origin_and_missing_token_refused(self):
        for headers in ({'Origin':'https://example.com'}, {'X-DS916-Token':''}, {'Host':'example.com'}):
            with self.subTest(headers=headers), self.assertRaises(HTTPError) as error:
                self.post('/api/apply', simple_theme(), headers)
            self.assertEqual(error.exception.code, 403)
        self.assertFalse(self.paths['ACTIVE'].exists())

    def test_live_preview_streams_changing_frames_without_applying(self):
        with self.post('/api/preview-session', editable_ds916({})) as response:
            url = json.load(response)['url']
        frames = []
        with urlopen(self.base+url, timeout=5) as stream:
            self.assertIn('multipart/x-mixed-replace', stream.headers['Content-Type'])
            for _ in range(4):
                line = stream.readline()
                while not line.startswith(b'--ds916frame'):
                    self.assertTrue(line);line = stream.readline()
                headers = {}
                while True:
                    line = stream.readline()
                    if line == b'\r\n':break
                    key, value = line.decode().split(':', 1);headers[key] = value.strip()
                frame = stream.read(int(headers['Content-Length']))
                self.assertEqual(Image.open(io.BytesIO(frame)).size, (1920, 462))
                frames.append(frame)
        self.assertGreater(len(set(frames)), 1)
        self.assertFalse(self.paths['ACTIVE'].exists())
        self.assertFalse(self.paths['DRAFT'].exists())
        with self.assertRaises(HTTPError) as error:urlopen(self.base+url)
        self.assertEqual(error.exception.code, 404)


if __name__ == '__main__':unittest.main()
