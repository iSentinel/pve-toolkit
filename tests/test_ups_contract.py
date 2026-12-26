"""Check the hand-written ups-history-v1 contract against this module.

The fixture stands for an independent collector. The producer here must
send the same fields, and the static report must read every case.
"""

import json
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools.ups_runtime import ups_database, ups_timeline
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups
from tools.ups_runtime.ups_report import render

FIXTURE = Path(__file__).parent / "fixtures" / "ups_contract_v1.json"
NOW = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)


def load() -> dict:
    """Read the shared contract cases."""
    return json.loads(FIXTURE.read_text())


def with_times(report: dict) -> dict:
    """Turn "seconds before now" into the UTC times a node would send."""
    data = json.loads(json.dumps(report))
    data["reported_at"] = NOW.isoformat()
    for row in data["samples"]:
        age = row.pop("age_seconds")
        row["time"] = history.utc_text(NOW - timedelta(seconds=age))
    return data


class ContractTests(unittest.TestCase):
    """The fixture and this module describe the same report."""

    def produced(self) -> dict:
        """Build one report with this module's own producer."""
        with tempfile.TemporaryDirectory() as folder, closing(
                ups_database.connect(Path(folder) / "lab.db", True)) as db:
            history.append(db, "nut:lab", NOW,
                           ups.snapshot(ups.simulate("online")),
                           acquired=("boot-a", 100.0))
            rows = ups_timeline.timeline(db)
            return ups_timeline.report(rows, NOW, history.owner_findings(db))

    def test_same_fields(self) -> None:
        """Every v1 case uses exactly the fields this module sends."""
        mine = self.produced()
        for case in load()["reports"]:
            report = with_times(case["report"])
            if report["schema"] != "ups-history-v1":
                continue
            with self.subTest(case=case["case"]):
                self.assertEqual(set(report) | {"reported_at"},
                                 set(mine) - {"node"})
                self.assertEqual(set(report["samples"][0]),
                                 set(mine["samples"][0]))
                self.assertEqual(set(report["battery_summary"]),
                                 set(mine["battery_summary"]))

    def test_static_report_reads_every_case(self) -> None:
        """The HTML report shows each case's values or refuses it."""
        for case in load()["reports"]:
            expect = case["expect"]
            report = with_times(case["report"])
            with self.subTest(case=case["case"]):
                if expect.get("refused"):
                    with self.assertRaises(ValueError):
                        render(report)
                    continue
                page = render(report)
                withheld = bool(expect.get("withheld"))
                self.assertEqual("Current reading withheld" in page,
                                 withheld)
                # Cards are blank when withheld or when the last poll
                # had no reading; otherwise they show the last charge.
                blank = withheld or report["samples"][-1]["snapshot"] is None
                card = "<article>Charge<strong>{}</strong>"
                shown = "—" if blank else "100 %"
                self.assertIn(card.format(shown), page)
                if not expect.get("recent") and not withheld:
                    self.assertIn("No recent usable reading", page)


if __name__ == "__main__":
    unittest.main()
