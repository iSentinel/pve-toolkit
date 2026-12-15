"""Check that limits written in several languages stay the same.

The UPS module checks device names and history sizes in Python (helper),
Perl (PVE route) and JavaScript (browser view). These tests read the
Perl and JavaScript sources as text and compare their values with the
Python constants, so a change made in only one place fails here.
"""

import re
import unittest
from pathlib import Path

from tools.ups_runtime import ups_history, ups_inventory
from tools.ups_runtime import ups_observation, ups_reader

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

    def test_browser_view(self) -> None:
        """The browser view uses the same name rule and size limits."""
        text = VIEW.read_text()
        self.assertEqual(_value(text, r"const NAME = /\^(.+)\$/;"),
                         ups_observation.NAME.pattern)
        limits = {
            "MAX_DEVICES": ups_inventory.MAX_DEVICES,
            "MAX_SAMPLES": ups_reader.WINDOW,
            "KEEP_SAMPLES": ups_history.KEEP,
        }
        for name, expected in limits.items():
            with self.subTest(name=name):
                found = _value(text, rf"const {name} = (\d+);")
                self.assertEqual(int(found), expected)


class CoreCopyTests(unittest.TestCase):
    """The common UI core is shipped twice and both copies must match."""

    def test_suite_core_is_embedded(self) -> None:
        """pve-toolkit.js must contain ui/suite-core.js without changes.

        ui/suite-core.js is the source. pve-toolkit.js carries an exact
        copy of it, so any edit must be made in both files.
        """
        source = (CORE / "pve-toolkit/ui/suite-core.js").read_text()
        bundle = (CORE / "pve-manager/js/pve-toolkit.js").read_text()
        self.assertIn(source.strip(), bundle)


if __name__ == "__main__":
    unittest.main()
