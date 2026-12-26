package PVE::VirtualNVMe::Move;

# Moves the disks of a stopped VM to another storage or node, and rolls back
# a move that fails.

use strict;
use warnings;

use Exporter qw(import);
use PVE::Cluster;
use PVE::QemuConfig;
use PVE::QemuServer;
use PVE::QemuServer::Drive;
use PVE::SSHInfo;
use PVE::Storage;
use PVE::VirtualNVMe::Log qw(log_event);
use PVE::VirtualNVMe::Activation;
use PVE::VirtualNVMe::Helper qw(
    _unknown_mutation
    _capture_or_die
    _run_helper
    _verify_vm
    _run_logged
);
use PVE::VirtualNVMe::Access qw(
    _unused_value_volid
    _volume_storage
);

our @EXPORT_OK = qw(
    _assert_offline_migration_safe
    _devices_for_move
    _finish_all_disk_moves
    _native_migrate_vm
    _remote_plugin_preflight
    _remote_relink
    _rollback_all_disk_moves
    _stage_one_standard_disk_move
    _stage_one_virtual_nvme_move
    _standard_disks_for_move
);

# Nodes with the same number can migrate Virtual NVMe disks to each other.
# Keep it equal to PROTOCOL in the Python engine, which explains when to raise it.
our $PROTOCOL = 1;

sub _layout_devices {
    my ($vmid) = @_;
    my $layout = _run_helper('layout', '--vmid', $vmid);
    my $devices = $layout->{data}->{devices} // [];
    die "Virtual NVMe layout returned invalid device list\n" if ref($devices) ne 'ARRAY';
    return $devices;
}

sub _devices_for_move {
    my ($vmid, $index, $skip_unlinked, $allow_empty) = @_;
    my $devices = _layout_devices($vmid);
    my @selected = defined($index)
        ? grep { defined($_->{index}) && $_->{index} == $index } @$devices
        : @$devices;
    return [] if !@selected && $allow_empty;
    die "No Virtual NVMe devices selected on VM $vmid\n" if !@selected;

    my @linked;
    for my $device (@selected) {
        if (!$device->{slot} || !$device->{volid}) {
            if ($skip_unlinked && !defined($index)) {
                my $message = "skipping orphan nvme$device->{index}: not linked to an unusedN volume";
                log_event('WARN', 'move.skip-orphan', %$PVE::VirtualNVMe::Helper::LOG_CONTEXT, message => $message);
                warn "$message\n";
                next;
            }
            die "nvme$device->{index} is not linked to an unusedN volume; "
                . "remove/recover the orphan before this operation\n";
        }
        push @linked, $device;
    }
    return [] if !@linked && $allow_empty;
    die "No linked Virtual NVMe backing volumes are available on VM $vmid\n" if !@linked;
    return \@linked;
}

sub _unused_map_from_conf {
    my ($conf) = @_;
    my %map;
    for my $slot (keys %$conf) {
        next if $slot !~ /^unused[0-9]+$/;
        my $volid = _unused_value_volid($slot, $conf->{$slot});
        $map{$volid} = $slot if $volid;
    }
    return \%map;
}

sub _unused_map {
    my ($vmid) = @_;
    return _unused_map_from_conf(PVE::QemuConfig->load_config($vmid));
}

sub _ensure_unused_registration {
    my ($vmid, $volid) = @_;
    my $slot;

    PVE::QemuConfig->lock_config($vmid, sub {
        my $conf = PVE::QemuConfig->load_config($vmid);
        my $map = _unused_map_from_conf($conf);
        $slot = $map->{$volid};
        return if $slot;

        $slot = PVE::QemuConfig->add_unused_volume($conf, $volid);
        die "Unable to register moved volume '$volid' as unusedN\n" if !$slot;
        PVE::QemuConfig->write_config($vmid, $conf);
        print "registered moved volume '$volid' as '$slot'\n";
    });

    return $slot;
}

sub _cleanup_preserved_source {
    my ($vmid, $source) = @_;
    my $map = _unused_map($vmid);
    my $slot = $map->{$source};
    if (!$slot) {
        my $message = "source volume '$source' was not found as unusedN after move; preserving it for manual review";
        log_event('WARN', 'cleanup.preserved', %$PVE::VirtualNVMe::Helper::LOG_CONTEXT, message => $message, volid => $source);
        warn "$message\n";
        return { status => 'preserved', volid => $source, reason => 'not registered as unusedN' };
    }

    eval { _run_logged(['qm', 'set', "$vmid", '--delete', $slot]); };
    if (my $err = $@) {
        die $err if $PVE::VirtualNVMe::Helper::BUSY_CONTEXT && $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown};
        log_event(
            'WARN', 'cleanup.error', %$PVE::VirtualNVMe::Helper::LOG_CONTEXT, volid => $source, error => "$err",
        );
        warn "cleanup of preserved source '$source' failed: $err";
        return { status => 'preserved', volid => $source, slot => $slot, reason => "$err" };
    }

    return { status => 'deleted', volid => $source, slot => $slot };
}

sub _new_move_volume {
    my ($target, $before, $after, $output) = @_;
    my @created = sort grep {
        index($_, "$target:") == 0 && !exists($before->{$_})
    } keys %$after;
    return $created[-1] if @created;
    my @matches = ($output =~ /(\Q$target\E:[^\s',]+)/g);
    return $matches[-1] if @matches;
    die "Could not determine target volume after native PVE disk move\n";
}

sub _prove_clean_rollback {
    my ($vmid)=@_;
    return 0 if !$PVE::VirtualNVMe::Helper::BUSY_CONTEXT || $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown} || ref($PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{baseline}) ne 'HASH';
    my $ok=eval {
        my $current=PVE::QemuConfig->load_config($vmid);my $before=$PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{baseline};
        die "VM state changed\n" if PVE::QemuServer::check_running($vmid) || ($current->{args}//'') ne ($before->{args}//'');
        for my $key (keys %$before) {
            next if $key !~ /\A(?:scsi|virtio|sata|ide)[0-9]+\z/ && $key !~ /\A(?:efidisk0|tpmstate0)\z/;
            die "Original disk config changed\n" if ($current->{$key}//'') ne $before->{$key};
        }
        _verify_vm($vmid);
        1;
    };
    return $ok ? 1 : 0;
}

sub _stage_one_virtual_nvme_move {
    my ($vmid, $device, $target) = @_;
    my $source = $device->{volid};
    return {
        index => 0 + $device->{index},
        slot => $device->{slot},
        old_slot => $device->{slot},
        old_volid => $source,
        new_slot => $device->{slot},
        new_volid => $source,
        source_slot => $device->{slot},
        skipped => 1,
        reason => 'already on target storage',
    } if _volume_storage($source) eq $target;

    my $before = _unused_map($vmid);
    print "Moving nvme$device->{index} backing volume $source -> $target\n";

    # Native PVE performs the storage copy. Do not ask it to delete the source:
    # the source is our rollback point until every selected NVMe has been moved,
    # activated, remapped and verified as one consistent VM configuration.
    local $ENV{PVE_TOOLKIT_VNVME_OFFLINE_DISK_MOVE} = join(':', $vmid, $device->{slot}, $target);
    $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown}=1 if $PVE::VirtualNVMe::Helper::BUSY_CONTEXT;
    my ($output) = _run_logged([
        'qm', 'disk', 'move', "$vmid", $device->{slot},
        '--storage', $target,
    ]);
    $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown}=0 if $PVE::VirtualNVMe::Helper::BUSY_CONTEXT;
    my $after = _unused_map($vmid);
    my $new_volid = _new_move_volume($target, $before, $after, $output);
    my $new_slot = $after->{$new_volid} // _ensure_unused_registration($vmid, $new_volid);

    # PVE normally registers the preserved source as another unusedN entry. If a
    # storage/plugin combination did not, register it ourselves before continuing
    # so rollback always has an explicit PVE volume reference.
    $after = _unused_map($vmid);
    my $source_slot = $after->{$source} // _ensure_unused_registration($vmid, $source);

    return {
        index => 0 + $device->{index},
        slot => $new_slot,
        old_slot => $device->{slot},
        old_volid => $source,
        new_slot => $new_slot,
        new_volid => $new_volid,
        source_slot => $source_slot,
        skipped => 0,
    };
}

sub _standard_disks_for_move {
    my ($vmid) = @_;
    my $conf = PVE::QemuConfig->load_config($vmid);
    my @disks;

    for my $disk (PVE::QemuServer::Drive::valid_drive_names()) {
        next if !defined($conf->{$disk});
        my $drive = PVE::QemuServer::Drive::parse_drive($disk, $conf->{$disk});
        next if !$drive || !$drive->{file};
        next if PVE::QemuServer::Drive::drive_is_cdrom($drive);
        my ($storage) = PVE::Storage::parse_volume_id($drive->{file}, 1);
        next if !$storage;
        push @disks, {
            disk => $disk,
            volid => $drive->{file},
            storage => $storage,
            config => $conf->{$disk},
        };
    }
    return \@disks;
}

sub _configured_disk_volid {
    my ($conf, $disk) = @_;
    my $value = $conf->{$disk} // die "VM config no longer contains standard disk '$disk'\n";
    my $drive = PVE::QemuServer::Drive::parse_drive($disk, $value);
    die "Unable to parse standard disk '$disk' after move\n" if !$drive || !$drive->{file};
    return $drive->{file};
}

sub _fresh_vm_config {
    my ($vmid) = @_;
    PVE::Cluster::cfs_update(1);
    return PVE::QemuConfig->load_config($vmid);
}

sub _target_from_move_output {
    my ($target, $output) = @_;
    my @matches = ($output =~ /allocated target volume '([^']+)'/g);
    for my $volid (reverse @matches) {
        return $volid if _volume_storage($volid) eq $target;
    }
    return undef;
}

sub _wait_standard_disk_target {
    my ($vmid, $disk, $target, $expected) = @_;
    my $last = '';
    for (1 .. 50) {
        my $conf = _fresh_vm_config($vmid);
        my $volid = _configured_disk_volid($conf, $disk);
        $last = $volid;
        if (_volume_storage($volid) eq $target) {
            return ($conf, $volid)
                if !$expected || $volid eq $expected;
        }
        select(undef, undef, undef, 0.10);
    }
    my $want = $expected ? " expected '$expected'," : '';
    die "Standard disk '$disk' did not converge to storage '$target';$want last config volume '$last'\n";
}

sub _stage_one_standard_disk_move {
    my ($vmid, $device, $target) = @_;
    my $source = $device->{volid};
    return {
        disk => $device->{disk},
        old_volid => $source,
        new_volid => $source,
        old_config => $device->{config},
        source_slot => '',
        skipped => 1,
        reason => 'already on target storage',
    } if _volume_storage($source) eq $target;

    print "Moving standard disk $device->{disk} $source -> $target\n";
    local $ENV{PVE_TOOLKIT_VNVME_OFFLINE_DISK_MOVE} = join(':', $vmid, $device->{disk}, $target);
    $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown}=1 if $PVE::VirtualNVMe::Helper::BUSY_CONTEXT;
    my ($output) = _run_logged([
        'qm', 'disk', 'move', "$vmid", $device->{disk},
        '--storage', $target,
    ]);
    $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown}=0 if $PVE::VirtualNVMe::Helper::BUSY_CONTEXT;

    # qm runs in a child process and writes the VM config through pmxcfs. The
    # long-lived pvedaemon worker can still have the previous CFS generation
    # cached when the command exits. Refresh and wait briefly for the attached
    # drive mapping to converge before judging the native move result.
    my $expected = _target_from_move_output($target, $output);
    my ($conf, $new_volid) = _wait_standard_disk_target(
        $vmid, $device->{disk}, $target, $expected,
    );

    my $after = _unused_map_from_conf($conf);
    my $source_slot = $after->{$source} // _ensure_unused_registration($vmid, $source);
    return {
        disk => $device->{disk},
        old_volid => $source,
        new_volid => $new_volid,
        old_config => $device->{config},
        source_slot => $source_slot,
        skipped => 0,
    };
}

sub _verify_standard_moves_or_die {
    my ($vmid, $results, $context) = @_;
    my @moved = grep { !$_->{skipped} } @$results;
    return { status => 'ok', checked => 0 } if !@moved;

    my $conf = PVE::QemuConfig->load_config($vmid);
    my $storecfg = PVE::Storage::config();
    my @checked;
    for my $item (@moved) {
        my $volid = _configured_disk_volid($conf, $item->{disk});
        die "Standard disk '$item->{disk}' verification failed $context: expected '$item->{new_volid}', got '$volid'\n"
            if $volid ne $item->{new_volid};
        PVE::Storage::volume_size_info($storecfg, $volid, 10);
        my $path = PVE::Storage::path($storecfg, $volid);
        push @checked, { disk => $item->{disk}, volid => $volid, path => $path };
    }
    return { status => 'ok', checked => scalar(@checked), disks => \@checked };
}

sub _rollback_standard_moves {
    my ($vmid, $results) = @_;
    my @moved = grep { !$_->{skipped} } @$results;
    return { status => 'not-needed' } if !@moved;

    my $error = '';
    eval {
        PVE::QemuConfig->lock_config($vmid, sub {
            die "Refusing rollback on a running VM $vmid\n" if PVE::QemuServer::check_running($vmid);
            my $conf = PVE::QemuConfig->load_config($vmid);
            for my $item (@moved) {
                my $map = _unused_map_from_conf($conf);
                my $source_slot = $map->{$item->{old_volid}};
                delete $conf->{$source_slot} if $source_slot;
                $conf->{$item->{disk}} = $item->{old_config};
                $map = _unused_map_from_conf($conf);
                PVE::QemuConfig->add_unused_volume($conf, $item->{new_volid})
                    if !$map->{$item->{new_volid}};
            }
            PVE::QemuConfig->write_config($vmid, $conf);
        });
        my @sources = map { $_->{old_volid} } @moved;
        PVE::VirtualNVMe::Activation::activate_volids(\@sources);
        my $conf = PVE::QemuConfig->load_config($vmid);
        for my $item (@moved) {
            my $volid = _configured_disk_volid($conf, $item->{disk});
            die "rollback of '$item->{disk}' restored '$volid' instead of '$item->{old_volid}'\n"
                if $volid ne $item->{old_volid};
        }
    };
    $error = $@ if $@;
    return { status => $error ? 'error' : 'ok', error => "$error" };
}

sub _batch_remap_args {
    my ($vmid, $results, $which) = @_;
    my @args = ('remap', '--vmid', "$vmid");
    for my $item (@$results) {
        next if $item->{skipped};
        my $slot = $which eq 'source' ? $item->{source_slot} : $item->{new_slot};
        push @args, '--map', "$item->{index}=$slot";
    }
    return \@args;
}

sub _verify_or_die {
    my ($vmid, $context) = @_;
    my $verify = _run_helper('verify', '--vmid', "$vmid");
    die "Virtual NVMe verification failed $context: " . ($verify->{message} // 'unknown error') . "\n"
        if ($verify->{status} // '') eq 'error';
    return $verify;
}

sub _verify_moved_or_die {
    my ($vmid, $context, $results) = @_;
    my $verify = _run_helper('verify', '--vmid', "$vmid");
    my %moved = map { (0 + $_->{index}) => 1 } grep { !$_->{skipped} } @$results;
    my @blocking;
    for my $check (@{$verify->{data} // []}) {
        next if ($check->{status} // '') ne 'error';
        my $id = $check->{id} // '';
        if ($id =~ /^nvme([0-9]+)-/ && $moved{0 + $1}) {
            push @blocking, $check;
            next;
        }
        push @blocking, $check if $id =~ /^(?:controller-id|drive-id|eui64)$/;
    }
    if (@blocking) {
        my $details = join('; ', map { ($_->{id} // 'check') . ': ' . ($_->{message} // '') } @blocking);
        die "Virtual NVMe verification failed $context: $details\n";
    }
    my @ignored = grep {
        ($_->{status} // '') eq 'error' &&
        (($_->{id} // '') =~ /^nvme([0-9]+)-/) && !$moved{0 + $1}
    } @{$verify->{data} // []};
    if (@ignored) {
        my $message = "ignoring " . scalar(@ignored)
            . " pre-existing unrelated Virtual NVMe error(s) during move verify";
        log_event('WARN', 'verify.ignored-errors', %$PVE::VirtualNVMe::Helper::LOG_CONTEXT, message => $message);
        warn "$message\n";
    }
    return $verify;
}

sub _rollback_staged_move {
    my ($vmid, $results) = @_;
    my @moved = grep { !$_->{skipped} } @$results;
    return { status => 'not-needed' } if !@moved;

    my @sources = map { $_->{old_volid} } @moved;
    my $activation = eval { PVE::VirtualNVMe::Activation::activate_volids(\@sources) };
    my $activation_error = $@;

    my $remap;
    my $remap_error = '';
    eval {
        $remap = _run_helper(@{_batch_remap_args($vmid, \@moved, 'source')});
    };
    $remap_error = $@ if $@;

    my $verify;
    my $verify_error = '';
    if (!$remap_error) {
        eval {
            PVE::VirtualNVMe::Activation::activate_vm($vmid);
            $verify = _verify_moved_or_die($vmid, 'after rollback to source volumes', \@moved);
        };
        $verify_error = $@ if $@;
    }

    my $ok = !$activation_error && !$remap_error && !$verify_error
        && (($verify->{status} // '') ne 'error');
    return {
        status => $ok ? 'ok' : 'error',
        activation => $activation,
        activation_error => "$activation_error",
        remap => $remap,
        remap_error => "$remap_error",
        verify => $verify,
        verify_error => "$verify_error",
    };
}

sub _rollback_all_disk_moves {
    my ($vmid, $nvme_results, $standard_results) = @_;
    _unknown_mutation('rollback refused') if $PVE::VirtualNVMe::Helper::BUSY_CONTEXT && $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown};
    my $standard = _rollback_standard_moves($vmid, $standard_results);
    my $nvme = _rollback_staged_move($vmid, $nvme_results);
    my $ok = ($standard->{status} // '') ne 'error' && ($nvme->{status} // '') ne 'error';
    $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{rollback_proved}=1 if $ok && _prove_clean_rollback($vmid);
    return { status => $ok ? 'ok' : 'error', standard => $standard, nvme => $nvme };
}

sub _finish_all_disk_moves {
    my ($vmid, $nvme_results, $standard_results) = @_;
    my @moved_nvme = grep { !$_->{skipped} } @$nvme_results;
    my @moved_standard = grep { !$_->{skipped} } @$standard_results;
    my @targets = (
        (map { $_->{new_volid} } @moved_nvme),
        (map { $_->{new_volid} } @moved_standard),
    );
    return {
        moved => 0,
        moved_nvme => 0,
        moved_standard => 0,
        devices => $nvme_results,
        standard_disks => $standard_results,
    } if !@targets;

    my $activation = PVE::VirtualNVMe::Activation::activate_volids(\@targets);
    my ($remap, $nvme_verify, $standard_verify);
    my $final_error = '';
    eval {
        if (@moved_nvme) {
            $remap = _run_helper(@{_batch_remap_args($vmid, \@moved_nvme, 'target')});
            PVE::VirtualNVMe::Activation::activate_vm($vmid);
            $nvme_verify = _verify_moved_or_die(
                $vmid, 'after whole-VM storage move', \@moved_nvme,
            );
        }
        $standard_verify = _verify_standard_moves_or_die(
            $vmid, \@moved_standard, 'after whole-VM storage move',
        );
    };
    $final_error = $@ if $@;

    if ($final_error) {
        my $rollback = _rollback_all_disk_moves(
            $vmid, \@moved_nvme, \@moved_standard,
        );
        my $rollback_state = $rollback->{status} // 'error';
        die "Whole-VM storage move could not be committed: $final_error"
            . "Rollback to preserved source volumes: $rollback_state\n";
    }

    for my $item (@moved_nvme, @moved_standard) {
        $item->{source_cleanup} = _cleanup_preserved_source($vmid, $item->{old_volid});
        $item->{activation} = $activation;
    }
    for my $item (@moved_nvme) {
        $item->{remap} = $remap;
        $item->{verify} = $nvme_verify;
    }
    for my $item (@moved_standard) {
        $item->{verify} = $standard_verify;
    }

    return {
        moved => scalar(@moved_nvme) + scalar(@moved_standard),
        moved_nvme => scalar(@moved_nvme),
        moved_standard => scalar(@moved_standard),
        activation => $activation,
        remap => $remap,
        verify => $nvme_verify,
        standard_verify => $standard_verify,
        devices => $nvme_results,
        standard_disks => $standard_results,
    };
}

sub _finish_staged_moves {
    my ($vmid, $results) = @_;
    return _finish_all_disk_moves($vmid, $results, []);
}

sub _remote_command {
    my ($target, @command) = @_;
    my $sshinfo = PVE::SSHInfo::get_ssh_info($target);
    my $ssh = PVE::SSHInfo::ssh_info_to_command($sshinfo);
    return [@$ssh, '--', @command];
}

sub _remote_run {
    my ($target, @command) = @_;
    return _run_logged(_remote_command($target, @command));
}

sub _assert_offline_migration_safe {
    my ($vmid, $target) = @_;
    PVE::Cluster::check_cfs_quorum();
    PVE::Cluster::check_node_exists($target);
    eval { require PVE::HA::Config; };
    if (!$@ && PVE::HA::Config::vm_is_ha_managed($vmid)) {
        die "Virtual NVMe offline migration currently refuses HA-managed VM $vmid; "
            . "disable HA for this VM before migration\n";
    }
}

sub _remote_plugin_preflight {
    my ($target) = @_;
    # This only reads, so a failure must not mark the operation as uncertain.
    my $command = _remote_command($target, $PVE::VirtualNVMe::Helper::HELPER, '--protocol');
    my $result = _capture_or_die($command, 30, 4096, 1);
    my ($protocol) = $result->{stdout} =~ /\A([0-9]{1,4})\s*\z/;
    die "Node '$target' did not report its Virtual NVMe protocol. "
        . "Install or update pve-toolkit-vnvme there.\n"
        if $result->{status} || !defined($protocol);
    die "Node '$target' uses Virtual NVMe protocol $protocol, this node uses $PROTOCOL. "
        . "Install the same version of pve-toolkit-vnvme on both nodes.\n"
        if $protocol != $PROTOCOL;
    return $protocol;
}

sub _native_migrate_vm {
    my ($vmid, $target_node, $target_storage) = @_;
    my @cmd = ('qm', 'migrate', "$vmid", $target_node, '--with-local-disks', '1');
    push @cmd, '--targetstorage', $target_storage if $target_storage;
    local $ENV{PVE_TOOLKIT_VNVME_OFFLINE_MIGRATION} = "$vmid";
    $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown}=1 if $PVE::VirtualNVMe::Helper::BUSY_CONTEXT;
    _run_logged(\@cmd);
    $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown}=0 if $PVE::VirtualNVMe::Helper::BUSY_CONTEXT;
}

sub _remote_relink {
    my ($target_node, $vmid, $devices) = @_;
    my @slots = map { $_->{slot} } @$devices;
    my @activate = ('/usr/sbin/pve-toolkit-vnvme-activate', '--vmid', "$vmid", '--json');
    push @activate, map { ('--slot', $_) } @slots;
    my ($activation) = _remote_run($target_node, @activate);

    my @remap = ('/usr/bin/pve-toolkit-vnvme', 'remap', '--vmid', "$vmid");
    for my $device (@$devices) {
        push @remap, '--map', "$device->{index}=$device->{slot}";
    }
    my ($remap_output) = _remote_run($target_node, @remap);
    my ($verify_output) = _remote_run(
        $target_node, '/usr/bin/pve-toolkit-vnvme', 'verify', '--vmid', "$vmid",
    );
    return {
        activation => $activation,
        remap => $remap_output,
        verify => $verify_output,
    };
}

1;
