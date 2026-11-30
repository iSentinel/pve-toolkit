/* Log observations are centralized in native PVE Diagnostics. */
(function () {
    'use strict';
    var P = window.PVEToolkitTimeSync;
    P.views.logs = {
        itemId: 'pvetk-timesync-logs', text: gettext('Log observations'),
        iconCls: 'fa fa-file-text-o', factory: function () {
            return {xtype: 'panel', border: false, bodyPadding: 12,
                html: Ext.String.htmlEncode(gettext('Use Diagnostics for service journals and native PVE Tasks for operation logs.'))};
        }
    };
})();

