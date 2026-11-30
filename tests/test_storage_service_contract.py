"""Check the native-first service expectation without systemd access."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def literal(name: str, filename: str):
    """Read a static service contract without importing host code."""
    path = next(ROOT.rglob(filename))
    tree = ast.parse(path.read_text())
    return next(ast.literal_eval(node.value) for node in tree.body
                if isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == name
                        for t in node.targets))


class StorageServiceContractTests(unittest.TestCase):
    """Avoid requiring the retired manager in health/QA checks."""

    def test_doctor_does_not_require_legacy_daemon(self):
        services = literal('SERVICE_OWNERS', 'suite_doctor.py')
        self.assertNotIn('pve-toolkit-storage.service', services)
        for service in ('iscsid.service', 'open-iscsi.service',
                        'multipathd.service'):
            self.assertEqual(services[service], 'initiator')

    def test_transport_services_remain_advisory(self):
        self.assertEqual(literal('TRANSPORT_UNITS', 'doctor_health.py'),
                         {'iscsid.service', 'open-iscsi.service',
                          'multipathd.service'})

    def test_qa_does_not_require_legacy_daemon(self):
        services = literal('SUITE_SERVICES', 'live_rc_preflight.py')
        self.assertNotIn('pve-toolkit-storage.service', services)
        self.assertIn('pve-toolkit-sriovd.service', services)
        self.assertIn('pve-toolkit-timesyncd.service', services)
