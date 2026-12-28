/* VM-04. A node-level proposal is independent of existing guest settings. */
(function () {
    'use strict';
    const S = window.PVEToolkit, C = S.vmCreate;
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }

    function fields() {
        const off = ['off', tr('Off')];
        return [
            ['vmid', 'VMID', null, tr('Suggest an ID')], ['pool', tr('Resource pool'), null, tr('Optional')],
            ['os', tr('Guest OS'), [['linux', 'Linux'], ['win11', 'Windows 11']]],
            ['machine', tr('Machine'), [['q35', 'q35'], ['i440fx', 'i440fx']]],
            ['firmware', tr('Firmware'), [['ovmf', 'OVMF'], ['seabios', 'SeaBIOS']]],
            ['secure', 'Secure Boot', [off, ['on', tr('Enabled')]]],
            ['tpm', 'TPM', [off, ['2.0', '2.0']]], ['cpu', 'CPU', [['x86-64-v2-AES', 'x86-64-v2-AES'], ['host', 'host']]],
            ['sockets', tr('Sockets')], ['cores', tr('Cores per socket')],
            ['memory', tr('Memory (MiB)')], ['numa', 'NUMA', [off, ['on', tr('Enabled')]]],
            ['controller', tr('Disk controller'), [['virtio-scsi-single', 'VirtIO SCSI single'], ['virtio-scsi-pci', 'VirtIO SCSI']]],
            ['pages', tr('Huge pages'), [off, ['any', tr('Automatic')],
                ['2', '2 MiB'], ['1024', '1 GiB']]],
            ['storage', tr('Disk storage'), null, tr('Storage ID')], ['disk', tr('Disk size (GiB)')],
            ['bridge', tr('Network bridge'), null, 'vmbr0'], ['vlan', 'VLAN', null, '1–4094'],
        ];
    }

    function field([key, title, options, hint], draft) {
        const common = {itemId: key, fieldLabel: title, labelWidth: 145, flex: 1, margin: '0 8 7 0',
            value: draft[key] ?? '', emptyText: hint || ''};
        if (options) {
            return {...common, xtype: 'combobox', queryMode: 'local', editable: false,
                forceSelection: true, store: options, valueField: 'field1', displayField: 'field2'};
        }
        const numeric = ['vmid', 'sockets', 'cores', 'memory', 'disk', 'vlan'].includes(key);
        return {...common, xtype: 'textfield', maxLength: numeric ? 10 : 255,
            ...(numeric ? {inputAttrTpl: 'inputmode="numeric"'} : {})};
    }

    function inputs(draft) {
        const profiles = [['linux', tr('General Linux')], ['win11', 'Windows 11'],
            ['storage', tr('Storage QA')], ['latency', tr('Low latency')]];
        const pick = field(['preset', tr('Profile'), profiles], {preset: 'linux'});
        const apply = {xtype: 'button', text: tr('Load suggestions'), itemId: 'suggest', handler(button) {
            const win = button.up('window');
            const profile = C.profiles[win.down('#preset').getValue()];
            for (const [k, value] of Object.entries(profile)) { win.down('#' + k).setValue(value); }
            win.down('#problem').hide();
        }};
        const items = [{xtype: 'container', layout: 'hbox', items: [pick, apply], margin: '0 8 8 0'}];
        const inputs = fields().map(spec => field(spec, draft));
        while (inputs.length) { items.push({xtype: 'container', layout: 'hbox', items: inputs.splice(0, 2)}); }
        return items;
    }

    C.open = function (panel) {
        const node = panel.nodename;
        const win = Ext.create('Ext.window.Window', {
            title: tr('Plan a new VM') + ' · ' + S.escape(node), modal: true, layout: 'anchor', itemId: 'vmCreatePlan',
            bodyPadding: 14, width: Math.min(810, window.innerWidth - 32), maxHeight: window.innerHeight - 40,
            scrollable: 'y', defaults: {anchor: '100%'},
            items: [{xtype: 'component', margin: '0 0 12',
                html: S.escape(tr('Edit the suggestions and preview one node. No VM, disk or reservation is created.'))},
                ...inputs(panel.draft || C.profiles.linux),
                {xtype: 'component', itemId: 'problem', hidden: true, html: S.escape(tr('Check the proposed settings'))}],
            buttons: [{text: tr('Cancel'), handler: () => win.close()},
                {text: tr('Preview'), itemId: 'preview', handler: () => {
                    const raw = {};
                    for (const [key, , options] of fields()) {
                        const input = win.down('#' + key);
                        raw[key] = options ? input.getValue() : input.getRawValue().trim();
                    }
                    const draft = C.parse(raw);
                    if (!draft) { win.down('#problem').show(); return; }
                    win.close();
                    if (S.alive(panel) && panel.nodename === node) { panel.preview(draft); }
                }}],
        });
        win.show();
    };

    function column(text, dataIndex, flex) {
        return {text, dataIndex, flex, cellWrap: true, renderer(value, meta) {
            meta.tdStyle = 'overflow-wrap:anywhere';
            return S.escape(value);
        }};
    }

    Ext.define('PVEToolkit.VMPlanner', {
        extend: 'Ext.grid.Panel', alias: 'widget.pveToolkitVMPlanner', border: false,
        initComponent: function () {
            const me = this;
            me.expire = S.staleTimer(me, () => me.clearPlan(S.staleText()));
            Ext.apply(me, {
                store: Ext.create('Ext.data.Store', {
                    fields: ['group', 'key', 'current', 'note', 'order'],
                    grouper: {property: 'group', sortProperty: 'order'}, sorters: [{property: 'order', direction: 'ASC'}],
                }),
                features: [{ftype: 'grouping', groupHeaderTpl: '{name:htmlEncode}', enableGroupingMenu: false}],
                viewConfig: {enableTextSelection: true, markDirty: false},
                columns: [column(tr('Setting'), 'key', 2), column(tr('Proposal and observations'), 'current', 2),
                    column(tr('Details'), 'note', 4)],
                tbar: {enableOverflow: true, items: [
                    {text: tr('Plan a new VM'), iconCls: 'fa fa-plus-circle', handler: () => C.open(me)},
                    {text: tr('Refresh'), iconCls: 'fa fa-refresh', disabled: true, itemId: 'recheck',
                        handler: () => { if (me.draft) { me.preview(me.draft); } }},
                    {text: tr('Clear plan'), iconCls: 'fa fa-eraser', handler: () => me.clearPlan()},
                ]},
                bbar: [{xtype: 'component', flex: 1, html: S.escape(tr('Preview only. No VM created.'))}],
                listeners: {afterrender: () => me.clearPlan(), beforedestroy: () => {
                    me.cancelRead?.(); me.expire(false); me.draft = null;
                }},
            });
            Ext.grid.Panel.prototype.initComponent.call(me);
        },
        clearPlan: function (reason) {
            this.cancelRead?.();
            this.expire(false);
            this.draft = null;
            this.down('#recheck').setDisabled(true);
            this.getStore().loadData([{group: tr('New virtual machine'), key: this.nodename, current: reason || tr('Read only'),
                note: tr('Open the planner to check a proposed VM on this node.')}]);
        },
        preview: function (p) {
            const node = this.nodename;
            this.clearPlan(tr('Loading...'));
            this.cancelRead = C.read(node, p, (rows, message) => {
                if (!S.alive(this)) { return; }
                if (this.nodename !== node || (this.pveSelNode && this.pveSelNode.data?.node !== node)) {
                    this.clearPlan(S.staleText()); return;
                }
                if (!rows) { this.clearPlan(message); return; }
                this.draft = p;
                this.getStore().loadData(rows);
                this.down('#recheck').setDisabled(false);
                this.expire(true);
            });
        },
    });
}());
