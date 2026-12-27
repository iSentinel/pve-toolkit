/* Read-only SR-IOV health checks with targeted safe repair. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.SRIOV;

    function stateCell(meta, record) {
        var level = record.get('level');
        var cls = level === 'warning' ? 'sriov-cell-warning'
            : level === 'error' ? 'sriov-cell-error' : '';
        if (cls) {
            meta.tdCls = ((meta.tdCls || '') + ' ' + cls).trim();
        }
    }

    function stateRenderer(value, meta, record) {
        stateCell(meta, record);
        if (record.get('level') === 'warning') {
            return '<span class="fa fa-exclamation-triangle"></span> ' + pvetkGettext('Warning');
        }
        if (record.get('level') === 'error') {
            return '<span class="fa fa-times-circle"></span> ' + pvetkGettext('Needs attention');
        }
        return value ? 'OK' : pvetkGettext('Needs attention');
    }

    function textRenderer(value, meta, record) {
        stateCell(meta, record);
        // Details can hold several messages, joined by the server with "; ".
        return Ext.String.htmlEncode(PVEToolkitI18n.diagnosticList(String(value || '').split('; ')));
    }

    function factory(node) {
        var store = Ext.create('Ext.data.Store', {
            fields: ['id', 'name', 'ok', 'detail', 'level']
        });
        var statusText = Ext.create('Ext.toolbar.TextItem', {
            text: '<span class="sriov-muted">' + pvetkGettext('Not refreshed yet') + '</span>'
        });
        var repairButton = Ext.create('Ext.button.Button', {
            text: pvetkGettext('Apply safe fixes'), iconCls: 'fa fa-wrench',
            disabled: true, handler: repair
        });
        var reloadButton = Ext.create('Ext.button.Button', {
            text: pvetkGettext('Reload'), iconCls: 'fa fa-refresh', handler: reload
        });
        var grid = Ext.create('Ext.grid.Panel', {
            border: false, store: store,
            columns: [
                { text: pvetkGettext('State'), dataIndex: 'ok', width: 160, renderer: stateRenderer },
                { text: pvetkGettext('Check name'), dataIndex: 'name', width: 285, renderer: textRenderer },
                { text: pvetkGettext('Details'), dataIndex: 'detail', flex: 1, cellWrap: true, renderer: textRenderer }
            ],
            tbar: [reloadButton, repairButton, '-', statusText]
        });

        function setBusy(busy) {
            reloadButton.setDisabled(busy);
            repairButton.setDisabled(true);
            statusText.setText(busy
                ? '<span class="fa fa-spinner fa-spin"></span> ' + pvetkGettext('Refreshing health checks...')
                : '');
            S.setLoadingSafe(grid, busy ? pvetkGettext('Refreshing health checks...') : false);
        }

        function setUpdated(data) {
            var now = Ext.Date.format(new Date(), 'H:i:s');
            statusText.setText('<span class="sriov-muted">' + pvetkGettext('Updated') + ' ' + now + '</span>');
            repairButton.setDisabled(!data.safe_fix_available);
            repairButton.setTooltip(
                PVEToolkitI18n.diagnosticList(String(data.safe_fix_summary || '').split('; ')) || pvetkGettext('No safe fixes required.')
            );
        }

        var generation = 0, note = S.readNote(grid);
        function reload() {
            if (grid.destroyed) { return; }
            var request = ++generation;
            function current() { return !grid.destroyed && request === generation; }
            store.removeAll(); setBusy(true); note.loading();
            S.api.get(node, '/health-check').then(function (result) {
                if (!current() || store.destroyed) { return; }
                var data = result && result.data;
                if (!data || !Array.isArray(data.checks)) { throw new Error(pvetkGettext('Invalid server response')); }
                store.loadData(data.checks);
                setUpdated(data); note.loaded();
            }).catch(function (error) {
                if (current()) {
                    statusText.setText(
                        '<span class="sriov-text-error">' + pvetkGettext('Refresh failed') + '</span>'
                    );
                    store.removeAll(); note.failed(error);
                }
            }).finally(function () {
                if (current()) {
                    S.setLoadingSafe(grid, false);
                    reloadButton.setDisabled(false);
                }
            });
        }

        function repair() {
            S.msgConfirm(pvetkGettext('Apply safe fixes?'),
                pvetkGettext('Repair packages, boot parameters and modules. Restore persisted VFs separately from Adapters. A reboot may be required.'),
                function (choice) {
                    if (choice !== 'yes') { return; }
                    S.api.post(node, '/preflight/apply', {
                        packages: true, iommu: true, modules: true,
                        boot_cleanup: true, runtime_restore: false
                    }).then(function (result) {
                        S.pollJob(node, result.data.id, reload, function (e) {
                            S.warn(S.errorText(e));
                        });
                    }).catch(function (error) {
                        if (!grid.destroyed) { S.warn(S.errorText(error)); }
                    });
                });
        }
        grid.on('afterrender', reload);
        return grid;
    }

    S.views.health = {
        itemId: 'sriov-health', text: pvetkGettext('Health Check'), iconCls: 'fa fa-heartbeat', factory: factory
    };
})();
