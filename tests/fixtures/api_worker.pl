# Run the web server of Proxmox VE with Toolkit API calls of a fixed length.
#
# Usage: api_worker.pl PVE_LIB PORT WORKERS SECONDS LIMIT LOCK_FILE
#   PVE_LIB  usr/share/perl5 of the unpacked packages libpve-http-server-perl
#            and libpve-common-perl
#   SECONDS  how long each call keeps its worker busy
#   LIMIT    limit in seconds for calls that waited together; 0 switches the
#            protection off to show what happens without it
# tools/api_load_check.py starts and stops this program. It listens on
# 127.0.0.1 only and needs no Proxmox VE node.

use strict;
use warnings;

my ($lib, $port, $workers, $seconds, $limit, $lock_file);

BEGIN {
    ($lib, $port, $workers, $seconds, $limit, $lock_file) = @ARGV;
    unshift @INC, $lib;
    # Only this module of the access control package is needed, as a stand-in.
    $INC{'PVE/RPCEnvironment.pm'} = __FILE__;
}

package ToolkitServer;

use base 'PVE::APIServer::AnyEvent';
use Time::HiRes ();
use PVE::PVEToolkit::Bridge;

# Stand-in for a Toolkit method: like a helper program it blocks the worker.
sub work {
    my $end = Time::HiRes::time() + $seconds;
    while ((my $left = $end - Time::HiRes::time()) > 0) { Time::HiRes::sleep($left); }
    return { ok => 1 };
}

my $code = $limit > 0 ? PVE::PVEToolkit::Bridge::limited(\&work) : \&work;
$PVE::PVEToolkit::Bridge::BATCH_LIMIT = $limit;

sub auth_handler { return { userid => 'root@pam' }; }

# Turn an error into its HTTP status, like PVE::HTTPServer does.
sub rest_handler {
    my $data = eval { $code->({}) };
    my $error = $@;
    return { status => 200, message => 'OK', data => $data, info => {} } if !$error;
    my $status = ref($error) ? $error->{code} : 500;
    return { status => $status, message => 'refused', info => {} };
}

package main;

use IO::Socket::INET;
use PVE::APIServer::Formatter::Standard;

$SIG{PIPE} = 'IGNORE';
my $socket = IO::Socket::INET->new(
    LocalAddr => '127.0.0.1', LocalPort => $port, Listen => 128, ReuseAddr => 1,
) or die "cannot listen: $!\n";
my @children;
for (1 .. $workers) {
    my $pid = fork() // die "fork failed: $!\n";
    if ($pid) { push @children, $pid; next; }
    open(my $lock, '>>', $lock_file) or die "cannot open lock file: $!\n";
    ToolkitServer->new(
        socket => $socket, lockfh => $lock, lockfile => $lock_file,
        trusted_env => 1, keep_alive => 0,
    )->run();
    exit(0);
}
$SIG{TERM} = sub { kill('KILL', @children); exit(0); };
print "ready\n";
close(STDOUT);
sleep(1) while 1;
