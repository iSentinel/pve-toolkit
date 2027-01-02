/* Execute the observation workspace in an isolated ExtJS mock. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const i18n = require('./i18n_runtime');
const share = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share');
const core = require('./core_ui_source');
const attention = fs.readFileSync(path.join(share, 'pve-toolkit/ui/suite-attention.js'), 'utf8');
const generated = fs.readFileSync(path.join(share, 'pve-manager/js/pve-toolkit.js'), 'utf8');
function fixture(document) {
    const classes = {};
    const window = {setTimeout() {}, clearTimeout() {}};
    const deferred = [];
    const Ext = {define: (name, definition) => { classes[name] = definition; },
        Array: {each: (rows, callback) => rows.forEach(callback)},
        defer: callback => deferred.push(callback),
        String: {htmlEncode: value => value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')}};
    const context = {window, document, Ext, gettext: value => value};
    vm.runInNewContext(i18n + core, context);
    return {S: window.PVEToolkit, classes, deferred, window, Ext, context};
}
function snapshot(overrides = {}) {
    const known = value => ({value, seen: 1, total: 2});
    return {state: 'Partial', nodes: [{node: 'a', status: 'online'}, {node: 'b', status: 'offline'}], inventory: {a: {api: true}},
        observedNodes: 1, known: {cpu: known(25), ram: known(40), storage: known(50)}, ...overrides};
}
const noProblems = {all: 0, critical: 0, warning: 0, info: 0, hidden: 0};
test('the head shows partial values together with their coverage', () => {
    const {S} = fixture();
    const html = S.workspaceSummary(snapshot(), {...noProblems, critical: 1, warning: 2, hidden: 3});
    assert.match(html, /<strong>Some data is missing<\/strong><small>Critical: 1 · Warnings: 2 · Hidden: 3</);
    assert.match(html, /Nodes observed<\/span><strong>1 \/ 2<\/strong><small>No data: b</);
    assert.match(html, /CPU<\/span><strong>25%.*?<small>Nodes: 1 \/ 2</);
    assert.match(html, /Storages: 1 \/ 2/);
    assert.doesNotMatch(html, /Suite/i);
    const full = {value: 25, seen: 2, total: 2};
    assert.doesNotMatch(S.workspaceSummary(snapshot({known: {cpu: full, ram: full, storage: full}}), noProblems), /2 \/ 2/);
});
test('missing invalid or out of range metrics remain unknown', () => {
    const {S} = fixture();
    const html = S.workspaceSummary(snapshot({known: {cpu: {value: null}, ram: {value: -1}, storage: {value: 101}}}), noProblems);
    assert.equal((html.match(/<strong>Unknown<\/strong>/g) || []).length, 3);
    assert.doesNotMatch(html, /%/);
});
test('zero is a valid value, an unknown state and names are encoded', () => {
    const {S} = fixture();
    const html = S.workspaceSummary(snapshot({state: '<script>', nodes: ['<img>', 'b', 'c', 'd'].map(node => ({node, status: 'offline'})),
        known: {cpu: {value: 0, seen: 1, total: 1}}}), noProblems);
    assert.match(html, /The state is not known/);
    assert.match(html, /No data: &lt;img&gt;, b, c \+1/);
    assert.match(html, /CPU<\/span><strong>0%/);
    assert.doesNotMatch(html, /<img>|<script>/);
});

// The list of problems with a browser setting that starts empty.
function problemPage() {
    const page = fixture(), saved = {};
    page.context.Proxmox = {UserName: 'user@pve'};
    page.Ext.state = {Manager: {get: key => saved[key], set: (key, value) => { saved[key] = value; }}};
    page.Ext.Date = {format: () => 'date'};
    const {S} = page;
    const alerts = [S.alert('warning', 'Storage', 'nfs', 'Storage utilization is high', '86%', {node: 'a'}),
        S.alert('critical', 'Proxmox', 'b', 'Node is offline', 'offline', {node: 'b'}),
        S.alert('info', 'PVE Toolkit', 'core', 'Notice', '', {})];
    return {...page, saved, alerts, rows: () => S.problemRows(alerts)};
}
test('the node with the most serious problem comes first', () => {
    const {S, rows} = problemPage();
    const order = rows().map(row => ({get: key => row[key]})).sort(S.compareProblemNodes).map(row => row.get('node'));
    assert.deepEqual(order, ['b', 'a', 'All nodes']);
});
test('a hidden warning leaves the list and is still counted', () => {
    const {S, rows, saved} = problemPage();
    S.hideProblem(rows()[0].id, 'disk is ordered', 7);
    assert.deepEqual(Object.keys(saved), ['pvetk-hidden-problems-user@pve']);
    assert.deepEqual({...S.problemCounts(rows())}, {all: 2, critical: 1, warning: 0, info: 1, hidden: 1});
    assert.match(rows()[0].message, /86% — Hidden until date: disk is ordered/);
    const shown = (show, search = '') => rows().filter(row => S.problemMatches(row, show, search)).map(row => row.node);
    assert.deepEqual([shown('all'), shown('critical'), shown('warning'), shown('hidden')], [['b', 'All nodes'], ['b'], [], ['a']]);
    assert.deepEqual(shown('all', ' OFFLINE '), ['b']);
    S.unhideProblem(rows()[0].id);
    assert.equal(S.problemCounts(rows()).hidden, 0);
});
test('a critical problem is never hidden', () => {
    const {S, rows, alerts} = problemPage();
    rows().forEach(row => S.hideProblem(row.id, 'known', 30));
    assert.deepEqual(rows().map(row => !!row.hidden), [true, false, true]);
    alerts[0].severity = 'critical';
    assert.equal(rows()[0].hidden, null);
});
test('an expired, too long or damaged entry hides nothing', () => {
    const {S, rows, saved} = problemPage();
    const key = 'pvetk-hidden-problems-user@pve', id = rows()[0].id, day = 86400000;
    for (const entry of [{reason: 'x', until: Date.now() - 1}, {reason: 'x', until: Date.now() + 40 * day}, {until: Date.now() + day}, null]) {
        saved[key] = JSON.stringify({[id]: entry});
        assert.equal(rows()[0].hidden, null);
    }
    for (const text of ['{', 'null', '5']) { saved[key] = text; assert.equal(S.problemCounts(rows()).hidden, 0); }
});
test('an empty list does not look healthy because of a filter', () => {
    const {S} = fixture();
    const text = (counts, show, search, complete) => S.problemEmptyText({...noProblems, ...counts}, show, search, complete);
    assert.equal(text({}, 'all', '', true), 'No problems found');
    assert.equal(text({}, 'all', '', false), 'No problems found, but some data is missing');
    assert.equal(text({all: 2}, 'critical', '', true), 'No problem matches the filter');
    assert.equal(text({hidden: 1}, 'all', '', true), 'All problems that were found are hidden');
    assert.equal(text({hidden: 1}, 'hidden', 'x', true), 'No problem matches the filter');
    assert.equal(text({all: 2}, 'hidden', '', true), 'No problem is hidden');
});
test('generated Core asset contains exact tested workspace source', () => {
    assert.ok(generated.includes(core + attention));
    const {S, classes} = fixture();
    assert.equal(S.modules.initiator.title, 'Storage inventory');
    assert.equal(typeof classes['PVEToolkit.Overview'].renderPage, 'function');
    assert.match(core, /grid\('overviewModules', 'Capabilities'/);
    assert.match(core, /grid\('overviewAlerts', 'Requires attention'/);
});

test('the source code opens in a new tab without telling the node address', () => {
    const {S, window} = fixture();
    const calls = [];
    window.open = (...values) => calls.push(values);
    S.openSource();
    assert.deepEqual(calls, [[S.sourceUrl, '_blank', 'noopener,noreferrer']]);
    assert.equal(S.sourceButton().handler, S.openSource);
    assert.match(core, /S\.sourceButton\(\)\]\};/);
});

test('shared node census retains unknown separately from offline', () => {
    const {S} = fixture();
    const observed = S.setClusterNodeStates([
        {node:'node1',type:'node',status:'online'},
        {node:'node2',type:'node',status:'offline',online:0},
        {node:'node3',type:'node',status:'unknown'},
        {node:'node4',type:'node',status:'unexpected'}], true);
    assert.equal(observed.node1.online,true);
    assert.equal(observed.node2.status,'offline');
    for (const node of ['node3','node4']) {
        assert.equal(observed[node].status,'unknown');
        assert.equal(observed[node].online,false);
    }
    assert.equal(S.clusterNodeRows.length,4);
    assert.equal(S.nodeOnline('missing'),false);
});

test('shared census rejects malformed, duplicate, conflicting and oversized rows', () => {
    const {S} = fixture(), row = {node:'node1',status:'online',type:'node'};
    for (const bad of [null,[],[row,null],[row,row],[{...row,node:'../node'}],
        [{...row,online:0}],[{...row,online:'1'}],[{...row,status:'unknown',online:false}],
        [{...row,type:'qemu'}],Array.from({length:257},(_,i)=>({...row,node:'n'+i}))]) {
        assert.ok(S.setClusterNodeStates([row],true));
        assert.equal(S.setClusterNodeStates(bad,true),null);
        assert.equal(S.clusterNodeRows.length,0);
        assert.equal(S.clusterNodeStatesAt,0);
        assert.equal(S.nodeOnline('node1'),false);
    }
});

test('mixed resource snapshots keep node rows but dedicated census refuses foreign types', () => {
    const {S} = fixture();
    const nodes = [{node:'node1',type:'node',status:'online'},
        {node:'node1',type:'qemu',vmid:100}];
    assert.ok(S.setClusterNodeStates(nodes,false));
    assert.equal(S.clusterNodeRows.length,1);
    assert.equal(S.setClusterNodeStates(nodes,true),null);
});

test('invalid native census fails all waiters and removes old positive states', () => {
    const {S} = fixture(), row={node:'node1',type:'node',status:'online'};
    S.setClusterNodeStates([row],true);
    let request, failed=0, success=0;
    S.clusterApi=(path,ok,fail)=>{request={path,ok,fail};};
    S.loadClusterNodeStates(()=>success++,()=>failed++,true);
    S.loadClusterNodeStates(()=>success++,()=>failed++,true);
    assert.equal(request.path,'/cluster/resources?type=node');
    request.ok([row,row]);
    assert.equal(success,0);
    assert.equal(failed,2);
    assert.equal(S.clusterNodeStatesAt,0);
    assert.equal(S.nodeOnline('node1'),false);
    S.setClusterNodeStates([row],true);
    S.loadClusterNodeStates(()=>success++,()=>failed++,true);
    request.fail({error:'unavailable'});
    assert.equal(failed,3);
    assert.equal(S.clusterNodeRows.length,0);
});

test('deferred cached result cannot become valid after census invalidation', () => {
    const {S,deferred} = fixture();
    S.setClusterNodeStates([{node:'node1',status:'online'}],true);
    let succeeded=0, failed=0;
    S.loadClusterNodeStates(()=>succeeded++,()=>failed++,false);
    S.rejectClusterNodeStates();
    deferred[0]();
    assert.equal(succeeded,0);
    assert.equal(failed,1);
});

test('coalesced waiters receive the same validated state and rows', () => {
    const {S} = fixture();
    let request, second;
    S.clusterApi=(path,ok)=>{request=ok;};
    S.loadClusterNodeStates(()=>S.setClusterNodeStates([{node:'newer',status:'online'}],true),
        ()=>assert.fail('unexpected failure'),true);
    S.loadClusterNodeStates((states,rows)=>{second={states,rows};},
        ()=>assert.fail('unexpected failure'),true);
    request([{node:'node1',status:'online'}]);
    assert.equal(second.states.node1.status,'online');
    assert.equal(second.rows[0].node,'node1');
    assert.equal(S.clusterNodeRows[0].node,'newer');
});

const uiIntegrity = 'sha256-' + 'A'.repeat(43) + '=';

const readyUPS = {package: 'pve-toolkit-ups', ui_integrity: uiIntegrity, ready: true, installed: true, version: '0.1.0'};

test('the status of a refused request is found in every form', () => {
    const {S} = fixture();
    for (const [response, status] of [
        [{status: 403}, 403],
        [{response: {status: 595}}, 595],
        // PVE answers with HTTP 200 and puts the real status into the body.
        [{status: 200, result: {success: 0, status: 403}}, 403],
        [{status: 200, result: {success: false, status: 501}}, 501],
        [{status: 200, result: {success: false}}, 0],
        [{status: 200, result: {success: 1, status: 7}}, 200],
        [{status: 'x'}, 0], [undefined, 0],
    ]) {assert.equal(S.apiStatus(response), status);}
});

test('the UPS tab requires a ready optional package', () => {
    const {S} = fixture();
    assert.equal(S.upsReady(readyUPS), true);
    assert.equal(S.upsReady(undefined), false);
    for (const change of [{ready: false}, {installed: false}, {version: ''}, {package: 'other'},
        {ui_integrity: undefined}, {ui_integrity: 'sha256-bad'}]) {
        assert.equal(S.upsReady({...readyUPS, ...change}), false);
    }
});

// A UPS card as ExtJS would create it, with a list of what it shows.
function upsCard({S, classes}, inventory) {
    S.loadInventory = (node, ok, fail) => { inventory ? ok(inventory) : fail(); };
    const card = {nodename: 'a', shown: [], add(item) {this.shown.push(item);},
        removeAll() {this.shown = [];}};
    return Object.assign(Object.create(classes['PVEToolkit.UPSCard']), card);
}

test('a closed UPS tab ignores a script that finishes later', () => {
    const page = fixture();
    let finish;
    page.S.loadScriptOnce = (id, url, done) => {finish = done;};
    page.window.PVEToolkitUPS = {integrity: uiIntegrity, create() {assert.fail('built a closed tab');}};
    const card = upsCard(page, {ups: readyUPS});
    card.loadView();
    card.destroyed = true;
    finish();
    assert.deepEqual(card.shown, []);
});

test('a loaded UPS script cannot serve a different build with the same version', () => {
    const existing = {integrity: uiIntegrity, getAttribute: () => '1'};
    const page = fixture({getElementById: () => existing});
    page.Ext.Component = {layoutSuspendCount: 0};
    page.window.PVEToolkitUPS = {integrity: uiIntegrity, create: node => ({view: node})};
    const same = upsCard(page, {ups: readyUPS});
    same.loadView();
    assert.deepEqual(same.shown, [{view: 'a'}]);
    const other = upsCard(page, {ups: {...readyUPS, ui_integrity: uiIntegrity.replace('A', 'B')}});
    other.loadView();
    assert.match(other.shown[0].html, /Cannot load the matching UPS interface/);
});

test('a stale global or an unsupported browser cannot open the UPS tab', () => {
    const page = fixture({getElementById: () => null, createElement: () => ({})});
    page.window.PVEToolkitUPS = {create() {assert.fail('used stale global');}};
    const card = upsCard(page, {ups: readyUPS});
    card.loadView();
    assert.match(card.shown[0].html, /Cannot load the matching UPS interface/);
    page.S.loadScriptOnce = (id, url, done, fail, integrity) => {
        assert.equal(integrity, uiIntegrity);
        assert.ok(url.includes(encodeURIComponent(integrity)));
        done();
    };
    card.loadView();
    assert.match(card.shown[0].html, /Cannot load the matching UPS interface/);
});

test('the UPS tab says why it is empty', () => {
    const page = fixture();
    const removed = upsCard(page, {});
    removed.loadView();
    assert.match(removed.shown[0].html, /UPS package is not ready/);
    const silent = upsCard(page, null);
    silent.loadView();
    assert.match(silent.shown[0].html, /Suite API unavailable/);
});

test('a UPS page that does not fit names the node and the web node', () => {
    const page = fixture({getElementById: () => null, createElement: () => ({})});
    page.context.Proxmox = {NodeName: 'web'};
    const other = upsCard(page, {ups: readyUPS});
    other.loadView();
    assert.match(other.shown[0].html, /UPS page of node a could not be verified against the one that web node web serves\. Check the connection/);
    const missing = upsCard(page, {});
    missing.loadView();
    assert.match(missing.shown[0].html, /not ready on node a\. Install pve-toolkit-ups there/);
    // The web node itself keeps the general text.
    const same = upsCard(page, {ups: readyUPS});
    same.nodename = 'web';
    same.loadView();
    assert.match(same.shown[0].html, /Cannot load the matching UPS interface/);
});

test('a node without the package keeps the UPS entry if the web node has it', () => {
    for (const [web, count] of [[{ups: readyUPS}, 1], [{}, 0]]) {
        const page = fixture();
        page.context.Proxmox = {NodeName: 'web'};
        page.S.loadInventory = (node, ok) => { ok(node === 'web' ? web : {}); };
        assert.equal(nodeMenu(page).late.length, count);
    }
});

// Build the menu of one node page the way PVE does.
function nodeMenu(page) {
    const {S, Ext, window} = page;
    const late = [];
    function Config() {}
    Config.prototype.initComponent = () => 'native';
    window.PVE = {panel: {Config}};
    page.context.PVE = window.PVE;
    Ext.state = {Manager: {get: () => ({nodes: {'Sys.Audit': 1}})}};
    Ext.isArray = Array.isArray;
    S.installMenu();
    const panel = Object.assign(new Config(), {hstateid: 'nodetab', items: [],
        pveSelNode: {data: {node: 'a'}}, insertNodes: items => late.push(...items)});
    assert.equal(panel.initComponent(), 'native');
    return {ids: panel.items.map(item => item.itemId), late};
}

test('the node menu gets the UPS entry only when the package is ready', () => {
    for (const [inventory, count] of [[{ups: readyUPS}, 1], [{}, 0],
        [{ups: {...readyUPS, ready: false}}, 0], [null, 0]]) {
        const page = fixture();
        page.S.loadInventory = (node, ok, fail) => {
            if (inventory) {ok(inventory);} else if (fail) {fail();}
        };
        const {ids, late} = nodeMenu(page);
        assert.ok(ids.includes('pve-toolkit-support'));
        assert.ok(!ids.includes('pve-toolkit-ups'));
        assert.equal(late.length, count);
        if (count) {
            assert.equal(late[0].xtype, 'pveToolkitUPSCard');
            assert.deepEqual([...late[0].groups], ['pve-toolkit-root']);
        }
    }
});

test('a known UPS node has the entry from the start and only once', () => {
    const page = fixture();
    page.S.moduleInventory.a = {ups: readyUPS};
    let asked = 0;
    page.S.loadInventory = (node, ok) => {asked++; ok({ups: readyUPS});};
    const {ids, late} = nodeMenu(page);
    assert.equal(ids.filter(id => id === 'pve-toolkit-ups').length, 1);
    assert.equal(late.length, 0);
    // The answer is renewed, so a removed package loses its entry when
    // the node is opened the next time.
    assert.equal(asked, 1);
});

// Build the menu of the Datacenter page, served by node "web".
function datacenterMenu(page) {
    const late = [];
    function Config() {}
    Config.prototype.initComponent = () => 'native';
    page.window.PVE = page.context.PVE = {panel: {Config}};
    page.context.Proxmox = {NodeName: 'web'};
    page.Ext.state = {Manager: {get: () => ({dc: {'Sys.Audit': 1}})}};
    page.Ext.isArray = Array.isArray;
    page.Ext.Array.some = (rows, check) => rows.some(check);
    page.S.installMenu();
    const panel = Object.assign(new Config(), {hstateid: 'dctab', items: [], insertNodes: items => late.push(...items)});
    panel.initComponent();
    return {items: panel.items, late};
}

test('the Datacenter menu gets the UPS page if the web node has the package', () => {
    for (const [inventory, count] of [[{ups: readyUPS}, 1], [{}, 0], [null, 0]]) {
        const page = fixture(), asked = [];
        page.S.loadInventory = (node, ok) => {asked.push(node); if (inventory) {ok(inventory);}};
        const {items, late} = datacenterMenu(page);
        assert.deepEqual(items.map(item => item.itemId), ['pve-toolkit-root', 'pve-toolkit-performance']);
        assert.deepEqual(asked, ['web']);
        assert.equal(late.length, count);
        if (count) {assert.deepEqual([late[0].itemId, late[0].nodename, late[0].clusterScope], ['pve-toolkit-ups', 'web', true]);}
    }
    // A known package gives the entry at once, so PVE can reopen the page.
    const page = fixture();
    page.S.moduleInventory.web = {ups: readyUPS};
    page.S.loadInventory = (node, ok) => ok({ups: readyUPS});
    const {items, late} = datacenterMenu(page);
    assert.equal(items.at(-1).clusterScope, true);
    assert.equal(late.length, 0);
});

test('the Datacenter card opens the view of all nodes', () => {
    const page = fixture();
    page.Ext.Component = {layoutSuspendCount: 0};
    page.S.loadScriptOnce = (id, url, done) => done();
    page.window.PVEToolkitUPS = {integrity: uiIntegrity, create() {assert.fail('opened a node view');},
        createCluster: suite => ({cluster: suite === page.S})};
    const card = upsCard(page, {ups: readyUPS});
    card.clusterScope = true;
    card.loadView();
    assert.deepEqual(card.shown, [{cluster: true}]);
});

test('a module view that fails to build shows an error and resumes layouts', () => {
    const {S, Ext} = fixture();
    const added = [];
    Ext.Component = {layoutSuspendCount: 1};
    Ext.resumeLayouts = () => { Ext.Component.layoutSuspendCount -= 1; };
    // Like ExtJS add(): suspend layouts, then build the view.
    const card = {add: config => { added.push(config); }};
    S.addModuleView(card, () => {
        Ext.Component.layoutSuspendCount += 2;
        throw new Error('broken view');
    }, 'Storage <inventory>');
    assert.equal(Ext.Component.layoutSuspendCount, 1);
    assert.equal(added.length, 1);
    assert.match(added[0].html, /Unable to open Storage &lt;inventory&gt;: broken view/);
});
test('a module view that builds is added once and layouts stay untouched', () => {
    const {S, Ext} = fixture();
    const added = [];
    Ext.Component = {layoutSuspendCount: 0};
    Ext.resumeLayouts = () => { throw new Error('unexpected resume'); };
    S.addModuleView({add: config => added.push(config)}, () => ({xtype: 'panel'}), 'SR-IOV');
    assert.deepEqual(added, [{xtype: 'panel'}]);
});

// Ext helpers that the snapshot and the overview need on top of fixture().
function overviewFixture() {
    const page = fixture();
    const {Ext, S, classes} = page;
    Object.assign(Ext.Array, {map: (rows, fn) => rows.map(fn), filter: (rows, fn) => rows.filter(fn)});
    Ext.Object = {each: (object, fn) => Object.keys(object).forEach(key => fn(key, object[key])),
        getKeys: Object.keys};
    S.order = ['sriov'];
    S.modules = {sriov: {id: 'sriov', title: 'SR-IOV'}};
    page.Overview = classes['PVEToolkit.Overview'];
    return page;
}
const onlineNode = {type: 'node', node: 'a', status: 'online', cpu: 0.1, maxcpu: 4, mem: 1, maxmem: 10};
const readyInventory = {node: 'a', api: true, core: '0.1.0',
    modules: {sriov: {id: 'sriov', ready: true, installed: true, version: '1'}}};
const localStorage = {type: 'storage', id: 'storage/a/local', storage: 'local', node: 'a',
    status: 'available', disk: 1, maxdisk: 10};

test('a healthy cluster has no problems', () => {
    const {S} = overviewFixture();
    const snapshot = S.buildSnapshot([onlineNode, localStorage], [readyInventory]);
    assert.equal(snapshot.alerts.length, 0);
    assert.equal(snapshot.state, 'Healthy');
    assert.equal(snapshot.complete, true);
});

test('known values stay visible when one node is offline', () => {
    const {S} = overviewFixture();
    const nfs = {type: 'storage', id: 'storage/a/nfs', storage: 'nfs', node: 'a', status: 'unknown'};
    const {cpu, known} = S.buildSnapshot([onlineNode, {type: 'node', node: 'b', status: 'offline'}, localStorage, nfs], [readyInventory]);
    assert.equal(cpu, null);
    assert.deepEqual(JSON.parse(JSON.stringify(known)), {cpu: {value: 10, seen: 1, total: 2}, ram: {value: 10, seen: 1, total: 2},
        storage: {value: 10, seen: 1, total: 2}});
});

test('data without any visible storage is not complete', () => {
    const {S} = overviewFixture();
    assert.equal(S.buildSnapshot([onlineNode], [readyInventory]).complete, false);
});

test('different builds of one Core version are a notice, not an incompatibility', () => {
    const {S} = overviewFixture();
    const message = 'The nodes have different builds of PVE Toolkit Core';
    const cluster = (...builds) => S.buildSnapshot([localStorage, ...builds.map((_, i) => ({...onlineNode, node: 'abc'[i]}))],
        builds.map((build, i) => ({...readyInventory, node: 'abc'[i], ...build})));
    const mixed = cluster({core_observed: '0.1.0-6'}, {core_observed: '0.1.0-5'}, {core_observed: '0.1.0-6'});
    assert.deepEqual(JSON.parse(JSON.stringify(mixed.alerts.map(row => [row.severity, row.message, row.value]))),
        [['info', message, '0.1.0-5: b; 0.1.0-6: a, c']]);
    assert.equal(mixed.state, 'Healthy'); assert.equal(mixed.alerts[0].open.overview, 'overviewNodes');
    // The same build everywhere, and a node that does not report its build.
    assert.equal(cluster({core_observed: '0.1.0-6'}, {core_observed: '0.1.0-6'}).alerts.length, 0);
    assert.equal(cluster({core_observed: '0.1.0-6'}, {}).alerts.length, 0);
    // An unfinished installation is a problem of its own and also counts.
    const half = {core: '', core_observed: '0.1.0-6', core_status: 'half-configured'};
    assert.deepEqual(Array.from(cluster(half, {core_observed: '0.1.0-5'}).alerts, row => row.message),
        ['Core package configuration has not been verified', message]);
    assert.deepEqual([half, {core: '0.1.0', core_observed: '0.1.0-5'}, {core: '0.1.0'}, {core: ''}, undefined].map(S.coreBuild),
        ['0.1.0-6 (half-configured)', '0.1.0-5', '0.1.0', '', '']);
});

test('every problem names the node, the next step and the page to open', () => {
    const {S} = overviewFixture();
    const shared = {type: 'storage', storage: 'nfs', shared: 1, status: 'available', disk: 1, maxdisk: 10};
    const {alerts} = S.buildSnapshot([
        {...onlineNode, cpu: 0.95, mem: 9},
        {type: 'node', node: 'b', status: 'offline'},
        {type: 'node', node: 'c', status: 'unknown'},
        {...onlineNode, node: 'd'}, {...onlineNode, node: 'e'},
        {...localStorage, disk: 9}, {...localStorage, id: 'storage/d/local', node: 'd', status: 'unknown'},
        {...shared, id: 'storage/a/nfs', node: 'a'}, {...shared, id: 'storage/d/nfs', node: 'd', status: 'unknown'},
    ], [
        {...readyInventory, modules: {sriov: {state: 'error', ready: false, version: '1'}}},
        {node: 'b', api: false, error: 'Node is offline'},
        {...readyInventory, node: 'd', core: '0.0.9',
            modules: {sriov: {...readyInventory.modules.sriov, version: '2'}}},
        {node: 'e', api: false},
    ]);
    const found = alerts.map(row => [row.node || '*', row.message, row.open.select || row.open.overview]);
    const expected = [
        ['a', 'Node CPU utilization is high', 'node/a'], ['a', 'Readiness has not been verified', 'node/a'],
        ['b', 'Node is offline', 'node/b'], ['a', 'Node memory utilization is high', 'node/a'],
        ['c', 'Node status is unknown', 'node/c'], ['d', 'Core version differs from this UI', 'node/d'],
        ['e', 'Suite API unavailable', 'node/e'],
        ['d', 'Shared storage observations are unavailable or inconsistent; inspect per-node visibility', 'overviewStorage'],
        ['a', 'Storage utilization is high', 'storage/a/local'],
        ['d', 'Storage is not available on the node', 'storage/d/local'],
        ['*', 'Mixed module versions detected', 'overviewModules']];
    assert.deepEqual(JSON.parse(JSON.stringify(found)), expected);
    assert.ok(alerts.every(row => typeof row.advice === 'string' && row.advice.length > 10));
    // Critical problems come first.
    assert.equal(alerts.findLastIndex(row => row.severity === 'critical'), 2);
});

test('different reports about a shared storage give the same warning in any order', () => {
    const {S} = overviewFixture();
    const nodes = ['a', 'b', 'c'].map(node => ({...onlineNode, node}));
    const inventories = nodes.map(({node}) => ({...readyInventory, node}));
    const report = (node, disk, more) => ({type: 'storage', id: 'storage/' + node + '/nfs', storage: 'nfs', shared: 1,
        node, status: 'available', disk: disk * 1e9, maxdisk: 100e9, ...more});
    const look = rows => {
        const {alerts, usedDisk, maxDisk, storage} = S.buildSnapshot([...nodes, {...localStorage}, ...rows], inventories);
        return JSON.parse(JSON.stringify([alerts.filter(row => row.source === 'Storage')
            .map(row => [row.severity, row.node, row.value]), usedDisk, maxDisk, storage]));
    };
    const local = [localStorage.disk, localStorage.maxdisk];
    const uneven = ['warning', 'a, b', 'Inconsistent'];
    for (const [used, high] of [[98, [['critical', 'b', '98%']]], [95, [['critical', 'b', '95%']]],
        [85, [['warning', 'b', '85%']]], [84, []]]) {
        const rows = [report('a', 10), report('b', used)];
        for (const order of [rows, [...rows].reverse()]) {
            const [found, ...totals] = look(order);
            // Lines of the same severity may come in any order.
            found.sort((x, y) => x[2] < y[2] ? -1 : 1);
            assert.deepEqual([found, totals], [[...high, uneven], [...local, null]]);
        }
    }
    // One node without the storage does not hide what the other one reports.
    const gone = report('a', 0, {status: 'unknown', maxdisk: 0});
    for (const rows of [[gone, report('b', 98)], [report('b', 98), gone]]) {
        assert.deepEqual(look(rows)[0].map(row => row.slice(0, 2)), [['critical', 'b'], ['warning', 'a']]);
    }
    // Sizes that differ by less than 1 % are the same storage. The highest
    // use of one node counts, not the largest use of the largest size.
    for (const [used, severity] of [[94.5, 'critical'], [84.5, 'warning']]) {
        const rows = [report('a', used - 0.1), report('b', used, {maxdisk: 99.2e9})];
        for (const order of [rows, [...rows].reverse()]) {
            const [found, usedDisk, maxDisk] = look(order);
            assert.deepEqual([found.map(row => row[0]), usedDisk, maxDisk], [[severity], local[0] + used * 1e9, local[1] + 100e9]);
        }
    }
    // The same report from all nodes counts once.
    const same = look([report('a', 50), report('b', 50)]);
    assert.deepEqual(same.slice(0, 3), [[], local[0] + 50e9, local[1] + 100e9]);
});

test('an offline node is one problem, also with its storages', () => {
    const {S} = overviewFixture();
    const shared = {type: 'storage', storage: 'nfs', shared: 1, disk: 1, maxdisk: 10};
    const snapshot = S.buildSnapshot([onlineNode, {type: 'node', node: 'b', status: 'offline'},
        {...localStorage, id: 'storage/b/local', node: 'b', status: 'unknown'},
        {...shared, id: 'storage/a/nfs', node: 'a', status: 'available'},
        {...shared, id: 'storage/b/nfs', node: 'b', status: 'unknown'}],
    [readyInventory, {node: 'b', api: false, error: 'Node is offline'}]);
    assert.deepEqual(Array.from(snapshot.alerts, row => row.message), ['Node is offline']);
    // The totals still say that data is missing.
    assert.equal(snapshot.complete, false);
    assert.equal(snapshot.storage, null);
});

test('a node that the user may not read is missing data, not a problem', () => {
    const {S} = overviewFixture();
    const refused = S.failedInventory('b', {status: 200, result: {success: 0, status: 403, message: 'Permission check failed'}});
    assert.deepEqual([refused.forbidden, refused.error], [true, 'You have no permission to read this node']);
    const snapshot = S.buildSnapshot([onlineNode, {...onlineNode, node: 'b'}, localStorage], [readyInventory, refused]);
    assert.deepEqual([snapshot.alerts.length, snapshot.complete, snapshot.state], [0, false, 'Partial']);
    assert.equal(S.scopeSnapshot(snapshot, 'b').state, 'Unknown');
    // Any other failure stays a problem of the node, with its reason.
    const failed = S.failedInventory('b', {status: 500, statusText: 'no answer'});
    assert.deepEqual([failed.forbidden, failed.error], [false, 'no answer']);
    assert.equal(S.buildSnapshot([onlineNode, {...onlineNode, node: 'b'}, localStorage], [readyInventory, failed]).alerts.length, 1);
});

test('a critical problem decides the state also when data is missing', () => {
    const {S} = overviewFixture();
    const second = {...onlineNode, node: 'b'};
    const forbidden = S.failedInventory('b', {status: 403});
    const state = (nodes, inventories) => {
        const snapshot = S.buildSnapshot([...nodes, localStorage], inventories);
        assert.equal(snapshot.complete, false);
        return [snapshot.state, S.overviewKind(snapshot.state)];
    };
    const battery = {...readyInventory, problems: [S.alert('critical', 'Power Management', 'UPS rack', 'Battery low')]};
    assert.deepEqual(state([onlineNode, second], [battery, forbidden]), ['Degraded', 'critical']);
    assert.deepEqual(state([onlineNode, {...second, status: 'offline'}], [readyInventory]), ['Degraded', 'critical']);
    // The node "a" is offline and the user may not read the node "b".
    assert.deepEqual(state([{...onlineNode, status: 'offline'}, second], [forbidden]), ['Degraded', 'critical']);
    // A warning does not hide that data is missing.
    const warning = {...readyInventory, problems: [S.alert('warning', 'Time Sync', 'a', 'No time source can be used')]};
    assert.deepEqual(state([onlineNode, second], [warning, forbidden]), ['Partial', 'warning']);
    // Without any answer the state stays "Unavailable". It is red too, and
    // the critical problem stays in the list.
    assert.deepEqual(state([{...onlineNode, status: 'offline'}], []), ['Unavailable', 'critical']);
    const silent = S.buildSnapshot([{...onlineNode, status: 'offline'}, localStorage], []);
    assert.deepEqual([silent.severity, silent.coverage], ['critical', 'none']);
    assert.equal(S.severityCounts(silent.alerts).critical, 1);
});

test('a page is opened on the wanted tab the way PVE does it', () => {
    const {S, Ext} = overviewFixture();
    const calls = [];
    const workspace = {selectById: id => calls.push(['select', id])};
    Ext.ComponentQuery = {query: () => [workspace]};
    Ext.state = {Manager: {getProvider: () => ({
        set: (name, state, fire) => calls.push([name, state.value, fire])})}};
    S.openPage({select: 'node/a', tab: 'services'});
    S.openPage({select: 'storage/a/local'});
    assert.deepEqual(calls, [['nodetab', 'services', true], ['select', 'node/a'],
        ['select', 'storage/a/local']]);
});

// An overview without ExtJS: only its own state and what it asks for.
function overviewPage() {
    const page = overviewFixture();
    const clock = {now: 0};
    page.context.performance = {now: () => clock.now};
    page.context.document = {hidden: false};
    const log = [];
    const view = Object.assign(Object.create(page.Overview), {
        generation: 0, pending: false, sampleAt: null, finishedAt: null, visible: true,
        refreshButton: {setDisabled() {}}, tabs: {setLoading() {}},
        summaryHtml: 'summary', freshText: 'Fresh snapshot', summary: {update: html => log.push(html)},
        isVisible() {return this.visible;},
        clearPage(message) {this.sampleAt = null; log.push('cleared: ' + message);},
        renderPage() {this.sampleAt = clock.now; log.push('rendered');},
    });
    const requests = [];
    page.S.loadSnapshot = (ok, fail) => requests.push({ok, fail});
    return {...page, view, clock, log, requests};
}

test('the overview refreshes itself and keeps the page until the answer', () => {
    const {view, clock, log, requests, S} = overviewPage();
    view.reload();
    requests[0].ok({});
    assert.deepEqual(log, ['cleared: Loading', 'rendered']);
    clock.now = S.overviewRefreshMs - 1;
    view.tick();
    assert.equal(requests.length, 1);
    clock.now += 1;
    view.tick();
    view.tick();
    assert.equal(requests.length, 2);
    assert.ok(!log.slice(2).some(entry => entry.startsWith('cleared')));
    requests[1].ok({});
    assert.equal(log.at(-1), 'rendered');
});

test('a hidden overview asks nothing until it is shown again', () => {
    const {view, clock, requests, context, S} = overviewPage();
    view.reload();
    requests[0].ok({});
    clock.now = S.overviewRefreshMs * 10;
    context.document.hidden = true;
    view.tick();
    context.document.hidden = false;
    view.visible = false;
    view.tick();
    assert.equal(requests.length, 1);
    view.visible = true;
    view.tick();
    assert.equal(requests.length, 2);
    // A closed page ignores the late answer and asks nothing more.
    view.destroyed = true;
    requests[1].ok({});
    clock.now *= 2;
    view.tick();
    assert.equal(requests.length, 2);
});

test('a failed refresh removes old values and is tried again', () => {
    const {view, clock, log, requests, S} = overviewPage();
    view.reload();
    requests[0].ok({});
    clock.now = S.overviewRefreshMs;
    view.tick();
    requests[1].fail({htmlStatus: 'no quorum'});
    assert.equal(log.at(-1), 'cleared: Unavailable: no quorum');
    clock.now += S.overviewRefreshMs;
    view.tick();
    assert.equal(requests.length, 3);
});

test('values without an answer become stale and the text is written once', () => {
    const {view, clock, log, requests, S} = overviewPage();
    view.reload();
    requests[0].ok({});
    view.updateFreshness();
    view.updateFreshness();
    assert.equal(log.filter(entry => entry.includes('Fresh snapshot')).length, 1);
    clock.now = S.overviewStaleMs;
    view.tick();
    view.tick();
    assert.equal(log.filter(entry => entry.includes('Stale snapshot')).length, 1);
    assert.ok(S.overviewStaleMs > 2 * S.overviewRefreshMs);
});

test('requests that hang end by their time limit and the refresh goes on', () => {
    const {view, clock, log, context, window, Ext, S} = overviewPage();
    const requests = [];
    // The real loading code of Core, only the transport is replaced.
    vm.runInNewContext(core + attention, context);
    context.Proxmox = {Utils: {API2Request: request => requests.push(request)}};
    Ext.isArray = Array.isArray;
    Ext.defer = callback => callback();
    S.loadSnapshot = window.PVEToolkit.loadSnapshot;
    const timedOut = {status: 0, htmlStatus: 'communication failure (0)'};
    view.reload();
    requests[0].success({result: {data: [onlineNode, {...onlineNode, node: 'b'}]}});
    assert.equal(requests.length, 3);
    requests[1].failure(timedOut);
    assert.equal(view.pending, true);
    requests[2].failure(timedOut);
    // Then the paths to the SAN volumes are read, with a shorter limit.
    assert.deepEqual([requests.length, requests[3].url, requests[3].timeout], [4, '/cluster/san/status', 10000]);
    requests[3].failure(timedOut);
    // The page is shown with the nodes that did not answer.
    assert.equal(log.at(-1), 'rendered');
    assert.equal(view.pending, false);
    clock.now += S.overviewRefreshMs;
    view.tick();
    assert.equal(requests.length, 5);
    requests[4].failure(timedOut);
    assert.equal(view.pending, false);
    assert.ok(requests.every((request, index) => index === 3 || request.timeout === 30000));
});
