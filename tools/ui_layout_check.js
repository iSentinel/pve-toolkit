#!/usr/bin/env node
/* Check the layout of all PVE Toolkit pages in a real browser.
 *
 * The real PVE web interface runs from unpacked Debian packages with made-up
 * data. No PVE node is used and nothing is changed anywhere. See the section
 * "ui_layout_check.js" in tools/README.md.
 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {parseArgs} = require('node:util');
const {answer} = require('./ui_layout/answers.js');
const {compare} = require('./ui_layout/known.js');
const {ORIGIN, serve} = require('./ui_layout/pve_page.js');
const {installRules} = require('./ui_layout/rules.js');
const {walk} = require('./ui_layout/walk.js');

const HELP = `Usage: ui_layout_check.js --packages DIR [options]

Open every PVE Toolkit page in a browser and report texts that are cut off or
cover each other, tables without room, colours that are hard to read, visible
formatting signs and error messages.

  --packages DIR  folder with the unpacked PVE packages (required)
  --icons DIR     folder with the Font Awesome icons
                  (default: /usr/share/fonts-font-awesome)
  --output DIR    save screenshots of all pages and report.json here
  --chrome FILE   browser to use (default: the one that Playwright installed)
  --help          show this help

Exit codes: 0 no new problems, 1 new problems, 2 the check could not run.
`;

const WAIT_MS = 20000;   // how long a page may take to load

// The two languages, themes and window sizes, combined into two runs each.
const LOOKS = [
    {width: 1280, height: 800, language: 'ru', theme: 'crisp'},
    {width: 1280, height: 800, language: 'en', theme: 'proxmox-dark'},
    {width: 1920, height: 1080, language: 'ru', theme: 'proxmox-dark'},
    {width: 1920, height: 1080, language: 'en', theme: 'crisp'},
];
const lookName = look => `${look.width}-${look.language}-${look.theme}`;

// Messages of PVE and the browser that say nothing about our pages. Missing
// files and answers are reported by "serve", with their address.
const HARMLESS = /^Failed to load resource|unload is not allowed in this document/;

function readOptions() {
    const text = {type: 'string'};
    const {values} = parseArgs({options: {packages: text, output: text, chrome: text,
        icons: {...text, default: '/usr/share/fonts-font-awesome'}, help: {type: 'boolean'}}});
    if (!values.help && !values.packages) { throw new Error('--packages is missing, see --help'); }
    return values;
}

// Open the PVE page in one look. Everything that goes wrong is given to "fail".
async function openPve(browser, options, look, fail) {
    const context = await browser.newContext({viewport: {width: look.width, height: look.height}});
    await serve(context, {...options, ...look}, answer, fail);
    await context.addCookies([{name: 'PVEAuthCookie', value: 'example', url: ORIGIN}]);
    const page = await context.newPage();
    page.setDefaultTimeout(WAIT_MS);
    // PVE opens its first page without waiting for the login answer. In a new
    // browser the rights of the user can still be missing then, and the page
    // of PVE itself fails. PVE keeps the rights in the browser, so log in once
    // and check the page after a reload, like in a browser that was used before.
    await page.goto(ORIGIN);
    await page.waitForFunction(() => window.Ext?.state.Manager.get('GuiCap')?.mapping);
    page.on('pageerror', error => fail('script error: ' + error.message));
    page.on('console', message => {
        if (message.type() === 'error' && !HARMLESS.test(message.text())) { fail('console: ' + message.text()); }
    });
    await page.reload();
    await page.evaluate(installRules);
    return page;
}

// Runs inside the browser: look at the open windows, or else at the page.
function problemsNow() {
    const windows = window.layoutWalk.windows();
    return (windows.length ? windows : [window.layoutWalk.card()])
        .flatMap(item => window.layoutProblems(item.el.dom));
}

// Check keyboard access and the actual file with the synthetic cluster from
// answers.js. Two of its three nodes answer and share one local UPS.
async function checkUpsDownload(page, language) {
    const name = language === 'ru' ? 'Сохранить сводку' : 'Export observation report';
    const button = page.getByRole('button', {name});
    await page.waitForFunction(() => window.layoutWalk.card().down('#upsClusterDownload')?.disabled === false);
    const [file] = await Promise.all([page.waitForEvent('download'), button.press('Enter')]);
    assert.equal(file.suggestedFilename(), 'ups-cluster-summary.json');
    const data = JSON.parse(fs.readFileSync(await file.path(), 'utf8'));
    assert.deepEqual(data, {
        schema: 'ups-cluster-counts-v1', refreshed_at: new Date(data.refreshed_at).toISOString(),
        nodes: {total: 3, answered: 2, upsmon_running: 1},
        sources: {total: 2, online: 1, battery: 0, bypass: 0, off: 0, unknown: 0,
            unavailable: 1, warning: 0, critical: 0},
    });
}

// Check the roles exposed by the real ExtJS components in both languages.
async function checkUpsAccess(page, title, language) {
    const ru = language === 'ru';
    if (title === 'datacenter pve-toolkit-ups') {
        const status = page.getByRole('status').filter({hasText: 'pve-storage-02'});
        await status.waitFor({state: 'visible'});
        assert.equal(await status.getAttribute('aria-live'), 'polite');
        assert.equal(await status.getAttribute('aria-atomic'), 'true');
        return;
    }
    const slider = page.getByRole('slider', {name: ru ? 'Нагрузка' : 'Load', exact: true});
    const coverage = ru ? 'Время с данными' : 'Time with readings';
    await slider.press('Home');
    const gap = await slider.getAttribute('aria-valuetext');
    assert.ok(gap.endsWith(ru ? 'Нет опросов' : 'No readings'), gap);
    await slider.press('End');
    const last = await slider.getAttribute('aria-valuetext');
    assert.ok(last.includes('34 %') && last.endsWith(coverage + ': 99.5 %'), last);
    await slider.press('ArrowLeft');
    assert.notEqual(await slider.getAttribute('aria-valuetext'), last);
}

async function checkUpsPage(page, title, look, fail) {
    const name = lookName(look);
    if (title === 'datacenter pve-toolkit-ups') {
        try {
            await checkUpsDownload(page, look.language);
            console.log('PASS UPS keyboard download ' + name);
        } catch (error) {
            fail('UPS keyboard download failed: ' + error.message.split('\n')[0]);
        }
    }
    try {
        await checkUpsAccess(page, title, look.language);
        console.log('PASS UPS accessibility ' + name + ' ' + title);
    } catch (error) {
        fail('UPS accessibility check failed: ' + error.message.split('\n')[0]);
    }
}

// Visit all pages in one look. Return {pages, found: [{look, page, problem}]}.
async function checkLook(browser, options, look) {
    const name = lookName(look), found = [];
    const upsViews = new Set();
    let current = 'start', pages = 0;
    const add = problem => found.push({look: name, page: current, problem});
    const fail = text => add({rule: 'error', place: '', text, detail: ''});
    const page = await openPve(browser, options, look, fail);
    const picture = title => options.output && page.screenshot({
        path: path.join(options.output, name, title.replace(/[^\w-]+/g, '_') + '.png')});
    try {
        await walk(page, async title => {
            current = title;
            pages += 1;
            (await page.evaluate(problemsNow)).forEach(add);
            await picture(title);
            if (title === 'datacenter pve-toolkit-ups' || /^node pve-toolkit-ups .*upsTrend-(month|year)$/.test(title)) {
                upsViews.add(title);
                await checkUpsPage(page, title, look, fail);
            }
        });
        if (upsViews.size !== 3) {fail('Expected the UPS cluster and both chart tabs, visited ' + upsViews.size);}
    } catch (error) {
        // Without any page the check itself is broken, not a Toolkit page.
        if (!pages) { throw error; }
        fail('the page after this one did not open: ' + error.message.split('\n')[0]);
        await picture('failed');
    }
    await page.context().close();
    return {pages, found};
}

function describe({look, page, problem}) {
    return `${look} | ${page} | ${problem.rule} | ${problem.place} | ${problem.text} | ${problem.detail}`;
}

function report(results, options) {
    const known = JSON.parse(fs.readFileSync(path.join(__dirname, 'ui_layout/known.json'), 'utf8'));
    const result = compare(results.flatMap(item => item.found), known);
    if (options.output) {
        fs.writeFileSync(path.join(options.output, 'report.json'), JSON.stringify(result, null, 2) + '\n');
    }
    result.fresh.forEach(item => console.log('NEW ' + describe(item)));
    result.gone.forEach(entry => console.log(`REPAIRED? ${entry.page} | ${entry.rule} | ${entry.place}: ` +
        'remove this entry from known.json'));
    const pages = results.map(item => item.pages).join(' + ');
    console.log(`${result.fresh.length ? 'FAIL' : 'PASS'}: ${pages} views, ` +
        `${result.fresh.length} new problems, ${result.known.length} known`);
    return result.fresh.length ? 1 : 0;
}

async function main() {
    const options = readOptions();
    if (options.help) { process.stdout.write(HELP); return 0; }
    if (options.output) { fs.mkdirSync(options.output, {recursive: true}); }
    const {chromium} = require('playwright');
    const browser = await chromium.launch({executablePath: options.chrome});
    try {
        return report(await Promise.all(LOOKS.map(look => checkLook(browser, options, look))), options);
    } finally {
        await browser.close();
    }
}

main().then(code => { process.exitCode = code; }, error => {
    console.error('The check could not run: ' + error.message);
    process.exitCode = 2;
});
