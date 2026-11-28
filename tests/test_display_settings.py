import os
import unittest
from unittest.mock import patch

from display_settings import CountdownStyle


class CountdownStyleTests(unittest.TestCase):
    def test_defaults_work_without_optional_environment_settings(self):
        with patch.dict(os.environ, {}, clear=True):
            style = CountdownStyle.from_env()
        self.assertEqual(style, CountdownStyle())
        self.assertEqual(style.colors(2, "DD"), ("#FF4C4C", "#111827"))
        self.assertEqual(style.colors(4, "SD"), ("#FFD54F", "#111827"))
        self.assertEqual(style.colors(7, "DD"), ("#79C9FF", "#12442D"))
        self.assertEqual(style.colors(8, "SD"), ("#FFFFFF", "#142B60"))

    def test_custom_thresholds_and_inks_follow_the_displayed_minutes(self):
        settings = {
            "RED_MAX_MINUTES": "0",
            "YELLOW_MAX_MINUTES": "2",
            "BLUE_MAX_MINUTES": "5",
            "COUNTDOWN_RED_BG": "#AA0000",
            "COUNTDOWN_YELLOW_BG": "#FFFF00",
            "COUNTDOWN_BLUE_BG": "#0099FF",
            "COUNTDOWN_WHITE_BG": "#00FF99",
            "COUNTDOWN_INK": "#111111",
            "SINGLE_DECK_INK": "#222222",
            "DOUBLE_DECK_INK": "#333333",
        }
        with patch.dict(os.environ, settings, clear=True):
            style = CountdownStyle.from_env()
        for minutes, bus_type, background, ink in (
            (0, "DD", "#AA0000", "#111111"),
            (1, "SD", "#FFFF00", "#111111"),
            (2, "DD", "#FFFF00", "#111111"),
            (3, "SD", "#0099FF", "#222222"),
            (5, "DD", "#0099FF", "#333333"),
            (6, "DD", "#00FF99", "#333333"),
            (12, "Other", "#00FF99", "#111111"),
        ):
            with self.subTest(minutes=minutes):
                self.assertEqual(style.colors(minutes, bus_type), (background, ink))

    def test_one_override_preserves_unspecified_settings(self):
        with patch.dict(os.environ, {"COUNTDOWN_BLUE_BG": "#abcdef"}, clear=True):
            style = CountdownStyle.from_env()
        self.assertEqual(style.colors(5, "DD")[0].lower(), "#abcdef")
        self.assertEqual(style.colors(4, "DD"), ("#FFD54F", "#111827"))
        self.assertEqual(style.colors(8, "DD"), ("#FFFFFF", "#12442D"))

    def test_existing_green_band_settings_migrate_to_white(self):
        for env, expected in (
            ({"COUNTDOWN_GREEN_BG": "#78D99A"}, "#FFFFFF"),
            ({"COUNTDOWN_GREEN_BG": " #78d99a "}, "#FFFFFF"),
            ({"COUNTDOWN_GREEN_BG": "#91C7DB"}, "#91C7DB"),
            ({"COUNTDOWN_GREEN_BG": "#91C7DB", "COUNTDOWN_WHITE_BG": "#78D99A"}, "#78D99A"),
            ({"COUNTDOWN_GREEN_BG": "invalid", "COUNTDOWN_WHITE_BG": "#FAFAFA"}, "#FAFAFA"),
        ):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                self.assertEqual(CountdownStyle.from_env().colors(8, "DD"), (expected, "#12442D"))

    def test_invalid_settings_identify_the_key_without_echoing_the_value(self):
        for key, value in (
            ("RED_MAX_MINUTES", "-1"),
            ("YELLOW_MAX_MINUTES", "2"),
            ("BLUE_MAX_MINUTES", "3"),
            ("RED_MAX_MINUTES", "2.5"),
            ("YELLOW_MAX_MINUTES", "private-example"),
            ("COUNTDOWN_BLUE_BG", "#12F"),
            ("DOUBLE_DECK_INK", "abcdef"),
            ("COUNTDOWN_WHITE_BG", "private-example"),
            ("COUNTDOWN_GREEN_BG", "private-example"),
        ):
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}, clear=True):
                with self.assertRaisesRegex(ValueError, key) as error:
                    CountdownStyle.from_env()
                self.assertNotIn("private-example", str(error.exception))


if __name__ == "__main__":
    unittest.main()
