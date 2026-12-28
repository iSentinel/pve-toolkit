/* Bounded native reads for one proposed guest. Only PVE checks a VMID. */
(function () {
    'use strict';
    const S = window.PVEToolkit;
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    // Loaded before 89-vm-create.js in the generated bundle.
    const C = S.vmCreate = S.vmCreate || {};
    C.occupied = Symbol('VMID occupied');
    C.rejected = Symbol('VMID rejected');
    const member = (list, node) => {
        if (!Array.isArray(list) || list.length > 4096) { return null; }
        const found = list.filter(n => n?.node === node);
        return found.length === 1 && found[0].status === 'online' ? found[0] : null;
    };

    function dataReader(active, data) {
        function read([key, url], next) {
            const send = url.startsWith('/nodes/') ? S.nodeRequest : S.requestOnce;
            const save = value => { if (active()) { data[key] = value; next(true); } };
            send({method: 'GET', url, timeout: 8000, success: reply => save(reply?.result?.data),
                failure: reply => {
                    if (S.failure(reply).reason === 'forbidden') { save(S.vmDestination.denied); return; }
                    const problem = reply?.result?.errors?.vmid;
                    if (key === 'confirm' && S.apiStatus(reply) === 400 && typeof problem === 'string') {
                        save(problem === 'guest ID ' + data.id + ' is already in use' ? C.occupied : C.rejected);
                    } else { save(null); }
                }});
        }
        return (jobs, done) => S.mapLimit(Object.entries(jobs), read, done, active);
    }

    function checks(node, p, data) {
        const root = '/nodes/' + node;
        const jobs = {numa: root + '/toolkit/numa-memory'};
        const acl = '/access/permissions?path=';
        if (data.id) { jobs.vmAcl = acl + (p.pool ? '/pool/' + p.pool : '/vms/' + data.id); }
        if (p.pool) { jobs.pools = '/pools'; }
        if (p.bridge) { jobs.bridges = root + '/network?type=any_bridge'; }
        const store = S.guestStorage.scope(data.before)?.stores[p.storage];
        if (store) {
            jobs.space = '/cluster/resources?type=storage';
            jobs.diskAcl = acl + '/storage/' + p.storage;
            if (store.base) { jobs.paths = root + '/toolkit/storage-paths?compare=1'; }
        }
        return jobs;
    }

    C.read = function (node, raw, done) {
        let active = true;
        const stop = () => { active = false; window.clearTimeout(timer); };
        const finish = (rows, error) => { if (active) { stop(); done(rows, error); } };
        const timer = window.setTimeout(() => finish(null, tr('Timed out')), 45000);
        const p = C.parse(raw);
        if (!p || !S.guestStorage.validNode(node)) {
            finish(null, tr('Check the proposed settings'));
            return stop;
        }
        const data = {}, batch = dataReader(() => active, data);
        const first = {nodes: '/nodes'};
        if (p.storage) { first.before = '/storage'; }
        if (!p.vmid) { first.suggestion = '/cluster/nextid'; }
        batch(first, () => {
            if (!member(data.nodes, node)) { finish(null, tr('No visible online node')); return; }
            data.id = p.vmid || (S.guestStorage.validGuest(node, data.suggestion) ? String(data.suggestion) : '');
            const last = {after: '/nodes'};
            if (p.storage) { last.config = '/storage'; }
            if (data.id) { last.confirm = '/cluster/nextid?vmid=' + data.id; }
            batch(checks(node, p, data), () => batch(last, () => {
                data.host = member(data.after, node);
                if (!data.host) { finish(null, S.staleText()); return; }
                const scope = rows => JSON.stringify(S.guestStorage.scope(rows));
                if (scope(data.before) !== scope(data.config)) { data.config = null; }
                finish(C.project(node, p, data));
            }));
        });
        return stop;
    };
}());
