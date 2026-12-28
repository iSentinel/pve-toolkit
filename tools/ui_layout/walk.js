/* Open every PVE Toolkit page in the real PVE web interface, one by one.
 *
 * Tabs are found on the page itself, so a new tab is visited without a
 * change here. The list below only names the entries of the PVE menus.
 */
'use strict';

const node = tab => ({name: 'node ' + tab, select: 'node/pve1', tab});
const datacenter = tab => ({name: 'datacenter ' + tab, select: 'root', tab});
const guest = tab => ({name: 'vm ' + tab, select: 'qemu/101', tab});

const PAGES = [
    ...['root', 'performance', 'ups'].map(id => datacenter('pve-toolkit-' + id)),
    ...['root', 'maintenance', 'disk-health', 'vm-planner', 'performance', 'initiator', 'sriov', 'timesync', 'virtual-nvme', 'support', 'ups']
        .map(id => node('pve-toolkit-' + id)),
    ...['pve-toolkit-vm-manager', 'virtual-nvme', 'sriov-vm-settings'].map(guest),
];

// Windows that buttons of a page open: page, tabs to choose, button icons.
// Some buttons are still switched off for users; their windows are checked too.
const WINDOWS = [
    ['datacenter pve-toolkit-root', ['overviewAlerts'], ['fa-info-circle']],
    ['node pve-toolkit-maintenance', [], ['fa-info-circle']],
    ['node pve-toolkit-disk-health', [], ['fa-line-chart']],
    ['node pve-toolkit-sriov', ['2', '1'], ['fa-wrench']],
    ['node pve-toolkit-sriov', ['3', '2'], ['fa-cog']],
    ['node pve-toolkit-timesync', ['3'], ['fa-clock-o']],
    ['node pve-toolkit-support', ['1'], ['fa-info-circle']],
    ['node pve-toolkit-support', ['3'], ['fa-key']],
    ['vm virtual-nvme', [], ['fa-plus-circle', 'fa-plus', 'fa-unlink', 'fa-sliders', 'fa-exchange', 'fa-send']],
].flatMap(([name, tabs, icons]) => icons.map(icon => ({page: name, tabs, icon})));

// These helpers run inside the browser page.
function installHelpers() {
    const content = () => Ext.ComponentQuery.query('pveStdWorkspace')[0].down('#content').getLayout().getActiveItem();
    const card = () => content().getLayout().getActiveItem();
    // The tab panels of the open page, from the outermost to the innermost.
    const panels = () => [card(), ...card().query('tabpanel')].filter(item => item.isXType('tabpanel') && item.isVisible(true));
    window.layoutWalk = {
        card,
        // Choose the line in the tree, then the entry in the menu beside it.
        // Return true as soon as the page is there. Right after the login PVE
        // shows no page yet.
        open({select, tab}) {
            if (content()?.pveSelNode?.data.id !== select) {
                const tree = Ext.ComponentQuery.query('pveResourceTree')[0];
                // PVE opens a page only when the selection changes. While it
                // starts, a line can be selected although its page is missing.
                if (tree.getSelection()[0]?.data.id === select) { tree.getSelectionModel().deselectAll(); }
                tree.selectById(select);
            } else if (card()?.itemId !== tab) {
                content().selectById(tab);
            }
            return content()?.pveSelNode?.data.id === select && card()?.itemId === tab;
        },
        // The grey layer behind a window is a mask too, but means no waiting.
        busy: () => Ext.Ajax.isLoading() || [...document.querySelectorAll('[id^=loadmask]')].some(mask => mask.checkVisibility()),
        // The names of the tabs. Tabs without a name of their own get a number.
        tabs: depth => (panels()[depth]?.items.items || [])
            .map((item, index) => item.initialConfig.itemId || String(index + 1)),
        openTab: (depth, name) => { panels()[depth].setActiveTab(window.layoutWalk.tabs(depth).indexOf(name)); },
        pressButton(icon) {
            card().query('grid').filter(grid => grid.isVisible(true) && grid.store.getCount())
                .concat(card().isXType('grid') ? card() : []).forEach(grid => grid.getSelectionModel().select(0));
            // A button that does not fit is in the menu at the end of its toolbar.
            const button = card().query('button').find(item => item.up('toolbar')?.isVisible(true) && item.iconCls?.split(' ').includes(icon));
            if (!button) { throw new Error('no button with the icon ' + icon); }
            button.handler.call(button.scope || button, button);
        },
        windows: () => Ext.ComponentQuery.query('window').filter(item => item.isVisible()),
    };
}

// Wait until the page has been quiet for a moment.
async function settle(page) {
    await page.waitForFunction(() => {
        const quiet = !window.layoutWalk.busy();
        window.quietTurns = quiet ? (window.quietTurns || 0) + 1 : 0;
        return window.quietTurns >= 4;
    }, null, {polling: 75});
    await page.evaluate(() => { window.quietTurns = 0; });
}

async function openPage(page, target) {
    // PVE adds some menu entries only after an answer of the node.
    await page.waitForFunction(goal => window.layoutWalk.open(goal), target, {polling: 100});
    await settle(page);
}

async function openTab(page, depth, name) {
    await page.evaluate(place => window.layoutWalk.openTab(...place), [depth, name]);
    await settle(page);
}

// Visit every innermost tab below the open page.
async function visitTabs(page, name, visit, depth = 0) {
    const tabs = await page.evaluate(level => window.layoutWalk.tabs(level), depth);
    if (!tabs.length) { return visit(name); }
    for (const tab of tabs) {
        await openTab(page, depth, tab);
        await visitTabs(page, `${name} / ${tab}`, visit, depth + 1);
    }
}

async function visitWindow(page, target, visit) {
    await openPage(page, PAGES.find(item => item.name === target.page));
    for (const [depth, tab] of target.tabs.entries()) { await openTab(page, depth, tab); }
    await page.evaluate(icon => window.layoutWalk.pressButton(icon), target.icon);
    await page.waitForFunction(() => window.layoutWalk.windows().length > 0);
    await settle(page);
    await visit([target.page, ...target.tabs, 'window ' + target.icon].join(' / '));
    await page.evaluate(() => window.layoutWalk.windows().forEach(item => item.close()));
}

async function visitProposal(page, visit, name) {
    await page.evaluate(() => window.layoutWalk.pressButton('fa-calculator'));
    await page.waitForFunction(() => window.layoutWalk.windows().some(win => win.itemId === 'vmPreview'));
    await page.evaluate(() => {
        const win = window.layoutWalk.windows().find(w => w.itemId === 'vmPreview');
        win.down('#cores').setValue('6');
        win.down('#memory').setValue('12288');
        win.down('#target').setValue('pve-storage-02');
    });
    await settle(page);
    await visit(name + ' / input');
    await page.evaluate(() => {
        const win = window.layoutWalk.windows().find(w => w.itemId === 'vmPreview');
        win.down('#preview').handler();
    });
    await settle(page);
    await page.waitForFunction(() => {
        const grid = window.layoutWalk.card();
        const rows = grid.getStore().getRange();
        return grid.down('#vmProposal').isVisible() && rows.some(row => row.get('current') === '12288 / 10240') &&
            rows.some(row => row.get('key') === 'NUMA 0 · 1024 MiB' && row.get('current') === '12 / 9') &&
            rows.some(row =>
            row.get('key') === 'memory' && row.get('current') === '8192 MiB' &&
            row.get('next') === '16384 MiB' && row.get('proposal') === '12288 MiB');
    });
    await visit(name + ' / preview');
}

async function visitCreation(page, visit, name) {
    await page.evaluate(() => window.layoutWalk.pressButton('fa-plus-circle'));
    await page.waitForFunction(() => window.layoutWalk.windows().some(w => w.itemId === 'vmCreatePlan'));
    await page.evaluate(() => {
        const win = window.layoutWalk.windows().find(w => w.itemId === 'vmCreatePlan');
        win.down('#preset').setValue('win11');
        const apply = win.down('#suggest');
        apply.handler(apply);
        win.down('#pool').setValue('lab');
        win.down('#storage').setValue('local-lvm-thin-pool');
        win.down('#bridge').setValue('vmbr0');
        win.down('#vlan').setValue('120');
    });
    await settle(page);
    await visit(name + ' / input');
    await page.evaluate(() => window.layoutWalk.windows().find(w => w.itemId === 'vmCreatePlan')
        .down('#preview').handler());
    await settle(page);
    await page.waitForFunction(() => {
        const rows = window.layoutWalk.card().getStore().getRange();
        return ['305', 'Windows 11', '80 GiB', 'vmbr0 · VLAN 120', '90112 MiB'].every(value =>
            rows.some(r => r.get('current') === value));
    });
    await visit(name + ' / preview');
}

// Call visit(name) for every page, every tab and every listed window.
async function walk(page, visit) {
    // "GuiCap" holds the rights of the user. PVE stores them after the login.
    await page.waitForFunction(() => window.Ext?.state.Manager.get('GuiCap') && Ext.ComponentQuery.query('pveStdWorkspace')[0]
        ?.down('pveResourceTree').getStore().findNode('id', 'node/pve1'));
    await page.evaluate(installHelpers);
    for (const target of PAGES) {
        await openPage(page, target);
        await visitTabs(page, target.name, visit);
        if (target.tab === 'pve-toolkit-vm-planner') { await visitCreation(page, visit, target.name); }
        if (target.tab === 'pve-toolkit-vm-manager') {
            await page.evaluate(() => window.layoutWalk.pressButton('fa-microchip'));
            await settle(page);
            await page.waitForFunction(() => {
                const rows = window.layoutWalk.card().getStore().getRange();
                return rows.some(r => r.get('current') === 'unused0 · local-lvm-thin-pool') &&
                    rows.some(r => r.get('current') === 'PF #1 · VF 1');
            });
            await visit(target.name + ' / devices');
            await visitProposal(page, visit, target.name);
        }
        if (target.tab === 'pve-toolkit-initiator') {
            await page.evaluate(() => window.layoutWalk.card().down('pveToolkitNativeSan').traceGuest('101'));
            await settle(page);
            await page.waitForFunction(() => {
                const store = window.layoutWalk.card().down('pveToolkitNativeSan').getStore();
                return store.getById('trace:4')?.get('value') === 'local-lvm-thin-pool' &&
                    store.getById('service:1')?.get('value').includes('1 / 2');
            });
            await visit(target.name + ' / dependencies');
            await page.evaluate(() => window.layoutWalk.card().down('pveToolkitNativeSan').compareNodes(false, true));
            await settle(page);
            await page.waitForFunction(() => {
                const store = window.layoutWalk.card().down('pveToolkitNativeSan').getStore();
                return store.getById('paths:2')?.get('section') === 'NSID 7' &&
                    store.getById('paths:3')?.get('value') === '60 s / 120 s';
            });
            await visit(target.name + ' / multipath');
        }
    }
    for (const target of WINDOWS) { await visitWindow(page, target, visit); }
}

module.exports = {walk};
