/* PVE Toolkit Core: the overview page. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    // The state of the cluster in one sentence.
    S.overviewHeadlines = {Healthy: 'No problems found', 'Action required': 'There are warnings', Degraded: 'There are critical problems',
        Partial: 'Some data is missing', Unavailable: 'No node gives data', Unknown: 'The state is not known'};

    function overviewTile(label, value, note, bar) {
        return '<div class="pvetk-overview-tile"><span>' + S.escape(pvetkGettext(label)) + '</span><strong>' + S.escape(value) + '</strong>' +
            (bar === undefined ? '' : '<div class="pvetk-overview-bar"><i style="width:' + bar.toFixed(1) + '%"></i></div>') +
            (note ? '<small>' + S.escape(note) + '</small>' : '') + '</div>';
    }
    // A value of a part of the cluster says how large this part is.
    function metricTile(label, metric, note) {
        var row = metric || {}, valid = typeof row.value === 'number' && row.value >= 0 && row.value <= 100;
        return overviewTile(label, valid ? S.formatPct(row.value) : pvetkGettext('Unknown'),
            valid && row.seen < row.total ? PVEToolkitI18n.format(note, [row.seen, row.total]) : '', valid ? row.value : undefined);
    }
    // The nodes without an answer. A long list ends with their number.
    function silentNodes(snapshot) {
        var names = snapshot.nodes.filter(function (node) {
            return node.status !== 'online' || !(snapshot.inventory[node.node] || {}).api;
        }).map(function (node) { return node.node; }).sort();
        if (!names.length) { return ''; }
        return PVEToolkitI18n.format('No data: {0}', [names.slice(0, 3).join(', ') + (names.length > 3 ? ' +' + (names.length - 3) : '')]);
    }

    // The head of the overview. Values are observations, not a permission to
    // change something. "counts" comes from S.problemCounts.
    S.workspaceSummary = function (snapshot, counts) {
        var words = [['Critical', counts.critical], ['Warnings', counts.warning], ['Notices', counts.info], ['Hidden', counts.hidden]];
        var found = words.filter(function (word) { return word[1] > 0; }).map(function (word) { return pvetkGettext(word[0]) + ': ' + word[1]; });
        return '<div class="pvetk-overview-state"><strong>' + S.escape(pvetkGettext(S.overviewHeadlines[snapshot.state] || 'The state is not known')) +
            '</strong><small>' + S.escape(found.join(' · ')) + '</small></div>' +
            overviewTile('Nodes observed', snapshot.observedNodes + ' / ' + snapshot.nodes.length, silentNodes(snapshot)) +
            metricTile('CPU', snapshot.known.cpu, 'Nodes: {0} / {1}') + metricTile('Memory', snapshot.known.ram, 'Nodes: {0} / {1}') +
            metricTile('Storage', snapshot.known.storage, 'Storages: {0} / {1}');
    };

    // The full version of the Core package, so that two builds of one version
    // can be told apart. An unfinished installation also shows its state.
    S.coreBuild = function (inventory) {
        var row = inventory || {}, build = row.core_observed || row.core || '';
        return build && !row.core ? build + ' (' + (row.core_status || 'unknown') + ')' : build;
    };

    // The overview reads its data again after this time. Data that could not
    // be renewed for longer than the second time is marked as stale.
    S.overviewRefreshMs = 30000;
    S.overviewStaleMs = 75000;

    Ext.define('PVEToolkit.Overview', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitOverview', border: false, layout: 'border',
        initComponent: function () {
            var me = this;
            me.generation = 0; me.pending = false; me.sampleAt = null; me.finishedAt = null;
            function text(value, meta) { var escaped = S.escape(value === null || value === undefined ? pvetkGettext('Unknown') : String(value)); meta.tdAttr = 'data-qtip="' + S.escape(escaped) + '"'; meta.tdStyle = 'overflow-wrap:anywhere'; return escaped; }
            // Long texts go to the next line, a single long word too: a cut
            // name could be another node or adapter.
            function column(label, field, flex) { return {text: pvetkGettext(label), dataIndex: field, flex: flex || 1, minWidth: field === 'node' ? 110 : 95, cellWrap: true, sortable: true, renderer: text}; }
            function stateColumn(label, field) { return {text: pvetkGettext(label), dataIndex: field, flex: 1, minWidth: 180, cellWrap: true, sortable: true, renderer: function (value, meta, record) {
                text(value, meta); return S.stateHtml(record.get('kind') || 'info', value === null || value === undefined ? pvetkGettext('Unknown') : String(value)); }}; }
            // In the list of problems only the two columns with texts grow. A
            // PVE window of 1280 px leaves 670 px for all columns; there each
            // of them has room for its longest usual word.
            function fixed(width, config) { return Object.assign(config, {flex: null, width: width, minWidth: 95}); }
            function growing(width, config) { return Object.assign(config, {flex: width, minWidth: width}); }
            // Rows have a fixed "id", so a refresh keeps the selected row.
            function grid(id, title, fields, columns, more) {
                return Object.assign({xtype: 'grid', itemId: id, title: pvetkGettext(title), border: false,
                    store: Ext.create('Ext.data.Store', {fields: fields, sorters: [{property: 'node', direction: 'ASC'}]}),
                    columns: columns, viewConfig: {emptyText: pvetkGettext('No observations available'), deferEmptyText: false, preserveScrollOnRefresh: true},
                    listeners: {itemdblclick: function (view, record) { me.showDetails(record); }, selectionchange: function () { me.updateDetails(); },
                        itemkeydown: function (view, record, item, index, event) { if (event.getKey() === event.ENTER) { me.showDetails(record); } }}}, more);
            }
            var problems = grid('overviewAlerts', 'Requires attention', ['id', 'rank', 'nodeRank', 'level', 'hidden', 'node', 'kind', 'severity', 'object', 'message', 'advice', 'open', 'raw'], [
                fixed(145, stateColumn('Severity', 'severity')), fixed(115, column('Object', 'object')),
                growing(136, column('Problem', 'message')), growing(124, column('What to do', 'advice')),
                // Focus on this cell would scroll the list under the mouse, and the
                // click would be lost. The button "Go to" works with the keyboard.
                {xtype: 'actioncolumn', width: 40, align: 'center', menuDisabled: true, cellFocusable: false, items: [{iconCls: 'fa fa-chevron-right', tooltip: pvetkGettext('Open the page for this problem'),
                    handler: function (view, row, col, item, event, record) { me.openRecord(record); }}]}], {
                features: [{ftype: 'grouping', enableGroupingMenu: false, groupHeaderTpl: '{name:htmlEncode} ({rows.length})'}],
                dockedItems: [S.problemTools(function () { me.filterProblems(); })]});
            problems.store.setGrouper({property: 'node', sorterFn: S.compareProblemNodes});
            problems.store.sort([{property: 'rank', direction: 'ASC'}]);
            me.summary = Ext.create('Ext.Component', {region: 'north', padding: 10, ariaRole: 'status', html: '<div role="status" aria-live="polite">' + S.escape(pvetkGettext('Loading')) + '</div>'});
            me.tabs = Ext.create('Ext.tab.Panel', {region: 'center', border: false, listeners: {tabchange: function () { me.updateDetails(); }}, items: [
                problems,
                grid('overviewNodes', 'Nodes', ['id', 'node', 'kind', 'state', 'reason', 'core', 'cpu', 'ram', 'raw'], [column('Node', 'node'), stateColumn('Status', 'state'), column('Core', 'core'), column('CPU', 'cpu'), column('Memory', 'ram'), column('Reason', 'reason', 2)]),
                grid('overviewModules', 'Capabilities', ['id', 'node', 'kind', 'module', 'state', 'version', 'reason', 'raw'], [column('Node', 'node'), column('Module', 'module', 1.5), stateColumn('Status', 'state'), column('Version', 'version'), column('Reason', 'reason', 2)]),
                grid('overviewStorage', 'Storage visibility', ['id', 'node', 'kind', 'storage', 'state', 'size', 'reason', 'raw'], [column('Node', 'node'), column('Storage', 'storage'), stateColumn('Status', 'state'), column('Size', 'size'), column('Reason', 'reason', 2)])
            ]});
            me.refreshButton = Ext.create('Ext.button.Button', {text: pvetkGettext('Refresh'), iconCls: 'fa fa-refresh', handler: function () { me.reload(); }});
            me.detailsButton = Ext.create('Ext.button.Button', {text: pvetkGettext('View details'), iconCls: 'fa fa-info-circle', disabled: true,
                handler: function () { me.showDetails(me.selectedRecord()); }});
            me.openButton = Ext.create('Ext.button.Button', {text: pvetkGettext('Go to'), iconCls: 'fa fa-chevron-right', disabled: true,
                tooltip: pvetkGettext('Open the page for this problem'), handler: function () { me.openRecord(me.selectedRecord()); }});
            me.hideButton = Ext.create('Ext.button.Button', {text: pvetkGettext('Hide'), iconCls: 'fa fa-eye-slash', disabled: true,
                tooltip: pvetkGettext('Hide a known warning for some days. A critical problem cannot be hidden.'), handler: function () { me.toggleHidden(me.selectedRecord()); }});
            me.updatedText = Ext.create('Ext.toolbar.TextItem', {text: S.escape(pvetkGettext('Updates automatically'))});
            me.tbar = {enableOverflow: true, items: [me.refreshButton, me.detailsButton, me.openButton, me.hideButton, '->', me.updatedText, S.sourceButton()]};
            me.items = [me.summary, me.tabs];
            me.listeners = {afterrender: function () { me.reload(); me.freshnessTask = Ext.TaskManager.start({run: function () { me.tick(); }, interval: 1000}); },
                beforedestroy: function () { me.generation += 1; if (me.freshnessTask) { Ext.TaskManager.stop(me.freshnessTask); } }};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        scopeText: function () { return !this.clusterScope && this.nodename ? pvetkGettext('Node') + ': ' + this.nodename : pvetkGettext('Datacenter'); },
        scopeLine: function () {
            var me = this, origin = me.clusterScope && me.nodename ? pvetkGettext('Opened from node') + ': ' + me.nodename : '';
            return ['PVE Toolkit ' + S.version, me.scopeText(), origin].filter(Boolean).join(' · ');
        },
        selectedRecord: function () { return this.tabs.getActiveTab().getSelectionModel().getSelection()[0]; },
        updateDetails: function () {
            var me = this; if (!me.openButton || !me.tabs.getActiveTab()) { return; }
            var record = me.selectedRecord();
            me.detailsButton.setDisabled(!record);
            me.openButton.setDisabled(!record || !record.get('open'));
            me.hideButton.setDisabled(!record || !['warning', 'info'].includes(record.get('level')));
            me.hideButton.setText(pvetkGettext(record && record.get('hidden') ? 'Show again' : 'Hide'));
        },
        toggleHidden: function (record) {
            var me = this;
            if (!record.get('hidden')) { S.askHideProblem(record, function () { if (S.alive(me)) { me.showProblems(); } }); return; }
            S.unhideProblem(record.get('id')); me.showProblems();
        },
        openRecord: function (record) {
            var me = this, target = record && record.get('open');
            if (!target) { return; }
            if (target.overview) { me.tabs.setActiveTab(me.down('#' + target.overview)); } else { S.openPage(target); }
        },
        showDetails: function (record) {
            var me = this; if (!record) { return; }
            var raw = record.get('raw') || {}, reason = record.get('reason') || record.get('message') || '';
            S.showOperationalReport({title: pvetkGettext('Details'), scope: me.scopeText() + ' / ' + (record.get('node') || pvetkGettext('Unknown')),
                summary: S.isFresh(me.sampleAt, S.overviewStaleMs) ? record.get('state') || record.get('severity') : pvetkGettext('Stale'),
                rows: [{node: record.get('node') || '', object: record.get('module') || record.get('storage') || record.get('object') || record.get('node'), status: record.get('state') || record.get('severity'), message: reason}], details: raw});
        },
        // Runs every second. A page that nobody sees asks nothing; it reads
        // the data again as soon as it is shown.
        tick: function () {
            var me = this; if (!S.alive(me)) { return; }
            me.updateFreshness();
            if (!me.pending && me.finishedAt !== null && performance.now() - me.finishedAt >= S.overviewRefreshMs && !document.hidden && me.isVisible(true)) { me.reload(true); }
        },
        // Write the summary only when it changed, so that a screen reader does
        // not read the same text again after every refresh.
        updateFreshness: function () {
            var me = this; if (me.sampleAt === null) { return; }
            var stale = !S.isFresh(me.sampleAt, S.overviewStaleMs);
            var html = '<div role="status" aria-live="polite" class="pvetk-overview-head pvetk-overview-head-' + S.escape(stale ? 'muted' : me.summaryKind || 'info') + '">' + me.summaryHtml + '<div class="pvetk-overview-note">' +
                S.escape(me.scopeLine() + ' · ' + (stale ? S.staleText() : pvetkGettext(me.freshText))) + '</div></div>';
            if (html !== me.shownHtml) { me.shownHtml = html; me.summary.update(html); }
        },
        // An empty list of problems must not look healthy without the data.
        setProblemText: function (message) {
            this.down('#overviewAlerts').getView().emptyText = '<div class="x-grid-empty">' + S.escape(pvetkGettext(message)) + '</div>';
        },
        renderPage: function (snapshot) {
            var me = this; if (me.nodename && !me.clusterScope) { snapshot = S.scopeSnapshot(snapshot, me.nodename); }
            var rows = [], modules = [], visibility = [];
            function metric(value) { return value === null ? pvetkGettext('Unknown') : S.formatPct(value); }
            Ext.Array.each(snapshot.nodes, function (node) {
                var inv = snapshot.inventory[node.node], online = node.status === 'online', cpu = S.rrdNumber(node.cpu), used = S.rrdNumber(node.mem), size = S.rrdNumber(node.maxmem), state = !online ? node.status === 'offline' ? 'Unavailable' : 'Unknown' : !inv || !inv.api ? 'Unavailable' : !inv.core ? 'Unknown' : 'Healthy';
                Ext.Array.each(S.order, function (id) {
                    var obs = online ? S.moduleObservation(inv, id) : {state: 'Unavailable', reason: pvetkGettext(node.status === 'offline' ? 'Node is offline' : 'Node status is unknown')}, mod = inv && inv.modules[id];
                    if (state === 'Healthy' && obs.state !== 'Healthy' && obs.state !== 'Absent') { state = obs.state; }
                    modules.push({id: node.node + '|' + id, node: node.node, kind: S.overviewKind(obs.state), module: S.modules[id].title, state: pvetkGettext(obs.state), version: mod && (mod.version || mod.observed_version) || pvetkGettext('Unknown'), reason: obs.reason, raw: mod || inv || node});
                });
                rows.push({id: node.node, node: node.node, kind: S.overviewKind(state), state: pvetkGettext(state), reason: node.status === 'offline' ? pvetkGettext('Node is offline') : inv && inv.error || (inv && inv.api && !inv.core ? pvetkGettext('Core package configuration has not been verified') : state === 'Healthy' ? pvetkGettext('Configured package and runtime are ready') : pvetkGettext('Inspect module and node observations')),
                    core: S.coreBuild(inv) || pvetkGettext('Unknown'), cpu: metric(online && cpu !== null && S.rrdNumber(node.maxcpu) > 0 ? cpu * 100 : null),
                    ram: metric(online && used !== null && size > 0 ? S.pct(used, size) : null), raw: {resource: node, inventory: inv}});
            });
            Ext.Array.each(snapshot.storageObservations, function (row) {
                var inv = snapshot.inventory[row.node], available = row.status === 'available' && inv && inv.api;
                visibility.push({id: row.id, node: row.node, kind: available ? 'success' : row.status === 'unavailable' ? 'critical' : 'muted', storage: row.storage || row.id, state: pvetkGettext(available ? 'Available' : row.status === 'unavailable' ? 'Unavailable' : 'Unknown'),
                    size: S.rrdNumber(row.maxdisk) > 0 ? S.formatBytes(row.maxdisk) : S.isConnectionStorage(row) ? '—' : pvetkGettext('Unknown'), reason: pvetkGettext(available ? 'Reported availability; not an I/O test' : 'Storage or node observation is unavailable'), raw: row});
            });
            me.down('#overviewNodes').store.loadData(rows); me.down('#overviewModules').store.loadData(modules);
            me.down('#overviewStorage').store.loadData(visibility);
            me.summaryKind = S.overviewKind(snapshot.state);
            me.freshText = snapshot.complete ? 'Fresh snapshot of readiness, resources and module states.' : 'Fresh snapshot, but some data is missing.';
            me.snapshot = snapshot; me.sampleAt = performance.now();
            me.updatedText.setText(S.escape(PVEToolkitI18n.format('Updated at {0}', [Ext.Date.format(new Date(), 'H:i:s')])));
            me.showProblems();
        },
        // Fill the list of problems, its buttons and the head of the page.
        showProblems: function () {
            var me = this; if (!me.snapshot) { return; }
            var rows = S.problemRows(me.snapshot.alerts), counts = me.problemCounts = S.problemCounts(rows);
            Ext.Array.each(me.down('#problemShow').items.items, function (button) {
                button.setText(S.escape(pvetkGettext(button.baseText)) + ': ' + counts[button.value]);
            });
            me.filterProblems(); me.down('#overviewAlerts').store.loadData(rows); me.dropLostSelection();
            me.summaryHtml = S.workspaceSummary(me.snapshot, counts); me.updateFreshness(); me.updateDetails();
        },
        filterProblems: function () {
            var me = this; if (!me.snapshot) { return; }
            var show = me.down('#problemShow').getValue(), search = me.down('#problemSearch').getValue();
            me.setProblemText(S.problemEmptyText(me.problemCounts, show, search, me.snapshot.complete));
            me.down('#overviewAlerts').store.addFilter({id: 'shown', filterFn: function (record) { return S.problemMatches(record.data, show, search); }});
            me.dropLostSelection();
        },
        // ExtJS keeps a filtered line selected. The buttons must not work on a
        // line that nobody sees.
        dropLostSelection: function () {
            var grid = this.down('#overviewAlerts'), model = grid.getSelectionModel();
            model.deselect(model.getSelection().filter(function (record) { return grid.store.indexOfId(record.id) === -1; }));
        },
        // Remove all values: they must not look current while the page loads or
        // when the cluster gives no answer.
        clearPage: function (message) {
            var me = this; me.sampleAt = null; me.shownHtml = null; me.snapshot = null;
            me.setProblemText('No observations available');
            Ext.Array.each(me.tabs.items.items, function (grid) { grid.store.removeAll(); });
            me.summary.update(S.escape(me.scopeText() + ' · ' + message)); me.updateDetails();
        },
        // "keep" is the automatic refresh: the page stays as it is until the
        // new data has arrived.
        reload: function (keep) {
            var me = this; if (me.pending) { return; }
            var generation = ++me.generation; me.pending = true; me.refreshButton.setDisabled(true);
            if (!keep) { me.clearPage(pvetkGettext('Loading')); me.tabs.setLoading(true); S.invalidateModuleInventory(); }
            function finish() { if (!S.alive(me) || generation !== me.generation) { return false; } me.pending = false; me.finishedAt = performance.now(); me.refreshButton.setDisabled(false); me.tabs.setLoading(false); return true; }
            S.loadSnapshot(function (snapshot) { if (finish()) { me.renderPage(snapshot); } }, function (error) {
                if (finish()) { me.clearPage(pvetkGettext('Unavailable') + ': ' + S.failure(error, pvetkGettext('Cluster resources unavailable')).text); }
            }, function (inventories, done) {
                S.loadProblems(inventories, me.clusterScope ? null : me.nodename, done);
            });
        }
    });
}());
