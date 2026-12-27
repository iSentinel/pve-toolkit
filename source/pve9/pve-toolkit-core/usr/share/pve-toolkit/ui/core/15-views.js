/* PVE Toolkit Core: helpers for views, the window with details and number formats. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    S.modules = S.modules || {};
    S.order = S.order || [];
    S.alive = function (c) { return c && !c.destroyed && !c.destroying && !c.isDestroyed; };
    // Add a module view to its card. When a view fails while it is built,
    // ExtJS leaves layouts suspended and every later view stays blank.
    // Restore the earlier suspend count, then show the error on the card.
    S.addModuleView = function (card, makeConfig, title) {
        var before = Ext.Component.layoutSuspendCount || 0, guard = 0;
        try { card.add(makeConfig()); } catch (e) {
            while ((Ext.Component.layoutSuspendCount || 0) > before && guard++ < 32) { Ext.resumeLayouts(true); }
            card.add({xtype:'component',padding:20,html:S.statusHtml('error',PVEToolkitI18n.format('Unable to open {0}: {1}',[title,e.message]))});
        }
    };
    S.escape = function (v) { return Ext.String.htmlEncode(String(v === undefined || v === null ? '' : v)); };

    // The offer of the source code for the overview and the Toolkit tabs of a VM.
    // It needs no request to the node, so it works without any PVE privilege.
    S.sourceButton = function () {
        return {text: pvetkGettext('Source code'), itemId: 'sourceCodeBtn', iconCls: 'fa fa-code', handler: S.openSource,
            tooltip: pvetkGettext('Free software, AGPL-3.0-or-later. Opens the source code in a new tab.')};
    };

    S.showOperationalReport = function (config) {
        var rows = config.rows || [], esc = S.escape;
        var store = Ext.create('Ext.data.Store', {
            fields: ['node', 'object', 'status', 'message'], data: rows,
            sorters: [{property: 'node', direction: 'ASC'}]
        });
        function cell(value, meta) {
            var text = String(value === undefined || value === null ? '' : value);
            // Encoded twice: the tooltip decodes the attribute once and shows the rest as HTML.
            meta.tdAttr = 'data-qtip="' + esc(esc(text)) + '"';
            return esc(text);
        }
        return Ext.create('Ext.window.Window', {
            title: config.title, modal: true, resizable: true, layout: 'anchor',
            width: Math.min(900, window.innerWidth - 40), height: Math.min(620, window.innerHeight - 80),
            scrollable: true, bodyPadding: 10,
            items: [{xtype: 'component', itemId: 'operationSummary', margin: '0 0 10 0',
                html: '<div role="status" aria-live="polite"><b>' + esc(config.scope || pvetkGettext('Unknown')) +
                    '</b><br>' + esc(config.summary || '') + '</div>'},
                {xtype: 'grid', itemId: 'operationResults', height: 280, anchor: '100%', store: store,
                    selModel: {mode: 'SINGLE'}, scrollable: true,
                    viewConfig: {deferEmptyText: false, emptyText: esc(pvetkGettext('No records available.'))},
                    columns: [{text: pvetkGettext('Node'), dataIndex: 'node', width: 110, renderer: cell},
                        {text: pvetkGettext('Object'), dataIndex: 'object', flex: 1, minWidth: 120, renderer: cell},
                        {text: pvetkGettext('Status'), dataIndex: 'status', width: 130, renderer: cell},
                        {text: pvetkGettext('Reason'), dataIndex: 'message', flex: 2, minWidth: 160, renderer: cell}]},
                {xtype: 'fieldset', itemId: 'operationTechnicalDetails', title: pvetkGettext('Technical details'),
                    collapsible: true, collapsed: true, anchor: '100%',
                    items: [{xtype: 'textareafield', readOnly: true, anchor: '100%', height: 180,
                        fieldLabel: pvetkGettext('Details'), labelAlign: 'top', value: JSON.stringify(config.details || {}, null, 2)}]}],
            buttons: [{text: pvetkGettext('Close'), handler: function (button) { button.up('window').close(); }}]
        }).show();
    };
    S.number = function (v) { v = Number(v); return isFinite(v) ? v : 0; };
    S.pct = function (used, total) { return total > 0 ? Math.max(0, Math.min(100, (used / total) * 100)) : 0; };
    S.formatPct = function (v) { return Math.round(S.number(v)) + '%'; };
    S.formatBytes = function (bytes) {
        var value = S.number(bytes), units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'], i = 0;
        while (value >= 1024 && i < units.length - 1) { value /= 1024; i += 1; }
        return (value >= 100 || i === 0 ? value.toFixed(0) : value.toFixed(1)) + ' ' + units[i];
    };
    S.formatBits = function (bps) {
        var value=S.number(bps),units=['bit/s','Kbit/s','Mbit/s','Gbit/s','Tbit/s'],i=0;
        while(value>=1000&&i<units.length-1){value/=1000;i+=1;}
        return (value>=100||i===0?value.toFixed(0):value.toFixed(2))+' '+units[i];
    };
}());
