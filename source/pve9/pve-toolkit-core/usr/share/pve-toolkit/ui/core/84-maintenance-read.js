/* PVE Toolkit Core: collect what the check before a maintenance needs.
 *
 * Everything is only read, with the rights of the signed-in user. Most
 * answers come from PVE itself; SR-IOV, UPS and SAN use the same questions as
 * the tab "Requires attention" of the overview.
 */
(function () {
    'use strict';
    const S = window.PVEToolkit;
    const M = S.maintenance;

    // A storage with many backups or a slow backup server needs some time.
    const SLOW_MS = 60000;

    const isObject = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

    // Ask PVE for one path. The Promise gives the data, or fails with the
    // object of S.failure(). "valid" refuses an answer of another kind.
    function get(url, valid, timeout) {
        return new Promise((resolve, reject) => {
            // Some checks need the HTTP status: 501 means that a page does not exist on the node.
            const fail = response => reject({...S.failure(response, 'No answer'), status: S.apiStatus(response)});
            const send = url.startsWith('/nodes/') ? S.nodeRequest : S.requestOnce;
            send({url, method: 'GET', timeout: timeout || 30000, failure: fail, success: response => {
                const data = response && response.result && response.result.data;
                if (valid(data)) { resolve(data); } else { fail({result: {message: 'Invalid server response'}}); }
            }});
        });
    }

    // Run "work" for all items, four at a time, and return the results.
    function forAll(items, work, alive) {
        return new Promise(resolve => {
            S.mapLimit(items, (item, done) => { work(item).then(done); }, resolve, alive);
        });
    }

    // ---- One function for each group of checks; each returns its lines ----

    // The line for a request that failed, or for an error in this file.
    function failed(node, failure) {
        return M.unread(node, failure.reason ? failure : {reason: 'failed', text: String(failure.message)});
    }

    // Wait for one of several requests. A failed one gives null and its line
    // goes into "errors", so that what the others found is not lost.
    function keep(node, errors, request) {
        return request.catch(failure => { errors.push(failed(node, failure)); return null; });
    }

    async function checkQuorum(context) {
        const {node} = context, errors = [];
        const [status, ha] = await Promise.all([keep(node, errors, get('/cluster/status', Array.isArray)), context.ha.catch(() => null)]);
        if (!status || !status.some(row => row.type === 'cluster')) { return [...M.quorumLines(node, {status, ha}), ...errors]; }
        const [votes, qdevice, own] = await Promise.all([
            keep(node, errors, get('/cluster/config/nodes', Array.isArray)), keep(node, errors, get('/cluster/config/qdevice', isObject)),
            get(S.toolkitPath(node, 'node-capabilities'), isObject).catch(() => ({}))]);
        return [...M.quorumLines(node, {status, votes, qdevice, saved: own.qdevice, ha}), ...errors.slice(0, 1)];
    }

    async function checkHa({node, ha}) {
        const errors = [];
        const [rows, options] = await Promise.all([ha, keep(node, errors, get('/cluster/options', isObject))]);
        const lines = M.haLines(node, rows, options || {});
        // Without the options it is not known whether HA moves the resources.
        return options ? lines : [...lines.filter(line => line.code !== 'ha_stops'), ...errors];
    }

    // What is missing for a complete list of the running guests.
    function missingGuests({node, allGuests, unobserved}) {
        const lines = unobserved.length ? [M.line(node, 'guests_state', {items: unobserved.map(M.guestName)})] : [];
        return allGuests ? lines : [...lines, M.line(node, 'guests_hidden')];
    }

    async function checkGuests(context) {
        const {node, running, others, alive} = context, missing = missingGuests(context);
        // PVE refuses this question for a locked guest. The check of the
        // tasks names it.
        const asked = running.filter(guest => !guest.lock);
        const answers = await forAll(others.length ? asked : [], guest =>
            get(`/nodes/${encodeURIComponent(node)}/${guest.type}/${guest.vmid}/migrate`, isObject)
                .then(answer => ({guest, answer}), () => ({guest, answer: null})), alive);
        const rows = others.length ? answers : running.map(guest => ({guest, answer: null}));
        const lines = rows.length || !running.length ? M.guestLines(node, rows, others.map(row => row.node)) : [];
        return [...lines.filter(line => line.code !== 'guests_none' || !missing.length), ...missing];
    }

    async function checkMemory(context) {
        const lines = M.memoryLines(context.node, context.running, context.others), missing = missingGuests(context);
        // A sum without the missing guests proves nothing if it fits.
        return [...lines.filter(line => line.severity !== 'ok' || !missing.length), ...missing];
    }

    async function checkTasks({node, guests, permissions}) {
        const tasks = await get(`/nodes/${encodeURIComponent(node)}/tasks?source=active&limit=500`, Array.isArray);
        const lines = M.taskLines(node, tasks, guests);
        if (M.allowed(permissions, '/nodes', 'Sys.Audit', node)) { return lines; }
        return [...lines.filter(line => line.code !== 'tasks_none'), M.line(node, 'tasks_hidden')];
    }

    async function checkBackups({node, guests, allGuests, permissions, alive}) {
        const base = `/nodes/${encodeURIComponent(node)}/storage`, unread = [];
        const storages = await get(base + '?content=backup&enabled=1', Array.isArray);
        const lists = await forAll(storages, storage => {
            const url = `${base}/${encodeURIComponent(storage.storage)}/content?content=backup`;
            return (storage.active ? get(url, Array.isArray, SLOW_MS) : Promise.reject())
                .catch(() => { unread.push(storage.storage); return []; });
        }, alive);
        const missing = [];
        if (!storages.length) { missing.push(M.line(node, 'backup_no_storage')); }
        if (unread.length) { missing.push(M.line(node, 'backup_unread', {items: unread.sort()})); }
        const complete = allGuests && M.allowed(permissions, '/vms', 'VM.Backup') &&
            M.allowed(permissions, '/storage', 'Datastore.AllocateSpace');
        if (!complete) { missing.push(M.line(node, 'backup_hidden')); }
        if (!storages.length || unread.length === storages.length) { return missing; }
        const lines = M.backupLines(node, guests, lists.flat(), Date.now() / 1000, !missing.length);
        // Do not claim more than was seen.
        return [...lines.filter(line => line.severity !== 'ok' || !missing.length), ...missing];
    }

    // The paths of the NVMe/RDMA and iSER storages on the given nodes.
    async function toolkitPaths(node, nodes, permissions) {
        const storages = await get('/storage', Array.isArray).catch(() => null);
        const complete = Boolean(storages) && M.allowed(permissions, '/storage', 'Datastore.Audit');
        const reports = await Promise.all(M.pathNodes(storages, nodes, complete).map(row =>
            get(S.toolkitPath(row.node, 'storage-paths'), Array.isArray).then(rows => ({...row, rows}), failure => ({...row, failure}))));
        return M.toolkitPathLines(node, reports);
    }

    // Guests move to the other nodes, so the paths of all online nodes count.
    async function checkSan({node, others, permissions}) {
        const nodes = [node, ...others.map(row => row.node)];
        const [san, toolkit] = await Promise.all([
            new Promise(resolve => { S.loadSanStatus(answer => resolve(M.sanLines(node, answer, nodes))); }),
            toolkitPaths(node, nodes, permissions)]);
        return M.pathLines(san, toolkit);
    }

    // ---- Modules --------------------------------------------------------

    // The list of modules of one node.
    function inventory(node) {
        return new Promise((resolve, reject) => {
            S.loadInventory(node, resolve, response => reject(S.failure(response, 'Suite API unavailable')));
        });
    }

    // Ask one module the question of the overview. Returns null if its
    // package is not installed.
    async function moduleProblems(node, id) {
        const module = (await inventory(node))[id];
        // Only a clear answer counts as "not installed", not a missing row.
        if (!module) { throw {reason: 'failed', text: 'Module observation is missing'}; }
        if (module.state === 'absent' && module.installed === false) { return null; }
        if (module.ready !== true || module.installed !== true) {
            throw {reason: 'failed', text: module.readiness_reason || 'Readiness has not been verified'};
        }
        const alerts = await new Promise((resolve, reject) => {
            S.moduleChecks[id].ask(node, resolve, response => reject(S.failure(response, 'No answer')));
        });
        return alerts.map(alert => M.fromAlert(node, alert));
    }

    async function checkSriov({node}) {
        const problems = await moduleProblems(node, 'sriov');
        if (!problems) { return [M.line(node, 'not_installed')]; }
        const answer = await keep(node, problems, S.toolkitRequest(node, 'sriov/adapters').then(({data}) => {
            if (!Array.isArray(data)) { throw {result: {message: 'Invalid server response'}}; }
            return {data};
        }).catch(error => { throw S.failure(error, error.message); }));
        if (!answer) { return problems; }
        if (!answer.data.length && !problems.length) { return [M.line(node, 'sriov_none')]; }
        const unsaved = M.unsavedAdapters(answer.data);
        if (unsaved.length) { problems.push(M.line(node, 'sriov_unsaved', {items: unsaved})); }
        return problems.length ? problems : [M.line(node, 'sriov_ok')];
    }

    async function checkUps({node}) {
        // The page of the UPS comes from the node that serves this page.
        await inventory(Proxmox.NodeName).catch(() => null);
        const problems = await moduleProblems(node, 'ups');
        if (!problems) { return [M.line(node, 'not_installed')]; }
        return problems.length ? problems : [M.line(node, 'ups_ok')];
    }

    // To add a check: write a function that returns lines, or that fails with
    // the object of S.failure(), and name it here.
    M.CHECKS = [
        ['Quorum', checkQuorum], ['High availability', checkHa], ['Running guests', checkGuests],
        ['Memory of the other nodes', checkMemory], ['Tasks', checkTasks], ['Backups', checkBackups],
        ['SAN paths', checkSan], ['SR-IOV', checkSriov], ['Power Management', checkUps]
    ];

    // What several checks need: the guests, the other online nodes, the
    // rights of the user and the state of HA.
    async function loadContext(node, alive) {
        const [resources, permissions] = await Promise.all([
            get('/cluster/resources', Array.isArray), get('/access/permissions', isObject)]);
        const nodes = resources.filter(row => row.type === 'node');
        const own = nodes.find(row => row.node === node);
        if (!own || own.status !== 'online') { throw {reason: 'failed', text: 'The node is not online, so it cannot be checked'}; }
        const guests = resources.filter(row => ['qemu', 'lxc'].includes(row.type) && row.node === node && !row.template);
        const ha = get('/cluster/ha/status/current', Array.isArray);
        // Two checks use this answer. Each handles an error on its own.
        ha.catch(() => null);
        return {node, alive, permissions, guests, ha, allGuests: M.allowed(permissions, '/vms', 'VM.Audit'),
            running: guests.filter(row => row.status === 'running'),
            // PVE has no fresh data about these guests.
            unobserved: guests.filter(row => !['running', 'stopped'].includes(row.status)),
            others: nodes.filter(row => row.node !== node && row.status === 'online')};
    }

    // Run all checks for one node. The Promise gives the lines, the most
    // urgent first, or fails with the object of S.failure().
    S.loadMaintenance = async function (node, alive) {
        const context = await loadContext(node, alive);
        const groups = await Promise.all(M.CHECKS.map(async ([title, check]) => {
            const lines = await check(context).catch(failure => [failed(node, failure)]);
            return lines.map(line => ({...line, check: title}));
        }));
        return M.sorted(groups.flat());
    };
}());
