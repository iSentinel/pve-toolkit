package PVE::JSONSchema;

# Test stand-in: standard options are plain strings.

use strict;
use warnings;
use Exporter 'import';
our @EXPORT_OK = qw(get_standard_option);

sub get_standard_option { return { type => 'string', option => $_[0] }; }

1;
