package PVEToolkitTimeSyncTasks;
use strict;
use warnings;
use JSON::PP qw(decode_json);
use Digest::SHA qw(sha256_hex);
use Time::HiRes ();
use PVE::RPCEnvironment;
use PVE::Tools qw(run_command);
use PVE::JSONSchema qw(get_standard_option);
use PVE::API2::Storage::Scan ();
PVE::API2::Storage::Scan->register_method({
    name => 'pve_toolkit_timesync_task', path => 'pve-toolkit-timesync-task', method => 'POST', protected => 1, proxyto => 'node',
    permissions => {check => ['perm', '/nodes/{node}', ['Sys.Audit', 'Sys.Modify'], any => 1]},
    parameters => {additionalProperties => 0, properties => {
        node => get_standard_option('pve-node'), action => {type => 'string', enum => ['host.configure','host.inspect','vm.configure','vm.disable','vm.inspect','node.inspect']},
        vmid => get_standard_option('pve-vmid', {optional => 1}), payload => {type => 'string', optional => 1, maxLength => 16384},
    }}, returns => {type => 'object', additionalProperties => 1},
    code => sub {
        my ($param) = @_; my $env = PVE::RPCEnvironment::get(); my $user = $env->get_user();
        my $action = $param->{action};
        die "Guest time configuration ownership is not qualified.\n"
            if $action eq 'vm.configure' || $action eq 'vm.disable';
        $env->check($user, "/nodes/$param->{node}", ['Sys.Modify'])
            if $action eq 'host.configure';
        if ($action =~ /^vm\./) {
            die "VM ID required\n" if !$param->{vmid};
            my @rights = ($action eq 'vm.inspect' ? 'VM.Audit' : 'VM.Config.Options', 'VM.GuestAgent.Unrestricted');
            $env->check($user, "/vms/$param->{vmid}", \@rights);
        }
        die "Unexpected VM ID\n" if $action !~ /^vm\./ && defined($param->{vmid});
        my $payload = $param->{payload} // '{}';
        die "Task payload must be an object\n" if ref(decode_json($payload)) ne 'HASH';
        my $id = sha256_hex(join(':', Time::HiRes::time(), $$, rand(), $user));
        my $upid = $env->fork_worker('pvetoolkittimesync', $param->{vmid}, $user, sub {
            my ($worker_upid) = @_;
            die "Native worker UPID missing\n" if !defined($worker_upid);
            print "Starting Time Sync task: $action\n";
            run_command(['/usr/bin/python3', '-I', '-m', 'pve_toolkit_timesync.task_runner', '--action', $action,
                '--vmid', $param->{vmid} // '', '--payload', $payload, '--userid', $user, '--task-id', $id, '--upid', $worker_upid], timeout => 900);
        });
        return {upid => $upid, task_id => $id};
    },
});
1;
