"""Builds src/app/fonts: the open-licence fonts the flight controller's OSD can be drawn with (owner, 2026-12-08).

Only fonts under the SIL Open Font License 1.1 (embedding and redistribution allowed), each licence kept next to
it (src/app/fonts/LICENSES.md lists them). Nothing is taken from DJI's or Walksnail's own fonts: «у стилі DJI» /
«у стилі Walksnail» are open fonts of a similar look.

    pip install fonttools
    python tools/build_osd_fonts.py

Every source is pinned (google/fonts commit, DSEG release) and checked by SHA-256. Variable fonts are cut to one
static weight; the symbol fonts (Noto) are cut to the Unicode blocks the OSD signs use (osd_symbols), so the
package stays small. A sign missing from every font is caught by test_osd_fonts.py: add its block here.
"""

from __future__ import annotations

import hashlib
import io
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "app" / "fonts"
GOOGLE = "https://raw.githubusercontent.com/google/fonts/1179807583d55291a13604e30b6affd988d08bb4/ofl/"
DSEG_ZIP = "https://github.com/keshikan/DSEG/releases/download/v0.46/fonts-DSEG_v046.zip"
DSEG_SHA = "a6c2f43520971ca8067262e78d49025e605f749bf716ec5394bad9a0ee1c238c"

# (source, SHA-256, output file, weight to cut a variable font at or None, subset ranges or None, licence source)
FONTS = (
    (
        GOOGLE + "nunito/Nunito%5Bwght%5D.ttf",
        "bb55a5ca5c2042335b3991af27c4d0705d0ef41cac6164ac737fd8f2a1e85207",
        "Nunito-ExtraBold.ttf",
        800,
        None,
        GOOGLE + "nunito/OFL.txt",
    ),
    (
        GOOGLE + "barlow/Barlow-SemiBold.ttf",
        "86577cb32f8abe3673db53ca0f4221e6856751a4f6730c867e00f720f8bb1fc5",
        "Barlow-SemiBold.ttf",
        None,
        None,
        GOOGLE + "barlow/OFL.txt",
    ),
    (
        GOOGLE + "jetbrainsmono/JetBrainsMono%5Bwght%5D.ttf",
        "48715a42ec242c21e9f02692891e147d022299a52e48d5e413e1a942193ffeda",
        "JetBrainsMono-ExtraBold.ttf",
        800,
        None,
        GOOGLE + "jetbrainsmono/OFL.txt",
    ),
)
# The symbols no text font has (arrows, blocks, the plane, the flag …): cut to these blocks.
SYMBOL_BLOCKS = (
    (0x20, 0x7E),
    (0xA0, 0xFF),
    (0x370, 0x3FF),  # Greek (Σ, Ω)
    (0x2010, 0x206F),  # punctuation (–, •)
    (0x2190, 0x21FF),  # arrows
    (0x2200, 0x22FF),  # maths (⊘)
    (0x2300, 0x23FF),  # technical (⌂, ⏻, ⏳)
    (0x2500, 0x25FF),  # box drawing, blocks, shapes
    (0x2600, 0x27BF),  # symbols, dingbats (⚑, ⚠, ✈, ✛)
    (0x2B00, 0x2BFF),  # more arrows
)
SYMBOLS = (
    (
        GOOGLE + "notosansmath/NotoSansMath-Regular.ttf",
        "3f495fe933c06786e4d5f6d86b8ee70b6753a68ee3b9d87528726de0f6e2c47d",
        "NotoSansMath-OsdSymbols.ttf",
        None,
        SYMBOL_BLOCKS,
        GOOGLE + "notosansmath/OFL.txt",
    ),
    (
        GOOGLE + "notosanssymbols2/NotoSansSymbols2-Regular.ttf",
        "7d5fb73b7ca67a6798101741f5d280a3d016a56a197afcd4199dbb57b4b82a21",
        "NotoSansSymbols2-OsdSymbols.ttf",
        None,
        SYMBOL_BLOCKS,
        GOOGLE + "notosanssymbols2/OFL.txt",
    ),
    (
        GOOGLE + "notosanssymbols/NotoSansSymbols%5Bwght%5D.ttf",
        "f7e7e04b4a24b6c78893d50cbfd2b2f6cae49617ab047bfef668d252adb128f7",
        "NotoSansSymbols-OsdSymbols.ttf",
        700,
        SYMBOL_BLOCKS,
        GOOGLE + "notosanssymbols/OFL.txt",
    ),
)
LICENCE_NAMES = {
    "Nunito-ExtraBold.ttf": "OFL-Nunito.txt",
    "Barlow-SemiBold.ttf": "OFL-Barlow.txt",
    "JetBrainsMono-ExtraBold.ttf": "OFL-JetBrainsMono.txt",
    "NotoSansMath-OsdSymbols.ttf": "OFL-NotoSansMath.txt",
    "NotoSansSymbols2-OsdSymbols.ttf": "OFL-NotoSansSymbols2.txt",
    "NotoSansSymbols-OsdSymbols.ttf": "OFL-NotoSansSymbols.txt",
}


def fetch(url: str, sha: str | None = None) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as reply:
        data = reply.read()
    if sha and hashlib.sha256(data).hexdigest() != sha:
        sys.exit(f"SHA-256 differs: {url}")
    return data


def build(data: bytes, weight, blocks, target: Path):
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer

    font = TTFont(io.BytesIO(data))
    if weight is not None:
        font = instancer.instantiateVariableFont(font, {"wght": weight}, updateFontNames=False)
        font["OS/2"].usWeightClass = weight
    if blocks:
        options = subset.Options()
        options.layout_features = ["*"]
        options.name_IDs = ["*"]
        options.notdef_outline = True
        subsetter = subset.Subsetter(options)
        subsetter.populate(unicodes=[c for low, high in blocks for c in range(low, high + 1)])
        subsetter.subset(font)
    font.save(str(target))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for url, sha, name, weight, blocks, licence in FONTS + SYMBOLS:
        build(fetch(url, sha), weight, blocks, OUT / name)
        (OUT / LICENCE_NAMES[name]).write_bytes(fetch(licence))
        print("✓", name)
    with zipfile.ZipFile(io.BytesIO(fetch(DSEG_ZIP, DSEG_SHA))) as archive:
        base = "fonts-DSEG_v046/"
        # Unchanged (the name «DSEG» is reserved by its licence: a changed copy would need another name).
        (OUT / "DSEG14Classic-Bold.ttf").write_bytes(archive.read(base + "DSEG14-Classic/DSEG14Classic-Bold.ttf"))
        (OUT / "OFL-DSEG.txt").write_bytes(archive.read(base + "DSEG-LICENSE.txt"))
    print("✓ DSEG14Classic-Bold.ttf")
    shutil.rmtree(OUT / "__pycache__", ignore_errors=True)


if __name__ == "__main__":
    main()
