/* PVE Toolkit Core: which modules each node has. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    S.moduleInventory = {};
    S.moduleInventoryData = {};
    S.moduleInventoryAt = {};
    S.moduleInventoryWaiters = Object.create(null);
    S.moduleInventoryTtl = 3000;
    // Forget the module lists. Views that wait for a list that was asked for
    // before get a new one, see newerInventory.
    S.invalidateModuleInventory = function (node) {
        if (node) {
            delete S.moduleInventoryWaiters[node];
            delete S.moduleInventoryAt[node];
            delete S.moduleInventoryData[node];
            delete S.moduleInventory[node];
            return;
        }
        S.moduleInventory = {};
        S.moduleInventoryData = {};
        S.moduleInventoryAt = {};
        S.moduleInventoryWaiters = Object.create(null);
    };
    // Tell whether the list was forgotten while its answer was on the way.
    // Such an answer is not used: its views get the list that is asked for
    // since then, or ask again.
    function newerInventory(node, waiters) {
        if (S.moduleInventoryWaiters[node] === waiters) { return false; }
        Ext.Array.each(waiters, function (waiter) { S.loadInventory(node, waiter.ok, waiter.fail); });
        return true;
    }
    S.loadInventory = function (node, cb, fail, force) {
        // The age is negative after the clock of this computer was set back.
        var at = S.moduleInventoryAt[node] || 0, age = Date.now() - at, known = S.moduleInventoryData[node];
        if (!force && at && age >= 0 && age < S.moduleInventoryTtl && known) {
            Ext.defer(function () {
                if (S.moduleInventoryData[node] === known) { cb(S.moduleInventory[node], known); }
                else { S.loadInventory(node, cb, fail); }
            }, 0);
            return;
        }
        if (S.moduleInventoryWaiters[node]) {
            S.moduleInventoryWaiters[node].push({ok:cb, fail:fail});
            return;
        }
        var waiters = S.moduleInventoryWaiters[node] = [{ok:cb, fail:fail}];
        S.api(node, 'modules', 'GET', {}, function (data) {
            if (newerInventory(node, waiters)) { return; }
            var valid = !!data && Ext.isArray(data.modules), ids = Object.create(null);
            if (valid) { Ext.Array.each(data.modules, function (row) {
                if (!row || typeof row.id !== 'string' || !/^[a-z][a-z0-9-]*$/.test(row.id) || ids[row.id]) { valid = false; return; }
                ids[row.id] = true;
            }); }
            if (!valid) {
                S.invalidateModuleInventory(node);
                Ext.Array.each(waiters, function (waiter) { if (waiter.fail) { waiter.fail({result: {message: 'Invalid module inventory response'}}); } });
                return;
            }
            var map = {};
            Ext.Array.each(data.modules || [], function (m) { map[m.id] = m; });
            S.moduleInventory[node] = map;
            S.moduleInventoryData[node] = data;
            S.moduleInventoryAt[node] = Date.now();
            delete S.moduleInventoryWaiters[node];
            Ext.Array.each(waiters, function (waiter) { if (waiter.ok) { waiter.ok(map, data); } });
        }, function (response) {
            if (newerInventory(node, waiters)) { return; }
            S.invalidateModuleInventory(node);
            Ext.Array.each(waiters, function (waiter) { if (waiter.fail) { waiter.fail(response); } });
        });
    };
    // The row of a node without a module list. A user without the permission
    // cannot repair anything, so "forbidden" is not a problem of the node.
    S.failedInventory = function (node, response) {
        var failure = S.failure(response, 'Suite API unavailable');
        return {node: node, api: false, core: '', modules: {}, forbidden: failure.reason === 'forbidden', error: failure.text};
    };
    S.loadClusterInventories = function (nodes, cb) {
        S.loadClusterNodeStates(function (states) {
            S.mapLimit(nodes, function (node, done) {
                if ((states[node] && !states[node].online) || !S.nodeApiAvailable(node)) {
                    done({node:node, api:false, offline:!!(states[node] && states[node].status === 'offline'), core:'', modules:{},
                        error:states[node] && states[node].status === 'offline' ? 'Node is offline' : 'Node API is temporarily unavailable'});
                    return;
                }
                S.loadInventory(node, function (map, data) {
                    done({node:node, api:true, core:data.core_version || '', core_status:data.core_package_status, core_observed:data.core_observed_version, modules:map});
                }, function (error) { done(S.failedInventory(node, error)); });
            }, cb);
        }, function () {
            S.mapLimit(nodes, function (node, done) {
                S.loadInventory(node, function (map, data) {
                    done({node:node, api:true, core:data.core_version || '', core_status:data.core_package_status, core_observed:data.core_observed_version, modules:map});
                }, function (error) { done(S.failedInventory(node, error)); });
            }, cb);
        });
    };
}());
