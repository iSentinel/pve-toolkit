/* Render the offline UPS view using a local ExtJS tree and Chromium.
 * No HTTP server, running PVE host, credentials or physical UPS required.
 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const path = require('node:path');
const {parseArgs} = require('node:util');

const core = path.resolve(__dirname, '../source/pve9/pve-toolkit-core/usr/share');
const files = {
    '/core.js': path.join(core, 'pve-manager/js/pve-toolkit.js'),
    '/pve2/css/pve-toolkit.css': path.join(core, 'pve-manager/css/pve-toolkit.css'),
    '/view.js': path.join(__dirname, '../addons/ups/pve-toolkit-ups/usr/share/pve-manager/js/pve-toolkit-ups.js'),
};
const upsAsset = '/pve2/js/pve-toolkit-ups.js';
files[upsAsset] = files['/view.js'];
function integrity() {
    return 'sha256-' + createHash('sha256').update(fs.readFileSync(files[upsAsset])).digest('base64');
}
const html = `<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="/ext/theme-crisp/resources/theme-crisp-all.css">
<script src="/ext/ext-all.js"></script>
<script src="/ext/theme-crisp/theme-crisp.js"></script>
<script>window.gettext = text => text;</script>
<script src="/core.js"></script><script src="/view.js"></script>
</head><body></body></html>`;

// Fulfil every permitted URL from a local file. Reject all network traffic.
async function serve(route, root, blocked) {
    const url = new URL(route.request().url());
    const local = url.origin === 'https://ups.invalid';
    if (local && url.pathname === '/') {
        return route.fulfill({contentType: 'text/html', body: html});
    }
    let file = files[url.pathname];
    if (url.pathname.startsWith('/ext/')) {
        file = path.resolve(root, url.pathname.slice(5));
        if (!file.startsWith(root + path.sep)) {file = null;}
    }
    if (!local || !file || !fs.existsSync(file)) {
        blocked.push(url.pathname);
        return route.abort();
    }
    return route.fulfill({path: file});
}

async function mount(page, report) {
    await page.evaluate(data => new Promise(resolve => {
        Ext.onReady(() => {
            const suite = window.PVEToolkit;
            suite.registerModule({
                id: 'ups-preview', title: 'Power Management', order: 90,
                makeConfig: () => window.upsHistoryView(data, gettext, Ext.String.htmlEncode),
            });
            window.preview = Ext.create('Ext.container.Viewport', {
                layout: 'fit',
                items: [{xtype: 'panel', layout: 'fit', title: 'Power Management · Simulator',
                    items: [suite.modules['ups-preview'].makeConfig()]}],
            });
            resolve();
        });
    }), report);
}

// Simulate only the node's answers. The tab, its loader and the package
// check are the real Toolkit code.
function transport({report, digest}) {
    const node = 'lab-node';
    window.requests = [];
    window.digest = digest;
    window.checks = [
        {code: 'upsmon_running', state: 'ok'}, {code: 'role_primary', state: 'ok', ups: 'lab-a', others: 1},
        {code: 'battery_short', state: 'fail', ups: 'lab-a', needed_seconds: 465, available_seconds: 120},
        {code: 'duration_ok', state: 'ok', seconds: 440, guests: 5},
        {code: 'ha_restarts', state: 'warning', guests: 2},
    ];
    function modules() {
        return {core_version: '0.1.0', modules: [{id: 'ups', ready: true, installed: true,
            package: 'pve-toolkit-ups', version: '0.1.0', ui_integrity: window.digest}]};
    }
    function history(data, device) {
        const delta = Date.now() - Date.parse(report.samples.at(-1).time) - 1000;
        const samples = report.samples.map(row => ({...row, source: 'nut:' + device,
            time: new Date(Date.parse(row.time) + delta).toISOString()}));
        Object.assign(data, report, {node, samples, reported_at: new Date().toISOString()});
        if (window.outage) {
            samples.push({time: data.reported_at, source: 'nut:' + device,
                error: 'driver_disconnected', events: ['unavailable', 'driver_disconnected'],
                snapshot: null});
            data.recent_sample = false;
            data.diagnostics = {...report.diagnostics, findings: ['unavailable', 'driver_disconnected']};
        }
        return data;
    }
    // One power cut that is over and one that readings did not cover fully.
    function powerCuts(device) {
        const ago = hours => new Date(Date.now() - hours * 3600000).toISOString();
        const total = (days, count, least, most, longest) => ({days, count, min_seconds: least,
            max_seconds: most, longest_min_seconds: longest, longest_max_seconds: most});
        return {schema: 'ups-outages-v1', node, device, since: ago(2400),
            totals: [total(30, 1, 700, 765, 700), total(365, 2, 5680, null, 4980)], outages: [
                {started: ago(50), ended: ago(49.79), min_seconds: 700, max_seconds: 765,
                    lowest_charge_percent: 71, earlier_enrollment: false},
                {started: ago(1500), ended: ago(1496), min_seconds: 4980, max_seconds: null,
                    lowest_charge_percent: 9, earlier_enrollment: true},
            ]};
    }
    // Values for the charts: a daily rhythm, a power cut and a gap.
    function trend(device, period) {
        const [points, step] = {month: [720, 3600], year: [365, 86400]}[period];
        const start = Math.floor(Date.now() / 1000 / step + 1) * step - points * step;
        const covered = i => i > points / 4 && (i < points / 2 || i > points * 0.55);
        const list = value => Array.from({length: points}, (_, i) => covered(i) ? value(i) : null);
        const cut = i => i === Math.floor(points * 0.8);
        const wave = i => Math.sin(i * 2 * Math.PI / 24);
        const metric = (mean, less, more) => ({low: list(i => mean(i) - less(i)), mean: list(mean),
            high: list(i => mean(i) + more(i))});
        const small = () => 2;
        return {schema: 'ups-trend-v1', node, device, period, since: new Date((start + points / 4 * step) * 1000)
            .toISOString(), start: new Date(start * 1000).toISOString(), step_seconds: step,
        coverage_percent: Array.from({length: points}, (_, i) => covered(i) ? 99.5 : 0), metrics: {
            charge_percent: metric(i => cut(i) ? 80 : 100, i => cut(i) ? 40 : 0, i => cut(i) ? 20 : 0),
            load_percent: metric(i => Math.round(35 + 10 * wave(i)), small, () => 12),
            runtime_seconds: metric(i => Math.round(2400 - 400 * wave(i)), () => 120, () => 120),
            input_volts: metric(i => Math.round(230 + 4 * wave(i)), i => cut(i) ? 60 : 2, small),
            output_volts: metric(() => 230, () => 1, () => 1),
        }};
    }
    window.Proxmox = {Utils: {API2Request(req) {
        if (req.url.endsWith('/modules')) {req.success({result: {data: modules()}}); return;}
        window.requests.push([req.method, req.url, req.params.report || req.params.device || 'list']);
        if (window.denied) {req.failure({status: 403}); return;}
        if (req.params.report === 'shutdown') {
            req.success({result: {data: {schema: 'ups-shutdown-v1', node, result: 'not_ready',
                checked_at: new Date().toISOString(), checks: window.checks}}});
            return;
        }
        if (req.params.report === 'outages') {
            req.success({result: {data: powerCuts(req.params.device)}});
            return;
        }
        if (['month', 'year'].includes(req.params.report)) {
            req.success({result: {data: trend(req.params.device, req.params.report)}});
            return;
        }
        const data = {schema: 'ups-devices-v1', node, devices: window.names || ['lab-a', 'lab-b'],
            unavailable: window.skipped || 0};
        req.success({result: {data: req.params.device ? history(data, req.params.device) : data}});
    }}};
    // Open the tab as the node menu does: a new card each time.
    window.openTab = name => {
        window.PVEToolkit.invalidateModuleInventory();
        window.preview.removeAll(true);
        window.card = window.preview.add({xtype: 'pveToolkitUPSCard', nodename: name});
    };
}

async function refuseAsset(page, node) {
    const before = await page.evaluate(() => window.requests.length);
    await page.evaluate(name => window.openTab(name), node);
    await page.getByText(/Cannot load the matching UPS interface/).waitFor();
    assert.equal(await page.evaluate(() => window.requests.length), before);
}

async function checkAsset(page) {
    // The preview already loaded a global. Neither a missing file nor a
    // different build from the web node may fall back to that global.
    const url = 'https://ups.invalid' + upsAsset + '?*';
    await page.route(url, route => route.fulfill({status: 404}), {times: 1});
    await refuseAsset(page, 'lab-node');
    await page.route(url, route => route.fulfill({contentType: 'application/javascript',
        body: 'window.unexpectedScriptRan = true;'}), {times: 1});
    await refuseAsset(page, 'lab-node');
    assert.equal(await page.evaluate(() => window.unexpectedScriptRan), undefined);
    await page.evaluate(() => window.openTab('lab-node'));
}

// The page clock is under our control, so the next automatic refresh can
// be reached without waiting for it.
async function automaticRefresh(page) {
    await page.clock.fastForward(20000);
}

async function checkOutage(page, panel, output) {
    await page.evaluate(() => {window.outage = true; window.skipped = 2;});
    await automaticRefresh(page);
    await panel.locator('[role=status]').getByText('UPS driver disconnected').waitFor();
    await panel.getByText('Histories that cannot be read: 2', {exact: true}).waitFor();
    const cards = panel.locator('.pvetk-suite-module-card:visible');
    assert.equal(await cards.count(), 5);
    for (const card of await cards.all()) {
        assert.equal(await card.locator('div').first().innerText(), '—');
    }
    if (output) {await page.screenshot({path: path.join(output, 'driver-disconnected.png')});}
    await panel.getByRole('tab', {name: 'History'}).click();
    const missing = panel.locator('.x-grid:visible').getByText('UPS driver disconnected').first();
    await missing.waitFor();
    await page.evaluate(() => {window.outage = false; window.skipped = 0;});
    await automaticRefresh(page);
    // New rows arrive in the open History table; the tab is not changed.
    await missing.waitFor({state: 'hidden'});
    assert.equal(await panel.getByRole('tab', {name: 'History'}).getAttribute('aria-selected'), 'true');
    assert.equal(await panel.getByText('Histories that cannot be read: 2').count(), 0);
}

async function checkPowerCuts(page, panel, output) {
    await panel.getByRole('tab', {name: 'Power cuts'}).click();
    await panel.getByText('measured 1 h 23 min', {exact: true}).waitFor();
    await panel.getByText(/Last 365 days: 2 /).waitFor();
    if (output) {await page.screenshot({path: path.join(output, 'power-cuts.png')});}
    await panel.getByRole('tab', {name: 'Overview'}).click();
}

// Check the charts of a month and a year, the values under the mouse and
// that the table below the charts keeps some space.
async function checkCharts(page, panel, output) {
    for (const [name, text] of [['30 days', 'one hour'], ['365 days', '24 hours']]) {
        await panel.getByRole('tab', {name}).click();
        await panel.getByText(`Each point covers ${text}.`).waitFor();
        const chart = panel.locator('svg[data-metric=load_percent]:visible');
        const box = await chart.boundingBox();
        await page.mouse.move(box.x + box.width * 0.9, box.y + box.height / 2);
        await panel.getByText(/^\d{4}-\d\d-\d\d \d\d:\d\d: \d+ % \(\d+ % – \d+ %\)$/).waitFor();
        assert.equal(await panel.locator('svg[data-metric]:visible').count(), 5);
        const slider = panel.getByRole('slider', {name: 'Load', exact: true});
        await slider.press('Home');
        assert.match(await slider.getAttribute('aria-valuetext'), /No readings/);
        await slider.press('End');
        const last = await slider.getAttribute('aria-valuetext');
        assert.match(last, / %/);
        await slider.press('ArrowLeft');
        assert.notEqual(await slider.getAttribute('aria-valuetext'), last);
        await slider.press('ArrowRight');
        assert.equal(await slider.getAttribute('aria-valuetext'), last);
        const table = await panel.locator('.x-grid-view:visible').boundingBox();
        assert.ok(table.height >= 80, 'the table with the values is too low: ' + table.height);
        if (output) {await page.screenshot({path: path.join(output, name.replace(' ', '-') + '.png')});}
    }
    await panel.getByRole('tab', {name: 'Overview'}).click();
}

async function checkShutdown(page, panel, output) {
    await panel.getByRole('tab', {name: 'Shutdown'}).click();
    await panel.getByText(/^This node is not ready to be shut down/).waitFor();
    await panel.getByText(/Time left at low battery: 120\s*s · Time needed: 465\s*s$/).waitFor();
    if (output) {await page.screenshot({path: path.join(output, 'shutdown.png')});}
    await panel.getByRole('tab', {name: 'Overview'}).click();
}

async function checkNode(page, report, output) {
    await page.evaluate(transport, {report, digest: integrity()});
    await checkAsset(page);
    const panel = page.locator('body');
    await panel.getByText('nut:lab-a', {exact: true}).waitFor();
    await panel.locator('.x-form-arrow-trigger').click();
    await page.locator('.x-boundlist-item').filter({hasText: 'lab-b'}).click();
    await panel.getByText('nut:lab-b', {exact: true}).waitFor();
    if (output) {await page.screenshot({path: path.join(output, 'node-preview.png')});}
    await checkPowerCuts(page, panel, output);
    await checkCharts(page, panel, output);
    await checkShutdown(page, panel, output);
    await checkOutage(page, panel, output);
    await page.evaluate(() => {window.names = ['lab-a']; window.skipped = 1;});
    await panel.getByRole('button', {name: 'Refresh'}).click();
    await panel.getByText('This UPS is not available now. Select another one.').waitFor();
    assert.equal(await panel.locator('svg').count(), 0);
    await page.evaluate(() => {window.denied = true;});
    await automaticRefresh(page);
    await panel.getByText(/^No answer: the node cannot be reached/).waitFor();
    assert.equal(await panel.locator('svg').count(), 0);
    assert.equal(await panel.getByText('Histories that cannot be read: 1').count(), 0);
    const requests = await page.evaluate(() => window.requests);
    assert.ok(requests.some(r => r[2] === 'shutdown'));
    // The charts change slowly: one request for each selected UPS is enough.
    assert.equal(requests.filter(r => r[2] === 'month').length, 2);
    assert.equal(requests.filter(r => r[2] === 'year').length, 2);
    assert.deepEqual(requests.map(r => r[2]).filter(name => !['shutdown', 'month', 'year'].includes(name)), ['list', 'lab-a', 'outages',
        ...Array(3).fill(['list', 'lab-b', 'outages']).flat(), 'list', 'list']);
    for (const [method, url] of requests) {
        assert.equal(method, 'GET');
        assert.equal(url, '/nodes/lab-node/toolkit/ups');
    }
    // A closed tab asks nothing more.
    await page.evaluate(() => window.card.destroy());
    await automaticRefresh(page);
    assert.equal(await page.evaluate(() => window.requests.length), requests.length);
    // Another node may report a different build with the same package version.
    await page.evaluate(() => {window.digest = 'sha256-' + 'A'.repeat(43) + '=';});
    await refuseAsset(page, 'lab-second');
}

// Answers of a cluster: node "alpha" has two UPSes, "beta" uses one of them
// and one of another system, "gamma..." has a long name and is off and "delta" lacks the package.
function clusterTransport({report, digest}) {
    window.digest = digest;
    window.denied = false;
    window.opened = [];
    const single = Proxmox.Utils.API2Request;
    const status = {alpha: 'online', beta: 'online', ['gamma' + 'x'.repeat(40)]: 'offline', delta: 'online'};
    const powered = (...rows) => rows.map(([ups, node, host]) => ({ups, node, host, port: null, power: 1}));
    function device(node, name, changes) {
        const time = new Date(Date.now() - 1000).toISOString();
        const good = report.samples.find(row => row.snapshot && row.snapshot.mode === 'online');
        return {device: name, state: 'ok', report: {...report, node, recent_sample: true,
            samples: [{...good, time, source: 'nut:' + name, events: [], snapshot: {...good.snapshot, ...changes}}]}};
    }
    const summaries = {
        alpha: () => ({service: 'upsmon_running', minimum_supplies: 1, powered_by: powered(['rack', 'alpha', null]), devices: [
            device('alpha', 'desk', {}), device('alpha', 'rack', window.mainsBack ? {} : {mode: 'battery', flags: ['OB', 'DISCHRG']})]}),
        beta: () => ({service: 'upsmon_not_at_boot', minimum_supplies: 1, devices: [],
            powered_by: powered(['rack', 'alpha', null], ['nas', null, '192.0.2.9'])}),
    };
    Proxmox.NodeName = 'alpha';
    Proxmox.Utils.API2Request = req => {
        if (req.url.startsWith('/cluster/resources')) {
            req.success({result: {data: Object.keys(status).map(node => ({type: 'node', node, status: status[node]}))}});
        } else if (req.params?.report === 'summary') {
            const node = req.url.split('/')[2];
            window.requests.push([req.method, req.url, 'summary']);
            if (!summaries[node]) {
                // PVE puts the status of a refused request into the body.
                req.failure({status: 200, result: {success: 0, status: 501}});
                return;
            }
            req.success({result: {data: {schema: 'ups-summary-v1', node, ...summaries[node]()}}});
        } else {single(req);}
    };
    window.PVEToolkit.openPage = target => window.opened.push(target.select);
    window.PVEToolkit.invalidateModuleInventory();
    window.preview.removeAll(true);
    window.card = window.preview.add({xtype: 'pveToolkitUPSCard', nodename: 'alpha', clusterScope: true});
}

// Check the page of the Datacenter: tables, refresh, jump to a node.
async function checkCluster(page, report, output) {
    await page.evaluate(clusterTransport, {report, digest: integrity()});
    const panel = page.locator('body');
    await panel.getByText('rack (alpha): On battery; The shutdown by NUT needs attention on: beta', {exact: true}).waitFor();
    const powers = 'alpha, beta (runs on without it by its settings, not confirmed now); not all nodes answered';
    for (const text of [powers, 'Other system: 192.0.2.9', 'No readings are collected', 'Node is offline',
        'The UPS package is not installed on this node', 'rack (alpha), nas (192.0.2.9): by the settings any one of them may fail; not confirmed now: rack, nas']) {
        await panel.getByText(text, {exact: true}).waitFor();
    }
    const cut = await page.locator('.x-grid-cell-inner').evaluateAll(cells =>
        cells.filter(cell => cell.scrollWidth > cell.clientWidth).map(cell => cell.innerText));
    assert.deepEqual(cut, []);
    if (output) {await page.screenshot({path: path.join(output, 'datacenter.png')});}
    // PVE leaves this width for the page in a window of 1280 pixels.
    const size = page.viewportSize();
    await page.setViewportSize({...size, width: 683});
    await page.clock.runFor(1000);
    const overflow = await page.locator('.x-grid-view').evaluateAll(views =>
        views.map(view => view.scrollWidth - view.clientWidth));
    assert.deepEqual(overflow, [0, 0]);
    await page.setViewportSize(size);
    await panel.getByText(powers, {exact: true}).dblclick();
    assert.deepEqual(await page.evaluate(() => window.opened), ['node/alpha']);
    await page.evaluate(() => {window.mainsBack = true;});
    await page.clock.runFor(35000);
    await panel.getByText('The shutdown by NUT needs attention on: beta', {exact: true}).waitFor();
    // A closed page asks nothing more.
    await page.evaluate(() => window.card.destroy());
    const count = await page.evaluate(() => window.requests.length);
    await page.clock.runFor(70000);
    assert.equal(await page.evaluate(() => window.requests.length), count);
}

async function check(page, options, report) {
    const failures = [];
    page.on('pageerror', error => {failures.push(error.message); console.error(error.message);});
    const root = path.resolve(options.ext);
    await page.route('**/*', route => serve(route, root, failures));
    await page.clock.install();
    await page.goto('https://ups.invalid/');
    await mount(page, report);
    const tabs = page.getByRole('tab');
    const count = await tabs.count();
    assert.equal(count, 3);
    for (let index = 0; index < count; index++) {
        await tabs.nth(index).click();
        const grid = page.locator('.x-grid:visible').first();
        await grid.waitFor();
        const text = await grid.innerText();
        assert.ok(text.includes(['simulator', 'On mains power', 'Battery low'][index]));
        if (index === 0) {
            assert.equal(await grid.locator('.pvetk-suite-module-card svg').count(), 5);
            assert.ok(text.includes('Measured time on battery'));
            assert.ok(text.includes('Lowest charge on battery'));
        }
        if (index === 1) {
            const cell = grid.locator('.x-grid-cell-inner').first();
            assert.match(await cell.innerText(), /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);
            assert.ok(await cell.evaluate(el => el.scrollWidth <= el.clientWidth));
        }
        if (options.output) {
            const file = ['overview', 'history', 'events'][index] + '.png';
            await page.screenshot({path: path.join(options.output, file)});
        }
    }
    await checkNode(page, report, options.output);
    await checkCluster(page, report, options.output);
    assert.deepEqual(failures, []);
}

async function main() {
    const {values} = parseArgs({options: {
        help: {type: 'boolean'}, ext: {type: 'string'}, chrome: {type: 'string'},
        report: {type: 'string'}, output: {type: 'string'}, 'dry-run': {type: 'boolean'},
    }});
    if (values.help || values['dry-run']) {
        console.log('node tools/ups_browser_check.js --ext DIR --chrome FILE ' +
            '--report SIMULATOR.json [--output DIR] [--dry-run]');
        return;
    }
    const report = JSON.parse(fs.readFileSync(values.report, 'utf8'));
    assert.ok(report.samples.every(row => row.source === 'simulator'));
    const {chromium} = require('playwright');
    const browser = await chromium.launch({executablePath: values.chrome,
        headless: true, chromiumSandbox: true});
    try {
        const page = await browser.newPage({viewport: {width: 1180, height: 650},
            serviceWorkers: 'block'});
        page.setDefaultTimeout(6000);
        await check(page, values, report);
        console.log(JSON.stringify({result: 'PASS', tabs: 7, mixedBuild: true, outage: true, cluster: true, installed: false}));
    } finally {
        await browser.close();
    }
}

main().catch(error => {console.error(error); process.exitCode = 1;});
