"""DS916 HLVMAX transport, selected by a verified firmware identity reply.

This hardware requires raw JPEGs, not the older community 60-byte envelope.
"""
import io
import re
import time

from PIL import Image

import serial
from serial.tools import list_ports

VID, PID = 0x33C3, 0xF101


def detect_port():
    ports = [port.device for port in list_ports.comports() if (port.vid, port.pid) == (VID, PID)]
    if len(ports) != 1:
        raise RuntimeError(f'Expected one DS916 (33c3:f101), found {len(ports)}: {ports}')
    return ports[0]


class Screen:
    def __init__(self, device='auto'):
        self.device = detect_port() if device == 'auto' else device
        self.port = serial.Serial(self.device, baudrate=9600, timeout=.2, write_timeout=3, exclusive=True)
        try:
            self.port.dtr = True
            self.port.rts = True
            self.port.reset_input_buffer()
            self.port.write(bytes.fromhex('f0 a5 5a 0f'))
            self.port.flush()
            reply = bytearray()
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                data = self.port.read(64)
                if data:
                    reply.extend(data)
                elif reply:
                    break
            match = re.match(rb'^(VMAXB16)(\d{3,4})\*(\d{3,4})(\S*)', bytes(reply))
            if not match:
                raise RuntimeError(f'Unrecognized DS916 firmware identity: {bytes(reply)!r}; no image sent')
            self.model = match[1].decode('ascii')
            self.width, self.height = int(match[2]), int(match[3])
            if (self.width, self.height) != (462, 1920):
                raise RuntimeError(f'Unexpected native screen size {self.width}x{self.height}; no image sent')
        except BaseException:
            self.port.close()
            raise

    def send(self, jpeg):
        if not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9'):
            raise ValueError('Not a complete JPEG')
        with Image.open(io.BytesIO(jpeg)) as image:
            if image.format != 'JPEG' or image.size != (self.width, self.height):
                raise ValueError('JPEG does not match the identified native screen size')
        count = self.port.write(jpeg)
        if count != len(jpeg):
            raise serial.SerialTimeoutException(f'Short screen write: {count}/{len(jpeg)}')
        self.port.flush()
        return count

    def close(self):
        self.port.close()
