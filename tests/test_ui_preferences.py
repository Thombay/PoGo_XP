from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from webapp.app import (
    UI_PREF_DASHBOARD_GAP_LEADER_BY_GROUP,
    UI_PREF_DASHBOARD_WINDOW_DAYS,
    load_saved_dashboard_gap_leader,
    load_saved_dashboard_window_days,
    load_ui_preferences,
    normalize_dashboard_window_days,
    save_dashboard_gap_leader,
    save_dashboard_window_days,
)


class UiPreferencesTest(unittest.TestCase):
    def test_normalize_dashboard_window_days_restricts_to_supported_values(self):
        self.assertEqual(normalize_dashboard_window_days("7d", fallback=30), 7)
        self.assertEqual(normalize_dashboard_window_days("30", fallback=7), 30)
        self.assertEqual(normalize_dashboard_window_days("14d", fallback=30), 30)
        self.assertEqual(normalize_dashboard_window_days("overall", fallback=30), "overall")
        self.assertEqual(normalize_dashboard_window_days("Overall", fallback=7), "overall")
        self.assertEqual(normalize_dashboard_window_days("14d", fallback="overall"), "overall")

    def test_dashboard_window_days_round_trip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "ui_preferences.json"
            self.assertEqual(load_saved_dashboard_window_days(30, path=path), 30)

            save_dashboard_window_days(7, path=path)

            prefs = load_ui_preferences(path)
            stored_window = prefs.get(UI_PREF_DASHBOARD_WINDOW_DAYS)
            self.assertEqual(stored_window, 7)
            self.assertIsInstance(stored_window, int)
            self.assertNotIsInstance(stored_window, str)
            self.assertEqual(load_saved_dashboard_window_days(30, path=path), 7)

            save_dashboard_window_days("overall", path=path)

            prefs = load_ui_preferences(path)
            stored_overall = prefs.get(UI_PREF_DASHBOARD_WINDOW_DAYS)
            self.assertEqual(stored_overall, "overall")
            self.assertIsInstance(stored_overall, str)
            self.assertEqual(load_saved_dashboard_window_days(30, path=path), "overall")

    def test_dashboard_gap_leader_round_trip_by_group(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "ui_preferences.json"

            self.assertIsNone(load_saved_dashboard_gap_leader("global:All", ["Thombay"], path=path))
            save_dashboard_gap_leader("global:All", "Cerius", path=path)
            save_dashboard_gap_leader("personal:Ich", "Thombay", path=path)

            prefs = load_ui_preferences(path)
            self.assertEqual(
                prefs.get(UI_PREF_DASHBOARD_GAP_LEADER_BY_GROUP),
                {"global:All": "Cerius", "personal:Ich": "Thombay"},
            )
            self.assertEqual(load_saved_dashboard_gap_leader("global:All", ["Cerius", "Thombay"], path=path), "Cerius")
            self.assertEqual(load_saved_dashboard_gap_leader("personal:Ich", ["Thombay"], path=path), "Thombay")
            self.assertIsNone(load_saved_dashboard_gap_leader("global:All", ["Thombay"], path=path))


if __name__ == "__main__":
    unittest.main()
