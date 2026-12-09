"""Render the existing Theme Builder's JSON format with Linux fonts and sensors."""
import base64
from collections import deque
import datetime as dt
from functools import lru_cache
import io
import json
import math
import logging
import os
from pathlib import Path
import re
import subprocess
import time

from PIL import Image, ImageDraw, ImageFont, ImageSequence

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'ds916-linux'
ACTIVE = DATA / 'active-theme.json'
DRAFT = DATA / 'draft-theme.json'
BACKUP = DATA / 'previous-theme.json'
RESAMPLE = getattr(Image, 'Resampling', Image).LANCZOS
TYPES = {'static', 'text', 'clock', 'date', 'weekday', 'bar', 'ring', 'linegraph', 'rect', 'image'}
MAX_BODY = 24 * 1024 * 1024


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False))
    temporary.chmod(0o600)
    temporary.replace(path)


def flat_sensors(data):
    values = {key: data.get(field) for key, field in {
        'CPU_USAGE': 'cpu_percent', 'CPU_TEMP': 'cpu_temperature', 'CPU_POWER': 'cpu_power',
        'CPU_FREQ': 'cpu_frequency', 'RAM_USAGE': 'memory_percent', 'RAM_USED_GB': 'memory_used_gb',
        'RAM_FREE_GB': 'memory_free_gb', 'RAM_TOTAL': 'memory_total_gb',
        'PSU_POWER': 'psu_power', 'PSU_EFFICIENCY': 'psu_efficiency'}.items()}
    for gpu in data.get('gpus', []):
        index = gpu['index']
        for suffix, field in [('TEMP', 'temp'), ('USAGE', 'usage'), ('POWER', 'power'), ('FAN', 'fan'),
                              ('VRAM_USED', 'used'), ('VRAM_TOTAL', 'total')]:
            value = gpu.get(field)
            if suffix.startswith('VRAM') and value is not None:
                value /= 1024
            values[f'GPU{index}_{suffix}'] = value
        used, total = gpu.get('used'), gpu.get('total')
        values[f'GPU{index}_VRAM_USAGE'] = used / total * 100 if used is not None and total else None
    for alias, key in [('GPU_TEMP', 'GPU0_TEMP'), ('GPU_USAGE', 'GPU0_USAGE'), ('GPU_POWER', 'GPU0_POWER'),
                       ('VRAM_USED', 'GPU0_VRAM_USED'), ('VRAM_USAGE', 'GPU0_VRAM_USAGE')]:
        values[alias] = values.get(key)
    return values


def sensor_catalog():
    items = []
    for key, title, unit, maximum, category in [
        ('CPU_TEMP', 'CPU 温度', '°C', 110, 'cpu'), ('CPU_USAGE', 'CPU 使用率', '%', 100, 'cpu'),
        ('CPU_POWER', 'CPU 封装功耗', 'W', 250, 'cpu'), ('CPU_FREQ', 'CPU 频率', 'MHz', 6000, 'cpu'),
        ('RAM_USAGE', '内存使用率', '%', 100, 'ram'), ('RAM_USED_GB', '内存已用', 'GB', 128, 'ram'),
        ('RAM_FREE_GB', '内存可用', 'GB', 128, 'ram'), ('RAM_TOTAL', '内存总量', 'GB', 128, 'ram'),
        ('PSU_POWER', '电源总输出功率', 'W', 1300, 'system'), ('PSU_EFFICIENCY', '电源效率', '%', 100, 'system')]:
        items.append(dict(key=key, label=title, unit=unit, maximum=maximum, category=category))
    for index in range(2):
        for suffix, title, unit, maximum in [('TEMP', '温度', '°C', 110), ('USAGE', '使用率', '%', 100),
                                            ('POWER', '板卡功耗', 'W', 500), ('FAN', '风扇速度', '%', 100),
                                            ('VRAM_USED', '显存已用', 'GB', 16), ('VRAM_TOTAL', '显存总量', 'GB', 16),
                                            ('VRAM_USAGE', '显存使用率', '%', 100)]:
            items.append(dict(key=f'GPU{index}_{suffix}', label=f'GPU {index} {title}', unit=unit,
                              maximum=maximum, category='gpu'))
    return items


def rgba(value):
    value = str(value or '#ffffff').lstrip('#')
    if len(value) not in (6, 8) or not re.fullmatch('[0-9a-fA-F]+', value):
        raise ValueError('颜色必须为 #RRGGBB 或 #RRGGBBAA')
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4)) + ((255,) if len(value) == 6 else (int(value[6:8], 16),))


def data_bytes(url):
    if not isinstance(url, str) or not url.startswith('data:') or ';base64,' not in url:
        raise ValueError('图片和字体必须嵌入主题，不能使用外部网址或文件路径')
    result = base64.b64decode(url.split(',', 1)[1], validate=True)
    if len(result) > 16 * 1024 * 1024:
        raise ValueError('单个素材不能大于 16MB')
    return result


def validate_theme(theme):
    if not isinstance(theme, dict) or (theme.get('width'), theme.get('height')) not in ((1920, 462), (462, 1920)):
        raise ValueError('DS916 画布必须是 1920×462 或 462×1920')
    elements = theme.get('elements', [])
    if not isinstance(elements, list) or len(elements) > 300:
        raise ValueError('主题最多包含 300 个控件')
    rgba(theme.get('background', '#111114'))
    seen = set()
    for element in elements:
        if not isinstance(element, dict) or element.get('type') not in TYPES:
            raise ValueError('主题包含不支持的控件类型')
        identifier = element.get('id', '')
        if not isinstance(identifier, str) or not re.fullmatch(r'el_\d+', identifier) or identifier in seen:
            raise ValueError('控件 ID 必须是唯一的 el_数字')
        seen.add(identifier)
        for key in ('x', 'y', 'w', 'h', 'z', 'fontSize', 'labelFontSize', 'maxValue', 'maxValue2',
                    'ringWidth', 'cornerRadius', 'segmentCount', 'segmentGap', 'lineWidth', 'historySeconds'):
            if key in element:
                value = element[key]
                if not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > 8192:
                    raise ValueError(f'控件参数 {key} 无效')
        if not 1 <= element.get('w', 100) <= 3840 or not 1 <= element.get('h', 30) <= 3840:
            raise ValueError('控件尺寸超出范围')
        if not 1 <= element.get('fontSize', 32) <= 512 or not 1 <= element.get('labelFontSize', 28) <= 512:
            raise ValueError('字号必须介于 1 和 512')
        for key, value in element.items():
            if key.lower().endswith('color') and value:
                rgba(value)
        if element.get('type') == 'image' and element.get('data'):
            data_bytes(element['data'])
    if theme.get('backgroundImage'):
        data_bytes(theme['backgroundImage'])
    if len(theme.get('customFonts', [])) > 20:
        raise ValueError('自定义字体数量超出限制')
    return theme


@lru_cache(maxsize=128)
def system_font(family, size, bold):
    family = {'Segoe UI': 'DejaVu Sans', 'Arial': 'Liberation Sans', 'Consolas': 'DejaVu Sans Mono',
              'Courier New': 'Liberation Mono'}.get(family, family)
    try:
        path = subprocess.check_output(['fc-match', '-f', '%{file}', family + (':style=Bold' if bold else '')], timeout=2, text=True)
        return ImageFont.truetype(path, size)
    except (OSError, subprocess.SubprocessError):
        return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', size)


class Animation:
    def __init__(self, url):
        self.frames, self.durations = [], []
        with Image.open(io.BytesIO(data_bytes(url))) as image:
            pixels = 0
            for frame in ImageSequence.Iterator(image):
                pixels += frame.width * frame.height
                if pixels > 50_000_000 or len(self.frames) >= 120:
                    raise ValueError('动画解码后过大，请减少分辨率或帧数')
                self.frames.append(frame.convert('RGBA').copy())
                self.durations.append(max(20, frame.info.get('duration', 100)) / 1000)

    def current(self, now):
        position = now % sum(self.durations)
        for frame, duration in zip(self.frames, self.durations):
            if position < duration:
                return frame
            position -= duration
        return self.frames[-1]


class ThemeRenderer:
    def __init__(self, theme):
        self.theme = validate_theme(theme)
        self.background = Animation(theme['backgroundImage']) if theme.get('backgroundImage') else None
        self.images = {el['id']: Animation(el['data']) for el in theme['elements'] if el['type'] == 'image' and el.get('data')}
        self.history, self.font_cache, self.font_data = {}, {}, {}
        for item in theme.get('customFonts', []):
            self.font_data[item['family']] = data_bytes(item['data'])

    def font(self, family, size, bold):
        key = (family, size, bold)
        if key not in self.font_cache:
            self.font_cache[key] = ImageFont.truetype(io.BytesIO(self.font_data[family]), size) if family in self.font_data else system_font(*key)
        return self.font_cache[key]

    def render(self, values, timestamp=None):
        now = time.time() if timestamp is None else timestamp
        width, height = self.theme['width'], self.theme['height']
        image = Image.new('RGBA', (width, height), rgba(self.theme.get('background', '#111114')))
        if self.background:
            image.alpha_composite(self.background.current(now).resize(image.size, RESAMPLE))
        for element in sorted(self.theme['elements'], key=lambda el: el.get('z', 0)):
            if not element.get('visible', True):
                continue
            x, y, w, h = [int(element.get(key, default)) for key, default in [('x', 0), ('y', 0), ('w', 100), ('h', 30)]]
            typ, raw = element['type'], values.get(element.get('sensorKey'))
            numeric = raw if isinstance(raw, (int, float)) and math.isfinite(raw) else None
            maximum = float(element.get('maxValue', 100))
            pct = min(1, max(0, numeric / maximum)) if numeric is not None and maximum > 0 else 0
            origin = (x, y)
            x, y = 0, 0
            layer = Image.new('RGBA', (w, h))
            draw = ImageDraw.Draw(layer)
            def color(key, default):
                return rgba(element.get(key, default))
            if typ in ('static', 'text', 'clock', 'date', 'weekday'):
                current = dt.datetime.fromtimestamp(now)
                if typ == 'static':
                    text = str(element.get('customText', 'Label'))
                elif typ == 'clock':
                    text = current.strftime(('%H:%M:%S' if element.get('clockSeconds', True) else '%H:%M') if element.get('clockFormat') == '24h'
                                            else ('%I:%M:%S %p' if element.get('clockSeconds', True) else '%I:%M %p'))
                elif typ == 'date':
                    substitutions = {'YYYY': '%Y', 'YY': '%y', 'MMMM': '%B', 'MMM': '%b', 'MM': '%m', 'DD': '%d', 'D': '%-d'}
                    pattern = re.compile('|'.join(sorted(substitutions, key=len, reverse=True)))
                    text = current.strftime(pattern.sub(lambda m: substitutions[m[0]], element.get('dateFormat', 'DD-MM-YYYY')))
                elif typ == 'weekday':
                    text = current.strftime('%a' if element.get('weekdayFormat') == 'short' else '%A')
                else:
                    unit = element.get('unit', '')
                    formatted = '--' if numeric is None else (f'{numeric:.0f}' if unit in ('%', 'W', '°C', 'RPM', 'MHz') else f'{numeric:.1f}')
                    text = str(element.get('prefix', '')) + formatted + (' ' + unit if unit else '')
                font = self.font(element.get('fontFamily', 'DejaVu Sans'), int(element.get('fontSize', 32)), bool(element.get('bold')))
                bounds = draw.textbbox((0, 0), text, font=font)
                text_width = bounds[2] - bounds[0]
                offset = (w - text_width) / 2 if element.get('align') == 'center' else w - text_width if element.get('align') == 'right' else 0
                # Use a fixed numeric baseline for clocks, independent of the current digits.
                top = draw.textbbox((0, 0), '0123456789', font=font)[1] if typ == 'clock' else bounds[1]
                draw.text((x + offset, y - top), text, font=font, fill=color('color', '#ffffff'))
            elif typ == 'rect':
                draw.rounded_rectangle((x, y, x+w, y+h), radius=max(0, int(element.get('cornerRadius', 0))), fill=color('fillColor', '#00b4ff99'))
            elif typ == 'bar':
                radius = max(0, int(element.get('cornerRadius', 0)))
                fill, background = color('fillColor', '#00b4ff'), color('bgColor', '#1a1a2299')
                segments = max(1, min(100, int(element.get('segmentCount', 12))))
                style = element.get('barStyle', 'solid')
                if style == 'segmented':
                    step = w / segments
                    gap = max(0, min(.95, float(element.get('segmentGap', 18)) / 100))
                    for index in range(segments):
                        draw.rounded_rectangle((x+index*step, y, x+(index+1-gap)*step, y+h), radius=min(radius, 3), fill=fill if index < round(pct*segments) else background)
                else:
                    draw.rounded_rectangle((x, y, x+w, y+h), radius=radius, fill=background)
                    if pct:
                        draw.rounded_rectangle((x, y, x+w*pct, y+h), radius=radius, fill=fill)
                    if style == 'gapped':
                        gap = max(1, int(element.get('segmentGap', 2)))
                        for index in range(1, segments):
                            gx = x + index*w/segments
                            draw.rectangle((gx-gap/2, y, gx+gap/2, y+h), fill=background)
                if element.get('borderThickness', 0) > 0:
                    draw.rectangle((x, y, x+w, y+h), outline=color('borderColor', '#00000000'), width=min(50, int(element['borderThickness'])))
            elif typ == 'ring':
                diameter = min(w, h)
                thickness = max(1, min(diameter//2, int(element.get('ringWidth', 14))))
                margin = thickness//2 + 2
                bounds = (x+margin, y+margin, x+diameter-margin, y+diameter-margin)
                track, arc = color('trackColor', '#1a1a3399'), color('arcColor', '#00b4ff')
                if bounds[2] > bounds[0] and bounds[3] > bounds[1]:
                    if element.get('ringStyle') == 'segmented':
                        segments = max(6, min(100, int(element.get('segmentCount', 24))))
                        step = 360 / segments
                        gap = max(0, min(step-0.1, float(element.get('segmentGap', 6))))
                        for index in range(segments):
                            draw.arc(bounds, -90+index*step+gap/2, -90+(index+1)*step-gap/2, fill=arc if index < round(pct*segments) else track, width=thickness)
                    else:
                        draw.arc(bounds, 0, 360, fill=track, width=thickness)
                        if pct:
                            draw.arc(bounds, -90, -90+360*pct, fill=arc, width=thickness)
                if element.get('showLabel', True):
                    text = ('--' if numeric is None else f'{numeric:.0f}') + element.get('unit', '')
                    font = self.font(element.get('labelFontFamily', 'DejaVu Sans'), int(element.get('labelFontSize', 28)), bool(element.get('labelBold', True)))
                    draw.text((x+diameter/2, y+diameter/2), text, font=font, fill=color('labelColor', '#ffffff'), anchor='mm')
            elif typ == 'linegraph':
                draw.rounded_rectangle((x, y, x+w, y+h), radius=max(0, int(element.get('cornerRadius', 4))), fill=color('bgColor', '#0a0a1499'))
                if element.get('showGrid', True):
                    for index in range(1, 4):
                        draw.line((x, y+h*index/4, x+w, y+h*index/4), fill=color('gridColor', '#ffffff22'))
                duration = max(5, min(3600, int(element.get('historySeconds', 60))))
                for index in range(3):
                    suffix = '' if index == 0 else str(index+1)
                    value = values.get(element.get('sensorKey'+suffix))
                    if not isinstance(value, (int, float)):
                        continue
                    history = self.history.setdefault((element['id'], index), deque(maxlen=3601))
                    if not history or int(history[-1][0]) != int(now):
                        history.append((now, value))
                    points = [(stamp, v) for stamp, v in history if now-stamp <= duration]
                    limit = float(element.get('maxValue' if index == 0 else 'maxValue2', 100)) or 100
                    coords = [(x+w*max(0, 1-(now-stamp)/duration), y+h*(1-max(0, min(1, v/limit)))) for stamp, v in points]
                    if len(coords) > 1:
                        if index == 0 and element.get('fillColor'):
                            draw.polygon([(coords[0][0], y+h)] + coords + [(coords[-1][0], y+h)], fill=color('fillColor', '#00b4ff22'))
                        draw.line(coords, fill=color('lineColor'+suffix, '#00b4ff'), width=max(1, min(20, int(element.get('lineWidth', 2)))))
            elif typ == 'image' and element['id'] in self.images:
                layer.alpha_composite(self.images[element['id']].current(now).resize((w, h), RESAMPLE), (x, y))
            image.alpha_composite(layer, origin)
        return image.convert('RGB')


class ActiveTheme:
    def __init__(self):
        self.renderer, self.mtime, self.last_check = None, None, 0
        self.name = '原始 DS916 布局'

    def render(self, telemetry, fallback):
        if time.monotonic() - self.last_check > .5:
            self.last_check = time.monotonic()
            stamp = ACTIVE.stat().st_mtime_ns if ACTIVE.exists() else None
            if stamp != self.mtime:
                try:
                    if stamp is None:
                        self.renderer, self.name = None, '原始 DS916 布局'
                    else:
                        theme = json.loads(ACTIVE.read_text())
                        candidate = ThemeRenderer(theme)
                        candidate.render(flat_sensors(telemetry))
                        self.renderer, self.name = candidate, theme.get('name', '自定义主题')
                except (OSError, ValueError, KeyError, TypeError) as error:
                    logging.warning('Invalid theme ignored; continuing last working picture: %s', error)
                self.mtime = stamp
        if self.renderer is None:
            return fallback()
        image = self.renderer.render(flat_sensors(telemetry))
        return image.rotate(90, expand=True) if image.width > image.height else image
