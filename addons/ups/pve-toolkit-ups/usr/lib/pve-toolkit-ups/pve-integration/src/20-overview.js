    // The collector is meant to save one row a minute, also when the UPS
    // does not answer. No new row for this long means it does not run.
    function collectionStopped(report) {
        return Date.now() - Date.parse(report.samples.at(-1).time) >= STALE_MS;
    }

    // Say why the current values are blank, or return null when the
    // newest reading may be shown as current.
    function hiddenReason(report, historyOnly, t) {
        if (withheld(report)) {return withheldLabel(report, t);}
        if (!historyOnly) {return null;}
        return collectionStopped(report) ? t('Collection has stopped, only the history is shown') :
            t('No recent reading, only the history is shown');
    }

    // The heading in one line and the colour of its box. Colours are the
    // Toolkit status classes: success, warning and error.
    function headline(report, reason, t) {
        if (reason !== null) {return {kind: 'warning', text: reason};}
        const {snapshot, error} = report.samples.at(-1);
        if (!snapshot) {return {kind: 'error', text: words(error || 'unavailable', t)};}
        const warnings = snapshot.flags.filter(flag => Object.hasOwn(WARNINGS, flag));
        // Not every UPS reports an overload by itself.
        const overload = snapshot.load_percent > 100 && !warnings.includes('OVER');
        const text = [words('mode_' + snapshot.mode, t), flagWords(warnings, t),
            overload && words('load_above_100_percent', t)]
            .filter(Boolean).join(' · ');
        if (warnings.includes('LB') || warnings.includes('FSD')) {return {kind: 'error', text};}
        const normal = snapshot.mode === 'online' && !warnings.length && !overload;
        return {kind: normal ? 'success' : 'warning', text};
    }

    // Name the command that repairs a stopped collection or an interrupted
    // check. Only a real local UPS has one.
    function commandHint(report, historyOnly, t, encode) {
        const [kind, name] = report.samples[0].source.split(':');
        if (kind !== 'nut') {return '';}
        let text;
        let command;
        if (report.owner_state === 'unconfirmed') {
            text = t('The last check of the UPS was interrupted. The next regular reading checks it again. If this message stays, run on this node:');
            command = 'pve-toolkit-ups enroll --ups ' + name + ' --resume';
        } else if (historyOnly && !withheld(report) && collectionStopped(report)) {
            text = t('To collect every minute, also after a reboot, run on this node:');
            command = 'pve-toolkit-ups schedule --ups ' + name + ' --enable';
        } else {return '';}
        return '<div style="margin-top:6px">' + encode(text) + ' <code>' + encode(command) + '</code></div>';
    }

    // One card with the current value and its chart for each measurement.
    function metricCards(report, hidden, t, encode) {
        const rows = report.samples;
        const time = value => duration(value, t);
        const volts = value => value + ' ' + t('V');
        return [
            ['charge_percent', t('Battery charge'), percent, 100],
            ['load_percent', t('Load'), percent, 100],
            ['runtime_seconds', t('Battery time left'), time, 1],
            ['input_volts', t('Input voltage'), volts, 1],
            ['output_volts', t('Output voltage'), volts, 1],
        ].map(([key, title, format, scale]) => {
            const value = hidden ? null : rows.at(-1).snapshot?.[key];
            const text = Number.isFinite(value) ? format(value) : '—';
            return '<div class="pvetk-suite-module-card" style="min-width:165px;max-width:none">' +
                encode(title) + '<div style="font-size:22px;line-height:32px;font-weight:600">' +
                encode(text) + '</div>' + trend(rows, key, format, scale, encode) + '</div>';
        }).join('');
    }

    function summary(report, historyOnly, t, encode) {
        const rows = report.samples;
        const reason = hiddenReason(report, historyOnly, t);
        const {kind, text} = headline(report, reason, t);
        const last = localTime(rows.at(-1).time);
        return {xtype: 'component', itemId: 'upsSummary', dock: 'top', padding: 12, maxHeight: 320,
            scrollable: 'y', html: '<div role="status" class="pvetk-suite-status pvetk-suite-status-' +
                kind + '"><b style="font-weight:600">' + encode(text) + '</b> · ' + encode(t('Last check')) + ': ' +
                encode(last) + commandHint(report, historyOnly, t, encode) + '</div>' +
                '<div class="pvetk-suite-cards" style="margin-top:10px">' +
                metricCards(report, reason !== null, t, encode) + '</div>' +
                '<div style="margin-top:8px">' + encode(t('Chart period')) + ': ' +
                encode(localTime(rows[0].time) + ' – ' + last) + '</div>'};
    }

    // Texts need more room than numbers.
    const WIDTHS = {time: 1.7, charge: 1.2, input: 1.2, output: 1.2, details: 1.7, runtime: 1.3, events: 4, answer: 4, remedy: 4};
    const MIN_WIDTHS = {time: 172, runtime: 150, started: 172, ended: 172};

    // "formats" may name a function that writes the values of a column.
    function grid(title, fields, data, encode, t, formats = {}) {
        const columns = Object.entries(fields).map(([name, text]) => ({
            text, dataIndex: name, flex: WIDTHS[name] || 1, cls: 'pvetk-wrapped-title',
            minWidth: MIN_WIDTHS[name] || 108, cellWrap: true,
            renderer: value => encode(value == null ? '—' : (formats[name] || String)(value)),
        }));
        return {
            xtype: 'grid', title, columns,
            store: {fields: Object.keys(fields), data},
            viewConfig: {deferEmptyText: false, emptyText: encode(t('No records available.'))},
        };
    }

    // Older saved reports may not include a battery summary.
    function batteryRows(data, t) {
        if (!data) {return [];}
        const seconds = data.observed_seconds;
        const charge = data.minimum_charge_percent;
        // Older nodes said "observed_time_clock_verified" instead.
        const estimate = data.observed_time_basis === 'wall_clock_estimate' ||
            data.observed_time_clock_verified === false;
        return [
            [t('Times on battery'), data.periods],
            [t('Readings on battery, without calibration'), data.samples],
            [t('Measured time on battery'), seconds == null ? '—' : duration(seconds, t) +
                (estimate ? ' (' + t('estimate') + ')' : '')],
            [t('Lowest charge on battery'), charge == null ? '—' : percent(charge)],
        ];
    }

    // The rows of the Overview table as [name, value].
    function overviewRows(report, historyOnly, t) {
        const reason = hiddenReason(report, historyOnly, t);
        const latest = report.samples.at(-1);
        const sample = latest.snapshot;
        const attention = report.diagnostics.findings.filter(code => !NORMAL.includes(code));
        return [
            [t('Data source'), latest.source],
            [t('Report time'), localTime(report.reported_at || latest.time)],
            [t('Reading is recent'), report.recent_sample && !historyOnly ? t('Yes') : t('No')],
            [t('Age of the driver data'), t('Not reported by the UPS driver')],
            ...(report.owner_state === undefined ? [] :
                [[t('UPS identity'), t(OWNERS[report.owner_state])]]),
            ...(reason !== null ? [[t('Power state'), reason]] : [
                [t('Power state'), sample ? words('mode_' + sample.mode, t) : t('No reading')],
                [t('Details'), sample ? flagWords(sample.flags, t) || '—' : '—']]),
            [t('Needs attention'), wordList(attention, t) || t('Nothing')],
            [t('UPS control'), t('Not available, this view only reads')],
            ...batteryRows(report.battery_summary, t),
        ].map(([name, value]) => ({name, value}));
    }

    // One row of the History and Events tables.
    function historyRow(row, t) {
        const sample = row.snapshot || {};
        return {
            time: localTime(row.time),
            mode: row.snapshot ? words('mode_' + sample.mode, t) : t('No reading'),
            details: row.snapshot ? flagWords(sample.flags, t) :
                row.error ? words(row.error, t) : '',
            charge: sample.charge_percent, load: sample.load_percent,
            runtime: sample.runtime_seconds,
            input: sample.input_volts, output: sample.output_volts,
            events: wordList(row.events, t),
        };
    }

