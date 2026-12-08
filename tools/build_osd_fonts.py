"""Builds src/app/fonts: the flight controllers' REAL OSD fonts the station draws their OSD with (owner, 2026-12-08:
«шрифти не оригінальні, а придумані» → glyph sheets like the goggles use, never look-alike TTF fonts).

    python tools/build_osd_fonts.py            # fetch the pinned files into src/app/fonts
    python tools/build_osd_fonts.py --hashes   # print the SHA-256 of every source (only when moving a pin)

* Analogue fonts (MAX7456 `.mcm`, 12×18 glyphs) from the firmwares' own projects, copied UNCHANGED: Betaflight
  (betaflight-app, formerly betaflight-configurator, resources/osd/2), INAV (inav-configurator,
  resources/osd/analogue, 512 glyphs) and ArduPilot (libraries/AP_OSD/fonts). All three projects are GPL-3.0: the
  files are separate data the station reads, shipped with the licence text (fonts/GPL-3.0.txt).
* HD fonts (24×36 and 36×54 glyphs, colour) of the HDZero goggles' own firmware (hd-zero/hdzero-goggle,
  mkapp/app/resource/OSD/FC, MIT licence): one set per firmware (BTFL / INAV / ARDU). The BMPs are stored as PNG
  (lossless: the same pixels, the goggles' grey 127,127,127 background kept; osd_fonts treats it as transparent),
  so the package stays small.
* INAV's own HD font (inav-configurator resources/osd/digital/default, GPL-3.0): one PNG per glyph (or per run of
  glyphs, «008-009.png» / «472_511.png»: glyphs side by side, rows of them) in folders 24x36 and 36x54. Composed
  here into sheets like the goggles' (one glyph wide, 512 high: Walksnail / msp-osd layout), the glyphs' pixels
  unchanged; a code without a picture stays empty. Fetched by git (sparse, the pinned commit).

Every source is pinned to a commit and checked by SHA-256.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "app" / "fonts"
RAW = "https://raw.githubusercontent.com/"
BETAFLIGHT = RAW + "betaflight/betaflight-app/9cdacafff0dbd5a3860afd13e2ddccb37c05007c/"
INAV = RAW + "iNavFlight/inav-configurator/923c4c4fc631eb88f0053c80f0cb39555adf7cbd/"
ARDUPILOT = RAW + "ArduPilot/ardupilot/4f5b0a9a9f6f782c64b7ae80e8afc218a45e7ce3/"
HDZERO = RAW + "hd-zero/hdzero-goggle/e98fd94302089f6274b74ab918ed500d01c3cb7e/"

# (source, SHA-256, output file under fonts/, convert BMP → PNG)
FILES = (
    (BETAFLIGHT + "resources/osd/2/default.mcm", "", "betaflight/default.mcm", False),
    (BETAFLIGHT + "resources/osd/2/bold.mcm", "", "betaflight/bold.mcm", False),
    (BETAFLIGHT + "resources/osd/2/large.mcm", "", "betaflight/large.mcm", False),
    (BETAFLIGHT + "resources/osd/2/clarity.mcm", "", "betaflight/clarity.mcm", False),
    (BETAFLIGHT + "resources/osd/2/impact.mcm", "", "betaflight/impact.mcm", False),
    (BETAFLIGHT + "resources/osd/2/vision.mcm", "", "betaflight/vision.mcm", False),
    (INAV + "resources/osd/analogue/default.mcm", "", "inav/default.mcm", False),
    (INAV + "resources/osd/analogue/bold.mcm", "", "inav/bold.mcm", False),
    (INAV + "resources/osd/analogue/clarity.mcm", "", "inav/clarity.mcm", False),
    (INAV + "resources/osd/analogue/vision.mcm", "", "inav/vision.mcm", False),
    (ARDUPILOT + "libraries/AP_OSD/fonts/clarity.mcm", "", "ardupilot/clarity.mcm", False),
    (ARDUPILOT + "libraries/AP_OSD/fonts/clarity_medium.mcm", "", "ardupilot/clarity_medium.mcm", False),
    (ARDUPILOT + "libraries/AP_OSD/fonts/bfstyle.mcm", "", "ardupilot/bfstyle.mcm", False),
    (ARDUPILOT + "libraries/AP_OSD/fonts/bold.mcm", "", "ardupilot/bold.mcm", False),
    (HDZERO + "mkapp/app/resource/OSD/FC/BTFL_000.bmp", "", "hdzero/BTFL_000.png", True),
    (HDZERO + "mkapp/app/resource/OSD/FC/BTFL_FHD_000.bmp", "", "hdzero/BTFL_FHD_000.png", True),
    (HDZERO + "mkapp/app/resource/OSD/FC/INAV_000.bmp", "", "hdzero/INAV_000.png", True),
    (HDZERO + "mkapp/app/resource/OSD/FC/INAV_FHD_000.bmp", "", "hdzero/INAV_FHD_000.png", True),
    (HDZERO + "mkapp/app/resource/OSD/FC/ARDU_000.bmp", "", "hdzero/ARDU_000.png", True),
    (HDZERO + "mkapp/app/resource/OSD/FC/ARDU_FHD_000.bmp", "", "hdzero/ARDU_FHD_000.png", True),
    (BETAFLIGHT + "LICENSE", "", "GPL-3.0.txt", False),
    (HDZERO + "LICENSE", "", "hdzero/LICENSE-MIT.txt", False),
)
# The pins (SHA-256 of each source as fetched), by output file.
SHA = {
    "betaflight/default.mcm": "d3b122c5da7fe83fc10f70ee49817b9d4f4251fc2529146b8294424782b442f6",
    "betaflight/bold.mcm": "fa2291ade88ef76912ae7f2bdf0eb23223b8d9c78b4b586501fe5ec779058614",
    "betaflight/large.mcm": "4530b7415bb5890c40d27dce87fed5539a640533ebdb58ec2ac3559a8dc39cb8",
    "betaflight/clarity.mcm": "0aa7b52c948cec4c73cfb4fa46e066cfdcb2418b7e3bcfc2e498a60b9ba5644c",
    "betaflight/impact.mcm": "5394b0052d1e2e7365e6b286cb1930101e9e0411fb36450adc8f409eefb51474",
    "betaflight/vision.mcm": "d22b4fc3607d8c238df0340af1ea0cad28bc0b9ab8929ef1a3aa0d0e938b04be",
    "inav/default.mcm": "89e4643b168e3205a482d7ac2faaef0dfe0fa08ca0fd0c449b017be3d383d50b",
    "inav/bold.mcm": "c87ea717621d437c3f1c5cb4feb6b4df2c27225c707723024bc104e1fa3e49f2",
    "inav/clarity.mcm": "f21c4e68193b6fe04cfe9d8c52da38ff0acd681d2d5a40cd895b688bdfa400aa",
    "inav/vision.mcm": "a3d638927441bbe65edd2db17b91d0107dfa0f221557fcbc12d3bab0bdfb8735",
    "ardupilot/clarity.mcm": "0d005482427b9c071375f90c3530765099f1685bf4cf3c2de33349d79d180047",
    "ardupilot/clarity_medium.mcm": "15204a461d624ce606e4c2d2b7c4247d6c8d082f3c8f33298f8a3830a7168983",
    "ardupilot/bfstyle.mcm": "6d62e798a33e68b482266a0e9b2c59d13934647da4bb56269ad7eb3f576189d6",
    "ardupilot/bold.mcm": "6dda1430c26884ac74e6e13abaf427eabd044b06ac9949b50e0d089a79fb8c2c",
    "hdzero/BTFL_000.png": "638d38c499f3a795e582541106500e637a93659d927609cf3603f172d04c2f68",
    "hdzero/BTFL_FHD_000.png": "a7922d9fe19612f866f65d944b8a65d6995b5a656ceb165e05d2c146c559708b",
    "hdzero/INAV_000.png": "cbf83f892080d8b3345f8a35390a0dfb38bfc8c79bb62ecdb57fc6cd749377a1",
    "hdzero/INAV_FHD_000.png": "8333077cdd701dfa05af0dceba92a9d5fcc1c6675d030fcd2a23cca6d0a8bf76",
    "hdzero/ARDU_000.png": "0d646f6a52230b6b9c6ea6ba15c382bc0ba02dd30c609b20aea17770a125fbd4",
    "hdzero/ARDU_FHD_000.png": "0f8d0c1c40ba625d9985c7454a5f69da36f4b78e40dc58a0d85854ff5b09b426",
    "GPL-3.0.txt": "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
    "hdzero/LICENSE-MIT.txt": "2a987a3cdc28c12a16d7ce3c38d3187ec4ff6c5440681a2f884df04a6e7e546b",
}


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as reply:
        return reply.read()


def to_png(data: bytes) -> bytes:
    """A BMP as a PNG with the very same pixels (Qt; no other dependency)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage

    image = QImage.fromData(QByteArray(data), "BMP").convertToFormat(QImage.Format_RGB888)
    if image.isNull():
        sys.exit("not a BMP")
    out = QByteArray()
    buffer = QBuffer(out)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG", 0)  # 0 = smallest file (lossless anyway)
    buffer.close()
    return bytes(out)


INAV_REPO = "https://github.com/iNavFlight/inav-configurator.git"
INAV_COMMIT = "c0fa4d37251a8dc61a25311bf240dedde6173a0f"
INAV_HD_DIR = "resources/osd/digital/default"
INAV_HD_GLYPHS = 512
# SHA-256 over every source glyph file (sorted «size/name» + its bytes) of the pinned commit.
INAV_HD_SHA = "b6f9fda118ce88a734593ad0e3c8a5bfb38145f5bfc04a569e6067b476743c7a"


def _inav_sources(workdir: Path) -> Path:
    import subprocess

    def git(*args):
        subprocess.run(["git", *args], cwd=workdir, check=True, capture_output=True)

    workdir.mkdir(parents=True, exist_ok=True)
    git("init", "-q")
    git("remote", "add", "origin", INAV_REPO)
    git("sparse-checkout", "set", "--no-cone", INAV_HD_DIR)
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", INAV_COMMIT)
    git("checkout", "-q", "FETCH_HEAD")
    return workdir / INAV_HD_DIR


def _range(stem: str):
    parts = stem.replace("_", "-").split("-")
    first, last = int(parts[0]), int(parts[-1])
    return first, last


def compose_inav_hd(root: Path, size: str):
    """One sheet (gw × gh·512, transparent) from INAV's per-glyph pictures of one size (e.g. «24x36»)."""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QImage, QPainter

    gw, gh = (int(v) for v in size.split("x"))
    sheet = QImage(gw, gh * INAV_HD_GLYPHS, QImage.Format_ARGB32)
    sheet.fill(0)
    painter = QPainter(sheet)
    painter.setCompositionMode(QPainter.CompositionMode_Source)
    for path in sorted((root / size).glob("*.png")):
        first, last = _range(path.stem)
        image = QImage(str(path)).convertToFormat(QImage.Format_ARGB32)
        per_row = image.width() // gw
        if image.isNull() or per_row < 1 or per_row * (image.height() // gh) < last - first + 1:
            sys.exit(f"unexpected glyph picture {size}/{path.name}")
        for n, code in enumerate(range(first, last + 1)):
            if code >= INAV_HD_GLYPHS:
                break
            row, col = divmod(n, per_row)
            painter.drawImage(0, code * gh, image.copy(QRect(col * gw, row * gh, gw, gh)))
    painter.end()
    return sheet


def build_inav_hd(hashes: bool):
    import tempfile

    from PySide6.QtGui import QGuiApplication

    QGuiApplication.instance() or QGuiApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        root = _inav_sources(Path(tmp))
        digest = hashlib.sha256()
        for path in sorted(root.rglob("*.png"), key=lambda p: p.relative_to(root).as_posix()):
            digest.update(path.relative_to(root).as_posix().encode() + b"|" + path.read_bytes())
        if hashes:
            print(f'INAV_HD_SHA = "{digest.hexdigest()}"')
            return
        if digest.hexdigest() != INAV_HD_SHA:
            sys.exit("SHA-256 of INAV's HD glyphs differs")
        for size in ("24x36", "36x54"):
            target = OUT / "inav" / f"hd_{size}.png"
            target.parent.mkdir(parents=True, exist_ok=True)
            compose_inav_hd(root, size).save(str(target), "PNG", 0)
            print("✓", target.relative_to(OUT).as_posix())


def main():
    hashes = "--hashes" in sys.argv
    build_inav_hd(hashes)
    for url, _unused, name, convert in FILES:
        data = fetch(url)
        digest = hashlib.sha256(data).hexdigest()
        if hashes:
            print(f'    "{name}": "{digest}",')
            continue
        if SHA.get(name) != digest:
            sys.exit(f"SHA-256 differs: {url}")
        target = OUT / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(to_png(data) if convert else data)
        print("✓", name)


if __name__ == "__main__":
    main()
