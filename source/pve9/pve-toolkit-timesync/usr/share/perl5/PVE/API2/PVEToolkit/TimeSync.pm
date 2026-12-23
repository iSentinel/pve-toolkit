package PVE::API2::PVEToolkit::TimeSync;

# Native API for the Time Sync module: /nodes/{node}/toolkit/timesync/...
#
# Read requests go through PVE::PVEToolkit::Bridge to the local
# pve-toolkit-timesyncd service. Every change runs as a native PVE task
# ("task" below), so it appears in the task list and the task log.

use strict;
use warnings;

use Digest::SHA qw(sha256_hex);
use JSON::PP qw(decode_json);
use Time::HiRes ();

use PVE::Exception qw(raise);
use PVE::JSONSchema qw(get_standard_option);
use PVE::PVEToolkit::Bridge;
use PVE::RPCEnvironment;
use PVE::Tools qw(run_command);

use base qw(PVE::RESTHandler);

our $SOCKET = '/run/pve-toolkit-timesyncd/api.sock';
# Longest time a Time Sync task may run, in seconds.
my $TASK_TIMEOUT = 900;
my @ACTIONS = qw(host.configure host.inspect vm.configure vm.disable vm.inspect node.inspect);

my @ROUTES = (
    { name => 'timesync_status', method => 'GET', path => 'status',
      access => 'node-read', description => 'Time Sync summary for this node.' },
    { name => 'timesync_capabilities', method => 'GET', path => 'capabilities',
      access => 'node-read', description => 'Time sources this node supports.' },
    { name => 'timesync_host', method => 'GET', path => 'host',
      access => 'node-read', description => 'Host clock and chrony state.' },
    { name => 'timesync_vms', method => 'GET', path => 'vms',
      access => 'node-read', description => 'Virtual machines on this node (no guest access).' },
    { name => 'timesync_vm_readiness', method => 'GET', path => 'vms/{vmid}/readiness',
      access => 'vm-audit', description => 'Time Sync readiness of one VM.' },
    { name => 'timesync_task_result', method => 'GET', path => 'tasks/{task_id}',
      access => 'node-read', description => 'Result of a finished Time Sync task.',
      params => {
          task_id => { type => 'string', pattern => '[a-f0-9]{64}' },
          upid => { type => 'string', maxLength => 512,
              description => 'Native task id (UPID) that produced the result.' },
      } },
);

# Check the extra privileges that a single task action needs.
# A VM ID that is missing or not expected is a request error (HTTP 400).
sub _check_action {
    my ($env, $user, $param) = @_;
    my $action = $param->{action};
    die "Guest time configuration ownership is not qualified.\n"
        if $action eq 'vm.configure' || $action eq 'vm.disable';
    $env->check($user, "/nodes/$param->{node}", ['Sys.Modify'])
        if $action eq 'host.configure';
    if ($action =~ /^vm\./) {
        raise("VM ID required\n", code => 400) if !$param->{vmid};
        my @rights = ($action eq 'vm.inspect' ? 'VM.Audit' : 'VM.Config.Options',
            'VM.GuestAgent.Unrestricted');
        $env->check($user, "/vms/$param->{vmid}", \@rights);
    }
    raise("Unexpected VM ID\n", code => 400)
        if $action !~ /^vm\./ && defined($param->{vmid});
    return;
}

__PACKAGE__->register_method({
    name => 'pve_toolkit_timesync_task',
    path => 'task',
    method => 'POST',
    description => 'Start a Time Sync action as a native PVE task.',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit', 'Sys.Modify'], any => 1] },
    parameters => { additionalProperties => 0, properties => {
        node => get_standard_option('pve-node'),
        action => { type => 'string', enum => \@ACTIONS },
        vmid => get_standard_option('pve-vmid', { optional => 1 }),
        payload => { type => 'string', optional => 1, maxLength => 16384,
            description => 'JSON object with the action settings.' },
    } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        my ($param) = @_;
        my $env = PVE::RPCEnvironment::get();
        my $user = $env->get_user();
        _check_action($env, $user, $param);
        my $payload = $param->{payload} // '{}';
        die "Task payload must be an object\n" if ref(decode_json($payload)) ne 'HASH';
        my $id = sha256_hex(join(':', Time::HiRes::time(), $$, rand(), $user));
        my $upid = $env->fork_worker('pvetoolkittimesync', $param->{vmid}, $user, sub {
            my ($worker_upid) = @_;
            die "Native worker UPID missing\n" if !defined($worker_upid);
            print "Starting Time Sync task: $param->{action}\n";
            run_command(['/usr/bin/python3', '-I', '-m', 'pve_toolkit_timesync.task_runner',
                '--action', $param->{action}, '--vmid', $param->{vmid} // '',
                '--payload', $payload, '--userid', $user, '--task-id', $id,
                '--upid', $worker_upid], timeout => $TASK_TIMEOUT);
        });
        return { upid => $upid, task_id => $id };
    },
});

# Route table, exposed for offline consistency tests.
sub routes { return \@ROUTES; }

PVE::PVEToolkit::Bridge::register_routes(__PACKAGE__, $SOCKET, \@ROUTES, ['task']);

1;
