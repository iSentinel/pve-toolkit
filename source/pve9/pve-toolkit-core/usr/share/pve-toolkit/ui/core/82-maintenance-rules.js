/* PVE Toolkit Core: what the answers of a node mean before its maintenance.
 *
 * The functions here only judge answers that 84-maintenance-read.js has
 * collected. They ask nothing, so each of them can be tested on its own.
 */
(function () {
    'use strict';
    const S = window.PVEToolkit;
    const M = S.maintenance = {};

    // A backup that is older than this gets a warning.
    M.BACKUP_DAYS = 7;
    // A longer list of guests is cut in the table. The details show all.
    const MAX_NAMES = 8;

    const STORAGE = {tab: 'pve-toolkit-initiator'};
    const GUESTS = {tab: 'search'}, SUMMARY = {tab: 'summary'}, TASKS = {tab: 'tasks'}, SRIOV = {tab: 'pve-toolkit-sriov'};
    const CLUSTER = {dctab: 'cluster'}, HA = {dctab: 'ha'}, BACKUP = {dctab: 'backup'};
    // The words for each result: how serious it is, what was found, what to
    // do, and the page to open. "unknown" means that the check has no result.
    const RULES = {
        unread: ['unknown', 'This could not be checked', 'Refresh the page. If this stays, check it by hand'],
        forbidden: ['unknown', 'You have no permission to check this', 'Ask an administrator to check it'],
        not_installed: ['info', 'Not checked, because the package is not installed on this node', ''],

        standalone: ['ok', 'The node is not part of a cluster', '', CLUSTER],
        quorum_kept: ['ok', 'The remaining nodes keep the quorum', '', CLUSTER],
        quorum_lost: ['critical', 'The cluster has no quorum now', 'Bring the other nodes back first', CLUSTER],
        quorum_ha: ['critical', 'The remaining nodes lose the quorum, and nodes with HA resources then restart themselves', 'Bring other nodes back first, or disarm HA on the page HA of the Datacenter', CLUSTER],
        quorum_loss: ['warning', 'The remaining nodes lose the quorum. Running guests go on, but nothing can be started or changed', 'Bring other nodes back first, or change nothing until this node is back', CLUSTER],
        qdevice_unknown: ['unknown', 'The votes of the QDevice are not known', 'Look in the node shell: pvecm status', CLUSTER],
        qdevice_offline: ['warning', 'The QDevice does not answer, so its votes are not counted', 'Look in the shell of each node: systemctl status corosync-qdevice', CLUSTER],
        nodes_offline: ['warning', 'Other nodes are offline already', 'Bring them back before you take one more node away', CLUSTER],

        ha_none: ['ok', 'No active HA resource is on this node', '', HA],
        ha_moves: ['info', 'HA moves these resources to other nodes before the node goes down', '', HA],
        ha_stops: ['warning', 'HA does not move these resources before the node goes down, so they stop', 'Turn on the maintenance mode of the node on the page HA of the Datacenter', HA],
        ha_maintenance: ['ok', 'The HA maintenance mode is on, and no active HA resource is left on this node', '', HA],
        ha_waiting: ['warning', 'The HA maintenance mode is on, but these resources are still on this node', 'Wait until they are moved. If they stay, move or stop them by hand', HA],
        ha_disarmed: ['warning', 'HA is disarmed and does not move these resources', 'Move or stop them by hand', HA],
        ha_error: ['warning', 'HA cannot manage these resources now', 'Repair them on the page HA of the Datacenter first', HA],

        guests_none: ['ok', 'No guest runs on this node', '', GUESTS],
        guests_alone: ['info', 'No other node is online, so these guests stop during the maintenance', 'Shut them down before the maintenance', GUESTS],
        guests_free: ['ok', 'These guests can move to another node while they run', '', GUESTS],
        guests_disks: ['info', 'These guests can move, but their local disks must be copied, which takes longer', '', GUESTS],
        guests_storage: ['unknown', 'These guests can move only if another node has a suitable storage for their disks', 'Choose the storage in the window Migrate of the guest', GUESTS],
        guests_container: ['info', 'These containers restart when they are moved', '', GUESTS],
        guests_device: ['warning', 'These guests use a device or a CD of this node and cannot move while they run', 'Shut them down before the maintenance', GUESTS],
        guests_no_target: ['warning', 'No other online node can take these guests', 'Shut them down before the maintenance, or see in the window Migrate what is missing', GUESTS],
        guests_unread: ['unknown', 'It is not known whether these guests can move', 'Open the window Migrate of the guest', GUESTS],
        guests_state: ['unknown', 'The state of these guests is not known, so they may run', 'Check these guests and the service pvestatd on the node', GUESTS],
        guests_hidden: ['unknown', 'You may not see all guests, so some can be missing here', 'Ask an administrator to check it', GUESTS],

        memory_ok: ['ok', 'The free memory of the other nodes is larger than the memory of the running guests', '', SUMMARY],
        memory_short: ['warning', 'The other nodes have less free memory than the running guests may use', 'Stop guests that are not needed, or shut some down before the maintenance', SUMMARY],
        memory_largest: ['warning', 'The largest running guest fits on no other node', 'Free memory on one node, or shut the guest down before the maintenance', SUMMARY],

        tasks_none: ['ok', 'No task runs on this node', '', TASKS],
        tasks_running: ['warning', 'Tasks still run on this node', 'Wait until they have ended', TASKS],
        tasks_hidden: ['unknown', 'You may not see all tasks of this node', 'Ask an administrator to check it', TASKS],
        guests_locked: ['warning', 'These guests are locked by an operation that has not ended', 'Wait until it has ended. If no task runs, look at the last task of the guest', GUESTS],

        backup_none: ['ok', 'There are no guests on this node', '', BACKUP],
        backup_ok: ['ok', 'All guests have a backup that is not older than 7 days', '', BACKUP],
        backup_missing: ['warning', 'No backup was found for these guests', 'Make a backup before the maintenance', BACKUP],
        backup_unseen: ['unknown', 'No backup of these guests was found, but not all backups could be read', 'Check by hand whether the guests have a backup', BACKUP],
        backup_old: ['warning', 'The newest backup of these guests is older than 7 days', 'Make a new backup before the maintenance', BACKUP],
        backup_failed: ['warning', 'The check of the newest backup of these guests has failed', 'Make a new backup before the maintenance', BACKUP],
        backup_no_storage: ['unknown', 'No storage for backups can be seen from this node', 'Check by hand whether the guests have a backup', BACKUP],
        backup_unread: ['unknown', 'The backups on these storages could not be read', 'Check the connection to the storage', BACKUP],
        backup_hidden: ['unknown', 'You may not see all backups, so some can be missing here', 'Ask an administrator to check it', BACKUP],

        san_ok: ['ok', 'All known paths to SAN volumes work', '', {tab: 'san'}],
        san_none: ['ok', 'No SAN volume with several paths is known', '', {tab: 'san'}],
        san_other: ['unknown', 'Proxmox VE does not manage some volumes with several paths on these nodes, so their paths are not known', 'Look in the node shell: multipath -ll', {dctab: 'san'}],
        san_unknown: ['unknown', 'The paths are not known for all nodes', 'Check the services multipathd and pvestatd on the nodes', {dctab: 'san'}],
        rdma_ok: ['ok', 'All paths of the NVMe/RDMA and iSER storages work', '', STORAGE],
        rdma_degraded: ['warning', 'Some paths to these NVMe/RDMA or iSER storages do not work', 'Check the network and the port of the storage system for the lost path. The page Storage inventory of the node shows the reason', STORAGE],
        rdma_lost: ['critical', 'No path works to these NVMe/RDMA or iSER storages', 'Check the storage system and the network to it. The page Storage inventory of the node shows the reason', STORAGE],
        rdma_unknown: ['unknown', 'The paths of the NVMe/RDMA and iSER storages are not known for these nodes or storages', 'Open the page Storage inventory of these nodes', STORAGE],
        sriov_ok: ['ok', 'The virtual functions are as in the saved settings', '', SRIOV],
        sriov_none: ['info', 'No adapter with virtual functions was found', '', SRIOV],
        sriov_unsaved: ['warning', 'The virtual functions of these adapters are not saved and are gone after a restart', 'Save the number of virtual functions on the page SR-IOV of the node', SRIOV],
        ups_ok: ['ok', 'No problem with a UPS was found, or no UPS is set up', '', {tab: 'pve-toolkit-ups'}]
    };
    M.RULES = RULES;

    // Order of the lines: what stops the maintenance comes first.
    const RANK = {critical: 0, warning: 1, unknown: 2, info: 3, ok: 4};

    // Turn the short target of a rule into one for S.openPage().
    function openTarget(node, target) {
        if (!target) { return null; }
        return target.dctab ? {select: 'root', dctab: target.dctab} : {select: 'node/' + node, tab: target.tab};
    }

    // One line of the table. "more" may have: value (the numbers), items (the
    // names of guests or other objects, also shown one by one in the details)
    // and reason (why something could not be read).
    M.line = function (node, code, more) {
        const [severity, message, advice, open] = RULES[code];
        return {code, severity, message, advice, open: openTarget(node, open), value: '', items: [], reason: '', ...more};
    };

    // A line for a request without a usable answer.
    M.unread = function (node, failure) {
        return M.line(node, failure.reason === 'forbidden' ? 'forbidden' : 'unread',
            {reason: failure.reason === 'forbidden' ? '' : failure.text});
    };

    // Names for one table cell, for example "101 (mail), 102 (web) +3".
    M.nameList = function (items) {
        const rest = items.length - MAX_NAMES;
        return items.slice(0, MAX_NAMES).join(', ') + (rest > 0 ? ' +' + rest : '');
    };

    M.guestName = guest => guest.vmid + (guest.name ? ' (' + guest.name + ')' : '');

    // Whether the user has a privilege on a path like /vms, or on one object
    // below it. PVE lists 1 for a privilege that also counts for all objects
    // below the path, and 0 for one that counts for the path alone.
    M.allowed = function (permissions, base, privilege, object) {
        const own = object && permissions[base + '/' + object];
        return own ? own[privilege] !== undefined : Number((permissions[base] || {})[privilege]) === 1;
    };

    // ---- Quorum ---------------------------------------------------------

    // Votes of the QDevice: {all, now}, or null if they are not known. PVE
    // gives it one vote, or one less than there are nodes with "LMS".
    // "qdevice" is what its service says, "saved" what corosync.conf says. PVE
    // gives an empty answer without a QDevice, but also if its service is
    // stopped, so only "saved" tells them apart.
    function qdeviceVotes(qdevice, saved, nodeCount) {
        const running = Object.keys(qdevice).length > 0;
        if (!running && (!saved || typeof saved.configured !== 'boolean')) { return null; }
        if (!running && !saved.configured) { return {all: 0, now: 0}; }
        const algorithm = String((running ? qdevice.Algorithm : saved.algorithm) || '');
        const all = /fifty|ffsplit/i.test(algorithm) ? 1 : /lms|last man/i.test(algorithm) ? nodeCount - 1 : null;
        return all === null ? null : {all, now: qdevice.State === 'Connected' ? all : 0};
    }

    // Whether the cluster has the quorum now: true, false, or null if it is not
    // known. PVE renews "quorate" in /cluster/status only when a node comes or
    // goes. The row in the state of HA is always current.
    function quorateNow(ha) {
        const row = (ha || []).find(entry => entry.type === 'quorum');
        return row && ['0', '1'].includes(String(row.quorate)) ? Number(row.quorate) === 1 : null;
    }

    // Whether PVE gave one row for each node, among them this node, with a
    // clear yes or no for "online" and "quorate". A node without a cluster has
    // the number 0, the nodes of a cluster count from 1.
    function completeStatus(node, status) {
        const cluster = status.find(row => row.type === 'cluster');
        const rows = status.filter(row => row.type === 'node');
        const names = rows.map(row => row.name);
        const flag = value => ['0', '1'].includes(String(value));
        if (!names.includes(node) || new Set(names).size !== names.length || !rows.every(row => flag(row.online))) { return false; }
        return cluster ? flag(cluster.quorate) && names.length === Number(cluster.nodes) : names.length === 1 && String(rows[0].nodeid) === '0';
    }

    // Whether the settings of corosync name the same nodes with usable votes.
    // Corosync counts one vote for a node without a number.
    function completeVotes(status, votes) {
        const names = votes.map(row => row.name || row.node);
        return names.length === status.filter(row => row.type === 'node').length && new Set(names).size === names.length &&
            status.every(row => row.type !== 'node' || names.includes(row.name)) &&
            votes.every(row => /^\d+$/.test(row.quorum_votes ?? 1));
    }

    // "status" is /cluster/status, "votes" is /cluster/config/nodes, "ha" is
    // /cluster/ha/status/current. For "qdevice" and "saved" see qdeviceVotes().
    // An answer that could not be read is null. The caller names its error, so
    // here only the lines are given that are certain without it.
    M.quorumLines = function (node, {status, votes, qdevice, saved, ha}) {
        const quorate = quorateNow(ha);
        if (quorate === false) { return [M.line(node, 'quorum_lost')]; }
        if (!status) { return []; }
        const cluster = status.find(row => row.type === 'cluster');
        // Without the row of this node nobody knows whether it is alone.
        if (!completeStatus(node, status)) { return [M.line(node, 'unread')]; }
        if (!cluster) { return [M.line(node, 'standalone')]; }
        if (quorate === null && Number(cluster.quorate) !== 1) { return [M.line(node, 'quorum_lost')]; }
        const others = status.filter(row => row.type === 'node' && row.name !== node);
        const offline = others.filter(row => Number(row.online) !== 1).map(row => row.name).sort();
        const lines = offline.length ? [M.line(node, 'nodes_offline', {items: offline})] : [];
        if (!votes || !qdevice) { return lines; }
        if (!completeVotes(status, votes)) { return [...lines, M.line(node, 'unread')]; }
        const device = qdeviceVotes(qdevice, saved, votes.length);
        if (!device) { return [...lines, M.line(node, 'qdevice_unknown')]; }
        if (device.now < device.all) { lines.push(M.line(node, 'qdevice_offline')); }
        const count = rows => rows.reduce((sum, row) => sum + Number(row.quorum_votes ?? 1), 0);
        const online = new Set(others.filter(row => Number(row.online) === 1).map(row => row.name));
        const needed = Math.floor((count(votes) + device.all) / 2) + 1;
        const left = count(votes.filter(row => online.has(row.name || row.node))) + device.now;
        // Enough votes mean nothing if the quorum may be lost already.
        if (left >= needed && quorate === null) { return [...lines, M.line(node, 'unread')]; }
        // Without the state of HA the worse case is shown.
        const code = left >= needed ? 'quorum_kept' : !ha || M.haActive(ha) ? 'quorum_ha' : 'quorum_loss';
        return [...lines, M.line(node, code, {value: PVEToolkitI18n.format('votes left: {0}, needed: {1}', [left, needed])})];
    };

    // ---- High availability ----------------------------------------------

    // The resources that HA keeps running now. Stopped ones do not matter.
    function activeResources(rows) {
        return rows.filter(row => row.type === 'service' && row.state !== 'ignored' &&
            !['stopped', 'disabled', 'ignored'].includes(row.request_state));
    }

    const isDisarmed = rows => rows.some(row => row.type === 'fencing' && ['disarming', 'disarmed'].includes(row['armed-state']));

    M.haActive = rows => !isDisarmed(rows) && activeResources(rows).length > 0;

    // What happens to the active resources of this node when it goes down.
    function haCode(rows, node, policy, count) {
        const manager = rows.find(row => row.type === 'lrm' && row.node === node) || {};
        if (manager['maintenance-requested']) { return count ? 'ha_waiting' : 'ha_maintenance'; }
        if (!count) { return 'ha_none'; }
        if (isDisarmed(rows)) { return 'ha_disarmed'; }
        return policy === 'migrate' ? 'ha_moves' : 'ha_stops';
    }

    // "rows" is /cluster/ha/status/current, "options" is /cluster/options.
    M.haLines = function (node, rows, options) {
        const broken = rows.filter(row => row.type === 'service' && ['error', 'fence', 'recovery'].includes(row.crm_state));
        const here = activeResources(rows).filter(row => row.node === node && !broken.includes(row));
        const policy = options.ha && options.ha.shutdown_policy;
        const lines = [M.line(node, haCode(rows, node, policy, here.length), {items: here.map(row => row.sid)})];
        return broken.length ? [M.line(node, 'ha_error', {items: broken.map(row => row.sid)}), ...lines] : lines;
    };

    // ---- Guests ---------------------------------------------------------

    // Whether a VM uses something of this node that a running VM cannot take
    // along. The window Migrate of PVE judges the same answer in this way.
    function usesLocalDevice(guest, answer) {
        const mapped = answer['mapped-resource-info'] || {};
        return answer.local_resources.some(name => !mapped[name]) ||
            Object.values(mapped).some(resource => !resource['live-migration']) ||
            answer.local_disks.some(disk => disk.cdrom && !String(disk.volid).includes('vm-' + guest.vmid + '-cloudinit'));
    }

    // The rule for one running guest. "answer" is what PVE says about its
    // migration, or null. "others" are the names of the other online nodes.
    M.guestCode = function (guest, answer, others) {
        const container = guest.type === 'lxc';
        const refused = answer && answer[container ? 'not-allowed-nodes' : 'not_allowed_nodes'];
        if (!refused || !container && !(Array.isArray(answer.local_disks) && Array.isArray(answer.local_resources))) { return 'guests_unread'; }
        if (!container && usesLocalDevice(guest, answer)) { return 'guests_device'; }
        // PVE can copy a disk to another storage while the VM runs. So a
        // storage that is missing on the other node does not rule it out, but
        // this answer does not tell whether another storage fits there.
        const reasons = name => Object.keys(refused[name] || {});
        const targets = others.filter(name => reasons(name).every(reason => reason === 'unavailable_storages'));
        if (!targets.length) { return 'guests_no_target'; }
        if (container) { return 'guests_container'; }
        if (targets.every(name => reasons(name).length)) { return 'guests_storage'; }
        return answer.local_disks.length ? 'guests_disks' : 'guests_free';
    };

    // "answers" has one {guest, answer} for each running guest.
    M.guestLines = function (node, answers, others) {
        const groups = {};
        answers.forEach(({guest, answer}) => {
            const code = others.length ? M.guestCode(guest, answer, others) : 'guests_alone';
            (groups[code] = groups[code] || []).push(M.guestName(guest));
        });
        const lines = Object.keys(groups).map(code => M.line(node, code, {items: groups[code]}));
        return lines.length ? lines : [M.line(node, 'guests_none')];
    };

    // Compare the memory that the running guests may use with the free memory
    // of the other online nodes. An estimate: HA and PVE choose the nodes.
    M.memoryLines = function (node, guests, others) {
        if (!guests.length || !others.length) { return []; }
        const sizes = guests.map(guest => S.rrdNumber(guest.maxmem));
        const free = others.map(row => S.rrdNumber(row.mem) === null || !(S.rrdNumber(row.maxmem) > 0) ? null : row.maxmem - row.mem);
        if (sizes.includes(null) || free.includes(null)) { return [M.line(node, 'unread')]; }
        const sum = values => values.reduce((total, value) => total + value, 0);
        const compare = (guest, other) => ({value: PVEToolkitI18n.format('guests: {0}, free: {1}', [guest, other].map(S.formatBytes))});
        const largest = Math.max(...sizes), room = Math.max(...free);
        if (sum(sizes) > sum(free)) { return [M.line(node, 'memory_short', compare(sum(sizes), sum(free)))]; }
        if (largest > room) { return [M.line(node, 'memory_largest', compare(largest, room))]; }
        return [M.line(node, 'memory_ok', compare(sum(sizes), sum(free)))];
    };

    // ---- Tasks ----------------------------------------------------------

    // An open console is a task too, but nothing is lost when it closes.
    const CONSOLES = ['vncproxy', 'vncshell', 'termproxy', 'spiceproxy', 'spiceshell'];

    M.taskLines = function (node, tasks, guests) {
        const running = tasks.filter(task => !task.endtime && !CONSOLES.includes(task.type));
        const locked = guests.filter(guest => guest.lock);
        const lines = [];
        if (running.length) { lines.push(M.line(node, 'tasks_running', {items: running.map(task => task.type + (task.id ? ' ' + task.id : ''))})); }
        if (locked.length) { lines.push(M.line(node, 'guests_locked', {items: locked.map(guest => M.guestName(guest) + ': ' + guest.lock)})); }
        return lines.length ? lines : [M.line(node, 'tasks_none')];
    };

    // ---- Backups --------------------------------------------------------

    // The newest backup of each guest: Map of VM ID to a row of the storage.
    function newestBackups(rows) {
        const newest = new Map();
        rows.filter(row => Number(row.ctime) > 0).forEach(row => {
            const known = newest.get(Number(row.vmid));
            if (!known || row.ctime > known.ctime) { newest.set(Number(row.vmid), row); }
        });
        return newest;
    }

    // "rows" are the backups of all storages, "now" is the time in seconds.
    // "complete" tells whether the user sees all backups.
    M.backupLines = function (node, guests, rows, now, complete) {
        const absent = complete ? 'backup_missing' : 'backup_unseen';
        const newest = newestBackups(rows), groups = {[absent]: [], backup_old: [], backup_failed: []};
        guests.forEach(guest => {
            const backup = newest.get(Number(guest.vmid)), name = M.guestName(guest);
            const days = backup && Math.floor((now - backup.ctime) / 86400);
            if (!backup) { groups[absent].push(name); return; }
            if (backup.verification && backup.verification.state === 'failed') { groups.backup_failed.push(name); }
            if (now - backup.ctime > M.BACKUP_DAYS * 86400) {
                groups.backup_old.push(name + ': ' + PVEToolkitI18n.format('{0} days', [days]));
            }
        });
        const lines = Object.keys(groups).filter(code => groups[code].length).map(code => M.line(node, code, {items: groups[code]}));
        return lines.length ? lines : [M.line(node, guests.length ? 'backup_ok' : 'backup_none')];
    };

    // ---- SAN and modules ------------------------------------------------

    // A problem from the tab "Requires attention" as a line of this table.
    M.fromAlert = function (node, alert) {
        const object = alert.resource === node ? '' : alert.resource;
        const where = alert.node && alert.node !== node ? alert.node : '';
        // The restart that SR-IOV waits for is usually part of the maintenance.
        const severity = alert.code === 'sriov_reboot' ? 'info' : alert.severity;
        return {code: alert.code || 'alert', severity, message: alert.message, advice: alert.advice || '',
            open: alert.open || null, value: alert.value || '', items: [object, where].filter(Boolean),
            reason: alert.reason || '', incomplete: Boolean(alert.incomplete) || alert.code === 'ups_page'};
    };

    // Guests move to the other nodes, so their paths count as well.
    M.sanLines = function (node, san, online) {
        if (san.unchecked) { return [M.line(node, 'forbidden')]; }
        if (san.failed) { return [M.unread(node, {reason: 'failed', text: san.failed})]; }
        const lines = S.sanProblems(san, online).map(alert => M.fromAlert(node, alert));
        if (S.sanIncomplete(san, online)) { lines.push(M.line(node, 'san_unknown')); }
        // PVE only counts the volumes that it does not manage.
        const other = online.filter(name => san.nodes[name] && Number(san.nodes[name]['other-maps']) > 0);
        if (other.length) { lines.push(M.line(node, 'san_other', {items: other.map(name => name + ': ' + san.nodes[name]['other-maps'])})); }
        return lines.length ? lines : [M.line(node, san.luns.length ? 'san_ok' : 'san_none')];
    };

    // ---- NVMe/RDMA and iSER storages of PVE Toolkit --------------------------

    // PVE does not list their paths with the SAN volumes; each node reports
    // them in /nodes/{node}/toolkit/storage-paths.
    const PATH_TYPES = ['pvetk-nvme-rdma', 'pvetk-iser'];

    // The nodes whose paths have to be asked: [{node, configured}].
    // "storages" is the list of PVE, or null if it could not be read.
    // "complete" tells whether the user sees all storages. If not, every node
    // is asked, because a hidden storage may be one of these types.
    M.pathNodes = function (storages, nodes, complete) {
        const own = (storages || []).filter(row => PATH_TYPES.includes(row.type) && !Number(row.disable));
        return nodes.map(node => ({node, configured: own.filter(row => !row.nodes || String(row.nodes).split(',').includes(node))
            .map(row => row.storage)})).filter(row => row.configured.length || !complete);
    };

    // A row of the report that can be judged: it names a storage and a state.
    const pathRow = row => Boolean(row) && typeof row.storage === 'string' && row.storage !== '' && typeof row.state === 'string';

    // Count the working paths of each storage in the report of one node.
    // Returns a Map: storage -> {live, total}.
    function pathCounts(rows) {
        const storages = new Map();
        rows.filter(pathRow).forEach(row => {
            const count = storages.get(row.storage) || {live: 0, total: 0};
            count.total += 1;
            if (row.state === 'live') { count.live += 1; }
            storages.set(row.storage, count);
        });
        return storages;
    }

    // What the answer of one node leaves open: the node itself if its report
    // failed or has a row that cannot be judged, and each storage of the
    // node that the report does not name. The node may have another
    // configuration than the cluster at the time of the read.
    // A node without the package (status 501) and without a configured
    // storage has no such paths.
    function pathGaps(report, counts) {
        if (report.failure) {
            return report.configured.length || report.failure.status !== 501 ? [report.node] : [];
        }
        const gaps = report.configured.filter(storage => !counts.has(storage)).map(storage => storage + ' (' + report.node + ')');
        return report.rows.every(pathRow) ? gaps : [report.node, ...gaps];
    }

    // "reports" are the answers of the asked nodes: {node, configured, rows},
    // or {node, configured, failure} with the object of S.failure() and the
    // HTTP status. A lost path that one node reports stays next to the
    // nodes and storages that are not known.
    M.toolkitPathLines = function (node, reports) {
        const groups = {rdma_lost: [], rdma_degraded: [], rdma_unknown: []};
        let seen = 0;
        reports.forEach(report => {
            const counts = pathCounts(report.failure ? [] : report.rows);
            groups.rdma_unknown.push(...pathGaps(report, counts));
            counts.forEach((count, storage) => {
                seen += 1;
                const code = !count.live ? 'rdma_lost' : count.live < count.total ? 'rdma_degraded' : null;
                if (code) { groups[code].push(storage + ' (' + report.node + '): ' + count.live + ' / ' + count.total); }
            });
        });
        const lines = Object.keys(groups).filter(code => groups[code].length).map(code => M.line(node, code, {items: groups[code]}));
        return lines.length || !seen ? lines : [M.line(node, 'rdma_ok')];
    };

    // The lines of the SAN check: those of PVE and those of the Toolkit
    // storages. "No SAN volume is known" would be wrong next to the latter.
    M.pathLines = function (san, toolkit) {
        return toolkit.length ? [...san.filter(line => line.code !== 'san_none'), ...toolkit] : san;
    };

    // Adapters with virtual functions that no saved setting brings back.
    M.unsavedAdapters = adapters => adapters.filter(row => row.current_vfs > 0 && !row.persisted)
        .map(row => row.pci + (row.iface ? ' (' + row.iface + ')' : ''));

    // ---- Result ---------------------------------------------------------

    M.sorted = lines => lines.slice().sort((a, b) => RANK[a.severity] - RANK[b.severity]);

    // The words for the whole result, by the states that all pages use.
    M.VERDICTS = {
        Degraded: 'Do not start the maintenance yet',
        'Action required': 'Look at the warnings before the maintenance',
        Healthy: 'Nothing was found that stands in the way',
        Partial: 'Nothing was found that stands in the way, but some checks have no result',
        Unknown: 'The checks have no result'
    };
    M.verdict = function (lines) {
        const has = severity => lines.some(line => line.severity === severity);
        const severity = has('critical') ? 'critical' : has('warning') ? 'warning' : 'ok';
        const missing = lines.filter(line => line.severity === 'unknown' || line.incomplete).length;
        const coverage = !missing ? 'complete' : missing < lines.length ? 'partial' : 'none';
        const state = S.overallState(severity, coverage);
        return {state, text: M.VERDICTS[state], missing};
    };
}());
