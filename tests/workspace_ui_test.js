/* Execute the observation workspace in an isolated ExtJS mock. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const share = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share');
const core = fs.readFileSync(path.join(share, 'pve-toolkit/ui/suite-core.js'), 'utf8');
const generated = fs.readFileSync(path.join(share, 'pve-manager/js/pve-toolkit.js'), 'utf8');
function fixture(document) {
    const classes = {};
    const window = {};
    const deferred = [];
    const Ext = {define: (name, definition) => { classes[name] = definition; },
        Array: {each: (rows, callback) => rows.forEach(callback)},
        defer: callback => deferred.push(callback),
        String: {htmlEncode: value => value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')}};
    vm.runInNewContext(core, {window, document, Ext, gettext: value => value});
    return {S: window.PVEToolkit, classes, deferred, window, Ext};
}
function snapshot(overrides = {}) {
    return {state: 'Partial', nodes: [{}, {}], observedNodes: 1, cpu: 25, ram: 40, storage: 50, ...overrides};
}
test('workspace summarizes scope and observations without legacy identity', () => {
    const {S} = fixture();
    const html = S.workspaceSummary('Datacenter', snapshot(), 2, 'pve-01');
    assert.match(html, /PVE Toolkit/);
    assert.match(html, /Observation status: Partial/);
    assert.match(html, /Nodes observed<\/span><strong>1 \/ 2/);
    assert.match(html, /CPU<\/span><strong>25%/);
    assert.match(html, /Opened from node: pve-01/);
    assert.equal((html.match(/class="pvt-workspace-metric"/g) || []).length, 5);
    assert.doesNotMatch(html, /Suite/i);
});
test('missing invalid or out of range metrics remain unknown', () => {
    const {S} = fixture();
    const html = S.workspaceSummary('Node', snapshot({cpu: null, ram: -1, storage: 101, observedNodes: 3}), NaN);
    assert.equal((html.match(/<strong>Unknown<\/strong>/g) || []).length, 5);
    assert.doesNotMatch(html, /0%|100%/);
});
test('zero is a valid observation and labels are encoded', () => {
    const {S} = fixture();
    const html = S.workspaceSummary('<img>', snapshot({state: '<script>', cpu: 0}), 0, 'a&b');
    assert.match(html, /&lt;img&gt;/);
    assert.match(html, /&lt;script&gt;/);
    assert.match(html, /a&amp;b/);
    assert.match(html, /CPU<\/span><strong>0%/);
    assert.doesNotMatch(html, /<img>|<script>/);
});
test('generated Core asset contains exact tested workspace source', () => {
    assert.ok(generated.includes(core));
    const {S, classes} = fixture();
    assert.equal(S.modules.initiator.title, 'Storage inventory');
    assert.equal(typeof classes['PVEToolkit.Overview'].renderPage, 'function');
    assert.match(core, /grid\('overviewModules', 'Capabilities'/);
    assert.match(core, /grid\('overviewAlerts', 'Observations'/);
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

test('UPS button requires a ready optional package on the selected online node', () => {
    const {S} = fixture();
    const ups = {package: 'pve-toolkit-ups', ui_integrity: uiIntegrity, ready: true, installed: true, version: '0.1.0'};
    const snapshot = {inventory: {a: {api: true, modules: {ups}}},
        nodes: [{node: 'a', status: 'online'}]};
    assert.equal(S.upsAvailable(snapshot, 'a'), true);
    assert.equal(S.upsAvailable(snapshot, 'b'), false);
    for (const change of [{ready: false}, {installed: false}, {version: ''}, {package: 'other'},
        {ui_integrity: undefined}, {ui_integrity: 'sha256-bad'}]) {
        snapshot.inventory.a.modules.ups = {...ups, ...change};
        assert.equal(S.upsAvailable(snapshot, 'a'), false);
    }
    snapshot.inventory.a.modules.ups = ups;
    snapshot.nodes[0].status = 'offline';
    assert.equal(S.upsAvailable(snapshot, 'a'), false);
    delete snapshot.inventory.a.modules.ups;
    snapshot.nodes[0].status = 'online';
    assert.equal(S.upsAvailable(snapshot, 'a'), false);
});

test('superseded UPS asset completion cannot open a window', () => {
    const {S} = fixture();
    let finish;
    S.loadScriptOnce = (id, url, done) => {finish = done;};
    const owner = {nodename: 'a', generation: 3, upsIntegrity: uiIntegrity, upsButton: {hidden: false}};
    S.openUPS(owner);
    owner.generation++;
    finish();
    assert.equal(owner.upsWindow, undefined);
});

test('a loaded UPS script cannot serve a different build with the same version', () => {
    const existing = {integrity: uiIntegrity, getAttribute: () => '1'};
    const {S, Ext, window} = fixture({getElementById: () => existing});
    let opened = 0, refused = 0;
    Ext.Msg = {alert() {refused++;}};
    window.PVEToolkitUPS = {integrity: uiIntegrity, open() {opened++;}};
    const owner = {generation: 1, upsButton: {hidden: false}, upsVersion: '1'};
    S.openUPS({...owner, nodename: 'a', upsIntegrity: uiIntegrity});
    S.openUPS({...owner, nodename: 'b', upsIntegrity: uiIntegrity.replace('A', 'B')});
    assert.equal(opened, 1);
    assert.equal(refused, 1);
});

test('a stale global or an unsupported browser cannot open the UPS view', () => {
    const document = {getElementById: () => null, createElement: () => ({})};
    const {S, Ext, window} = fixture(document);
    let refused = 0;
    Ext.Msg = {alert() {refused++;}};
    window.PVEToolkitUPS = {open() {assert.fail('used stale global');}};
    const owner = {nodename: 'a', generation: 1, upsButton: {hidden: false},
        upsVersion: '1', upsIntegrity: uiIntegrity};
    S.openUPS(owner);
    assert.equal(refused, 1);
    S.loadScriptOnce = (id, url, done, fail, integrity) => {
        assert.equal(integrity, uiIntegrity);
        assert.ok(url.includes(encodeURIComponent(integrity)));
        done();
    };
    S.openUPS(owner);
    assert.equal(refused, 2);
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
