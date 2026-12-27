/* Adapter inventory and inspect -> plan -> apply workflow. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var S = window.SRIOV;

    function makeStore() {
        return Ext.create('Ext.data.Store', {
            fields: [
                'pci', 'card_id', 'firmware_pci', 'iface', 'description', 'driver',
                'current_vfs', 'max_vfs', 'firmware_query_ok',
                'firmware_query_error', 'firmware_sriov_supported',
                'firmware_sriov_enabled', 'firmware_num_vfs', 'persisted',
                'ptp_capable', 'phc_device', 'phc_clock_name', 'ptp_hw_tx', 'ptp_hw_rx'
            ]
        });
    }

    // The service sends NUM_OF_VFS as text, for example "8".
    function firmwareVfs(value) {
        return /^[0-9]{1,5}$/.test(String(value)) ? Number(value) : null;
    }

    function planText(plan) {
        var actions = (plan.actions || []).map(function (item) {
            return '&bull; ' + Ext.String.htmlEncode(PVEToolkitI18n.diagnostic(item.description));
        }).join('<br>');
        if (!actions) { actions = Ext.String.htmlEncode(pvetkGettext('No changes required.')); }
        actions += '<br><br><b>' + Ext.String.htmlEncode(pvetkGettext('Firmware device')) + ':</b> ' + Ext.String.htmlEncode(plan.firmware_pci || plan.pci)
            + '<br><b>' + Ext.String.htmlEncode(pvetkGettext('Requested firmware')) + ':</b> SR-IOV '
            + (plan.desired_firmware_enabled ? pvetkGettext('Enabled') : pvetkGettext('Disabled'))
            + ', NUM_OF_VFS=' + plan.desired_firmware_num_vfs;
        if (plan.reboot_required) {
            actions += '<br><b>' + Ext.String.htmlEncode(pvetkGettext('Reboot or power cycle required.')) + '</b>';
        }
        return actions;
    }

    function firmwareCount(record, runtimeCount) {
        var value = parseInt(record.get('firmware_num_vfs'), 10);
        if (!isNaN(value)) { return value; }
        return runtimeCount || record.get('max_vfs') || 1;
    }

    function adapterForm(record) {
        var persisted = record.get('persisted') || {};
        var runtime = persisted.vf_count !== undefined
            ? persisted.vf_count : (record.get('current_vfs') || 0);
        return Ext.create('Ext.form.Panel', {
            bodyPadding: 12,
            defaults: { anchor: '100%', labelWidth: 180 },
            items: [
                { xtype: 'displayfield', fieldLabel: 'PCI', value: Ext.String.htmlEncode(String(record.get('pci') || '')) },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('Interface'), value: Ext.String.htmlEncode(String(record.get('iface') || '')) || '' },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('Physical card'), value: Ext.String.htmlEncode(String(record.get('card_id') || '')) || '' },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('Firmware management PCI'),
                    value: Ext.String.htmlEncode(String(record.get('firmware_pci') || record.get('pci') || '')) },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('Current firmware SR-IOV'),
                    value: !record.get('firmware_query_ok') ? pvetkGettext('Unknown') : pvetkGettext(record.get('firmware_sriov_enabled') ? 'Enabled' : 'Disabled') },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('Current FW NUM_OF_VFS'),
                    value: firmwareVfs(record.get('firmware_num_vfs')) === null ? pvetkGettext('Unknown') : firmwareVfs(record.get('firmware_num_vfs')) },
                { xtype: 'checkbox', name: 'firmware_enabled',
                    fieldLabel: pvetkGettext('Firmware SR-IOV (next boot)'),
                    disabled: !record.get('firmware_sriov_supported'),
                    checked: Boolean(record.get('firmware_sriov_enabled')) },
                { xtype: 'numberfield', name: 'firmware_num_vfs',
                    fieldLabel: pvetkGettext('Firmware NUM_OF_VFS (next boot)'),
                    disabled: !record.get('firmware_sriov_supported'),
                    minValue: 0, maxValue: 255,
                    value: firmwareCount(record, runtime), allowBlank: false },
                { xtype: 'numberfield', name: 'vf_count',
                    fieldLabel: pvetkGettext('Active/runtime VFs'),
                    minValue: 0, maxValue: 255,
                    value: runtime, allowBlank: false },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('Current runtime capacity'),
                    value: !Number.isInteger(record.get('max_vfs'))
                        ? pvetkGettext('Unknown') : record.get('max_vfs') },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('PTP Hardware Clock'),
                    value: record.get('phc_device') || pvetkGettext('Not detected') },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('PHC name'),
                    value: Ext.String.htmlEncode(String(record.get('phc_clock_name') || '')) || pvetkGettext('Not detected') },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('HW timestamping'),
                    value: (record.get('ptp_hw_tx') ? 'TX ' : '') + (record.get('ptp_hw_rx') ? 'RX' : '') || pvetkGettext('Not detected') },
                { xtype: 'displayfield', fieldLabel: pvetkGettext('Firmware command'),
                    htmlEncode: true, value: 'mstconfig -y -d ' + (record.get('firmware_pci') || record.get('pci'))
                        + ' set SRIOV_EN=<0|1> NUM_OF_VFS=<count>' },
                { xtype: 'textfield', name: 'mac_prefix', fieldLabel: pvetkGettext('MAC prefix'),
                    emptyText: pvetkGettext('auto / keep existing'), value: persisted.mac_prefix || '' },
                { xtype: 'checkbox', name: 'reset_vfs', fieldLabel: pvetkGettext('Reset VFs first'),
                    checked: persisted.reset_vfs !== false }
            ]
        });
    }

    function pciValue(value) { return typeof value === 'string' && /^(?:0000:)?[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$/.test(value); }
    function samePci(a, b) { return String(a).replace(/^0000:/, '') === String(b).replace(/^0000:/, ''); }
    function count(value) { return Number.isSafeInteger(value) && value >= 0 && value <= 65535; }
    function integer(value) { return Number.isInteger(value) && value >= 0 && value <= 255; }
    function validReadiness(data, node, pci) {
        var row = data && data.adapter;
        return !!(data && data.schema === 1 && data.node === node && data.read_only === true
            && data.execution_rechecks_permissions === true && data.actions && typeof data.actions.apply === 'boolean'
            && row && pciValue(row.pci) && samePci(row.pci, pci) && pciValue(row.firmware_pci || row.pci)
            && typeof row.firmware_query_ok === 'boolean' && typeof row.firmware_sriov_supported === 'boolean'
            && typeof row.firmware_sriov_enabled === 'boolean'
            && (row.current_vfs === null || count(row.current_vfs)) && (row.max_vfs === null || count(row.max_vfs)));
    }
    function validPlan(result, node, pci, body) {
        var plan = result && result.data;
        return !!(result && result.schema === 1 && result.node === node && plan && pciValue(plan.pci)
            && samePci(plan.pci, pci) && pciValue(plan.firmware_pci) && plan.vf_count === body.vf_count
            && plan.reset_vfs === body.reset_vfs && plan.desired_firmware_enabled === body.firmware_enabled
            && plan.desired_firmware_num_vfs === body.firmware_num_vfs && typeof plan.mac_prefix === 'string'
            && typeof plan.reboot_required === 'boolean' && Array.isArray(plan.actions)
            && plan.actions.every(function (item) { return item && typeof item.kind === 'string'
                && typeof item.description === 'string' && typeof item.destructive === 'boolean'; })
            && /^[A-Za-z0-9_-]{32}$/.test(result.confirm_token || '') && Number.isInteger(result.confirm_expires)
            && result.confirm_expires > Date.now() / 1000);
    }
    function configure(node, record, reload) {
        var pci = record.get('pci');
        if (!pciValue(pci)) { S.msgAlert('SR-IOV', pvetkGettext('Invalid server response')); return null; }
        var state = {busy: false, loaded: false, allowed: false, sampled: 0, generation: 0};
        var form, cancelPoll, applyButton, refreshButton;
        var scope = Ext.create('Ext.Component', {padding: '8 12', ariaRole: 'status', html: '',
            listeners: {afterrender: function (cmp) { cmp.el.dom.setAttribute('aria-live', 'polite'); }}});
        var win = Ext.create('Ext.window.Window', {
            title: pvetkGettext('Configure firmware / VFs') + ' — ' + pci,
            modal: true, width: 660, maxHeight: Math.max(360, window.innerHeight - 60), layout: 'anchor', scrollable: true,
            items: [scope], buttons: [
                {text: pvetkGettext('Reload'), itemId: 'reload', handler: refresh},
                {text: pvetkGettext('Plan & Apply'), itemId: 'apply', disabled: true, handler: submit},
                {text: pvetkGettext('Cancel'), handler: function () {win.close();}}
            ]
        });
        applyButton = win.down('#apply'); refreshButton = win.down('#reload');
        function live(generation) { return !win.destroyed && generation === state.generation; }
        function fresh() { return state.loaded && performance.now() - state.sampled < S.reviewWindowMs; }
        function update() {
            if (win.destroyed) { return; }
            applyButton.setDisabled(state.busy || !fresh() || !state.allowed || !form || !form.getForm().isValid());
            refreshButton.setDisabled(state.busy);
            scope.update(Ext.String.htmlEncode(pvetkGettext('Node') + ': ' + node + ' · PF ' + pci + ' · '
                + (state.busy ? pvetkGettext('Checking state and permissions...') : !fresh()
                    ? pvetkGettext('Adapter observation is stale. Reload before changing configuration.')
                    : !state.allowed ? pvetkGettext('Read only: mutation prerequisites or node privileges are unavailable.')
                        : pvetkGettext('Adapter state checked. Execution rechecks node privileges.'))));
        }
        function busy(value) { state.busy = value; if (form) { form.setDisabled(value); } win.setLoading(value); update(); }
        function invalidate() { state.loaded = false; state.allowed = false; update(); }
        function failure(error, generation) {
            if (!live(generation)) { return; }
            invalidate(); busy(false);
            S.msgAlert('SR-IOV', S.errorText(error) + ' ' + pvetkGettext('Reload and review Jobs before retrying.'));
        }
        function refresh() {
            if (state.busy || win.destroyed) { return; }
            var generation = ++state.generation, started = performance.now(); invalidate(); busy(true);
            S.api.get(node, '/adapters/' + encodeURIComponent(pci) + '/readiness').then(function (result) {
                if (!live(generation)) { return; }
                if (!validReadiness(result.data, node, pci)) { throw new Error(pvetkGettext('Invalid server response')); }
                if (form) { win.remove(form, true); }
                form = adapterForm(Ext.create('Ext.data.Model', result.data.adapter)); win.add(form);
                form.adapterSnapshot = result.data.adapter;
                form.on('validitychange', update); state.loaded = true; state.sampled = started;
                state.allowed = result.data.actions.apply && result.data.adapter.firmware_query_ok;
            }).catch(function (error) { failure(error, generation); })
                .finally(function () { if (live(generation)) { busy(false); win.updateLayout(); win.center(); } });
        }
        function submit() {
            if (state.busy || !fresh() || !state.allowed || !form || !form.getForm().isValid()) { update(); return; }
            var values = form.getForm().getValues();
            var body = {vf_count: Number(values.vf_count), mac_prefix: values.mac_prefix || '',
                reset_vfs: form.down('[name=reset_vfs]').getValue(), firmware_enabled: form.down('[name=firmware_enabled]').getValue(),
                firmware_num_vfs: Number(values.firmware_num_vfs)};
            if (!body.firmware_enabled) {body.firmware_num_vfs = 0;}
            if (body.firmware_enabled && body.firmware_num_vfs === 0 || !integer(body.vf_count) || !integer(body.firmware_num_vfs)
                || body.firmware_enabled && body.firmware_num_vfs < body.vf_count || !body.firmware_enabled && body.vf_count > 0) {
                S.msgAlert(pvetkGettext('Invalid SR-IOV settings'), pvetkGettext('Active/runtime VFs require enabled firmware and sufficient firmware VF capacity.')); return;
            }
            var generation = state.generation, started = performance.now(), answered = false; busy(true);
            S.api.post(node, '/adapters/' + encodeURIComponent(pci) + '/plan', body).then(function (result) {
                if (!live(generation)) { return; }
                if (!validPlan(result, node, pci, body)) { throw new Error(pvetkGettext('Invalid server response')); }
                var baseline = form.adapterSnapshot;
                if (result.data.current_vfs !== baseline.current_vfs || result.data.max_vfs !== baseline.max_vfs
                    || result.data.firmware_query_ok !== true || result.data.firmware_sriov_enabled !== baseline.firmware_sriov_enabled
                    || String(result.data.firmware_num_vfs) !== String(baseline.firmware_num_vfs)
                    || !samePci(result.data.firmware_pci, baseline.firmware_pci || baseline.pci)) {
                    throw new Error(pvetkGettext('Adapter state changed. Reload and review a new plan.'));
                }

                if (!result.data.actions.length) { busy(false); S.msgAlert('SR-IOV', pvetkGettext('No changes required.')); return; }
                body.mac_prefix = result.data.mac_prefix; body.confirm_token = result.confirm_token;
                var message = '<b>' + Ext.String.htmlEncode(pvetkGettext('Node') + ': ' + node + ' · PF ' + pci) + '</b><br>'
                    + '<br>' + Ext.String.htmlEncode(pvetkGettext('Active VFs') + ': ' + result.data.current_vfs + ' → ' + result.data.vf_count)
                    + '<br>' + planText(result.data) + '<br><br>' + Ext.String.htmlEncode(pvetkGettext('VF reset or firmware changes can interrupt networking. Firmware rollback may require manual recovery.'));
                S.msgConfirm(pvetkGettext('Apply SR-IOV changes?'), message, function (choice) {
                    if (answered) { return; } answered = true;
                    if (!live(generation)) { return; }
                    if (choice !== 'yes') { busy(false); return; }
                    if (!fresh() || performance.now() - started >= S.reviewWindowMs || result.confirm_expires <= Date.now() / 1000) {
                        failure(new Error(pvetkGettext('Adapter observation is stale. Reload before changing configuration.')), generation); return;
                    }
                    invalidate();
                    S.api.post(node, '/adapters/' + encodeURIComponent(pci) + '/apply', body).then(function (accepted) {
                        if (!live(generation)) { return; }
                        var job = accepted && accepted.data;
                        cancelPoll = S.pollJob(node, job && job.id, function (finished) {
                            if (!live(generation)) { return; }
                            if (finished.state !== 'success') { failure(new Error(finished.error || pvetkGettext('Unknown error')), generation); return; }
                            win.close(); reload(); S.msgAlert('SR-IOV', finished.result && PVEToolkitI18n.diagnostic(finished.result.message) || pvetkGettext('Configuration applied.'));
                        }, function (error) {failure(error, generation);});
                    }).catch(function (error) { failure(error, generation); });
                });
            }).catch(function (error) {failure(error, generation);});
        }
        win.on('destroy', function () {state.generation++; if (cancelPoll) {cancelPoll();} if (win.freshnessTask) {Ext.TaskManager.stop(win.freshnessTask);} });
        win.hostAdapter = {state: state, update: update, refresh: refresh, submit: submit, scope: scope, form: function () {return form;}};
        win.show(); win.freshnessTask = Ext.TaskManager.start({run: update, interval: 1000}); refresh(); return win;
    }

    function factory(node) {
        var store = makeStore(), generation = 0, observed = false;
        function encode(value) { return Ext.String.htmlEncode(String(value === undefined || value === null || value === '' ? pvetkGettext('Unknown') : value)); }
        function count(value) { return Number.isSafeInteger(value) && value >= 0 ? String(value) : encode(null); }
        var grid = Ext.create('Ext.grid.Panel', {
            store: store, border: false, viewConfig: {emptyText: pvetkGettext('No adapters available. Reload inventory.'), deferEmptyText: false},
            title: pvetkGettext('Adapter observations') + ' — ' + encode(node),
            columns: [
                { text: 'PCI', dataIndex: 'pci', width: 100, renderer: function (v) { return Ext.String.htmlEncode(String(v || '')); } },
                { text: pvetkGettext('Card'), dataIndex: 'card_id', width: 85, renderer: function (v) { return Ext.String.htmlEncode(String(v || '')); } },
                { text: pvetkGettext('FW PCI'), dataIndex: 'firmware_pci', width: 125, renderer: function (v) { return Ext.String.htmlEncode(String(v || '')); } },
                { text: pvetkGettext('Interface'), dataIndex: 'iface', width: 130, renderer: function (v) { return Ext.String.htmlEncode(String(v || '')); } },
                { text: pvetkGettext('Driver'), dataIndex: 'driver', width: 100, renderer: function (v) { return Ext.String.htmlEncode(String(v || '')); } },
                { text: pvetkGettext('Active VFs'), dataIndex: 'current_vfs', width: 110, renderer: count },
                { text: pvetkGettext('Runtime cap.'), dataIndex: 'max_vfs', width: 115, renderer: count },
                { text: 'PHC', dataIndex: 'phc_device', width: 90, renderer: encode },
                { text: pvetkGettext('PTP clock'), dataIndex: 'phc_clock_name', width: 150, renderer: function (v) { return Ext.String.htmlEncode(v || '-'); } },
                { text: 'HW TX/RX', dataIndex: 'ptp_capable', width: 95, renderer: function (v, m, r) { var tx = r.get('ptp_hw_tx'), rx = r.get('ptp_hw_rx'); return typeof tx === 'boolean' && typeof rx === 'boolean' ? (tx ? 'TX' : '-') + '/' + (rx ? 'RX' : '-') : encode(null); } },
                { text: pvetkGettext('FW SR-IOV'), dataIndex: 'firmware_sriov_enabled', width: 150,
                    renderer: function (v, m, r) { return r.get('firmware_query_ok') !== true || typeof v !== 'boolean' ? encode(null) : encode(pvetkGettext(v ? 'Enabled' : 'Disabled')); } },
                { text: pvetkGettext('FW NUM_OF_VFS'), dataIndex: 'firmware_num_vfs', width: 185,
                    renderer: function (value) { return count(firmwareVfs(value)); } },
                { text: pvetkGettext('Description'), dataIndex: 'description', flex: 1, minWidth: 200, cellWrap: true, renderer: function (v) { return Ext.String.htmlEncode(String(v || '')); } }
            ],
            tbar: {enableOverflow: true, items: [
                { text: pvetkGettext('Reload'), iconCls: 'fa fa-refresh', handler: function () { reload(); } },
                { text: pvetkGettext('Restore persisted VFs'), iconCls: 'fa fa-undo', handler: function () { S.persistedRestore.open(node, reload); } },
                { text: pvetkGettext('Configure firmware / VFs'), iconCls: 'fa fa-wrench', handler: function () {
                    var selected = grid.getSelectionModel().getSelection()[0];
                    if (observed && selected) { configure(node, selected, reload); return; }
                    // Say why nothing opens instead of ignoring the click.
                    S.msgAlert(pvetkGettext('Configure firmware / VFs'), pvetkGettext('Reload the inventory and select an adapter first.'));
                } }
            ]}
        });
        var note = S.readNote(grid);
        function reload() {
            var request = ++generation; observed = false; grid.setLoading(true); store.removeAll(); note.loading();
            S.api.get(node, '/adapters').then(function (result) {
                if (grid.destroyed || request !== generation) { return; }
                if (!result || !Array.isArray(result.data) || result.data.length > 4096 || result.data.some(row => !row || typeof row.pci !== 'string' || !/^(?:0000:)?[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]$/.test(row.pci)) || new Set(result.data.map(row => row.pci.replace(/^0000:/, ''))).size !== result.data.length) { throw new Error(pvetkGettext('Invalid server response')); }
                store.loadData(result.data); observed = true; note.loaded();
            }).catch(function (error) {
                if (grid.destroyed || request !== generation) { return; }
                store.removeAll(); note.failed(error);
            }).finally(function () {
                if (!grid.destroyed && request === generation) { grid.setLoading(false); }
            });
        }
        grid.on('afterrender', reload);
        // Configuration requires the explicit toolbar action and fresh inspection.
        return grid;
    }

    S.hostAdapters = {configure: configure, validReadiness: validReadiness, validPlan: validPlan};
    S.views.adapters = {
        itemId: 'sriov-adapters', text: pvetkGettext('Adapters'),
        iconCls: 'fa fa-sitemap', factory: factory
    };
})();
