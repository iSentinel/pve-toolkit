/* Made-up answers of the PVE API for the layout checks.
 *
 * Every page gets realistic data with long names, because short sample data
 * hides texts that are cut off. All names and addresses are examples. A
 * request without an entry here is reported, so new pages cannot be missed.
 */
'use strict';
const {upsIntegrity} = require('./pve_page.js');

const NODES = ['pve1', 'pve-storage-02', 'pve-lab-archive-03'];
const GIB = 2 ** 30;
const now = () => Math.floor(Date.now() / 1000);
const ago = seconds => new Date(Date.now() - seconds * 1000).toISOString();

// ---- Cluster ------------------------------------------------------------

function nodeRow(node, index) {
    const online = index < 2;
    return {id: 'node/' + node, type: 'node', node, status: online ? 'online' : 'offline', level: '',
        ...(online ? {cpu: index ? 0.93 : 0.12, maxcpu: 32, mem: (index ? 118 : 41) * GIB, maxmem: 128 * GIB,
            disk: 21 * GIB, maxdisk: 94 * GIB, uptime: 912345} : {})};
}

function guestRow(vmid, name, node, status) {
    return {id: 'qemu/' + vmid, type: 'qemu', vmid, name, node, status, template: 0, cpu: 0.07, maxcpu: 4,
        mem: 3 * GIB, maxmem: 8 * GIB, disk: 0, maxdisk: 64 * GIB, uptime: 4000,
        netin: 1, netout: 1, diskread: 1, diskwrite: 1};
}

function storageRow(storage, node, used, status = 'available') {
    return {id: `storage/${node}/${storage}`, type: 'storage', storage, node, status, shared: 0,
        disk: used * GIB, maxdisk: 1000 * GIB, plugintype: 'lvmthin', content: 'images,rootdir'};
}

function resources() {
    return [...NODES.map(nodeRow),
        guestRow(101, 'database-primary-production', 'pve1', 'stopped'),
        guestRow(102, 'mail', 'pve1', 'running'),
        guestRow(203, 'monitoring-and-log-collector', 'pve-storage-02', 'running'),
        storageRow('local-lvm-thin-pool', 'pve1', 912), storageRow('local-lvm-thin-pool', 'pve-storage-02', 200),
        storageRow('backup-archive-nfs', 'pve-storage-02', 0, 'unknown')];
}

function rrd() {
    return Array.from({length: 70}, (_, i) => ({time: now() - (70 - i) * 60, cpu: 0.2 + 0.1 * Math.sin(i / 5),
        maxcpu: 32, memused: (40 + i / 5) * GIB, memtotal: 128 * GIB, netin: 10000, netout: 20000}));
}

const CAPABILITIES = {schema: 1, scope: 'selected-node', read_only: true, execution_rechecks_permissions: true, qdevice: {configured: false},
    privileges: {'Sys.Audit': true, 'Sys.Modify': true},
    actions: {benchmark: true, disk_scan: true, job_status: true, cancel: true}};

// PVE renews the login when its page opens. "cap" says what the user may do.
function login() {
    const allow = (prefix, names) => Object.fromEntries(names.map(name => [prefix + name, 1]));
    const system = allow('Sys.', ['Audit', 'Modify', 'Console', 'PowerMgmt', 'Syslog']);
    return {username: 'root@pam', ticket: 'test', CSRFPreventionToken: 'test', clustername: 'example', cap: {
        dc: system, nodes: system, access: {}, sdn: {}, mapping: {},
        storage: allow('Datastore.', ['Allocate', 'AllocateSpace', 'Audit']),
        vms: allow('VM.', ['Allocate', 'Audit', 'Clone', 'Config.Disk', 'Config.HWType', 'Migrate', 'PowerMgmt'])}};
}

function modules() {
    const ready = (id, name, more) => ({id, package: name, installed: true, ready: true, state: 'ready',
        version: '0.1.0', ...more});
    return {core_version: '0.1.0', core_package_status: 'installed', modules: [
        ready('initiator', 'pve-toolkit-storage'), ready('sriov', 'pve-toolkit-sriov'),
        ready('timesync', 'pve-toolkit-timesync'), ready('virtual-nvme', 'pve-toolkit-vnvme'),
        ready('ups', 'pve-toolkit-ups', {ui_integrity: upsIntegrity()})]};
}

// ---- SR-IOV -------------------------------------------------------------

const PF = ['0000:81:00.0', '0000:81:00.1'];
const vfPci = index => '0000:81:00.' + (index + 2);

function adapter(pci, index) {
    return {pci, card_id: '81:00', firmware_pci: PF[0], iface: `enp129s0f${index}np${index}`,
        description: 'Mellanox Technologies MT27800 Family [ConnectX-5] Ethernet Controller', driver: 'mlx5_core',
        current_vfs: 4, max_vfs: 16, firmware_query_ok: true, firmware_sriov_supported: true,
        firmware_sriov_enabled: true, firmware_num_vfs: 16, ptp_capable: true, phc_device: '/dev/ptp' + index,
        phc_clock_name: `mlx5_p2p_clock_${index}`, ptp_hw_tx: true, ptp_hw_rx: true,
        persisted: {vf_count: 4, mac_prefix: '02:00:00:00:0' + index, reset_vfs: true}};
}

function vfUsage(index) {
    const owners = [[], [101], [101, 102], [102]][index].map((vmid, i) => ({vmid, hostpci: 'hostpci' + i, mapping: '',
        name: vmid === 101 ? 'database-primary-production' : 'mail', status: vmid === 101 ? 'stopped' : 'running'}));
    return {pf_pci: PF[0], pf_iface: 'enp129s0f0np0', vf_index: index, vf_pci: vfPci(index), driver: 'vfio-pci',
        vf_mac: '02:00:00:00:00:0' + index, owners, assignment_count: owners.length, conflict: owners.length > 1,
        pf_phc_device: '/dev/ptp0', pf_ptp_hw_tx: true, pf_ptp_hw_rx: true, vf_ptp_state: 'guest-owned',
        guest_phcs_checked: index === 1, guest_phcs: [{device: '/dev/ptp1', clock_name: 'mlx5_p2p_clock_vf'}]};
}

function sriovStatus(node) {
    return {node, version: '0.1.0', ready: false, adapter_count: 2, configured_count: 2, ptp_capable_count: 2,
        reboot_required: true, reboot_reasons: ['Kernel command line changes are not active yet.'],
        manual_recovery_required: false, attention_required: false,
        job_admission: {schema: 1, state: 'held', changes_allowed: false, reasons: ['unresolved-jobs']},
        restore: {runtime_drift: [{}], service: {ok: true, observation: 'completed'}}};
}

function preflight(node) {
    const line = 'root=ZFS=rpool/ROOT/pve-1 boot=zfs intel_iommu=on iommu=pt quiet';
    return {schema: 1, node, read_only: true, execution_rechecks_permissions: true, qdevice: {configured: false},
        actions: {boot: true, repair: true, install_mlxup: true, firmware: true},
        report: {cpu_vendor: 'GenuineIntel', missing_packages: ['mstflint'], missing_modules: ['vfio_pci'],
            missing_iommu_params: [], firmware_tool: '/usr/bin/mlxup', firmware_update_supported: true,
            firmware: [{device_type: 'ConnectX5', device: PF[0], current: '16.33.1048', available: '16.35.4030',
                update_required: true}],
            boot: {supported: true, bootloader: 'systemd-boot', config_file: '/etc/kernel/cmdline',
                configured_cmdline: line, active_cmdline: line, recommended_params: ['intel_iommu=on', 'iommu=pt'],
                warnings: [], missing_configured_params: [], missing_active_params: [], reboot_required: false}}};
}

function backups(node) {
    const row = {id: '20260101t101500z-before-restore', created_at: '2026-01-01T10:15:00Z',
        reason: 'before-boot-parameter-change', actor: 'administrator@example-directory'};
    return {schema: 1, node, read_only: true, execution_rechecks_permissions: true, recovery_required: true,
        actions: {restore: true}, rows: [row]};
}

function guestSriov(node, vmid) {
    const vf = index => ({vf_pci: vfPci(index), pf_pci: PF[0], vf_index: index, vf_mac: '02:00:00:00:00:0' + index,
        selected: index === 1, assigned_to_current: index === 1, hostpci: index === 1 ? 'hostpci0' : '',
        locked: index === 2, locked_reason: index === 2 ? 'Used by VM 203 (monitoring-and-log-collector)' : '',
        conflict: false, conflict_reason: ''});
    return {schema: 1, node, vmid, read_only: true, execution_rechecks_permissions: true, actions: {apply: true},
        vm_status: 'stopped', modifiable: true,
        adapters: [{pf_pci: PF[0], pf_iface: 'enp129s0f0np0', active_vfs: 3, vfs: [0, 1, 2].map(vf),
            label: PF[0] + ' · enp129s0f0np0 · ConnectX-5', conflict_count: 0}]};
}

function sriov(node, path) {
    const guest = /^\/vms\/(\d+)\/sriov$/.exec(path);
    if (guest) { return guestSriov(node, Number(guest[1])); }
    const port = PF.findIndex(pci => path === `/adapters/${pci}/readiness`);
    if (port >= 0) {
        return {schema: 1, node, read_only: true, execution_rechecks_permissions: true, actions: {apply: true},
            adapter: adapter(PF[port], port)};
    }
    return {
        '/status': sriovStatus(node),
        '/cluster': NODES.slice(0, 2).map(name => ({node: name})),
        '/adapters': PF.map(adapter),
        '/cards': [{card_id: '81:00', firmware_pci: PF[0], pfs: PF.map(adapter),
            identity: {firmware_version: '16.33.1048', psid: 'MT_0000000012', part_number: 'MCX516A-CCAT_Ax',
                serial_number: 'EXAMPLE0000001'},
            config: {attributes: {SRIOV_EN: 'True(1)', NUM_OF_VFS: '16'}}, reset: {available: true, levels: {3: 1, 4: 1}}}],
        '/vf-usage': [0, 1, 2, 3].map(vfUsage),
        '/health-check': {safe_fix_available: true, safe_fix_summary: '', checks: [
            {id: 'iommu', name: 'IOMMU', ok: true, level: 'ok', detail: 'intel_iommu=on iommu=pt'},
            {id: 'drift', name: 'Runtime drift', ok: false, level: 'warning', detail: `${PF[0]}: 4 / 8`},
            {id: 'boot', name: 'Boot configuration', ok: false, level: 'error', detail: '/etc/kernel/cmdline'}]},
        '/preflight/readiness': preflight(node),
        '/jobs': [{id: 'a'.repeat(32), kind: 'adapter-apply', actor: 'root@pam', state: 'success',
            created_at: '2026-01-01T10:15:00Z', updated_at: '2026-01-01T10:16:00Z'}],
        '/backups/readiness': backups(node),
        '/attention': {node, reboot: {required: true, manual_recovery_required: false},
            restore: {service: {observation: 'failed', detail: 'exit code 1'}, runtime_drift: [
                {observation: 'count-drift', pci: PF[0], current_vfs: 4, desired_vfs: 8, message: ''}]}},
    }[path];
}

// ---- Time Sync ----------------------------------------------------------

function timesync(node, path) {
    const guest = (vmid, name, status) => ({vmid, name, status, ostype: 'l26', linux: true, agent_configured: true,
        vmclock_host_supported: true, vmclock_configured: false, kernel: '6.12.0-amd64',
        recommended_mode: 'vmclock', selected_mode: 'kvm', chrony_selected_source: 'PHC0',
        chrony_last_offset: '+0.000001234 seconds', hardware_guest_phcs: []});
    const guests = [guest(101, 'database-primary-production', 'stopped'), guest(102, 'mail', 'running')];
    const vm = guests.find(row => path === `/vms/${row.vmid}/readiness`);
    if (vm) {
        return {schema: 1, node, vmid: vm.vmid, read_only: true, execution_rechecks_permissions: true, vm,
            actions: {inspect: true, configure: true, disable: true, host_config: true},
            qga: {state: 'not-running', ready: false, checked: false, reason: ''}};
    }
    return {
        '/status': {node, version: '0.1.0', package_version: '0.1.0', api_version: '0.1.0', engine_version: '0.1.0',
            chrony_active: true, ntp_synchronized: true, reference_id: 'C0000201 (time-server-1.example.invalid)',
            last_offset: '+0.000012345 seconds', vmclock_supported: true, hardware_phc_count: 1,
            hardware_phcs: [{device: '/dev/ptp0', clock_name: 'mlx5_p2p_clock', pci: PF[0], netdevs: ['enp129s0f0np0']}]},
        '/host': {node, chrony_installed: true, chrony_active: null, ntp_synchronized: false,
            observation_errors: {chrony_active: 'systemctl ended with code 1: Failed to connect to system scope bus via local transport: Connection refused'},
            managed_sources: ['192.0.2.10', 'time-server-1.example.invalid'], dropin_supported: true,
            source_health: {selected: 'time-server-1.example.invalid', total: 4, usable: 3},
            tracking: 'Reference ID    : C0000201', sources_text: '^* time-server-1.example.invalid'},
        '/vms': guests,
    }[path];
}

// ---- Storage ------------------------------------------------------------

function san(path) {
    const target = 'iqn.2026-01.invalid.example:storage.production-volume-01';
    return {
        luns: [{devpath: '/dev/sdb', wwid: '3600000000000000000000000000000001', usage: 'lvm', multipath: 'storage',
            state: 'degraded'}],
        'nvmeof/controller': [{controller: 'nvme1', subsysnqn: 'nqn.2026-01.invalid.example:volume-01', namespaces: 1,
            transport: 'tcp', portal: '192.0.2.20:4420', state: 'connecting'}],
        'nvmeof/status': {supported: 1, 'host-nqn': 'nqn.2014-08.org.nvmexpress:uuid:example', 'host-id': 'example'},
        'iscsi/target': [{target, portal: '192.0.2.21:3260', state: 'logged-in', devices: [{devpath: '/dev/sdb', lun: 0}]},
            {target: target + '2', portal: '192.0.2.22:3260', state: 'failed', devices: []}],
        'iscsi/status': {supported: 1, 'initiator-name': 'iqn.1993-08.org.debian:01:example'},
    }[path];
}

const STORAGES = [{storage: 'local-lvm-thin-pool', type: 'lvmthin', content: 'images,rootdir', enabled: 1, active: 1},
    {storage: 'backup-archive-nfs', type: 'nfs', content: 'backup,iso,vztmpl,snippets,images', enabled: 1, active: 0}];
const PLUGINS = [{type: 'lvmthin', origin: 'builtin', content: {supported: ['images', 'rootdir']}},
    {type: 'examplestorage', origin: 'custom', content: {supported: ['images']}}];

// ---- Virtual NVMe -------------------------------------------------------

function virtualNvme(action, vmid) {
    const device = index => ({index, controller: 'nvme' + index, nsid: 1, logical_block_size: 4096, physical_block_size: 4096, format: 'raw',
        slot: 'unused' + index, volid: `local-lvm-thin-pool:vm-${vmid}-disk-${index}`, state: index ? 'warning' : 'ok',
        path: `/dev/pve/vm-${vmid}-disk-${index}`, linked: true, path_exists: true});
    return {
        '': {version: '0.1.0', api_version: '0.1.0', engine_version: '0.1.0'},
        '/layout': {status: 'ok', action: 'layout', vmid, data: {status: 'stopped', devices: [0, 1].map(device)}},
        '/candidates': {status: 'ok', data: [{volid: `local-lvm-thin-pool:vm-${vmid}-disk-7`, slot: 'unused7',
            size: 64 * GIB, format: 'raw', available: true}]},
        '/recovery-status': {data: {vmid, read_only: true, blocked: false, state: 'clear', vm_status: 'stopped'}},
    }[action];
}

// ---- Performance and Diagnostics ----------------------------------------

function network(node) {
    const link = (ifname, address, more) => ({ifname, address, operstate: 'UP', driver: 'mlx5_core', mtu: 9000,
        rdma_capability: 'Available', default_route: false, link_ready: true, family: 'inet', prefix: 24,
        network: '192.0.2.0/24', fingerprint: 'a'.repeat(64), reason: '', ...more});
    const links = [link('enp129s0f0np0', '192.0.2.31/24'), link('vmbr0', '198.51.100.31/24', {default_route: true})];
    const rdma = {...links[0], rdma_device: 'rocep129s0f0', rdma_port: 1, gid_index: 3, rdma_state: 'ACTIVE'};
    return {ok: true, node, routes_ok: true, rdma_ok: true, interfaces: links, links, rdma_interfaces: [rdma],
        checks: [], iperf3: {version: '3.18', multithread_streams: true}};
}

function doctor(node) {
    const healthy = node === NODES[0];
    return {ok: true, core_version: '0.1.0', api: {available: true}, qa_support: {state: 'Absent'},
        summary: {errors: 0, warnings: healthy ? 0 : 1, configured_packages: 6},
        failures: healthy ? [] : [{message: 'Service pve-toolkit-sriovd is not running', help: 'systemctl status pve-toolkit-sriovd'}]};
}

function sshTrust(node) {
    return {source: node, peers: NODES.filter(peer => peer !== node).map((peer, index) => ({peer, online: !index,
        state: 'Unknown', pin: index ? 'Missing' : 'Available', fingerprint: 'a'.repeat(64),
        reason: 'Native PVE identity and matching local private/public keys'}))};
}

const LOG_LINES = [
    {time: '2026-01-01T10:15:00Z', level: 'ERROR', action: 'module.readiness.changed', vmid: 101, node: 'pve1',
        message: 'The service of the module did not answer within the time limit and was checked again'},
    {time: '2026-01-01T10:16:00Z', level: 'INFO', action: 'integration.refresh', message: 'Refresh completed'}];

// ---- UPS ----------------------------------------------------------------

function upsHistory(node, device) {
    const snapshot = {mode: 'online', flags: ['OL'], charge_percent: 100, load_percent: 34, runtime_seconds: 2280,
        input_volts: 231, output_volts: 230};
    const samples = Array.from({length: 40}, (_, i) => ({time: ago((40 - i) * 60 - 59), source: 'nut:' + device,
        error: null, events: [], snapshot: i === 20 ? {...snapshot, mode: 'battery', flags: ['OB', 'DISCHRG']} : snapshot}));
    return {schema: 'ups-history-v1', node, samples, recent_sample: true, reported_at: ago(0),
        diagnostics: {findings: [], maintenance_allowed: false, shutdown_allowed: false}};
}

function upsTrend(node, device, period) {
    const [points, step] = {month: [720, 3600], year: [365, 86400]}[period];
    const start = Math.floor(now() / step + 1) * step - points * step;
    const list = value => Array.from({length: points}, (_, i) => i > points / 4 ? value : null);
    const metric = (low, mean, high) => ({low: list(low), mean: list(mean), high: list(high)});
    return {schema: 'ups-trend-v1', node, device, period, step_seconds: step, start: new Date(start * 1000).toISOString(),
        since: new Date((start + points / 4 * step) * 1000).toISOString(),
        coverage_percent: Array.from({length: points}, (_, i) => i > points / 4 ? 99.5 : 0),
        metrics: {charge_percent: metric(98, 100, 100), load_percent: metric(20, 34, 50),
            runtime_seconds: metric(1900, 2280, 2400), input_volts: metric(222, 231, 236),
            output_volts: metric(229, 230, 231)}};
}

function upsOutages(node, device) {
    const total = (days, count) => ({days, count, min_seconds: 700, max_seconds: 765, longest_min_seconds: 700,
        longest_max_seconds: 765});
    return {schema: 'ups-outages-v1', node, device, since: ago(9e6), totals: [total(30, 1), total(365, 1)],
        outages: [{started: ago(180000), ended: ago(179250), min_seconds: 700, max_seconds: 765,
            lowest_charge_percent: 71, earlier_enrollment: false}],
        gaps: [{first: ago(60), last: ago(0), lost: false}, {first: ago(180000), last: ago(172800), lost: true}]};
}

function upsSummary(node) {
    const [first, second] = NODES, device = 'rack-ups-left-side';
    const report = upsHistory(node, device);
    report.samples = report.samples.slice(-1);
    return {schema: 'ups-summary-v1', node, minimum_supplies: 1, checked_at: ago(0),
        service: node === first ? 'upsmon_running' : 'upsmon_not_at_boot',
        devices: node === first ? [{device, state: 'ok', report}] : [],
        powered_by: [{ups: device, node: first, host: null, port: null, power: 1},
            ...(node === second ? [{ups: 'cabinet', node: null, host: '192.0.2.9', port: null, power: 1}] : [])]};
}

function ups(node, query) {
    const device = query.get('device'), report = query.get('report');
    if (report === 'summary') { return upsSummary(node); }
    if (report === 'outages') { return upsOutages(node, device); }
    if (report === 'shutdown') {
        return {schema: 'ups-shutdown-v1', node, result: 'not_ready', checked_at: ago(0), checks: [
            {code: 'upsmon_running', state: 'ok'}, {code: 'role_primary', state: 'ok', ups: 'rack-ups-left-side', others: 1},
            {code: 'battery_short', state: 'fail', ups: 'rack-ups-left-side', needed_seconds: 465, available_seconds: 120},
            {code: 'duration_ok', state: 'ok', seconds: 440, guests: 5}, {code: 'ha_restarts', state: 'warning', guests: 2}]};
    }
    if (report) { return upsTrend(node, device, report); }
    if (device) { return upsHistory(node, device); }
    return {schema: 'ups-devices-v1', node, devices: ['rack-ups-left-side', 'cabinet'], unavailable: 0};
}

// ---- Maintenance check --------------------------------------------------

// One of three nodes is offline, so the quorum is lost with the next one.
const MAINTENANCE = {
    '/access/permissions': {'/vms': {'VM.Audit': 1, 'VM.Backup': 1}, '/storage': {'Datastore.AllocateSpace': 1},
        '/nodes': {'Sys.Audit': 1}},
    '/cluster/status': [{type: 'cluster', id: 'cluster', name: 'example', nodes: 3, quorate: 1},
        ...NODES.map((name, index) => ({type: 'node', id: 'node/' + name, name, online: index < 2 ? 1 : 0}))],
    '/cluster/config/nodes': NODES.map(node => ({node, name: node, quorum_votes: '1'})),
    '/cluster/config/qdevice': {},
    '/cluster/replication': [{id: '101-0', guest: 101, jobnum: 0, type: 'local', target: 'pve-storage-02'},
        {id: '101-1', guest: 101, jobnum: 1, type: 'local', target: 'pve3', disable: 1}],
    '/cluster/ha/status/current': [{id: 'quorum', type: 'quorum', node: 'pve1', status: 'OK', quorate: 1},
        {id: 'service:vm:102', type: 'service', sid: 'vm:102', node: 'pve1', state: 'started', crm_state: 'started',
            request_state: 'started', status: 'vm:102 (pve1, started)'},
        {id: 'service:vm:203', type: 'service', sid: 'vm:203', node: 'pve-storage-02', state: 'error', crm_state: 'error',
            request_state: 'started', status: 'vm:203 (pve-storage-02, error)'}],
};

function maintenance(rest) {
    return {
        tasks: [{upid: 'UPID:pve1:00000001:00000001:00000001:vzdump:101:root@pam:', type: 'vzdump', id: '101', user: 'root@pam',
            starttime: now() - 600}],
        'qemu/102/migrate': {running: 1, allowed_nodes: ['pve-storage-02'], not_allowed_nodes: {}, local_disks: [],
            local_resources: ['hostpci0'], 'mapped-resource-info': {}},
        'storage/local-lvm-thin-pool/content': [{volid: 'local-lvm-thin-pool:backup/example', vmid: 102, ctime: now() - 20 * 86400}],
    }[rest];
}

// ---- Disk health --------------------------------------------------------

// A worn NVMe disk with new errors, a healthy SATA disk, a removed disk and
// a disk without history.
function diskHealth() {
    const disk = (id, model, serial, devices, latest, change, codes) => ({id, protocol: id.split('.').pop(), model, serial, devices,
        present: devices.length > 0, first_time: now() - 30 * 86400, last_time: now() - 900, samples: 1440, latest, change,
        temperature_max: (latest.temperature || 0) + 9, resets: [], truncated: false, damaged_lines: 0,
        problems: codes.map(([code, severity]) => ({code, severity}))});
    return {ok: true, schema: 1, node: 'pve1', sampled_at: now(), days: 30, connected_known: true, truncated: false, unreadable: 0,
        source: {service: 'active', virtualization: 'none', log_dir: true},
        disks: [
            disk('Example_Datacenter_NVMe_SSD_3_84TB-S6Z1NJ0W123456X.nvme', 'Example Datacenter NVMe SSD 3 84TB', 'S6Z1NJ0W123456X', ['nvme0n1'],
                {temperature: 52, wear_used: 93, spare: 97, spare_threshold: 10, critical_warning: 0, media_errors: 14},
                {wear_used: 2, media_errors: 6}, [['wear_high', 'warning'], ['errors_grew', 'warning']]),
            disk('EXAMPLE_ENTERPRISE_HDD_16TB-ZL2ABCDE.ata', 'EXAMPLE ENTERPRISE HDD 16TB', 'ZL2ABCDE', ['sda'],
                {temperature: 34, reallocated: 0, pending: 0, media_errors: 0, crc_errors: 0}, {reallocated: 0}, []),
            disk('EXAMPLE_ENTERPRISE_HDD_16TB-ZL2REMOVED.ata', 'EXAMPLE ENTERPRISE HDD 16TB', 'ZL2REMOVED', [],
                {temperature: 36, reallocated: 8, pending: 0}, {reallocated: 0}, [['errors_old', 'info'], ['not_connected', 'info']]),
        ],
        without_history: [{device: 'sdb', model: 'RAID LOGICAL VOLUME', serial: ''}]};
}

function diskHistory() {
    const points = Array.from({length: 120}, (_, i) => ({time: now() - (120 - i) * 21600, temperature: 45 + 6 * Math.sin(i / 4),
        wear_used: 91 + i / 60, spare: 97, media_errors: 8 + Math.floor(i / 20)}));
    return {ok: true, schema: 1, days: 30, points, samples: 1440, resets: [], truncated: false};
}

// ---- Routes -------------------------------------------------------------

// One working and one lost path of a storage that is connected over RDMA.
function storagePaths() {
    const path = {storage: 'san-rdma-01', type: 'pvetk-nvme-rdma', volumes: 1, differs: ['pve2']};
    return [{...path, portal: '192.0.2.10:4420', state: 'live'},
        {...path, portal: '198.51.100.10:4420', state: 'missing', error: 'this node has no RDMA device'}];
}

function comparedPaths() {
    const plugin = {config_digest: 'b'.repeat(40), plugin: 'registered'};
    const path = {...plugin, storage: 'san-rdma-01', type: 'pvetk-nvme-rdma', volumes: 1, state: 'live',
        wwid_set: 'c'.repeat(64)};
    const access = {kind: 'nvme', optimized: 1, nonoptimized: 0, unavailable: 1, standby: 0, changing: 0, unknown: 0};
    const layout = [{address: 7, sectors: '8192', logical: 512, physical: 4096, access, iopolicy: 'round-robin'}];
    const timeouts = [60, 120].map(n => ({ctrl_loss_tmo: String(n), fast_io_fail_tmo: 'off', reconnect_delay: '10'}));
    return [{...plugin, storage: 'local-lvm-thin-pool', type: 'lvmthin'},
        {...path, portal: '192.0.2.10:4420', layout, timeouts}, {...path, portal: '198.51.100.10:4420'}];
}

function toolkit(node, path, query) {
    const [, module, rest] = /^([^/]+)(.*)$/.exec(path);
    const vmid = Number(query.get('vmid'));
    // SR-IOV and Time Sync put their data one level deeper.
    const deeper = data => data && {data};
    return {
        modules: modules, 'node-capabilities': () => ({...CAPABILITIES, node}), doctor: () => doctor(node),
        logs: () => ({ok: true, lines: LOG_LINES.map(line => JSON.stringify(line))}), ups: () => ups(node, query),
        'ssh-trust': () => sshTrust(node), 'disk-health': diskHealth, 'disk-health-history': diskHistory,
        'performance-network-inventory': () => network(node), 'storage-paths': query.get('compare') ? comparedPaths : storagePaths,
        'numa-memory': () => ({schema: 1, node, supports2: 1, supports1024: 1,
            nodes: [{id: 0, vfs: 1, pages1024: {free: 9, total: 16}}]}),
        'virtual-nvme': () => virtualNvme(rest, vmid),
        sriov: () => deeper(sriov(node, rest)), timesync: () => deeper(timesync(node, rest)),
    }[module]?.();
}

const NODE_STATUS = {uptime: 912345, wait: 0, cpu: 0.12, loadavg: ['0.10', '0.20', '0.30'], pveversion: 'pve-manager/9.3.1',
    memory: {used: 41 * GIB, total: 128 * GIB}, rootfs: {used: 21 * GIB, total: 94 * GIB}, swap: {used: 0, total: GIB},
    ksm: {shared: 0}, cpuinfo: {cpus: 32, model: 'Example CPU', sockets: 1}, 'boot-info': {mode: 'efi', secureboot: 0},
    'current-kernel': {sysname: 'Linux', release: '6.17.0-1-pve', version: '#1'}};

// Requests that PVE itself sends while a Toolkit page is open.
const PVE = {
    ...MAINTENANCE,
    '/cluster/tasks': [], '/access/domains': [{realm: 'pam', type: 'pam'}], '/version': {version: '9.3.1', release: '9.3'},
    '/cluster/options': {'allowed-tags': []}, '/cluster/multipath/wwid': [], '/storage': STORAGES,
    '/plugins/storage/plugin': PLUGINS,
    '/cluster/san/status': {nodes: Object.fromEntries(NODES.map(node => [node, {state: 'ok', time: now()}])), luns: [{wwid: '3600000000000000000000000000000001', explicit: 1, state: 'degraded',
        'used-by-storage': 'production-volume-01',
        nodes: Object.fromEntries(NODES.map(node => [node, {state: 'degraded', 'paths-active': 1, 'paths-total': 2, 'paths-expected': 2}]))}]},
};

function answer(method, path, query) {
    if (method === 'POST' && path === '/access/ticket') { return login(); }
    if (method !== 'GET') { return undefined; }
    if (path === '/cluster/resources') {
        const type = query.get('type');
        return resources().filter(row => !type || row.type === type || (type === 'vm' && ['qemu', 'lxc'].includes(row.type)));
    }
    if (path === '/cluster/nextid') { return Number(query.get('vmid') || 305); }
    if (path === '/pools') { return [{poolid: 'lab'}]; }
    if (path === '/access/permissions' && query.get('path') === '/pool/lab') {
        return {'/pool/lab': {'VM.Allocate': 0}};
    }
    if (path === '/access/permissions' && query.get('path') === '/storage/local-lvm-thin-pool') {
        return {'/storage/local-lvm-thin-pool': {'Datastore.AllocateSpace': 1}};
    }
    if (path === '/storage') {
        const san = {storage: 'san-rdma-01', type: 'pvetk-nvme-rdma', nodes: 'pve1,pve-storage-02'};
        return [...STORAGES, san].map(item => ({...item, digest: 'b'.repeat(40)}));
    }
    if (path === '/access/permissions' && query.get('path') === '/vms/101') {
        return {'/vms/101': {'VM.Audit': 0, 'VM.Config.CPU': 1}};
    }
    if (path === '/nodes') { return NODES.map(nodeRow); }
    const [, node, rest] = /^\/nodes\/([^/]+)\/(.*)$/.exec(path) || [];
    if (!node) { return PVE[path]; }
    if (rest === 'network' && query.get('type') === 'any_bridge') { return [{iface: 'vmbr0', active: 1}]; }
    if (rest === 'apt/versions') {
        return ['pve-manager', 'qemu-server', 'pve-qemu-kvm'].map(Package =>
            ({Package, CurrentState: 'Installed', OldVersion: '9.3.1-1'}));
    }
    if (rest === 'qemu/101/migrate') {
        return {running: 0, allowed_nodes: [], local_disks: [{}], local_resources: ['hostpci0'],
            not_allowed_nodes: {'pve-storage-02': {'unavailable-resources': ['hostpci0']}}};
    }
    if (rest === 'qemu/101/config') {
        return {digest: 'a'.repeat(40), cores: 4, numa: 1, hugepages: '1024', memory: query.get('current') ? 8192 : 16384,
            machine: 'pc-q35-10.1', bios: 'ovmf', scsi0: 'local-lvm-thin-pool:vm-101-disk-2', hostpci0: 'mapping=demo',
            unused0: 'local-lvm-thin-pool:vm-101-disk-0', unused1: 'local-lvm-thin-pool:vm-101-disk-1'};
    }
    if (rest === 'qemu/101/snapshot') {
        return [{name: 'current', digest: 'a'.repeat(40)}, {name: 'before', snaptime: 1767225600}];
    }
    if (rest === 'qemu/101/snapshot/before/config') {
        return {scsi0: 'local-lvm-thin-pool:vm-101-disk-2', snaptime: 1767225600};
    }
    if (rest === 'qemu/101/pending') { return [{key: 'memory', value: 8192, pending: 16384}]; }
    if (rest.startsWith('toolkit/')) { return toolkit(node, rest.slice(8), query); }
    if (rest.startsWith('san/')) { return san(rest.slice(4)); }
    if (maintenance(rest)) { return maintenance(rest); }
    const row = resources().find(item => item.id === (rest.match(/^qemu\/\d+/) || ['node/' + node])[0]);
    return {rrddata: rrd(), storage: STORAGES, version: PVE['/version'], journal: [], status: NODE_STATUS,
        [`${row?.id}/status/current`]: {...row, qmpstatus: 'stopped', ha: {managed: 0}},
        [`${row?.id}/config`]: {name: row?.name, memory: 8192, cores: 4, digest: 'example'},
        [`${row?.id}/rrddata`]: rrd(), [`${row?.id}/pending`]: []}[rest];
}

module.exports = {answer};
