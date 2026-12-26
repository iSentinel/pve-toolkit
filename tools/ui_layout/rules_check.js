#!/usr/bin/env node
/* Prove that every layout rule finds a broken page and accepts a good one.
 *
 * Small test pages are used, so this needs a browser but no PVE packages.
 * Usage: rules_check.js [browser]    Exit codes: 0 passed, 1 failed.
 */
'use strict';
const assert = require('node:assert/strict');
const {installRules} = require('./rules.js');

const box = (style, text = 'A long name of a machine') => `<div style="${style}">${text}</div>`;
const table = height => `<div class="x-grid-view" style="height:${height}px;overflow:auto">` +
    '<div class="x-grid-item" style="height:80px">row</div></div>';
const NARROW = 'width:60px;white-space:nowrap;';

// Every line: the rule, a page that breaks it and a page that must pass.
const CASES = [
    ['cut-off', box(NARROW + 'overflow:hidden'), box(NARROW + 'overflow:auto')],
    ['cut-off', box(NARROW + 'overflow:hidden;text-overflow:ellipsis'), box('text-overflow:ellipsis;overflow:hidden')],
    // A table cell may cut its text when a tooltip has the whole text.
    ['cut-off', `<table><td>${box(NARROW + 'overflow:hidden')}</td></table>`,
        `<table><td data-qtip="all">${box(NARROW + 'overflow:hidden')}</td></table>`],
    ['cut-off', box('height:5px;overflow:hidden'), box('height:5px;overflow:auto')],
    // Out of the browser window.
    ['cut-off', box('position:absolute;top:595px'), box('position:absolute;top:500px')],
    ['overlap', box('height:4px') + box('', 'Second line'), box('') + box('', 'Second line')],
    // The second text goes on below the first one without touching it.
    ['overlap', box('height:4px') + box('', 'Second line'),
        box('width:200px', '<b>Kernel:</b> <code>root=/dev/example quiet iommu=pt intel_iommu=on</code>')],
    ['low-table', table(20), table(60)],
    // A table that is cut has no room; one below the scroll position has.
    ['low-table', `<div style="height:20px;overflow:hidden">${table(60)}</div>`,
        `<div style="height:20px;overflow:auto">${table(60)}</div>`],
    ['pale-text', box('color:#ccc;background:#fff'), box('color:#444;background:#fff')],
    ['pale-text', box('color:#333;background:#222'), box('color:#ddd;background:#222')],
    ['no-background', `<div class="x-border-layout-ct" style="background:#ccc">${box('')}</div>`,
        `<div class="x-border-layout-ct" style="background:#ccc">${box('background:#fff')}</div>`],
    ['raw-markup', box('', '&lt;b&gt;text&lt;/b&gt;'), box('', 'a &lt; b and set SIZE=&lt;count&gt;')],
    // A lone opening sign, next to a placeholder that is meant to be read.
    ['raw-markup', box('', 'Status: &lt;b&gt;ready'), box('', 'SIZE=&lt;count&gt; PCI=&lt;device&gt;')],
    ['raw-markup', box('', 'Line&lt;br /&gt;end'), box('', 'a&lt;b')],
    ['raw-markup', box('', '&lt;span class="x"&gt;text'), box('', 'LIMIT=&lt;i-limit&gt;')],
    ['raw-markup', box('', '&amp;lt;count&amp;gt;'), box('', 'R&amp;D')],
    ['error-shown', '<div class="pvetk-suite-status-error">No answer</div>', '<div>Ready</div>'],
    // Only what the user can see counts.
    ['cut-off', box(NARROW + 'overflow:hidden'), box(NARROW + 'overflow:hidden;visibility:hidden')],
];

async function rulesBrokenBy(page, html) {
    await page.setContent(`<body style="overflow:hidden">${html}</body>`);
    return page.evaluate(() => window.layoutProblems(document.body).map(problem => problem.rule));
}

async function main() {
    const {chromium} = require('playwright');
    const browser = await chromium.launch({executablePath: process.argv[2]});
    try {
        const page = await browser.newPage({viewport: {width: 800, height: 600}});
        // The rules ask ExtJS only for names; the test pages have none.
        await page.evaluate(() => { window.Ext = {Component: {from: () => null}, getCmp: () => null}; });
        await page.evaluate(installRules);
        for (const [rule, broken, good] of CASES) {
            assert.deepEqual([...new Set(await rulesBrokenBy(page, broken))], [rule], broken);
            assert.deepEqual(await rulesBrokenBy(page, good), [], good);
        }
        console.log(`Layout rules: PASS (${CASES.length} pairs of pages)`);
    } finally {
        await browser.close();
    }
}

main().catch(error => { console.error('Layout rules: FAIL\n' + error.message); process.exitCode = 1; });
