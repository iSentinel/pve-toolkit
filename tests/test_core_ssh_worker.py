"""Exercise the real Core SSH callback with isolated native API stubs."""
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
API = next((ROOT / 'source').rglob('API2/PVEToolkit.pm'))
HARNESS = r'''
BEGIN {
    for my $module (qw(PVE/Cluster PVE/RPCEnvironment PVE/AccessControl PVE/INotify PVE/ProcFSTools PVE/Tools PVE/JSONSchema PVE/RESTHandler
        PVE/PVEToolkit/Bridge)) {
        $INC{"$module.pm"}=1;
    }
    package PVE::Tools;
    use Exporter 'import'; our @EXPORT_OK=qw(run_command);
    sub run_command { die 'unexpected command'; }
    sub upid_decode { return $main::task; }
    package PVE::JSONSchema;
    use Exporter 'import'; our @EXPORT_OK=qw(get_standard_option);
    sub get_standard_option { {}; }
    package PVE::RESTHandler;
    sub register_method { $main::methods{$_[1]->{name}}=$_[1]; }
    package PVE::PVEToolkit::Bridge; sub limit_protected { return $_[0]; }
    package PVE::INotify; sub nodename { 'node1' }
    package PVE::ProcFSTools; sub read_proc_starttime { 123 }
    package PVE::Cluster;
    sub cfs_update { die 'cluster unavailable' if $main::running && $main::mode eq 'cluster'; }
    sub get_nodelist { return $main::running && $main::mode eq 'member' ? ['node1'] : ['node1','node2']; }
    sub cfs_read_file { {} }
    package PVE::AccessControl;
    sub split_tokenid { return ('fixture@pam','token'); }
    sub check_token_exist { die 'revoked' if $main::mode eq 'revoked'; return {expire=>($main::mode eq 'expired'?1:0)}; }
    package PVE::RPCEnvironment;
    sub get { bless {}, __PACKAGE__ }
    sub get_user { 'fixture@pam!token' }
    sub init_request { die 'refresh unavailable' if $main::mode eq 'refresh'; }
    sub check_user_enabled { return $main::mode ne 'disabled'; }
    sub check { push @main::checks, [$_[1],$_[2]] if $main::running;
        die 'denied' if $main::running && $main::mode eq $_[2]; return 1; }
    sub fork_worker { $main::worker=$_[4]; $main::type=$_[1]; return 'fixture'; }
}
use JSON::PP qw(encode_json);
our ($mode,$running,$worker,$task,$type,%methods,@checks,$called);
my ($path,$action)=@ARGV; $mode=$ARGV[2];
require $path;
no warnings 'redefine';
local *PVE::API2::PVEToolkit::_run_json=sub { $called++; return {ok=>1}; };
my $name=$action eq 'probe'?'pve_toolkit_suite_ssh_probe':"pve_toolkit_suite_ssh_repair_$action";
my $p={node=>($mode eq 'source'?'wrong':'node1'),peer=>'node2',verifier=>'node2',expected=>'a'x64,confirmed=>1};
$p->{peer}=$p->{verifier}='node1' if $mode eq 'same';
eval { $methods{$name}->{code}->($p); };
my $error=$@;
if (!$error) {
    $running=1;
    $task={pid=>$$,pstart=>123,node=>'node1',type=>$type,id=>'node2',user=>'fixture@pam!token'};
    $task->{$mode}='wrong' if $mode =~ /^(node|type|id|user)$/;
    $task->{$mode}=1 if $mode =~ /^(pid|pstart)$/;
    $task=undef if $mode eq 'malformed';
    { local *STDOUT; open STDOUT, '>', \my $output or die $!; eval { $worker->('fixture'); }; $error=$@; }
}
print encode_json({called=>$called//0,error=>"$error",checks=>\@checks,type=>$type});
'''


class SSHWorkerTests(unittest.TestCase):
    """Only a current authorized native worker may invoke the helper."""

    def run_fixture(self, action, mode):
        result = subprocess.run(['perl', '-e', HARNESS, str(API), action, mode],
                                capture_output=True, timeout=5, check=True)
        return json.loads(result.stdout)

    def test_valid_actions(self):
        for action in ('probe', 'repair', 'verify'):
            with self.subTest(action=action):
                result = self.run_fixture(action, 'valid')
                self.assertEqual(result['error'], '')
                self.assertEqual(result['called'], 1)
                self.assertEqual(result['checks'], [
                    ['fixture@pam!token', path] for path in
                    ['/nodes/node1', '/nodes/node2'] + (['/'] if action == 'repair' else [])])

    def test_refuse_stale_or_invalid_identity(self):
        for mode in ('source', 'same', 'malformed', 'node', 'type', 'id', 'user',
                     'pid', 'pstart', 'cluster', 'member', 'refresh', 'disabled',
                     'revoked', 'expired', '/nodes/node1', '/nodes/node2', '/'):
            with self.subTest(mode=mode):
                result = self.run_fixture('repair', mode)
                self.assertEqual(result['called'], 0)
                self.assertTrue(result['error'])
