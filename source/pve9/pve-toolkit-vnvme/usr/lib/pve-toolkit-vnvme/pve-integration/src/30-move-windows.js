/* PVE Virtual NVMe Manager - windows to move disks and the VM. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var V = window.PVEToolkitVirtualNVMe;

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
                    value: me.record ? ('nvme' + me.record.get('index') + ' - ' + me.record.get('volid')) : pvetkGettext('Whole VM')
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
                    value: pvetkGettext('VM must be stopped. Native PVE disk move transfers standard and Virtual NVMe backing volumes. CD-ROM/ISO devices are not moved. Source volumes are kept until final verification succeeds.')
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
            values.include_standard = V.boolValue(form.findField('include_standard').getValue());
            delete values.all_devices;
            me.close();
            V.taskRequest(me.view, 'move-storage', values);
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
                    value: pvetkGettext('Offline only. Native PVE migrates the whole VM. If target storage is selected, PVE applies it to all local VM disks. Virtual NVMe volumes are then activated and relinked on the destination.')
                }, {
                    xtype: 'displayfield', fieldLabel: pvetkGettext('Requirement'),
                    value: pvetkGettext('Both nodes need compatible versions of the Virtual NVMe module. This is checked before migration.')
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
                Ext.Msg.alert('Virtual NVMe', pvetkGettext('Target node must differ from the current node.'));
                return;
            }
            Ext.Msg.confirm(pvetkGettext('Offline VM migration'),
                PVEToolkitI18n.html('Migrate VM {0} from {1} to {2}?', [me.view.vmid, me.view.node, values.target_node]) + '<br><br>' +
                pvetkGettext('The VM must remain stopped until destination Virtual NVMe verification completes.'),
                function (answer) {
                    if (answer !== 'yes') { return; }
                    me.close();
                    V.request({
                        url: V.apiUrl(me.view.node, 'migrate-node'),
                        method: 'POST',
                        params: Ext.apply({ vmid: me.view.vmid }, V.approvedMutationParams('migrate-node', values)),
                        failure: function (response) {
                            V.handlePluginFailure(me.view, response, pvetkGettext('Virtual NVMe migration'));
                        },
                        success: function (response) {
                            V.showTask(response.result.data);
                        }
                    });
                });
        }
    });
}());
