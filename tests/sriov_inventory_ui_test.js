/* Offline regression for SR-IOV inventory and change-job visibility. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const root = path.join(__dirname, '../source/pve9');
const src = path.join(root, 'pve-toolkit-sriov/usr/lib/pve-toolkit-sriov/pve-integration/src');
const names = ['30-adapters.js', '35-vf-usage.js', '50-jobs.js'];
const fragments = names.map(name => fs.readFileSync(path.join(src, name), 'utf8'));
const flush = () => new Promise(resolve => setImmediate(resolve));
function fixture() {
    const requests = [], errors = [];
    const S = {views: {}, msgAlert: (...args) => errors.push(args), errorText: e => e.message,
        api: {get: (node, route) => new Promise((resolve, reject) => requests.push({node, route, resolve, reject}))}};
    const encode = v => String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const Ext = {String: {htmlEncode: encode}, create: (type, config) => {
        if (type === 'Ext.data.Store') return {rows: [], loadData(rows) { this.rows = rows; }, removeAll() { this.rows = []; }, getCount() { return this.rows.length; }};
        const detail = {update() {}};
        return Object.assign(config, {on(event, fn) { this[event] = fn; }, setLoading(v) { this.loading = v; }, down: () => detail,
            getSelectionModel: () => ({getSelection: () => [], on() {}, select() {}})});
    }};
    const context = vm.createContext({window: {SRIOV: S}, Ext, gettext: v => v});
    fragments.forEach(fragment => vm.runInContext(fragment, context));
    return {S, requests, errors};
}
const rec = values => ({get: key => values[key]});
const column = (grid, name) => grid.columns.find(c => c.dataIndex === name);
const row = {pf_pci:'0000:01:00.0', vf_pci:'0000:01:00.1', vf_index:0, owners:[], assignment_count:0};
test('VF ownership is observational and malformed PHC is unknown', () => {
    const {S} = fixture(), grid = S.views.vfusage.factory('node');
    assert.match(column(grid, 'vmid').renderer(null, {}, rec(row)), /No owner reported/);
    assert.equal(column(grid, 'guest_phcs').renderer(null, {}, rec({guest_phcs_checked:true})), 'Unknown');
    assert.equal(column(grid, 'conflict').renderer(null, {}, rec({assignment_count:'<bad>'})), 'Unknown');
});
test('VF duplicate identity and contradictory owner count fail closed', async () => {
    const {S, requests, errors} = fixture(), grid = S.views.vfusage.factory('node');
    grid.afterrender(); requests[0].resolve({data:[row]}); await flush();
    assert.equal(grid.store.rows.length, 1);
    grid.vfObservation.reload(); assert.equal(grid.store.rows.length, 0);
    requests[1].resolve({data:[row, {...row, vf_pci:'01:00.1'}]}); await flush();
    assert.equal(grid.store.rows.length, 0); assert.equal(errors.length, 1);
    grid.vfObservation.reload(); requests[2].resolve({data:[{...row, assignment_count:2}]}); await flush();
    assert.equal(grid.store.rows.length, 0); assert.equal(errors.length, 2);
});
test('adapter metrics encode data and preserve unknown and zero', () => {
    const {S} = fixture(), grid = S.views.adapters.factory('node');
    assert.equal(column(grid, 'current_vfs').renderer(0), '0');
    assert.equal(column(grid, 'max_vfs').renderer(null), 'Unknown');
    assert.equal(column(grid, 'phc_device').renderer('<tag>'), '&lt;tag&gt;');
    assert.equal(column(grid, 'ptp_capable').renderer(null, {}, rec({ptp_hw_tx:true})), 'Unknown');
    assert.equal(column(grid, 'firmware_sriov_enabled').renderer(null, {}, rec({firmware_query_ok:true})), 'Unknown');
    assert.equal(grid.itemdblclick, undefined);
});
test('configure without a selected adapter explains what to do', () => {
    const {S, errors} = fixture(), grid = S.views.adapters.factory('node');
    grid.tbar.items[2].handler();
    assert.equal(errors.length, 1);
    assert.match(errors[0][1], /select an adapter first/);
});
test('adapter reload rejects duplicate PCI and ignores earlier responses', async () => {
    const {S, requests, errors} = fixture(), grid = S.views.adapters.factory('node');
    grid.afterrender(); grid.tbar.items[0].handler();
    requests[1].resolve({data:[{pci:'01:00.0'}, {pci:'0000:01:00.0'}]});
    requests[0].resolve({data:[{pci:'01:00.0'}]}); await flush();
    assert.equal(grid.store.rows.length, 0); assert.equal(errors.length, 1);
});
test('change jobs clear stale data and encode text', async () => {
    const {S, requests, errors} = fixture(), grid = S.views.jobs.factory('node');
    assert.equal(column(grid, 'actor').renderer('<actor>'), '&lt;actor&gt;');
    assert.equal(column(grid, 'error'), undefined);
    grid.afterrender(); grid.tbar[0].handler();
    requests[1].resolve({data:[{id:'new'}]}); requests[0].resolve({data:[{id:'old'}]}); await flush();
    assert.equal(grid.store.rows[0].id, 'new');
    grid.tbar[0].handler(); requests[2].reject(Error('denied')); await flush();
    assert.equal(grid.store.rows.length, 0); assert.equal(errors.length, 1);
});
test('generated Core asset includes exact inventory fragments', () => {
    const generated = fs.readFileSync(path.join(root, 'pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit.js'), 'utf8');
    fragments.forEach(fragment => assert.ok(generated.includes(fragment)));
});
