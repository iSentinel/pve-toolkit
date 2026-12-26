/* PVE Virtual NVMe Manager - windows for one Virtual NVMe disk. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var V = window.PVEToolkitVirtualNVMe;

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
                description = pvetkGettext('The backing path no longer exists. Only the orphan Virtual NVMe QEMU arguments will be removed.');
            } else {
                description = PVEToolkitI18n.html('By default only the Virtual NVMe QEMU arguments are removed. The backing PVE volume remains registered as {0}.', [record.get('slot')]);
            }

            me.items = [{
                xtype: 'component',
                html: '<div class="vnvme-dialog-lead">' +
                    PVEToolkitI18n.html('Detach {0}?', ['nvme' + record.get('index')]) + '</div><div>' + description + '</div>'
            }, {
                xtype: 'checkboxfield',
                itemId: 'deleteBacking',
                boxLabel: '<b>' + pvetkGettext('Delete backing disk permanently') + '</b>',
                checked: false,
                disabled: !linked,
                margin: '16 0 4 0'
            }, {
                xtype: 'component',
                hidden: !linked,
                cls: 'vnvme-status-box vnvme-status-error',
                html: PVEToolkitI18n.html('When selected, the linked volume {0} will be removed from storage after detach. This cannot be undone.', [record.get('volid')])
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
                V.taskRequest(me.view, 'detach', {
                    index: record.get('index'),
                    slot: record.get('slot') || undefined,
                    delete_backing: V.boolValue(removeDisk)
                });
            };

            if (!removeDisk) {
                run();
                return;
            }
            Ext.Msg.confirm(
                pvetkGettext('Delete backing disk'),
                PVEToolkitI18n.html('Permanently delete {0} after detaching {1}?', [record.get('volid'), 'nvme' + record.get('index')]),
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
                storageLabel: pvetkGettext('Storage'),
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
                    xtype: 'numberfield', name: 'max_ioqpairs', fieldLabel: 'max_ioqpairs', minValue: 1
                }, {
                    xtype: 'numberfield', name: 'msix_qsize', fieldLabel: 'msix_qsize', minValue: 1
                }, {
                    xtype: 'numberfield', name: 'mdts', fieldLabel: 'mdts', minValue: 0
                }, {
                    xtype: 'checkbox', name: 'use_intel_id', fieldLabel: 'use-intel-id'
                }, {
                    xtype: 'checkbox', name: 'ocp', fieldLabel: pvetkGettext('OCP mode')
                }]
            }, {
                xtype: 'displayfield',
                fieldLabel: pvetkGettext('Storage behavior'),
                value: pvetkGettext('Allocates one ordinary PVE VM image only. It does not create, edit, or delete storage configuration. If NVMe attach fails, the new volume remains preserved as unusedN.')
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
            values.attach = V.boolValue(form.findField('attach').getValue());
            values.use_intel_id = V.boolValue(form.findField('use_intel_id').getValue());
            values.ocp = V.boolValue(form.findField('ocp').getValue());
            delete values.hdstorage;
            delete values.disksize;
            delete values.diskformat;
            delete values.hdimage;
            me.close();
            V.taskRequest(me.view, 'create-unused', values);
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
                    xtype: 'numberfield', name: 'max_ioqpairs', fieldLabel: 'max_ioqpairs', minValue: 1
                }, {
                    xtype: 'numberfield', name: 'msix_qsize', fieldLabel: 'msix_qsize', minValue: 1
                }, {
                    xtype: 'numberfield', name: 'mdts', fieldLabel: 'mdts', minValue: 0
                }, {
                    xtype: 'checkbox', name: 'use_intel_id', fieldLabel: 'use-intel-id'
                }, {
                    xtype: 'checkbox', name: 'ocp', fieldLabel: pvetkGettext('OCP mode')
                }]
            }, {
                xtype: 'displayfield',
                fieldLabel: pvetkGettext('Storage behavior'),
                value: pvetkGettext('The selected volume is not resized, moved, deleted, or reconfigured.')
            }];
        },

        loadCandidates: function () {
            var me = this;
            V.request({
                url: V.apiUrl(me.view.node, 'candidates'),
                method: 'GET',
                params: { vmid: me.view.vmid },
                failure: function (response) {
                    if (V.handlePluginFailure(me.view, response, null)) {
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
            values.use_intel_id = V.boolValue(form.findField('use_intel_id').getValue());
            values.ocp = V.boolValue(form.findField('ocp').getValue());
            me.close();
            V.taskRequest(me.view, 'attach', values);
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
                    xtype: 'numberfield', name: 'max_ioqpairs', fieldLabel: 'max_ioqpairs', value: cp.max_ioqpairs
                }, {
                    xtype: 'numberfield', name: 'msix_qsize', fieldLabel: 'msix_qsize', value: cp.msix_qsize
                }, {
                    xtype: 'numberfield', name: 'mdts', fieldLabel: 'mdts', value: cp.mdts
                }, {
                    xtype: 'checkbox', name: 'use_intel_id', fieldLabel: 'use-intel-id',
                    checked: !!record.get('use_intel_id')
                }, {
                    xtype: 'checkbox', name: 'ocp', fieldLabel: pvetkGettext('OCP mode'), checked: !!record.get('ocp')
                }, {
                    xtype: 'fieldset', title: pvetkGettext('Namespace metadata / protection'), collapsible: true,
                    collapsed: true, defaults: { anchor: '100%', labelWidth: 160 }, items: [
                        { xtype: 'numberfield', name: 'ms', fieldLabel: 'ms', value: np.ms },
                        { xtype: 'numberfield', name: 'mset', fieldLabel: 'mset', value: np.mset },
                        { xtype: 'numberfield', name: 'pi', fieldLabel: 'pi', value: np.pi },
                        { xtype: 'numberfield', name: 'pil', fieldLabel: 'pil', value: np.pil },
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
                values[name] = V.boolValue(form.findField(name).getValue());
            });
            values.index = me.record.get('index');
            me.close();
            V.taskRequest(me.view, 'set-params', values);
        }
    });
}());
