package PVEToolkitTimeSyncProxy;

use strict;
use warnings;

our $DEFAULT_PORT = 9877;
our $ENV_FILE = '/etc/default/pve-toolkit-timesync';
our $TIMEOUT = 190;

sub _port {
    my $port = $DEFAULT_PORT;
    if (open(my $fh, '<', $ENV_FILE)) {
        while (my $line = <$fh>) {
            if ($line =~ /^\s*PVETK_TIMESYNC_PORT\s*=\s*["']?(\d+)["']?\s*$/) {
                $port = $1 if $1 >= 1 && $1 <= 65535;
            }
        }
        close $fh;
    }
    return $port;
}

sub _target_url {
    my ($uri) = @_;
    my $path = defined($uri) ? $uri->path : '/';
    $path =~ s{^/pve-toolkit-timesync(?=/|$)}{};
    $path = '/' if !defined($path) || $path eq '';
    my $url = 'http://127.0.0.1:' . _port() . $path;
    my $query = defined($uri) ? $uri->query : undef;
    $url .= '?' . $query if defined($query) && $query ne '';
    return $url;
}

sub _headers {
    my ($incoming) = @_;
    my %out = (Accept => 'application/json');
    return \%out if !$incoming;
    for my $name (qw(Cookie CSRFPreventionToken Content-Type X-PVE-Toolkit-Forwarded)) {
        my $value = $incoming->header($name);
        $out{$name} = $value if defined($value) && $value ne '';
    }
    return \%out;
}

sub _json_observation {
    my ($data, $upstream) = @_;
    my $ctype = $upstream->{'content-type'} || '';
    return 0 if $ctype !~ m{^application/json(?:\s*;|\s*$)}i;
    return 0 if exists($upstream->{'content-disposition'}) || exists($upstream->{'x-pve-toolkit-timesync-stream'});
    return defined($data) && length($data) <= 8 * 1024 * 1024;
}

sub handle {
    my ($self, $reqstate, $method, $uri) = @_;
    require AnyEvent::HTTP;
    require HTTP::Response;

    my $request = $reqstate->{request};
    my $headers = _headers($request ? $request->headers : undef);
    my $body = $request ? $request->content : undef;
    my @body_arg = defined($body) && length($body) ? (body => $body) : ();

    $reqstate->{pvetk_timesync_proxy_guard} = AnyEvent::HTTP::http_request(
        $method => _target_url($uri),
        headers => $headers,
        @body_arg,
        timeout => $TIMEOUT,
        recurse => 0,
        keepalive => 0,
        persistent => 0,
        sub {
            my ($data, $upstream) = @_;
            delete $reqstate->{pvetk_timesync_proxy_guard};
            my $status = $upstream->{Status};
            if (!defined($status) || $status =~ /^59\d$/ || !_json_observation($data, $upstream)) {
                _bad_gateway($self, $reqstate);
                return;
            }
            my $response = HTTP::Response->new($status + 0);
            $response->header('Content-Type' => 'application/json');
            $response->header('Cache-Control' => 'no-store');
            $response->content(defined($data) ? $data : '');
            eval { $self->response($reqstate, $response); };
        },
    );
    return;
}

sub _bad_gateway {
    my ($self, $reqstate) = @_;
    require HTTP::Response;
    my $response = HTTP::Response->new(502, 'Bad Gateway');
    $response->header('Content-Type' => 'application/json');
    $response->content('{"error":{"message":"pve-toolkit-timesyncd is not reachable on this node"}}');
    eval { $self->response($reqstate, $response); };
}

1;
