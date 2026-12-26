/* Native Journal adapter tests; execute the complete diagnostics asset. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const status = require('./status_runtime');
const asset = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit-pve-diagnostics.js');
const code = fs.readFileSync(asset, 'utf8');

function fixture() {
    const timers = status();
    const requests = [], legacy = [], classes = {};
    const S = {...timers, api: (...args) => legacy.push(args)};
    vm.runInNewContext(code, {window: {PVEToolkit: S, gettext: x => x},
        Ext: {define: (name, definition) => { classes[name] = definition; }, Array:{filter:(rows,fn)=>rows.filter(fn)}},
        Proxmox: {Utils: {API2Request: options => requests.push(options), setErrorMask() {}}}});
    return {S, requests, legacy, classes, timers: timers.timers};
}
function entry(overrides = {}) {
    return {t: 1795881997000000, p: 6, id: 'pvedaemon', msg: 'synthetic log', ...overrides};
}
function normalized(value) { return JSON.parse(JSON.stringify(value)); }

test('native journal uses authenticated bounded GET for both units', () => {
    const {S, requests, legacy} = fixture();
    for (const unit of ['pveproxy', 'pvedaemon']) {
        S.loadDiagnosticLogs('pve-01', unit, () => {}, assert.fail);
        const request = requests.at(-1);
        assert.equal(request.url, '/nodes/pve-01/journal');
        assert.equal(request.method, 'GET');
        assert.equal(request.timeout, 15000);
        assert.deepEqual(normalized(request.params), {unit, lastentries: 1000, structured: 1});
    }
    assert.equal(legacy.length, 0);
});

test('structured entries retain timestamp, priority and raw message; skip metadata', () => {
    const {S} = fixture();
    const rows = normalized(S.nativeJournalRows([{ty: 'cursor', c: 'a'},
        {ty: 'host', h: 'fixture'}, entry({p: 3, msg: '<literal>'}),
        {ty: 'cursor', c: 'b'}], 'pvedaemon'));
    assert.equal(rows.length, 1);
    assert.equal(rows[0].sort_time, 1795881997000);
    assert.equal(rows[0].level, 'ERROR');
    assert.equal(rows[0].message, '<literal>');
    assert.equal(JSON.parse(rows[0].raw).msg, '<literal>');
});

test('reject malformed and oversized journal responses without partial success', () => {
    const {S} = fixture();
    for (const data of [null, {}, [null], [entry({p: 8})], [entry({t: '0'})],
        [entry({msg: {}})], [entry({ty: 'unexpected'})], Array(1001).fill(entry())]) {
        assert.equal(S.nativeJournalRows(data, 'pveproxy'), null);
    }
    assert.deepEqual(normalized(S.nativeJournalRows([], 'pveproxy')), []);
});

test('invalid source or node does not dispatch any request', () => {
    const {S, requests, legacy} = fixture();
    let failed = 0;
    for (const [node, source] of [['bad/node', 'pveproxy'], ['pve', 'initiator'],
        [null, 'pvedaemon'], [123, 'suite'], ['pve', 'arbitrary']]) {
        S.loadDiagnosticLogs(node, source, assert.fail, () => { failed++; });
    }
    assert.equal(failed, 5);
    assert.equal(requests.length + legacy.length, 0);
});

test('module logs use the existing endpoint only for retained sources', () => {
    const {S, requests, legacy} = fixture();
    S.parseLogLine = (line, source) => ({line, source});
    let rows;
    S.loadDiagnosticLogs('pve', 'suite', result => { rows = result; }, assert.fail);
    assert.equal(requests.length, 0);
    assert.equal(legacy[0][1], 'logs');
    assert.equal(legacy[0][2], 'GET');
    legacy[0][4]({ok: true, lines: ['fixture']});
    assert.deepEqual(normalized(rows), [{line: 'fixture', source: 'suite'}]);
});

test('API failure or malformed response is not a successful empty journal', () => {
    const {S, requests, legacy} = fixture();
    let failed = 0;
    S.loadDiagnosticLogs('pve', 'pveproxy', assert.fail, () => { failed++; });
    requests[0].success({result: {data: [null]}});
    requests[0].failure({status: 403});
    S.loadDiagnosticLogs('pve', 'suite', assert.fail, () => { failed++; });
    legacy[0][4]({ok: false, lines: []});
    assert.equal(failed, 3);
});

function alertsFixture() {
    const result = fixture(), snapshots = [], summaries = [], rows = [];
    result.S.loadSnapshot = (success, failure) => snapshots.push({success, failure});
    result.S.alive = panel => !panel.destroyed;
    result.S.statusHtml = (state, message) => ({state, message});
    const panel = Object.assign({}, result.classes['PVEToolkit.Alerts'], {
        search: {getValue: () => ''}, severity: {getValue: () => 'all'},
        store: {removeAll: () => { rows.length = 0; },
            loadData: values => { rows.length = 0; rows.push(...values); }},
        summary: {update: summary => summaries.push(summary)},
        grid: {setLoading: () => {}}
    });
    return {...result, panel, snapshots, summaries, rows};
}

test('complete observation renders without an automatic POST or persistent action', () => {
    const {panel, snapshots, rows, summaries, requests, legacy} = alertsFixture();
    panel.reload();
    snapshots[0].success({complete: true, alerts: [{severity: 'warning', message: 'fixture'}]});
    assert.equal(rows.length, 1);
    assert.match(summaries.at(-1).message, /no history is written/);
    assert.equal(requests.length + legacy.length, 0);
    assert.equal(panel.sync, undefined);
    assert.equal(panel.actionSelected, undefined);
});

test('partial or failed observations do not indicate cluster health', () => {
    const {panel, snapshots, summaries, rows, legacy} = alertsFixture();
    panel.reload();
    snapshots[0].success({complete: false, alerts: []});
    assert.match(summaries.at(-1).message, /Incomplete observation/);
    panel.reload();
    snapshots[1].failure({status: 403});
    assert.match(summaries.at(-1).message, /health is unknown/);
    assert.equal(rows.length, 0);
    assert.equal(legacy.length, 0);
});

test('an old alert list is marked, a list that is gone is not', () => {
    const {panel, snapshots, summaries, rows, timers} = alertsFixture();
    panel.reload();
    assert.equal(timers.size, 0);
    snapshots[0].success({complete: true, alerts: [{message: 'fixture'}]});
    [...timers.values()][0]();
    assert.equal(summaries.at(-1).state, 'warning');
    assert.match(summaries.at(-1).message, /Stale snapshot/);
    assert.equal(rows.length, 1);
    panel.reload();
    snapshots[1].failure({status: 596});
    assert.match(summaries.at(-1).message, /did not answer in time/);
    assert.equal(timers.size, 0);
});

test('obsolete alert snapshots cannot overwrite current or destroyed views', () => {
    const {panel, snapshots, rows, summaries} = alertsFixture();
    panel.reload();
    panel.reload();
    snapshots[1].success({complete: true, alerts: [{message: 'new'}]});
    snapshots[0].success({complete: true, alerts: [{message: 'old'}]});
    assert.equal(rows[0].message, 'new');
    panel.reload();
    panel.destroyed = true;
    const count = summaries.length;
    snapshots[2].success({complete: true, alerts: [{message: 'late'}]});
    assert.equal(rows.length, 0);
    assert.equal(summaries.length, count);
});

test('malformed alert snapshot fails closed', () => {
    const {panel, snapshots, summaries, rows, legacy} = alertsFixture();
    panel.reload();
    snapshots[0].success({complete: true, alerts: [null]});
    assert.match(summaries.at(-1).message, /health is unknown/);
    assert.equal(rows.length + legacy.length, 0);
});

test('retired persistent alerts endpoints and database helpers are not shipped', () => {
    const perl = fs.readFileSync(path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share/perl5/PVE/API2/PVEToolkit.pm'), 'utf8');
    for (const value of ['pve-toolkit-alerts-sync', 'pve-toolkit-alert-action', 'alerts-sync', 'alert-action',
        'pve-toolkit-alerts', '_alert_db_locked', 'alerts.json', 'alerts.lock']) {
        assert.ok(!perl.includes(value), value);
        assert.ok(!code.includes(value), value);
    }
});

function logsFixture() {
    const result=fixture(), pending=[], summaries=[], downloads=[];
    const S=result.S;
    S.alive=panel=>!panel.destroyed;
    S.loadDiagnosticLogs=(node,source,success,failure)=>pending.push({source,success,failure});
    S.statusHtml=(state,message)=>({state,message});
    S.logBadgeKind=()=> 'info';
    S.downloadText=(...args)=>downloads.push(args);
    const panel=Object.assign({},result.classes['PVEToolkit.Logs'], {
        nodename:'node', source:{value:'suite',getValue(){return this.value;}},
        search:{value:'',getValue(){return this.value;}},level:{getValue:()=> 'all'},
        grid:{setLoading(){}}, detailBtn:{setDisabled(v){this.disabled=v;}},
        logDownloadBtn:{setDisabled(v){this.disabled=v;}},
        reportDownloadBtn:{setDisabled(v){this.disabled=v;}},
        summaryBox:{update(v){summaries.push(v);}},renderLogSummary(rows){summaries.push({state:'ready',count:rows.length});},
        store:{rows:[],removeAll(){this.rows=[];},loadData(rows){this.rows=rows;},each(fn){this.rows.forEach(row=>fn({get:key=>row[key]}));}}
    });
    return {S,panel,pending,summaries,downloads};
}
test('log filters cannot hide pending or unavailable observations',()=>{
    const {panel,pending,summaries,downloads}=logsFixture();
    panel.reloadLogs(); panel.applyLogFilters(); panel.downloadVisibleLog();
    assert.equal(summaries.at(-1).state,'loading'); assert.equal(downloads.length,0);
    pending[0].failure({status:500}); panel.applyLogFilters(); panel.downloadVisibleLog();
    assert.equal(summaries.at(-1).state,'error'); assert.equal(panel.logDownloadBtn.disabled,true);
    pending[0].success([{raw:'late'}]); assert.equal(summaries.at(-1).state,'error');
    panel.reloadLogs(); pending[1].failure({status:403});
    assert.equal(summaries.at(-1).state,'info'); assert.match(summaries.at(-1).message,/no permission/);
});
test('valid empty logs differ from unavailable; only current filtered records can be exported',()=>{
    const {panel,pending,summaries,downloads}=logsFixture();
    panel.reloadLogs(); panel.source.value='pvedaemon'; panel.reloadLogs();
    pending[0].success([{raw:'stale'}]); assert.equal(panel.store.rows.length,0);
    pending[1].success([]); assert.deepEqual(summaries.at(-1),{state:'ready',count:0});
    assert.equal(panel.logDownloadBtn.disabled,true);
    panel.reloadLogs(); pending[2].success([{level:'INFO',raw:'current',message:'current'}]);
    assert.equal(panel.logDownloadBtn.disabled,false); panel.downloadVisibleLog();
    assert.equal(downloads[0][0],'pve-toolkit-node-pvedaemon-log.txt'); assert.equal(downloads[0][1],'current\n');
    panel.search.value='missing'; panel.applyLogFilters(); panel.downloadVisibleLog();
    assert.equal(downloads.length,1); assert.equal(panel.logDownloadBtn.disabled,true);
});
test('non-object log context has a safe detail summary',()=>{
    const {S}=fixture();
    for (const value of ['null','true','42','[]']) {assert.equal(S.logContextSummary(value),'Details available');}
});

test('observation report counts only visible metadata and omits raw data',()=>{
    const {panel,pending,downloads}=logsFixture();
    panel.reloadLogs();
    pending[0].success([{level:'ERROR',raw:'secret=example',message:'example'},
        {level:'INFO',raw:'hidden',message:'hidden'}, {level:'unexpected',message:'example'}]);
    panel.search.value='example'; panel.applyLogFilters(); panel.downloadObservationReport();
    assert.equal(downloads.length,1);
    assert.equal(downloads[0][0],'pve-toolkit-node-suite-observation.txt');
    assert.match(downloads[0][1],/Schema: pve-toolkit\/log-observation\/1/);
    assert.match(downloads[0][1],/Visible records: 2/);
    assert.match(downloads[0][1],/Critical\/error: 1/);
    assert.match(downloads[0][1],/Unknown level: 1/);
    assert.doesNotMatch(downloads[0][1],/secret=example|hidden|unexpected/);
});
test('empty observation report is distinct from pending, denied and stale scope',()=>{
    const {panel,pending,downloads}=logsFixture();
    panel.reloadLogs(); panel.downloadObservationReport();
    pending[0].failure({status:403}); panel.downloadObservationReport();
    assert.equal(downloads.length,0);
    panel.reloadLogs(); pending[1].success([]); panel.downloadObservationReport();
    assert.match(downloads[0][1],/Visible records: 0/);
    panel.source.value='pveproxy'; panel.downloadObservationReport(); panel.downloadVisibleLog();
    assert.equal(downloads.length,1);
    panel.reloadLogs(); pending[2].success([{level:'INFO'}]); panel.nodename='other';
    panel.downloadObservationReport(); assert.equal(downloads.length,1);
});
test('report rejects invalid scopes and oversized or malformed rows',()=>{
    const {S}=fixture(), scope={node:'node',source:'pveproxy',observedAt:'2026-11-28T00:00:00.000Z'};
    for(const candidate of [{...scope,node:'a/b'},{...scope,source:'invalid'}, {...scope,observedAt:'invalid'},null]){
        assert.equal(S.logObservationReport(candidate,[]),null);
    }
    assert.equal(S.logObservationReport(scope,[null]),null);
    assert.equal(S.logObservationReport(scope,Array(1001).fill({level:'INFO'})),null);
});

test('Time Sync, SR-IOV, Chrony and Virtual NVMe activation use fixed native journal units', () => {
    const {S, requests, legacy} = fixture();
    for (const [source, unit] of [['timesync','pve-toolkit-timesyncd'], ['sriov','pve-toolkit-sriovd'], ['sriov-restore','pve-toolkit-sriov-restore'], ['chrony','chrony'], ['virtual-nvme-activation','pve-toolkit-vnvme-activate']]) {
        S.loadDiagnosticLogs('pve-01', source, () => {}, assert.fail);
        assert.deepEqual(normalized(requests.at(-1).params), {unit, lastentries:1000, structured:1});
        assert.equal(requests.at(-1).method, 'GET');
    }
    assert.equal(legacy.length, 0);
});

test('legacy Virtual NVMe journal cannot be requested through Core UI', () => {
    const {S, requests, legacy} = fixture();
    let failed = 0;
    S.loadDiagnosticLogs('pve', 'virtual-nvme', assert.fail, () => { failed++; });
    assert.equal(failed, 1);
    assert.equal(requests.length + legacy.length, 0);
});
