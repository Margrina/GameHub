"""Draws the GameHub icon -> gamehub/ui/icon.png and icon.ico."""
import os

from PIL import Image, ImageDraw, ImageFilter

S = 1024
HERE = os.path.dirname(os.path.abspath(__file__))
NEON, INK = (0, 220, 255, 255), (12, 42, 53, 255)


def draw():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((40, 40, S - 40, S - 40), 230, fill=(255, 255, 255, 255), outline=(150, 232, 248, 255), width=20)
    # four launchers plugged into one lit hub
    wires = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    w = ImageDraw.Draw(wires)
    ends = [(270, 270), (754, 270), (270, 754), (754, 754)]
    for e in ends:
        w.line([(512, 512), e], fill=NEON, width=62)
    img.alpha_composite(wires.filter(ImageFilter.GaussianBlur(26)))
    img.alpha_composite(wires)
    for x, y in ends:
        d.ellipse((x - 82, y - 82, x + 82, y + 82), fill=INK)
    d.ellipse((342, 342, 682, 682), fill=NEON)
    d.polygon([(456, 412), (456, 612), (624, 512)], fill=INK)
    return img


if __name__ == "__main__":
    big = draw().resize((256, 256), Image.LANCZOS)
    big.save(os.path.join(HERE, "gamehub", "ui", "icon.png"))
    big.save(os.path.join(HERE, "icon.ico"), sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
