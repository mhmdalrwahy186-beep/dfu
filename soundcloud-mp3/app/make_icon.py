"""Draw the app icon: an orange tile with a white cloud and a download arrow.

Usage: python make_icon.py OUTPUT_DIR   ->  icon.ico (16-256 px) and icon.png
"""

import os
import sys

from PIL import Image, ImageDraw

SIZE = 1024


def draw(size: int = SIZE) -> Image.Image:
    s = size / 1024
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # Orange gradient tile with rounded corners
    grad = Image.new("RGBA", (size, size))
    gd = ImageDraw.Draw(grad)
    top, bottom = (255, 136, 0), (255, 64, 0)
    for y in range(size):
        t = y / (size - 1)
        gd.line([(0, y), (size, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(200 * s), fill=255)
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    orange = (255, 100, 0, 255)

    # Cloud: three circles on a rounded base
    d.ellipse([170 * s, 330 * s, 470 * s, 630 * s], fill=white)
    d.ellipse([330 * s, 210 * s, 730 * s, 610 * s], fill=white)
    d.ellipse([590 * s, 360 * s, 860 * s, 630 * s], fill=white)
    d.rounded_rectangle([170 * s, 470 * s, 860 * s, 630 * s], radius=int(80 * s), fill=white)

    # Download arrow cut into the cloud, continuing below it in white
    shaft = [470 * s, 330 * s, 554 * s, 600 * s]
    d.rounded_rectangle(shaft, radius=int(20 * s), fill=orange)
    d.polygon([(380 * s, 560 * s), (644 * s, 560 * s), (512 * s, 700 * s)], fill=orange)
    d.polygon([(400 * s, 660 * s), (624 * s, 660 * s), (512 * s, 780 * s)], fill=white)
    d.rounded_rectangle([300 * s, 815 * s, 724 * s, 865 * s], radius=int(25 * s), fill=white)
    return img


def main(out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    big = draw()
    big.resize((256, 256), Image.LANCZOS).save(os.path.join(out_dir, "icon.png"))
    big.save(os.path.join(out_dir, "icon.ico"),
             sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icon written to", out_dir)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
