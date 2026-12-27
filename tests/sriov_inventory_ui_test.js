/* Offline regression for SR-IOV inventory and change-job visibility. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const root = path.join(__dirname, '../source/pve9');
const src = path.join(root, 'pve-toolkit-sriov/usr/lib/pve-toolkit-sriov/pve-integration/src');
const names = ['15-status.js', '25-cluster.js', '30-adapters.js', '32-cards.js', '35-vf-usage.js', '37-health.js', '50-jobs.js', '55-backups.js'];
const fragments = names.map(name => fs.readFileSync(path.join(src, name), 'utf8'));
const i18n = require('./i18n_runtime');
const status = require('./status_runtime');
const flush = () => new Promise(resolve => setImmediate(resolve));
function fixture() {
    const requests = [], errors = [];
    const core = status();
    const S = {views: {}, setLoadingSafe() {}, msgAlert: (...args) => errors.push(args), errorText: e => e.message,
        api: {get: (node, route) => new Promise((resolve, reject) => requests.push({node, route, resolve, reject}))}};
    const encode = v => String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const Ext = {String: {htmlEncode: encode}, create: (type, config) => {
        if (type === 'Ext.data.Store') return {rows: [], loadData(rows) { this.rows = rows; }, removeAll() { this.rows = []; }, getCount() { return this.rows.length; }};
        const detail = {update() {}, setText() {}, setDisabled() {}, setTooltip() {}};
        if (/Item|Button/.test(type)) return detail;
        // The line above a view, see 15-status.js.
        const note = {update(html) { this.html = html; }, show() { this.hidden = false; }, hide() { this.hidden = true; }, hidden: true};
        const view = {emptyText: config.viewConfig && config.viewConfig.emptyText, refresh() {}};
        return Object.assign(config, {note, view, getView: () => view, addDocked: () => [note], on(event, fn) { this[event] = fn; }, setLoading(v) { this.loading = v; }, setDisabled() {}, update() {}, down: () => detail,
            getSelectionModel: () => ({getSelection: () => [], on() {}, select() {}})});
    }};
    const context = vm.createContext({performance, window: {SRIOV: S, PVEToolkit: core}, Ext: {...Ext, Date: {format: String}}, gettext: v => v});
    vm.runInContext(i18n, context);
    fragments.forEach(fragment => vm.runInContext(fragment, context));
    return {S, requests, errors, core};
}
// The text of the line above a view, or an empty string when it is hidden.
const noted = grid => grid.note.hidden ? '' : grid.note.html;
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
    assert.equal(grid.store.rows.length, 0); assert.match(noted(grid), /Invalid server response/);
    grid.vfObservation.reload(); assert.equal(noted(grid), ''); requests[2].resolve({data:[{...row, assignment_count:2}]}); await flush();
    assert.equal(grid.store.rows.length, 0); assert.match(noted(grid), /Invalid server response/);
    assert.equal(errors.length, 0);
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
    assert.equal(grid.store.rows.length, 0); assert.match(noted(grid), /Invalid server response/); assert.equal(errors.length, 0);
});
test('backups name a failed read above the table without a message window', async () => {
    const {S, requests, errors} = fixture(), panel = S.views.backups.factory('node'), {grid, reload} = panel.backups;
    assert.equal(grid.view.emptyText, 'No retained backups');
    reload(); requests[0].reject(new Error('Toolkit service is not running on this node')); await flush();
    assert.match(noted(grid), /Toolkit service is not running/);
    assert.equal(grid.view.emptyText, ''); assert.equal(errors.length, 0);
    reload(); assert.equal(noted(grid), '');
    requests[1].resolve({data: {schema: 1, node: 'node', read_only: true, execution_rechecks_permissions: true,
        actions: {restore: false}, recovery_required: false, rows: []}}); await flush();
    assert.equal(noted(grid), ''); assert.equal(grid.view.emptyText, 'No retained backups');
});
test('change jobs clear stale data and encode text', async () => {
    const {S, requests, errors} = fixture(), grid = S.views.jobs.factory('node');
    assert.equal(column(grid, 'actor').renderer('<actor>'), '&lt;actor&gt;');
    assert.equal(column(grid, 'error'), undefined);
    grid.afterrender(); grid.tbar[0].handler();
    requests[1].resolve({data:[{id:'new'}]}); requests[0].resolve({data:[{id:'old'}]}); await flush();
    assert.equal(grid.store.rows[0].id, 'new');
    grid.tbar[0].handler(); requests[2].reject(Error('denied')); await flush();
    assert.equal(grid.store.rows.length, 0); assert.match(noted(grid), /status-error">denied/); assert.equal(errors.length, 0);
});
const refused = (status, message) => Object.assign(Error(message), {status});
test('a failed read never looks like an empty table, and old data is marked', async () => {
    for (const name of ['adapters', 'cards', 'vfusage', 'health', 'jobs', 'cluster']) {
        const {S, requests, core} = fixture(), grid = S.views[name].factory('node');
        grid.afterrender(); requests[0].reject(refused(403, 'Permission check failed')); await flush();
        assert.match(noted(grid), /status-info">You have no permission to read this node/, name);
        assert.equal(grid.view.emptyText, '', name); assert.equal(core.timers.size, 0, name);
    }
});
test('the text of an empty table comes back after a successful read', async () => {
    const {S, requests} = fixture(), grid = S.views.jobs.factory('node'), empty = grid.view.emptyText;
    grid.afterrender(); requests[0].reject(refused(596, 'x')); await flush();
    assert.match(noted(grid), /did not answer in time/); assert.equal(grid.view.emptyText, '');
    grid.tbar[0].handler(); requests[1].resolve({data: []}); await flush();
    assert.equal(noted(grid), ''); assert.equal(grid.view.emptyText, empty);
});
test('the cluster table keeps unknown values and names the reason for each node', async () => {
    const {S, requests, core} = fixture(), grid = S.views.cluster.factory('pve01');
    grid.afterrender(); requests[0].resolve({data:[{node:'pve01'}, {node:'pve02'}, {node:'pve03'}]}); await flush();
    requests[1].reject(refused(500, 'broken')); await flush();
    assert.deepEqual(requests.slice(2).map(r => r.node), ['pve01', 'pve02', 'pve03']);
    requests[2].resolve({data:{node:'pve01', version:'0.1.0', ready:false, adapter_count:0}});
    requests[3].reject(refused(403, 'x')); requests[4].reject(refused(595, 'x')); await flush();
    const [first, second, third] = grid.store.rows;
    assert.equal(first.state, 'Partial'); assert.equal(first.error, 'Not reported: Configured, Reboot');
    assert.equal(column(grid, 'ready').renderer(first.ready), 'No');
    assert.equal(column(grid, 'adapter_count').renderer(first.adapter_count), '0');
    assert.equal(column(grid, 'reboot_required').renderer(first.reboot_required), 'Unknown');
    assert.equal(second.state, 'Unavailable'); assert.match(second.error, /no permission/);
    assert.equal(column(grid, 'ready').renderer(second.ready), 'Unknown');
    assert.equal(column(grid, 'configured_count').renderer(second.configured_count), 'Unknown');
    assert.match(third.error, /cannot be reached/);
    assert.match(noted(grid), /status-warning">Partial \/ unknown: 3 node/); [...core.timers.values()][0]();
    assert.match(noted(grid), /status-warning">Stale snapshot/);
});
const answers = {cards: [{card_id: 'old'}], health: {checks: [{id: 'old'}], safe_fix_available: false}};
test('a late answer changes neither a newer refusal nor a newer loading state', async () => {
    for (const name of ['cards', 'health']) {
        const {S, requests} = fixture(), loading = [], grid = S.views[name].factory('node');
        grid.setLoading = value => loading.push(value); S.setLoadingSafe = (panel, value) => loading.push(value);
        const reload = grid.afterrender;
        reload(); reload();
        requests[0].resolve({data: answers[name]}); await flush();
        assert.equal(grid.store.rows.length, 0, name); assert.ok(loading.at(-1), name);
        requests[1].reject(refused(403, 'x')); await flush();
        assert.match(noted(grid), /You have no permission/, name); assert.equal(loading.at(-1), false, name);
        // Now the refusal is answered first and the older success last.
        reload(); reload();
        requests[3].reject(refused(403, 'x')); await flush();
        requests[2].resolve({data: answers[name]}); await flush();
        assert.equal(grid.store.rows.length, 0, name); assert.match(noted(grid), /You have no permission/, name);
        // An old refusal does not remove newer data.
        reload(); reload();
        requests[5].resolve({data: answers[name]}); await flush();
        requests[4].reject(refused(403, 'x')); await flush();
        assert.equal(grid.store.rows.length, 1, name); assert.equal(noted(grid), '', name);
    }
});
test('an answer without data is not a successful read', async () => {
    for (const name of ['cards', 'health', 'cluster']) {
        const {S, requests} = fixture(), grid = S.views[name].factory('node');
        grid.afterrender(); requests[0].resolve({}); await flush();
        assert.match(noted(grid), /Invalid server response/, name);
    }
});
test('overlapping reloads of the cluster table leave one current row for each node', async () => {
    const full = {version: '0.1.0', ready: true, configured_count: 0, reboot_required: false};
    const {S, requests} = fixture(), grid = S.views.cluster.factory('a');
    const answer = (index, adapters) => requests[index].resolve({data: {node: 'a', ...full, adapter_count: adapters}});
    grid.afterrender(); grid.tbar[0].handler();
    for (const index of [0, 1]) { requests[index].resolve({data: [{node: 'a'}]}); }
    await flush();
    answer(2, 1); answer(3, 2); await flush();
    // The newer reload is answered first, the older one last.
    answer(5, 2); await flush(); answer(4, 1); await flush();
    assert.deepEqual([...grid.store.rows].map(row => [row.node, row.adapter_count]), [['a', 2]]);
    // An answer after the page was closed changes nothing.
    grid.tbar[0].handler(); requests[6].resolve({data: [{node: 'a'}]}); await flush();
    answer(7, 3); await flush(); grid.destroyed = true;
    answer(8, 3); await flush();
    assert.equal(grid.store.rows.length, 0);
});
test('a node is available only when it reported all values under its own name', async () => {
    const full = {version: '0.1.0', ready: true, adapter_count: 2, configured_count: 0, reboot_required: false};
    const {S, requests} = fixture(), grid = S.views.cluster.factory('a');
    grid.afterrender(); requests[0].resolve({data: ['a', 'b', 'c', 'd'].map(node => ({node}))}); await flush();
    requests[1].resolve({data: {node: 'a', ...full}}); await flush();
    requests[2].resolve({data: {node: 'a', ...full}}); requests[3].resolve({});
    requests[4].resolve({data: {node: 'other', ...full}}); requests[5].resolve({data: {node: 'd', ...full, adapter_count: '2'}}); await flush();
    assert.deepEqual([...grid.store.rows].map(r => r.state), ['Available', 'Unavailable', 'Unavailable', 'Partial']);
    assert.match(grid.store.rows[1].error, /Invalid server response/);
    assert.equal(grid.store.rows[3].adapter_count, undefined);
    assert.match(noted(grid), /Partial \/ unknown: 3 node/);
});
test('generated Core asset includes exact inventory fragments', () => {
    const generated = fs.readFileSync(path.join(root, 'pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit.js'), 'utf8');
    fragments.forEach(fragment => assert.ok(generated.includes(fragment)));
});
