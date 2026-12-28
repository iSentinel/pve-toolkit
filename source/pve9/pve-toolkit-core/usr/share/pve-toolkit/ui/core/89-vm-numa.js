/* VM-03. Static guest memory demand per host node. No reservation or placement. */
(function () {
    'use strict';
    const S = window.PVEToolkit;
    const N = S.vmNuma = {};
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    const unknown = () => tr('Not verified');
    const line = (key, current, note, blocked = false) => ({key, current, note, blocked});
    const count = n => Number.isInteger(n) && n >= 0 && n <= 4294967295;
    const decimal = n => ['number', 'string'].includes(typeof n) && /^(0|[1-9][0-9]{0,9})$/.test(String(n)) &&
        count(Number(n)) ? Number(n) : null;

    function inventory(data, target) {
        if (data?.node !== target || data.schema !== 1 || !Array.isArray(data.nodes) ||
            !data.nodes.length || data.nodes.length > 128) { return null; }
        const nodes = new Map();
        for (const node of data.nodes) {
            if (!count(node?.id) || node.id > 99999 || nodes.has(node.id)) { return null; }
            nodes.set(node.id, node);
        }
        return nodes;
    }

    function binding(value) {
        if (typeof value !== 'string' || !value || value.length > 4096) { return null; }
        const fields = new Map();
        for (const token of value.split(',')) {
            const pair = /^(hostnodes|memory|cpus|policy)=([^=]+)$/.exec(token);
            if (!pair || fields.has(pair[1])) { return null; }
            fields.set(pair[1], pair[2]);
        }
        const id = decimal(fields.get('hostnodes')), memory = decimal(fields.get('memory'));
        if (id === null || id > 99999 || !memory ||
            (fields.has('policy') && !['bind', 'preferred', 'interleave'].includes(fields.get('policy'))) ||
            (fields.has('cpus') && !/^\d+(-\d+)?(;\d+(-\d+)?)*$/.test(fields.get('cpus')))) { return null; }
        return {id, memory};
    }

    function topology(config, memory) {
        const keys = Object.keys(config).filter(k => /^numa[0-9]+$/.test(k));
        if (keys.length) {
            if (keys.some(k => !/^numa[0-7]$/.test(k))) { return null; }
            const chunks = keys.sort().map(k => binding(config[k]));
            if (chunks.some(chunk => !chunk)) { return null; }
            return {chunks, mismatch: chunks.reduce((n, c) => n + c.memory, 0) !== memory};
        }
        const sockets = config.sockets === undefined ? 1 : decimal(config.sockets);
        if (!sockets || sockets > 128 || config.smp !== undefined) { return null; }
        return {chunks: Array.from({length: sockets}, (_, id) => ({id, memory: memory / sockets}))};
    }

    // PVE chooses "any" by host support and alignment per guest chunk,
    // before combining multiple guest nodes on the same host node.
    function budgets(chunks, mode, data) {
        const requests = new Map();
        for (const {id, memory} of chunks) {
            let size = mode;
            if (size === 'any') {
                if (memory % 1024 === 0 && ![0, 1].includes(data.supports1024)) { return null; }
                size = memory % 1024 === 0 && data.supports1024 === 1 ? 1024 : 2;
            }
            if (memory % size) { return {error: tr('Memory is not aligned to the page size')}; }
            const key = id + '/' + size;
            const row = requests.get(key) || {id, size, pages: 0};
            row.pages += memory / size;
            requests.set(key, row);
        }
        return {requests};
    }

    function budget({id, size, pages}, nodes, data) {
        const node = nodes.get(id);
        const key = 'NUMA ' + id + ' · ' + size + ' MiB';
        if (!node) { return line(key, tr('Blocked'), tr('Host NUMA node missing'), true); }
        const pool = node['pages' + size], support = data['supports' + size];
        if (support === 0 && !pool) { return line(key, tr('Blocked'), tr('Page size unsupported'), true); }
        if (support !== 1 || !count(pool?.free) || !count(pool.total) || pool.free > pool.total) {
            return line(key, unknown(), tr('Incomplete observation'));
        }
        const notes = [tr('Pages requested / free'), tr('Total') + ': ' + pool.total];
        const short = Math.max(0, pages - pool.free) * size;
        if (short) {
            notes.push(tr('Shortfall') + ': ' + short + ' MiB', tr('Review host placement or page size'));
        }
        return line(key, pages + ' / ' + pool.free, notes.join(' · '));
    }

    function pageRows(config, data, nodes) {
        const key = tr('Huge pages');
        const bad = note => [line(key, unknown(), note)];
        const blocked = note => [line(key, tr('Blocked'), note, true)];
        const mode = config.hugepages === 'any' ? 'any' : decimal(config.hugepages);
        const memory = S.vmPlan.memory(config.memory);
        if (![2, 1024, 'any'].includes(mode) || !memory) { return bad(tr('Incomplete observation')); }
        if ([undefined, 0, '0', false].includes(config.numa)) { return blocked(tr('Huge pages require NUMA')); }
        if (![1, '1', true].includes(config.numa)) { return bad(tr('Incomplete observation')); }
        if (config.hotplug !== undefined && ![false, 0, '0'].includes(config.hotplug) &&
            (typeof config.hotplug !== 'string' || !/^(disk|network|usb|cpu|cloudinit)(,(disk|network|usb|cpu|cloudinit))*$/.test(config.hotplug))) {
            return bad(tr('Memory hotplug needs separate sizing'));
        }
        const plan = topology(config, memory);
        if (!plan) { return bad(tr('Review explicit NUMA bindings')); }
        if (plan.mismatch) { return blocked(tr('NUMA memory differs from guest memory')); }
        const totals = budgets(plan.chunks, mode, data);
        if (!totals) { return bad(tr('Incomplete observation')); }
        if (totals.error) { return blocked(totals.error); }
        return [line(key, tr('Static estimate'), tr('Reservations and allocation at start are not verified')),
            ...Array.from(totals.requests.values(), request => budget(request, nodes, data))];
    }

    N.rows = function ({target, effective, draft}, data) {
        const nodes = inventory(data, target);
        if (!nodes) {
            const reason = data === S.vmDestination.denied ? tr('No permission') : tr('Incomplete observation');
            return [line(tr('Host NUMA nodes'), unknown(), reason)];
        }
        const rows = [line(tr('Host NUMA nodes'), String(nodes.size), tr('VF counts do not establish availability'))];
        for (const [id, node] of nodes) {
            const vfs = count(node.vfs) && node.vfs <= 4096 ? String(node.vfs) : unknown();
            rows.push(line('NUMA ' + id, vfs, tr('Observed VFs')));
        }
        if (effective.hugepages !== undefined) { rows.push(...pageRows({...effective, ...draft}, data, nodes)); }
        return rows;
    };
}());
