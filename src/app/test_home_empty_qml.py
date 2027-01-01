"""The home screen with no camera on it (bench 2.1.54): the words name what is really known."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

import test_home_connection_qml as base

HEAD = base.SCRIPT[: base.SCRIPT.index("    def check():")]
TAIL = base.SCRIPT[base.SCRIPT.index("    return original_single_shot(delay, verify)") :]

CHECK = r"""    def check():
        callback()
        app = QGuiApplication.instance()
        window = next(w for w in app.topLevelWindows() if w.objectName() == '' and w.property('connected') is not None and w.property('primaryDetached') is not None)
        for _ in range(15):
            app.processEvents()
        def texts(item, out):
            if item.isVisible() and isinstance(item.property('text'), str):
                out.append(item.property('text'))
            for sub in item.childItems():
                texts(sub, out)
            return out
        said = ' | '.join(texts(one(window, 'homeEmptyCard'), []))
        shot = os.environ.get('UH_SCREENSHOT_HOME')
        if shot:
            window.grabWindow().save(shot)
        banner = one(window, 'homePasswordsUnsaved').property('visible')
        (root / 'seen.json').write_text(json.dumps({'said': said, 'banner': banner}), encoding='utf-8')
        (root / 'home-connection-tested').write_text('ok')
        window.setProperty('closingDown', True)  # a programmatic quit never asks «Вийти?»
        app.quit()
"""


def seen(state):
    """state: the one camera's onboardingState, None = no device at all. A password newer than any copy in both."""
    script = HEAD.replace(
        "import firmware_pin",
        "import camera_passwords, firmware_pin\ncamera_passwords.CameraPasswords.newest_change = lambda self: 2**40",
    )
    if state is None:
        script = script.replace(
            "c.execute('INSERT INTO devices VALUES", "(lambda *a: None)('INSERT INTO devices VALUES"
        )
        script = script.replace(
            "c.execute('INSERT INTO streams VALUES", "(lambda *a: None)('INSERT INTO streams VALUES"
        )
    else:
        script = script.replace("'onboardingState': 'ready'", f"'onboardingState': '{state}'")
    script += CHECK + TAIL
    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LOCALAPPDATA=temp, PYTHONIOENCODING="utf-8")
        if sys.platform == "win32":
            env["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
        result = subprocess.run(
            [sys.executable, "-c", script, temp],
            cwd=str(Path(__file__).parent),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads((Path(temp) / "seen.json").read_text(encoding="utf-8"))


def test_no_devices_no_talk_of_passwords_to_copy():
    got = seen(None)
    assert "Пристроїв ще не додано" in got["said"], got
    assert got["banner"] is False, "nothing is listed whose password a copy could hold"


@pytest.mark.parametrize("state", ["found", "pending-firmware", "pending-video"])
def test_a_camera_that_is_not_added_is_not_said_to_be_checked(state):
    got = seen(state)
    # The station does not even look for it from this screen: it may be off or in the group's network.
    assert "проходить перевірку" not in got["said"], got
    assert "Камеру ще не додано" in got["said"] and "Увімкніть" in got["said"], got
    assert got["banner"] is True, "a camera is listed: its password is to be copied"
