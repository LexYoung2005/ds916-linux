"""An editable copy of the original DS916 composition in Theme Builder format."""
import base64
import io
from pathlib import Path
from PIL import Image, ImageDraw


def data_url(data, mime='image/png'):
    return f'data:{mime};base64,' + base64.b64encode(data).decode()


def editable_ds916(snapshot=None):
    snapshot = snapshot or {}
    elements = []

    def add(kind, x, y, w, h, **properties):
        elements.append(dict(id=f'el_{len(elements)+1}', type=kind, x=x, y=y, w=w, h=h,
                             z=len(elements), visible=True, **properties))

    def text(value, x, y, size=18, color='#fff7d1', width=260, sensor=None, unit='', bold=False):
        add('text' if sensor else 'static', x, y, width, max(size+8, 26), customText=value,
            sensorKey=sensor or '', fontFamily='DejaVu Sans', fontSize=size, color=color,
            bold=bold, unit=unit, prefix='', align='left', manualSize=True)

    def bar(key, x, y, color, maximum=100):
        add('bar', x, y, 242, 11, sensorKey=key, maxValue=maximum, barStyle='solid',
            fillColor=color, bgColor='#3e3723ff', cornerRadius=5, borderThickness=0)

    theme = dict(name='DS916 双显卡（可编辑）', width=1920, height=462, background='#050505', elements=elements)
    background = Path(__file__).with_name('ds916-background.gif')
    if background.exists():
        theme.update(backgroundImage=data_url(background.read_bytes(), 'image/gif'), backgroundImageName='ds916-background.gif')
    add('rect', 0, 0, 1920, 462, fillColor='#0000006e')
    add('rect', 34, 27, 9, 52, fillColor='#ffc400')
    text('DS916 // DUAL GPU ARRAY', 62, 29, 30, width=700, bold=True)
    add('date', 62, 68, 125, 22, fontFamily='DejaVu Sans', fontSize=13, color='#a89d78', dateFormat='YYYY-MM-DD', manualSize=True)
    add('clock', 186, 68, 150, 22, fontFamily='DejaVu Sans', fontSize=13, color='#a89d78', clockFormat='24h', clockSeconds=True, manualSize=True)
    text('PSU OUT:', 1180, 42, 18, '#ffc400', width=140, bold=True)
    text('', 1322, 33, 30, sensor='PSU_POWER', unit='W', width=160, bold=True)
    add('rect', 1485, 27, 2, 48, fillColor='#ffc400')
    text('EFF:', 1520, 42, 18, '#ffc400', width=80, bold=True)
    text('', 1603, 33, 30, sensor='PSU_EFFICIENCY', unit='%', width=180, bold=True)
    for index, left in enumerate((28, 656, 1284)):
        accent = ('#ffc400', '#ffd54a', '#ff9d00')[index]
        panel = Image.new('RGBA', (608, 320))
        draw = ImageDraw.Draw(panel)
        polygon = [(18, 0), (607, 0), (607, 301), (590, 319), (0, 319), (0, 18)]
        draw.polygon(polygon, fill=(18, 18, 18, 130))
        draw.line(polygon+[polygon[0]], fill=accent, width=2)
        buffer = io.BytesIO();panel.save(buffer, format='PNG')
        add('image', left, 110, 608, 320, data=data_url(buffer.getvalue()), filename='panel.png', manualSize=True)
        x = left+26
        if index == 0:
            title = 'CPU // ' + snapshot.get('cpu_name', 'Ryzen 9').replace('AMD ', '').split(' 16-Core')[0]
            text(title[:40], x, 136, color=accent, width=550, bold=True)
            temp, usage = 'CPU_TEMP', 'CPU_USAGE'
            bottom = [('PACKAGE POWER', 'CPU_POWER', 'W', x), ('MEMORY', 'RAM_USAGE', '%', left+312)]
        else:
            gpu_index = index-1
            gpu = next((g for g in snapshot.get('gpus', []) if g['index'] == gpu_index), {})
            text(f'GPU {gpu_index} // NVIDIA', x, 136, color=accent, width=550, bold=True)
            text(gpu.get('name', 'NVIDIA GPU')[:34], x, 164, 13, '#a89d78', width=550)
            temp, usage = f'GPU{gpu_index}_TEMP', f'GPU{gpu_index}_USAGE'
            bottom = [('BOARD POWER', f'GPU{gpu_index}_POWER', 'W', x),
                      ('FAN', f'GPU{gpu_index}_FAN', '%', left+235),
                      ('VRAM', f'GPU{gpu_index}_VRAM_USED', 'GB', left+400)]
        for caption, key, unit, bx in [('TEMPERATURE', temp, '°C', x), ('CPU LOAD' if index == 0 else 'GPU LOAD', usage, '%', left+312)]:
            text(caption, bx, 188, 13, '#a89d78')
            text('', bx, 211, 38, sensor=key, unit=unit, width=250, bold=True)
            bar(key, bx, 278, accent, 95 if unit == '°C' else 100)
        for caption, key, unit, bx in bottom:
            text(caption, bx, 326, 13, '#a89d78', width=200)
            text('', bx, 352, 28, sensor=key, unit=unit, width=190, bold=True)
    text('LINUX SENSORS + NVIDIA + MSI PSU', 1540, 442, 11, '#a89d78', width=360)
    return theme
