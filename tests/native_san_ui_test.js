/* Offline behavioral tests with an isolated ExtJS/API2Request stub. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const status = require('./status_runtime');
const asset = path.join(__dirname, '../source/pve9/pve-toolkit-storage/usr/share/pve-manager/js/pve-toolkit-storage.js');
const source = fs.readFileSync(asset, 'utf8');
const fragment = source.slice(source.indexOf('    // Native SAN observation:'), source.lastIndexOf('}());'));

function fixture(node = 'pve-01', caps = {}) {
    const requests = [];
    const shared = status(options => requests.push(options));
    let panelClass;
    const rows = new Map();
    const registered = [];
    const navigation = [];
    const provider = {set: (...args) => navigation.push(['state', ...args])};
    vm.runInNewContext(fragment, {
        Ext: {define: (name, definition) => { panelClass = definition; },
            state: {Manager: {get: () => caps, getProvider: () => provider}}},
        window: {setTimeout: shared.setTimeout, clearTimeout: shared.clearTimeout,
            PVEToolkit: {...shared, requestOnce: options => requests.push(options), registerModule: module => registered.push(module)}},
        gettext: text => text,
        pvetkGettext: text => text,
    });
    const store = {
        removeAll: () => rows.clear(),
        loadData: data => {
            rows.clear();
            data.forEach(row => rows.set(row.id, Object.assign(row, {set: patch => Object.assign(row, patch)})));
        },
        getById: id => rows.get(id),
        each: run => rows.forEach(row => run({...row, get: key => row[key]})),
        add: data => data.forEach(row => rows.set(row.id, Object.assign(row, {set: patch => Object.assign(row, patch)}))),
    };
    const panel = Object.assign({}, panelClass, {nodename: node, getStore: () => store,
        up: xtype => xtype === 'pveStdWorkspace' ? {selectById: id => navigation.push(['select', id])} : null});
    return {panel, requests, rows, registered, navigation, timers: shared.timers};
}
function respond(request, data) { request.success({result: {data}}); }

test('only verified GET routes, no mutation, and native panel registration', () => {
    const {panel, requests, registered} = fixture();
    panel.refreshSan();
    assert.deepEqual(requests.map(r => r.url), [
        '/nodes/pve-01/san/luns', '/nodes/pve-01/san/nvmeof/controller',
        '/nodes/pve-01/san/nvmeof/status', '/nodes/pve-01/san/iscsi/target',
        '/nodes/pve-01/san/iscsi/status', '/cluster/multipath/wwid',
        '/nodes/pve-01/toolkit/storage-paths',
        '/plugins/storage/plugin', '/storage', '/nodes/pve-01/storage',
    ]);
    assert.ok(requests.every(r => r.method === 'GET' && r.timeout === 15000));
    assert.equal(registered[0].makeConfig('pve').xtype, 'pveToolkitNativeSan');
});

test('empty, unavailable, malformed and available remain distinct', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[0], []);
    requests[1].failure({message: 'private'});
    respond(requests[2], {supported: 1, 'host-id': 'private', 'host-nqn': 'private'});
    respond(requests[3], [null]);
    respond(requests[4], {supported: 0, 'initiator-name': 'private'});
    respond(requests[5], [{wwid: 'private'}]);
    assert.equal(rows.get('luns').value, '0');
    assert.equal(rows.get('nvmeof').state, 'Unavailable');
    assert.equal(rows.get('nvmeof').value, 'No answer');
    assert.equal(rows.get('nvme_status').value, 'Available');
    assert.equal(rows.get('iscsi').state, 'Unavailable');
    assert.equal(rows.get('iscsi_status').value, 'Not available');
    assert.equal(rows.get('multipath').value, '1');
    assert.ok(!JSON.stringify([...rows.values()]).includes('private'));
});

test('late response cannot overwrite newer refresh', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    panel.refreshSan();
    respond(requests[10], [{devpath: '/dev/a', wwid: 'a', usage: 'unused', multipath: 'none'},
        {devpath: '/dev/b', wwid: 'b', usage: 'unused', multipath: 'none'}]);
    respond(requests[0], []);
    assert.equal(rows.get('luns').value, '2 · State not reported: 2');
});

test('invalid node cannot dispatch API request', () => {
    const {panel, requests} = fixture('../bad');
    panel.refreshSan();
    assert.equal(requests.length, 0);
});

test('destroyed panel ignores pending callbacks', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    panel.destroyed = true;
    respond(requests[0], []);
    panel.refreshSan();
    assert.equal(rows.get('luns').value, '—');
    assert.equal(requests.length, 10);
});


test('unknown custom plugin is discovered without a vendor mapping', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[7], [{type: 'lvm', origin: 'builtin'},
        {type: 'example-custom', origin: 'custom', schema: {secret: 'never-copy'}}]);
    assert.equal(rows.get('plugins').value, '2');
    assert.equal(rows.get('plugins:1').section, 'Plugin: example-custom');
    assert.equal(rows.get('plugins:1').value, 'Custom');
    assert.ok(!JSON.stringify([...rows.values()]).includes('never-copy'));
});

test('configuration and node status are separate observations', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[8], [{storage: 'remote', type: 'example-custom', password: 'never-copy'}]);
    respond(requests[9], [{storage: 'remote', type: 'example-custom', enabled: 1, active: 0}]);
    assert.equal(rows.get('storage_config:0').value, 'example-custom · Nodes: All nodes');
    assert.equal(rows.get('storage_status:0').value, 'example-custom · Inactive');
    assert.ok(!JSON.stringify([...rows.values()]).includes('never-copy'));
});

test('malformed and duplicate plugin metadata fail closed', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[7], [{type: 'example', origin: 'custom'}, {type: 'example', origin: 'builtin'}]);
    assert.equal(rows.get('plugins').state, 'Unavailable');
    assert.equal(rows.has('plugins:0'), false);
    respond(requests[9], [{storage: 'remote', type: 'example', enabled: 1}]);
    assert.equal(rows.get('storage_status').state, 'Unavailable');
});

test('registry failure cannot erase independent configured storage observation', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    requests[7].failure({message: 'private'});
    respond(requests[8], [{storage: 'remote', type: 'example-custom'}]);
    assert.equal(rows.get('plugins').state, 'Unavailable');
    assert.equal(rows.get('storage_config:0').value, 'example-custom · Nodes: All nodes');
});

test('refresh removes old inventory and ignores late plugin responses', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[7], [{type: 'example', origin: 'custom'}]);
    panel.refreshSan();
    respond(requests[17], []);
    respond(requests[7], [{type: 'late', origin: 'custom'}]);
    assert.equal(rows.get('plugins').value, '0');
    assert.equal(rows.has('plugins:0'), false);
});


test('native Storage navigation uses existing workspace, never custom writes', () => {
    const {panel, requests, navigation} = fixture('pve-01', {storage: {'Datastore.Allocate': 1}});
    assert.equal(panel.openNativeStorage(), true);
    assert.equal(JSON.stringify(navigation), JSON.stringify([['state', 'dctab', {value: 'storage'}, true], ['select', 'root']]));
    assert.equal(requests.length, 0);
});

test('audit capability allows native read-only navigation, native ACL owns editing', () => {
    const {panel, navigation} = fixture('pve-01', {dc: {'Sys.Audit': 1}});
    assert.equal(panel.openNativeStorage(), true);
    assert.equal(navigation.length, 2);
});

test('missing capability, workspace or destroyed panel cannot navigate', () => {
    const denied = fixture();
    assert.equal(denied.panel.openNativeStorage(), false);
    assert.equal(denied.navigation.length, 0);
    const allowed = fixture('pve-01', {dc: {'Sys.Audit': 1}});
    allowed.panel.up = () => null;
    assert.equal(allowed.panel.openNativeStorage(), false);
    allowed.panel.destroyed = true;
    assert.equal(allowed.panel.openNativeStorage(), false);
    assert.equal(allowed.navigation.length, 0);
});

test('complete storage asset registers only native panel and is safe to load twice', () => {
    const definitions = new Map();
    const registrations = [];
    const requests = [];
    const context = vm.createContext({
        Ext: {
            ClassManager: {get: name => definitions.get(name)},
            define: (name, definition) => definitions.set(name, definition),
        },
        Proxmox: {Utils: {API2Request: options => requests.push(options)}},
        window: {PVEToolkit: {registerModule: module => registrations.push(module)}},
        gettext: text => text,
    });
    vm.runInContext(source, context);
    vm.runInContext(source, context);
    assert.deepEqual([...definitions.keys()], ['PVE.PVEToolkitStorage.NativeSan']);
    assert.equal(registrations.length, 1);
    assert.equal(requests.length, 0);
});

test('ACL-filtered empty storage response is an observation, not absence', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[8], []);
    requests[9].failure({status: 403, message: 'sensitive failure'});
    assert.equal(rows.get('storage_config').section, 'Visible storage configurations');
    assert.equal(rows.get('storage_config').state, 'Observed');
    assert.equal(rows.get('storage_config').value, '0');
    assert.equal(rows.get('storage_status').section, 'Visible node storage status');
    assert.equal(rows.get('storage_status').state, 'Unavailable');
    assert.ok(!JSON.stringify([...rows.values()]).includes('sensitive failure'));
    assert.match(source, /Missing entries do not prove absence/);
    assert.match(source, /Plugins reported by API node/);
});

test('registry, configuration, node status and SAN are distinct groups', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[7], [{type: 'custom-test', origin: 'custom', content: {supported: ['images', 'rootdir']}}]);
    respond(requests[8], [{storage: 'store1', type: 'custom-test', content: 'images,rootdir'}]);
    respond(requests[9], [{storage: 'store1', type: 'custom-test', enabled: 1, active: 1, content: 'images'}]);
    assert.equal(rows.get('plugins').group, 'Plugin registry');
    assert.equal(rows.get('plugins:0').group, 'Plugin registry');
    assert.equal(rows.get('storage_config:0').group, 'Storage configuration');
    assert.equal(rows.get('storage_status:0').group, 'Node storage status');
    assert.equal(rows.get('luns').group, 'SAN connectivity');
    assert.equal(rows.get('plugins:0').content, 'images, rootdir');
    assert.equal(rows.get('storage_config:0').content, 'images, rootdir');
    assert.ok(rows.get('plugins:0').order > rows.get('plugins').order);
});

test('optional content metadata is bounded, deduplicated and never raw schema', () => {
    const {panel} = fixture();
    assert.equal(panel.contentLabel('plugins', {content: {supported: ['iso', 'images', 'iso']}}), 'images, iso');
    assert.equal(panel.contentLabel('plugins', {content: {supported: ['<img>']}}), '—');
    assert.equal(panel.contentLabel('plugins', {content: {supported: Array(65).fill('images')}}), '—');
    assert.equal(panel.contentLabel('storage_config', {}), '—');
});

test('oversized inventory and repeated callbacks cannot pollute observations', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[0], Array(4097).fill({}));
    assert.equal(rows.get('luns').state, 'Unavailable');
    respond(requests[7], [{type: 'custom-test', origin: 'custom'}]);
    respond(requests[7], [{type: 'duplicate', origin: 'custom'}, {type: 'late', origin: 'custom'}]);
    assert.equal(rows.get('plugins').value, '1');
    assert.equal(rows.has('plugins:1'), false);
});

test('grouped UI encodes every data column and disables grouping menu', () => {
    const {panel} = fixture();
    const code = panel.initComponent.toString();
    assert.match(code, /grouper: \{property: 'group', sortProperty: 'order'\}/);
    assert.match(code, /cellWrap: true/);
    assert.match(code, /dataIndex: 'state', flex: 1, minWidth: 140/);
    assert.match(code, /enableGroupingMenu: false/);
    assert.match(code, /groupHeaderTpl: '\{name:htmlEncode\}'/);
    assert.equal((code.match(/renderer: Ext.String.htmlEncode/g) || []).length, 4);
});


test('native optional identity is not required for availability', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[2], {supported: 1, error: 'private-error'});
    respond(requests[4], {supported: 0});
    assert.equal(rows.get('nvme_status').value, 'Available');
    assert.equal(rows.get('iscsi_status').value, 'Not available');
    assert.ok(!JSON.stringify([...rows.values()]).includes('private-error'));
});

test('malformed and duplicate native rows withhold observed count', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[0], [{}]);
    const controller = {controller: 'nvme1', subsysnqn: 'private', portal: '',
        transport: 'tcp', state: 'live', namespaces: 2};
    respond(requests[1], [controller, controller]);
    respond(requests[3], [{target: 'private', portal: 'private', state: 'logged-in',
        devices: [{devpath: '/dev/a', lun: true}]}]);
    respond(requests[5], [{wwid: 'private'}, {wwid: 'private'}]);
    for (const id of ['luns', 'nvmeof', 'iscsi', 'multipath']) {
        assert.equal(rows.get(id).state, 'Unavailable');
    }
});

test('the view calls its parent class directly, because strict mode breaks callParent', () => {
    const calls = [];
    let definition;
    vm.runInNewContext(fragment, {
        Ext: {define: (name, body) => { definition = body; },
            create: () => ({}), apply: Object.assign,
            String: {htmlEncode: value => value},
            grid: {Panel: {prototype: {initComponent: function () { calls.push(this); }}}},
            state: {Manager: {get: () => ({}), getProvider: () => ({})}}},
        Proxmox: {Utils: {API2Request: () => {}}},
        window: {PVEToolkit: {registerModule: () => {}}},
        gettext: text => text, pvetkGettext: text => text,
    });
    const panel = Object.assign({}, definition, {nodename: 'pve-01',
        callParent: () => { throw new TypeError('callParent is not usable in strict mode'); }});
    panel.initComponent();
    assert.deepEqual(calls, [panel]);
    assert.doesNotMatch(source.replace(/\/\/.*$/gm, ''), /callParent\s*\(/);
});

const lun = (name, state) => Object.assign({devpath: '/dev/' + name, wwid: name, usage: 'unused', multipath: 'none'},
    state ? {state: state} : {});
const controller = (index, state, namespaces = 1, subsysnqn = 'nqn.private') => ({
    controller: 'nvme' + index, subsysnqn: subsysnqn, transport: 'tcp', portal: 'private', state: state,
    namespaces: namespaces});
const session = (state, devices = [{devpath: '/dev/private', lun: 0}]) => ({
    target: 'iqn.private', portal: 'private', state: state, devices: devices});

test('healthy connections stay quiet and show their state', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[0], [lun('a', 'optimal'), lun('b')]);
    respond(requests[1], [controller(1, 'live'), controller(2, 'live')]);
    respond(requests[3], [session('logged-in'), {...session('not-connected', []), portal: 'other'}]);
    assert.equal(rows.get('luns').value, '2 · OK: 1, State not reported: 1');
    assert.equal(rows.get('nvmeof').value, '2 · Connected: 2');
    assert.equal(rows.get('iscsi').value, '2 · Connected: 1, Not connected: 1');
    for (const id of ['luns', 'nvmeof', 'iscsi']) {
        assert.equal(rows.get(id).state, 'Observed');
        assert.equal(panel.rowClass({get: () => rows.get(id).level}), '');
    }
});

test('a lost connection is visible and the worst state wins', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[0], [lun('a', 'failed'), lun('b', 'degraded'), lun('c', 'optimal')]);
    respond(requests[1], [controller(1, 'live'), controller(2, 'connecting')]);
    respond(requests[3], [session('failed'), session('recovering')]);
    assert.equal(rows.get('luns').value, '3 · Failed: 1, Degraded: 1, OK: 1');
    assert.equal(rows.get('luns').state, 'Failed');
    assert.equal(rows.get('nvmeof').value, '2 · Connected: 1, Reconnecting: 1');
    assert.equal(rows.get('nvmeof').state, 'Warning');
    assert.equal(rows.get('iscsi').state, 'Failed');
    assert.equal(panel.rowClass({get: () => rows.get('nvmeof').level}), 'proxmox-warning-row');
    assert.equal(panel.rowClass({get: () => rows.get('iscsi').level}), 'proxmox-invalid-row');
    assert.ok(!JSON.stringify([...rows.values()]).includes('private'));
});

test('a connected target without volumes is a warning, a discovery controller is not', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[1], [controller(1, 'live', 0)]);
    respond(requests[3], [session('logged-in', [])]);
    assert.equal(rows.get('nvmeof').value, '1 · No volumes: 1');
    assert.equal(rows.get('nvmeof').state, 'Warning');
    assert.equal(rows.get('iscsi').state, 'Warning');
    panel.refreshSan();
    respond(requests[11], [controller(1, 'live', 0, 'nqn.2014-08.org.nvmexpress.discovery')]);
    assert.equal(rows.get('nvmeof').value, '1 · Connected: 1');
    assert.equal(rows.get('nvmeof').state, 'Observed');
});

test('an unlisted controller state is unknown and never copied', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[1], [controller(1, 'constructor'), controller(2, 'new-private-state')]);
    assert.equal(rows.get('nvmeof').value, '2 · Unknown: 2');
    assert.equal(rows.get('nvmeof').state, 'Warning');
});

test('an enabled storage that is not active is a warning, a disabled one is not', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[9], [{storage: 'down', type: 'iscsi', enabled: 1, active: 0},
        {storage: 'off', type: 'iscsi', enabled: 0, active: 0}]);
    assert.equal(rows.get('storage_status:0').state, 'Warning');
    assert.equal(rows.get('storage_status:1').state, 'Observed');
});

test('every state word has a Russian translation', () => {
    const catalog = JSON.parse(fs.readFileSync(path.join(__dirname,
        '../source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/i18n-ru.json'), 'utf8'));
    const {panel} = fixture();
    const words = Object.values(panel.connectionStates)
        .flatMap(states => Object.values(states).map(entry => entry[0]));
    for (const word of [...words, 'Unknown', 'No volumes', 'State not reported', 'Warning',
        'Observed', 'Unavailable', 'No answer', 'Inactive']) {
        assert.ok(catalog[word], word);
    }
});

test('rows without a valid volume count or device list never reach the summary', () => {
    const {panel, requests, rows} = fixture();
    const described = [];
    const describe = panel.describeConnection;
    panel.describeConnection = function (...args) { described.push(args); return describe.apply(this, args); };
    for (const namespaces of [undefined, null, -1, 1.5, '1', true]) {
        requests.length = 0;
        panel.refreshSan();
        respond(requests[1], [Object.assign(controller(1, 'live'), {namespaces: namespaces})]);
        assert.equal(rows.get('nvmeof').state, 'Unavailable');
        assert.equal(rows.get('nvmeof').value, '—');
    }
    for (const devices of [undefined, null, {}, 'sda', [null], [{devpath: '/dev/a'}]]) {
        requests.length = 0;
        panel.refreshSan();
        respond(requests[3], [Object.assign(session('logged-in'), {devices: devices})]);
        assert.equal(rows.get('iscsi').state, 'Unavailable');
        assert.equal(rows.get('iscsi').value, '—');
    }
    assert.equal(described.length, 0);
});

test('a node that does not answer is a warning, a refused request is not', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    requests[0].failure({timedout: true, status: 0});
    requests[1].failure({status: 596, statusText: 'private'});
    requests[3].failure({status: 200, result: {success: 0, status: 500, message: 'private'}});
    requests[5].failure({status: 200, result: {success: 0, status: 403, message: 'private'}});
    requests[7].failure({status: 501});
    requests[8].failure({status: 403});
    assert.equal(rows.get('storage_config').value, 'No permission');
    for (const id of ['luns', 'nvmeof', 'iscsi']) {
        assert.equal(rows.get(id).state, 'Unavailable');
        assert.equal(rows.get(id).value, 'No answer');
        assert.equal(panel.rowClass({get: () => rows.get(id).level}), 'proxmox-warning-row');
    }
    assert.equal(rows.get('multipath').state, 'Unavailable');
    assert.equal(rows.get('multipath').value, 'No permission');
    assert.equal(panel.rowClass({get: () => rows.get('multipath').level}), '');
    assert.equal(panel.rowClass({get: () => rows.get('plugins').level}), '');
    assert.ok(!JSON.stringify([...rows.values()]).includes('private'));
});

test('rows older than five minutes are marked and keep their values', () => {
    const {panel, requests, rows, timers} = fixture();
    panel.refreshSan();
    requests[7].success({result: {data: [{type: 'custom'}]}});
    requests[8].failure({status: 596});
    const value = rows.get('plugins').value;
    [...timers.values()][0]();
    for (const id of ['plugins', 'storage_config']) {
        assert.deepEqual([rows.get(id).state, rows.get(id).level], ['Stale', 'neutral']);
    }
    assert.equal(rows.get('plugins').value, value);
    panel.refreshSan();
    assert.equal(rows.get('plugins').state, 'Loading...');
});

const toolkitPath = (portal, state, extra = {}) => Object.assign(
    {storage: 'san1', type: 'pvetk-nvme-rdma', portal: portal, state: state, volumes: 1, differs: []}, extra);

test('every Toolkit path has a row with its state and the reason of a failure', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[6], [toolkitPath('192.0.2.1:4420', 'live'),
        toolkitPath('198.51.100.1:4420', 'missing', {error: 'this node has no RDMA device'})]);
    assert.equal(rows.get('toolkit_paths').value, '2 · Connected: 1, Not connected: 1');
    assert.equal(rows.get('toolkit_paths').state, 'Warning');
    assert.equal(rows.get('toolkit_paths:0').value, 'Connected Paths: 1 · Configured: 2');
    assert.equal(rows.get('toolkit_paths:0').level, 'warning');
    assert.equal(rows.get('toolkit_paths:1').value, '192.0.2.1:4420 · Connected');
    assert.equal(rows.get('toolkit_paths:1').state, 'Observed');
    assert.equal(rows.get('toolkit_paths:2').value,
        '198.51.100.1:4420 · Not connected · this node has no RDMA device');
    assert.equal(rows.get('toolkit_paths:2').group, 'Toolkit storage paths');
    assert.ok(!rows.has('toolkit_paths:3'));
});

test('other volumes on another node are reported once for each storage', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[6], ['192.0.2.1:4420', '198.51.100.1:4420'].map(portal =>
        toolkitPath(portal, 'live', {differs: ['pve-02']})));
    const warnings = [...rows.values()].filter(row => row.value === 'Other volumes are seen on: pve-02');
    assert.equal(rows.get('toolkit_paths').level, 'error');
    assert.equal(warnings.length, 1);
    assert.equal(warnings[0].level, 'error');
});

test('groups follow the order of the routes, SAN first', () => {
    const {panel} = fixture();
    const groups = Array.from(panel.routes(), route => panel.inventoryGroup(route[0]));
    const firstSeen = [...new Set(groups)];
    assert.equal(firstSeen[0], 'SAN connectivity');
    assert.deepEqual(groups, firstSeen.flatMap(name => groups.filter(group => group === name)));
});

function storageRows(items) {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[9], items.map((item, index) => ({
        storage: 'pool' + index, type: 'dir', enabled: 1, active: 1, ...item,
    })));
    return rows;
}

test('node usage preserves the highest severity and shows receipt time', () => {
    for (const used of [[95, 85, 0], [0, 85, 95]]) {
        const rows = storageRows(used.map(n => ({total: 100 * 1024, used: n * 1024})));
        assert.equal(rows.get('storage_status').level, 'error');
        assert.match(rows.get('storage_status').value, /^3 · Updated: .*T.*Z$/);
        assert.equal(rows.get('storage_status:1').level, 'warning');
        assert.match(rows.get('storage_status:1').value, /Used: 85.0 KiB \/ 100 KiB \(85%\)/);
        assert.equal(rows.get('storage_status:' + used.indexOf(0)).level, 'good');
    }
});

test('connection-only storages do not report a full or unknown pool', () => {
    const types = ['iscsi', 'iscsidirect', 'nvmeof', 'pvetk-nvme-rdma', 'pvetk-iser'];
    const rows = storageRows(types.map(type => ({type, used: 0, total: 0})));
    assert.equal(rows.get('storage_status').level, 'good');
    types.forEach((type, i) => assert.equal(rows.get('storage_status:' + i).value, type + ' · Active'));
});

test('incomplete counters do not hide peers or imply zero use', () => {
    const items = [{}, {total: 0, used: 0}, {total: 10, used: 11}, {total: 10, used: -1},
        {total: 10, used: null}, {total: 'private', used: 1}, {total: 10, used: false}];
    const rows = storageRows([...items, {total: 10000, used: 9999}]);
    items.forEach((_, i) => assert.equal(rows.get('storage_status:' + i).value, 'dir · Active · Usage: Unknown'));
    assert.match(rows.get('storage_status:' + items.length).value, /99\.9%/);
});

test('refresh discards previously visible capacity when access is lost', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[9], [{storage: 'pool', type: 'dir', enabled: 1, active: 1, total: 100, used: 100}]);
    assert.match(rows.get('storage_status:0').value, /100%/);
    panel.refreshSan();
    requests[19].failure({status: 403});
    assert.equal(rows.get('storage_status').value, 'No permission');
    assert.ok(!rows.has('storage_status:0'));
});

test('configuration shows node restrictions and masks malformed scopes', () => {
    const {panel, rows, requests} = fixture();
    panel.refreshSan();
    respond(requests[8], ['pve-01,pve-02', 'pve-01,pve-01', null, 'private=value', ''].map(
        (nodes, i) => ({type: 'dir', storage: 'pool' + i, nodes})));
    assert.equal(rows.get('storage_config:0').value, 'dir · Nodes: pve-01, pve-02');
    for (let i = 1; i < 5; i++) {
        assert.equal(rows.get('storage_config:' + i).value, 'dir · Nodes: Unknown');
    }
    assert.equal(rows.get('storage_config').level, 'warning');
});

test('interleaved RDMA and iSER observations keep separate denominators', () => {
    const {panel, rows, requests} = fixture();
    panel.refreshSan();
    respond(requests[6], [toolkitPath('a', 'missing'),
        toolkitPath('a', 'live', {type: 'pvetk-iser', storage: 'san2'}),
        toolkitPath('b', 'waiting')]);
    assert.equal(rows.get('toolkit_paths:0').value, 'Connected Paths: 0 · Configured: 2');
    assert.equal(rows.get('toolkit_paths:2').value, 'Connected Paths: 1 · Observed: 1');
    assert.equal(rows.size, 15);
});

test('ambiguous path reports never imply redundancy', () => {
    for (const extra of [[], ['b', 'unknown'], ['b', 'live', {type: 'pvetk-iser'}], ['', 'live']]) {
        const {panel, rows, requests} = fixture();
        panel.refreshSan();
        respond(requests[6], [toolkitPath('a', 'live'),
            extra.length ? toolkitPath(...extra) : toolkitPath('a', 'live')]);
        assert.equal(rows.get('toolkit_paths:0').value, 'Connected Paths: Unknown');
        assert.equal(rows.get('toolkit_paths').level, 'warning');
    }
});

test('live path without volumes retains the warning in the path summary', () => {
    const {panel, rows, requests} = fixture();
    panel.refreshSan();
    respond(requests[6], [toolkitPath('a', 'live', {volumes: 0})]);
    assert.equal(rows.get('toolkit_paths:0').level, 'warning');
    assert.equal(rows.get('toolkit_paths:1').level, 'warning');
});

test('TCP target counts exclude discovery and other transports, and deduplicate portals', () => {
    const {panel, rows, requests} = fixture();
    panel.refreshSan();
    respond(requests[1], [controller(1, 'live'), controller(2, 'live'),
        {...controller(3, 'connecting'), portal: 'private-alt'},
        controller(4, 'live', 0, 'nqn.2014-08.org.nvmexpress.discovery'),
        {...controller(5, 'live'), transport: 'rdma'}, controller(6, 'live', 0, 'private-second')]);
    assert.equal(rows.get('nvmeof:0').section, 'NVMe/TCP · Target #1');
    assert.equal(rows.get('nvmeof:0').value, 'Portal (Connected / Observed): 1 / 2 · NVMe-oF controllers (Connected: 2, Reconnecting: 1)');
    assert.equal(rows.get('nvmeof:1').level, 'warning');
    assert.match(rows.get('nvmeof:1').value, /No volumes: 1/);
    assert.ok(!rows.has('nvmeof:2'));
    assert.ok(!JSON.stringify([...rows.values()]).includes('private'));
});

test('iSCSI counts are scoped to each target even when portals overlap', () => {
    const {panel, rows, requests} = fixture();
    panel.refreshSan();
    respond(requests[3], [session('logged-in'), {...session('failed'), target: 'private-other'},
        {...session('recovering'), portal: 'private-alt'}]);
    assert.match(rows.get('iscsi:0').value, /1 \/ 2 · Sessions \(Connected: 1, Reconnecting: 1/);
    assert.match(rows.get('iscsi:1').value, /0 \/ 1 · Sessions \(Failed: 1/);
    assert.equal(rows.get('iscsi:1').level, 'error');
    assert.ok(!JSON.stringify([...rows.values()]).includes('private'));
});

test('missing or conflicting endpoint evidence cannot report a healthy target', () => {
    for (const item of [session('not-connected'), {...session('logged-in'), portal: ' '}, session('unknown')]) {
        const {panel, rows, requests} = fixture();
        panel.refreshSan();
        respond(requests[3], [session('logged-in'), item]);
        assert.match(rows.get('iscsi:0').value, /Unknown/);
        assert.equal(rows.get('iscsi').level, 'warning');
    }
});

test('permission loss and late callbacks cannot restore target details', () => {
    const {panel, rows, requests} = fixture();
    panel.refreshSan();
    respond(requests[3], [session('logged-in')]);
    panel.refreshSan();
    requests[13].failure({status: 403});
    respond(requests[1], [controller(1, 'live')]);
    assert.ok(!rows.has('iscsi:0'));
    assert.ok(!rows.has('nvmeof:0'));
});

const guest = (vmid, type = 'qemu', node = 'pve-01') =>
    ({vmid, type, node, status: type === 'qemu' ? 'stopped' : 'running', name: 'private'});

function inspect(guests) {
    const view = fixture();
    view.panel.refreshSan(true);
    respond(view.requests[8], [{storage: 'fast', type: 'lvm'}, {storage: 'slow', type: 'dir'}]);
    assert.equal(view.requests[10].url, '/cluster/resources?type=vm');
    respond(view.requests[10], guests);
    return view;
}

test('inspection is explicit and requires readable storage configuration', () => {
    const {panel, requests, rows} = fixture();
    panel.refreshSan();
    respond(requests[8], [{storage: 'fast', type: 'dir'}]);
    assert.equal(requests.length, 10);
    assert.ok(!rows.has('guests'));
    panel.refreshSan(true);
    requests[18].failure({status: 403});
    assert.equal(requests.length, 20);
    assert.equal(rows.get('guests').value, 'Not inspected');
    assert.equal(rows.get('storage_config').value, 'No permission');
});

test('visible current VM and CT slots include stopped guests without disclosing paths or names', () => {
    const guests = [guest('121', 'lxc'), guest(120), guest(122, 'qemu', 'pve-02')];
    const {requests, rows, panel} = inspect(guests);
    assert.deepEqual(requests.slice(11).map(r => r.url), [
        '/nodes/pve-01/qemu/120/config?current=1', '/nodes/pve-01/lxc/121/config?current=1']);
    respond(requests[12], {rootfs: 'fast:private-root,size=10G', mp0: 'volume=slow:private,mp=/data',
        mp1: '/private,mp=/host', scsi0: 'fast:private', hostname: 'private'});
    respond(requests[11], {scsi0: 'fast:private,discard=on', virtio2: 'file=fast:private',
        efidisk0: 'fast:private', tpmstate0: 'fast:private', ide2: 'slow:iso/private,media=cdrom',
        sata0: 'hidden:private', unused1: 'slow:private', mp1: 'fast:private', cipassword: 'private'});
    assert.ok(!rows.has('guest:0'));
    assert.equal(requests[13].url, '/cluster/resources?type=vm');
    respond(requests[13], guests);
    assert.ok(requests.every(r => r.method === 'GET' && r.timeout > 0));
    assert.equal(rows.get('guests').state, 'Partial');
    assert.equal(rows.get('guests').value, 'Inspected: 2 / 2');
    assert.equal(rows.get('guest:0').section, 'Storage: fast');
    assert.equal(rows.get('guest:0').value, 'VM 120 · Stopped');
    assert.equal(rows.get('guest:0').content, 'efidisk0, scsi0, tpmstate0, virtio2');
    assert.equal(rows.get('guest:1').value, 'CT 121 · Running');
    assert.equal(rows.get('guest:1').content, 'rootfs');
    assert.equal(rows.get('guest:2').content, 'ide2, unused1');
    assert.equal(rows.get('guest:3').content, 'mp0');
    assert.ok(!rows.has('guest:4'));
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /private|hidden|password|\/host/);
    panel.markStale();
    assert.equal(rows.get('guest:0').state, 'Stale');
    panel.refreshSan();
    assert.ok(!rows.has('guest:0'));
});

test('unreadable guest configurations retain only safe results and aggregate errors', () => {
    const guests = [guest(100), guest(101), guest(102), guest(103)];
    const {requests, rows} = inspect(guests);
    requests[11].failure({status: 200, result: {success: 0, status: 403, message: 'private'}});
    requests[12].failure({timedout: true});
    respond(requests[13], {scsi0: ['private']});
    respond(requests[14], {scsi0: 'fast:private'});
    respond(requests[15], guests);
    assert.equal(rows.get('guests').level, 'warning');
    assert.match(rows.get('guests').value, /Inspected: 1 \/ 4 · No permission: 1 · Timed out: 1 · Unknown: 1/);
    assert.equal(rows.get('guest:0').value, 'VM 103 · Stopped');
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /private|VM 10[012]/);
});

test('an empty visible list never clears a storage for removal', () => {
    const {requests, rows} = inspect([]);
    assert.equal(requests.length, 11);
    assert.equal(rows.get('guests').state, 'Partial');
    assert.match(rows.get('guests').value, /No observations/);
});

test('invalid route components and duplicate identities never start configuration reads', () => {
    for (const list of [[guest('101/../config')], [guest(123, 'other')], [guest(123), guest('123')], null]) {
        const {requests, rows} = inspect(list);
        assert.equal(requests.length, 11);
        assert.equal(rows.get('guests').state, 'Unavailable');
    }
});

test('recheck suppresses migrated, hidden and replaced guests', () => {
    const {requests, rows} = inspect([guest(100), guest(101), guest(102)]);
    for (const index of [11, 12, 13]) { respond(requests[index], {scsi0: 'fast:private'}); }
    respond(requests[14], [guest(100, 'qemu', 'pve-02'), guest(102, 'lxc')]);
    assert.equal(rows.get('guests').level, 'warning');
    assert.ok(!rows.has('guest:0'));
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /VM 10[012]/);
});

test('permission loss on recheck discards the whole projection', () => {
    const {requests, rows} = inspect([guest(125)]);
    respond(requests[11], {scsi0: 'fast:private'});
    requests[12].failure({status: 403});
    assert.equal(rows.get('guests').value, 'No permission');
    assert.ok(!rows.has('guest:0'));
});

test('generation replacement and destruction stop the queue and discard late replies', () => {
    for (const destroy of [false, true]) {
        const {panel, requests, rows} = inspect(Array.from({length: 10}, (_, i) => guest(100 + i)));
        assert.equal(requests.length, 15);
        panel.refreshSan(true);
        assert.equal(requests.length, 15);
        if (destroy) { panel.destroyed = true; } else { panel.refreshSan(); }
        for (let i = 11; i < 15; i++) { respond(requests[i], {scsi0: 'fast:private'}); }
        assert.equal(requests.length, destroy ? 15 : 25);
        assert.ok(!rows.has('guest:0'));
    }
});

test('the deadline stops dispatch even if every active read is blocked', () => {
    const {requests, rows, timers} = inspect(Array.from({length: 6}, (_, i) => guest(100 + i)));
    assert.equal(timers.size, 2);
    [...timers.values()][1]();
    respond(requests[11], {scsi0: 'fast:private'});
    assert.equal(requests.length, 15);
    assert.equal(rows.get('guests').value, 'Timed out');
    assert.ok(!rows.has('guest:0'));
});

test('large nodes have a deterministic read budget, visible progress and a partial result', () => {
    const guests = Array.from({length: 130}, (_, i) => guest(229 - i));
    const {requests, rows} = inspect(guests);
    assert.equal(requests.length, 15);
    for (let i = 0; i < 128; i++) {
        assert.equal(requests[i + 11].url, '/nodes/pve-01/qemu/' + (100 + i) + '/config?current=1');
        respond(requests[i + 11], {scsi0: 'fast:private'});
        assert.equal(rows.get('guests').value, 'Progress: ' + (i + 1) + ' / 128');
    }
    assert.equal(requests.length, 140);
    respond(requests[139], guests);
    assert.equal(rows.get('guests').value, 'Inspected: 128 / 130 · Not inspected: 2');
    assert.equal(rows.get('guests').level, 'warning');
});

test('an arriving guest triggers a refresh warning even when all initial reads succeeded', () => {
    const {requests, rows} = inspect([guest(143)]);
    respond(requests[11], {scsi0: 'fast:vm-143-disk-0'});
    respond(requests[12], [guest(143), guest(145)]);
    assert.equal(rows.get('guests').level, 'warning');
    assert.match(rows.get('guests').value, /Stale snapshot/);
    assert.equal(rows.get('guest:0').value, 'VM 143 · Stopped');
});

test('ambiguous backing references are rejected and host paths are never interpreted as volumes', () => {
    const {panel} = fixture();
    const visible = new Set(['fast']);
    assert.equal(panel.guestDisks('qemu', {scsi0: 'slow:disk,file=fast:disk'}, visible), null);
    assert.equal(panel.guestDisks('lxc', {mp0: '/fast:disk,mp=/fast'}, visible).size, 0);
    assert.equal(panel.guestDisks('qemu', {scsi0: 'slow:fast:disk', args: 'fast:disk'}, visible).size, 0);
    assert.equal(panel.guestDisks('qemu', {virtio2: 'cache=none,file=fast:disk'}, visible).get('fast')[0], 'virtio2');
});

const revision = 'a'.repeat(40);
const sanStore = {storage: 'san1', type: 'pvetk-nvme-rdma', digest: revision};
const member = (node, status = 'online') => ({node, status});
const peers = [member('node1'), member('node2')];
const pathReport = (token = '1', extra = {}) => [toolkitPath('private', 'live', {
    plugin: 'registered', config_digest: revision, wwid_set: token.repeat(64),
    layout: [{address: 1, sectors: '8192', logical: 512, physical: 4096}], ...extra,
})];

function compare(stores = [sanStore], nodes = peers, advise = false) {
    const view = fixture();
    view.panel.compareNodes(advise);
    assert.deepEqual(view.requests.map(r => r.url), ['/storage', '/nodes']);
    respond(view.requests[1], nodes);
    respond(view.requests[0], stores);
    view.finish = (finalStores = stores, finalNodes = nodes) => {
        const [config, roster] = view.requests.slice(-2);
        assert.equal(config.url, '/storage');
        assert.equal(roster.url, '/nodes');
        respond(config, finalStores);
        respond(roster, finalNodes);
        assert.ok(view.requests.every(r => r.method === 'GET' && r.timeout > 0));
    };
    return view;
}

test('all nodes compares fresh WWID sets without exposing fingerprints or old peer lists', () => {
    const {requests, rows, finish} = compare();
    assert.deepEqual(requests.slice(2).map(r => r.url), [
        '/nodes/node1/toolkit/storage-paths?compare=1', '/nodes/node2/toolkit/storage-paths?compare=1']);
    respond(requests[3], pathReport('1', {differs: ['private-peer']}));
    respond(requests[2], pathReport());
    assert.equal(rows.get('compare').value, 'Progress: 2 / 2');
    finish();
    assert.equal(rows.get('compare:0').content,
        'Plugin: Available · WWID · OK · Namespace / LUN · OK · Size · OK · Block / Format · OK');
    assert.equal(rows.get('compare:1').level, 'good');
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /private|1111111111|aaaaaaaaaa/);
});

test('loss of all paths, stale target and old package cannot confirm current agreement', () => {
    for (const other of [pathReport('1', {state: 'missing'}), pathReport('1', {config_digest: 'b'.repeat(40)}),
        pathReport('1', {volumes: 0}), [toolkitPath('private', 'live')], [], pathReport('x'),
        [...pathReport(), ...pathReport()]]) {
        const {requests, rows, finish} = compare();
        respond(requests[2], pathReport());
        respond(requests[3], other);
        finish();
        assert.match(rows.get('compare:0').content, /WWID · Not verified/);
        assert.match(rows.get('compare:1').content, /WWID · Not verified/);
        assert.notEqual(rows.get('compare:1').level, 'good');
        if (other[0]?.state === 'missing') { assert.equal(rows.get('compare:1').level, 'error'); }
    }
});

test('live disagreements name the peer even when a third node is offline', () => {
    const {requests, rows, finish} = compare([sanStore], [...peers, member('node3', 'offline')]);
    assert.equal(requests.length, 4);
    respond(requests[2], pathReport('1'));
    respond(requests[3], pathReport('2'));
    finish();
    assert.equal(rows.get('compare:0').content, 'Plugin: Available · Other volumes are seen on: node2');
    assert.equal(rows.get('compare:1').content, 'Plugin: Available · Other volumes are seen on: node1');
    assert.equal(rows.get('compare:1').level, 'error');
    assert.equal(rows.get('compare:2').value, 'Node is offline');
});

test('unassigned, disabled, missing, denied and timed out remain distinct', () => {
    const stores = [{...sanStore, nodes: 'node1,node2,node4'}, {...sanStore, storage: 'zzz', disable: 1}];
    const {requests, rows, finish} = compare(stores, [...peers, member('node3')]);
    assert.equal(requests.length, 4);
    requests[2].failure({status: 403, statusText: 'private'});
    requests[3].failure({status: 596, timedout: true});
    finish();
    assert.deepEqual([...rows.values()].map(r => r.value), [
        'No permission', 'Timed out', 'Not configured', 'Not seen',
        'Disabled', 'Disabled', 'Disabled', 'Disabled']);
    assert.ok(!JSON.stringify([...rows.values()]).includes('private'));
});

test('different capacities and severities are preserved on shared pools without activation', () => {
    const stores = [{storage: 'pool', type: 'nfs', shared: 1, digest: revision}];
    const {requests, rows, finish} = compare(stores);
    assert.equal(requests.length, 5);
    assert.equal(requests[4].url, '/cluster/resources?type=storage');
    const plugin = [{type: 'nfs', storage: 'pool', config_digest: revision, plugin: 'registered'}];
    respond(requests[2], plugin);
    respond(requests[3], plugin);
    const stats = {type: 'storage', plugintype: 'nfs', status: 'available', storage: 'pool'};
    respond(requests[4], [{...stats, node: 'node2', disk: 20, maxdisk: 200},
        {...stats, node: 'node1', disk: 97, maxdisk: 100}]);
    finish();
    assert.equal(rows.size, 2);
    assert.equal(rows.get('compare:0').section, 'node1');
    assert.match(rows.get('compare:0').value, /97%/);
    assert.equal(rows.get('compare:0').level, 'error');
    assert.match(rows.get('compare:1').value, /10%/);
    assert.equal(rows.get('compare:1').level, 'good');
});

test('a changed revision or node state discards every comparison row', () => {
    for (const [stores, nodes] of [[[ {...sanStore, digest: 'c'.repeat(40)} ], peers],
        [[sanStore], [peers[0], member('node2', 'offline')]], [[], peers]]) {
        const {requests, rows, finish} = compare();
        respond(requests[2], pathReport());
        respond(requests[3], pathReport());
        finish(stores, nodes);
        assert.equal(rows.size, 1);
        assert.match(rows.get('compare').value, /Stale snapshot/);
    }
});

test('revalidation failure, cancellation and time limit leave no cached results', () => {
    const first = compare();
    respond(first.requests[2], pathReport());
    respond(first.requests[3], pathReport());
    first.requests[4].failure({status: 403});
    respond(first.requests[5], peers);
    assert.equal(first.rows.get('compare').value, 'No permission');
    const second = compare();
    second.panel.refreshSan();
    respond(second.requests[2], pathReport());
    respond(second.requests[3], pathReport());
    assert.equal(second.requests.length, 14);
    assert.ok(!second.rows.has('compare'));
    const third = compare();
    [...third.timers.values()][1]();
    respond(third.requests[2], pathReport());
    respond(third.requests[3], pathReport());
    assert.equal(third.requests.length, 4);
    assert.equal(third.rows.get('compare').value, 'Timed out');
});

test('comparison cannot dispatch unsafe node paths or exceed the concurrency limit', () => {
    for (const nodes of [[member('../unsafe')], [peers[0], peers[0]], Array.from({length: 65}, (_, i) => member('n' + i))]) {
        const {requests, rows} = compare([sanStore], nodes);
        assert.equal(requests.length, 2);
        assert.equal(rows.get('compare').state, 'Unavailable');
    }
    const {requests, finish, rows} = compare([sanStore], Array.from({length: 8}, (_, i) => member('n' + i)));
    assert.equal(requests.length, 6);
    for (let i = 2; i < 10; i++) { respond(requests[i], pathReport()); }
    finish();
    assert.equal(rows.size, 8);
});

function nativePair(type, first, second) {
    const {requests, rows, finish} = compare([{...sanStore, type}]);
    respond(requests[2], pathReport('1', {type, ...first}));
    respond(requests[3], pathReport('1', {type, ...second}));
    finish();
    return [rows.get('compare:0'), rows.get('compare:1')];
}

const ns = (address, extra = {}) => ({address, sectors: '8192', logical: 512, physical: 4096, ...extra});

test('native NVMe/TCP binds NSIDs to WWIDs and detects a swap even with identical sizes', () => {
    const [one, two] = nativePair('nvmeof', {volumes: 2, layout: [ns(1), ns(2)]},
        {volumes: 2, layout: [ns(2), ns(1)]});
    assert.equal(one.level, 'error');
    assert.match(one.value, /NSID 1 · 4.0 MiB · 512\/4096 B/);
    assert.match(one.content, /WWID · OK/);
    assert.match(one.content, /Namespace \/ LUN differs across cluster nodes: node2/);
    assert.match(two.content, /Namespace \/ LUN differs across cluster nodes: node1/);
    assert.match(two.content, /Block \/ Format · OK/);
});

test('iSCSI session count includes LUN zero and reports size and geometry drift separately', () => {
    const [one, two] = nativePair('iscsi', {layout: [ns(0)]},
        {layout: [ns(0, {logical: 4096, sectors: '16384'})]});
    assert.match(one.value, /Sessions: 1 \/ 1 · LUN 0/);
    assert.equal(two.level, 'error');
    assert.match(two.content, /Size differs across cluster nodes: node1/);
    assert.match(one.content, /Block \/ Format differs across cluster nodes: node2/);
    assert.match(one.content, /Namespace \/ LUN · OK/);
});

test('large sector counts are compared without loss of integer precision', () => {
    const [one] = nativePair('nvmeof', {layout: [ns(1, {sectors: '9007199254740992'})]},
        {layout: [ns(1, {sectors: '9007199254740993'})]});
    assert.match(one.content, /Size differs across cluster nodes/);
});

test('untrusted and incomplete geometry is never treated as corroboration', () => {
    for (const layout of [null, [], [null], [ns(1, {logical: 777})], [ns(1, {sectors: 'private'})],
        [ns(1, {sectors: '7', logical: 4096})], [ns(1, {physical: 256})], [ns(1), ns(2)]]) {
        const [one, two] = nativePair('nvmeof', {}, {layout});
        assert.equal(two.level, 'warning');
        assert.match(one.content, /WWID · OK/);
        assert.match(one.content, /Block \/ Format · Not verified/);
        assert.doesNotMatch(JSON.stringify([one, two]), /private/);
    }
});

test('zero and duplicate namespace IDs cannot verify a mapping', () => {
    for (const layout of [[ns(0)], [ns(2), ns(2)]]) {
        const [one, two] = nativePair('nvmeof', {volumes: layout.length, layout}, {volumes: layout.length, layout});
        assert.equal(two.level, 'warning');
        assert.match(one.content, /Namespace \/ LUN · Not verified/);
    }
});

test('a missing plugin or an older worker never confirms a current identity', () => {
    for (const other of [{plugin: undefined}, {plugin: 'missing'}, {observation: 'empty'},
        {observation: 'disabled'}, {observation: 'unknown'}]) {
        const [one, two] = nativePair('iscsi', {}, other);
        assert.match(one.content, /WWID · Not verified/);
        assert.equal(two.level, 'warning');
    }
});

test('denied plugin information cannot mask a critical native capacity observation', () => {
    const {requests, rows, finish} = compare([{storage: 'pool', type: 'dir', digest: revision}]);
    requests[2].failure({status: 403});
    respond(requests[3], [{storage: 'pool', type: 'dir', config_digest: revision, plugin: 'missing'}]);
    respond(requests[4], peers.map(({node}) =>
        ({node, storage: 'pool', plugintype: 'dir', status: 'available', disk: 96, maxdisk: 100})));
    finish();
    assert.equal(rows.get('compare:0').content, 'Plugin: No permission');
    assert.equal(rows.get('compare:1').content, 'Plugin: Missing');
    assert.equal(rows.get('compare:0').level, 'error');
    assert.equal(rows.get('compare:1').level, 'error');
});

test('contradictory volume counts cannot confirm identity even with equal fingerprints', () => {
    const [one, two] = nativePair('nvmeof', {}, {volumes: 2, layout: [ns(1), ns(2)]});
    for (const row of [one, two]) {
        assert.match(row.content, /WWID · Not verified/);
        assert.doesNotMatch(row.content, /· OK/);
    }
});

test('advisor keeps lost paths ahead of incomplete evidence and ignores disabled placements', () => {
    const stores = [sanStore, {...sanStore, storage: 'disabled', disable: 1}];
    const {requests, rows, finish} = compare(stores, [...peers, member('node3', 'offline')], true);
    respond(requests[2], pathReport('1', {volumes: 0}));
    respond(requests[3], pathReport('1', {state: 'missing'}));
    finish();
    assert.equal(rows.get('advisor').value, 'Findings: 3');
    assert.equal(rows.get('advisor').state, 'Partial');
    assert.equal(rows.get('advice:san1:node2').order, 1);
    assert.equal(rows.get('advice:san1:node2').state, 'Critical');
    assert.match(rows.get('advice:san1:node1').content, /no volumes.*redundancy/);
    assert.match(rows.get('advice:san1:node3').content, /Assigned node/);
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /disabled|private|111111111/);
});

test('advisor reports mapping drift without losing a second node with no access', () => {
    const {requests, rows, finish} = compare([sanStore], [...peers, member('node3')], true);
    respond(requests[2], pathReport());
    respond(requests[3], pathReport('1', {layout: [{address: 2, sectors: '8192', logical: 512, physical: 4096}]}));
    requests[4].failure({status: 403});
    finish();
    const row = rows.get('advice:san1:node1');
    assert.equal(row.level, 'error');
    assert.match(row.value, /Namespace \/ LUN differs.*node2/);
    assert.match(row.content, /Volume mismatch/);
    assert.match(rows.get('advice:san1:node3').value, /No permission/);
});

test('advisor compares only common nodes and never displays backend keys', () => {
    const template = {digest: revision, type: 'nfs', server: 'hidden-host', export: '/secret'};
    const stores = [{...template, storage: 'one'}, {...template, storage: 'two', nodes: 'node2'},
        {...template, storage: 'three', nodes: 'node1', export: '/elsewhere'}];
    const {requests, rows, finish} = compare(stores, peers, true);
    const plugins = stores.map(s => ({type: s.type, storage: s.storage, config_digest: revision, plugin: 'registered'}));
    respond(requests[2], plugins);
    respond(requests[3], plugins);
    respond(requests[4], peers.flatMap(p => stores.map(s => ({plugintype: s.type, storage: s.storage,
        node: p.node, status: 'available', disk: s.storage === 'three' ? 96 : 3, maxdisk: 100}))));
    finish(stores.slice().reverse(), peers.slice().reverse());
    assert.equal(rows.get('advisor').value, 'Findings: 3');
    assert.equal(rows.size, 4);
    assert.equal(rows.has('advice:one:node1'), false);
    assert.match(rows.get('advice:one:node2').content, /Same backend settings as two/);
    assert.match(rows.get('advice:two:node2').content, /Same backend settings as one/);
    assert.match(rows.get('advice:three:node1').content, /Space is low/);
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /hidden-host|secret|elsewhere/);
});

test('advisor cannot retain recommendations after a changed scope, cancellation or stale access', () => {
    for (const mode of ['scope', 'acl', 'refresh']) {
        const {requests, rows, finish, panel} = compare([sanStore], peers, true);
        respond(requests[2], pathReport());
        respond(requests[3], pathReport('2'));
        if (mode === 'scope') { finish([]); }
        if (mode === 'acl') { requests[4].failure({status: 403}); respond(requests[5], peers); }
        if (mode === 'refresh') { panel.refreshSan(); respond(requests[4], [sanStore]); respond(requests[5], peers); }
        assert.ok(!rows.has('advisor'));
        assert.doesNotMatch(JSON.stringify([...rows.values()]), /san1|mismatch/);
    }
});

test('advisor never equates no findings with maintenance clearance', () => {
    const {requests, rows, finish} = compare([sanStore], peers, true);
    for (const req of requests.slice(2)) {
        respond(req, [...pathReport(), ...pathReport('1', {portal: 'other', layout: undefined})]);
    }
    finish();
    assert.equal(rows.get('advisor').value, 'Findings: 0');
    assert.equal(rows.get('advisor').state, 'Partial');
    assert.match(rows.get('advisor').content, /cannot confirm/);
});

const traceRevision = 'a'.repeat(40);
const traceStores = ['pool', 'san', 'archive'].map((storage, i) => ({storage, digest: 'b'.repeat(40),
    type: ['lvm', 'nvmeof', 'dir'][i], base: i ? undefined : 'san:private-namespace'}));
function traceAnswers(kind = 'qemu') {
    const config = kind === 'qemu' ?
        {digest: traceRevision, scsi0: 'file=pool:private-volume,cache=none', unused1: 'archive:private-spare',
            efidisk0: 'hidden:private-boot'} :
        {digest: traceRevision, rootfs: 'volume=pool:private-root,size=8G', mp0: '/private-mount,mp=/inside',
            mp1: 'mp=/data,volume=archive:private-data'};
    const changes = kind === 'qemu' ?
        [{key: 'scsi0', value: config.scsi0, pending: 'archive:private-new'},
            {key: 'unused1', value: config.unused1, delete: 2}] :
        [{key: 'mp1', value: config.mp1, delete: 1}];
    return {
        '/cluster/resources?type=vm': [guest(229, kind)], '/storage': traceStores,
        '/cluster/ha/status/current': [], '/cluster/replication': [],
        '/config?current=1': config, '/pending': changes,
        '/snapshot': [{name: 'current', digest: traceRevision}, {name: 'private_backup', snaptime: 100}],
        '/snapshot/private_backup/config': {snaptime: 100, [kind === 'qemu' ? 'virtio0' : 'mp2']: 'archive:private-old'},
    };
}

function traceWith(data, modify = () => false, kind = 'qemu') {
    const view = fixture();
    view.panel.traceGuest('229');
    const hits = new Map();
    let count = 0;
    for (const req of view.requests) {
        const url = req.url.replace('/nodes/pve-01/' + kind + '/229', '');
        hits.set(url, (hits.get(url) || 0) + 1);
        assert.ok(view.requests.length - count++ <= 4);
        assert.equal(req.method, 'GET');
        assert.equal(req.timeout, 8000);
        if (modify(req, url, hits.get(url))) { continue; }
        assert.ok(Object.hasOwn(data, url), url);
        respond(req, data[url]);
    }
    return view;
}

test('trace keeps a stopped VM, pending, forced removal and snapshot references separate', () => {
    const {rows, requests} = traceWith(traceAnswers());
    assert.equal(requests.length, 13);
    assert.equal(rows.get('trace').section, 'VM 229 · Stopped');
    assert.equal(rows.get('trace').state, 'Partial');
    assert.equal(rows.get('trace').value, 'Pending changes: 2 · Snapshots: 1 / 1');
    assert.equal(rows.get('trace:1').value, 'Not verified');
    assert.equal(rows.get('trace:2').content, 'lvm → san · nvmeof');
    assert.equal(rows.get('trace:4').group, 'Pending change');
    assert.equal(rows.get('trace:4').value, 'archive');
    assert.equal(rows.get('trace:5').group, 'Force removal pending');
    assert.match(rows.get('trace:6').group, /^Snapshot #1 · 1970-/);
    assert.equal(rows.get('trace:6').section, 'virtio0');
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /private|hidden|aaaaaaa/);
});

test('container mount and rootfs slots mask host paths and invisible LVM bases', () => {
    const data = traceAnswers('lxc');
    data['/storage'] = traceStores.filter(s => s.storage !== 'san');
    const {rows} = traceWith(data, undefined, 'lxc');
    assert.equal(rows.get('trace').section, 'CT 229 · Running');
    assert.equal(rows.get('trace:1').value, 'Not verified');
    assert.equal(rows.get('trace:2').value, 'archive');
    assert.equal(rows.get('trace:3').content, 'lvm → Not verified');
    assert.equal(rows.get('trace:3').state, 'Not verified');
    assert.equal(rows.get('trace:4').group, 'Removal pending');
    assert.equal(rows.get('trace:5').section, 'mp2');
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /private|inside|san/);
});

test('lost permissions, a changed revision, moved guest or filtered inventory discards the entire trace', () => {
    for (const [route, value] of [['/storage', traceStores.slice(1)], ['/config?current=1', {digest: 'd'.repeat(40)}],
        ['/cluster/resources?type=vm', [guest(229, 'qemu', 'pve-02')]], ['/storage', null],
        ['/snapshot/private_backup/config', null]]) {
        const {rows} = traceWith(traceAnswers(), (req, url, count) => {
            if (url !== route || (count !== 2 && !url.startsWith('/snapshot/'))) { return false; }
            if (value) { respond(req, value); }
            else { req.failure({status: 403, message: 'private'}); }
            return true;
        });
        assert.equal(rows.size, 1);
        assert.equal(rows.get('trace').state, 'Unavailable');
        assert.match(rows.get('trace').value, /Stale|No permission/);
    }
});

test('malformed snapshot names and inconsistent pending records cannot imply full coverage', () => {
    const data = traceAnswers();
    data['/snapshot'][1].name = '../private';
    data['/pending'][0].value = 'archive:changed';
    const {rows, requests} = traceWith(data);
    assert.equal(requests.length, 12);
    assert.equal(rows.get('trace').value, 'Pending changes: Not verified · Snapshots: Not verified');
    assert.equal(rows.size, 6);
});

test('only the newest sixteen snapshots are considered, with busy and failed reads counted as gaps', () => {
    const data = traceAnswers();
    data['/snapshot'] = [data['/snapshot'][0], ...Array.from({length: 22}, (_, i) =>
        ({name: 's' + i, snaptime: i, snapstate: i === 17 ? 'prepare' : undefined}))];
    const {requests, rows} = traceWith(data, (req, url) => {
        const match = /^\/snapshot\/s(\d+)\/config$/.exec(url);
        if (!match) { return false; }
        if (Number(match[1]) === 16) { req.failure({status: 504}); }
        else { respond(req, {virtio0: 'pool:private-disk'}); }
        return true;
    });
    assert.equal(requests.length, 27);
    assert.match(requests[7].url, /snapshot\/s21\/config/);
    assert.match(requests.at(-6).url, /snapshot\/s6\/config/);
    assert.match(rows.get('trace').value, /Snapshots: 14 \/ 22$/);
});

test('invalid guest, deadline, refresh and expired observation never leave previous references', () => {
    const {panel, requests, timers, rows} = fixture();
    panel.traceGuest('229/../');
    assert.equal(requests.length, 0);
    panel.traceGuest(229);
    [...timers.values()][0]();
    assert.equal(rows.get('trace').value, 'Timed out');
    panel.traceGuest(229);
    const late = requests.slice();
    panel.refreshSan();
    late.forEach(req => respond(req, traceAnswers()[req.url]));
    assert.equal(requests.length, 14);
    assert.ok(!rows.has('trace'));
    const ready = traceWith(traceAnswers());
    [...ready.timers.values()][0]();
    assert.doesNotMatch(JSON.stringify([...ready.rows.values()]), /archive|pool/);
});

test('browser dependency fixture includes current and historical PVE references', () => {
    const {answer} = require('../tools/ui_layout/answers');
    const {panel, rows, requests} = fixture('pve1');
    panel.traceGuest('101');
    for (const req of requests) {
        const url = new URL(req.url, 'https://example.invalid');
        respond(req, answer('GET', url.pathname, url.searchParams));
    }
    assert.equal(rows.get('trace:4').value, 'local-lvm-thin-pool');
    assert.equal(rows.get('service:1').value, 'Enabled: 1 / 2');
    assert.match(rows.get('trace:4').group, /Snapshot #1/);
});

function services(kind = 'qemu') {
    const data = traceAnswers(kind);
    const job = (guest, jobnum) => ({guest, id: guest + '-' + jobnum, jobnum, target: 'private-node',
        comment: 'private-comment', type: 'local'});
    data['/cluster/ha/status/current'] = [{type: 'quorum'}, {type: 'service', sid: 'vm:2290', crm_state: 'error'},
        {type: 'service', sid: kind === 'lxc' ? 'ct:229' : 'vm:229', node: 'pve-01', status: 'private',
            request_state: 'started', crm_state: 'started'}];
    data['/cluster/replication'] = [job(2290, 0), job(229, 0), {...job('229', 1), disable: '1'},
        {...job(229, 2), disable: true, remove_job: 'full'}];
    return data;
}

test('HA and configured replication jobs are scoped to the exact VM or container, with no status side effects', () => {
    for (const kind of ['qemu', 'lxc']) {
        const data = services(kind);
        const config = data['/config?current=1'];
        config[kind === 'lxc' ? 'mp2' : 'scsi1'] = 'pool:private-disk,replicate=0,backup=0';
        const {rows, requests} = traceWith(data, (req, url, attempt) => {
            if (attempt === 2 && url === '/cluster/replication') { respond(req, [...data[url]].reverse()); return true; }
        }, kind);
        assert.equal(rows.get('service:0').value, 'started');
        assert.equal(rows.get('service:1').value, 'Enabled: 1 / 3');
        assert.match(rows.get('service:1').content, /Disabled: 1 · Removal pending: 1 · Last sync not checked/);
        const slot = [...rows.values()].find(r => r.group === 'Current' && r.section === (kind === 'lxc' ? 'mp2' : 'scsi1'));
        assert.match(slot.content, /Replication excluded · Backup excluded/);
        assert.doesNotMatch(JSON.stringify([...rows.values()]), /private|2290|229-1|error/);
        assert.equal(requests.filter(r => r.url === '/cluster/replication').length, 2);
        assert.ok(requests.every(r => !r.url.match(/^\/nodes\/.*replication/)));
    }
});

test('service changes, timeouts and ACL loss hide only affected optional evidence', () => {
    for (const reason of ['changed', 'denied', 'timeout']) {
        const data = services();
        const {rows} = traceWith(data, (req, url, attempt) => {
            if (attempt !== 2 || !['/cluster/replication', '/cluster/ha/status/current'].includes(url)) { return false; }
            if (reason !== 'changed') { req.failure({status: reason === 'denied' ? 403 : 504, message: 'private'}); }
            else if (url === '/cluster/replication') { respond(req, data[url].map(row => ({...row, target: 'other'}))); }
            else { respond(req, []); }
            return true;
        });
        for (const key of ['service:0', 'service:1']) {
            assert.equal(rows.get(key).value, 'Not verified');
            assert.equal(rows.get(key).content, {changed: 'Changed during check', denied: 'No permission',
                timeout: 'Incomplete observation'}[reason]);
        }
        assert.equal(rows.get('trace:2').value, 'pool');
    }
});

test('invalid or ambiguous jobs and HA resources never imply no dependencies', () => {
    for (const mutate of [
        (ha, jobs) => { ha.push(ha[2]); jobs.push(jobs[1]); },
        (ha, jobs) => { ha[2].sid = 'ct:229'; jobs[1].guest = 230; },
        (ha, jobs) => { ha[2].id = 'service:vm:230'; jobs[1].disable = 'false'; },
        (ha, jobs) => { ha[2].sid = 'invalid'; jobs[1].jobnum = 12; },
    ]) {
        const data = services();
        mutate(data['/cluster/ha/status/current'], data['/cluster/replication']);
        const {rows} = traceWith(data);
        assert.equal(rows.get('service:0').value, 'Not verified');
        assert.equal(rows.get('service:1').value, 'Not verified');
    }
    const data = services();
    Object.assign(data['/cluster/ha/status/current'][2], {crm_state: 'fence', node: 'private-peer'});
    const {rows} = traceWith(data);
    assert.equal(rows.get('service:0').level, 'warning');
    assert.match(rows.get('service:0').content, /different node/);
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /private/);
    assert.equal(traceWith(traceAnswers()).rows.get('service:1').value, 'No visible entry');
});

test('a core version without service observations still renders its partial disk trace', () => {
    const rows = fixture().panel.dependencyRows({guest: guest(229), inspected: 0, snapshots: 0, pending: 0,
        rows: [{section: 'Current', slot: 'scsi0', storage: 'pool', backend: 'lvm', verified: true}]});
    assert.equal(rows.length, 2);
    assert.equal(rows[0].state, 'Partial');
    assert.equal(rows[1].value, 'pool');
});

function accessPaths(type = 'nvme', changes = {}) {
    const access = {kind: type, optimized: 1, nonoptimized: 1, changing: 0,
        unknown: 0, standby: 0, unavailable: 0, ...changes};
    const config = {type: type === 'dm' ? 'iscsi' : sanStore.type};
    const first = pathReport('1', config)[0], other = pathReport('1', config)[0];
    other.portal = 'private-second';
    delete other.layout;
    first.layout[0].address = type === 'dm' ? 0 : 7;
    first.layout[0].access = access;
    return [first, other];
}

function multipath(report, change = false) {
    const {panel, rows, requests} = fixture('node1');
    const stores = [{...sanStore, type: report[0].type}, {storage: 'local', digest: revision, type: 'dir'}];
    panel.compareNodes(false, true);
    respond(requests[0], stores);
    respond(requests[1], peers);
    assert.equal(requests.length, 3);
    assert.equal(requests[2].url, '/nodes/node1/toolkit/storage-paths?compare=1');
    respond(requests[2], report);
    respond(requests[3], change ? stores.slice(1) : stores);
    respond(requests[4], peers);
    assert.equal(requests.length, 5);
    assert.ok(requests.every(r => r.method === 'GET'));
    return rows;
}

test('multipath separates controller or session counts from per-volume ANA and DM access states', () => {
    for (const type of ['nvme', 'dm']) {
        const rows = multipath(accessPaths(type));
        assert.equal(rows.get('paths:1').section, type === 'dm' ? 'DM / ALUA' : 'NVMe / ANA');
        assert.match(rows.get('paths:1').value, type === 'dm' ? /Observed paths/ : /Configured paths/);
        assert.equal(rows.get('paths:2').section, type === 'dm' ? 'LUN 0' : 'NSID 7');
        assert.match(rows.get('paths:2').value, /2 \/ 2/);
        assert.match(rows.get('paths:2').content, /Optimized: 1 · Non-optimized: 1/);
        assert.doesNotMatch(JSON.stringify([...rows.values()]), /private|1111111|aaaaaaa|node2/);
    }
});

test('two live connections with no accessible path warn in the advisor and fail the volume check', () => {
    const report = accessPaths('nvme', {optimized: 0, nonoptimized: 0, unavailable: 2});
    const view = multipath(report);
    assert.equal(view.get('paths:2').level, 'error');
    const {requests, rows, finish} = compare([sanStore], peers, true);
    respond(requests[2], report);
    respond(requests[3], accessPaths());
    finish();
    assert.equal(rows.get('advice:san1:node1').level, 'error');
    assert.match(rows.get('advice:san1:node1').content, /multipath/);
    assert.doesNotMatch(rows.get('advice:san1:node1').content, /Volume mismatch/);
});

test('older workers, impossible counts and stale scope cannot supply multipath evidence', () => {
    for (const changes of [{optimized: 2}, {unknown: -1}, {kind: 'dm'}, {optimized: '1'}, {standby: 1}]) {
        const rows = multipath(accessPaths('nvme', changes));
        assert.equal(rows.get('paths:2').value, 'Not verified');
    }
    const report = accessPaths();
    delete report[0].layout[0].access;
    assert.equal(multipath(report).get('paths:2').level, 'warning');
    report[1].state = 'waiting';
    assert.match(multipath(report).get('paths:1').value, /Waiting: 1/);
    assert.match(multipath(report, true).get('compare').value, /Stale/);
    report[0].config_digest = 'c'.repeat(40);
    assert.equal(multipath(report).size, 2);
});

test('the browser multipath fixture shows partial ANA access and no raw portal', () => {
    const {answer} = require('../tools/ui_layout/answers');
    const {panel, requests, rows} = fixture('pve1');
    panel.compareNodes(false, true);
    for (const req of requests) {
        const url = new URL(req.url, 'https://example.invalid');
        respond(req, answer('GET', url.pathname, url.searchParams));
    }
    assert.equal(rows.get('paths:2').section, 'NSID 7');
    assert.equal(rows.get('paths:2').level, 'warning');
    assert.doesNotMatch(JSON.stringify([...rows.values()]), /192\.0|198\.51|cccccccc/);
});

test('multipath shows only bounded timer samples and allowlisted NVMe policy', () => {
    const report = accessPaths();
    report[0].timeouts = ['60', '120'].map(ctrl_loss_tmo =>
        ({ctrl_loss_tmo, fast_io_fail_tmo: 'off', reconnect_delay: '10'}));
    report[0].layout[0].iopolicy = 'round-robin';
    const rows = multipath(report);
    assert.match(rows.get('paths:2').content, /I\/O policy: round-robin/);
    assert.equal(rows.get('paths:3').value, '60 s / 120 s');
    assert.equal(rows.get('paths:3').level, 'warning');
    assert.match(rows.get('paths:3').content, /Timeouts differ/);
    assert.equal(rows.get('paths:4').value, 'Off');
    assert.equal(rows.get('paths:5').value, '10 s');
    report[0].layout[0].iopolicy = 'private-policy';
    report[0].timeouts[0].ctrl_loss_tmo = 'private-number';
    report[0].timeouts[1].ctrl_loss_tmo = '2147483648';
    const bad = multipath(report);
    assert.doesNotMatch(JSON.stringify([...bad.values()]), /private|2147483648/);
    assert.equal(bad.get('paths:3').value, 'Not verified');
    report[0].timeouts.pop();
    assert.equal(multipath(report).get('paths:4').value, 'Not verified');
    const dm = accessPaths('dm');
    dm[0].timeouts = [{recovery_tmo: '0'}, {recovery_tmo: '0'}];
    assert.equal(multipath(dm).get('paths:3').value, '0 s');
    assert.equal(multipath(accessPaths('dm')).get('paths:3').value, 'Not verified');
});

test('DM policy and SCSI timers use LUN members independently of session count and ALUA state', () => {
    const report = accessPaths('dm');
    const lun = report[0].layout[0];
    lun.dm_policy = {expected: 4, retry: 'queue'};
    lun.command_seconds = [60, 30];
    const entry = () => multipath(report).get('paths:2');
    assert.match(entry().content, /DM members \/ expected: 2 \/ 4.*no_path_retry: queue.*Missing: 2/);
    assert.match(entry().content, /Timeouts differ.*SCSI command timeout: 30–60 s \(2 \/ 2\)/);
    assert.equal(entry().level, 'warning');
    lun.command_seconds = [0, 0];
    lun.dm_policy = {expected: 2, retry: '0'};
    assert.match(entry().content, /no_path_retry: 0.*timeout: 0 s/);
    assert.equal(entry().level, 'neutral');
    lun.dm_policy = {expected: 'private-wwid', retry: 'private-alias'};
    lun.command_seconds = [0, 0, 90];
    assert.doesNotMatch(entry().content, /private|90 s/);
    assert.match(entry().content, /no_path_retry: Not verified.*timeout: Not verified/);
    Object.assign(lun.access, {unavailable: 2, optimized: 0, nonoptimized: 0});
    lun.dm_policy = {expected: 4, retry: 'fail'};
    assert.equal(entry().level, 'error');
});
