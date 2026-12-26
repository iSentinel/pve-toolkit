"""Exercise bounded Perl capture with disposable Linux subprocesses only."""
import json
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

from test_vnvme_recovery_authority import STUBS

ROOT = Path(__file__).resolve().parents[1]
PERL = ROOT / 'source/pve9/pve-toolkit-vnvme/usr/share/perl5'
HARNESS = r'''
use PVE::VirtualNVMe::Capture qw(capture_command);
use JSON::PP qw(encode_json);
my ($timeout,$limit,@command)=@ARGV;
my $result=eval { capture_command(\@command,$timeout,$limit) };
print encode_json($@ ? {error=>"$@"} : $result);
'''


class PerlCaptureTests(unittest.TestCase):
    """Verify byte limits, deadlines, cancellation and API failure semantics."""

    def command(self, code, timeout=3, limit=4096):
        return ['perl', '-I', str(PERL), '-e', HARNESS, '--',
                str(timeout), str(limit), sys.executable, '-c', code]

    def capture(self, code, timeout=3, limit=4096):
        result = subprocess.run(self.command(code, timeout, limit),
                                capture_output=True, check=True, timeout=6)
        return json.loads(result.stdout)

    def test_both_streams_and_status(self):
        result = self.capture('import sys; print("a"); print("b", file=sys.stderr); sys.exit(7)')
        self.assertEqual(result, {'stdout': 'a\n', 'stderr': 'b\n', 'status': 7 << 8})

    def test_exact_budget(self):
        result = self.capture('import os; os.write(1,b"a"*4096)')
        self.assertEqual(len(result['stdout']), 4096)

    def test_combined_budget_without_lines(self):
        result = self.capture('import os; os.write(1,b"a"*3000); os.write(2,b"b"*3000)')
        self.assertIn('output limit', result['error'])

    def test_deadline_after_eof(self):
        result = self.capture('import os,time; os.close(1); os.close(2); time.sleep(10)', .2)
        self.assertIn('deadline', result['error'])

    def test_inherited_pipe_deadline(self):
        result = self.capture('import os,time; os.fork(); time.sleep(10)', .2)
        self.assertIn('deadline', result['error'])
        self.assertNotIn('cleanup unverified', result['error'])

    def test_cancellation(self):
        with subprocess.Popen(self.command('import time; time.sleep(10)'),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            time.sleep(.15)
            proc.send_signal(signal.SIGTERM)
            stdout, _ = proc.communicate(timeout=3)
        self.assertIn('cancelled', json.loads(stdout)['error'])

    def test_quit_cancellation(self):
        """Match PVE worker cancellation on SIGQUIT as well as TERM."""
        with subprocess.Popen(self.command('import time; time.sleep(10)'),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            time.sleep(.15)
            proc.send_signal(signal.SIGQUIT)
            stdout, _ = proc.communicate(timeout=3)
        self.assertIn('cancelled', json.loads(stdout)['error'])

    def test_exec_failure(self):
        args = ['perl', '-I', str(PERL), '-e', HARNESS, '--', '1', '4096', '/nonexistent-fixture']
        result = subprocess.run(args, capture_output=True, check=True, timeout=3)
        self.assertNotEqual(json.loads(result.stdout)['status'], 0)

    def api(self, code):
        result = subprocess.run(['perl', '-I', str(PERL), '-e', STUBS + code, '/fixture'],
                                capture_output=True, check=True, timeout=5)
        return json.loads(result.stdout)

    def test_mutation_unknown_prevents_rollback(self):
        result = self.api(r'''
            local $PVE::VirtualNVMe::Helper::BUSY_CONTEXT={started=>1};
            no warnings 'redefine';
            local *PVE::VirtualNVMe::Helper::capture_command=sub { die "capture deadline exceeded\n" };
            eval { PVE::API2::VirtualNVMe::_run_helper('attach','--vmid','101') };
            my $failure=$@;
            eval { PVE::API2::VirtualNVMe::_rollback_all_disk_moves(101,[],[]) };
            print encode_json({failure=>$failure, rollback=>"$@",
                unknown=>$PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown}});
        ''')
        self.assertIn('outcome unknown', result['failure'])
        self.assertIn('rollback refused', result['rollback'])
        self.assertEqual(result['unknown'], 1)

    def test_readonly_preview(self):
        result = self.api(r'''
            no warnings 'redefine';
            local *PVE::VirtualNVMe::Helper::capture_command=sub { die "capture deadline exceeded\n" };
            eval { PVE::API2::VirtualNVMe::_run_helper('repair','--vmid','101') };
            print encode_json({error=>"$@"});
        ''')
        self.assertIn('read-only capture failed', result['error'])

    def test_invalid_version_refused(self):
        result = self.api(r'''
            no warnings 'redefine';
            local *PVE::VirtualNVMe::Helper::capture_command=sub { return {status=>0,stdout=>"0.1.0\nextra",stderr=>''} };
            print encode_json({version=>PVE::API2::VirtualNVMe::_helper_version()});
        ''')
        self.assertEqual(result['version'], 'unknown')


if __name__ == '__main__':
    unittest.main()
