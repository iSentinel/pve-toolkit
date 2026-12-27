"""Check that limits written in several languages stay the same.

The UPS module checks device names and history sizes in Python (helper),
Perl (PVE route) and JavaScript (browser view). These tests read the
Perl and JavaScript sources as text and compare their values with the
Python constants, so a change made in only one place fails here.
"""

import re
import unittest
from pathlib import Path

from tools.ups_runtime import ups_api, ups_database, ups_inventory
from tools.ups_runtime import ups_observation, ups_outages, ups_reader
from tools.ups_runtime import ups_report, ups_shutdown, ups_summary
from tools.ups_runtime import ups_timeline, ups_trends, ups_upsmon

ROOT = Path(__file__).resolve().parents[1]
UPS = ROOT / "addons/ups/pve-toolkit-ups/usr/share"
PERL = UPS / "pve-toolkit/optional-api/UPSHistory.pm"
VIEW = UPS / "pve-manager/js/pve-toolkit-ups.js"
CORE = ROOT / "source/pve9/pve-toolkit-core/usr/share"


def _value(text: str, pattern: str) -> str:
    """Return the single value captured by pattern, or fail clearly."""
    found = re.findall(pattern, text, re.MULTILINE)
    if len(found) != 1:
        raise AssertionError(f"expected one match for {pattern!r}")
    return found[0]


class SharedLimitTests(unittest.TestCase):
    """Compare Perl and JavaScript constants with the Python ones."""

    def test_perl_route(self) -> None:
        """The PVE route uses the same name rule and size limits."""
        text = PERL.read_text()
        self.assertEqual(_value(text, r"^my \$NAME = '([^']+)';"),
                         ups_observation.NAME.pattern)
        self.assertEqual(int(_value(text, r"^my \$MAX_DEVICES = (\d+);")),
                         ups_inventory.MAX_DEVICES)
        self.assertEqual(int(_value(text, r"^my \$MAX_SAMPLES = (\d+);")),
                         ups_reader.WINDOW)
        self.assertEqual(int(_value(text, r"^my \$MAX_OUTAGES = (\d+);")),
                         ups_outages.WINDOW)
        self.assertEqual(int(_value(text, r"^my \$UNKNOWN_DEVICE = (\d+);")),
                         ups_api.UNKNOWN_DEVICE)
        found = _value(text, r"^my %TREND_POINTS = \(([^)]+)\);")
        points = {name: int(count) for name, count
                  in re.findall(r"(\w+) => (\d+)", found)}
        self.assertEqual(points, {name: count for name, (count, _)
                                  in ups_trends.PERIODS.items()})

    def test_browser_view(self) -> None:
        """The browser view uses the same name rule and size limits."""
        text = VIEW.read_text()
        self.assertEqual(_value(text, r"const NAME = /\^(.+)\$/;"),
                         ups_observation.NAME.pattern)
        limits = {
            "MAX_DEVICES": ups_inventory.MAX_DEVICES,
            "MAX_SAMPLES": ups_reader.WINDOW,
            "KEEP_SAMPLES": ups_database.KEEP,
            "MAX_OUTAGES": ups_outages.WINDOW,
        }
        for name, expected in limits.items():
            with self.subTest(name=name):
                found = _value(text, rf"const {name} = (\d+);")
                self.assertEqual(int(found), expected)
        for limit in (ups_timeline.FRESH_SECONDS, ups_timeline.GAP_SECONDS):
            self.assertEqual(
                int(_value(text, r"const STALE_MS = (\d+);")), limit * 1000)
        found = _value(text, r"const PERIODS = \{([^}]+)\};")
        self.assertEqual(tuple(map(int, re.findall(r"(\d+):", found))),
                         ups_outages.PERIODS)
        found = _value(text, r"const BREAKS = \[([^\]]+)\];")
        self.assertEqual(tuple(re.findall(r"'([a-z_]+)'", found)),
                         ups_report.BREAKS)


    def test_shutdown_check(self) -> None:
        """Every answer has words, and each that is not fine has a remedy."""
        text = VIEW.read_text()

        def table(name: str) -> set[str]:
            """Return the codes of one table of the browser view."""
            body = _value(text, rf"(?s)const {name} = \{{(.*?)\n    \}};")
            return set(re.findall(r"^        (\w+): '", body, re.MULTILINE))

        checks = ups_shutdown.CHECKS
        self.assertEqual(table("ANSWERS"), set(checks))
        # What is not known has no remedy, except for the battery.
        self.assertEqual(table("REMEDIES") - {"battery_unknown"}, {
            code for code, state in checks.items()
            if state in ("warning", "fail")})
        self.assertEqual(set(checks.values()),
                         {"ok", "warning", "fail", "unknown"})
        most = 3 * ups_upsmon.MAX_MONITORS + ups_inventory.MAX_DEVICES + 10
        for source in (text, PERL.read_text()):
            limit = _value(source, r"^ *(?:const |my \$)MAX_CHECKS = (\d+);")
            self.assertGreaterEqual(int(limit), most)

    def test_shutdown_time(self) -> None:
        """The check ends in time, and before PVE drops other requests."""
        wait = _value(PERL.read_text(), r"^my \$CHECK_TIMEOUT = (\d+);")
        self.assertGreater(int(wait), ups_shutdown.NUT_SECONDS
                           + ups_upsmon.SYSTEMCTL_TIMEOUT)
        self.assertGreater(int(wait), ups_summary.READ_SECONDS
                           + ups_upsmon.SYSTEMCTL_TIMEOUT)
        self.assertLess(int(wait), 5)


class CoreCopyTests(unittest.TestCase):
    """The common UI core is shipped twice and both copies must match."""

    def test_suite_core_is_embedded(self) -> None:
        """pve-toolkit.js must contain the files of ui/core without changes.

        ui/core is the source. pve-toolkit.js carries an exact copy
        generated by tools/build_ui_assets.py. Edit the source only.
        """
        parts = sorted((CORE / "pve-toolkit/ui/core").glob("*.js"))
        source = "".join(path.read_text() for path in parts)
        bundle = (CORE / "pve-manager/js/pve-toolkit.js").read_text()
        self.assertTrue(source)
        self.assertIn(source, bundle)


if __name__ == "__main__":
    unittest.main()
