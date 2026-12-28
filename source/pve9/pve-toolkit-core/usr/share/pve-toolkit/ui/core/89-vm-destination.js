/* VM-03. An optional destination check. No connection, activation or migration. */
(function () {
    'use strict';
    const S = window.PVEToolkit, G = S.guestStorage, paths = S.sanPaths;
    const D = S.vmDestination = {};
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    const unknown = () => tr('Not verified');
    const denied = Symbol('permission denied');
    D.denied = denied;
    const limit = rows => Array.isArray(rows) && rows.length <= 16384;
    const line = (key, current, note, blocked = false) => ({key, current, note, blocked});
    const name = node => typeof node === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9-]{0,62}$/.test(node);
    D.valid = (vm, target) => name(target) && target !== vm.node;

    function member(nodes, target) {
        if (!Array.isArray(nodes) || nodes.length > 4096) { return null; }
        const matches = nodes.filter(n => n?.node === target);
        return matches.length === 1 && ['online', 'offline'].includes(matches[0].status) ? matches[0] : null;
    }

    D.reads = function (vm, target, nodes, storage) {
        if (!D.valid(vm, target) || member(nodes, target)?.status !== 'online') { return []; }
        const base = '/nodes/' + vm.node + '/qemu/' + vm.vmid;
        const jobs = [base + '/migrate', '/cluster/resources?type=storage'];
        if (G.scope(storage)?.ids.length) {
            for (const node of [vm.node, target]) { jobs.push('/nodes/' + node + '/toolkit/storage-paths?compare=1'); }
        }
        jobs.push('/nodes/' + target + '/toolkit/numa-memory');
        return jobs;
    };

    function native(target, data, runtime) {
        const key = tr('PVE migration check');
        const bad = () => line(key, unknown(), data === denied ? tr('No permission') : tr('Incomplete observation'));
        const allowed = data?.allowed_nodes, refused = data?.not_allowed_nodes;
        if (!limit(allowed) || !allowed.every(name) || new Set(allowed).size !== allowed.length ||
            !refused || typeof refused !== 'object' || Array.isArray(refused) ||
            !limit(data.local_disks) || !limit(data.local_resources) ||
            ![0, 1, false, true, '0', '1'].includes(data.running) ||
            !['running', 'stopped'].includes(runtime) || Boolean(Number(data.running)) !== (runtime === 'running')) {
            return bad();
        }
        const item = Object.prototype.hasOwnProperty.call(refused, target) ? refused[target] : {};
        if (!item || typeof item !== 'object' || Array.isArray(item)) { return bad(); }
        const reasons = Object.keys(item);
        if (allowed.includes(target) === Boolean(reasons.length)) { return bad(); }
        const labels = new Map([['unavailable_storages', tr('Storage unavailable')],
            ['unavailable-resources', tr('Missing resource mapping')],
            ['blocking-ha-resources', tr('HA restriction')],
            ['guest-identity-unsupported', tr('Guest identity unsupported')]]);
        if (reasons.length) {
            const notes = new Set(reasons.map(k => labels.get(k) || tr('Other PVE restriction')));
            return line(key, tr('Blocked'), [...notes].join(' · '), true);
        }
        const note = tr('Local disks') + ': ' + data.local_disks.length + ' · ' +
            tr('Local resources') + ': ' + data.local_resources.length;
        return line(key, tr('Listed by PVE'), note);
    }

    function resources(node, config, draft) {
        const result = [];
        const threads = node.maxcpu;
        const cpus = S.vmPlan.capacity({...config, ...draft});
        const comparable = Number.isSafeInteger(threads) && threads > 0 && cpus;
        result.push(line(tr('vCPUs / host threads'), comparable ? cpus + ' / ' + threads : unknown(),
            tr('CPU model and NUMA placement not verified')));
        const memory = draft.memory ?? S.vmPlan.memory(config.memory);
        const total = node.maxmem, used = node.mem;
        if (!Number.isSafeInteger(total) || !Number.isSafeInteger(used) || used < 0 || used > total ||
            total <= 0 || !memory || !Number.isSafeInteger(memory * 1048576)) {
            result.push(line(tr('Memory (MiB)'), unknown(), tr('Incomplete observation')));
        } else {
            const free = Math.floor((total - used) / 1048576);
            const short = Math.max(0, memory - free);
            const note = [tr('Requested / reported free')];
            if (short) { note.push(tr('Shortfall') + ': ' + short + ' MiB'); }
            if (config.hugepages !== undefined) { note.push(tr('Check huge page availability')); }
            if (memory * 1048576 > total) { note.push(tr('Exceeds physical memory')); }
            result.push(line(tr('Memory (MiB)'), memory + ' / ' + free, note.join(' · '), memory * 1048576 > total));
        }
        return result;
    }

    D.resources = resources;

    function pool(id, target, data, plugin, digest, type) {
        const matching = limit(data) && data.filter(r => r?.storage === id && r.node === target);
        const rows = limit(plugin) && plugin.filter(r => r?.storage === id);
        const record = rows?.length === 1 && rows[0].config_digest === digest && rows[0].type === type ? rows[0] : null;
        if (record?.plugin === 'missing') { return line(id, tr('Blocked'), tr('Plugin missing'), true); }
        if (record?.plugin !== 'registered' || matching?.length !== 1) {
            return line(id, unknown(), tr('Incomplete observation'));
        }
        const available = matching[0].status === 'available';
        return line(id, available ? tr('Available') : unknown(), tr('Volume access and copy space not verified'));
    }

    function storage(context, settings, data) {
        const {scope, target, config} = context;
        const [resources, source, destination] = data;
        const ids = new Set(), result = [];
        let hidden = !scope;
        for (const row of settings.filter(r => context.disk.test(r.key))) {
            for (const id of [row.current, row.next]) {
                if (id === '—') { continue; }
                if (!scope?.stores[id]) { hidden = true; continue; }
                ids.add(id);
                const base = scope.stores[id].base;
                if (base) { ids.add(base); }
                if (base === null) { hidden = true; }
            }
        }
        if (hidden) { result.push(line(tr('Storage inventory'), unknown(), tr('Some disk references are hidden or unresolved'))); }
        if (ids.size > 256) { return [line(tr('Storage inventory'), unknown(), tr('Display limit reached'))]; }
        for (const id of ids) {
            const row = config.get(id);
            const type = scope.stores[id].type;
            if (!type || !row || ![undefined, 0, 1, '0', '1', true, false].includes(row.disable) ||
                (row.nodes !== undefined && (typeof row.nodes !== 'string' || !row.nodes.split(',').every(name)))) {
                result.push(line(id, unknown(), tr('Incomplete observation')));
            } else if (Number(row.disable) || (row.nodes && !row.nodes.split(',').includes(target))) {
                result.push(line(id, tr('Blocked'), tr('Storage not enabled on destination'), true));
            } else if (paths.transport(type)) {
                const select = rows => limit(rows) ? rows.filter(r => r?.storage === id) : null;
                const check = paths.compare({id, type, digest: scope.digest}, select(source), select(destination));
                result.push(line(id, check.state, check.note, check.level === 'error'));
            } else { result.push(pool(id, target, resources, destination, scope.digest, type)); }
        }
        return result;
    }

    D.placement = function (before, after, scope) {
        const rows = new Map();
        if (!scope) { return rows; }
        const final = new Map(after.map(r => [r.storage, r]));
        for (const row of before) {
            const last = final.get(row.storage);
            if (last && last.nodes === row.nodes && last.disable === row.disable) { rows.set(row.storage, row); }
        }
        return rows;
    };

    D.rows = function (context, settings, before, after, answers) {
        const {target, effective, draft, runtime} = context;
        const first = member(before, target), last = member(after, target);
        if (first?.status !== last?.status) { return null; }
        const group = tr('Destination check');
        if (!last) { return [{group, key: tr('Destination'), current: unknown(), note: tr('No visible entry')}]; }
        const rows = last.status === 'offline' ? [line(tr('Destination'), tr('Blocked'), tr('Node is offline'), true)] :
            [native(target, answers[0], runtime), ...resources(last, effective, draft),
                ...S.vmNuma.rows(context, answers.at(-1)), ...storage(context, settings, answers.slice(1, -1))];
        const blocked = rows.some(r => r.blocked) || context.blocked;
        rows.unshift(line(target, blocked ? tr('Blocked') : unknown(), tr('No migration or resource reservation')));
        return rows.map(({key, current, note}) => ({group, key, current, note}));
    };
}());
