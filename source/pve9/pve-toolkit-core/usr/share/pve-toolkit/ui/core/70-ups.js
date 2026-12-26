/* PVE Toolkit Core: load the page of the optional UPS package. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    // The optional UPS tab is offered only for a ready node-local package.
    S.upsReady = function (ups) {
        return !!(ups && ups.installed === true && ups.ready === true &&
            ups.package === 'pve-toolkit-ups' && ups.version &&
            typeof ups.ui_integrity === 'string' && /^sha256-[A-Za-z0-9+/]{43}=$/.test(ups.ui_integrity));
    };

    // Load the UPS script named by the node's own digest. A script from an
    // earlier load or another build is refused, never used instead.
    S.loadUPS = function (ups, ok, fail) {
        var integrity = ups.ui_integrity;
        var url = '/pve2/js/pve-toolkit-ups.js?ver=' + encodeURIComponent(ups.version) +
            '&integrity=' + encodeURIComponent(integrity);
        S.loadScriptOnce('pve-toolkit-ups-ui', url, function () {
            var ui = window.PVEToolkitUPS;
            if (!ui || ui.integrity !== integrity || typeof ui.create !== 'function') { fail(); return; }
            ok(ui);
        }, fail, integrity);
    };

    // The node that serves the web interface, or '' where it is unknown.
    S.webNode = function () {
        return typeof Proxmox !== 'undefined' && Proxmox.NodeName ? String(Proxmox.NodeName) : '';
    };
    // Why the page script was refused. The browser reports a script of
    // another build and a broken connection the same way, so the text
    // names both causes. The script comes from the web node, so two
    // different nodes are both named.
    S.upsMismatchText = function (node) {
        var web = S.webNode();
        if (!node || !web || node === web) {
            return pvetkGettext('Cannot load the matching UPS interface. Check the web node and selected node packages, then reload this page.');
        }
        return pvetkGettext('The UPS page of node {0} could not be verified against the one that web node {1} serves. Check the connection and reload this page. If this stays, install the same pve-toolkit-ups version on both nodes.')
            .replace('{0}', node).replace('{1}', web);
    };

    // The node tab, or with "clusterScope" the page of the Datacenter; then
    // "nodename" is the node that serves the web interface. The package is
    // checked again each time the page is opened, because the menu entry may
    // be older than the last package change.
    Ext.define('PVEToolkit.UPSCard', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitUPSCard', border: false, layout: 'fit',
        initComponent: function () {
            var me = this;
            me.items = [{xtype: 'component', padding: 20, html: S.statusHtml('loading', 'Loading')}];
            me.listeners = {afterrender: function () { me.loadView(); }};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        showError: function (message) {
            var me = this; if (!S.alive(me)) { return; }
            me.removeAll(true);
            me.add({xtype: 'component', padding: 20, html: S.statusHtml('error', message)});
        },
        loadView: function () {
            var me = this;
            S.loadInventory(me.nodename, function (map) {
                if (!S.alive(me)) { return; }
                if (!S.upsReady(map.ups)) {
                    me.showError(pvetkGettext('The UPS package is not ready on node {0}. Install pve-toolkit-ups there.').replace('{0}', me.nodename));
                    return;
                }
                S.loadUPS(map.ups, function (ui) {
                    if (!S.alive(me)) { return; }
                    me.removeAll(true);
                    S.addModuleView(me, function () {
                        return me.clusterScope ? ui.createCluster(S, pvetkGettext) : ui.create(me.nodename, S, pvetkGettext);
                    },
                        pvetkGettext('Power Management'));
                }, function () {
                    me.showError(S.upsMismatchText(me.nodename));
                });
            }, function () { me.showError('Suite API unavailable'); });
        }
    });

    // Add the UPS entry to a menu that is already shown. insertNodes
    // is the PVE function for entries that are known only later. Without
    // the package, or without an answer, the menu stays as it is.
    S.upsMenuItem = function (node, clusterScope) {
        return {xtype: 'pveToolkitUPSCard', title: pvetkGettext('Power Management'), iconCls: 'fa fa-plug',
            itemId: 'pve-toolkit-ups', groups: ['pve-toolkit-root'], nodename: node, clusterScope: clusterScope};
    };
    // "known" means that the menu has the entry already. The question is
    // still asked, so that the entry is gone next time if the package is.
    S.addUPSMenu = function (panel, node, known, clusterScope) {
        function add() {
            if (!known && S.alive(panel) && typeof panel.insertNodes === 'function') {
                panel.insertNodes([S.upsMenuItem(node, clusterScope)]);
            }
        }
        S.loadInventory(node, function (map) {
            var web = S.webNode();
            if (S.upsReady(map.ups)) { add(); return; }
            if (clusterScope || !web || web === node) { return; }
            // The web node has the package, so the cluster uses it. The
            // entry stays, and its page says that this node lacks it.
            S.loadInventory(web, function (other) { if (S.upsReady(other.ups)) { add(); } });
        });
    };
}());
