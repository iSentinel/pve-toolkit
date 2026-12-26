/* PVE Toolkit Core: which nodes of the cluster are online. */
(function () {
    'use strict';
    var S = window.PVEToolkit;
    S.clusterNodeStates = {};
    S.clusterNodeRows = [];
    S.clusterNodeStatesAt = 0;
    S.clusterNodeStatesTtl = 2000;
    S.clusterNodeStateWaiters = [];
    S.invalidateClusterNodeStates = function () {
        S.clusterNodeStatesAt = 0;
    };
    // A malformed node census must not become a smaller, apparently valid one.
    S.rejectClusterNodeStates = function () {
        S.clusterNodeStates = Object.create(null);
        S.clusterNodeRows = [];
        S.invalidateClusterNodeStates();
        return null;
    };
    S.setClusterNodeStates = function (rows, nodesOnly) {
        var states = Object.create(null), nodeRows = [];
        if (!Array.isArray(rows) || !rows.length || rows.length > 16384) {
            return S.rejectClusterNodeStates();
        }
        for (var row of rows) {
            if (!row || typeof row !== 'object' || Array.isArray(row)) {
                return S.rejectClusterNodeStates();
            }
            if (!nodesOnly && typeof row.type === 'string' && row.type !== 'node') { continue; }
            if ((row.type !== undefined && row.type !== 'node') ||
                typeof row.node !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(row.node) ||
                Object.prototype.hasOwnProperty.call(states, row.node) || nodeRows.length >= 256) {
                return S.rejectClusterNodeStates();
            }
            var status = ['online', 'offline', 'unknown'].includes(row.status) ? row.status : 'unknown';
            if (Object.prototype.hasOwnProperty.call(row, 'online') &&
                (![true, false, 0, 1].includes(row.online) || status === 'unknown' ||
                    Boolean(row.online) !== (status === 'online'))) {
                return S.rejectClusterNodeStates();
            }
            nodeRows.push(row);
            states[row.node] = {node:row.node, online:status === 'online', status:status, raw:row};
        }
        if (!nodeRows.length) { return S.rejectClusterNodeStates(); }
        S.clusterNodeStates = states;
        S.clusterNodeRows = nodeRows;
        S.clusterNodeStatesAt = Date.now();
        return states;
    };
    S.loadClusterNodeStates = function (ok, fail, force) {
        var age = Date.now() - S.clusterNodeStatesAt,
            fresh = !force && S.clusterNodeStatesAt > 0 && age >= 0 && age < S.clusterNodeStatesTtl;
        if (fresh) {
            var cached = S.clusterNodeStates, cachedRows = S.clusterNodeRows, observedAt = S.clusterNodeStatesAt;
            Ext.defer(function () {
                var elapsed = Date.now() - observedAt;
                if (cached !== S.clusterNodeStates || observedAt !== S.clusterNodeStatesAt ||
                    elapsed < 0 || elapsed >= S.clusterNodeStatesTtl) {
                    if (fail) { fail({result:{message:'Cluster node observation expired'}}); }
                } else if (ok) { ok(cached, cachedRows); }
            }, 0);
            return;
        }
        if (S.clusterNodeStateWaiters.length) {
            S.clusterNodeStateWaiters.push({ok:ok, fail:fail});
            return;
        }
        S.clusterNodeStateWaiters.push({ok:ok, fail:fail});
        S.clusterApi('/cluster/resources?type=node', function (rows) {
            var waiters = S.clusterNodeStateWaiters.slice();
            S.clusterNodeStateWaiters.length = 0;
            var observed = S.setClusterNodeStates(rows, true), observedRows = S.clusterNodeRows;
            Ext.Array.each(waiters, function (waiter) {
                if (!observed) {
                    if (waiter.fail) { waiter.fail({result:{message:'Invalid cluster node observation'}}); }
                } else if (waiter.ok) { waiter.ok(observed, observedRows); }
            });
        }, function (response) {
            var waiters = S.clusterNodeStateWaiters.slice();
            S.clusterNodeStateWaiters.length = 0;
            S.rejectClusterNodeStates();
            Ext.Array.each(waiters, function (waiter) {
                if (waiter.fail) { waiter.fail(response); }
            });
        });
    };
    S.onlineClusterNodes = function (ok, fail) {
        S.loadClusterNodeStates(function (states, rows) {
            var online = Ext.Array.filter(rows || [], function (row) {
                return row && row.node && states[row.node] && states[row.node].online && S.nodeApiAvailable(row.node);
            });
            if (ok) { ok(online, states); }
        }, fail);
    };
    S.nodeOnline = function (node) {
        var state = S.clusterNodeStates && S.clusterNodeStates[node];
        return !!(state && state.online);
    };
}());
