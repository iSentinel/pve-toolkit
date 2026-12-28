package PVE::API2::PVEToolkit;

# Native API root of PVE Toolkit: /nodes/{node}/toolkit/...
#
# PVE Core loads this class with one line in PVE/API2/Nodes.pm (added and
# removed by integration.py). Optional modules attach their own classes
# below it when their package is installed:
#   /nodes/{node}/toolkit/sriov         - PVE::API2::PVEToolkit::SRIOV
#   /nodes/{node}/toolkit/timesync      - PVE::API2::PVEToolkit::TimeSync
#   /nodes/{node}/toolkit/virtual-nvme  - PVE::API2::VirtualNVMe
#   /nodes/{node}/toolkit/storage-paths - PVE::API2::PVEToolkit::StoragePaths
# A broken optional module only loses its own routes; the rest keeps working.

use strict;
use warnings;
use JSON::PP qw(decode_json encode_json);
use PVE::JSONSchema qw(get_standard_option);
use PVE::Tools qw(run_command);
use PVE::Cluster;
use PVE::RPCEnvironment;
use PVE::AccessControl;
use PVE::INotify;
use PVE::ProcFSTools;
use PVE::PVEToolkit::Bridge;

use base qw(PVE::RESTHandler);

my $DOCTOR = '/usr/sbin/pve-toolkit-doctor';
my $PERF = '/usr/sbin/pve-toolkit-performance';
my $QA_HELPER = '/usr/sbin/pve-toolkit-addon-qa';
my @MODULES = (
    { id => 'initiator', title => 'Storage inventory', package => 'pve-toolkit-storage' },
    { id => 'sriov', title => 'SR-IOV', package => 'pve-toolkit-sriov' },
    { id => 'timesync', title => 'Time Sync', package => 'pve-toolkit-timesync' },
    { id => 'virtual-nvme', title => 'Virtual NVMe', package => 'pve-toolkit-vnvme' },
);

# Optional module classes: [URL part, Perl module file, Perl class].
my @OPTIONAL_MODULES = (
    ['sriov', 'PVE/API2/PVEToolkit/SRIOV.pm', 'PVE::API2::PVEToolkit::SRIOV'],
    ['timesync', 'PVE/API2/PVEToolkit/TimeSync.pm', 'PVE::API2::PVEToolkit::TimeSync'],
    ['virtual-nvme', 'PVE/API2/VirtualNVMe.pm', 'PVE::API2::VirtualNVMe'],
    ['storage-paths', 'PVE/API2/PVEToolkit/StoragePaths.pm',
        'PVE::API2::PVEToolkit::StoragePaths'],
);
our @REGISTERED_MODULES;

# Every method registered on this class, also the one of the UPS package,
# gets the limit that keeps a busy API worker from losing requests.
sub register_method {
    my ($class, $info) = @_;
    return $class->SUPER::register_method(
        PVE::PVEToolkit::Bridge::limit_protected($info));
}

# Attach every installed optional module below /nodes/{node}/toolkit.
sub _register_optional_modules {
    for my $entry (@OPTIONAL_MODULES) {
        my ($path, $file, $class) = @$entry;
        next if !-f "/usr/share/perl5/$file";
        eval {
            require $file;
            __PACKAGE__->register_method({ subclass => $class, path => $path });
            push @REGISTERED_MODULES, $path;
            1;
        } or warn "PVE Toolkit: $class API registration failed: $@";
    }
    return;
}

_register_optional_modules();

# UPS registers one fixed GET method directly on the Toolkit class.
if (-f '/usr/share/pve-toolkit/optional-api/UPSHistory.pm') {
    eval {
        require '/usr/share/pve-toolkit/optional-api/UPSHistory.pm';
        push @REGISTERED_MODULES, 'ups';
        1;
    } or warn "PVE Toolkit: UPS API registration failed: $@";
}

sub _node { return get_standard_option('pve-node'); }

# Whether corosync.conf names a QDevice, and its algorithm. The native status of
# the QDevice is empty without one, but also when its service is stopped.
# Returns undef if the file cannot be read.
sub _configured_qdevice {
    return eval {
        require PVE::Corosync;
        my $conf = PVE::Cluster::cfs_read_file('corosync.conf');
        my $device = $conf->{main}->{quorum}->{device};
        return { configured => JSON::PP::false } if ref($device) ne 'HASH';
        my $model = $device->{ $device->{model} // '' };
        return { configured => JSON::PP::true,
            algorithm => ref($model) eq 'HASH' ? $model->{algorithm} : undef };
    };
}

# Read current RPC user/token permissions at the selected node. This is a display
# observation only: every execution route retains its native permission check.
sub _node_execution_capabilities {
    my ($node) = @_;
    die "Select an explicit node\n" if !defined($node) || $node eq 'localhost'
        || $node !~ /\A[A-Za-z0-9][A-Za-z0-9_.-]{0,62}\z/;
    my $rpc = PVE::RPCEnvironment::get(); my $user = $rpc->get_user();
    my %priv = map { $_ => $rpc->check($user, "/nodes/$node", [$_], 1)
        ? JSON::PP::true : JSON::PP::false } qw(Sys.Audit Sys.Modify Sys.Syslog);
    my $audit = $priv{'Sys.Audit'}; my $modify = $priv{'Sys.Modify'};
    return { node => $node, read_only => JSON::PP::true, schema => 1,
        qdevice => _configured_qdevice(), privileges => \%priv, actions => {
            disk_scan => ($audit && $modify) ? JSON::PP::true : JSON::PP::false,
            job_status => $modify, paired_benchmark => JSON::PP::false,
            benchmark => ($audit && $modify) ? JSON::PP::true : JSON::PP::false,
            cancel => $modify, logs => $priv{'Sys.Syslog'},
        }, scope => 'selected-node', execution_rechecks_permissions => JSON::PP::true };
}

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_node_capabilities', path => 'node-capabilities',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub { my ($p) = @_; return _node_execution_capabilities($p->{node}); },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_numa_memory', path => 'numa-memory',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    description => 'Observe per-node huge pages and VF counts for a destination preview.',
    returns => { type => 'object', properties => {
        node => { type => 'string' },
        schema => { type => 'integer' },
        supports2 => { type => 'integer', optional => 1 },
        supports1024 => { type => 'integer', optional => 1 },
        nodes => { type => 'array', items => { type => 'object', properties => {
            id => { type => 'integer' },
            vfs => { type => 'integer', optional => 1 },
            map { $_ => { type => 'object', optional => 1, properties => {
                total => { type => 'integer' }, free => { type => 'integer' },
            } } } qw(pages2 pages1024),
        } } },
    } },
    code => sub {
        require PVE::PVEToolkit::NumaMemory;
        return PVE::PVEToolkit::NumaMemory::report();
    },
});

sub _with_module_capabilities {
    my ($data) = @_;
    for my $row (@{ $data->{modules} // [] }) {
        if (($row->{id} // '') eq 'ups') {
            my ($class, $info);
            eval { ($class, $info) = __PACKAGE__->find_handler('GET', 'ups', {}); 1 };
            if (!$class || ref($info) ne 'HASH'
                    || ($info->{name} // '') ne 'pve_toolkit_ups_history'
                    || ($info->{method} // '') ne 'GET') {
                $row->{ready} = JSON::PP::false;
                $row->{state} = 'error';
                $row->{readiness_reason} = 'UPS history API is not registered';
            }
            next;
        }
        next if ($row->{id} // '') ne 'timesync';
        my ($class, $info);
        eval { ($class, $info) = __PACKAGE__->find_handler('POST', 'timesync/task', {}); 1 };
        my $available = $class && ref($info) eq 'HASH'
            && ($info->{name} // '') eq 'pve_toolkit_timesync_task'
            && ($info->{method} // '') eq 'POST';
        $row->{task_api} = { available => $available ? JSON::PP::true : JSON::PP::false,
            method => 'POST', path => 'timesync/task',
            probe => 'current-api-worker-registration', handler_executed => JSON::PP::false };
        if ($row->{package_installed} && !$available) {
            $row->{ready} = JSON::PP::false;
            $row->{state} = 'error';
            $row->{readiness_reason} = 'Time Sync task API is not registered in this API worker; check Suite doctor and pending PVE refresh';
        }
    }
    return $data;
}

sub _pkgver {
    my ($package) = @_;
    my $out = '';
    eval {
        run_command(
            ['dpkg-query', '-W', '-f=${Status}\t${Version}', $package],
            timeout => 4,
            outfunc => sub { $out .= $_[0] },
            errfunc => sub {},
        );
        1;
    } or return undef;
    $out =~ s/^\s+|\s+$//g;
    return $1 if $out =~ /^(?:install|hold) ok (?:installed|triggers-pending|triggers-awaited)\t(.+)$/;
    return undef;
}

sub _run_json {
    my ($cmd, $timeout, $require_ok) = @_;
    my ($out, $err) = ('', '');
    my $ok = eval {
        run_command(
            $cmd,
            timeout => ($timeout // 60),
            outfunc => sub { $out .= $_[0] . "\n" },
            errfunc => sub { $err .= $_[0] . "\n" },
        );
        1;
    };
    my $run_error = $@;
    my $data = eval { decode_json($out) };
    my $decode_error = $@;
    if (!$ok) {
        my $detail = ref($data) eq 'HASH' ? ($data->{error} // '') : '';
        die "PVE Toolkit: " . ($detail || $err || $run_error || 'helper failed') . "\n";
    }
    die "PVE Toolkit: invalid helper response: $decode_error\n" if ref($data) ne 'HASH';
    die "PVE Toolkit: $data->{error}\n" if $require_ok && !$data->{ok};
    return $data;
}

sub _qa_unavailable {
    my $version = _pkgver('pve-toolkit-addon-qa') // '';
    my $reason = $version
        ? 'pve-toolkit-addon-qa helper is missing or not executable'
        : 'pve-toolkit-addon-qa is not installed';
    return {
        ok => JSON::PP::true,
        installed => $version ? JSON::PP::true : JSON::PP::false,
        package => 'pve-toolkit-addon-qa',
        version => $version,
        compatibility => { ok => JSON::PP::false, errors => [$reason] },
    };
}

sub _qa_runtime_problem {
    my $core = _pkgver('pve-toolkit-core') // '';
    my $qa = _pkgver('pve-toolkit-addon-qa') // '';
    return 'Install matching pve-toolkit-addon-qa 0.1.0 on every node before qualification; current QA: ' . ($qa || 'none')
        if $core ne "0.1.0-1+pve9" || $qa ne "0.1.0-1+pve9";
    return '';
}

sub _qa_run {
    my ($args, $timeout, $require_ok, $allow_absent) = @_;
    return _qa_unavailable() if !-x $QA_HELPER && $allow_absent;
    die "PVE Toolkit: pve-toolkit-addon-qa is not installed or is incomplete\n"
        if !-x $QA_HELPER;
    my $problem = _qa_runtime_problem();
    die "PVE Toolkit: $problem\n" if $args->[0] eq 'start' && $problem;
    if ($args->[0] eq 'start') {
        my $status = _run_json([$QA_HELPER, 'status'], $timeout, 0);
        my $meta = $status->{compatibility} // {};
        die "PVE Toolkit: QA provenance is incompatible; install the matching QA payload on every node\n"
            if !$meta->{ok} || ($meta->{suite_version} // '') ne '0.1.0'
                || ($meta->{core_version} // '') ne (_pkgver('pve-toolkit-core') // '')
                || ($meta->{package_version} // '') ne (_pkgver('pve-toolkit-addon-qa') // '')
                || grep { ($meta->{$_} // '') !~ /\A[a-f0-9]{64}\z/ }
                    qw(manifest_sha256 runner_sha256 qualification_payload_sha256);
    }
    my $data = _run_json([$QA_HELPER, @$args], $timeout, defined($require_ok) ? $require_ok : 1);
    if ($args->[0] eq 'status' || $args->[0] eq 'prerequisites') {
        $data->{compatibility} //= {};
        $problem ||= 'QA embedded manifest belongs to another Suite; update QA on every node'
            if ($data->{compatibility}{suite_version} // '') ne '0.1.0';
        if ($problem) {
            $data->{compatibility}{ok} = JSON::PP::false;
            push @{$data->{compatibility}{errors} //= []}, $problem;
            if ($args->[0] eq 'prerequisites') {
                $data->{runtime_ready} = JSON::PP::false;
                $data->{state} = 'Action required';
                push @{$data->{checks} //= []}, { category => 'Runtime', requirement => 'Matching Suite / QA runtime', state => 'Action required', reason => $problem, action => 'Install matching Suite and QA on this node, then recheck', scope => 'runtime' };
            }
        }
        $data->{expected_qa_version} = '0.1.0';
        $data->{expected_suite_version} = '0.1.0';
    }
    return $data;
}

sub _perf {
    my ($args, $timeout, $require_ok) = @_;
    my $actor = PVE::RPCEnvironment::get()->get_user();
    die "Missing authenticated performance principal\n" if !defined($actor) || $actor eq '';
    return _run_json([$PERF, '--owner', $actor, @$args], $timeout, defined($require_ok) ? $require_ok : 1);
}

sub _doctor { return _run_json(['/usr/bin/env', 'PVE_TOOLKIT_DOCTOR_EMBEDDED_API=1', $DOCTOR, 'local', '--json', '--always-zero'], 15, 0); }

sub _tail {
    my ($path, $count) = @_;
    $count //= 500;
    return [] if !-r $path;
    open my $fh, '<', $path or return [];
    my $size = -s $fh;
    if ($size > 1024 * 1024) {
        seek($fh, $size - 1024 * 1024, 0);
        scalar <$fh>;
    }
    my @lines = <$fh>;
    close $fh;
    @lines = @lines[-$count .. -1] if @lines > $count;
    chomp @lines;
    return \@lines;
}

sub _source_path {
    my ($source) = @_;
    my %paths = (
        suite => '/var/log/pve-toolkit/manager.log',
    );
    return $paths{$source};
}

# QA/support routes are Core-owned and always registered. The optional package
# supplies only the helper and browser asset. This avoids runtime route drift.
__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_status', path => 'qa-status',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub { return _qa_run(['status'], 60, 0, 1); },
});

# Actor is derived from the authenticated PVE session, never from client input.
__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_context', path => 'qa-context',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => {
        node => _node(), policy => { type => 'string', optional => 1, pattern => '[a-f0-9]{32}' },
        evidence => { type => 'string', optional => 1, pattern => '[a-f0-9]{64}' },
        campaign => { type => 'string', optional => 1, pattern => '[a-f0-9]{32}' },
        round => { type => 'string', optional => 1, pattern => '[a-f0-9]{32}' },
    } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        my ($p) = @_;
        my @args = ('automation-context', '--actor', PVE::RPCEnvironment::get()->get_user());
        for my $key (qw(policy evidence campaign round)) {
            push @args, ('--' . $key, $p->{$key}) if defined($p->{$key});
        }
        return _qa_run(\@args, 55, 0, 1);
    },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_prerequisites', path => 'qa-prerequisites',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub { return _qa_run(['prerequisites'], 55, 0, 1); },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_automation_capabilities', path => 'qa-automation-capabilities',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        return {schema => 'pve-toolkit/qa-automation/2', ok => JSON::PP::true, readiness => JSON::PP::false,
            qualification_pass => JSON::PP::false, reason_code => 'QA_NOT_INSTALLED', next_action => 'install-matching-optional-qa', operations => []} if !-x $QA_HELPER;
        return _qa_run(['automation-capabilities'], 55, 0, 0);
    },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_start', path => 'qa-run-start',
    method => 'POST', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Modify']] },
    parameters => { additionalProperties => 0, properties => {
        node => _node(),
        campaign => { type => 'string', pattern => '[a-f0-9]{32}' },
        round => { type => 'string', pattern => '[a-f0-9]{32}' },
        advance => { type => 'boolean', optional => 1, default => 0 },
        browser_confirmed => { type => 'boolean', optional => 1, default => 0 },
        browser_note => { type => 'string', optional => 1, maxLength => 512 },
        lab_policy => { type => 'string', optional => 1, pattern => '[a-f0-9]{32}' },
        browser_evidence => { type => 'string', optional => 1, pattern => '[a-f0-9]{64}' },
        prepared_evidence => { type => 'string', optional => 1, pattern => '[a-f0-9]{64}' },
    } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        my ($param) = @_;
        my $rpc = PVE::RPCEnvironment::get();
        my $actor = $rpc->get_user();
        die "Full qualification requires root\@pam or an explicitly approved lab service identity\n"
            if $actor ne 'root@pam' && !defined($param->{lab_policy});
        die "Signed browser evidence requires a lab policy\n" if defined($param->{browser_evidence}) && !defined($param->{lab_policy});
        if (defined($param->{lab_policy})) {
            my $scope = _qa_run(['automation-authorize', '--policy', $param->{lab_policy}, '--actor', $actor], 55, 1, 0);
            die "Invalid QA authorization scope\n" if ref($scope->{nodes}) ne 'ARRAY' || ref($scope->{vmids}) ne 'ARRAY' || ref($scope->{storages}) ne 'ARRAY';
            for my $node (@{$scope->{nodes}}) {
                die "Invalid lab node\n" if $node !~ /\A[A-Za-z0-9][A-Za-z0-9_.-]{0,62}\z/;
                $rpc->check($actor, "/nodes/$node", ['Sys.Audit', 'Sys.Modify', 'Sys.Syslog']);
            }
            for my $vmid (@{$scope->{vmids}}) {
                die "Invalid lab VM\n" if $vmid !~ /\A[1-9][0-9]{2,8}\z/;
                $rpc->check($actor, "/vms/$vmid", ['VM.Audit', 'VM.GuestAgent.Unrestricted']);
            }
            for my $storage (@{$scope->{storages}}) {
                die "Invalid lab storage\n" if $storage !~ /\A[A-Za-z][A-Za-z0-9_-]{0,63}\z/;
                $rpc->check($actor, "/storage/$storage", ['Datastore.Audit']);
            }
        }
        my @args = ('start', '--round', $param->{round}, '--actor', $actor);
        push @args, ('--lab-policy', $param->{lab_policy}) if defined($param->{lab_policy});
        push @args, ('--browser-evidence', $param->{browser_evidence}) if defined($param->{browser_evidence});
        push @args, ('--prepared-evidence', $param->{prepared_evidence}) if defined($param->{prepared_evidence});
        push @args, ('--campaign', $param->{campaign}) if $param->{campaign};
        push @args, '--advance' if $param->{advance};
        push @args, '--browser-confirmed' if $param->{browser_confirmed};
        push @args, ('--browser-note', $param->{browser_note})
            if defined($param->{browser_note}) && $param->{browser_note} ne '';
        return _qa_run(\@args, 60, 1, 0);
    },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_job', path => 'qa-run-status',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => {
        node => _node(), job => { type => 'string', pattern => '[a-f0-9]{32}' },
        automation_summary => {type => 'boolean', optional => 1, default => 0},
    } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        my ($param) = @_;
        my @args=('job-status','--job',$param->{job});
        push @args,'--automation-summary' if $param->{automation_summary};
        return _qa_run(\@args, 60, 0, 0);
    },
});

sub _qa_check_owner {
    my ($state)=@_;my $actor=PVE::RPCEnvironment::get()->get_user();return if $actor eq 'root@pam';
    my $owner=($state->{automation}||{})->{actor} || $state->{actor} || 'root@pam';
    die "QA mutation requires the retained actor or root\@pam\n" if $owner ne $actor;
}

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_reset', path => 'qa-campaign-reset',
    method => 'POST', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Modify']] },
    parameters => { additionalProperties => 0, properties => {
        node => _node(), confirmation => {type => 'string', maxLength => 64},
    } },
    returns => {type => 'object', additionalProperties => 1},
    code => sub { my ($param) = @_; my $status=_qa_run(['status'],15,0,0);_qa_check_owner($status->{admission}||$status->{latest}||{});return _qa_run(['reset-campaign', '--confirmation', $param->{confirmation}], 60, 0, 0); },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_cancel', path => 'qa-run-cancel',
    method => 'POST', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Modify']] },
    parameters => { additionalProperties => 0, properties => {
        node => _node(), job => { type => 'string', pattern => '[a-f0-9]{32}' },
    } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        my ($param) = @_;
        _qa_check_owner(_qa_run(['job-status','--job',$param->{job}],15,0,0));
        return _qa_run(['cancel', '--job', $param->{job}], 60, 0, 0);
    },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_archive', path => 'qa-cluster-archive',
    method => 'POST', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Syslog']] },
    parameters => { additionalProperties => 0, properties => {
        node => _node(), members => { type => 'string', minLength => 4, maxLength => 32768 },
        request => { type => 'string', optional => 1, pattern => '[a-f0-9]{32}' },
    } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        my ($param) = @_;
        my $rpcenv = PVE::RPCEnvironment::get();
        my $user = $rpcenv->get_user();
        my $nodes = PVE::Cluster::get_nodelist();
        for my $node (@$nodes) {
            $rpcenv->check($user, "/nodes/$node", ['Sys.Syslog','Sys.Modify']);
        }
        my @args=('cluster-archive', '--members-json', $param->{members},'--actor',$user);
        push @args,('--request',$param->{request}) if defined($param->{request});
        return _qa_run(\@args, 60, 0, 0);
    },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_last', path => 'qa-last',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub { return _qa_run(['last'], 60, 0, 0); },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_modules', path => 'modules', method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        return _with_module_capabilities(_run_json(['/usr/bin/python3', '/usr/share/pve-toolkit/module_inventory.py'], 60, 1));
    },
});

# Worker authority is bound to the native callback, not a client-provided UPID.
sub _ssh_scope {
    my ($source, $peer) = @_;
    for my $node ($source, $peer) {
        die "Invalid SSH node scope\n" if !defined($node) || $node eq 'localhost'
            || $node !~ /\A[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\z/ || length($node) > 63;
    }
    die "SSH source or peer mismatch\n" if $source eq $peer || PVE::INotify::nodename() ne $source;
    PVE::Cluster::cfs_update(1);
    my %members = map { $_ => 1 } @{PVE::Cluster::get_nodelist()};
    die "SSH cluster membership changed\n" if !$members{$source} || !$members{$peer};
}

sub _ssh_worker_authority {
    my ($rpc, $upid, $source, $peer, $user, $type, $repair) = @_;
    my $task = PVE::Tools::upid_decode($upid // '', 1);
    my $pstart = PVE::ProcFSTools::read_proc_starttime($$);
    die "SSH worker identity mismatch\n" if ref($task) ne 'HASH' || !$pstart
        || ($task->{pid} // 0) != $$ || ($task->{pstart} // 0) != $pstart
        || ($task->{node} // '') ne $source || ($task->{type} // '') ne $type
        || ($task->{id} // '') ne $peer || ($task->{user} // '') ne $user;
    _ssh_scope($source, $peer);
    $rpc->init_request();
    PVE::Cluster::cfs_update(1);
    my ($username, $token) = PVE::AccessControl::split_tokenid($user, 1);
    $rpc->check_user_enabled($username // $user) or die "SSH worker account unavailable\n";
    if (defined($token)) {
        my $info = PVE::AccessControl::check_token_exist(PVE::Cluster::cfs_read_file('user.cfg'), $username, $token);
        die "SSH worker token unavailable or expired\n" if ref($info) ne 'HASH'
            || ($info->{expire} && $info->{expire} < time());
    }
    $rpc->check($user, "/nodes/$source", ['Sys.Modify']);
    $rpc->check($user, "/nodes/$peer", ['Sys.Modify']);
    $rpc->check($user, '/', ['Sys.Modify']) if $repair;
}

sub _ssh_fork_worker {
    my ($rpc, $type, $source, $peer, $user, $repair, $callback) = @_;
    _ssh_scope($source, $peer);
    $rpc->check($user, "/nodes/$source", ['Sys.Modify']);
    $rpc->check($user, "/nodes/$peer", ['Sys.Modify']);
    $rpc->check($user, '/', ['Sys.Modify']) if $repair;
    return $rpc->fork_worker($type, $peer, $user, sub {
        _ssh_worker_authority($rpc, $_[0], $source, $peer, $user, $type, $repair);
        $callback->();
    });
}

# Directed root SSH checks are explicit Sys.Modify actions on both PVE nodes.
__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_ssh_inventory', path => 'ssh-trust',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub { return _run_json(['/usr/bin/python3', '/usr/share/pve-toolkit/ssh_trust.py', 'inventory'], 12, 1); },
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_ssh_probe', path => 'ssh-trust-check',
    method => 'POST', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Modify']] },
    parameters => { additionalProperties => 0, properties => {
        node => _node(), peer => { type => 'string', pattern => '[A-Za-z0-9][A-Za-z0-9_.-]{0,62}' },
        expected => { type => 'string', pattern => '[a-f0-9]{64}' },
    } },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        my $rpcenv = PVE::RPCEnvironment::get();
        return _ssh_fork_worker($rpcenv, 'pvetoolkitsshcheck', $param->{node},
            $param->{peer}, $rpcenv->get_user(), 0, sub {
            my $data = _run_json(['/usr/bin/python3', '/usr/share/pve-toolkit/ssh_trust.py', 'probe',
                '--peer', $param->{peer}, '--expected', $param->{expected}], 40, 0);
            print (($data->{source} // '?') . ' -> ' . ($data->{peer} // $param->{peer}) . ': ' . ($data->{state} // 'Unknown') . "\n");
            print (($data->{guidance} // '') . "\n");
            die (($data->{code} // 'unknown') . ': ' . ($data->{error} // 'SSH check failed') . "\n") if !$data->{ok};
        });
    },
});

# Maintenance operates only on exact previewed local identities, through fixed bridges.
for my $action ('preview','repair','verify') {
    my $write = $action ne 'preview';
    __PACKAGE__->register_method({
        name => "pve_toolkit_suite_ssh_repair_$action", path => "ssh-repair-$action",
        method => $write ? 'POST' : 'GET', protected => 1, proxyto => 'node',
        permissions => { check => ['perm','/nodes/{node}',[$write ? 'Sys.Modify' : 'Sys.Audit']] },
        parameters => {additionalProperties => 0,properties => {
            node => _node(),verifier => {type=>'string',pattern=>'[A-Za-z0-9][A-Za-z0-9_.-]{0,62}'},
            ($action eq 'repair' ? (expected=>{type=>'string',pattern=>'[a-f0-9]{64}'},confirmed=>{type=>'boolean'}) : ()),
        }},
        returns => $write ? {type=>'string'} : {type=>'object',additionalProperties=>1},
        code => sub {
            my ($p)=@_; my $rpc=PVE::RPCEnvironment::get(); my $user=$rpc->get_user();
            _ssh_scope($p->{node}, $p->{verifier});
            $rpc->check($user,"/nodes/$p->{verifier}",[$write ? 'Sys.Modify' : 'Sys.Audit']);
            $rpc->check($user,'/',['Sys.Modify']) if $action eq 'repair';
            die "Select explicit different nodes\n" if $p->{node} eq 'localhost' || $p->{node} eq $p->{verifier};
            my @cmd=('/usr/bin/python3','/usr/share/pve-toolkit/ssh_trust.py',
                $action eq 'preview' ? 'repair-preview' : $action eq 'verify' ? 'repair-verify' : 'repair', '--verifier',$p->{verifier});
            return _run_json(\@cmd,30,1) if !$write;
            if ($action eq 'repair') {
                die "Repair is not confirmed\n" if !$p->{confirmed};push @cmd,('--expected',$p->{expected});
            }
            return _ssh_fork_worker($rpc, 'pvetoolkitsshrepair', $p->{node},
                $p->{verifier}, $user, $action eq 'repair', sub {
                my $data=_run_json(\@cmd,100,0);print encode_json($data)."\n";
                die (($data->{error}//'SSH verification failed; inspect retained receipt')."\n") if !$data->{ok};
            });
        },
    });
}
__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_doctor', path => 'doctor', method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        return _doctor();
    },
});


__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_logs', path => 'logs', method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Syslog']] },
    parameters => { additionalProperties => 0, properties => {
        node => _node(),
        source => { type => 'string', optional => 1, default => 'suite', enum => ['suite','virtual-nvme'] },
        lines => { type => 'integer', optional => 1, default => 500, minimum => 10, maximum => 2000 },
    } },
    returns => { type => 'object', additionalProperties => 1 },
    code => sub {
        my ($param) = @_;
        die "Virtual NVMe retained log HOLD\n" if ($param->{source} // 'suite') ne 'suite';
        my $lines = _tail(_source_path($param->{source} // 'suite'), $param->{lines});
        return { ok => JSON::PP::true, lines => $lines };
    },
});


__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_disk_usage', path=>'performance-disk-usage', method=>'POST', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Audit','Sys.Modify']]},
    parameters=>{additionalProperties=>0,properties=>{
        node=>_node(), path=>{type=>'string',optional=>1,default=>'/',maxLength=>4096},
        depth=>{type=>'integer',optional=>1,default=>2,minimum=>1,maximum=>5},
        top=>{type=>'integer',optional=>1,default=>25,minimum=>5,maximum=>100},
    }}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{my($p)=@_;return _perf(['disk-usage-start','--path',$p->{path},'--depth',"$p->{depth}",'--top',"$p->{top}"],12);},
});

__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_network_inventory', path=>'performance-network-inventory', method=>'GET', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Audit']]},
    parameters=>{additionalProperties=>0,properties=>{node=>_node()}}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{return _perf(['network-inventory'],45);},
});

__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_perf_interfaces', path=>'performance-interfaces', method=>'GET', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Audit']]},
    parameters=>{additionalProperties=>0,properties=>{node=>_node()}}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{return _perf(['interfaces'],12);},
});
__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_pveperf', path=>'performance-pveperf', method=>'POST', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Modify']]},
    parameters=>{additionalProperties=>0,properties=>{node=>_node(),path=>{type=>'string',optional=>1,default=>'/',maxLength=>4096}}}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{my($p)=@_;return _perf(['pveperf-start','--path',$p->{path}],12);},
});
__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_iperf_start', path=>'performance-iperf-start', method=>'POST', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Modify']]},
    parameters=>{additionalProperties=>0,properties=>{expected_ifname=>{type=>'string',optional=>1,pattern=>'[A-Za-z0-9_.:-]{1,64}'},expected_fingerprint=>{type=>'string',optional=>1,pattern=>'[a-f0-9]{64}'},node=>_node(),bind=>{type=>'string',maxLength=>128},port=>{type=>'integer',optional=>1,default=>5201,minimum=>1024,maximum=>65535}}}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{my($p)=@_;my@a=('iperf-server','--bind',$p->{bind},'--port',"$p->{port}");push@a,('--expected-ifname',$p->{expected_ifname}) if defined $p->{expected_ifname};push@a,('--expected-fingerprint',$p->{expected_fingerprint}) if defined $p->{expected_fingerprint};return _perf(\@a,55);},
});
__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_iperf_stop', path=>'performance-iperf-stop', method=>'POST', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Modify']]},
    parameters=>{additionalProperties=>0,properties=>{node=>_node(),job=>{type=>'string',pattern=>'[a-f0-9]{32}'}}}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{my($p)=@_;return _perf(['iperf-stop','--job',$p->{job}],10,0);},
});

__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_rdma_interfaces', path=>'performance-rdma-interfaces', method=>'GET', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Audit']]},
    parameters=>{additionalProperties=>0,properties=>{node=>_node()}}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{return _perf(['rdma-interfaces'],12);},
});
__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_rdma_start', path=>'performance-rdma-start', method=>'POST', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Modify']]},
    parameters=>{additionalProperties=>0,properties=>{expected_ifname=>{type=>'string',optional=>1,pattern=>'[A-Za-z0-9_.:-]{1,64}'},expected_fingerprint=>{type=>'string',optional=>1,pattern=>'[a-f0-9]{64}'},
        node=>_node(), test=>{type=>'string',enum=>[qw(write_bw read_bw send_bw write_lat read_lat send_lat)]},
        device=>{type=>'string',pattern=>'[A-Za-z0-9_.:-]+'}, ib_port=>{type=>'integer',minimum=>1,maximum=>255}, bind=>{type=>'string',maxLength=>128},
        port=>{type=>'integer',optional=>1,default=>18515,minimum=>1024,maximum=>65535}, duration=>{type=>'integer',optional=>1,default=>10,minimum=>1,maximum=>120},
        size=>{type=>'integer',optional=>1,default=>65536,minimum=>1,maximum=>16777216}, qps=>{type=>'integer',optional=>1,default=>1,minimum=>1,maximum=>64},
        rdma_cm=>{type=>'boolean',optional=>1,default=>1}, bidirectional=>{type=>'boolean',optional=>1,default=>0}, reversed=>{type=>'boolean',optional=>1,default=>0},
    }}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{my($p)=@_;my@a=('rdma-server','--test',$p->{test},'--device',$p->{device},'--ib-port',"$p->{ib_port}",'--bind',$p->{bind},'--port',"$p->{port}",'--duration',"$p->{duration}",'--size',"$p->{size}",'--qps',"$p->{qps}");push@a,'--rdma-cm' if $p->{rdma_cm};push@a,'--bidirectional' if $p->{bidirectional};push@a,'--reversed' if $p->{reversed};push@a,('--expected-ifname',$p->{expected_ifname}) if defined $p->{expected_ifname};push@a,('--expected-fingerprint',$p->{expected_fingerprint}) if defined $p->{expected_fingerprint};return _perf(\@a,55);},
});
__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_rdma_stop', path=>'performance-rdma-stop', method=>'POST', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Modify']]},
    parameters=>{additionalProperties=>0,properties=>{node=>_node(),job=>{type=>'string',pattern=>'[a-f0-9]{32}'}}}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{my($p)=@_;return _perf(['rdma-stop','--job',$p->{job}],10,0);},
});

__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_perf_job_status', path=>'performance-job-status', method=>'GET', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Modify']]},
    parameters=>{additionalProperties=>0,properties=>{node=>_node(),job=>{type=>'string',pattern=>'[a-f0-9]{32}'}}}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{my($p)=@_;return _perf(['job-status','--job',$p->{job}],8,0);},
});

__PACKAGE__->register_method({
    name=>'pve_toolkit_suite_perf_job_cancel', path=>'performance-job-cancel', method=>'POST', protected=>1, proxyto=>'node',
    permissions=>{check=>['perm','/nodes/{node}',['Sys.Modify']]},
    parameters=>{additionalProperties=>0,properties=>{node=>_node(),job=>{type=>'string',pattern=>'[a-f0-9]{32}'}}}, returns=>{type=>'object',additionalProperties=>1},
    code=>sub{my($p)=@_;return _perf(['job-cancel','--job',$p->{job}],8,0);},
});

__PACKAGE__->register_method({
    name => 'pve_toolkit_suite_qa_archive_request', path => 'qa-archive-request-status',
    method => 'GET', protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Syslog']] },
    parameters => { additionalProperties => 0, properties => {node => _node(), request => {type => 'string', pattern => '[a-f0-9]{32}'}} },
    returns => {type => 'object', additionalProperties => 1},
    code => sub { my ($p)=@_; return _qa_run(['archive-request-status','--request',$p->{request}],60,0,0); },
});

# Health history of the local disks, from the files that smartd of PVE writes.
# Both routes only read; "disk" is an id from the list, checked again by the tool.
my @DISK_HEALTH = ('/usr/bin/python3', '/usr/share/pve-toolkit/disk_health.py');
my $DISK_DAYS = { type => 'integer', optional => 1, default => 30, minimum => 1, maximum => 366 };
for my $route (['disk-health', 'list'], ['disk-health-history', 'readings']) {
    my ($path, $command) = @$route;
    my $history = $command eq 'readings';
    (my $name = "pve_toolkit_suite_$path") =~ tr/-/_/;
    __PACKAGE__->register_method({
        name => $name, path => $path, method => 'GET', protected => 1, proxyto => 'node',
        permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
        parameters => { additionalProperties => 0, properties => {
            node => _node(), days => $DISK_DAYS,
            ($history ? (disk => { type => 'string', maxLength => 205,
                pattern => '[A-Za-z0-9_-]{1,200}\\.(?:ata|scsi|nvme)' }) : ()),
        } },
        returns => { type => 'object', additionalProperties => 1 },
        code => sub {
            my ($p) = @_;
            my @args = ($command, '--days', $p->{days} // 30);
            push @args, ('--disk', $p->{disk}) if $history;
            return _run_json([@DISK_HEALTH, @args], 20, 1);
        },
    });
}

# Directory index of /nodes/{node}/toolkit, as shown by pvesh and the API viewer.
__PACKAGE__->register_method({
    name => 'index', path => '', method => 'GET',
    description => 'PVE Toolkit directory index.',
    permissions => { user => 'all' },
    parameters => { additionalProperties => 0, properties => { node => _node() } },
    returns => { type => 'array', items => { type => 'object',
        properties => { name => { type => 'string' } } },
        links => [{ rel => 'child', href => '{name}' }] },
    code => sub {
        my @names = (qw(node-capabilities numa-memory modules doctor logs ssh-trust disk-health), @REGISTERED_MODULES);
        return [map { { name => $_ } } @names];
    },
});

1;
