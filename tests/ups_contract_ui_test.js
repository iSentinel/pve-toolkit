/* Feed hand-written contract reports through the PVE browser adapter.

The fixture stands for an independent collector that sends the same
versioned report. Nothing here reads a database or contacts a node.
*/
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const window = {setTimeout, clearTimeout};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,
    '../addons/ups/pve-toolkit-ups/usr/share/pve-manager/js/pve-toolkit-ups.js'),
'utf8'), {window});
const fixture = JSON.parse(fs.readFileSync(
    path.join(__dirname, 'fixtures/ups_contract_v1.json'), 'utf8'));

// Turn "seconds before now" into the UTC times a node would send.
function withTimes(report) {
    const now = Date.now();
    const copy = structuredClone(report);
    copy.node = 'a';
    copy.reported_at = new Date(now).toISOString();
    copy.samples = copy.samples.map(({age_seconds: age, ...row}) =>
        ({...row, time: new Date(now - age * 1000).toISOString()}));
    return copy;
}

// Show one report in the node window and return what became visible.
async function show(report) {
    let visible = null;
    const ui = window.upsHistoryController(() => report, x => {visible = x;},
        String, String);
    try {
        const shown = await ui.refresh('a', 'lab');
        return {shown, visible};
    } finally {ui.clear();}
}

for (const {case: name, report, expect} of fixture.reports) {
    test('contract case ' + name, async () => {
        const data = withTimes(report);
        if (expect.refused) {
            assert.throws(() => window.upsHistoryView(data, String, String),
                /Unsupported UPS history/);
        }
        const {shown, visible} = await show(data);
        assert.equal(shown, expect.shown);
        if (!expect.shown) {return;}
        const fields = new Map(visible.items[0].store.data
            .map(row => [row.name, row.value]));
        assert.equal(fields.get('Reading is recent'), expect.recent ? 'Yes' : 'No');
        assert.equal(fields.get('UPS identity'), expect.owner);
        const html = visible.items[0].dockedItems[0].html;
        assert.equal(html.includes('Current values are hidden'), Boolean(expect.withheld));
        assert.equal(html.includes('only the history is shown'), Boolean(expect.history_only));
        if (expect.withheld || expect.history_only) {
            // No current value is shown, but the history table keeps it.
            assert.equal((html.match(/>—<\/div>/g) || []).length, 5);
            assert.equal(visible.items[1].store.data[0].charge, 100);
        }
        if (expect.chart_segments) {
            // Each unjoined part of the charge line starts with "M".
            const line = html.match(/<path fill="none"[^>]* d="([^"]*)"/)[1];
            assert.equal((line.match(/M/g) || []).length, expect.chart_segments);
        }
    });
}

for (const {case: name, inventory, expect} of fixture.inventories) {
    test('contract inventory ' + name, () => {
        const data = {...inventory, node: 'a'};
        if (expect === null) {
            assert.throws(() => window.upsDeviceInventory(data, 'a'),
                /Invalid device inventory/);
            return;
        }
        assert.equal(window.upsDeviceInventory(data, 'a').message, expect);
    });
}
