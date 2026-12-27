/* Physical Mellanox card inventory and read-only MFT diagnostics. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var S = window.SRIOV;

    function encode(value) {
        return Ext.String.htmlEncode(value === undefined || value === null ? '' : String(value));
    }

    function makeStore() {
        return Ext.create('Ext.data.Store', {
            fields: ['card_id', 'firmware_pci', 'pfs', 'identity', 'config', 'reset'],
            sorters: [{ property: 'card_id', direction: 'ASC' }]
        });
    }

    function pfsRenderer(value) {
        return (value || []).map(function (item) {
            return encode(item.pci + (item.iface ? ' / ' + item.iface : ''));
        }).join('<br>');
    }

    function identityField(name) {
        return function (value, meta, record) {
            var identity = record.get('identity') || {};
            return encode(identity[name] || '');
        };
    }

    function configRenderer(name) {
        return function (value, meta, record) {
            var config = record.get('config') || {};
            var attributes = config.attributes || {};
            return encode(attributes[name] || pvetkGettext('Unknown'));
        };
    }

    function resetRenderer(value, meta, record) {
        var reset = record.get('reset') || {};
        var levels = reset.levels || {};
        var keys = Object.keys(levels);
        if (!reset.available) { return '<span class="sriov-muted">' + pvetkGettext('Unavailable') + '</span>'; }
        if (!keys.length) { return pvetkGettext('Supported'); }
        return keys.map(function (key) { return encode(key); }).join(', ');
    }

    function diagnosticsHtml(data) {
        return '<pre style="white-space:pre-wrap;margin:0;padding:12px">'
            + encode(JSON.stringify(data || {}, null, 2)) + '</pre>';
    }

    function openDiagnostics(node, record) {
        var cardId = encodeURIComponent(record.get('card_id'));
        var win = Ext.create('Ext.window.Window', {
            title: pvetkGettext('Mellanox diagnostics') + ' — ' + record.get('card_id'),
            modal: true, width: 950, height: 680, layout: 'fit',
            items: [{ xtype: 'panel', scrollable: true, html: pvetkGettext('Loading diagnostics...') }],
            buttons: [{ text: pvetkGettext('Close'), handler: function () { win.close(); } }]
        });
        win.show();
        win.setLoading(true);
        S.api.get(node, '/cards/' + cardId + '/diagnostics').then(function (result) {
            if (!win.destroyed) { win.down('panel').update(diagnosticsHtml(result.data)); }
        }).catch(function (error) {
            if (!win.destroyed) {
                win.down('panel').update(S.failureHtml(error));
            }
        }).finally(function () {
            if (!win.destroyed) { win.setLoading(false); }
        });
    }

    function factory(node) {
        var store = makeStore();
        var grid = Ext.create('Ext.grid.Panel', {
            store: store, border: false,
            viewConfig: {emptyText: pvetkGettext('No records available.'), deferEmptyText: false},
            columns: [
                { text: pvetkGettext('Card'), dataIndex: 'card_id', width: 90 },
                { text: pvetkGettext('Firmware PCI'), dataIndex: 'firmware_pci', width: 125 },
                { text: pvetkGettext('PFs / interfaces'), dataIndex: 'pfs', width: 205, renderer: pfsRenderer },
                { text: pvetkGettext('FW version'), dataIndex: 'identity', width: 140,
                    renderer: identityField('firmware_version') },
                { text: 'PSID', dataIndex: 'identity', width: 150,
                    renderer: identityField('psid') },
                { text: pvetkGettext('Part number'), dataIndex: 'identity', width: 150,
                    renderer: identityField('part_number') },
                { text: pvetkGettext('Serial'), dataIndex: 'identity', width: 140,
                    renderer: identityField('serial_number') },
                { text: 'SRIOV_EN', dataIndex: 'config', width: 95,
                    renderer: configRenderer('SRIOV_EN') },
                { text: 'NUM_OF_VFS', dataIndex: 'config', width: 125,
                    renderer: configRenderer('NUM_OF_VFS') },
                { text: pvetkGettext('Reset levels'), dataIndex: 'reset', flex: 1, minWidth: 130,
                    renderer: resetRenderer }
            ],
            tbar: [
                { text: pvetkGettext('Reload'), iconCls: 'fa fa-refresh', handler: reload },
                { text: pvetkGettext('Diagnostics'), iconCls: 'fa fa-stethoscope', handler: function () {
                    var selected = grid.getSelectionModel().getSelection()[0];
                    if (selected) { openDiagnostics(node, selected); }
                } }
            ]
        });

        var generation = 0, note = S.readNote(grid);
        function reload() {
            var request = ++generation;
            function current() { return !grid.destroyed && request === generation; }
            store.removeAll(); grid.setLoading(true); note.loading();
            S.api.get(node, '/cards').then(function (result) {
                if (!current()) { return; }
                if (!result || !Array.isArray(result.data)) { throw new Error(pvetkGettext('Invalid server response')); }
                store.loadData(result.data); note.loaded();
            }).catch(function (error) {
                if (current()) { store.removeAll(); note.failed(error); }
            }).finally(function () {
                if (current()) { grid.setLoading(false); }
            });
        }

        grid.on('afterrender', reload);
        grid.on('itemdblclick', function (view, record) { openDiagnostics(node, record); });
        return grid;
    }

    S.views.cards = {
        itemId: 'sriov-cards', text: pvetkGettext('Mellanox cards'),
        iconCls: 'fa fa-microchip', factory: factory
    };
}());
