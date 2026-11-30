"""Test independent Time Sync event metadata and retired log admission."""
import json
import unittest
from unittest.mock import patch

import test_timesync_state_contract as fixture
from pve_toolkit_timesync import audit_log, logs_support


class LogBoundary(unittest.TestCase):
    """Never read or write inherited history for current operations."""

    def test_metadata_only(self):
        """Exclude arbitrary context, including request data and actor."""
        with patch.object(audit_log.logger, 'log') as emit:
            audit_log.event('INFO', 'vm.configure', phase='start', status='started',
                            user='private', error='private', vmid=101, duration_ms=2)
        self.assertEqual(json.loads(emit.call_args.args[2]), {
            'schema': 'pve-toolkit/timesync-event/1', 'action': 'vm.configure',
            'phase': 'start', 'status': 'started', 'duration_ms': 2})

    def test_failure_preserves_exception(self):
        """Do not serialize exception text or alter the original outcome."""
        with patch.object(audit_log.logger, 'log') as emit:
            with self.assertRaisesRegex(ValueError, 'private'):
                with audit_log.operation('host.configure'):
                    raise ValueError('private')
        self.assertEqual(emit.call_count, 2)
        self.assertNotIn('private', emit.call_args.args[2])
        self.assertEqual(json.loads(emit.call_args.args[2])['status'], 'failed')

    def test_invalid_metadata_and_sink_failure(self):
        """Unknown event names are not echoed; sink failures are fail-open."""
        with patch.object(audit_log.logger, 'log', side_effect=OSError) as emit:
            audit_log.event('INFO', 'untrusted')
            emit.assert_not_called()
            audit_log.event('INFO', 'vm.inspect', duration_ms=float('nan'), status=[])
            self.assertNotIn('duration_ms', json.loads(emit.call_args.args[2]))

    def test_retired_http_paths_before_dispatch(self):
        """Old local and peer log requests cannot reach the reader."""
        app = fixture.TASK.ApiApplication()
        with patch.object(app, '_dispatch_authorized') as dispatch:
            for node in (app.node, 'other'):
                for path in ('/logs', '/logs?source=audit', '/logs/download'):
                    with self.assertRaises(fixture.TASK.ApiError) as exc:
                        app.dispatch('GET', f'/api/nodes/{node}/v1{path}', {}, fixture.USER)
                    self.assertEqual(exc.exception.status, 409)
            dispatch.assert_not_called()

    def test_importable_reader_refused(self):
        """Old reader refuses all scopes, before accessing any filesystem."""
        for source in ('plugin', 'audit', 'all', 'chrony'):
            with self.assertRaises(RuntimeError):
                logs_support.get_logs(source, 300, 'all', '', '24h')

    def test_payload_no_history_file_or_rotation(self):
        """Core and Time Sync no longer ship the old log path."""
        root = fixture.ROOT / 'source/pve9'
        paths = ['pve-toolkit-core/usr/share/perl5/PVE/API2/Storage/PVEToolkitScan.pm',
                 'pve-toolkit-core/usr/share/pve-toolkit/suite_support.py',
                 'pve-toolkit-timesync/DEBIAN/postinst']
        for path in paths:
            self.assertNotIn('/var/log/pve-toolkit-timesync', (root / path).read_text())
        self.assertFalse((root / 'pve-toolkit-timesync/etc/logrotate.d/pve-toolkit-timesync').exists())
