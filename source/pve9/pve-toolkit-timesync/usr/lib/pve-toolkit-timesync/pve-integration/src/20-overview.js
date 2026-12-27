/* Host synchronization and backend capability summary. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var P = window.PVEToolkitTimeSync;

    function versionWarning(data) {
        var pkg = String(data.package_version || data.version || '').split('-')[0];
        var api = String(data.api_version || '');
        var engine = String(data.engine_version || '');
        if (pkg && api && engine && (pkg !== api || pkg !== engine)) {
            return P.statusBox('error', PVEToolkitI18n.format('Version mismatch: package {0}, API {1}, engine {2}.',
                [data.package_version, api, engine]));
        }
        return '';
    }

    function validPhcs(data) {
        var rows = data.hardware_phcs;
        return Array.isArray(rows) && rows.length <= 4096 &&
            Number.isSafeInteger(data.hardware_phc_count) && data.hardware_phc_count === rows.length &&
            rows.every(item => item && typeof item.device === 'string' && /^\/dev\/ptp[0-9]+$/.test(item.device) &&
                Array.isArray(item.netdevs) && item.netdevs.length <= 256 && item.netdevs.every(v => typeof v === 'string')) &&
            new Set(rows.map(item => item.device)).size === rows.length;
    }

    function phcRows(data) {
        if (!validPhcs(data)) { return '<p>' + P.escape(pvetkGettext('PHC inventory unavailable or inconsistent')) + '</p>'; }
        var items = data.hardware_phcs;
        if (!items.length) { return '<p>' + P.escape(pvetkGettext('No host PHC devices reported')) + '</p>'; }
        return '<table class="proxmox-rrd-grid"><tr>' + ['Device', 'Clock', 'PCI', 'Network'].map(function (name) {
                return '<th>' + P.escape(pvetkGettext(name)) + '</th>';
            }).join('') + '</tr>' + items.map(function (item) {
                return '<tr><td>' + P.escape(item.device) + '</td><td>'
                    + P.escape(item.clock_name || '') + '</td><td>'
                    + P.escape(item.pci || '') + '</td><td>'
                    + P.escape(item.netdevs.join(', ')) + '</td></tr>';
            }).join('') + '</table>';
    }

    function render(data) {
        var unknown = pvetkGettext('Unknown');
        var text = value => typeof value === 'string' && value.length ? value : unknown;
        var yesNo = value => value === true ? pvetkGettext('Yes') : value === false ? pvetkGettext('No') : unknown;
        var metrics = [
            ['Chrony active', yesNo(data.chrony_active)],
            ['Host synchronized', yesNo(data.ntp_synchronized)],
            ['Reference source', text(data.reference_id)],
            ['Last offset', P.offsetText(text(data.last_offset))],
            ['QEMU VMClock device', yesNo(data.vmclock_supported)],
            ['Host PHC devices', validPhcs(data) ? data.hardware_phc_count : unknown]
        ];
        return '<div class="pvetk-timesync-page"><div class="pvt-workspace-header"><div><strong>' + P.escape(pvetkGettext('Time Sync')) + '</strong><span>'
            + P.escape(pvetkGettext('Node')) + ': ' + P.escape(data.node) + '</span></div>'
            + '<span class="pvt-workspace-version">' + P.escape(text(data.package_version || data.version)) + '</span></div>'
            + versionWarning(data) + P.missingHtml(data) + '<div class="pvt-workspace-metrics" style="margin-top:10px">'
            + metrics.map(row => '<div class="pvt-workspace-metric"><span>' + P.escape(pvetkGettext(row[0]))
                + '</span><strong>' + P.escape(row[1]) + '</strong></div>').join('') + '</div>'
            + '<p class="pvt-workspace-freshness">' + P.escape(pvetkGettext('Observed status. Refresh before making changes.')) + '</p>'
            + '<p>API ' + P.escape(text(data.api_version)) + ' · ' + P.escape(pvetkGettext('engine')) + ' ' + P.escape(text(data.engine_version)) + '</p>'
            + '<h3>' + P.escape(pvetkGettext('Host PHC inventory')) + '</h3>' + phcRows(data)
            + P.statusBox('info', pvetkGettext('Selecting a passed-through PHC assumes it is disciplined by an appropriate PTP setup. Hardware PHC is an explicit choice; automatic selection prefers attached VMClock, then KVM PTP, then NTP.'))
            + '<p class="pvetk-timesync-status-muted pvetk-timesync-note-gap">' + P.escape(pvetkGettext('Updated')) + ': '
            + P.escape(Ext.Date.format(new Date(), 'H:i:s')) + '</p></div>';
    }

    function factory(node) {
        var generation = 0;
        var suite = window.PVEToolkit, html = '';
        var panel = Ext.create('Ext.panel.Panel', {
            border: false,
            bodyPadding: 0,
            autoScroll: true,
            tbar: [{text: pvetkGettext('Refresh'), iconCls: 'fa fa-refresh', handler: reload}],
            html: '<div class="pvetk-timesync-page">'
                + P.statusBox('loading', pvetkGettext('Loading Time Sync status...')) + '</div>'
        });
        // Values that nobody refreshed for minutes must not look current.
        var shown = suite.staleTimer(panel, function () {
            panel.update('<div class="pvetk-timesync-page">' + P.statusBox('warning', suite.staleText()) + '</div>' + html);
        });
        function reload() {
            if (panel.destroyed || panel.pvetkTimesyncNodeUnavailable) { return; }
            var request = ++generation;
            shown(false);
            panel.update(P.statusBox('loading', pvetkGettext('Refreshing Time Sync status...')));
            panel.setLoading(pvetkGettext('Refreshing Time Sync status...'));
            P.api.get(node, '/status').then(function (result) {
                if (panel.destroyed || request !== generation) { return; }
                var data = result && result.data;
                if (!data || typeof data !== 'object' || Array.isArray(data) || data.node !== node) { throw Error(pvetkGettext('Invalid server response')); }
                html = render(data);
                panel.update(html);
                shown(true);
            }).catch(function (error) {
                if (panel.destroyed || request !== generation) { return; }
                if (P.isNodeUnavailable(error)) {
                    P.markNodeUnavailable(panel, node, error);
                    return;
                }
                if (!panel.destroyed) {
                    var failure = suite.failure(error, P.errorText(error));
                    panel.update('<div class="pvetk-timesync-page">'
                        + P.statusBox(failure.kind, failure.text) + '</div>');
                }
            }).finally(function () { if (!panel.destroyed && request === generation) { panel.setLoading(false); } });
        }
        panel.on('afterrender', reload);
        return panel;
    }

    P.views.overview = {
        itemId: 'pvetk-timesync-overview',
        text: pvetkGettext('Clock observations'),
        iconCls: 'fa fa-dashboard',
        factory: factory
    };
})();
