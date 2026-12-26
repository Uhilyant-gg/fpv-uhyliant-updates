"""Makes the pictures behind «Налаштування польотного екрана» from a photo: a drone's view along a river gorge with
a bridge and a winding road (owner, 2026-12-26, instead of the harvested field with a combine).

Source: «Clackamas Wild & Scenic River (47952590826).jpg», by Greg Shine, Bureau of Land Management, public domain (a
work of the U.S. federal government; on Flickr also CC BY 2.0),
https://commons.wikimedia.org/wiki/File:Clackamas_Wild_%26_Scenic_River_(47952590826).jpg (the 3531×2648 original).

    python tools/build_setup_background.py <the photo>
        → src/app/setup-field.jpg (1920×1080, the top of the photo: sky, slopes, the bridge and the road)
        → src/app/setup-field-thermal.jpg (the same as a white-hot thermal camera sees it: the sky dark)
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "app"
W, H = 1920, 1080
SKY_LOWEST = 0.35  # no sky below this part of the cut


def colour(photo: QImage) -> QImage:
    scaled = photo.scaledToWidth(W, Qt.SmoothTransformation) if photo.width() != W else photo
    return scaled.copy(QRect(0, 0, W, H)).convertToFormat(QImage.Format_RGB32)


def sky(picture: QImage) -> QImage:
    """The sky as a mask: blue or white, reached from the top edge; a gap between tree tops counts too."""
    height = int(H * SKY_LOWEST)
    raw, line = bytes(picture.constBits()), picture.bytesPerLine()  # Format_RGB32: B, G, R, unused
    seen = bytearray(W * height)
    todo = [(x, 0) for x in range(W)]
    while todo:
        x, y = todo.pop()
        if not (0 <= x < W and 0 <= y < height) or seen[y * W + x]:
            continue
        blue, green, red = raw[y * line + x * 4 : y * line + x * 4 + 3]
        slack = 14 if blue > 190 else 4  # a cloud may be a little yellow, a sunlit tree is much greener
        if blue < 115 or blue < green - slack or blue < red - slack:
            continue
        seen[y * W + x] = 255
        for step in (1, 12):  # 12: over a branch or a trunk
            todo += ((x + step, y), (x - step, y), (x, y + step), (x, y - step))
    return QImage(bytes(seen), W, height, W, QImage.Format_Alpha8).copy()


def thermal(picture: QImage) -> QImage:
    grey = picture.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_RGB32)
    mask = sky(picture)
    cold = QImage(mask.size(), QImage.Format_ARGB32_Premultiplied)
    cold.fill(QColor(0, 0, 0, 205))  # a cold sky is dark to a thermal camera
    p = QPainter(cold)
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.drawImage(0, 0, mask)
    p.end()
    p = QPainter(grey)
    p.drawImage(0, 0, cold)
    p.end()
    return grey


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    QGuiApplication.instance() or QGuiApplication(argv[:1] + ["-platform", "offscreen"])
    photo = QImage(argv[1])
    if photo.isNull() or photo.height() * W < H * photo.width():
        print(f"не вдалося прочитати фото {argv[1]} (або воно вужче за 16:9)")
        return 1
    picture = colour(photo)
    for image, name in ((picture, "setup-field.jpg"), (thermal(picture), "setup-field-thermal.jpg")):
        out = APP / name
        if not image.save(str(out), "JPG", 84):
            print(f"не вдалося записати {out}")
            return 1
        print(f"{out.relative_to(ROOT)}: {out.stat().st_size // 1024} КБ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
