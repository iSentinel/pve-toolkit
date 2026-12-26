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

use IO::Handle;
use IO::Select;
use JSON::PP;
use Socket qw(AF_UNIX SOCK_STREAM pack_sockaddr_un);
use Time::HiRes qw(sleep time clock_gettime CLOCK_MONOTONIC);

use PVE::Exception qw(raise);
use PVE::JSONSchema qw(get_standard_option);
use PVE::RPCEnvironment;

# Seconds one whole call may take: connecting, sending and reading the
# answer share this one limit, so a stuck service never holds a pvedaemon
# worker for longer. It must stay below the 30 seconds pveproxy waits for
# pvedaemon (proxy_request in PVE/APIServer/AnyEvent.pm). With a longer
# limit pveproxy gives up first and the user gets a bare HTTP 596 instead
# of the 504 message below (seen on the PVE 9.3.1 lab node).
our $TIMEOUT = 25;
# Pause between two connection attempts while the service queue is full.
my $RETRY_PAUSE = 0.05;
# Error text once the request may already have reached the service. The
# call is never repeated automatically, because a change may be running.
my $NO_ANSWER = "Toolkit service did not answer in time. The action may still "
    . "be running; check its state before trying again.\n";
# Largest accepted answer, in bytes.
our $MAX_RESPONSE = 8 * 1024 * 1024;

# Seconds a pvedaemon worker may spend on Toolkit calls that waited for it
# together. A worker handles one call at a time and cannot look at its other
# connections meanwhile. It closes a connection on which nothing was read for
# 5 seconds (timeout in PVE/APIServer/AnyEvent.pm), and that call, also one of
# PVE itself, is lost with HTTP 596.
our $BATCH_LIMIT = 4.5;
# The browser repeats a call that got this answer (refusedAsBusy in
# ui/core/20-requests.js), so it must only be used when nothing was started.
# No line break at the end: the translation compares the whole text.
my $BUSY = "This node is busy with other Toolkit requests; nothing was started. Try again in a few seconds.";
# Start of the current batch of calls (undef: none) and its longest call.
my ($batch_start, $batch_longest);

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

# Start or join the batch of calls that this worker handles without a pause.
# The first call always runs. A later one is refused when it would probably
# exceed the limit, judged by the longest call so far. The refusal takes no
# time, so the connections behind it are answered before they are closed.
sub _join_batch {
    my $now = clock_gettime(CLOCK_MONOTONIC);
    if (!defined($batch_start)) {
        ($batch_start, $batch_longest) = ($now, 0);
        # Runs as soon as the worker looks at its connections again.
        AnyEvent::postpone(sub { undef $batch_start });
    } elsif ($now - $batch_start + $batch_longest > $BATCH_LIMIT) {
        raise($BUSY, code => 503);
    }
    return $now;
}

# Wrap the code of an API method so that many calls at once cannot make the
# worker lose requests. Command line tools have no event loop and no limit.
sub limited {
    my ($code) = @_;
    return sub {
        my ($param) = @_;
        return $code->($param) if !AnyEvent->can('postpone');
        my $started = _join_batch();
        my $result = eval { $code->($param) };
        my $error = $@;
        my $spent = clock_gettime(CLOCK_MONOTONIC) - $started;
        $batch_longest = $spent if $spent > $batch_longest;
        die $error if $error;
        return $result;
    };
}

# Give an API method the limit if pvedaemon runs it. The API classes of the
# Toolkit call this for every method they register.
sub limit_protected {
    my ($info) = @_;
    $info->{code} = limited($info->{code}) if $info->{protected} && $info->{code};
    return $info;
}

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

# Open a non-blocking connection to the service socket before $deadline.
# A full service queue is retried until the deadline; nothing has been sent
# at this point, so a later retry by the user is always safe.
sub _connect {
    my ($socket_path, $deadline) = @_;
    socket(my $socket, AF_UNIX, SOCK_STREAM, 0)
        or raise("Cannot create a local socket: $!\n", code => 500);
    $socket->blocking(0);
    my $address = pack_sockaddr_un($socket_path);
    while (!connect($socket, $address)) {
        last if $!{EISCONN};
        my $waiting = $!{EAGAIN} || $!{EWOULDBLOCK} || $!{EINPROGRESS} || $!{EALREADY};
        raise("Toolkit service is not running on this node\n", code => 503)
            if !$waiting;
        raise("Toolkit service is busy on this node; nothing was sent\n", code => 503)
            if time() >= $deadline;
        sleep($RETRY_PAUSE);
    }
    return $socket;
}

# Wait until the socket can be written ($how 'can_write') or read
# ('can_read'), or fail with 504 once $deadline has passed. A signal that
# reaches the pvedaemon worker, for example while the daemon reloads, ends
# select() early with EINTR. That is not a timeout, so the wait goes on.
sub _wait_ready {
    my ($select, $how, $deadline) = @_;
    while (1) {
        my $left = $deadline - time();
        raise($NO_ANSWER, code => 504) if $left <= 0;
        local $! = 0;
        return if $select->$how($left);
        raise($NO_ANSWER, code => 504) if !$!{EINTR};
    }
}

# Write the whole request before $deadline.
sub _send {
    my ($socket, $data, $deadline) = @_;
    my $select = IO::Select->new($socket);
    while (length($data)) {
        _wait_ready($select, 'can_write', $deadline);
        my $written = syswrite($socket, $data);
        next if !defined($written) && ($!{EAGAIN} || $!{EWOULDBLOCK});
        raise("Toolkit service write failed: $!\n", code => 502) if !defined($written);
        substr($data, 0, $written, '');
    }
    return;
}

# Read one newline-terminated answer before $deadline.
sub _read_line {
    my ($socket, $deadline) = @_;
    my $select = IO::Select->new($socket);
    my $buffer = '';
    while ($buffer !~ /\n/) {
        _wait_ready($select, 'can_read', $deadline);
        my $read = sysread($socket, $buffer, 65536, length($buffer));
        next if !defined($read) && ($!{EAGAIN} || $!{EWOULDBLOCK});
        raise("Toolkit service read failed: $!\n", code => 502) if !defined($read);
        raise("Toolkit service closed the connection\n", code => 502) if $read == 0;
        raise("Toolkit service answer is too large\n", code => 502)
            if length($buffer) > $MAX_RESPONSE;
    }
    return $buffer;
}

# Send one request to the service socket and return its payload.
# A service error becomes a native API error with the same HTTP status.
sub call {
    my ($socket_path, $request) = @_;
    my $deadline = time() + $TIMEOUT;
    my $socket = _connect($socket_path, $deadline);
    _send($socket, $JSON->encode($request) . "\n", $deadline);
    my $line = _read_line($socket, $deadline);
    close($socket);
    my $answer = eval { $JSON->decode($line) };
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
        code => limited(sub {
            my ($param) = @_;
            my $request = build_request($spec, $param);
            $request->{userid} = PVE::RPCEnvironment::get()->get_user();
            return call($socket_path, $request);
        }),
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
