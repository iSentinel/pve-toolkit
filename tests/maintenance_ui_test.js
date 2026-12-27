/* Check the page "Maintenance check" of a node with made-up answers. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const core = require('./core_ui_source');
const i18n = require('./i18n_runtime');
const ui = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui');
const attention = fs.readFileSync(path.join(ui, 'suite-attention.js'), 'utf8');
const russian = JSON.parse(fs.readFileSync(path.join(ui, 'i18n-ru.json'), 'utf8'));
const GIB = 2 ** 30, DAY = 86400;
const plain = value => JSON.parse(JSON.stringify(value));

// Load the Core files with stand-ins for ExtJS and PVE. "answers" gives the
// data for one address, or a number for an HTTP error.
function load(answers = () => 595) {
    const asked = [];
    const window = {setTimeout() {}, clearTimeout() {}};
    const each = (rows, run) => rows.forEach(run);
    const Ext = {define() {}, defer: run => run(), isArray: Array.isArray, String: {htmlEncode: text => text.replace(/</g, '&lt;')},
        Array: {each, map: (rows, run) => rows.map(run), filter: (rows, run) => rows.filter(run)},
        Object: {each: (object, run) => Object.keys(object).forEach(key => run(key, object[key])), getKeys: Object.keys}};
    const Proxmox = {NodeName: 'a', defaultLang: 'en', Utils: {API2Request(request) {
        asked.push(request);
        const data = answers(request.url);
        if (typeof data === 'number') { request.failure({status: data, htmlStatus: 'error ' + data}); }
        else { request.success({result: {data}}); }
    }}};
    vm.runInNewContext(i18n + core + attention, {window, Ext, Proxmox, performance, gettext: String,
        get PVEToolkitI18n() { return window.PVEToolkitI18n; }});
    return {S: window.PVEToolkit, M: window.PVEToolkit.maintenance, asked};
}

const codes = lines => Array.from(lines, line => line.code);
const member = (name, online = 1) => ({type: 'node', name, online});
const cluster = (...members) => [{type: 'cluster', quorate: 1, nodes: members.length}, ...members];
const votes = (...names) => names.map(name => ({node: name, name, quorum_votes: '1'}));
const quorum = (quorate = 1) => ({type: 'quorum', id: 'quorum', node: 'a', quorate});
const NO_DEVICE = {configured: false};
const service = (sid, node, more) => ({type: 'service', sid, node, state: 'started', crm_state: 'started', request_state: 'started', ...more});

test('the quorum counts the votes that stay without the node', () => {
    const {M} = load();
    const run = (status, list, ha = [quorum()]) => plain(M.quorumLines('a', {status, votes: list, qdevice: {}, saved: NO_DEVICE, ha}));
    const two = [cluster(member('a'), member('b')), votes('a', 'b')];
    const three = [cluster(member('a'), member('b'), member('c')), votes('a', 'b', 'c')];
    assert.deepEqual(codes(run([{...member('a'), nodeid: 0}], [])), ['standalone']);
    assert.deepEqual(codes(run([{type: 'cluster', quorate: 0, nodes: 1}, member('a')], votes('a'), [])), ['quorum_lost']);
    assert.deepEqual(run(...three).map(line => [line.code, line.value]), [['quorum_kept', 'votes left: 2, needed: 2']]);
    // Without HA the guests of the other node go on, so this is no stop sign.
    assert.deepEqual(run(...two).map(line => [line.code, line.severity]), [['quorum_loss', 'warning']]);
    assert.deepEqual(run(...two, [quorum(), service('vm:1', 'b')]).map(line => [line.code, line.severity]), [['quorum_ha', 'critical']]);
    const down = run(cluster(member('a'), member('b'), member('c', 0)), votes('a', 'b', 'c'));
    assert.deepEqual(down.map(line => [line.code, line.items]), [['nodes_offline', ['c']], ['quorum_loss', []]]);
    // One node may have more votes than the others.
    const strong = [{name: 'a', quorum_votes: 1}, {name: 'b', quorum_votes: 2}];
    assert.deepEqual(codes(run(two[0], strong)), ['quorum_kept']);
});

test('an incomplete answer about the cluster proves nothing', () => {
    const {M} = load();
    const run = (status, list = votes('a', 'b')) => codes(M.quorumLines('a', {status, votes: list, qdevice: {}, saved: NO_DEVICE, ha: [quorum()]}));
    const whole = cluster(member('a'), member('b'));
    for (const status of [[], [member('b')], [member('a'), member('b')], whole.slice(0, 2), [whole[0]],
        [member('a')], [{...member('a'), nodeid: 1}], [whole[0], member('a'), member('b', null)], [whole[0], member('a'), member('b', 'yes')],
        [{...whole[0], quorate: undefined}, ...whole.slice(1)], [{...whole[0], quorate: 'no'}, ...whole.slice(1)],
        [whole[0], member('b'), member('b')], [{type: 'cluster', quorate: 1}, member('a')]]) {
        assert.deepEqual(run(status), ['unread'], JSON.stringify(status));
    }
    for (const list of [[], votes('a'), votes('a', 'c'), votes('a', 'a'), [...votes('a'), {name: 'b', quorum_votes: 'x'}],
        [...votes('a'), {name: 'b', quorum_votes: -1}]]) {
        assert.deepEqual(run(whole, list), ['unread'], JSON.stringify(list));
    }
    // Corosync counts one vote if the setting is missing.
    assert.deepEqual(run(cluster(member('a'), member('b'), member('c')), ['a', 'b', 'c'].map(name => ({name}))), ['quorum_kept']);
});

test('a right without propagation does not cover the objects below', async () => {
    const {M} = load();
    for (const value of [0, '0', undefined]) {
        assert.equal(M.allowed({'/vms': {'VM.Audit': value}}, '/vms', 'VM.Audit'), false);
        const vms = await run({'/access/permissions': {'/vms': {'VM.Audit': value, 'VM.Backup': 1}, '/storage': {'Datastore.AllocateSpace': 1}, '/nodes': {'Sys.Audit': 1}}});
        assert.ok(byCheck(vms)['Running guests'].includes('guests_hidden'));
        const storage = await run({'/access/permissions': {'/vms': {'VM.Audit': 1, 'VM.Backup': 1}, '/storage': {'Datastore.AllocateSpace': value}, '/nodes': {'Sys.Audit': 1}}});
        assert.deepEqual(byCheck(storage).Backups, ['backup_hidden']);
    }
    // On the object itself the right counts, with or without propagation.
    assert.equal(M.allowed({'/nodes/a': {'Sys.Audit': 0}}, '/nodes', 'Sys.Audit', 'a'), true);
});

test('a module missing in the list is not taken as not installed', async () => {
    const lines = await run({'/nodes/a/toolkit/modules': {modules: [{id: 'sriov', installed: false, state: 'absent'}]}});
    assert.deepEqual([byCheck(lines)['SR-IOV'], byCheck(lines)['Power Management']], [['not_installed'], ['unread']]);
});

test('a QDevice votes only while it is connected', () => {
    const {M} = load();
    const status = cluster(member('a'), member('b'));
    const run = (qdevice, saved) => codes(M.quorumLines('a', {status, votes: votes('a', 'b'), qdevice, saved, ha: [quorum()]}));
    assert.deepEqual(run({State: 'Connected', Algorithm: 'Fifty-Fifty split'}), ['quorum_kept']);
    assert.deepEqual(run({State: 'Connect failed', Algorithm: 'Fifty-Fifty split'}), ['qdevice_offline', 'quorum_loss']);
    assert.deepEqual(run({State: 'Connected', Algorithm: 'LMS'}), ['quorum_kept']);
    assert.deepEqual(run({State: 'Connected', Algorithm: 'new'}), ['qdevice_unknown']);
});

test('a stopped service of the QDevice is not taken for a cluster without one', () => {
    const {M} = load();
    const run = (names, saved) => codes(M.quorumLines('a', {status: cluster(...names.map(name => member(name))), votes: votes(...names),
        qdevice: {}, saved, ha: [quorum()]}));
    const three = ['a', 'b', 'c'], lms = {configured: true, algorithm: 'lms'};
    assert.deepEqual(run(three, NO_DEVICE), ['quorum_kept']);
    assert.deepEqual(run(three, lms), ['qdevice_offline', 'quorum_loss']);
    assert.deepEqual(run([...three, 'd', 'e'], lms), ['qdevice_offline', 'quorum_loss']);
    assert.deepEqual(run([...three, 'd'], {configured: true, algorithm: 'ffsplit'}), ['qdevice_offline', 'quorum_kept']);
    // Without a clear answer about corosync.conf nothing is claimed.
    for (const saved of [undefined, null, {}, {configured: true}, {configured: true, algorithm: 'new'}]) {
        assert.deepEqual(run(three, saved), ['qdevice_unknown'], JSON.stringify(saved));
    }
});

test('the current quorum of the HA state wins over the older one', () => {
    const {M} = load();
    const run = (quorate, ha) => codes(M.quorumLines('a', {status: [{type: 'cluster', quorate, nodes: 3}, member('a'), member('b'), member('c')],
        votes: votes('a', 'b', 'c'), qdevice: {}, saved: NO_DEVICE, ha}));
    assert.deepEqual(run(1, [quorum(0)]), ['quorum_lost']);
    assert.deepEqual(run(0, [quorum(1)]), ['quorum_kept']);
    assert.deepEqual([run(1, null), run(1, []), run(1, [quorum(null)])], [['unread'], ['unread'], ['unread']]);
    assert.deepEqual([run(0, null), run(0, [])], [['quorum_lost'], ['quorum_lost']]);
});

test('HA resources of the node follow its maintenance mode and the shutdown policy', () => {
    const {M} = load();
    const run = (rows, options = {}) => plain(M.haLines('a', rows, options)).map(line => [line.code, line.items]);
    const own = service('vm:1', 'a'), manager = {type: 'lrm', node: 'a', 'maintenance-requested': 1};
    const stopped = [service('vm:2', 'a', {request_state: 'stopped'}), service('vm:3', 'a', {request_state: 'disabled'}),
        service('vm:4', 'a', {state: 'ignored'}), service('vm:5', 'b')];
    assert.deepEqual(run(stopped), [['ha_none', []]]);
    assert.deepEqual(run([own]), [['ha_stops', ['vm:1']]]);
    assert.deepEqual(run([own], {ha: {shutdown_policy: 'conditional'}}), [['ha_stops', ['vm:1']]]);
    assert.deepEqual(run([own], {ha: {shutdown_policy: 'migrate'}}), [['ha_moves', ['vm:1']]]);
    assert.deepEqual(run([own, manager]), [['ha_waiting', ['vm:1']]]);
    assert.deepEqual(run([manager]), [['ha_maintenance', []]]);
    const disarmed = [own, {type: 'fencing', 'armed-state': 'disarmed'}];
    assert.deepEqual(run(disarmed), [['ha_disarmed', ['vm:1']]]);
    assert.deepEqual([M.haActive([own]), M.haActive(stopped.slice(0, 3)), M.haActive(disarmed)], [true, false, false]);
    assert.deepEqual(run([service('vm:9', 'b', {crm_state: 'error'})]), [['ha_error', ['vm:9']], ['ha_none', []]]);
});

test('each running guest is judged by what PVE says about its migration', () => {
    const {M} = load();
    const qemu = {type: 'qemu', vmid: 7}, lxc = {type: 'lxc', vmid: 8};
    const answer = more => ({not_allowed_nodes: {}, local_disks: [], local_resources: [], ...more});
    const code = (more, others = ['b', 'c']) => M.guestCode(qemu, answer(more), others);
    assert.equal(code({}), 'guests_free');
    assert.equal(code({local_disks: [{volid: 'local:vm-7-disk-0'}]}), 'guests_disks');
    assert.equal(code({local_resources: ['hostpci0']}), 'guests_device');
    assert.equal(code({local_resources: ['hostpci0'], 'mapped-resource-info': {hostpci0: {}}}), 'guests_device');
    assert.equal(code({local_resources: ['hostpci0'], 'mapped-resource-info': {hostpci0: {'live-migration': 1}}}), 'guests_free');
    assert.equal(code({local_disks: [{volid: 'local:iso/a.iso', cdrom: 1}]}), 'guests_device');
    assert.equal(code({local_disks: [{volid: 'local:vm-7-cloudinit', cdrom: 1}]}), 'guests_disks');
    // A storage that is missing there does not stop a move, a device does.
    const refused = {b: {unavailable_storages: ['x']}, c: {'unavailable-resources': ['hostpci0']}};
    assert.equal(code({not_allowed_nodes: refused}), 'guests_storage');
    assert.equal(M.RULES.guests_storage[0], 'unknown');
    assert.equal(code({not_allowed_nodes: refused}, ['b', 'd']), 'guests_free');
    assert.equal(code({not_allowed_nodes: refused}, ['c']), 'guests_no_target');
    assert.equal(M.guestCode(lxc, {'not-allowed-nodes': {}}, ['b']), 'guests_container');
    assert.equal(M.guestCode(lxc, {'not-allowed-nodes': {b: {'blocking-ha-resources': [{}]}}}, ['b']), 'guests_no_target');
    for (const broken of [null, {}, {not_allowed_nodes: {}}]) { assert.equal(M.guestCode(qemu, broken, ['b']), 'guests_unread'); }
    const rows = [{guest: {...qemu, name: 'mail'}, answer: answer()}, {guest: lxc, answer: null}];
    assert.deepEqual(plain(M.guestLines('a', rows, ['b'])).map(line => [line.code, line.items]),
        [['guests_free', ['7 (mail)']], ['guests_unread', ['8']]]);
    assert.deepEqual(codes(M.guestLines('a', rows, [])), ['guests_alone']);
    assert.deepEqual(codes(M.guestLines('a', [], ['b'])), ['guests_none']);
});

test('the memory of the other nodes must hold all guests and the largest one', () => {
    const {M} = load();
    const guests = (...sizes) => sizes.map(size => ({maxmem: size * GIB}));
    const node = (used, all = 16) => ({mem: used * GIB, maxmem: all * GIB});
    assert.deepEqual(codes(M.memoryLines('a', guests(4, 4), [node(8)])), ['memory_ok']);
    assert.deepEqual(codes(M.memoryLines('a', guests(4, 8), [node(8)])), ['memory_short']);
    assert.deepEqual(codes(M.memoryLines('a', guests(12), [node(8), node(8)])), ['memory_largest']);
    assert.deepEqual(codes(M.memoryLines('a', guests(4), [{maxmem: 1}])), ['unread']);
    assert.deepEqual([M.memoryLines('a', [], [node(1)]).length, M.memoryLines('a', guests(1), []).length], [0, 0]);
});

test('running tasks and locked guests are listed, ended tasks and consoles are not', () => {
    const {M} = load();
    const tasks = [{type: 'vzdump', id: '7'}, {type: 'aptupdate', id: ''}, {type: 'qmstart', id: '7', endtime: 5}, {type: 'vncproxy', id: '7'}];
    const lines = plain(M.taskLines('a', tasks, [{vmid: 7, lock: 'backup'}, {vmid: 8}]));
    assert.deepEqual(lines.map(line => [line.code, line.items]), [['tasks_running', ['vzdump 7', 'aptupdate']], ['guests_locked', ['7: backup']]]);
    assert.deepEqual(codes(M.taskLines('a', tasks.slice(2), [])), ['tasks_none']);
});

test('only the newest backup of a guest counts', () => {
    const {M} = load();
    const now = 1000 * DAY, row = (vmid, days, state) => ({vmid, ctime: now - days * DAY, ...(state && {verification: {state}})});
    const run = (guests, rows) => plain(M.backupLines('a', guests.map(vmid => ({vmid})), rows, now, true)).map(line => [line.code, line.items]);
    assert.deepEqual(run([1, 2], [row(1, 30, 'failed'), row(1, 1, 'ok'), row(2, 7)]), [['backup_ok', []]]);
    assert.deepEqual(run([1, 2, 3], [row(1, 20), row(2, 1, 'failed')]),
        [['backup_missing', ['3']], ['backup_old', ['1: 20 days']], ['backup_failed', ['2']]]);
    assert.deepEqual(run([], []), [['backup_none', []]]);
});

test('missing data never looks like a free way', () => {
    const {M} = load();
    const verdict = (...severities) => M.verdict(severities.map(severity => ({severity}))).state;
    assert.equal(verdict('ok', 'info'), 'Healthy');
    assert.equal(verdict('ok', 'unknown'), 'Partial');
    assert.equal(verdict('unknown', 'unknown'), 'Unknown');
    assert.equal(verdict('warning', 'unknown'), 'Action required');
    assert.equal(verdict('critical', 'unknown'), 'Degraded');
    assert.equal(M.verdict([{severity: 'info', incomplete: true}, {severity: 'ok'}]).state, 'Partial');
    // The UPS page could not be asked: PVE Toolkit knows nothing about it.
    assert.equal(M.fromAlert('a', {code: 'ups_page', severity: 'info', resource: 'a'}).incomplete, true);
    assert.equal(M.fromAlert('a', {code: 'sriov_reboot', severity: 'warning', resource: 'a'}).severity, 'info');
});

// Answers of a healthy cluster of three nodes with one VM on node "a".
function healthy(changes = {}) {
    const now = Date.now() / 1000;
    const node = name => ({type: 'node', node: name, status: 'online', mem: GIB, maxmem: 64 * GIB});
    const data = {
        '/cluster/resources': [node('a'), node('b'), node('c'), {type: 'qemu', vmid: 7, node: 'a', status: 'running', maxmem: GIB},
            {type: 'qemu', vmid: 9, node: 'a', status: 'stopped', template: 1}, {type: 'qemu', vmid: 8, node: 'b', status: 'running'}],
        '/access/permissions': {'/vms': {'VM.Audit': 1, 'VM.Backup': 1}, '/storage': {'Datastore.AllocateSpace': 1}, '/nodes': {'Sys.Audit': 1}},
        '/cluster/status': cluster(member('a'), member('b'), member('c')), '/cluster/config/nodes': votes('a', 'b', 'c'),
        '/cluster/config/qdevice': {}, '/cluster/ha/status/current': [quorum()], '/cluster/options': {},
        '/nodes/a/toolkit/node-capabilities': {node: 'a', qdevice: NO_DEVICE},
        '/nodes/a/qemu/7/migrate': {not_allowed_nodes: {}, local_disks: [], local_resources: []},
        '/nodes/a/tasks?source=active&limit=500': [], '/nodes/a/storage?content=backup&enabled=1': [{storage: 'pbs', active: 1}],
        '/nodes/a/storage/pbs/content?content=backup': [{vmid: 7, ctime: now - DAY}],
        '/cluster/san/status': {nodes: {a: {state: 'ok'}, b: {state: 'ok'}, c: {state: 'ok'}}, luns: []},
        '/nodes/a/toolkit/modules': {modules: [{id: 'sriov', installed: true, ready: true}, {id: 'ups', installed: false, state: 'absent'}]},
        '/nodes/a/toolkit/sriov/attention': {data: {node: 'a', reboot: {required: false}, restore: {service: {observation: 'completed'}, runtime_drift: []}}},
        '/nodes/a/toolkit/sriov/adapters': {data: [{pci: '0000:01:00.0', current_vfs: 4, persisted: {vf_count: 4}}]}, ...changes};
    return load(url => url in data ? data[url] : 501);
}
const byCheck = lines => lines.reduce((all, line) => ({...all, [line.check]: [...(all[line.check] || []), line.code]}), {});
const run = async changes => { const {S} = healthy(changes); return Array.from(await S.loadMaintenance('a', () => true)); };

test('a healthy node passes every check, and nothing is changed', async () => {
    const {S, M, asked} = healthy();
    const lines = await S.loadMaintenance('a', () => true);
    assert.deepEqual(byCheck(lines), {Quorum: ['quorum_kept'], 'High availability': ['ha_none'], 'Running guests': ['guests_free'],
        'Memory of the other nodes': ['memory_ok'], Tasks: ['tasks_none'], Backups: ['backup_ok'], 'SAN paths': ['san_none'],
        'SR-IOV': ['sriov_ok'], 'Power Management': ['not_installed']});
    assert.equal(M.verdict(lines).state, 'Healthy');
    assert.ok(asked.every(request => request.method === 'GET'));
});

test('a refused or failed request only takes away its own check', async () => {
    const lines = await run({'/cluster/status': 403, '/cluster/ha/status/current': 500, '/nodes/a/qemu/7/migrate': 500,
        '/nodes/a/tasks?source=active&limit=500': {}, '/nodes/a/storage/pbs/content?content=backup': 596, '/nodes/a/toolkit/modules': 595});
    assert.deepEqual(byCheck(lines), {Quorum: ['forbidden'], 'High availability': ['unread'], 'Running guests': ['guests_unread'],
        'Memory of the other nodes': ['memory_ok'], Tasks: ['unread'], Backups: ['backup_unread'], 'SAN paths': ['san_none'],
        'SR-IOV': ['unread'], 'Power Management': ['unread']});
    // Without the state of HA the worse case of a lost quorum is shown.
    const two = await run({'/cluster/ha/status/current': 500, '/cluster/config/nodes': votes('a', 'b'), '/cluster/status': cluster(member('a'), member('b'))});
    assert.deepEqual(byCheck(two).Quorum, ['quorum_ha']);
});

test('a second failed request does not hide what is known already', async () => {
    const state = async changes => { const {S, M} = healthy(changes); const lines = Array.from(await S.loadMaintenance('a', () => true)); return [byCheck(lines), M.verdict(lines).state]; };
    const ha = '/cluster/ha/status/current';
    for (const url of ['/cluster/status', '/cluster/config/nodes', '/cluster/config/qdevice']) {
        const [found, result] = await state({[ha]: [quorum(0)], [url]: 500});
        assert.deepEqual([found.Quorum, result], [['quorum_lost', 'unread'], 'Degraded'], url);
        assert.deepEqual((await state({[url]: 500}))[0].Quorum, ['unread'], url);
    }
    const offline = await state({'/cluster/status': cluster(member('a'), member('b'), member('c', 0)), '/cluster/config/nodes': 500, '/cluster/config/qdevice': 500});
    assert.deepEqual(offline[0].Quorum, ['nodes_offline', 'unread']);
    const recovery = {'/nodes/a/toolkit/sriov/attention': {data: {node: 'a', reboot: {required: true, manual_recovery_required: true},
        restore: {service: {observation: 'completed'}, runtime_drift: []}}}};
    for (const answer of [500, {data: 'x'}]) {
        const [found, result] = await state({...recovery, '/nodes/a/toolkit/sriov/adapters': answer});
        assert.deepEqual([found['SR-IOV'], result], [['sriov_recovery', 'unread'], 'Degraded']);
    }
    const options = await state({[ha]: [quorum(), service('vm:7', 'a'), service('vm:9', 'b', {crm_state: 'error'})], '/cluster/options': 500});
    assert.deepEqual(options[0]['High availability'], ['ha_error', 'unread']);
});

test('a guest without a known state is not taken for a stopped one', async () => {
    const node = name => ({type: 'node', node: name, status: 'online', mem: GIB, maxmem: 64 * GIB});
    const known = {type: 'qemu', vmid: 5, node: 'a', status: 'running', maxmem: GIB};
    for (const status of ['unknown', undefined]) {
        const lost = {type: 'qemu', vmid: 7, node: 'a', status, maxmem: GIB};
        const {S, M, asked} = healthy({'/cluster/resources': [node('a'), node('b'), known, lost],
            '/nodes/a/qemu/5/migrate': {not_allowed_nodes: {}, local_disks: [], local_resources: []}});
        const lines = Array.from(await S.loadMaintenance('a', () => true)), found = byCheck(lines);
        assert.deepEqual(found['Running guests'], ['guests_state', 'guests_free']);
        assert.deepEqual(found['Memory of the other nodes'], ['guests_state']);
        assert.deepEqual(plain(lines.find(line => line.code === 'guests_state').items), ['7']);
        assert.ok(asked.some(request => request.url.endsWith('/qemu/5/migrate')));
        assert.notEqual(M.verdict(lines).state, 'Healthy');
        const alone = await run({'/cluster/resources': [node('a'), node('b'), lost]});
        assert.deepEqual(byCheck(alone)['Running guests'], ['guests_state']);
    }
});

test('a user who does not see everything is told so', async () => {
    const lines = await run({'/access/permissions': {'/vms/7': {'VM.Audit': 1}, '/nodes/a': {'Sys.Audit': 0}}, '/cluster/resources': [
        {type: 'node', node: 'a', status: 'online'}, {type: 'node', node: 'b', status: 'online', mem: 1, maxmem: GIB}]});
    const found = byCheck(lines);
    assert.deepEqual(found['Running guests'], ['guests_hidden']);
    assert.deepEqual(found['Memory of the other nodes'], ['guests_hidden']);
    assert.deepEqual(found.Backups, ['backup_hidden']);
    assert.deepEqual(found.Tasks, ['tasks_none']);
});

test('backups that the user may not see are not called missing', async () => {
    const hidden = {'/access/permissions': {'/vms': {'VM.Audit': 1}, '/nodes': {'Sys.Audit': 1}}, '/nodes/a/storage/pbs/content?content=backup': []};
    assert.deepEqual(byCheck(await run(hidden)).Backups, ['backup_unseen', 'backup_hidden']);
    const all = await run({'/nodes/a/storage/pbs/content?content=backup': []});
    assert.deepEqual(byCheck(all).Backups, ['backup_missing']);
});

test('a volume that PVE does not manage and a node without adapters are named', async () => {
    const lines = await run({'/nodes/a/toolkit/sriov/adapters': {data: []},
        '/cluster/san/status': {nodes: {a: {state: 'ok', 'other-maps': 1}, b: {state: 'ok'}, c: {state: 'ok'}}, luns: []}});
    assert.deepEqual([byCheck(lines)['SAN paths'], byCheck(lines)['SR-IOV']], [['san_other'], ['sriov_none']]);
    assert.deepEqual(plain(lines.find(line => line.code === 'san_other').items), ['a: 1']);
});

test('virtual functions without saved settings and lost SAN paths are found', async () => {
    const report = {state: 'degraded', 'paths-active': 1, 'paths-total': 2};
    const lines = await run({'/nodes/a/toolkit/sriov/adapters': {data: [{pci: '0000:01:00.0', iface: 'eth0', current_vfs: 4, persisted: null}]},
        '/cluster/san/status': {nodes: {a: {state: 'ok'}, b: {state: 'ok'}, c: {state: 'ok'}}, luns: [{wwid: 'w', name: 'lun', nodes: {b: report}}]}});
    const unsaved = lines.find(line => line.code === 'sriov_unsaved');
    assert.deepEqual(plain(unsaved.items), ['0000:01:00.0 (eth0)']);
    const {M} = load();
    const path = lines.find(line => line.check === 'SAN paths');
    assert.equal(M.resultText(path), 'Some paths to this SAN volume do not work (1 / 2): lun, b');
});

// The NVMe/RDMA and iSER storages of PVE Toolkit: PVE lists none of their paths.
const RDMA = [{storage: 'rdma', type: 'pvetk-nvme-rdma', shared: 1}];
const SEES_STORAGES = {'/vms': {'VM.Audit': 1, 'VM.Backup': 1}, '/storage': {'Datastore.AllocateSpace': 1, 'Datastore.Audit': 1}, '/nodes': {'Sys.Audit': 1}};
const paths = (...states) => states.map((state, index) => ({storage: 'rdma', type: 'pvetk-nvme-rdma', portal: '192.0.2.' + index + ':4420', state}));
const live = Object.fromEntries(['a', 'b', 'c'].map(node => ['/nodes/' + node + '/toolkit/storage-paths', paths('live', 'live')]));
const rdma = changes => run({'/storage': RDMA, '/access/permissions': SEES_STORAGES, ...live, ...changes});
const sanCheck = lines => lines.filter(line => line.check === 'SAN paths').map(line => [line.code, plain(line.items)]);

test('a lost Toolkit path on a node that takes the guests is named', async () => {
    // PVE itself reports healthy nodes and no volume.
    assert.deepEqual(sanCheck(await rdma()), [['rdma_ok', []]]);
    const degraded = await rdma({'/nodes/b/toolkit/storage-paths': paths('live', 'missing')});
    assert.deepEqual(sanCheck(degraded), [['rdma_degraded', ['rdma (b): 1 / 2']]]);
    const {M} = load();
    assert.equal(M.verdict(degraded).state, 'Action required');
    assert.equal(M.resultText(degraded.find(line => line.code === 'rdma_degraded')),
        'Some paths to these NVMe/RDMA or iSER storages do not work: rdma (b): 1 / 2');
    // A path that waits for its next attempt does not work either.
    assert.deepEqual(sanCheck(await rdma({'/nodes/a/toolkit/storage-paths': paths('waiting', 'live')})), [['rdma_degraded', ['rdma (a): 1 / 2']]]);
});

test('a storage without any path stays critical when another node gives no answer', async () => {
    const lines = await rdma({'/nodes/b/toolkit/storage-paths': paths('missing', 'waiting'), '/nodes/c/toolkit/storage-paths': 596});
    assert.deepEqual(sanCheck(lines), [['rdma_lost', ['rdma (b): 0 / 2']], ['rdma_unknown', ['c']]]);
    const {M} = load();
    assert.equal(M.verdict(lines).state, 'Degraded');
});

test('a refused or missing path report of a configured storage is not a good result', async () => {
    for (const status of [403, 500, 501, 595]) {
        const lines = await rdma({'/nodes/c/toolkit/storage-paths': status});
        assert.deepEqual(sanCheck(lines), [['rdma_unknown', ['c']]], 'status ' + status);
        assert.equal(load().M.verdict(lines).state, 'Partial');
    }
    // An answer of another kind is no report.
    assert.deepEqual(sanCheck(await rdma({'/nodes/c/toolkit/storage-paths': {}})), [['rdma_unknown', ['c']]]);
    // Only the nodes of a storage are asked, and a switched-off storage is none.
    const limited = [{...RDMA[0], nodes: 'a,b'}];
    assert.deepEqual(sanCheck(await rdma({'/storage': limited, '/nodes/c/toolkit/storage-paths': 500})), [['rdma_ok', []]]);
    assert.deepEqual(sanCheck(await rdma({'/storage': [{...RDMA[0], disable: 1}], '/nodes/c/toolkit/storage-paths': 500})), [['san_none', []]]);
});

test('a storage that a successful report does not name is not a good result', async () => {
    const url = node => '/nodes/' + node + '/toolkit/storage-paths';
    // An empty report of one node, and of all nodes.
    assert.deepEqual(sanCheck(await rdma({[url('b')]: []})), [['rdma_unknown', ['rdma (b)']]]);
    const empty = Object.fromEntries(['a', 'b', 'c'].map(node => [url(node), []]));
    assert.deepEqual(sanCheck(await rdma(empty)), [['rdma_unknown', ['rdma (a)', 'rdma (b)', 'rdma (c)']]]);
    // A report that names only one of the two storages of the node.
    const two = [...RDMA, {storage: 'iser', type: 'pvetk-iser', nodes: 'b'}];
    assert.deepEqual(sanCheck(await rdma({'/storage': two})), [['rdma_unknown', ['iser (b)']]]);
    // What was seen stays: a lost path, a missing storage and a failed node.
    const mixed = await rdma({'/storage': two, [url('a')]: 596, [url('b')]: paths('missing', 'missing'), [url('c')]: []});
    assert.deepEqual(sanCheck(mixed), [['rdma_lost', ['rdma (b): 0 / 2']], ['rdma_unknown', ['a', 'iser (b)', 'rdma (c)']]]);
    // A row that cannot be judged leaves the node open; names of object keys are plain storages.
    const odd = await rdma({[url('b')]: [...paths('live'), {storage: 'rdma'}, null], [url('c')]: [...paths('live'), {storage: '__proto__', state: 'missing'}]});
    assert.deepEqual(sanCheck(odd), [['rdma_lost', ['__proto__ (c): 0 / 1']], ['rdma_unknown', ['b']]]);
});

test('nodes without such a storage keep their result and are not asked', async () => {
    const {S, asked} = healthy({'/storage': [{storage: 'local', type: 'dir'}], '/access/permissions': SEES_STORAGES});
    const lines = Array.from(await S.loadMaintenance('a', () => true));
    assert.deepEqual(sanCheck(lines), [['san_none', []]]);
    assert.ok(!asked.some(request => request.url.endsWith('/storage-paths')));
    // The native problems stay next to the lines of the Toolkit storages.
    const report = {state: 'degraded', 'paths-active': 1, 'paths-total': 2};
    const both = await rdma({'/cluster/san/status': {nodes: {a: {state: 'ok'}, b: {state: 'ok'}, c: {state: 'ok'}}, luns: [{wwid: 'w', name: 'lun', nodes: {b: report}}]}});
    assert.deepEqual(both.filter(line => line.check === 'SAN paths').map(line => line.message),
        ['Some paths to this SAN volume do not work', 'All paths of the NVMe/RDMA and iSER storages work']);
});

test('a user who does not see all storages gets the paths of every node asked', async () => {
    // The storage is hidden, but the nodes still report its paths.
    const hidden = {'/storage': [], '/access/permissions': {'/vms': {'VM.Audit': 1, 'VM.Backup': 1}, '/nodes': {'Sys.Audit': 1}}};
    assert.deepEqual(sanCheck(await rdma({...hidden, '/nodes/b/toolkit/storage-paths': paths('missing')})), [['rdma_lost', ['rdma (b): 0 / 1']]]);
    // Without the package a node has no such page (501): nothing to report.
    const none = Object.fromEntries(Object.keys(live).map(url => [url, 501]));
    assert.deepEqual(sanCheck(await rdma({...hidden, ...none})), [['san_none', []]]);
    // Any other failure may hide a storage.
    assert.deepEqual(sanCheck(await rdma({...hidden, ...none, '/nodes/b/toolkit/storage-paths': 403})), [['rdma_unknown', ['b']]]);
});

test('a node that is not online is not judged', async () => {
    const rows = [{type: 'node', node: 'a', status: 'offline'}, {type: 'node', node: 'b', status: 'online'}];
    await assert.rejects(run({'/cluster/resources': rows}), {text: 'The node is not online, so it cannot be checked'});
    await assert.rejects(run({'/cluster/resources': 596}), {reason: 'timeout'});
});

test('names are cut in the table and texts are escaped', () => {
    const {M} = load();
    assert.equal(M.nameList(['1', '2']), '1, 2');
    assert.equal(M.nameList(Array.from({length: 10}, (_, i) => i)), '0, 1, 2, 3, 4, 5, 6, 7 +2');
    const html = M.summaryHtml('<b>', [{severity: 'ok'}], false);
    assert.match(html, /summary-success/); assert.doesNotMatch(html, /<b>/);
    assert.match(M.summaryHtml('a', [{severity: 'ok'}], true), /summary-muted/);
});

test('every text of the checks is translated', () => {
    const {M} = load();
    const texts = [...Object.values(M.RULES).flatMap(rule => [rule[1], rule[2]]), ...Object.values(M.VERDICTS),
        ...M.CHECKS.map(check => check[0]), 'The node is not online, so it cannot be checked'];
    const same = ['SR-IOV'];
    assert.deepEqual(texts.filter(text => text && !russian[text] && !same.includes(text)), []);
    // The page names the limit, so the number in its texts must be the same.
    assert.ok(M.RULES.backup_old[1].includes(M.BACKUP_DAYS + ' days') && M.RULES.backup_ok[1].includes(M.BACKUP_DAYS + ' days'));
});
