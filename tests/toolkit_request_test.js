/* Shared native API helper: every module call goes to /nodes/{node}/toolkit/. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const root = path.join(__dirname, '../source/pve9');
const core = fs.readFileSync(path.join(root, 'pve-toolkit-core/usr/share/pve-toolkit/ui/suite-core.js'), 'utf8');
const sriovApi = fs.readFileSync(path.join(root,
    'pve-toolkit-sriov/usr/lib/pve-toolkit-sriov/pve-integration/src/10-api.js'), 'utf8');

// Load Core with a fake API2Request that records every call.
function fixture() {
    const requests = [];
    const window = {};
    const Ext = {define() {}, Object: {each(object, fn) { Object.keys(object).forEach(k => fn(k, object[k])); }}};
    const context = vm.createContext({window, Ext, gettext: v => v,
        Proxmox: {Utils: {API2Request: r => requests.push(r)}}});
    vm.runInContext(core, context);
    return {S: window.PVEToolkit, requests, context, window};
}

test('module call uses the native node path and form fields', async () => {
    const {S, requests} = fixture();
    const promise = S.toolkitRequest('pve 1', 'sriov/vms/101/sriov/plan', 'POST',
        {vf_pcis: ['0000:01:00.1', '0000:01:00.2'], dry: true, empty: ''});
    const request = requests[0];
    assert.equal(request.url, '/nodes/pve%201/toolkit/sriov/vms/101/sriov/plan');
    assert.equal(request.method, 'POST');
    assert.deepEqual({...request.params}, {vf_pcis: '0000:01:00.1,0000:01:00.2', dry: true});
    request.success({result: {data: {data: {ok: 1}, confirm_token: 'abc'}}});
    assert.deepEqual({...(await promise)}, {data: {ok: 1}, confirm_token: 'abc'});
});

test('answer without data member is rejected as invalid', async () => {
    const {S, requests} = fixture();
    const promise = S.toolkitRequest('pve1', 'sriov/status');
    requests[0].success({result: {data: {status: 'ok'}}});
    await assert.rejects(promise, error => error.code === 'invalid_response' && error.node === 'pve1');
});

test('failure keeps HTTP status and native message', async () => {
    const {S, requests} = fixture();
    const promise = S.toolkitRequest('pve1', 'timesync/status');
    requests[0].failure({status: 503, result: {message: 'Toolkit service is not running on this node\n'}});
    await assert.rejects(promise, error => error.status === 503 && /not running/.test(error.message));
});

test('SR-IOV pages call the shared helper below toolkit/sriov', async () => {
    const {window, requests, context} = fixture();
    vm.runInContext(sriovApi, context);
    const promise = window.SRIOV.api.get('pve1', '/adapters');
    assert.equal(requests[0].url, '/nodes/pve1/toolkit/sriov/adapters');
    requests[0].success({result: {data: {data: []}}});
    assert.deepEqual({...(await promise)}, {data: []});
});

test('legacy endpoint names are gone from Core', () => {
    assert.ok(!core.includes("'/scan/'"));
    assert.ok(!core.includes("'pve-toolkit-modules'"));
});

// The answer of a busy node, like limited() in Bridge.pm sends it.
const BUSY = {status: 200, result: {success: 0, status: 503,
    message: 'This node is busy with other Toolkit requests; nothing was started. Try again in a few seconds.'}};

// The same page with a clock that the test moves by hand.
function busyFixture() {
    const page = fixture();
    const waits = [];
    page.window.setTimeout = (run, delay) => { waits.push({run, delay}); };
    return {...page, waits};
}

test('a call refused by a busy node is sent again', async () => {
    const {S, requests, waits} = busyFixture();
    const promise = S.toolkitRequest('pve1', 'timesync/status');
    requests[0].failure(BUSY);
    assert.ok(waits[0].delay >= 1000 && waits[0].delay <= 3000);
    waits[0].run();
    assert.equal(requests[1].url, requests[0].url);
    requests[1].success({result: {data: {data: 1}}});
    assert.deepEqual({...(await promise)}, {data: 1});
});

test('a node that stays busy is reported after two more attempts', () => {
    const {S, requests, waits} = busyFixture();
    const failures = [];
    S.api('pve1', 'ups', 'GET', {}, null, response => failures.push(response));
    requests[0].failure(BUSY);
    waits[0].run();
    requests[1].failure(BUSY);
    waits[1].run();
    assert.equal(failures.length, 0);
    requests[2].failure(BUSY);
    assert.deepEqual(failures, [BUSY]);
    assert.equal(waits.length, 2);
});

test('other errors are not repeated', () => {
    const {S, requests, waits} = busyFixture();
    const failures = [];
    for (const [status, message] of [[503, 'Toolkit service is not running on this node'],
        [504, 'Toolkit service did not answer in time'], [596, 'Broken pipe'], [500, BUSY.result.message]]) {
        S.api('pve1', 'sriov/apply', 'POST', {}, null, response => failures.push(response));
        requests.at(-1).failure({status, result: {message}});
    }
    assert.equal(failures.length, 4);
    assert.equal(waits.length, 0);
});

test('the page knows the message of Bridge.pm', () => {
    const bridge = fs.readFileSync(path.join(root,
        'pve-toolkit-core/usr/share/perl5/PVE/PVEToolkit/Bridge.pm'), 'utf8');
    assert.ok(bridge.includes(BUSY.result.message));
});
