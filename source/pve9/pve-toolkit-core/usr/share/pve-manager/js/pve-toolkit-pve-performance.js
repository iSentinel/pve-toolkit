/* PVE Toolkit native Performance and Network/RDMA UI. */
(function () {
    'use strict';
    var S = window.PVEToolkit;
    if (!S) { return; }
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    function cell(value, meta) { var text = S.escape(value === null || value === undefined ? tr('Unknown') : String(value)); meta.tdAttr = 'data-qtip="' + S.escape(text) + '"'; return text; }
    function stateCell(value, meta) { return cell(PVEToolkitI18n.state(value), meta); }
    // A reason is one message, or several joined with "; ".
    function reasonText(value) {
        var text = String(value || ''), whole = PVEToolkitI18n.diagnostic(text);
        return whole !== text ? whole : PVEToolkitI18n.diagnosticList(text.split('; '));
    }
    function reasonCell(value, meta) { return cell(reasonText(value), meta); }
    // The table scrolls sideways when the columns do not fit; reasons wrap.
    function col(title, key, flex, minWidth) {
        var reason = key === 'reason';
        return {text: tr(title), dataIndex: key, flex: flex || 1, minWidth: minWidth || (reason ? 220 : 90), sortable: true, cellWrap: reason,
            renderer: reason ? reasonCell : key === 'status' ? stateCell : cell};
    }
    function sizeCol(title, key) { return {text: tr(title), dataIndex: key, flex: 1, minWidth: 110, renderer: function (v) { return metric(v, S.formatBytes); }}; }
    function grid(title, fields, columns, id) { return Ext.create('Ext.grid.Panel', {title: tr(title), itemId: id, border: false, store: {fields: fields}, columns: columns, viewConfig: {emptyText: tr('No records available.'), deferEmptyText: false}}); }
    // A note above a table. Being a panel, it gets the background of the PVE theme.
    function topNote(config) { return Ext.create('Ext.panel.Panel', Ext.apply({region: 'north', border: false, bodyPadding: 10}, config)); }
    // "kind" adds a colour: info, warning or error.
    function status(panel, message, kind) { if (!S.alive(panel)) { return; } panel.update('<div role="status" aria-live="polite">' + (kind ? S.statusHtml(kind, message) : S.escape(message)) + '</div>'); }
    // Why a job was not started: the message of the API.
    function error(response) { return S.apiErrorMessage(response, tr('Unavailable')); }
    // Why data could not be read, in the common status format.
    function readError(response) { return S.failure(response, tr('Unavailable')).text; }
    function readFailed(panel, response) { var failure = S.failure(response, tr('Unavailable')); status(panel, failure.text, failure.kind); }
    // How much of the inventory could be read from the nodes in "rows".
    function inventoryState(rows) {
        var known = Ext.Array.filter(rows, function (row) { return row.status === 'Available' || row.status === 'Partial'; });
        if (!rows.length) { return 'Unknown'; }
        if (!known.length) { return 'Unavailable'; }
        return Ext.Array.some(rows, function (row) { return row.status !== 'Available'; }) ? 'Partial' : 'Available';
    }
    function metric(value, formatter) { return S.rrdNumber(value) === null ? tr('Unknown') : formatter(value); }
    function nodeCombo(node) { return Ext.create('Ext.form.field.ComboBox', {fieldLabel: tr('Node'), width: 250, labelWidth: 60, editable: false, queryMode: 'local', valueField: 'node', displayField: 'node', value: node, store: {fields: ['node', 'status'], data: node ? [{node: node}] : []}}); }
    // Per-view, selected-node observations. Never infer execution from GuiCap of
    // the page that opened the view; server APIs recheck the current RPC user/token.
    S.clearPerformancePermissions = function (panel) {
        panel.permissionGeneration = (panel.permissionGeneration || 0) + 1;
        panel.permissionRows = {}; panel.permissionAt = null;
        panel.permissionScope = '[]'; panel.permissionPending = false;
    };
    S.observePerformancePermissions = function (panel, nodes, done) {
        S.clearPerformancePermissions(panel);
        var unique = [], invalid = false;
        Ext.Array.each(nodes || [], function (node) {
            if (typeof node !== 'string' || node === 'localhost' || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$/.test(node)) { invalid = true; return; }
            if (unique.indexOf(node) < 0) { unique.push(node); }
        });
        unique.sort(); panel.permissionScope = JSON.stringify(unique);
        if (invalid || !unique.length || unique.length > 2) { if (done) { done(); } return; }
        var generation = panel.permissionGeneration, remaining = unique.length, completed = [];
        panel.permissionPending = true;
        function complete(node, data, response) {
            if (!S.alive(panel) || generation !== panel.permissionGeneration || completed.indexOf(node) >= 0) { return; }
            completed.push(node);
            var valid = data && data.schema === 1 && data.node === node && data.scope === 'selected-node'
                && data.execution_rechecks_permissions === true && data.read_only === true
                && data.actions && data.privileges && data.privileges['Sys.Audit'] === true;
            panel.permissionRows[node] = valid ? {status: 'Available', actions: data.actions}
                : {status: 'Unavailable', actions: {}, reason: response ? readError(response) : tr('Invalid permission observation')};
            remaining -= 1;
            if (!remaining) { panel.permissionPending = false; panel.permissionAt = performance.now(); if (done) { done(); } }
        }
        Ext.Array.each(unique, function (node) {
            S.api(node, 'node-capabilities', 'GET', {},
                function (data) { complete(node, data); }, function (response) { complete(node, null, response); }, 15000);
        });
    };
    S.performanceActionAllowed = function (panel, nodes, action) {
        var scope = Ext.Array.unique(nodes || []).slice().sort();
        if (!scope.length || panel.permissionScope !== JSON.stringify(scope) || panel.permissionPending
            || panel.permissionAt === null || panel.permissionAt === undefined
            || performance.now() - panel.permissionAt >= 15000) { return false; }
        return Ext.Array.every(scope, function (node) {
            var row = (panel.permissionRows || {})[node];
            return row && row.status === 'Available' && row.actions[action] === true;
        });
    };
    S.performancePermissionText = function (panel, action) {
        if (panel.permissionPending) { return tr('Checking permissions on selected nodes...'); }
        var names = Ext.Object.getKeys(panel.permissionRows || {}).sort();
        if (!names.length) { return tr('Select endpoints and check their node permissions.'); }
        if (panel.permissionAt === null || performance.now() - panel.permissionAt >= 15000) { return tr('Permission observation is stale. Recheck permissions.'); }
        return Ext.Array.map(names, function (node) {
            var row = panel.permissionRows[node];
            return node + ': ' + (row.status !== 'Available' ? tr('Unavailable') + ' · ' + row.reason
                : row.actions[action] === true ? tr('Allowed') : tr('Permission denied'));
        }).join(' · ');
    };
    function canCancelObserved(panel, node) { var row = (panel.permissionRows || {})[node]; return !!(row && row.status === 'Available' && row.actions.cancel === true); }
    function freshAction(panel, action) { return S.performanceActionAllowed(panel, [panel.node.getValue()], action); }
    function clearMeasurements(panel) {
        if (panel.resultGrid) { panel.resultGrid.store.removeAll(); }
        if (panel.grid) { panel.grid.store.removeAll(); }
        if (panel.raw) { panel.raw.setValue(''); }
        if (panel.measurementNote) { panel.measurementNote.hide(); panel.measurementNote.update(''); }
    }
    function observeNode(panel) {
        S.observePerformancePermissions(panel, [panel.node.getValue()], function () { panel.updateAccessActions(); });
        panel.updateAccessActions();
    }
    function installNodeAccess(panel) {
        panel.node.on('change', function () { panel.invalidate(); observeNode(panel); });
        panel.path.on('change', function () { panel.invalidate(); panel.updateAccessActions(); });
        panel.permissionNote = Ext.create('Ext.Component', {dock: 'top', padding: 8, ariaRole: 'status', ariaAttributes: {'aria-live': 'polite', 'aria-atomic': 'true'}});
        panel.addDocked(panel.permissionNote);
        panel.accessBtn = Ext.create('Ext.button.Button', {text: tr('Check permissions'), handler: function () { if (!panel.running) { observeNode(panel); } }});
        panel.getDockedItems('toolbar[dock=top]')[0].add(panel.accessBtn);
        panel.on('afterrender', function () { observeNode(panel); panel.accessTimer = Ext.TaskManager.start({run: function () { if (S.alive(panel)) { panel.updateAccessActions(); } }, interval: 1000}); });
        panel.on('beforedestroy', function () { S.clearPerformancePermissions(panel); if (panel.accessTimer) { Ext.TaskManager.stop(panel.accessTimer); } });
    }
    function validJob(job) { return typeof job === 'string' && /^[a-f0-9]{32}$/.test(job); }
    // Navigation is observation-only: only the explicit Cancel button may mutate a job.
    S.detachPerformanceJob = function (panel) {
        panel._performancePoll = null;
        panel._performanceJob = null;
        panel._performanceCancel = null;
    };
    function lockContext(panel, busy) { panel.running = busy; Ext.Array.each([panel.node, panel.path, panel.depth, panel.top], function (field) { if (field) { field.setDisabled(busy); } }); if (panel.updateAccessActions) { panel.updateAccessActions(); } }
    function loadNodes(combo, note) {
        S.loadClusterNodeStates(function (states, rows) { if (!S.alive(combo)) { return; } combo.store.loadData(rows); if (combo.getValue() && !states[combo.getValue()]) { combo.setValue(null); } }, function (r) { if (S.alive(combo)) { combo.store.removeAll(); combo.setValue(null); readFailed(note, r); } }, true);
    }
    function rawField() { return Ext.create('Ext.form.field.TextArea', {readOnly: true, fieldLabel: tr('Details'), labelAlign: 'top', anchor: '100%', height: 160}); }
    function technical(raw) { return {xtype: 'fieldset', title: tr('Technical details'), collapsible: true, collapsed: true, items: [raw]}; }
    function details(title, scope, row) { S.showOperationalReport({title: tr(title), scope: scope, summary: reasonText(row.reason) || PVEToolkitI18n.state(row.status), rows: [{node: row.node || '', object: row.ifname || row.path || row.name || row.storage || '', status: PVEToolkitI18n.state(row.status), message: reasonText(row.reason)}], details: row.raw || row}); }

    // Shared read-only inventory; concurrent Network/iperf/RDMA tabs reuse one request set.
    S.performanceNetwork = {data: null, at: null, waiters: null, generation: 0};
    S.loadPerformanceNetwork = function (callback, failure, force) {
        var cache = S.performanceNetwork;
        if (!force && cache.data && cache.at !== null && performance.now() - cache.at < 15000) { Ext.defer(function () { callback(cache.data); }, 0); return; }
        if (cache.waiters) { cache.waiters.push({ok: callback, fail: failure}); return; }
        cache.waiters = [{ok: callback, fail: failure}]; var generation = ++cache.generation;
        function finish(data, response) {
            if (generation !== cache.generation) { return; }
            var waiters = cache.waiters || []; cache.waiters = null; cache.data = data || null; cache.at = data ? performance.now() : null;
            Ext.Array.each(waiters, function (waiter) { if (data) { waiter.ok(data); } else if (waiter.fail) { waiter.fail(response); } });
        }
        S.loadClusterNodeStates(function (states, nodes) {
            S.mapLimit(nodes, function (node, done) {
                if (states[node.node].status !== 'online') { done({node: node.node, status: states[node.node].status === 'offline' ? 'Unavailable' : 'Unknown', reason: tr('Node is not online'), links: [], interfaces: [], rdma_interfaces: []}); return; }
                S.api(node.node, 'performance-network-inventory', 'GET', {}, function (data) {
                    if (!data || data.ok !== true || !Ext.isArray(data.interfaces) || !Ext.isArray(data.links) || !Ext.isArray(data.rdma_interfaces) || Ext.Array.some([data.interfaces, data.links, data.rdma_interfaces], function (rows) { return rows.length > 4096 || Ext.Array.some(rows, function (row) { return !row || !Ext.isObject(row) || typeof row.ifname !== 'string' || typeof row.address !== 'string'; }); }) || (data.checks && (!Ext.isArray(data.checks) || Ext.Array.some(data.checks, function (check) { return !check || typeof check.message !== 'string'; })))) { done({node: node.node, status: 'Unknown', reason: tr('Invalid network inventory'), links: [], interfaces: [], rdma_interfaces: []}); return; }
                    done(Ext.apply(Ext.apply({}, data), {node: node.node, status: data.routes_ok && data.rdma_ok ? 'Available' : 'Partial', reason: Ext.Array.map(data.checks || [], function (c) { return c.message; }).join('; ')}));
                }, function (r) { done({node: node.node, status: 'Unavailable', reason: readError(r), links: [], interfaces: [], rdma_interfaces: []}); }, 55000);
            }, function (rows) { finish(rows); });
        }, function (r) { finish(null, r); }, true);
    };

    Ext.define('PVEToolkit.Resources', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitResources', border: false, layout: 'border',
        initComponent: function () {
            var me = this; me.request = 0; me.pending = false;
            me.summary = topNote({});
            me.historyNode = Ext.create('Ext.form.field.ComboBox', {fieldLabel: tr('History'), labelWidth: 60, width: 260, editable: false, queryMode: 'local', valueField: 'value', displayField: 'text', value: me.nodename || 'cluster', store: {fields: ['value', 'text'], data: [{value: me.nodename || 'cluster', text: me.nodename || tr('Datacenter')}]}, listeners: {change: function () { if (me.snapshot) { me.loadHistory(); } }}});
            me.timeframe = Ext.create('Ext.form.field.ComboBox', {fieldLabel: tr('Time range'), labelWidth: 80, width: 220, editable: false, queryMode: 'local', value: 'hour', store: [['hour', tr('1 hour')], ['day', tr('1 day')], ['week', tr('1 week')], ['month', tr('1 month')], ['year', tr('1 year')]], listeners: {change: function () { if (me.snapshot) { me.loadHistory(); } }}});
            me.nodesGrid = grid('Nodes', ['node', 'status', 'cpu', 'memory', 'used', 'total', 'raw'], [col('Node', 'node'), col('Status', 'status'), col('CPU', 'cpu'), col('Memory', 'memory'), col('Used', 'used'), col('Capacity', 'total')], 'resourcesNodes');
            me.storageGrid = grid('Storage visibility', ['node', 'storage', 'status', 'used', 'total', 'free', 'raw'], [col('Node', 'node'), col('Storage', 'storage'), col('Status', 'status'), col('Used', 'used'), col('Capacity', 'total'), col('Free', 'free')], 'resourcesStorage');
            me.vmGrid = grid('VMs', ['node', 'name', 'vmid', 'status', 'cpu', 'memory', 'raw'], [col('VM', 'vmid'), col('Name', 'name'), col('Node', 'node'), col('Status', 'status'), col('CPU', 'cpu'), col('Memory', 'memory')], 'resourcesVMs');
            me.historyGrid = grid('Measurements', ['time', 'cpu', 'memory'], [{text: tr('Time'), dataIndex: 'time', flex: 2, renderer: function (v) { return S.escape(Ext.Date.format(new Date(v * 1000), 'Y-m-d H:i:s')); }}, col('CPU', 'cpu'), col('Memory', 'memory')], 'resourcesMeasurements');
            me.historyBox = Ext.create('Proxmox.widget.RRDChart', {height: 260, unit: 'percent', fields: ['cpu', 'mem'], fieldTitles: ['CPU', tr('Memory')], noTool: true, store: {fields: ['time', 'cpu', 'mem']}, axes: [{type: 'numeric', position: 'left', grid: true, minimum: 0, maximum: 100}, {type: 'time', position: 'bottom', fields: ['time']}]});
            me.historyNote = Ext.create('Ext.Component', {padding: 10});
            me.tabs = Ext.create('Ext.tab.Panel', {region: 'center', border: false, items: [me.nodesGrid, me.storageGrid, me.vmGrid, {xtype: 'panel', title: tr('RRD history'), scrollable: 'y', layout: {type: 'vbox', align: 'stretch'}, items: [{xtype: 'panel', border: false, height: 320, layout: {type: 'vbox', align: 'stretch'}, items: [me.historyNote, me.historyBox]}, Ext.apply(me.historyGrid, {flex: 1, minHeight: 200})]}]});
            Ext.Array.each([me.nodesGrid, me.storageGrid, me.vmGrid], function (g) { g.on('itemdblclick', function (view, record) { details('Details', (me.nodename ? tr('Node') + ': ' + me.nodename : tr('Datacenter')), record.data); }); g.on('itemkeydown', function (view, record, item, index, event) { if (event.getKey() === event.ENTER) { details('Details', me.nodename ? tr('Node') + ': ' + me.nodename : tr('Datacenter'), record.data); } }); });
            me.refresh = Ext.create('Ext.button.Button', {text: tr('Refresh'), iconCls: 'fa fa-refresh', handler: function () { me.reload(); }});
            me.tbar = {enableOverflow: true, items: [me.refresh, me.historyNode, me.timeframe]}; me.items = [me.summary, me.tabs];
            me.listeners = {afterrender: function () { me.reload(); me.freshnessTask = Ext.TaskManager.start({run: function () { if (me.snapshot && !S.isFresh(me.snapshotAt, 15000)) { status(me.summary, me.summaryText + ' · ' + S.staleText(), 'warning'); } }, interval: 1000}); }, beforedestroy: function () { if (me.freshnessTask) { Ext.TaskManager.stop(me.freshnessTask); } me.request += 1; me.historyRequest = (me.historyRequest || 0) + 1; }}; Ext.panel.Panel.prototype.initComponent.call(me);
        },
        renderPage: function (snapshot) {
            var me = this; me.snapshot = snapshot;
            var nodes = Ext.Array.map(snapshot.nodes, function (n) { var online = n.status === 'online'; return {node: n.node, status: PVEToolkitI18n.state(n.status || 'Unknown'), cpu: online && S.rrdNumber(n.maxcpu) > 0 ? metric(S.rrdNumber(n.cpu) === null ? null : n.cpu * 100, S.formatPct) : tr('Unknown'), memory: online && S.rrdNumber(n.mem) !== null && S.rrdNumber(n.maxmem) > 0 ? S.formatPct(S.pct(n.mem, n.maxmem)) : tr('Unknown'), used: online ? metric(n.mem, S.formatBytes) : tr('Unknown'), total: online ? metric(n.maxmem, S.formatBytes) : tr('Unknown'), raw: n}; });
            var storages = Ext.Array.map(snapshot.storageObservations, function (s) { var observed = Ext.Array.findBy(snapshot.nodes, function (n) { return n.node === s.node; }), available = s.status === 'available' && observed && observed.status === 'online'; return {node: s.node, storage: s.storage || s.id, status: PVEToolkitI18n.state(s.status || 'Unknown'), used: available ? metric(s.disk, S.formatBytes) : tr('Unknown'), total: available ? metric(s.maxdisk, S.formatBytes) : tr('Unknown'), free: available && S.rrdNumber(s.disk) !== null && S.rrdNumber(s.maxdisk) > 0 ? S.formatBytes(Math.max(0, s.maxdisk - s.disk)) : tr('Unknown'), raw: s}; });
            var vms = Ext.Array.map(snapshot.vms, function (v) { var running = v.status === 'running'; return {node: v.node, vmid: v.vmid, name: v.name || '', status: PVEToolkitI18n.state(v.status || 'Unknown'), cpu: running ? metric(S.rrdNumber(v.cpu) === null ? null : v.cpu * 100, S.formatPct) : tr('Unknown'), memory: running ? metric(v.mem, S.formatBytes) : tr('Unknown'), raw: v}; });
            me.nodesGrid.store.loadData(nodes); me.storageGrid.store.loadData(storages); me.vmGrid.store.loadData(vms);
            var data = me.nodename ? [{value: me.nodename, text: me.nodename}] : [{value: 'cluster', text: tr('Datacenter')}].concat(Ext.Array.map(snapshot.nodes, function (n) { return {value: n.node, text: n.node}; }));
            me.historyNode.suspendEvents(); me.historyNode.store.loadData(data); if (!me.historyNode.store.findRecord('value', me.historyNode.getValue())) { me.historyNode.setValue(me.nodename || 'cluster'); } me.historyNode.resumeEvents();
            me.snapshotAt = performance.now(); me.summaryText = (me.nodename ? tr('Node') + ': ' + me.nodename : tr('Datacenter')) + ' · ' + tr(snapshot.state) + ' · CPU ' + metric(snapshot.cpu, S.formatPct) + ' · ' + tr('Memory') + ' ' + metric(snapshot.ram, S.formatPct) + ' · ' + tr('Storage') + ' ' + metric(snapshot.storage, S.formatPct); status(me.summary, me.summaryText); me.loadHistory();
        },
        loadHistory: function () {
            var me = this, request = me.historyRequest = (me.historyRequest || 0) + 1, scope = me.historyNode.getValue(), tf = me.timeframe.getValue();
            me.historyGrid.store.removeAll(); status(me.historyNote, tr('Loading')); me.historyBox.getStore().removeAll();
            function ready(points, errors) { if (!S.alive(me) || request !== me.historyRequest) { return; } status(me.historyNote, (scope === 'cluster' ? tr('Datacenter') : tr('Node') + ': ' + scope) + ' · ' + (errors && errors.length ? tr('Partial') + ': ' + errors.join('; ') : tr('RRD measurements; missing samples remain gaps'))); me.historyBox.getStore().loadData(Ext.Array.map(points, function (p) { return {time: new Date(p.time * 1000), cpu: p.cpu, mem: p.mem}; })); me.historyGrid.store.loadData(Ext.Array.map(points, function (p) { return {time: p.time, cpu: metric(p.cpu, S.formatPct), memory: metric(p.mem, S.formatPct)}; })); }
            if (scope === 'cluster') { S.aggregateRrd(Ext.Array.map(me.snapshot.nodes, function (n) { return n.node; }), tf, ready); }
            else { S.loadNodeRrd(scope, tf, function (rows) { ready(S.rrdPoints(rows), []); }, function (r) { ready([], [readError(r)]); }); }
        },
        reload: function () {
            var me = this; if (me.pending) { return; } me.pending = true; var request = ++me.request; me.snapshot = null; me.snapshotAt = null; me.historyRequest = (me.historyRequest || 0) + 1;
            Ext.Array.each([me.nodesGrid, me.storageGrid, me.vmGrid, me.historyGrid], function (g) { g.store.removeAll(); }); me.historyBox.getStore().removeAll(); me.refresh.setDisabled(true); me.tabs.setLoading(true); status(me.summary, tr('Loading'));
            function finish() { if (!S.alive(me) || request !== me.request) { return false; } me.pending = false; me.refresh.setDisabled(false); me.tabs.setLoading(false); return true; }
            S.loadSnapshot(function (snapshot) { if (finish()) { me.renderPage(me.nodename ? S.scopeSnapshot(snapshot, me.nodename) : snapshot); } }, function (r) { if (finish()) { readFailed(me.summary, r); } });
        }
    });

    Ext.define('PVEToolkit.Network', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitNetwork', border: false, layout: 'border',
        initComponent: function () {
            var me = this; me.request = 0;
            me.note = topNote({});
            me.nodes = grid('Nodes', ['node', 'status', 'reason', 'raw'], [col('Node', 'node'), col('Status', 'status'), col('Reason', 'reason', 3)], 'networkNodes');
            me.links = grid('Interfaces', ['node', 'ifname', 'address', 'operstate', 'driver', 'mtu', 'rdma_capability', 'default_route', 'reason', 'raw'], [col('Node', 'node', 1, 130), col('Interface', 'ifname', 1, 100), col('Address', 'address', 2, 140), col('Link', 'operstate'), col('Driver', 'driver', 1, 110), col('MTU', 'mtu', 1, 65), col('RDMA', 'rdma_capability', 1, 135), col('Default route', 'default_route', 1, 175), col('Reason', 'reason', 2)], 'networkLinks');
            me.rdma = grid('RDMA', ['node', 'ifname', 'address', 'rdma_device', 'rdma_port', 'gid_index', 'rdma_state', 'driver', 'mtu', 'raw'], [col('Node', 'node', 1, 130), col('Interface', 'ifname', 1, 100), col('Address', 'address', 2, 140), col('RDMA device', 'rdma_device', 1, 140), col('Port', 'rdma_port', 1, 65), col('GID', 'gid_index', 1, 65), col('Status', 'rdma_state'), col('Driver', 'driver', 1, 110), col('MTU', 'mtu', 1, 65)], 'networkRDMA');
            var tabs = Ext.create('Ext.tab.Panel', {region: 'center', items: [me.links, me.rdma, me.nodes]});
            var detail = {text: tr('View details'), handler: function () { var row = tabs.getActiveTab().getSelectionModel().getSelection()[0]; if (row) { details('Network diagnostics', tr('Node') + ': ' + row.get('node'), row.data); } }};
            Ext.Array.each([me.links, me.rdma, me.nodes], function (g) { g.on('itemdblclick', function (view, row) { details('Network diagnostics', tr('Node') + ': ' + row.get('node'), row.data); }); g.on('itemkeydown', function (view, row, item, index, e) { if (e.getKey() === e.ENTER) { details('Network diagnostics', tr('Node') + ': ' + row.get('node'), row.data); } }); });
            me.tbar = {enableOverflow: true, items: [{text: tr('Refresh'), handler: function () { me.reload(true); }}, detail]}; me.items = [me.note, tabs]; me.listeners = {afterrender: function () { me.reload(false); }}; Ext.panel.Panel.prototype.initComponent.call(me);
        },
        reload: function (force) {
            var me = this, request = ++me.request; Ext.Array.each([me.nodes, me.links, me.rdma], function (g) { g.store.removeAll(); }); me.setLoading(true); me.shown = me.shown || S.staleTimer(me, function () { status(me.note, S.staleText(), 'warning'); }); me.shown(false); status(me.note, tr('Loading'));
            S.loadPerformanceNetwork(function (rows) { if (!S.alive(me) || request !== me.request) { return; } me.setLoading(false); var selected = me.nodename ? Ext.Array.filter(rows, function (r) { return r.node === me.nodename; }) : rows, links = [], rdma = [];
                Ext.Array.each(selected, function (r) { Ext.Array.each(r.links, function (i) { links.push(Ext.apply(Ext.apply({}, i), {node: r.node, driver: i.driver || tr('Unknown'), rdma_capability: tr(i.rdma_capability || 'Unknown'), default_route: tr(i.default_route === null ? 'Unknown' : i.default_route ? 'Yes' : 'No'), raw: i})); }); Ext.Array.each(r.rdma_interfaces, function (i) { rdma.push(Ext.apply(Ext.apply({}, i), {node: r.node, raw: i})); }); });
                me.nodes.store.loadData(selected); me.links.store.loadData(links); me.rdma.store.loadData(rdma); status(me.note, (me.nodename ? tr('Node') + ': ' + me.nodename : tr('Datacenter')) + ' · ' + tr('Read-only network inventory; default route does not prove management role') + ' · ' + tr(inventoryState(selected))); me.shown(true);
            }, function (r) { if (S.alive(me) && request === me.request) { me.setLoading(false); readFailed(me.note, r); } }, force);
        }
    });

    function clearPerformanceJob(panel, token) {
        if (panel._performancePoll !== token) { return; }
        S.detachPerformanceJob(panel);
        panel.cancelBtn.setDisabled(true);
    }
    S.cancelPerformanceJob = function (panel) {
        const job = panel._performanceJob;
        if (!S.alive(panel) || !job || job.verified !== true || panel._performanceCancel || !canCancelObserved(panel, job.node)) { return; }
        const token = {};
        panel._performanceCancel = token;
        panel.cancelBtn.setDisabled(true);
        function current() {
            return S.alive(panel) && panel._performanceJob === job && panel._performanceCancel === token;
        }
        S.api(job.node, 'performance-job-cancel', 'POST', {job: job.job}, function () {
            if (current()) { status(panel.note, tr('Cancellation requested; awaiting worker outcome')); }
        }, function () {
            if (!current()) { return; }
            panel._performanceCancel = null;
            panel.cancelBtn.setDisabled(!canCancelObserved(panel, job.node));
            status(panel.note, tr('Cancellation response unavailable; outcome unknown') + ' · ' + job.job);
        }, 15000);
    };
    function validJobState(state, node, job, kind) {
        return state && state.schema === 'pve-toolkit/performance-job/1' && state.node === node
            && state.job === job && state.kind === kind && ['queued', 'running', 'complete', 'error', 'cancelled'].indexOf(state.status) >= 0;
    }
    function validJobResult(data, kind) {
        if (!data || typeof data !== 'object' || Array.isArray(data) || data.ok !== true
            || typeof data.path !== 'string' || !data.path.startsWith('/') || data.path.length > 4096) { return false; }
        if (kind === 'pveperf') { return Array.isArray(data.metrics) && typeof data.raw === 'string'; }
        return kind === 'disk-usage' && Array.isArray(data.directories) && Array.isArray(data.files)
            && Array.isArray(data.findings) && data.filesystem && typeof data.filesystem === 'object'
            && !Array.isArray(data.filesystem) && typeof data.truncated === 'boolean';
    }
    S.pollPerformanceJob = function (panel, node, job, maxWait, done, failed) {
        if (!S.alive(panel)) { return; }
        if (!validJob(job) || ['pveperf', 'disk-usage'].indexOf(panel.jobKind) < 0) { failed(tr('Invalid job identifier; outcome unknown')); return; }
        const token = {}, started = performance.now();
        panel._performancePoll = token;
        panel._performanceJob = {node: node, job: job, verified: false};
        panel._performanceCancel = null;
        panel.cancelBtn.setDisabled(true);
        function current() { return S.alive(panel) && panel._performancePoll === token; }
        function finish(callback, value) { clearPerformanceJob(panel, token); callback(value); }
        function unknown() { finish(failed, tr('Observation unavailable; job outcome unknown. No automatic cancellation sent') + ' · ' + node + ' · ' + job); }
        function poll() {
            if (!current()) { return; }
            if (performance.now() - started >= maxWait) { unknown(); return; }
            let settled = false;
            function accept() { if (!current() || settled) { return false; } settled = true; return true; }
            S.api(node, 'performance-job-status', 'GET', {job: job}, function (state) {
                if (!accept()) { return; }
                if (!validJobState(state, node, job, panel.jobKind) || state.observation_only === true) { unknown(); return; }
                if (state.status === 'complete') {
                    if (state.ok !== true || !validJobResult(state.result, panel.jobKind)) { unknown(); return; }
                    finish(done, state.result); return;
                }
                if (state.status === 'error' || state.status === 'cancelled') {
                    finish(failed, (typeof state.error === 'string' ? state.error : tr('Worker reported a terminal state')) + ' · ' + job); return;
                }
                panel._performanceJob.verified = true;
                panel.cancelBtn.setDisabled(!!panel._performanceCancel || !canCancelObserved(panel, node));
                status(panel.note, tr('Job reported') + ' · ' + node + ' · ' + PVEToolkitI18n.state(state.status) + ' · ' + job);
                Ext.defer(poll, performance.now() - started < 3000 ? 500 : 1500);
            }, function () { if (accept()) { unknown(); } }, 15000);
        }
        Ext.defer(poll, 250);
    };

    // Reattach only to a known ID in the current node and typed view.
    S.observeExistingPerformanceJob = function (panel, node, request, job) {
        if (!S.alive(panel) || panel.running || request !== panel.request
            || panel.node.getValue() !== node || !validJob(job) || ['pveperf', 'disk-usage'].indexOf(panel.jobKind) < 0 || !freshAction(panel, 'job_status')) {
            return false;
        }
        panel.invalidate();
        const generation = panel.request;
        lockContext(panel, true);
        status(panel.note, tr('Observing existing job') + ' · ' + node + ' · ' + job);
        function current() {
            return S.alive(panel) && generation === panel.request && panel.node.getValue() === node;
        }
        S.pollPerformanceJob(panel, node, job, panel.jobWait, function (data) {
            if (!current()) { return; }
            lockContext(panel, false);
            panel.renderResult(data, job);
        }, function (message) {
            if (!current()) { return; }
            lockContext(panel, false);
            status(panel.note, message);
        });
        return true;
    };
    function promptExistingJob(panel) {
        const node = panel.node.getValue(), request = panel.request;
        if (panel.running || !freshAction(panel, 'job_status')) { return; }
        Ext.Msg.prompt(tr('Observe existing job'), tr('Enter the 32-character Job ID from this node. No new job will be started.'),
            function (button, value) {
                if (button !== 'ok' || !S.alive(panel)) { return; }
                if (!S.observeExistingPerformanceJob(panel, node, request, value)) {
                    status(panel.note, tr('Invalid job ID, changed context or stale permission observation.'));
                }
            });
    }

    Ext.define('PVEToolkit.Benchmark', {
        extend: 'Ext.panel.Panel', border: false, layout: 'border',
        initComponent: function () {
            var me = this; me.running = false; me.inventoryAt = null; me.allEndpoints = []; me.endpointGeneration = 0;
            me.serverStore = Ext.create('Ext.data.Store', {fields: ['id', 'display', 'node', 'ifname', 'address', 'family', 'prefix', 'network', 'driver', 'mtu', 'fingerprint', 'default_route', 'link_ready', 'rdma_device', 'rdma_port', 'gid_index', 'rdma_state', 'iperf3_version', 'tool_available']}); me.clientStore = Ext.create('Ext.data.Store', {fields: ['id', 'display', 'node', 'ifname', 'address', 'family', 'prefix', 'network', 'driver', 'mtu', 'fingerprint', 'default_route', 'link_ready', 'rdma_device', 'rdma_port', 'gid_index', 'rdma_state', 'iperf3_version', 'tool_available']});
            me.server = Ext.create('Ext.form.field.ComboBox', {fieldLabel: tr('Server interface'), labelWidth: 140, editable: false, queryMode: 'local', valueField: 'id', displayField: 'display', store: me.serverStore, listConfig: {getInnerTpl: function () { return '{display:htmlEncode}'; }}, listeners: {change: function () { me.filterClients(); }}});
            me.client = Ext.create('Ext.form.field.ComboBox', {fieldLabel: tr('Client interface'), labelWidth: 140, editable: false, queryMode: 'local', valueField: 'id', displayField: 'display', store: me.clientStore, listConfig: {getInnerTpl: function () { return '{display:htmlEncode}'; }}, listeners: {change: function () { me.updateTestState(); }}});
            me.allowRoute = Ext.create('Ext.form.field.Checkbox', {boxLabel: tr('Include default-route, unknown-route or possible management interfaces'), listeners: {change: function () { me.populateEndpoints(); }}});
            me.duration = Ext.create('Ext.form.field.Number', {fieldLabel: tr('Seconds'), value: 10, minValue: 1, maxValue: 120, allowDecimals: false});
            me.port = Ext.create('Ext.form.field.Number', {fieldLabel: tr('Port'), value: me.rdmaMode ? 18515 : 5201, minValue: 1024, maxValue: 65535, allowDecimals: false});
            me.streams = Ext.create('Ext.form.field.Number', {fieldLabel: tr('Streams'), value: 1, minValue: 1, maxValue: 64, allowDecimals: false});
            me.reverse = Ext.create('Ext.form.field.Checkbox', {boxLabel: tr('Reverse direction')}); me.reversed = me.reverse;
            me.test = Ext.create('Ext.form.field.ComboBox', {fieldLabel: tr('Test'), editable: false, value: 'write_bw', store: [['write_bw', 'ib_write_bw'], ['read_bw', 'ib_read_bw'], ['send_bw', 'ib_send_bw'], ['write_lat', 'ib_write_lat'], ['read_lat', 'ib_read_lat'], ['send_lat', 'ib_send_lat']], listeners: {change: function () { if (me.qps) { me.updateMode(); } }}});
            me.size = Ext.create('Ext.form.field.Number', {fieldLabel: tr('Bytes'), value: 65536, minValue: 1, maxValue: 16777216, allowDecimals: false});
            me.qps = Ext.create('Ext.form.field.Number', {fieldLabel: tr('QPs'), value: 1, minValue: 1, maxValue: 64, allowDecimals: false});
            me.rdmaCm = Ext.create('Ext.form.field.Checkbox', {boxLabel: tr('RDMA CM (-R)'), checked: true}); me.bidi = Ext.create('Ext.form.field.Checkbox', {boxLabel: tr('Bidirectional'), listeners: {change: function () { me.updateDirection(); }}});
            me.options = Ext.create('Ext.form.Panel', {border: false, bodyPadding: 10, defaults: {anchor: '100%', labelWidth: 140}, items: [me.server, me.client, me.allowRoute, me.permissionNote = Ext.create('Ext.Component', {padding: '6 0', ariaRole: 'status', ariaAttributes: {'aria-live': 'polite', 'aria-atomic': 'true'}}), {xtype: 'fieldset', title: tr('Advanced options'), collapsible: true, collapsed: true, defaults: {anchor: '100%', labelWidth: 140}, items: (me.rdmaMode ? [me.test, me.size, me.qps, me.rdmaCm, me.bidi] : [me.streams]).concat([me.duration, me.port, me.reverse])}]});
            me.raw = rawField(); me.resultGrid = grid('Results', ['metric', 'value'], [col('Metric', 'metric', 2), col('Value', 'value')], 'benchmarkResults'); me.measurementNote = Ext.create('Ext.Component', {dock: 'bottom', padding: 8, hidden: true, ariaRole: 'status'}); me.resultGrid.addDocked(me.measurementNote); me.nodeResults = grid('Nodes', ['node', 'status', 'reason'], [col('Node', 'node'), col('Status', 'status'), col('Reason', 'reason', 3)], 'benchmarkNodes');
            me.note = Ext.create('Ext.Component', {padding: 10});
            me.result = Ext.create('Ext.tab.Panel', {region: 'center', items: [me.resultGrid, me.nodeResults, {xtype: 'panel', title: tr('Technical details'), layout: 'anchor', bodyPadding: 10, items: [technical(me.raw)]}]});
            me.optionsBox = Ext.create('Ext.panel.Panel', {region: 'north', layout: 'anchor', height: '55%', scrollable: true, items: [me.note, me.options]});
            me.testBtn = Ext.create('Ext.button.Button', {text: tr(me.rdmaMode ? 'Run RDMA test' : 'Run iperf3 test'), iconCls: 'fa fa-play', disabled: true, handler: function () { me.runTest(); }});
            me.cancelBtn = Ext.create('Ext.button.Button', {text: tr('Cancel test'), iconCls: 'fa fa-stop', disabled: true, handler: function () { S.cancelPerformanceJob(me); }});
            me.reloadBtn = Ext.create('Ext.button.Button', {text: tr('Reload interfaces'), handler: function () { me.loadInterfaces(true); }});
            me.accessBtn = Ext.create('Ext.button.Button', {text: tr('Check permissions'), handler: function () { me.observeAccess(); }}); me.tbar = {enableOverflow: true, items: [me.reloadBtn, me.accessBtn, me.testBtn, me.cancelBtn]}; me.items = [me.optionsBox, me.result];
            me.options.getForm().getFields().each(function (f) { if (f !== me.server && f !== me.client && f !== me.allowRoute) { f.on('change', function () { if (!me.running) { clearMeasurements(me); } me.updateTestState(); }); } });
            me.listeners = {afterrender: function () { me.updateMode(); me.loadInterfaces(false); me.freshnessTask = Ext.TaskManager.start({run: function () { me.updateTestState(); }, interval: 1000}); }, beforedestroy: function () { me.endpointGeneration += 1; S.clearPerformancePermissions(me); S.detachPerformanceJob(me); Ext.Array.each(me.rdmaMode ? [me.streams] : [me.test, me.size, me.qps, me.rdmaCm, me.bidi], function (field) { field.destroy(); }); if (me.freshnessTask) { Ext.TaskManager.stop(me.freshnessTask); } }}; Ext.panel.Panel.prototype.initComponent.call(me);
        },
        selected: function (combo, store) { var record = store.findRecord('id', combo.getValue(), 0, false, true, true); return record ? record.data : null; },
        loadInterfaces: function (force) { var me = this; if (me.running) { return; } var generation = ++me.endpointGeneration; S.clearPerformancePermissions(me); clearMeasurements(me); me.inventoryAt = null; me.serverStore.removeAll(); me.clientStore.removeAll(); me.allEndpoints = []; me.server.setValue(null); me.client.setValue(null); me.updateTestState(); status(me.note, tr('Datacenter') + ' · ' + tr('Loading'));
            S.loadPerformanceNetwork(function (nodes) { if (!S.alive(me) || generation !== me.endpointGeneration) { return; } me.nodeResults.store.loadData(nodes); me.allEndpoints = []; Ext.Array.each(nodes, function (node) { Ext.Array.each(me.rdmaMode ? node.rdma_interfaces : node.interfaces, function (row) { var ep = Ext.apply({}, row); ep.node = node.node; ep.id = [node.node, row.ifname, row.address, row.rdma_device || '', row.rdma_port || ''].join('|'); ep.tool_available = me.rdmaMode ? node.perftest || {} : !!(node.iperf3 && node.iperf3.available); ep.iperf3_version = node.iperf3 && node.iperf3.version || ''; ep.display = node.node + ' / ' + row.ifname + ' / ' + row.address + '/' + row.prefix + ' · ' + tr('Driver') + ': ' + (row.driver || tr('Unknown')) + ' · MTU ' + row.mtu + ' · ' + row.operstate + (me.rdmaMode ? ' · ' + row.rdma_device + ':' + row.rdma_port + ' · ' + row.rdma_state : ' · RDMA ' + row.rdma_capability); me.allEndpoints.push(ep); }); }); me.inventoryAt = S.performanceNetwork.at; me.populateEndpoints();
                var old = Ext.Array.filter(nodes, function (n) { return n.iperf3 && n.iperf3.version && !n.iperf3.multithread_streams; }); status(me.note, tr('Datacenter') + ' · ' + tr(inventoryState(nodes)) + ' · ' + tr('Run test generates high-rate traffic between the selected endpoints; use a maintenance window. Unknown or down links are excluded.') + (!me.rdmaMode && old.length ? ' · ' + tr('iperf3 below 3.16 has limited multithread support') + ': ' + Ext.Array.map(old, function (n) { return n.node + ' ' + n.iperf3.version; }).join(', ') : ''));
            }, function (r) { if (S.alive(me) && generation === me.endpointGeneration) { readFailed(me.note, r); } }, force); },
        populateEndpoints: function () { var me = this; me.server.setValue(null); me.client.setValue(null); var rows = Ext.Array.filter(me.allEndpoints, function (ep) { return ep.link_ready === true && /^[a-f0-9]{64}$/.test(ep.fingerprint || '') && ((ep.default_route === false && !ep.management_hint) || me.allowRoute.getValue()); }); me.serverStore.loadData(rows); me.clientStore.removeAll(); me.updateTestState(); },
        filterClients: function () { var me = this, server = me.selected(me.server, me.serverStore); me.client.setValue(null); me.clientStore.loadData(server ? Ext.Array.filter(me.serverStore.getRange(), function (record) { var ep = record.data; return ep.node !== server.node && ep.network === server.network && ep.family === server.family && ep.prefix === server.prefix && ep.address !== server.address; }).map(function (r) { return r.data; }) : []); me.updateTestState(); },
        updateDirection: function () { var both = !!this.bidi.getValue(); this.reverse.setDisabled(both); if (both) { this.reverse.setValue(false); } },
        updateMode: function () { if (!this.qps) { return; } var bw = String(this.test.getValue()).indexOf('_bw') > 0; this.qps.setDisabled(!bw); this.bidi.setDisabled(!bw); if (!bw) { this.qps.setValue(1); this.bidi.setValue(false); } this.updateDirection(); this.updateTestState(); },
        observeAccess: function () { var me = this, server = me.selected(me.server, me.serverStore), client = me.selected(me.client, me.clientStore); if (me.running) { return; } S.observePerformancePermissions(me, server && client ? [server.node, client.node] : [], function () { me.updateTestState(); }); me.updateTestState(); },
        updateTestState: function () { if (!this.testBtn) { return; } this.testBtn.setDisabled(true); var me = this, server = me.selected(me.server, me.serverStore), client = me.selected(me.client, me.clientStore), nodes = server && client ? [server.node, client.node] : [], key = JSON.stringify(Ext.Array.unique(nodes).slice().sort()), fresh = S.isFresh(me.inventoryAt, 15000);
            var context = [server && server.id, client && client.id].join('|');
            if (!me.running && context !== me.endpointContext) { me.endpointContext = context; clearMeasurements(me); }
            if (!me.running && key !== (me.permissionScope || '')) { me.observeAccess(); return; }
            status(me.permissionNote, tr('Paired measurements are unavailable pending listener lifecycle qualification. Inventory is read-only.'));
            me.accessBtn.setDisabled(me.running || !server || !client || me.permissionPending);
            if (!fresh && me.inventoryAt !== null && !me.running) { status(me.note, S.staleText(), 'warning'); } },
        // Do not submit either half of the paired workflow until both qualify.
        runTest: function () {
            this.testBtn.setDisabled(true);
            status(this.note, tr('Paired measurements are unavailable pending listener lifecycle qualification.'));
        }
    });
    Ext.define('PVEToolkit.Iperf3', {extend: 'PVEToolkit.Benchmark', alias: 'widget.pveToolkitIperf3', rdmaMode: false});
    Ext.define('PVEToolkit.RdmaPerf', {extend: 'PVEToolkit.Benchmark', alias: 'widget.pveToolkitRdma', rdmaMode: true});

    Ext.define('PVEToolkit.PvePerf', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitPvePerf', border: false, layout: 'border',
        jobKind: 'pveperf', jobWait: 260000,
        initComponent: function () {
            var me = this; me.request = 0; me.node = nodeCombo(me.nodename);
            me.path = Ext.create('Ext.form.field.Text', {fieldLabel: tr('Path'), width: 300, value: '/', allowBlank: false});
            me.note = topNote({ariaRole: 'status'});
            me.raw = rawField(); me.grid = grid('Results', ['metric', 'value'], [col('Metric', 'metric'), col('Value', 'value', 2)]);
            me.items = [me.note, {xtype: 'panel', region: 'center', layout: 'border', items: [Ext.apply(me.grid, {region: 'center'}), {xtype: 'panel', region: 'south', height: 210, collapsible: true, collapsed: true, title: tr('Technical details'), items: [me.raw]}]}];
            me.testBtn = Ext.create('Ext.button.Button', {text: tr('Run test'), disabled: true, handler: function () { me.runTest(); }});
            me.cancelBtn = Ext.create('Ext.button.Button', {text: tr('Cancel'), disabled: true, handler: function () { S.cancelPerformanceJob(me); }});
            me.consent = Ext.create('Ext.form.field.Checkbox', {boxLabel: tr('I authorize this node-local CPU and storage benchmark'), listeners: {change: function () { if (me.permissionNote) { me.updateAccessActions(); } }}});
            me.observeBtn = Ext.create('Ext.button.Button', {text: tr('Observe job'), disabled: true, handler: function () { promptExistingJob(me); }});
            me.tbar = {enableOverflow: true, items: [me.node, me.path, me.consent, me.testBtn, me.observeBtn, me.cancelBtn]};
            me.listeners = {afterrender: function () { loadNodes(me.node, me.note); status(me.note, tr('Node-local CPU, storage and DNS benchmark; run during a maintenance window. Closing this view does not cancel a job.')); }, beforedestroy: function () { me.request += 1; S.detachPerformanceJob(me); }};
            Ext.panel.Panel.prototype.initComponent.call(me); installNodeAccess(me);
        },
        invalidate: function () { this.request += 1; this.consent.setValue(false); clearMeasurements(this); status(this.note, tr('Context changed. Previous results cleared.')); },
        updateAccessActions: function () {
            var me = this; me.testBtn.setDisabled(me.running || !freshAction(me, 'benchmark') || !me.consent.getValue() || !me.path.isValid());
            me.observeBtn.setDisabled(me.running || !freshAction(me, 'job_status'));
            if (me.accessBtn) { me.accessBtn.setDisabled(me.running || me.permissionPending || !me.node.getValue()); }
            status(me.permissionNote, S.performancePermissionText(me, 'benchmark'));
        },
        renderResult: function (data, job) {
            this.grid.store.loadData(data.metrics || []);
            this.raw.setValue(data.raw || '');
            status(this.note, tr('Completed') + ' · ' + this.node.getValue() + ' · ' + data.path + ' · ' + job);
        },
        runTest: function () {
            var me = this, node = me.node.getValue(); me.updateAccessActions(); if (me.testBtn.disabled || me.running) { return; }
            var request = ++me.request; lockContext(me, true); me.consent.setValue(false); clearMeasurements(me); status(me.note, tr('Submitting job') + ' · ' + node);
            let startSettled = false;
            S.api(node, 'performance-pveperf', 'POST', {path: me.path.getValue()}, function (state) {
                if (startSettled || !S.alive(me) || request !== me.request || me.node.getValue() !== node) { return; }
                startSettled = true;
                if (!state || !validJobState(state, node, state.job, me.jobKind) || !validJob(state.job)) { failed(tr('Invalid start response; job outcome unknown')); return; }
                S.pollPerformanceJob(me, node, state.job, 260000, function (data) {
                    if (!S.alive(me) || request !== me.request || me.node.getValue() !== node) { return; }
                    lockContext(me, false); me.renderResult(data, state.job);
                }, failed);
            }, function (r) { if (!startSettled) { startSettled = true; failed(tr('Start response unavailable; job outcome unknown') + ' · ' + error(r)); } });
            function failed(message) { if (S.alive(me) && request === me.request && me.node.getValue() === node) { lockContext(me, false); status(me.note, message); } }
        }
    });

    Ext.define('PVEToolkit.DiskUsage', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitDiskUsage', border: false, layout: 'border',
        jobKind: 'disk-usage', jobWait: 640000,
        initComponent: function () {
            var me = this; me.request = 0; me.node = nodeCombo(me.nodename);
            me.path = Ext.create('Ext.form.field.Text', {fieldLabel: tr('Path'), width: 240, value: '/'});
            me.depth = Ext.create('Ext.form.field.Number', {fieldLabel: tr('Depth'), labelWidth: 55, width: 115, value: 2, minValue: 1, maxValue: 5, allowDecimals: false});
            me.top = Ext.create('Ext.form.field.Number', {fieldLabel: tr('Top'), labelWidth: 55, width: 125, value: 25, minValue: 5, maxValue: 100, allowDecimals: false});
            me.note = topNote({ariaRole: 'status'});
            me.fileGrid = grid('Disk usage', ['path', 'allocated', 'bytes', 'category', 'reason', 'raw'], [col('Path', 'path', 3), sizeCol('Space on disk', 'allocated'), sizeCol('File length', 'bytes'), col('Type', 'category'), col('Reason', 'reason', 2)], 'diskEntries');
            me.raw = rawField();
            me.cancelBtn = Ext.create('Ext.button.Button', {text: tr('Cancel'), tooltip: tr('Start, status and cancellation require Sys.Modify on the selected node'), disabled: true, handler: function () { S.cancelPerformanceJob(me); }});
            me.runBtn = Ext.create('Ext.button.Button', {text: tr('Analyze disk'), disabled: true, handler: function () { me.runScan(); }});
            me.observeBtn = Ext.create('Ext.button.Button', {text: tr('Observe job'), disabled: true, handler: function () { promptExistingJob(me); }});
            me.tbar = {enableOverflow: true, items: [me.node, me.path, me.depth, me.top, me.runBtn, me.observeBtn, me.cancelBtn]};
            me.items = [me.note, Ext.apply(me.fileGrid, {region: 'center'}), {xtype: 'panel', region: 'south', height: 210, collapsed: true, collapsible: true, title: tr('Technical details'), items: [me.raw]}];
            Ext.Array.each([me.depth, me.top], function (field) { field.on('change', function () { me.invalidate(); me.updateAccessActions(); }); });
            me.fileGrid.on('itemkeydown', function (view, record, item, index, event) { if (event.getKey() === event.ENTER) { details('Details', tr('Node') + ': ' + me.node.getValue(), record.data); } });
            me.fileGrid.on('itemdblclick', function (view, record) { details('Details', tr('Node') + ': ' + me.node.getValue(), record.data); });
            me.listeners = {afterrender: function () { loadNodes(me.node, me.note); status(me.note, tr('Read-only filesystem analysis. Start a scan explicitly. Closing this view does not cancel a job.')); }, beforedestroy: function () { me.request += 1; S.detachPerformanceJob(me); }};
            Ext.panel.Panel.prototype.initComponent.call(me); installNodeAccess(me);
        },
        invalidate: function () {
            this.request += 1;
            this.fileGrid.store.removeAll(); this.fileGrid.setLoading(false); this.raw.setValue('');
            status(this.note, tr('Context changed. Previous results cleared.'));
        },
        updateAccessActions: function () {
            var me = this, busy = me.running, node = me.node.getValue();
            me.runBtn.setDisabled(busy || !freshAction(me, 'disk_scan') || !me.path.isValid() || !me.depth.isValid() || !me.top.isValid());
            me.observeBtn.setDisabled(busy || !freshAction(me, 'job_status'));
            if (me.accessBtn) { me.accessBtn.setDisabled(busy || me.permissionPending || !node); }
            status(me.permissionNote, S.performancePermissionText(me, 'disk_scan') + ' · ' + tr('Start, status and cancellation require Sys.Modify on the selected node'));
        },
        // Why the result does not cover everything below the path.
        missingText: function (data) {
            var skipped = data.skipped, texts = [];
            if (data.truncated) { texts.push(tr('the scan stopped at its limit of entries')); }
            if (!Number.isSafeInteger(skipped)) { texts.push(tr('this node does not report which entries it could not read')); }
            else if (skipped > 0) { texts.push(PVEToolkitI18n.format('{0} entries could not be read', [skipped])); }
            if (data.links_truncated) { texts.push(tr('some files with several names may be counted twice')); }
            return texts.join(', ');
        },
        renderResult: function (data, job) {
            var me = this, rows = [], missing = me.missingText(data); Ext.Array.each(['directories', 'files', 'findings'], function (kind) { Ext.Array.each(data[kind] || [], function (row) { rows.push(Ext.apply(Ext.apply({}, row), {category: kind, reason: row.message || row.reason || '', raw: row})); }); });
            me.fileGrid.store.loadData(rows); me.raw.setValue(JSON.stringify(data, null, 2));
            status(me.note, tr('Node') + ': ' + me.node.getValue() + ' · ' + data.path + ' · ' + (missing ? tr('Partial') + ': ' + missing : tr('Completed')) + ' · ' + metric((data.filesystem || {}).percent, S.formatPct) + ' · ' + job
                + ' · ' + tr('A file with several names counts once, in the folder where it is found first. Copies and snapshots may share space, so deleting a file can free less than shown.'), missing ? 'warning' : undefined);
        },
        runScan: function () {
            var me = this, node = me.node.getValue(); me.updateAccessActions(); if (me.running || me.runBtn.disabled || !node) { return; }
            me.invalidate(); var request = me.request; lockContext(me, true); status(me.note, tr('Submitting job') + ' · ' + node + ' / ' + me.path.getValue());
            let startSettled = false;
            S.api(node, 'performance-disk-usage', 'POST', {path: me.path.getValue(), depth: me.depth.getValue(), top: me.top.getValue()}, function (state) {
                if (startSettled || !S.alive(me) || request !== me.request || me.node.getValue() !== node) { return; }
                startSettled = true;
                if (!state || !validJobState(state, node, state.job, me.jobKind) || !validJob(state.job)) { failed(tr('Invalid start response; job outcome unknown')); return; }
                S.pollPerformanceJob(me, node, state.job, 640000, function (data) {
                    if (!S.alive(me) || request !== me.request || me.node.getValue() !== node) { return; }
                    lockContext(me, false); me.renderResult(data, state.job);
                }, failed);
            }, function (r) { if (!startSettled) { startSettled = true; failed(tr('Start response unavailable; job outcome unknown') + ' · ' + error(r)); } });
            function failed(message) { if (S.alive(me) && request === me.request && me.node.getValue() === node) { lockContext(me, false); status(me.note, message); } }
        }
    });
    // Separate passive observations from explicit load-producing measurements.
    S.performanceWorkspace = function (node) {
        const page = (xtype, title, id) => ({xtype: xtype, title: tr(title), itemId: id, nodename: node});
        const group = (title, id, note, items) => ({
            xtype: 'tabpanel', title: tr(title), itemId: id, border: false,
            activeTab: 0, deferredRender: true,
            dockedItems: [{xtype: 'component', dock: 'top', padding: 10,
                html: S.escape(tr(note))}], items: items,
        });
        return [group('Observations', 'observations',
            'Inspect visible node resources and network interfaces. No benchmark is started here.', [
                page('pveToolkitResources', 'Resource trends', 'resources'),
                page('pveToolkitNetwork', 'Network inventory', 'network'),
            ]), group('Measurements', 'measurements',
            'Measurements require explicit initiation and selected-node permissions. Tests can consume host or network resources.', [
                page('pveToolkitDiskUsage', 'Filesystem analysis', 'disk-usage'),
                page('pveToolkitPvePerf', 'Host benchmark', 'pveperf'),
                page('pveToolkitIperf3', 'TCP throughput (iperf3)', 'iperf3'),
                page('pveToolkitRdma', 'RDMA throughput and latency', 'rdma'),
            ])];
    };
    Ext.define('PVEToolkit.Performance', {
        extend: 'Ext.tab.Panel', alias: 'widget.pveToolkitPerformance',
        border: false, activeTab: 0, deferredRender: true,
        initComponent: function () {
            this.items = S.performanceWorkspace(this.nodename);
            Ext.tab.Panel.prototype.initComponent.call(this);
        },
    });
}());
