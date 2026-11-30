/* PVE Virtual NVMe Manager - VM tab and dialogs. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var V = window.PVEToolkitVirtualNVMe;

    function boolValue(value) {
        return value ? 1 : 0;
    }

    function layoutPayload(response, vmid) {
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
    }

    function recoveryReport(report, vmid) {
        return report && String(report.vmid) === String(vmid) && report.read_only === true
            && typeof report.blocked === 'boolean' && (report.blocked || report.state === 'clear')
            && ['running', 'stopped', 'unknown'].indexOf(report.vm_status) >= 0 ? report : null;
    }

    function observationHeader(view, status, message) {
        var unknown = pvetkGettext('Unknown');
        var metrics = [['VM state', status || unknown], ['Namespaces reported', view.layoutReady ? view.store.getCount() : unknown],
            ['Operation barrier', view.isOperationStateFresh() ? (view.operationRecovery.blocked ? pvetkGettext('Blocked') : pvetkGettext('Clear')) : unknown]];
        return '<div class="pvt-workspace-header"><div><strong>Virtual NVMe</strong><span>'
            + V.escape(view.node) + ' · VM ' + V.escape(view.vmid) + '</span></div></div>'
            + '<div class="pvt-workspace-metrics">' + metrics.map(row => '<div class="pvt-workspace-metric"><span>'
                + V.escape(pvetkGettext(row[0])) + '</span><strong>' + V.escape(row[1]) + '</strong></div>').join('') + '</div>'
            + '<p class="pvt-workspace-freshness">' + message + '</p>';
    }

    function selectedRecord(grid) {
        return grid.getSelectionModel().getSelection()[0] || null;
    }

    function handlePluginFailure(view, response, title) {
        if (V.isPluginMissing(response)) {
            if (view && view.markPluginUnavailable) {
                view.markPluginUnavailable(response);
            }
            return true;
        }
        if (title) {
            Ext.Msg.alert(title, V.errorText(response));
        }
        return false;
    }

    function taskRequest(view, action, params) {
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
        if (action === 'move-storage' || action === 'migrate-node') {
            Ext.Msg.alert('Virtual NVMe', 'Transfer held pending cluster recovery qualification.');
            return;
        }
        if (mutations[action] && (view.pluginUnavailable || !view.isOperationStateFresh() || !view.operationRecovery || view.operationRecovery.blocked !== false)) {
            view.showRecovery();
            return;
        }
        if (mutations[action] && view.vmStatus !== 'stopped') {
            Ext.Msg.alert(
                'Virtual NVMe',
                'Disk-changing operations are blocked while the VM is ' +
                    V.escape(view.vmStatus || 'unknown') + '. Stop the VM first.'
            );
            if (view.loadVmState) {
                view.loadVmState();
            }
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
                handlePluginFailure(view, response, 'Virtual NVMe');
            },
            success: function (response) {
                V.showTask(response.result.data, function () {
                    if (view && view.store && !view.destroyed && !view.destroying) {
                        view.reloadData();
                    }
                });
            }
        });
    }

    function resultRequest(view, action, title, callback) {
        V.request({
            url: V.apiUrl(view.node, action),
            method: 'GET',
            params: { vmid: view.vmid },
            failure: function (response) {
                handlePluginFailure(view, response, title);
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
    }


    Ext.define('PVE.virtualnvme.DetachWindow', {
        extend: 'Ext.window.Window',
        title: pvetkGettext('Detach Virtual NVMe'),
        modal: true,
        width: 620,
        bodyPadding: 12,

        initComponent: function () {
            var me = this;
            var record = me.record;
            var linked = !!record.get('slot');
            var missing = record.get('path_exists') === false;
            var description;

            if (!linked && missing) {
                description = 'The backing path no longer exists. Only the orphan Virtual NVMe QEMU arguments will be removed.';
            } else {
                description = 'By default only the Virtual NVMe QEMU arguments are removed. The backing PVE volume remains registered as <b>' +
                    V.escape(record.get('slot')) + '</b>.';
            }

            me.items = [{
                xtype: 'component',
                html: '<div class="vnvme-dialog-lead">Detach <b>nvme' +
                    V.escape(record.get('index')) + '</b>?</div><div>' + description + '</div>'
            }, {
                xtype: 'checkboxfield',
                itemId: 'deleteBacking',
                boxLabel: '<b>Delete backing disk permanently</b>',
                checked: false,
                disabled: !linked,
                margin: '16 0 4 0'
            }, {
                xtype: 'component',
                hidden: !linked,
                cls: 'vnvme-status-box vnvme-status-error',
                html: 'When selected, the linked volume <b>' +
                    V.escape(record.get('volid') || '') +
                    '</b> will be removed from storage after detach. This cannot be undone.'
            }];
            me.buttons = [{
                text: pvetkGettext('Detach'),
                iconCls: 'fa fa-unlink',
                handler: function () { me.submit(); }
            }, {
                text: pvetkGettext('Cancel'),
                handler: function () { me.close(); }
            }];
            PVE.virtualnvme.DetachWindow.superclass.initComponent.call(me);
        },

        submit: function () {
            var me = this;
            var record = me.record;
            var removeDisk = !!me.down('#deleteBacking').getValue();
            var run = function () {
                me.close();
                taskRequest(me.view, 'detach', {
                    index: record.get('index'),
                    slot: record.get('slot') || undefined,
                    delete_backing: boolValue(removeDisk)
                });
            };

            if (!removeDisk) {
                run();
                return;
            }
            Ext.Msg.confirm(
                'Delete backing disk',
                'Permanently delete <b>' + V.escape(record.get('volid') || '') +
                    '</b> after detaching nvme' + V.escape(record.get('index')) + '?',
                function (answer) {
                    if (answer === 'yes') {
                        run();
                    }
                }
            );
        }
    });


    Ext.define('PVE.virtualnvme.CreateWindow', {
        extend: 'Ext.window.Window',
        title: pvetkGettext('Create Virtual NVMe disk'),
        modal: true,
        width: 650,
        bodyPadding: 10,

        initComponent: function () {
            var me = this;
            me.items = [{
                xtype: 'form',
                itemId: 'form',
                border: false,
                defaults: { anchor: '100%', labelWidth: 175 },
                items: me.formItems()
            }];
            me.buttons = [{
                text: pvetkGettext('Create'),
                iconCls: 'fa fa-plus-circle',
                handler: function () { me.submit(); }
            }, { text: pvetkGettext('Cancel'), handler: function () { me.close(); } }];
            PVE.virtualnvme.CreateWindow.superclass.initComponent.call(me);
        },

        formItems: function () {
            var me = this;
            return [{
                xtype: 'pveDiskStorageSelector',
                itemId: 'diskselector',
                nodename: me.view.node,
                storageContent: 'images',
                storageLabel: 'Storage',
                autoSelect: true,
                hideSelection: true,
                hideFormat: false,
                defaultSize: '32'
            }, {
                xtype: 'checkbox',
                name: 'attach',
                fieldLabel: pvetkGettext('Attach immediately'),
                checked: true,
                boxLabel: pvetkGettext('Create unusedN and attach it as Virtual NVMe')
            }, {
                xtype: 'numberfield',
                name: 'nvme_index',
                fieldLabel: pvetkGettext('NVMe index'),
                emptyText: pvetkGettext('Auto'),
                minValue: 0,
                maxValue: 255,
                allowBlank: true
            }, {
                xtype: 'combo',
                name: 'logical_block_size',
                fieldLabel: pvetkGettext('Logical block size'),
                store: [[4096, '4096 B'], [512, '512 B']],
                value: 4096,
                editable: false,
                forceSelection: true
            }, {
                xtype: 'numberfield',
                name: 'nsid',
                fieldLabel: pvetkGettext('Namespace ID'),
                value: 1,
                minValue: 1
            }, {
                xtype: 'textfield',
                name: 'serial',
                fieldLabel: pvetkGettext('Serial'),
                emptyText: pvetkGettext('Auto')
            }, {
                xtype: 'fieldset',
                title: pvetkGettext('Advanced controller options'),
                collapsible: true,
                collapsed: true,
                defaults: { anchor: '100%', labelWidth: 160 },
                items: [{
                    xtype: 'numberfield', name: 'max_ioqpairs', fieldLabel: pvetkGettext('max_ioqpairs'), minValue: 1
                }, {
                    xtype: 'numberfield', name: 'msix_qsize', fieldLabel: pvetkGettext('msix_qsize'), minValue: 1
                }, {
                    xtype: 'numberfield', name: 'mdts', fieldLabel: pvetkGettext('mdts'), minValue: 0
                }, {
                    xtype: 'checkbox', name: 'use_intel_id', fieldLabel: pvetkGettext('use-intel-id')
                }, {
                    xtype: 'checkbox', name: 'ocp', fieldLabel: pvetkGettext('OCP mode')
                }]
            }, {
                xtype: 'displayfield',
                fieldLabel: pvetkGettext('Storage behavior'),
                value: 'Allocates one ordinary PVE VM image only. It does not create, edit, or delete storage configuration. If NVMe attach fails, the new volume remains preserved as unusedN.'
            }];
        },

        submit: function () {
            var me = this;
            var form = me.down('#form').getForm();
            var values;
            if (!form.isValid()) {
                return;
            }
            values = form.getValues();
            values.storage = values.hdstorage;
            values.size_gib = values.disksize;
            values.format = values.diskformat;
            values.attach = boolValue(form.findField('attach').getValue());
            values.use_intel_id = boolValue(form.findField('use_intel_id').getValue());
            values.ocp = boolValue(form.findField('ocp').getValue());
            delete values.hdstorage;
            delete values.disksize;
            delete values.diskformat;
            delete values.hdimage;
            me.close();
            taskRequest(me.view, 'create-unused', values);
        }
    });

    Ext.define('PVE.virtualnvme.AttachWindow', {
        extend: 'Ext.window.Window',
        title: pvetkGettext('Attach existing volume as NVMe'),
        modal: true,
        width: 620,
        bodyPadding: 10,

        initComponent: function () {
            var me = this;
            me.candidateStore = Ext.create('Ext.data.Store', {
                fields: ['slot', 'volid', 'path', 'available', 'error'],
                data: []
            });
            me.items = [{
                xtype: 'form',
                itemId: 'form',
                border: false,
                defaults: { anchor: '100%', labelWidth: 170 },
                items: me.formItems()
            }];
            me.buttons = [{
                text: pvetkGettext('Attach'),
                iconCls: 'fa fa-plus',
                handler: function () { me.submit(); }
            }, { text: pvetkGettext('Cancel'), handler: function () { me.close(); } }];
            PVE.virtualnvme.AttachWindow.superclass.initComponent.call(me);
            me.on('show', function () { me.loadCandidates(); });
        },

        formItems: function () {
            var me = this;
            return [{
                xtype: 'combo',
                name: 'slot',
                fieldLabel: pvetkGettext('Existing unused volume'),
                store: me.candidateStore,
                queryMode: 'local',
                displayField: 'volid',
                valueField: 'slot',
                editable: false,
                forceSelection: true,
                allowBlank: false,
                listConfig: {
                    getInnerTpl: function () {
                        return '<b>{slot}</b> - {volid}<br><small>{path}</small>';
                    }
                }
            }, {
                xtype: 'numberfield',
                name: 'nvme_index',
                fieldLabel: pvetkGettext('NVMe index'),
                emptyText: pvetkGettext('Auto'),
                minValue: 0,
                maxValue: 255,
                allowBlank: true
            }, {
                xtype: 'combo',
                name: 'logical_block_size',
                fieldLabel: pvetkGettext('Logical block size'),
                store: [[4096, '4096 B'], [512, '512 B']],
                value: 4096,
                editable: false,
                forceSelection: true
            }, {
                xtype: 'numberfield',
                name: 'nsid',
                fieldLabel: pvetkGettext('Namespace ID'),
                value: 1,
                minValue: 1
            }, {
                xtype: 'textfield',
                name: 'serial',
                fieldLabel: pvetkGettext('Serial'),
                emptyText: pvetkGettext('Auto')
            }, {
                xtype: 'fieldset',
                title: pvetkGettext('Advanced controller options'),
                collapsible: true,
                collapsed: true,
                defaults: { anchor: '100%', labelWidth: 160 },
                items: [{
                    xtype: 'numberfield', name: 'max_ioqpairs', fieldLabel: pvetkGettext('max_ioqpairs'), minValue: 1
                }, {
                    xtype: 'numberfield', name: 'msix_qsize', fieldLabel: pvetkGettext('msix_qsize'), minValue: 1
                }, {
                    xtype: 'numberfield', name: 'mdts', fieldLabel: pvetkGettext('mdts'), minValue: 0
                }, {
                    xtype: 'checkbox', name: 'use_intel_id', fieldLabel: pvetkGettext('use-intel-id')
                }, {
                    xtype: 'checkbox', name: 'ocp', fieldLabel: pvetkGettext('OCP mode')
                }]
            }, {
                xtype: 'displayfield',
                fieldLabel: pvetkGettext('Storage behavior'),
                value: 'The selected volume is not resized, moved, deleted, or reconfigured.'
            }];
        },

        loadCandidates: function () {
            var me = this;
            V.request({
                url: V.apiUrl(me.view.node, 'candidates'),
                method: 'GET',
                params: { vmid: me.view.vmid },
                failure: function (response) {
                    if (handlePluginFailure(me.view, response, null)) {
                        me.close();
                        return;
                    }
                    Ext.Msg.alert('Virtual NVMe', V.errorText(response));
                },
                success: function (response) {
                    var rows = response.result.data.data || [];
                    rows = rows.filter(function (item) { return item.available; });
                    me.candidateStore.loadData(rows);
                }
            });
        },

        submit: function () {
            var me = this;
            var form = me.down('#form').getForm();
            var values;
            if (!form.isValid()) {
                return;
            }
            values = form.getValues();
            values.use_intel_id = boolValue(form.findField('use_intel_id').getValue());
            values.ocp = boolValue(form.findField('ocp').getValue());
            me.close();
            taskRequest(me.view, 'attach', values);
        }
    });

    Ext.define('PVE.virtualnvme.ParamsWindow', {
        extend: 'Ext.window.Window',
        title: pvetkGettext('Virtual NVMe parameters'),
        modal: true,
        width: 610,
        bodyPadding: 10,

        initComponent: function () {
            var me = this;
            var record = me.record;
            var cp = record.get('controller_params') || {};
            var np = record.get('namespace_params') || {};
            me.items = [{
                xtype: 'form',
                itemId: 'form',
                border: false,
                defaults: { anchor: '100%', labelWidth: 175 },
                items: [{
                    xtype: 'displayfield', fieldLabel: pvetkGettext('NVMe index'), value: record.get('index')
                }, {
                    xtype: 'textfield', name: 'serial', fieldLabel: pvetkGettext('Serial'), value: record.get('serial')
                }, {
                    xtype: 'combo', name: 'logical_block_size', fieldLabel: pvetkGettext('Logical block size'),
                    store: [[4096, '4096 B'], [512, '512 B']],
                    value: parseInt(record.get('logical_block_size'), 10) || 512,
                    editable: false, forceSelection: true
                }, {
                    xtype: 'numberfield', name: 'nsid', fieldLabel: pvetkGettext('Namespace ID'),
                    value: parseInt(record.get('nsid'), 10) || 1, minValue: 1
                }, {
                    xtype: 'numberfield', name: 'max_ioqpairs', fieldLabel: pvetkGettext('max_ioqpairs'), value: cp.max_ioqpairs
                }, {
                    xtype: 'numberfield', name: 'msix_qsize', fieldLabel: pvetkGettext('msix_qsize'), value: cp.msix_qsize
                }, {
                    xtype: 'numberfield', name: 'mdts', fieldLabel: pvetkGettext('mdts'), value: cp.mdts
                }, {
                    xtype: 'checkbox', name: 'use_intel_id', fieldLabel: pvetkGettext('use-intel-id'),
                    checked: !!record.get('use_intel_id')
                }, {
                    xtype: 'checkbox', name: 'ocp', fieldLabel: pvetkGettext('OCP mode'), checked: !!record.get('ocp')
                }, {
                    xtype: 'fieldset', title: pvetkGettext('Namespace metadata / protection'), collapsible: true,
                    collapsed: true, defaults: { anchor: '100%', labelWidth: 160 }, items: [
                        { xtype: 'numberfield', name: 'ms', fieldLabel: 'ms', value: np.ms },
                        { xtype: 'numberfield', name: 'mset', fieldLabel: pvetkGettext('mset'), value: np.mset },
                        { xtype: 'numberfield', name: 'pi', fieldLabel: 'pi', value: np.pi },
                        { xtype: 'numberfield', name: 'pil', fieldLabel: pvetkGettext('pil'), value: np.pil },
                        { xtype: 'numberfield', name: 'pif', fieldLabel: pvetkGettext('pif (0 or 2)'), value: np.pif }
                    ]
                }]
            }];
            me.buttons = [{
                text: pvetkGettext('Apply'), iconCls: 'fa fa-check', handler: function () { me.submit(); }
            }, { text: pvetkGettext('Cancel'), handler: function () { me.close(); } }];
            PVE.virtualnvme.ParamsWindow.superclass.initComponent.call(me);
        },

        submit: function () {
            var me = this;
            var form = me.down('#form').getForm();
            var values;
            if (!form.isValid()) {
                return;
            }
            values = form.getValues();
            ['use_intel_id', 'ocp'].forEach(function (name) {
                values[name] = boolValue(form.findField(name).getValue());
            });
            values.index = me.record.get('index');
            me.close();
            taskRequest(me.view, 'set-params', values);
        }
    });

    Ext.define('PVE.virtualnvme.MoveStorageWindow', {
        extend: 'Ext.window.Window',
        title: pvetkGettext('Move VM storage'),
        modal: true,
        width: 560,
        bodyPadding: 10,

        initComponent: function () {
            var me = this;
            me.items = [{
                xtype: 'form', itemId: 'form', border: false,
                defaults: { anchor: '100%', labelWidth: 150 },
                items: [{
                    xtype: 'displayfield', fieldLabel: pvetkGettext('Selected'),
                    value: me.record ? ('nvme' + me.record.get('index') + ' - ' + me.record.get('volid')) : 'Whole VM'
                }, {
                    xtype: 'checkbox', name: 'all_devices', fieldLabel: pvetkGettext('Scope'),
                    boxLabel: pvetkGettext('Move all Virtual NVMe backing volumes'), checked: !me.record
                }, {
                    xtype: 'checkbox', name: 'include_standard', fieldLabel: pvetkGettext('Standard disks'),
                    boxLabel: pvetkGettext('Also move all standard VM disks (SCSI/VirtIO/SATA/IDE/EFI/TPM)'),
                    checked: !me.record
                }, {
                    xtype: 'pveStorageSelector', name: 'target_storage',
                    fieldLabel: pvetkGettext('Target storage'), nodename: me.view.node,
                    storageContent: 'images', autoSelect: false, allowBlank: false
                }, {
                    xtype: 'displayfield', fieldLabel: pvetkGettext('Safety'),
                    value: 'VM must be stopped. Native PVE disk move transfers standard and Virtual NVMe backing volumes. CD-ROM/ISO devices are not moved. Source volumes are kept until final verification succeeds.'
                }]
            }];
            me.buttons = [{
                text: pvetkGettext('Move'), iconCls: 'fa fa-exchange', handler: function () { me.submit(); }
            }, { text: pvetkGettext('Cancel'), handler: function () { me.close(); } }];
            PVE.virtualnvme.MoveStorageWindow.superclass.initComponent.call(me);
        },

        submit: function () {
            var me = this;
            var form = me.down('#form').getForm();
            var values;
            if (!form.isValid()) { return; }
            values = form.getValues();
            if (!form.findField('all_devices').getValue() && me.record) {
                values.index = me.record.get('index');
            }
            values.include_standard = boolValue(form.findField('include_standard').getValue());
            delete values.all_devices;
            me.close();
            taskRequest(me.view, 'move-storage', values);
        }
    });

    Ext.define('PVE.virtualnvme.MigrateWindow', {
        extend: 'Ext.window.Window',
        title: pvetkGettext('Migrate VM with Virtual NVMe'),
        modal: true,
        width: 590,
        bodyPadding: 10,

        initComponent: function () {
            var me = this;
            me.items = [{
                xtype: 'form', itemId: 'form', border: false,
                defaults: { anchor: '100%', labelWidth: 180 },
                items: [{
                    xtype: 'pveNodeSelector', name: 'target_node', itemId: 'targetNode',
                    fieldLabel: pvetkGettext('Target node'), allowBlank: false,
                    listeners: {
                        change: function (field, value) {
                            var storage = me.down('#targetStorage');
                            if (storage) {
                                storage.setValue(null);
                                storage.setNodename(value || '');
                            }
                        }
                    }
                }, {
                    xtype: 'pveStorageSelector', name: 'target_storage', itemId: 'targetStorage',
                    fieldLabel: pvetkGettext('Target storage (all local disks)'), storageContent: 'images',
                    autoSelect: false, allowBlank: true,
                    emptyText: pvetkGettext('Keep native PVE storage mapping')
                }, {
                    xtype: 'displayfield', fieldLabel: pvetkGettext('Migration mode'),
                    value: '<b>Offline only.</b> Native PVE migrates the whole VM. If target storage is selected, PVE applies it to all local VM disks. Virtual NVMe volumes are then activated and relinked on the destination.'
                }, {
                    xtype: 'displayfield', fieldLabel: pvetkGettext('Requirement'),
                    value: 'PVE Virtual NVMe Manager 2.4+ must be installed on the destination node.'
                }]
            }];
            me.buttons = [{
                text: pvetkGettext('Migrate'), iconCls: 'fa fa-send', handler: function () { me.submit(); }
            }, { text: pvetkGettext('Cancel'), handler: function () { me.close(); } }];
            PVE.virtualnvme.MigrateWindow.superclass.initComponent.call(me);
        },

        submit: function () {
            var me = this;
            var form = me.down('#form').getForm();
            var values;
            if (!form.isValid()) { return; }
            values = V.compactParams(form.getValues());
            if (values.target_node === me.view.node) {
                Ext.Msg.alert('Virtual NVMe', 'Target node must differ from the current node.');
                return;
            }
            Ext.Msg.confirm('Offline VM migration',
                'Migrate VM ' + me.view.vmid + ' from <b>' + V.escape(me.view.node) +
                '</b> to <b>' + V.escape(values.target_node) + '</b>?<br><br>' +
                'The VM must remain stopped until destination Virtual NVMe verification completes.',
                function (answer) {
                    if (answer !== 'yes') { return; }
                    me.close();
                    V.request({
                        url: V.apiUrl(me.view.node, 'migrate-node'),
                        method: 'POST',
                        params: Ext.apply({ vmid: me.view.vmid }, V.approvedMutationParams('migrate-node', values)),
                        failure: function (response) {
                            handlePluginFailure(me.view, response, 'Virtual NVMe migration');
                        },
                        success: function (response) {
                            V.showTask(response.result.data);
                        }
                    });
                });
        }
    });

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
            me.columns = me.gridColumns();
            me.tbar = me.toolbarItems();
            me.dockedItems = [{
                xtype: 'component',
                dock: 'top',
                itemId: 'vmStateInfo',
                cls: 'vnvme-status-box vnvme-status-loading',
                html: '<b>VM state:</b> loading · disk-changing operations are disabled until the VM is confirmed stopped.'
            }, {
                xtype: 'component',
                dock: 'top',
                itemId: 'compatWarning',
                cls: 'vnvme-status-box vnvme-status-warning',
                html: '<b>Compatibility:</b> backing volumes stay as unusedN entries. ' +
                    'Standard PVE vzdump does not include unused volumes. ' +
                    'Native snapshot, clone and migration are blocked; use Virtual NVMe offline migration.'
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
                { text: pvetkGettext('NSID'), dataIndex: 'nsid', width: 70, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('LBA'), dataIndex: 'logical_block_size', width: 90, renderer: function (v) { return Number.isSafeInteger(v) && v > 0 ? v + ' B' : pvetkGettext('Unknown'); } },
                { text: pvetkGettext('unusedN'), dataIndex: 'slot', width: 90, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('PVE volume'), dataIndex: 'volid', flex: 1, minWidth: 180, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('Backing path'), dataIndex: 'path', flex: 1, minWidth: 220, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('Format'), dataIndex: 'format', width: 80, renderer: function (v) { return V.escape(v === null || v === undefined || v === '' ? pvetkGettext('Unknown') : v); } },
                { text: pvetkGettext('State'), dataIndex: 'state', width: 95, renderer: function (v) { return V.statusHtml(v); } }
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
                    taskRequest(me, 'activate', {});
                }
            }, {
                text: pvetkGettext('Preflight'), itemId: 'preflightBtn', iconCls: 'fa fa-check-square-o', handler: function () {
                    resultRequest(me, 'preflight', 'Virtual NVMe preflight');
                }
            }, {
                text: pvetkGettext('Verify'), itemId: 'verifyBtn', iconCls: 'fa fa-search', handler: function () {
                    resultRequest(me, 'verify', 'Virtual NVMe verification');
                }
            }, {
                text: pvetkGettext('Repair'), itemId: 'repairBtn', disabled: true, iconCls: 'fa fa-wrench', handler: function () { me.previewRepair(); }
            }, {
                text: pvetkGettext('Recovery status'), itemId: 'recoveryBtn', iconCls: 'fa fa-info-circle',
                handler: function () { me.showRecovery(); }
            }, '->', {
                text: pvetkGettext('Refresh'), itemId: 'refreshBtn', iconCls: 'fa fa-refresh', handler: function () {
                    me.reloadData();
                    me.loadMetadata();
                }
            }];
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
                    button.setTooltip('PVE Virtual NVMe Manager is not installed on this node.');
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
                ? '<b>VM state:</b> ' + V.escape(status || 'unknown') +
                    ' · Virtual NVMe operations are unavailable because the plugin is not installed on this node.'
                : (stopped
                    ? '<b>VM state:</b> stopped · observation checks passed; the server still authorizes every change.'
                    : '<b>VM state:</b> ' + V.escape(status || 'unknown') +
                        ' · <b>disk-changing operations are disabled.</b> Stop the VM first.');
            if (recoveryBlocked && !me.pluginUnavailable) {
                message = '<b>' + V.escape(pvetkGettext('Recovery verification required')) + '</b> · ' +
                    V.escape((me.operationRecovery || {}).reason || me.recoveryError || pvetkGettext('Refresh operation status before changing disks.'));
            }
            message = observationHeader(me, status, message);
            var stateInfo = me.down('#vmStateInfo');
            var ids = [
                'createDiskBtn', 'attachBtn', 'detachBtn', 'paramsBtn',
                'moveBtn', 'migrateBtn', 'activateBtn', 'repairBtn'
            ];

            me.vmStatus = status || 'unknown';
            ids.forEach(function (id) {
                var button = me.down('#' + id);
                if (button) {
                    var transferHeld = id === 'moveBtn' || id === 'migrateBtn';
                    button.setDisabled(!stopped || transferHeld);
                    if (transferHeld) {
                        button.setTooltip('Transfer held pending cluster recovery qualification.');
                        return;
                    }
                    button.setTooltip(stopped ? '' : (me.pluginUnavailable ? 'Plugin not installed on this node.' : 'Stop the VM before changing disks.'));
                }
            });
            if (stateInfo) {
                stateInfo.update(message);
                stateInfo.removeCls([
                    'vnvme-status-loading', 'vnvme-status-success',
                    'vnvme-status-warning', 'vnvme-status-error'
                ]);
                stateInfo.addCls(me.pluginUnavailable ? 'vnvme-status-info' : (stopped ? 'vnvme-status-success' : 'vnvme-status-warning'));
            }
        },

        setOperationRecovery: function (report) {
            this.operationRecovery = recoveryReport(report, this.vmid);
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
                report = recoveryReport(report, me.vmid);
                me.operationProbePending = false;
                me.recoveryError = report ? '' : pvetkGettext('Recovery observation unavailable or invalid.');
                me.setOperationRecovery(report);
                me.updateMutationState(report ? report.vm_status : 'unknown');
                var callbacks = me.recoveryCallbacks.splice(0);
                callbacks.forEach(function (done) { done(report, response); });
            }
            V.request({url: V.apiUrl(me.node, 'recovery-status'), method: 'GET',
                params: {vmid: me.vmid}, timeout: 15000,
                success: function (response) { var result = response && response.result && response.result.data; finish(result && result.data || null, response); },
                failure: function (response) { finish(null, response); }});
        },

        showRecovery: function () {
            var me = this;
            me.refreshOperationState(function (report, response) {
                if (!report) { Ext.Msg.alert(pvetkGettext('Recovery status'), V.escape(pvetkGettext('Node') + ': ' + me.node + ' · VM ' + me.vmid) + '<br>' + V.escape(window.PVEToolkit.apiErrorMessage(response)) + '<br>' + V.escape(pvetkGettext('Refresh operation status before changing disks.'))); return; }
                window.PVEToolkit.showOperationalReport({title: pvetkGettext('Recovery status'),
                    scope: pvetkGettext('Node') + ': ' + me.node + ' · VM ' + me.vmid,
                    summary: report.blocked ? pvetkGettext('Action required') : pvetkGettext('Observation status'),
                    rows: [{node: me.node, object: 'VM ' + me.vmid,
                        status: report.state || pvetkGettext('Unknown'),
                        message: report.reason || pvetkGettext('No persistent operation marker.')},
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
                    var cmp = me.down('#versionInfo');
                    if (V.isPluginMissing(response)) {
                        me.markPluginUnavailable(response);
                        return;
                    }
                    if (cmp && !me.destroyed && !me.destroying) {
                        cmp.update('<b>PVE Virtual NVMe Manager</b> · package ' +
                            V.escape(V.packageVersion || V.version) + ' · API unavailable');
                    }
                },
                success: function (response) {
                    var meta = response.result.data || {};
                    var cmp = me.down('#versionInfo');
                    var apiVersion = meta.api_version || meta.version || '?';
                    var engineVersion = meta.engine_version || '?';
                    var mismatch = apiVersion !== V.version || engineVersion !== V.version;
                    if (!cmp || me.destroyed || me.destroying) {
                        return;
                    }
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
            me.store.removeAll(); me.setOperationRecovery(null);
            me.updateMutationState('unknown');
            if (me.rendered) { me.setLoading('Refreshing Virtual NVMe...'); }
            function current() { return !me.destroyed && !me.destroying && generation === me.layoutGeneration && me.layoutPending; }
            function failed(response) {
                if (!current()) { return; }
                me.setLoading(false); me.layoutPending = false; me.layoutReady = false;
                me.setOperationRecovery(null); me.updateMutationState('unknown');
                if (response && V.isPluginMissing(response)) { me.markPluginUnavailable(response); return; }
                Ext.Msg.alert('Virtual NVMe', V.escape(pvetkGettext('Layout observation unavailable or invalid.')));
            }
            V.request({url: V.apiUrl(me.node, 'layout'), method: 'GET', params: {vmid: me.vmid},
                failure: failed,
                success: function (response) {
                    if (!current()) { return; }
                    var payload = layoutPayload(response, me.vmid);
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
            var record = selectedRecord(me);
            if (!record) {
                Ext.Msg.alert('Virtual NVMe', 'Select a virtual NVMe device first.');
                return;
            }
            if (!record.get('slot') && record.get('path_exists') !== false) {
                Ext.Msg.alert(
                    'Virtual NVMe',
                    'nvme' + record.get('index') +
                    ' has an existing backing path but no unusedN link.<br><br>' +
                    '<b>Detach is blocked to avoid losing the storage reference. Recover/register the PVE volume first.</b>'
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
            var record = selectedRecord(me);
            if (record && !record.get('slot')) {
                Ext.Msg.alert('Virtual NVMe',
                    'nvme' + record.get('index') + ' is an orphan and is not linked to an unusedN volume. ' +
                    'Remove/recover the orphan first. To move all VM disks, clear the selection and use Move VM Storage again.');
                return;
            }
            Ext.create('PVE.virtualnvme.MoveStorageWindow', { view: me, record: record }).show();
        },

        editSelected: function () {
            var me = this;
            var record = selectedRecord(me);
            if (!record) {
                Ext.Msg.alert('Virtual NVMe', 'Select a virtual NVMe device first.');
                return;
            }
            Ext.create('PVE.virtualnvme.ParamsWindow', { view: me, record: record }).show();
        },

        previewRepair: function () {
            var me = this;
            resultRequest(me, 'repair-preview', 'Repair preview', function (result) {
                var count = (result.changes || []).length;
                if (!count) {
                    Ext.Msg.alert('Repair preview', 'No repairable issues found.');
                    return;
                }
                Ext.Msg.confirm('Repair preview',
                    '<pre class="vnvme-pre vnvme-pre-scroll">' +
                    V.escape(JSON.stringify(result.changes, null, 2)) + '</pre>' +
                    '<br>Apply these storage-neutral QEMU args repairs?',
                    function (answer) {
                        if (answer === 'yes') {
                            taskRequest(me, 'repair', {});
                        }
                    });
            });
        }
    });
}());
