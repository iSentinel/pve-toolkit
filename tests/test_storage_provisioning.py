"""Offline tests for advisory native provisioning without disk operations."""
from dataclasses import replace
import unittest

from tools.storage_provisioning import (DeviceEvidence, StorageRequest,
                                       Workflow, select_provisioning)


class ProvisioningTests(unittest.TestCase):
    """Exercise safe storage-type and scope routing."""

    local = DeviceEvidence('stable-id', 'local', ('pve1',), True, True,
                           False, False, True, True, 'none')
    san = replace(local, kind='san', visible_nodes=('pve1', 'pve2'),
                  exclusive_access_verified=None)
    request = StorageRequest('lvm', ('pve1',), False)

    def test_native_local_types(self):
        for kind, expected in (('lvm', Workflow.LOCAL_LVM),
                               ('lvmthin', Workflow.LOCAL_THIN),
                               ('ext4', Workflow.LOCAL_DIRECTORY),
                               ('xfs', Workflow.LOCAL_DIRECTORY)):
            plan = select_provisioning(self.local, replace(self.request, storage_type=kind))
            self.assertEqual(plan.workflow, expected)
            self.assertFalse(plan.apply_allowed)

    def test_shared_native_lvm(self):
        request = StorageRequest('lvm', ('pve1', 'pve2'), True)
        plan = select_provisioning(self.san, request)
        self.assertEqual(plan.workflow, Workflow.SHARED_LVM)
        self.assertFalse(plan.apply_allowed)

    def test_no_shared_non_lvm(self):
        for kind in ('lvmthin', 'ext4', 'xfs', 'zfs'):
            request = StorageRequest(kind, ('pve1', 'pve2'), True)
            self.assertEqual(select_provisioning(self.san, request).workflow,
                             Workflow.BLOCKED)

    def test_no_shared_local(self):
        self.assertEqual(select_provisioning(self.local, replace(self.request, shared=True)).workflow,
                         Workflow.BLOCKED)

    def test_incomplete_evidence_blocked(self):
        for change in ({'inventory_complete': False}, {'identity_verified': False},
                       {'identity': ''}, {'native_workflow_available': False}):
            self.assertEqual(select_provisioning(replace(self.local, **change), self.request).workflow,
                             Workflow.BLOCKED)

    def test_unknown_or_existing_data_blocked(self):
        for key in ('in_use', 'has_signatures'):
            for value in (True, None):
                evidence = replace(self.local, **{key: value})
                self.assertEqual(select_provisioning(evidence, self.request).workflow,
                                 Workflow.BLOCKED)

    def test_owner_conflicts_blocked(self):
        for owner in ('unknown', 'toolkit', 'conflict'):
            self.assertEqual(select_provisioning(replace(self.local, owner=owner), self.request).workflow,
                             Workflow.BLOCKED)

    def test_visibility_and_duplicate_scope(self):
        for nodes in ((), ('pve2',), ('pve1', 'pve1')):
            self.assertEqual(select_provisioning(self.local, replace(self.request, nodes=nodes)).workflow,
                             Workflow.BLOCKED)

    def test_san_single_node_exclusivity_required(self):
        self.assertEqual(select_provisioning(self.san, self.request).workflow,
                         Workflow.BLOCKED)
        exclusive = replace(self.san, exclusive_access_verified=True)
        self.assertEqual(select_provisioning(exclusive, self.request).workflow,
                         Workflow.LOCAL_LVM)

    def test_san_non_lvm_needs_review(self):
        exclusive = replace(self.san, exclusive_access_verified=True)
        for kind in ('lvmthin', 'ext4', 'xfs', 'zfs'):
            plan = select_provisioning(exclusive, replace(self.request, storage_type=kind))
            self.assertEqual(plan.workflow, Workflow.REVIEW)
            self.assertFalse(plan.apply_allowed)

    def test_local_zfs_deferred(self):
        plan = select_provisioning(self.local, replace(self.request, storage_type='zfs'))
        self.assertEqual(plan.workflow, Workflow.REVIEW)
        self.assertFalse(plan.apply_allowed)

    def test_local_device_multiple_nodes_conflict(self):
        device = replace(self.local, visible_nodes=('pve1', 'pve2'))
        self.assertEqual(select_provisioning(device, self.request).workflow,
                         Workflow.BLOCKED)
