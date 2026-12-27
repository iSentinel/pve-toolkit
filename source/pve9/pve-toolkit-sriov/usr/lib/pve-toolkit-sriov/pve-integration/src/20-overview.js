/* Node-level SR-IOV summary. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var S = window.SRIOV;

    // Short codes of the job queue, in words.
    var ADMISSION_REASONS = {
        'worker-state-busy': 'The change service is busy.',
        'job-state-unavailable': 'The list of change jobs cannot be read.',
        'restore-transaction-completion-unconfirmed': 'An earlier restore is not confirmed as finished.',
        'publication-unconfirmed': 'The last job record is not confirmed as saved.',
        'publication-intent-retained-or-unavailable': 'An earlier change did not finish. Run pve-toolkit-sriovctl recovery in the node shell.',
        'unresolved-jobs': 'Some change jobs have no confirmed result.',
        'job-capacity-reached': 'The job list is full.'
    };

    /* Return the reasons as a list, or an empty string without reasons. */
    function reasonList(reasons) {
        if (!Array.isArray(reasons) || !reasons.length) { return ''; }
        return '<ul style="margin-bottom:0">' + reasons.map(function (reason) {
            return '<li>' + Ext.String.htmlEncode(PVEToolkitI18n.diagnostic(String(reason))) + '</li>';
        }).join('') + '</ul>';
    }

    function rebootHtml(data) {
        if (data.reboot_required !== true && data.manual_recovery_required !== true) {
            return '';
        }
        return '<div class="sriov-alert ' + (data.manual_recovery_required === true ? 'sriov-alert-error' : 'sriov-alert-warning') + '">'
            + '<b>' + (data.manual_recovery_required === true ? pvetkGettext('Manual recovery required — do not reboot') : pvetkGettext('Host reboot required')) + '</b>'
            + reasonList(data.reboot_reasons)
            + '</div>';
    }


    function attentionHtml(data) {
        if (data.attention_required !== true) { return ''; }
        return '<div class="sriov-alert sriov-alert-error">'
            + '<b><span class="fa fa-times-circle"></span> '
            + pvetkGettext('SR-IOV runtime needs attention') + '</b>'
            + reasonList(data.attention_reasons)
            + '</div>';
    }

    // How the service ended that restores the virtual functions at the start of
    // the node, in the same words as the overview of the Toolkit.
    var RESTORE_STATES = {completed: 'OK', failed: 'Needs attention', unconfirmed: 'Has not run yet'};

    function restoreText(service) {
        return pvetkGettext(RESTORE_STATES[service.observation] || 'Unknown');
    }

    // Not a problem: the service only runs when the node starts.
    function notRunHtml(service) {
        if (service.observation !== 'unconfirmed') { return ''; }
        return '<div class="sriov-alert sriov-alert-info"><b>'
            + pvetkGettext('The restore service has not finished a run since the node started') + '</b><div>'
            + pvetkGettext('This is usual when the package was installed after the start. The service does its work at the next start of the node. This alone needs no restart.')
            + '</div></div>';
    }

    function admissionHtml(data) {
        var status = data.job_admission;
        if (status && status.schema === 1 && status.state === 'clear' && status.changes_allowed === true) { return ''; }
        var reasons = status && Array.isArray(status.reasons) ? status.reasons : [];
        return '<div class="sriov-alert sriov-alert-warning"><b>'
            + pvetkGettext('Change admission held or unconfirmed') + '</b>'
            + reasonList(reasons.map(reason => pvetkGettext(ADMISSION_REASONS[reason] || String(reason))))
            + '</div>';
    }

    function renderStatus(data) {
        var encode = value => Ext.String.htmlEncode(String(value));
        var unknown = pvetkGettext('Unknown');
        var count = value => Number.isSafeInteger(value) && value >= 0 ? value : unknown;
        var text = value => typeof value === 'string' && value.length > 0 ? value : unknown;
        var yesNo = value => value === true ? pvetkGettext('Yes') : value === false ? pvetkGettext('No') : unknown;
        var restore = data.restore || {}, service = restore.service || {};
        var metrics = [
            ['Adapters', count(data.adapter_count)],
            ['Configured', count(data.configured_count)],
            ['PTP-capable PFs', count(data.ptp_capable_count)],
            ['Runtime drift', Array.isArray(restore.runtime_drift) ? restore.runtime_drift.length : unknown],
            ['Preflight ready', yesNo(data.ready)],
            ['Boot restore', restoreText(service)],
            ['Reboot required', yesNo(data.reboot_required)],
            ['Manual recovery required', yesNo(data.manual_recovery_required)],
        ];
        return '<div class="pvt-workspace-header"><div><strong>SR-IOV</strong><span>'
            + encode(pvetkGettext('Node')) + ': ' + encode(text(data.node)) + '</span></div>'
            + '<span class="pvt-workspace-version">' + encode(text(data.version)) + '</span></div>'
            + admissionHtml(data) + rebootHtml(data) + attentionHtml(data) + notRunHtml(service)
            + '<div class="pvt-workspace-metrics" style="margin-top:10px">'
            + metrics.map(row => '<div class="pvt-workspace-metric"><span>'
                + encode(pvetkGettext(row[0])) + '</span><strong>' + encode(row[1]) + '</strong></div>').join('')
            + '</div><p class="pvt-workspace-freshness">'
            + encode(pvetkGettext('Observed status. Refresh before making changes.')) + '</p>';
    }

    function recoveryAvailable(data) {
        var recovery = data && data.manual_recovery;
        return !!(data && data.manual_recovery_required === true && recovery &&
            recovery.required === true && Array.isArray(recovery.reasons) &&
            recovery.reasons.every(reason => reason && typeof reason === 'object' &&
                typeof reason.reason === 'string'));
    }

    function recoveryGuide(node, data, reload, isCurrent) {
        if (!isCurrent()) { return; }
        var reasons = data.manual_recovery.reasons || [];
        var win = Ext.create('Ext.window.Window', {
            title: pvetkGettext('SR-IOV recovery'), modal: true, width: 700,
            layout: 'fit', items: [{xtype: 'component', padding: 12,
                html: '<p>'+pvetkGettext('Do not reboot before verifying boot files, bootloader and initramfs.')+
                    '</p>'+reasonList(reasons.map(item => item.reason))+'<p>'+pvetkGettext('Recovery acknowledgement is unavailable; markers retained.')+'</p>'}],
            buttons: [{text: pvetkGettext('Close'), handler: function () { win.close(); }}]
        });
        win.show();
    }

    function factory(node) {
        var panel = Ext.create('Ext.panel.Panel', {
            border: false,
            bodyPadding: 12,
            scrollable: 'y',
            html: pvetkGettext('Loading SR-IOV status...'),
            tbar:[{text:pvetkGettext('Reload'),handler:function () {reload();}},
                {text:pvetkGettext('Recovery guide'),itemId:'recoveryGuide',disabled:true,handler:function () {var data = panel.recoveryData; if (recoveryAvailable(data)) {recoveryGuide(node,data,reload,() => !panel.destroyed && !panel.destroying && panel.recoveryData === data);}}}]
        });
        var generation = 0, note = S.readNote(panel);
        var reload = function () {
            if (panel.destroyed || panel.destroying) { return; }
            var request = ++generation;
            var current = () => !panel.destroyed && !panel.destroying && request === generation;
            panel.recoveryData = null;
            panel.down('#recoveryGuide').setDisabled(true);
            panel.setLoading(true); note.loading();
            S.api.get(node, '/status').then(function (result) {
                if (!current()) { return; }
                var data = result && result.data;
                if (!data || typeof data !== 'object' || Array.isArray(data) || data.node !== node) {
                    throw new Error(pvetkGettext('Invalid server response'));
                }
                panel.recoveryData = data;
                panel.down('#recoveryGuide').setDisabled(!recoveryAvailable(data));
                panel.update(renderStatus(data)); note.loaded();
            }).catch(function (error) {
                if (!current()) { return; }
                panel.recoveryData = null;
                panel.down('#recoveryGuide').setDisabled(true);
                panel.update(''); note.failed(error);
            }).finally(function () {
                if (current()) { panel.setLoading(false); }
            });
        };
        panel.on('afterrender', reload);
        return panel;
    }

    S.views.overview = {
        itemId: 'sriov-overview',
        text: pvetkGettext('Overview'),
        iconCls: 'fa fa-dashboard',
        factory: factory
    };
})();
