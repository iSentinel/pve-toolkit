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
// for one path, or a number for an HTTP error.
function load(answers = () => 595) {
    const asked = [];
    const window = {setTimeout() {}, clearTimeout() {}};
    const Ext = {define() {}, isArray: Array.isArray, String: {htmlEncode: String},
        Array: {each: (rows, fn) => rows.forEach(fn), map: (rows, fn) => rows.map(fn), filter: (rows, fn) => rows.filter(fn)},
        Object: {each: (object, fn) => Object.keys(object).forEach(key => fn(key, object[key])), getKeys: Object.keys}};
    const Proxmox = {NodeName: 'web', Utils: {API2Request(request) {
        asked.push(request);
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

test('every text of the module checks is translated', () => {
    const texts = [...read('suite-attention.js').matchAll(/\['(?:critical|warning|info)', '([^']+)', '([^']+)', /g)]
        .flatMap(match => [match[1], match[2]]);
    assert.ok(texts.length > 20);
    assert.deepEqual(texts.filter(text => !russian[text]), []);
});
