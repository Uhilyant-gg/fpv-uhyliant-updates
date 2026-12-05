"""Makes the pictures behind «Налаштування польотного екрана» from a photo: a drone's view of a harvested field
under a cloudy blue sky (owner, 2026-12-05: «знайди нормальне готове фото без ліцензії», «Поле з дрона»).

Source: «Harvest (20200724-NRCS-LSC-0043).jpg», U.S. Department of Agriculture photo, public domain (a work of
the U.S. federal government), https://commons.wikimedia.org/wiki/File:Harvest_(20200724-NRCS-LSC-0043).jpg
(used: the 1920 px copy Commons gives). No licence to name.

    python tools/build_setup_background.py <the 1920 px photo>
        → src/app/setup-field.jpg (1920×1080, the top of the photo: sky, horizon, the combine whole)
        → src/app/setup-field-thermal.jpg (the same as a white-hot thermal camera sees it: the sky dark)
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "app"
W, H = 1920, 1080
HORIZON = 0.28  # where the photo's horizon lies, from the top of the cut


def colour(photo: QImage) -> QImage:
    scaled = photo.scaledToWidth(W) if photo.width() != W else photo
    return scaled.copy(QRect(0, 0, W, H)).convertToFormat(QImage.Format_RGB32)


def thermal(picture: QImage) -> QImage:
    grey = picture.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_RGB32)
    p = QPainter(grey)
    sky = QLinearGradient(0, 0, 0, H * HORIZON)
    sky.setColorAt(0, QColor(0, 0, 0, 225))  # a cold sky is dark to a thermal camera
    sky.setColorAt(1, QColor(0, 0, 0, 150))
    p.fillRect(QRectF(0, 0, W, H * HORIZON), sky)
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
