/* Cluster-wide SR-IOV inventory with per-node drift visibility. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.SRIOV;

    // A value that a node did not report is unknown, not "No" and not 0.
    function known(value) { return Ext.String.htmlEncode(String(value === undefined || value === null || value === '' ? pvetkGettext('Unknown') : value)); }
    function yesNo(value) { return pvetkGettext(value === true ? 'Yes' : value === false ? 'No' : 'Unknown'); }

    function isCount(value) { return Number.isSafeInteger(value) && value >= 0; }
    function isFlag(value) { return typeof value === 'boolean'; }
    function isText(value) { return typeof value === 'string' && value !== ''; }
    // The values that a complete answer of a node has, with their check.
    var REPORTED = [['version', 'Version', isText], ['ready', 'Ready', isFlag], ['adapter_count', 'Adapters', isCount],
        ['configured_count', 'Configured', isCount], ['reboot_required', 'Reboot', isFlag]];

    // Returns the status of the node, or stops when the answer is not one.
    function statusOf(name, result) {
        var data = result && result.data;
        if (!data || typeof data !== 'object' || Array.isArray(data) || data.node !== name) {
            throw new Error(pvetkGettext('Invalid server response'));
        }
        return data;
    }

    // One table row. A value of the wrong kind counts as not reported.
    function statusRow(name, data, baseVersion) {
        var row = {node: name}, missing = [], notes = [];
        REPORTED.forEach(function (item) {
            if (item[2](data[item[0]])) { row[item[0]] = data[item[0]]; } else { missing.push(pvetkGettext(item[1])); }
        });
        if (missing.length) { notes.push(PVEToolkitI18n.format('Not reported: {0}', [missing.join(', ')])); }
        if (baseVersion && row.version && row.version !== baseVersion) {
            notes.push(PVEToolkitI18n.format('Version differs: {0} here, {1} on the selected node', [row.version, baseVersion]));
        }
        row.state = missing.length ? 'Partial' : 'Available';
        row.error = notes.join('; ');
        return row;
    }

    // The nodes of the cluster, each once, or an error for another answer.
    function clusterNodes(result) {
        var rows = result && result.data;
        var names = Array.isArray(rows) ? rows.map(function (row) { return row && row.node; }) : [];
        if (!names.length || !names.every(isText) || new Set(names).size !== names.length) {
            throw new Error(pvetkGettext('Invalid server response'));
        }
        return names;
    }

    function factory(node) {
        var store = Ext.create('Ext.data.Store', {
            fields: ['node', 'version', 'ready', 'adapter_count',
                'configured_count', 'reboot_required', 'state', 'error']
        });
        var grid = Ext.create('Ext.grid.Panel', {
            border: false,
            store: store,
            columns: [
                { text: pvetkGettext('Node'), dataIndex: 'node', width: 180 },
                { text: pvetkGettext('Version'), dataIndex: 'version', width: 100, renderer: known },
                { text: pvetkGettext('State'), dataIndex: 'state', width: 100,
                    renderer: function (v) { return Ext.String.htmlEncode(PVEToolkitI18n.state(v)); } },
                { text: pvetkGettext('Ready'), dataIndex: 'ready', width: 80, renderer: yesNo },
                { text: pvetkGettext('Adapters'), dataIndex: 'adapter_count', width: 90, renderer: known },
                { text: pvetkGettext('Configured'), dataIndex: 'configured_count', width: 100, renderer: known },
                { text: pvetkGettext('Reboot'), dataIndex: 'reboot_required', width: 125, renderer: yesNo },
                { text: pvetkGettext('Error / drift'), dataIndex: 'error', flex: 1, minWidth: 220, cellWrap: true,
                    renderer: function (v) { return Ext.String.htmlEncode(String(v || '')); } }
            ],
            tbar: [{ text: pvetkGettext('Reload'), iconCls: 'fa fa-refresh', handler: reload }]
        });

        var generation = 0, note = S.readNote(grid);

        // One row for each node, also for a node that gave no data.
        function loadNode(name, baseVersion) {
            return S.api.get(name, '/status').then(function (result) {
                return statusRow(name, statusOf(name, result), baseVersion);
            }).catch(function (error) {
                return { node: name, state: 'Unavailable', error: S.failure(error).text };
            });
        }

        function reload() {
            var request = ++generation;
            function current() { return !grid.destroyed && request === generation; }
            store.removeAll(); grid.setLoading(true); note.loading();
            S.api.get(node, '/cluster').then(function (result) {
                var names = clusterNodes(result);
                // Without the version of this node the versions are not compared.
                return S.api.get(node, '/status').then(function (local) { return statusRow(node, statusOf(node, local)).version; }).catch(function () { return ''; })
                    .then(function (version) {
                        return Promise.all(names.map(function (name) { return loadNode(name, version); }));
                    });
            }).then(function (rows) {
                if (!current()) { return; }
                var incomplete = rows.filter(function (row) { return row.state !== 'Available'; }).length;
                store.loadData(rows);
                note.loaded(incomplete && PVEToolkitI18n.format('Partial / unknown: {0} node(s) have unavailable status or incomplete evidence.', [incomplete]));
            }).catch(function (error) {
                if (current()) { note.failed(error); }
            }).finally(function () {
                if (current()) { grid.setLoading(false); }
            });
        }
        grid.on('afterrender', reload);
        return grid;
    }

    S.views.cluster = {
        itemId: 'sriov-cluster', text: pvetkGettext('Cluster'), iconCls: 'fa fa-sitemap', factory: factory
    };
})();
