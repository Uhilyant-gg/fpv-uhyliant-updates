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
