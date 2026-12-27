/* Verify view configuration without registering a module in Proxmox. */
'use strict';
// Times are shown in the browser's zone. Use one that differs from UTC.
process.env.TZ = 'Etc/GMT-3';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const status = require('./status_runtime');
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
    assert.equal(tabs[1].store.data[0].mode, 'No reading');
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
    assert.equal(tabs[1].store.data[0].details, 'UPS driver data is out of date');
    assert.equal(tabs[0].store.data[3].value, 'Not reported by the UPS driver');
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

test('charts preserve a missing interval and show the local time', () => {
    const report = fixture();
    report.samples.push({...report.samples[0], time: '2026-01-01T00:02:00Z'});
    const config = view(report);
    const html = config.items[0].dockedItems[0].html;
    assert.match(html.replaceAll(" ", ""), /M3\.000,61\.00l0\.01,0M197\.000,61\.00/);
    assert.equal(config.items[1].store.data[0].time, '2026-01-01 03:02:00');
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
    assert.ok(html.includes('Collection has stopped, only the history is shown'));
    assert.ok(html.includes('pve-toolkit-ups schedule --ups lab --enable'));
    assert.equal((html.match(/>—<\/div>/g) || []).length, 5);
    assert.equal(visible.items[1].store.data[0].mode, 'On battery');
    ui.clear();
    assert.equal(visible, null);
});

test('a missing poll keeps the history and leaves every current value blank', async () => {
    for (const [error, label] of [
        ['driver_disconnected', 'UPS driver disconnected'],
        ['driver_starting', 'UPS driver starting'],
        ['driver_stale', 'UPS driver data is out of date'],
        [null, 'No reading from the UPS'],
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
            assert.equal(visible.items[2].store.data[0].events, 'No reading from the UPS');
            report.recent_sample = true;
            assert.equal(await ui.refresh('a', 'lab'), false);
            assert.equal(visible, null);
        } finally {ui.clear();}
    }
});

test('old readings are history only, with every current value blank', async () => {
    const stopped = 'Collection has stopped, only the history is shown';
    for (const [label, change] of [
        [stopped, report => {report.samples[0].time = new Date(Date.now() - 181000).toISOString();}],
        [stopped, report => {report.samples[0].time = '2001-01-01T00:00:00Z';}],
        // The node no longer calls the reading recent.
        ['No recent reading, only the history is shown', report => {report.recent_sample = false;}],
    ]) {
        const report = live('a');
        report.samples[0].snapshot.charge_percent = 87;
        change(report);
        let visible;
        const ui = window.upsHistoryController(() => report, x => {visible = x;}, String, String);
        try {
            assert.equal(await ui.refresh('a', 'lab'), true);
            const html = visible.items[0].dockedItems[0].html;
            assert.ok(html.includes(label));
            // Only a stopped collector gets the advice to start it again.
            assert.equal(html.includes('schedule --ups lab'), label === stopped);
            assert.equal((html.match(/>—<\/div>/g) || []).length, 5);
            const fields = new Map(visible.items[0].store.data.map(row => [row.name, row.value]));
            assert.equal(fields.get('Reading is recent'), 'No');
            assert.equal(fields.get('Power state'), label);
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
    assert.equal(list([], 0).message.split('.')[0], 'No UPS is enrolled on this node');
    assert.equal(list([], 2).message, 'The saved UPS histories cannot be read');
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
        'Histories that cannot be read: old (damaged or unknown format), slow (in use)');
    // An older node sends only the count.
    assert.equal(window.upsUnavailableText(2, null, String), 'Histories that cannot be read: 2');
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
    assert.equal(fields().has('Measured time on battery'), false);
    report.battery_summary = {periods: 1, samples: 1, observed_seconds: null,
        minimum_charge_percent: 0};
    assert.equal(fields().get('Measured time on battery'), '—');
    assert.equal(fields().get('Lowest charge on battery'), '0 %');
    report.battery_summary.observed_seconds = 120;
    assert.equal(fields().get('Measured time on battery'), '2 min');
    report.battery_summary.observed_time_basis = 'steady_clock';
    assert.equal(fields().get('Measured time on battery'), '2 min');
    report.battery_summary.observed_time_basis = 'wall_clock_estimate';
    assert.equal(fields().get('Measured time on battery'), '2 min (estimate)');
    // A report from an older node uses the earlier field name.
    delete report.battery_summary.observed_time_basis;
    report.battery_summary.observed_time_clock_verified = false;
    assert.equal(fields().get('Measured time on battery'), '2 min (estimate)');
});

test('a reading from a changed or unconfirmed UPS is never shown as current', async () => {
    for (const [finding, label] of [
        ['device_changed', 'A different UPS answered'],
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
            assert.ok(html.includes('Current values are hidden: ' + label));
            assert.equal((html.match(/>—<\/div>/g) || []).length, 5);
            const fields = new Map(visible.items[0].store.data.map(row => [row.name, row.value]));
            assert.ok(fields.get('Power state').includes(label));
            assert.equal(fields.has('Details'), false);
            // Only an interrupted check can be repeated with a command.
            assert.equal(html.includes('enroll --ups lab --resume'),
                finding === 'owner_unconfirmed');
            assert.equal(html.includes('schedule --ups'), false);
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
        ['confirmed', 'Confirmed by serial number'],
        ['unverified', 'Not verified: the UPS reports no serial number'],
        ['unknown', 'Unknown: not enrolled, or an older history'],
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
            assert.equal(fields.get('UPS identity'), label);
            assert.equal(fields.get('Reading is recent'), 'Yes');
        } finally {ui.clear();}
    }
});

test('codes, flags and durations are shown in plain words', () => {
    const report = live('a');
    report.reported_at = report.samples[0].time;
    report.diagnostics.findings = ['mode_battery', 'low_battery', 'discharging', 'new_code'];
    Object.assign(report.samples[0], {
        events: ['mode_battery', 'low_battery_active', 'overload_cleared', 'sampling_gap'],
        snapshot: {mode: 'battery', flags: ['DISCHRG', 'LB', 'OB', 'XYZ'], runtime_seconds: 8100},
    });
    const [overview, history, events] = view(report).items;
    const html = overview.dockedItems[0].html;
    assert.match(html, /status-error"><b[^>]*>On battery · Battery low<\/b>/);
    assert.match(html, />2 h 15 min</);
    const fields = new Map(overview.store.data.map(row => [row.name, row.value]));
    assert.equal(fields.get('Power state'), 'On battery');
    assert.equal(fields.get('Details'), 'Battery discharging; Battery low; XYZ');
    // Normal findings are left out; an unknown code is not lost.
    assert.equal(fields.get('Needs attention'), 'On battery; Battery low; new code');
    assert.equal(events.store.data[0].events,
        'On battery; Battery low; Ended: Overload; Pause in collection');
    // The table keeps the number for sorting and writes it as a duration.
    assert.equal(history.store.data[0].runtime, 8100);
    const runtime = history.columns.find(column => column.dataIndex === 'runtime');
    assert.equal(runtime.renderer(8100), '2 h 15 min');
    assert.equal(runtime.renderer(1259), '20 min');
    assert.equal(runtime.renderer(45), '45 s');
    assert.equal(runtime.renderer(null), '—');
});

test('the heading colour follows the state of the UPS', () => {
    for (const [mode, flags, kind] of [
        ['online', ['OL'], 'success'], ['online', ['OL', 'CHRG'], 'success'],
        ['online', ['OL', 'RB'], 'warning'], ['battery', ['OB'], 'warning'],
        ['bypass', ['BYPASS'], 'warning'], ['online', ['FSD', 'OL'], 'error'],
    ]) {
        const report = live('a');
        report.samples[0].snapshot = {mode, flags};
        const html = view(report).items[0].dockedItems[0].html;
        assert.ok(html.includes('pvetk-suite-status-' + kind + '"'), mode + ' ' + flags);
    }
});

test('a load above 100 % is a warning, also without the flag OVER', () => {
    for (const [flags, load, kind, text] of [
        [['OL'], 100, 'success', 'On mains power'], [['OL'], null, 'success', 'On mains power'],
        [['OL'], 120, 'warning', 'On mains power · Load above 100 %'],
        [['OL', 'OVER'], 120, 'warning', 'On mains power · Overload'],
        [['OB', 'LB'], 120, 'error', 'On battery · Battery low · Load above 100 %'],
    ]) {
        const report = live('a');
        report.samples[0].snapshot = {mode: flags[0] === 'OL' ? 'online' : 'battery', flags, load_percent: load};
        const html = view(report).items[0].dockedItems[0].html;
        assert.ok(html.includes('pvetk-suite-status-' + kind + '"') && html.includes(text + '<'), text + ': ' + html);
    }
});

test('an automatic refresh keeps the page until new data arrives', async () => {
    let answer = live('a');
    const log = [];
    const ui = window.upsHistoryController(() => answer, x => log.push(x), String, String);
    try {
        await ui.refresh('a', 'lab');
        log.length = 0;
        assert.equal(await ui.refresh('a', 'lab', true), true);
        // One new view and no blank page in between.
        assert.deepEqual(log.map(x => x?.xtype), ['tabpanel']);
        // The short check before each reading does not hide the values.
        answer = live('a');
        Object.assign(answer, {owner_state: 'check_running', owner_ready: false,
            current_reading_withheld: true, recent_sample: false});
        answer.diagnostics.findings = ['owner_check_running', 'current_reading_withheld'];
        assert.equal(await ui.refresh('a', 'lab', true), true);
        assert.equal(log.length, 1);
        // A blank page has nothing to keep, so it says what is going on.
        await ui.refresh('a', 'lab');
        assert.ok(log.at(-1).items[0].dockedItems[0].html.includes('UPS check in progress'));
        // Refused access still removes everything at once.
        answer = Promise.reject(new Error('Access denied'));
        assert.equal(await ui.refresh('a', 'lab', true), false);
        assert.equal(log.at(-1), null);
    } finally {ui.clear();}
});

test('a report kept during a slow refresh still expires', async () => {
    const report = live('a');
    report.samples[0].time = new Date(Date.now() - 179950).toISOString();
    let visible;
    let first = true;
    const read = () => {
        if (first) {first = false; return report;}
        return new Promise(() => {});
    };
    const ui = window.upsHistoryController(read, x => {visible = x;}, String, String);
    await ui.refresh('a', 'lab');
    ui.refresh('a', 'lab', true);
    await new Promise(done => {setTimeout(done, 120);});
    assert.ok(visible.items[0].dockedItems[0].html.includes('Collection has stopped'));
    ui.clear();
});

// The answer a node gives while its collector checks the UPS.
function checking(report) {
    Object.assign(report, {owner_state: 'check_running', owner_ready: false,
        current_reading_withheld: true, recent_sample: false});
    report.diagnostics.findings = ['owner_check_running', 'current_reading_withheld'];
    return report;
}
const current = view => view.items[0].dockedItems[0].html;

test('repeated check answers never keep an old reading current', async () => {
    const old = new Date(Date.now() - 179950).toISOString();
    const at = report => {report.samples[0].time = old; return report;};
    let answer = at(live('a'));
    let visible;
    const ui = window.upsHistoryController(() => answer, x => {visible = x;}, String, String);
    try {
        await ui.refresh('a', 'lab');
        assert.doesNotMatch(current(visible), /only the history is shown/);
        answer = checking(at(live('a')));
        for (let round = 0; round < 3; round++) {
            assert.equal(await ui.refresh('a', 'lab', true), true);
        }
        await new Promise(done => {setTimeout(done, 120);});
        for (let round = 0; round < 3; round++) {
            assert.match(current(visible), /Collection has stopped, only the history is shown/);
            assert.equal((current(visible).match(/>—<\/div>/g) || []).length, 5);
            await ui.refresh('a', 'lab', true);
        }
    } finally {ui.clear();}
});

test('lost access and another device clear a reading kept during checks', async () => {
    let answer = live('a');
    let visible;
    const read = () => {
        if (!answer) {throw new Error('Access denied');}
        return answer;
    };
    const ui = window.upsHistoryController(read, x => {visible = x;}, String, String);
    try {
        await ui.refresh('a', 'lab');
        answer = checking(live('a'));
        await ui.refresh('a', 'lab', true);
        assert.match(current(visible), /On battery/);
        answer = null;
        assert.equal(await ui.refresh('a', 'lab', true), false);
        assert.equal(visible, null);
        // The next check answer has no kept reading to fall back to.
        answer = checking(live('a'));
        await ui.refresh('a', 'lab', true);
        assert.match(current(visible), /Current values are hidden: UPS check in progress/);
        // Switching devices during a check shows only the new device.
        answer = live('a');
        await ui.refresh('a', 'lab');
        answer = checking(live('a'));
        answer.samples[0].source = 'nut:other';
        const pending = ui.refresh('a', 'other');
        assert.equal(visible, null);
        await pending;
        assert.equal(visible.items[0].store.data[0].value, 'nut:other');
        assert.match(current(visible), /Current values are hidden/);
        // An answer for the first device is refused, also during a check.
        answer = checking(live('a'));
        assert.equal(await ui.refresh('a', 'other', true), false);
        assert.equal(visible, null);
    } finally {ui.clear();}
});

// A log with one finished and one open power cut.
function powerCuts() {
    const total = days => ({days, count: 2, min_seconds: 774, max_seconds: null,
        longest_min_seconds: 754, longest_max_seconds: null});
    return {schema: 'ups-outages-v1', node: 'a', device: 'lab', since: '2026-01-01T00:00:00Z',
        outages: [
            {started: '2026-01-03T00:00:00Z', ended: null, min_seconds: 20, max_seconds: null,
                lowest_charge_percent: null, earlier_enrollment: false},
            {started: '2026-01-02T00:00:00Z', ended: '2026-01-02T00:12:34Z', min_seconds: 694,
                max_seconds: 754, lowest_charge_percent: 41, earlier_enrollment: true},
        ],
        totals: [total(30), total(365)]};
}

test('power cuts have their own tab with totals', () => {
    const report = {...fixture(), outages: window.upsOutageLog(powerCuts(), 'a', 'lab')};
    const tab = view(report).items[3];
    assert.equal(tab.title, 'Power cuts');
    assert.deepEqual(tab.store.data.map(row => [row.started, row.ended, row.duration, row.lowest]), [
        ['2026-01-03 03:00:00', 'Not yet at the last reading', 'measured 20 s', null],
        ['2026-01-02 03:00:00 (earlier enrollment)', '2026-01-02 03:12:34', '11 min – 13 min', 41],
    ]);
    const text = tab.dockedItems[0].html;
    assert.match(text, /Last 30 days: 2 · Time on battery: measured 12 min · Longest: measured 12 min/);
    assert.match(text, /Last 365 days: 2/);
    assert.match(text, /Recorded since: 2026-01-01 03:00:00/);
    assert.match(text, /not recorded, because the messages of upsmon/);
    const watched = {...powerCuts(), short_cuts_seen: true};
    assert.match(view({...fixture(), outages: watched}).items[3].dockedItems[0].html,
        /recorded from the messages of upsmon/);
    assert.match(text, /estimated from readings/);
    const unseen = powerCuts();
    unseen.outages[0].earlier_enrollment = true;
    assert.equal(view({...fixture(), outages: unseen}).items[3].store.data[0].ended, 'Not seen');
    const empty = {...powerCuts(), since: null, outages: []};
    assert.match(view({...fixture(), outages: empty}).items[3].dockedItems[0].html,
        /starts with the next reading/);
});

test('times without messages of upsmon are named', () => {
    const text = gaps => view({...fixture(), outages: window.upsOutageLog({...powerCuts(), gaps}, 'a', 'lab')})
        .items[3].dockedItems[0].html;
    const gap = (day, lost = true) => ({first: `2026-01-0${day}T00:00:00Z`, last: `2026-01-0${day}T00:01:00Z`, lost});
    assert.doesNotMatch(text([]), /may be missing/);
    assert.doesNotMatch(text(undefined), /may be missing/);
    assert.match(text([gap(5, false), gap(4)]),
        /may be missing: 2026-01-05 03:00:00 – 2026-01-05 03:01:00 \(is tried again\); 2026-01-04 03:00:00 – 2026-01-04 03:01:00</);
    assert.match(text([5, 4, 3, 2, 1].map(day => gap(day))), /2026-01-03 03:01:00; earlier ones: 2</);
});

test('a quiet month can still have earlier outages in the year', () => {
    const log = powerCuts();
    log.totals[0] = {days: 30, count: 0, min_seconds: 0, max_seconds: 0,
        longest_min_seconds: 0, longest_max_seconds: 0};
    log.totals.reverse();
    const outages = window.upsOutageLog(log, 'a', 'lab');
    const text = view({...fixture(), outages}).items[3].dockedItems[0].html;
    assert.match(text, /Last 30 days: no power cuts recorded/);
    assert.match(text, /Last 365 days: 2/);
});

test('the time on battery is shown with its limits', () => {
    const shown = (min_seconds, max_seconds) => {
        const log = powerCuts();
        Object.assign(log.outages[1], {min_seconds, max_seconds});
        return view({...fixture(), outages: log}).items[3].store.data[1].duration;
    };
    assert.equal(shown(0, 59.2), '0 s – 1 min');
    assert.equal(shown(10, 20.5), '10 s – 21 s');
    assert.equal(shown(120, 120), '2 min');
    assert.equal(shown(3500, 3601), '58 min – 1 h 1 min');
    assert.equal(shown(3500, null), 'measured 58 min');
});

// Values for the charts with one gap. The last point is the newest one.
function trend(period = 'month') {
    const [points, step] = {month: [720, 3600], year: [365, 86400]}[period];
    const list = value => Array.from({length: points}, (_, i) => i < points - 4 || i === points - 2 ? null : value);
    const metric = (low, mean, high) => ({low: list(low), mean: list(mean), high: list(high)});
    return {schema: 'ups-trend-v1', node: 'a', device: 'lab', period, since: '2026-01-01T00:00:00+00:00',
        start: '2026-01-01T00:00:00+00:00', step_seconds: step, coverage_percent: list(98).map(value => value || 0),
        metrics: {charge_percent: metric(90, 99.5, 100), load_percent: metric(0, 20, 130),
            runtime_seconds: metric(600, 1200, 1800), input_volts: metric(207, 231, 241),
            output_volts: {low: list(null), mean: list(null), high: list(null)}}};
}

test('the charts of a month show gaps, limits and a table', () => {
    const data = window.upsTrendReport(trend(), 'a', 'lab', 'month');
    const tab = window.upsTrendTab('month', () => data, String, String);
    assert.deepEqual([tab.title, tab.itemId], ['30 days', 'upsTrend-month']);
    assert.equal(tab.store.data.length, 3);
    assert.deepEqual({...tab.store.data[0]}, {time: '2026-01-31 02:00', coverage: 98, charge: '99.5 % (90 % – 100 %)',
        load: '20 % (0 % – 130 %)', runtime: '20 min (10 min – 30 min)', input: '231 V (207 V – 241 V)', output: null});
    const html = tab.dockedItems[0].html;
    const charts = html.split('<svg ').slice(1);
    assert.equal(charts.length, 4);
    // Two parts of the line: two points in a row, and one after the gap.
    const line = charts[0].match(/non-scaling-stroke" d="([^"]+)"/)[1];
    assert.equal(line, 'M994.4,0.5 995.8,0.5 L995.8,0.5 997.2,0.5 M998.6,0.5 1000.0,0.5');
    assert.match(html, /<span>130 %<\/span>/);
    // The voltage chart does not start at zero.
    assert.match(html, /<span>202 V<\/span>/);
    assert.match(html, /<span>246 V<\/span>/);
    assert.doesNotMatch(html, /NaN|Infinity|undefined/);
});

test('missing or unexpected values for the charts are never drawn', () => {
    const text = data => window.upsTrendTab('year', () => data, String, String).dockedItems[0].html;
    assert.equal(text(undefined), 'Loading');
    assert.match(text(null), /cannot be read/);
    assert.match(text({...trend('year'), since: null}), /start with the next reading/);
    assert.ok(window.upsTrendReport(trend('year'), 'a', 'lab', 'year'));
    for (const change of [
        data => {data.schema = 'ups-trend-v2';}, data => {data.node = 'b';}, data => {data.device = 'desk';},
        data => {data.period = 'month';}, data => {data.start = 'x';}, data => {data.step_seconds = 3600;},
        data => {data.coverage_percent.pop();}, data => {data.coverage_percent[0] = 101;},
        data => {delete data.metrics.load_percent;}, data => {data.metrics.load_percent.low.pop();},
        data => {data.metrics.load_percent.low[364] = 21;}, data => {data.metrics.load_percent.high[364] = '9';},
        data => {data.metrics.load_percent.high[363] = 5;},
        data => {data.metrics.load_percent.mean[364] = '20';}, data => {data.metrics.load_percent.mean[364] = true;},
    ]) {
        const data = trend('year');
        change(data);
        assert.equal(window.upsTrendReport(data, 'a', 'lab', 'year'), null, change.toString());
    }
    assert.equal(window.upsTrendReport(null, 'a', 'lab', 'year'), null);
});

test('an unexpected log of power cuts is never shown', () => {
    for (const change of [
        log => {log.schema = 'ups-outages-v2';},
        log => {log.node = 'b';},
        log => {log.device = 'other';},
        log => {log.since = 'yesterday';},
        log => {log.outages[0].min_seconds = -1;},
        log => {log.outages[1].ended = 'later';},
        log => {log.outages[1].max_seconds = 693;},
        log => {log.outages[1].earlier_enrollment = 1;},
        log => {log.outages = Array(501).fill(log.outages[0]);},
        log => {log.outages[0] = null;},
        log => {log.outages[1].ended = '2025-12-31T00:00:00Z';},
        log => {log.outages[1].max_seconds = '754';},
        log => {log.outages[1].lowest_charge_percent = 101;},
        log => {log.totals[0] = null;},
        log => {log.totals[0].count = 1.5;},
        log => {log.totals[0].days = 7;},
        log => {log.totals[0].days = '30';},
        log => {log.totals[1].days = 30;},
        log => {log.totals.pop();},
        log => {log.totals[1].count = 1;},
        log => {delete log.totals;},
        log => {log.gaps = null;},
        log => {log.gaps = [null];},
        log => {log.gaps = [{first: '2026-01-02T00:00:00Z', last: '2026-01-01T00:00:00Z', lost: true}];},
        log => {log.gaps = [{first: '2026-01-01T00:00:00Z', last: 'later', lost: true}];},
        log => {log.gaps = [{first: '2026-01-01T00:00:00Z', last: '2026-01-02T00:00:00Z'}];},
    ]) {
        const log = powerCuts();
        change(log);
        assert.equal(window.upsOutageLog(log, 'a', 'lab'), null);
    }
    assert.equal(window.upsOutageLog(null, 'a', 'lab'), null);
});

// Stand-ins for the few ExtJS parts the node tab uses.
function fakeExt() {
    const component = config => {
        const item = {...config, destroyed: false, texts: [], on(name, run) {item[name] = run;},
            setText(text) {item.text = text;}, setDisabled(value) {item.disabled = value;},
            setLoading() {}, update(html) {item.html = html;}};
        return item;
    };
    const store = () => {
        const data = {rows: [], loads: 0};
        return {data, removeAll() {data.rows = [];}, loadData(rows) {data.rows = rows; data.loads++;},
            getRange: () => data.rows.map(row => ({get: key => row[key]}))};
    };
    const made = [];
    return {made, String: {htmlEncode: String}, create(name, config) {
        const item = component(config);
        const data = store();
        Object.assign(item, {name, value: null, children: [], getStore: () => data,
            getValue: () => item.value, setValue(value) {item.value = value;},
            clearValue() {item.value = null;}, removeAll() {item.children = [];},
            add(child) {
                const docked = {'#upsSummary': component({}), '#upsOutages': component({}),
                    '#upsShutdownSummary': component({}), '#upsTrendCharts-month': component({}),
                    '#upsTrendCharts-year': component({})};
                const tabs = (child.items || []).map(tab => ({...tab, down: id => docked[id], getStore: () => ({
                    loadData(rows) {tab.store.data = rows;}})}));
                const shown = {...child, items: {items: tabs}, summary: docked['#upsSummary'],
                    log: docked['#upsOutages'], check: docked['#upsShutdownSummary'],
                    month: docked['#upsTrendCharts-month']};
                item.children.push(shown);
                return shown;
            },
            down: id => item.children.flatMap(child => child.items.items)
                .find(tab => '#' + tab.itemId === id)});
        made.push(item);
        return item;
    }};
}

// Open the node tab with a fixed set of answers from the node.
// "clock" may replace the time that the tab sees.
function openTab(answers, clock = Date) {
    const timers = new Map();
    const context = {setTimeout, clearTimeout, document: {hidden: false},
        setInterval: run => {timers.set(1, run); return 1;},
        clearInterval: id => timers.delete(id)};
    const Ext = fakeExt();
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../addons/ups/pve-toolkit-ups/usr/share/pve-manager/js/pve-toolkit-ups.js'),
        'utf8'), {window: context, Ext, Date: class extends Date {
        static now() {return clock.now();}
    }});
    const requests = [];
    const suite = {...status(),
        statusHtml: (kind, text) => kind + ': ' + text,
        api(node, route, method, params, ok, fail) {
            requests.push([node, route, method, params.report || params.device || 'list']);
            const data = answers(params.device, params.report);
            if (typeof data === 'number') {fail({status: data});}
            else if (data) {ok(data);} else {fail(new Error('refused'));}
        }};
    const panel = context.PVEToolkitUPS.create('a', suite, String);
    const [picker, body, notice] = Ext.made;
    return {context, timers, requests, panel, picker, body, notice};
}
const settle = () => new Promise(done => {setTimeout(done, 5);});

test('the node tab names the reason when a node gives no data', async () => {
    const reasons = {403: /^info: You have no permission/, 501: /^error: The UPS package is not installed/,
        595: /^warning: The node cannot be reached/, 596: /^warning: The node did not answer in time/,
        500: /^error: No answer: the node cannot be reached, access is denied/};
    for (const [code, text] of Object.entries(reasons)) {
        const tab = openTab(() => Number(code));
        tab.panel.listeners.afterrender();
        await settle();
        assert.match(tab.body.children[0].html, text);
        tab.panel.listeners.beforedestroy();
    }
});

test('the node tab refreshes itself in place and stops when it is closed', async () => {
    const list = {schema: 'ups-devices-v1', node: 'a', devices: ['lab'], unavailable: 0};
    let allowed = true;
    let log = powerCuts();
    const tab = openTab((device, report) => allowed &&
        (report ? log : device ? live('a') : list));
    tab.panel.listeners.afterrender();
    await settle();
    const [view] = tab.body.children;
    assert.equal(view.xtype, 'tabpanel');
    assert.equal(tab.picker.value, 'lab');
    assert.deepEqual(tab.requests.map(row => row[3]), ['shutdown', 'list', 'month', 'year', 'lab', 'outages']);
    const tick = tab.timers.get(1);
    tick();
    await settle();
    // The same view got new content, and the open list was not reloaded.
    assert.equal(tab.body.children[0], view);
    assert.match(view.summary.html, /On battery/);
    assert.equal(tab.picker.getStore().data.loads, 1);
    assert.equal(tab.requests.length, 9);
    assert.match(view.log.html, /Last 30 days: 2 /);
    // Nothing is asked while the browser tab is hidden.
    tab.context.document.hidden = true;
    tick();
    assert.equal(tab.requests.length, 9);
    tab.context.document.hidden = false;
    // Readings stay when only the log of power cuts is refused.
    log = null;
    tick();
    await settle();
    assert.equal(tab.body.children[0], view);
    assert.match(view.log.html, /cannot be read on this node/);
    assert.equal(view.items.items[3].store.data.length, 0);
    // Lost access clears the page; the next refresh brings it back.
    allowed = false;
    tick();
    await settle();
    assert.match(tab.body.children[0].html, /^error: No answer: .*access is denied/);
    assert.equal(tab.picker.disabled, true);
    allowed = true;
    tick();
    await settle();
    assert.equal(tab.body.children[0].xtype, 'tabpanel');
    assert.equal(tab.picker.disabled, false);
    assert.ok(tab.requests.every(([node, route, method]) =>
        node === 'a' && route === 'ups' && method === 'GET'));
    tab.panel.listeners.beforedestroy();
    assert.equal(tab.timers.size, 0);
});

test('the charts are filled later and read less often than the readings', async () => {
    const list = {schema: 'ups-devices-v1', node: 'a', devices: ['desk', 'lab'], unavailable: 0};
    let now = Date.now();
    const tab = openTab((device, report) => {
        if (report === 'month' || report === 'year') {return device === 'lab' && trend(report);}
        const data = live('a');
        data.samples.forEach(row => {row.source = 'nut:' + device;});
        return report ? null : device ? data : list;
    }, {now: () => now});
    const count = () => tab.requests.filter(row => row[3] === 'month').length;
    tab.panel.listeners.afterrender();
    await settle();
    const month = () => tab.body.children[0].items.items[4];
    assert.match(tab.body.children[0].month.html || month().dockedItems[0].html, /cannot be read/);
    tab.picker.value = 'lab';
    tab.picker.select();
    await settle();
    assert.equal(month().store.data.length, 3);
    assert.equal(count(), 2);
    // A new rolling window keeps the same hour selected.
    const old = {dataset: {trend: 'load_percent', start: '0'}, valueAsNumber: 715};
    const next = {dataset: {start: '3600000', step: '3600000'}, focus() {this.focused = true;}};
    const dom = {querySelector: selector => selector.endsWith(':focus') ? old : next};
    tab.body.children[0].month.getEl = () => ({dom});
    let updates = 0;
    tab.body.children[0].month.update = () => {updates++;};
    tab.timers.get(1)();
    await settle();
    assert.equal(count(), 2);
    assert.equal(updates, 0);
    assert.equal(next.focused, undefined);
    now += 300000;
    tab.timers.get(1)();
    await settle();
    assert.equal(count(), 3);
    assert.equal(updates, 1);
    assert.equal(next.valueAsNumber, 714);
    assert.ok(next.focused);
    tab.panel.listeners.beforedestroy();
});

test('a slow node is not asked again before it has answered', async () => {
    const tab = openTab(() => ({}));
    // Replace the transport: the first request never ends.
    const waiting = [];
    const suite = {alive: () => true, statusHtml: String, api() {waiting.push(1);}};
    const panel = tab.context.PVEToolkitUPS.create('a', suite, String);
    panel.listeners.afterrender();
    tab.timers.get(1)();
    tab.timers.get(1)();
    // One request for the list of UPSes and one for the shutdown check.
    assert.equal(waiting.length, 2);
    panel.listeners.beforedestroy();
});

function shutdownCheck() {
    return {schema: 'ups-shutdown-v1', node: 'a', checked_at: '2026-01-03T00:00:00Z', result: 'not_ready',
        checks: [
            {code: 'role_primary', state: 'ok', ups: 'lab', others: 0},
            {code: 'battery_short', state: 'fail', ups: 'lab', needed_seconds: 275, available_seconds: 120},
            {code: 'ha_restarts', state: 'warning', guests: 2},
            {code: 'from_a_newer_node', state: 'unknown'},
        ]};
}

test('the shutdown check says what is wrong and what to do', () => {
    const tab = window.upsShutdownTab(window.upsShutdownReport(shutdownCheck(), 'a'), String, String);
    assert.deepEqual(tab.store.data.map(row => [row.state, row.about]), [
        ['Ready', 'lab'], ['Must be fixed', 'lab'], ['Please check', 'Node'], ['Not known', 'Node']]);
    const [role, battery, ha, other] = tab.store.data;
    assert.match(role.answer, / · Other systems signed in: 0$/);
    assert.equal(role.remedy, '');
    assert.match(battery.answer, / · Time left at low battery: 120\u00a0s · Time needed: 275\u00a0s$/);
    assert.match(battery.remedy, /ignorelb/);
    assert.match(ha.answer, / · Guests: 2$/);
    assert.equal(other.answer, 'from_a_newer_node');
    const html = tab.dockedItems[0].html;
    assert.match(html, /status-error.*not ready/);
    assert.match(html, /Last check: 2026-01-03 03:00:00/);
    assert.match(window.upsShutdownTab(undefined, String, String).dockedItems[0].html, /being checked/);
    assert.match(window.upsShutdownTab(null, String, String).dockedItems[0].html, /no answer/);
});

test('an unexpected shutdown check is never shown', () => {
    for (const change of [
        data => {data.schema = 'ups-shutdown-v2';},
        data => {data.node = 'b';},
        data => {data.result = 'fine';},
        data => {data.checked_at = 'now';},
        data => {data.checks = [];},
        data => {data.checks = Array(101).fill(data.checks[0]);},
        data => {data.checks[0].state = 'good';},
        data => {data.checks[0].ups = '<b>';},
        data => {data.checks[1].needed_seconds = '275';},
    ]) {
        const data = shutdownCheck();
        change(data);
        assert.equal(window.upsShutdownReport(data, 'a'), null);
    }
    assert.equal(window.upsShutdownReport(null, 'a'), null);
});

test('the shutdown check fills its tab and is repeated less often', async () => {
    const list = {schema: 'ups-devices-v1', node: 'a', devices: ['lab'], unavailable: 0};
    let now = Date.now();
    const tab = openTab((device, report) => report === 'shutdown' ? shutdownCheck() :
        report ? powerCuts() : device ? live('a') : list, {now: () => now});
    const count = () => tab.requests.filter(row => row[3] === 'shutdown').length;
    tab.panel.listeners.afterrender();
    await settle();
    const [view] = tab.body.children;
    assert.equal(view.items.items[6].title, 'Shutdown');
    assert.equal(view.items.items[6].store.data.length, 4);
    const tick = tab.timers.get(1);
    now += 280000;
    tick();
    await settle();
    assert.equal(count(), 1);
    now += 20000;
    tick();
    await settle();
    assert.equal(count(), 2);
    assert.match(view.check.html, /not ready/);
    assert.equal(tab.body.children[0], view);
    tab.panel.listeners.beforedestroy();
});

test('a node without an own UPS still shows the shutdown check', async () => {
    const list = {schema: 'ups-devices-v1', node: 'a', devices: [], unavailable: 0};
    const tab = openTab((device, report) => report ? shutdownCheck() : list);
    tab.panel.listeners.afterrender();
    await settle();
    const [page] = tab.body.children;
    assert.match(page.items.items[0].html, /^info: No UPS is enrolled/);
    assert.equal(page.items.items[1].store.data.length, 4);
    // The next refresh leaves the same page in place.
    tab.timers.get(1)();
    await settle();
    assert.equal(tab.body.children[0], page);
});

test('keyboard controls describe gaps and restore the selection after hover', () => {
    for (const period of ['month', 'year']) {
        const data = trend(period);
        const t = x => ({Load: 'Нагрузка', 'Time with readings': 'Время с данными'})[x] || x;
        const dock = window.upsTrendTab(period, () => data, t, String).dockedItems[0];
        assert.equal(dock.html.match(/type="range"/g).length, 4);
        assert.doesNotMatch(dock.html, /data-trend="output_volts"/);
        assert.match(dock.html, /aria-label="Нагрузка" aria-valuetext="[^"]+20 %[^"]+Время с данными: 98 %"/);
        const handlers = {};
        const cursor = {setAttribute(key, value) {this[key] = value;}, removeAttribute(key) {delete this[key];}};
        const label = {};
        const card = {querySelector: selector => selector === '[data-value]' ? label : cursor};
        const max = data.coverage_percent.length - 1;
        const input = {dataset: {trend: 'load_percent'}, valueAsNumber: max, max,
            closest: selector => selector.startsWith('input') ? input : card,
            setAttribute(key, value) {this[key] = value;}};
        const dom = {addEventListener(type, handler) {handlers[type] = handler;}, querySelector: () => input};
        dock.listeners.afterrender({getEl: () => ({dom})});
        handlers.focusin({target: input});
        assert.match(label.textContent, /20 % \(0 % – 130 %\)/);
        assert.match(input['aria-valuetext'], /Время с данными: 98 %$/);
        input.valueAsNumber--;
        handlers.input({target: input});
        assert.match(input['aria-valuetext'], /No readings/);
        assert.doesNotMatch(input['aria-valuetext'], /Время с данными/);
        const selected = cursor.d;
        card.querySelector = selector => selector.startsWith('input') ? input : selector === '[data-value]' ? label : cursor;
        const chart = {closest: () => card, getBoundingClientRect: () => ({left: 0, width: 200})};
        handlers.mousemove({target: {closest: () => chart}, clientX: 200});
        assert.match(label.textContent, /20 %/);
        assert.match(input['aria-valuetext'], /No readings$/);
        assert.notEqual(cursor.d, selected);
        handlers.mouseleave();
        assert.equal(cursor.d, selected);
        assert.equal(label.textContent, input['aria-valuetext']);
        handlers.focusout();
        assert.equal(cursor.d, undefined);
    }
});
