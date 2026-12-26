package PVE::VirtualNVMe::Helper;

# Runs the Virtual NVMe helper and native PVE commands. An uncertain result
# of a change is never repeated or rolled back.

use strict;
use warnings;

use Exporter qw(import);
use JSON::PP qw(decode_json);
use PVE::VirtualNVMe::Capture qw(capture_command);
use PVE::VirtualNVMe::Log qw(log_event);

our @EXPORT_OK = qw(
    _capture_or_die
    _helper_version
    _run_helper
    _run_logged
    _unknown_mutation
    _verify_vm
);

our $HELPER = '/usr/bin/pve-toolkit-vnvme';
# Other modules use the next two by their full name. An imported name would
# not work: "local" would then change only the copy of that module.
# What the running task works on, for the log.
our $LOG_CONTEXT = {};
# The change that runs under a durable record, if there is one.
our $BUSY_CONTEXT;

sub _failed_helper_checks {
    my ($decoded) = @_;
    return [] if ref($decoded) ne 'HASH' || ref($decoded->{data}) ne 'ARRAY';
    my @failed;
    for my $item (@{$decoded->{data}}) {
        next if ref($item) ne 'HASH' || ($item->{status} // '') ne 'error';
        push @failed, {
            id => ($item->{id} // 'check'),
            message => ($item->{message} // 'failed'),
        };
    }
    return \@failed;
}

sub _helper_error_message {
    my ($decoded, $err, $failure) = @_;
    my $message = ref($decoded) eq 'HASH' ? ($decoded->{message} // '') : '';
    my $failed = _failed_helper_checks($decoded);
    if (@$failed) {
        my $summary = join('; ', map { "$_->{id}: $_->{message}" } @$failed);
        $message = $message ? "$message; $summary" : $summary;
    }
    $message ||= $err || $failure || 'Virtual NVMe helper failed';
    $message =~ s/[\r\n]+/ /g;
    return ($message, $failed);
}

sub _unknown_mutation {
    my ($reason) = @_;
    $BUSY_CONTEXT->{native_unknown} = 1 if $BUSY_CONTEXT;
    die "Virtual NVMe mutation outcome unknown; do not replay or roll back: $reason\n";
}

sub _capture_or_die {
    my ($cmd, $timeout, $limit, $readonly) = @_;
    my $result = eval { capture_command($cmd, $timeout, $limit) };
    if (my $error = $@) {
        _unknown_mutation($error) if !$readonly;
        die "Virtual NVMe read-only capture failed: $error";
    }
    return $result;
}

sub _run_helper {
    my (@args) = @_;
    my $readonly = @args == 3 && ($args[0] // '') =~ /\A(?:preflight|layout|verify|candidates|repair)\z/
        && $args[1] eq '--vmid' && $args[2] =~ /\A[0-9]+\z/;
    my $result = _capture_or_die([$HELPER, @args], 60, 2 * 1024 * 1024, $readonly);
    my $decoded = eval { decode_json($result->{stdout}) };
    if ($result->{status} || ref($decoded) ne 'HASH'
        || ($decoded->{operation_outcome} // '') eq 'unknown') {
        my ($message, $failed) = _helper_error_message(
            $decoded, $result->{stderr}, 'helper failed or returned invalid JSON');
        log_event('ERROR', 'helper.error', %$LOG_CONTEXT,
            failed_checks => $failed, error => substr($message, 0, 4096));
        _unknown_mutation(substr($message, 0, 4096)) if !$readonly;
        die substr($message, 0, 4096) . "\n";
    }
    _unknown_mutation('helper returned non-success status')
        if !$readonly && ($decoded->{status} // '') ne 'ok';
    return $decoded;
}

sub _helper_version {
    my $result = eval { capture_command([$HELPER, '--version'], 5, 4096) };
    return 'unknown' if !$result || $result->{status};
    my $out = $result->{stdout};
    $out =~ s/[\r\n]+$//;
    return $out =~ /\A[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?\z/ ? $out : 'unknown';
}

# Dies if the Virtual NVMe disks of the VM are not complete.
sub _verify_vm {
    my ($vmid) = @_;
    return _run_helper('verify', '--vmid', "$vmid");
}

sub _run_logged {
    my ($cmd) = @_;
    my $command = join(' ', @$cmd);
    log_event('INFO', 'command.start', %$LOG_CONTEXT, command => $command);
    # Treat native and remote commands as mutations unless separately proven.
    my $result = _capture_or_die($cmd, 60, 2 * 1024 * 1024, 0);
    my ($out, $err) = @{$result}{qw(stdout stderr)};
    print $out;
    print STDERR $err;
    if ($result->{status}) {
        log_event('ERROR', 'command.error', %$LOG_CONTEXT, command => $command,
            error => 'nonzero child status', message => substr($err, 0, 4096));
        _unknown_mutation('native command returned nonzero status');
    }
    if ($err ne '') {
        log_event('WARN', 'command.stderr', %$LOG_CONTEXT, command => $command,
            message => substr($err, 0, 4096));
    }
    log_event('INFO', 'command.ok', %$LOG_CONTEXT, command => $command);
    return ($out, $err);
}

1;
