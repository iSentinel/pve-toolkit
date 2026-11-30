"""Test planning policy without modifying storage."""
import unittest
from dataclasses import replace

from tools.storage_ownership import Connection, Decision, select_workflow


class StorageOwnershipTests(unittest.TestCase):
    base = Connection('nvmeof', 'tcp', 'none', True, True)

    def test_native_tcp(self):
        self.assertEqual(select_workflow(self.base), Decision.NATIVE)

    def test_rdma_extension_review(self):
        row = replace(self.base, transport='rdma')
        self.assertEqual(select_workflow(row), Decision.EXTENSION)

    def test_security_not_downgraded(self):
        for flag in ('tls', 'authenticated', 'source_binding'):
            row = replace(self.base, **{flag: True})
            self.assertEqual(select_workflow(row), Decision.EXTENSION)

    def test_native_owner_protected(self):
        row = replace(self.base, owner='native', transport='rdma')
        self.assertEqual(select_workflow(row), Decision.BLOCKED)

    def test_existing_toolkit_owner_not_transferred(self):
        row = replace(self.base, owner='toolkit')
        self.assertEqual(select_workflow(row), Decision.EXTENSION)

    def test_unknown_owner_and_partial_inventory(self):
        for change in ({'owner': 'unknown'}, {'inventory_complete': False}):
            self.assertEqual(select_workflow(replace(self.base, **change)),
                             Decision.BLOCKED)

    def test_missing_native_api_no_legacy_fallback(self):
        row = replace(self.base, native_api_available=False)
        self.assertEqual(select_workflow(row), Decision.BLOCKED)

    def test_native_iscsi(self):
        row = replace(self.base, protocol='iscsi')
        self.assertEqual(select_workflow(row), Decision.NATIVE)

    def test_unknown_transport(self):
        row = replace(self.base, transport='fc')
        self.assertEqual(select_workflow(row), Decision.BLOCKED)
