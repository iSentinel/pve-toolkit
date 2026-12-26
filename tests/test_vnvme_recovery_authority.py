"""Exercise the actual Perl recovery boundary with disposable PVE stubs."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PERL = ROOT / 'source/pve9/pve-toolkit-vnvme/usr/share/perl5'
STUBS = r'''
BEGIN {
    for my $module (qw(PVE/Cluster PVE/QemuConfig PVE/QemuServer
        PVE/QemuServer/Drive PVE/SSHInfo PVE/Storage PVE/RPCEnvironment
        PVE/AccessControl PVE/INotify PVE/ProcFSTools)) {
        $INC{"$module.pm"} = 1;
    }
    $INC{'PVE/Tools.pm'}=1;
    $INC{'PVE/JSONSchema.pm'}=1;
    $INC{'PVE/RESTHandler.pm'}=1;
    $INC{'PVE/PVEToolkit/Bridge.pm'}=1;
    $INC{'PVE/VirtualNVMe/Log.pm'}=1;
    $INC{'PVE/VirtualNVMe/Bundle.pm'}=1;
    package PVE::Tools;
    use Exporter 'import'; our @EXPORT_OK=qw(run_command);
    sub run_command { die 'unexpected command'; }
    sub upid_decode {
        my ($upid)=@_;
        if ($upid =~ /^fixture:(\w+):(\w+):(\d+)$/) {
            return {node=>$1,type=>$2,id=>$3};
        }
        if ($upid =~ /^UPID:([a-z0-9-]+):([A-F0-9]{8}):([A-F0-9]{8}):([A-F0-9]{8}):([^:]+):([^:]+):([^:]+):$/) {
            return {node=>$1,pid=>hex($2),pstart=>hex($3),starttime=>hex($4),type=>$5,id=>$6,user=>$7};
        }
        return undef;
    }
    package PVE::INotify;
    sub nodename { 'node1' }
    package PVE::ProcFSTools;
    sub read_proc_starttime { 123 }
    package PVE::Cluster;
    sub cfs_update { 1 }
    sub get_vmlist { {ids=>{101=>{node=>'node1',type=>'qemu'}}} }
    sub cfs_read_file { {} }
    package PVE::AccessControl;
    sub split_tokenid { return $_[0] =~ /^([^!]+)!(.+)$/ ? ($1,$2) : (); }
    sub check_token_exist { {expire=>0} }
    package PVE::JSONSchema;
    use Exporter 'import'; our @EXPORT_OK=qw(get_standard_option);
    sub get_standard_option { return {}; }
    package PVE::RESTHandler;
    our %methods; sub register_method { $methods{$_[1]->{name}}=$_[1]; }
    package PVE::PVEToolkit::Bridge;
    our @limited; sub limit_protected { push @limited, $_[0]->{name}; return $_[0]; }
    package PVE::VirtualNVMe::Log;
    use Exporter 'import'; our @EXPORT_OK=qw(log_event log_path read_recent_logs);
    sub log_event {}
    package PVE::VirtualNVMe::Bundle;
    use Exporter 'import'; our @EXPORT_OK=qw(collect_bundle bundle_dir latest_bundle bundle_by_name);
    package PVE::RPCEnvironment;
    sub get { bless {}, __PACKAGE__ }
    sub get_user { 'fixture@pam' }
    sub check { 1 }
    sub init_request { 1 }
    sub check_user_enabled { 1 }
    sub fork_worker { die 'unexpected worker'; }
    package PVE::QemuConfig;
    sub load_config { return {}; }
    package PVE::QemuServer;
    sub check_running { 0 }
}
use PVE::API2::VirtualNVMe;
use JSON::PP qw(encode_json);
$PVE::VirtualNVMe::Activation::BUSY_DIR=$ARGV[0];
'''


class RecoveryAuthorityTests(unittest.TestCase):
    """No test invokes a real PVE command or touches a real marker."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.marker = self.directory / '101.json'

    def perl(self, code):
        result = subprocess.run(
            ['perl', '-I', str(PERL), '-e', STUBS + code,
             str(self.directory)], capture_output=True, text=True, timeout=5,
            check=True)
        return json.loads(result.stdout)

    def report(self):
        return self.perl('print encode_json(PVE::VirtualNVMe::Activation::operation_report(101));')

    def test_clear_observation_does_not_authorize_transfer(self):
        report = self.report()
        self.assertEqual(report['state'], 'clear')
        self.assertFalse(report['can_clear'])
        self.assertFalse(report['transfer_allowed'])

    def test_valid_marker_remains_held(self):
        raw = json.dumps({'vmid': 101, 'action': 'move-storage',
                          'upid': 'fixture:node1:vnvmmove:101'})
        self.marker.write_text(raw)
        report = self.report()
        self.assertEqual(report['state'], 'requires-verification')
        self.assertTrue(report['blocked'])
        self.assertFalse(report['can_clear'])
        self.assertEqual(self.marker.read_text(), raw)

    def test_unsafe_marker_types(self):
        self.marker.symlink_to(self.directory / 'missing')
        self.assertEqual(self.report()['state'], 'invalid')
        self.marker.unlink()
        self.marker.write_bytes(b'x' * 65537)
        self.assertEqual(self.report()['state'], 'invalid')

    def test_wrong_task_identity(self):
        self.marker.write_text(json.dumps({'vmid': 101, 'action': 'move-storage',
                                           'upid': 'fixture:node1:vnvmmove:102'}))
        self.assertEqual(self.report()['state'], 'invalid')

    def test_internal_begin_finish_do_not_modify_marker(self):
        self.marker.write_text('retained')
        errors = self.perl(r'''
my @errors;
for my $name (qw(begin_operation finish_operation release)) {
    no strict 'refs'; eval { &{"PVE::VirtualNVMe::Recovery::$name"}(101,'x','move-storage'); };
    push @errors, "$@";
}
print encode_json(\@errors);
''')
        self.assertTrue(all('HOLD' in error for error in errors))
        self.assertEqual(self.marker.read_text(), 'retained')

    def test_registered_api_rejects_before_worker(self):
        self.marker.write_text('retained')
        errors = self.perl(r'''
my @errors;
for my $name (qw(virtual_nvme_recovery_clear virtual_nvme_move_storage virtual_nvme_migrate_node)) {
    eval { $PVE::RESTHandler::methods{$name}->{code}->({vmid=>101,node=>'a',target_node=>'b',confirmed=>1}); };
    push @errors, "$@";
}
print encode_json(\@errors);
''')
        self.assertTrue(all('HOLD' in error for error in errors), errors)
        self.assertEqual(self.marker.read_text(), 'retained')

    def test_worker_rechecks_marker_before_callback(self):
        result = self.perl(r'''
no warnings 'redefine';
my $called=0; my $worker;
local *PVE::VirtualNVMe::Activation::assert_mutation_admitted=sub { 1 };
local *PVE::RPCEnvironment::fork_worker=sub { $worker=$_[4]; return 'fixture'; };
my $rpc=PVE::RPCEnvironment::get();
PVE::API2::VirtualNVMe::_logged_fork_worker($rpc,'fixture',101,'fixture@pam','repair',sub {$called++},{});
open(my $fh,'>',"$ARGV[0]/101.json") or die $!; print $fh 'retained'; close($fh);
eval { $worker->('fixture'); }; my $late="$@";
eval { PVE::API2::VirtualNVMe::_logged_fork_worker($rpc,'fixture',101,'fixture@pam','repair',sub {$called++},{}); };
print encode_json({called=>$called,late=>$late,early=>"$@"});
''')
        self.assertEqual(result['called'], 0)
        self.assertIn('needs recovery', result['late'])
        self.assertIn('needs recovery', result['early'])

    def test_activation_entrypoints_hold_only_marked_vm(self):
        self.marker.write_text('retained')
        result = self.perl(r'''
no warnings 'redefine';
local *PVE::VirtualNVMe::Activation::managed_volids=sub { return []; };
local *PVE::VirtualNVMe::Activation::volids_for_slots=sub { return []; };
my @errors;
eval { PVE::VirtualNVMe::Activation::activate_vm(101); }; push @errors,"$@";
eval { PVE::VirtualNVMe::Activation::activate_slots(101,[]); }; push @errors,"$@";
my $other=PVE::VirtualNVMe::Activation::activate_vm(102);
print encode_json({errors=>\@errors,other=>$other});
''')
        self.assertTrue(all('needs recovery' in e for e in result['errors']))
        self.assertEqual(result['other']['activated'], 0)

    def test_every_method_keeps_a_busy_api_worker_from_losing_requests(self):
        result = self.perl(r'''
print encode_json([[sort keys %PVE::RESTHandler::methods],
    [sort @PVE::PVEToolkit::Bridge::limited]]);
''')
        self.assertIn('virtual_nvme_layout', result[0])
        self.assertEqual(result[0], result[1])

    def test_metadata_does_not_advertise_held_transfer(self):
        result = self.perl(r'''
no warnings 'redefine';
print encode_json($PVE::RESTHandler::methods{index}->{code}->({node=>'a'}));
''')
        self.assertEqual(result['storage_move'], 0)
        self.assertEqual(result['node_migration_offline'], 0)

    def test_retired_diagnostic_routes_refuse_without_worker(self):
        result = self.perl(r''' 
my @errors; my @download;
for my $name (qw(virtual_nvme_log virtual_nvme_bundle virtual_nvme_bundle_last virtual_nvme_bundle_download)) {
    my $method=$PVE::RESTHandler::methods{$name};
    push @download, $method->{download_allowed} // 0;
    eval { $method->{code}->({vmid=>101,node=>'a',filename=>'fixture'}); };
    push @errors, "$@";
}
print encode_json({errors=>\@errors,downloads=>\@download});
''')
        self.assertTrue(all('diagnostic history and archive HOLD' in e
                            for e in result['errors']))
        self.assertEqual(result['downloads'], [0, 0, 0, 0])

    def test_recovery_api_returns_only_safe_metadata(self):
        self.marker.write_text(json.dumps({'vmid': 101, 'action': 'move-storage',
                                           'upid': 'fixture:node1:vnvmmove:101'}))
        result = self.perl(r'''
print encode_json($PVE::RESTHandler::methods{virtual_nvme_recovery_status}->{code}->({vmid=>101,node=>'a'}));
''')['data']
        self.assertEqual(set(result), {'vmid', 'state', 'blocked', 'read_only',
                                       'can_clear', 'transfer_allowed', 'vm_status',
                                       'sampled_at', 'reason', 'outcome',
                                       'record_sha256'})
        self.assertEqual(result['outcome'], 'blocked')
        self.assertTrue(result['blocked'])
        self.assertNotIn('fixture:', json.dumps(result))

    def test_bundle_worker_refused_before_submission(self):
        result = self.perl(r'''
my $rpc=PVE::RPCEnvironment::get();
eval { PVE::API2::VirtualNVMe::_logged_fork_worker($rpc,'fixture',101,'fixture@pam','bundle',sub {die 'callback'},{}); };
print encode_json({error=>"$@"});
''')
        self.assertIn('diagnostic archive HOLD', result['error'])

    def test_metadata_withholds_history_and_archive(self):
        result = self.perl(r'''
print encode_json($PVE::RESTHandler::methods{index}->{code}->({node=>'a'}));
''')
        self.assertEqual(result['diagnostic_history'], 0)
        self.assertEqual(result['diagnostic_archive'], 0)
        self.assertNotIn('diagnostic_log', result)
        self.assertNotIn('diagnostic_bundle_dir', result)

    def test_direct_bundle_helpers_refuse(self):
        result = subprocess.run(['perl', '-I', str(PERL), '-MPVE::VirtualNVMe::Bundle',
                                 '-e', r'''
for my $name (qw(collect_bundle bundle_dir latest_bundle bundle_by_name)) {
    no strict 'refs'; eval { &{"PVE::VirtualNVMe::Bundle::$name"}(101,'a','old'); };
    print $@;
}
'''], capture_output=True, text=True, check=True, timeout=5)
        self.assertEqual(result.stdout.count('diagnostic archive HOLD'), 4)
