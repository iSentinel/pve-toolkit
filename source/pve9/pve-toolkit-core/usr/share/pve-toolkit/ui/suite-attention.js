/* Problems for the tab "Requires attention" of the overview that are not in
 * the list of nodes: inside the modules UPS, SR-IOV and Time Sync, and lost
 * paths to SAN volumes.
 *
 * The overview asks again every 30 seconds, so a check must use a short
 * answer of the node. It must not start slow programs there. The nodes only
 * read; nothing is changed.
 */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;

    // A node that needs longer than this for one answer counts as silent.
    var CHECK_TIMEOUT_MS = 10000;

    // The words for each problem: how serious it is, what is wrong, what to
    // do, and the tab of the node page to open.
    var TIMESYNC = 'pve-toolkit-timesync', SRIOV = 'pve-toolkit-sriov', UPS = 'pve-toolkit-ups';
    var RULES = {
        chrony_stopped: ['warning', 'The time service chrony does not run', 'Start chrony on the page System of the node', 'services'],
        clock_unsynchronized: ['warning', 'The clock of the node is not synchronized', 'Check the time sources of the node and the network to them', TIMESYNC],
        no_time_source: ['warning', 'No time source can be used', 'Check the time sources of the node and the network to them', TIMESYNC],
        time_unknown: ['warning', 'A part of the time state could not be read', 'Look at the page Time Sync of the node. It names the part and the reason', TIMESYNC],
        sriov_recovery: ['critical', 'An interrupted SR-IOV restore must be checked by hand', 'Do not restart the node. Look at the page SR-IOV of the node', SRIOV],
        sriov_reboot: ['warning', 'SR-IOV changes wait for a restart of the node', 'Restart the node when its guests can be stopped or moved', SRIOV],
        restore_failed: ['warning', 'The virtual functions were not restored when the node started', 'Read the reason in the node shell: journalctl -b -u pve-toolkit-sriov-restore', SRIOV],
        restore_unknown: ['warning', 'It is not known whether the virtual functions were restored when the node started', 'Look in the node shell: systemctl status pve-toolkit-sriov-restore', SRIOV],
        'count-drift': ['warning', 'The number of virtual functions differs from the saved settings', 'Compare the adapter with its saved settings on the page SR-IOV of the node', SRIOV],
        'mac-drift': ['warning', 'MAC addresses of virtual functions differ from the saved settings', 'Compare the adapter with its saved settings on the page SR-IOV of the node', SRIOV],
        'recovery-held': ['critical', 'An interrupted change of virtual functions must be checked by hand', 'Look at the page SR-IOV of the node before you change the adapter', SRIOV],
        unknown: ['warning', 'The virtual functions cannot be compared with the saved settings', 'Look at the page SR-IOV of the node', SRIOV],
        ups_page: ['info', 'The UPS state is not checked here', 'The node that serves this page needs the current UPS package, and you need permission to read that node. Then reload the page', UPS],
        // PVE's own words for the state of a volume on one node.
        degraded: ['warning', 'Some paths to this SAN volume do not work', 'Check the network and the port of the storage system for the lost path', 'san'],
        failed: ['critical', 'No path to this SAN volume works', 'Check the storage system and the network to it', 'san'],
        missing: ['critical', 'This SAN volume is missing on the node', 'Check on the storage system that the node may use the volume', 'san'],
        paths_unknown: ['warning', 'The paths to this SAN volume are not known', 'Check the services multipathd and pvestatd on the node', 'san'],
        san_no_answer: ['warning', 'The state of the SAN paths cannot be read', 'Open the page SAN of the Datacenter and read the error there', 'san'],
        no_answer: ['warning', 'The state of this module cannot be read', 'Check that the service of the module runs and that all nodes have the same PVE Toolkit packages', 'summary']
    };

    // These lines are about missing data: the list may lack a problem.
    var INCOMPLETE = ['time_unknown', 'restore_unknown'];

    // One line of the list. "more" may name the object, for example an
    // adapter, a value, or the reason for the window with the details.
    function line(node, source, code, more) {
        var rule = RULES[code], extra = more || {};
        return S.alert(rule[0], source, extra.object || node, rule[1], extra.value,
            Object.assign(S.nodeStep(node, rule[3], rule[2]), {code: code, reason: extra.reason, incomplete: INCOMPLETE.includes(code)}));
    }

    // Each reader below gets the answer of one node and returns the lines
    // for the list. It returns null for an answer that it cannot use.
    // Yes, no, or null if the node could not read this value.
    function isSignal(value) { return value === null || typeof value === 'boolean'; }

    // The reasons why the node could not read a part of its time state.
    function timeUnknown(data) {
        var errors = data.observation_errors || {}, parts = [];
        if (data.chrony_installed && data.chrony_active === null) { parts.push('chrony_active'); }
        if (data.ntp_synchronized === null) { parts.push('ntp_synchronized'); }
        if (data.chrony_active && errors.source_health) { parts.push('source_health'); }
        return parts.map(function (part) { return errors[part] || part; });
    }

    S.timesyncProblems = function (node, data) {
        var code = null, lines = [], unknown;
        if (!data || typeof data.chrony_installed !== 'boolean' || !isSignal(data.chrony_active) ||
                !isSignal(data.ntp_synchronized) || !data.source_health || typeof data.source_health.selected !== 'string') { return null; }
        unknown = timeUnknown(data);
        // The first cause explains the others. A node may use another time
        // service, so missing chrony alone is not a problem.
        if (data.chrony_installed && data.chrony_active === false) { code = 'chrony_stopped'; }
        else if (data.ntp_synchronized === false) { code = 'clock_unsynchronized'; }
        else if (data.chrony_active && !data.source_health.selected && !(data.observation_errors || {}).source_health) { code = 'no_time_source'; }
        if (code) { lines.push(line(node, 'Time Sync', code)); }
        if (unknown.length) { lines.push(line(node, 'Time Sync', 'time_unknown', {reason: unknown.join('; ')})); }
        return lines;
    };

    // One adapter that differs from its settings. Only a different number of
    // virtual functions needs both numbers.
    function validDrift(row) {
        return !!row && typeof row.observation === 'string' && (row.observation !== 'count-drift' ||
            (Number.isInteger(row.current_vfs) && Number.isInteger(row.desired_vfs)));
    }

    S.sriovProblems = function (node, data) {
        var restore = data && data.restore, reboot = data && data.reboot, lines = [];
        if (!restore || !restore.service || typeof restore.service.observation !== 'string' ||
                !Array.isArray(restore.runtime_drift) || !restore.runtime_drift.every(validDrift) ||
                !reboot || typeof reboot.required !== 'boolean') { return null; }
        if (reboot.manual_recovery_required) { lines.push(line(node, 'SR-IOV', 'sriov_recovery')); }
        else if (reboot.required) { lines.push(line(node, 'SR-IOV', 'sriov_reboot')); }
        // The service has not run yet if the package was installed after the
        // start of the node ("unconfirmed"), so that is not a problem.
        var service = {failed: 'restore_failed', unknown: 'restore_unknown'}[restore.service.observation];
        if (service) { lines.push(line(node, 'SR-IOV', service, {reason: restore.service.detail})); }
        restore.runtime_drift.forEach(function (row) {
            var known = ['count-drift', 'mac-drift', 'recovery-held'].includes(row.observation);
            lines.push(line(node, 'SR-IOV', known ? row.observation : 'unknown', {
                object: row.pci ? 'SR-IOV ' + row.pci : null, reason: row.message,
                value: row.observation === 'count-drift' ? row.current_vfs + ' / ' + row.desired_vfs : ''}));
        });
        return lines;
    };

    // The lines for one answer, or null for an answer that cannot be used. An
    // error while reading it must not stop the refresh of the whole page.
    function readAnswer(node, answer, read) {
        var data = answer && answer.data;
        if (!data || data.node !== node) { return null; }
        try { return read(node, data); } catch (error) { return null; }
    }

    // Ask one service. Its answer is always inside "data".
    function serviceCheck(path, read) {
        return function (node, ok, fail) {
            S.api(node, path, 'GET', {}, function (answer) {
                var lines = readAnswer(node, answer, read);
                if (lines) { ok(lines); } else { fail({result: {message: 'Invalid server response'}}); }
            }, fail, CHECK_TIMEOUT_MS);
        };
    }

    // The UPS package knows its own answers and words. The browser gets its
    // script from the node that serves this page, as for the UPS pages.
    function upsCheck(node, ok, fail) {
        var ups = (S.moduleInventory[Proxmox.NodeName] || {}).ups;
        function unavailable() { ok([line(node, 'Power Management', 'ups_page')]); }
        if (!S.upsReady(ups)) { unavailable(); return; }
        S.loadUPS(ups, function (ui) {
            if (typeof ui.nodeProblems !== 'function') { unavailable(); return; }
            ui.nodeProblems(S, node, pvetkGettext).then(function (rows) {
                ok(rows.map(function (row) {
                    return S.alert(row.severity, 'Power Management', row.object || node, row.message, '',
                        S.nodeStep(node, UPS, row.advice));
                }));
            }, fail);
        }, unavailable);
    }

    // To add a module: write a check that calls ok(lines) or fail(response).
    S.moduleChecks = {
        timesync: {title: 'Time Sync', ask: serviceCheck('timesync/host', S.timesyncProblems)},
        sriov: {title: 'SR-IOV', ask: serviceCheck('sriov/attention', S.sriovProblems)},
        ups: {title: 'Power Management', ask: upsCheck}
    };

    // Ask the modules of one node one after the other, because a node answers
    // only a few requests at the same time. The lines go into row.problems.
    function checkNode(row, done) {
        var ids = Object.keys(S.moduleChecks).filter(function (id) {
            var mod = row.modules[id];
            return mod && mod.ready === true && mod.installed === true;
        });
        function next() {
            var id = ids.shift(), check = S.moduleChecks[id];
            if (!id) { done(row); return; }
            // Another view may have found that the node does not answer. The
            // modules left are not checked, so the list is not complete.
            if (!S.nodeApiAvailable(row.node)) { row.unchecked = true; done(row); return; }
            check.ask(row.node, function (lines) {
                row.problems = row.problems.concat(lines);
                if (lines.some(function (problem) { return problem.incomplete; })) { row.unchecked = true; }
                next();
            }, function (response) {
                // Without the permission there is nothing to repair, but the
                // list is not complete.
                var failure = S.failure(response, 'No answer');
                if (failure.reason === 'forbidden') { row.unchecked = true; }
                else { row.problems.push(line(row.node, check.title, 'no_answer', {reason: failure.text})); }
                next();
            });
        }
        row.problems = [];
        next();
    }

    // A list of nodes with one report each, as PVE gives it.
    function nodeReports(value) {
        return !!value && typeof value === 'object' && !Array.isArray(value) && Object.values(value).every(function (report) {
            return !!report && typeof report === 'object' && typeof report.state === 'string';
        });
    }

    // Ask PVE for the paths to the SAN volumes of all nodes. PVE collects them
    // on every node, usually every 10 seconds, so nothing is scanned here.
    S.loadSanStatus = function (done) {
        S.clusterApi('/cluster/san/status', function (data) {
            var valid = nodeReports(data.nodes) && Array.isArray(data.luns) && data.luns.every(function (lun) {
                return !!lun && typeof lun.wwid === 'string' && lun.wwid !== '' && nodeReports(lun.nodes);
            });
            done(valid ? {luns: data.luns, nodes: data.nodes} : {failed: S.apiErrorMessage({result: {message: 'Invalid server response'}}, 'No answer')});
        }, function (response) {
            // No permission, or a PVE release without this list: data is
            // missing, but there is nothing to repair.
            var status = S.apiStatus(response);
            done(status === 403 || status === 501 ? {unchecked: true} : {failed: S.apiErrorMessage(response, 'No answer')});
        }, CHECK_TIMEOUT_MS);
    };

    // One line for the volumes of one storage that have the same problem.
    // "rows" are the reports of the nodes about these volumes.
    function sanLine(code, object, rows) {
        var rule = RULES[code];
        var nodes = rows.map(function (row) { return row.node; });
        var names = nodes.filter(function (node, index) { return nodes.indexOf(node) === index; }).sort();
        // Show the volume with the fewest working paths.
        var counted = rows.map(function (row) { return row.report; }).filter(function (report) {
            return Number.isInteger(report['paths-active']) && Number.isInteger(report['paths-total']);
        }).sort(function (a, b) { return a['paths-active'] - b['paths-active']; })[0];
        return S.alert(rule[0], 'SAN', object, rule[1],
            counted ? counted['paths-active'] + ' / ' + Math.max(counted['paths-total'], counted['paths-expected'] || 0) : '',
            {node: names.join(', '), advice: rule[2],
                open: names.length === 1 ? {select: 'node/' + names[0], tab: rule[3]} : {select: 'root', dctab: rule[3]}});
    }

    // The lines for the answer of S.loadSanStatus. Only the given nodes count:
    // a node that is offline is a problem of its own.
    S.sanProblems = function (san, nodes) {
        var groups = {}, rule = RULES.san_no_answer;
        if (san.failed) {
            return [S.alert(rule[0], 'SAN', 'SAN', rule[1], '', {advice: rule[2], reason: san.failed, open: {select: 'root', dctab: rule[3]}})];
        }
        (san.luns || []).forEach(function (lun) {
            var object = lun['used-by-storage'] || lun['multipath-storage'] || lun.name || lun.wwid;
            nodes.forEach(function (node) {
                var report = lun.nodes[node];
                if (!report || report.state === 'optimal') { return; }
                var code = ['degraded', 'failed', 'missing'].includes(report.state) ? report.state : 'paths_unknown';
                var group = groups[code + '|' + object] = groups[code + '|' + object] || {code: code, object: object, rows: []};
                group.rows.push({node: node, report: report});
            });
        });
        return Object.values(groups).map(function (group) { return sanLine(group.code, group.object, group.rows); });
    };

    // Whether something about the paths on these nodes is not known. This is
    // separate from the list of problems: a problem can be fully known, and
    // missing data must not look healthy when no problem is listed.
    S.sanIncomplete = function (san, nodes) {
        if (san.unchecked || san.failed) { return true; }
        return nodes.some(function (node) { return !san.nodes[node] || san.nodes[node].state === 'no-report'; }) ||
            san.luns.some(function (lun) {
                // Without any report nobody can say which nodes need the volume.
                return !Object.keys(lun.nodes).length || nodes.some(function (node) {
                    return lun.nodes[node] && !['optimal', 'degraded', 'failed', 'missing'].includes(lun.nodes[node].state);
                });
            });
    };

    // The storages that cannot work on a node, because a volume of them has no
    // path or is missing there: {"node|storage": true}. An iSCSI storage and
    // the LVM storage on top of its volume are both named.
    S.lostSanStorages = function (san) {
        var lost = {};
        (san.luns || []).forEach(function (lun) {
            Object.keys(lun.nodes).forEach(function (node) {
                if (lun.nodes[node].state !== 'failed' && lun.nodes[node].state !== 'missing') { return; }
                [lun['used-by-storage'], lun['multipath-storage']].forEach(function (storage) {
                    if (storage) { lost[node + '|' + storage] = true; }
                });
            });
        });
        return lost;
    };

    // Ask the modules and the SAN at the same time, then call
    // done(answer of S.loadSanStatus).
    S.loadProblems = function (inventories, onlyNode, done) {
        var waiting = 2, san;
        function ready() { waiting -= 1; if (!waiting) { done(san); } }
        S.loadSanStatus(function (answer) { san = answer; ready(); });
        S.loadModuleProblems(inventories, onlyNode, ready);
    };

    // Add the problems of the modules to the inventories of the nodes. With
    // "onlyNode" the other nodes are not asked.
    S.loadModuleProblems = function (inventories, onlyNode, done) {
        // The UPS view keeps the newest answer of each node. After a refused
        // or failed list of modules that answer must not come back later.
        var ups = window.PVEToolkitUPS;
        inventories.forEach(function (row) {
            if (!row.api && ups && typeof ups.forgetNode === 'function') { ups.forgetNode(row.node); }
        });
        var rows = inventories.filter(function (row) { return row.api && (!onlyNode || row.node === onlyNode); });
        S.mapLimit(rows, checkNode, function () { done(inventories); });
    };
}());
