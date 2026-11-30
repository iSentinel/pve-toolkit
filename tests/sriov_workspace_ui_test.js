/* Offline tests for the SR-IOV workspace and its observation boundary. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const root = path.join(__dirname, '../source/pve9');
const src = path.join(root, 'pve-toolkit-sriov/usr/lib/pve-toolkit-sriov/pve-integration/src');
const overview = fs.readFileSync(path.join(src, '20-overview.js'), 'utf8');
const grouped = fs.readFileSync(path.join(src, '70-grouped.js'), 'utf8');
const generated = fs.readFileSync(path.join(root, 'pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit.js'), 'utf8');
function fixture() {
    const requests = [];
    const S = {views: {}, errorPanel: message => ({error: message}), errorText: error => error.message,
        api: {get: (node, route) => new Promise((resolve, reject) => requests.push({node, route, resolve, reject}))}};
    const Ext = {String: {htmlEncode: value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')},
        create: (type, config) => {
            const button = {disabled: true, setDisabled: value => { button.disabled = value; }};
            return Object.assign(config, {button, on: (event, handler) => { config[event] = handler; },
                down: () => button, setLoading: value => { config.loading = value; },
                update: html => { config.html = html; }});
        }};
    const context = vm.createContext({window: {SRIOV: S}, gettext: x => x, Ext});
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
    assert.match(panel.html, /Invalid server response/);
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
