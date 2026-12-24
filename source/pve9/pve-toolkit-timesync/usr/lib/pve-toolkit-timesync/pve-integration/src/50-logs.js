/* Log observations are centralized in native PVE Diagnostics. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var P = window.PVEToolkitTimeSync;
    P.views.logs = {
        itemId: 'pvetk-timesync-logs', text: pvetkGettext('Log observations'),
        iconCls: 'fa fa-file-text-o', factory: function () {
            return {xtype: 'panel', border: false, bodyPadding: 12,
                html: Ext.String.htmlEncode(pvetkGettext('Use Diagnostics for service journals and native PVE Tasks for operation logs.'))};
        }
    };
})();

