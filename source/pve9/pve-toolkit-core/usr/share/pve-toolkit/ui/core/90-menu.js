/* PVE Toolkit Core: add the Toolkit pages to the menus of PVE. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    S.installMenu = function () {
        if(!window.PVE || !PVE.panel || !PVE.panel.Config){return;}
        var proto=PVE.panel.Config.prototype;if(proto.pveToolkitMenuPatched){return;}var original=proto.initComponent;
        proto.initComponent=function(){
            var me=this,caps=Ext.state.Manager.get('GuiCap')||{},nodeCaps=caps.nodes||{},upsNode=null,upsKnown=false,upsCluster=false;
            const guest = me.pveSelNode?.data;
            if (me.hstateid === 'kvmtab' && caps.vms?.['VM.Audit'] && guest?.type === 'qemu' &&
                S.vmManager.validGuest(guest.node, guest.vmid) && Ext.isArray(me.items) &&
                !me.items.some(item => item.itemId === 'pve-toolkit-vm-manager')) {
                me.items.push({xtype: 'pveToolkitVMManager', itemId: 'pve-toolkit-vm-manager',
                    title: pvetkGettext('VM Manager'), iconCls: 'fa fa-sliders', nodename: guest.node, vmid: guest.vmid});
            }
            if (caps.dc && caps.dc['Sys.Audit'] && me.hstateid === 'dctab' && Ext.isArray(me.items)) {
                var hasDcSuite = Ext.Array.some(me.items, function (item) { return item.itemId === 'pve-toolkit-root'; });
                if (!hasDcSuite) {
                    me.items.push({xtype: 'pveToolkitOverview', title: pvetkGettext('PVE Toolkit'), iconCls: 'fa fa-wrench', itemId: 'pve-toolkit-root', expandedOnInit: true, clusterScope: true});
                    me.items.push({xtype: 'pveToolkitLazyAssetCard', title: pvetkGettext('Performance'), iconCls: 'fa fa-line-chart', itemId: 'pve-toolkit-performance', groups: ['pve-toolkit-root'], assetTitle: 'Performance', asset: '/pve2/js/pve-toolkit-pve-performance.js', scriptId: 'pve-toolkit-performance-ui', targetClass: 'PVEToolkit.Performance', targetXtype: 'pveToolkitPerformance'});
                    // PVE looks up a request on the node that serves this page, so that node needs the package.
                    upsNode = Proxmox.NodeName; upsCluster = true;
                }
            }
            if(nodeCaps['Sys.Audit']&&me.hstateid==='nodetab'&&me.pveSelNode&&me.pveSelNode.data&&me.pveSelNode.data.node&&Ext.isArray(me.items)){
                var node=me.pveSelNode.data.node,exists=false;Ext.Array.each(me.items,function(i){if(i.itemId==='pve-toolkit-root'){exists=true;}});
                if(!exists){
                    me.items.push({xtype:'pveToolkitOverview',title: pvetkGettext('PVE Toolkit'),iconCls:'fa fa-wrench',itemId:'pve-toolkit-root',expandedOnInit:true,nodename:node});
                    me.items.push({xtype:'pveToolkitMaintenanceCheck',title: pvetkGettext('Maintenance check'),iconCls:'fa fa-check-square-o',itemId:'pve-toolkit-maintenance',groups:['pve-toolkit-root'],nodename:node});
                    me.items.push({xtype:'pveToolkitDiskHealth',title: pvetkGettext('Disk health'),iconCls:'fa fa-heartbeat',itemId:'pve-toolkit-disk-health',groups:['pve-toolkit-root'],nodename:node});
                    me.items.push({xtype:'pveToolkitVMPlanner',title: pvetkGettext('VM creation planner'),iconCls:'fa fa-plus-circle',itemId:'pve-toolkit-vm-planner',groups:['pve-toolkit-root'],nodename:node});
                    me.items.push({xtype:'pveToolkitLazyAssetCard',title: pvetkGettext('Performance'),iconCls:'fa fa-line-chart',itemId:'pve-toolkit-performance',groups:['pve-toolkit-root'],nodename:node,assetTitle:'Performance',asset:'/pve2/js/pve-toolkit-pve-performance.js',scriptId:'pve-toolkit-performance-ui',targetClass:'PVEToolkit.Performance',targetXtype:'pveToolkitPerformance'});
                    Ext.Array.each(S.order,function(id){var meta=S.modules[id];me.items.push({xtype:'pveToolkitModuleCard',title:meta.title,iconCls:meta.iconCls||'fa fa-puzzle-piece',itemId:'pve-toolkit-'+id,groups:['pve-toolkit-root'],nodename:node,moduleId:id});});
                    me.items.push({xtype:'pveToolkitLazyAssetCard',title: pvetkGettext('Diagnostics'),iconCls:'fa fa-life-ring',itemId:'pve-toolkit-support',groups:['pve-toolkit-root'],nodename:node,assetTitle:'Diagnostics',asset:'/pve2/js/pve-toolkit-pve-diagnostics.js',scriptId:'pve-toolkit-diagnostics-ui',targetClass:'PVEToolkit.Support',targetXtype:'pveToolkitSupport'});
                    upsNode = node;
                }
            }
            if (upsNode) {
                // A node seen before keeps its entry in the first menu, so PVE can reopen the tab.
                upsKnown = S.upsReady((S.moduleInventory[upsNode] || {}).ups);
                if (upsKnown) { me.items.push(S.upsMenuItem(upsNode, upsCluster)); }
            }
            var result = original.apply(me,arguments);
            if (upsNode) { S.addUPSMenu(me, upsNode, upsKnown, upsCluster); }
            return result;
        };
        proto.pveToolkitMenuPatched=true;
    };
}());
