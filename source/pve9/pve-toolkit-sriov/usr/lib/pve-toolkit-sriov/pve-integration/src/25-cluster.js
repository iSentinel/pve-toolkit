/* Cluster-wide SR-IOV inventory with per-node drift visibility. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.SRIOV;

    // A value that a node did not report is unknown, not "No" and not 0.
    function known(value) { return Ext.String.htmlEncode(String(value === undefined || value === null || value === '' ? pvetkGettext('Unknown') : value)); }
    function yesNo(value) { return pvetkGettext(value === true ? 'Yes' : value === false ? 'No' : 'Unknown'); }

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
                var data = result.data || {};
                var drift = baseVersion && data.version !== baseVersion
                    ? PVEToolkitI18n.format('Version differs: {0} here, {1} on the selected node', [data.version, baseVersion]) : '';
                return { node: name, version: data.version, state: 'Available',
                    ready: data.ready, adapter_count: data.adapter_count,
                    configured_count: data.configured_count,
                    reboot_required: data.reboot_required, error: drift };
            }).catch(function (error) {
                return { node: name, state: 'Unavailable', error: S.failure(error).text };
            });
        }

        function reload() {
            var request = ++generation;
            function current() { return !grid.destroyed && request === generation; }
            store.removeAll(); grid.setLoading(true); note.loading();
            S.api.get(node, '/cluster').then(function (result) {
                // Without the version of this node the versions are not compared.
                return S.api.get(node, '/status').then(function (local) { return (local.data || {}).version; }, function () { return ''; })
                    .then(function (version) {
                        return Promise.all((result.data || []).map(function (row) { return loadNode(row.node, version); }));
                    });
            }).then(function (rows) {
                if (current()) { store.loadData(rows); note.loaded(); }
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
