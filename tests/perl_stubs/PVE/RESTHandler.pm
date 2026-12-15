package PVE::RESTHandler;

# Test stand-in for the PVE API base class: it only records what modules
# register, so tests can inspect names, paths and permissions.

use strict;
use warnings;

our @REGISTERED;

sub register_method {
    my ($class, $info) = @_;
    push @REGISTERED, { %$info, class => $class };
    return;
}

1;
