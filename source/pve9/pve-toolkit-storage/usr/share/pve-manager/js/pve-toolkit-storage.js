/* PVE Toolkit — native Storage inventory. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    if (Ext.ClassManager.get('PVE.PVEToolkitStorage.NativeSan')) { return; }

    // Native SAN observation: no connection or storage mutation.
    Ext.define('PVE.PVEToolkitStorage.NativeSan', {
        extend: 'Ext.grid.Panel',
        alias: 'widget.pveToolkitNativeSan',
        border: false,

        routes: function () {
            const base = '/nodes/' + encodeURIComponent(this.nodename) + '/san/';
            return [
                ['luns', gettext('SAN LUNs'), base + 'luns'],
                ['nvmeof', gettext('NVMe-oF controllers'), base + 'nvmeof/controller'],
                ['nvme_status', gettext('NVMe-oF availability'), base + 'nvmeof/status', ['host-id', 'host-nqn', 'error']],
                ['iscsi', gettext('iSCSI targets'), base + 'iscsi/target'],
                ['iscsi_status', gettext('iSCSI availability'), base + 'iscsi/status', ['initiator-name', 'initiator-alias']],
                ['multipath', gettext('Multipath entries'), '/cluster/multipath/wwid'],
                ['plugins', gettext('Plugins reported by API node'), '/plugins/storage/plugin'],
                ['storage_config', gettext('Visible storage configurations'), '/storage'],
                ['storage_status', gettext('Visible node storage status'), '/nodes/' + encodeURIComponent(this.nodename) + '/storage'],
            ];
        },

        inventoryGroup: function (section) {
            const groups = {
                plugins: gettext('Plugin registry'),
                storage_config: gettext('Storage configuration'),
                storage_status: gettext('Node storage status'),
            };
            return groups[section] || gettext('SAN connectivity');
        },

        // Optional content metadata is descriptive, never an operation capability.
        contentLabel: function (section, item) {
            const value = section === 'plugins' ? item.content?.supported : item.content;
            const entries = typeof value === 'string' ? value.split(',') : value;
            if (!Array.isArray(entries) || entries.length > 64 || !entries.every(entry =>
                typeof entry === 'string' && /^[a-z][a-z0-9_-]{0,63}$/.test(entry))) {
                return '—';
            }
            return entries.length ? [...new Set(entries)].sort().join(', ') : '—';
        },

        // Validate the minimum native row identity and state, never retain it.
        validSanRows: function (section, data) {
            const fields = {
                luns: ['devpath', 'wwid', 'usage', 'multipath'],
                nvmeof: ['controller', 'subsysnqn', 'transport', 'portal', 'state'],
                iscsi: ['target', 'portal', 'state'],
                multipath: ['wwid'],
            }[section];
            if (!fields) { return true; }
            const identity = {luns: 'devpath', nvmeof: 'controller', multipath: 'wwid'}[section];
            const seen = new Set();
            const validCount = value => Number.isSafeInteger(value) && value >= 0;
            const validText = (item, key) => typeof item[key] === 'string' &&
                (key === 'portal' || item[key].length > 0);
            return data.every(item => {
                if (!fields.every(key => validText(item, key))) { return false; }
                if (identity) {
                    if (seen.has(item[identity])) { return false; }
                    seen.add(item[identity]);
                }
                if (section === 'luns') {
                    return ['unused', 'lvm', 'other'].includes(item.usage) &&
                        ['none', 'pending', 'storage', 'manual', 'unmanaged', 'native'].includes(item.multipath) &&
                        (item.state === undefined || ['optimal', 'degraded', 'failed'].includes(item.state));
                }
                if (section === 'nvmeof') {
                    return /^nvme[0-9]+$/.test(item.controller) && validCount(item.namespaces);
                }
                if (section === 'iscsi') {
                    return ['logged-in', 'recovering', 'failed', 'not-connected', 'unknown'].includes(item.state) &&
                        Array.isArray(item.devices) && item.devices.length <= 4096 &&
                        item.devices.every(device => device && typeof device === 'object' &&
                            !Array.isArray(device) && validText(device, 'devpath') && validCount(device.lun));
                }
                return true;
            });
        },

        summarize: function (route, data) {
            if (route[3]) {
                const valid = data && typeof data === 'object' && !Array.isArray(data) &&
                    [0, 1, false, true].includes(data.supported) &&
                    route[3].every(key => !(key in data) || typeof data[key] === 'string');
                if (!valid) { return null; }
                return data.supported ? gettext('Available') : gettext('Not available');
            }
            if (!Array.isArray(data) || data.length > 4096 || !data.every(row => row &&
                typeof row === 'object' && !Array.isArray(row)) ||
                !this.validSanRows(route[0], data)) { return null; }
            return String(data.length);
        },

        // Project only public inventory fields; never retain raw schema/config.
        inventoryDetails: function (section, data, order = 0) {
            const text = value => typeof value === 'string' && value.length > 0 && value.length <= 256;
            const flag = value => [0, 1, false, true].includes(value);
            const known = ['plugins', 'storage_config', 'storage_status'];
            if (!known.includes(section)) { return []; }
            const seen = new Set();
            const rows = [];
            for (const item of data) {
                const plugin = section === 'plugins';
                const id = plugin ? item.type : item.storage;
                if (!text(id) || !text(item.type) || seen.has(id)) { return null; }
                seen.add(id);
                let value = item.type;
                if (plugin) {
                    if (!['builtin', 'custom'].includes(item.origin)) { return null; }
                    value = item.origin === 'custom' ? gettext('Custom') : gettext('Built-in');
                } else if (section === 'storage_status') {
                    if (!flag(item.enabled) || !flag(item.active)) { return null; }
                    value += ' · ' + (!item.enabled ? gettext('Disabled') :
                        item.active ? gettext('Active') : gettext('Inactive'));
                }
                rows.push({id: section + ':' + rows.length,
                    section: (plugin ? gettext('Plugin') : gettext('Storage')) + ': ' + id,
                    state: gettext('Observed'), value: value, group: this.inventoryGroup(section),
                    order: order + rows.length + 1, content: this.contentLabel(section, item)});
            }
            return rows;
        },

        refreshSan: function () {
            const me = this;
            if (me.destroyed || me.destroying) { return; }
            const generation = (me.sanGeneration || 0) + 1;
            me.sanGeneration = generation;
            if (!/^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(me.nodename || '')) {
                me.getStore().removeAll();
                return;
            }
            const routes = me.routes();
            me.getStore().loadData(routes.map((route, index) => ({
                id: route[0], section: route[1], state: gettext('Loading...'), value: '—',
                group: me.inventoryGroup(route[0]), order: index * 10000, content: '—',
            })));
            routes.forEach((route, index) => {
                let completed = false;
                const update = (data, failed) => {
                    if (completed || me.destroyed || me.destroying || generation !== me.sanGeneration) { return; }
                    completed = true;
                    const row = me.getStore().getById(route[0]);
                    if (!row) { return; }
                    let result = failed ? null : me.summarize(route, data);
                    let details = [];
                    if (result !== null && ['plugins', 'storage_config', 'storage_status'].includes(route[0])) {
                        details = me.inventoryDetails(route[0], data, index * 10000);
                        if (details === null) { result = null; }
                    }
                    row.set({state: result === null ? gettext('Unavailable') : gettext('Observed'),
                        value: result === null ? '—' : result});
                    if (result !== null && details.length) { me.getStore().add(details); }
                };
                Proxmox.Utils.API2Request({url: route[2], method: 'GET', timeout: 15000,
                    success: response => update(response.result && response.result.data, false),
                    failure: () => update(null, true),
                });
            });
        },

        // Follow the native workspace navigation pattern; never open a custom editor.
        nativeStorageAccess: function () {
            const caps = Ext.state?.Manager?.get('GuiCap') || {};
            return !!(caps.storage?.['Datastore.Allocate'] || caps.dc?.['Sys.Audit']);
        },

        openNativeStorage: function () {
            if (this.destroyed || this.destroying || !this.nativeStorageAccess()) { return false; }
            const workspace = this.up('pveStdWorkspace');
            const provider = Ext.state.Manager.getProvider();
            if (!workspace || typeof workspace.selectById !== 'function' ||
                !provider || typeof provider.set !== 'function') { return false; }
            provider.set('dctab', {value: 'storage'}, true);
            workspace.selectById('root');
            return true;
        },

        initComponent: function () {
            const me = this;
            Ext.apply(me, {
                store: Ext.create('Ext.data.Store', {
                    fields: ['id', 'section', 'state', 'value', 'group', 'order', 'content'],
                    groupField: 'group', sorters: [{property: 'order', direction: 'ASC'}],
                }),
                features: [{ftype: 'grouping', groupHeaderTpl: '{name:htmlEncode}',
                    startCollapsed: false, enableGroupingMenu: false}],
                viewConfig: {emptyText: gettext('No observations available.'),
                    deferEmptyText: false, enableTextSelection: true},
                columns: [
                    {text: gettext('Observation'), dataIndex: 'section', flex: 2, renderer: Ext.String.htmlEncode},
                    {text: gettext('Status'), dataIndex: 'state', flex: 1, renderer: Ext.String.htmlEncode},
                    {text: gettext('Observed value'), dataIndex: 'value', flex: 1, renderer: Ext.String.htmlEncode},
                    {text: gettext('Content'), dataIndex: 'content', flex: 2, renderer: Ext.String.htmlEncode},
                ],
                tbar: [
                    {text: gettext('Refresh'), handler: () => me.refreshSan()},
                    {text: gettext('Open native Storage'), iconCls: 'fa fa-database',
                        disabled: !me.nativeStorageAccess(),
                        handler: () => me.openNativeStorage()},
                ],
                bbar: [{xtype: 'tbtext', text: gettext('Read-only inventory. Results depend on API permissions and the serving node. Missing entries do not prove absence. Manage storage in native Datacenter > Storage. Ownership and compatibility are not verified.')}],
                listeners: {afterrender: () => me.refreshSan()},
            });
            // This file runs in strict mode, where ExtJS callParent() fails.
            // Call the parent class directly instead.
            Ext.grid.Panel.prototype.initComponent.call(me);
        },
    });

    if (window.PVEToolkit) {
        window.PVEToolkit.registerModule({
            id: 'initiator', title: pvetkGettext('Storage inventory'), iconCls: 'fa fa-database', order: 10,
            description: 'Read-only native SAN observation. Use native PVE views for management.',
            ready: function () { return !!Ext.ClassManager.get('PVE.PVEToolkitStorage.NativeSan'); },
            makeConfig: function (node) { return {xtype: 'pveToolkitNativeSan', nodename: node}; },
        });
    }
}());
