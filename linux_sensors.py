"""Read Linux CPU/RAM, NVIDIA and the existing MSI PSU monitor's live cache.

No GPU, fan, RGB or power-supply settings are changed. Unavailable measurements
remain None rather than being replaced with a plausible-looking zero.
"""
import csv
import json
import math
import os
from pathlib import Path
import subprocess
import time

import psutil


def number(value):
    try:
        result = float(str(value).strip())
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def gpu_readings():
    fields = 'index,name,temperature.gpu,utilization.gpu,power.draw,memory.used,memory.total,fan.speed'
    try:
        result = subprocess.run(['nvidia-smi', f'--query-gpu={fields}', '--format=csv,noheader,nounits'],
                                capture_output=True, text=True, timeout=3, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode:
        return []
    output = []
    for row in csv.reader(result.stdout.splitlines()):
        if len(row) != 8:
            continue
        try:
            index = int(row[0].strip())
        except ValueError:
            continue
        output.append(dict(index=index, name=row[1].strip(), **{
            key: number(value) for key, value in zip(('temp', 'usage', 'power', 'used', 'total', 'fan'), row[2:])}))
    return output


def cpu_name(cpuinfo=Path('/proc/cpuinfo')):
    try:
        for line in cpuinfo.read_text().splitlines():
            if line.startswith('model name'):
                return line.split(':', 1)[1].strip()
    except OSError:
        pass
    return 'CPU'


def cpu_temperature(root=Path('/sys/class/hwmon')):
    for wanted in ('k10temp', 'coretemp', 'zenpower'):
        for directory in sorted(root.glob('hwmon*')):
            try:
                if (directory / 'name').read_text().strip() != wanted:
                    continue
                inputs = sorted(directory.glob('temp*_input'))
                for path in inputs:
                    label = path.with_name(path.name.replace('_input', '_label'))
                    name = label.read_text().strip() if label.exists() else ''
                    if name.startswith(('Tctl', 'Tdie', 'Package')) or len(inputs) == 1:
                        value = float(path.read_text()) / 1000
                        if -10 <= value <= 150:
                            return value
            except (OSError, ValueError):
                continue
    return None


class CpuPackagePower:
    def __init__(self, root=Path('/sys/class/powercap')):
        self.root = root
        self.previous = {}
        self.error = None

    def read(self, now):
        readings = []
        self.error = None
        for directory in sorted(self.root.glob('intel-rapl:*')):
            try:
                if not (directory / 'name').read_text().strip().startswith('package-'):
                    continue
                energy = int((directory / 'energy_uj').read_text())
                maximum = int((directory / 'max_energy_range_uj').read_text())
                previous = self.previous.get(str(directory))
                self.previous[str(directory)] = (now, energy)
                if previous is None:
                    continue
                elapsed, delta = now - previous[0], energy - previous[1]
                if delta < 0:
                    delta += maximum
                if 0 < elapsed <= 10 and delta >= 0:
                    watts = delta / 1_000_000 / elapsed
                    if 0 <= watts <= 2000:
                        readings.append(watts)
            except PermissionError:
                self.error = 'CPU package energy counter requires read permission'
                self.previous.pop(str(directory), None)
            except (OSError, ValueError):
                continue
        return sum(readings) if readings else None


def psu_reading(path=None, now=None):
    if path is None:
        path = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'msi-psu-monitor/latest.json'
    now = time.time() if now is None else now
    try:
        data = json.loads(Path(path).read_text())
        age = now - float(data['timestamp'])
        if not data.get('connected') or not 0 <= age <= 8:
            return None, None
        power, efficiency = number(data.get('output_power_w')), number(data.get('efficiency_percent'))
        if power is None or not 0 <= power <= 2000 or efficiency is None or not 0 <= efficiency <= 100:
            return None, None
        return power, efficiency
    except (OSError, ValueError, TypeError, KeyError):
        return None, None


def cpu_frequency(root=Path('/sys/devices/system/cpu')):
    # sysfs reports kHz. Older psutil versions misread recent AMD kernels.
    values = []
    for path in root.glob('cpu[0-9]*/cpufreq/scaling_cur_freq'):
        try:
            values.append(float(path.read_text()) / 1000)
        except (OSError, ValueError):
            pass
    return sum(values) / len(values) if values else None


class Telemetry:
    def __init__(self, interval=1):
        self.interval = interval
        self.last_poll = -float('inf')
        self.latest = {}
        self.package = CpuPackagePower()
        self.name = cpu_name()
        psutil.cpu_percent(interval=None)  # Prime the delta counter.

    def snapshot(self):
        now = time.monotonic()
        if now - self.last_poll < self.interval:
            return self.latest
        self.last_poll = now
        power, efficiency = psu_reading()
        memory = psutil.virtual_memory()
        mhz = cpu_frequency()
        self.latest = dict(timestamp=time.time(), cpu_name=self.name,
                           cpu_percent=psutil.cpu_percent(interval=None),
                           memory_percent=memory.percent, memory_used_gb=(memory.total-memory.available)/1024**3,
                           memory_free_gb=memory.available/1024**3, memory_total_gb=memory.total/1024**3,
                           cpu_frequency=mhz,
                           cpu_temperature=cpu_temperature(), cpu_power=self.package.read(now),
                           cpu_power_note=self.package.error,
                           psu_power=power, psu_efficiency=efficiency, gpus=gpu_readings())
        return self.latest
