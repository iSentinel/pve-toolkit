/* PVE Virtual NVMe Manager - the tab of the VM. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var V = window.PVEToolkitVirtualNVMe;

    Ext.define('PVE.virtualnvme.View', {
        extend: 'Ext.grid.Panel',
        alias: 'widget.pvetkVirtualNvmeView',
        border: false,

        initComponent: function () {
            var me = this;
            var data = me.pveSelNode.data;
            me.node = data.node;
            me.vmid = data.vmid;
            me.store = Ext.create('Ext.data.Store', {
                fields: [
                    'index', 'controller', 'drive', 'nsid', 'serial',
                    'logical_block_size', 'physical_block_size', 'format',
                    'path', 'slot', 'volid', 'state', 'linked', 'path_exists', 'recovery',
                    'legacy_lbads', 'controller_params', 'namespace_params',
                    'use_intel_id', 'ocp'
                ],
                data: []
            });
            me.viewConfig = {emptyText: pvetkGettext('No records available.'), deferEmptyText: false};
            me.columns = me.gridColumns();
            me.tbar = { enableOverflow: true, items: me.toolbarItems() };
            me.dockedItems = [{
                xtype: 'component',
                dock: 'top',
                itemId: 'vmStateInfo',
                cls: 'vnvme-status-box vnvme-status-loading',
                html: pvetkGettext('Loading VM state. Disk changes stay disabled until the VM is confirmed stopped.')
            }, {
                xtype: 'component',
                dock: 'top',
                itemId: 'compatWarning',
                cls: 'vnvme-status-box vnvme-status-warning',
                html: '<b>' + pvetkGettext('Compatibility') + ':</b> ' +
                    pvetkGettext('backing volumes stay as unusedN entries. Standard PVE vzdump does not include unused volumes. Native snapshot, clone and migration are blocked; use Virtual NVMe offline migration.')
            }];
            PVE.virtualnvme.View.superclass.initComponent.call(me);
            me.on('afterrender', function () {
                me.reloadData();
                me.loadMetadata();
                me.vmStateTask = Ext.TaskManager.start({
                    run: function () {
                        if (!me.destroyed && !me.destroying) {
                            me.loadVmState();
                        }
                    },
                    interval: 5000
                });
            });
            me.on('destroy', function () {
                if (me.vmStateTask) {
                    Ext.TaskManager.stop(me.vmStateTask);
                    me.vmStateTask = null;
                }
            });
        },

        gridColumns: function () {
            return [
                { text: pvetkGettext('Index'), dataIndex: 'index', width: 70, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('Controller'), dataIndex: 'controller', width: 100, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: 'NSID', dataIndex: 'nsid', width: 70, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: 'LBA', dataIndex: 'logical_block_size', width: 90, renderer: function (v) { return Number.isSafeInteger(v) && v > 0 ? v + ' B' : pvetkGettext('Unknown'); } },
                { text: 'unusedN', dataIndex: 'slot', width: 90, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('PVE volume'), dataIndex: 'volid', flex: 1, minWidth: 180, cellWrap: true, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('Backing path'), dataIndex: 'path', flex: 1, minWidth: 220, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('Format'), dataIndex: 'format', width: 80, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('State'), dataIndex: 'state', width: 145, renderer: function (v) { return V.statusHtml(v); } }
            ];
        },

        toolbarItems: function () {
            var me = this;
            return [{
                text: pvetkGettext('Create disk'), itemId: 'createDiskBtn', disabled: true, iconCls: 'fa fa-plus-circle', handler: function () {
                    Ext.create('PVE.virtualnvme.CreateWindow', { view: me }).show();
                }
            }, {
                text: pvetkGettext('Attach existing'), itemId: 'attachBtn', disabled: true, iconCls: 'fa fa-plus', handler: function () {
                    Ext.create('PVE.virtualnvme.AttachWindow', { view: me }).show();
                }
            }, {
                text: pvetkGettext('Detach'), itemId: 'detachBtn', disabled: true, iconCls: 'fa fa-unlink', handler: function () { me.detachSelected(); }
            }, {
                text: pvetkGettext('Parameters'), itemId: 'paramsBtn', disabled: true, iconCls: 'fa fa-sliders', handler: function () { me.editSelected(); }
            }, {
                text: pvetkGettext('Move VM Storage'), itemId: 'moveBtn', disabled: true, iconCls: 'fa fa-exchange', handler: function () { me.moveStorage(); }
            }, {
                text: pvetkGettext('Migrate VM'), itemId: 'migrateBtn', disabled: true, iconCls: 'fa fa-send', handler: function () {
                    Ext.create('PVE.virtualnvme.MigrateWindow', { view: me }).show();
                }
            }, '-', {
                text: pvetkGettext('Activate backing'), itemId: 'activateBtn', disabled: true, iconCls: 'fa fa-bolt', handler: function () {
                    V.taskRequest(me, 'activate', {});
                }
            }, {
                text: pvetkGettext('Preflight'), itemId: 'preflightBtn', iconCls: 'fa fa-check-square-o', handler: function () {
                    V.resultRequest(me, 'preflight', pvetkGettext('Virtual NVMe preflight'));
                }
            }, {
                text: pvetkGettext('Verify'), itemId: 'verifyBtn', iconCls: 'fa fa-search', handler: function () {
                    V.resultRequest(me, 'verify', pvetkGettext('Virtual NVMe verification'));
                }
            }, {
                text: pvetkGettext('Repair preview'), itemId: 'repairBtn', disabled: true, iconCls: 'fa fa-wrench', handler: function () { me.previewRepair(); }
            }, {
                text: pvetkGettext('Recovery status'), itemId: 'recoveryBtn', iconCls: 'fa fa-info-circle',
                handler: function () { me.showRecovery(); }
            }, '->', {
                text: pvetkGettext('Refresh'), itemId: 'refreshBtn', iconCls: 'fa fa-refresh', handler: function () {
                    me.reloadData();
                    me.loadMetadata();
                }
            }, window.PVEToolkit.sourceButton()];
        },

        markPluginUnavailable: function (response) {
            var me = this;
            var cmp = me.down('#versionInfo');
            var ids = [
                'createDiskBtn', 'attachBtn', 'detachBtn', 'paramsBtn',
                'moveBtn', 'migrateBtn', 'activateBtn', 'preflightBtn',
                'verifyBtn', 'repairBtn', 'logsBtn', 'recoveryBtn'
            ];
            me.pluginUnavailable = true;
            me.layoutReady = false; me.layoutPending = false;
            me.layoutGeneration = (me.layoutGeneration || 0) + 1;
            me.recoveryGeneration = (me.recoveryGeneration || 0) + 1;
            me.operationProbePending = false; me.recoveryCallbacks = [];
            me.setOperationRecovery(null);
            me.setLoading(false);
            if (me.store) {
                me.store.removeAll();
            }
            ids.forEach(function (id) {
                var button = me.down('#' + id);
                if (button) {
                    button.setDisabled(true);
                    button.setTooltip(pvetkGettext('PVE Virtual NVMe Manager is not installed on this node.'));
                }
            });
            if (cmp && !me.destroyed && !me.destroying) {
                cmp.removeCls([
                    'vnvme-status-loading', 'vnvme-status-success',
                    'vnvme-status-warning', 'vnvme-status-error'
                ]);
                cmp.addCls('vnvme-status-info');
                cmp.update(
                    '<b>PVE Virtual NVMe Manager</b> · package ' +
                    V.escape(V.packageVersion || V.version) +
                    ' · not installed on node <b>' + V.escape(me.node) + '</b>'
                );
            }
            return response;
        },

        updateMutationState: function (status) {
            var me = this;
            var recoveryBlocked = !me.isOperationStateFresh() || !me.operationRecovery || me.operationRecovery.blocked !== false;
            var stopped = status === 'stopped' && !me.pluginUnavailable && !recoveryBlocked;
            var message = me.pluginUnavailable
                ? pvetkGettext('Virtual NVMe operations are unavailable because the plugin is not installed on this node.')
                : (stopped
                    ? pvetkGettext('Observation checks passed; the server still authorizes every change.')
                    : pvetkGettext('Disk-changing operations are disabled. Stop the VM first.'));
            if (recoveryBlocked && !me.pluginUnavailable) {
                message = '<b>' + V.escape(pvetkGettext('Recovery verification required')) + '</b> · ' +
                    V.escape((me.readFailure || {}).text || PVEToolkitI18n.diagnostic((me.operationRecovery || {}).reason) || pvetkGettext('Refresh operation status before changing disks.'));
            }
            message = V.observationHeader(me, status, message) +
                '<div>' + pvetkGettext('Mutation held pending durable recovery qualification.') + '</div>';
            var stateInfo = me.down('#vmStateInfo');
            var ids = [
                'createDiskBtn', 'attachBtn', 'detachBtn', 'paramsBtn',
                'moveBtn', 'migrateBtn', 'activateBtn', 'repairBtn'
            ];

            me.vmStatus = status || 'unknown';
            ids.forEach(function (id) {
                var button = me.down('#' + id);
                if (button) {
                    var preview = id === 'repairBtn';
                    button.setDisabled(!preview || me.pluginUnavailable || !me.layoutReady);
                    button.setTooltip(pvetkGettext(preview ? 'Read-only repair preview' : 'Mutation held pending durable recovery qualification.'));
                }
            });
            if (stateInfo) {
                stateInfo.update(message);
                stateInfo.removeCls([
                    'vnvme-status-loading', 'vnvme-status-success', 'vnvme-status-info',
                    'vnvme-status-warning', 'vnvme-status-error'
                ]);
                stateInfo.addCls('vnvme-status-' + (me.pluginUnavailable ? 'info' : stopped ? 'success' : (me.readFailure || {}).kind || 'warning'));
            }
        },

        setOperationRecovery: function (report) {
            this.operationRecovery = V.recoveryReport(report, this.vmid);
            this.operationRecoveryAt = this.operationRecovery ? window.performance.now() : 0;
        },

        isOperationStateFresh: function () {
            return !this.pluginUnavailable && this.layoutReady === true && !!this.operationRecovery && !this.operationProbePending && !this.layoutPending &&
                window.performance.now() - this.operationRecoveryAt < 15000;
        },

        refreshOperationState: function (callback) {
            var me = this;
            me.recoveryCallbacks = me.recoveryCallbacks || [];
            if (callback) { me.recoveryCallbacks.push(callback); }
            if (me.operationProbePending) { return; }
            me.operationProbePending = true;
            var generation = me.recoveryGeneration = (me.recoveryGeneration || 0) + 1;
            me.updateMutationState(me.vmStatus);
            function finish(report, response) {
                if (me.destroyed || me.destroying) { return; }
                if (!me.operationProbePending || generation !== me.recoveryGeneration) { return; }
                report = V.recoveryReport(report, me.vmid);
                me.operationProbePending = false;
                var failure = report ? null : V.failure(response, 'Recovery observation unavailable or invalid.');
                // Without a disk list the reason for that stays on the page.
                if (me.layoutReady) { me.readFailure = failure; }
                me.setOperationRecovery(report);
                me.updateMutationState(report ? report.vm_status : 'unknown');
                var callbacks = me.recoveryCallbacks.splice(0);
                callbacks.forEach(function (done) { done(report, failure); });
            }
            V.request({url: V.apiUrl(me.node, 'recovery-status'), method: 'GET',
                params: {vmid: me.vmid}, timeout: 15000,
                success: function (response) { var result = response && response.result && response.result.data; finish(result && result.data || null); },
                failure: function (response) { finish(null, response); }});
        },

        showRecovery: function () {
            var me = this;
            me.refreshOperationState(function (report, failure) {
                if (!report) { Ext.Msg.alert(pvetkGettext('Recovery status'), V.escape(pvetkGettext('Node') + ': ' + me.node + ' · ' + pvetkGettext('VM') + ' ' + me.vmid) + '<br>' + V.escape(failure.text) + '<br>' + V.escape(pvetkGettext('Refresh operation status before changing disks.'))); return; }
                window.PVEToolkit.showOperationalReport({title: pvetkGettext('Recovery status'),
                    scope: pvetkGettext('Node') + ': ' + me.node + ' · ' + pvetkGettext('VM') + ' ' + me.vmid,
                    summary: report.blocked ? pvetkGettext('Action required') : pvetkGettext('Observation status'),
                    rows: [{node: me.node, object: pvetkGettext('VM') + ' ' + me.vmid,
                        status: PVEToolkitI18n.state(report.state || 'unknown'),
                        message: PVEToolkitI18n.diagnostic(report.reason) || pvetkGettext('No persistent operation marker.')},
                        {node: me.node, object: pvetkGettext('Task'),
                            status: pvetkGettext('Verification required'), message: pvetkGettext('Review native tasks with appropriate permissions. Historical archives are held.')}],
                    details: report});
            });
        },

        loadVmState: function () { this.refreshOperationState(); },

        loadMetadata: function () {
            var me = this;
            V.request({
                url: V.apiBase(me.node),
                method: 'GET',
                failure: function (response) {
                    if (me.destroyed || me.destroying) { return; }
                    var cmp = me.down('#versionInfo');
                    if (V.isPluginMissing(response)) {
                        me.markPluginUnavailable(response);
                        return;
                    }
                    if (cmp) {
                        cmp.update('<b>PVE Virtual NVMe Manager</b> · package ' +
                            V.escape(V.packageVersion || V.version) + ' · API unavailable');
                    }
                },
                success: function (response) {
                    if (me.destroyed || me.destroying) { return; }
                    var meta = response.result.data || {};
                    var cmp = me.down('#versionInfo');
                    var apiVersion = meta.api_version || meta.version || '?';
                    var engineVersion = meta.engine_version || '?';
                    var mismatch = apiVersion !== V.version || engineVersion !== V.version;
                    if (!cmp) { return; }
                    cmp.update('<b>PVE Virtual NVMe Manager</b> · package ' +
                        V.escape(V.packageVersion || V.version) + ' · API ' +
                        V.escape(apiVersion) + ' · engine ' + V.escape(engineVersion) +
                        (mismatch ? ' · <span class="vnvme-status-inline vnvme-status-error">version mismatch</span>' : ''));
                }
            });
        },

        reloadData: function () {
            var me = this;
            var generation = me.layoutGeneration = (me.layoutGeneration || 0) + 1;
            me.layoutReady = false; me.layoutPending = true;
            me.recoveryGeneration = (me.recoveryGeneration || 0) + 1;
            me.operationProbePending = false; me.recoveryCallbacks = [];
            me.store.removeAll(); me.setOperationRecovery(null); me.readFailure = null;
            me.updateMutationState('unknown');
            if (me.rendered) { me.setLoading(pvetkGettext('Refreshing Virtual NVMe...')); }
            function current() { return !me.destroyed && !me.destroying && generation === me.layoutGeneration && me.layoutPending; }
            function failed(response) {
                if (!current()) { return; }
                me.setLoading(false); me.layoutPending = false; me.layoutReady = false;
                me.readFailure = V.failure(response, 'Layout observation unavailable or invalid.');
                me.setOperationRecovery(null); me.updateMutationState('unknown');
                if (response && V.isPluginMissing(response)) { me.markPluginUnavailable(response); return; }
                Ext.Msg.alert('Virtual NVMe', V.escape(me.readFailure.text));
            }
            V.request({url: V.apiUrl(me.node, 'layout'), method: 'GET', params: {vmid: me.vmid},
                failure: failed,
                success: function (response) {
                    if (!current()) { return; }
                    var payload = V.layoutPayload(response, me.vmid);
                    if (!payload) { failed(null); return; }
                    me.setLoading(false); me.layoutPending = false;
                    me.pluginUnavailable = false; me.layoutReady = true;
                    ['preflightBtn', 'verifyBtn', 'logsBtn', 'recoveryBtn'].forEach(id => {
                        var button = me.down('#' + id); if (button) { button.setDisabled(false); button.setTooltip(''); }
                    });
                    me.store.loadData(payload.devices);
                    me.recoveryGeneration = (me.recoveryGeneration || 0) + 1;
                    me.operationProbePending = false; me.recoveryCallbacks = [];
                    me.setOperationRecovery(null);
                    me.updateMutationState(payload.status);
                    me.refreshOperationState();
                }});
        },

        detachSelected: function () {
            var me = this;
            var record = V.selectedRecord(me);
            if (!record) {
                Ext.Msg.alert('Virtual NVMe', pvetkGettext('Select a virtual NVMe device first.'));
                return;
            }
            if (!record.get('slot') && record.get('path_exists') !== false) {
                Ext.Msg.alert(
                    'Virtual NVMe',
                    PVEToolkitI18n.html('{0} has an existing backing path but no unusedN link.', ['nvme' + record.get('index')]) +
                    '<br><br><b>' + pvetkGettext('Detach is blocked to avoid losing the storage reference. Recover/register the PVE volume first.') + '</b>'
                );
                return;
            }
            Ext.create('PVE.virtualnvme.DetachWindow', {
                view: me,
                record: record
            }).show();
        },

        moveStorage: function () {
            var me = this;
            var record = V.selectedRecord(me);
            if (record && !record.get('slot')) {
                Ext.Msg.alert('Virtual NVMe',
                    PVEToolkitI18n.html('{0} is an orphan and is not linked to an unusedN volume. Remove/recover the orphan first. To move all VM disks, clear the selection and use Move VM Storage again.', ['nvme' + record.get('index')]));
                return;
            }
            Ext.create('PVE.virtualnvme.MoveStorageWindow', { view: me, record: record }).show();
        },

        editSelected: function () {
            var me = this;
            var record = V.selectedRecord(me);
            if (!record) {
                Ext.Msg.alert('Virtual NVMe', pvetkGettext('Select a virtual NVMe device first.'));
                return;
            }
            Ext.create('PVE.virtualnvme.ParamsWindow', { view: me, record: record }).show();
        },

        previewRepair: function () {
            var me = this;
            V.resultRequest(me, 'repair-preview', pvetkGettext('Repair preview'), function (result) {
                var count = (result.changes || []).length;
                if (!count) {
                    Ext.Msg.alert(pvetkGettext('Repair preview'), pvetkGettext('No repairable issues found.'));
                    return;
                }
                Ext.Msg.alert(pvetkGettext('Repair preview'),
                    '<pre class="vnvme-pre vnvme-pre-scroll">' +
                    V.escape(JSON.stringify(result.changes, null, 2)) + '</pre>' +
                    '<br>' + pvetkGettext('Apply is held pending durable recovery qualification.'));
            });
        }
    });
}());
