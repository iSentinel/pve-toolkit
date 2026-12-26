"""Exercise native worker identity and fresh ACL gates with disposable stubs."""
import json
import subprocess
import tempfile
import unittest

from test_vnvme_recovery_authority import PERL, STUBS

HARNESS = r'''
no warnings 'redefine';
my ($mode)=@ARGV[1];
my $owner='fixture@pam!token';
my $worker; my $called=0; my @checks;
my $refresh=0;
# Isolate the authority checks from the independent admission HOLD.
local *PVE::VirtualNVMe::Activation::assert_mutation_admitted=sub { 1 };
local *PVE::VirtualNVMe::Recovery::begin_operation=sub { return {operation_id=>'0' x 32} };
local *PVE::VirtualNVMe::Recovery::finish_operation=sub { 1 };
local *PVE::RPCEnvironment::fork_worker=sub { $worker=$_[4]; return 'fixture'; };
local *PVE::RPCEnvironment::init_request=sub { $refresh++; die "ACL refresh unavailable\n" if $mode eq 'refresh'; };
local *PVE::RPCEnvironment::check_user_enabled=sub { die "account disabled\n" if $mode eq 'disabled'; };
local *PVE::RPCEnvironment::check=sub {
    push @checks, [$_[1],$_[2],@{$_[3]}];
    die "permission denied\n" if $mode eq 'denied';
};
local *PVE::Cluster::get_vmlist=sub {
    return {} if $mode eq 'missing';
    return {ids=>{101=>{node=>($mode eq 'moved'?'node2':'node1'),type=>($mode eq 'lxc'?'lxc':'qemu')}}};
};
local *PVE::AccessControl::check_token_exist=sub {
    die "token removed\n" if $mode eq 'removed';
    return {expire=>($mode eq 'expired'?1:0)};
};
my $rpc=PVE::RPCEnvironment::get();
PVE::API2::VirtualNVMe::_logged_fork_worker($rpc,'vnvmeparams',101,$owner,'set-params',sub {$called++},{});
my $upid=sprintf('UPID:%s:%08X:%08X:00000001:%s:%s:%s:',
    $mode eq 'node'?'node2':'node1', $mode eq 'pid'?$$+1:$$,
    $mode eq 'pstart'?124:123, $mode eq 'type'?'vnvmeattach':'vnvmeparams',
    $mode eq 'vmid'?'102':'101', $mode eq 'owner'?'fixture@pam':$owner);
$upid='malformed' if $mode eq 'malformed';
eval { $worker->($upid); };
print encode_json({error=>"$@",called=>$called,refresh=>$refresh,checks=>\@checks});
'''


class WorkerAuthorityTests(unittest.TestCase):
    """No mismatched or stale native task may execute the callback."""

    def run_fixture(self, mode):
        """Run an isolated Perl worker callback without actual PVE access."""
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                ['perl', '-I', str(PERL), '-e', STUBS + HARNESS,
                 directory, mode], capture_output=True, check=True, timeout=5)
        return json.loads(result.stdout)

    def test_valid_exact_token(self):
        result = self.run_fixture('valid')
        self.assertEqual(result['error'], '')
        self.assertEqual(result['called'], 1)
        self.assertEqual(result['refresh'], 1)
        self.assertEqual(result['checks'], [
            ['fixture@pam!token', '/vms/101', 'VM.Config.Options'],
            ['fixture@pam!token', '/vms/101', 'VM.Config.Disk']])

    def test_identity_mismatch(self):
        for mode in ('malformed', 'node', 'pid', 'pstart', 'type', 'vmid', 'owner'):
            with self.subTest(mode=mode):
                result = self.run_fixture(mode)
                self.assertEqual(result['called'], 0)
                self.assertEqual(result['refresh'], 0)
                self.assertIn('identity mismatch', result['error'])

    def test_fresh_authority_refusal(self):
        for mode in ('refresh', 'disabled', 'denied', 'removed', 'expired',
                     'moved', 'missing', 'lxc'):
            with self.subTest(mode=mode):
                result = self.run_fixture(mode)
                self.assertEqual(result['called'], 0)
                self.assertEqual(result['refresh'], 1)
                self.assertTrue(result['error'])


if __name__ == '__main__':
    unittest.main()
