/* Check the problems of the modules in the overview with made-up answers. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const core = require('./core_ui_source');
const ui = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui');
const read = name => fs.readFileSync(path.join(ui, name), 'utf8');
const russian = JSON.parse(read('i18n-ru.json'));
const integrity = 'sha256-' + 'A'.repeat(43) + '=';
const upsModule = {id: 'ups', ready: true, installed: true, package: 'pve-toolkit-ups', version: '1', ui_integrity: integrity};
const ready = id => ({id, ready: true, installed: true, version: '1'});
const plain = value => JSON.parse(JSON.stringify(value));

// Load Core with stand-ins for ExtJS. "answers" gives the answer of a node
// for one path, or a number for an HTTP error. "san" is the answer about the
// SAN paths of the cluster.
function load(answers = () => 595, san = {nodes: {}, luns: []}) {
    const asked = [];
    const window = {setTimeout() {}, clearTimeout() {}};
    const Ext = {define() {}, isArray: Array.isArray, String: {htmlEncode: String},
        Array: {each: (rows, fn) => rows.forEach(fn), map: (rows, fn) => rows.map(fn), filter: (rows, fn) => rows.filter(fn)},
        Object: {each: (object, fn) => Object.keys(object).forEach(key => fn(key, object[key])), getKeys: Object.keys}};
    const Proxmox = {NodeName: 'web', Utils: {API2Request(request) {
        asked.push(request);
        if (request.url === '/cluster/san/status') {
            if (typeof san === 'number') {request.failure({status: san, htmlStatus: 'error ' + san});}
            else {request.success({result: {data: san}});}
            return;
        }
        const [, node, name] = request.url.match(/^\/nodes\/([^/]+)\/toolkit\/(.+)$/);
        const found = answers(node, name);
        if (typeof found === 'number') {request.failure({status: found, htmlStatus: 'error ' + found});}
        else if (found) {request.success({result: {data: {data: {node, ...found}}}});}
    }}};
    const context = {window, Ext, Proxmox, gettext: String};
    vm.runInNewContext(core, context);
    vm.runInNewContext(read('suite-attention.js'), context);
    return {S: window.PVEToolkit, window, asked};
}

const clock = (changes = {}) => ({chrony_installed: true, chrony_active: true, ntp_synchronized: true,
    source_health: {selected: '192.0.2.1'}, ...changes});
const sriov = (drift = [], service = 'completed', reboot = {required: false}) => ({
    restore: {service: {observation: service, detail: service}, runtime_drift: drift}, reboot});
const inventory = (node, modules, changes = {}) => ({node, api: true, core: '0.1.0', modules, ...changes});

test('Time Sync names the first cause only', () => {
    const {S} = load();
    const messages = data => plain(S.timesyncProblems('a', data)).map(row => row.message);
    assert.deepEqual(messages(clock()), []);
    assert.deepEqual(messages(clock({chrony_active: false, ntp_synchronized: false, source_health: {selected: ''}})),
        ['The time service chrony does not run']);
    assert.deepEqual(messages(clock({ntp_synchronized: false, source_health: {selected: ''}})),
        ['The clock of the node is not synchronized']);
    assert.deepEqual(messages(clock({source_health: {selected: ''}})), ['No time source can be used']);
    // Another time service keeps the clock right: chrony is not needed.
    assert.deepEqual(messages(clock({chrony_installed: false, chrony_active: false, source_health: {selected: ''}})), []);
    for (const broken of [undefined, {}, clock({ntp_synchronized: 'yes'}), clock({chrony_installed: undefined}),
        clock({source_health: null})]) {
        assert.equal(S.timesyncProblems('a', broken), null);
    }
});

test('a time state that could not be read is neither a fault nor healthy', () => {
    const {S} = load();
    const rows = data => plain(S.timesyncProblems('a', data));
    const unread = 'A part of the time state could not be read';
    const bus = 'systemctl ended with code 1: Failed to connect to bus';
    const all = rows(clock({chrony_active: null, ntp_synchronized: null,
        observation_errors: {chrony_active: bus, ntp_synchronized: 'timedatectl failed'}}));
    assert.deepEqual(all.map(row => [row.message, row.reason, row.incomplete]), [[unread, bus + '; timedatectl failed', true]]);
    assert.doesNotMatch(all[0].advice, /[Ss]tart/);
    // A clear answer next to an unknown one keeps its own line.
    assert.deepEqual(rows(clock({chrony_active: null, ntp_synchronized: false})).map(row => row.message),
        ['The clock of the node is not synchronized', unread]);
    assert.deepEqual(rows(clock({chrony_active: false, ntp_synchronized: null})).map(row => row.message),
        ['The time service chrony does not run', unread]);
    // chronyc gave no list, so nobody knows whether a source is selected.
    assert.deepEqual(rows(clock({source_health: {selected: ''}, observation_errors: {source_health: 'timeout'}}))
        .map(row => [row.message, row.reason]), [[unread, 'timeout']]);
    // Without chrony its service does not matter.
    assert.deepEqual(rows(clock({chrony_installed: false, chrony_active: null, source_health: {selected: ''}})), []);
    // The page must not say that all is well.
    const checked = [inventory('a', {timesync: ready('timesync')})];
    load(() => clock({ntp_synchronized: null})).S.loadModuleProblems(checked, null, () => {});
    assert.equal(checked[0].unchecked, true);
});

test('SR-IOV tells an unknown restore from a failed one and from none', () => {
    const {S} = load();
    const drift = {pci: '0000:01:00.0', observation: 'mac-drift', message: 'why'};
    const expected = {completed: [], unconfirmed: [],
        failed: [['The virtual functions were not restored when the node started', 'failed', false]],
        unknown: [['It is not known whether the virtual functions were restored when the node started', 'unknown', true]]};
    for (const [state, service] of Object.entries(expected)) {
        for (const rows of [[], [drift]]) {
            const lines = plain(S.sriovProblems('a', sriov(rows, state)));
            assert.deepEqual(lines.slice(0, service.length).map(row => [row.message, row.reason, row.incomplete]), service, state);
            assert.equal(lines.length, service.length + rows.length, state);
            assert.ok(lines.every(row => !/[Rr]estart/.test(row.advice)), state);
        }
        const checked = [inventory('a', {sriov: ready('sriov')})];
        load(() => sriov([], state)).S.loadModuleProblems(checked, null, () => {});
        assert.equal(checked[0].unchecked === true, state === 'unknown', state);
    }
    // The notice about a manual check stays, whatever the service says.
    const held = S.sriovProblems('a', sriov([], 'unknown', {required: true, manual_recovery_required: true}));
    assert.equal(held[0].severity, 'critical'); assert.equal(held.length, 2);
});

test('SR-IOV lists each adapter that differs from its settings', () => {
    const {S} = load();
    const row = (observation, pci = '0000:01:00.0') => ({pci, observation, current_vfs: 0, desired_vfs: 4, message: 'why'});
    const lines = plain(S.sriovProblems('a', sriov([row('count-drift'), row('mac-drift', '0000:02:00.0'),
        row('recovery-held'), row('unknown', null), row('new-state')], 'failed', {required: true})));
    assert.deepEqual(lines.map(line => [line.severity, line.resource, line.value]), [
        ['warning', 'a', ''], ['warning', 'a', ''], ['warning', 'SR-IOV 0000:01:00.0', '0 / 4'],
        ['warning', 'SR-IOV 0000:02:00.0', ''], ['critical', 'SR-IOV 0000:01:00.0', ''],
        ['warning', 'a', ''], ['warning', 'SR-IOV 0000:01:00.0', '']]);
    assert.equal(lines[2].reason, 'why');
    assert.deepEqual(lines[2].open, {select: 'node/a', tab: 'pve-toolkit-sriov'});
    // A restart is wrong while an interrupted restore waits for a check.
    const held = plain(S.sriovProblems('a', sriov([], 'completed', {required: true, manual_recovery_required: true})));
    assert.deepEqual(held.map(line => [line.severity, line.message]),
        [['critical', 'An interrupted SR-IOV restore must be checked by hand']]);
    // The service has not run yet after a first install.
    assert.deepEqual(plain(S.sriovProblems('a', sriov([], 'unconfirmed'))), []);
    assert.equal(S.sriovProblems('a', {restore: {}}), null);
});

test('only ready modules of nodes that answer are asked, for the wanted node', () => {
    const {S, asked} = load((node, name) => name === 'sriov/attention' ? sriov() : clock({ntp_synchronized: false}));
    const rows = [inventory('a', {timesync: ready('timesync'), sriov: ready('sriov'), initiator: ready('initiator')}),
        inventory('b', {timesync: {id: 'timesync', ready: false, installed: true}, sriov: {id: 'sriov', state: 'absent'}}),
        inventory('c', {}, {api: false})];
    let done = 0;
    S.loadModuleProblems(rows, null, () => {done += 1;});
    assert.deepEqual(asked.map(request => request.url),
        ['/nodes/a/toolkit/timesync/host', '/nodes/a/toolkit/sriov/attention']);
    assert.ok(asked.every(request => request.method === 'GET' && request.timeout === 10000));
    assert.deepEqual([done, rows[0].problems.length, rows[1].problems.length], [1, 1, 0]);
    S.loadModuleProblems(rows, 'b', () => {done += 1;});
    assert.deepEqual([done, asked.length], [2, 2]);
});

test('the modules of one node are asked one after the other', () => {
    const {S, asked} = load(() => null);
    S.loadModuleProblems([inventory('a', {timesync: ready('timesync'), sriov: ready('sriov')})], null, () => {});
    assert.equal(asked.length, 1);
    asked[0].success({result: {data: {data: {node: 'a', ...clock()}}}});
    assert.equal(asked.length, 2);
});

test('a damaged answer is a problem of the module and the refresh ends', () => {
    const drift = {observation: 'count-drift', current_vfs: 0, desired_vfs: 4};
    const throwing = sriov();
    Object.defineProperty(throwing.restore, 'service', {enumerable: true, get() {throw new Error('broken');}});
    const raw = data => ({raw: data});
    for (const broken of [sriov([null]), sriov([{}]), sriov(['text']), sriov([{...drift, current_vfs: null}]),
        sriov([], null), sriov([], 'completed', {}), sriov([], 'completed', {required: 'no'}), {restore: null},
        {...sriov(), node: 'b'}, raw(null), raw({}), raw({data: null}), raw({data: 'text'}),
        raw({data: {node: 'a', reboot: {required: false}, restore: throwing.restore}})]) {
        const {S, asked} = load(() => null);
        const rows = [inventory('a', {sriov: ready('sriov')}), inventory('b', {timesync: ready('timesync')})];
        let done = 0;
        S.loadModuleProblems(rows, null, () => {done += 1;});
        asked[0].success({result: {data: 'raw' in broken ? broken.raw : {data: {node: 'a', ...broken}}}});
        asked[1].success({result: {data: {data: {node: 'b', ...clock()}}}});
        assert.equal(done, 1);
        assert.deepEqual([rows[0].problems.map(row => row.message), rows[1].problems.length].flat(),
            ['The state of this module cannot be read', 0]);
    }
});

test('a module without an answer is a problem, a missing permission is missing data', () => {
    const answers = {'timesync/host': 503, 'sriov/attention': 403};
    const {S} = load((node, name) => answers[name]);
    const node = {type: 'node', node: 'a', status: 'online', cpu: 0.1, maxcpu: 4, mem: 1, maxmem: 10};
    const storage = {type: 'storage', id: 'storage/a/local', storage: 'local', node: 'a', status: 'available', disk: 1, maxdisk: 10};
    S.order = [];
    const rows = [inventory('a', {timesync: ready('timesync'), sriov: ready('sriov')})];
    assert.equal(S.buildSnapshot([node, storage], rows).complete, true);
    S.loadModuleProblems(rows, null, () => {});
    const snapshot = S.buildSnapshot([node, storage], rows);
    assert.deepEqual(plain(snapshot.alerts.map(row => [row.source, row.message, row.reason])),
        [['Time Sync', 'The state of this module cannot be read', 'error 503']]);
    assert.deepEqual([snapshot.complete, snapshot.state], [false, 'Action required']);
    // The page of one node keeps the problems of that node.
    assert.equal(S.scopeSnapshot(snapshot, 'a').alerts.length, 1);
    // Without other problems the page must not say that all is well.
    rows[0].problems = [];
    assert.equal(S.buildSnapshot([node, storage], rows).state, 'Partial');
    rows[0].unchecked = false;
    assert.equal(S.buildSnapshot([node, storage], rows).state, 'Healthy');
});

test('a node that cannot be reached is not asked again for its other modules', () => {
    const {S, asked} = load(() => 595);
    const rows = [inventory('a', {timesync: ready('timesync'), sriov: ready('sriov')})];
    S.loadModuleProblems(rows, null, () => {});
    assert.deepEqual([asked.length, rows[0].problems.length], [1, 1]);
});

test('modules that were not asked because the node stopped answering leave a gap', () => {
    const node = {type: 'node', node: 'a', status: 'online', cpu: 0.1, maxcpu: 4, mem: 1, maxmem: 10};
    const storage = {type: 'storage', id: 'storage/a/local', storage: 'local', node: 'a', status: 'available', disk: 1, maxdisk: 10};
    const both = {timesync: ready('timesync'), sriov: ready('sriov')};
    for (const status of [595, 596, 599]) {
        for (const answered of [0, 1]) {
            const {S, asked} = load(() => null);
            S.order = [];
            const rows = [inventory('a', both)];
            const lost = () => S.noteNodeApiFailure('a', {status});
            if (!answered) {lost();}
            S.loadModuleProblems(rows, null, () => {});
            assert.equal(asked.length, answered);
            if (answered) {
                // The first module reports a problem, then another view loses the node.
                asked[0].success({result: {data: {data: {node: 'a', ...clock({ntp_synchronized: false})}}}});
                assert.equal(asked.length, 2);
                lost();
                asked[1].success({result: {data: {data: {node: 'a', ...sriov()}}}});
            }
            const snapshot = S.buildSnapshot([node, storage], rows);
            assert.deepEqual([snapshot.state, snapshot.complete, snapshot.alerts.length],
                answered ? ['Action required', true, 1] : ['Partial', false, 0]);
        }
    }
});

test('the UPS package gives its own lines, or the overview says why it cannot', async () => {
    const {S, window} = load();
    const ask = () => new Promise(resolve => {
        const rows = [inventory('a', {ups: upsModule})];
        S.loadModuleProblems(rows, null, () => resolve(plain(rows[0].problems)));
    });
    // The node that serves the page has no UPS package.
    assert.deepEqual((await ask()).map(row => [row.severity, row.message]), [['info', 'The UPS state is not checked here']]);
    S.moduleInventory.web = {ups: upsModule};
    S.loadScriptOnce = (id, url, ok) => ok();
    window.PVEToolkitUPS = {integrity, create() {}};
    assert.equal((await ask())[0].message, 'The UPS state is not checked here');
    window.PVEToolkitUPS.nodeProblems = async (suite, node) => [
        {severity: 'warning', object: 'UPS rack', message: 'On battery', advice: 'Check ' + node}];
    const [row] = await ask();
    assert.deepEqual([row.severity, row.source, row.resource, row.message, row.advice, row.open.tab],
        ['warning', 'Power Management', 'UPS rack', 'On battery', 'Check a', 'pve-toolkit-ups']);
    window.PVEToolkitUPS.nodeProblems = async () => {throw new Error('broken');};
    assert.equal((await ask())[0].message, 'The state of this module cannot be read');
});

test('a node without a list of modules loses its earlier UPS answer', () => {
    const {S, window} = load();
    const forgotten = [];
    const rows = [inventory('a', {}), inventory('b', {}, {api: false, forbidden: true})];
    S.loadModuleProblems(rows, null, () => {});
    window.PVEToolkitUPS = {forgetNode: node => forgotten.push(node)};
    S.loadModuleProblems(rows, null, () => {});
    assert.deepEqual(forgotten, ['b']);
});

// The form of the rows is from two PVE 9.3.1 nodes, names and numbers are made up.
const paths = (state, active) => ({state, 'paths-active': active, 'paths-total': 2, 'paths-expected': 2, size: 16106127360});
const lun = (storage, nodes, more = {}) => ({wwid: 'wwid-' + storage, explicit: 1, state: 'optimal', 'used-by-storage': storage, nodes, ...more});

test('lost SAN paths are listed once for each storage and state', () => {
    const {S} = load();
    const san = {luns: [
        lun('good', {a: paths('optimal', 2), b: paths('optimal', 2)}),
        lun('half', {a: paths('degraded', 1), b: paths('degraded', 1)}),
        lun('half', {a: paths('degraded', 1)}, {wwid: 'second'}),
        lun('gone', {a: paths('failed', 0), b: paths('optimal', 2)}),
        lun('absent', {b: {state: 'missing'}}),
        {wwid: 'only-wwid', nodes: {a: {state: 'unknown'}}},
        lun('new', {b: {state: 'word-of-a-later-release'}})]};
    const lines = nodes => plain(S.sanProblems(san, nodes)).map(row =>
        [row.severity, row.resource, row.node, row.value, row.open.tab ? row.open.select : row.open.dctab]);
    assert.deepEqual(lines(['a', 'b']), [
        ['warning', 'half', 'a, b', '1 / 2', 'san'], ['critical', 'gone', 'a', '0 / 2', 'node/a'],
        ['critical', 'absent', 'b', '', 'node/b'], ['warning', 'only-wwid', 'a', '', 'node/a'],
        ['warning', 'new', 'b', '', 'node/b']]);
    // The page of one node, or an offline node: only the nodes that are left.
    assert.deepEqual(lines(['b']).map(row => row[1]), ['half', 'absent', 'new']);
    assert.deepEqual(lines([]), []);
});

test('the overview asks for the SAN paths once and joins them with the modules', () => {
    const node = {type: 'node', node: 'a', status: 'online', cpu: 0.1, maxcpu: 4, mem: 1, maxmem: 10};
    const storage = {type: 'storage', id: 'storage/a/local', storage: 'local', node: 'a', status: 'available', disk: 1, maxdisk: 10};
    function snapshot(san) {
        const {S, asked} = load(() => clock(), san);
        S.order = [];
        const rows = [inventory('a', {timesync: ready('timesync')})];
        const answers = [];
        S.loadProblems(rows, null, answer => answers.push(answer));
        assert.equal(answers.length, 1);
        const wanted = asked.filter(request => request.url === '/cluster/san/status');
        assert.deepEqual([wanted.length, wanted[0].method, wanted[0].timeout], [1, 'GET', 10000]);
        const result = S.buildSnapshot([node, storage], rows, answers[0]);
        assert.equal(S.scopeSnapshot(result, 'a').alerts.length, result.alerts.length);
        return [result.state, result.complete, ...result.alerts.map(row => row.message)];
    }
    const nodes = {a: {state: 'ok', time: 1}};
    assert.deepEqual(snapshot({nodes, luns: []}), ['Healthy', true]);
    // multipath-tools is not needed on a node without a SAN.
    assert.deepEqual(snapshot({nodes: {a: {state: 'unavailable'}}, luns: []}), ['Healthy', true]);
    assert.deepEqual(snapshot({nodes, luns: [lun('x', {a: paths('failed', 0)})]}),
        ['Degraded', true, 'No path to this SAN volume works']);
    // No permission or an older PVE is missing data, not a problem.
    assert.deepEqual(snapshot(403), ['Partial', false]);
    assert.deepEqual(snapshot(501), ['Partial', false]);
    // The node or the volume has no report: nothing to list, but not healthy.
    for (const san of [{nodes: {}, luns: []}, {nodes: {a: {state: 'no-report'}}, luns: []}, {nodes, luns: [lun('x', {})]}]) {
        assert.deepEqual(snapshot(san), ['Partial', false]);
    }
    assert.deepEqual(snapshot({nodes, luns: [lun('x', {a: {state: 'unknown'}})]}),
        ['Action required', false, 'The paths to this SAN volume are not known']);
    // A volume that only another node needs says nothing about this node.
    assert.deepEqual(snapshot({nodes, luns: [lun('x', {b: {state: 'unknown'}})]}), ['Healthy', true]);
    for (const broken of [500, null, {}, {nodes}, {luns: []}, {nodes: [], luns: []}, {nodes: 'a', luns: []}, {nodes, luns: [null]},
        {nodes, luns: [{wwid: 'x'}]}, {nodes, luns: [{wwid: '', nodes: {}}]}, {nodes, luns: [lun('x', {a: {}})]},
        ...['text', [], [{state: 'optimal'}], 1, null, {a: null}, {a: 'optimal'}].map(value => ({nodes, luns: [lun('x', value)]}))]) {
        assert.deepEqual(snapshot(broken), ['Action required', false, 'The state of the SAN paths cannot be read']);
    }
});

test('a storage that only connects a SAN needs no size', () => {
    const {S} = load();
    S.order = [];
    const nodes = ['a', 'b'].map(node => ({type: 'node', node, status: 'online', cpu: 0.1, maxcpu: 4, mem: 1, maxmem: 10}));
    const rows = (name, plugintype, size, status = 'available') => ['a', 'b'].map(node => ({type: 'storage',
        id: `storage/${node}/${name}`, node, storage: name, status, shared: 1, disk: size / 2, maxdisk: size, plugintype}));
    const inventories = [inventory('a', {}), inventory('b', {})];
    const build = (...storages) => S.buildSnapshot([...nodes, ...storages.flat()], inventories);
    const healthy = build(rows('lun', 'iscsi', 0), rows('nvme', 'nvmeof', 0),
        rows('rdma', 'pvetk-nvme-rdma', 0), rows('iser', 'pvetk-iser', 0), rows('lvm', 'lvm', 100));
    assert.deepEqual([healthy.alerts.length, healthy.state, healthy.storage], [0, 'Healthy', 50]);
    // Other storages still need a size, and a lost connection is a problem.
    assert.equal(build(rows('nfs', 'nfs', 0)).alerts.length, 1);
    const lost = build(rows('lun', 'iscsi', 0, 'unknown'), rows('lvm', 'lvm', 100));
    assert.deepEqual([lost.alerts.length, lost.storage], [1, null]);
});

test('a storage without paths is listed once, also after PVE gives it up', () => {
    const {S} = load();
    S.order = [];
    const nodes = ['a', 'b'].map(node => ({type: 'node', node, status: 'online', cpu: 0.1, maxcpu: 4, mem: 1, maxmem: 10}));
    const row = (node, storage, changes) => ({type: 'storage', id: `storage/${node}/${storage}`, node, storage, status: 'available',
        shared: 1, disk: 1, maxdisk: 10, plugintype: 'lvm', ...changes});
    const build = (state, ...storages) => S.buildSnapshot([...nodes, ...storages], [inventory('a', {}), inventory('b', {})],
        {nodes: {a: {state: 'ok'}, b: {state: 'ok'}}, luns: [lun('lvm', {a: paths(state, 0), b: paths('optimal', 2)}, {'multipath-storage': 'iscsi'})]});
    const gone = [row('a', 'lvm', {status: 'unknown'}), row('b', 'lvm'), row('b', 'iscsi', {plugintype: 'iscsi', disk: 0, maxdisk: 0}),
        row('a', 'iscsi', {status: 'unknown', plugintype: 'iscsi'}), row('a', 'own', {status: 'unknown', shared: 0})];
    const messages = snapshot => Array.from(snapshot.alerts, alert => [alert.resource, alert.node]);
    const failed = build('failed', ...gone);
    assert.deepEqual(messages(failed), [['lvm', 'a'], ['own', 'a']]);
    assert.equal(failed.storage, null);
    assert.deepEqual(messages(build('missing', ...gone)), [['lvm', 'a'], ['own', 'a']]);
    // Paths that work do not explain a lost storage, nor does another node.
    assert.equal(build('degraded', ...gone).alerts.length, 4);
    assert.deepEqual(messages(build('failed', row('a', 'lvm'), row('b', 'lvm', {status: 'unknown'}))), [['lvm', 'a'], ['lvm', 'b']]);
});

test('every text of the module checks is translated', () => {
    const texts = [...read('suite-attention.js').matchAll(/\['(?:critical|warning|info)', '([^']+)', '([^']+)', /g)]
        .flatMap(match => [match[1], match[2]]);
    assert.ok(texts.length > 20);
    assert.deepEqual(texts.filter(text => !russian[text]), []);
});
