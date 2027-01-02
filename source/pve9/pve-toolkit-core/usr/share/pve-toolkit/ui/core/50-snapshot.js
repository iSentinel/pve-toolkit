/* PVE Toolkit Core: one snapshot of the cluster: resources, modules and problems. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    // One problem. "next" adds what the overview shows with it: "node" (one
    // name or several), "advice" (what to do) and "open", the place to go to:
    // {select: id in the PVE resource tree, tab: tab of a node page},
    // {select: 'root', dctab: tab of the Datacenter} or
    // {overview: itemId of a tab of the overview itself}.
    S.alert = function (severity, source, resource, message, value, next) {
        return Object.assign({severity:severity, status:'active', source:source, resource:resource, message:message, value:value || ''}, next);
    };
    // Next step for a problem of one node that is solved on a tab of its page.
    S.nodeStep = function (node, tab, advice) {
        return {node: node, advice: advice, open: {select: 'node/' + node, tab: tab}};
    };
    // Open a page of the PVE web interface the way PVE does it: a node page
    // takes its tab from the state "nodetab", the Datacenter from "dctab".
    // The third argument reports the
    // change, which is needed when the page of this node is open already.
    S.openPage = function (target) {
        var workspace = Ext.ComponentQuery.query('pveStdWorkspace')[0];
        if (!workspace) { return; }
        if (target.tab) { Ext.state.Manager.getProvider().set('nodetab', {value: target.tab}, true); }
        if (target.dctab) { Ext.state.Manager.getProvider().set('dctab', {value: target.dctab}, true); }
        workspace.selectById(target.select);
    };
    S.moduleAdvice = {
        'Action required': 'Finish the package setup in the node shell: dpkg --configure -a',
        Degraded: 'Reinstall the package of this module on the node',
        Unknown: 'Check the packages in the node shell: dpkg --audit'
    };
    S.severityRank = {critical: 0, warning: 1, info: 2};
    // Readiness is positive evidence; installation alone is not sufficient.
    S.moduleObservation = function (inventory, id) {
        var mod = inventory && inventory.modules && inventory.modules[id];
        if (!inventory || !inventory.api) { return {state: 'Unavailable', reason: inventory && inventory.error || pvetkGettext('Suite API unavailable')}; }
        if (!mod) { return {state: 'Unknown', reason: pvetkGettext('Module observation is missing')}; }
        if (mod.ready === true && mod.installed === true) {
            return {state: 'Healthy', reason: pvetkGettext('Configured package and runtime are ready')};
        }
        var state = mod.state === 'absent' ? 'Absent' : mod.state === 'unconfigured' ? 'Action required' :
            mod.state === 'unknown' || mod.ready === undefined ? 'Unknown' : 'Degraded';
        return {state: state, reason: mod.readiness_reason || pvetkGettext('Readiness has not been verified')};
    };
    // These storages only connect the node to volumes. PVE reports the size 0
    // for them, so they count as available but not in the capacity.
    S.isConnectionStorage = function (row) {
        return ['iscsi', 'iscsidirect', 'nvmeof', 'pvetk-nvme-rdma', 'pvetk-iser'].indexOf(row.plugintype) !== -1;
    };
    // "san" is the optional answer of S.loadSanStatus.
    S.buildSnapshot = function (resources, inventories, san) {
        var nodes = [], vms = [], observations = [], inventory = {}, alerts = [], moduleVersions = {}, coreBuilds = {},
            maxCpu = 0, usedCpu = 0, maxMem = 0, usedMem = 0, maxDisk = 0, usedDisk = 0,
            down = {}, statesComplete = true, cpuComplete = true, memComplete = true, diskComplete = true, observedNodes = 0, readyNodes = 0, unknownModules = 0,
            cpuNodes = 0, memNodes = 0, sizedStorages = 0, knownStorages = 0;
        Ext.Array.each(inventories || [], function (row) { inventory[row.node] = row; });
        Ext.Array.each(resources || [], function (row) {
            if (!row) { return; }
            if (row.type === 'node') { nodes.push(row); }
            else if (row.type === 'qemu' || row.type === 'lxc') { vms.push(row); }
            else if (row.type === 'storage') { observations.push(row); }
        });
        Ext.Array.each(nodes, function (node) {
            var online = node.status === 'online', rawCpu = S.rrdNumber(node.cpu), rawMem = S.rrdNumber(node.mem),
                cores = S.rrdNumber(node.maxcpu), total = S.rrdNumber(node.maxmem), inv = inventory[node.node],
                cpu = online && rawCpu !== null && cores > 0 ? rawCpu * 100 : null,
                mem = online && rawMem !== null && total > 0 ? S.pct(rawMem, total) : null;
            if (cpu === null) { cpuComplete = false; } else { cpuNodes += 1; maxCpu += cores; usedCpu += rawCpu * cores; }
            if (mem === null) { memComplete = false; } else { memNodes += 1; maxMem += total; usedMem += rawMem; }
            function problem(severity, source, message, value, tab, advice) {
                alerts.push(S.alert(severity, source, node.node, message, value, S.nodeStep(node.node, tab, advice)));
            }
            // A node that does not answer is one problem, not one per check
            // and storage.
            if (!online) { down[node.node] = true; }
            if (node.status === 'offline') { problem('critical', 'Proxmox', 'Node is offline', 'offline', 'summary', 'Check the power and the network of the node'); return; }
            if (!online) { problem('warning', 'Proxmox', 'Node status is unknown', 'Unknown', 'summary', 'Check the cluster network and the service pvestatd on the node'); return; }
            if (cpu !== null && cpu >= 80) { problem(cpu >= 90 ? 'critical' : 'warning', 'Resources', 'Node CPU utilization is high', S.formatPct(cpu), 'summary', 'Find the guest that uses the CPU, limit it or move it to another node'); }
            if (mem !== null && mem >= 85) { problem(mem >= 95 ? 'critical' : 'warning', 'Resources', 'Node memory utilization is high', S.formatPct(mem), 'summary', 'Stop guests or move them to another node'); }
            if (inv && inv.forbidden) { statesComplete = false; return; }
            if (!inv || !inv.api) { problem('warning', 'PVE Toolkit', inv && inv.error || 'Suite API unavailable', 'Unavailable', 'services', 'Check that PVE Toolkit is installed on the node and that pvedaemon and pveproxy run'); return; }
            observedNodes += 1;
            if (inv.core && inv.core !== S.version) { problem('warning', 'PVE Toolkit', 'Core version differs from this UI', inv.core + ' / ' + S.version, 'summary', 'Install the same PVE Toolkit version on all nodes, then reload this page'); }
            if (inv.core_observed) { (coreBuilds[inv.core_observed] = coreBuilds[inv.core_observed] || []).push(node.node); }
            var nodeReady = !!inv.core;
            if (!inv.core) { unknownModules += 1; problem('warning', 'PVE Toolkit', 'Core package configuration has not been verified', 'Unknown', 'summary', S.moduleAdvice['Action required']); }
            Ext.Array.each(S.order, function (id) {
                var mod = inv.modules[id], status = S.moduleObservation(inv, id);
                if (status.state === 'Unknown') { unknownModules += 1; }
                if (status.state !== 'Healthy' && status.state !== 'Absent') { nodeReady = false; problem(status.state === 'Degraded' ? 'critical' : 'warning', S.modules[id].title, status.reason, status.state, 'summary', S.moduleAdvice[status.state]); }
                if (!mod) { return; }
                if (mod.version) { moduleVersions[id] = moduleVersions[id] || {}; moduleVersions[id][mod.version] = true; }
            });
            // What suite-attention.js found inside the modules.
            alerts = alerts.concat(inv.problems || []);
            if (inv.unchecked) { statesComplete = false; }
            if (nodeReady) { readyNodes += 1; }
        });
        // PVE also gives up a storage some minutes after its last path is lost.
        // The line about the paths already names it, so it is not listed twice.
        var lost = san ? S.lostSanStorages(san) : {};
        if (san) {
            var reachable = Ext.Array.map(Ext.Array.filter(nodes, function (node) { return !down[node.node]; }), function (node) { return node.node; });
            alerts = alerts.concat(S.sanProblems(san, reachable));
            if (S.sanIncomplete(san, reachable)) { statesComplete = false; }
        }
        // Keep all per-node observations. Deduplicate only the capacity total.
        var storages = [], shared = {};
        Ext.Array.each(observations, function (storage) {
            if (!storage.shared) { storages.push(storage); return; }
            var key = storage.storage || storage.id;
            (shared[key] = shared[key] || []).push(storage);
        });
        Ext.Object.each(shared, function (key, rows) {
            var first = Object.assign({}, rows[0]), fullest = null, used = [], sizes = [], seen = {}, missing = [], differs = false, complete = rows.length > 0, connection = S.isConnectionStorage(first);
            Ext.Array.each(rows, function (row) {
                var u=S.rrdNumber(row.disk), n=S.rrdNumber(row.maxdisk);
                if (!row.node || seen[row.node] || row.status !== 'available' || !connection && (u===null || !(n>0))) { complete=false; if (!down[row.node] && !lost[row.node + '|' + key]) { missing.push(row.node); } }
                else if (!connection) {
                    used.push(u); sizes.push(n);
                    var more = fullest && S.pct(u, n) - S.pct(fullest.disk, fullest.maxdisk);
                    if (!fullest || more > 0 || more === 0 && row.node < fullest.node) { fullest = row; }
                }
                seen[row.node]=true;
            });
            if(sizes.length){
                var size=Math.max.apply(null,sizes), tolerance=Math.max(1073741824,size*0.01);
                if(Math.max.apply(null,sizes)-Math.min.apply(null,sizes)>size*0.01 || Math.max.apply(null,used)-Math.min.apply(null,used)>tolerance){complete=false;differs=true;}
                if(complete){first.maxdisk=size;first.disk=Math.max.apply(null,used);}
            }
            // Without one common answer, warn about the node that reports the
            // highest use, whatever the order of the nodes is.
            if (!complete && fullest) { first = Object.assign({}, fullest); }
            first.differs = differs; first.partial = !complete;
            // The node with the highest use counts, also when the sizes differ
            // so little that they are taken as the same.
            if (fullest) { first.highest = S.pct(fullest.disk, fullest.maxdisk); }
            storages.push(first);
            if (!complete) { diskComplete = false; }
            if (missing.length || differs) {
                alerts.push(S.alert('warning', 'Storage', key, 'Shared storage observations are unavailable or inconsistent; inspect per-node visibility', 'Inconsistent',
                    {node: (missing.length ? missing : Ext.Array.map(rows, function (row) { return row.node; })).sort().join(', '),
                        advice: 'Compare this storage on all nodes and restore the connection where it is missing', open: {overview: 'overviewStorage'}}));
            }
        });
        Ext.Array.each(storages, function (storage) {
            var used = S.rrdNumber(storage.disk), size = S.rrdNumber(storage.maxdisk);
            if (!storage.shared && storage.status !== 'available' && !down[storage.node] && !lost[storage.node + '|' + storage.storage]) {
                alerts.push(S.alert('warning', 'Storage', storage.storage || storage.id, 'Storage is not available on the node', 'Unavailable',
                    {node: storage.node, advice: 'Check the disk or the connection of this storage on the node', open: {select: storage.id}}));
            }
            if (S.isConnectionStorage(storage) && storage.status === 'available') { return; }
            if (!S.isConnectionStorage(storage)) { sizedStorages += 1; }
            if (used === null || !(size > 0) || storage.status !== 'available') { diskComplete = false; return; }
            // Nobody knows which of different sizes is right: leave them out.
            if (!storage.differs) { knownStorages += 1; maxDisk += size; usedDisk += used; }
            var pct = Math.max(S.pct(used, size), storage.highest || 0);
            if (pct >= 85) { alerts.push(S.alert(pct >= 95 ? 'critical' : 'warning', 'Storage', storage.storage || storage.id, 'Storage utilization is high', S.formatPct(pct),
                {node: storage.shared && !storage.partial ? '' : storage.node,
                    advice: storage.differs ? 'Compare this storage on all nodes and restore the connection where it is missing' : 'Delete data that is not needed or extend the storage',
                    open: {select: storage.id}})); }
        });
        Ext.Object.each(moduleVersions, function (id, versions) {
            if (Ext.Object.getKeys(versions).length > 1) { alerts.push(S.alert('warning', 'PVE Toolkit', id, 'Mixed module versions detected', Ext.Object.getKeys(versions).join(', '),
                {advice: 'Install the same PVE Toolkit version on all nodes, then reload this page', open: {overview: 'overviewModules'}})); }
        });
        // Usual while an update is running, so this is only a notice. Whether
        // the versions fit together is checked above for each node.
        var builds = Ext.Object.getKeys(coreBuilds).sort();
        if (builds.length > 1) {
            alerts.push(S.alert('info', 'PVE Toolkit', 'pve-toolkit-core', 'The nodes have different builds of PVE Toolkit Core',
                Ext.Array.map(builds, function (build) { return build + ': ' + coreBuilds[build].sort().join(', '); }).join('; '),
                {advice: 'Finish the update of PVE Toolkit on all nodes', open: {overview: 'overviewNodes'}}));
        }
        alerts.sort(function (a, b) { return S.severityRank[a.severity] - S.severityRank[b.severity]; });
        var counts = S.severityCounts(alerts), severity = counts.critical ? 'critical' : counts.warning ? 'warning' : 'ok';
        var complete = nodes.length > 0 && storages.length > 0 && observedNodes === nodes.length && unknownModules === 0 &&
            statesComplete && cpuComplete && memComplete && diskComplete;
        var coverage = complete ? 'complete' : !observedNodes || (unknownModules > 0 && !readyNodes) ? 'none' : 'partial';
        // No node answered, although the user may read all of them. This state
        // is as red as "Degraded", so it does not hide a critical problem.
        var silent = nodes.length > 0 && !observedNodes && statesComplete;
        // Data of a whole node is missing: the state says this before a warning.
        var nodeMissing = observedNodes !== nodes.length || unknownModules > 0;
        var state = silent ? 'Unavailable' : S.overallState(severity === 'warning' && nodeMissing ? 'ok' : severity, coverage);
        return {resources: resources || [], nodes: nodes, vms: vms, storages: storages, storageObservations: observations,
            inventories: inventories || [], inventory: inventory, san: san, alerts: alerts, state: state, severity: severity, coverage: coverage, complete: complete, observedNodes: observedNodes, readyNodes: readyNodes,
            cpu: nodes.length && cpuComplete && maxCpu > 0 ? S.pct(usedCpu, maxCpu) : null,
            ram: nodes.length && memComplete && maxMem > 0 ? S.pct(usedMem, maxMem) : null,
            storage: storages.length && diskComplete && maxDisk > 0 ? S.pct(usedDisk, maxDisk) : null,
            // The same three values from the data that could be read, and how
            // many nodes or storages they stand for.
            known: {cpu: {value: maxCpu > 0 ? S.pct(usedCpu, maxCpu) : null, seen: cpuNodes, total: nodes.length},
                ram: {value: maxMem > 0 ? S.pct(usedMem, maxMem) : null, seen: memNodes, total: nodes.length},
                storage: {value: maxDisk > 0 ? S.pct(usedDisk, maxDisk) : null, seen: knownStorages, total: sizedStorages}},
            usedMem: usedMem, maxMem: maxMem, usedDisk: usedDisk, maxDisk: maxDisk,
            runningVms: Ext.Array.filter(vms, function (v) { return v.status === 'running'; }).length};
    };
    S.scopeSnapshot = function (snapshot, node) {
        return S.buildSnapshot(Ext.Array.filter(snapshot.resources || [], function (row) { return row.node === node; }),
            Ext.Array.filter(snapshot.inventories || [], function (row) { return row.node === node; }), snapshot.san);
    };
    // "extend" may add more data to the inventories before they are used, and
    // gives the state of the SAN paths to the function that it calls at the end.
    S.loadSnapshot = function (cb, fail, extend) {
        S.clusterApi('/cluster/resources', function (resources) {
            if (!Ext.isArray(resources)) { if (fail) { fail({result: {message: 'Invalid cluster resource response'}}); } return; }
            var nodeNames = [];
            if (!S.setClusterNodeStates(resources, false)) {
                if (fail) { fail({result:{message:'Invalid cluster node observation'}}); }
                return;
            }
            Ext.Array.each(S.clusterNodeRows, function (row) { nodeNames.push(row.node); });
            S.loadClusterInventories(nodeNames, function (inventories) {
                function finish(san) { cb(S.buildSnapshot(resources, inventories, san)); }
                if (extend) { extend(inventories, finish); } else { finish(); }
            });
        }, fail);
    };
    S.severityCounts = function (alerts) {
        var counts={critical:0,warning:0,info:0,total:0};
        Ext.Array.each(alerts || [], function(a){counts.total+=1;if(counts[a.severity]!==undefined){counts[a.severity]+=1;}});
        return counts;
    };
}());
