/* Time Sync observation UI, offline tests. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const status = require('./status_runtime');
const root = path.join(__dirname, '../source/pve9');
const fragment = fs.readFileSync(path.join(root, 'pve-toolkit-timesync/usr/lib/pve-toolkit-timesync/pve-integration/src/20-overview.js'), 'utf8');
const missing = fs.readFileSync(path.join(root, 'pve-toolkit-timesync/usr/lib/pve-toolkit-timesync/pve-integration/src/15-missing.js'), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
function fixture() {
    const suite = status();
    const requests = [];
    const escape = value => String(value).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    const P = {views:{}, escape, statusBoxHtml: (kind,html) => html, statusBox: (kind,text) => escape(text), offsetText: value => value, errorText: error => error.message, isNodeUnavailable: () => false,
        api:{get: (node,route) => new Promise((resolve,reject) => requests.push({node,route,resolve,reject}))}};
    const Ext = {Date:{format:()=>'00:00:00'}, create:(type,config) => Object.assign(config,{on(event,handler){this[event]=handler;},update(html){this.html=html;},setLoading(v){this.loading=v;}})};
    vm.runInNewContext(missing,{window:{PVEToolkitTimeSync:P},gettext:v=>v});
    vm.runInNewContext(fragment,{window:{PVEToolkitTimeSync:P,PVEToolkit:suite},gettext:v=>v,Ext});
    return {panel:P.views.overview.factory('node'),requests,timers:suite.timers};
}
test('unknown PHC count stays unknown; consistent empty inventory is zero', async () => {
    const {panel,requests}=fixture(); panel.afterrender(); requests[0].resolve({data:{node:'node'}}); await flush();
    assert.match(panel.html,/Host PHC devices<\/span><strong>Unknown/);
    assert.match(panel.html,/PHC inventory unavailable/);
    panel.tbar[0].handler(); requests[1].resolve({data:{node:'node',hardware_phc_count:0,hardware_phcs:[]}}); await flush();
    assert.match(panel.html,/Host PHC devices<\/span><strong>0/);
});
test('valid PHC labels are escaped and conflicting identities are not displayed', async () => {
    const {panel,requests}=fixture(), phc={device:'/dev/ptp0',clock_name:'<clock>',netdevs:['<nic>']};
    panel.afterrender(); requests[0].resolve({data:{node:'node',hardware_phc_count:1,hardware_phcs:[phc]}}); await flush();
    assert.match(panel.html,/&lt;clock&gt;/); assert.match(panel.html,/&lt;nic&gt;/);
    panel.tbar[0].handler(); requests[1].resolve({data:{node:'node',hardware_phc_count:2,hardware_phcs:[phc,phc]}}); await flush();
    assert.match(panel.html,/PHC inventory unavailable/); assert.doesNotMatch(panel.html,/&lt;clock&gt;/);
});
test('wrong-node and stale responses cannot replace current observation', async () => {
    const {panel,requests}=fixture(); panel.afterrender(); panel.tbar[0].handler();
    requests[1].resolve({data:{node:'other'}}); requests[0].resolve({data:{node:'node',reference_id:'old'}}); await flush();
    assert.match(panel.html,/Invalid server response/); assert.doesNotMatch(panel.html,/old/);
});
test('old values are marked, a failure removes them and names its reason', async () => {
    const {panel,requests,timers}=fixture(); panel.afterrender(); requests[0].resolve({data:{node:'node',reference_id:'kept'}}); await flush();
    assert.doesNotMatch(panel.html,/Stale snapshot/);
    [...timers.values()][0]();
    assert.match(panel.html,/Stale snapshot/); assert.match(panel.html,/PHC inventory unavailable/);
    panel.tbar[0].handler(); requests[1].reject({status:403,message:'raw'}); await flush();
    assert.match(panel.html,/You have no permission to read this node/); assert.doesNotMatch(panel.html,/PHC inventory|raw/);
    assert.equal(timers.size,0);
});
test('a value that could not be read is unknown and names its reason', async () => {
    const {panel,requests}=fixture(); panel.afterrender();
    requests[0].resolve({data:{node:'node',chrony_active:null,ntp_synchronized:false,observation_errors:{chrony_active:'<bus>'}}}); await flush();
    assert.match(panel.html,/Chrony active<\/span><strong>Unknown/); assert.match(panel.html,/Host synchronized<\/span><strong>No/);
    assert.match(panel.html,/could not be read<\/b><ul><li>Chrony active: &lt;bus&gt;<\/li><\/ul>/);
    panel.tbar[0].handler(); requests[1].resolve({data:{node:'node',chrony_active:true,observation_errors:{}}}); await flush();
    assert.doesNotMatch(panel.html,/could not be read/);
});
test('source matches packaged asset',()=>{
    const asset = fs.readFileSync(path.join(root,'pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit-pve-timesync.js'),'utf8');
    assert.ok(asset.includes(fragment)); assert.ok(asset.includes(missing));
});
