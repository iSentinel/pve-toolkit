"""Test the extracted UPS package and read its maintainer scripts.

Nothing is installed and no maintainer script is run.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.package_contract import parse_control
from tools.private_build_check import build, run, validate_tree

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "addons/ups/pve-toolkit-ups"


class PackageTests(unittest.TestCase):
    """Build once and exercise only the isolated archive payload."""

    @classmethod
    def setUpClass(cls) -> None:
        """Verify guards and extract data files into a disposable directory."""
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        validate_tree(PACKAGE)
        build(PACKAGE, cls.folder)
        archive = cls.folder / "private.deb"
        cls.prefix = cls.folder / "extract"
        run(["/usr/bin/dpkg-deb", "-x", str(archive), str(cls.prefix)])
        cls.command = cls.prefix / "usr/bin/pve-toolkit-ups"

    def invoke(self, *args: str, expected: int = 0) -> str:
        """Ignore the checkout and any Python search path overrides."""
        result = subprocess.run(
            [sys.executable, "-IB", str(self.command), *args],
            cwd=self.folder, timeout=8, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stdout

    def test_optional(self) -> None:
        """Keep NUT drivers optional and configuration outside the package."""
        fields = parse_control(PACKAGE / "DEBIAN/control")
        self.assertEqual(fields["Suggests"], "nut-client")
        self.assertNotIn("nut-", fields["Depends"])
        self.assertNotIn("Recommends", fields)
        self.assertFalse((self.prefix / "etc").exists())
        self.assertTrue(self.command.stat().st_mode & 0o111)
        view = self.prefix / "usr/share/pve-manager/js/pve-toolkit-ups.js"
        self.assertTrue(view.is_file())

    def test_maintainer_scripts(self) -> None:
        """Install and removal reload PVE and never delete histories."""
        scripts = {name: (PACKAGE / "DEBIAN" / name).read_text()
                   for name in ("preinst", "postinst", "prerm", "postrm")}
        self.assertIn("runtime_check.py --package pve-toolkit-ups",
                      scripts["postinst"])
        self.assertIn("pvetk_request_refresh", scripts["postinst"])
        self.assertIn("dpkg-trigger --no-await pve-toolkit-pve-refresh",
                      scripts["postrm"])
        for name, text in scripts.items():
            # Only the commands count, not the explaining comments.
            code = "\n".join(
                line for line in text.splitlines()
                if not line.lstrip().startswith("#"))
            with self.subTest(script=name):
                self.assertNotIn("/var/lib/pve-toolkit-ups", code)
                # The package never enables or starts a collector.
                self.assertNotIn("systemctl enable", code)
                self.assertNotIn("systemctl start", code)

    def test_schedule(self) -> None:
        """Ship one timer template that only an operator can enable."""
        units = self.prefix / "usr/lib/systemd/system"
        base = "pve-toolkit-ups-collect@"
        self.assertEqual(sorted(p.name for p in units.iterdir()),
                         ["pve-toolkit-ups-battery@.timer",
                          base + ".service", base + ".timer",
                          "pve-toolkit-ups-notify@.service"])
        service = (units / (base + ".service")).read_text()
        timer = (units / (base + ".timer")).read_text()
        # The timer can be enabled for boot, but no instance is preset.
        self.assertNotIn("[Install]", service)
        self.assertIn("[Install]\nWantedBy=timers.target\n", timer)
        self.assertNotIn("DefaultInstance", timer)
        self.assertIn("OnUnitInactiveSec=60s", timer)
        self.assertIn("Unit=" + base + "%i.service", timer)
        # The timer for battery power only runs next to the regular one.
        battery = (units / "pve-toolkit-ups-battery@.timer").read_text()
        self.assertNotIn("[Install]", battery)
        for line in (f"Requisite={base}%i.timer", f"After={base}%i.timer",
                     f"PartOf={base}%i.timer", f"Unit={base}%i.service",
                     "OnActiveSec=10s"):
            self.assertIn(line + "\n", battery)
        self.assertIn("PrivateDevices=yes", service)
        self.assertIn("ProtectSystem=strict", service)
        self.assertIn("ExecStart=/usr/bin/pve-toolkit-ups collect --ups %i",
                      service)
        # This also runs after a missing reading.
        self.assertIn("ExecStopPost=-/usr/bin/systemctl start --no-block "
                      "pve-toolkit-ups-notify@%i.service", service)
        notifier = (units / "pve-toolkit-ups-notify@.service").read_text()
        self.assertNotIn("[Install]", notifier)
        self.assertIn("ExecStart=/usr/bin/pve-toolkit-ups notify --ups %i",
                      notifier)
        plan = json.loads(self.invoke("collect", "--ups", "lab", "--dry-run"))
        self.assertEqual(plan["command"], ["/usr/bin/upsc", "lab@127.0.0.1"])
        self.invoke("collect", "--ups", "lab@elsewhere", "--dry-run",
                    expected=1)
        self.invoke("collect", "--ups", "lab", "--simulate", "low",
                    expected=2)

    def test_commands(self) -> None:
        """Expose only observation and reporting commands."""
        self.assertIn("observe", self.invoke("--help"))
        for command in ("observe", "history", "inventory", "collect",
                        "notify", "schedule", "summary", "events"):
            self.assertIn("--dry-run", self.invoke(command, "--help"))
        self.invoke("shutdown", expected=2)
        self.invoke("calibrate", expected=2)
        plan = json.loads(self.invoke("inventory", "--dry-run"))
        self.assertEqual(plan["rounds"], 2)

    def test_events(self) -> None:
        """Verify the extracted CLI accepts a finite offline export."""
        plan = self.invoke("events", "--system", "lab", "--dry-run")
        self.assertTrue(json.loads(plan)["dry_run"])
        result = subprocess.run(
            [sys.executable, "-IB", str(self.command), "events",
             "--system", "lab"], input="{}\n", cwd=self.folder, timeout=8,
            capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout)["coverage"], "unknown")

    def test_history(self) -> None:
        """Exercise the packaged SQLite writer, reader and HTML renderer."""
        for state in ("online", "low", "recovery"):
            self.invoke("history", "lab.db", "--simulate", state)
        report = json.loads(self.invoke("history", "lab.db", "--show"))
        self.assertEqual(len(report["samples"]), 3)
        self.assertFalse(report["diagnostics"]["shutdown_allowed"])
        page = self.invoke("history", "lab.db", "--html")
        self.assertIn("low battery cleared", page)
        self.assertEqual(page.count("<svg "), 5)

    def test_capture(self) -> None:
        """Verify offline import works without the repository helpers."""
        data = self.folder / "snapshot.dev"
        data.write_text("ups.status: OL\nups.load: 42\n")
        row = json.loads(self.invoke("observe", "--capture", str(data)))
        self.assertEqual(row["snapshot"]["load_percent"], 42)
        self.assertEqual(row["source"], "offline-capture")
