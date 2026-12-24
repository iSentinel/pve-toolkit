/* Group related SR-IOV views into compact native Proxmox tab pages. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var S = window.SRIOV;

    function childTab(node, key, title) {
        var view = S.views[key];
        function load(tab) {
            if (tab.destroyed || tab.destroying || tab.sriovViewLoaded) { return; }
            tab.sriovViewLoaded = true;
            var content;
            try {
                content = view && view.factory
                    ? view.factory(node)
                    : S.errorPanel(pvetkGettext('SR-IOV view is unavailable.') + ' ' + key);
            } catch (e) {
                content = S.errorPanel(S.errorText(e));
            }
            if (!tab.destroyed && !tab.destroying) { tab.add(content); }
        }
        return {
            xtype: 'panel',
            title: title || (view && view.text) || key,
            iconCls: view && view.iconCls,
            border: false,
            layout: 'fit',
            listeners: {activate: load, afterrender: load},
        };
    }

    function groupedFactory(tabs) {
        return function (node) {
            return Ext.create('Ext.tab.Panel', {
                border: false,
                plain: true,
                deferredRender: true,
                activeTab: 0,
                items: tabs.map(function (tab) {
                    return childTab(node, tab.key, tab.title);
                })
            });
        };
    }

    S.views.summary = {
        itemId: 'sriov-summary',
        text: pvetkGettext('SR-IOV observations'),
        iconCls: 'fa fa-dashboard',
        factory: groupedFactory([
            { key: 'overview', title: pvetkGettext('Node') },
            { key: 'cluster', title: pvetkGettext('Cluster') }
        ])
    };

    S.views.hardware = {
        itemId: 'sriov-hardware',
        text: pvetkGettext('Hardware & assignments'),
        iconCls: 'fa fa-sitemap',
        factory: groupedFactory([
            { key: 'adapters', title: pvetkGettext('Adapters') },
            { key: 'cards', title: pvetkGettext('Card inventory') },
            { key: 'vfusage', title: pvetkGettext('VF assignment observations') }
        ])
    };

    S.views.healthfirmware = {
        itemId: 'sriov-health-firmware',
        text: pvetkGettext('Readiness & firmware'),
        iconCls: 'fa fa-heartbeat',
        factory: groupedFactory([
            { key: 'health', title: pvetkGettext('Health Check') },
            { key: 'preflight', title: pvetkGettext('Preflight / Firmware') }
        ])
    };

    S.views.operations = {
        itemId: 'sriov-operations',
        text: pvetkGettext('Change management'),
        iconCls: 'fa fa-tasks',
        factory: groupedFactory([
            { key: 'jobs', title: pvetkGettext('Change jobs') },
            { key: 'backups', title: pvetkGettext('Backups / Rollback') }
        ])
    };

})();
