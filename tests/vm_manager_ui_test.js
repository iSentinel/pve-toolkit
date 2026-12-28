/* Offline QEMU inventory, access and lifecycle tests. No Proxmox host. */
'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const vm = require('node:vm');
const i18n = require('./i18n_runtime');
const core = require('./core_ui_source');
const {answer} = require('../tools/ui_layout/answers');
const guest = {node: 'node1', vmid: 229};
const digest = 'a'.repeat(40);
const storages = ['source', 'destination'].map(storage => ({storage, digest: 'b'.repeat(40)}));

function load(lang = 'en') {
    const requests = [], timers = new Map(), classes = {};
    const caps = {vms: {'VM.Audit': 1}};
    let id = 0;
    const PVE = {panel: {Config: function () {}}};
    PVE.panel.Config.prototype.initComponent = function () {};
    const window = {PVE, setTimeout(run, delay) { timers.set(++id, {run, delay}); return id; },
        clearTimeout(key) { timers.delete(key); }};
    const Ext = {define(name, def) { classes[name] = def; }, isArray: Array.isArray, apply: Object.assign,
        state: {Manager: {get: () => caps}}, Array: {each: (rows, run) => rows.forEach(run)},
        String: {htmlEncode: s => s.replaceAll('<', '&lt;')},
        grid: {Panel: {prototype: {initComponent() {}}}}, create: (name, def) => def};
    vm.runInNewContext(i18n + core, {window, Ext, PVE, performance, gettext: String,
        Proxmox: {NodeName: 'node1', defaultLang: lang, Utils: {}},
        get PVEToolkitI18n() { return window.PVEToolkitI18n; }});
    const S = window.PVEToolkit;
    S.nodeRequest = S.requestOnce = opts => requests.push(opts);
    return {V: S.vmManager, S, PVE, Ext, caps, timers, requests, grid: classes['PVEToolkit.VMManager']};
}

function sample() {
    const current = {digest, cores: 4, machine: 'type=q35', memory: 'size=2048', template: 0, lock: 'backup',
        hostpci0: 'mapping=private-device', hostpci1: '0000:01:00.0', scsi0: 'source:private-disk',
        efidisk0: 'hidden:private-efi', unused0: 'source:private-unused', args: 'private-args', cipassword: 'private-password'};
    const next = {...current, memory: 4096, scsi0: 'file=destination:private-next,discard=on'};
    delete next.unused0;
    const changes = [{key: 'memory', value: current.memory, pending: next.memory},
        {key: 'scsi0', value: current.scsi0, pending: next.scsi0}, {key: 'unused0', value: current.unused0, delete: 2},
        {key: 'cipassword', pending: 'private-new'}];
    const runtime = {vmid: 229, status: 'running', 'running-machine': 'pc-q35-9.2', 'running-qemu': '10.1'};
    const packages = [{Package: 'qemu-server', CurrentState: 'Installed', OldVersion: '9.3.1', Version: '99.1'},
        {Package: 'pve-manager', CurrentState: 'NotInstalled', Version: '99.1'}];
    return [[current, storages], [next, changes, runtime, packages, {'/vms/229': {'VM.Audit': 0}}], [current, storages]];
}
const row = (rows, key) => rows.find(item => item.key === key);
const ok = (request, data) => request.success({result: {data}});

test('only the QEMU VM.Audit menu gets one entry regardless of module availability', () => {
    const {S, caps, PVE} = load();
    S.installMenu();
    const panel = new PVE.panel.Config();
    panel.items = [];
    panel.pveSelNode = {data: {...guest, type: 'qemu'}};
    panel.hstateid = 'lxctab';
    panel.initComponent();
    panel.hstateid = 'kvmtab';
    caps.vms = {};
    panel.initComponent();
    assert.equal(panel.items.length, 0);
    caps.vms['VM.Audit'] = 1;
    panel.pveSelNode.data.type = 'lxc';
    panel.initComponent();
    assert.equal(panel.items.length, 0);
    panel.pveSelNode.data.type = 'qemu';
    panel.initComponent();
    panel.initComponent();
    assert.equal(panel.items.length, 1);
    assert.equal(panel.items[0].vmid, 229);
    assert.equal(panel.items[0].itemId, 'pve-toolkit-vm-manager');
});

test('current, pending, runtime, installed version and local-only privilege stay distinct', () => {
    const rows = load().V.project(guest, ...sample());
    assert.equal(row(rows, 'memory').current, '2048 MiB');
    assert.equal(row(rows, 'memory').next, '4096 MiB');
    assert.equal(row(rows, 'machine').current, 'q35');
    assert.equal(row(rows, 'Running machine').current, 'pc-q35-9.2');
    assert.equal(row(rows, 'lock').current, 'backup');
    assert.equal(row(rows, 'template').current, '0');
    assert.equal(row(rows, 'qemu-server').current, '9.3.1');
    assert.equal(row(rows, 'pve-manager').current, 'Not verified');
    assert.equal(row(rows, 'VM.Audit').current, 'Granted');
    assert.equal(row(rows, 'VM.Config.Disk').current, 'Not verified');
    assert.equal(row(rows, 'Pending changes').current, '4');
});

test('slots show visible IDs only, including pending moves, mapped PCI and forced deletion', () => {
    const rows = load().V.project(guest, ...sample());
    assert.equal(row(rows, 'scsi0').current, 'source');
    assert.equal(row(rows, 'scsi0').next, 'destination');
    assert.equal(row(rows, 'unused0').note, 'Force removal pending');
    assert.equal(row(rows, 'hostpci0').current, 'PCI mapping');
    assert.equal(row(rows, 'hostpci1').current, 'PCI passthrough');
    assert.equal(row(rows, 'efidisk0').current, 'Not verified');
    assert.doesNotMatch(JSON.stringify(rows), /private-|hidden:|cipassword|0000:01|99\.1|aaaaaaaaaa/);
});

test('storage ACL loss, filtered list or changed revision removes every old storage ID', () => {
    for (const data of [null, [], storages.slice(1), storages.map(s => ({...s, digest: 'e'.repeat(40)}))]) {
        const evidence = sample();
        evidence[2][1] = data;
        const rows = load().V.project(guest, ...evidence);
        assert.equal(row(rows, 'scsi0').current, 'Not verified');
        assert.equal(row(rows, 'scsi0').next, 'Not verified');
        assert.equal(row(rows, 'cores').current, '4');
    }
});

test('revision drift, conflicting changes, malformed pending rows and a moved guest discard the batch', () => {
    const {V} = load();
    for (const mutate of [
        ([a, b, c]) => { c[0] = {...c[0], digest: 'c'.repeat(40)}; },
        ([a, b]) => { b[0].digest = 'e'.repeat(40); },
        ([a, b]) => { b[1][0].pending = 8192; },
        ([a, b]) => { b[1].push(b[1][0]); },
        ([a, b]) => { b[1][0].delete = 1; },
        ([a, b]) => { b[2].node = 'node2'; },
        ([a, b]) => { b[2].vmid = 123; },
        ([a, b]) => { b[0].cores = 16; },
    ]) {
        const evidence = sample();
        mutate(evidence);
        assert.equal(V.project(guest, ...evidence), null);
    }
});

test('direct read is independent of guest-list limits with at most four active requests', () => {
    const {V, requests, timers} = load();
    let result;
    V.read(guest, rows => { result = rows; });
    assert.equal(requests[0].url, '/nodes/node1/qemu/229/config?current=1');
    const inputs = sample().flat();
    for (let i = 0; i < inputs.length; i++) {
        assert.ok(requests.length - i <= 4);
        ok(requests[i], inputs[i]);
    }
    assert.equal(row(result, 'scsi0').next, 'destination');
    assert.equal(timers.size, 0);
    assert.equal(requests.length, 9);
    assert.equal(requests.filter(r => r.url.endsWith('/config?current=1')).length, 2);
    assert.ok(requests.every(r => r.method === 'GET' && r.timeout === 8000 && !r.url.startsWith('/cluster')));
});

test('permission loss during recheck clears the VM and no late response restores data', () => {
    const {V, requests} = load();
    const replies = [];
    V.read(guest, (...args) => replies.push(args));
    sample().flat().slice(0, 7).forEach((data, i) => ok(requests[i], data));
    requests[7].failure({status: 403, htmlStatus: 'private-error'});
    ok(requests[8], storages);
    assert.deepEqual(replies, [[null, 'No permission']]);
});

test('invalid route, cancellation or time limit stop new requests', () => {
    const {V, requests, timers} = load();
    const messages = [];
    const done = (rows, message) => messages.push(message);
    V.read({...guest, node: '../another'}, done);
    V.read({...guest, vmid: '100/1'}, done);
    assert.equal(requests.length, 0);
    const stop = V.read(guest, done);
    stop();
    V.read(guest, done);
    [...timers.values()].find(t => t.delay === 45000).run();
    requests.forEach(req => ok(req, {digest}));
    assert.equal(requests.length, 4);
    assert.deepEqual(messages, ['Invalid server response', 'Invalid server response', 'Timed out']);
});

test('browser fixtures render the selected VM in both languages and expire on time', () => {
    for (const lang of ['en', 'ru']) {
        const {grid, requests, timers} = load(lang);
        let shown = [];
        const parent = {hstateid: 'kvmtab', savedItems: {'virtual-nvme': {}}, selectById(id) { this.selected = id; }};
        const disabled = {};
        const page = Object.assign({}, grid, {nodename: 'pve1', vmid: 101, ownerCt: parent,
            getStore: () => ({loadData: rows => { shown = rows; }}),
            down: key => ({setDisabled: value => { disabled[key] = value; }})});
        page.initComponent();
        page.listeners.afterrender();
        for (const request of requests) {
            const url = new URL(request.url, 'https://example.invalid');
            ok(request, answer('GET', url.pathname, url.searchParams));
        }
        assert.equal(row(shown, 'memory').next, '16384 MiB');
        assert.equal(shown[0].group, lang === 'en' ? 'VM Manager' : 'Управление ВМ');
        assert.equal(disabled['#open-virtual-nvme'], false);
        assert.equal(disabled['#open-sriov-vm-settings'], true);
        page.tbar.items[1].handler();
        assert.equal(parent.selected, 'virtual-nvme');
        [...timers.values()][0].run();
        assert.equal(shown.length, 1);
        assert.equal(disabled['#open-virtual-nvme'], true);
        page.listeners.beforedestroy();
    }
});

test('a stale pending digest invalidates a matching effective configuration', () => {
    const data = sample();
    data[1][1].push({key: 'digest', value: 'e'.repeat(40)});
    assert.equal(load().V.project(guest, ...data), null);
});

test('missing package and privilege answers leave a stopped template readable', () => {
    const {V, requests} = load();
    let rows;
    V.read(guest, result => { rows = result; });
    const data = sample();
    data[0][0].template = 1;
    data[1][0].template = 1;
    data[1][2].status = 'stopped';
    data.flat().forEach((item, i) => {
        if (i === 5 || i === 6) { requests[i].failure({status: 403}); }
        else { ok(requests[i], item); }
    });
    assert.equal(row(rows, 'template').current, '1');
    assert.equal(row(rows, 'qemu-server').current, 'Not verified');
    assert.equal(row(rows, 'VM.Audit').current, 'Not verified');
    assert.ok(!row(rows, 'Running QEMU'));
});

test('changing the selected VM while requests are in flight removes the old projection', () => {
    const {grid, requests} = load();
    let result;
    const panel = Object.assign({}, grid, {vmid: guest.vmid, nodename: guest.node,
        pveSelNode: {data: {...guest}}, replace: (rows, error) => { result = {rows, error}; }});
    panel.reload();
    panel.pveSelNode.data.vmid = 230;
    sample().flat().forEach((data, i) => ok(requests[i], data));
    assert.equal(result.rows, null);
    assert.match(result.error, /Stale/);
});

function withDevices() {
    const input = sample();
    const stores = [{...storages[0], type: 'lvm', base: 'destination:private-lun'}, {...storages[1], type: 'iscsi'}];
    input[0][1] = input[2][1] = stores;
    const nvme = {index: 1, linked: true, slot: 'unused0', volid: 'source:private-unused', nsid: '5', state: 'ok',
        path: '/private-path', serial: 'private-serial', path_exists: true, logical_block_size: '512', physical_block_size: '4096'};
    const vf = {pf_pci: '81:00.0', vf_pci: '01:00.0', vf_index: 2, assigned_to_current: true, selected: true,
        conflict: false, locked: false, hostpci: 'hostpci1', locked_reason: 'private-owner', vf_mac: 'private-mac'};
    input[1].push({status: 'ok', action: 'layout', vmid: '229', data: {status: 'running', devices: [nvme]}},
        {data: {schema: 1, ...guest, vm_status: 'running', read_only: true, modifiable: false, actions: {apply: true},
            execution_rechecks_permissions: true, adapters: [{pf_pci: vf.pf_pci, active_vfs: 1, vfs: [vf]}]}});
    return {input, vf, nvme};
}
const byGroup = (rows, group) => rows.filter(item => item.group === group);

test('device view distinguishes an emulated namespace, a SAN-backed disk and a direct VF', () => {
    const {input} = withDevices();
    const rows = load().V.project(guest, ...input);
    const disk = row(rows, '#1 · NSID 5');
    assert.equal(disk.current, 'unused0 · source');
    assert.match(disk.note, /lvm → destination · iscsi.*Pending change.*512 \/ 4096 B/);
    assert.match(row(rows, 'scsi0').note, /source · lvm → destination · iscsi/);
    assert.equal(row(byGroup(rows, 'SR-IOV'), 'hostpci1').note, 'PCI address matches');
    assert.equal(row(rows, 'Assigned / reported VFs').current, '1 / 1');
    assert.doesNotMatch(JSON.stringify(rows), /01:00|81:00|private|"hidden"/);
});

test('path and lock warnings survive a backing volume mismatch and loss of visibility', () => {
    const {input, nvme} = withDevices();
    const {V} = load();
    nvme.path_exists = false;
    input[1][5].data.operation_recovery = {vmid: 229, read_only: true, blocked: true};
    for (const change of [() => { nvme.volid = 'source:private-moved'; }, () => {
        nvme.volid = 'source:private-unused';
        input[2][1] = [];
    }, () => { nvme.linked = false; }]) {
        change();
        const rows = V.project(guest, ...input), disk = row(rows, '#1 · NSID 5');
        assert.equal(disk.current, 'Not verified');
        assert.match(disk.note, /Backing path missing/);
        assert.match(disk.note, nvme.linked ? /Backing disk not verified/ : /Unlinked namespace/);
        assert.match(row(rows, 'Namespaces reported').note, /Blocked/);
        if (!input[2][1].length) { assert.doesNotMatch(JSON.stringify(rows), /source|destination|iscsi/); }
    }
});

test('mapped, mismatching and conflicting assignments do not assert a direct match or reveal owners', () => {
    const {input, vf} = withDevices();
    vf.conflict = vf.locked = true;
    vf.other_owners = [{name: 'private-other', vmid: 666}];
    vf.vf_pci = '02:00.1';
    const {V} = load();
    for (const slot of ['hostpci1', 'hostpci0']) {
        vf.hostpci = slot;
        const rows = byGroup(V.project(guest, ...input), 'SR-IOV');
        assert.match(row(rows, slot).note, /Conflicting ownership/);
        assert.match(row(rows, slot).note, slot === 'hostpci0' ? /not verified/ : /mismatch/);
        assert.doesNotMatch(JSON.stringify(rows), /matches|private|666/);
    }
});

test('wrong identity, runtime, schema and duplicate devices invalidate only their provider', () => {
    const {V} = load();
    for (const change of [
        (n, v) => { n.vmid = 230; v.node = 'node2'; },
        (n, v) => { n.data.status = v.vm_status = 'unknown'; },
        (n, v) => { n.action = 'other'; v.read_only = false; },
        (n, v) => { n.data.devices.push(n.data.devices[0]); v.adapters.push(v.adapters[0]); },
        (n, v) => { n.data.devices[0].linked = 'false'; v.adapters[0].vfs[0].hostpci = 'private'; },
    ]) {
        const {input} = withDevices();
        change(input[1][5], input[1][6].data);
        const rows = V.project(guest, ...input);
        assert.equal(row(rows, 'memory').current, '2048 MiB');
        for (const group of ['Virtual NVMe', 'SR-IOV']) {
            assert.equal(byGroup(rows, group).length, 1);
            assert.equal(byGroup(rows, group)[0].current, 'Not verified');
        }
    }
});

test('opt-in reads use existing provider GETs and retain native data on absent or denied endpoints', () => {
    const {V, requests} = load();
    let rows;
    V.read(guest, data => { rows = data; }, true);
    withDevices().input.flat().forEach((data, i) => {
        if (i === 7 || i === 8) { requests[i].failure({status: i === 7 ? 501 : 403, message: 'private'}); }
        else { ok(requests[i], data); }
    });
    assert.equal(requests.length, 11);
    assert.equal(requests[7].url, '/nodes/node1/toolkit/virtual-nvme/layout?vmid=229');
    assert.equal(requests[8].url, '/nodes/node1/toolkit/sriov/vms/229/sriov');
    assert.ok(requests.every(r => r.method === 'GET' && r.timeout === 8000));
    assert.equal(row(rows, 'memory').current, '2048 MiB');
    assert.equal(byGroup(rows, 'Virtual NVMe')[0].current, 'Provider unavailable');
    assert.equal(byGroup(rows, 'SR-IOV')[0].current, 'No permission');
    assert.doesNotMatch(JSON.stringify(rows), /private/);
});

test('device toolbar button uses the packaged browser fixtures and refresh clears all provider results', () => {
    for (const lang of ['en', 'ru']) {
        const {grid, requests} = load(lang);
        let rows;
        const page = Object.assign({}, grid, {nodename: 'pve1', vmid: 101,
            getStore: () => ({loadData: data => { rows = data; }}), down: () => null});
        page.initComponent();
        page.tbar.items.find(button => button.iconCls === 'fa fa-microchip').handler();
        for (const request of requests) {
            const url = new URL(request.url, 'https://example.invalid');
            ok(request, answer('GET', url.pathname, url.searchParams));
        }
        assert.equal(row(rows, '#0 · NSID 1').current, 'unused0 · local-lvm-thin-pool');
        assert.equal(row(byGroup(rows, 'SR-IOV'), 'hostpci0').current, 'PF #1 · VF 1');
        page.tbar.items[0].handler();
        assert.equal(rows.length, 1);
        assert.equal(byGroup(rows, 'SR-IOV').length, 0);
    }
});

function previewSample(config = {}, state = 'running') {
    const current = {digest, cores: 4, memory: 'current=8192,custom=private-option', ...config};
    const status = {status: state, vmid: 229, node: 'node1'};
    const access = {'/vms/229': {'VM.Audit': 0, 'VM.Config.CPU': 0, 'VM.Config.Memory': 1}};
    const ha = [{type: 'service', sid: 'vm:229', node: 'node1', crm_state: 'started', request_state: 'started'}];
    const jobs = [{guest: 229, id: '229-0', type: 'local', target: 'private-peer', comment: 'private-note'}];
    return [[current, storages, ha, jobs], [{...current}, [], status, [], access],
        [{...current}, storages, [...ha], [...jobs], {...status}]];
}

test('preview compares scalar proposals without changing unrelated memory settings or making a patch', () => {
    const data = previewSample({sockets: 2, hostpci0: 'mapping=private-pci', args: 'private-args'});
    const before = JSON.stringify(data), draft = {memory: '4096', cores: 3};
    const rows = load().V.project(guest, ...data, draft);
    const values = byGroup(rows, 'Change preview');
    assert.equal(row(values, 'memory').current, '8192 MiB');
    assert.equal(row(values, 'memory').next, '—');
    assert.equal(row(values, 'memory').proposal, '4096 MiB');
    assert.equal(row(values, 'cores').note, 'Local proposal');
    assert.equal(row(values, 'CPU capacity').current, '8');
    assert.equal(row(values, 'CPU capacity').proposal, '6');
    assert.equal(row(rows, 'Activation').current, 'Plan a shutdown');
    assert.equal(row(rows, 'High availability').current, 'started');
    assert.equal(row(rows, 'Replication').current, 'Enabled: 1 / 1');
    assert.match(row(rows, 'Migration').note, /PCI/);
    assert.match(row(rows, 'Backup and restore').note, /Virtual NVMe/);
    assert.equal(row(rows, 'Plan status').current, 'Not verified');
    assert.doesNotMatch(row(rows, 'Plan status').note, /VM.Config/);
    assert.doesNotMatch(JSON.stringify(rows), /private|current=8192|229-0/);
    assert.equal(JSON.stringify(data), before);
    assert.deepEqual(draft, {memory: '4096', cores: 3});
});

test('pending edits, deletion and disk-only changes block a plan and preserve all three values', () => {
    const {V} = load();
    for (const mode of ['edit', 'delete', 'disk']) {
        const data = previewSample({scsi0: 'source:private-current'});
        const key = mode === 'disk' ? 'scsi0' : 'memory';
        const record = {key, value: data[0][0][key]};
        if (mode === 'delete') { delete data[1][0][key]; record.delete = 1; }
        else { record.pending = data[1][0][key] = mode === 'edit' ? '16384' : 'destination:private-next'; }
        data[1][1].push(record);
        const rows = V.project(guest, ...data, {memory: 12288});
        assert.equal(row(rows, 'Plan status').current, 'Blocked');
        assert.match(row(rows, 'Plan status').note, /pending changes/);
        const change = row(rows, 'memory');
        assert.equal(change.proposal, '12288 MiB');
        assert.equal(change.current, '8192 MiB');
        assert.equal(change.next, mode === 'edit' ? '16384 MiB' : '—');
        if (mode !== 'disk') { assert.match(change.note, /Pending value preserved/); }
        if (mode === 'disk') { assert.equal(row(rows, 'scsi0').next, 'destination'); }
    }
});

test('balloon and vcpu limits, lock and template are blockers, unknown host evidence never grants permission', () => {
    const {V} = load();
    const input = previewSample({balloon: 6144, vcpus: 4, hugepages: '1024', numa0: 'private-topology'});
    input[1][4] = null;
    const rows = V.project(guest, ...input, {cores: 2, memory: 2048});
    const plan = row(rows, 'Plan status');
    assert.equal(plan.current, 'Blocked');
    for (const part of ['vcpus', 'Balloon', 'huge page', 'NUMA', 'VM.Config.CPU', 'VM.Config.Memory']) {
        assert.ok(plan.note.includes(part), part);
    }
    assert.doesNotMatch(JSON.stringify(rows), /private/);
    for (const change of [{lock: 'backup'}, {template: 1}]) {
        const locked = V.project(guest, ...previewSample(change, 'stopped'), {sockets: 2});
        assert.equal(row(locked, 'Plan status').current, 'Blocked');
        assert.equal(row(locked, 'Activation').current, 'VM is stopped');
    }
    const stopped = V.project(guest, ...previewSample({}, 'stopped'), {cores: 4});
    assert.equal(row(stopped, 'Plan status').current, 'No change');
    assert.equal(row(stopped, 'Activation').current, 'No change');
});

test('proposal input rejects unknown fields, ambiguous numbers, overflow and blank forms before any read', () => {
    const {S, V, requests, timers} = load();
    for (const draft of [{}, {cores: ''}, {memory: '0'}, {memory: 15}, {cores: -1}, {cores: 1.5}, {cores: []},
        {cores: true}, {sockets: '2e3'}, {cores: '0x10'}, {args: 'private', memory: 4096}, {cpu: 'host'},
        {memory: 'current=1024'}, {cores: 2147483647, sockets: 2147483647}, {cores: 2147483648}]) {
        let error = '';
        V.read(guest, (rows, message) => { error = message; }, false, draft);
        assert.equal(error, 'Invalid server response');
    }
    assert.equal(requests.length, 0);
    assert.equal(timers.size, 0);
    assert.equal(S.vmPlan.parse({sockets: '', cores: '1', memory: 16}).memory, 16);
    assert.equal(S.vmPlan.memory('current=4096,size=1024'), null);
    assert.equal(S.vmPlan.memory('private-option=private-value,current=4096'), 4096);
});

test('a plan takes only bounded GETs and drops changed runtime, VM identity and stale access', () => {
    for (const mode of ['ok', 'state', 'guest', 'lock', 'acl', 'services']) {
        const {V, requests} = load();
        const data = previewSample(), draft = {sockets: 2};
        if (mode === 'state') { data[2][4].status = 'stopped'; }
        if (mode === 'guest') { data[2][4].vmid = 230; }
        if (mode === 'lock') { data[2][4].lock = 'backup'; }
        if (mode === 'services') { data[2][2] = []; }
        let result;
        V.read(guest, (rows, message) => { result = {rows, message}; }, false, draft);
        draft.sockets = 8;
        data.flat().forEach((value, i) => {
            assert.ok(requests.length - i <= 4);
            if (mode === 'acl' && i === 13) { requests[i].failure({status: 403}); }
            else { ok(requests[i], value); }
        });
        assert.equal(requests.length, 14);
        assert.ok(requests.every(r => r.method === 'GET' && !r.params && !r.url.includes('sockets')));
        assert.equal(requests.filter(r => r.url === '/cluster/replication').length, 2);
        if (mode === 'ok' || mode === 'services') {
            assert.equal(row(result.rows, 'CPU capacity').proposal, '8');
            if (mode === 'services') { assert.equal(row(result.rows, 'High availability').note, 'Changed during check'); }
        } else {
            assert.equal(result.rows, null);
            assert.match(result.message, /Stale|No permission/);
        }
    }
});

test('the preview dialog never sends input, rejects empty fields and expires with its proposal', () => {
    for (const language of ['en', 'ru']) {
        const {grid, requests, Ext, timers} = load(language);
        let dialog, rows, column, invalid = false;
        const fields = {cores: '', sockets: '', memory: '', target: ''};
        const page = Object.assign({}, grid, {nodename: 'pve1', vmid: 101,
            getStore: () => ({loadData: data => { rows = data; }}),
            down: id => id === '#vmProposal' ? {setVisible: visible => { column = visible; }} : null});
        page.initComponent();
        Ext.create = (_, config) => Object.assign(config, {show() { dialog = this; }, close() { dialog = null; },
            down: key => key === '#problem' ? {show() { invalid = true; }} : {getRawValue: () => fields[key.slice(1)]}});
        page.tbar.items.find(button => button.iconCls === 'fa fa-calculator').handler();
        const preview = dialog.buttons.find(button => button.itemId === 'preview');
        preview.handler();
        assert.equal(invalid, true);
        assert.equal(requests.length, 0);
        fields.memory = '12288';
        preview.handler();
        assert.equal(dialog, null);
        for (const request of requests) {
            const url = new URL(request.url, 'https://example.invalid');
            assert.equal(request.method, 'GET');
            assert.ok(!url.href.includes('12288'));
            ok(request, answer('GET', url.pathname, url.searchParams));
        }
        assert.equal(column, true);
        assert.equal(row(rows, 'memory').proposal, '12288 MiB');
        assert.equal(row(rows, 'memory').next, '16384 MiB');
        assert.equal(row(rows, 'memory').current, '8192 MiB');
        [...timers.values()][0].run();
        assert.equal(column, false);
        assert.equal(rows.length, 1);
    }
});

function destinationData() {
    const config = {scsi0: 'pool:private-vol', efidisk0: 'local:private-efi', unused1: 'secret:private-unused'};
    const data = previewSample(config);
    const stores = ['pool', 'san', 'local'].map((storage, i) => ({storage, digest: 'b'.repeat(40),
        type: ['lvm', 'nvmeof', 'dir'][i], base: i ? undefined : 'san:private-base'}));
    const member = {node: 'node2', status: 'online', mem: 12 * 2 ** 30, maxmem: 16 * 2 ** 30, maxcpu: 12};
    const migration = {running: 1, allowed_nodes: ['node2'], not_allowed_nodes: {node2: {}},
        local_resources: ['private-mapping'], local_disks: [{volid: 'private-vol'}]};
    const reports = stores.map(s => ({storage: s.storage, type: s.type, plugin: 'registered', config_digest: s.digest}));
    const access = {kind: 'nvme', optimized: 1, nonoptimized: 1, unavailable: 0, standby: 0, changing: 0, unknown: 0};
    Object.assign(reports[1], {portal: 'private-portal', state: 'live', wwid_set: 'c'.repeat(64), volumes: 1});
    reports.push({...reports[1], portal: 'private-next'});
    reports[1].layout = [{address: 4, logical: 512, physical: 4096, sectors: '8192', access}];
    data[0][1] = data[2][1] = stores;
    data[0].push([member]);
    data[2].push([{...member}]);
    data[1].push(migration, ['pool', 'local'].map(storage => ({node: 'node2', storage, status: 'available'})),
        reports, structuredClone(reports), hostNuma());
    return data;
}

test('destination joins the explicit LVM base, topology and numeric RAM shortfall without leaking identifiers', () => {
    const data = destinationData();
    const {V} = load();
    const rows = V.project(guest, ...data, {memory: 12288, sockets: 2}, 'node2');
    const target = byGroup(rows, 'Destination check');
    assert.equal(row(target, 'node2').current, 'Not verified');
    assert.equal(row(target, 'vCPUs / host threads').current, '8 / 12');
    assert.equal(row(target, 'Memory (MiB)').current, '12288 / 4096');
    assert.match(row(target, 'Memory (MiB)').note, /Shortfall: 8192 MiB/);
    assert.equal(row(target, 'PVE migration check').current, 'Listed by PVE');
    assert.equal(row(target, 'pool').current, 'Available');
    assert.match(row(target, 'san').note, /Volume layout matches/);
    assert.equal(row(target, 'Storage inventory').current, 'Not verified');
    assert.doesNotMatch(JSON.stringify(rows), /private|secret|cccccccc|bbbbbbbb/);
    const excess = V.project(guest, ...data, {memory: 32768}, 'node2');
    assert.equal(row(excess, 'node2').current, 'Blocked');
});

test('migration refusals, mismatched geometry, lost paths and missing pool plugin remain distinct', () => {
    const {V} = load();
    for (const change of ['native', 'volume', 'geometry', 'paths', 'plugin', 'placement']) {
        const data = destinationData();
        const pre = data[1][5], report = data[1][8];
        if (change === 'native') {
            pre.allowed_nodes = [];
            pre.not_allowed_nodes.node2 = {'unavailable-resources': ['private-pci'],
                'blocking-ha-resources': [{sid: 'private-owner'}], 'private-reason': true};
        }
        if (change === 'volume') { report[1].wwid_set = report[3].wwid_set = 'd'.repeat(64); }
        if (change === 'geometry') { report[1].layout[0].sectors = '16384'; }
        if (change === 'paths') { report[1].state = report[3].state = 'missing'; }
        if (change === 'plugin') { report[0].plugin = 'missing'; }
        if (change === 'placement') { data[0][1][0].nodes = 'node1'; }
        const rows = byGroup(V.project(guest, ...data, null, 'node2'), 'Destination check');
        assert.equal(row(rows, 'node2').current, 'Blocked', change);
        if (change === 'native') { assert.match(row(rows, 'PVE migration check').note, /mapping.*HA restriction/); }
        if (change === 'geometry') { assert.match(row(rows, 'san').note, /layout mismatch/); }
        if (change === 'paths') { assert.match(row(rows, 'san').note, /0 \/ 2/); }
        assert.doesNotMatch(JSON.stringify(rows), /private|dddddddd/);
    }
});

test('destination requires stable membership, storage scope and unambiguous evidence', () => {
    const {V} = load();
    const data = destinationData();
    data[1][8][1].config_digest = 'f'.repeat(40);
    assert.equal(row(V.project(guest, ...data, null, 'node2'), 'san').current, 'Review');
    data[2][1] = data[0][1].slice(1);
    assert.doesNotMatch(JSON.stringify(V.project(guest, ...data, null, 'node2')), /"pool"|"san"|"local"/);
    data[2][5][0].status = 'offline';
    assert.equal(V.project(guest, ...data, null, 'node2'), null);
});

test('only a visible online target is contacted, with optional VM.Migrate and no proposal in any URL', () => {
    for (const mode of ['online', 'offline', 'hidden', 'cancel']) {
        const {V, requests} = load();
        const data = destinationData();
        if (mode === 'offline') { data[0][4][0].status = data[2][5][0].status = 'offline'; }
        if (mode === 'hidden') { data[0][4] = data[2][5] = []; }
        if (mode !== 'online') { data[1].splice(5); }
        let result;
        const stop = V.read(guest, rows => { result = rows; }, false, {memory: 12345}, 'node2');
        if (mode === 'cancel') { stop(); }
        for (const [i, value] of data.flat().entries()) {
            if (mode === 'cancel' && i === 4) { break; }
            assert.ok(requests.length - i <= 4);
            if (/\/(migrate|numa-memory)$/.test(requests[i].url)) {
                requests[i].failure({status: 403, message: 'private'});
            }
            else { ok(requests[i], value); }
        }
        const urls = requests.map(r => r.url);
        assert.ok(requests.every(r => r.method === 'GET' && !r.params && !r.url.includes('12345')));
        assert.equal(urls.includes('/nodes/node2/toolkit/storage-paths?compare=1'), mode === 'online');
        assert.equal(urls.includes('/nodes/node2/toolkit/numa-memory'), mode === 'online');
        if (mode === 'online') {
            assert.equal(row(result, 'PVE migration check').note, 'No permission');
            assert.equal(row(result, 'Host NUMA nodes').note, 'No permission');
            assert.equal(row(result, 'pool').current, 'Available');
        }
        if (mode === 'offline') { assert.equal(row(result, 'node2').current, 'Blocked'); }
        if (mode === 'hidden') { assert.doesNotMatch(JSON.stringify(result), /node2/); }
        if (mode === 'cancel') { assert.equal(result, undefined); }
    }
    const {V, requests} = load();
    for (const target of ['node1', 'pve/../x', '?x=1', ['node2']]) {
        V.read(guest, rows => assert.equal(rows, null), false, null, target);
    }
    assert.equal(requests.length, 0);
});

test('browser destination preview uses target memory and native refusals in both languages', () => {
    for (const lang of ['en', 'ru']) {
        const {V, requests} = load(lang);
        let rows;
        V.read({node: 'pve1', vmid: 101}, data => { rows = data; }, false, {memory: 12288}, 'pve-storage-02');
        for (const req of requests) {
            const url = new URL(req.url, 'https://example.invalid');
            ok(req, answer('GET', url.pathname, url.searchParams));
        }
        assert.equal(requests.length, 21);
        assert.ok(rows.some(item => item.current === '12288 / 10240'));
        assert.equal(row(rows, 'NUMA 0 · 1024 MiB').current, '12 / 9');
        assert.equal(row(rows, 'memory').proposal, '12288 MiB');
        assert.equal(row(rows, 'memory').next, '16384 MiB');
        if (lang === 'en') { assert.match(row(rows, 'PVE migration check').note, /Missing resource mapping/); }
    }
});

function hostNuma() {
    return {node: 'node2', schema: 1, supports2: 1, supports1024: 1, nodes: [
        {id: 0, vfs: 0, pages1024: {free: 32, total: 32}, pages2: {free: 6144, total: 8192}},
        {id: 1, vfs: 1, pages1024: {free: 3, total: 8}, pages2: {free: 2048, total: 4096}}]};
}

function numaResult(config, data = hostNuma(), draft = {memory: 12288}) {
    const input = destinationData();
    Object.assign(input[1][0], {numa: 1, hugepages: '1024', sockets: 2}, config);
    Object.assign(input[0][0], input[1][0]);
    Object.assign(input[2][0], input[1][0]);
    input[1][9] = data;
    const rows = load().V.project(guest, ...input, draft, 'node2');
    assert.doesNotMatch(JSON.stringify(rows), /private|0000:12/);
    return byGroup(rows, 'Destination check');
}

test('automatic page demand names the limiting host node without pooling free pages or promising VF availability', () => {
    const rows = numaResult({});
    assert.equal(row(rows, 'NUMA 1').current, '1');
    assert.equal(row(rows, 'NUMA 0 · 1024 MiB').current, '6 / 32');
    assert.equal(row(rows, 'NUMA 1 · 1024 MiB').current, '6 / 3');
    assert.match(row(rows, 'NUMA 1 · 1024 MiB').note, /Shortfall: 3072 MiB.*placement/);
    assert.equal(row(rows, 'node2').current, 'Not verified');
    assert.equal(row(numaResult({}, hostNuma(), {sockets: 1}), 'NUMA 0 · 1024 MiB').current, '8 / 32');
});

test('explicit bindings charge each guest chunk once and choose any by alignment before aggregation', () => {
    const config = {hugepages: 'any', numa0: 'cpus=0-1,hostnodes=1,memory=4096,policy=bind',
        numa1: 'cpus=2-3,hostnodes=1,memory=8192,policy=preferred'};
    assert.equal(row(numaResult(config), 'NUMA 1 · 1024 MiB').current, '12 / 3');
    const data = hostNuma();
    data.supports1024 = 0;
    for (const node of data.nodes) { delete node.pages1024; }
    assert.equal(row(numaResult(config, data), 'NUMA 1 · 2 MiB').current, '6144 / 2048');
    config.numa0 = 'hostnodes=1,memory=4608';
    config.numa1 = 'hostnodes=1,memory=7680';
    assert.equal(row(numaResult(config), 'NUMA 1 · 2 MiB').current, '6144 / 2048');
    const mismatch = numaResult(config, hostNuma(), {memory: 8192});
    assert.equal(row(mismatch, 'Huge pages').current, 'Blocked');
    assert.equal(row(mismatch, 'node2').current, 'Blocked');
    assert.equal(row(numaResult({numa: 0}), 'Huge pages').current, 'Blocked');
    assert.equal(row(numaResult({sockets: 5}), 'Huge pages').current, 'Blocked');
    assert.equal(row(numaResult({numa0: 'hostnodes=4,memory=12288'}), 'NUMA 4 · 1024 MiB').current, 'Blocked');
});

test('ambiguous, denied and unsupported NUMA evidence never falls back to another host or leaks config', () => {
    for (const data of [null, {...hostNuma(), node: 'private'}, {...hostNuma(), schema: 2},
        {...hostNuma(), nodes: [{id: 1}, {id: 1}]}]) {
        assert.equal(row(numaResult({}, data), 'Host NUMA nodes').current, 'Not verified');
    }
    for (const config of [{numa0: 'hostnodes=0-1,memory=12288'}, {hotplug: 'disk,memory'},
        {numa0: 'hostnodes=0,memory=12288,hostnodes=1'}, {numa0: 'private'}, {hugepages: ['1024']}]) {
        assert.equal(row(numaResult(config), 'Huge pages').current, 'Not verified');
    }
    const data = hostNuma();
    data.nodes[1].vfs = '0000:12:00.0';
    data.nodes[1].pages1024.free = 99;
    assert.equal(row(numaResult({}, data), 'NUMA 1 · 1024 MiB').current, 'Not verified');
    delete data.supports1024;
    assert.equal(row(numaResult({hugepages: 'any'}, data), 'Huge pages').current, 'Not verified');
});

function proposal(settings = {}, change = () => {}, lang = 'en') {
    const {S, requests} = load(lang);
    const draft = {...S.vmCreate.profiles.win11, pool: 'lab', storage: 'local-lvm-thin-pool',
        bridge: 'vmbr0', vlan: '120', ...settings};
    let rows, error, calls = 0;
    S.vmCreate.read('pve1', draft, (value, message) => { rows = value; error = message; calls++; });
    const seen = new Map();
    for (const [i, request] of requests.entries()) {
        assert.ok(i < 16 && requests.length - i <= 4);
        assert.equal(request.method, 'GET');
        assert.equal(request.timeout, 8000);
        assert.ok(!request.params && !request.jsonData);
        const url = new URL(request.url, 'https://example.invalid');
        const data = answer('GET', url.pathname, url.searchParams);
        const n = (seen.get(request.url) || 0) + 1;
        seen.set(request.url, n);
        if (!change(request, data, n)) { ok(request, data); }
    }
    assert.equal(calls, 1);
    assert.doesNotMatch(JSON.stringify({rows, error}), /private|secret|wwid|vm-101-/);
    return {rows, error, urls: requests.map(r => r.url)};
}

test('node planner checks an editable new guest without reading a source VM or reserving an ID', () => {
    for (const lang of ['en', 'ru']) {
        const {rows, urls} = proposal({}, undefined, lang);
        assert.equal(row(rows, 'VMID').current, '305');
        assert.equal(row(rows, 'scsi0').current, '80 GiB');
        assert.ok(rows.some(r => r.current === 'Windows 11'));
        assert.ok(rows.some(r => r.current === 'vmbr0 · VLAN 120'));
        assert.ok(rows.some(r => r.current === '90112 MiB'));
        assert.ok(rows.some(r => r.current === '8192 / 89088'));
        assert.ok(urls.includes('/cluster/nextid?vmid=305'));
        assert.equal(urls.filter(url => url === '/nodes').length, 2);
        assert.equal(urls.filter(url => url === '/storage').length, 2);
        assert.doesNotMatch(urls.join(' '), /qemu|win11|vmbr0|8192|virtio|VLAN|password/);
        if (lang === 'en') {
            assert.equal(row(rows, 'VM.Allocate').current, 'Granted');
            assert.equal(row(rows, 'Datastore.AllocateSpace').current, 'Granted');
            assert.equal(row(rows, 'pve1').current, 'Review');
        }
    }
});

test('only the final native check can confirm a proposed VMID, including late collisions', () => {
    for (const [mode, expected] of [['occupied', 'VMID already in use'], ['rejected', 'VMID rejected by PVE'],
        ['denied', 'No ID reserved'], ['wrong', 'No ID reserved']]) {
        const {rows, urls} = proposal({vmid: '543'}, req => {
            if (!req.url.startsWith('/cluster/nextid?')) { return; }
            if (mode === 'wrong') { ok(req, 544); }
            else { req.failure({status: 200, result: {success: 0, status: mode === 'denied' ? 403 : 400,
                errors: {vmid: mode === 'occupied' ? 'guest ID 543 is already in use' : 'private'}}}); }
            return true;
        });
        assert.ok(!urls.includes('/cluster/nextid'));
        assert.equal(row(rows, 'VMID').note, expected);
        assert.equal(row(rows, 'pve1').current, ['denied', 'wrong'].includes(mode) ? 'Review' : 'Blocked');
    }
});

test('new guest profiles contain no identity and reject unsafe proposals before the first read', () => {
    const {S, requests} = load(), C = S.vmCreate;
    for (const profile of Object.values(C.profiles)) {
        assert.ok(C.parse(profile));
        assert.ok(!['vmid', 'pool', 'storage', 'bridge', 'mac', 'uuid', 'hostpci0'].some(k => k in profile));
    }
    for (const bad of [{vmid: '99'}, {vmid: '300?x=1'}, {args: 'private'}, {pool: '../a'},
        {memory: '1.5'}, {cores: 0}, {pages: ['any']}, {bridge: '', vlan: '1'}, {vlan: '4095'},
        {storage: 'local:private'}, {hostpci0: 'private'}, {mac: 'private'}, {uuid: 'private'}]) {
        assert.equal(proposal(bad).urls.length, 0);
    }
    C.read('../node', C.profiles.linux, rows => assert.equal(rows, null));
    assert.equal(requests.length, 0);
});

test('node and ACL rechecks discard unavailable observations including storage aliases', () => {
    const offline = proposal({}, (req, data) => { if (req.url === '/nodes') { data[0].status = 'offline'; } });
    assert.equal(offline.rows, null);
    assert.ok(!offline.urls.some(u => u.startsWith('/nodes/')));
    const moved = proposal({}, (req, data, n) => { if (req.url === '/nodes' && n === 2) { data.shift(); } });
    assert.equal(moved.rows, null);
    const stale = proposal({}, (req, data, n) => {
        if (req.url === '/storage' && n === 2) { data.forEach(r => { r.digest = 'c'.repeat(40); }); }
        if (req.url === '/pools' || req.url.startsWith('/nodes/') || req.url.startsWith('/access/')) {
            req.failure({status: 403, message: 'private'});
            return true;
        }
    });
    assert.equal(row(stale.rows, 'Disk storage').current, 'Not verified');
    assert.equal(row(stale.rows, 'Host NUMA nodes').note, 'No permission');
    assert.doesNotMatch(JSON.stringify(stale.rows), /local-lvm|90112|vmbr0|lab|Granted/);
});

test('sizing reuses per-node budgets, distinguishes shortfalls and blocks explicit conflicts', () => {
    const input = {numa: 'on', pages: '1024', sockets: 2, memory: 12288, disk: 128};
    const {rows} = proposal(input, (req, data) => {
        if (req.url.endsWith('/numa-memory')) { data.nodes = hostNuma().nodes; }
    });
    assert.match(row(rows, 'NUMA 1 · 1024 MiB').note, /3072 MiB/);
    assert.match(row(rows, 'Reported free space').note, /40960 MiB/);
    assert.equal(row(rows, 'pve1').current, 'Review');
    for (const changed of [{firmware: 'seabios'}, {tpm: 'off'}, {pages: '2', numa: 'off'}, {disk: 32}]) {
        assert.equal(row(proposal(changed).rows, 'pve1').current, 'Blocked');
    }
    const blocked = proposal({}, (req, data) => {
        if (req.url === '/storage') { data[0].nodes = 'other'; }
        if (req.url.includes('/network?')) { data[0].active = 0; }
    });
    assert.equal(row(blocked.rows, 'Disk storage').blocked, true);
    assert.equal(row(blocked.rows, 'Network bridge').blocked, true);
});

test('explicit shared LVM base triggers passive SAN comparison only for a visible connection', () => {
    for (const visible of [true, false]) {
        const {rows, urls} = proposal({}, (req, data) => {
            if (req.url === '/storage') {
                data[0].type = 'lvm';
                data[0].base = (visible ? 'san-rdma-01' : 'secret') + ':private-ref';
            }
            if (req.url.includes('/storage-paths?')) { data.slice(1).forEach(r => { r.state = 'missing'; }); }
        });
        assert.equal(urls.some(u => u.includes('/storage-paths?compare=1')), visible);
        if (visible) { assert.equal(row(rows, 'pve1').current, 'Blocked'); }
        else { assert.equal(row(rows, 'Storage connection').current, 'Not verified'); }
    }
});

test('cancelled or timed out creation proposals never display a late result', () => {
    for (const timeout of [true, false]) {
        const {S, requests, timers} = load();
        const calls = [];
        const stop = S.vmCreate.read('pve1', S.vmCreate.profiles.linux, (...args) => calls.push(args));
        if (timeout) { [...timers.values()][0].run(); } else { stop(); }
        for (const req of requests) { ok(req, []); }
        assert.equal(requests.length, 2);
        assert.equal(calls.length, timeout ? 1 : 0);
        if (timeout) { assert.equal(calls[0][1], 'Timed out'); }
    }
});
