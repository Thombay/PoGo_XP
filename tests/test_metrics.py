from __future__ import annotations

import unittest

import pandas as pd

from webapp.metrics import (
    WINDOW_OVERALL,
    build_activity_pace_list,
    build_cumulative_gain_df,
    compute_player_kpis_30d,
    compute_player_kpis_window,
    compute_player_windows,
    is_overall_window,
    metric_suffix,
    recent_gain_table_from_metrics,
    window_label,
    xp_at,
)


def _df(rows: list[tuple[str, str, float]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["Date", "Spieler", "Total XP"])


class MetricsTest(unittest.TestCase):
    def test_window_specific_columns_for_7d(self):
        rows = [
            ("2026-01-01", "A", 0),
            ("2026-01-08", "A", 700),
            ("2026-01-15", "A", 1400),
            ("2026-01-22", "A", 2100),
        ]
        xp_df = _df(rows)
        xp_df["Date"] = pd.to_datetime(xp_df["Date"], errors="coerce")
        metrics = compute_player_kpis_window(xp_df, window_days=7, baseline_min_windows=1)
        self.assertIn("xp_gain_7d", metrics.columns)
        self.assertIn("xp_per_day_7d", metrics.columns)
        self.assertIn("eligible_7d", metrics.columns)
        self.assertNotIn("xp_gain_30d", metrics.columns)
        self.assertTrue(bool(metrics.iloc[0]["eligible_7d"]))

        gain = recent_gain_table_from_metrics(metrics, window_days=7)
        self.assertFalse(gain.empty)
        self.assertEqual(str(gain.iloc[0]["Spieler"]), "A")

    def test_increasing_series_has_no_declines(self):
        rows: list[tuple[str, str, float]] = []
        base = pd.Timestamp("2026-01-01")
        for day in range(0, 121, 10):
            d = (base + pd.Timedelta(days=day)).date().isoformat()
            rows.append((d, "A", day * 100.0))
            rows.append((d, "B", day * 120.0))
        xp_df = _df(rows)
        xp_df["Date"] = pd.to_datetime(xp_df["Date"], errors="coerce")
        metrics = compute_player_kpis_30d(xp_df, window_days=30, baseline_min_windows=3)
        eligible = metrics[metrics["eligible_baseline_30d"] == True]  # noqa: E712
        self.assertFalse(eligible.empty)
        self.assertTrue((eligible["delta_vs_baseline_30d"] >= 0).all())

    def test_mixed_improvement_and_decline_detected(self):
        rows = [
            ("2026-01-01", "Decliner", 0),
            ("2026-01-11", "Decliner", 1000),
            ("2026-01-21", "Decliner", 2000),
            ("2026-01-31", "Decliner", 3000),
            ("2026-02-10", "Decliner", 4000),
            ("2026-02-20", "Decliner", 5000),
            ("2026-03-02", "Decliner", 5500),
            ("2026-03-12", "Decliner", 6000),
            ("2026-03-22", "Decliner", 6500),
            ("2026-01-01", "Improver", 0),
            ("2026-01-11", "Improver", 900),
            ("2026-01-21", "Improver", 1800),
            ("2026-01-31", "Improver", 2700),
            ("2026-02-10", "Improver", 3600),
            ("2026-02-20", "Improver", 4500),
            ("2026-03-02", "Improver", 6300),
            ("2026-03-12", "Improver", 8100),
            ("2026-03-22", "Improver", 9900),
        ]
        xp_df = _df(rows)
        xp_df["Date"] = pd.to_datetime(xp_df["Date"], errors="coerce")
        metrics = compute_player_kpis_30d(xp_df, window_days=30, baseline_min_windows=3)
        d = metrics.set_index("Spieler")
        self.assertLess(float(d.loc["Decliner", "delta_vs_baseline_30d"]), 0.0)
        self.assertGreater(float(d.loc["Improver", "delta_vs_baseline_30d"]), 0.0)

    def test_irregular_interpolation_and_step(self):
        p = pd.DataFrame(
            {
                "Date": pd.to_datetime(["2026-01-01", "2026-01-21"]),
                "Spieler": ["A", "A"],
                "Total XP": [0.0, 2000.0],
            }
        )
        mid = xp_at(p, pd.Timestamp("2026-01-11"))
        self.assertAlmostEqual(float(mid.value), 1000.0, places=6)
        self.assertEqual(mid.method, "interpolated")

        after = xp_at(p, pd.Timestamp("2026-01-25"))
        self.assertAlmostEqual(float(after.value), 2000.0, places=6)
        self.assertEqual(after.method, "step")

        before = xp_at(p, pd.Timestamp("2025-12-25"))
        self.assertIsNone(before.value)
        self.assertIsNone(before.method)

    def test_baseline_threshold(self):
        rows = [
            ("2026-01-01", "A", 0),
            ("2026-01-10", "A", 800),
            ("2026-01-20", "A", 1700),
            ("2026-01-30", "A", 2600),
            ("2026-02-10", "A", 3600),
            ("2026-02-20", "A", 4700),
        ]
        xp_df = _df(rows)
        xp_df["Date"] = pd.to_datetime(xp_df["Date"], errors="coerce")
        metrics = compute_player_kpis_30d(xp_df, window_days=30, baseline_min_windows=10)
        self.assertEqual(len(metrics), 1)
        row = metrics.iloc[0]
        self.assertTrue(bool(row["eligible_30d"]))
        self.assertFalse(bool(row["eligible_baseline_30d"]))

    def test_build_cumulative_gain_df_starts_each_group_at_zero(self):
        series = pd.DataFrame(
            {
                "date": pd.to_datetime(["2026-01-05", "2026-01-10", "2026-01-03", "2026-01-08"]),
                "account": ["A", "A", "B", "B"],
                "value": [150.0, 210.0, 40.0, 70.0],
            }
        )
        gained = build_cumulative_gain_df(
            series,
            date_col="date",
            group_col="account",
            value_col="value",
            gain_col="gain_value",
        )
        self.assertListEqual(gained["account"].tolist(), ["A", "A", "B", "B"])
        self.assertListEqual(gained["gain_value"].tolist(), [0.0, 60.0, 0.0, 30.0])

    def test_build_cumulative_gain_df_can_anchor_all_groups_to_shared_start(self):
        series = pd.DataFrame(
            {
                "date": pd.to_datetime(["2026-01-01", "2026-01-05", "2026-01-10", "2026-01-08"]),
                "account": ["A", "A", "A", "B"],
                "value": [100.0, 150.0, 210.0, 70.0],
            }
        )
        gained = build_cumulative_gain_df(
            series,
            date_col="date",
            group_col="account",
            value_col="value",
            gain_col="gain_value",
            anchor_date=pd.Timestamp("2026-01-05"),
            include_anchor_row=True,
        )
        a = gained[gained["account"] == "A"].reset_index(drop=True)
        b = gained[gained["account"] == "B"].reset_index(drop=True)
        self.assertListEqual(a["date"].dt.strftime("%Y-%m-%d").tolist(), ["2026-01-05", "2026-01-10"])
        self.assertListEqual(a["gain_value"].tolist(), [0.0, 60.0])
        self.assertListEqual(b["date"].dt.strftime("%Y-%m-%d").tolist(), ["2026-01-05", "2026-01-08"])
        self.assertListEqual(b["gain_value"].tolist(), [0.0, 0.0])

    def test_build_cumulative_gain_df_shared_overlap_start_can_be_later(self):
        series = pd.DataFrame(
            {
                "date": pd.to_datetime(["2026-01-01", "2026-01-08", "2026-01-10", "2026-01-08", "2026-01-15"]),
                "account": ["A", "A", "A", "B", "B"],
                "value": [100.0, 160.0, 200.0, 70.0, 120.0],
            }
        )
        gained = build_cumulative_gain_df(
            series,
            date_col="date",
            group_col="account",
            value_col="value",
            gain_col="gain_value",
            anchor_date=pd.Timestamp("2026-01-08"),
            include_anchor_row=True,
        )
        a = gained[gained["account"] == "A"].reset_index(drop=True)
        b = gained[gained["account"] == "B"].reset_index(drop=True)
        self.assertListEqual(a["date"].dt.strftime("%Y-%m-%d").tolist(), ["2026-01-08", "2026-01-10"])
        self.assertListEqual(a["gain_value"].tolist(), [0.0, 40.0])
        self.assertListEqual(b["date"].dt.strftime("%Y-%m-%d").tolist(), ["2026-01-08", "2026-01-15"])
        self.assertListEqual(b["gain_value"].tolist(), [0.0, 50.0])

    def test_activity_pace_list(self):
        series = pd.DataFrame(
            {
                "date": ["2026-01-01", "2026-01-08", "2026-01-01", "2026-01-08", "2026-01-08"],
                "account": ["Fast", "Fast", "Slow", "Slow", "OnlyOne"],
                "value": [0, 70, 0, 14, 100],
            }
        )
        result = build_activity_pace_list(
            series,
            ["Slow", "Fast", "Missing", "OnlyOne", "Fast"],
            window_days=7,
        )
        self.assertEqual(list(result.columns), ["Account", "pace"])
        self.assertEqual(result["Account"].tolist(), ["Fast", "Slow", "Missing", "OnlyOne"])
        by_account = result.set_index("Account")["pace"]
        self.assertEqual(float(by_account.loc["Fast"]), 10.0)
        self.assertEqual(float(by_account.loc["Slow"]), 2.0)
        self.assertTrue(pd.isna(by_account.loc["Missing"]))
        self.assertTrue(pd.isna(by_account.loc["OnlyOne"]))

        empty = build_activity_pace_list(series, [], window_days=7)
        self.assertEqual(list(empty.columns), ["Account", "pace"])
        self.assertTrue(empty.empty)

    def test_overall_window_token_labels(self):
        self.assertEqual(WINDOW_OVERALL, "overall")
        self.assertTrue(is_overall_window(" overall "))
        self.assertTrue(is_overall_window("OVERALL"))
        self.assertFalse(is_overall_window(7))
        self.assertFalse(is_overall_window("30"))
        self.assertEqual(metric_suffix(" OVERALL "), "overall")
        self.assertEqual(metric_suffix(7), "7d")
        self.assertEqual(metric_suffix(30), "30d")
        self.assertEqual(window_label("overall"), "Overall")
        self.assertEqual(window_label(" OVERALL ", long=True), "Overall")
        self.assertEqual(window_label(7), "7d")
        self.assertEqual(window_label(30, long=True), "30 days")

    def test_overall_two_snapshots_span_pace_and_recent_table(self):
        xp_df = _df(
            [
                ("2026-01-01", "A", 1000),
                ("2026-01-11", "A", 1500),
            ]
        )
        xp_df["Date"] = pd.to_datetime(xp_df["Date"], errors="coerce")
        windows = compute_player_windows(xp_df, window_days="overall")
        self.assertEqual(len(windows), 1)
        self.assertEqual(int(windows.iloc[0]["window_days"]), 10)
        self.assertEqual(windows.iloc[0]["start_method"], "exact")
        self.assertEqual(windows.iloc[0]["end_method"], "exact")

        metrics = compute_player_kpis_window(xp_df, window_days="overall")
        self.assertEqual(len(metrics), 1)
        row = metrics.iloc[0]
        self.assertEqual(float(row["xp_gain_overall"]), 500.0)
        self.assertEqual(float(row["xp_per_day_overall"]), 50.0)
        self.assertTrue(bool(row["eligible_overall"]))
        self.assertFalse(bool(row["eligible_baseline_overall"]))
        self.assertEqual(int(row["baseline_window_count_overall"]), 0)
        self.assertTrue(pd.isna(row["delta_vs_baseline_overall"]))
        self.assertTrue(pd.isna(row["pct_vs_baseline_overall"]))
        self.assertTrue(pd.isna(row["baseline_xp_per_day_overall"]))
        self.assertEqual(row["start_method"], "exact")
        self.assertEqual(row["end_method"], "exact")

        gain = recent_gain_table_from_metrics(metrics, window_days="overall")
        self.assertEqual(len(gain), 1)
        self.assertEqual(str(gain.iloc[0]["Spieler"]), "A")
        self.assertEqual(pd.Timestamp(gain.iloc[0]["from_date"]).strftime("%Y-%m-%d"), "2026-01-01")
        self.assertEqual(pd.Timestamp(gain.iloc[0]["to_date"]).strftime("%Y-%m-%d"), "2026-01-11")
        self.assertEqual(float(gain.iloc[0]["xp_gain"]), 500.0)
        self.assertEqual(float(gain.iloc[0]["xp_per_day"]), 50.0)

        pace = build_activity_pace_list(
            pd.DataFrame(
                {
                    "date": ["2026-01-01", "2026-01-11"],
                    "account": ["A", "A"],
                    "value": [1000, 1500],
                }
            ),
            ["A"],
            window_days="overall",
        )
        self.assertEqual(float(pace.iloc[0]["pace"]), 50.0)

    def test_overall_single_snapshot_is_ineligible(self):
        xp_df = _df([("2026-01-01", "A", 1000)])
        xp_df["Date"] = pd.to_datetime(xp_df["Date"], errors="coerce")
        metrics = compute_player_kpis_window(xp_df, window_days="overall")
        self.assertEqual(len(metrics), 1)
        row = metrics.iloc[0]
        self.assertFalse(bool(row["eligible_overall"]))
        self.assertTrue(pd.isna(row["xp_gain_overall"]))
        self.assertTrue(pd.isna(row["xp_per_day_overall"]))
        gain = recent_gain_table_from_metrics(metrics, window_days="overall")
        self.assertTrue(gain.empty)

    def test_overall_same_calendar_day_is_ineligible(self):
        xp_df = _df(
            [
                ("2026-01-01 08:00", "A", 1000),
                ("2026-01-01 20:00", "A", 1800),
            ]
        )
        xp_df["Date"] = pd.to_datetime(xp_df["Date"], errors="coerce")
        self.assertEqual(int(xp_df["Date"].notna().sum()), 2)
        self.assertEqual(int(xp_df["Date"].dt.normalize().nunique()), 1)
        metrics = compute_player_kpis_window(xp_df, window_days="overall")
        self.assertEqual(len(metrics), 1)
        row = metrics.iloc[0]
        self.assertFalse(bool(row["eligible_overall"]))
        self.assertTrue(pd.isna(row["xp_gain_overall"]))
        self.assertTrue(pd.isna(row["xp_per_day_overall"]))

    def test_overall_duplicate_start_day_keeps_last_value(self):
        timed = _df(
            [
                ("2026-01-01 08:00", "A", 1000),
                ("2026-01-01 23:00", "A", 400),
                ("2026-01-11 00:00", "A", 900),
            ]
        )
        timed["Date"] = pd.to_datetime(timed["Date"], errors="coerce")
        self.assertEqual(int(timed["Date"].notna().sum()), 3)
        timed_metrics = compute_player_kpis_window(timed, window_days="overall")
        timed_row = timed_metrics.iloc[0]
        self.assertEqual(float(timed_row["xp_start_overall"]), 400.0)
        self.assertEqual(float(timed_row["xp_end_overall"]), 900.0)
        self.assertEqual(float(timed_row["xp_gain_overall"]), 500.0)
        self.assertEqual(float(timed_row["xp_per_day_overall"]), 50.0)
        self.assertTrue(bool(timed_row["eligible_overall"]))
        self.assertEqual(len(compute_player_windows(timed, window_days="overall")), 1)

        tied = _df(
            [
                ("2026-01-01", "A", 1000),
                ("2026-01-01", "A", 400),
                ("2026-01-11", "A", 900),
            ]
        )
        tied["Date"] = pd.to_datetime(tied["Date"], errors="coerce")
        tied_row = compute_player_kpis_window(tied, window_days="overall").iloc[0]
        self.assertEqual(float(tied_row["xp_start_overall"]), 400.0)
        self.assertEqual(float(tied_row["xp_gain_overall"]), 500.0)
        self.assertEqual(float(tied_row["xp_per_day_overall"]), 50.0)

    def test_infer_suffix_recognizes_overall_and_prefers_numeric(self):
        overall_only = pd.DataFrame(
            {
                "Spieler": ["A"],
                "eligible_overall": [True],
                "xp_gain_overall": [500.0],
                "xp_per_day_overall": [50.0],
                "window_start_overall": [pd.Timestamp("2026-01-01")],
                "window_end_overall": [pd.Timestamp("2026-01-11")],
            }
        )
        inferred = recent_gain_table_from_metrics(overall_only, window_days=7)
        self.assertEqual(len(inferred), 1)
        self.assertEqual(float(inferred.iloc[0]["xp_gain"]), 500.0)
        self.assertEqual(float(inferred.iloc[0]["xp_per_day"]), 50.0)

        both = overall_only.copy()
        both["xp_gain_7d"] = [70.0]
        both["xp_per_day_7d"] = [10.0]
        both["window_start_7d"] = [pd.Timestamp("2026-01-04")]
        both["window_end_7d"] = [pd.Timestamp("2026-01-11")]
        both["eligible_7d"] = [True]
        both["xp_gain_30d"] = [300.0]
        both["xp_per_day_30d"] = [10.0]
        both["window_start_30d"] = [pd.Timestamp("2025-12-12")]
        both["window_end_30d"] = [pd.Timestamp("2026-01-11")]
        both["eligible_30d"] = [True]

        preferred = recent_gain_table_from_metrics(both, window_days=14)
        self.assertEqual(float(preferred.iloc[0]["xp_gain"]), 70.0)
        self.assertEqual(pd.Timestamp(preferred.iloc[0]["from_date"]).strftime("%Y-%m-%d"), "2026-01-04")

        explicit = recent_gain_table_from_metrics(both, window_days="overall")
        self.assertEqual(float(explicit.iloc[0]["xp_gain"]), 500.0)
        self.assertEqual(pd.Timestamp(explicit.iloc[0]["from_date"]).strftime("%Y-%m-%d"), "2026-01-01")


if __name__ == "__main__":
    unittest.main()
