package PVE::PVEToolkit::NumaMemory;

# Passive, destination-local evidence for a VM preview. There are no user
# supplied filenames, VM identifiers, PCI addresses or allocation requests.
use v5.36;

use PVE::INotify;
use PVE::Tools qw(file_read_firstline);

our $SYSFS = '/sys';

my sub entries($path, $pattern, $limit) {
    opendir(my $dir, $path) or return undef;
    my @names;
    while (defined(my $name = readdir($dir))) {
        next if $name !~ $pattern;
        return undef if @names >= $limit;
        push @names, $name;
    }
    return [sort @names];
}

my sub count($path) {
    my $n = eval { file_read_firstline($path) } // return undef;
    return undef if $n !~ /\A(?:0|[1-9][0-9]{0,9})\z/ || $n > 4294967295;
    return int($n);
}

my sub pages($dir) {
    my $total = count("$dir/nr_hugepages") // return undef;
    my $free = count("$dir/free_hugepages") // return undef;
    return undef if $free > $total;
    return undef if (count("$dir/free_hugepages") // -1) != $free;
    return undef if (count("$dir/nr_hugepages") // -1) != $total;
    return { total => $total, free => $free };
}

# An unplaced VF makes exact totals uncertain on every node. Never report
# the number of devices as a count of assignable functions.
my sub vf_counts($known) {
    my $root = "$SYSFS/bus/pci/devices";
    my $bdf = qr/\A[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]\z/;
    my $names = entries($root, $bdf, 4096) // return undef;
    my %counts;
    for my $name (@$names) {
        my $dir = "$root/$name";
        next if !-l "$dir/physfn";
        my $id = count("$dir/numa_node") // return undef;
        return undef if !$known->{$id} || !-l "$dir/physfn";
        $counts{$id}++;
    }
    my $again = entries($root, $bdf, 4096) // return undef;
    return undef if join(',', @$names) ne join(',', @$again);
    return \%counts;
}

my sub snapshot($root) {
    my $pattern = qr/\Anode(?:0|[1-9][0-9]{0,4})\z/;
    my $names = entries($root, $pattern, 128) // return [];
    my %known = map { int(substr($_, 4)) => 1 } @$names;
    my $vfs = vf_counts(\%known);
    my @nodes;
    for my $id (sort { $a <=> $b } keys %known) {
        my $row = { id => int($id) };
        $row->{vfs} = $vfs->{$id} // 0 if $vfs;
        for my $size (2, 1024) {
            my $kb = $size * 1024;
            my $pair = pages("$root/node$id/hugepages/hugepages-" . $kb . "kB");
            $row->{"pages$size"} = $pair if $pair;
        }
        push @nodes, $row;
    }
    my $again = entries($root, $pattern, 128) // return [];
    return join(',', @$names) eq join(',', @$again) ? \@nodes : [];
}

sub report() {
    my $result = { node => PVE::INotify::nodename(), schema => 1,
        nodes => snapshot("$SYSFS/devices/system/node") };
    my $root = "$SYSFS/kernel/mm/hugepages";
    my $supported = entries($root, qr/\Ahugepages-[0-9]+kB\z/, 32);
    if ($supported && @$supported) {
        my %sizes = map { $_ => 1 } @$supported;
        for my $size (2, 1024) {
            my $kb = $size * 1024;
            $result->{"supports$size"} = $sizes{"hugepages-" . $kb . "kB"} ? 1 : 0;
        }
    }
    return $result;
}

1;
