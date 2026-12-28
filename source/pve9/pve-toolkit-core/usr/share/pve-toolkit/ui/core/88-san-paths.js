/* Shared interpretation of passive per-volume path evidence. */
(function () {
    'use strict';
    const S = window.PVEToolkit;
    const P = S.sanPaths = {};
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    const unknown = () => tr('Not verified');
    const scsi = type => ['iscsi', 'pvetk-iser'].includes(type);
    P.transport = type => scsi(type) || ['nvmeof', 'pvetk-nvme-rdma'].includes(type);
    const missing = (value = unknown()) => ({level: 'warning', value, devices: []});
    const severity = (a, b) => [a, b].includes('error') ? 'error' : [a, b].includes('warning') ? 'warning' : 'neutral';

    function dmDetails(state, item, total) {
        const {expected, retry} = item.dm_policy || {};
        const valid = Number.isInteger(expected) && expected > 0 && expected <= 999999999;
        const policy = typeof retry === 'string' && /^(queue|fail|[0-9]{1,9})$/.test(retry) ? retry : unknown();
        const notes = [tr('DM members / expected') + ': ' + total + ' / ' + (valid ? expected : unknown()),
            tr('Configured no_path_retry') + ': ' + policy];
        if (valid && total < expected) {
            notes.push(tr('Missing') + ': ' + (expected - total));
            state.level = severity(state.level, 'warning');
        }
        const times = item.command_seconds;
        let value = unknown();
        if (Array.isArray(times) && times.length && times.length <= total &&
            times.every(t => Number.isInteger(t) && t >= 0 && t <= 2147483647)) {
            const min = Math.min(...times), max = Math.max(...times);
            value = (min === max ? min : min + '–' + max) + ' s (' + times.length + ' / ' + total + ')';
            if (min !== max) { notes.push(tr('Timeouts differ')); }
            if (min !== max || times.length < total) { state.level = severity(state.level, 'warning'); }
        }
        notes.push(tr('SCSI command timeout') + ': ' + value);
        state.note += ' · ' + notes.join(' · ');
        return state;
    }

    function access(type, item, live) {
        const counts = item.access;
        const keys = ['optimized', 'nonoptimized', 'standby', 'unavailable', 'changing', 'unknown'];
        if (counts?.kind !== (scsi(type) ? 'dm' : 'nvme') ||
            keys.some(k => !Number.isInteger(counts[k]) || counts[k] < 0 || counts[k] > 64)) { return null; }
        const total = keys.reduce((n, k) => n + counts[k], 0);
        if (!total || total > 64 || total > live || (!scsi(type) && (total !== live || counts.standby))) { return null; }
        const active = counts.optimized + counts.nonoptimized;
        const failed = counts.unavailable === total;
        const partial = active < 2 || !counts.optimized || active !== total || total !== live;
        const detail = [tr('Optimized'), tr('Non-optimized'), tr('Standby'), tr('Unavailable'),
            tr('Transitioning'), tr('Unknown')].map((label, i) => label + ': ' + counts[keys[i]]);
        const state = {level: failed ? 'error' : partial ? 'warning' : 'neutral',
            value: tr('Active') + ': ' + active + ' / ' + total, note: detail.join(' · ')};
        return scsi(type) ? dmDetails(state, item, total) : state;
    }

    function geometry(item) {
        const {sectors, logical, physical} = item;
        const valid = n => Number.isSafeInteger(n) && n >= 512 && n <= 8388608 && !(n & (n - 1));
        if (typeof sectors !== 'string' || !/^[1-9][0-9]{0,16}$/.test(sectors) ||
            !valid(logical) || !valid(physical) || logical > physical || BigInt(sectors) % BigInt(logical / 512)) {
            return null;
        }
        return [sectors, logical, physical];
    }

    function volumes(type, layout, count, live) {
        if (!Array.isArray(layout) || layout.length !== count || count > 256) { return null; }
        const seen = new Set(), devices = [], identity = [];
        for (const item of layout) {
            const n = item?.address;
            if (!Number.isSafeInteger(n) || n < 0 || (!scsi(type) && (!n || n >= 4294967295)) || seen.has(n)) {
                return null;
            }
            seen.add(n);
            const label = (scsi(type) ? 'LUN ' : 'NSID ') + n;
            const info = access(type, item, live);
            const state = info || {level: 'warning', value: unknown(), note: tr('Kernel path state not verified')};
            if (!scsi(type)) {
                const policy = ['numa', 'round-robin', 'queue-depth'].includes(item.iopolicy) ? item.iopolicy : unknown();
                state.note += ' · ' + tr('I/O policy') + ': ' + policy;
            }
            devices.push({label, ...state});
            identity.push([n, geometry(item)]);
        }
        // Compare in the server's WWID order. Never render the fingerprint.
        return {devices, identity};
    }

    function timers(type, rows, live) {
        const data = rows[0].timeouts;
        const valid = Array.isArray(data) && data.length === live && data.length <= 64 &&
            !rows.slice(1).some(row => row.timeouts !== undefined);
        const fields = scsi(type) ? [['recovery_tmo', tr('Session recovery')]] :
            [['ctrl_loss_tmo', tr('Controller loss')], ['fast_io_fail_tmo', tr('Fast I/O fail')],
                ['reconnect_delay', tr('Reconnect delay')]];
        return fields.map(([field, label]) => {
            const values = new Set();
            let count = 0;
            for (const sample of valid ? data : []) {
                const v = sample?.[field];
                if (v === 'off' && field !== 'reconnect_delay') { values.add(tr('Off')); }
                else if (typeof v === 'string' && /^(0|[1-9][0-9]{0,9})$/.test(v) && Number(v) <= 2147483647 &&
                    (field !== 'reconnect_delay' || v !== '0')) { values.add(v + ' s'); }
                else { continue; }
                count++;
            }
            const note = [tr('Verified samples') + ': ' + count + ' / ' + live];
            if (values.size > 1) { note.push(tr('Timeouts differ')); }
            if (values.size > 4) { note.push(tr('Display limit reached')); }
            return {label, note: note.join(' · '), value: [...values].slice(0, 4).join(' / ') || unknown(),
                level: count !== live || values.size > 1 ? 'warning' : 'neutral'};
        });
    }

    P.inspect = function (store, rows) {
        if (!P.transport(store.type) || !Array.isArray(rows) || !rows.length || rows.length > 4096 ||
            !/^[a-f0-9]{40,64}$/.test(store.digest) || rows.some(row => row?.storage !== store.id ||
                row.type !== store.type || row.config_digest !== store.digest)) { return missing(); }
        if (rows.length === 1 && rows[0].plugin === 'missing') { return {...missing(tr('Plugin missing')), level: 'error'}; }
        if (rows.some(row => row.plugin !== 'registered')) { return missing(); }
        if (rows.length === 1 && rows[0].observation === 'empty') { return missing(tr('Not connected')); }
        const portals = new Set();
        let live = 0, waiting = 0;
        for (const row of rows) {
            if (row.observation || typeof row.portal !== 'string' || !row.portal.trim() || portals.has(row.portal) ||
                !['live', 'waiting', 'missing'].includes(row.state)) { return missing(); }
            portals.add(row.portal);
            if (row.state === 'live') { live++; }
            if (row.state === 'waiting') { waiting++; }
        }
        const title = scsi(store.type) ? tr('Observed paths') : tr('Configured paths');
        const value = title + ': ' + live + ' / ' + rows.length + ' · ' + tr('Waiting') + ': ' + waiting +
            ' · ' + tr('Missing') + ': ' + (rows.length - live - waiting);
        if (!live) { return {...missing(value), level: 'error'}; }
        const timeouts = timers(store.type, rows, live);
        const {wwid_set: fingerprint, volumes: count, layout} = rows[0];
        if (!Number.isSafeInteger(count) || count < 1 || count > 4096 || typeof fingerprint !== 'string' ||
            !/^[0-9a-f]{64}$/.test(fingerprint) || rows.some(r => r.wwid_set !== fingerprint || r.volumes !== count) ||
            rows.slice(1).some(r => r.layout !== undefined)) { return {...missing(value), timeouts}; }
        const info = volumes(store.type, layout, count, live);
        if (!info) { return {...missing(value), fingerprint, timeouts}; }
        const level = info.devices.reduce((state, device) => severity(state, device.level),
            live < rows.length || live < 2 ? 'warning' : 'neutral');
        return {value, level, fingerprint, timeouts, ...info};
    };

    P.compare = function (store, source, target) {
        const a = P.inspect(store, source), b = P.inspect(store, target);
        let level = severity(a.level, b.level), identity = null;
        if (a.fingerprint && b.fingerprint) {
            if (a.fingerprint !== b.fingerprint) { identity = tr('Different volumes'); level = 'error'; }
            else if (a.identity && b.identity && a.identity.length === b.identity.length) {
                const complete = [...a.identity, ...b.identity].every(row => row[1]);
                const mismatch = a.identity.some(([address, shape], i) => address !== b.identity[i][0] ||
                    (shape && b.identity[i][1] && JSON.stringify(shape) !== JSON.stringify(b.identity[i][1])));
                if (mismatch) { identity = tr('Volume layout mismatch'); level = 'error'; }
                else if (complete) { identity = tr('Volume layout matches'); }
            }
        }
        if (!identity) { level = severity(level, 'warning'); }
        const state = level === 'error' ? tr('Blocked') : level === 'warning' ? tr('Review') : tr('Observed');
        const detail = [identity || unknown(), tr('Source') + ': ' + a.value, tr('Destination') + ': ' + b.value];
        if (level !== 'neutral') { detail.push(tr('Review multipath details')); }
        return {level, state, note: detail.join(' · ')};
    };
}());
