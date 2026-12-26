/* Audit-friendly job status view. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var S = window.SRIOV;

    function factory(node) {
        var generation = 0;
        function encode(value) { return Ext.String.htmlEncode(String(value === undefined || value === null || value === '' ? pvetkGettext('Unknown') : value)); }
        function time(value) { return encode(S.localTime(value)); }
        var store = Ext.create('Ext.data.Store', {
            fields: ['id', 'kind', 'actor', 'state', 'created_at', 'updated_at']
        });
        var grid = Ext.create('Ext.grid.Panel', {
            border: false,
            title: pvetkGettext('My reported change jobs') + ' — ' + encode(node),
            viewConfig: {emptyText: pvetkGettext('No jobs reported by this query'), deferEmptyText: false},
            store: store,
            columns: [
                { text: pvetkGettext('State'), dataIndex: 'state', width: 110,
                    renderer: function (value) { return encode(PVEToolkitI18n.state(value)); } },
                { text: pvetkGettext('Operation'), dataIndex: 'kind', width: 180, cellWrap: true,
                    renderer: function (value) { return encode(S.operationName(value)); } },
                { text: pvetkGettext('User'), dataIndex: 'actor', width: 110, renderer: encode },
                { text: pvetkGettext('Created'), dataIndex: 'created_at', width: 160, renderer: time },
                { text: pvetkGettext('Updated'), dataIndex: 'updated_at', flex: 1, renderer: time }
            ],
            tbar: [{ text: pvetkGettext('Reload'), iconCls: 'fa fa-refresh', handler: reload }]
        });
        var note = S.readNote(grid);
        function reload() {
            var request = ++generation;
            store.removeAll(); grid.setLoading(true); note.loading();
            S.api.get(node, '/jobs').then(function (result) {
                if (grid.destroyed || request !== generation) { return; }
                if (!result || !Array.isArray(result.data) || result.data.length > 4096 || result.data.some(row => !row || typeof row !== 'object' || Array.isArray(row))) { throw Error(pvetkGettext('Invalid server response')); }
                store.loadData(result.data); note.loaded();
            }).catch(function (error) {
                if (!grid.destroyed && request === generation) { note.failed(error); }
            }).finally(function () {
                if (!grid.destroyed && request === generation) { grid.setLoading(false); }
            });
        }
        grid.on('afterrender', reload);
        return grid;
    }

    S.views.jobs = {
        itemId: 'sriov-jobs',
        text: pvetkGettext('Change jobs'),
        iconCls: 'fa fa-tasks',
        factory: factory
    };
})();
