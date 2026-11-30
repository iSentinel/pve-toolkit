"""Regression tests for download, bundle safety, and package lifecycle contracts."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.environ.get("PVETK_TIMESYNC_TEST_ROOT", Path(__file__).resolve().parents[5]))
CONTROL_ROOT = Path(os.environ.get("PVETK_TIMESYNC_CONTROL_DIR", ROOT / "DEBIAN"))
PYROOT = ROOT / "usr/lib/python3/dist-packages"
if str(PYROOT) not in sys.path:
    sys.path.insert(0, str(PYROOT))

from pve_toolkit_timesync import audit_log, logs_support  # noqa: E402
from pve_toolkit_timesync.api.application import ApiApplication  # noqa: E402
from pve_toolkit_timesync.api import server as transport
from pve_toolkit_timesync.api.server import RequestHandler, ThreadingHTTPServer  # noqa: E402


class HttpServerMixin:
    """Start the real package handler with test-only ticket and CSRF fixtures."""

    def setUp(self) -> None:
        super().setUp()
        self.old_node = RequestHandler.app.node
        ticket = patch.object(transport, "authenticate_ticket",
                              return_value=transport.AuthUser("root@pam"))
        csrf = patch.object(transport, "validate_csrf", return_value=True)
        ticket.start()
        csrf.start()
        self.addCleanup(ticket.stop)
        self.addCleanup(csrf.stop)
        RequestHandler.app.node = "testnode"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), RequestHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        RequestHandler.app.node = self.old_node
        super().tearDown()


class DownloadApiTests(HttpServerMixin, unittest.TestCase):
    """Verify legacy archive refusal through the loopback HTTP handler."""

    def test_archive_post_refused(self) -> None:
        request = urllib.request.Request(
            self.base + "/api/nodes/testnode/v1/support/bundle",
            data=b'{"include_vms":true}', method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(exc.exception.code, 409)

    def test_archive_download_refused_without_touching_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            name = "pve-toolkit-timesync-support-testnode-20260921T000000Z.tar.gz"
            path = Path(tmp) / name
            path.write_bytes(b"retained evidence")
            for route in ("last", "download?filename=" + name):
                url = self.base + "/api/nodes/testnode/v1/support/bundle/" + route
                with self.assertRaises(urllib.error.HTTPError) as exc:
                    urllib.request.urlopen(url, timeout=5)
                self.assertEqual(exc.exception.code, 409)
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
        cls.proxy = (ROOT / "usr/lib/pve-toolkit-timesync/pve-integration/perl/PVEToolkitTimeSyncProxy.pm").read_text()

    def test_archive_download_navigation_removed(self) -> None:
        self.assertNotIn("document.createElement('iframe')", self.logs_js)
        self.assertNotIn("window.location.assign(path)", self.logs_js)

    def test_archive_controls_removed(self) -> None:
        self.assertNotIn("/support/bundle", self.logs_js)
        self.assertNotIn("startBundleDownload", self.logs_js)
        self.assertIn("Log observations", self.logs_js)

    def test_missing_node_404_501_is_informational(self) -> None:
        self.assertIn("error.status === 501", self.api_js)
        self.assertIn("error.status === 404 && /method.*not implemented|plugin.*not installed|not available on node/i.test(message)", self.api_js)
        self.assertIn("pvetkTimesyncUnavailable", self.api_js)

    def test_upgrade_restarts_backend(self) -> None:
        self.assertIn('pvetk_service restart "$SERVICE"', self.postinst)
        self.assertNotIn('systemctl enable --now "$SERVICE"', self.postinst)

    def test_postinst_accepts_valid_dpkg_trigger_states(self) -> None:
        self.assertIn('runtime_check.py --package pve-toolkit-timesync', self.postinst)
        self.assertLess(self.postinst.index('runtime_check.py'), self.postinst.index('"$INTEGRATION"'))

    def test_proxy_refuses_download_headers(self) -> None:
        self.assertNotIn("header('Content-Disposition'", self.proxy)
        self.assertNotIn("header('X-PVE-Toolkit-TimeSync-Stream'", self.proxy)
        self.assertIn("_json_observation($data, $upstream)", self.proxy)


if __name__ == "__main__":
    unittest.main(verbosity=2)
