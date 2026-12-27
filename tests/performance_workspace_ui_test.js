/* Test the performance workspace contract without starting a host job. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const i18n = require('./i18n_runtime');
const status = require('./status_runtime');
const asset = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit-pve-performance.js');
const source = fs.readFileSync(asset, 'utf8');
function fixture(core = {}) {
    const classes = {};
    const requests = [];
    const S = {...core, escape: text => text, api: (...args) => requests.push(args)};
    vm.runInNewContext(i18n + source, {window: {PVEToolkit: S}, gettext: x => x,
        Ext: {define: (name, config) => { classes[name] = config; }, apply: Object.assign,
            Array: {each: (rows, run) => rows.forEach(run), filter: (rows, run) => rows.filter(run), some: (rows, run) => rows.some(run)}}});
    return {S, classes, requests};
}
test('passive observations and explicit measurements have separate sections', () => {
    const {S, requests} = fixture();
    const groups = S.performanceWorkspace('pve01');
    assert.equal(groups[0].itemId, 'observations');
    assert.equal(groups[1].itemId, 'measurements');
    assert.equal(groups[0].items.map(p => p.itemId).join(','), 'resources,network');
    assert.equal(groups[1].items.map(p => p.itemId).join(','), 'disk-usage,pveperf,iperf3,rdma');
    assert.ok(groups.every(g => g.deferredRender && g.items.every(p => p.nodename === 'pve01')));
    assert.match(groups[1].dockedItems[0].html, /explicit initiation/);
    assert.equal(requests.length, 0);
});
// The Network page with a list of answers instead of the nodes.
function networkPage() {
    const core = status(), {S, classes} = fixture(core), answers = [], tables = {};
    S.loadPerformanceNetwork = (ok, fail) => answers.push({ok, fail});
    const table = name => ({store: {removeAll() { tables[name] = []; }, loadData(rows) { tables[name] = rows; }}});
    const page = Object.assign({}, classes['PVEToolkit.Network'], {request: 0, setLoading() {}, note: {update(html) { this.html = html; }},
        nodes: table('nodes'), links: table('links'), rdma: table('rdma')});
    page.reload(false);
    return {page, core, answers, tables, note: () => page.note.html};
}
const netRow = (node, state) => ({node, status: state, reason: '', links: [], rdma_interfaces: []});
test('the network page tells partial data from no data at all', () => {
    for (const [states, word] of [[['Available', 'Available'], 'Available'], [['Available', 'Unavailable'], 'Partial'],
        [['Partial'], 'Partial'], [['Unavailable', 'Unknown'], 'Unavailable'], [[], 'Unknown']]) {
        const {answers, note} = networkPage();
        answers[0].ok(states.map((state, i) => netRow('pve0' + i, state)));
        assert.match(note(), new RegExp('· ' + word + '</div>$'));
    }
});
test('the network page names the reason of a failure and marks old data', () => {
    const {page, core, answers, note} = networkPage();
    answers[0].fail({status: 403});
    assert.match(note(), /pvetk-suite-status-info">You have no permission/);
    page.reload(true); answers[1].ok([netRow('pve01', 'Available')]);
    assert.equal(core.timers.size, 1);
    [...core.timers.values()][0]();
    assert.match(note(), /pvetk-suite-status-warning">Stale snapshot/);
    page.reload(true); assert.match(note(), /Loading/);
    assert.equal(core.timers.size, 0);
});
test('filesystem analysis does not offer inherited deletion operations', () => {
    const {classes} = fixture();
    const disk = classes['PVEToolkit.DiskUsage'];
    assert.equal(typeof disk.runScan, 'function');
    assert.equal(disk.previewCleanup, undefined);
    assert.equal(disk.applyCleanup, undefined);
    assert.doesNotMatch(disk.initComponent.toString(), /cleanup|delete/i);
    assert.doesNotMatch(source, /performance-disk-cleanup|cleanupUnverified/);
});

test('an incomplete disk scan names its reasons', () => {
    const disk = fixture().classes['PVEToolkit.DiskUsage'];
    assert.equal(disk.missingText({truncated: false, skipped: 0, links_truncated: false}), '');
    assert.equal(disk.missingText({truncated: true, skipped: 3, links_truncated: true}),
        'the scan stopped at its limit of entries, 3 entries could not be read, some files with several names may be counted twice');
    // An older package does not report what it could not read.
    assert.match(disk.missingText({truncated: false}), /does not report/);
});

// These tests exercise callbacks without any network, clock or host workload.
const job = 'a'.repeat(32);
function jobFixture() {
    const classes = {}, requests = [], deferred = [], messages = [], results = [], failures = [];
    let now = 0;
    const S = {escape: String, alive: p => !p.destroyed, api: (...args) => requests.push(args)};
    vm.runInNewContext(i18n + source, {window: {PVEToolkit: S}, gettext: x => x,
        performance: {now: () => now}, Ext: {define: (name, config) => { classes[name] = config; },
            defer: callback => deferred.push(callback), Array: {unique: x => [...new Set(x)], every: (a, f) => a.every(f), each: (a, f) => a.forEach(f)}}});
    const panel = {jobKind: 'pveperf', jobWait: 1000, request: 0,
        permissionScope: '["pve01"]', permissionAt: 0, permissionPending: false,
        permissionRows: {pve01: {status: 'Available', actions: {cancel: true, job_status: true}}},
        node: {getValue: () => 'pve01', setDisabled() {}},
        invalidate() { this.request++; }, renderResult: (data, id) => results.push({data, id}),
        note: {update: value => messages.push(value)}, cancelBtn: {setDisabled(value) { this.disabled = value; }}};
    const start = () => S.pollPerformanceJob(panel, 'pve01', job, 1000,
        data => results.push(data), reason => failures.push(reason));
    const next = () => deferred.shift()();
    const state = (fields = {}) => ({schema: 'pve-toolkit/performance-job/1',
        node: 'pve01', job, kind: 'pveperf', status: 'running', ok: true, ...fields});
    return {S, classes, requests, deferred, panel, messages, results, failures,
        start, next, state, advance: ms => { now += ms; }};
}
test('paired run handler refuses both halves even if called directly', () => {
    const f = jobFixture();
    const panel = {...f.panel, testBtn: f.panel.cancelBtn};
    f.classes['PVEToolkit.Benchmark'].runTest.call(panel);
    assert.equal(panel.testBtn.disabled, true);
    assert.match(f.messages[0], /listener lifecycle/);
    assert.equal(f.requests.length, 0);
    assert.doesNotMatch(source, /meRoute\(|listenerJob|listenerEndpoint/);
});
test('detachment and late responses do not cancel work', () => {
    const f = jobFixture();
    f.start(); f.next();
    assert.equal(f.requests[0][2], 'GET');
    f.S.detachPerformanceJob(f.panel);
    f.panel.destroyed = true;
    f.requests[0][4](f.state({status: 'complete', result: {}}));
    f.start();
    assert.equal(f.requests.length, 1);
    assert.equal(f.deferred.length, 0);
    assert.equal(f.results.length, 0);
});
test('polling failure and timeout are observations, not cancellation', () => {
    for (const timeout of [false, true]) {
        const f = jobFixture();
        f.start();
        if (timeout) { f.advance(1001); f.next(); }
        else { f.next(); f.requests[0][5]({}); }
        assert.match(f.failures[0], /outcome unknown.*no automatic cancellation/i);
        assert.ok(f.requests.every(r => r[2] === 'GET'));
        assert.match(f.failures[0], new RegExp(job));
    }
});
test('wrong scope, malformed result and observation-only error never complete', () => {
    for (const fields of [{node: 'other'}, {job: 'b'.repeat(32)}, {schema: 2},
        {status: 'complete', result: null}, {status: 'error', observation_only: true}]) {
        const f = jobFixture();
        f.start(); f.next(); f.requests[0][4](f.state(fields));
        assert.equal(f.results.length, 0);
        assert.match(f.failures[0], /outcome unknown/);
        assert.equal(f.requests.length, 1);
    }
});
test('one valid terminal result and duplicate callback suppression', () => {
    const f = jobFixture();
    f.start(); f.next();
    f.requests[0][4](f.state()); f.requests[0][5]({});
    assert.equal(f.deferred.length, 1);
    f.next(); f.requests[1][4](f.state({status: 'complete', result: {ok: true, path: '/', metrics: [{value: 0}], raw: ''}}));
    f.requests[1][4](f.state({status: 'complete', result: {ok: true, path: '/', metrics: [{value: 1}], raw: ''}}));
    assert.deepEqual(f.results, [{ok: true, path: '/', metrics: [{value: 0}], raw: ''}]);
    assert.equal(f.failures.length, 0);
});
test('only explicit cancel sends one POST and detachment ignores its callback', () => {
    const f = jobFixture();
    f.start(); f.S.cancelPerformanceJob(f.panel);
    assert.equal(f.requests.length, 0);
    f.next(); f.requests[0][4](f.state());
    f.S.cancelPerformanceJob(f.panel); f.S.cancelPerformanceJob(f.panel);
    assert.equal(f.requests.length, 2);
    assert.equal(f.requests[1][2], 'POST');
    assert.equal(f.requests[1][3].job, job);
    const count = f.messages.length;
    f.S.detachPerformanceJob(f.panel);
    f.requests[1][4]({});
    assert.equal(f.messages.length, count);
});

test('reattachment observes an existing job using only GET and reports original path', () => {
    const f = jobFixture();
    assert.equal(f.S.observeExistingPerformanceJob(f.panel, 'pve01', 0, job), true);
    assert.equal(f.panel.running, true);
    assert.equal(f.panel.cancelBtn.disabled, true);
    f.next();
    assert.equal(f.requests[0][2], 'GET');
    const data = {ok: true, path: '/original', metrics: [], raw: ''};
    f.requests[0][4](f.state({status: 'complete', result: data}));
    assert.equal(f.panel.running, false);
    assert.deepEqual(f.results, [{data, id: job}]);
    assert.equal(f.requests.length, 1);
});
test('reattachment rejects malformed id, changed context and stale permission', () => {
    for (const [node, generation, id, elapsed] of [['pve01', 0, 'bad', 0],
        ['pve02', 0, job, 0], ['pve01', 1, job, 0], ['pve01', 0, job, 15001]]) {
        const f = jobFixture(); f.advance(elapsed);
        assert.equal(f.S.observeExistingPerformanceJob(f.panel, node, generation, id), false);
        assert.equal(f.requests.length, 0);
        assert.equal(f.deferred.length, 0);
    }
});
test('wrong job kind never renders data or permits cancellation', () => {
    const f = jobFixture();
    f.S.observeExistingPerformanceJob(f.panel, 'pve01', 0, job); f.next();
    f.requests[0][4](f.state({kind: 'disk-usage'}));
    f.S.cancelPerformanceJob(f.panel);
    assert.equal(f.results.length, 0);
    assert.equal(f.requests.length, 1);
    assert.match(f.messages.at(-1), /outcome unknown/);
});
test('malformed completed result is not rendered', () => {
    const f = jobFixture(); f.start(); f.next();
    f.requests[0][4](f.state({status: 'complete', result: {ok: true, path: '/', metrics: {}}}));
    assert.equal(f.results.length, 0);
    assert.match(f.failures[0], /outcome unknown/);
});
