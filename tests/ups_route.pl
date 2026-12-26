# Run from repository root. --native uses an extracted PVE Perl library.
use strict;
use warnings;
use Test::More;
use JSON::PP qw(encode_json);
use POSIX ();
use Scalar::Util ();
use Time::HiRes ();


BEGIN {
    # Fault injection for wait and kill. $Fake::wait_fault selects what
    # waitpid reports; every kill is recorded in @Fake::killed.
    *CORE::GLOBAL::waitpid = sub {
        my ($pid, $flags) = @_;
        push @Fake::waited, $pid;
        my $fault = $Fake::wait_fault // '';
        if ($fault eq 'eintr' && !$Fake::interrupted++) { $! = POSIX::EINTR(); return -1 }
        if ($fault eq 'always-eintr') { $! = POSIX::EINTR(); return -1 }
        if ($fault eq 'echild') { $! = POSIX::ECHILD(); return -1 }
        return 0 if $fault eq 'stuck';
        return CORE::waitpid($pid, $flags);
    };
    # Real signals go only to children this test started and still owns.
    *CORE::GLOBAL::kill = sub {
        push @Fake::killed, [@_];
        return $Fake::no_signals ? 0 : CORE::kill(@_);
    };
    for my $name (qw(INotify RPCEnvironment API2/PVEToolkit)) {
        $INC{"PVE/$name.pm"} = __FILE__;
    }
    # Stand-in for PVE::Exception: raise() dies with the message and code.
    unless (@ARGV && $ARGV[0] eq '--native') {
        $INC{'PVE/Exception.pm'} = __FILE__;
        *PVE::Exception::import = sub {
            no strict 'refs';
            *{caller() . '::raise'} = sub {
                my ($msg, %param) = @_;
                die bless({msg => $msg, code => $param{code}}, 'PVE::Exception');
            };
        };
    }
    if (@ARGV && $ARGV[0] eq '--native') {
        require PVE::RESTHandler;
        @PVE::API2::PVEToolkit::ISA = ('PVE::RESTHandler');
    } else {
        $INC{'PVE/JSONSchema.pm'} = __FILE__;
    }
}

package PVE::INotify;
sub nodename { return 'pve1' }

package PVE::RPCEnvironment;
our ($user, $allowed, $checks, $revoke, $change);
sub get { return bless {}, __PACKAGE__ }
sub get_user { return $change && $checks ? 'another@pve' : $user }
sub check {
    my ($self, $actor, $path, $roles) = @_;
    die "incorrect permission check" unless $actor eq $user
        && $path eq '/nodes/pve1' && "@$roles" eq 'Sys.Audit';
    ++$checks;
    return $allowed && !($revoke && $checks > 1);
}

package Fake;
# Replaces the helper command with a stand-in, then runs the real
# capture code, so pipe limits and timeouts are tested for real.
our ($calls, $failure, $capture);
my $skipped = 0;
my %scripts = (
    client => 'exit 3',
    # The helper's exit code for a UPS name with no history.
    unknown => 'exit 4',
    size => 'print "x" x 131073',
    invalid => 'print "{}\n"',
    lines => 'print "{}\n{}\n"',
    timeout => 'sleep 30',
    # Closes its output at once, then keeps running.
    linger => 'close(STDOUT); sleep 30',
);
our $facts;
sub capture {
    my ($cmd) = @_;
    ++$calls;
    if ("@$cmd" =~ m{\A/usr/bin/python3 -IB -m pve_toolkit_ups.ups_shutdown --node pve1 --facts (.*)\z}) {
        $facts = $1;
        die "unsafe argument" if grep { Scalar::Util::tainted($_) } @$cmd;
        no warnings 'once';
        die "short timeout" unless $PVEToolkitUPSHistory::HELPER_TIMEOUT == 4;
        my %found = (schema => 'ups-shutdown-v1', node => 'pve1', result => 'ready',
            checks => [{code => 'ha_none', state => 'ok'}]);
        $found{node} = 'other' if $failure eq 'check-node';
        $found{schema} = 'ups-history-v1' if $failure eq 'check-schema';
        $found{checks} = ['text'] if $failure eq 'check-type';
        $found{checks} = [map { {} } 0 .. 100] if $failure eq 'check-size';
        return JSON::PP::encode_json(\%found) . "\n";
    }
    if ("@$cmd" eq '/usr/bin/python3 -IB -m pve_toolkit_ups.ups_summary --node pve1') {
        my %found = (schema => 'ups-summary-v1', node => 'pve1', service => 'upsmon_running',
            powered_by => [], devices => [{device => 'lab', state => 'busy'}]);
        $found{node} = 'other' if $failure eq 'summary-node';
        $found{devices} = [map { {} } 0 .. 16] if $failure eq 'summary-size';
        return JSON::PP::encode_json(\%found) . "\n";
    }
    die "bad command" unless "@$cmd" =~ m{\A/usr/bin/python3 -IB -m pve_toolkit_ups.ups_api --node pve1(?: --device lab(?: --report (?:outages|month|year))?)?\z};
    no warnings 'once';
    local $PVEToolkitUPSHistory::HELPER_TIMEOUT = 1
        if $failure eq 'timeout' || $failure eq 'linger';
    return $capture->(['/usr/bin/perl', '-e', $scripts{$failure}])
        if exists($scripts{$failure});
    $skipped = {count => 1, negative => -1, large => 16, text => '1x'}->{$failure} // 0;
    my $busy = $skipped =~ /\A[0-9]+\z/ ? $skipped : 0;
    my @states = ({device => 'lab', state => 'ok'},
        map { {device => "x$_", state => 'busy'} } 1 .. $busy);
    @states = () if $failure eq 'nostates';
    $states[0]{state} = 'broken' if $failure eq 'badstate';
    $states[0]{device} = 'other' if $failure eq 'mismatch';
    push @states, $states[0] if $failure eq 'twice';
    if (@ARGV && $ARGV[0] eq '--native') {
        my $script = <<'PY';
import os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from tools.ups_runtime import ups_api
ups_api.socket.gethostname = lambda: "pve1.example"
ups_api.DIRECTORY = Path(sys.argv.pop(1))
raise SystemExit(ups_api.main())
PY
        my ($folder) = $ARGV[1] =~ m{\A(/tmp/ups-route-[a-zA-Z0-9_-]+)\z};
        die "fixture directory required" unless $folder;
        return $capture->(['/usr/bin/python3', '-IB', '-c', $script,
            $folder, @$cmd[4 .. $#$cmd]]);
    }
    my %log = (schema => 'ups-outages-v1', node => 'pve1', device => 'lab',
        outages => [{seconds => 5}]);
    $log{device} = 'other' if $failure eq 'log-device';
    $log{outages} = 'none' if $failure eq 'log-type';
    $log{outages} = [map { {} } 0 .. 500] if $failure eq 'log-size';
    my $period = $cmd->[-1];
    my %points = (month => 720, year => 365);
    my %trend = (schema => 'ups-trend-v1', node => 'pve1', device => 'lab', period => $period,
        metrics => {}, coverage_percent => [(0) x ($points{$period} // 0)]);
    $trend{device} = 'other' if $failure eq 'trend-device';
    $trend{period} = 'other' if $failure eq 'trend-period';
    $trend{metrics} = [] if $failure eq 'trend-type';
    push @{$trend{coverage_percent}}, 0 if $failure eq 'trend-size';
    my $result = $period eq 'outages' ? \%log : $points{$period} ? \%trend : @$cmd == 6
        ? { schema => 'ups-devices-v1', node => 'pve1', devices => ['lab'],
            unavailable => $skipped, states => \@states }
        : { schema => 'ups-history-v1', node => 'pve1', samples => [{source => 'nut:lab'}] };
    my $json = JSON::PP::encode_json($result);
    return $capture->(['/usr/bin/perl', '-e', 'print "$ARGV[0]\n"', $json]);
}

package main;
my $class = 'PVE::API2::PVEToolkit';
my $info;
my $native = @ARGV && $ARGV[0] eq '--native';
unless ($native) {
    no warnings 'once';
    *PVE::JSONSchema::import = sub {
        *PVEToolkitUPSHistory::get_standard_option = sub { return { type => 'string' } };
    };
    *PVE::API2::PVEToolkit::register_method = sub { $info = $_[1] };
}
my $folder = './addons/ups/pve-toolkit-ups/usr/share/pve-toolkit/optional-api';
require "$folder/UPSHistory.pm";
# A stand-in for the module that asks PVE for the guests. Like text from a
# file, its answer counts as unsafe until it has been checked.
$INC{"$folder/UPSShutdownFacts.pm"} = 1;
sub PVEToolkitUPSShutdownFacts::as_json { return '{"nodes":1}' . substr($ENV{PATH}, 0, 0) }
{
    no warnings 'redefine';
    $Fake::capture = \&PVEToolkitUPSHistory::_capture;
    *PVEToolkitUPSHistory::_capture = \&Fake::capture;
}
if ($native) {
    ($class, $info) = $class->find_handler('GET', 'ups', {});
    ok($class && $info, 'native GET registered');
    for my $verb (qw(POST PUT DELETE)) {
        ok(!$class->find_handler($verb, 'ups', {}), "no $verb");
    }
}
is($info->{method}, 'GET', 'only GET');
is($info->{proxyto}, 'node', 'target selected node');
ok($info->{protected}, 'protected handler');
is_deeply($info->{permissions}{check}, ['perm', '/nodes/{node}', ['Sys.Audit']], 'node ACL');
is($info->{parameters}{additionalProperties}, 0, 'no additional parameters');

sub request {
    my ($params) = @_;
    $PVE::RPCEnvironment::checks = 0;
    return $native ? $class->handle($info, $params, 1) : $info->{code}->($params);
}

$Fake::calls = 0;
$Fake::failure = '';
$PVE::RPCEnvironment::user = 'observer@pve!restricted';
$PVE::RPCEnvironment::allowed = 0;
ok(!eval { request({node => 'pve1'}); 1 }, 'permission denied');
$PVE::RPCEnvironment::allowed = 1;
for my $params ({node => 'localhost'}, {node => 'other'}, {node => 'pve1', path => '/tmp'},
                {node => 'pve1', device => '../bad'}, {node => 'pve1', device => 'lab@other'},
                {node => 'pve1', report => 'outages'}, {node => 'pve1', report => 'month'}, {node => 'pve1', report => 'history'},
                {node => 'pve1', device => 'lab', report => 'shutdown'},
                {node => 'pve1', device => 'lab', report => 'summary'},
                {node => 'pve1', device => 'lab', report => 'other'}) {
    ok(!eval { request($params); 1 }, 'invalid scope');
}
is($Fake::calls, 0, 'denied requests never start helper');
is_deeply(request({node => 'pve1'})->{devices}, ['lab'], 'list devices');
unless ($native) {
    $Fake::failure = 'count';
    is(request({node => 'pve1'})->{unavailable}, 1, 'count skipped devices');
    for my $bad (qw(negative large text nostates badstate mismatch twice)) {
        $Fake::failure = $bad;
        ok(!eval { request({node => 'pve1'}); 1 }, "reject $bad skipped count");
    }
    $Fake::failure = '';
}
my $report = request({node => 'pve1', device => 'lab'});
is($report->{samples}[0]{source}, 'nut:lab', 'read scoped history');
is($PVE::RPCEnvironment::checks, 2, 'rechecked before response');
my %cuts = (node => 'pve1', device => 'lab', report => 'outages');
is(request({%cuts})->{schema}, 'ups-outages-v1', 'read power cuts');
is($PVE::RPCEnvironment::checks, 2, 'rechecked before power cuts');
unless ($native) {
    is(request({%cuts, report => 'history'})->{schema}, 'ups-history-v1', 'history by name');
    for my $bad (qw(log-device log-type log-size)) {
        $Fake::failure = $bad;
        ok(!eval { request({%cuts}); 1 }, "reject $bad");
    }
    $Fake::failure = '';
}
for my $period (qw(month year)) {
    my %chart = (node => 'pve1', device => 'lab', report => $period);
    is(request({%chart})->{period}, $period, "read chart values of a $period");
    next if $native;
    for my $bad (qw(trend-device trend-period trend-type trend-size)) {
        $Fake::failure = $bad;
        ok(!eval { request({%chart}); 1 }, "reject $bad");
    }
    $Fake::failure = '';
}
# The shutdown check is about the node and takes no UPS name.
my %check = (node => 'pve1', report => 'shutdown');
is(request({%check})->{result}, 'ready', 'read the shutdown check');
is($PVE::RPCEnvironment::checks, 2, 'rechecked before the shutdown check');
is($Fake::facts, '{"nodes":1}', 'the guests are passed on');
{
    no warnings 'redefine';
    local *PVEToolkitUPSShutdownFacts::as_json = sub { die "no cluster files\n" };
    my $logged = '';
    local $SIG{__WARN__} = sub { $logged .= $_[0] };
    is(request({%check})->{result}, 'ready', 'the check runs without the guests');
    is($Fake::facts, 'null', 'unknown guests are not taken for none');
    is($logged, "UPS shutdown check: no cluster files\n", 'the reason is logged');
}
for my $bad (qw(check-node check-schema check-type check-size)) {
    $Fake::failure = $bad;
    eval { request({%check}); };
    like($@, qr/^UPS shutdown check unavailable/, "reject $bad");
}
$Fake::failure = '';
# So does the summary for the page of the whole cluster.
my %summary = (node => 'pve1', report => 'summary');
is(request({%summary})->{devices}[0]{device}, 'lab', 'read the summary');
is($PVE::RPCEnvironment::checks, 2, 'rechecked before the summary');
for my $bad (qw(summary-node summary-size)) {
    $Fake::failure = $bad;
    eval { request({%summary}); };
    like($@, qr/^UPS summary unavailable/, "reject $bad");
}
$Fake::failure = '';
unless ($native) {
    eval { request({node => 'pve1', report => 'outages'}); };
    is($@->{code}, 400, 'a missing UPS name is 400');
}
if ($native && ($ARGV[2] // '') eq '--serial') {
    my @stale = grep { ($_->{error} // '') eq 'driver_stale' } @{$report->{samples}};
    ok(@stale && !grep({ defined($_->{snapshot}) } @stale), 'no data during serial silence');
    if (($ARGV[3] // '') eq '--reconnect') {
        my @lost = grep { ($_->{error} // '') eq 'driver_disconnected' } @{$report->{samples}};
        ok(@lost && !grep({ defined($_->{snapshot}) } @lost), 'no data after driver exit');
        my @restored = grep { grep { $_ eq 'communication_restored' } @{$_->{events}} }
            @{$report->{samples}};
        ok(@restored >= 2, 'both recoveries retained');
    }
    my $last = $report->{samples}[-1];
    ok(grep({ $_ eq 'communication_restored' } @{$last->{events}}), 'serial recovery event');
    is($last->{snapshot}{input_volts}, 230, 'recovered input voltage');
    is($last->{snapshot}{load_percent}, 35, 'recovered load');
}
$PVE::RPCEnvironment::revoke = 1;
ok(!eval { request({node => 'pve1'}); 1 }, 'late denial');
$PVE::RPCEnvironment::revoke = 0;
$PVE::RPCEnvironment::change = 1;
ok(!eval { request({node => 'pve1'}); 1 }, 'changed identity');
$PVE::RPCEnvironment::change = 0;
for my $failure (qw(size client invalid lines timeout linger)) {
    $Fake::failure = $failure;
    eval { request({node => 'pve1'}); };
    like($@, qr/^UPS history unavailable/, 'generic failure');
}
# An unknown UPS name is "404 Not Found", not a server fault.
unless ($native) {
    $Fake::failure = 'unknown';
    eval { request({node => 'pve1', device => 'lab'}); };
    is(ref($@), 'PVE::Exception', 'unknown device raises an API error');
    is($@->{code}, 404, 'unknown device is 404');
    like($@->{msg}, qr/^No UPS history with this name/, 'unknown device message');
    is($PVE::RPCEnvironment::checks, 2, 'rechecked before the 404');
    $PVE::RPCEnvironment::revoke = 1;
    eval { request({node => 'pve1', device => 'lab'}); };
    like($@, qr/^UPS audit permission required/, 'late denial wins over 404');
    $PVE::RPCEnvironment::revoke = 0;
    # The same exit code without a device is an ordinary failure.
    eval { request({node => 'pve1'}); };
    like($@, qr/^UPS history unavailable/, 'list never answers 404');
    $Fake::failure = '';
}
# The real capture code, called directly with stand-in commands.
my $limit = do { no warnings 'once'; $PVEToolkitUPSHistory::MAX_OUTPUT };
is(length($Fake::capture->(['/usr/bin/perl', '-e', "print 'x' x $limit"])),
    $limit, 'output exactly at the limit');
ok(!eval { $Fake::capture->(['/usr/bin/perl', '-e', "print 'x' x ($limit + 1)"]); 1 },
    'one byte over the limit');
{
    local $PVEToolkitUPSHistory::HELPER_TIMEOUT = 1;
    my $started = time();
    ok(!eval { $Fake::capture->(['/usr/bin/perl', '-e', 'close(STDOUT); sleep 30']); 1 },
        'helper that closes output and keeps running');
    ok(time() - $started <= 3, 'stopped at the deadline');
}
# Fault-injected waits: no real stuck process is needed.
{
    no warnings 'once';
    my $ok_cmd = ['/usr/bin/perl', '-e', 'print "{}\n"'];
    local $Fake::wait_fault = 'eintr';
    local $Fake::interrupted = 0;
    is($Fake::capture->($ok_cmd), "{}\n", 'interrupted wait is retried');

    local $Fake::wait_fault = 'echild';
    local $Fake::no_signals = 1;
    my $big = ['/usr/bin/perl', '-e', 'print "x" x 200000'];
    for my $cmd ($ok_cmd, $big) {
        local @Fake::killed = ();
        ok(!eval { $Fake::capture->($cmd); 1 }, 'lost child fails the request');
        is(scalar(@Fake::killed), 0, 'lost child is never signalled');
        CORE::kill('KILL', $Fake::waited[-1]);
        CORE::waitpid($Fake::waited[-1], 0);
    }
    local $Fake::no_signals = 0;

    local $Fake::wait_fault = 'always-eintr';
    local $PVEToolkitUPSHistory::HELPER_TIMEOUT = 0.5;
    local $PVEToolkitUPSHistory::CLEANUP_WAIT = 0.3;
    my $begin = Time::HiRes::time();
    ok(!eval { $Fake::capture->(['/usr/bin/perl', '-e', 'close(STDOUT); sleep 30']); 1 },
        'endless interruptions fail the request');
    ok(Time::HiRes::time() - $begin < 1.5, 'interruptions cannot extend the wait');
    local $Fake::wait_fault = '';
    CORE::waitpid($Fake::waited[-1], 0);

    local $Fake::wait_fault = 'stuck';
    local @Fake::killed = ();
    my $started = Time::HiRes::time();
    ok(!eval { $Fake::capture->($ok_cmd); 1 }, 'unkillable child fails the request');
    ok(Time::HiRes::time() - $started < 1.5, 'cleanup wait is bounded');
    is(scalar(@Fake::killed), 2, 'group and helper signalled once');
    local $Fake::wait_fault = '';
    CORE::waitpid($Fake::waited[-1], 0);
}
done_testing();
