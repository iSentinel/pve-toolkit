package PVEToolkitSriovProxy;

use strict;
use warnings;

our $DEFAULT_PORT = 9876;
our $ENV_FILE = '/etc/default/pve-toolkit-sriov';
our $TIMEOUT = 35;

sub _port {
    my $port = $DEFAULT_PORT;
    if (open(my $fh, '<', $ENV_FILE)) {
        while (my $line = <$fh>) {
            if ($line =~ /^\s*PVETK_SRIOV_PORT\s*=\s*["']?(\d+)["']?\s*$/) {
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
    $path =~ s{^/pve-toolkit-sriov(?=/|$)}{};
    $path = '/' if !defined($path) || $path eq '';
    my $url = 'http://127.0.0.1:' . _port() . $path;
    my $query = defined($uri) ? $uri->query : undef;
    $url .= '?' . $query if defined($query) && $query ne '';
    return $url;
}

sub _headers {
    my ($incoming) = @_;
    my %out;
    return \%out if !$incoming;
    for my $name (qw(Accept Cookie CSRFPreventionToken Content-Type X-PVE-Toolkit-Forwarded)) {
        my $value = $incoming->header($name);
        $out{$name} = $value if defined($value) && $value ne '';
    }
    return \%out;
}

sub handle {
    my ($self, $reqstate, $method, $uri) = @_;
    require AnyEvent::HTTP;
    require HTTP::Response;

    my $request = $reqstate->{request};
    my $headers = _headers($request ? $request->headers : undef);
    my $body = $request ? $request->content : undef;
    my @body_arg = defined($body) && length($body) ? (body => $body) : ();

    $reqstate->{sriov_proxy_guard} = AnyEvent::HTTP::http_request(
        $method => _target_url($uri),
        headers => $headers,
        @body_arg,
        timeout => $TIMEOUT,
        recurse => 0,
        keepalive => 0,
        persistent => 0,
        sub {
            my ($data, $upstream) = @_;
            delete $reqstate->{sriov_proxy_guard};
            my $status = $upstream->{Status};
            if (!defined($status) || $status =~ /^59\d$/) {
                _bad_gateway($self, $reqstate);
                return;
            }
            my $response = HTTP::Response->new($status + 0);
            my $type = $upstream->{'content-type'} || '';
            if ($upstream->{'content-disposition'} || $type !~ m{^application/json(?:\s*;|$)}i
                || !defined($data) || length($data) > 8 * 1024 * 1024) {
                _bad_gateway($self, $reqstate);
                return;
            }
            $response->header('Content-Type' => $type);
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
    $response->content('{"error":{"message":"pve-toolkit-sriovd is not reachable on this node"}}');
    eval { $self->response($reqstate, $response); };
}

1;
