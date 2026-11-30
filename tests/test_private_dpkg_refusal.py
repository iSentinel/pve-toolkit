"""Test exact refusal classification without executing privileged dpkg."""
import unittest

from tools.private_dpkg_refusal import REFUSAL, verify_result

PACKAGE = 'pve-toolkit-storage'
ERROR = REFUSAL + '\npre-installation script subprocess returned error exit status 2'
STATUS = f'Package: {PACKAGE}\nStatus: install ok not-installed\n'


class DpkgRefusalTests(unittest.TestCase):
    """Reject incidental errors and unexpected unpacked files."""

    def test_guard_refusal(self):
        self.assertTrue(verify_result(1, ERROR, STATUS, [], PACKAGE)['guard_verified'])

    def test_generic_dpkg_failure(self):
        self.assertFalse(verify_result(1, 'missing shell', STATUS, [], PACKAGE)['guard_verified'])

    def test_unpacked_payload(self):
        self.assertFalse(verify_result(1, ERROR, STATUS, ['usr/file'], PACKAGE)['guard_verified'])

    def test_installed_status(self):
        status = STATUS.replace('not-installed', 'installed')
        self.assertFalse(verify_result(1, ERROR, status, [], PACKAGE)['guard_verified'])

    def test_wrong_package(self):
        self.assertFalse(verify_result(1, ERROR, STATUS, [], 'other')['guard_verified'])

    def test_wrong_return_code(self):
        self.assertFalse(verify_result(0, ERROR, STATUS, [], PACKAGE)['guard_verified'])
