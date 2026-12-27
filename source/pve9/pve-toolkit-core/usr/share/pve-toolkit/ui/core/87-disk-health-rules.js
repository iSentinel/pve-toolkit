/* PVE Toolkit Core: what the recorded readings of a disk mean.
 *
 * The functions here only judge and format the answer of the node
 * (disk_health.py). They ask nothing, so each of them can be tested alone.
 */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    const S = window.PVEToolkit;
    const D = S.diskHealth = {};

    // The most serious state first. "unknown" stands above "info": a disk
    // without a fresh reading is not a healthy disk.
    const ORDER = ['critical', 'warning', 'unknown', 'info', 'ok'];
    // State: [colour of the icon, word in the table].
    D.STATES = {ok: ['success', 'OK'], info: ['info', 'info'], warning: ['warning', 'warning'],
        critical: ['critical', 'critical'], unknown: ['muted', 'Unknown']};

    // The words for each code of the node: what was found and what to do.
    D.RULES = {
        critical_warning: ['The disk itself reports a critical state', 'Save the data and replace the disk'],
        spare_low: ['The spare area is below the limit of the disk', 'Save the data and replace the disk'],
        wear_high: ['The disk has used 90 % or more of its rated life', 'Plan the replacement of the disk'],
        errors_grew: ['New errors in this period', 'Check the backups and plan the replacement of the disk'],
        pending: ['Sectors wait to be moved', 'Watch the disk. If the number grows, replace it'],
        link_errors_grew: ['New transfer errors in this period', 'Check the cable, the connector and the controller of the disk'],
        latest_damaged: ['The newest lines of the file are damaged, so the state now is not known', 'Look at the disk on the page Disks of the node'],
        values_missing: ['The last reading lacks values that the reading before had', 'Look at the disk on the page Disks of the node'],
        file_cut: ['The file is too large, so a part of this period was not read', ''],
        connection_unknown: ['The list of connected disks could not be read', 'Refresh the page'],
        errors_old: ['Old errors, no new ones in this period', ''],
        counter_reset: ['A counter went down: the disk or its counter was replaced', ''],
        not_connected: ['No disk with this serial number is connected now', ''],
        no_recent_reading: ['No reading for more than two hours: the disk sleeps or smartd does not run', 'Look at the service smartmontools on the page System of the node'],
        no_history: ['No history is recorded for this disk', '']
    };

    // Why a connected disk has no history.
    D.noHistoryReason = function (source) {
        if (source.virtualization !== 'none' && source.virtualization !== 'unknown') {
            return 'This node is a virtual machine, and smartd does not start in one';
        }
        if (source.service !== 'active') { return 'The service smartmontools does not run on this node'; }
        return 'smartd records NVMe disks from smartmontools 7.5 on, and no disk behind a RAID controller';
    };

    D.worst = function (severities) {
        return ORDER.find(name => severities.includes(name)) || 'ok';
    };

    // A number of the answer, or null if the disk does not record it.
    function known(values, name) {
        return values && typeof values[name] === 'number' ? values[name] : null;
    }

    // "12 (+3)": the value now and how much it grew in the period.
    D.withChange = function (disk, name, unit) {
        const now = known(disk.latest, name), grew = known(disk.change, name);
        if (now === null) { return null; }
        return Math.round(now) + (unit || '') + (grew ? ' (' + (grew > 0 ? '+' : '') + Math.round(grew) + ')' : '');
    };

    D.temperatureText = function (disk) {
        const now = known(disk.latest, 'temperature');
        if (now === null) { return pvetkGettext('Not recorded'); }
        const max = typeof disk.temperature_max === 'number' && disk.temperature_max > now
            ? ' (' + PVEToolkitI18n.format('max {0} °C', [Math.round(disk.temperature_max)]) + ')' : '';
        return Math.round(now) + ' °C' + max;
    };

    // The error counters that the disk records, each with its name.
    D.errorsText = function (disk) {
        const parts = [['media_errors', 'not corrected'], ['reallocated', 'moved sectors'],
            ['pending', 'waiting sectors'], ['crc_errors', 'cable errors']]
            .map(([name, label]) => [pvetkGettext(label), D.withChange(disk, name)])
            .filter(([, text]) => text !== null).map(part => part.join(': '));
        return parts.length ? parts.join('; ') : pvetkGettext('Not recorded');
    };

    function problemTexts(problems, index) {
        return problems.map(problem => pvetkGettext(D.RULES[problem.code][index])).filter(Boolean).join('; ');
    }

    // One line of the table for a disk with history.
    function diskRow(disk) {
        const severity = D.worst(disk.problems.map(problem => problem.severity));
        return {id: disk.id, severity, history: true, raw: disk,
            device: disk.devices.length ? disk.devices.join(', ') : pvetkGettext(disk.present === false ? 'Not connected' : 'Unknown'),
            model: [disk.model, disk.serial].filter(Boolean).join(' · '),
            result: problemTexts(disk.problems, 0) || pvetkGettext('No problem in the recorded data'),
            advice: problemTexts(disk.problems, 1),
            temperature: D.temperatureText(disk),
            wear: D.withChange(disk, 'wear_used', ' %') || pvetkGettext('Not recorded'),
            errors: D.errorsText(disk), last: disk.last_time};
    }

    // One line for a connected disk without history.
    function emptyRow(disk, source) {
        const text = pvetkGettext('Not recorded');
        return {id: 'device/' + disk.device, severity: 'unknown', history: false, raw: disk, device: disk.device,
            model: [disk.model, disk.serial].filter(Boolean).join(' · '),
            result: pvetkGettext(D.RULES.no_history[0]) + ': ' + pvetkGettext(D.noHistoryReason(source)),
            advice: '', temperature: text, wear: text, errors: text, last: null};
    }

    // All lines of the table, the most serious first.
    D.rows = function (answer) {
        const rows = answer.disks.map(diskRow).concat(answer.without_history.map(disk => emptyRow(disk, answer.source)));
        rows.incomplete = Boolean(answer.unreadable || answer.truncated || answer.connected_known === false);
        return rows.sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity) || a.device.localeCompare(b.device));
    };

    // The sentence above the table.
    D.verdict = function (rows, incomplete) {
        const found = D.worst(rows.map(row => row.severity));
        // Files that were not read may hide a problem.
        const state = incomplete && ['ok', 'info'].includes(found) ? 'unknown' : found;
        const text = {critical: 'A disk needs attention now', warning: 'Look at the warnings',
            unknown: 'Some disks have no fresh reading or no history'}[state];
        if (!rows.length) { return {state: 'unknown', text: 'No disk was found'}; }
        if (incomplete && state === 'unknown') { return {state, text: 'Some data of the disks could not be read'}; }
        return {state, text: text || 'No problem was found in the recorded data'};
    };

    // The values that a chart can show: [name in the answer, title, unit].
    D.METRICS = [['temperature', 'Temperature', ' °C'], ['wear_used', 'Rated life used', ' %'],
        ['spare', 'Spare area', ' %'], ['media_errors', 'Errors that were not corrected', ''],
        ['reallocated', 'Moved sectors', ''], ['pending', 'Sectors that wait to be moved', '']];

    // A line chart of one value as SVG. Returns '' if no reading has the value.
    D.chartHtml = function (points, name, title, unit) {
        const rows = points.filter(point => typeof point[name] === 'number');
        if (!rows.length) { return ''; }
        const w = 860, h = 150, left = 8, right = 8, top = 10, bottom = 22;
        const values = rows.map(row => row[name]), min = Math.min(...values), max = Math.max(...values);
        const first = rows[0].time, last = rows[rows.length - 1].time;
        const x = time => left + (last === first ? 0.5 : (time - first) / (last - first)) * (w - left - right);
        const y = value => top + (max === min ? 0.5 : 1 - (value - min) / (max - min)) * (h - top - bottom);
        const path = rows.map((row, index) => (index ? 'L' : 'M') + x(row.time).toFixed(1) + ' ' + y(row[name]).toFixed(1)).join(' ');
        const day = time => Ext.Date.format(new Date(time * 1000), 'Y-m-d');
        const range = min === max ? Math.round(min) + unit : Math.round(min) + unit + ' … ' + Math.round(max) + unit;
        return '<div class="pvetk-suite-history"><b>' + S.escape(pvetkGettext(title)) + '</b>: ' + S.escape(range) +
            '<svg viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-label="' + S.escape(pvetkGettext(title)) + '">' +
            '<line x1="' + left + '" y1="' + (h - bottom) + '" x2="' + (w - right) + '" y2="' + (h - bottom) + '" class="pvetk-suite-chart-grid"/>' +
            // The line ends where it starts, so one reading is a visible dot.
            '<path d="' + path + ' L' + x(last).toFixed(1) + ' ' + y(rows[rows.length - 1][name]).toFixed(1) +
            '" class="pvetk-suite-chart-line cpu" stroke-linecap="round"/>' +
            '<text x="' + left + '" y="' + (h - 6) + '">' + S.escape(day(first)) + '</text>' +
            '<text text-anchor="end" x="' + (w - right) + '" y="' + (h - 6) + '">' + S.escape(day(last)) + '</text></svg></div>';
    };

    // All charts of one disk, with the notes about missing or changed data.
    D.historyHtml = function (answer) {
        const charts = D.METRICS.map(([name, title, unit]) => D.chartHtml(answer.points, name, title, unit)).filter(Boolean);
        const notes = [];
        if (!charts.length) { notes.push(S.statusHtml('info', 'No reading in this period')); }
        if (answer.truncated) { notes.push(S.statusHtml('warning', 'The file is too large, so the oldest readings of this period are not shown')); }
        if (answer.resets.length) { notes.push(S.statusHtml('info', D.RULES.counter_reset[0])); }
        return notes.join('') + charts.join('');
    };
}());
