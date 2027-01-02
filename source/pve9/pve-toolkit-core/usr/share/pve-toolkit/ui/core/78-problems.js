/* PVE Toolkit Core: the list "Requires attention": groups, filters and hidden lines.
 *
 * A user may hide a warning or a notice for some days and has to say why.
 * This is a setting of the PVE web interface, like the width of a column: it
 * stays in this browser, belongs to this user and changes nothing on a node.
 */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    var DAY_MS = 86400000;
    S.hideDays = [1, 7, 30];

    function hiddenKey() { return 'pvetk-hidden-problems-' + Proxmox.UserName; }

    // The hidden lines that are still valid: {id of the line: {reason, until}}.
    // A damaged setting hides nothing.
    S.hiddenProblems = function () {
        var saved, valid = {};
        try { saved = JSON.parse(Ext.state.Manager.get(hiddenKey()) || '{}'); } catch (error) { return valid; }
        Object.keys(saved || {}).forEach(function (id) {
            var entry = saved[id];
            if (entry && typeof entry.reason === 'string' && entry.until > Date.now() && entry.until <= Date.now() + 31 * DAY_MS) { valid[id] = entry; }
        });
        return valid;
    };
    function saveHidden(entries) { Ext.state.Manager.set(hiddenKey(), JSON.stringify(entries)); }
    S.hideProblem = function (id, reason, days) {
        var entries = S.hiddenProblems();
        entries[id] = {reason: reason, until: Date.now() + days * DAY_MS};
        saveHidden(entries);
    };
    S.unhideProblem = function (id) {
        var entries = S.hiddenProblems();
        delete entries[id];
        saveHidden(entries);
    };

    // Only numbers and versions add something to the problem text. A hidden
    // line also says why and until when it is hidden.
    function problemText(row, hidden) {
        var text = pvetkGettext(row.message) + (/\d/.test(row.value) ? ': ' + row.value : '');
        return hidden ? text + ' — ' + window.PVEToolkitI18n.format('Hidden until {0}: {1}',
            [Ext.Date.format(new Date(hidden.until), 'Y-m-d H:i'), hidden.reason]) : text;
    }

    // One line for each problem. A critical problem is never hidden, also when
    // it was a warning at the time it was hidden.
    S.problemRows = function (alerts) {
        var entries = S.hiddenProblems(), worst = {};
        var rows = alerts.map(function (row) {
            var id = [row.source, row.node, row.resource, row.message].join('|');
            var hidden = row.severity !== 'critical' && entries[id] || null;
            return {id: id, rank: S.severityRank[row.severity], level: row.severity, hidden: hidden, kind: S.overviewKind(row.severity), severity: pvetkGettext(row.severity),
                node: row.node || pvetkGettext('All nodes'), object: row.resource === row.node ? pvetkGettext(row.source) : row.resource,
                message: problemText(row, hidden), advice: pvetkGettext(row.advice), open: row.open, raw: row};
        });
        // The node with the most serious problem comes first.
        rows.forEach(function (row) { worst[row.node] = Math.min(row.rank, worst[row.node] === undefined ? row.rank : worst[row.node]); });
        rows.forEach(function (row) { row.nodeRank = worst[row.node]; });
        return rows;
    };
    S.compareProblemNodes = function (a, b) {
        return a.get('nodeRank') - b.get('nodeRank') || String(a.get('node')).localeCompare(String(b.get('node')));
    };

    // How many lines each button of the list shows.
    S.problemCounts = function (rows) {
        var counts = {all: 0, critical: 0, warning: 0, info: 0, hidden: 0};
        rows.forEach(function (row) {
            if (row.hidden) { counts.hidden += 1; } else { counts.all += 1; counts[row.level] += 1; }
        });
        return counts;
    };

    // "show" is the pressed button, "search" the text of the search field.
    S.problemMatches = function (row, show, search) {
        if (show === 'hidden' ? !row.hidden : row.hidden) { return false; }
        if ((show === 'critical' || show === 'warning') && row.level !== show) { return false; }
        var text = [row.node, row.object, row.message, row.advice].join(' ').toLowerCase();
        return text.indexOf(search.trim().toLowerCase()) !== -1;
    };

    // Why the list is empty. It must not look healthy because of a filter.
    S.problemEmptyText = function (counts, show, search, complete) {
        if (show === 'hidden' && !counts.hidden) { return 'No problem is hidden'; }
        if (counts.all || search.trim() || show === 'hidden') { return 'No problem matches the filter'; }
        if (counts.hidden) { return 'All problems that were found are hidden'; }
        return complete ? 'No problems found' : 'No problems found, but some data is missing';
    };

    // The line above the list. onChange() runs after every change.
    S.problemTools = function (onChange) {
        function button(value, text, pressed) { return {value: value, itemId: 'show-' + value, baseText: text, text: S.escape(pvetkGettext(text)), pressed: pressed}; }
        return {xtype: 'toolbar', dock: 'top', items: [
            {xtype: 'textfield', itemId: 'problemSearch', flex: 1, minWidth: 110, maxWidth: 260, emptyText: pvetkGettext('Search'), ariaLabel: pvetkGettext('Search'),
                listeners: {change: {fn: onChange, buffer: 200}}},
            {xtype: 'segmentedbutton', itemId: 'problemShow', value: 'all', listeners: {change: onChange},
                items: [button('all', 'All'), button('critical', 'Critical'), button('warning', 'Warnings'), button('hidden', 'Hidden')]}]};
    };

    // Ask for the reason and the time, then call onHide().
    S.askHideProblem = function (record, onHide) {
        Ext.create('Ext.window.Window', {title: pvetkGettext('Hide this problem'), modal: true, width: 460, layout: 'fit', items: [{
            xtype: 'form', bodyPadding: 10, border: false, defaults: {anchor: '100%', labelWidth: 120}, items: [
                {xtype: 'component', margin: '0 0 10 0', html: S.escape(record.get('node') + ': ' + record.get('message'))},
                {xtype: 'textfield', name: 'reason', fieldLabel: pvetkGettext('Reason'), allowBlank: false, maxLength: 200, validator: function (value) { return !!value.trim() || pvetkGettext('Enter a reason'); }},
                {xtype: 'proxmoxKVComboBox', name: 'days', fieldLabel: pvetkGettext('Hide for'), value: '7', deleteEmpty: false,
                    comboItems: S.hideDays.map(function (days) { return [String(days), window.PVEToolkitI18n.format('Days: {0}', [days])]; })},
                {xtype: 'component', html: S.escape(pvetkGettext('The problem is hidden only for you and only in this browser. It appears again when it becomes critical.'))}],
            buttons: [{text: pvetkGettext('Hide'), formBind: true, handler: function () {
                var values = this.up('form').getValues();
                S.hideProblem(record.get('id'), values.reason.trim(), Number(values.days));
                this.up('window').close();
                onHide();
            }}]}]}).show();
    };
}());
