/* PVE Virtual NVMe Manager - requests and answers of the module API. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var V = window.PVEToolkitVirtualNVMe;

    V.boolValue = function (value) {
        return value ? 1 : 0;
    };

    V.layoutPayload = function (response, vmid) {
        var result = response && response.result && response.result.data;
        var payload = result && result.data;
        if (!result || result.status !== 'ok' || result.action !== 'layout' || String(result.vmid) !== String(vmid)
            || !payload || ['running', 'stopped', 'paused', 'unknown'].indexOf(payload.status) < 0
            || !Array.isArray(payload.devices) || payload.devices.length > 4096) { return null; }
        var seen = new Set();
        if (!payload.devices.every(row => {
            if (!row || !Number.isSafeInteger(row.index) || row.index < 0 || seen.has(row.index)
                || typeof row.linked !== 'boolean' || typeof row.path_exists !== 'boolean') { return false; }
            seen.add(row.index); return true;
        })) { return null; }
        return payload;
    };

    V.recoveryReport = function (report, vmid) {
        return report && String(report.vmid) === String(vmid) && report.read_only === true
            && typeof report.blocked === 'boolean' && (report.blocked || report.state === 'clear')
            && ['running', 'stopped', 'unknown'].indexOf(report.vm_status) >= 0 ? report : null;
    };

    V.observationHeader = function (view, status, message) {
        var unknown = pvetkGettext('Unknown');
        var metrics = [['VM state', PVEToolkitI18n.state(status || 'unknown')], ['Namespaces reported', view.layoutReady ? view.store.getCount() : unknown],
            ['Operation lock', view.isOperationStateFresh() ? (view.operationRecovery.blocked ? pvetkGettext('Blocked') : pvetkGettext('None')) : unknown]];
        return '<div class="pvt-workspace-header"><div><strong>Virtual NVMe</strong><span>'
            + V.escape(view.node) + ' · ' + V.escape(pvetkGettext('VM')) + ' ' + V.escape(view.vmid) + '</span></div></div>'
            + '<div class="pvt-workspace-metrics">' + metrics.map(row => '<div class="pvt-workspace-metric"><span>'
                + V.escape(pvetkGettext(row[0])) + '</span><strong>' + V.escape(row[1]) + '</strong></div>').join('') + '</div>'
            + '<p class="pvt-workspace-freshness">' + message + '</p>';
    };

    V.selectedRecord = function (grid) {
        return grid.getSelectionModel().getSelection()[0] || null;
    };

    // Why a request gave no data, in the common status format. "text" is plain
    // text. A permission error here is about the VM, not about the node.
    V.failure = function (response, fallback) {
        var failure = window.PVEToolkit.failure(response, fallback);
        if (failure.reason === 'forbidden') { failure.text = pvetkGettext('You have no permission to read this VM'); }
        return failure;
    };

    V.handlePluginFailure = function (view, response, title) {
        if (V.isPluginMissing(response)) {
            if (view && view.markPluginUnavailable) {
                view.markPluginUnavailable(response);
            }
            return true;
        }
        if (title) {
            Ext.Msg.alert(title, V.escape(V.failure(response, 'Unknown error').text));
        }
        return false;
    };

    V.taskRequest = function (view, action, params) {
        var mutations = {
            'create-unused': true,
            attach: true,
            detach: true,
            'set-params': true,
            repair: true,
            'move-storage': true,
            'migrate-node': true,
            activate: true
        };
        if (mutations[action]) {
            Ext.Msg.alert('Virtual NVMe', pvetkGettext('Mutation held pending durable recovery qualification.'));
            return;
        }
        V.request({
            url: V.apiUrl(view.node, action),
            method: 'POST',
            params: Ext.apply({ vmid: view.vmid }, V.approvedMutationParams(action, params || {})),
            failure: function (response) {
                if (view && view.loadVmState) {
                    view.loadVmState();
                }
                V.handlePluginFailure(view, response, 'Virtual NVMe');
            },
            success: function (response) {
                V.showTask(response.result.data, function () {
                    if (view && view.store && !view.destroyed && !view.destroying) {
                        view.reloadData();
                    }
                });
            }
        });
    };

    V.resultRequest = function (view, action, title, callback) {
        V.request({
            url: V.apiUrl(view.node, action),
            method: 'GET',
            params: { vmid: view.vmid },
            failure: function (response) {
                V.handlePluginFailure(view, response, title);
            },
            success: function (response) {
                if (callback) {
                    callback(response.result.data);
                    return;
                }
                Ext.Msg.show({
                    title: title,
                    message: V.resultHtml(response.result.data),
                    buttons: Ext.Msg.OK,
                    width: 720
                });
            }
        });
    };
}());
