/* Verify view configuration without registering a module in Proxmox. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const window = {setTimeout, clearTimeout};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../addons/ups/pve-toolkit-ups/usr/share/pve-manager/js/pve-toolkit-ups.js'),
    'utf8'), {window});
const view = data => window.upsHistoryView(data, x => x,
    x => x.replaceAll('<', '&lt;'));

function fixture() {
    return {
        schema: 'ups-history-v1', recent_sample: false,
        diagnostics: {maintenance_allowed: false, shutdown_allowed: false,
            findings: ['unavailable']},
        samples: [
            {time: '2026-01-01T00:00:00Z', source: 'simulator',
                snapshot: {mode: 'battery', flags: ['OB'], input_volts: 0}, events: []},
            {time: '2026-01-01T00:01:00Z', source: 'simulator',
                snapshot: null, events: ['unavailable']},
        ],
    };
}

test('three static tabs, newest first, missing and zero distinct', () => {
    const tabs = view(fixture()).items;
    assert.equal(tabs.length, 3);
    assert.equal(tabs[0].store.data[2].value, 'No');
    assert.equal(tabs[1].store.data[0].mode, 'Unavailable');
    assert.equal(tabs[2].store.data.length, 1);
    const column = tabs[1].columns.find(c => c.dataIndex === 'input');
    assert.equal(column.renderer(0), '0');
    assert.equal(column.renderer(null), '—');
    assert.equal(column.renderer('<tag>'), '&lt;tag>');
});

test('invalid or mixed reports are rejected', () => {
    for (const change of [
        data => { data.samples.reverse(); },
        data => { data.samples[1].source = 'nut:lab'; },
        data => { data.diagnostics.shutdown_allowed = true; },
        data => { data.samples = []; },
        data => { data.schema = 'unknown'; },
    ]) {
        const report = fixture();
        change(report);
        assert.throws(() => view(report));
    }
});

test('stale driver reason is visible even on repeated missing rows', () => {
    const report = fixture();
    report.samples[1].error = 'driver_stale';
    report.samples[1].events = [];
    const tabs = view(report).items;
    assert.equal(tabs[1].store.data[0].reason, 'driver stale');
    assert.equal(tabs[0].store.data[3].value, 'Unverified');
});

function live(node) {
    const report = fixture();
    report.node = node;
    report.recent_sample = true;
    report.samples.pop();
    report.samples[0].source = 'nut:lab';
    report.samples[0].time = new Date(Date.now() - 1000).toISOString();
    return report;
}

test('late responses cannot replace another node or a cleared panel', async () => {
    let resolve;
    const pending = new Promise(done => { resolve = done; });
    const read = node => node === 'a' ? pending : live(node);
    const log = [];
    const ui = window.upsHistoryController(read, x => log.push(x), String, String);
    const first = ui.refresh('a', 'lab');
    assert.equal(await ui.refresh('b', 'lab'), true);
    assert.equal(log.at(-1).xtype, 'tabpanel');
    ui.clear();
    resolve(live('a'));
    assert.equal(await first, false);
    assert.equal(log.at(-1), null);
});

test('refusal, future time and device mismatch clear the previous report', async () => {
    for (const read of [
        () => { throw new Error('Access denied'); },
        () => live('other'),
        () => {
            const report = live('a');
            report.samples[0].source = 'nut:other';
            return report;
        },
        () => {
            const report = live('a');
            report.samples[0].time = new Date(Date.now() + 60000).toISOString();
            return report;
        },
        () => {
            // Recent, but the newest poll has no reading.
            const report = live('a');
            report.samples[0].snapshot = null;
            return report;
        },
    ]) {
        let visible = {};
        const ui = window.upsHistoryController(read, x => { visible = x; }, String, String);
        assert.equal(await ui.refresh('a', 'lab'), false);
        assert.equal(visible, null);
    }
});

test('charts preserve a missing interval and format timestamps in UTC', () => {
    const report = fixture();
    report.samples.push({...report.samples[0], time: '2026-01-01T00:02:00Z'});
    const config = view(report);
    const html = config.items[0].dockedItems[0].html;
    assert.match(html.replaceAll(" ", ""), /M3\.000,61\.00l0\.01,0M197\.000,61\.00/);
    assert.equal(config.items[1].store.data[0].time, '2026-01-01 00:02:00');
});

test('live display expires without another refresh', async () => {
    const report = live('pve');
    const deadline = Date.parse(report.samples[0].time) + 180000;
    let callback;
    const context = {
        setTimeout: fn => {callback = fn; return 1;},
        clearTimeout: () => {},
    };
    let now = deadline - 10000;
    class Clock extends Date {
        static now() {return now;}
    }
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../addons/ups/pve-toolkit-ups/usr/share/pve-manager/js/pve-toolkit-ups.js'),
        'utf8'), {window: context, Date: Clock});
    let visible;
    const ui = context.upsHistoryController(() => report, x => {visible = x;}, String, String);
    assert.equal(await ui.refresh('pve', 'lab'), true);
    assert.ok(visible);
    now = deadline;
    callback();
    // The same report stays as history only, with no current values.
    const html = visible.items[0].dockedItems[0].html;
    assert.ok(html.includes('History only: no recent measurement'));
    assert.equal((html.match(/>—<\/div>/g) || []).length, 5);
    assert.equal(visible.items[1].store.data[0].mode, 'battery');
    ui.clear();
    assert.equal(visible, null);
});

test('a missing poll keeps the history and leaves every current value blank', async () => {
    for (const [error, label] of [
        ['driver_disconnected', 'UPS driver disconnected'],
        ['driver_starting', 'UPS driver starting'],
        ['driver_stale', 'UPS driver data stale'],
        [null, 'UPS reading unavailable'],
    ]) {
        const report = live('a');
        report.recent_sample = false;
        report.samples.push({source: 'nut:lab', time: new Date().toISOString(),
            snapshot: null, error, events: ['unavailable']});
        let visible;
        const ui = window.upsHistoryController(() => report, x => {visible = x;}, String, String);
        try {
            assert.equal(await ui.refresh('a', 'lab'), true);
            const html = visible.items[0].dockedItems[0].html;
            assert.ok(html.includes(label));
            assert.equal((html.match(/>—<\/div>/g) || []).length, 5);
            assert.equal(visible.items[1].store.data[1].input, 0);
            assert.equal(visible.items[2].store.data[0].events, 'unavailable');
            report.recent_sample = true;
            assert.equal(await ui.refresh('a', 'lab'), false);
            assert.equal(visible, null);
        } finally {ui.clear();}
    }
});

test('old readings are history only, with every current value blank', async () => {
    for (const change of [
        report => {report.samples[0].time = new Date(Date.now() - 181000).toISOString();},
        report => {report.samples[0].time = '2001-01-01T00:00:00Z';},
        // The node no longer calls the reading recent.
        report => {report.recent_sample = false;},
    ]) {
        const report = live('a');
        report.samples[0].snapshot.charge_percent = 87;
        change(report);
        let visible;
        const ui = window.upsHistoryController(() => report, x => {visible = x;}, String, String);
        try {
            assert.equal(await ui.refresh('a', 'lab'), true);
            const html = visible.items[0].dockedItems[0].html;
            assert.ok(html.includes('History only: no recent measurement'));
            assert.equal((html.match(/>—<\/div>/g) || []).length, 5);
            const fields = new Map(visible.items[0].store.data.map(row => [row.name, row.value]));
            assert.equal(fields.get('Recent measurement'), 'No');
            assert.equal(fields.get('Last mode'), 'History only: no recent measurement');
            assert.equal(visible.items[1].store.data[0].charge, 87);
            // Another device never inherits this history.
            report.samples[0].source = 'nut:other';
            assert.equal(await ui.refresh('a', 'lab'), false);
            assert.equal(visible, null);
        } finally {ui.clear();}
    }
});

test('a future or wrong-device outage never reveals history', async () => {
    for (const change of [
        row => {row.time = new Date(Date.now() + 60000).toISOString();},
        row => {row.source = 'nut:other';},
    ]) {
        const report = live('a');
        const latest = report.samples[0];
        latest.snapshot = null;
        latest.error = 'driver_stale';
        report.recent_sample = false;
        change(latest);
        let visible;
        const ui = window.upsHistoryController(() => report, x => {visible = x;}, String, String);
        try {
            assert.equal(await ui.refresh('a', 'lab'), false);
            assert.equal(visible, null);
        } finally {ui.clear();}
    }
});

test('device list tells an empty node from unreadable histories', () => {
    const list = (devices, unavailable) => window.upsDeviceInventory(
        {schema: 'ups-devices-v1', node: 'a', devices, unavailable}, 'a');
    const some = list(['lab'], 1);
    assert.deepEqual([...some.names], ['lab']);
    assert.equal(some.message, '');
    assert.equal(some.skipped, 1);
    assert.equal(list(['lab'], 0).skipped, 0);
    assert.equal(list(['lab'], 15).skipped, 15);
    assert.equal(list([], 0).message, 'No recorded UPS devices');
    assert.equal(list([], 2).message, 'UPS history is unavailable');
    for (const bad of [undefined, -1, 1.5, '1', 16]) {
        assert.throws(() => list(['lab'], bad), /Invalid device inventory/);
    }
});

test('device list names each unavailable history and why', () => {
    const states = [{device: 'lab', state: 'ok'}, {device: 'old', state: 'unreadable'},
        {device: 'slow', state: 'busy'}];
    const list = rows => window.upsDeviceInventory({schema: 'ups-devices-v1',
        node: 'a', devices: ['lab'], unavailable: 2, states: rows}, 'a');
    const {skipped, problems} = list(states);
    assert.deepEqual(problems.map(row => row.device), ['old', 'slow']);
    assert.equal(window.upsUnavailableText(skipped, problems, String),
        'Unavailable histories: old (unreadable), slow (busy)');
    // An older node sends only the count.
    assert.equal(window.upsUnavailableText(2, null, String), 'Unavailable histories: 2');
    assert.equal(window.upsUnavailableText(0, [], String), '');
    const broken = [
        states.slice(1),
        [...states.slice(0, 2), {device: 'slow', state: 'lost'}],
        [...states.slice(0, 2), {device: 'old', state: 'busy'}],
        [{device: 'other', state: 'ok'}, ...states.slice(1)],
        'none',
    ];
    for (const rows of broken) {
        assert.throws(() => list(rows), /Invalid device states/);
    }
});

test('battery summary distinguishes isolated observations and zero charge', () => {
    const report = fixture();
    const fields = () => new Map(view(report).items[0].store.data.map(row => [row.name, row.value]));
    assert.equal(fields().has('Observed battery time'), false);
    report.battery_summary = {periods: 1, samples: 1, observed_seconds: null,
        minimum_charge_percent: 0};
    assert.equal(fields().get('Observed battery time'), '—');
    assert.equal(fields().get('Minimum charge on battery'), '0 %');
    report.battery_summary.observed_seconds = 120;
    assert.equal(fields().get('Observed battery time'), '120 s');
    report.battery_summary.observed_time_basis = 'steady_clock';
    assert.equal(fields().get('Observed battery time'), '120 s');
    report.battery_summary.observed_time_basis = 'wall_clock_estimate';
    assert.equal(fields().get('Observed battery time'), '120 s (wall clock estimate)');
    // A report from an older node uses the earlier field name.
    delete report.battery_summary.observed_time_basis;
    report.battery_summary.observed_time_clock_verified = false;
    assert.equal(fields().get('Observed battery time'), '120 s (wall clock estimate)');
});

test('a reading from a changed or unconfirmed UPS is never shown as current', async () => {
    for (const [finding, label] of [
        ['device_changed', 'a different UPS answered'],
        ['owner_unconfirmed', 'UPS not confirmed'],
        ['owner_check_running', 'UPS check in progress'],
    ]) {
        const report = live('a');
        report.samples[0].snapshot.charge_percent = 87;
        report.recent_sample = false;
        report.current_reading_withheld = true;
        report.owner_state = finding.replace('device_', '').replace('owner_', '');
        report.owner_ready = false;
        report.diagnostics.findings = [finding, 'current_reading_withheld'];
        let visible;
        const ui = window.upsHistoryController(() => report, x => {visible = x;}, String, String);
        try {
            assert.equal(await ui.refresh('a', 'lab'), true);
            const html = visible.items[0].dockedItems[0].html;
            assert.ok(html.includes('Current reading withheld: ' + label));
            assert.equal((html.match(/>—<\/div>/g) || []).length, 5);
            const fields = new Map(visible.items[0].store.data.map(row => [row.name, row.value]));
            assert.ok(fields.get('Last mode').includes(label));
            assert.equal(fields.has('Flags'), false);
            // The reading itself stays in the history table.
            assert.equal(visible.items[1].store.data[0].charge, 87);
            // A withheld reading claimed as recent is refused.
            report.recent_sample = true;
            assert.throws(() => view(report), /Unsupported UPS history/);
            assert.equal(await ui.refresh('a', 'lab'), false);
            assert.equal(visible, null);
        } finally {ui.clear();}
    }
});

test('owner fields must form one coherent set', () => {
    const owner = (state, ready, withheld, recent) => {
        const report = live('a');
        Object.assign(report, {owner_state: state, owner_ready: ready,
            current_reading_withheld: withheld, recent_sample: recent});
        return report;
    };
    // Every coherent set is accepted, and an older node sends none.
    for (const report of [
        owner('confirmed', true, false, true), owner('unverified', false, false, true),
        owner('unknown', false, false, true), owner('changed', false, true, false),
        owner('unconfirmed', false, true, false), owner('check_running', false, true, false),
        live('a'),
    ]) {
        assert.doesNotThrow(() => view(report));
    }
    const refused = [
        // A lost or unchecked owner shown as a current, recent reading.
        owner('changed', false, false, true), owner('unconfirmed', false, false, true),
        owner('check_running', false, false, true), owner('changed', false, true, true),
        owner('unconfirmed', false, true, true), owner('check_running', false, true, true),
        // owner_ready must mean exactly "confirmed".
        owner('confirmed', false, false, true), owner('unverified', true, false, true),
        owner('changed', true, true, false),
        // A confirmed, unverified or unknown owner is never withheld.
        owner('confirmed', true, true, false), owner('unverified', false, true, false),
        owner('unknown', false, true, false),
        // Values of the wrong kind.
        owner('adopted', false, false, true), owner('confirmed', 'yes', false, true),
        owner('confirmed', true, 0, true),
    ];
    // Only some of the three fields.
    for (const drop of ['owner_state', 'owner_ready', 'current_reading_withheld']) {
        const report = owner('confirmed', true, false, true);
        delete report[drop];
        refused.push(report);
    }
    for (const report of refused) {
        assert.throws(() => view(report), /Unsupported UPS history/);
    }
});

test('owner state is shown apart from whether the reading is usable', async () => {
    for (const [state, label] of [
        ['confirmed', 'confirmed'],
        ['unverified', 'not verified (no serial number)'],
        ['unknown', 'unknown (not enrolled or older history)'],
    ]) {
        const report = live('a');
        report.current_reading_withheld = false;
        report.owner_state = state;
        report.owner_ready = state === 'confirmed';
        let visible;
        const ui = window.upsHistoryController(() => report, x => {visible = x;}, String, String);
        try {
            // A usable reading stays current even when the owner is not proven.
            assert.equal(await ui.refresh('a', 'lab'), true);
            const fields = new Map(visible.items[0].store.data.map(row => [row.name, row.value]));
            assert.equal(fields.get('UPS owner'), label);
            assert.equal(fields.get('Recent measurement'), 'Yes');
        } finally {ui.clear();}
    }
});
