package PVE::VirtualNVMe::Log;

use strict;
use warnings;
use Exporter qw(import);
use JSON::PP qw(encode_json);
use Sys::Syslog ();

our @EXPORT_OK = qw(log_event);
my %levels = (INFO => 'info', WARN => 'warning', ERROR => 'err');
my %events = map { $_ => 1 } qw(
    helper.status-error helper.error helper.invalid-json mutation.blocked-running
    operation.start operation.error operation.ok move.skip-orphan cleanup.preserved
    cleanup.error command.start command.error command.stderr command.ok
    verify.ignored-errors activation.start activation.error activation.finish
    activation.pre-start.start activation.pre-start.error activation.pre-start.finish
);
my %statuses = map { $_ => 1 } qw(ok error blocked);

# Emit only fixed event metadata. Native task logs retain their own authority.
sub _event_record {
    my ($level, $event, $fields) = @_;
    $level = 'INFO' if !defined($level) || ref($level) || !$levels{$level};
    $event = 'unknown' if !defined($event) || ref($event) || !$events{$event};
    my $entry = {schema => 'pve-toolkit/vnvme-event/1', level => $level,
        event => $event, component => ($event =~ /^activation\./ ? 'activation' : 'pve-api')};
    my $status = $fields->{status};
    $entry->{status} = $status if defined($status) && !ref($status) && $statuses{$status};
    my $duration = $fields->{duration_ms};
    $entry->{duration_ms} = 0 + $duration if defined($duration) && !ref($duration)
        && $duration =~ /\A[0-9]{1,8}\z/ && $duration <= 86400000;
    return $entry;
}

sub log_event {
    my ($level, $event, %fields) = @_;
    my $entry = _event_record($level, $event, \%fields);
    # Do not change global PVE syslog identity or facility. No file fallback.
    eval { Sys::Syslog::syslog($levels{$entry->{level}}, '%s', encode_json($entry)); };
    return;
}

1;
