/* Bounded, guest-scoped HA and replication evidence for Storage and VM Manager. */
(function () {
    'use strict';
    const S = window.PVEToolkit;
    const P = S.guestServices = {};
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    // The node replication status handler can update job placement. Use only
    // the ACL-filtered cluster configuration, never the node status handler.
    P.urls = ['/cluster/ha/status/current', '/cluster/replication'];
    const denied = Symbol('permission denied');
    P.failure = response => S.failure(response).reason === 'forbidden' ? denied : null;
    const nodeName = value => typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(value);
    const list = rows => Array.isArray(rows) && rows.length <= 32768;

    function ha(rows, guest) {
        if (!list(rows)) { return null; }
        const expected = (guest.type === 'qemu' ? 'vm:' : 'ct:') + guest.vmid;
        let found = null;
        for (const row of rows) {
            if (typeof row?.type !== 'string') { return null; }
            if (row.type !== 'service') {
                if (!['quorum', 'master', 'lrm', 'fencing'].includes(row.type) || row.sid === expected) { return null; }
                continue;
            }
            if (typeof row.sid !== 'string' || !/^(vm|ct):[1-9][0-9]{2,8}$/.test(row.sid)) { return null; }
            if (row.sid.split(':')[1] !== String(guest.vmid)) { continue; }
            if (found || row.sid !== expected || (row.id !== undefined && row.id !== 'service:' + row.sid) ||
                (row.node !== undefined && !nodeName(row.node))) { return null; }
            const states = ['started', 'stopped', 'disabled', 'ignored', 'ignore', 'error', 'fence', 'recovery',
                'migrate', 'relocate', 'request_stop', 'freeze', 'queued'];
            const state = value => states.includes(value) ? value : null;
            found = {node: row.node, requested: state(row.request_state), crm: state(row.crm_state),
                ignored: row.state === 'ignore'};
        }
        return {found};
    }

    function jobs(rows, guest) {
        if (!list(rows)) { return null; }
        const jobs = [], seen = new Set();
        for (const row of rows) {
            if (!['number', 'string'].includes(typeof row?.guest) || !/^[1-9][0-9]{2,8}$/.test(String(row.guest)) ||
                typeof row.id !== 'string' || !/^[1-9][0-9]{2,8}-(0|[1-9][0-9]{0,9})$/.test(row.id) ||
                !row.id.startsWith(row.guest + '-') || seen.has(row.id)) { return null; }
            seen.add(row.id);
            if (String(row.guest) !== String(guest.vmid)) { continue; }
            if (row.type !== 'local' || !nodeName(row.target) ||
                (row.jobnum !== undefined && (!Number.isSafeInteger(row.jobnum) ||
                    row.id !== row.guest + '-' + row.jobnum)) ||
                ![undefined, 0, 1, '0', '1', false, true].includes(row.disable) ||
                ![undefined, 'full', 'local'].includes(row.remove_job)) { return null; }
            jobs.push({id: row.id, target: row.target, disabled: Number(row.disable || 0) === 1,
                removal: row.remove_job});
        }
        return jobs.sort((a, b) => a.id.localeCompare(b.id));
    }

    // Project immediately. Do not retain comments, owner names, job schedules,
    // raw status text or records belonging to another guest.
    P.sample = function (guest, responses) {
        return [ha, jobs].map((parse, i) => responses[i] === denied ? denied : parse(responses[i], guest));
    };

    function haSummary({found}, guest) {
        if (!found) { return {value: tr('No visible entry'), note: tr('HA service list')}; }
        const moved = found.node && found.node !== guest.node;
        const alerts = ['error', 'fence', 'recovery'].includes(found.crm);
        const notes = [tr('Requested state') + ': ' + (found.requested || tr('Not verified'))];
        if (moved) { notes.push(tr('HA reports a different node')); }
        if (found.ignored) { notes.push(tr('Ignored')); }
        return {value: found.crm || tr('Service listed'), note: notes.join(' · '),
            warning: !!(moved || alerts || !found.crm || found.ignored)};
    }

    function jobSummary(items) {
        if (!items.length) { return {value: tr('No visible entry'), note: tr('Replication configuration')}; }
        const removed = items.filter(item => item.removal).length;
        const disabled = items.filter(item => item.disabled && !item.removal).length;
        const enabled = items.length - removed - disabled;
        const note = [tr('Disabled') + ': ' + disabled, tr('Removal pending') + ': ' + removed,
            tr('Last sync not checked')].join(' · ');
        return {value: tr('Enabled') + ': ' + enabled + ' / ' + items.length, note, warning: !!(removed || disabled)};
    }

    P.rows = function (guest, before, after) {
        return [tr('High availability'), tr('Replication')].map((key, i) => {
            const first = before[i], last = after[i];
            const unknown = note => ({key, value: tr('Not verified'), note, warning: true});
            if (first === denied || last === denied) { return unknown(tr('No permission')); }
            if (!first || !last) { return unknown(tr('Incomplete observation')); }
            if (JSON.stringify(first) !== JSON.stringify(last)) { return unknown(tr('Changed during check')); }
            return {key, ...(i ? jobSummary(last) : haSummary(last, guest))};
        });
    };
}());
