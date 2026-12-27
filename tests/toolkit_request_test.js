/* Shared native API helper: every module call goes to /nodes/{node}/toolkit/. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const root = path.join(__dirname, '../source/pve9');
const core = require('./core_ui_source');
const vnvmeCore = fs.readFileSync(path.join(root,
    'pve-toolkit-vnvme/usr/lib/pve-toolkit-vnvme/pve-integration/src/00-core.js'), 'utf8');
const sriovApi = fs.readFileSync(path.join(root,
    'pve-toolkit-sriov/usr/lib/pve-toolkit-sriov/pve-integration/src/10-api.js'), 'utf8');

// Load Core with a fake API2Request that records every call.
function fixture() {
    const requests = [];
    const window = {setTimeout() {}, clearTimeout() {}};
    const deferred = [];
    const Ext = {define() {}, defer: run => deferred.push(run), isArray: Array.isArray, Array: {each: (rows, run) => rows.forEach(run)}, Object: {each(object, fn) { Object.keys(object).forEach(k => fn(k, object[k])); }}};
    const context = vm.createContext({window, Ext, gettext: v => v,
        Proxmox: {Utils: {API2Request: r => requests.push(r)}}});
    vm.runInContext(core, context);
    return {S: Object.assign(window.PVEToolkit, {deferred}), requests, context, window};
}

test('module call uses the native node path and form fields', async () => {
    const {S, requests} = fixture();
    const promise = S.toolkitRequest('pve 1', 'sriov/vms/101/sriov/plan', 'POST',
        {vf_pcis: ['0000:01:00.1', '0000:01:00.2'], dry: true, reset: false, empty: ''});
    const request = requests[0];
    assert.equal(request.url, '/nodes/pve%201/toolkit/sriov/vms/101/sriov/plan');
    assert.equal(request.method, 'POST');
    assert.deepEqual({...request.params}, {vf_pcis: '0000:01:00.1,0000:01:00.2', dry: 1, reset: 0});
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

test('failure tells a timeout of the browser', async () => {
    const {S, requests} = fixture();
    const promise = S.toolkitRequest('pve1', 'sriov/status');
    requests[0].failure({status: 0, statusText: 'communication failure', response: {timedout: true}});
    await assert.rejects(promise, error => S.failure(error, '').reason === 'timeout');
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

// The same page with a clock that the test moves by hand. "waits" are the
// pauses before a call is repeated, "guards" the limits for a missing answer.
function busyFixture() {
    const page = fixture();
    const waits = [], guards = [];
    page.window.setTimeout = (run, delay) => {
        (delay > 3000 ? guards : waits).push({run, delay});
    };
    return {...page, waits, guards};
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

// Start reads of one node from several views and return their short names.
function startReads(S, node, count) {
    const answered = [];
    for (let number = 0; number < count; number += 1) {
        S.api(node, 'read-' + number, 'GET', {}, () => answered.push(number), () => answered.push(-number));
    }
    return answered;
}
const lastPart = request => request.url.split('/').at(-1);

test('reads of all views share one queue for each node', () => {
    const {S, requests} = fixture();
    const answered = startReads(S, 'pve1', 6);
    assert.deepEqual(requests.map(lastPart), ['read-0', 'read-1', 'read-2', 'read-3']);
    requests[2].success({result: {data: {}}});
    assert.equal(lastPart(requests[4]), 'read-4');
    requests[0].failure({status: 500, result: {}});
    assert.equal(lastPart(requests[5]), 'read-5');
    requests.slice(3).forEach(request => request.success({result: {data: {}}}));
    assert.deepEqual(answered, [2, -0, 3, 4, 5]);
});

test('another node and changes do not wait for the reads', () => {
    const {S, requests} = fixture();
    startReads(S, 'pve1', 5);
    S.api('pve2', 'modules', 'GET', {});
    S.api('pve1', 'performance-job-cancel', 'POST', {});
    assert.deepEqual(requests.slice(4).map(lastPart), ['modules', 'performance-job-cancel']);
});

test('a node may have the name of a built-in object member', () => {
    const {S, requests} = fixture();
    S.loadInventory('constructor', () => {}, () => {});
    startReads(S, 'constructor', 4);
    startReads(S, 'pve1', 1);
    assert.equal(requests[0].url, '/nodes/constructor/toolkit/modules');
    assert.equal(requests.length, 5);
    requests[1].success({result: {data: {}}});
    assert.equal(lastPart(requests[5]), 'read-3');
});

test('a late second answer to a refused attempt is ignored', () => {
    const {S, requests, waits} = busyFixture();
    const answered = startReads(S, 'pve1', 6);
    requests[0].failure(BUSY);
    waits[0].run();
    requests[0].success({result: {data: {}}});
    assert.deepEqual(answered, []);
    assert.equal(requests.length, 5);
    requests[4].success({result: {data: {}}});
    assert.deepEqual(answered, [0]);
    assert.equal(requests.length, 6);
    assert.equal(S.nodeReads.pve1.running, 4);
});

test('a refused read keeps its place until it is answered', () => {
    const {S, requests, waits} = busyFixture();
    startReads(S, 'pve1', 5);
    requests[0].failure(BUSY);
    assert.equal(requests.length, 4);
    waits[0].run();
    assert.equal(lastPart(requests[4]), 'read-0');
    requests[4].success({result: {data: {}}});
    assert.equal(lastPart(requests[5]), 'read-4');
});

test('a read without a usable answer fails and gives its place back once', () => {
    const {S, requests, guards} = busyFixture();
    const failures = [];
    S.api('pve1', 'modules', 'GET', {}, () => assert.fail(), response => failures.push(response));
    startReads(S, 'pve1', 6);
    assert.equal(guards[0].delay, 35000);
    guards[0].run();
    assert.equal(S.apiErrorMessage(failures[0]), 'Invalid server response');
    assert.equal(requests.length, 5);
    requests[0].success({result: {data: {}}});
    assert.equal(requests.length, 5);
    assert.equal(failures.length, 1);
});

test('Virtual NVMe pages use the shared queue', () => {
    const {window, requests, context} = fixture();
    vm.runInContext(vnvmeCore, context);
    const V = window.PVEToolkitVirtualNVMe;
    for (let number = 0; number < 5; number += 1) {
        V.request({url: V.apiUrl('pve1', 'layout'), method: 'GET', failure() {}, success() {}});
    }
    assert.equal(requests.length, 4);
});

test('a cluster read without a usable answer ends for all views, and the next one starts', () => {
    const {S, requests, guards} = busyFixture();
    const ended = [];
    const read = name => S.loadClusterNodeStates(() => ended.push(name + ' ok'), () => ended.push(name + ' failed'), true);
    read('first');
    read('second');
    assert.deepEqual([requests.length, guards[0].delay], [1, 35000]);
    guards[0].run();
    guards[0].run();
    assert.deepEqual(ended, ['first failed', 'second failed']);
    read('third');
    assert.equal(requests.length, 2);
    // The lost answer arrives after all: nobody waits for it any more.
    requests[0].success({result: {data: [{node: 'late', type: 'node', status: 'online'}]}});
    assert.equal(S.clusterNodeRows.length, 0);
    requests[1].success({result: {data: [{node: 'pve1', type: 'node', status: 'online'}]}});
    assert.deepEqual([ended.at(-1), S.clusterNodeRows[0].node], ['third ok', 'pve1']);
});

// Ask for the module list of one node; "seen" gets the version or "failed".
function readModules(S, seen, force) {
    S.loadInventory('pve1', (map, data) => seen.push(data.core_version), () => seen.push('failed'), force);
}
const modules = version => ({result: {data: {core_version: version, modules: []}}});

test('a forgotten module list is never shown, whichever answer comes first', () => {
    for (const order of [[0, 1], [1, 0]]) {
        const {S, requests} = fixture();
        const seen = [];
        readModules(S, seen);
        S.invalidateModuleInventory(order[0] ? 'pve1' : undefined);
        readModules(S, seen, true);
        assert.equal(requests.length, 2);
        order.forEach(index => requests[index].success(modules(['old', 'new'][index])));
        // The view that asked first may get the new list from the cache.
        S.deferred.splice(0).forEach(run => run());
        assert.deepEqual([seen, S.moduleInventoryData.pve1.core_version], [['new', 'new'], 'new']);
    }
});

test('a late module list does not hide that the permission was lost', () => {
    const {S, requests} = fixture();
    const seen = [];
    readModules(S, seen);
    S.invalidateModuleInventory();
    readModules(S, seen, true);
    requests[1].failure({status: 403});
    requests[0].success(modules('old'));
    requests[2].failure({status: 403});
    assert.deepEqual([seen, Object.keys(S.moduleInventoryData)], [['failed', 'failed'], []]);
});

test('a list forgotten before the view got it from the cache is read again', () => {
    const {S, requests} = fixture();
    const seen = [];
    readModules(S, seen);
    requests[0].success(modules('old'));
    readModules(S, seen);
    S.invalidateModuleInventory('pve1');
    S.deferred.shift()();
    assert.equal(requests.length, 2);
    requests[1].success(modules('new'));
    assert.deepEqual(seen, ['old', 'new']);
    // After the clock of the computer was set back the list is not kept.
    S.moduleInventoryAt.pve1 += 3600000;
    readModules(S, seen);
    assert.equal(requests.length, 3);
});
