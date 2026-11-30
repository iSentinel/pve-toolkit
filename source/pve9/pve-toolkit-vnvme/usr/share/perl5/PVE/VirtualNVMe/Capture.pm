package PVE::VirtualNVMe::Capture;

use strict;
use warnings;
use Exporter 'import';
use IO::Select;
use POSIX qw(_exit setpgid WNOHANG);
use Time::HiRes qw(clock_gettime CLOCK_MONOTONIC sleep);
use Errno qw(EINTR);

our @EXPORT_OK = qw(capture_command);
use constant MAX_BYTES => 2 * 1024 * 1024;

sub _child {
    my ($cmd, $out, $err, $out_read, $err_read) = @_;
    close $out_read;
    close $err_read;
    $SIG{$_} = 'DEFAULT' for qw(INT TERM HUP QUIT CHLD PIPE);
    defined(setpgid(0, 0)) or _exit(125);
    open STDIN, '<', '/dev/null' or _exit(125);
    open STDOUT, '>&', $out or _exit(125);
    open STDERR, '>&', $err or _exit(125);
    close $out;
    close $err;
    exec {$cmd->[0]} @$cmd or _exit(127);
}

sub _drain {
    my ($select, $streams, $result, $limit, $wait) = @_;
    for my $fh ($select->can_read($wait)) {
        my $budget = $limit - length($result->{stdout}) - length($result->{stderr});
        my $size = $budget < 65536 ? $budget + 1 : 65536;
        my $count = sysread($fh, my $chunk, $size);
        if (!defined $count) {
            next if $! == EINTR;
            die "capture read failed\n";
        }
        if (!$count) {
            $select->remove($fh);
            next;
        }
        die "capture output limit exceeded\n" if $count > $budget;
        $result->{$streams->{fileno($fh)}} .= $chunk;
    }
}

sub _collect {
    my ($pidref, $out, $err, $limit, $deadline, $cancelled) = @_;
    my $result = {stdout => '', stderr => ''};
    my $select = IO::Select->new($out, $err);
    my %streams = (fileno($out) => 'stdout', fileno($err) => 'stderr');
    while (1) {
        die "capture cancelled\n" if $$cancelled;
        my $left = $deadline - clock_gettime(CLOCK_MONOTONIC);
        die "capture deadline exceeded\n" if $left <= 0;
        my $wait = $left < 0.05 ? $left : 0.05;
        if ($select->count) {
            _drain($select, \%streams, $result, $limit, $wait);
            next;
        }
        my $got = waitpid($$pidref, WNOHANG);
        next if $got < 0 && $! == EINTR;
        if ($got != 0) {
            undef $$pidref; # Never signal a reaped or unowned PID.
            die "capture child identity unavailable\n" if $got < 0;
            $result->{status} = $?;
            die "capture cancelled\n" if $$cancelled;
            return $result;
        }
        sleep($wait);
    }
}

sub _cleanup {
    my ($pid) = @_;
    return 1 if !defined $pid;
    # The direct child has not been reaped. Nested sessions are not covered.
    kill 'KILL', -$pid;
    kill 'KILL', $pid;
    my $until = clock_gettime(CLOCK_MONOTONIC) + 1;
    while (clock_gettime(CLOCK_MONOTONIC) < $until) {
        my $got = waitpid($pid, WNOHANG);
        next if $got < 0 && $! == EINTR;
        return $got == $pid if $got != 0;
        sleep(0.02);
    }
    return 0;
}

sub capture_command {
    my ($cmd, $timeout, $limit) = @_;
    die "invalid capture parameters\n" if ref($cmd) ne 'ARRAY' || !@$cmd
        || !defined($timeout) || $timeout <= 0 || $timeout > 60
        || !defined($limit) || $limit !~ /\A[0-9]+\z/ || !$limit || $limit > MAX_BYTES;
    my $deadline = clock_gettime(CLOCK_MONOTONIC) + $timeout;
    my $cancelled = 0;
    local $SIG{INT} = local $SIG{TERM} = local $SIG{HUP} = local $SIG{QUIT} = sub { $cancelled = 1 };
    local $SIG{CHLD} = 'DEFAULT';
    pipe(my $out_read, my $out) or die "capture pipe failed\n";
    pipe(my $err_read, my $err) or die "capture pipe failed\n";
    die "capture cancelled\n" if $cancelled;
    my $pid = fork();
    die "capture fork failed\n" if !defined $pid;
    _child($cmd, $out, $err, $out_read, $err_read) if !$pid;
    close $out;
    close $err;
    # Establish the group in both processes to close the pre-exec race.
    setpgid($pid, $pid);
    my $result = eval { _collect(\$pid, $out_read, $err_read, $limit, $deadline, \$cancelled) };
    my $error = $@;
    $error ||= "capture cancelled\n" if $cancelled;
    close $out_read;
    close $err_read;
    if ($error) {
        my $clean = _cleanup($pid);
        die $error . ($clean ? '' : "capture direct-child cleanup unverified\n");
    }
    return $result;
}

1;
