/* UPS history export view, read-only node tab and Datacenter page. */
(function (root) {
    'use strict';

    // Shared limits. tests/test_ups_limits.py checks that they match the
    // Python helper and the Perl route, so change them in all places.
    const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;
    const MAX_DEVICES = 16;
    const MAX_SAMPLES = 120;
    const KEEP_SAMPLES = 1440;
    const MAX_OUTAGES = 500;
    // So many times without messages of upsmon are named, the newest ones.
    const SHOWN_GAPS = 3;
    // The totals of the power cut log are given for these numbers of days.
    const PERIODS = {30: 'Last 30 days', 365: 'Last 365 days'};
    // How many points the charts of these periods have.
    const TREND_POINTS = {month: 720, year: 365};
    // Events after which the chart line must not be joined.
    const BREAKS = ['sampling_gap', 'reboot', 'clock_jump', 'clock_unknown'];
    // A reading of this age (in milliseconds) is no longer current. The
    // collector asks once a minute, so this means three missed readings. The
    // Python helper uses the same limit (FRESH_SECONDS), and the same time
    // for a gap (GAP_SECONDS), which only begins after it.
    const STALE_MS = 180000;
    // How often an open tab asks the node again.
    const REFRESH_MS = 20000;
    // The shutdown check keeps one of the few PVE API workers busy for some
    // seconds, and settings change rarely, so it is repeated less often.
    const CHECK_MS = 300000;
    const MAX_CHECKS = 100;

    // Plain words for every code a node reports as an event, a finding, a
    // power state or a driver error. tests/test_ups_limits.py checks that
    // no code of the Python helper is missing here.
    const LABELS = {
        mode_online: 'On mains power',
        mode_battery: 'On battery',
        mode_bypass: 'Bypass: the load is not protected',
        mode_off: 'UPS output is off',
        mode_unknown: 'Unknown power state',
        low_battery: 'Battery low',
        calibration: 'Battery calibration',
        overload: 'Overload',
        replace_battery: 'Battery needs replacing',
        alarm: 'UPS alarm',
        forced_shutdown: 'Forced shutdown announced',
        charging: 'Battery charging',
        discharging: 'Battery discharging',
        unavailable: 'No reading from the UPS',
        driver_disconnected: 'UPS driver disconnected',
        driver_starting: 'UPS driver starting',
        driver_stale: 'UPS driver data is out of date',
        communication_restored: 'Readings are back',
        sampling_gap: 'Pause in collection',
        reboot: 'Node restarted',
        clock_jump: 'Node clock was changed',
        clock_unknown: 'Time since the previous reading is uncertain',
        missing_charge_percent: 'Battery charge not reported',
        missing_runtime_seconds: 'Battery time left not reported',
        missing_load_percent: 'Load not reported',
        load_above_100_percent: 'Load above 100 %',
        stale_or_future_sample: 'No recent reading',
        current_reading_withheld: 'Current values are hidden',
        device_changed: 'A different UPS answered',
        owner_unconfirmed: 'UPS not confirmed',
        owner_check_running: 'UPS check in progress',
        owner_unknown: 'UPS not enrolled, or an older history',
        identity_unverified: 'UPS reports no serial number',
    };

    // UPS status flags that need attention, and their code in LABELS.
    const WARNINGS = {
        LB: 'low_battery', CAL: 'calibration', OVER: 'overload',
        RB: 'replace_battery', ALARM: 'alarm', FSD: 'forced_shutdown',
    };
    // Other common flags. Their words are only shown as details.
    const DETAILS = {
        ...WARNINGS, CHRG: 'charging', DISCHRG: 'discharging',
    };
    // The power state already says what these flags mean.
    const POWER_FLAGS = ['OL', 'OB', 'OFF', 'BYPASS'];
    // Findings that are normal, or that the heading already explains.
    const NORMAL = ['mode_online', 'charging', 'discharging', 'current_reading_withheld'];

    // Say one code in plain words. An unknown code from a newer node is
    // shown as it is, so nothing gets lost.
    function words(code, t) {
        const base = code.replace(/_(active|cleared)$/, '');
        const text = Object.hasOwn(LABELS, base) ? t(LABELS[base]) : base.replaceAll('_', ' ');
        return code.endsWith('_cleared') ? t('Ended') + ': ' + text : text;
    }

    function wordList(codes, t) {
        return codes.map(code => words(code, t)).join('; ');
    }

    function flagWords(flags, t) {
        return flags.filter(flag => !POWER_FLAGS.includes(flag))
            .map(flag => Object.hasOwn(DETAILS, flag) ? words(DETAILS[flag], t) : flag).join('; ');
    }

    function validate(report) {
        const info = report && report.diagnostics;
        if (!report || report.schema !== 'ups-history-v1' || !info ||
            info.maintenance_allowed !== false || info.shutdown_allowed !== false ||
            !Array.isArray(info.findings) || !Array.isArray(report.samples) ||
            !report.samples.length || report.samples.length > KEEP_SAMPLES ||
            !ownerContract(report)) {
            throw new Error('Unsupported UPS history');
        }
        const source = report.samples[0].source;
        let last = '';
        for (const row of report.samples) {
            if (row.source !== source || !Array.isArray(row.events) ||
                !Number.isFinite(Date.parse(row.time)) || row.time <= last ||
                (row.snapshot !== null && !Array.isArray(row.snapshot.flags))) {
                throw new Error('Invalid UPS sample');
            }
            last = row.time;
        }
    }

    // Older nodes send no "current_reading_withheld"; their readings are
    // never withheld. A withheld reading stays in the history but is not
    // shown as current, because a different or unconfirmed UPS may have
    // given it.
    function withheld(report) {
        return report.current_reading_withheld === true;
    }

    // Owner states under which the newest reading must be withheld.
    const WITHHELD_STATES = ['changed', 'unconfirmed', 'check_running'];

    // A report from a newer node sends all three owner fields, and they
    // must agree: owner_ready only for "confirmed", withheld exactly for
    // the WITHHELD_STATES, and a withheld reading is never recent. An
    // unverified or unknown owner is not withheld. An older node sends
    // none of the three; any other mix is refused.
    function ownerContract(report) {
        const fields = [report.owner_state, report.owner_ready,
            report.current_reading_withheld];
        const given = fields.filter(value => value !== undefined).length;
        if (given === 0) {return true;}
        if (given !== 3 || !Object.hasOwn(OWNERS, report.owner_state)) {return false;}
        const withheldState = WITHHELD_STATES.includes(report.owner_state);
        return report.owner_ready === (report.owner_state === 'confirmed') &&
            report.current_reading_withheld === withheldState &&
            (!withheldState || report.recent_sample === false);
    }

    // Plain words for the owner states a node reports.
    const OWNERS = {
        confirmed: 'Confirmed by serial number',
        unverified: 'Not verified: the UPS reports no serial number',
        unknown: 'Unknown: not enrolled, or an older history',
        changed: 'A different UPS answered',
        unconfirmed: 'Not confirmed',
        check_running: 'Check in progress',
    };

    // Name why the newest reading is not shown, from the node's findings.
    function withheldLabel(report, t) {
        const findings = report.diagnostics.findings;
        const cause = ['device_changed', 'owner_check_running'].find(
            code => findings.includes(code)) || 'owner_unconfirmed';
        return t('Current values are hidden') + ': ' + words(cause, t);
    }

    // Show a time in the time zone of the browser, like PVE does.
    function localTime(value) {
        const time = new Date(value);
        return new Date(time.getTime() - time.getTimezoneOffset() * 60000)
            .toISOString().slice(0, 19).replace('T', ' ');
    }

    // Round down, so the UPS never seems to last longer than it reported.
    function duration(seconds, t) {
        if (seconds < 60) {return Math.floor(seconds) + ' ' + t('s');}
        const minutes = Math.floor(seconds / 60);
        if (minutes < 60) {return minutes + ' ' + t('min');}
        return Math.floor(minutes / 60) + ' ' + t('h') + ' ' + minutes % 60 + ' ' + t('min');
    }

    function percent(value) {
        return value + ' %';
    }

    // Keep the horizontal distance proportional to elapsed time.
    // A missing sample must leave a visible break in the line. The chart
    // starts at zero and reaches at least up to "scale".
    function trend(rows, field, format, scale, encode) {
        const values = rows.map(row => row.snapshot?.[field]);
        const known = values.filter(value => Number.isFinite(value) && value >= 0);
        if (!known.length) {return '—';}
        const top = Math.max(scale, ...known);
        const start = Date.parse(rows[0].time);
        const span = Date.parse(rows.at(-1).time) - start || 1;
        let previous = null;
        const points = [];
        rows.forEach((row, i) => {
            const value = values[i];
            if (!Number.isFinite(value) || value < 0) {
                previous = null;
                return;
            }
            const stamp = Date.parse(row.time);
            const x = 3 + 194 * (stamp - start) / span;
            const y = 61 - 58 * (value / top);
            const move = previous === null || stamp - previous > STALE_MS ||
                row.events.some(event => BREAKS.includes(event));
            points.push((move ? 'M' : 'L') + x.toFixed(3) + ',' + y.toFixed(2));
            if (move) {points.push('l0.01,0');}
            previous = stamp;
        });
        const [low, high] = [format(Math.min(...known)), format(Math.max(...known))];
        const label = encode(low === high ? low : low + ' – ' + high);
        return '<svg width="100%" height="68" viewBox="0 0 200 64" ' +
            'preserveAspectRatio="none" aria-hidden="true">' +
            '<path d="M3 3H197 M3 32H197 M3 61H197" stroke="currentColor" opacity=".14"/>' +
            '<path fill="none" stroke-width="2" stroke-linecap="round" ' +
            'style="stroke:var(--pvetk-token-info-icon, Highlight)" ' +
            'vector-effect="non-scaling-stroke" d="' + points.join(' ') + '"/></svg>' + label;
    }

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

    // The times without the messages of upsmon. Older nodes do not send them.
    function gapsValid(gaps) {
        return gaps === undefined || Array.isArray(gaps) && gaps.length <= MAX_OUTAGES &&
            gaps.every(row => row && typeof row.lost === 'boolean' &&
                Date.parse(row.first) <= Date.parse(row.last));
    }

    // A line about the newest of these times, or no line.
    function gapLines(gaps, t) {
        if (!gaps?.length) {return [];}
        const times = gaps.slice(0, SHOWN_GAPS).map(row => localTime(row.first) + ' – ' + localTime(row.last) +
            (row.lost ? '' : ' (' + t('is tried again') + ')'));
        if (gaps.length > SHOWN_GAPS) {times.push(t('earlier ones') + ': ' + (gaps.length - SHOWN_GAPS));}
        return [t('The messages of upsmon could not be read for these times, so a short power cut may be missing') +
            ': ' + times.join('; ')];
    }

    // Check the log of power cuts. Anything unexpected counts as unreadable
    // and gives null, because the readings are useful without it.
    root.upsOutageLog = function (log, node, device) {
        const time = value => typeof value === 'string' && Number.isFinite(Date.parse(value));
        const amount = value => Number.isFinite(value) && value >= 0;
        const limits = (least, most) => amount(least) && (most === null || (amount(most) && most >= least));
        const periods = Object.keys(PERIODS).map(Number);
        const ok = log && log.schema === 'ups-outages-v1' && log.node === node &&
            log.device === device && (log.since === null || time(log.since)) &&
            Array.isArray(log.outages) && log.outages.length <= MAX_OUTAGES &&
            log.outages.every(row => row && time(row.started) &&
                (row.ended === null || (time(row.ended) && Date.parse(row.ended) >= Date.parse(row.started))) &&
                limits(row.min_seconds, row.max_seconds) && typeof row.earlier_enrollment === 'boolean' &&
                (row.lowest_charge_percent === null || (amount(row.lowest_charge_percent) && row.lowest_charge_percent <= 100))) &&
            Array.isArray(log.totals) && log.totals.length === periods.length &&
            periods.every(days => log.totals.some(row => row && row.days === days)) &&
            log.totals.every(row => Number.isSafeInteger(row.count) &&
                amount(row.count) && limits(row.min_seconds, row.max_seconds) &&
                limits(row.longest_min_seconds, row.longest_max_seconds)) &&
            gapsValid(log.gaps) && log.totals.find(row => row.days === 30).count <= log.totals.find(row => row.days === 365).count;
        return ok ? log : null;
    };

    // Readings show the time on battery only within limits. The lower one is
    // the time between readings on battery. It is measured and not certain:
    // mains power may have returned in between. The upper one is the time
    // between the readings on mains power around them, if both are known,
    // rounded up to the next second or minute.
    function outageTime(least, most, t) {
        if (most === null) {return t('measured') + ' ' + duration(least, t);}
        const unit = most < 60 ? 1 : 60;
        const limits = [least, Math.ceil(most / unit) * unit].map(value => duration(value, t));
        return [...new Set(limits)].join(' – ');
    }

    // The lines above the table of power cuts.
    function outageSummary(log, t, encode) {
        if (!log) {return encode(t('The log of power cuts cannot be read on this node.'));}
        if (!log.since) {return encode(t('The log starts with the next reading.'));}
        const lines = log.totals.map(row => t(PERIODS[row.days]) + ': ' +
            (row.count ? row.count + ' · ' + t('Time on battery') + ': ' +
                outageTime(row.min_seconds, row.max_seconds, t) + ' · ' + t('Longest') + ': ' +
                outageTime(row.longest_min_seconds, row.longest_max_seconds, t) : t('no power cuts recorded')));
        lines.push(t('Recorded since') + ': ' + localTime(log.since));
        lines.push(log.short_cuts_seen ?
            t('A power cut between two readings is recorded from the messages of upsmon, if it lasts longer than a few seconds.') :
            t('A power cut between two readings, up to a minute long, is not recorded, because the messages of upsmon about this UPS cannot be used on this node.'));
        lines.push(...gapLines(log.gaps, t));
        lines.push(t('The time on battery is estimated from readings. A short return of mains power between them is not noticed. "Measured" means that the upper limit is not known.'));
        return lines.map(encode).join('<br>');
    }

    // The tab with the power cuts of the last year.
    function outageTab(log, t, encode) {
        const rows = (log ? log.outages : []).map(row => ({
            started: localTime(row.started) +
                (row.earlier_enrollment ? ' (' + t('earlier enrollment') + ')' : ''),
            ended: row.ended !== null ? localTime(row.ended) :
                row.earlier_enrollment ? t('Not seen') : t('Not yet at the last reading'),
            duration: outageTime(row.min_seconds, row.max_seconds, t),
            lowest: row.lowest_charge_percent,
        }));
        return {...grid(t('Power cuts'), {
            started: t('On battery since'), ended: t('Back on mains power'),
            duration: t('Time on battery'), lowest: t('Lowest charge, %'),
        }, rows, encode, t), dockedItems: [{xtype: 'component', itemId: 'upsOutages', dock: 'top',
            padding: 12, html: outageSummary(log, t, encode)}]};
    }

    // The tabs with the charts of a month and a year.
    const TREND_TITLES = {month: '30 days', year: '365 days'};
    // The measurements in the order of the page. "full" is the smallest top
    // of a chart that starts at zero. Without it the chart shows only the
    // span of the values, because changes of the voltage are small.
    const TREND_METRICS = {
        charge_percent: {title: 'Battery charge', column: 'charge', full: 100},
        load_percent: {title: 'Load', column: 'load', full: 100},
        runtime_seconds: {title: 'Battery time left', column: 'runtime', full: 60},
        input_volts: {title: 'Input voltage', column: 'input'},
        output_volts: {title: 'Output voltage', column: 'output'},
    };

    // Check the values for the charts. Anything unexpected gives null.
    root.upsTrendReport = function (data, node, device, period) {
        const points = TREND_POINTS[period];
        const step = {month: 3600, year: 86400}[period];
        const list = value => Array.isArray(value) && value.length === points;
        const amount = value => Number.isFinite(value) && value >= 0;
        const metric = value => value && ['low', 'mean', 'high'].every(key => list(value[key])) &&
            value.mean.every((mean, i) => mean === null ? value.low[i] === null && value.high[i] === null :
                amount(mean) && amount(value.low[i]) && value.low[i] <= mean && mean <= value.high[i] && amount(value.high[i]));
        const ok = data && data.schema === 'ups-trend-v1' && data.node === node && data.device === device &&
            data.period === period && data.step_seconds === step && Number.isFinite(Date.parse(data.start)) &&
            list(data.coverage_percent) && data.coverage_percent.every(value => amount(value) && value <= 100) &&
            data.metrics && Object.keys(TREND_METRICS).every(name => metric(data.metrics[name]));
        return ok ? data : null;
    };

    function metricFormat(name, t) {
        if (name === 'runtime_seconds') {return value => duration(value, t);}
        return name.endsWith('_volts') ? value => value + ' ' + t('V') : percent;
    }

    // The values of one point: the mean, then the lowest and the highest.
    function trendValue(data, name, index, t) {
        const {low, mean, high} = data.metrics[name];
        if (mean[index] === null) {return null;}
        const format = metricFormat(name, t);
        const limits = [...new Set([format(low[index]), format(high[index])])].join(' – ');
        return format(mean[index]) + ' (' + limits + ')';
    }

    function trendTime(data, index) {
        return localTime(Date.parse(data.start) + index * data.step_seconds * 1000).slice(0, 16);
    }

    // The bottom and the top of one chart.
    function trendRange(low, high, full) {
        const [least, most] = [low, high].map((values, i) =>
            values.reduce((a, b) => b === null ? a : i ? Math.max(a, b) : Math.min(a, b), i ? 0 : Infinity));
        return full ? [0, Math.max(full, most)] : [Math.max(0, Math.floor(least - 5)), Math.ceil(most + 5)];
    }

    // Draw one chart: a band from the lowest to the highest value and a line
    // for the mean. Points without readings leave a gap in both.
    function trendChart(data, name, t, encode) {
        const {low, mean, high} = data.metrics[name];
        const {full} = TREND_METRICS[name];
        if (mean.every(value => value === null)) {return '<div>—</div>';}
        const [bottom, top] = trendRange(low, high, full);
        const x = i => (1000 * i / mean.length).toFixed(1);
        const y = value => (100 - 100 * (value - bottom) / (top - bottom)).toFixed(1);
        const line = [];
        const band = [];
        for (let i = 0; i < mean.length; i++) {
            if (mean[i] === null) {continue;}
            const first = i;
            while (i + 1 < mean.length && mean[i + 1] !== null) {i++;}
            const run = Array.from({length: i - first + 1}, (_, k) => first + k);
            // Each point is as wide as its time span, also a single one.
            const edge = values => run.map(k => x(k) + ',' + y(values[k]) + ' ' + x(k + 1) + ',' + y(values[k]));
            line.push('M' + edge(mean).join(' L'));
            band.push('M' + edge(high).join(' L') + ' L' + run.reverse().map(k =>
                x(k + 1) + ',' + y(low[k]) + ' ' + x(k) + ',' + y(low[k])).join(' L') + 'Z');
        }
        const colour = 'var(--pvetk-token-info-icon, Highlight)';
        const format = metricFormat(name, t);
        const row = 'display:flex;justify-content:space-between;opacity:.75;font-size:11px';
        return '<div style="' + row + '"><span>' + encode(format(top)) + '</span></div>' +
            '<svg data-metric="' + name + '" width="100%" height="90" viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">' +
            '<path d="M0 0H1000 M0 50H1000 M0 100H1000" stroke="currentColor" opacity=".14" vector-effect="non-scaling-stroke"/>' +
            '<path d="' + band.join(' ') + '" style="fill:' + colour + '" opacity=".25"/>' +
            '<path fill="none" stroke-width="2" style="stroke:' + colour + '" vector-effect="non-scaling-stroke" d="' +
            line.join(' ') + '"/><path data-cursor="1" fill="none" stroke="currentColor" vector-effect="non-scaling-stroke"/></svg>' +
            '<div style="' + row + '"><span>' + encode(format(bottom)) + '</span></div>' +
            '<div style="' + row + '"><span>' + encode(trendTime(data, 0)) + '</span><span>' +
            encode(trendTime(data, mean.length)) + '</span></div>' +
            '<input type="range" style="width:100%;margin:0" data-trend="' + name + '" min="0" max="' +
            (mean.length - 1) + '" value="' + (mean.length - 1) + '" data-start="' + Date.parse(data.start) +
            '" data-step="' + data.step_seconds * 1000 + '" aria-label="' + encode(t(TREND_METRICS[name].title)) +
            '" aria-valuetext="' + encode(pointText(data, name, mean.length - 1, t, true)) + '">';
    }

    function pointText(data, name, index, t, includeCoverage = false) {
        const value = trendValue(data, name, index, t);
        const coverage = value && includeCoverage ? '. ' + t('Time with readings') + ': ' +
            percent(data.coverage_percent[index]) : '';
        return trendTime(data, index) + ': ' + (value || t('No readings')) + coverage;
    }

    // Keep the keyboard selection independent of a temporary mouse preview.
    function trendControls(dom, read, t) {
        let current;
        function show(control, preview) {
            const data = read();
            const card = control?.closest('.pvetk-suite-module-card');
            if (current && current !== card) {
                current.querySelector('[data-cursor]').removeAttribute('d');
                current.querySelector('[data-value]').textContent = '\u00a0';
            }
            current = card;
            if (!card || !data) {return;}
            const index = preview ?? control.valueAsNumber;
            const name = control.dataset.trend;
            const text = pointText(data, name, index, t);
            if (preview === undefined) {control.setAttribute('aria-valuetext', pointText(data, name, index, t, true));}
            const x = 1000 * (index + 0.5) / data.coverage_percent.length;
            card.querySelector('[data-cursor]').setAttribute('d', 'M' + x + ' 0V100');
            card.querySelector('[data-value]').textContent = text;
        }
        const focused = () => dom.querySelector('input[data-trend]:focus');
        for (const type of ['focusin', 'input']) {
            dom.addEventListener(type, event => show(event.target.closest('input[data-trend]')));
        }
        dom.addEventListener('focusout', () => show(null));
        dom.addEventListener('mouseleave', () => show(focused()));
        dom.addEventListener('mousemove', event => {
            const chart = event.target.closest?.('svg[data-metric]');
            if (!chart) {show(focused()); return;}
            const box = chart.getBoundingClientRect();
            if (!box.width) {return;}
            const control = chart.closest('.pvetk-suite-module-card').querySelector('input[data-trend]');
            const count = Number(control.max) + 1;
            show(control, Math.min(count - 1, Math.max(0, Math.floor(count * (event.clientX - box.left) / box.width))));
        });
    }

    // Follow the selected hour/day as the rolling window advances.
    function updateCharts(component, html) {
        const dom = component.getEl?.()?.dom;
        const old = dom?.querySelector('input[data-trend]:focus');
        component.update(html);
        if (!old) {return;}
        const next = dom.querySelector('input[data-trend="' + old.dataset.trend + '"]');
        if (!next) {return;}
        const shift = (Number(next.dataset.start) - Number(old.dataset.start)) / Number(next.dataset.step);
        next.valueAsNumber = Math.round(old.valueAsNumber - shift);
        next.focus({preventScroll: true});
    }

    function trendSummary(data, period, t, encode) {
        if (data === undefined) {return encode(t('Loading'));}
        if (!data) {return encode(t('The values for the charts cannot be read on this node.'));}
        if (!data.since) {return encode(t('The values start with the next reading.'));}
        const cards = Object.entries(TREND_METRICS).map(([name, {title}]) =>
            '<div class="pvetk-suite-module-card" style="min-width:0;max-width:none">' + encode(t(title)) +
            '<div data-value="1" aria-hidden="true" style="font-size:12px;line-height:15px;min-height:30px">\u00a0</div>' + trendChart(data, name, t, encode) + '</div>').join('');
        return encode(t('Recorded since') + ': ' + localTime(data.since)) + '<br>' +
            encode(t(period === 'month' ? 'Each point covers one hour.' : 'Each point covers 24 hours.') + ' ' +
                t('The line is the mean, the band goes from the lowest to the highest value. A gap means that there are no readings.')) +
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(205px,1fr));gap:10px;margin-top:10px">' +
            cards + '</div>';
    }

    // The tab with the charts of a month or a year and their values as a
    // table. read() returns the newest values: undefined while they are
    // loading, null if the node gave no usable answer.
    root.upsTrendTab = function (period, read, t, encode) {
        const data = read();
        const rows = [];
        for (let i = data ? data.coverage_percent.length - 1 : -1; i >= 0; i--) {
            const row = {time: trendTime(data, i), coverage: data.coverage_percent[i]};
            for (const [name, {column}] of Object.entries(TREND_METRICS)) {row[column] = trendValue(data, name, i, t);}
            if (Object.values(TREND_METRICS).some(({column}) => row[column] !== null)) {rows.push(row);}
        }
        const names = Object.fromEntries(Object.values(TREND_METRICS).map(({title, column}) => [column, t(title)]));
        const tab = grid(t(TREND_TITLES[period]), {time: t('From'), coverage: t('Time with readings'), ...names},
            rows, encode, t, {coverage: percent});
        return {...tab, itemId: 'upsTrend-' + period, dockedItems: [{xtype: 'component',
            itemId: 'upsTrendCharts-' + period, dock: 'top', padding: 12, maxHeight: 320, scrollable: 'y',
            html: trendSummary(data, period, t, encode),
            listeners: {afterrender: view => trendControls(view.getEl().dom, read, t)}}]};
    };

    // Plain words for every answer of the shutdown check, and what to do
    // about it. tests/test_ups_limits.py checks that no code is missing.
    const ANSWERS = {
        upsmon_running: 'upsmon runs and starts with the node',
        upsmon_missing: 'upsmon is not set up, so a power cut never shuts this node down',
        upsmon_stopped: 'upsmon does not run, so a power cut never shuts this node down',
        upsmon_not_at_boot: 'upsmon runs now but does not start with the node',
        upsmon_unknown: 'The state or the settings of upsmon cannot be read',
        settings_changed: 'upsmon.conf was changed after upsmon had started, so upsmon may still use the older settings',
        no_shutdown_command: 'upsmon has no shutdown command',
        command_missing: 'The program in SHUTDOWNCMD does not exist or cannot be started',
        command_unverified: 'SHUTDOWNCMD is not a usual shutdown command, so its effect is not known',
        command_usual: 'SHUTDOWNCMD is a usual shutdown command. It was not run',
        never_shuts_down: 'MINSUPPLIES is 0, so upsmon never shuts this node down',
        supplies_too_few: 'MINSUPPLIES is higher than the sum of all power values, so upsmon ends with an error',
        supplies_spare: 'This node has more UPSes than it needs and shuts down only when too few are left',
        supplies_all_needed: 'Not every UPS of this node may fail: the node shuts down when one that it needs has a low battery',
        no_monitor: 'upsmon watches no UPS that powers this node',
        ups_not_watched: 'Readings are collected, but upsmon does not watch this UPS',
        ups_no_answer: 'The NUT server does not answer for this UPS',
        not_signed_in: 'upsmon is not signed in to the NUT server of this UPS',
        sign_in_unclear: 'Other systems are signed in to the NUT server of this UPS, but not the address of this node',
        role_primary: 'This node is set up as the primary: it waits for the others and switches the UPS off',
        role_secondary: 'This node is set up as a secondary of a UPS on another system',
        should_be_primary: 'The UPS is connected to this node, but upsmon is only a secondary',
        should_be_secondary: 'The UPS is connected to another system, but upsmon is the primary here',
        battery_enough: 'The battery lasts long enough after the low battery signal',
        battery_estimate: 'The battery probably lasts long enough, but the UPS does not report the time left at low battery',
        battery_short: 'The battery may be empty before the shutdown is complete',
        battery_unknown: 'The UPS does not report how long the battery lasts after the low battery signal',
        guests_unknown: 'The guests and the HA settings of this node cannot be read',
        guests_locked: 'Locked guests are not shut down',
        duration_ok: 'Longest time to shut down the node with its running guests',
        duration_long: 'The shutdown may take longer than 30 minutes. The system then switches the node off at once',
        ha_none: 'No running guest is managed by HA',
        ha_stops: 'HA stops its guests and no other node starts them again',
        ha_restarts: 'Other nodes start the HA guests of this node again, even if they lose power as well',
        ha_migrates: 'HA moves its guests to other nodes first. If none can take them, the shutdown waits',
        ha_frozen: 'HA is disarmed with "freeze", so nothing shuts its guests down',
    };
    const REMEDIES = {
        upsmon_missing: 'Install nut-client and set up /etc/nut/upsmon.conf',
        upsmon_stopped: 'Set MODE in /etc/nut/nut.conf, then run: systemctl enable --now nut.target nut-monitor',
        upsmon_not_at_boot: 'Run: systemctl enable nut.target nut-monitor',
        settings_changed: 'Run: systemctl restart nut-monitor',
        no_shutdown_command: 'Set SHUTDOWNCMD in /etc/nut/upsmon.conf',
        command_missing: 'Correct the path of the program in SHUTDOWNCMD in /etc/nut/upsmon.conf',
        command_unverified: 'Try the command when the node may go down, or use: /sbin/shutdown -h +0',
        supplies_too_few: 'Lower MINSUPPLIES in /etc/nut/upsmon.conf, or correct the power values of the MONITOR lines',
        never_shuts_down: 'Set MINSUPPLIES in /etc/nut/upsmon.conf to 1 or more',
        no_monitor: 'Add a MONITOR line with a power value of 1 or more to /etc/nut/upsmon.conf',
        ups_not_watched: 'If this UPS powers the node, add a MONITOR line for it to /etc/nut/upsmon.conf',
        ups_no_answer: 'Check the driver and the NUT server of this UPS',
        not_signed_in: 'Compare the user and the password in /etc/nut/upsmon.conf with upsd.users on the NUT server',
        sign_in_unclear: 'Compare the user and the password in /etc/nut/upsmon.conf with upsd.users on the NUT server. With address translation (NAT) look for "Login on UPS" in the journal of nut-monitor',
        should_be_primary: 'Change secondary to primary in the MONITOR line and in upsd.users',
        should_be_secondary: 'Change primary to secondary in the MONITOR line and in upsd.users',
        battery_estimate: 'Set ignorelb and override.battery.runtime.low in /etc/nut/ups.conf on the NUT server to the time needed or more',
        battery_short: 'Set ignorelb and override.battery.runtime.low in /etc/nut/ups.conf on the NUT server to the time needed or more, or shorten the shutdown timeouts of the guests',
        battery_unknown: 'Set ignorelb and override.battery.runtime.low in /etc/nut/ups.conf on the NUT server, if the UPS reports the time left',
        guests_locked: 'Wait for the running task, or remove a lock that was left behind: qm unlock ID, pct unlock ID',
        duration_long: 'Shorten the shutdown timeouts of the guests under Options, Start/Shutdown order',
        ha_restarts: 'If the whole cluster depends on the UPS, set the HA shutdown policy to freeze under Datacenter, Options',
        ha_migrates: 'Set the HA shutdown policy to freeze under Datacenter, Options',
        ha_frozen: 'Run: ha-manager crm-command arm-ha',
    };
    // The states of one answer: the word and the colour of the summary.
    const RATINGS = {ok: 'Ready', warning: 'Please check', fail: 'Must be fixed', unknown: 'Not known'};
    const VERDICTS = {
        ready: ['success', 'No problem found in the shutdown settings. A real shutdown was not tested'],
        attention: ['warning', 'Some answers need a look before you rely on the shutdown'],
        not_ready: ['error', 'This node is not ready to be shut down in a power cut'],
    };

    // Check the answers of the node. Anything unexpected gives null.
    root.upsShutdownReport = function (data, node) {
        const amounts = ['seconds', 'needed_seconds', 'available_seconds', 'guests', 'others', 'supplies', 'spare'];
        const ok = data && data.schema === 'ups-shutdown-v1' && data.node === node &&
            Object.hasOwn(VERDICTS, data.result) && Number.isFinite(Date.parse(data.checked_at)) &&
            Array.isArray(data.checks) && data.checks.length && data.checks.length <= MAX_CHECKS &&
            data.checks.every(row => row && typeof row.code === 'string' && Object.hasOwn(RATINGS, row.state) &&
                (row.ups === undefined || (typeof row.ups === 'string' && NAME.test(row.ups))) &&
                amounts.every(key => row[key] === undefined || (Number.isFinite(row[key]) && row[key] >= 0)));
        return ok ? data : null;
    };

    // One row of the table. The numbers follow the words. Times are given
    // in seconds, as they have to be entered in /etc/nut/ups.conf.
    function shutdownRow(row, t) {
        const time = value => value + '\u00a0' + t('s');
        const numbers = [['seconds', 'Time', time], ['available_seconds', 'Time left at low battery', time],
            ['needed_seconds', 'Time needed', time], ['guests', 'Guests', String],
            ['others', 'Other systems signed in', String], ['supplies', 'UPSes', String],
            ['spare', 'May fail at the same time', String],
        ].filter(([key]) => row[key] !== undefined).map(([key, label, format]) => t(label) + ': ' + format(row[key]));
        const known = Object.hasOwn(ANSWERS, row.code);
        return {
            state: t(RATINGS[row.state]), about: row.ups || t('Node'),
            answer: [known ? t(ANSWERS[row.code]) : row.code, ...numbers].join(' · '),
            remedy: Object.hasOwn(REMEDIES, row.code) ? t(REMEDIES[row.code]) : '',
        };
    }

    // The tab with the shutdown check. "report" is undefined until the node
    // has answered and null if it gave no usable answer.
    root.upsShutdownTab = function (report, t, encode) {
        let [kind, text] = ['info', 'The shutdown settings are being checked'];
        if (report === null) {[kind, text] = ['warning', 'The shutdown check gave no answer on this node'];}
        if (report) {[kind, text] = VERDICTS[report.result];}
        const lines = report ? [t('Last check') + ': ' + localTime(report.checked_at),
            t('This is a check of settings and worst case times. Nothing is changed. Try a real shutdown before you rely on it.')] : [];
        return {...grid(t('Shutdown'), {
            state: t('State'), about: t('Concerns'), answer: t('Result'), remedy: t('What to do'),
        }, (report ? report.checks : []).map(row => shutdownRow(row, t)), encode, t),
        itemId: 'upsShutdown', dockedItems: [{xtype: 'component', itemId: 'upsShutdownSummary', dock: 'top',
            padding: 12, html: '<div role="status" class="pvetk-suite-status pvetk-suite-status-' + kind +
                '"><b style="font-weight:600">' + encode(t(text)) + '</b></div>' +
                lines.map(line => '<div style="margin-top:8px">' + encode(line) + '</div>').join('')}]};
    };

    // The caller provides the Toolkit translator and Ext.String.htmlEncode.
    // historyOnly keeps the charts and tables but blanks every current
    // value, for a report whose newest reading is no longer recent.
    // Reports without "outages", such as saved ones, get no tab for them.
    root.upsHistoryView = function (report, translate, encode, historyOnly = false) {
        validate(report);
        const t = translate;
        const rows = report.samples.map(row => historyRow(row, t)).reverse();
        const overview = overviewRows(report, historyOnly, t);
        return {xtype: 'tabpanel', activeTab: 0, items: [
            {...grid(t('Overview'), {name: t('Field'), value: t('Value')}, overview, encode, t),
                dockedItems: [summary(report, historyOnly, t, encode)]},
            grid(t('History'), {
                time: t('Time'), mode: t('Power state'), details: t('Details'),
                charge: t('Charge, %'), load: t('Load, %'), runtime: t('Battery time left'),
                input: t('Input, V'), output: t('Output, V'),
            }, rows, encode, t, {runtime: value => duration(value, t)}),
            grid(t('Events'), {time: t('Time'), events: t('Event')},
                rows.filter(row => row.events), encode, t),
            ...(report.outages === undefined ? [] : [outageTab(report.outages, t, encode)]),
        ]};
    };

    // Only repaint the tabs supplied by this reading. The charts and
    // shutdown check have their own requests and keep their keyboard focus.
    function repaint(view, config) {
        config.items.forEach((item, index) => paint(view.items.items[index], item));
    }

    function paint(tab, config) {
        tab.getStore().loadData(config.store.data);
        for (const {itemId, html} of config.dockedItems || []) {
            const component = tab.down('#' + itemId);
            if (itemId.startsWith('upsTrendCharts-')) {updateCharts(component, html);}
            else {component.update(html);}
        }
    }

    // Decide how a report may be shown on this node and device:
    // null refuses it (wrong node or device, a newest sample in the
    // future, or a recent flag that the samples contradict). Otherwise
    // the result says whether the newest reading is current ("live") and
    // until when ("deadline"). A newest reading that is 180 seconds old
    // or more, or that the node no longer calls recent, is history only:
    // charts and tables stay, every current value is blank.
    // An unavailable poll can be recent. Its charts remain historical and
    // the measurement cards must never reuse values from a previous poll.
    function liveState(report, node, device) {
        if (report.node !== node || report.samples.length > MAX_SAMPLES ||
            report.samples[0].source !== 'nut:' + device) {return null;}
        const latest = report.samples.at(-1);
        // A withheld reading is shown as history only, never as recent.
        const usable = latest.snapshot !== null && !withheld(report);
        if (report.recent_sample && !usable) {return null;}
        const stamp = Date.parse(latest.time);
        const age = Date.now() - stamp;
        if (age < 0) {return null;}
        const deadline = stamp + STALE_MS;
        const live = age < STALE_MS && report.recent_sample === usable;
        return {live, deadline: live ? deadline : null};
    }

    // Clear the old node's data before reading another device. A refresh
    // with "keep" leaves the report of the same device in place until the
    // new one has arrived, so the page does not flicker.
    root.upsHistoryController = function (read, display, translate, encode) {
        let generation = 0;
        let expiry;
        let shown = false;

        function show(view) {
            if (expiry !== undefined) {root.clearTimeout(expiry);}
            expiry = undefined;
            shown = view !== null;
            display(view);
        }

        // When the newest reading gets too old, keep the same report as
        // history only. A newer request or clear() cancels this.
        function expire(requested, deadline, report) {
            if (requested !== generation) {return;}
            const remaining = deadline - Date.now();
            if (remaining <= 0) {
                show(root.upsHistoryView(report, translate, encode, true));
            } else {
                expiry = root.setTimeout(
                    () => expire(requested, deadline, report), remaining);
            }
        }

        function clear() {
            generation += 1;
            show(null);
        }

        async function refresh(node, device, keep = false) {
            if (!keep) {clear();}
            const requested = generation;
            try {
                const report = await read(node, device);
                if (requested !== generation) {return false;}
                const state = liveState(report, node, device);
                if (!state) {
                    clear();
                    return false;
                }
                const view = root.upsHistoryView(report, translate, encode, !state.live);
                // The collector checks the UPS for a moment every minute.
                // Keep the page as it is until that short check is over.
                if (shown && report.owner_state === 'check_running') {return true;}
                show(view);
                if (state.live) {expire(requested, state.deadline, report);}
                return true;
            } catch {
                if (requested === generation) {clear();}
                return false;
            }
        }
        return {clear, refresh};
    };

    // Why a node gave no data, by HTTP status.
    const REFUSALS = {
        400: 'The UPS package on this node is older and gives no summary',
        403: 'You have no permission to read this node',
        501: 'The UPS package is not installed on this node',
    };

    // Name the reason of a failed request. Core knows the timeouts.
    function refusal(suite, response) {
        const {reason, text} = suite.failure(response);
        return REFUSALS[suite.apiStatus(response)] ||
            (['timeout', 'unreachable'].includes(reason) ? text : null);
    }

    function request(suite, node, params = {}, timeout = 10000) {
        return new Promise((resolve, reject) => {
            suite.api(node, 'ups', 'GET', params, resolve, reject, timeout);
        });
    }

    // Read the history and the power cuts of one UPS at the same time. The
    // history is still shown when only the power cuts cannot be read.
    async function readDevice(suite, node, device) {
        const [report, log] = await Promise.all([
            request(suite, node, {device}),
            request(suite, node, {device, report: 'outages'}).catch(() => null),
        ]);
        return {...report, outages: root.upsOutageLog(log, node, device)};
    }

    // Readable labels for the device states the node reports.
    const STATES = {
        ok: 'readable', busy: 'in use', unreadable: 'damaged or unknown format',
        not_checked: 'not checked in time',
    };

    // Older nodes send no "states". Newer ones name every device once,
    // and the names marked "ok" must be exactly the readable devices.
    function unavailableStates(data, names, skipped) {
        if (data.states === undefined) {return null;}
        const rows = data.states;
        if (!Array.isArray(rows) || rows.length !== names.length + skipped ||
            new Set(rows.map(row => row?.device)).size !== rows.length ||
            rows.some(row => typeof row?.device !== 'string' || !NAME.test(row.device) ||
                !Object.hasOwn(STATES, row.state)) ||
            rows.filter(row => row.state === 'ok').map(row => row.device).sort().join('\n') !==
                [...names].sort().join('\n')) {
            throw new Error('Invalid device states');
        }
        return rows.filter(row => row.state !== 'ok');
    }

    // Check the device list. "unavailable" counts devices whose history
    // cannot be read now, so an empty node and unreadable histories get
    // different messages.
    root.upsDeviceInventory = function (data, node) {
        const names = data.devices;
        const skipped = data.unavailable;
        if (data.schema !== 'ups-devices-v1' || data.node !== node ||
            !Array.isArray(names) || names.length > MAX_DEVICES || new Set(names).size !== names.length ||
            names.some(name => typeof name !== 'string' || !NAME.test(name)) ||
            !Number.isInteger(skipped) || skipped < 0 || names.length + skipped > MAX_DEVICES) {
            throw new Error('Invalid device inventory');
        }
        const problems = unavailableStates(data, names, skipped);
        let message = '';
        if (!names.length) {
            message = skipped ? 'The saved UPS histories cannot be read' :
                'No UPS is enrolled on this node. The README of the pve-toolkit-ups package shows how to add one.';
        }
        return {names, message, skipped, problems};
    };

    // Name each unavailable device and why, or only the count from an
    // older node that does not report states.
    root.upsUnavailableText = function (skipped, problems, t) {
        if (!skipped) {return '';}
        const label = t('Histories that cannot be read') + ': ';
        if (!problems) {return label + skipped;}
        return label + problems.map(row => row.device + ' (' + t(STATES[row.state]) + ')')
            .join(', ');
    };

    // Clear the previous count before a request that may be denied.
    function resetDevices(picker, notice) {
        notice.setText('');
        picker.setDisabled(true);
        picker.clearValue();
        picker.getStore().removeAll();
    }

    // Keep readable devices selectable even if other histories are missing.
    // An unchanged list is left alone, so an open drop-down stays open.
    function showDevices(picker, notice, names, text) {
        const store = picker.getStore();
        notice.setText(Ext.String.htmlEncode(text));
        if (store.getRange().map(row => row.get('id')).join('\n') !== names.join('\n')) {
            store.loadData(names.map(id => ({id})));
        }
        picker.setDisabled(false);
    }

    // Read the devices and the chosen history of one node into "body".
    // load(name) starts over with a blank page. tick() is the automatic
    // refresh: it keeps the page until the new data has arrived.
    function session(node, suite, t, body, picker, notice) {
        let generation = 0;
        let preferred;
        let busy = false;
        let view = null;
        let empty = null;
        let checked = 0;
        let answers;
        // The values for the charts of one device, by period.
        let trends = {device: null, asked: 0};
        const checkTab = () => root.upsShutdownTab(answers, t, Ext.String.htmlEncode);
        const trendTab = period => root.upsTrendTab(period, () => trends[period], t, Ext.String.htmlEncode);
        const moreTabs = () => [...Object.keys(TREND_POINTS).map(trendTab), checkTab()];
        function display(config, message = 'No data to show for this UPS', kind = 'info') {
            if (!suite.alive(body)) {return;}
            if (config && view) {
                repaint(view, config);
                return;
            }
            const full = config && {...config, items: [...config.items, ...moreTabs()]};
            empty = null;
            body.removeAll(true);
            const shown = body.add(full || {xtype: 'component', padding: 16,
                html: suite.statusHtml(kind, message)});
            view = config ? shown : null;
        }
        // A node without an own UPS can still be shut down by the NUT
        // server of another one, so the check is shown below the message.
        // A refresh with the same message leaves the page as it is.
        function displayEmpty(message, kind) {
            if (message === empty) {return;}
            controller.clear();
            if (!suite.alive(body)) {return;}
            empty = message;
            body.removeAll(true);
            body.add({xtype: 'container', layout: {type: 'vbox', align: 'stretch'}, items: [
                {xtype: 'component', padding: 16, html: suite.statusHtml(kind, message)},
                {...checkTab(), flex: 1}]});
        }
        // Run the shutdown check on its own, so a slow one never delays
        // the readings. "checked" is the time of the last start.
        async function check() {
            const started = checked = Date.now();
            const found = await request(suite, node, {report: 'shutdown'}, 20000)
                .then(data => root.upsShutdownReport(data, node), () => null);
            if (started !== checked) {return;}
            answers = found;
            const tab = suite.alive(body) && body.down('#upsShutdown');
            if (tab) {paint(tab, checkTab());}
        }
        // Read the values for the charts on their own, too. They change once
        // an hour, so they are read as rarely as the shutdown check.
        function readTrends(device) {
            if (device === trends.device && Date.now() - trends.asked < CHECK_MS) {return;}
            const mine = {...(device === trends.device ? trends : {}), device, asked: Date.now()};
            trends = mine;
            for (const period of Object.keys(TREND_POINTS)) {
                request(suite, node, {device, report: period})
                    .then(data => root.upsTrendReport(data, node, device, period), () => null)
                    .then(found => {
                        if (trends !== mine) {return;}
                        trends[period] = found;
                        const tab = suite.alive(body) && body.down('#upsTrend-' + period);
                        if (tab) {paint(tab, trendTab(period));}
                    });
            }
        }
        const controller = root.upsHistoryController(
            (host, name) => readDevice(suite, host, name), display, t, Ext.String.htmlEncode);
        function blank(message, kind) {
            controller.clear();
            display(null, message, kind);
        }
        async function update(ticket, keep) {
            const data = await request(suite, node);
            const {names, message, skipped, problems} = root.upsDeviceInventory(data, node);
            if (ticket !== generation || !suite.alive(body)) {return;}
            const text = root.upsUnavailableText(skipped, problems, t);
            if (message) {
                resetDevices(picker, notice);
                notice.setText(Ext.String.htmlEncode(text));
                displayEmpty(message, skipped ? 'warning' : 'info');
                return;
            }
            showDevices(picker, notice, names, text);
            if (!preferred) {preferred = names[0];}
            if (!names.includes(preferred)) {
                blank('This UPS is not available now. Select another one.', 'warning');
                return;
            }
            picker.setValue(preferred);
            readTrends(preferred);
            await controller.refresh(node, preferred, keep);
        }
        async function load(name, keep = false) {
            const ticket = ++generation;
            if (name) {preferred = name;}
            busy = true;
            if (!keep) {trends.asked = 0;}
            if (!keep || Date.now() - checked >= CHECK_MS) {check();}
            if (!keep) {
                controller.clear();
                resetDevices(picker, notice);
                body.setLoading(true);
            }
            try {
                await update(ticket, keep);
            } catch (response) {
                if (ticket === generation && suite.alive(body)) {
                    resetDevices(picker, notice);
                    blank(refusal(suite, response) ||
                        'No answer: the node cannot be reached, access is denied or the UPS package was removed.',
                    suite.failure(response).kind);
                }
            } finally {
                if (ticket === generation) {
                    busy = false;
                    if (suite.alive(body)) {body.setLoading(false);}
                }
            }
        }
        function tick() {
            // Do not ask for a page nobody sees or while a request runs.
            if (!busy && !root.document?.hidden) {load(null, true);}
        }
        return {load, tick, close() {generation++; controller.clear();}};
    }

    // Build the node tab. Core destroys it when another tab is opened,
    // which also ends the automatic refresh.
    function create(node, suite, t) {
        const picker = Ext.create('Ext.form.field.ComboBox', {
            fieldLabel: t('UPS'), labelWidth: 35, width: 235,
            queryMode: 'local', editable: false, forceSelection: true,
            store: {fields: ['id'], data: []}, valueField: 'id', displayField: 'id',
        });
        const body = Ext.create('Ext.panel.Panel', {layout: 'fit', border: false});
        const notice = Ext.create('Ext.toolbar.TextItem', {text: ''});
        const ui = session(node, suite, t, body, picker, notice);
        let timer;
        picker.on('select', () => ui.load(picker.getValue()));
        return Ext.create('Ext.panel.Panel', {
            layout: 'fit', border: false, items: [body],
            tbar: [picker, {text: t('Refresh'), iconCls: 'fa fa-refresh',
                handler: () => ui.load(picker.getValue())}, notice, '->',
            {xtype: 'tbtext', text: Ext.String.htmlEncode(t('Updates automatically'))}],
            listeners: {
                afterrender() {
                    ui.load(null);
                    timer = root.setInterval(ui.tick, REFRESH_MS);
                },
                beforedestroy() {
                    root.clearInterval(timer);
                    ui.close();
                },
            },
        });
    }

    // The page of the Datacenter: the UPSes of all nodes and which nodes
    // they power. Every node is asked for a short summary of its own.
    const CLUSTER_REFRESH_MS = 30000;
    // The open page checks this often whether a refresh is due and whether
    // a shown reading has become too old.
    const CLUSTER_TICK_MS = 5000;
    // Smallest width of each column. Free width is shared in the same ratio:
    // ExtJS makes a table too wide if a share is less than the smallest width.
    // Both tables fit next to the menus of PVE in a window of 1280 pixels.
    const CLUSTER_WIDTHS = {
        ups: 80, place: 100, state: 155, charge: 85, runtime: 85, powers: 110,
        node: 100, powered: 180, service: 320,
    };

    function oneReading(report, node, device) {
        try {
            validate(report);
            return report.samples.length === 1 && report.node === node &&
                report.samples[0].source === 'nut:' + device;
        } catch {
            return false;
        }
    }

    // Check the summary of one node. Anything unexpected gives null.
    root.upsSummaryReport = function (data, node) {
        const text = value => typeof value === 'string' && value.length > 0 && value.length < 256;
        const name = value => text(value) && NAME.test(value);
        // Older nodes do not send how much each UPS counts for upsmon.
        const optional = (value, least) => value == null || Number.isInteger(value) && value >= least;
        const ok = data && data.schema === 'ups-summary-v1' && data.node === node && text(data.service) &&
            Array.isArray(data.devices) && data.devices.length <= MAX_DEVICES &&
            data.devices.every(row => row && name(row.device) && Object.hasOwn(STATES, row.state) &&
                (row.state === 'ok' ? oneReading(row.report, node, row.device) : row.report === null)) &&
            Array.isArray(data.powered_by) && data.powered_by.length <= MAX_DEVICES &&
            optional(data.minimum_supplies, 0) &&
            data.powered_by.every(row => row && name(row.ups) && optional(row.power, 1) &&
                (row.port === null || Number.isInteger(row.port) && row.port >= 0 && row.port < 100000) &&
                (row.node === null ? text(row.host) : text(row.node) && row.host === null));
        if (!ok) {return null;}
        // Duplicate rows must not overwrite a critical reading or duplicate
        // the power dependency of a node in the cluster tables.
        const devices = new Set(data.devices.map(row => row.device));
        const sources = new Set(data.powered_by.map(row =>
            JSON.stringify([row.ups, row.node, row.host, row.port])));
        return devices.size === data.devices.length &&
            sources.size === data.powered_by.length ? data : null;
    };

    // The state of one enrolled UPS in one line and its current values.
    function unitReading(device, node, t) {
        if (device.state !== 'ok') {
            return {kind: 'warning', state: t('The saved readings cannot be read') + ': ' + t(STATES[device.state])};
        }
        const {report} = device;
        const [latest] = report.samples;
        let reason = null;
        if (withheld(report)) {
            reason = withheldLabel(report, t);
        } else if (!liveState(report, node, device.device)?.live) {
            reason = t(collectionStopped(report) ? 'Collection has stopped' : 'No recent reading');
        }
        const {kind, text} = headline(report, reason, t);
        const values = reason === null && latest.snapshot || {};
        return {kind, state: text, mode: values.mode, calibrating: values.flags?.includes('CAL'), charge: values.charge_percent, runtime: values.runtime_seconds};
    }

    // Where a UPS is connected. The port is only shown if it is unusual.
    function placeName({node, host, port}) {
        const place = node || host;
        return port === null ? place : (place.includes(':') ? '[' + place + ']' : place) + ':' + port;
    }

    // The settings only tell what should happen when a UPS fails. It is true
    // now if upsmon runs with these settings and the UPSes supply power.
    const WITH_SETTINGS = ['upsmon_running', 'upsmon_not_at_boot'];

    function sourceId({ups, node, host, port}) {
        return JSON.stringify([ups, node, host, port]);
    }

    // Tell whether the settings of upsmon keep the node running if this UPS
    // fails, because its other UPSes are enough. null means not known.
    function runsWithout(report, source) {
        if (!report.minimum_supplies || report.powered_by.some(row => row.power == null)) {return null;}
        const total = report.powered_by.reduce((sum, row) => sum + row.power, 0);
        return total - source.power >= report.minimum_supplies;
    }

    // Tell the same for this moment: only the other UPSes with a current
    // reading on mains power count. "works" tells which ones have it.
    function confirmedWithout(report, source, works) {
        const total = report.powered_by.filter(row => row !== source && works(row))
            .reduce((sum, row) => sum + row.power, 0);
        return WITH_SETTINGS.includes(report.service) && total >= report.minimum_supplies;
    }

    // Name the nodes that a UPS powers. The list may be incomplete while
    // some nodes do not answer.
    function poweredNodes(powers, answers, works, t) {
        const names = powers.map(({report, source}) => !runsWithout(report, source) ? report.node :
            report.node + ' (' + t('runs on without it by its settings') +
                (confirmedWithout(report, source, works) ? '' : ', ' + t('not confirmed now')) + ')');
        const text = names.join(', ') || t('No node known');
        return answers.every(answer => answer.report) ? text : text + '; ' + t('not all nodes answered');
    }

    // One row for each UPS. A UPS is known by its name and by the NUT server
    // it is connected to, so all nodes that name it lead to the same row.
    // The saved readings always come from the usual port of a node.
    function unitRows(answers, t) {
        const rows = new Map();
        const reports = new Map(answers.map(answer => [answer.node, answer]));
        function unit({ups, node, host, port}) {
            const id = sourceId({ups, node, host, port});
            const owner = reports.get(node);
            const place = placeName({node, host, port});
            if (!rows.has(id)) {
                rows.set(id, {id, ups, place: node ? place : t('Other system') + ': ' + place, powers: [],
                    kind: 'info', state: owner?.problem ? t(owner.problem) : t('No readings are collected'),
                    open: owner?.report ? node : null});
            }
            return rows.get(id);
        }
        for (const {node, report} of answers.filter(answer => answer.report)) {
            for (const device of report.devices) {
                Object.assign(unit({ups: device.device, node, host: null, port: null}), unitReading(device, node, t));
            }
            for (const source of report.powered_by) {
                unit(source).powers.push({report, source});
            }
        }
        const works = source => rows.get(sourceId(source)).mode === 'online';
        return [...rows.values()].map(row => ({...row, powers: poweredNodes(row.powers, answers, works, t)}));
    }

    // What the settings allow when one of several UPSes of a node fails, and
    // what keeps this from being confirmed now.
    function supplyHint(report, works, t) {
        const sources = report.powered_by;
        const spare = sources.map(row => runsWithout(report, row));
        if (sources.length < 2 || spare.includes(null)) {return '';}
        const unclear = [...(WITH_SETTINGS.includes(report.service) ? [] : ['upsmon']),
            ...sources.filter(row => !works(row)).map(row => row.ups)];
        return ': ' + t(spare.every(Boolean) ? 'by the settings any one of them may fail' :
            'by the settings not every one of them may fail') +
            (unclear.length ? '; ' + t('not confirmed now') + ': ' + unclear.join(', ') : '');
    }

    // One row for each node: its UPSes, and whether upsmon runs there.
    // "works" tells whether a UPS has a current reading on mains power.
    function nodeRow({node, report, problem}, t, works = () => false) {
        if (!report) {return {id: node, node, kind: 'muted', service: t(problem), open: null};}
        const code = report.service;
        const sources = report.powered_by;
        return {
            id: node, node, open: node,
            kind: {upsmon_running: 'success', upsmon_unknown: 'muted'}[code] || 'warning',
            service: Object.hasOwn(ANSWERS, code) ? t(ANSWERS[code]) : code,
            powered: sources.map(row => row.ups + ' (' + placeName(row) + ')').join(', ') + supplyHint(report, works, t) ||
                t('No UPS known'),
        };
    }

    // The line above the tables. It is only green if all data is there, no
    // UPS has a problem and upsmon runs on every node. A node without a UPS
    // may be meant to be so, so that alone is not a warning.
    function clusterStatus(units, nodes, answers, t) {
        const answered = answers.every(answer => answer.report);
        const problems = units.filter(row => ['warning', 'error'].includes(row.kind));
        const texts = problems.map(row => row.ups + ' (' + row.place + '): ' + row.state);
        const failing = nodes.filter((row, i) => row.kind === 'warning' && answers[i].report.powered_by.length);
        if (failing.length) {
            texts.push(t('The shutdown by NUT needs attention on') + ': ' + failing.map(row => row.node).join(', '));
        }
        if (texts.length) {
            return {kind: problems.some(row => row.kind === 'error') ? 'error' : 'warning', text: texts.join('; ')};
        }
        if (!units.length) {
            return {kind: 'info', text: t(answered ?
                'No UPS is known in this cluster. The README of the pve-toolkit-ups package shows how to add one.' :
                'No UPS is known, but some nodes gave no answer')};
        }
        if (!answered || [...units, ...nodes].some(row => ['info', 'muted'].includes(row.kind))) {
            return {kind: 'info', text: t('No UPS reports a problem, but some data is missing')};
        }
        return nodes.every(row => row.kind === 'success') ?
            {kind: 'success', text: t('Every UPS is on mains power, and upsmon runs on every node')} :
            {kind: 'info', text: t('No UPS reports a problem, but NUT does not shut down every node')};
    }

    // "answers" holds {node, report, problem} for each node of the cluster.
    // Without a report, "problem" says why there is none.
    root.upsClusterRows = function (answers, t) {
        const units = unitRows(answers, t);
        const online = new Set(units.filter(row => row.mode === 'online').map(row => row.id));
        const nodes = answers.map(answer => nodeRow(answer, t, source => online.has(sourceId(source))));
        return {units, nodes, status: clusterStatus(units, nodes, answers, t)};
    };

    // Open the UPS page of a node. Its menu has the entry from the start
    // only if the packages of the node are known, so they are read first.
    function openNode(suite, node) {
        const open = () => suite.openPage({select: 'node/' + node, tab: 'pve-toolkit-ups'});
        if (node) {suite.loadInventory(node, open, open);}
    }

    // A table of this page. The column "marked" gets the icon of the row.
    function clusterGrid(id, title, fields, marked, suite, t, formats) {
        const encode = Ext.String.htmlEncode;
        const config = grid(title, fields, [], encode, t, formats);
        for (const column of config.columns) {
            column.flex = column.minWidth = CLUSTER_WIDTHS[column.dataIndex];
            const write = column.renderer;
            column.renderer = (value, meta, record) => {
                // Break a long name instead of cutting it off.
                meta.tdStyle = 'overflow-wrap:anywhere';
                return column.dataIndex !== marked ? write(value) : '<span class="pvetk-state pvetk-state-' +
                    record.get('kind') + '" style="white-space:normal">' + write(value) + '</span>';
            };
        }
        config.columns.push({xtype: 'actioncolumn', width: 40, align: 'center', menuDisabled: true, items: [{
            iconCls: 'fa fa-chevron-right', tooltip: t('Open the page of this node'),
            isActionDisabled: (view, row, col, item, record) => !record.get('open'),
            handler: (view, row, col, item, event, record) => openNode(suite, record.get('open')),
        }]});
        return {...config, itemId: id, flex: 1, store: {fields: ['id', 'kind', 'open', ...Object.keys(fields)], data: []},
            viewConfig: {preserveScrollOnRefresh: true, deferEmptyText: false, emptyText: encode(t('No data'))},
            listeners: {itemdblclick: (view, record) => openNode(suite, record.get('open'))}};
    }

    // Before every reading the collector checks the UPS for a moment.
    function checkRunning(row) {
        return row.state === 'busy' || row.report?.owner_state === 'check_running';
    }

    // Keep the reading from before while the collector checks the UPS. It
    // still becomes too old in time.
    function keepReadings(report, before) {
        return {...report, devices: report.devices.map(row => checkRunning(row) &&
            before?.devices.find(old => old.device === row.device) || row)};
    }

    // Ask one node for its summary. Never fails: "problem" says what is wrong.
    async function askNode(suite, {node, status}, before) {
        let problem = {offline: 'Node is offline', online: null}[status];
        if (problem === undefined) {problem = 'Node status is unknown';}
        if (problem) {return {node, report: null, problem};}
        try {
            const report = root.upsSummaryReport(await request(suite, node, {report: 'summary'}), node);
            if (report) {return {node, report: keepReadings(report, before), problem: null};}
        } catch (response) {
            problem = refusal(suite, response);
        }
        return {node, report: null, problem: problem || 'The node gives no usable answer'};
    }

    // The check of the collector takes less than half a second.
    const CHECK_WAIT_MS = 1500;

    // Each request owns a distinct entry. Replacing or deleting the entry
    // invalidates an older response and any retry still waiting on its timer.
    const overviewAnswers = new Map();

    // Ask for the summary of a node for the overview. A new page has no
    // earlier reading, so it waits once for the check of the collector.
    async function overviewReport(suite, node) {
        const entry = {report: overviewAnswers.get(node)?.report};
        overviewAnswers.set(node, entry);
        function checkCurrent() {
            if (overviewAnswers.get(node) !== entry) {throw new Error('UPS overview request superseded');}
        }
        async function read() {
            const data = await request(suite, node, {report: 'summary'});
            checkCurrent();
            const answer = root.upsSummaryReport(data, node);
            if (!answer) {throw new Error('Invalid server response');}
            return keepReadings(answer, entry.report);
        }
        try {
            let report = await read();
            if (report.devices.some(checkRunning)) {
                await new Promise(resolve => {root.setTimeout(resolve, CHECK_WAIT_MS);});
                checkCurrent();
                report = await read();
            }
            checkCurrent();
            entry.report = report;
            return report;
        } catch (error) {
            // A late failure must not erase a newer reading.
            if (overviewAnswers.get(node) === entry) {overviewAnswers.delete(node);}
            throw error;
        }
    }

    // The overview calls this for a node that it could not ask.
    function forgetNode(node) {
        overviewAnswers.delete(node);
    }

    // What the overview of the Toolkit lists about the UPSes of one node:
    // {severity, object, message, advice}. A refused request is passed on.
    async function nodeProblems(suite, node, t) {
        const report = await overviewReport(suite, node);
        const answer = {node, report, problem: null};
        const look = t('Look at the page Power Management of the node');
        const mains = t('Check the mains power. If it does not return soon, shut down the guests');
        // A battery test also runs on battery, but the mains power is there.
        // A low battery or an announced shutdown is urgent in any case.
        const powerCut = row => row.mode === 'battery' && (!row.calibrating || row.kind === 'error');
        const rows = unitRows([answer], t).filter(row => ['warning', 'error'].includes(row.kind)).map(row => ({
            severity: row.kind === 'error' ? 'critical' : 'warning', object: t('UPS') + ' ' + row.ups, message: row.state,
            advice: powerCut(row) ? mains : look,
        }));
        // Without a UPS that powers the node, upsmon may be off on purpose.
        const {kind, service} = nodeRow(answer, t);
        if (report.powered_by.length && ['warning', 'muted'].includes(kind)) {
            const remedy = REMEDIES[report.service];
            rows.push({severity: 'warning', object: null, message: service, advice: remedy ? t(remedy) : look});
        }
        return rows;
    }

    async function askCluster(suite, before) {
        const nodes = await new Promise((resolve, reject) => {
            suite.loadClusterNodeStates(states => resolve(Object.values(states)), reject, true);
        });
        nodes.sort((a, b) => a.node.localeCompare(b.node));
        const last = node => before.find(answer => answer.node === node)?.report;
        return new Promise(resolve => {
            suite.mapLimit(nodes, (row, done) => {askNode(suite, row, last(row.node)).then(done);}, resolve);
        });
    }

    // Build a new object from counts only. Even status text can contain
    // names and addresses. Count shared sources once, as in the table.
    function clusterCounts(answers, finished) {
        const units = unitRows(answers, String);
        const modes = ['online', 'battery', 'bypass', 'off', 'unknown'];
        const answered = answers.filter(row => row.report);
        const count = match => units.filter(match).length;
        return {
            schema: 'ups-cluster-counts-v1',
            refreshed_at: new Date(finished).toISOString(),
            nodes: {
                total: answers.length,
                answered: answered.length,
                upsmon_running: answered.filter(row => row.report.service === 'upsmon_running').length,
            },
            sources: {
                total: units.length,
                ...Object.fromEntries(modes.map(mode => [mode, count(row => row.mode === mode)])),
                unavailable: count(row => !modes.includes(row.mode)),
                warning: count(row => row.kind === 'warning'),
                critical: count(row => row.kind === 'error'),
            },
        };
    }

    // A new charge value must not repeat the status announcement or
    // disturb the selection in the nodes table. Remember successful paints.
    function clusterRenderer(suite, panel) {
        let status;
        const shown = new Map();
        function table(id, rows) {
            const text = JSON.stringify(rows);
            if (shown.get(id) === text) {return;}
            panel.down(id).getStore().loadData(rows);
            shown.set(id, text);
        }
        return rows => {
            if (!suite.alive(panel)) {return;}
            const html = suite.statusHtml(rows.status.kind, rows.status.text);
            if (html !== status) {
                panel.down('#upsClusterStatus').update(html);
                status = html;
            }
            table('#upsClusterUnits', rows.units);
            table('#upsClusterNodes', rows.nodes);
        };
    }

    // Read all nodes and show them in "panel". load() asks the nodes now,
    // tick() only when it is time, and updates readings that became too old.
    function clusterSession(suite, t, panel) {
        let answers = [];
        let running = null;
        let saving = false;
        let finished = 0;
        const show = clusterRenderer(suite, panel);
        const ready = () => answers.some(row => row.report);
        const due = () => Date.now() < finished || Date.now() - finished >= CLUSTER_REFRESH_MS;
        const canSave = () => ready() && suite.alive(panel) && !root.document?.hidden;
        async function refresh() {
            try {
                answers = await askCluster(suite, answers);
                show(root.upsClusterRows(answers, t));
            } catch {
                answers = [];
                show({units: [], nodes: [], status: {kind: 'error', text: t('The nodes of the cluster cannot be read')}});
            }
            finished = Date.now();
            // The button stays as it is while the nodes are read: a button
            // that is switched off loses the keyboard focus.
            if (suite.alive(panel)) {panel.down('#upsClusterDownload').setDisabled(!ready());}
        }
        function load() {
            running = running || refresh().finally(() => {running = null;});
            return running;
        }
        function tick() {
            if (root.document?.hidden) {return;}
            // Also while a slow node is asked: readings grow old meanwhile.
            if (answers.length) {show(root.upsClusterRows(answers, t));}
            if (due()) {load();}
        }
        async function download() {
            if (saving || !canSave()) {return;}
            saving = true;
            try {
                if (running || due()) {await load();}
            } finally {
                saving = false;
            }
            if (!canSave()) {return;}
            suite.downloadText('ups-cluster-summary.json', JSON.stringify(clusterCounts(answers, finished), null, 2));
        }
        return {load, tick, download};
    }

    // Build the page of the Datacenter.
    function createCluster(suite, t) {
        const encode = Ext.String.htmlEncode;
        const units = clusterGrid('upsClusterUnits', t('UPS devices'), {
            ups: t('UPS'), place: t('Connected to'), state: t('State'), charge: t('Charge, %'),
            runtime: t('Time left'), powers: t('Powers nodes'),
        }, 'state', suite, t, {runtime: value => duration(value, t)});
        const nodes = clusterGrid('upsClusterNodes', t('Nodes'), {
            node: t('Node'), powered: t('Powered by'), service: t('Shutdown by NUT'),
        }, 'service', suite, t);
        const panel = Ext.create('Ext.panel.Panel', {
            border: false, layout: {type: 'vbox', align: 'stretch'}, items: [
                {xtype: 'component', itemId: 'upsClusterStatus', margin: '12 12 0 12', maxHeight: 160,
                    ariaRole: 'status', ariaAttributes: {'aria-live': 'polite', 'aria-atomic': 'true'},
                    scrollable: 'y', html: suite.statusHtml('info', 'Loading')},
                {xtype: 'component', margin: 12, html: encode(t('This page only reads. The page "Power Management" of a node shows its history and checks the shutdown settings in detail.'))},
                units, nodes],
            tbar: [{text: t('Refresh'), iconCls: 'fa fa-refresh', handler: () => ui.load()},
                {itemId: 'upsClusterDownload', text: t('Export observation report'), iconCls: 'fa fa-download',
                    tooltip: t('Download JSON'), disabled: true, handler: () => ui.download()}, '->',
                {xtype: 'tbtext', text: encode(t('Updates automatically'))}],
            listeners: {
                afterrender() {
                    ui.load();
                    timer = root.setInterval(ui.tick, CLUSTER_TICK_MS);
                },
                beforedestroy() {root.clearInterval(timer);},
            },
        });
        const ui = clusterSession(suite, t, panel);
        let timer;
        return panel;
    }

    // Core checks that the executing script came from its verified load.
    root.PVEToolkitUPS = {create, createCluster, nodeProblems, forgetNode, integrity: root.document?.currentScript?.integrity};
}(window));
