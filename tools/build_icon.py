"""The program's icon, drawn at build time: an FPV quad seen from above, on a transparent background.

Writes assets/fpv-uhyliant.ico (Windows: program, shortcut, installer) and
src/app/fpv-uhyliant.png (the home screen's logo). Thick shapes and an outline keep it readable
at 16 px and on both dark and light desktops.
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ICO = ROOT / 'assets' / 'fpv-uhyliant.ico'
PNG = ROOT / 'src' / 'app' / 'fpv-uhyliant.png'

S = 1024
NAVY = (12, 28, 48, 255)
BLUE = (74, 163, 255, 255)
YELLOW = (255, 204, 0, 255)
WHITE = (240, 246, 252, 255)


def draw(size=S):
    im = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    k = size / S

    def p(*v):
        return [x * k for x in v]

    c = 512
    reach = 340
    rotor = 132
    # Arms: X frame, navy edge under a white core.
    for ang in (45, 135, 225, 315):
        a = math.radians(ang)
        x, y = c + reach * math.cos(a), c + reach * math.sin(a)
        d.line(p(c, c, x, y), fill=NAVY, width=int(118 * k))
        d.line(p(c, c, x, y), fill=WHITE, width=int(66 * k))
    # Rotors: discs with a blue ring and a propeller blade.
    for i, ang in enumerate((45, 135, 225, 315)):
        a = math.radians(ang)
        x, y = c + reach * math.cos(a), c + reach * math.sin(a)
        d.ellipse(p(x - rotor, y - rotor, x + rotor, y + rotor), fill=NAVY)
        d.ellipse(p(x - rotor + 22, y - rotor + 22, x + rotor - 22, y + rotor - 22), outline=BLUE, width=int(30 * k))
        blade = math.radians(ang + (90 if i % 2 else 0) + 20)
        bx, by = 80 * math.cos(blade), 80 * math.sin(blade)
        d.line(p(x - bx, y - by, x + bx, y + by), fill=WHITE, width=int(34 * k))
        d.ellipse(p(x - 26, y - 26, x + 26, y + 26), fill=YELLOW)
    # Body with the camera lens: what FPV is about.
    d.rounded_rectangle(
        p(c - 150, c - 150, c + 150, c + 150), radius=int(70 * k), fill=NAVY, outline=WHITE, width=int(26 * k)
    )
    d.ellipse(p(c - 96, c - 96, c + 96, c + 96), fill=BLUE)
    d.ellipse(p(c - 58, c - 58, c + 58, c + 58), fill=NAVY)
    d.ellipse(p(c - 34, c - 52, c + 6, c - 12), fill=WHITE)
    return im


def main():
    big = draw(S)
    ICO.parent.mkdir(parents=True, exist_ok=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = [
        big.resize((n, n), Image.LANCZOS).filter(ImageFilter.UnsharpMask(1, 60, 1))
        if n <= 32
        else big.resize((n, n), Image.LANCZOS)
        for n in sizes
    ]
    frames[-1].save(ICO, format='ICO', sizes=[(n, n) for n in sizes], append_images=frames[:-1])
    big.resize((256, 256), Image.LANCZOS).save(PNG)
    print(ICO)
    print(PNG)


if __name__ == '__main__':
    main()
