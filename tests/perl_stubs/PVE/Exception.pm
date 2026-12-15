package PVE::Exception;

# Test stand-in: raise() dies with an object that keeps the HTTP code.

use strict;
use warnings;
use Exporter 'import';
our @EXPORT_OK = qw(raise);

sub raise {
    my ($message, %args) = @_;
    die bless { msg => $message, %args }, __PACKAGE__;
}

1;
