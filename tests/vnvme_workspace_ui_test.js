/* Virtual NVMe observation and refresh boundaries, offline behavior tests. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const i18n = require('./i18n_runtime');
const status = require('./status_runtime');
const folder = path.join(__dirname, '../source/pve9/pve-toolkit-vnvme/usr/lib/pve-toolkit-vnvme/pve-integration/src');
const source = ['10-requests.js', '20-disk-windows.js', '30-move-windows.js', '40-vm-tab.js']
    .map(name => fs.readFileSync(path.join(folder, name), 'utf8')).join('');
function fixture() {
    const definitions = {}, requests = [], alerts = [], components = {};
    const escape = value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const V = {request: config => requests.push(config), apiBase: () => 'virtual-nvme', apiUrl: (node, route) => route, escape, isPluginMissing: () => false};
    const Ext = {define: (name, config) => {definitions[name] = config;}, Msg: {alert: (...args) => alerts.push(args)}};
    const toolkit = Object.assign(status(), {sourceButton: () => ({})});
    vm.runInNewContext(i18n + source, {window:{PVEToolkitVirtualNVMe:V,PVEToolkit:toolkit,performance:{now:()=>100}}, Ext, gettext:v=>v});
    const view = Object.assign({}, definitions['PVE.virtualnvme.View'], {node:'pve01', vmid:101, rendered:true,
        store:{data:[],removeAll(){this.data=[];},loadData(rows){this.data=rows;},getCount(){return this.data.length;}},
        setLoading(value){this.loading=value;}, down(id){return components[id] ||= {setDisabled(v){this.disabled=v;},setTooltip(){},update(v){this.html=v;},addCls(v){this.cls=v;},removeCls(){}};}});
    return {view, requests, alerts, components, toolkit};
}
const row = index => ({index, linked:true, path_exists:true, volid:'local-lvm:vm-101-disk-0'});
const layout = (devices, vmid='101') => ({result:{data:{action:'layout',status:'ok',vmid,data:{status:'stopped',devices}}}});
const recovery = (vmid=101) => ({result:{data:{ok:true,data:{vmid,read_only:true,blocked:false,state:'clear',vm_status:'stopped'}}}});
test('layout refresh drops stale data and requires a separate matching recovery report', () => {
    const {view, requests, components} = fixture();
    view.reloadData(); view.reloadData();
    requests[1].success(layout([row(0)]));
    requests[0].success(layout([row(5)]));
    assert.equal(view.store.data[0].index,0);
    assert.equal(components['#createDiskBtn'].disabled,true);
    assert.equal(requests[2].url,'recovery-status');
    requests[2].success(recovery());
    assert.equal(components['#createDiskBtn'].disabled,true);
    assert.match(components['#vmStateInfo'].html,/Namespaces reported<\/span><strong>1/);
});
test('the VM tab offers the source code to users without node access', () => {
    const {view, requests, components, toolkit} = fixture();
    toolkit.sourceButton = () => ({itemId: 'sourceCodeBtn'});
    assert.ok(view.toolbarItems().some(item => item.itemId === 'sourceCodeBtn'));
    view.reloadData(); requests[0].failure({status: 403, htmlStatus: 'Permission check failed'});
    view.markPluginUnavailable({});
    assert.equal(components['#sourceCodeBtn'], undefined);
});
test('an invalid or wrong-VM layout is not a valid empty layout', () => {
    const {view, requests, components, alerts} = fixture();
    view.reloadData(); requests[0].success(layout([], '102'));
    assert.equal(view.layoutReady,false); assert.equal(components['#createDiskBtn'].disabled,true);
    assert.match(components['#vmStateInfo'].html,/Namespaces reported<\/span><strong>Unknown/);
    view.reloadData(); requests[1].success(layout([row(0),row(0)]));
    assert.equal(view.layoutReady,false); assert.equal(alerts.length,2);
    view.reloadData(); requests[2].success(layout([]));
    assert.equal(view.layoutReady,true);
    assert.match(components['#vmStateInfo'].html,/Namespaces reported<\/span><strong>0/);
});
test('a failed read shows its reason on the page until the next refresh', () => {
    const {view, requests, components} = fixture(), info = () => components['#vmStateInfo'];
    view.reloadData(); requests[0].failure({status:403,htmlStatus:'Permission check failed'});
    assert.match(info().html,/You have no permission to read this VM/);
    assert.equal(info().cls,'vnvme-status-info');
    view.refreshOperationState(); requests[1].success(recovery());
    assert.match(info().html,/You have no permission to read this VM/);
    view.reloadData(); assert.doesNotMatch(info().html,/no permission/);
    requests[2].success(layout([])); requests[3].failure({status:596});
    assert.match(info().html,/The node did not answer in time/);
    assert.equal(info().cls,'vnvme-status-warning');
    view.refreshOperationState(); requests[4].success(recovery());
    assert.doesNotMatch(info().html,/did not answer/);
});
test('wrong-VM or stale recovery cannot enable mutations after refresh', () => {
    const {view, requests, components} = fixture();
    view.reloadData(); requests[0].success(layout([]));
    view.reloadData(); requests[2].success(layout([]));
    requests[1].success(recovery());
    assert.equal(components['#activateBtn'].disabled,true);
    requests[3].success(recovery(102));
    assert.equal(view.operationRecovery,null);
    assert.equal(components['#repairBtn'].disabled,false) // Read-only preview remains available.;
});
test('layout text is encoded and missing LBA is not rendered as a byte size', () => {
    const {view} = fixture(); const columns = view.gridColumns();
    assert.equal(columns.find(c=>c.dataIndex==='path').renderer('<path>'),'&lt;path&gt;');
    assert.equal(columns.find(c=>c.dataIndex==='logical_block_size').renderer(null),'Unknown');
    assert.equal(columns.find(c=>c.dataIndex==='logical_block_size').renderer(4096),'4096 B');
    assert.equal(view.toolbarItems().find(c=>c.itemId==='activateBtn').disabled,true);
});
test('a version answer after the view was closed is ignored', () => {
    const {view, requests} = fixture();
    view.loadMetadata();
    view.destroyed = true;
    view.down = () => assert.fail('a closed view has no parts');
    requests[0].success({result: {data: {}}});
    requests[0].failure({});
});
test('generated Core asset contains the tested Virtual NVMe fragment', () => {
    const generated = fs.readFileSync(path.join(__dirname,'../source/pve9/pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit.js'),'utf8');
    assert.ok(generated.includes(source));
});
test('clear marker observation does not grant any mutation or recovery release', () => {
    const {view, requests, components} = fixture();
    view.reloadData(); requests[0].success(layout([]));
    requests[1].success(recovery());
    assert.match(components['#vmStateInfo'].html, /Operation lock<\/span><strong>None/);
    assert.equal(components['#createDiskBtn'].disabled, true);
    for (const id of ['attachBtn','detachBtn','paramsBtn','activateBtn']) {
        assert.equal(components['#'+id].disabled, true);
    }
    assert.equal(components['#repairBtn'].disabled, false);
    assert.equal(components['#moveBtn'].disabled, true);
    assert.equal(components['#migrateBtn'].disabled, true);
    assert.equal(view.toolbarItems().some(c=>c.itemId==='clearRecoveryBtn'), false);
    assert.equal(typeof view.clearRecovery, 'undefined');
});

test('retired diagnostic routes and archive controls are absent from VM workspace', () => {
    const {view} = fixture();
    assert.equal(view.toolbarItems().some(c=>c.itemId==='logsBtn'), false);
    assert.equal(view.toolbarItems().some(c=>c.itemId==='recoveryBtn'), true);
    assert.doesNotMatch(source, /bundle-download|bundle-last|collectBundle|LogWindow/);
});
