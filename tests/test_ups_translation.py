"""Check the words of the UPS tab: every code has one, all are translated.

The browser view is read as text. Nothing is started or contacted.
"""

import json
import re
import unittest
from pathlib import Path

from tools.ups_runtime import ups_history, ups_timeline

ROOT = Path(__file__).resolve().parents[1]
VIEW = (ROOT / "addons/ups/pve-toolkit-ups/usr/share/pve-manager/js"
        / "pve-toolkit-ups.js")
RUSSIAN = (ROOT / "source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui"
           / "i18n-ru.json")
CORE = RUSSIAN.with_name("core")
MODES = ("online", "battery", "bypass", "off", "unknown")


def table(text: str, name: str) -> dict[str, str]:
    """Read one "const NAME = {code: 'text', ...}" table from the view."""
    body = re.search(rf"const {name} = \{{(.*?)\n    \}};", text, re.S)
    return dict(re.findall(r"(\w+): '([^']+)'", body.group(1)))


def shown_texts(text: str) -> set[str]:
    """Collect the English texts the view hands to the translator."""
    texts = set(re.findall(r"\bt\('([^']+)'\)", text))
    for name in ("LABELS", "OWNERS", "STATES", "ANSWERS", "REMEDIES",
                 "RATINGS", "REFUSALS"):
        texts.update(table(text, name).values())
    # Whole sentences are passed on as messages before translation.
    texts.update(re.findall(r"'([A-Z][^'\n]* [^'\n]*\.?)'(?=[];,)}\s:])",
                            re.sub(r"throw new Error\([^)]*\)", "", text)))
    return texts


class WordTests(unittest.TestCase):
    """Compare the view with the Python helper and the translations."""

    def setUp(self) -> None:
        """Load the view and the Russian texts."""
        self.view = VIEW.read_text()
        self.russian = json.loads(RUSSIAN.read_text())

    def test_every_code_has_words(self) -> None:
        """No event, finding, mode or driver error is shown as a code."""
        source = "".join(Path(module.__file__).read_text()
                         for module in (ups_history, ups_timeline))
        codes = {f"mode_{mode}" for mode in MODES}
        codes |= set(ups_timeline.EVENT_FLAGS.values())
        codes |= ups_history.DRIVER_ERRORS
        codes |= {finding for finding, _ in ups_timeline.OWNER_STATES}
        codes |= set(re.findall(r'(?:findings|events)\.append\("(\w+)"\)',
                                source))
        codes |= set(re.findall(r'return \["(\w+)"\]', source))
        codes |= {"missing_" + field for field in (
            "charge_percent", "runtime_seconds", "load_percent")}
        codes.discard("mode_")
        self.assertEqual(codes - table(self.view, "LABELS").keys(), set())

    def test_warning_flags_match(self) -> None:
        """The heading warns about the same flags as the helper."""
        self.assertEqual(table(self.view, "WARNINGS"),
                         ups_timeline.EVENT_FLAGS)

    def test_russian(self) -> None:
        """Every text of the tab has a Russian translation."""
        texts = shown_texts(self.view)
        # Guard against a pattern that silently finds nothing.
        self.assertGreater(len(texts), 70)
        core = "".join(path.read_text() for path in CORE.glob("*.js"))
        texts |= {text for text in (
            "Power Management",
            "The UPS package is not ready on node {0}. Install "
            "pve-toolkit-ups there.",
            "The UPS page of node {0} could not be verified against the "
            "one that web node {1} serves. Check the connection and reload "
            "this page. If this stays, install the same pve-toolkit-ups "
            "version on both nodes.",
            "Cannot load the matching UPS interface. Check the web node and "
            "selected node packages, then reload this page.") if text in core}
        missing = {text for text in texts
                   if self.russian.get(text, text) == text}
        self.assertEqual(missing, set())


if __name__ == "__main__":
    unittest.main()
