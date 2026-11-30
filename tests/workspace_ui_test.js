/* Execute the observation workspace in an isolated ExtJS mock. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const share = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share');
const core = fs.readFileSync(path.join(share, 'pve-toolkit/ui/suite-core.js'), 'utf8');
const generated = fs.readFileSync(path.join(share, 'pve-manager/js/pve-toolkit.js'), 'utf8');
function fixture() {
    const classes = {};
    const window = {};
    const Ext = {define: (name, definition) => { classes[name] = definition; },
        String: {htmlEncode: value => value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')}};
    vm.runInNewContext(core, {window, Ext, gettext: value => value});
    return {S: window.PVEToolkit, classes};
}
function snapshot(overrides = {}) {
    return {state: 'Partial', nodes: [{}, {}], observedNodes: 1, cpu: 25, ram: 40, storage: 50, ...overrides};
}
test('workspace summarizes scope and observations without legacy identity', () => {
    const {S} = fixture();
    const html = S.workspaceSummary('Datacenter', snapshot(), 2, 'pve-01');
    assert.match(html, /PVE Toolkit/);
    assert.match(html, /Observation status: Partial/);
    assert.match(html, /Nodes observed<\/span><strong>1 \/ 2/);
    assert.match(html, /CPU<\/span><strong>25%/);
    assert.match(html, /Opened from node: pve-01/);
    assert.equal((html.match(/class="pvt-workspace-metric"/g) || []).length, 5);
    assert.doesNotMatch(html, /Suite/i);
});
test('missing invalid or out of range metrics remain unknown', () => {
    const {S} = fixture();
    const html = S.workspaceSummary('Node', snapshot({cpu: null, ram: -1, storage: 101, observedNodes: 3}), NaN);
    assert.equal((html.match(/<strong>Unknown<\/strong>/g) || []).length, 5);
    assert.doesNotMatch(html, /0%|100%/);
});
test('zero is a valid observation and labels are encoded', () => {
    const {S} = fixture();
    const html = S.workspaceSummary('<img>', snapshot({state: '<script>', cpu: 0}), 0, 'a&b');
    assert.match(html, /&lt;img&gt;/);
    assert.match(html, /&lt;script&gt;/);
    assert.match(html, /a&amp;b/);
    assert.match(html, /CPU<\/span><strong>0%/);
    assert.doesNotMatch(html, /<img>|<script>/);
});
test('generated Core asset contains exact tested workspace source', () => {
    assert.ok(generated.includes(core));
    const {S, classes} = fixture();
    assert.equal(S.modules.initiator.title, 'Storage inventory');
    assert.equal(typeof classes['PVEToolkit.Overview'].renderPage, 'function');
    assert.match(core, /grid\('overviewModules', 'Capabilities'/);
    assert.match(core, /grid\('overviewAlerts', 'Observations'/);
});
