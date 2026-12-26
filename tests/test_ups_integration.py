"""Test the shared PVE integration on disposable copies of both anchors."""

import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "source/pve9/pve-toolkit-core"
UPS = ROOT / "addons/ups/pve-toolkit-ups"
LIBRARY = Path("usr/share/perl5/PVE/API2")
SHARE = Path("usr/share/pve-toolkit")
VIEW = Path("usr/share/pve-manager/index.html.tpl")
NODES = LIBRARY / "Nodes.pm"
SPEC = importlib.util.spec_from_file_location(
    "ups_fixture", CORE / SHARE / "integration.py",
)
integration = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(integration)


class IntegrationTests(unittest.TestCase):
    """Never run dpkg scripts, modify system files or query a live node."""

    def setUp(self) -> None:
        """Redirect optional asset discovery and adapter selection."""
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(integration, "PLATFORM",
                                       self.folder / "platform.json"))
        self.enterContext(patch.object(integration, "OPTIONAL_UI_DIR",
                                       self.folder / "js"))

    def cycle(self, relative: Path, data: bytes) -> None:
        """Reapply repeatedly, replace upstream bytes and remove twice."""
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if relative == NODES:
            apply = integration.install_nodes
            markers = integration.NODES_BEGIN, integration.NODES_END
            update = b"# Updated module\n"
        else:
            apply = integration.install_ui
            markers = integration.UI_BEGIN, integration.UI_END
            update = b"<!-- Updated template -->\n"
        for upstream in (data, update + data):
            path.write_bytes(upstream)
            apply(path)
            candidate = path.read_bytes()
            for marker in markers:
                self.assertEqual(candidate.count(marker.encode()), 1)
            for _ in range(5):
                apply(path)
                self.assertEqual(path.read_bytes(), candidate)
        for _ in range(2):
            integration.remove(path, *markers)
            self.assertEqual(path.read_bytes(), update + data)

    def test_cycles(self) -> None:
        """Preserve upstream line endings and the Perl return statement."""
        for ending in (b"", b"\n", b"\r\n", b"\n\n"):
            data = (b"package PVE::API2::Nodes::Nodeinfo;\n"
                    b"__PACKAGE__->register_method({});\n1;" + ending)
            self.cycle(NODES, data)
        self.cycle(VIEW, b'<script src="pvemanagerlib.js"></script>\r\n')

    def test_drift(self) -> None:
        """Refuse unknown anchors before changing the content."""
        path = self.folder / "fixture"
        for apply, data in (
            (integration.install_nodes, b"package PVE::API2::Nodes::Nodeinfo;"),
            (integration.install_ui, b"pvemanagerlib.js\n" * 2),
        ):
            path.write_bytes(data)
            with self.assertRaises(RuntimeError):
                apply(path)
            self.assertEqual(path.read_bytes(), data)

    def test_trigger(self) -> None:
        """Core owns the file triggers. UPS requests a single Core refresh."""
        triggers = (CORE / "DEBIAN/triggers").read_text().splitlines()
        refresh = "pve-toolkit-pve-refresh"
        for anchor in (NODES, VIEW):
            self.assertIn(f"interest-noawait /{anchor}", triggers)
        self.assertIn(f"interest-noawait {refresh}", triggers)
        self.assertEqual((UPS / "DEBIAN/triggers").read_text().splitlines(),
                         [f"activate-noawait {refresh}"])
        self.assertFalse((UPS / NODES).exists())
        self.assertFalse((UPS / VIEW).exists())

    @unittest.skipUnless(os.getenv("PVE_UPS_TEST_PERL"),
                         "requires extracted PVE packages")
    def test_native(self) -> None:
        """Use real PVE files and register Core with and without the add-on."""
        common = Path(os.environ["PVE_UPS_TEST_PERL"]).resolve()
        self.cycle(NODES, (common / "PVE/API2/Nodes.pm").read_bytes())
        self.cycle(VIEW, (common.parent / "pve-manager/index.html.tpl")
                   .read_bytes())
        integration.install_nodes(self.folder / NODES)
        loader = LIBRARY / "PVEToolkit.pm"
        content = (CORE / loader).read_text()
        content = content.replace("/usr/share/", "./usr/share/")
        (self.folder / loader).write_text(content)
        # The loader needs the Core module that talks to the services.
        bridge = LIBRARY.parent / "PVEToolkit/Bridge.pm"
        (self.folder / bridge).parent.mkdir(parents=True, exist_ok=True)
        (self.folder / bridge).write_bytes((CORE / bridge).read_bytes())
        route = SHARE / "optional-api/UPSHistory.pm"
        for state in ("absent", "present"):
            if state == "present":
                (self.folder / route).parent.mkdir(parents=True)
                (self.folder / route).write_bytes((UPS / route).read_bytes())
            command = ["/usr/bin/perl", "-T", "-I./usr/share/perl5",
                       f"-I{common}", ROOT / "tests/ups_registration.pl",
                       state]
            result = subprocess.run(command, cwd=self.folder, timeout=10,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0,
                             result.stdout + result.stderr)
            self.assertFalse(result.stderr)
