/* Shared projection of visible guest disks for Storage inventory and VM Manager. */
(function () {
    'use strict';
    const S = window.PVEToolkit;
    const G = S.guestStorage = {}, P = S.guestServices;
    const own = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
    const revision = value => typeof value === 'string' && /^[a-f0-9]{40,64}$/.test(value);
    const slots = {
        qemu: /^(?:(?:ide|scsi|virtio|sata|unused)[0-9]{1,3}|efidisk0|tpmstate0|vmstate|cdrom)$/,
        lxc: /^(?:rootfs|(?:mp|unused)[0-9]{1,3})$/,
    };
    const id = value => typeof value === 'string' && /^[a-zA-Z][a-zA-Z0-9_.-]{0,255}$/.test(value);
    const transport = new Set(['iscsi', 'nvmeof', 'pvetk-iser', 'pvetk-nvme-rdma']);
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }

    G.validNode = node => typeof node === 'string' && /^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(node);
    G.validGuest = (node, vmid) => G.validNode(node) &&
        ['string', 'number'].includes(typeof vmid) && /^[1-9][0-9]{2,8}$/.test(String(vmid));

    // Never put the returned volume reference in a grid. It is only used for
    // comparing the current slot with the provider's backing volume.
    G.volume = function (kind, value) {
        if (typeof value !== 'string' || !value || value.length > 8192) { return null; }
        const prefix = kind === 'qemu' ? 'file=' : 'volume=';
        const parts = value.split(',').filter(p => p.startsWith(prefix) || !/^[A-Za-z0-9_-]+=/.test(p));
        if (parts.length !== 1) { return null; }
        const ref = parts[0].startsWith(prefix) ? parts[0].slice(prefix.length) : parts[0];
        const storage = ref.slice(0, ref.indexOf(':'));
        if (!id(storage) || !/^[^:]+:.+$/.test(ref)) { return null; }
        return {storage, ref};
    };

    // The base of an LVM store is a PVE volume ID. Only expose its visible
    // storage ID and transport type. A shared VG name does not prove a link.
    G.scope = function (data) {
        if (!Array.isArray(data) || data.length > 4096) { return null; }
        const info = new Map();
        for (const row of data) {
            if (!id(row?.storage) || info.has(row.storage) ||
                !revision(row.digest) || row.digest !== data[0].digest) { return null; }
            info.set(row.storage, id(row.type) ? row.type : '');
        }
        const links = Object.create(null);
        for (const row of data) {
            if (row.type !== 'lvm' || !row.base) { continue; }
            const base = G.volume('qemu', row.base)?.storage;
            links[row.storage] = transport.has(info.get(base)) ? base : null;
        }
        const ids = [...info.keys()].sort();
        const stores = Object.create(null);
        for (const key of ids) { stores[key] = {type: info.get(key), base: links[key]}; }
        return {digest: data[0]?.digest, ids, stores};
    };

    G.backend = function (scope, storage) {
        const entry = scope?.stores[storage];
        if (!entry?.type) { return tr('Not verified'); }
        if (entry.base === undefined) { return entry.type; }
        const base = entry.base ? entry.base + ' · ' + scope.stores[entry.base].type : tr('Not verified');
        return entry.type + ' → ' + base;
    };

    function binding(scope, kind, slot, value, section) {
        const storage = G.volume(kind, value)?.storage;
        const visible = !!storage && own(scope.stores, storage);
        const details = [visible ? G.backend(scope, storage) : tr('Not verified')];
        if (visible && !/^unused|^vmstate/.test(slot)) {
            const flags = value.split(',');
            for (const [key, label] of [['replicate', tr('Replication excluded')], ['backup', tr('Backup excluded')]]) {
                const values = flags.filter(field => field.startsWith(key + '='));
                if (values.length === 1 && /=(0|no|off|false)$/.test(values[0])) { details.push(label); }
            }
        }
        return {section, slot, storage: visible ? storage : tr('Not verified'),
            backend: details.join(' · '),
            verified: visible && !!scope.stores[storage].type && scope.stores[storage].base !== null};
    }

    function disks(scope, kind, config, section) {
        if (!config || typeof config !== 'object' || Array.isArray(config)) { return null; }
        const keys = Object.keys(config);
        if (!keys.length || keys.length > 2048) { return null; }
        const names = keys.filter(key => slots[kind].test(key)).sort();
        if (names.length > 256) { return null; }
        return names.map(key => binding(scope, kind, key, config[key], section));
    }

    function pending(scope, kind, current, data) {
        if (!Array.isArray(data) || data.length > 2048) { return null; }
        const seen = new Set(), rows = [];
        for (const item of data) {
            if (typeof item?.key !== 'string' || !item.key || seen.has(item.key)) { return null; }
            seen.add(item.key);
            if (item.key === 'digest' && item.value !== current.digest) { return null; }
            if (!slots[kind].test(item.key)) { continue; }
            const removed = Number(item.delete || 0);
            if (![undefined, 0, 1, 2, '0', '1', '2'].includes(item.delete) ||
                (removed && own(item, 'pending')) || item.value !== current[item.key]) { return null; }
            if (removed && !own(current, item.key)) { return null; }
            if (removed || own(item, 'pending')) {
                const label = removed === 2 ? tr('Force removal pending') :
                    removed ? tr('Removal pending') : tr('Pending change');
                rows.push(binding(scope, kind, item.key, removed ? item.value : item.pending, label));
            }
        }
        return rows;
    }

    function snapshots(data, digest) {
        if (!Array.isArray(data) || !data.length || data.length > 4096) { return null; }
        const seen = new Set(), list = [];
        for (const snap of data) {
            if (typeof snap?.name !== 'string' || !/^[A-Za-z][A-Za-z0-9_-]{0,39}$/.test(snap.name) ||
                seen.has(snap.name)) { return null; }
            seen.add(snap.name);
            if (snap.name === 'current') {
                if (snap.digest !== digest) { return null; }
                continue;
            }
            if (!Number.isSafeInteger(snap.snaptime) || snap.snaptime < 0 || snap.snaptime > 9999999999) {
                return null;
            }
            list.push({name: snap.name, time: snap.snaptime, busy: Boolean(snap.snapstate)});
        }
        return seen.has('current') ? list.sort((a, b) => b.time - a.time || a.name.localeCompare(b.name)) : null;
    }

    // Names are used only to select the snapshot API resource. A private
    // name or description must not be copied to a result or error message.
    function collect(run, guest, current, changes, list, done) {
        const scope = run.scope, kind = guest.type;
        const rows = disks(scope, kind, current, tr('Current'));
        if (!rows) { run.fail(tr('Invalid server response')); return; }
        const edits = pending(scope, kind, current, changes);
        const all = snapshots(list, current.digest);
        const chosen = (all || []).slice(0, 16).filter(s => !s.busy);
        const result = {rows: rows.concat(edits || []), pending: edits?.length,
            snapshots: all?.length, inspected: 0};
        run.batch(chosen.map(s => run.base + '/snapshot/' + encodeURIComponent(s.name) + '/config'), answers => {
            answers.forEach((answer, i) => {
                const stamp = chosen[i].time;
                if (!answer || (answer.snaptime !== undefined && answer.snaptime !== stamp)) { return; }
                const when = stamp ? new Date(stamp * 1000).toISOString() : tr('Unknown');
                const label = tr('Snapshot') + ' #' + (i + 1) + ' · ' + when;
                const saved = disks(scope, kind, answer, label);
                if (!saved) { return; }
                result.inspected++;
                result.rows.push(...saved);
            });
            done(result);
        });
    }

    function identify(rows, node, vmid) {
        if (!Array.isArray(rows) || rows.length > 100000) { return null; }
        const matches = rows.filter(g => ['string', 'number'].includes(typeof g?.vmid) &&
            String(g.vmid) === String(vmid));
        const guest = matches[0];
        if (matches.length !== 1 || guest.node !== node || !['qemu', 'lxc'].includes(guest.type)) { return null; }
        return {type: guest.type, vmid, node, status: guest.status};
    }

    function observe(run, node, vmid) {
        const edges = ['/cluster/resources?type=vm', '/storage'];
        run.batch(edges, ([guests, storage]) => {
            const guest = identify(guests, node, vmid);
            run.scope = G.scope(storage);
            if (!guest || !run.scope) { run.fail(tr('Not verified')); return; }
            run.base = '/nodes/' + node + '/' + guest.type + '/' + vmid;
            const url = run.base + '/config?current=1';
            const reads = [url, run.base + '/pending', run.base + '/snapshot', ...P.urls];
            run.batch(reads, ([config, changes, list, ...services]) => {
                const before = P.sample(guest, services);
                if (!revision(config?.digest)) { run.fail(tr('Not verified')); return; }
                collect(run, guest, config, changes, list, result => {
                    run.batch([...edges, url, ...P.urls], ([members, latest, final, ...recheck]) => {
                        const now = identify(members, node, vmid);
                        if (now?.type !== guest.type || final?.digest !== config.digest ||
                            JSON.stringify(run.scope) !== JSON.stringify(G.scope(latest))) {
                            run.fail(tr('Stale snapshot. Refresh to verify current state.'));
                            return;
                        }
                        const after = P.sample(now, recheck);
                        run.finish({...result, guest: now, services: P.rows(now, before, after)});
                    });
                });
            });
        });
    }

    G.read = function (node, vmid, done) {
        let active = true;
        const cancel = () => { active = false; window.clearTimeout(timer); };
        const run = {finish: (data, message) => { if (active) { cancel(); done(data, message); } }};
        run.fail = message => run.finish(null, message);
        const timer = window.setTimeout(() => run.fail(tr('Timed out')), 45000);
        function request(url, next) {
            const send = url.startsWith('/nodes/') ? S.nodeRequest : S.requestOnce;
            send({url, method: 'GET', timeout: 8000,
                success: reply => { if (active) { next(reply?.result?.data); } },
                failure: reply => {
                    if (!active) { return; }
                    if (P.urls.includes(url)) { next(P.failure(reply)); return; }
                    const reason = S.failure(reply).reason;
                    if (reason === 'forbidden') { run.fail(tr('No permission')); return; }
                    if (run.base && (url === run.base + '/pending' || url === run.base + '/snapshot' ||
                        url.startsWith(run.base + '/snapshot/'))) {
                        next(null);
                    } else {
                        run.fail(reason === 'timeout' ? tr('Timed out') : tr('No answer'));
                    }
                }});
        }
        run.batch = (urls, next) => S.mapLimit(urls, request, next, () => active);
        if (!G.validGuest(node, vmid)) { run.fail(tr('Invalid server response')); }
        else { observe(run, node, vmid); }
        return cancel;
    };
}());
