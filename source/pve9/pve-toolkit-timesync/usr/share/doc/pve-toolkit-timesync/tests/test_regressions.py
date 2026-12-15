"""Regression tests for archive refusal, safety and package lifecycle contracts."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.environ.get("PVETK_TIMESYNC_TEST_ROOT", Path(__file__).resolve().parents[5]))
CONTROL_ROOT = Path(os.environ.get("PVETK_TIMESYNC_CONTROL_DIR", ROOT / "DEBIAN"))
PYROOT = ROOT / "usr/lib/python3/dist-packages"
# In a source checkout the socket bridge lives in the Core package folder;
# on an installed node it is already in the system Python path.
CORE_PYROOT = ROOT.parent / "pve-toolkit-core/usr/lib/python3/dist-packages"
for folder in (PYROOT, CORE_PYROOT):
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import pve_toolkit_bridge as bridge  # noqa: E402
from pve_toolkit_timesync import audit_log, logs_support  # noqa: E402
from pve_toolkit_timesync.api.application import ApiApplication  # noqa: E402
from pve_toolkit_timesync.api import server as transport  # noqa: E402


def _bridge_call(method: str, path: str, body: dict | None = None) -> int:
    """Send one request line through the real service boundary; return status."""
    line = json.dumps({"method": method, "path": path, "body": body or {},
                       "userid": "root@pam"}).encode() + b"\n"
    status, _payload = bridge.run_dispatcher(transport.dispatch, line)
    return status


class ArchiveRouteTests(unittest.TestCase):
    """Verify legacy archive refusal at the service boundary."""

    def setUp(self) -> None:
        self.old_node = transport.APP.node
        transport.APP.node = "testnode"
        self.addCleanup(setattr, transport.APP, "node", self.old_node)

    def test_archive_post_refused(self) -> None:
        status = _bridge_call("POST", "/api/nodes/testnode/v1/support/bundle",
                              {"include_vms": True})
        self.assertEqual(status, 409)

    def test_archive_download_refused_without_touching_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            name = "pve-toolkit-timesync-support-testnode-20260921T000000Z.tar.gz"
            path = Path(tmp) / name
            path.write_bytes(b"retained evidence")
            for route in ("last", "download?filename=" + name):
                status = _bridge_call(
                    "GET", "/api/nodes/testnode/v1/support/bundle/" + route)
                self.assertEqual(status, 409)
            self.assertEqual(path.read_bytes(), b"retained evidence")


class SafetyTests(unittest.TestCase):
    """Verify bundle safety, request whitelisting, and audit wrapper behavior."""

    def test_retired_collectors_absent(self) -> None:
        for name in ("_command", "_redact", "_config_report", "_vm_report", "BundleFile"):
            self.assertFalse(hasattr(logs_support, name))

    def test_mutation_body_rejects_discovery_fields(self) -> None:
        app = ApiApplication()
        with self.assertRaises(ValueError):
            app._schema_body({"mode": "kvm", "hardware_guest_phcs": [{"device": "/dev/ptp0"}]}, {"mode"})

    def test_audit_event_uses_native_logging(self) -> None:
        with patch.object(audit_log.logger, "log") as emit:
            audit_log.event("INFO", "vm.configure", action="configure", user="private")
        row = json.loads(emit.call_args.args[2])
        self.assertEqual(row["action"], "vm.configure")
        self.assertNotIn("user", row)
        self.assertNotIn("requested_action", row)

    def test_retired_archive_directory_helpers_absent(self) -> None:
        for name in ("_BUNDLE_DIR", "_ensure_bundle_dir", "_build_archive"):
            self.assertFalse(hasattr(logs_support, name))


class StaticRegressionTests(unittest.TestCase):
    """Check UI/package contracts that do not require a live PVE host."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.logs_js = (ROOT / "usr/lib/pve-toolkit-timesync/pve-integration/src/50-logs.js").read_text()
        cls.api_js = (ROOT / "usr/lib/pve-toolkit-timesync/pve-integration/src/10-api.js").read_text()
        cls.postinst = (CONTROL_ROOT / "postinst").read_text()
        cls.native_api = (ROOT / "usr/share/perl5/PVE/API2/PVEToolkit/TimeSync.pm").read_text()

    def test_archive_download_navigation_removed(self) -> None:
        self.assertNotIn("document.createElement('iframe')", self.logs_js)
        self.assertNotIn("window.location.assign(path)", self.logs_js)

    def test_archive_controls_removed(self) -> None:
        self.assertNotIn("/support/bundle", self.logs_js)
        self.assertNotIn("startBundleDownload", self.logs_js)
        self.assertIn("Log observations", self.logs_js)

    def test_missing_node_404_501_is_informational(self) -> None:
        self.assertIn("status === 501", self.api_js)
        self.assertIn("(status === 404 && /method.*not implemented|plugin.*not installed|not available on node/i.test(message))", self.api_js)
        self.assertIn("pvetkTimesyncUnavailable", self.api_js)

    def test_upgrade_restarts_backend(self) -> None:
        self.assertIn('pvetk_service restart "$SERVICE"', self.postinst)
        self.assertNotIn('systemctl enable --now "$SERVICE"', self.postinst)

    def test_postinst_accepts_valid_dpkg_trigger_states(self) -> None:
        self.assertIn('runtime_check.py --package pve-toolkit-timesync', self.postinst)
        self.assertLess(self.postinst.index('runtime_check.py'), self.postinst.index('"$INTEGRATION"'))

    def test_native_api_returns_json_only(self) -> None:
        """The native API never streams files; it only returns JSON objects."""
        self.assertNotIn("Content-Disposition", self.native_api)
        self.assertIn("returns => { type => 'object'", self.native_api)
        self.assertIn("PVE::PVEToolkit::Bridge::register_routes", self.native_api)


if __name__ == "__main__":
    unittest.main(verbosity=2)
