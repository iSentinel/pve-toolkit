/* PVE Toolkit Core: the page "Disk health" of a node. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    const S = window.PVEToolkit;
    const D = S.diskHealth;

    // The periods of the charts, in days.
    const PERIODS = [[30, '30 days'], [365, '1 year']];

    // The text above the table.
    D.summaryHtml = function (node, rows, stale) {
        const verdict = D.verdict(rows, rows.incomplete), kind = stale ? 'muted' : D.STATES[verdict.state][0];
        const note = stale ? S.staleText()
            : pvetkGettext('The page only reads what smartd of Proxmox VE records every 30 minutes. It starts no test.');
        return '<div role="status" aria-live="polite" class="pvetk-overview-summary pvetk-overview-summary-' + S.escape(kind) + '">' +
            '<div class="pvt-workspace-header"><strong>' + S.escape(pvetkGettext('Node') + ': ' + node) + '</strong></div>' +
            '<div class="pvt-workspace-state">' + S.escape(pvetkGettext(verdict.text)) + '</div>' +
            '<div class="pvt-workspace-freshness">' + S.escape(note) + '</div></div>';
    };

    // Texts go to the next line instead of being cut off.
    function column(text, dataIndex, size) {
        return {text: pvetkGettext(text), dataIndex, minWidth: size.width || size.flex, cellWrap: true, ...size, renderer: (value, meta, record) => {
            meta.tdStyle = 'overflow-wrap:anywhere';
            if (dataIndex === 'severity') { return S.stateHtml(...D.STATES[value]); }
            if (dataIndex === 'device') { value = [value, record.get('model')].filter(Boolean).join(' · '); }
            return S.escape(dataIndex === 'result' ? [value, record.get('advice')].filter(Boolean).join('. ') : value);
        }};
    }

    // The window with the charts of one disk.
    D.showHistory = function (node, row) {
        const body = Ext.create('Ext.Component', {padding: 10, html: ''});
        const win = Ext.create('Ext.window.Window', {
            title: pvetkGettext('Disk health') + ': ' + row.device + ' · ' + row.model, modal: true, layout: 'fit', scrollable: true,
            width: Math.min(920, window.innerWidth - 40), height: Math.min(640, window.innerHeight - 80), items: [body],
            tbar: PERIODS.map(([days, text]) => ({text: pvetkGettext(text), handler: () => load(days)})),
            buttons: [{text: pvetkGettext('Close'), handler: () => win.close()}]});
        function load(days) {
            body.update(S.statusHtml('info', 'Loading'));
            S.api(node, 'disk-health-history', 'GET', {disk: row.id, days}, answer => {
                if (S.alive(win)) { body.update(D.historyHtml(answer)); }
            }, response => {
                const failure = S.failure(response, 'No answer');
                if (S.alive(win)) { body.update(S.statusHtml(failure.kind, failure.text)); }
            });
        }
        win.show();
        load(PERIODS[0][0]);
    };

    Ext.define('PVEToolkit.DiskHealth', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitDiskHealth', border: false, layout: 'border',
        initComponent: function () {
            const me = this;
            me.rows = null; me.pending = false;
            me.summary = Ext.create('Ext.Component', {region: 'north', padding: 10, html: ''});
            me.grid = Ext.create('Ext.grid.Panel', {
                region: 'center', border: false, itemId: 'diskHealth',
                store: Ext.create('Ext.data.Store', {fields: ['id', 'severity', 'history', 'raw', 'device', 'model', 'result', 'advice',
                    'temperature', 'wear', 'errors', 'last']}),
                viewConfig: {emptyText: S.escape(pvetkGettext('No observations available')), deferEmptyText: false},
                // The widths fit a window of 1280 pixels without a scroll bar.
                columns: [column('Disk', 'device', {flex: 130}), column('Status', 'severity', {width: 130}),
                    column('Result', 'result', {flex: 170}), column('Temperature', 'temperature', {width: 115}),
                    column('Wear', 'wear', {width: 70}), column('Errors', 'errors', {flex: 105})],
                listeners: {selectionchange: () => me.updateButtons(), itemdblclick: (view, record) => me.showHistory(record)}
            });
            me.refreshButton = Ext.create('Ext.button.Button', {text: pvetkGettext('Refresh'), iconCls: 'fa fa-refresh', handler: () => me.reload()});
            me.historyButton = Ext.create('Ext.button.Button', {text: pvetkGettext('History'), iconCls: 'fa fa-line-chart', disabled: true,
                handler: () => me.showHistory(me.selected())});
            me.tbar = [me.refreshButton, me.historyButton];
            me.items = [me.summary, me.grid];
            me.markStale = S.staleTimer(me, () => me.summary.update(D.summaryHtml(me.nodename, me.rows, true)));
            me.listeners = {afterrender: () => me.reload(), beforedestroy: () => me.markStale(false)};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        selected: function () { return this.grid.getSelectionModel().getSelection()[0]; },
        updateButtons: function () {
            const record = this.selected();
            this.historyButton.setDisabled(!record || !record.get('history'));
        },
        showHistory: function (record) {
            if (record.get('history')) { D.showHistory(this.nodename, record.getData()); }
        },
        // Show the lines, or remove the old ones and show a message.
        showRows: function (rows, messageHtml) {
            const me = this;
            me.rows = rows;
            me.grid.store.loadData(rows || []);
            me.summary.update(rows ? D.summaryHtml(me.nodename, rows, false) : messageHtml);
            me.markStale(Boolean(rows));
            me.updateButtons();
        },
        reload: function () {
            const me = this;
            if (me.pending) { return; }
            function finish(rows, messageHtml) {
                if (!S.alive(me)) { return; }
                me.pending = false; me.refreshButton.setDisabled(false); me.grid.setLoading(false);
                me.showRows(rows, messageHtml);
            }
            me.pending = true; me.refreshButton.setDisabled(true);
            me.showRows(null, S.statusHtml('info', 'Loading'));
            me.grid.setLoading(true);
            S.api(me.nodename, 'disk-health', 'GET', {}, answer => finish(D.rows(answer)), response => {
                const failure = S.failure(response, 'No answer');
                finish(null, S.statusHtml(failure.kind, failure.text));
            });
        }
    });
}());
