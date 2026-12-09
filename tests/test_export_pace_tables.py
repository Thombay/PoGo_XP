from __future__ import annotations

import re
import unittest

import pandas as pd
import plotly.graph_objects as go

from webapp.exporting import build_dashboard_export_html


class ExportPaceTablesTest(unittest.TestCase):
    def test_dark_pane_places_pace_table_between_summary_and_chart(self):
        fig = go.Figure(data=[go.Scatter(x=[1], y=[1], mode="markers")])

        def build_payload(_window_days: int) -> dict[str, object]:
            return {
                "metric_cards": [],
                "chart_items": [],
                "sections": [],
                "accounts_text": "A",
                "generated_at": "2026-01-01",
                "ordered_blocks": [
                    {
                        "type": "card_group",
                        "title": "Activity Summary: Pokemon (7d)",
                        "cards": [
                            {
                                "label": "Leader",
                                "value": "1",
                                "detail": "steady",
                                "winner": "Ace",
                                "winner_color": "#ffffff",
                            }
                        ],
                    },
                    {
                        "type": "table",
                        "title": "Pokemon Pace (7d)",
                        "dataframe": pd.DataFrame([{"Account": "Fast", "Pokemon/day": "10.00"}]),
                    },
                    {
                        "type": "chart",
                        "title": "Activity: Pokemon Gained Over Time",
                        "figure": fig,
                    },
                ],
            }

        html = build_dashboard_export_html(
            dashboard_title="Dashboard",
            selected_group="Global",
            export_mode="dark",
            window_days=7,
            dashboard_window_options=[7],
            build_payload_for_window=build_payload,
            sort_legend_by_latest_y=lambda figure: None,
        )
        start = html.index("id='window-pane-7-dark'")
        end = html.index("id='window-pane-7-light'")
        pane = html[start:end]
        summary_at = pane.index("Activity Summary: Pokemon (7d)")
        pace_at = pane.index("Pokemon Pace (7d)")
        chart_at = pane.index("Activity: Pokemon Gained Over Time")
        self.assertLess(summary_at, pace_at)
        self.assertLess(pace_at, chart_at)
        self.assertIn("Fast", pane)
        self.assertIn("10.00", pane)

    def test_overall_window_switch_uses_string_token(self):
        seen: list[object] = []

        def build_payload(window_days: int | str) -> dict[str, object]:
            seen.append(window_days)
            return {
                "metric_cards": [],
                "chart_items": [],
                "sections": [],
                "accounts_text": "A",
                "generated_at": "2026-01-01",
            }

        html = build_dashboard_export_html(
            dashboard_title="Dashboard",
            selected_group="Global",
            export_mode="dark",
            window_days="overall",
            dashboard_window_options=[7, 30, "overall"],
            build_payload_for_window=build_payload,
            sort_legend_by_latest_y=lambda figure: None,
        )

        self.assertEqual(seen, [7, 30, "overall"])
        overall_button = re.search(r"id='window-btn-overall'[^>]*>([^<]*)</button>", html)
        self.assertIsNotNone(overall_button)
        assert overall_button is not None
        self.assertEqual(overall_button.group(1), "Overall")
        self.assertNotIn("overalld", html)
        self.assertNotIn("NaNd", html)
        self.assertIn("id='window-pane-overall-dark'", html)
        self.assertIn("id='window-pane-overall-light'", html)
        self.assertRegex(html, r"id='window-pane-overall-dark'[^>]*style='display:block;'")
        self.assertRegex(html, r"id='window-pane-7-dark'[^>]*style='display:none;'")
        self.assertRegex(html, r"id='window-pane-7-light'[^>]*style='display:none;'")
        self.assertIn('id="window-value">Overall<', html)
        self.assertIn("setWindow('overall')", html)
        self.assertIn("setWindow('7')", html)
        self.assertIn('const exportWindows = ["7", "30", "overall"];', html)
        self.assertIn('let activeWindow = "overall";', html)
        self.assertIn("String(w) === String(activeWindow)", html)
        self.assertIn("activeWindow = String(windowDays);", html)


if __name__ == "__main__":
    unittest.main()
