
(function(){'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
if(window.PVEToolkit){window.PVEToolkit.registerModule({id:'virtual-nvme',title: pvetkGettext('Virtual NVMe'),iconCls:'fa fa-hdd-o',order:50,description:'QEMU Virtual NVMe management.',makeConfig:function(node){return window.PVEToolkitVirtualNVMe.nodePanel(node);}});}}());





/* PVE Toolkit SR-IOV clone notice.
 * Cloning is not blocked and SR-IOV hostpci assignments are not silently removed.
 * When the source VM owns VFs, explain the duplicate-ownership risk in the native clone window.
 */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    function vfCount(data) {
        var count = 0;
        Ext.Array.each((data && data.adapters) || [], function (adapter) {
            Ext.Array.each(adapter.vfs || [], function (vf) {
                if (vf.assigned_to_current || vf.selected) {
                    count += 1;
                }
            });
        });
        return count;
    }

    function installCloneNotice() {
        var R = window.SRIOV;
        var Clone;
        var originalInit;

        if (!window.Ext || !R || !R.api) {
            return;
        }
        Clone = Ext.ClassManager.get('PVE.window.Clone');
        if (!Clone || Clone.prototype.pveToolkitSriovCloneNoticeInstalled) {
            return;
        }
        originalInit = Clone.prototype.initComponent;
        if (typeof originalInit !== 'function') {
            return;
        }

        Ext.override(Clone, {
            initComponent: function () {
                var me = this;
                var notice;
                originalInit.apply(me, arguments);

                notice = Ext.create('Ext.Component', {
                    hidden: true,
                    dock: 'top',
                    margin: '8 10 0 10',
                    cls: 'sriov-alert sriov-alert-warning',
                    html: ''
                });
                if (typeof me.addDocked === 'function') {
                    me.addDocked(notice);
                }

                me.on('afterrender', function () {
                    var node = me.nodename;
                    var vmid = me.vmid;
                    if (!node || vmid === undefined || vmid === null || me.destroyed) {
                        return;
                    }
                    R.api.get(node, '/vms/' + encodeURIComponent(vmid) + '/sriov')
                        .then(function (result) {
                            var data = (result && result.data) || {};
                            var count = vfCount(data);
                            if (!count || me.destroyed || notice.destroyed) {
                                return;
                            }
                            notice.update(
                                '<i class="fa fa-exclamation-triangle"></i> '
                                + '<b>SR-IOV:</b> this VM has ' + count
                                + ' VF assignment(s). Proxmox will clone the hostpci configuration. '
                                + 'The source and clone can therefore reference the same physical VF. '
                                + 'Reassign or remove VFs on the clone before starting both VMs concurrently.'
                            );
                            notice.show();
                        })
                        .catch(function () {
                            /* SR-IOV may not be installed on the selected node. */
                        });
                }, null, { single: true });
            }
        });
        Clone.prototype.pveToolkitSriovCloneNoticeInstalled = true;
    }

    Ext.onReady(installCloneNotice);
}());

Ext.onReady(function(){
    if(window.PVEToolkit){
        window.PVEToolkit.installMenu();
    }
});
