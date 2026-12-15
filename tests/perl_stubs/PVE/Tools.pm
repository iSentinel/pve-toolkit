package PVE::Tools;

# Test stand-in: running host commands is never allowed in tests.

use strict;
use warnings;
use Exporter 'import';
our @EXPORT_OK = qw(run_command);

sub run_command { die "tests must not run host commands\n"; }

1;
