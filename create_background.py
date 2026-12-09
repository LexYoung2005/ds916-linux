"""Generate an original abstract animated backdrop; no vendor artwork is bundled."""
from pathlib import Path
import math
from PIL import Image, ImageDraw


def create_background(path):
    frames = []
    width, height = 960, 231
    for frame in range(16):
        image = Image.new('RGB', (width, height), '#050b15')
        draw = ImageDraw.Draw(image)
        for row in range(height):
            draw.line((0, row, width, row), fill=(5, 9+row//28, 18+row//12))
        for index in range(8):
            x = (index*170 + frame*170/16) % (width+340)-170
            alpha = (math.sin(frame/16*math.tau + index)*.5+.5)
            color = (8, int(22+alpha*12), int(36+alpha*22))
            draw.polygon([(x,0),(x+55,0),(x+200,height),(x+145,height)], fill=color)
        frames.append(image)
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=125, loop=0, optimize=False)


if __name__ == '__main__':
    create_background(Path(__file__).with_name('ds916-background.gif'))
