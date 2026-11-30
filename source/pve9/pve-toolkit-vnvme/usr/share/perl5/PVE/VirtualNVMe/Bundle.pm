package PVE::VirtualNVMe::Bundle;

use strict;
use warnings;
use Exporter qw(import);
our @EXPORT_OK = qw(collect_bundle bundle_dir latest_bundle bundle_by_name);

# Compatibility refusal only: retained archives must not be read or changed.
sub collect_bundle { die "Virtual NVMe diagnostic archive HOLD\n"; }
sub bundle_dir { die "Virtual NVMe diagnostic archive HOLD\n"; }
sub latest_bundle { die "Virtual NVMe diagnostic archive HOLD\n"; }
sub bundle_by_name { die "Virtual NVMe diagnostic archive HOLD\n"; }

1;
