package PVE::PVEToolkit::Bridge;

# Connect native PVE API methods to a local Toolkit service.
#
# How a request travels:
#   browser or API token -> pveproxy -> pvedaemon (this code, root)
#   -> Unix socket owned by root -> Toolkit service (SR-IOV, Time Sync).
#
# The native API does all the hard parts: it checks the ticket or API token,
# the CSRF token, two-factor login, disabled users and the privileges listed
# in each method. It also forwards the call to the right cluster node
# ("proxyto => 'node'"). The service behind the socket only receives the
# already-checked user id.
#
# A module describes its methods with a small table and calls
# register_routes(); see PVE::API2::PVEToolkit::SRIOV for an example.

use strict;
use warnings;

use IO::Select;
use IO::Socket::UNIX;
use JSON::PP;
use Socket qw(SOCK_STREAM);

use PVE::Exception qw(raise);
use PVE::JSONSchema qw(get_standard_option);
use PVE::RPCEnvironment;

# Seconds to wait for the whole answer from a service.
our $TIMEOUT = 35;
# Largest accepted answer, in bytes.
our $MAX_RESPONSE = 8 * 1024 * 1024;

my $JSON = JSON::PP->new->canonical->utf8;

# Privilege checks for each access level, in the native permission syntax.
my $NODE_READ = ['perm', '/nodes/{node}', ['Sys.Audit', 'Sys.Modify'], any => 1];
my $NODE_WRITE = ['perm', '/nodes/{node}', ['Sys.Modify']];
my %ACCESS = (
    'node-read' => $NODE_READ,
    'node-write' => $NODE_WRITE,
    'vm-audit' => ['and', $NODE_READ, ['perm', '/vms/{vmid}', ['VM.Audit']]],
    'vm-read' => ['and', $NODE_READ,
        ['perm', '/vms/{vmid}', ['VM.Audit', 'VM.Config.HWType'], any => 1]],
    'vm-write' => ['and', $NODE_WRITE,
        ['perm', '/vms/{vmid}', ['VM.Config.HWType']]],
);

# Turn one parameter into the JSON type the service expects.
# Booleans become true/false, integers become numbers and parameters listed
# in "lists" are split on commas or spaces into an array.
sub _typed_value {
    my ($schema, $value, $is_list) = @_;
    return [grep { length } split(/[,;\s]+/, $value)] if $is_list;
    my $type = $schema->{type} // 'string';
    if ($type eq 'boolean') {
        # Form posts send "1"/"0" or "true"/"false"; JSON bodies send booleans.
        my $set = ref($value) ? $value : $value =~ /^(?:1|true|yes|on)$/i;
        return $set ? JSON::PP::true : JSON::PP::false;
    }
    return $value + 0 if $type eq 'integer' || $type eq 'number';
    return "$value";
}

# Replace "{name}" parts of a route with the request values.
sub _expand_route {
    my ($path, $param) = @_;
    my %used;
    (my $route = $path) =~ s/\{([a-z_]+)\}/$used{$1} = 1; $param->{$1}/ge;
    return ($route, \%used);
}

# Encode a value for a URL query string.
sub _escape {
    my ($text) = @_;
    $text =~ s/([^A-Za-z0-9\-._~])/sprintf('%%%02X', ord($1))/ge;
    return $text;
}

# Build the service path and the request body for one API call.
sub build_request {
    my ($spec, $param) = @_;
    # A route may name a different service path when the native path had
    # to be arranged differently (see the SR-IOV backup readiness route).
    my ($route, $used) = _expand_route($spec->{service_path} // $spec->{path}, $param);
    my %lists = map { $_ => 1 } @{$spec->{lists} // []};
    my %args;
    for my $name (sort keys %{$spec->{params} // {}}) {
        next if $used->{$name} || !defined($param->{$name});
        $args{$name} = _typed_value($spec->{params}->{$name},
            $param->{$name}, $lists{$name});
    }
    my $path = "/api/nodes/$param->{node}/v1/$route";
    if ($spec->{method} eq 'GET') {
        my @query = map { _escape($_) . '=' . _escape("$args{$_}") } sort keys %args;
        $path .= '?' . join('&', @query) if @query;
        %args = ();
    }
    return { method => $spec->{method}, path => $path, body => \%args };
}

# Read one newline-terminated answer within the deadline.
sub _read_line {
    my ($socket) = @_;
    my $select = IO::Select->new($socket);
    my $deadline = time() + $TIMEOUT;
    my $buffer = '';
    while ($buffer !~ /\n/) {
        my $left = $deadline - time();
        die "Toolkit service did not answer in time\n"
            if $left <= 0 || !$select->can_read($left);
        my $read = sysread($socket, $buffer, 65536, length($buffer));
        die "Toolkit service read failed: $!\n" if !defined($read);
        die "Toolkit service closed the connection\n" if $read == 0;
        die "Toolkit service answer is too large\n" if length($buffer) > $MAX_RESPONSE;
    }
    return $buffer;
}

# Send one request to the service socket and return its payload.
# A service error becomes a native API error with the same HTTP status.
sub call {
    my ($socket_path, $request) = @_;
    my $socket = IO::Socket::UNIX->new(Type => SOCK_STREAM, Peer => $socket_path)
        or raise("Toolkit service is not running on this node\n", code => 503);
    print {$socket} $JSON->encode($request) . "\n"
        or die "Toolkit service write failed: $!\n";
    my $answer = eval { $JSON->decode(_read_line($socket)) };
    close($socket);
    raise("Invalid answer from Toolkit service: $@", code => 502)
        if $@ || ref($answer) ne 'HASH' || ref($answer->{payload}) ne 'HASH';
    my ($status, $payload) = ($answer->{status} // 500, $answer->{payload});
    if ($status >= 400) {
        my $error = $payload->{error};
        my $message = ref($error) eq 'HASH' ? $error->{message} : $error;
        raise(($message // "Toolkit service error") . "\n", code => $status);
    }
    return $payload;
}

# Native parameter schema for one route: node, path values and form fields.
sub _parameters {
    my ($spec) = @_;
    my %properties = (node => get_standard_option('pve-node'));
    $properties{vmid} = get_standard_option('pve-vmid') if $spec->{path} =~ /\{vmid\}/;
    %properties = (%properties, %{$spec->{params} // {}});
    return { additionalProperties => 0, properties => \%properties };
}

# Register one native API method for one route table entry.
sub _register_route {
    my ($class, $socket_path, $spec) = @_;
    my $access = $ACCESS{$spec->{access}}
        or die "unknown access level '$spec->{access}' for $spec->{name}\n";
    $class->register_method({
        name => $spec->{name},
        path => $spec->{path},
        method => $spec->{method},
        description => $spec->{description},
        protected => 1,
        proxyto => 'node',
        permissions => { check => $access },
        parameters => _parameters($spec),
        returns => { type => 'object', additionalProperties => 1 },
        code => sub {
            my ($param) = @_;
            my $request = build_request($spec, $param);
            $request->{userid} = PVE::RPCEnvironment::get()->get_user();
            return call($socket_path, $request);
        },
    });
}

# Register a directory index that lists the first path parts of the table.
sub _register_index {
    my ($class, $routes, $extra) = @_;
    my %seen;
    my @names = grep { !$seen{$_}++ }
        (map { (split m{/}, $_->{path})[0] } @$routes), @{$extra // []};
    $class->register_method({
        name => 'index',
        path => '',
        method => 'GET',
        description => 'Directory index.',
        permissions => { user => 'all' },
        parameters => { additionalProperties => 0,
            properties => { node => get_standard_option('pve-node') } },
        returns => { type => 'array', items => { type => 'object',
            properties => { name => { type => 'string' } } },
            links => [{ rel => 'child', href => '{name}' }] },
        code => sub { return [map { { name => $_ } } @names]; },
    });
}

# Register the index and every route of a module table on $class.
# $extra lists names of methods that the module registers itself, so that
# they also appear in the directory index.
# The native API matches paths part by part and prefers fixed names over
# "{value}" parts, so the order of the table does not matter.
sub register_routes {
    my ($class, $socket_path, $routes, $extra) = @_;
    _register_index($class, $routes, $extra);
    _register_route($class, $socket_path, $_) for @$routes;
    return;
}

1;
