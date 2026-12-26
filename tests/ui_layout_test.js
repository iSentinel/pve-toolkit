/* Parts of tools/ui_layout_check.js that need no browser and no PVE packages. */
'use strict';
const assert = require('node:assert/strict');
const {execFileSync, spawnSync} = require('node:child_process');
const path = require('node:path');
const test = require('node:test');
const tools = path.join(__dirname, '../tools');
const {answer} = require(path.join(tools, 'ui_layout/answers.js'));
const {compare} = require(path.join(tools, 'ui_layout/known.js'));
const {fillTemplate} = require(path.join(tools, 'ui_layout/pve_page.js'));
const knownList = require(path.join(tools, 'ui_layout/known.json'));
const script = path.join(tools, 'ui_layout_check.js');

test('the page template is filled in like PVE does it', () => {
    const template = '[% IF dark %]a[% IF debug %]b[% ELSE %]c[% END %][% ELSE %]d[%- END %] [% lang %][% other %]';
    assert.equal(fillTemplate(template, {lang: 'ru'}, {dark: true, debug: false}), 'ac ru');
    assert.equal(fillTemplate(template, {lang: '$&'}, {dark: false, debug: true}), 'd $&');
    // A new condition in a later PVE version must be noticed, not guessed.
    assert.throws(() => fillTemplate('[% IF news %]a[% END %]', {}, {}), /unknown condition .*news/);
});

test('only problems outside the known list are new', () => {
    const found = (page, rule, place, look = '1280-ru-crisp') => ({look, page, problem: {rule, place}});
    const known = [{look: '1280', page: 'ups / month', rule: 'cut-off', place: 'column charge'},
        {look: '', page: 'sriov', rule: 'cut-off', place: 'column pfs'}];
    const seen = [found('node ups / month', 'cut-off', 'column charge'), found('node ups / month', 'overlap', 'column charge'),
        found('node ups / year', 'cut-off', 'column charge'), found('node ups / month', 'cut-off', 'column input'),
        found('node ups / month', 'cut-off', 'column charge', '1920-ru-crisp')];
    const result = compare(seen, known);
    assert.deepEqual(result.known, seen.slice(0, 1));
    assert.deepEqual(result.fresh, seen.slice(1));
    assert.deepEqual(result.gone, known.slice(1));
});

test('every known problem has a reason and is listed once', () => {
    for (const entry of knownList) {
        assert.deepEqual(Object.keys(entry), ['look', 'page', 'rule', 'place', 'reason']);
        assert.ok(entry.page && entry.rule && entry.place && entry.reason, JSON.stringify(entry));
    }
    const names = knownList.map(({look, page, rule, place}) => [look, page, rule, place].join('|'));
    assert.equal(new Set(names).size, names.length);
});

test('requests without sample data stay unanswered', () => {
    const query = new URLSearchParams();
    assert.ok(answer('GET', '/nodes/pve1/toolkit/sriov/status', query).data);
    for (const [method, address] of [['GET', '/nodes/pve1/toolkit/sriov/new'], ['GET', '/nodes/pve1/toolkit/new'],
        ['GET', '/new'], ['POST', '/nodes/pve1/toolkit/sriov/status']]) {
        assert.equal(answer(method, address, query), undefined, address);
    }
});

test('help works and a wrong call is not reported as a passed check', () => {
    assert.match(execFileSync(process.execPath, [script, '--help'], {encoding: 'utf8'}), /Exit codes: 0/);
    for (const options of [[], ['--unknown'], ['--packages', '/nonexistent']]) {
        assert.equal(spawnSync(process.execPath, [script, ...options]).status, 2, options.join(' '));
    }
});
