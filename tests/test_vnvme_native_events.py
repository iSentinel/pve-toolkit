"""Exercise native event emitters with intercepted transport, never host logs."""
import importlib
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'source/pve9/pve-toolkit-vnvme'
PERL = PACKAGE / 'usr/share/perl5'
ENGINE = PACKAGE / 'usr/lib/pve-toolkit-vnvme/engine'
sys.path.insert(0, str(ENGINE))
EVENTS = importlib.import_module('pve_toolkit_vnvme.diagnostics')


class NativeEventTests(unittest.TestCase):
    """Verify fixed data and failure isolation for both implementations."""

    def test_engine_metadata_only(self):
        with patch.object(EVENTS.syslog, 'syslog') as sink:
            EVENTS.log_event('WARN', 'cli.error', vmid=101, user='private',
                             command='private', error='private', status='error',
                             duration_ms=42)
        priority, raw = sink.call_args.args
        self.assertEqual(priority, EVENTS.syslog.LOG_WARNING)
        self.assertEqual(json.loads(raw), {
            'schema': 'pve-toolkit/vnvme-event/1', 'level': 'WARN',
            'event': 'cli.error', 'component': 'engine', 'status': 'error',
            'duration_ms': 42,
        })

    def test_engine_invalid_values_and_transport_failure(self):
        for value in (True, -1, 86_400_001, '42', float('inf')):
            record = EVENTS._event_record('private', 'private', {
                'status': ['private'], 'duration_ms': value})
            self.assertEqual(record, {'schema': 'pve-toolkit/vnvme-event/1',
                                      'level': 'INFO', 'event': 'unknown',
                                      'component': 'engine'})
        with patch.object(EVENTS.syslog, 'syslog', side_effect=OSError('fixture')):
            self.assertIsNone(EVENTS.log_event('ERROR', 'cli.error'))

    def test_perl_metadata_only_and_fixed_priority(self):
        result = self.perl(r'''
local *Sys::Syslog::syslog=sub { print encode_json([@_]); };
log_event('WARN','activation.pre-start.error',vmid=>101,user=>'private',
    component=>'private',command=>'private',error=>'private',status=>'error',duration_ms=>42);
''')
        self.assertEqual(result[:2], ['warning', '%s'])
        self.assertEqual(json.loads(result[2]), {
            'schema': 'pve-toolkit/vnvme-event/1', 'level': 'WARN',
            'event': 'activation.pre-start.error', 'component': 'activation',
            'status': 'error', 'duration_ms': 42,
        })

    def test_perl_invalid_values_and_transport_failure(self):
        result = self.perl(r'''
my @records;
local *Sys::Syslog::syslog=sub { push @records,decode_json($_[2]); };
for my $duration ([], -1, 86400001, '1e3') {
    log_event('private','private',status=>[],duration_ms=>$duration);
}
{ local *Sys::Syslog::syslog=sub { die 'fixture'; }; log_event('ERROR','operation.error'); }
print encode_json(\@records);
''')
        expected = {'schema': 'pve-toolkit/vnvme-event/1', 'level': 'INFO',
                    'event': 'unknown', 'component': 'pve-api'}
        self.assertEqual(result, [expected] * 4)

    def perl(self, source):
        """Execute the real Perl emitter with a synthetic sink."""
        command = ['perl', '-I', str(PERL), '-MPVE::VirtualNVMe::Log=log_event',
                   '-MJSON::PP=encode_json,decode_json', '-e', source]
        result = subprocess.run(command, check=True, capture_output=True,
                                text=True, timeout=5)
        return json.loads(result.stdout)

    def test_retired_filesystem_lifecycle_absent(self):
        self.assertFalse((PACKAGE / 'etc/logrotate.d/pve-toolkit-vnvme').exists())
        self.assertFalse((PACKAGE / 'DEBIAN/conffiles').exists())
        for name in ('postinst', 'postrm'):
            content = (PACKAGE / 'DEBIAN' / name).read_text()
            for retired in ('manager.log', 'vnvme-bundles', 'logrotate',
                            '/var/log/pve-toolkit-vnvme'):
                self.assertNotIn(retired, content)
        self.assertFalse(hasattr(EVENTS, 'LOG_PATH'))

    def test_cli_json_stdout_and_error_event(self):
        cli = importlib.import_module('pve_toolkit_vnvme.cli')
        args = SimpleNamespace(command='attach', vmid=101, dry_run=True)
        for status, expected_code in [('ok', 0), ('error', 2)]:
            response = {'status': status, 'message': 'fixture'}
            output = StringIO()
            with (patch.object(cli, 'parser') as parser,
                  patch.object(cli, 'ProxmoxClient'),
                  patch.object(cli, 'dispatch', return_value=response),
                  patch.object(EVENTS.syslog, 'syslog') as sink,
                  redirect_stdout(output)):
                parser.return_value.parse_args.return_value = args
                self.assertEqual(cli.main(), expected_code)
            self.assertEqual(json.loads(output.getvalue()), response)
            self.assertEqual(sink.call_count, 2)
            self.assertEqual(json.loads(sink.call_args.args[1])['event'],
                             'cli.ok' if status == 'ok' else 'cli.error')
