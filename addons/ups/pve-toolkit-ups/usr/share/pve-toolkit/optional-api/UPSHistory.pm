package PVEToolkitUPSHistory;

use strict;
use warnings;
use JSON::PP qw(decode_json);
use PVE::INotify;
use PVE::JSONSchema qw(get_standard_option);
use PVE::RPCEnvironment;
use PVE::Tools qw(run_command);
use PVE::API2::Storage::Scan ();

# Shared limits. tests/test_ups_limits.py checks that they match the
# Python helper and the browser view, so change them in all places.
my $NAME = '[A-Za-z0-9][A-Za-z0-9_.-]{0,63}';
my $MAX_DEVICES = 16;
my $MAX_SAMPLES = 120;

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

sub _read {
    my ($node, $device) = @_;
    my @cmd = ('/usr/bin/python3', '-IB', '-m', 'pve_toolkit_ups.ups_api',
        '--node', $node);
    push @cmd, ('--device', $device) if defined($device);
    my $out = '';
    my $data = eval {
        local $ENV{PATH} = '/usr/bin:/bin';
        run_command(\@cmd, timeout => 6, errfunc => sub {},
            outfunc => sub {
                die "invalid response\n" if length($out) || length($_[0]) > 131072;
                $out = $_[0];
            });
        decode_json($out);
    };
    my $schema = defined($device) ? 'ups-history-v1' : 'ups-devices-v1';
    die "UPS history unavailable\n" if $@ || ref($data) ne 'HASH'
        || ($data->{node} // '') ne $node || ($data->{schema} // '') ne $schema;
    if (defined($device)) {
        my $rows = $data->{samples};
        die "Invalid UPS history\n" if ref($rows) ne 'ARRAY' || !@$rows
            || @$rows > $MAX_SAMPLES || grep { ref($_) ne 'HASH'
            || ($_->{source} // '') ne "nut:$device" } @$rows;
    } else {
        my $names = $data->{devices};
        # "unavailable" is only a count of skipped devices, never names.
        my $skipped = $data->{unavailable} // '';
        die "Invalid UPS inventory\n" if ref($names) ne 'ARRAY' || @$names > $MAX_DEVICES
            || grep { !defined($_) || ref($_) || !/\A$NAME\z/ } @$names
            or ref($skipped) || $skipped !~ /\A[0-9]{1,2}\z/
            || @$names + $skipped > $MAX_DEVICES;
    }
    return $data;
}

sub _history {
    my ($param) = @_;
    die "Unexpected parameter\n" if grep { $_ ne 'node' && $_ ne 'device' } keys %$param;
    my ($node) = ($param->{node} // '') =~ /\A([A-Za-z0-9][A-Za-z0-9-]{0,62})\z/;
    die "Explicit node required\n" if !$node || $node eq 'localhost';
    my $device;
    if (exists($param->{device})) {
        ($device) = ($param->{device} // '') =~ /\A($NAME)\z/;
        die "Invalid UPS name\n" if !defined($device);
    }
    my $caller = _authorize($node);
    my $result = _read($node, $device);
    _authorize($node, $caller);
    return $result;
}

PVE::API2::Storage::Scan->register_method({
    name => 'pve_toolkit_ups_history', path => 'pve-toolkit-ups',
    method => 'GET', protected => 1, proxyto => 'node',
    description => 'Read local UPS history or list recorded UPS names.',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
    parameters => { additionalProperties => 0, properties => {
        node => get_standard_option('pve-node'),
        device => { type => 'string', optional => 1, maxLength => 64,
            pattern => "^$NAME\$" },
    } },
    returns => { type => 'object', additionalProperties => 1 },
    code => \&_history,
});
1;
