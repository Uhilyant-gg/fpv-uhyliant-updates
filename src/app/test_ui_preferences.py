import json
import tempfile
import unittest
from pathlib import Path

from ui_preferences import DEFAULT_THEME, UiPreferences, load_theme, save_theme


class UiPreferencesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "ui-preferences.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_dark_is_the_default_when_nothing_is_saved(self):
        self.assertEqual(DEFAULT_THEME, "dark")
        self.assertEqual(load_theme(self.path), "dark")
        self.assertEqual(UiPreferences(self.path).theme, "dark")

    def test_invalid_or_broken_file_falls_back_to_dark(self):
        for content in ("not json", json.dumps({"theme": "pink"}), json.dumps(["light"])):
            with self.subTest(content=content):
                self.path.write_text(content, encoding="utf-8")
                self.assertEqual(load_theme(self.path), "dark")

    def test_choice_survives_restart(self):
        prefs = UiPreferences(self.path)
        seen = []
        prefs.changed.connect(lambda: seen.append(prefs.theme))
        self.assertTrue(prefs.setTheme("light"))
        self.assertEqual(seen, ["light"])
        self.assertEqual(UiPreferences(self.path).theme, "light")
        prefs.toggleTheme()
        self.assertEqual(UiPreferences(self.path).theme, "dark")

    def test_unknown_theme_is_rejected_without_change(self):
        prefs = UiPreferences(self.path)
        self.assertFalse(prefs.setTheme("neon"))
        self.assertEqual(prefs.theme, "dark")
        self.assertFalse(self.path.exists())
        with self.assertRaises(ValueError):
            save_theme(self.path, "neon")


if __name__ == "__main__":
    unittest.main()


def test_the_screen_is_remembered_with_only_known_safe_values(tmp_path):
    """Owner, 2026-12-08: the station remembers everything (UI_KEYS); nothing else gets into the file."""
    from ui_preferences import load

    path = tmp_path / "ui-preferences.json"
    prefs = UiPreferences(path)
    assert prefs.remember("flightBarHidden", True)
    assert prefs.remember("openSheets", ["hardwarePopup", "connectionPopup"])
    assert prefs.rememberTab("Налаштування станції", "video")
    assert prefs.remember("archiveFilter", "lost")
    assert not prefs.remember("broadcastLive", True), "an unknown key is refused"
    assert not prefs.remember("flightBarHidden", "yes"), "a wrong type is refused"
    again = UiPreferences(path)
    assert again.ui == {
        "flightBarHidden": True,
        "openSheets": ["hardwarePopup", "connectionPopup"],
        "hubTabs": {"Налаштування станції": "video"},
        "archiveFilter": "lost",
    }
    path.write_text(
        json.dumps({"theme": "dark", "ui": {"openSheets": "x", "controlOverIp": True, "mainDetached": True}})
    )
    assert load(path)["ui"] == {"mainDetached": True}, "only known keys of the right type come back"
