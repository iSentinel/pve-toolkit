/* The status format of all pages: problem, missing data and age of the data. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const status = require('./status_runtime');
const russian = JSON.parse(fs.readFileSync(path.join(__dirname,
    '../source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/i18n-ru.json'), 'utf8'));

test('only complete data without a problem is healthy', () => {
    const {overallState} = status();
    const states = ['ok', 'warning', 'critical', 'other', undefined].map(severity =>
        ['complete', 'partial', 'none', undefined].map(coverage => overallState(severity, coverage)));
    assert.deepEqual(states, [
        ['Healthy', 'Partial', 'Unknown', 'Unknown'],
        ['Action required', 'Action required', 'Unknown', 'Unknown'],
        ['Degraded', 'Degraded', 'Degraded', 'Degraded'],
        ['Unknown', 'Partial', 'Unknown', 'Unknown'],
        ['Unknown', 'Partial', 'Unknown', 'Unknown'],
    ]);
});

test('a failed request names its reason, also when PVE hides the status in the answer', () => {
    const {failure} = status();
    const cases = [
        [{status: 403}, 'forbidden', 'info'],
        [{status: 401}, 'forbidden', 'info'],
        [{status: 200, result: {success: 0, status: 403, message: 'denied'}}, 'forbidden', 'info'],
        [{status: 0, timedout: true}, 'timeout', 'warning'],
        [{response: {status: 0, timedout: true}}, 'timeout', 'warning'],
        [{status: 596}, 'timeout', 'warning'],
        [{status: 504}, 'timeout', 'warning'],
        [{status: 595}, 'unreachable', 'warning'],
        [{status: 500, htmlStatus: 'broken'}, 'failed', 'error'],
        [undefined, 'failed', 'error'],
    ];
    for (const [response, reason, kind] of cases) {
        const found = failure(response, 'fallback');
        assert.deepEqual([found.reason, found.kind], [reason, kind], JSON.stringify(response));
        assert.ok(found.text);
        if (reason !== 'failed') {assert.ok(russian[found.text], found.text);}
    }
    assert.equal(failure(undefined, 'fallback').text, 'fallback');
});

test('data is fresh only for a limited time, and no data is never fresh', () => {
    const {isFresh} = status();
    assert.equal(isFresh(performance.now(), 1000), true);
    assert.equal(isFresh(performance.now() - 1001, 1000), false);
    assert.equal(isFresh(null, 1000), false);
});

test('a page is marked once, only while it shows data and is open', () => {
    const {staleTimer, timers} = status();
    const panel = {};
    let marked = 0;
    const shown = staleTimer(panel, () => {marked += 1;});
    shown(true);
    shown(true);
    assert.equal(timers.size, 1);
    shown(false);
    assert.equal(timers.size, 0);
    shown(true);
    [...timers.values()][0]();
    assert.equal(marked, 1);
    panel.destroyed = true;
    [...timers.values()][0]();
    assert.equal(marked, 1);
});
