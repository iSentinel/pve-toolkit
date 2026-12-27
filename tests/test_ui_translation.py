"""Check that the module pages have a Russian text for everything they show.

The page files are read as text. Nothing is started or contacted.
"""

import json
import re
import unittest
from pathlib import Path

PACKAGES = Path(__file__).resolve().parents[1] / "source/pve9"
CORE = PACKAGES / "pve-toolkit-core/usr/share"
CATALOG = CORE / "pve-toolkit/ui/i18n-ru.json"
SERVER_MESSAGES = CORE / "pve-toolkit/ui/diagnostic-messages.json"
PAGES = [
    *PACKAGES.glob("*/usr/lib/*/pve-integration/src/*.js"),
    *(CORE / "pve-toolkit/ui").rglob("*.js"),
    CORE / "pve-manager/js/pve-toolkit-pve-diagnostics.js",
    CORE / "pve-manager/js/pve-toolkit-pve-performance.js",
    PACKAGES / ("pve-toolkit-storage/usr/share/pve-manager/js/"
                "pve-toolkit-storage.js"),
]
# Modules whose server messages are checked against the server code.
SERVER_MODULES = ("core", "sriov", "timesync", "vnvme")
RUNTIME = re.compile(r"/\* PVE_TOOLKIT I18N GENERATED BEGIN \*/.*?"
                     r"/\* PVE_TOOLKIT I18N GENERATED END \*/", re.S)
TEXT = r"'((?:[^'\\\n]|\\.)+)'"
# A call of a translate function with one text, or with "test ? 'A' : 'B'".
# The helpers col, column, group and page translate their title.
CALL = (r"(?:\b(?:pvetkGettext|gettext|tr|fmt|col|column|group)\("
        r"|PVEToolkitI18n\.(?:format|html)\(|\bpage\('\w+',)")
ONE_TEXT = re.compile(CALL + r"\s*" + TEXT + r"\s*[,)]")
TWO_TEXTS = re.compile(CALL + r"[^()'\n]*\?\s*" + TEXT + r"\s*:\s*" + TEXT)


def shown_texts(page: Path) -> set[str]:
    """Collect the English texts one page hands to the translator."""
    code = RUNTIME.sub("", page.read_text(encoding="utf-8"))
    texts = set(ONE_TEXT.findall(code))
    for pair in TWO_TEXTS.findall(code):
        texts.update(pair)
    return {text.replace("\\'", "'") for text in texts}


def server_code(module: str) -> str:
    """Return the Python and Perl code of a module as one text.

    A long message is written as several strings; they are joined here.
    """
    folder = PACKAGES / f"pve-toolkit-{module}"
    files = [*folder.rglob("*.py"), *folder.rglob("*.pm")]
    code = "".join(path.read_text(encoding="utf-8") for path in files)
    return re.sub(r'"\s*\n\s*f?"', "", code)


def fields(text: str) -> list[str]:
    """Return the places for values, such as {0}, in a fixed order."""
    return sorted(re.findall(r"\{\d+\}", text))


class PageTranslationTests(unittest.TestCase):
    """Compare the pages and the server messages with the catalog."""

    def setUp(self) -> None:
        """Load the Russian texts and the known server messages."""
        self.russian = json.loads(CATALOG.read_text(encoding="utf-8"))
        self.messages = json.loads(
            SERVER_MESSAGES.read_text(encoding="utf-8"))["messages"]

    def test_every_page_text_is_in_the_catalog(self) -> None:
        """A text without a translation would stay English in the page."""
        missing, found = {}, 0
        for page in PAGES:
            texts = shown_texts(page)
            found += len(texts)
            absent = sorted(texts - self.russian.keys())
            if absent:
                missing[str(page.relative_to(PACKAGES))] = absent
        # Guard against a pattern that silently finds nothing.
        self.assertGreater(found, 800)
        self.assertEqual(missing, {})

    def test_every_server_message_is_in_the_catalog(self) -> None:
        """Known server messages are listed once and have a translation."""
        sources = [row["source"] for row in self.messages]
        self.assertEqual(len(sources), len(set(sources)))
        codes = [row["code"] for row in self.messages]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertEqual(set(sources) - self.russian.keys(), set())

    def test_a_message_with_a_value_has_its_fixed_parts(self) -> None:
        """Without "prefix" and "suffix" the page cannot find the message."""
        for row in self.messages:
            if "{0}" in row["source"]:
                with self.subTest(code=row["code"]):
                    self.assertEqual([row.get("prefix"), row.get("suffix")],
                                     row["source"].split("{0}"))

    def test_server_messages_exist_in_the_server_code(self) -> None:
        """A reworded server message must be changed in the list as well."""
        code = {name: server_code(name) for name in SERVER_MODULES}
        unknown = []
        for row in self.messages:
            module = row["code"].split(".")[0]
            parts = [part.strip(" :;") for part in row["source"].split("{0}")]
            if module in code and not all(p in code[module] for p in parts):
                unknown.append(row["source"])
        self.assertEqual(unknown, [])

    def test_every_state_label_is_in_the_catalog(self) -> None:
        """States such as "exit-code" are shown through a table of labels."""
        code = (CORE / "pve-toolkit/ui/i18n.js.in").read_text(encoding="utf-8")
        table = re.search(r"var labels = \{(.*?)\};", code, re.S)[1]
        labels = set(re.findall(r":\s*" + TEXT, table))
        self.assertGreater(len(labels), 40)
        self.assertEqual(labels - self.russian.keys(), set())

    def test_every_sriov_operation_has_a_name(self) -> None:
        """The job list shows a readable name for every kind of job."""
        kinds = set(re.findall(r'jobs\.submit\(\s*"([a-z-]+)"',
                               server_code("sriov")))
        page = next(path for path in PAGES if path.name == "00-core.js"
                    and "pve-toolkit-sriov" in path.parts)
        named = set(re.findall(r"'([a-z-]+)': pvetkGettext\(",
                               page.read_text(encoding="utf-8")))
        self.assertGreater(len(kinds), 5)
        self.assertEqual(kinds - named, set())

    def test_translations_keep_the_values(self) -> None:
        """A translation shows the same values as the English text."""
        wrong = {text for text, russian in self.russian.items()
                 if fields(text) != fields(russian)}
        self.assertEqual(wrong, set())


if __name__ == "__main__":
    unittest.main()
