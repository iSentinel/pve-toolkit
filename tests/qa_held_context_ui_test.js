/* Exercise QA context and held effect methods in an isolated ExtJS mock. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const file = path.join(__dirname, '../addons/qa/pve-toolkit-addon-qa/usr/share/pve-manager/js/pve-toolkit-pve-optional-qa-support.js');
const source = fs.readFileSync(file, 'utf8');
function fixture() {
    const classes = {};
    const S = {escape: value => value, api: () => assert.fail('unexpected API'),
        saveDownload: () => assert.fail('unexpected download')};
    const Ext = {define: (name, definition) => { classes[name] = definition; }};
    vm.runInNewContext(source, {window: {PVEToolkit: S}, Ext, gettext: value => value});
    return classes['PVEToolkit.FullQualification'];
}
test('signature agreement is never rendered as authority', () => {
    const qa = fixture();
    let rows, summary;
    qa.renderContext.call({contextStore: {loadData: value => { rows = value; }},
        contextSummary: {setValue: value => { summary = value; }}},
    {authority_verified: true, evidence_verified: true, signature_bytes_match: true});
    assert.equal(rows.find(row => row.name === 'Authority').value, 'Not verified');
    assert.equal(rows.find(row => row.name === 'Execution').value, 'HOLD');
    assert.equal(rows.find(row => row.name === 'Signature and artifact bytes').value,
        'Match (supplied policy only)');
    assert.match(summary, /not authority/);
});
test('direct UI effects refuse without API or download', () => {
    const qa = fixture();
    for (const name of ['resetCampaign', 'start', 'finishCluster', 'pollArchive', 'cancel', 'downloadLast']) {
        assert.equal(qa[name].call({}, true), undefined);
    }
});
