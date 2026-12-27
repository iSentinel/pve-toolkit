/* Time Sync action boundaries, offline behavioral tests. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const root = path.join(__dirname, '../source/pve9');
const dir = path.join(root, 'pve-toolkit-timesync/usr/lib/pve-toolkit-timesync/pve-integration/src');
const asset = fs.readFileSync(path.join(root, 'pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit-pve-timesync.js'), 'utf8');
const read = name => fs.readFileSync(path.join(dir, name), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
function fixture(name) {
    const requests = [], permissions = [], confirms = [], errors = [];
    const escape = v => String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const P = {views: {}, escape, errorMessage(title, error) {errors.push(error.message);}, api: {
        get: (node, route) => new Promise(resolve => requests.push({node, route, resolve})),
        post: (node, route, body) => new Promise(resolve => requests.push({node, route, body, resolve}))
    }};
    const create = (type, config) => {
        const obj = Object.assign({value: null, on(event, fn) {this[event] = fn;},
            update(html) {this.html = html;}, setLoading(v) {this.loading = v;},
            setDisabled(v) {this.disabled = v;}, getValue() {return this.value;},
            setValue(v) {this.value = v; if (this.change && !this.suspended) this.change(this, v);},
            suspendEvents() {this.suspended = true;}, resumeEvents() {this.suspended = false;}}, config);
        if (type === 'Ext.data.Store') {
            obj.removeAll = () => {obj.data = [];}; obj.loadData = rows => {obj.data = rows;};
        }
        if (type === 'Ext.grid.Panel') {
            const buttons = config.tbar.items.filter(item => typeof item === 'object').map(item => ({...item,isButton:true,setDisabled(v){this.disabled=v;}}));
            obj.getDockedItems = () => [{items:{items:buttons}}];
            obj.getSelectionModel = () => ({getSelection:()=>[],on(){}});
        }
        return obj;
    };
    const Ext = {create, TaskManager:{start(){return {};},stop(){}}, Msg:{confirm:(title,text,fn)=>confirms.push({title,text,fn})}};
    const suite = {api:(node,route,method,params,resolve)=>permissions.push({node,route,resolve})};
    vm.runInNewContext(read('15-missing.js'), {window:{PVEToolkitTimeSync:P},gettext:v=>v});
    vm.runInNewContext(read(name), {window:{PVEToolkitTimeSync:P,PVEToolkit:suite},Ext,gettext:v=>v,performance:{now:()=>100}});
    return {panel:P.views[name === '30-host.js' ? 'host' : 'vms'].factory('node'),requests,permissions,confirms,errors};
}
const rights = {node:'node',schema:1,scope:'selected-node',read_only:true,execution_rechecks_permissions:true,privileges:{'Sys.Audit':true,'Sys.Modify':true}};
test('host observation requires the selected node and explicit preference', async () => {
    const {panel,requests,permissions,confirms} = fixture('30-host.js');
    panel.afterrender(); permissions[0].resolve(rights);
    requests[0].resolve({data:{node:'node',managed_sources:['time.example.net'],dropin_supported:true}}); await flush();
    const h = panel.hostClock;
    assert.match(h.status.html,/Reported usable sources<\/span><strong>Unknown/);
    assert.equal(h.apply.disabled,true);
    h.prefer.setValue('no'); assert.equal(h.apply.disabled,false);
    h.apply.handler(); assert.match(confirms[0].text,/prefer first: No/);
    h.sources.setValue('invalid;command'); assert.equal(h.apply.disabled,true);
    confirms[0].fn('yes'); assert.equal(requests.length,1);
});
test('wrong-node or duplicate managed sources do not enable host actions', async () => {
    const {panel,requests,permissions} = fixture('30-host.js');
    panel.afterrender(); permissions[0].resolve(rights); requests[0].resolve({data:{node:'other',managed_sources:[],dropin_supported:true}}); await flush();
    assert.equal(panel.hostClock.state.loaded,false);
    panel.hostClock.reload(); permissions[1].resolve(rights); requests[1].resolve({data:{node:'node',managed_sources:['a','a'],dropin_supported:true}}); await flush();
    assert.equal(panel.hostClock.apply.disabled,true);
});
test('VM render and refresh are passive; guest inspection is explicit', async () => {
    const {panel,requests} = fixture('40-vms.js');
    panel.afterrender(); assert.equal(requests[0].route,'/vms');
    requests[0].resolve({data:[{vmid:100,status:'running',chrony_active:false}]}); await flush();
    const grid=panel.vmTimeSync.grid;
    assert.equal(grid.store.data[0].chrony_active,null); assert.equal(grid.store.data[0].time_state,'Not inspected');
    grid.tbar.items.find(item=>item.text==='Inspect visible guests').handler();
    assert.equal(requests[1].route,'/vms?inspect=1'); assert.equal(grid.store.data.length,0);
    requests[1].resolve({data:[{vmid:100,status:'running',chrony_active:true}]}); await flush();
    assert.equal(grid.store.data[0].chrony_active,true);
    panel.vmTimeSync.reload(); assert.equal(requests[2].route,'/vms');
});
test('a refused VM action names the real reason', async () => {
    const vmState = {vmid:100,status:'running',linux:true,agent_configured:true,vmclock_configured:false,vmclock_host_supported:false};
    for (const [action, reason] of [['configure',/switched off in this version/],['disable',/switched off in this version/],['inspect',/privileges/]]) {
        const {panel,requests,errors} = fixture('40-vms.js');
        panel.afterrender(); requests[0].resolve({data:[vmState]}); await flush();
        const {grid} = panel.vmTimeSync, record = {get: key => vmState[key], set() {}};
        grid.getSelectionModel = () => ({getSelection: () => [record]}); grid.store.indexOf = () => 0;
        panel.vmTimeSync[action]();
        requests[1].resolve({data:{schema:1,node:'node',vmid:100,read_only:true,execution_rechecks_permissions:true,vm:vmState,
            actions:{inspect:false,configure:false,disable:false,host_config:false}}}); await flush();
        assert.match(errors[0],reason);
    }
});
test('host and VM fragments match generated asset', () => {
    assert.ok(asset.includes(read('30-host.js'))); assert.ok(asset.includes(read('40-vms.js')));
});
