package PVEToolkitUPSHistory;

use strict;
use warnings;
use IO::Select;
use JSON::PP qw(decode_json);
use POSIX ();
use PVE::Exception qw(raise);
use PVE::INotify;
use PVE::JSONSchema qw(get_standard_option);
use PVE::RPCEnvironment;
use Time::HiRes ();

# Shared limits. tests/test_ups_limits.py checks that they match the
# Python helper and the browser view, so change them in all places.
my $NAME = '[A-Za-z0-9][A-Za-z0-9_.-]{0,63}';
my $MAX_DEVICES = 16;
my $MAX_SAMPLES = 120;
my $MAX_OUTAGES = 500;
# How many points the charts of these periods have.
my %TREND_POINTS = (month => 720, year => 365);
my $STATES = 'ok|busy|unreadable|not_checked';

# Limits for one helper run: seconds until it is stopped, and the most
# bytes of output that are read. Tests may lower them.
our $HELPER_TIMEOUT = 6;
our $MAX_OUTPUT = 131072;
# Exit code of the helper when the named UPS has no history on this node.
# tests/test_ups_limits.py checks that it matches the Python helper.
my $UNKNOWN_DEVICE = 4;
# The PVE API worker handles one request at a time. After 5 seconds it drops
# other connections that wait for it, and their requests fail with error 596.
# So the reports about the whole node have to end earlier.
my $CHECK_TIMEOUT = 4;
my $FACTS_FILE = __FILE__ =~ s/UPSHistory/UPSShutdownFacts/r;
my $MAX_CHECKS = 100;
# These reports take no UPS name: a node without an own UPS can be powered
# by one that is connected to another system. "list" is the part of the
# answer that must be a list of at most "most" entries.
my %NODE_REPORTS = (
    shutdown => { name => 'shutdown check', list => 'checks', most => $MAX_CHECKS },
    summary => { name => 'summary', list => 'devices', most => $MAX_DEVICES },
);

# Keep the RPC identity intact, including a scoped token's suffix.
sub _authorize {
    my ($node, $expected) = @_;
    my $rpc = PVE::RPCEnvironment::get();
    my $user = $rpc->get_user();
    die "UPS identity unavailable\n" if !defined($user) || !length($user)
        || (defined($expected) && $expected ne $user);
    die "UPS node mismatch\n" if PVE::INotify::nodename() ne $node;
    $rpc->check($user, "/nodes/$node", ['Sys.Audit'])
        or die "UPS audit permission required\n";
    return $user;
}

# Seconds from a clock that never jumps when the system time is changed.
sub _now { return Time::HiRes::clock_gettime(Time::HiRes::CLOCK_MONOTONIC()); }

# Start the helper in its own process group. Its error output is
# discarded, so no diagnostic text can reach the API response.
sub _spawn {
    my ($cmd) = @_;
    pipe(my $reader, my $writer) or die "pipe failed\n";
    my $pid = fork() // die "fork failed\n";
    return ($pid, $reader) if $pid;
    # Child process: never return into the API worker, even on failure.
    eval {
        close($reader);
        POSIX::setsid() > 0 or die;
        open(STDIN, '<', '/dev/null') or die;
        open(STDOUT, '>&', $writer) or die;
        open(STDERR, '>', '/dev/null') or die;
        exec { $cmd->[0] } @$cmd;
    };
    POSIX::_exit(127);
}

# Read raw bytes until the helper closes its output. The size limit
# applies to bytes, so even one endless line without a line break is
# cut off. Dies when the deadline passes or the output is too large.
sub _drain {
    my ($reader, $deadline) = @_;
    my ($out, $select) = ('', IO::Select->new($reader));
    while (1) {
        my $left = $deadline - _now();
        die "timeout\n" if $left <= 0 || !$select->can_read($left);
        # Read at most one byte more than allowed, to notice the excess.
        my $room = $MAX_OUTPUT + 1 - length($out);
        my $got = sysread($reader, $out, $room, length($out));
        next if !defined($got) && $!{EINTR};
        die "read failed\n" if !defined($got);
        return $out if !$got;
        die "too large\n" if length($out) > $MAX_OUTPUT;
    }
}

# Seconds the cleanup waits for a killed helper to be reaped.
our $CLEANUP_WAIT = 2;

# Wait for the helper to exit without blocking past the deadline.
# A helper may close its output and keep running, so the wait is
# checked every 50 ms. Returns one of:
#   ('exited', status)  the helper exited and was reaped here;
#   ('lost')            the process is no longer our child (ECHILD or
#                       another wait error), so its number must not be
#                       signalled any more;
#   ('running')         the deadline passed and the helper still runs.
sub _wait {
    my ($pid, $deadline) = @_;
    while (1) {
        my $done = waitpid($pid, POSIX::WNOHANG());
        return ('exited', $?) if $done == $pid;
        return ('lost') if $done < 0 && !$!{EINTR};
        # Checked on every round, so repeated interruptions cannot
        # extend the wait past the deadline.
        my $left = $deadline - _now();
        return ('running') if $left <= 0;
        Time::HiRes::sleep($left < 0.05 ? $left : 0.05);
    }
}

# Stop a helper that is still our child and wait a bounded time for it.
# A process stuck inside the kernel cannot be killed; it is then left
# behind and the request fails anyway. The worker is never held longer
# than the helper deadline plus $CLEANUP_WAIT.
sub _stop {
    my ($pid) = @_;
    # Stop the group and the helper itself, in case it had no group yet.
    # This is safe: an unreaped child keeps its number, so it cannot
    # belong to another process yet.
    kill('KILL', $_) for -$pid, $pid;
    _wait($pid, _now() + $CLEANUP_WAIT);
}

# Run the helper with one shared deadline for reading and exiting.
# While it runs, SIGCHLD uses the default action, so no handler of the
# API worker can reap the helper behind our back. That is what makes
# its process number safe to signal until we reap it ourselves.
sub _capture {
    my ($cmd) = @_;
    local @ENV{qw(ENV BASH_ENV CDPATH IFS)};
    local $ENV{PATH} = '/usr/bin:/bin';
    local $SIG{CHLD} = 'DEFAULT';
    my $deadline = _now() + $HELPER_TIMEOUT;
    my ($pid, $reader) = _spawn($cmd);
    my $out;
    my $read = eval { $out = _drain($reader, $deadline); 1 };
    close($reader);
    # After a read failure only check once, without waiting.
    my ($state, $status) = _wait($pid, $read ? $deadline : 0);
    # Only signal a process that is known to still be our child.
    _stop($pid) if $state eq 'running';
    die "unknown device\n" if $read && $state eq 'exited'
        && POSIX::WIFEXITED($status)
        && POSIX::WEXITSTATUS($status) == $UNKNOWN_DEVICE;
    die "UPS helper failed\n" if !$read || $state ne 'exited' || $status;
    return $out;
}

# Return the guests and the HA settings as JSON, or "null" if PVE does not
# give them. The file is loaded here and not at the top, so a function that
# a new PVE release lacks does not take the history away as well.
sub _facts {
    my $json = eval { require $FACTS_FILE; PVEToolkitUPSShutdownFacts::as_json() };
    if (!$json) {
        warn "UPS shutdown check: $@";
        return 'null';
    }
    # Perl does not pass on text that contains file contents without a
    # match. No shell sees it, and as_json() has just built it.
    return $json =~ /\A(.*)\z/s ? $1 : 'null';
}

# Run one of the reports about the whole node.
sub _node_report {
    my ($node, $report) = @_;
    my $rule = $NODE_REPORTS{$report};
    local $HELPER_TIMEOUT = $CHECK_TIMEOUT;
    my $data = eval {
        my @facts = $report eq 'shutdown' ? ('--facts', _facts()) : ();
        decode_json(_capture(['/usr/bin/python3', '-IB', '-m',
            "pve_toolkit_ups.ups_$report", '--node', $node, @facts]));
    };
    my $rows = ref($data) eq 'HASH' ? $data->{$rule->{list}} : undef;
    die "UPS $rule->{name} unavailable\n" if ref($rows) ne 'ARRAY'
        || ($data->{node} // '') ne $node
        || ($data->{schema} // '') ne "ups-$report-v1"
        || @$rows > $rule->{most} || grep { ref($_) ne 'HASH' } @$rows;
    return $data;
}

sub _read {
    my ($node, $device, $report) = @_;
    my @cmd = ('/usr/bin/python3', '-IB', '-m', 'pve_toolkit_ups.ups_api',
        '--node', $node);
    push @cmd, ('--device', $device) if defined($device);
    push @cmd, ('--report', $report) if $report ne 'history';
    # The helper prints exactly one JSON line.
    my $data = eval {
        my $out = _capture(\@cmd);
        die "invalid response\n" if $out !~ /\A[^\n]+\n\z/;
        decode_json($out);
    };
    # A name that is valid but not recorded here is the caller's mistake,
    # not a server fault: answer 404 instead of a general failure.
    raise("No UPS history with this name\n", code => 404)
        if defined($device) && $@ eq "unknown device\n";
    my $outages = $report eq 'outages';
    my $points = $TREND_POINTS{$report};
    my $schema = $outages ? 'ups-outages-v1' : $points ? 'ups-trend-v1'
        : defined($device) ? 'ups-history-v1' : 'ups-devices-v1';
    die "UPS history unavailable\n" if $@ || ref($data) ne 'HASH'
        || ($data->{node} // '') ne $node || ($data->{schema} // '') ne $schema;
    if ($outages) {
        my $rows = $data->{outages};
        die "Invalid UPS power cuts\n" if ($data->{device} // '') ne $device
            || ref($rows) ne 'ARRAY' || @$rows > $MAX_OUTAGES
            || grep { ref($_) ne 'HASH' } @$rows;
    } elsif ($points) {
        my $list = $data->{coverage_percent};
        die "Invalid UPS chart values\n" if ($data->{device} // '') ne $device
            || ($data->{period} // '') ne $report || ref($data->{metrics}) ne 'HASH'
            || ref($list) ne 'ARRAY' || @$list != $points;
    } elsif (defined($device)) {
        my $rows = $data->{samples};
        die "Invalid UPS history\n" if ref($rows) ne 'ARRAY' || !@$rows
            || @$rows > $MAX_SAMPLES || grep { ref($_) ne 'HASH'
            || ($_->{source} // '') ne "nut:$device" } @$rows;
    } else {
        my $names = $data->{devices};
        # "unavailable" counts the devices that cannot be read now.
        my $skipped = $data->{unavailable} // '';
        die "Invalid UPS inventory\n" if ref($names) ne 'ARRAY' || @$names > $MAX_DEVICES
            || grep { !defined($_) || ref($_) || !/\A$NAME\z/ } @$names
            or ref($skipped) || $skipped !~ /\A[0-9]{1,2}\z/
            || @$names + $skipped > $MAX_DEVICES
            || !_states_match($data->{states}, $names, $skipped);
    }
    return $data;
}

# "states" must name every device once with a known code, and agree
# with the readable names and the count of unavailable devices.
sub _states_match {
    my ($states, $names, $skipped) = @_;
    return 0 if ref($states) ne 'ARRAY' || @$states != @$names + $skipped;
    my (%seen, @ok);
    for my $row (@$states) {
        return 0 if ref($row) ne 'HASH' || keys(%$row) != 2;
        my ($device, $state) = @$row{qw(device state)};
        return 0 if !defined($device) || ref($device) || $device !~ /\A$NAME\z/
            || $seen{$device}++ || !defined($state) || ref($state)
            || $state !~ /\A(?:$STATES)\z/;
        push @ok, $device if $state eq 'ok';
    }
    return join("\0", sort @ok) eq join("\0", sort @$names);
}

sub _history {
    my ($param) = @_;
    die "Unexpected parameter\n" if grep { !/\A(?:node|device|report)\z/ } keys %$param;
    my ($node) = ($param->{node} // '') =~ /\A([A-Za-z0-9][A-Za-z0-9-]{0,62})\z/;
    die "Explicit node required\n" if !$node || $node eq 'localhost';
    my $device;
    if (exists($param->{device})) {
        ($device) = ($param->{device} // '') =~ /\A($NAME)\z/;
        die "Invalid UPS name\n" if !defined($device);
    }
    my $report = $param->{report} // 'history';
    ($report) = $report =~ /\A(history|outages|month|year|shutdown|summary)\z/
        or die "Invalid UPS report\n";
    my $whole_node = exists($NODE_REPORTS{$report});
    raise("The reports shutdown and summary take no UPS name, the others need one\n", code => 400)
        if exists($param->{report}) && $whole_node == defined($device);
    my $caller = _authorize($node);
    my $result = eval {
        $whole_node ? _node_report($node, $report) : _read($node, $device, $report);
    };
    my $error = $@;
    # Check the caller again before any answer, also before an error.
    _authorize($node, $caller);
    die $error if $error;
    return $result;
}

PVE::API2::PVEToolkit->register_method({
    name => 'pve_toolkit_ups_history', path => 'ups',
    method => 'GET', protected => 1, proxyto => 'node',
    description => 'Read local UPS history, power cuts or chart values, list recorded UPS names'
        . ', check whether the node is ready for a shutdown by NUT'
        . ' or sum up its UPSes for the whole cluster.',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => {
        node => get_standard_option('pve-node'),
        device => { type => 'string', optional => 1, maxLength => 64,
            pattern => "^$NAME\$" },
        report => { type => 'string', optional => 1, default => 'history',
            enum => ['history', 'outages', 'month', 'year', 'shutdown', 'summary'],
            description => 'Recent readings, power cuts of the last year or values for'
                . ' charts of a month or a year, all with a device, or without one the shutdown check of the node or the summary'
                . ' of its own UPSes and those that power it.' },
    } },
    returns => { type => 'object', additionalProperties => 1 },
    code => \&_history,
});
1;
