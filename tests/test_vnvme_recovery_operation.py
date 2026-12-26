"""Check the durable record of one Virtual NVMe change with PVE stubs.

The permission for writes is replaced inside the tests only. In the product
it stays switched off (tests/test_vnvme_mutation_admission.py).
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_vnvme_recovery_authority import PERL, STUBS

HARNESS = r'''
no warnings qw(redefine once);
use Digest::SHA qw(sha256_hex);
our %vm = (config => {digest => 'a' x 40}, running => 0, worker => 0, tasks => []);
our $verify_error = '';
our $verified = 0;
our $quorate = 1;
# The tests also run without the rights to inspect other processes of the host.
# Show only this process, and the processes that a test adds.
our $proc = "$ARGV[0]-proc";
{ my ($parent) = $proc =~ m!(.+)/!; mkdir($_) for ($parent, $proc, "$proc/$$"); }
$PVE::VirtualNVMe::Recovery::PROC = $proc;
*PVE::VirtualNVMe::Activation::assert_mutation_admitted = sub { 1 };
*PVE::Cluster::check_cfs_is_mounted = sub { 1 };
*PVE::Cluster::check_cfs_quorum = sub { $quorate or die "no quorum\n" };
*PVE::QemuConfig::load_config = sub { $vm{config} // die "no config\n" };
*PVE::QemuConfig::lock_config = sub { $_[2]->() };
*PVE::QemuServer::check_running = sub { $vm{running} };
*PVE::ProcFSTools::check_process_running = sub { $vm{worker} };
*PVE::RPCEnvironment::active_workers = sub { $vm{tasks} };
sub upid {
    my ($type, $node) = @_;
    return sprintf('UPID:%s:%08X:%08X:00000001:%s:101:fixture@pam:', $node // 'node1',
        $$, 123, $type // 'vnvmeparams');
}
sub verify { $verified++; die "$verify_error\n" if $verify_error; 1 }
sub begin { PVE::VirtualNVMe::Recovery::begin_operation(101, upid($_[1], $_[2]), $_[0] // 'set-params') }
sub outcome { PVE::VirtualNVMe::Recovery::review(101, \&verify)->{outcome} }
sub sha { PVE::VirtualNVMe::Activation::operation_report(101)->{record_sha256} }
sub release {
    my $sha = $_[0] // sha();
    return eval { PVE::VirtualNVMe::Recovery::release(101, $sha, \&verify, 'release') } // "refused: $@";
}
sub record_exists { -e "$PVE::VirtualNVMe::Activation::BUSY_DIR/101.json" ? 1 : 0 }
'''


class PerlCase(unittest.TestCase):
    """No test runs a PVE command or touches a real record."""

    def perl(self, code):
        """Run Perl code with an empty record folder and return its JSON."""
        with tempfile.TemporaryDirectory() as directory:
            records = Path(directory) / 'pve-toolkit/operations'
            result = subprocess.run(
                ['perl', '-I', str(PERL), '-e', STUBS + HARNESS + code, str(records)],
                capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)


class RecoveryOperationTests(PerlCase):
    """Check the record, the review and the release."""

    def test_only_one_operation_per_vm(self):
        """A second operation is refused and does not replace the record."""
        result = self.perl(r'''
my $first = begin(); my $sha = sha();
my $second = eval { begin('attach', 'vnvmeattach') };
my $mode = (stat("$ARGV[0]/101.json"))[2] & 07777;
print encode_json({id => $first->{operation_id}, error => "$@", same => $sha eq sha(), mode => $mode});
''')
        self.assertRegex(result['id'], r'\A[0-9a-f]{32}\Z')
        self.assertIn('Cannot record', result['error'])
        self.assertTrue(result['same'])
        self.assertEqual(result['mode'], 0o600)

    def test_no_record_without_quorum(self):
        result = self.perl(r'''
$quorate = 0; eval { begin() };
print encode_json({error => "$@", record => record_exists()});
''')
        self.assertIn('no quorum', result['error'])
        self.assertEqual(result['record'], 0)

    def test_review_outcomes(self):
        """The state of the VM decides, not the reported end of the task."""
        result = self.perl(r'''
my %seen = (none => outcome());
begin();
$seen{unchanged} = outcome(); $seen{verified_early} = $verified;
$vm{config} = {digest => 'b' x 40};
$seen{consistent} = outcome();
$verify_error = 'missing volume';
$seen{inconsistent} = outcome();
print encode_json(\%seen);
''')
        self.assertEqual(result.pop('verified_early'), 0)
        for expected, outcome in result.items():
            self.assertEqual(outcome, expected)

    def test_review_is_blocked_while_anything_may_still_change_the_vm(self):
        result = self.perl(r'''
begin(); my %seen;
my %cases = (
    worker => {worker => 1}, running => {running => 1}, moved => {config => undef},
    locked => {config => {digest => 'a' x 40, lock => 'disk'}},
    task => {tasks => [{pid => 1, id => '101', upid => 'other'}]},
    other_vm => {tasks => [{pid => 1, id => '102', upid => 'other'}]},
    ended_task => {tasks => [{id => '101', upid => 'other'}]},
);
for my $name (keys %cases) { local %vm = (%vm, %{$cases{$name}}); $seen{$name} = outcome(); }
print encode_json(\%seen);
''')
        self.assertEqual(result.pop('other_vm'), 'unchanged')
        self.assertEqual(result.pop('ended_task'), 'unchanged')
        self.assertEqual(set(result.values()), {'blocked'}, result)

    def test_surviving_process_in_another_session_blocks(self):
        """A child that left the process group is found by its environment."""
        result = self.perl(r'''
use POSIX ();
my $operation = begin();
pipe(my $ready, my $signal);
my $pid = fork();
if (!$pid) {
    POSIX::setsid();
    $ENV{PVE_TOOLKIT_VNVME_OPERATION} = $operation->{operation_id};
    exec('sh', '-c', 'echo ready >&' . fileno($signal) . '; sleep 5') if fcntl($signal, 2, 0);
}
readline($ready);
symlink("/proc/$pid", "$proc/$pid") or die $!;
my $alive = outcome();
kill('KILL', -$pid); waitpid($pid, 0);
print encode_json({alive => $alive, ended => outcome()});
''')
        self.assertEqual(result, {'alive': 'blocked', 'ended': 'unchanged'})

    def test_uninspectable_process_blocks(self):
        """Only a process that has surely ended may be skipped."""
        result = self.perl(r'''
my $operation = begin(); my %seen;
sub reason { my $r = PVE::VirtualNVMe::Recovery::review(101, \&verify); "$r->{outcome} $r->{reason}" }
rmdir("$proc/$$"); $seen{incomplete} = reason();
mkdir("$proc/$$"); mkdir("$proc/999999999");
$seen{ended} = reason();
symlink('environ', "$proc/999999999/environ");
$seen{open_error} = reason();
unlink("$proc/999999999/environ"); mkdir("$proc/999999999/environ");
$seen{read_error} = reason();
$PVE::VirtualNVMe::Recovery::PROC = "$proc/missing";
$seen{no_list} = reason();
print encode_json(\%seen);
''')
        self.assertEqual(result['ended'], 'unchanged ')
        self.assertIn('blocked the check failed: the list', result['incomplete'])
        self.assertIn('cannot be listed', result['no_list'])
        for name in ('open_error', 'read_error'):
            self.assertRegex(result[name], 'blocked .*cannot be inspected')

    def test_process_without_environment_is_skipped(self):
        """The kernel reports kernel threads and exited tasks with ESRCH."""
        result = self.perl(r'''
$PVE::VirtualNVMe::Recovery::PROC = '/proc';
pipe(my $ready, my $signal);
my $pid = fork();
if (!$pid) { close($ready); POSIX::_exit(0) }
close($signal); readline($ready); select(undef, undef, undef, 0.1);
# Only root may ask about a task that has ended but still has an entry.
my $zombie = $> ? '' : PVE::VirtualNVMe::Recovery::_process_environment($pid) // '';
waitpid($pid, 0);
my $gone = PVE::VirtualNVMe::Recovery::_process_environment($pid) // '';
print encode_json([$zombie, $gone]);
''')
        self.assertEqual(result, ['', ''])

    def test_status_and_outcome_describe_one_record(self):
        """A record replaced during the check never gets a clean outcome."""
        result = self.perl(r'''
begin(); my $first = sha(); $vm{config} = {digest => 'b' x 40};
*PVE::API2::VirtualNVMe::_verify_vm = sub {
    unlink("$ARGV[0]/101.json"); begin('attach', 'vnvmeattach'); 1;
};
my $data = $PVE::RESTHandler::methods{virtual_nvme_recovery_status}->{code}->(
    {vmid => 101, node => 'node1'})->{data};
print encode_json({outcome => $data->{outcome}, vm => $data->{vm_status}, first => $data->{record_sha256} eq $first ? 1 : 0,
    replaced => sha() ne $first ? 1 : 0});
''')
        self.assertEqual(result, {'outcome': 'blocked', 'vm': 'stopped', 'first': 1,
                                  'replaced': 1})

    def test_release_needs_the_exact_record_and_a_clean_result(self):
        result = self.perl(r'''
begin(); my %seen = (foreign => release('0' x 64));
$vm{config} = {digest => 'b' x 40}; $verify_error = 'missing volume';
$seen{inconsistent} = release(); $seen{kept} = record_exists();
$verify_error = ''; $quorate = 0; $seen{quorum} = release(); $quorate = 1;
$seen{released} = release(); $seen{gone} = !record_exists() ? 1 : 0;
print encode_json(\%seen);
''')
        self.assertIn('record changed', result['foreign'])
        self.assertIn('missing volume', result['inconsistent'])
        self.assertIn('no quorum', result['quorum'])
        self.assertEqual((result['kept'], result['released'], result['gone']),
                         (1, 'consistent', 1))

    def test_unreadable_old_and_foreign_records_are_kept(self):
        result = self.perl(r'''
begin(); my $path = "$ARGV[0]/101.json"; my %seen;
my %records = (empty => '', broken => '{', old => encode_json(
    {vmid => 101, action => 'move-storage', upid => upid('vnvmmove')}));
for my $name (keys %records) {
    open(my $fh, '>', $path); print $fh $records{$name}; close($fh);
    $seen{$name} = release(sha256_hex($records{$name}));
}
unlink($path); begin('set-params', 'vnvmeparams', 'node2');
$seen{node} = release();
print encode_json({%seen, kept => record_exists()});
''')
        self.assertEqual(result.pop('kept'), 1)
        self.assertIn('belongs to node node2', result.pop('node'))
        for reason in result.values():
            self.assertIn('record is not readable', reason)

    def test_changed_transfer_is_not_released(self):
        """The check does not cover ordinary disks, which a transfer moves."""
        result = self.perl(r'''
begin('move-storage', 'vnvmmove'); $vm{config} = {digest => 'b' x 40};
my $changed = release(); $vm{config} = {digest => 'a' x 40};
print encode_json({changed => $changed, unchanged => release()});
''')
        self.assertIn('not supported yet', result['changed'])
        self.assertEqual(result['unchanged'], 'unchanged')

    def test_only_the_operation_itself_may_continue(self):
        result = self.perl(r'''
my $operation = begin(); my %seen;
for my $id ('', 'f' x 32, $operation->{operation_id}) {
    local $ENV{PVE_TOOLKIT_VNVME_OPERATION} = $id;
    $seen{$id eq $operation->{operation_id} ? 'own' : "other$id"} =
        eval { PVE::VirtualNVMe::Activation::assert_not_busy(101) } ? 1 : 0;
}
print encode_json(\%seen);
''')
        self.assertEqual(result, {'own': 1, 'other': 0, 'other' + 'f' * 32: 0})


class RecordedWorkerTests(PerlCase):
    """Check when the worker removes the record of its own operation."""

    def run_change(self, change):
        """Run one change and report its error and whether the record stayed."""
        return self.perl(r'''
*PVE::VirtualNVMe::Worker::_verify_vm = \&verify;
eval { PVE::VirtualNVMe::Worker::_run_recorded(101, upid(), 'set-params', sub {''' + change + r'''}) };
print encode_json({error => "$@", record => record_exists()});
''')

    def test_success_removes_the_record(self):
        result = self.run_change("$vm{config} = {digest => 'b' x 40};")
        self.assertEqual(result, {'error': '', 'record': 0})

    def test_incomplete_result_keeps_the_record(self):
        result = self.run_change(
            "$vm{config} = {digest => 'b' x 40}; $verify_error = 'missing volume';")
        self.assertIn('missing volume', result['error'])
        self.assertEqual(result['record'], 1)

    def test_failure_without_a_trace_removes_the_record(self):
        result = self.run_change(r'die "refused by preflight\n";')
        self.assertEqual(result, {'error': 'refused by preflight\n', 'record': 0})

    def test_failure_after_a_change_keeps_the_record(self):
        result = self.run_change(r'''$vm{config} = {digest => 'b' x 40}; die "failed\n";''')
        self.assertIn('failed\n', result['error'])
        self.assertIn('is kept (consistent)', result['error'])
        self.assertEqual(result['record'], 1)

    def test_unknown_result_keeps_the_record(self):
        """An uncertain command keeps the record even if its error was caught."""
        for change in ("PVE::VirtualNVMe::Helper::_unknown_mutation('timeout');",
                       "eval { PVE::VirtualNVMe::Helper::_unknown_mutation('timeout') };"):
            with self.subTest(change=change):
                result = self.run_change(change)
                self.assertIn('outcome unknown', result['error'])
                self.assertEqual(result['record'], 1)


class ProtocolTests(unittest.TestCase):
    """Nodes compare a compatibility number, not the package version."""

    ENGINE = PERL.parents[1] / 'lib/pve-toolkit-vnvme/engine'

    def command(self):
        """Return the number printed by the real command."""
        env = {**os.environ, 'PYTHONPATH': str(self.ENGINE), 'PYTHONDONTWRITEBYTECODE': '1'}
        return subprocess.run(['python3', '-m', 'pve_toolkit_vnvme.cli', '--protocol'],
                              env=env, capture_output=True, text=True, check=True,
                              timeout=10).stdout

    def preflight(self, status, stdout):
        """Check a target node that answers with the given output."""
        code = r'''
no warnings 'redefine'; my ($status, $stdout) = @ARGV[1, 2];
local $PVE::VirtualNVMe::Helper::BUSY_CONTEXT = {};
*PVE::VirtualNVMe::Move::_remote_command = sub { [@_] };
*PVE::VirtualNVMe::Helper::capture_command = sub { {status => $status, stdout => $stdout, stderr => ''} };
my $number = eval { PVE::API2::VirtualNVMe::_remote_plugin_preflight('node2') };
print encode_json({number => $number, error => "$@",
    unknown => $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown} // 0});
'''
        result = subprocess.run(['perl', '-I', str(PERL), '-e', STUBS + code, '/fixture',
                                 str(status), stdout],
                                capture_output=True, text=True, check=True, timeout=10)
        return json.loads(result.stdout)

    def test_both_parts_of_the_package_agree(self):
        result = self.preflight(0, self.command())
        self.assertEqual(result, {'number': 1, 'error': '', 'unknown': 0})

    def test_other_number_is_refused(self):
        result = self.preflight(0, '2\n')
        self.assertIn('uses Virtual NVMe protocol 2, this node uses 1', result['error'])

    def test_old_or_broken_module_is_refused(self):
        """A refusal before the first change is not an uncertain result."""
        for status, stdout in ((512, ''), (0, '0.1.0\n'), (0, '1\nextra'), (0, '')):
            with self.subTest(status=status, stdout=stdout):
                result = self.preflight(status, stdout)
                self.assertIn('did not report', result['error'])
                self.assertEqual(result['unknown'], 0)


if __name__ == '__main__':
    unittest.main()
