/* PVE Toolkit Core: the page "Maintenance check" of a node. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    const S = window.PVEToolkit;
    const M = S.maintenance;

    const STATES = {ok: ['success', 'OK'], info: ['info', 'info'], warning: ['warning', 'warning'],
        critical: ['critical', 'critical'], unknown: ['muted', 'Unknown']};

    // What was found, in one text: the message, the numbers and the names.
    M.resultText = function (line) {
        const details = [M.nameList(line.items), line.reason && S.diagnostic(pvetkGettext(line.reason))].filter(Boolean);
        return pvetkGettext(line.message) + (line.value ? ' (' + line.value + ')' : '') + (details.length ? ': ' + details.join('; ') : '');
    };

    function toRow(line, index) {
        const [kind, state] = STATES[line.severity];
        return {id: index, check: pvetkGettext(line.check), kind, state: pvetkGettext(state), result: M.resultText(line),
            advice: pvetkGettext(line.advice), open: line.open, raw: line};
    }

    // The text above the table.
    M.summaryHtml = function (node, lines, stale) {
        const verdict = M.verdict(lines), kind = stale ? 'muted' : S.overviewKind(verdict.state);
        const time = stale ? S.staleText() : pvetkGettext('The page only reads. It moves no guest and restarts nothing.');
        return '<div role="status" aria-live="polite" class="pvetk-overview-summary pvetk-overview-summary-' + S.escape(kind) + '">' +
            '<div class="pvt-workspace-header"><strong>' + S.escape(pvetkGettext('Node') + ': ' + node) + '</strong></div>' +
            '<div class="pvt-workspace-state">' + S.escape(pvetkGettext(verdict.text)) + '</div>' +
            (verdict.missing ? '<div>' + S.escape(PVEToolkitI18n.format('Checks without a complete result: {0}', [verdict.missing])) + '</div>' : '') +
            '<div class="pvt-workspace-freshness">' + S.escape(time) + '</div></div>';
    };

    // Texts go to the next line instead of being cut off.
    function column(text, dataIndex, size) {
        return {text: pvetkGettext(text), dataIndex, minWidth: size.width || size.flex, cellWrap: true, ...size, renderer: (value, meta, record) => {
            meta.tdStyle = 'overflow-wrap:anywhere';
            return dataIndex === 'state' ? S.stateHtml(record.get('kind'), value) : S.escape(value);
        }};
    }

    Ext.define('PVEToolkit.MaintenanceCheck', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitMaintenanceCheck', border: false, layout: 'border',
        initComponent: function () {
            const me = this;
            me.lines = null; me.pending = false;
            me.summary = Ext.create('Ext.Component', {region: 'north', padding: 10, html: ''});
            me.grid = Ext.create('Ext.grid.Panel', {
                region: 'center', border: false, itemId: 'maintenanceChecks',
                store: Ext.create('Ext.data.Store', {fields: ['id', 'check', 'kind', 'state', 'result', 'advice', 'open', 'raw']}),
                viewConfig: {emptyText: S.escape(pvetkGettext('No observations available')), deferEmptyText: false},
                columns: [column('Area', 'check', {width: 130}), column('Status', 'state', {width: 145}),
                    column('Result', 'result', {flex: 200}), column('What to do', 'advice', {flex: 150}),
                    {xtype: 'actioncolumn', width: 40, align: 'center', menuDisabled: true, cellFocusable: false, items: [{
                        iconCls: 'fa fa-chevron-right', tooltip: pvetkGettext('Open the page for this check'),
                        isActionDisabled: (view, row, col, item, record) => !record.get('open'),
                        handler: (view, row, col, item, event, record) => S.openPage(record.get('open'))}]}],
                listeners: {selectionchange: () => me.updateButtons(), itemdblclick: (view, record) => me.showDetails(record)}
            });
            me.refreshButton = Ext.create('Ext.button.Button', {text: pvetkGettext('Check again'), iconCls: 'fa fa-refresh', handler: () => me.reload()});
            me.detailsButton = Ext.create('Ext.button.Button', {text: pvetkGettext('View details'), iconCls: 'fa fa-info-circle', disabled: true,
                handler: () => me.showDetails(me.selected())});
            me.openButton = Ext.create('Ext.button.Button', {text: pvetkGettext('Go to'), iconCls: 'fa fa-chevron-right', disabled: true,
                tooltip: pvetkGettext('Open the page for this check'), handler: () => S.openPage(me.selected().get('open'))});
            me.tbar = [me.refreshButton, me.detailsButton, me.openButton];
            me.items = [me.summary, me.grid];
            me.markStale = S.staleTimer(me, () => me.summary.update(M.summaryHtml(me.nodename, me.lines, true)));
            me.listeners = {afterrender: () => me.reload(), beforedestroy: () => me.markStale(false)};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        selected: function () { return this.grid.getSelectionModel().getSelection()[0]; },
        updateButtons: function () {
            const record = this.selected();
            this.detailsButton.setDisabled(!record);
            this.openButton.setDisabled(!record || !record.get('open'));
        },
        showDetails: function (record) {
            const me = this, line = record.get('raw');
            const names = line.items.length ? line.items : [record.get('check')];
            S.showOperationalReport({title: record.get('check'), scope: pvetkGettext('Node') + ': ' + me.nodename,
                summary: record.get('result'), details: line,
                rows: names.map(object => ({node: me.nodename, object, status: record.get('state'), message: pvetkGettext(line.message)}))});
        },
        // Show the lines, or remove the old ones and show a message.
        showLines: function (lines, messageHtml) {
            const me = this;
            me.lines = lines;
            me.grid.store.loadData((lines || []).map(toRow));
            me.summary.update(lines ? M.summaryHtml(me.nodename, lines, false) : messageHtml);
            me.markStale(Boolean(lines));
            me.updateButtons();
        },
        reload: function () {
            const me = this;
            if (me.pending) { return; }
            const alive = () => S.alive(me);
            function finish(lines, messageHtml) {
                if (!alive()) { return; }
                me.pending = false; me.refreshButton.setDisabled(false); me.grid.setLoading(false);
                me.showLines(lines, messageHtml);
            }
            me.pending = true; me.refreshButton.setDisabled(true);
            me.showLines(null, S.statusHtml('info', 'Checking the node'));
            me.grid.setLoading(true);
            S.loadMaintenance(me.nodename, alive).then(lines => finish(lines),
                failure => finish(null, S.statusHtml(failure.kind || 'error', failure.text || 'No answer')));
        }
    });
}());
