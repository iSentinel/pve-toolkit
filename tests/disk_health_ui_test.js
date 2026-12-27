/* Check the page "Disk health" of a node with made-up answers. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const core = require('./core_ui_source');
const i18n = require('./i18n_runtime');
const ui = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui');
const russian = JSON.parse(fs.readFileSync(path.join(ui, 'i18n-ru.json'), 'utf8'));

// Load the Core files with stand-ins for ExtJS and PVE.
function load() {
    const window = {setTimeout() {}, clearTimeout() {}};
    const Ext = {define() {}, isArray: Array.isArray, String: {htmlEncode: text => text.replace(/</g, '&lt;')},
        Date: {format: date => date.toISOString().slice(0, 10)},
        Array: {each: (rows, run) => rows.forEach(run)},
        Object: {each: (object, run) => Object.keys(object).forEach(key => run(key, object[key]))}};
    vm.runInNewContext(i18n + core, {window, Ext, Proxmox: {NodeName: 'a', defaultLang: 'en', Utils: {}}, performance,
        gettext: String, get PVEToolkitI18n() { return window.PVEToolkitI18n; }});
    return window.PVEToolkit.diskHealth;
}

const plain = value => JSON.parse(JSON.stringify(value));
const SOURCE = {service: 'active', virtualization: 'none', log_dir: true};
const disk = more => ({id: 'Example_SSD-S1.nvme', protocol: 'nvme', model: 'Example SSD', serial: 'S1', devices: ['nvme0n1'],
    present: true, last_time: 1798350000, latest: {}, change: {}, temperature_max: null, problems: [], resets: [], ...more});
const answer = (disks, more) => ({disks, without_history: [], source: SOURCE, ...more});

test('a value that the disk does not record is not shown as zero', () => {
    const D = load();
    const [row] = D.rows(answer([disk({latest: {temperature: 41, media_errors: 0}, temperature_max: 44})]));
    assert.equal(row.temperature, '41 °C (max 44 °C)');
    assert.equal(row.wear, 'Not recorded');
    assert.equal(row.errors, 'not corrected: 0');
    assert.equal(row.severity, 'ok');
    assert.equal(row.result, 'No problem in the recorded data');
});

test('the change of the period stands next to the value', () => {
    const D = load();
    const [row] = D.rows(answer([disk({latest: {wear_used: 91, media_errors: 3, reallocated: 2, pending: 1},
        change: {wear_used: 1, media_errors: 2, reallocated: 0},
        problems: [{code: 'wear_high', severity: 'warning'}, {code: 'errors_grew', severity: 'warning'}]})]));
    assert.equal(row.wear, '91 % (+1)');
    assert.equal(row.errors, 'not corrected: 3 (+2); moved sectors: 2; waiting sectors: 1');
    assert.equal(row.severity, 'warning');
    assert.match(row.result, /90 %.*New errors/);
    assert.match(row.advice, /Plan the replacement/);
});

test('the most serious disk comes first and decides the sentence above the table', () => {
    const D = load();
    const rows = D.rows(answer([disk({devices: ['sdb']}),
        disk({id: 'B-S2.ata', devices: ['sda'], problems: [{code: 'critical_warning', severity: 'critical'}]}),
        disk({id: 'C-S3.ata', devices: [], present: false, problems: [{code: 'not_connected', severity: 'info'}]})]));
    assert.deepEqual(rows.map(row => [row.device, row.severity]), [['sda', 'critical'], ['Not connected', 'info'], ['sdb', 'ok']]);
    assert.equal(D.verdict(rows).state, 'critical');
    assert.deepEqual(plain(D.verdict(rows.slice(1))), {state: 'info', text: 'No problem was found in the recorded data'});
    assert.equal(D.verdict([]).state, 'unknown');
});

test('a disk without history says why, and it is never healthy', () => {
    const D = load();
    const empty = {device: 'vda', model: '', serial: ''};
    const reason = source => D.rows({disks: [], without_history: [empty], source})[0];
    assert.match(reason({...SOURCE, virtualization: 'kvm'}).result, /virtual machine/);
    assert.match(reason({...SOURCE, service: 'inactive'}).result, /does not run/);
    assert.match(reason(SOURCE).result, /smartmontools 7\.5/);
    const [row] = D.rows({disks: [], without_history: [empty], source: SOURCE});
    assert.deepEqual([row.severity, row.history, row.wear], ['unknown', false, 'Not recorded']);
    assert.equal(D.verdict([row]).state, 'unknown');
});

test('files that were not read keep the result from being good', () => {
    const D = load();
    const rows = D.rows(answer([disk({})], {unreadable: 1}));
    assert.deepEqual(plain(D.verdict(rows, rows.incomplete)), {state: 'unknown', text: 'Some data of the disks could not be read'});
    const bad = D.rows(answer([disk({problems: [{code: 'pending', severity: 'warning'}]})], {truncated: true}));
    assert.equal(D.verdict(bad, bad.incomplete).state, 'warning');
});

test('missing evidence gives Unknown and keeps a warning', () => {
    const D = load();
    const unknown = code => ({code, severity: 'unknown'});
    // The list of connected disks failed: a fresh file alone is not a good result.
    const blind = D.rows(answer([disk({present: null, devices: [], problems: [unknown('connection_unknown')]})], {connected_known: false}));
    assert.deepEqual([blind[0].severity, blind[0].device, blind.incomplete], ['unknown', 'Unknown', true]);
    assert.equal(D.verdict(blind, blind.incomplete).state, 'unknown');
    // Damaged newest lines with an older warning.
    const damaged = D.rows(answer([disk({problems: [{code: 'errors_grew', severity: 'warning'}, unknown('latest_damaged')]})]));
    assert.equal(damaged[0].severity, 'warning');
    assert.match(damaged[0].result, /New errors.*damaged/);
    for (const code of ['latest_damaged', 'values_missing', 'file_cut']) {
        assert.equal(D.rows(answer([disk({problems: [unknown(code)]})]))[0].severity, 'unknown');
    }
    const link = D.rows(answer([disk({problems: [{code: 'link_errors_grew', severity: 'warning'}]})]))[0];
    assert.match(link.advice, /cable/);
});

test('a chart is drawn only for values that exist', () => {
    const D = load();
    const points = [{time: 1798000000, temperature: 40}, {time: 1798086400, temperature: 45}, {time: 1798172800}];
    const html = D.historyHtml({points, resets: [], truncated: false});
    assert.equal((html.match(/<svg/g) || []).length, 1);
    assert.match(html, /Temperature<\/b>: 40 °C … 45 °C/);
    assert.match(html, /2026-12-2\d/);
    assert.match(D.historyHtml({points: [], resets: [], truncated: false}), /No reading in this period/);
    const notes = D.historyHtml({points, resets: [{metric: 'power_on_hours', time: 1}], truncated: true});
    assert.match(notes, /too large/);
    assert.match(notes, /counter went down/);
    // One reading is still a chart.
    assert.match(D.chartHtml(points.slice(0, 1), 'temperature', 'Temperature', ' °C'), /40 °C</);
});

test('every text of the page has a Russian translation', () => {
    const D = load();
    const texts = [...Object.values(D.RULES).flat(), ...D.METRICS.map(row => row[1]),
        ...['kvm', 'none'].flatMap(virtualization => ['active', 'failed'].map(service => D.noHistoryReason({virtualization, service}))),
        D.verdict([]).text, D.verdict([{severity: 'ok'}]).text, D.verdict([{severity: 'ok'}], true).text,
        ...['critical', 'warning', 'unknown'].map(severity => D.verdict([{severity}]).text)];
    assert.deepEqual(texts.filter(text => text && !russian[text]), []);
});
