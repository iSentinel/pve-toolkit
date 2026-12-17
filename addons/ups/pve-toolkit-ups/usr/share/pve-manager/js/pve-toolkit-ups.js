/* UPS history export view and read-only node window. */
(function (root) {
    'use strict';

    // Shared limits. tests/test_ups_limits.py checks that they match the
    // Python helper and the Perl route, so change them in all places.
    const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;
    const MAX_DEVICES = 16;
    const MAX_SAMPLES = 120;
    const KEEP_SAMPLES = 1440;
    // Events after which the chart line must not be joined.
    const BREAKS = ['sampling_gap', 'reboot', 'clock_jump', 'clock_unknown'];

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
        confirmed: 'confirmed',
        unverified: 'not verified (no serial number)',
        unknown: 'unknown (not enrolled or older history)',
        changed: 'a different UPS answered',
        unconfirmed: 'not confirmed',
        check_running: 'check in progress',
    };

    // Name why the newest reading is not shown, from the node's findings.
    function withheldLabel(report, t) {
        const findings = report.diagnostics.findings;
        if (findings.includes('device_changed')) {
            return t('Current reading withheld: a different UPS answered');
        }
        if (findings.includes('owner_check_running')) {
            return t('Current reading withheld: UPS check in progress');
        }
        return t('Current reading withheld: UPS not confirmed');
    }

    function utc(value) {
        return new Date(value).toISOString().slice(0, 19).replace('T', ' ');
    }

    // Keep the horizontal distance proportional to elapsed time.
    // A missing sample must leave a visible break in the line.
    function trend(rows, field, unit, encode) {
        const values = rows.map(row => row.snapshot?.[field]);
        const known = values.filter(value => Number.isFinite(value) && value >= 0);
        if (!known.length) {return '—';}
        const top = Math.max(unit === '%' ? 100 : 1, ...known);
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
            const move = previous === null || stamp - previous > 180000 ||
                row.events.some(event => BREAKS.includes(event));
            points.push((move ? 'M' : 'L') + x.toFixed(3) + ',' + y.toFixed(2));
            if (move) {points.push('l0.01,0');}
            previous = stamp;
        });
        const label = encode(Math.min(...known) + ' – ' + Math.max(...known) + ' ' + unit);
        return '<svg width="100%" height="68" viewBox="0 0 200 64" ' +
            'preserveAspectRatio="none" aria-hidden="true">' +
            '<path d="M3 3H197 M3 32H197 M3 61H197" stroke="currentColor" opacity=".14"/>' +
            '<path fill="none" stroke="Highlight" stroke-width="2" stroke-linecap="round" ' +
            'vector-effect="non-scaling-stroke" d="' + points.join(' ') + '"/></svg>' + label;
    }

    function pollLabel(row, t) {
        if (row.snapshot) {return t('Last reading');}
        switch (row.error) {
            case 'driver_disconnected': return t('UPS driver disconnected');
            case 'driver_starting': return t('UPS driver starting');
            case 'driver_stale': return t('UPS driver data stale');
            default: return t('UPS reading unavailable');
        }
    }

    // Say why the current values are blank, or return null when the
    // newest reading may be shown as current.
    function hiddenReason(report, historyOnly, t) {
        if (withheld(report)) {return withheldLabel(report, t);}
        if (historyOnly) {return t('History only: no recent measurement');}
        return null;
    }

    function summary(report, historyOnly, t, encode) {
        const rows = report.samples;
        const latest = rows.at(-1);
        const reason = hiddenReason(report, historyOnly, t);
        const hidden = reason !== null;
        const status = hidden ? reason : pollLabel(latest, t);
        const metrics = [
            ['charge_percent', t('Battery charge'), '%'],
            ['load_percent', t('Load'), '%'],
            ['runtime_seconds', t('Runtime'), 's'],
            ['input_volts', t('Input voltage'), 'V'],
            ['output_volts', t('Output voltage'), 'V'],
        ];
        const cards = metrics.map(([key, title, unit]) => {
            const value = hidden ? null : latest.snapshot?.[key];
            const text = Number.isFinite(value) ? value + ' ' + unit : '—';
            return '<div class="pvetk-suite-module-card" style="min-width:165px;max-width:none">' +
                encode(title) + '<div style="font-size:22px;line-height:32px;font-weight:600">' +
                encode(text) + '</div>' + trend(rows, key, unit, encode) + '</div>';
        });
        const interval = utc(rows[0].time) + ' – ' + utc(latest.time) + ' UTC';
        return {xtype: 'component', dock: 'top', padding: 12, maxHeight: 280,
            scrollable: 'y', html: '<div style="display:flex;flex-wrap:wrap;gap:6px 24px">' +
                '<span role="status"><b>' + encode(status) + '</b> · ' +
                encode(utc(latest.time)) + ' UTC</span><span>' + encode(t('Chart period')) +
                ' · ' + encode(interval) + '</span></div>' +
                '<div class="pvetk-suite-cards" style="margin-top:10px">' +
                cards.join('') + '</div>'};
    }

    function grid(title, fields, data, encode) {
        const columns = Object.entries(fields).map(([name, text]) => ({
            text, dataIndex: name, flex: name === 'time' ? 1.7 : 1,
            minWidth: name === 'time' ? 172 : 108, cellWrap: true,
            renderer: value => encode(String(value ?? '—')),
        }));
        return {
            xtype: 'grid', title, columns,
            store: {fields: Object.keys(fields), data},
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
            [t('Battery periods in chart'), data.periods],
            [t('Battery samples outside calibration'), data.samples],
            [t('Observed battery time'), seconds == null ? '—' : seconds + ' s' +
                (estimate ? ' (' + t('wall clock estimate') + ')' : '')],
            [t('Minimum charge on battery'), charge == null ? '—' : charge + ' %'],
        ];
    }

    // The caller provides the Toolkit translator and Ext.String.htmlEncode.
    // historyOnly keeps the charts and tables but blanks every current
    // value, for a report whose newest reading is no longer recent.
    root.upsHistoryView = function (report, translate, encode, historyOnly = false) {
        validate(report);
        const reason = hiddenReason(report, historyOnly, translate);
        const rows = report.samples.slice().reverse().map(row => {
            const sample = row.snapshot || {};
            return {
                time: utc(row.time), mode: sample.mode || translate('Unavailable'),
                reason: (row.error || '').replaceAll('_', ' '),
                flags: (sample.flags || []).join(' '), charge: sample.charge_percent,
                load: sample.load_percent, runtime: sample.runtime_seconds,
                input: sample.input_volts, output: sample.output_volts,
                events: row.events.join(', ').replaceAll('_', ' '),
            };
        });
        const t = translate;
        const overview = [
            [t('Source'), report.samples[0].source],
            [t('Report time UTC'), utc(report.reported_at || report.samples.at(-1).time)],
            [t('Recent measurement'),
                report.recent_sample && !historyOnly ? t('Yes') : t('No')],
            [t('Driver freshness'), t('Unverified')],
            ...(report.owner_state === undefined ? [] :
                [[t('UPS owner'), t(OWNERS[report.owner_state])]]),
            ...(reason !== null ? [[t('Last mode'), reason]] :
                [[t('Last mode'), rows[0].mode], [t('Flags'), rows[0].flags]]),
            [t('Findings'), report.diagnostics.findings.join(', ').replaceAll('_', ' ')],
            [t('Maintenance and shutdown'), t('Disabled')],
            ...batteryRows(report.battery_summary, t),
        ].map(([name, value]) => ({name, value}));
        return {xtype: 'tabpanel', activeTab: 0, items: [
            {...grid(t('Overview'), {name: t('Field'), value: t('Value')}, overview, encode),
                dockedItems: [summary(report, historyOnly, t, encode)]},
            grid(t('History'), {
                time: t('Time UTC'), mode: t('Mode'), reason: t('Missing data'),
                flags: t('Flags'),
                charge: t('Charge %'), load: t('Load %'), runtime: t('Runtime s'),
                input: t('Input V'), output: t('Output V'),
            }, rows, encode),
            grid(t('Events'), {time: t('Time UTC'), events: t('Events')},
                rows.filter(row => row.events), encode),
        ]};
    };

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
        const deadline = stamp + 180000;
        const live = age < 180000 && report.recent_sample === usable;
        return {live, deadline: live ? deadline : null};
    }

    // Clear the old node's data before reading another device.
    root.upsHistoryController = function (read, display, translate, encode) {
        let generation = 0;
        let expiry;

        // When the newest reading gets too old, keep the same report as
        // history only. A newer request or clear() cancels this.
        function expire(requested, deadline, report) {
            if (requested !== generation) {return;}
            const remaining = deadline - Date.now();
            if (remaining <= 0) {
                expiry = undefined;
                display(root.upsHistoryView(report, translate, encode, true));
            } else {
                expiry = root.setTimeout(
                    () => expire(requested, deadline, report), remaining);
            }
        }

        function clear() {
            generation += 1;
            if (expiry !== undefined) {root.clearTimeout(expiry);}
            expiry = undefined;
            display(null);
        }

        async function refresh(node, device) {
            clear();
            const requested = generation;
            try {
                const report = await read(node, device);
                if (requested !== generation) {return false;}
                const state = liveState(report, node, device);
                if (!state) {return false;}
                display(root.upsHistoryView(report, translate, encode, !state.live));
                if (state.live) {expire(requested, state.deadline, report);}
                return true;
            } catch {
                if (requested === generation) {clear();}
                return false;
            }
        }
        return {clear, refresh};
    };

    function request(suite, node, device) {
        return new Promise((resolve, reject) => {
            suite.api(node, 'ups', 'GET', device ? {device} : {},
                resolve, reject, 10000);
        });
    }

    // Readable labels for the device states the node reports.
    const STATES = {
        ok: 'readable', busy: 'busy', unreadable: 'unreadable',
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
            message = skipped ? 'UPS history is unavailable' : 'No recorded UPS devices';
        }
        return {names, message, skipped, problems};
    };

    // Name each unavailable device and why, or only the count from an
    // older node that does not report states.
    root.upsUnavailableText = function (skipped, problems, t) {
        if (!skipped) {return '';}
        const label = t('Unavailable histories') + ': ';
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
    function showDevices(picker, notice, names, text) {
        notice.setText(Ext.String.htmlEncode(text));
        picker.getStore().loadData(names.map(id => ({id})));
        picker.setDisabled(false);
    }

    function session(node, suite, t, body, picker, notice) {
        let generation = 0;
        let preferred;
        function display(config, message = 'No recent UPS reading') {
            if (!suite.alive(body)) {return;}
            body.removeAll(true);
            body.add(config || {xtype: 'component', padding: 16,
                html: Ext.String.htmlEncode(t(message))});
        }
        const controller = root.upsHistoryController(
            (host, name) => request(suite, host, name), display, t, Ext.String.htmlEncode);
        async function load(name) {
            const ticket = ++generation;
            if (name) {preferred = name;}
            controller.clear();
            resetDevices(picker, notice);
            body.setLoading(true);
            try {
                const data = await request(suite, node);
                const {names, message, skipped, problems} = root.upsDeviceInventory(data, node);
                if (ticket !== generation || !suite.alive(body)) {return;}
                const text = root.upsUnavailableText(skipped, problems, t);
                if (message) {
                    notice.setText(Ext.String.htmlEncode(text));
                    display(null, message);
                    return;
                }
                showDevices(picker, notice, names, text);
                if (!preferred) {preferred = names[0];}
                if (!names.includes(preferred)) {
                    display(null, 'Selected UPS unavailable. Select another device.');
                    return;
                }
                picker.setValue(preferred);
                await controller.refresh(node, preferred);
            } catch {
                if (ticket === generation) {display(null, 'UPS inventory unavailable');}
            } finally {
                if (ticket === generation && suite.alive(body)) {body.setLoading(false);}
            }
        }
        return {load, close() {generation++; controller.clear();}};
    }

    function open(node, suite, t) {
        const picker = Ext.create('Ext.form.field.ComboBox', {
            fieldLabel: t('UPS'), labelWidth: 35, width: 235,
            queryMode: 'local', editable: false, forceSelection: true,
            store: {fields: ['id'], data: []}, valueField: 'id', displayField: 'id',
        });
        const body = Ext.create('Ext.panel.Panel', {layout: 'fit', border: false});
        const notice = Ext.create('Ext.toolbar.TextItem', {text: ''});
        const ui = session(node, suite, t, body, picker, notice);
        picker.on('select', () => ui.load(picker.getValue()));
        const win = Ext.create('Ext.window.Window', {
            title: Ext.String.htmlEncode(t('Power Management') + ' · ' + node),
            width: Math.min(1150, Ext.getBody().getWidth() - 30),
            height: Math.min(690, Ext.getBody().getHeight() - 30),
            layout: 'fit', modal: true, maximizable: true, constrain: true,
            items: [body], closeAction: 'destroy',
            tbar: [picker, {text: t('Refresh'), iconCls: 'fa fa-refresh',
                handler: () => ui.load(picker.getValue())}, notice],
            listeners: {afterrender: () => ui.load(null), beforedestroy: ui.close},
        });
        win.show();
        return win;
    }

    // Core checks that the executing script came from its verified load.
    root.PVEToolkitUPS = {open, integrity: root.document?.currentScript?.integrity};
}(window));
