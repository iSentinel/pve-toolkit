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
                ['luns', pvetkGettext('SAN LUNs'), base + 'luns'],
                ['nvmeof', pvetkGettext('NVMe-oF controllers'), base + 'nvmeof/controller'],
                ['nvme_status', pvetkGettext('NVMe-oF availability'), base + 'nvmeof/status', ['host-id', 'host-nqn', 'error']],
                ['iscsi', pvetkGettext('iSCSI targets'), base + 'iscsi/target'],
                ['iscsi_status', pvetkGettext('iSCSI availability'), base + 'iscsi/status', ['initiator-name', 'initiator-alias']],
                ['multipath', pvetkGettext('Multipath entries'), '/cluster/multipath/wwid'],
                ['toolkit_paths', pvetkGettext('NVMe/RDMA and iSER paths'), '/nodes/' + encodeURIComponent(this.nodename) + '/toolkit/storage-paths'],
                ['plugins', pvetkGettext('Plugins reported by API node'), '/plugins/storage/plugin'],
                ['storage_config', pvetkGettext('Visible storage configurations'), '/storage'],
                ['storage_status', pvetkGettext('Visible node storage status'), '/nodes/' + encodeURIComponent(this.nodename) + '/storage'],
            ];
        },

        inventoryGroup: function (section) {
            const groups = {
                plugins: pvetkGettext('Plugin registry'),
                storage_config: pvetkGettext('Storage configuration'),
                storage_status: pvetkGettext('Node storage status'),
                toolkit_paths: pvetkGettext('Toolkit storage paths'),
            };
            return groups[section] || pvetkGettext('SAN connectivity');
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
                toolkit_paths: ['storage', 'type', 'portal', 'state'],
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
                return data.supported ? pvetkGettext('Available') : pvetkGettext('Not available');
            }
            if (!Array.isArray(data) || data.length > 4096 || !data.every(row => row &&
                typeof row === 'object' && !Array.isArray(row)) ||
                !this.validSanRows(route[0], data)) { return null; }
            return String(data.length);
        },

        // Words and severity of the connection states that PVE reports.
        // "neutral" is neither good nor a problem: a known target that
        // nobody asked to connect, or a volume whose state PVE leaves out.
        connectionStates: {
            luns: {
                optimal: ['OK', 'good'],
                degraded: ['Degraded', 'warning'],
                failed: ['Failed', 'error'],
            },
            nvmeof: {
                live: ['Connected', 'good'],
                new: ['Connecting', 'warning'],
                connecting: ['Reconnecting', 'warning'],
                resetting: ['Reconnecting', 'warning'],
                deleting: ['Disconnecting', 'warning'],
                'deleting-no-io': ['Disconnecting', 'warning'],
                dead: ['Failed', 'error'],
            },
            iscsi: {
                'logged-in': ['Connected', 'good'],
                recovering: ['Reconnecting', 'warning'],
                failed: ['Failed', 'error'],
                'not-connected': ['Not connected', 'neutral'],
            },
            toolkit_paths: {
                live: ['Connected', 'good'],
                waiting: ['Reconnecting', 'warning'],
                missing: ['Not connected', 'warning'],
            },
        },

        // Return the words and severity for one connection. A target can be
        // connected and still offer no volume, for example after it restarted.
        // Rows come from validSanRows, so "devices" is always a list and
        // "namespaces" a number here.
        describeConnection: function (section, item) {
            // PVE leaves out the state of a volume when it does not know it.
            if (section === 'luns' && item.state === undefined) { return ['State not reported', 'neutral']; }
            const states = this.connectionStates[section];
            const known = Object.prototype.hasOwnProperty.call(states, item.state);
            const [label, level] = known ? states[item.state] : ['Unknown', 'warning'];
            // A discovery controller lists targets and never has volumes.
            const discovery = item.subsysnqn === 'nqn.2014-08.org.nvmexpress.discovery';
            const empty = section === 'nvmeof' ? item.namespaces === 0 && !discovery :
                section === 'iscsi' ? item.devices.length === 0 :
                    section === 'toolkit_paths' && item.volumes === 0;
            return level === 'good' && empty ? ['No volumes', 'warning'] : [label, level];
        },

        // Count connections by state and keep the worst severity. Names of
        // targets, volumes and addresses are never copied.
        connectionSummary: function (section, data) {
            const summary = {text: '', level: 'good'};
            if (!this.connectionStates[section]) { return summary; }
            const counts = new Map();
            data.forEach(item => {
                const [label, level] = this.describeConnection(section, item);
                counts.set(label, (counts.get(label) || 0) + 1);
                if (level === 'error' || (level === 'warning' && summary.level !== 'error')) {
                    summary.level = level;
                }
            });
            summary.text = [...counts].map(([label, count]) =>
                pvetkGettext(label) + ': ' + count).join(', ');
            return summary;
        },

        stateLabel: function (level, section) {
            if (level === 'error' && section === 'storage_status') { return pvetkGettext('Critical'); }
            if (level === 'error') { return pvetkGettext('Failed'); }
            return level === 'warning' ? pvetkGettext('Warning') : pvetkGettext('Observed');
        },

        // Tell a refused request (no permission, not known to this PVE
        // release) from a node that did not answer. A lost connection can
        // block the node's storage commands, so no answer is a warning.
        failureReport: function (response) {
            const status = response?.result?.status ?? response?.status;
            if (window.PVEToolkit.failure(response).reason === 'forbidden') { return {value: pvetkGettext('No permission'), level: 'neutral'}; }
            const refused = (status >= 400 && status < 500) || status === 501;
            return refused ? {value: '—', level: 'neutral'} :
                {value: pvetkGettext('No answer'), level: 'warning'};
        },

        // Colour problem rows with the classes PVE uses in its own lists.
        rowClass: function (record) {
            return {warning: 'proxmox-warning-row', error: 'proxmox-invalid-row'}[record.get('level')] || '';
        },

        // Node storage reports bytes. Never sum shared pools across nodes.
        storageUsage: function (item) {
            const core = window.PVEToolkit;
            if (!core.isConnectionStorage || !core.formatBytes || !core.pct) {
                return {text: pvetkGettext('Usage') + ': ' + pvetkGettext('Unknown'), level: 'neutral'};
            }
            if (core.isConnectionStorage({plugintype: item.type})) {
                return {text: '', level: 'good'};
            }
            const {total, used} = item;
            if (!Number.isSafeInteger(total) || total <= 0 ||
                !Number.isSafeInteger(used) || used < 0 || used > total) {
                return {text: pvetkGettext('Usage') + ': ' + pvetkGettext('Unknown'), level: 'warning'};
            }
            const pct = core.pct(used, total);
            // Use the same thresholds as Overview. Do not round a nearly full pool to 100%.
            const percent = used === total ? '100%' : Math.min(99.9, Math.floor(pct * 10) / 10) + '%';
            return {
                text: pvetkGettext('Used') + ': ' + core.formatBytes(used) + ' / ' +
                    core.formatBytes(total) + ' (' + percent + ')',
                level: pct >= 95 ? 'error' : pct >= 85 ? 'warning' : 'good',
            };
        },

        // This is the configuration scope, not evidence of reachability.
        configuredNodes: function (item) {
            if (!Object.prototype.hasOwnProperty.call(item, 'nodes')) {
                return pvetkGettext('All nodes');
            }
            const nodes = typeof item.nodes === 'string' ? item.nodes.split(',') : [];
            if (!nodes.length || nodes.length > 256 || new Set(nodes).size !== nodes.length ||
                !nodes.every(node => /^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(node))) {
                return null;
            }
            return nodes.join(', ');
        },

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
                let level = 'good';
                if (plugin) {
                    if (!['builtin', 'custom'].includes(item.origin)) { return null; }
                    value = item.origin === 'custom' ? pvetkGettext('Custom') : pvetkGettext('Built-in');
                } else if (section === 'storage_config') {
                    const nodes = this.configuredNodes(item);
                    value += ' · ' + pvetkGettext('Nodes') + ': ' + (nodes || pvetkGettext('Unknown'));
                    if (!nodes) { level = 'warning'; }
                } else if (section === 'storage_status') {
                    if (!flag(item.enabled) || !flag(item.active)) { return null; }
                    value += ' · ' + (!item.enabled ? pvetkGettext('Disabled') :
                        item.active ? pvetkGettext('Active') : pvetkGettext('Inactive'));
                    if (item.enabled && !item.active) { level = 'warning'; }
                    if (item.enabled && item.active) {
                        const usage = this.storageUsage(item);
                        if (usage.text) { value += ' · ' + usage.text; }
                        level = usage.level;
                    }
                }
                rows.push({id: section + ':' + rows.length,
                    section: (plugin ? pvetkGettext('Plugin') : pvetkGettext('Storage')) + ': ' + id,
                    state: this.stateLabel(level, section), level: level, value: value,
                    group: this.inventoryGroup(section),
                    order: order + rows.length + 1, content: this.contentLabel(section, item)});
            }
            return rows;
        },

        // Count distinct observed endpoints only. Multiple controllers may
        // share one portal. Neither session counts nor portals prove redundancy.
        nativePortals: function (section, items) {
            const portals = new Map();
            const live = section === 'nvmeof' ? 'live' : 'logged-in';
            for (const item of items) {
                const portal = item.portal.trim();
                if (!portal || !Object.prototype.hasOwnProperty.call(this.connectionStates[section], item.state)) {
                    return null;
                }
                const connected = item.state === live;
                if (portals.has(portal) && portals.get(portal) !== connected) { return null; }
                portals.set(portal, connected);
            }
            return Array.from(portals.values()).filter(Boolean).length + ' / ' + portals.size;
        },

        // Identities are local to this response. Only ordinal labels and
        // aggregate observations reach the store, even on an ACL change.
        nativeTargets: function (section, data, order) {
            const tcp = section === 'nvmeof';
            const groups = new Map();
            for (const item of data) {
                if (tcp && (item.transport !== 'tcp' ||
                    item.subsysnqn === 'nqn.2014-08.org.nvmexpress.discovery')) { continue; }
                const key = tcp ? item.subsysnqn : item.target;
                if (!groups.has(key)) { groups.set(key, []); }
                groups.get(key).push(item);
            }
            return Array.from(groups.values(), (items, index) => {
                const counts = this.nativePortals(section, items);
                const summary = this.connectionSummary(section, items);
                const level = counts === null && summary.level !== 'error' ? 'warning' : summary.level;
                const protocol = tcp ? 'NVMe/TCP' : 'iSCSI';
                return {
                    id: section + ':' + index, group: this.inventoryGroup(section), order: order + index + 1,
                    section: protocol + ' · ' + pvetkGettext('Target') + ' #' + (index + 1),
                    state: this.stateLabel(level), level: level, content: '—',
                    value: pvetkGettext('Portal') + ' (' + pvetkGettext('Connected') + ' / ' +
                        pvetkGettext('Observed') + '): ' + (counts || pvetkGettext('Unknown')) +
                        ' · ' + (tcp ? pvetkGettext('NVMe-oF controllers') : pvetkGettext('Sessions')) +
                        ' (' + summary.text + ')',
                };
            });
        },

        // RDMA enumerates configured paths. iSER combines sessions and saved
        // portals, so its denominator describes only this observation.
        pathCounts: function (data) {
            const groups = new Map();
            for (const item of data) {
                if (!groups.has(item.storage)) {
                    groups.set(item.storage, {type: item.type, portals: new Set(), live: 0});
                }
                const group = groups.get(item.storage);
                if (item.type !== group.type || !item.portal.trim() || group.portals.has(item.portal) ||
                    !['live', 'waiting', 'missing'].includes(item.state)) {
                    group.invalid = true;
                }
                if (item.volumes === 0) { group.empty = true; }
                group.portals.add(item.portal);
                if (item.state === 'live') { group.live++; }
            }
            return groups;
        },

        // One row for each path of the storage types of this package, and one
        // warning when nodes see different volumes behind the same storage.
        pathDetails: function (data, order) {
            const rows = [];
            const warned = new Set();
            const counts = this.pathCounts(data);
            const add = (item, level, value) => rows.push({
                id: 'toolkit_paths:' + rows.length,
                section: pvetkGettext('Storage') + ': ' + item.storage,
                state: this.stateLabel(level), level: level, value: value,
                group: this.inventoryGroup('toolkit_paths'),
                order: order + rows.length + 1, content: '—',
            });
            data.forEach(item => {
                const [label, level] = this.describeConnection('toolkit_paths', item);
                const reason = typeof item.error === 'string' ? ' · ' + this.diagnostic(item.error) : '';
                const group = counts.get(item.storage);
                if (group) {
                    const scope = group.type === 'pvetk-nvme-rdma' ?
                        pvetkGettext('Configured') : pvetkGettext('Observed');
                    const count = group.invalid ? pvetkGettext('Unknown') :
                        group.live + ' · ' + scope + ': ' + group.portals.size;
                    add(item, group.invalid || group.empty || group.live !== group.portals.size ? 'warning' : 'good',
                        pvetkGettext('Connected Paths') + ': ' + count);
                    counts.delete(item.storage);
                }
                add(item, level, item.portal + ' · ' + pvetkGettext(label) + reason);
                if (!Array.isArray(item.differs) || !item.differs.length || warned.has(item.storage)) { return; }
                warned.add(item.storage);
                add(item, 'error', pvetkGettext('Other volumes are seen on') + ': ' + item.differs.join(', '));
            });
            return rows;
        },

        // Known messages of the server are shown in the language of the page.
        diagnostic: function (message) {
            return window.PVEToolkitI18n ? window.PVEToolkitI18n.diagnostic(message) : message;
        },

        // The values stay, but their state is no longer known.
        markStale: function () {
            this.getStore().each(row => {
                if (row.get('level')) { row.set({state: pvetkGettext('Stale'), level: 'neutral'}); }
            });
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
            me.shown = me.shown || window.PVEToolkit.staleTimer(me, () => me.markStale());
            me.shown(true);
            me.getStore().loadData(routes.map((route, index) => ({
                id: route[0], section: route[1], state: pvetkGettext('Loading...'), value: '—',
                group: me.inventoryGroup(route[0]), order: index * 10000, content: '—',
            })));
            routes.forEach((route, index) => {
                let completed = false;
                const update = (data, failure) => {
                    if (completed || me.destroyed || me.destroying || generation !== me.sanGeneration) { return; }
                    completed = true;
                    const row = me.getStore().getById(route[0]);
                    if (!row) { return; }
                    let result = failure ? null : me.summarize(route, data);
                    let details = [];
                    if (result !== null && ['plugins', 'storage_config', 'storage_status'].includes(route[0])) {
                        details = me.inventoryDetails(route[0], data, index * 10000);
                        if (details === null) { result = null; }
                    }
                    if (result !== null && ['nvmeof', 'iscsi'].includes(route[0])) {
                        details = me.nativeTargets(route[0], data, index * 10000);
                    }
                    if (result !== null && route[0] === 'toolkit_paths') {
                        details = me.pathDetails(data, index * 10000);
                    }
                    if (result === null) {
                        const report = failure || {value: '—', level: 'neutral'};
                        row.set({state: pvetkGettext('Unavailable'), value: report.value, level: report.level});
                        return;
                    }
                    const connections = me.connectionSummary(route[0], data);
                    const level = details.some(detail => detail.level === 'error') ? 'error' :
                        details.some(detail => detail.level === 'warning') && connections.level !== 'error' ?
                            'warning' : connections.level;
                    // Local receipt time, not a claim about the age of PVE's underlying sample.
                    const updated = route[0] === 'storage_status' ?
                        ' · ' + pvetkGettext('Updated') + ': ' + new Date().toISOString() : '';
                    row.set({state: me.stateLabel(level, route[0]), level: level,
                        value: result + (connections.text ? ' · ' + connections.text : '') + updated});
                    if (details.length) { me.getStore().add(details); }
                };
                window.PVEToolkit.requestOnce({url: route[2], method: 'GET', timeout: 15000,
                    success: response => update(response.result && response.result.data, null),
                    failure: response => update(null, me.failureReport(response)),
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
                    fields: ['id', 'section', 'state', 'level', 'value', 'group', 'order', 'content'],
                    // Keep the SAN group first, where a problem is seen at once.
                    grouper: {property: 'group', sortProperty: 'order'},
                    sorters: [{property: 'order', direction: 'ASC'}],
                }),
                features: [{ftype: 'grouping', groupHeaderTpl: '{name:htmlEncode}',
                    startCollapsed: false, enableGroupingMenu: false}],
                viewConfig: {emptyText: pvetkGettext('No observations available.'),
                    deferEmptyText: false, enableTextSelection: true,
                    // Rows are filled by requests, not edited: no red corners.
                    markDirty: false,
                    getRowClass: record => me.rowClass(record)},
                // Long state lists wrap instead of being cut off.
                columns: {defaults: {cellWrap: true}, items: [
                    {text: pvetkGettext('Observation'), dataIndex: 'section', flex: 2, renderer: Ext.String.htmlEncode},
                    // Wide enough for the longest status word in Russian.
                    {text: pvetkGettext('Status'), dataIndex: 'state', flex: 1, minWidth: 140, renderer: Ext.String.htmlEncode},
                    {text: pvetkGettext('Observed value'), dataIndex: 'value', flex: 2, renderer: Ext.String.htmlEncode},
                    {text: pvetkGettext('Content'), dataIndex: 'content', flex: 2, renderer: Ext.String.htmlEncode},
                ]},
                tbar: [
                    {text: pvetkGettext('Refresh'), handler: () => me.refreshSan()},
                    {text: pvetkGettext('Open native Storage'), iconCls: 'fa fa-database',
                        disabled: !me.nativeStorageAccess(),
                        handler: () => me.openNativeStorage()},
                ],
                // A component wraps the long note; a toolbar text would be cut off.
                bbar: [{xtype: 'component', flex: 1, html: pvetkGettext('Read-only inventory. Results depend on API permissions and the serving node. Missing entries do not prove absence. Manage storage, also NVMe/RDMA and iSER, in native Datacenter > Storage. Ownership and compatibility are not verified.')}],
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
