(function(){'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
var R=window.SRIOV;if(!R){return;}try{R.installVmMenu('vmsriov');}catch(e){R.warn('VM SR-IOV integration disabled: '+R.errorText(e));}
function tab(node,key){var v=R.views[key];var c=v.factory(node);c.title=v.text;c.iconCls=v.iconCls;c.itemId='suite-'+v.itemId;return c;}
if(window.PVEToolkit){window.PVEToolkit.registerModule({id:'sriov',title: pvetkGettext('SR-IOV'),iconCls:'fa fa-sitemap',order:30,description:'NIC SR-IOV, VFs, firmware, health and VM assignments.',makeConfig:function(node){return {xtype:'tabpanel',border:false,activeTab:0,items:[tab(node,'summary'),tab(node,'hardware'),tab(node,'healthfirmware'),tab(node,'operations')]};}});}}());


