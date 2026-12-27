/* Offline tests for the SR-IOV workspace and its observation boundary. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const i18n = require('./i18n_runtime');
const status = require('./status_runtime');
const root = path.join(__dirname, '../source/pve9');
const src = path.join(root, 'pve-toolkit-sriov/usr/lib/pve-toolkit-sriov/pve-integration/src');
const overview = fs.readFileSync(path.join(src, '20-overview.js'), 'utf8');
const reads = fs.readFileSync(path.join(src, '15-status.js'), 'utf8');
const grouped = fs.readFileSync(path.join(src, '70-grouped.js'), 'utf8');
const generated = fs.readFileSync(path.join(root, 'pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit.js'), 'utf8');
function fixture(language) {
    const requests = [];
    const S = {views: {}, errorPanel: message => ({error: message}), errorText: error => error.message,
        api: {get: (node, route) => new Promise((resolve, reject) => requests.push({node, route, resolve, reject}))}};
    const Ext = {String: {htmlEncode: value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')},
        create: (type, config) => {
            const button = {disabled: true, setDisabled: value => { button.disabled = value; }};
            // The line above a view, see 15-status.js.
            const note = {update(html) { this.html = html; }, show() { this.hidden = false; }, hide() { this.hidden = true; }, hidden: true};
            return Object.assign(config, {button, note, addDocked: () => [note], on: (event, handler) => { config[event] = handler; },
                down: () => button, setLoading: value => { config.loading = value; },
                update: html => { config.html = html; }});
        }};
    const context = vm.createContext({window: {SRIOV: S, PVEToolkit: status()}, gettext: x => x, Ext, Proxmox: {defaultLang: language}});
    vm.runInContext(i18n, context);
    vm.runInContext(reads, context);
    vm.runInContext(overview, context);
    vm.runInContext(grouped, context);
    return {S, requests};
}
const flush = () => new Promise(resolve => setImmediate(resolve));

test('child factories are deferred until activation and run only once', () => {
    const {S, requests} = fixture();
    const calls = [];
    S.views.overview.factory = node => { calls.push(['node', node]); return {type: 'node'}; };
    S.views.cluster = {factory: node => { calls.push(['cluster', node]); return {type: 'cluster'}; }};
    const group = S.views.summary.factory('pve01');
    assert.equal(calls.length, 0);
    const first = group.items[0], second = group.items[1];
    first.add = content => { first.content = content; };
    second.add = content => { second.content = content; };
    first.listeners.activate(first);
    first.listeners.afterrender(first);
    assert.deepEqual(calls, [['node', 'pve01']]);
    assert.equal(first.content.type, 'node');
    second.destroyed = true;
    second.listeners.activate(second);
    assert.equal(calls.length, 1);
    assert.equal(requests.length, 0);
});

test('unknown metrics stay unknown, zero remains zero, recovery warning survives malformed reasons', async () => {
    const {S, requests} = fixture();
    const panel = S.views.overview.factory('pve01');
    panel.afterrender();
    requests[0].resolve({data: {node: 'pve01', version: '<tag>', adapter_count: 0,
        configured_count: '<script>', manual_recovery_required: true, reboot_reasons: 'bad'}});
    await flush();
    assert.match(panel.html, /Adapters<\/span><strong>0<\/strong>/);
    assert.match(panel.html, /Configured<\/span><strong>Unknown<\/strong>/);
    assert.match(panel.html, /Manual recovery required — do not reboot/);
    assert.match(panel.html, /&lt;tag&gt;/);
    assert.doesNotMatch(panel.html, /<script>|<tag>/);
    assert.equal(panel.button.disabled, true);
    panel.tbar[0].handler();
    requests[1].resolve({data: {node: 'pve01', manual_recovery_required: true,
        manual_recovery: {required: true, reasons: [{reason: 'Review retained files'}]}}});
    await flush();
    assert.equal(panel.button.disabled, false);
});

test('refresh invalidates prior recovery data and ignores stale responses', async () => {
    const {S, requests} = fixture();
    const panel = S.views.overview.factory('pve01');
    panel.afterrender();
    panel.tbar[0].handler();
    requests[1].resolve({data: {node: 'pve01', adapter_count: 3, manual_recovery_required: false}});
    requests[0].resolve({data: {node: 'pve01', adapter_count: 99, manual_recovery_required: true}});
    await flush();
    assert.match(panel.html, /Adapters<\/span><strong>3<\/strong>/);
    assert.equal(panel.button.disabled, true);
    panel.tbar[0].handler();
    assert.equal(panel.recoveryData, null);
    requests[2].resolve({data: {node: 'other', manual_recovery_required: true}});
    await flush();
    assert.equal(panel.html, '');
    assert.equal(panel.note.hidden, false);
    assert.match(panel.note.html, /status-error">Invalid server response/);
    assert.equal(panel.button.disabled, true);
});

test('generated asset contains exact tested source fragments', () => {
    assert.ok(generated.includes(overview));
    assert.ok(generated.includes(grouped));
});

test('recovery guide is read-only and contains no acknowledgement action', () => {
    assert.doesNotMatch(overview, /\/recovery\/ack|I CONFIRM BOOT RECOVERY/);
    assert.match(overview, /Recovery acknowledgement is unavailable; markers retained\./);
});

test('overview displays admission HOLD, escapes reasons and treats missing state as unknown', async () => {
    const {S, requests} = fixture();
    const panel = S.views.overview.factory('pve01');
    panel.afterrender();
    requests[0].resolve({data: {node: 'pve01', job_admission: {schema: 1, state: 'held', changes_allowed: false, reasons: ['<unsafe>']}}});
    await flush();
    assert.match(panel.html, /Change admission held or unconfirmed/);
    assert.match(panel.html, /&lt;unsafe&gt;/);
    assert.doesNotMatch(panel.html, /<unsafe>/);
    panel.tbar[0].handler();
    requests[1].resolve({data: {node: 'pve01', job_admission: {schema: 1, state: 'clear', changes_allowed: true}}});
    await flush();
    assert.doesNotMatch(panel.html, /Change admission held or unconfirmed/);
});

test('overview shows server reasons and job codes in the language of the user', async () => {
    const {S, requests} = fixture('ru');
    const panel = S.views.overview.factory('pve01');
    panel.afterrender();
    requests[0].resolve({data: {node: 'pve01', reboot_required: true, attention_required: true,
        reboot_reasons: ['Preflight changes require a host reboot.', '01:00.0: vendor text'],
        attention_reasons: ['Boot restore service: failed'],
        job_admission: {schema: 1, state: 'held', changes_allowed: false, reasons: ['unresolved-jobs']}}});
    await flush();
    assert.match(panel.html, /<li>Изменения предварительной проверки вступят в силу после перезагрузки узла\.<\/li>/);
    assert.match(panel.html, /<li>Служба восстановления при загрузке: failed<\/li>/);
    assert.match(panel.html, /<li>Результат некоторых заданий не подтверждён\.<\/li>/);
    // A message nobody translated stays as the server wrote it.
    assert.match(panel.html, /<li>01:00\.0: vendor text<\/li>/);
});

test('overview explains each state of the restore service', async () => {
    const expected = {completed: 'OK', failed: 'Needs attention', unconfirmed: 'Has not run yet', unknown: 'Unknown'};
    for (const [observation, word] of Object.entries(expected)) {
        const {S, requests} = fixture(), panel = S.views.overview.factory('pve01');
        panel.afterrender();
        requests[0].resolve({data: {node: 'pve01', manual_recovery_required: true,
            restore: {service: {observation, ok: observation === 'completed'}, runtime_drift: []}}});
        await flush();
        assert.match(panel.html, new RegExp('Boot restore</span><strong>' + word + '</strong>'));
        assert.equal(/has not finished a run/.test(panel.html), observation === 'unconfirmed');
        assert.match(panel.html, /Manual recovery required — do not reboot/);
    }
});

test('the VM tab offers the source code to users without node access', () => {
    const tab = fs.readFileSync(path.join(src, '36-vm-sriov.js'), 'utf8');
    assert.match(tab, /tbar: .*'->', window\.PVEToolkit\.sourceButton\(\)\]/);
    assert.ok(generated.includes(tab));
});
const restore = fs.readFileSync(path.join(src, '31-restore.js'), 'utf8');
function restoreScope() {
    const desired = {pci:'01:00.0', iface_hint:'eth0', vf_count:1,
        mac_prefix:'02:01:02:03:04', reset_vfs:true};
    return {node:'pve01',operation:'persisted-vf-restore',desired:[desired],vmids:[],
        rows:[{pci:desired.pci,iface:'eth0',current_vfs:1,desired_vfs:1,max_vfs:8,
            observed_macs:{'0':'02:01:02:03:04:00'},mac_drift:false,changed:false,
            blocked:false,reason:'',vfs:['01:00.1'],owners:[]}]};
}
function restoreValidator() {
    const S = {};
    vm.runInNewContext(restore, {window:{SRIOV:S},gettext:x=>x});
    return S.persistedRestore.validScope;
}
test('restore plan admits reviewed same-count MAC drift but not false claims', () => {
    const valid = restoreValidator(), scope = restoreScope(), row = scope.rows[0];
    assert.equal(valid(scope,'pve01'),true);
    row.observed_macs['0']='02:00:00:00:00:00';
    assert.equal(valid(scope,'pve01'),false);
    row.mac_drift=true; row.changed=true;
    assert.equal(valid(scope,'pve01'),true);
    row.owners=[{pci:'01:00.1',vmid:101,name:'vm',lock:'',hostpci:'hostpci0',status:'running'}];
    assert.equal(valid(scope,'pve01'),false);
    row.blocked=true;
    assert.equal(valid(scope,'pve01'),true);
});
test('restore plan rejects absent, malformed or wrong-index MAC evidence', () => {
    const valid = restoreValidator();
    for (const macs of [undefined, [], {}, {'1':'02:01:02:03:04:00'}, {'0':'bad'}]) {
        const scope = restoreScope(); scope.rows[0].observed_macs=macs;
        assert.equal(valid(scope,'pve01'),false);
    }
    assert.ok(generated.includes(restore));
});

// Shared helpers of the SR-IOV pages, run in Russian.
function sharedHelpers() {
    const core = fs.readFileSync(path.join(src, '00-core.js'), 'utf8');
    const start = core.indexOf('    S.errorText = '), end = core.indexOf('    S.errorPanel = ');
    const context = vm.createContext({window: {}, S: {}, gettext: x => x, Proxmox: {defaultLang: 'ru'}});
    vm.runInContext(i18n, context);
    vm.runInContext('function pvetkGettext(text) { return PVEToolkitI18n.translate(text); }\n'
        + core.slice(start, end), context);
    return context.S;
}

test('a reviewed plan is the same when only the order of its fields differs', () => {
    const S = sharedHelpers();
    assert.equal(S.sameData({a: 1, rows: [{x: 1, y: {p: 2, q: 3}}]},
        {rows: [{y: {q: 3, p: 2}, x: 1}], a: 1}), true);
    assert.equal(S.sameData({rows: [{x: 1}]}, {rows: [{x: 2}]}), false);
    assert.equal(S.sameData({rows: [1, 2]}, {rows: [2, 1]}), false);
    assert.equal(S.sameData({a: 1}, {a: 1, b: null}), false);
    ['31-restore.js', '40-preflight.js', '55-backups.js'].forEach(name =>
        assert.doesNotMatch(fs.readFileSync(path.join(src, name), 'utf8'), /JSON\.stringify/, name));
});

test('server messages are translated with and without the final line break', () => {
    const S = sharedHelpers();
    const text = 'PCI mapping net0 has no device on this node, but a VM uses it. '
        + 'The owners of the VFs are unknown until the mapping or the VM is corrected.';
    [text, text + '\n'].forEach(message =>
        assert.match(S.errorText(new Error(message)), /^Сопоставление PCI net0 /));
    assert.equal(S.errorText(new Error('Unlisted text')), 'Unlisted text');
    assert.match(S.errorText(new Error('PVE Toolkit: Old performance job records: /var/tmp/old. '
        + 'Check that no old job runs, then move this folder away.\n')), /^Записи старых заданий производительности: \/var\/tmp\/old\./);
    assert.equal(S.errorText(new Error('PVE Toolkit: Unlisted text')), 'PVE Toolkit: Unlisted text');
    assert.notEqual(S.operationName('adapter-apply'), 'adapter-apply');
    assert.equal(S.operationName('something-new'), 'something-new');
});
