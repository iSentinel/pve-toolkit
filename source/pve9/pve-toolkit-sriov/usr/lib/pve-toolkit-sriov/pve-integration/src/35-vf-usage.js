/* VM/VF assignment inventory with PTP Hardware Clock visibility. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var S = window.SRIOV;

    function makeStore() {
        return Ext.create('Ext.data.Store', {
            fields: [
                'pf_pci', 'pf_iface', 'vf_index', 'vf_pci', 'iommu_group',
                'driver', 'vf_mac', 'vmid', 'vm_name', 'vm_status', 'hostpci', 'mapping',
                'owners', 'assignment_count', 'conflict', 'pf_phc_device',
                'pf_phc_clock_name', 'pf_ptp_hw_tx', 'pf_ptp_hw_rx',
                'vf_phc_device', 'vf_phc_clock_name', 'vf_ptp_capable',
                'vf_ptp_state', 'vf_ptp_note',
                'guest_phcs', 'guest_phc_count', 'guest_phcs_checked'
            ],
            sorters: [{ property: 'pf_pci', direction: 'ASC' },
                { property: 'vf_index', direction: 'ASC' }]
        });
    }

    function ownerRenderer(value, meta, record) {
        var owners = record.get('owners') || [];
        if (!owners.length) { return '<span class="sriov-muted">'+Ext.String.htmlEncode(pvetkGettext('No owner reported'))+'</span>'; }
        return owners.map(function (owner) {
            var name = Ext.String.htmlEncode(owner.name || 'VM');
            var status = Ext.String.htmlEncode(pvetkGettext(owner.status === 'running' ? 'Running' : owner.status === 'stopped' ? 'Stopped' : 'Unknown'));
            return name + ' (' + owner.vmid + ') — ' + status;
        }).join('<br>');
    }

    function sourceRenderer(value, meta, record) {
        var owners = record.get('owners') || [];
        return owners.map(function (owner) {
            var slot = Ext.String.htmlEncode(owner.hostpci || 'hostpci');
            var source = owner.mapping
                ? 'mapping=' + Ext.String.htmlEncode(owner.mapping)
                : Ext.String.htmlEncode(record.get('vf_pci') || '');
            return owner.vmid + ':' + slot + ' (' + source + ')';
        }).join('<br>');
    }


    function vfPhcRenderer(value, meta, record) {
        var state = record.get('vf_ptp_state') || 'unknown';
        var note = PVEToolkitI18n.diagnostic(record.get('vf_ptp_note') || '');
        if (note) {
            meta.tdAttr = 'data-qtip="' + Ext.String.htmlEncode(Ext.String.htmlEncode(note)) + '"';
        }
        if (state === 'guest-owned') {
            return '<span class="sriov-muted">'+Ext.String.htmlEncode(pvetkGettext('Guest-owned'))+'</span>';
        }
        if (state === 'unavailable') {
            return '<span class="sriov-muted">'+Ext.String.htmlEncode(pvetkGettext('Unavailable'))+'</span>';
        }
        return Ext.String.htmlEncode(state === 'unknown' ? pvetkGettext('Unknown') : value || '-');
    }

    function guestPhcRenderer(value, meta, record) {
        meta.tdStyle='white-space:normal';
        if (record.get('guest_phcs_checked') !== true) {
            return '<span class="sriov-muted">' + Ext.String.htmlEncode(pvetkGettext('Not inspected: use VM Time Sync')) + '</span>';
        }
        meta.tdStyle='white-space:normal';
        var items = Array.isArray(value) ? value : [];
        if (!Array.isArray(value)) {return Ext.String.htmlEncode(pvetkGettext('Unknown'));}
        if (!items.length) {return Ext.String.htmlEncode(pvetkGettext('No guest hardware PHC reported'));}
        return items.map(function(item){return Ext.String.htmlEncode(item.device || '') + '<br><small>'
            + Ext.String.htmlEncode(item.clock_name || '') + '</small>';}).join('<br>');
    }

    function conflictRenderer(value, meta, record) {
        var count = record.get('assignment_count');
        if (!Number.isSafeInteger(count) || count < 0) { return Ext.String.htmlEncode(pvetkGettext('Unknown')); }
        if (count < 2) { return ''; }
        return '<span class="sriov-text-error">'+Ext.String.htmlEncode(pvetkGettext('Conflict'))+': '
            + PVEToolkitI18n.html('{0} VMs', [count]) + '</span>';
    }

    function factory(node) {
        var store = makeStore();
        var grid = Ext.create('Ext.grid.Panel', {
            store: store, border: false,
            columns: [
                { text: 'PF', dataIndex: 'pf_pci', width: 120, renderer: Ext.String.htmlEncode },
                { text: pvetkGettext('Interface'), dataIndex: 'pf_iface', width: 120, renderer:function(v){return Ext.String.htmlEncode(String(v||'-'));} },
                { text: pvetkGettext('PF PHC'), dataIndex: 'pf_phc_device', width: 85, hidden:true,
                    renderer: function (v) { return Ext.String.htmlEncode(v || '-'); } },
                { text: 'HW TS', dataIndex: 'pf_ptp_hw_tx', width: 75, hidden:true,
                    renderer: function (v, m, r) {
                        var tx=r.get('pf_ptp_hw_tx'),rx=r.get('pf_ptp_hw_rx');
                        if(typeof tx!=='boolean' || typeof rx!=='boolean')return Ext.String.htmlEncode(pvetkGettext('Unknown'));
                        return (tx ? 'TX' : '-') + '/' + (rx ? 'RX' : '-');
                    } },
                { text: 'VF', dataIndex: 'vf_index', width: 60 },
                { text: pvetkGettext('VF PCI'), dataIndex: 'vf_pci', width: 120, renderer: Ext.String.htmlEncode },
                { text: pvetkGettext('VF MAC'), dataIndex: 'vf_mac', width: 140, hidden:true,
                    renderer: function (value) { return value ? Ext.String.htmlEncode(value) : '-'; } },
                { text: pvetkGettext('VF PHC'), dataIndex: 'vf_phc_device', width: 105, hidden:true,
                    renderer: vfPhcRenderer },
                { text: pvetkGettext('Driver'), dataIndex: 'driver', width: 85, renderer:function(v){return Ext.String.htmlEncode(String(v||'-'));} },
                { text: pvetkGettext('VMs'), dataIndex: 'vmid', flex:1, minWidth:160, cellWrap:true, renderer: ownerRenderer },
                { text: pvetkGettext('Guest Hardware PHC'), dataIndex: 'guest_phcs', flex:1, minWidth:200, cellWrap:true,
                    renderer: guestPhcRenderer },
                { text: pvetkGettext('Assignment(s)'), dataIndex: 'hostpci', width:220, hidden:true,
                    renderer: sourceRenderer },
                { text: pvetkGettext('Conflict'), dataIndex: 'conflict', width: 140,
                    renderer: conflictRenderer }
            ],
            dockedItems:[{xtype:'component',itemId:'vf-details',dock:'bottom',height:110,scrollable:true,padding:8,ariaRole:'status',autoEl:{tag:'div',role:'status','aria-live':'polite'}}],
            title: pvetkGettext('VF assignment observations') + ' — ' + Ext.String.htmlEncode(node),
            viewConfig: {emptyText:pvetkGettext('No visible VF rows'),deferEmptyText:false},
            tbar: {enableOverflow:true,items:[
                { text: pvetkGettext('Reload'), iconCls: 'fa fa-refresh', handler: reload },
                { xtype: 'tbtext', text: pvetkGettext('Reported owners are not proof of exclusive access. Guest inspection is separate in VM Time Sync.') }
            ]}
        });

        function details() {
            var record=grid.getSelectionModel().getSelection()[0],component=grid.down('#vf-details');
            function encode(v){return Ext.String.htmlEncode(String(v===undefined || v===null ? pvetkGettext('Unknown') : v));}
            if(!record){component.update(encode(pvetkGettext('Select a VF to inspect host metadata.')));return;}
            component.update('<b>'+encode(record.get('vf_pci'))+'</b><br>'+encode(pvetkGettext('VF MAC'))+': '+encode(record.get('vf_mac'))
                +' · '+encode(pvetkGettext('PF PHC'))+': '+encode(record.get('pf_phc_device') || pvetkGettext('Unknown'))
                +' · '+encode(pvetkGettext('VF PHC'))+': '+encode(record.get('vf_phc_device') || pvetkGettext('Unknown'))
                +'<br>'+ownerRenderer(null,{},record)+'<br>'+sourceRenderer(null,null,record)+'<br>'+encode(pvetkGettext('Reported owners are not proof of exclusive access. Guest inspection is separate in VM Time Sync.')));
        }
        grid.getSelectionModel().on('selectionchange',details);
        var generation=0, note=S.readNote(grid);
        function reload() {
            var request=++generation;
            grid.setLoading(true);
            store.removeAll(); details(); note.loading();
            S.api.get(node, '/vf-usage').then(function (result) {
                if(grid.destroyed || request!==generation)return;
                if(!result || !Array.isArray(result.data) || result.data.length > 4096 || result.data.some(function(row){
                    return !row || !/^(?:0000:)?[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]$/.test(row.pf_pci || '')
                        || !/^(?:0000:)?[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]$/.test(row.vf_pci || '')
                        || !Number.isSafeInteger(row.vf_index) || row.vf_index<0 || !Array.isArray(row.owners) || row.owners.length > 256
                        || row.assignment_count !== row.owners.length
                        || (row.guest_phcs_checked === true && (!Array.isArray(row.guest_phcs) || row.guest_phcs.length > 256 || row.guest_phcs.some(item => !item || typeof item !== 'object')))
                        || row.owners.some(function(owner){return !owner || !Number.isSafeInteger(owner.vmid) || owner.vmid<1;});
                }))throw Error(pvetkGettext('Invalid server response'));
                if (new Set(result.data.map(row => row.vf_pci.replace(/^0000:/, ''))).size !== result.data.length) { throw Error(pvetkGettext('Invalid server response')); }
                store.loadData(result.data);if(store.getCount())grid.getSelectionModel().select(0);else details();
                note.loaded();
            }).catch(function (error) {
                if(grid.destroyed || request!==generation)return;
                store.removeAll();details();note.failed(error);
            }).finally(function () {
                if (!grid.destroyed && request===generation) { grid.setLoading(false); }
            });
        }

        grid.vfObservation={store:store,reload:reload};
        grid.on('afterrender', reload);
        return grid;
    }

    S.views.vfusage = {
        itemId: 'sriov-vf-usage', text: pvetkGettext('VM / VF assignments'),
        iconCls: 'fa fa-exchange', factory: factory
    };
})();
