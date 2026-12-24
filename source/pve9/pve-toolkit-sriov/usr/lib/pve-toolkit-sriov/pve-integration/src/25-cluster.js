/* Cluster-wide SR-IOV inventory with per-node drift visibility. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.SRIOV;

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
                { text: pvetkGettext('Version'), dataIndex: 'version', width: 100 },
                { text: pvetkGettext('State'), dataIndex: 'state', width: 100,
                    renderer: function (v) { return Ext.String.htmlEncode(PVEToolkitI18n.state(v)); } },
                { text: pvetkGettext('Ready'), dataIndex: 'ready', width: 80,
                    renderer: function (v) { return pvetkGettext(v ? 'Yes' : 'No'); } },
                { text: pvetkGettext('Adapters'), dataIndex: 'adapter_count', width: 90 },
                { text: pvetkGettext('Configured'), dataIndex: 'configured_count', width: 100 },
                { text: pvetkGettext('Reboot'), dataIndex: 'reboot_required', width: 125,
                    renderer: function (v) { return pvetkGettext(v ? 'Yes' : 'No'); } },
                { text: pvetkGettext('Error / drift'), dataIndex: 'error', flex: 1, minWidth: 220, cellWrap: true,
                    renderer: function (v) { return Ext.String.htmlEncode(String(v || '')); } }
            ],
            tbar: [{ text: pvetkGettext('Reload'), iconCls: 'fa fa-refresh', handler: reload }]
        });

        function loadNode(name, baseVersion) {
            S.api.get(name, '/status').then(function (result) {
                var data = result.data || {};
                var drift = baseVersion && data.version !== baseVersion
                    ? PVEToolkitI18n.format('Version differs: {0} here, {1} on the selected node', [data.version, baseVersion]) : '';
                store.add({ node: name, version: data.version || '', state: 'online',
                    ready: data.ready, adapter_count: data.adapter_count || 0,
                    configured_count: data.configured_count || 0,
                    reboot_required: data.reboot_required, error: drift });
            }).catch(function (error) {
                store.add({ node: name, state: 'offline', error: S.errorText(error) });
            });
        }

        function reload() {
            store.removeAll();
            S.api.get(node, '/cluster').then(function (result) {
                var rows = result.data || [];
                S.api.get(node, '/status').then(function (local) {
                    var version = (local.data || {}).version || '';
                    rows.forEach(function (row) { loadNode(row.node, version); });
                });
            }).catch(function (error) {
                S.warn('cluster reload failed: ' + S.errorText(error));
            });
        }
        grid.on('afterrender', reload);
        return grid;
    }

    S.views.cluster = {
        itemId: 'sriov-cluster', text: pvetkGettext('Cluster'), iconCls: 'fa fa-sitemap', factory: factory
    };
})();
