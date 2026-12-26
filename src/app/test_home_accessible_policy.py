"""Home screen (audit 2.6/2.7): every Button names itself for the screen reader (a Button's `text` does not become its
name there: «Зберегти копію» and «Додати пристрій» had none), and every custom background shows keyboard focus."""

import re
from pathlib import Path

HOME = (Path(__file__).resolve().parent / "HomePanel.qml").read_text(encoding="utf-8")


def _blocks(source, types=("Button", "PrimaryButton", "ToolButton")):
    for match in re.finditer(r"(?<![\w.])(" + "|".join(types) + r")\s*\{", source):
        depth, i = 1, match.end()
        while depth and i < len(source):
            depth += {"{": 1, "}": -1}.get(source[i], 0)
            i += 1
        yield source[match.end() : i - 1]


def _own_part(block):
    """The block without its nested {...} (children, backgrounds, handlers)."""
    previous = None
    while previous != block:
        previous = block
        block = re.sub(r"\{[^{}]*\}", "", block)
    return block


def test_every_button_has_an_accessible_name():
    bad = []
    for block in _blocks(HOME):
        own = _own_part(block)
        if "Accessible.name" not in own:
            bad.append(own.strip()[:80])
    assert not bad, bad


def test_custom_backgrounds_show_keyboard_focus():
    # Buttons that replace `background` must reflect visualFocus, or Tab goes nowhere visible.
    missing = []
    for block in _blocks(HOME):
        if re.search(r"background\s*:\s*Rectangle", _own_part(block)) and "visualFocus" not in block:
            missing.append(re.sub(r"\s+", " ", block.strip())[:80])
    # Allowed: the popup-confirm buttons whose look is the default (none now) — the list must stay empty.
    assert not missing, missing
