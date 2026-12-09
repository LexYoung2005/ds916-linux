import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from ds916_transport import Screen
from linux_sensors import CpuPackagePower, cpu_temperature, gpu_readings, number, psu_reading


class FakeSerial:
    def __init__(self, identity=b'VMAXB160462*1920S-test'):
        self.reply = identity
        self.writes = []
        self.closed = False

    def read(self, _):
        reply, self.reply = self.reply, b''
        return reply

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def flush(self):
        pass

    def reset_input_buffer(self):
        pass

    def close(self):
        self.closed = True


def jpeg(size=(462, 1920)):
    data = io.BytesIO()
    Image.new('RGB', size, 'black').save(data, format='JPEG')
    return data.getvalue()


class TransportTests(unittest.TestCase):
    def test_identify_then_send_exact_raw_jpeg_no_legacy_envelope(self):
        port = FakeSerial()
        with patch('ds916_transport.serial.Serial', return_value=port):
            screen = Screen('/dev/test')
            payload = jpeg()
            self.assertEqual(screen.send(payload), len(payload))
        self.assertEqual(port.writes, [bytes.fromhex('f0 a5 5a 0f'), payload])
        self.assertEqual((screen.width, screen.height), (462, 1920))

    def test_unknown_firmware_and_wrong_size_refuse_image_transmission(self):
        for identity in (b'unknown', b'VMAXB160800*0480S-test'):
            port = FakeSerial(identity)
            with patch('ds916_transport.serial.Serial', return_value=port):
                with self.assertRaises(RuntimeError):
                    Screen('/dev/test')
            self.assertEqual(len(port.writes), 1)
            self.assertTrue(port.closed)

    def test_landscape_or_incomplete_jpeg_is_not_sent(self):
        port = FakeSerial()
        with patch('ds916_transport.serial.Serial', return_value=port):
            screen = Screen('/dev/test')
            for payload in (jpeg((1920, 462)), b'not jpeg'):
                with self.assertRaises(ValueError):
                    screen.send(payload)
        self.assertEqual(len(port.writes), 1)


class SensorTests(unittest.TestCase):
    def test_unavailable_gpu_sensor_stays_unavailable(self):
        result = subprocess.CompletedProcess([], 0, '0, NVIDIA Test GPU, 45, 7, 32.5, 100, 1000, N/A\n', '')
        with patch('linux_sensors.subprocess.run', return_value=result):
            gpus = gpu_readings()
        self.assertEqual(gpus[0]['power'], 32.5)
        self.assertIsNone(gpus[0]['fan'])
        self.assertIsNone(number('N/A'))
        self.assertIsNone(number('nan'))

    def test_cpu_temperature_does_not_use_ssd_temperature(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for n, name, value in [(0, 'nvme', '70000'), (1, 'k10temp', '51250')]:
                p = root / f'hwmon{n}';p.mkdir()
                (p / 'name').write_text(name)
                (p / 'temp1_input').write_text(value)
            self.assertEqual(cpu_temperature(root), 51.25)

    def test_package_energy_delta_and_counter_wrap(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder);package = root / 'intel-rapl:0';package.mkdir()
            (package / 'name').write_text('package-0')
            (package / 'max_energy_range_uj').write_text('10000000')
            energy = package / 'energy_uj';energy.write_text('9000000')
            sensor = CpuPackagePower(root)
            self.assertIsNone(sensor.read(1))
            energy.write_text('1000000')
            self.assertEqual(sensor.read(2), 2)

    def test_psu_cache_must_be_fresh_and_connected(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'cache.json'
            data = dict(connected=True, timestamp=100, output_power_w=350, efficiency_percent=93)
            p.write_text(json.dumps(data))
            self.assertEqual(psu_reading(p, 101), (350, 93))
            self.assertEqual(psu_reading(p, 110), (None, None))
            self.assertEqual(psu_reading(p, 99), (None, None))
            data['connected'] = False;p.write_text(json.dumps(data))
            self.assertEqual(psu_reading(p, 101), (None, None))


class RendererTests(unittest.TestCase):
    def test_linux_renderer_keeps_native_portrait_resolution(self):
        script = Path(__file__).with_name('DS916-DualGPU-Community.py')
        spec = importlib.util.spec_from_file_location('ds916_renderer', script)
        module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        fixture = dict(cpu_name='AMD Ryzen 9 Test', cpu_percent=5, memory_percent=30,
                       cpu_temperature=50, cpu_power=None, psu_power=350, psu_efficiency=93,
                       gpus=[dict(index=0, name='NVIDIA Test', temp=None, usage=None,
                                  power=None, fan=None, used=None, total=None)])
        with patch.object(module.TELEMETRY, 'snapshot', return_value=fixture):
            image = module.dashboard()
        self.assertEqual(image.size, (462, 1920))
        with Image.open(io.BytesIO(module.jpeg_bytes(image))) as decoded:
            self.assertEqual(decoded.size, (462, 1920))


if __name__ == '__main__':
    unittest.main()
