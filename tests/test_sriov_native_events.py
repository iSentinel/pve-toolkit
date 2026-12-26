"""Verify fixed native event metadata and retirement of old filesystem hooks."""
import importlib
import json
import os
import re
import socket
import tempfile
import unittest
from unittest.mock import patch

from test_module_socket_bridge import ROOT

AUDIT = importlib.import_module('pve_toolkit_sriov.audit')
CTL = importlib.import_module('pve_toolkit_sriov.ctl')
PACKAGE = ROOT / 'source/pve9/pve-toolkit-sriov'


class SriovNativeEventTests(unittest.TestCase):
    """Exercise native structured event contract without real host logging."""

    def test_arbitrary_request_fields_are_not_emitted(self):
        with patch.object(AUDIT.logger, 'log') as log:
            AUDIT.write_event('INFO', 'mutation.complete', 'private text',
                              actor='private@pam', result={'secret': 'fixture'},
                              command=['private'], error='private', vmid=101,
                              status='success', duration_ms=42)
        level, fmt, payload = log.call_args.args
        self.assertEqual((level, fmt), ('INFO', '{}'))
        self.assertEqual(json.loads(payload), {
            'schema': 'pve-toolkit/sriov-event/1', 'level': 'INFO',
            'action': 'mutation.complete', 'status': 'success', 'duration_ms': 42,
        })

    def test_unknown_and_invalid_metadata_are_not_copied(self):
        with patch.object(AUDIT.logger, 'log') as log:
            AUDIT.write_event('private-level', 'private-action', 'private',
                              status='private-status', duration_ms=True)
        self.assertEqual(json.loads(log.call_args.args[2]), {
            'schema': 'pve-toolkit/sriov-event/1', 'level': 'INFO', 'action': 'unknown',
        })
        for value in (-1, 86_400_001, float('inf'), '42'):
            self.assertNotIn('duration_ms', AUDIT._event_record(
                'WARNING', 'restore.retry', {'duration_ms': value}))

    def test_every_written_action_is_known(self):
        code = ''.join(path.read_text() for path in PACKAGE.rglob('*.py'))
        actions = set(re.findall(
            r'write_event\(\s*"[A-Z]+",\s*"([a-z.-]+)"', code))
        self.assertIn('recovery.release', actions)
        self.assertEqual(actions - AUDIT.EVENT_ACTIONS, set())

    def test_command_events_reach_the_system_log(self):
        with tempfile.TemporaryDirectory() as folder, \
             socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as log, \
             patch.dict(os.environ):
            os.environ.pop('JOURNAL_STREAM', None)
            address = folder + '/log'
            self.assertIsNone(CTL._log_to_journal(address))
            log.bind(address)
            log.settimeout(5)
            sink = CTL._log_to_journal(address)
            try:
                AUDIT.write_event('WARNING', 'state.forget')
            finally:
                AUDIT.logger.remove(sink)
            line = log.recv(4096).decode()
            os.environ['JOURNAL_STREAM'] = '8:1'
            self.assertIsNone(CTL._log_to_journal(address))
        self.assertIn('pve-toolkit-sriovctl: {', line)
        self.assertIn('"action":"state.forget"', line)

    def test_logger_failure_is_not_a_recovery_failure(self):
        with patch.object(AUDIT.logger, 'log', side_effect=OSError('fixture')):
            self.assertIsNone(AUDIT.write_event('ERROR', 'restore.failed'))

    def test_retired_log_and_archive_lifecycle_hooks_absent(self):
        self.assertFalse((PACKAGE / 'etc/logrotate.d/pve-toolkit-sriov').exists())
        for filename in ('postinst', 'postrm', 'conffiles'):
            content = (PACKAGE / 'DEBIAN' / filename).read_text()
            for retired in ('manager.jsonl', 'sriov-bundles', '/var/log/pve-toolkit-sriov'):
                self.assertNotIn(retired, content)
        postrm = (PACKAGE / 'DEBIAN/postrm').read_text()
        self.assertNotIn('rm -', postrm)
        for name in ('recent_records', 'log_path', '_ensure_log_file'):
            self.assertFalse(hasattr(AUDIT, name))
