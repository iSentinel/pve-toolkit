/* Check the UPS page of the Datacenter with made-up answers of the nodes. */
'use strict';
process.env.TZ = 'Etc/GMT-3';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const sharedStatus = require('./status_runtime');
const source = fs.readFileSync(path.join(__dirname,
    '../addons/ups/pve-toolkit-ups/usr/share/pve-manager/js/pve-toolkit-ups.js'), 'utf8');

// Load the view with its own clock and with stand-ins for ExtJS.
function load(Ext = {}) {
    const clock = {now: Date.now()};
    const timers = new Map();
    const window = {document: {hidden: false}, setTimeout, clearTimeout,
        setInterval: run => {timers.set(1, run); return 1;}, clearInterval: id => timers.delete(id)};
    vm.runInNewContext(source, {window, Ext, Date: class extends Date {
        static now() {return clock.now;}
    }});
    return {window, clock, timers};
}

function device(node, name, now, changes = {}, reading = {}) {
    const time = new Date(now - 1000).toISOString();
    return {device: name, state: 'ok', report: {
        schema: 'ups-history-v1', node, recent_sample: true, reported_at: time,
        owner_state: 'confirmed', owner_ready: true, current_reading_withheld: false,
        diagnostics: {maintenance_allowed: false, shutdown_allowed: false, findings: []},
        samples: [{time, source: 'nut:' + name, events: [], error: null, snapshot: {
            mode: 'online', flags: ['OL'], charge_percent: 100, load_percent: 30, runtime_seconds: 1800, ...reading}}],
        ...changes}};
}

function summary(node, devices = [], powered = [], service = 'upsmon_running') {
    return {schema: 'ups-summary-v1', node, devices, service, checked_at: '2026-01-01T00:00:00Z',
        powered_by: powered.map(([ups, place, host = null, port = null]) => ({ups, node: place, host, port}))};
}
const answer = report => ({node: report.node, report, problem: null});
const plain = value => JSON.parse(JSON.stringify(value));

test('nodes that name the same UPS lead to one line', () => {
    const {window, clock} = load();
    const rows = window.upsClusterRows([
        answer(summary('a', [device('a', 'rack', clock.now)], [['rack', 'a']])),
        answer(summary('b', [], [['rack', 'a'], ['nas', null, '192.0.2.9']])),
        answer(summary('c', [device('c', 'rack', clock.now)], [], 'no_monitor')),
    ], String);
    assert.deepEqual(plain(rows.units.map(row => [row.ups, row.place, row.powers, row.state, row.charge ?? null, row.open ?? null])), [
        ['rack', 'a', 'a, b', 'On mains power', 100, 'a'],
        ['nas', 'Other system: 192.0.2.9', 'b', 'No readings are collected', null, null],
        ['rack', 'c', 'No node known', 'On mains power', 100, 'c']]);
    assert.deepEqual(plain(rows.nodes.map(row => [row.node, row.powered, row.kind])), [
        ['a', 'rack (a)', 'success'], ['b', 'rack (a), nas (192.0.2.9)', 'success'], ['c', 'No UPS known', 'warning']]);
    // A UPS without readings is not a problem, but the page is not green.
    assert.deepEqual(plain(rows.status), {kind: 'info', text: 'No UPS reports a problem, but some data is missing'});
});

test('UPSes of the same name on different NUT servers stay apart', () => {
    const {window, clock} = load();
    const {units, nodes} = window.upsClusterRows([
        answer(summary('a', [device('a', 'rack', clock.now)], [['rack', 'a', null, 3494]])),
        answer(summary('b', [], [['rack', 'a'], ['rack', null, '2001:db8::9', 3494]]))], String);
    assert.deepEqual(plain(units.map(row => [row.place, row.powers, row.charge ?? null])), [
        ['a', 'b', 100], ['a:3494', 'a', null], ['Other system: [2001:db8::9]:3494', 'b', null]]);
    assert.deepEqual(plain(nodes.map(row => row.powered)), ['rack (a:3494)', 'rack (a), rack ([2001:db8::9]:3494)']);
});

// "readings" gives the current reading of each UPS, or null for none. Every
// UPS is enrolled on the node "a".
function supplied(clock, name, minimum, powers, {service = 'upsmon_running', readings = [{}, {}]} = {}) {
    const names = ['rack', 'desk'].slice(0, powers.length);
    const devices = name !== 'a' ? [] : names.map((ups, i) => readings[i] && device('a', ups, clock.now, {}, readings[i])).filter(Boolean);
    const report = summary(name, devices, names.map(ups => [ups, 'a']), service);
    report.minimum_supplies = minimum;
    report.powered_by.forEach((row, i) => {row.power = powers[i];});
    return report;
}

test('the page says what the settings allow when a UPS fails', () => {
    const {window, clock} = load();
    const node = (...options) => {
        const report = supplied(clock, ...options);
        assert.ok(window.upsSummaryReport(report, report.node));
        return answer(report);
    };
    const rows = (...answers) => {
        const {units, nodes} = window.upsClusterRows(answers, String);
        return [plain(units.map(row => row.powers)), plain(nodes.map(row => row.powered))];
    };
    const spare = 'a (runs on without it by its settings)';
    const every = 'rack (a), desk (a): by the settings any one of them may fail';
    const some = 'rack (a), desk (a): by the settings not every one of them may fail';
    assert.deepEqual(rows(node('a', 1, [1, 1]), node('b', 1, [1])), [[spare + ', b', spare], [every, 'rack (a)']]);
    assert.deepEqual(rows(node('a', 2, [1, 1])), [['a', 'a'], [some]]);
    assert.deepEqual(rows(node('a', 2, [2, 1])), [['a', spare], [some]]);
    // Two names of one UPS are one source with the power values of both.
    assert.deepEqual(rows(node('a', 1, [2])), [['a'], ['rack (a)']]);
    // Such a node never shuts down by itself, so nothing is claimed.
    assert.deepEqual(rows(node('a', 0, [1])), [['a'], ['rack (a)']]);
    const offline = {node: 'c', report: null, problem: 'Node is offline'};
    assert.deepEqual(rows(node('a', 1, [1]), offline)[0], ['a; not all nodes answered']);
    for (const [minimum, power] of [[-1, 1], ['1', 1], [1, 0], [1, '1']]) {
        assert.throws(() => node('a', minimum, [power]));
    }
});

test('the page does not promise more than is known at this moment', () => {
    const {window, clock} = load();
    const sure = 'a (runs on without it by its settings)', unsure = 'a (runs on without it by its settings, not confirmed now)';
    const hint = 'rack (a), desk (a): by the settings any one of them may fail';
    const check = (options, powers, missing, change = () => {}) => {
        const report = supplied(clock, 'a', 1, [1, 1], options);
        change(report);
        const {units, nodes} = window.upsClusterRows([answer(report)], String);
        const byName = Object.fromEntries(units.map(row => [row.ups, row.powers]));
        assert.deepEqual([byName.rack, byName.desk], powers);
        assert.equal(nodes[0].powered, hint + (missing ? '; not confirmed now: ' + missing : ''));
    };
    check({}, [sure, sure], '');
    // Only the other UPS decides whether the node can do without one.
    check({readings: [{}, {mode: 'off', flags: ['OFF']}]}, [unsure, sure], 'desk');
    check({readings: [{}, {mode: 'battery', flags: ['OB']}]}, [unsure, sure], 'desk');
    check({readings: [{}, null]}, [unsure, sure], 'desk');
    check({}, [unsure, sure], 'desk', report => {report.devices[1].report.samples[0].time = new Date(clock.now - 180000).toISOString();});
    check({}, [unsure, sure], 'desk', report => {Object.assign(report.devices[1], {state: 'busy', report: null});});
    for (const service of ['upsmon_stopped', 'upsmon_unknown', 'settings_changed']) {
        check({service}, [unsure, unsure], 'upsmon');
    }
    check({service: 'upsmon_not_at_boot'}, [sure, sure], '');
    // An old reading loses its value while the page is open.
    const answers = [answer(supplied(clock, 'a', 1, [1, 1]))];
    clock.now += 180000;
    const {units, nodes, status} = window.upsClusterRows(answers, String);
    assert.deepEqual(plain(units.map(row => row.powers)), [unsure, unsure]);
    assert.match(nodes[0].powered, /not confirmed now: rack, desk$/);
    assert.equal(status.kind, 'warning');
});

test('the line above the tables is green only if upsmon runs on every node', () => {
    const {window, clock} = load();
    const status = (...answers) => plain(window.upsClusterRows(answers, String).status);
    const good = answer(summary('a', [device('a', 'rack', clock.now)], [['rack', 'a']]));
    const node = (service, powered = []) => answer(summary('b', [], powered, service));
    assert.equal(status(good, node('upsmon_running', [['rack', 'a']])).kind, 'success');
    for (const code of ['upsmon_stopped', 'upsmon_not_at_boot']) {
        assert.deepEqual(status(good, node(code, [['rack', 'a']])),
            {kind: 'warning', text: 'The shutdown by NUT needs attention on: b'});
    }
    // Nothing says that these nodes should be shut down by a UPS.
    for (const code of ['no_monitor', 'upsmon_missing', 'upsmon_stopped']) {
        assert.deepEqual(status(good, node(code)),
            {kind: 'info', text: 'No UPS reports a problem, but NUT does not shut down every node'});
    }
    assert.match(status(good, node('upsmon_unknown')).text, /some data is missing$/);
});

test('the line above the tables names every problem', () => {
    const {window, clock} = load();
    const status = (...answers) => plain(window.upsClusterRows(answers, String).status);
    const good = answer(summary('a', [device('a', 'rack', clock.now)]));
    const battery = answer(summary('b', [device('b', 'desk', clock.now, {}, {mode: 'battery', flags: ['OB']})]));
    const low = answer(summary('c', [device('c', 'old', clock.now, {}, {mode: 'battery', flags: ['OB', 'LB']})]));
    const offline = {node: 'd', report: null, problem: 'Node is offline'};
    assert.equal(status(good).kind, 'success');
    assert.deepEqual(status(good, battery), {kind: 'warning', text: 'desk (b): On battery'});
    assert.deepEqual(status(battery, low), {kind: 'error', text: 'desk (b): On battery; old (c): On battery · Battery low'});
    assert.equal(status(good, offline).kind, 'info');
    assert.match(status(answer(summary('a'))).text, /^No UPS is known in this cluster/);
    assert.match(status(answer(summary('a')), offline).text, /some nodes gave no answer$/);
});

test('a UPS on a silent node keeps its line without values', () => {
    const {window} = load();
    const rows = window.upsClusterRows([
        {node: 'a', report: null, problem: 'Node is offline'},
        answer(summary('b', [], [['rack', 'a']]))], String);
    assert.deepEqual([rows.units[0].place, rows.units[0].state, rows.units[0].open], ['a', 'Node is offline', null]);
    assert.deepEqual([rows.nodes[0].service, rows.nodes[0].kind, rows.nodes[0].open], ['Node is offline', 'muted', null]);
});

test('old, withheld and unreadable readings show no values', () => {
    const {window, clock} = load();
    const withheld = {owner_state: 'changed', owner_ready: false, current_reading_withheld: true, recent_sample: false};
    const node = answer(summary('a', [device('a', 'fine', clock.now), device('a', 'swap', clock.now, withheld),
        {device: 'busy', state: 'busy', report: null}, device('a', 'future', clock.now + 60000)]));
    const rows = () => window.upsClusterRows([node], String).units;
    assert.deepEqual(plain(rows().map(row => row.state)), ['On mains power',
        'Current values are hidden: UPS not confirmed', 'The saved readings cannot be read: in use', 'No recent reading']);
    assert.deepEqual(plain(rows().map(row => row.charge ?? null)), [100, null, null, null]);
    clock.now += 180000;
    assert.equal(rows()[0].state, 'Collection has stopped');
    assert.equal(rows()[0].charge, undefined);
});

test('an unexpected summary is never shown', () => {
    const {window, clock} = load();
    const make = () => summary('a', [device('a', 'rack', clock.now)], [['rack', 'a'], ['nas', null, 'nas']]);
    assert.ok(window.upsSummaryReport(make(), 'a'));
    for (const change of [
        data => {data.schema = 'ups-summary-v2';},
        data => {data.node = 'b';},
        data => {data.service = 1;},
        data => {data.devices = Array(17).fill(data.devices[0]);},
        data => {data.devices.push(device('a', 'rack', clock.now, {}, {mode: 'battery', flags: ['OB', 'LB']}));},
        data => {data.powered_by.push({...data.powered_by[0]});},
        data => {data.devices[0].device = '<b>';},
        data => {data.devices[0].state = 'good';},
        data => {data.devices[0].report = null;},
        data => {data.devices[0].report.samples.push({});},
        data => {data.devices[0].state = 'busy';},
        data => {data.devices[0].report.node = 'b';},
        data => {data.devices[0].report.samples[0].source = 'nut:desk';},
        data => {data.powered_by[0].port = '3494';},
        data => {data.powered_by[0].port = 100000;},
        data => {delete data.powered_by[0].port;},
        data => {data.powered_by[0].host = 'both';},
        data => {data.powered_by[1].host = null;},
        data => {data.powered_by[0].ups = '../x';},
        data => {delete data.powered_by;},
    ]) {
        const data = make();
        change(data);
        assert.equal(window.upsSummaryReport(data, 'a'), null, String(change));
    }
    assert.equal(window.upsSummaryReport(null, 'a'), null);
});

// Open the page. "answers" gives the report of a node or an HTTP status.
function openPage(nodes, answers) {
    const Ext = {String: {htmlEncode: value => String(value).replaceAll('<', '&lt;')}, create(name, config) {
        const parts = Object.fromEntries(config.items.filter(item => item.itemId).map(item => {
            const part = {config: item, rows: [], loads: 0, html: item.html, update(html) {part.html = html;},
                getStore: () => ({loadData(rows) {part.rows = rows; part.loads++;}})};
            return ['#' + item.itemId, part];
        }));
        const download = config.tbar.find(item => item.itemId === 'upsClusterDownload');
        download.setDisabled = value => {download.disabled = value;};
        parts['#upsClusterDownload'] = download;
        return {...config, parts, download, down: id => parts[id]};
    }};
    const page = load(Ext);
    const asked = [];
    const opened = [];
    const saved = [];
    const suite = {...sharedStatus(), statusHtml: (kind, text) => kind + ': ' + text,
        downloadText: (name, text) => saved.push({name, text}),
        loadClusterNodeStates(ok, fail) {if (nodes.length) {ok(Object.fromEntries(nodes.map(row => [row.node, row])));} else {fail({});}},
        mapLimit(rows, worker, finish) {
            const results = [];
            let left = rows.length;
            rows.forEach((row, i) => worker(row, result => {results[i] = result; if (!--left) {finish(results);}}));
        },
        loadInventory(node, ok) {opened.push(['inventory', node]); ok();},
        openPage(target) {opened.push([target.select, target.tab]);},
        api(node, route, method, params, ok, fail) {
            asked.push([node, route, method, params.report]);
            const found = answers(node, page.clock.now);
            if (typeof found === 'number') {fail({status: found});} else if (typeof found === 'function') {found(ok);} else {ok(found);}
        }};
    const panel = page.window.PVEToolkitUPS.createCluster(suite, String);
    const [status, units, table] = ['Status', 'Units', 'Nodes'].map(id => panel.parts['#upsCluster' + id]);
    return {...page, panel, status, units, table, asked, opened, saved, tick: () => page.timers.get(1)()};
}
const settle = () => new Promise(done => {setTimeout(done, 5);});

test('the JSON download counts shared sources once and includes no fields supplied by a node', async () => {
    const nodes = ['first-private', 'second-private', 'denied-private'].map(node => ({node, status: 'online'}));
    const page = openPage(nodes, (node, now) => {
        if (node === 'denied-private') {return 403;}
        const shared = ['rack-private', 'first-private'];
        if (node === 'second-private') {
            return summary(node, [], [shared, ['desk-private', null, '192.0.2.7', 3494]], 'private-service');
        }
        return summary(node, [device(node, 'rack-private', now, {serial: 'private-serial'},
            {mode: 'battery', flags: ['OB', 'LB']}), device(node, 'local-private', now)], [shared]);
    });
    const {download} = page.panel;
    assert.equal(download.disabled, true);
    page.panel.listeners.afterrender();
    await download.handler();
    assert.equal(page.saved.length, 0);
    await settle();
    assert.equal(download.disabled, false);
    const refreshed = new Date(page.clock.now).toISOString();
    page.clock.now += 1000;
    await download.handler();
    assert.equal(page.asked.length, 3);
    assert.equal(page.saved.length, 1);
    assert.equal(page.saved[0].name, 'ups-cluster-summary.json');
    assert.deepEqual(JSON.parse(page.saved[0].text), {
        schema: 'ups-cluster-counts-v1', refreshed_at: refreshed,
        nodes: {total: 3, answered: 2, upsmon_running: 1},
        sources: {total: 3, online: 1, battery: 1, bypass: 0, off: 0, unknown: 0,
            unavailable: 1, warning: 0, critical: 1},
    });
});

test('a download rechecks age, withheld readings and unknown mode names without exposing them', async () => {
    const page = openPage([{node: 'lab', status: 'online'}], (node, now) => summary(node, [
        device(node, 'old', now - 178000), device(node, 'other', now, {}, {mode: 'private-mode'}),
        device(node, 'changed', now, {owner_state: 'changed', owner_ready: false,
            current_reading_withheld: true, recent_sample: false}),
    ]));
    page.panel.listeners.afterrender();
    await settle();
    page.clock.now += 1000;
    await page.panel.download.handler();
    assert.deepEqual(JSON.parse(page.saved[0].text).sources, {
        total: 3, online: 0, battery: 0, bypass: 0, off: 0, unknown: 0,
        unavailable: 3, warning: 3, critical: 0,
    });
});

test('a due refresh replaces the old data before download and never reuses it after a refusal', async () => {
    const nodes = [{node: 'lab', status: 'online'}];
    let denied = false;
    const page = openPage(nodes, (node, now) => denied ? 403 : summary(node, [device(node, 'rack', now)]));
    page.panel.listeners.afterrender();
    await settle();
    const {download} = page.panel;
    page.clock.now += 30000;
    denied = true;
    await Promise.all([download.handler(), download.handler()]);
    assert.equal(download.disabled, true);
    assert.equal(page.asked.length, 2);
    assert.equal(page.saved.length, 0);
    denied = false;
    await page.panel.tbar[0].handler();
    assert.equal(download.disabled, false);
    page.clock.now -= 1000;
    nodes.pop();
    await download.handler();
    assert.equal(download.disabled, true);
    assert.equal(page.saved.length, 0);
});

test('an automatic refresh keeps the export button and its keyboard focus', async () => {
    const page = openPage([{node: 'lab', status: 'online'}], (node, now) => summary(node, [device(node, 'rack', now)]));
    page.panel.listeners.afterrender();
    await settle();
    const {download} = page.panel;
    const changes = [];
    download.setDisabled = value => changes.push(value);
    page.clock.now += 30000;
    page.tick();
    // ExtJS moves the focus away from a button that is switched off.
    assert.ok(!changes.includes(true));
    // A click now waits for the new readings. A second click adds no file.
    await Promise.all([download.handler(), download.handler()]);
    assert.ok(!changes.includes(true));
    assert.equal(page.asked.length, 2);
    assert.equal(page.saved.length, 1);
    assert.equal(JSON.parse(page.saved[0].text).refreshed_at, new Date(page.clock.now).toISOString());
    await download.handler();
    assert.equal(page.saved.length, 2);
});

test('a delayed download stops if the page closes or becomes hidden', async () => {
    for (const close of [false, true]) {
        const page = openPage([{node: 'lab', status: 'online'}], node => summary(node));
        page.panel.listeners.afterrender();
        await settle();
        page.clock.now += 31000;
        const pending = page.panel.download.handler();
        if (close) {page.panel.destroyed = true;} else {page.window.document.hidden = true;}
        await pending;
        assert.equal(page.saved.length, 0);
    }
});

test('only a changed cluster status updates the live region', async () => {
    let reading = {charge_percent: 95};
    const page = openPage([{node: 'lab', status: 'online'}], (node, now) =>
        reading ? summary(node, [device(node, 'rack', now, {}, reading)]) : 403);
    const {ariaRole, ariaAttributes} = page.status.config;
    assert.equal(ariaRole, 'status');
    assert.deepEqual(plain(ariaAttributes), {'aria-live': 'polite', 'aria-atomic': 'true'});
    const messages = [];
    const {update} = page.status;
    page.status.update = html => {messages.push(html); update(html);};
    async function refresh(next) {
        reading = next;
        page.clock.now += 31000;
        page.tick();
        await settle();
    }
    page.panel.listeners.afterrender();
    await settle();
    await refresh({charge_percent: 98});
    assert.equal(page.units.rows[0].charge, 98);
    assert.equal(page.table.loads, 1);
    assert.equal(messages.length, 1);
    await refresh({mode: 'battery', flags: ['OB']});
    await refresh({mode: 'battery', flags: ['OB'], charge_percent: 80});
    await refresh({mode: 'battery', flags: ['OB', 'LB']});
    await refresh({});
    await refresh(null);
    assert.deepEqual(messages.map(text => text.split(':')[0]), ['success', 'warning', 'error', 'success', 'info']);
    assert.match(messages[2], /Battery low/);
    assert.doesNotMatch(page.status.html, /rack/);
    assert.equal(page.units.rows.length, 0);
    page.panel.listeners.beforedestroy();
});

test('a refresh that breaks does not block the next download', async () => {
    let reading = {};
    const page = openPage([{node: 'lab', status: 'online'}], (node, now) =>
        summary(node, [device(node, 'rack', now, {}, reading)]));
    page.panel.listeners.afterrender();
    await settle();
    page.clock.now += 31000;
    reading = {mode: 'battery', flags: ['OB']};
    const {update} = page.status;
    page.status.update = () => {throw new Error('the page cannot be drawn');};
    await assert.rejects(page.panel.download.handler(), /cannot be drawn/);
    assert.equal(page.saved.length, 0);
    // The next automatic refresh works again.
    page.status.update = update;
    page.clock.now += 31000;
    page.tick();
    await settle();
    assert.match(page.status.html, /On battery/);
    await page.panel.download.handler();
    assert.equal(page.saved.length, 1);
});

test('the page asks online nodes only and says why others are missing', async () => {
    const nodes = [['f', 'unknown'], ['e', 'offline'], ['d', 'online'], ['c', 'online'], ['b', 'online'], ['a', 'online']]
        .map(([node, status]) => ({node, status}));
    const page = openPage(nodes, (node, now) => ({a: summary('a', [device('a', 'rack', now)]),
        b: 501, c: 595, d: {schema: 'other'}})[node]);
    assert.match(page.status.html, /Loading/);
    page.panel.listeners.afterrender();
    await settle();
    assert.deepEqual(page.asked, ['a', 'b', 'c', 'd'].map(node => [node, 'ups', 'GET', 'summary']));
    assert.deepEqual(plain(page.table.rows.map(row => row.service)), ['upsmon runs and starts with the node',
        'The UPS package is not installed on this node', 'The node cannot be reached',
        'The node gives no usable answer', 'Node is offline', 'Node status is unknown']);
    assert.match(page.status.html, /^info: No UPS reports a problem, but some data is missing/);
    // A line opens the UPS page of its node, if the node has one.
    const {listeners, columns} = page.units.config;
    const record = open => ({get: () => open});
    listeners.itemdblclick(null, record('a'));
    listeners.itemdblclick(null, record(null));
    assert.deepEqual(page.opened, [['inventory', 'a'], ['node/a', 'pve-toolkit-ups']]);
    assert.equal(columns.at(-1).items[0].isActionDisabled(null, 0, 0, null, record(null)), true);
    const cell = columns.find(column => column.dataIndex === 'state').renderer('<b>', {}, record('error'));
    assert.match(cell, /pvetk-state-error.*&lt;b>/);
});

test('the page refreshes itself, lets old readings expire and stops when closed', async () => {
    let result = (node, now) => summary(node, [device(node, 'rack', now)]);
    const page = openPage([{node: 'a', status: 'online'}], (...args) => result(...args));
    page.panel.listeners.afterrender();
    await settle();
    page.clock.now += 5000;
    page.tick();
    await settle();
    // Too early for another request, and nothing on the page has changed.
    assert.deepEqual([page.asked.length, page.units.loads], [1, 1]);
    page.window.document.hidden = true;
    page.clock.now += 60000;
    page.tick();
    assert.equal(page.asked.length, 1);
    page.window.document.hidden = false;
    // While the collector checks the UPS, the reading from before stays.
    result = (node, now) => summary(node, [device(node, 'rack', now, {owner_state: 'check_running',
        owner_ready: false, current_reading_withheld: true, recent_sample: false})]);
    page.tick();
    await settle();
    assert.deepEqual([page.asked.length, page.units.rows[0].state], [2, 'On mains power']);
    // But it is not kept for longer than any other old reading.
    page.clock.now += 120000;
    page.tick();
    assert.deepEqual([page.units.rows[0].state, page.units.rows[0].charge], ['Collection has stopped', undefined]);
    await settle();
    result = () => 403;
    page.clock.now += 30000;
    page.tick();
    await settle();
    assert.equal(page.units.rows.length, 0);
    assert.equal(page.table.rows[0].service, 'You have no permission to read this node');
    page.panel.listeners.beforedestroy();
    assert.equal(page.timers.size, 0);
});

test('readings expire while a slow node is still being asked', async () => {
    let reply;
    let result = (node, now) => summary(node, [device(node, 'rack', now)]);
    const page = openPage([{node: 'a', status: 'online'}], (...args) => result(...args));
    page.panel.listeners.afterrender();
    await settle();
    // The second answer comes only when the test lets it through.
    result = node => ok => {reply = () => ok(summary(node, [device(node, 'rack', page.clock.now)]));};
    const step = async time => {
        page.clock.now += time;
        page.tick();
        await settle();
        const [{state, charge}] = page.units.rows;
        return [state, charge, page.asked.length];
    };
    assert.deepEqual(await step(175000), ['On mains power', 100, 2]);
    assert.deepEqual(await step(5000), ['Collection has stopped', undefined, 2]);
    reply();
    await settle();
    assert.deepEqual([page.units.rows[0].charge, page.asked.length], [100, 2]);
});

test('a battery test does not lead to the advice for a power cut', async () => {
    const {window, clock} = load();
    const advice = async (mode, ...flags) => {
        const report = summary('a', [device('a', 'rack', clock.now, {}, {mode, flags})]);
        const suite = {api(node, route, method, params, ok) {ok(report);}};
        return plain(await window.PVEToolkitUPS.nodeProblems(suite, 'a', String)).map(row => [row.severity, row.advice.slice(0, 15)]);
    };
    assert.deepEqual(await advice('battery', 'OB'), [['warning', 'Check the mains']]);
    assert.deepEqual(await advice('battery', 'OB', 'CAL'), [['warning', 'Look at the pag']]);
    assert.deepEqual(await advice('battery', 'OB', 'CAL', 'LB'), [['critical', 'Check the mains']]);
    assert.deepEqual(await advice('battery', 'OB', 'CAL', 'FSD'), [['critical', 'Check the mains']]);
    assert.deepEqual(await advice('online', 'OL'), []);
});

test('a load above 100 % is a problem in the Datacenter and in the overview', async () => {
    const {window, clock} = load();
    const report = summary('a', [device('a', 'rack', clock.now, {}, {load_percent: 120})]);
    const suite = {api(node, route, method, params, ok) {ok(report);}};
    assert.deepEqual(plain(window.upsClusterRows([answer(report)], String).status),
        {kind: 'warning', text: 'rack (a): On mains power · Load above 100 %'});
    const [row] = await window.PVEToolkitUPS.nodeProblems(suite, 'a', String);
    assert.deepEqual([row.severity, row.message], ['warning', 'On mains power · Load above 100 %']);
});

test('a page without a list of nodes shows no old rows', async () => {
    const nodes = [{node: 'a', status: 'online'}];
    const page = openPage(nodes, (node, now) => summary(node, [device(node, 'rack', now)]));
    page.panel.listeners.afterrender();
    await settle();
    assert.equal(page.units.rows.length, 1);
    nodes.pop();
    page.clock.now += 30000;
    page.tick();
    await settle();
    assert.deepEqual([page.units.rows.length, page.table.rows.length], [0, 0]);
    assert.match(page.status.html, /^error: The nodes of the cluster cannot be read/);
});

test('a new overview waits once for the check of the UPS collector', async () => {
    const now = Date.now();
    const busy = summary('a', [device('a', 'rack', now, {owner_state: 'check_running', owner_ready: false,
        current_reading_withheld: true, recent_sample: false,
        diagnostics: {maintenance_allowed: false, shutdown_allowed: false, findings: ['owner_check_running']}})]);
    const battery = summary('a', [device('a', 'rack', now, {}, {mode: 'battery', flags: ['OB', 'LB']})]);
    const ask = async replies => {
        const {window} = load();
        window.setTimeout = (run, ms) => setTimeout(run, ms === 1500 ? 0 : ms);
        const suite = {api: (node, route, method, params, ok) => ok(replies.shift())};
        const rows = await window.PVEToolkitUPS.nodeProblems(suite, 'a', String);
        return [plain(rows).map(row => row.message), replies.length];
    };
    assert.deepEqual(await ask([busy, battery]), [['On battery · Battery low'], 0]);
    // A check that does not end gets its line. The node is not asked again.
    assert.deepEqual(await ask([busy, busy, battery]), [['Current values are hidden: UPS check in progress'], 1]);
});

test('the overview gets the problems of one node, and nothing for a healthy one', async () => {
    const {window, clock} = load();
    let found = null;
    const suite = {api(node, route, method, params, ok, fail) {
        assert.deepEqual([route, method, params.report], ['ups', 'GET', 'summary']);
        if (typeof found === 'number') {fail({status: found});} else {ok(found);}
    }};
    const ask = async report => {
        found = report;
        return plain(await window.PVEToolkitUPS.nodeProblems(suite, 'a', String));
    };
    const battery = {mode: 'battery', flags: ['OB']};
    // A UPS on another node is listed there, not here.
    assert.deepEqual(await ask(summary('a', [device('a', 'rack', clock.now)], [['rack', 'a'], ['desk', 'b']])), []);
    // Without a UPS nothing is wrong, even if upsmon does not run.
    assert.deepEqual(await ask(summary('a', [], [], 'upsmon_missing')), []);
    const rows = await ask(summary('a', [device('a', 'desk', clock.now, {}, {...battery, flags: ['OB', 'LB']}),
        device('a', 'rack', clock.now, {}, battery)], [['rack', 'a']], 'upsmon_stopped'));
    assert.deepEqual(rows.map(row => [row.severity, row.object, row.message]), [
        ['critical', 'UPS desk', 'On battery · Battery low'], ['warning', 'UPS rack', 'On battery'],
        ['warning', null, 'upsmon does not run, so a power cut never shuts this node down']]);
    assert.match(rows[1].advice, /^Check the mains power/);
    assert.match(rows[2].advice, /systemctl enable --now/);
    // While the collector checks the UPS, the line stays.
    const waiting = summary('a', [{device: 'rack', state: 'busy', report: null}]);
    assert.deepEqual((await ask(waiting)).map(row => row.message), ['On battery']);
    clock.now += 180000;
    const [old] = await ask(waiting);
    assert.deepEqual([old.message, old.advice], ['Collection has stopped', 'Look at the page Power Management of the node']);
    await assert.rejects(ask(403), {status: 403});
    await assert.rejects(ask({schema: 'other'}), /Invalid server response/);
});

test('summary warnings identify unsafe shutdown settings without live NUT calls', async () => {
    const {window, clock} = load();
    const get = code => summary('a', [device('a', 'rack', clock.now)], [['rack', 'a']], code);
    for (const code of ['settings_changed', 'never_shuts_down', 'supplies_too_few', 'upsmon_unknown']) {
        const report = get(code);
        const suite = {api: (node, route, method, params, ok) => ok(report)};
        const rows = await window.PVEToolkitUPS.nodeProblems(suite, 'a', String);
        assert.equal(rows.length, 1, code);
        assert.equal(rows[0].severity, 'warning', code);
        assert.notEqual(window.upsClusterRows([answer(report)], String).status.kind, 'success', code);
    }
});

test('overview does not reuse a cached reading after a refused or invalid summary', async () => {
    const {window, clock} = load();
    window.setTimeout = (run, ms) => setTimeout(run, ms === 1500 ? 0 : ms);
    const valid = summary('a', [device('a', 'rack', clock.now, {}, {mode: 'battery', flags: ['OB', 'LB']})]);
    const waiting = summary('a', [{device: 'rack', state: 'busy', report: null}]);
    let result = valid;
    const suite = {api(node, route, method, params, ok, fail) {
        if (typeof result === 'number') {fail({status: result});} else {ok(result);}
    }};
    const ask = () => window.PVEToolkitUPS.nodeProblems(suite, 'a', String);
    for (const response of [403, 503, {schema: 'other'}]) {
        result = valid;
        assert.match((await ask())[0].message, /Battery low/);
        result = response;
        await assert.rejects(ask);
        result = waiting;
        const [row] = await ask();
        assert.equal(row.severity, 'warning');
        assert.match(row.message, /saved readings cannot be read/);
    }
    // The overview could not even ask: the list of modules was refused.
    result = valid;
    await ask();
    window.PVEToolkitUPS.forgetNode('a');
    result = waiting;
    assert.match((await ask())[0].message, /saved readings cannot be read/);
});

// Keep each reply under test control, including the one retry for a busy UPS.
function pendingOverview() {
    const {window, clock} = load();
    const requests = [], timers = [];
    window.setTimeout = run => timers.push(run);
    const suite = {api(node, route, method, params, ok, fail) {requests.push({node, ok, fail});}};
    const ask = (node = 'a') => window.PVEToolkitUPS.nodeProblems(suite, node, String);
    const low = summary('a', [device('a', 'rack', clock.now, {}, {mode: 'battery', flags: ['OB', 'LB']})]);
    const busy = summary('a', [{device: 'rack', state: 'busy', report: null}]);
    return {requests, timers, ask, low, busy, forget: window.PVEToolkitUPS.forgetNode};
}

test('a late reply cannot restore an alert after refusal or loss of inventory', async () => {
    for (const reason of ['refused', 'invalid', 'forgotten']) {
        const {ask, requests, timers, low, busy, forget} = pendingOverview();
        const late = ask();
        if (reason === 'forgotten') {
            forget('a');
        } else {
            const newer = ask();
            if (reason === 'invalid') {requests[1].ok({});} else {requests[1].fail({status: 403});}
            await assert.rejects(newer);
        }
        requests[0].ok(low);
        await assert.rejects(late, /superseded/);
        const next = ask();
        requests.at(-1).ok(busy);
        await settle();
        assert.equal(timers.length, 1);
        timers.shift()();
        await settle();
        requests.at(-1).ok(busy);
        assert.match((await next)[0].message, /saved readings cannot be read/);
    }
});

test('forgetting a node during the wait cancels its retry only', async () => {
    const {ask, requests, timers, busy, forget} = pendingOverview();
    const pending = ask();
    requests[0].ok(busy);
    await settle();
    const other = ask('b');
    forget('a');
    const cancelled = assert.rejects(pending, /superseded/);
    timers.shift()();
    await cancelled;
    assert.deepEqual(requests.map(row => row.node), ['a', 'b']);
    requests[1].ok(summary('b'));
    assert.deepEqual(plain(await other), []);
});

test('a late failure cannot clear a newer low battery reading', async () => {
    const {ask, requests, low, busy, timers} = pendingOverview();
    const older = ask();
    const current = ask();
    requests[1].ok(low);
    assert.match((await current)[0].message, /Battery low/);
    requests[0].fail({status: 503});
    await assert.rejects(older);
    const next = ask();
    requests[2].ok(busy);
    await settle();
    assert.equal(timers.length, 0);
    assert.match((await next)[0].message, /Battery low/);
});
