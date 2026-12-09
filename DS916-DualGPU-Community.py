"""Linux dual-GPU DS916 dashboard, using identity-verified VMAXB16 raw JPEG."""
import argparse
import io
import json
import os
import struct
import subprocess
import sys
import time

from PIL import Image, ImageDraw, ImageFont, ImageSequence
import serial
import signal
import fcntl
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from functools import lru_cache

from linux_sensors import Telemetry
from ds916_transport import Screen
from theme_engine import ActiveTheme

RESAMPLING = getattr(Image, 'Resampling', Image)

ROOT = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(ROOT, "DS916-DualGPU.config.json"), encoding="utf-8") as f:
    CFG = json.load(f)

TELEMETRY = Telemetry()

LANDSCAPE = CFG.get("Orientation") == "landscape"
# The dashboard is composed in its installed orientation, then converted to the
# controller's fixed native portrait frame before transmission.
W, H = (1920, 462) if LANDSCAPE else (462, 1920)
try:
    with Image.open(os.path.join(ROOT, "ds916-background.gif")) as animation:
        DS916_FRAMES = [frame.convert("RGB").copy() for frame in ImageSequence.Iterator(animation)]
except OSError:
    DS916_FRAMES = []
def color(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))

@lru_cache(maxsize=32)
def font(size, bold=False):
    names = (["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"] if bold
             else ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"])
    for path in names:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def display(value, suffix="", decimals=0):
    return (f"{value:.{decimals}f}" if value is not None else "--") + suffix


def text(draw, xy, value, use_font, fill, anchor="la"):
    draw.text(xy, value, font=use_font, fill=fill, anchor=anchor)

def bar(draw, x, y, width, percent, fill, track):
    draw.rounded_rectangle((x, y, x + width, y + 11), radius=5, fill=track)
    draw.rounded_rectangle((x, y, x + int(width * max(0, min(100, percent)) / 100), y + 11), radius=5, fill=fill)

def ds916_panel(image, x, y, width, height, fill, outline):
    cut = 18
    points = [(x + cut, y), (x + width, y), (x + width, y + height - cut),
              (x + width - cut, y + height), (x, y + height), (x, y + cut)]
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    layer_draw = ImageDraw.Draw(layer)
    layer_draw.polygon(points, fill=(*fill, 130))
    image.paste(Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB"))
    draw = ImageDraw.Draw(image)
    draw.line(points + [points[0]], fill=outline, width=2, joint="curve")
    draw.line((x + cut + 10, y + 8, x + cut + 62, y + 8), fill=outline, width=3)

def ds916_background(image):
    """Play the local DS916 animated background beneath a black telemetry mask."""
    if DS916_FRAMES:
        frame = DS916_FRAMES[int(time.monotonic() * 8) % len(DS916_FRAMES)]
        image.paste(frame.resize(image.size, RESAMPLING.LANCZOS))
    # Black translucent mask keeps the official animation atmospheric behind telemetry.
    shade = Image.new("RGBA", image.size, (0, 0, 0, 110))
    image.paste(Image.alpha_composite(image.convert("RGBA"), shade).convert("RGB"))

def dashboard():
    theme = CFG["Theme"]
    bg, panel, white, muted = map(color, (theme["Background"], theme["Panel"], theme["Text"], theme["Muted"]))
    accent, gpu_colours = color(theme["Accent"]), (color(theme["Gpu0"]), color(theme["Gpu1"]))
    image = Image.new("RGB", (W, H), bg)
    ds916_background(image)
    draw = ImageDraw.Draw(image)
    f_title, f_section, f_label, f_big, f_value = font(30, True), font(18, True), font(13), font(38, True), font(17, True)
    track = (62, 55, 35)

    draw.polygon([(34, 26), (44, 26), (58, 78), (48, 78)], fill=accent)
    text(draw, (62, 31), "DS916 // DUAL GPU ARRAY", f_title, white)
    text(draw, (62, 66), time.strftime("%Y-%m-%d  %H:%M:%S"), f_label, muted)
    ds916_panel(image, 28, 110, 608, 320, panel, accent)
    sensors = TELEMETRY.snapshot()
    cpu, mem = sensors["cpu_percent"], sensors["memory_percent"]
    cpu_temp, cpu_power = sensors["cpu_temperature"], sensors["cpu_power"]
    psu_power, psu_efficiency = sensors["psu_power"], sensors["psu_efficiency"]
    data = {gpu["index"]: gpu for gpu in sensors["gpus"]}
    total_power = psu_power
    # Keep this block inside the DS916's rotated safe area.
    text(draw, (1180, 55), "PSU OUT:", f_section, accent, "lm")
    text(draw, (1322, 55), f"{total_power:.0f} W" if total_power is not None else "-- W", font(30, True), white, "lm")
    draw.line((1485, 27, 1485, 75), fill=accent, width=2)
    text(draw, (1520, 55), "EFF:", f_section, accent, "lm")
    text(draw, (1603, 55), f"{psu_efficiency:.0f}%" if psu_efficiency is not None else "--%", font(30, True), white, "lm")
    text(draw, (54, 136), ("CPU // " + sensors["cpu_name"].replace("AMD ", "").split(" 16-Core")[0])[:40], f_section, accent)
    text(draw, (54, 188), "TEMPERATURE", f_label, muted)
    text(draw, (54, 240), f"{cpu_temp:.0f}°C" if cpu_temp is not None else "--°C", f_big, white, "ls")
    bar(draw, 54, 278, 242, (cpu_temp / 95 * 100) if cpu_temp is not None else 0, accent, track)
    text(draw, (340, 188), "CPU LOAD", f_label, muted)
    text(draw, (340, 240), f"{cpu}%", f_big, white, "ls")
    bar(draw, 340, 278, 242, cpu, accent, track)
    text(draw, (54, 326), "PACKAGE POWER", f_label, muted)
    text(draw, (54, 377), f"{cpu_power:.0f} W" if cpu_power is not None else "-- W", font(28, True), white, "ls")
    text(draw, (340, 326), "MEMORY", f_label, muted)
    text(draw, (340, 377), f"{mem}%", font(28, True), white, "ls")

    lefts = (656, 1284)
    for slot in range(2):
        gpu, gcol = data.get(slot), gpu_colours[slot]
        left = lefts[slot]
        ds916_panel(image, left, 110, 608, 320, panel, gcol)
        text(draw, (left + 26, 136), f"GPU {slot} // NVIDIA", f_section, gcol)
        if not gpu:
            text(draw, (left + 26, 240), "NOT DETECTED", f_big, muted)
            continue
        text(draw, (left + 26, 164), gpu["name"][:34], f_label, muted)
        text(draw, (left + 26, 188), "TEMPERATURE", f_label, muted)
        text(draw, (left + 26, 240), display(gpu["temp"], "°C"), f_big, white, "ls")
        bar(draw, left + 26, 278, 242, (gpu["temp"] or 0) / 95 * 100, gcol, track)
        text(draw, (left + 312, 188), "GPU LOAD", f_label, muted)
        text(draw, (left + 312, 240), display(gpu["usage"], "%"), f_big, white, "ls")
        bar(draw, left + 312, 278, 242, gpu["usage"] or 0, gcol, track)
        text(draw, (left + 26, 326), "BOARD POWER", f_label, muted)
        text(draw, (left + 26, 377), display(gpu["power"], " W"), font(28, True), white, "ls")
        text(draw, (left + 235, 326), "FAN", f_label, muted)
        text(draw, (left + 235, 377), display(gpu["fan"], "%"), font(28, True), white, "ls")
        text(draw, (left + 400, 326), "VRAM", f_label, muted)
        text(draw, (left + 400, 377), (f"{gpu['used']/1024:.1f}/{gpu['total']/1024:.1f}" if gpu["used"] is not None and gpu["total"] is not None else "--/--"), font(28, True), white, "ls")
    text(draw, (1865, 442), "LINUX SENSORS + NVIDIA + MSI PSU", f_label, muted, "ra")
    return image.rotate(int(CFG.get("RotationDegrees", 90)), expand=True) if LANDSCAPE else image

def jpeg_bytes(image):
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=int(CFG["JpegQuality"]), subsampling=0)
    return buffer.getvalue()

def main():
    parser = argparse.ArgumentParser(description="DS916 dual-GPU dashboard for Linux")
    parser.add_argument("--once", action="store_true", help="Send one real telemetry frame")
    parser.add_argument("--preview", help="Save a native 462x1920 frame without opening the screen")
    parser.add_argument("--preview-landscape", help="Save a landscape preview without opening the screen")
    parser.add_argument("--port", default=CFG.get("ComPort", "auto"))
    parser.add_argument("--frames", type=int, help="Exit after this many successfully sent frames")
    args = parser.parse_args()
    themes = ActiveTheme()
    if args.frames is not None and args.frames < 1:
        parser.error("--frames must be positive")
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ds916-linux"
    cache.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(cache / "monitor.log", maxBytes=500000, backupCount=2)
    logging.basicConfig(level=logging.INFO, handlers=[handler, logging.StreamHandler()],
                        format="%(asctime)s %(levelname)s %(message)s")
    if args.preview or args.preview_landscape:
        image = themes.render(TELEMETRY.snapshot(), dashboard)
        if args.preview_landscape and LANDSCAPE:
            image = image.rotate(-int(CFG.get("RotationDegrees", 90)), expand=True)
        image.save(args.preview_landscape or args.preview, quality=92)
        (cache / "latest-telemetry.json").write_text(json.dumps(TELEMETRY.latest, indent=2))
        return
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", cache))
    lock = open(runtime / "ds916-linux.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.exit(1, "DS916 monitor is already running. Stop its user service before sending a test frame.\n")
    running = True
    def stop(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    screen, count, last_status, last_preview, last_live_preview = None, 0, 0, 0, 0
    try:
        while running:
            started = time.monotonic()
            try:
                if screen is None:
                    screen = Screen(args.port)
                    logging.info("Connected DS916 at %s", screen.device)
                image = themes.render(TELEMETRY.snapshot(), dashboard)
                payload = jpeg_bytes(image)
                written = screen.send(payload)
                count += 1
                if time.monotonic() - last_status >= 1 or count == 1:
                    status = dict(connected=True, timestamp=time.time(), frames_sent=count,
                                  last_packet_bytes=written, port=screen.device, telemetry=TELEMETRY.latest,
                                  theme_name=themes.name)
                    temp = cache / "status.tmp"
                    temp.write_text(json.dumps(status, indent=2))
                    temp.replace(cache / "status.json")
                    last_status = time.monotonic()
                if time.monotonic() - last_live_preview >= .16 or count == 1:
                    preview = image.rotate(-int(CFG.get("RotationDegrees", 90)), expand=True) if LANDSCAPE else image
                    preview.save(runtime / "ds916-preview.tmp.jpg", quality=88)
                    (runtime / "ds916-preview.tmp.jpg").replace(runtime / "ds916-live-preview.jpg")
                    last_live_preview = time.monotonic()
                    if time.monotonic() - last_preview >= 5 or count == 1:
                        (cache / "preview.tmp.jpg").write_bytes((runtime / "ds916-live-preview.jpg").read_bytes())
                        (cache / "preview.tmp.jpg").replace(cache / "last-landscape-frame.jpg")
                        last_preview = time.monotonic()
                if count == 1:
                    image.save(cache / "last-native-frame.jpg", quality=90)
                    logging.info("Sent first native %sx%s frame: %s bytes", image.width, image.height, written)
                if args.once or (args.frames and count >= args.frames):
                    return
            except (serial.SerialException, OSError, RuntimeError) as error:
                logging.warning("Screen unavailable: %s", error)
                if screen is not None:
                    screen.close()
                    screen = None
                if args.once or args.frames:
                    raise
                (cache / "status.json").write_text(json.dumps(dict(connected=False, timestamp=time.time(), error=str(error))))
                for _ in range(20):
                    if not running:
                        break
                    time.sleep(.1)
                continue
            delay = max(0, CFG["RefreshMilliseconds"] / 1000 - (time.monotonic() - started))
            time.sleep(delay)
    finally:
        if screen is not None:
            screen.close()
        (cache / "status.json").write_text(json.dumps(dict(connected=False, timestamp=time.time(), frames_sent=count, stopped=True)))
        lock.close()


if __name__ == "__main__":
    main()
