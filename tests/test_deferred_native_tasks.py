"""Test conservative native task observation without restarting services."""
import json
import subprocess
import unittest
from unittest.mock import patch

from test_core_integration_admission import load


class DeferredTaskTests(unittest.TestCase):
    """Active legacy and current SSH workers both block a refresh."""

    def observe(self, task_type, state='running', override=None):
        module = load('deferred_refresh')
        upid = f'UPID:node1:00000001:00000002:00000003:{task_type}:node2:fixture@pam:'
        row = {'upid': upid, 'type': task_type, 'endtime': 1}
        info = {'upid': upid, 'type': task_type, 'node': 'node1', 'status': state}
        info.update(override or {})
        responses = [subprocess.CompletedProcess([], 0, json.dumps(value), '')
                     for value in ([row], info)]
        with patch.object(module.subprocess, 'run', side_effect=responses):
            return module.suite_tasks_busy(), upid

    def test_current_and_old_tasks(self):
        for task_type in ('pvetoolkitsshcheck', 'pvetoolkitsshrepair',
                          'swsshcheck', 'swsshrepair'):
            with self.subTest(task_type=task_type):
                busy, upid = self.observe(task_type)
                self.assertEqual(busy, [upid])
                self.assertEqual(self.observe(task_type, 'stopped')[0], [])

    def test_mismatch_refuses(self):
        for field in ('upid', 'type', 'node', 'status'):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                self.observe('pvetoolkitsshcheck', override={field: 'wrong'})
