/* Multi-backend Linux VM time synchronization management. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var P = window.PVEToolkitTimeSync;

    function available(value) { return value === true || value === 1 || value === '1' ? true : value === false || value === 0 || value === '0' ? false : null; }

    function migrationText(mode) {
        if (mode === 'vmclock' || mode === 'ntp') { return pvetkGettext('Yes'); }
        if (mode === 'kvm') { return pvetkGettext('Limited'); }
        if (mode === 'hardware') { return pvetkGettext('Device dependent'); }
        return '-';
    }

    function phcHtml(items) {
        if (!items || !items.length) {
            return '<span class="pvetk-timesync-status-muted">' + P.escape(pvetkGettext('None')) + '</span>';
        }
        return items.map(function (item) {
            var kind = pvetkGettext(item.virtual === true ? 'virtual' : item.virtual === false ? 'hardware' : 'Unknown');
            return P.escape(item.device) + ' — ' + P.escape(item.clock_name)
                + ' (' + kind + (item.netdev ? ', ' + P.escape(item.netdev) : '') + ')';
        }).join('<br>');
    }

    function managedState(data) {
        var state = data.chrony_managed_source_state || '';
        return P.statusBadge(P.stateKind(state, data.sync_healthy, false), pvetkGettext(state || 'Unknown'));
    }

    function inspectHtml(data) {
        var runtime = data.time_state || 'Unknown';
        // systemd reports the state and the result as fixed English words.
        var service = [data.chrony_service_state, data.chrony_service_result]
            .filter(Boolean).map(PVEToolkitI18n.state).join(' / ');
        return '<div class="pvetk-timesync-scroll-detail"><table class="pvetk-timesync-detail-table">'
            + '<tr><td><b>' + P.escape(pvetkGettext('VM')) + '</b></td><td>' + P.escape(data.vmid) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('OS')) + '</b></td><td>' + P.escape(data.os || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Kernel')) + '</b></td><td>' + P.escape(data.kernel || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('VMClock host support')) + '</b></td><td>' + P.boolBadge(data.vmclock_host_supported) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('VMClock attached')) + '</b></td><td>' + P.boolBadge(data.vmclock_configured) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('ptp_vmclock module')) + '</b></td><td>' + P.boolBadge(available(data.ptp_vmclock_available)) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('ptp_kvm module')) + '</b></td><td>' + P.boolBadge(available(data.ptp_kvm_available)) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Recommended')) + '</b></td><td>' + P.escape(data.recommended_mode || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Selected')) + '</b></td><td>' + P.escape(data.selected_mode || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Chrony active')) + '</b></td><td>' + P.boolBadge(data.chrony_active, 'warning') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Chrony selected source')) + '</b></td><td>' + P.escape(data.chrony_selected_source || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Managed PHC state')) + '</b></td><td>' + managedState(data) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Managed PHC details')) + '</b></td><td>' + P.escape(data.chrony_managed_source_details || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Managed PHC device')) + '</b></td><td>' + P.escape(data.managed_phc_device || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Chrony service')) + '</b></td><td>' + P.escape(service) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Last offset')) + '</b></td><td>' + P.escape(P.offsetText(data.chrony_last_offset || '')) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Leap status')) + '</b></td><td>' + P.escape(data.chrony_leap_status || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Runtime state')) + '</b></td><td>'
            + P.statusBadge(P.stateKind(runtime, data.sync_healthy, false), pvetkGettext(runtime)) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Migration')) + '</b></td><td>' + P.escape(migrationText(data.selected_mode)) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Guest PHCs')) + '</b></td><td>' + phcHtml(data.guest_phcs || []) + '</td></tr>'
            + '</table></div>';
    }

    function makeStore() {
        return Ext.create('Ext.data.Store', {
            fields: ['vmid', 'name', 'status', 'ostype', 'linux', 'agent_configured',
                'vmclock_host_supported', 'vmclock_configured', 'host_config_allowed', 'kernel', 'recommended_mode',
                'selected_mode', 'time_state', 'inspection_error', 'inspection_duration_ms',
                'hardware_guest_phcs', 'guest_phcs', 'chrony_installed', 'chrony_active',
                'chrony_selected_source', 'chrony_managed_source_state',
                'chrony_managed_source_details', 'managed_phc_device', 'chrony_service_state',
                'chrony_service_result', 'chrony_exec_main_status', 'chrony_last_offset',
                'chrony_leap_status', 'sync_healthy', 'settle_attempts', 'settle_complete'],
            sorters: [{property: 'vmid', direction: 'ASC'}],
            data: []
        });
    }

    function hardwareReason(record, phcs, values) {
        if (values.mode !== 'hardware') { return ''; }
        if (!phcs.length) {
            return pvetkGettext('Hardware PHC is unavailable because no hardware PHC is visible in the guest.');
        }
        if (!values.phc_device || !phcs.some(item => item && item.device === values.phc_device)) { return pvetkGettext('Select a hardware PHC before applying this mode.'); }
        return '';
    }

    function configureReason(record, phcs, values) {
        if (['auto', 'vmclock', 'kvm', 'hardware', 'ntp'].indexOf(values.mode) < 0) { return pvetkGettext('Select a valid time source.'); }
        if (record.get('host_config_allowed') !== true && (
            values.mode === 'vmclock' && !record.get('vmclock_configured') ||
            ['kvm', 'hardware', 'ntp'].indexOf(values.mode) >= 0 && record.get('vmclock_configured'))) {
            return pvetkGettext('Changing VMClock attachment requires node Sys.Modify. Auto preserves the current attachment.');
        }
        var reason = hardwareReason(record, phcs, values);
        if (reason) { return reason; }
        if (values.mode === 'vmclock' && record.get('status') === 'running'
            && !record.get('vmclock_configured')) {
            return pvetkGettext('Apply is unavailable because the VM must be powered off before VMClock is attached.');
        }
        if (record.get('status') !== 'running' && values.mode !== 'vmclock') {
            return pvetkGettext('Apply is unavailable because the VM must be running for this guest time source.');
        }
        return '';
    }

    function configureWindow(record, applyFn) {
        var hwStore = Ext.create('Ext.data.Store', { fields: ['device', 'label'], data: [] });
        var phcs = record.get('hardware_guest_phcs') || [];
        hwStore.loadData(phcs.map(function (item) {
            var suffix = [item.clock_name, item.netdev, item.pci].filter(Boolean).join(' / ');
            return { device: item.device, label: item.device + (suffix ? ' — ' + suffix : '') };
        }));
        var currentMode = record.get('selected_mode') || 'auto';
        var mode = Ext.create('Ext.form.field.ComboBox', {
            name: 'mode', fieldLabel: pvetkGettext('Time source'), editable: false, queryMode: 'local',
            store: [['auto', pvetkGettext('Auto')], ['vmclock', 'VMClock'], ['kvm', 'KVM PTP'],
                ['hardware', pvetkGettext('Hardware PHC')], ['ntp', pvetkGettext('NTP only')]], value: currentMode
        });
        var phc = Ext.create('Ext.form.field.ComboBox', {
            name: 'phc_device', fieldLabel: pvetkGettext('Hardware PHC'), queryMode: 'local',
            displayField: 'label', valueField: 'device', store: hwStore, forceSelection: true,
            emptyText: pvetkGettext(phcs.length ? 'Select guest hardware PHC' : 'No guest hardware PHC detected'),
            editable: false, disabled: currentMode !== 'hardware',
            value: currentMode === 'hardware' ? (record.get('managed_phc_device') || '') : ''
        });
        var reason = Ext.create('Ext.Component', { margin: '8 0 0 0', html: '' });
        var form = Ext.create('Ext.form.Panel', {
            bodyPadding: 12,
            border: false,
            items: [mode, phc, { xtype: 'checkbox', name: 'install_chrony',
                fieldLabel: pvetkGettext('Install chrony'), checked: true },
            { xtype: 'component', cls: 'pvetk-timesync-help-block', margin: '8 0 0 0', html:
                P.statusBoxHtml('info', '<p>' + P.escape(pvetkGettext('Auto uses attached VMClock, otherwise KVM PTP, otherwise NTP.'))
                    + '</p><p>' + P.escape(pvetkGettext('To attach VMClock, power off the VM first. Start the VM and apply again for guest setup.'))
                    + '</p><p>' + P.escape(pvetkGettext('Hardware PHC must already be exposed to the guest through PCI or SR-IOV passthrough.'))
                    + '</p><p>' + P.escape(pvetkGettext('Guest-only changes use VM permissions. Changing VMClock attachment also requires node Sys.Modify.')) + '</p>') }, reason]
        });
        var applyButton = Ext.create('Ext.button.Button', {
            text: pvetkGettext('Apply'), iconCls: 'fa fa-save', handler: function () {
                var values = form.getForm().getValues();
                if (configureReason(record, phcs, values)) { return; }
                applyFn(win, values);
            }
        });
        var win = Ext.create('Ext.window.Window', {
            title: pvetkGettext('Configure VM Time Sync') + ' — ' + String(record.get('vmid')),
            modal: true,
            width: 610,
            layout: 'fit',
            items: [form],
            buttons: [applyButton, { text: pvetkGettext('Cancel'), handler: function () { win.close(); } }]
        });

        function refreshValidation() {
            var text = configureReason(record, phcs, form.getForm().getValues());
            applyButton.setDisabled(!!text);
            reason.update(text ? P.statusBox('warning', text) : '');
        }

        mode.on('change', function (field, value) {
            phc.setDisabled(value !== 'hardware');
            if (value !== 'hardware') { phc.reset(); }
            refreshValidation();
        });
        phc.on('change', refreshValidation);
        win.on('show', refreshValidation);
        win.show();
    }

    // The server offers no change of a VM time source, not even to root.
    function switchedOff() { return pvetkGettext('Changing the time source of a VM is switched off in this version.'); }

    function factory(node) {
        var store = makeStore();
        var state = {generation: 0, busy: false, loaded: false, sampled: null, note: ''};
        var summary = Ext.create('Ext.Component', {padding: 8, ariaRole: 'status', ariaAttributes: {'aria-live': 'polite', 'aria-atomic': 'true'}});
        var grid = Ext.create('Ext.grid.Panel', {
            store: store,
            flex: 1,
            border: false,
            viewConfig: {emptyText: pvetkGettext('No records available.'), deferEmptyText: false},
            columns: [
                { text: 'VMID', dataIndex: 'vmid', width: 80, renderer: P.textRenderer },
                { text: pvetkGettext('Name'), dataIndex: 'name', flex: 1, minWidth: 140, cellWrap: true, renderer: P.textRenderer },
                { text: pvetkGettext('Status'), dataIndex: 'status', width: 130, renderer: function (value) {
                    return P.stateCell(value === 'running' ? 'running' : value === 'stopped' ? 'stopped' : 'unknown', value || 'unknown');
                } },
                { text: pvetkGettext('State'), dataIndex: 'time_state', width: 240,
                    renderer: function (value, meta, record) {
                        var error = record.get('inspection_error');
                        if (error) { meta.tdAttr = 'data-qtip="' + Ext.String.htmlEncode(P.escape(error)) + '"'; }
                        return P.statusBadge(P.stateKind(value, record.get('sync_healthy'), !!error), pvetkGettext(value || 'Unknown'));
                    } },
                { text: pvetkGettext('Selected'), dataIndex: 'selected_mode', width: 85, renderer: P.textRenderer },
                { text: pvetkGettext('Recommended'), dataIndex: 'recommended_mode', width: 135, renderer: P.textRenderer },
                { text: 'QGA', dataIndex: 'agent_configured', width: 70,
                    renderer: function (value) { return P.boolState(value, 'warning'); } },
                { text: 'Chrony', dataIndex: 'chrony_active', width: 80,
                    renderer: function (value) { return P.boolState(value, 'warning'); } },
                { text: pvetkGettext('Source'), dataIndex: 'chrony_selected_source', width: 90, renderer: P.textRenderer },
                { text: pvetkGettext('Offset'), dataIndex: 'chrony_last_offset', width: 165,
                    renderer: function (value) { return P.escape(P.offsetText(value || '')); } },
                { text: 'OS', dataIndex: 'ostype', width: 95,
                    renderer: function (value) { return P.escape(value === 'unknown' ? pvetkGettext('Unknown') : value); } },
                { hidden: true, text: pvetkGettext('Kernel'), dataIndex: 'kernel', width: 155, renderer: P.textRenderer }
            ],
            tbar: {enableOverflow: true, items: [
                { text: pvetkGettext('Refresh inventory'), iconCls: 'fa fa-refresh', handler: reload }, '-',
                { text: pvetkGettext('Inspect'), iconCls: 'fa fa-search', handler: inspectSelected },
                { text: pvetkGettext('Configure'), iconCls: 'fa fa-clock-o', handler: configureSelected },
                { text: pvetkGettext('Disable managed source'), iconCls: 'fa fa-times', handler: disableSelected }, '-',
                { text: pvetkGettext('Inspect visible guests'), iconCls: 'fa fa-search', handler: inspectAll }
            ]}
        });
        var panel = Ext.create('Ext.panel.Panel', {border: false, layout: {type: 'vbox', align: 'stretch'}, items: [summary, grid]});
        var toolbar = grid.getDockedItems('toolbar[dock="top"]')[0];
        var buttons = toolbar.items.items.filter(function (item) { return item.isButton; });
        var refreshButton = buttons[0], inspectButton = buttons[1], configureButton = buttons[2], disableButton = buttons[3], inspectAllButton = buttons[4];
        panel.vmTimeSync = {state: state, grid: grid, note: summary, reload: reload, update: update,
            inspect: inspectSelected, configure: configureSelected, disable: disableSelected};
        function live(generation) { return !panel.destroyed && generation === state.generation; }
        function fresh() { return state.loaded && state.sampled !== null && performance.now() - state.sampled < 15000; }
        function selected() { return grid.getSelectionModel().getSelection()[0] || null; }
        function update() {
            if (panel.destroyed) { return; }
            var record = selected(), enabled = !!record && fresh() && !state.busy && ['running', 'stopped', 'paused'].indexOf(record.get('status')) >= 0;
            refreshButton.setDisabled(state.busy); inspectAllButton.setDisabled(state.busy);
            inspectButton.setDisabled(!enabled || record.get('status') !== 'running');
            configureButton.setDisabled(true);
            disableButton.setDisabled(true);
            summary.update(P.escape(pvetkGettext('Node') + ': ' + node + ' · ' + (state.loaded && !fresh()
                ? pvetkGettext('VM observation is stale. Refresh before changing configuration.') : state.note) + ' ' + switchedOff()));
        }
        function busy(value, message) {
            state.busy = value;
            if (!panel.destroyed) { panel.setLoading(value ? pvetkGettext(message || 'Checking VM state and permissions...') : false); update(); }
        }
        function invalidate(message) { state.loaded = false; state.sampled = null; state.note = pvetkGettext(message); update(); }
        function reload() { loadInventory(false); }
        function inspectAll() { loadInventory(true); }
        function loadInventory(inspect) {
            if (panel.destroyed || state.busy) { return; }
            var generation = ++state.generation;
            store.removeAll(); invalidate('Checking VM state and permissions...');
            busy(true, inspect ? 'Inspecting visible guests...' : 'Loading VM inventory...');
            P.api.get(node, inspect ? '/vms?inspect=1' : '/vms').then(function (result) {
                if (!live(generation)) { return; }
                var rows = result && result.data, ids = {};
                if (!Array.isArray(rows) || rows.length > 4096 || rows.some(function (row) {
                    if (!row || !Number.isInteger(row.vmid) || row.vmid < 100 || ids[row.vmid]
                        || ['running', 'stopped', 'paused', 'unknown'].indexOf(row.status) < 0) { return true; }
                    ids[row.vmid] = true; return false;
                })) { throw new Error(pvetkGettext('Invalid server response')); }
                if (!inspect) { rows = rows.map(row => Object.assign({}, row, {chrony_active:null, sync_healthy:null, time_state:'Not inspected'})); }
                store.loadData(rows); state.loaded = true; state.sampled = performance.now();
                state.note = pvetkGettext(inspect ? 'Guest observations reported. Action permissions are checked before execution.'
                    : 'Host inventory only. Inspect visible guests explicitly for runtime time synchronization details.');
            }).catch(function (error) {
                if (!live(generation)) { return; }
                store.removeAll(); invalidate('VM inventory unavailable. Refresh to retry.');
                P.errorMessage('Time Sync', error);
            }).finally(function () { if (live(generation)) { busy(false); } });
        }
        function snapshot(record) {
            return JSON.stringify(['vmid', 'status', 'linux', 'agent_configured', 'vmclock_configured', 'vmclock_host_supported']
                .map(function (key) { return record.get(key); }));
        }
        function readiness(record, action, generation) {
            return P.api.get(node, '/vms/' + record.get('vmid') + '/readiness').then(function (result) {
                if (!live(generation) || !fresh() || record.destroyed || store.indexOf(record) < 0) { throw new Error(pvetkGettext('VM observation is stale. Refresh before changing configuration.')); }
                var data = result && result.data;
                if (!data || data.schema !== 1 || data.node !== node || data.vmid !== record.get('vmid')
                    || data.read_only !== true || data.execution_rechecks_permissions !== true || !data.actions
                    || ['inspect', 'configure', 'disable', 'host_config'].some(function (key) { return typeof data.actions[key] !== 'boolean'; })
                    || !data.vm || data.vm.vmid !== data.vmid
                    || ['linux', 'agent_configured', 'vmclock_configured', 'vmclock_host_supported'].some(function (key) { return typeof data.vm[key] !== 'boolean'; })
                    || ['running', 'stopped', 'paused'].indexOf(data.vm.status) < 0) { throw new Error(pvetkGettext('Invalid server response')); }
                if (data.actions[action] !== true) { throw new Error(action === 'inspect' ? pvetkGettext('The required node or VM privileges are unavailable.') : switchedOff()); }
                if (!data.qga || ['ready', 'unavailable', 'not-running', 'not-configured', 'not-checked'].indexOf(data.qga.state) < 0
                    || typeof data.qga.ready !== 'boolean' || typeof data.qga.checked !== 'boolean' || typeof data.qga.reason !== 'string'
                    || data.qga.ready !== (data.qga.state === 'ready') || data.qga.checked !== (['ready', 'unavailable'].indexOf(data.qga.state) >= 0)) {
                    throw new Error(pvetkGettext('Invalid server response'));
                }
                if (data.vm.status === 'running' && data.qga.ready !== true) {
                    throw new Error(pvetkGettext('QEMU Guest Agent is unavailable. Check VM Options and the guest agent service.') + ' ' + PVEToolkitI18n.diagnostic(data.qga.reason));
                }

                record.set('host_config_allowed', data.actions.host_config);
                var before = snapshot(record);
                ['status', 'linux', 'agent_configured', 'vmclock_configured', 'vmclock_host_supported'].forEach(function (key) { record.set(key, data.vm[key]); });
                if (before !== snapshot(record)) { throw new Error(pvetkGettext('VM state changed. Refresh and reopen the action.')); }
                return data;
            });
        }
        function updateRecord(record, data) {
            if (record.destroyed || store.indexOf(record) < 0) { return; }
            Object.keys(data || {}).forEach(function (key) { if (key !== 'vmid') { record.set(key, data[key]); } });
        }
        function failure(error, generation, started) {
            if (!live(generation)) { return; }
            invalidate(started ? 'VM action result is unverified. Refresh and review Tasks before retrying.'
                : 'VM state or permissions changed. Refresh before retrying.');
            P.errorMessage('Time Sync', error);
        }
        function begin(action) {
            var record = selected();
            if (!record || !fresh() || state.busy || panel.destroyed) { update(); return null; }
            if (action === 'inspect' && record.get('status') !== 'running' || action === 'configure' && record.get('linux') !== true) { return null; }
            busy(true); return {record: record, generation: state.generation};
        }
        function inspectSelected() {
            var context = begin('inspect'); if (!context) { return; }
            var record = context.record, generation = context.generation, started = false;
            readiness(record, 'inspect', generation).then(function () {
                started = true; invalidate('Inspecting VM...');
                return P.api.post(node, '/vms/' + record.get('vmid') + '/inspect', {});
            }).then(function (result) {
                if (!live(generation)) { return; }
                updateRecord(record, result.data);
                P.message(pvetkGettext('VM Time Sync status') + ' · ' + node + ' · ' + pvetkGettext('VM') + ' ' + record.get('vmid'), inspectHtml(result.data || {}), Ext.Msg.INFO);
                state.note = pvetkGettext('Refresh VM inventory before the next action.');
            }).catch(function (error) { failure(error, generation, started); })
                .finally(function () { if (live(generation)) { busy(false); } });
        }
        function configureSelected() {
            var context = begin('configure'); if (!context) { return; }
            var record = context.record, generation = context.generation;
            readiness(record, 'configure', generation).then(function () {
                if (!live(generation)) { return; }
                configureWindow(record, function (win, values) {
                    if (!live(generation) || state.busy || !fresh()) { update(); win.close(); return; }
                    var started = false; busy(true); win.setLoading(pvetkGettext('Checking VM state and permissions...'));
                    readiness(record, 'configure', generation).then(function () {
                        if (!live(generation) || win.destroyed) { return; }
                        var reason = configureReason(record, record.get('hardware_guest_phcs') || [], values);
                        if (reason) { throw new Error(reason); }
                        started = true; invalidate('Applying VM time source...');
                        return P.api.post(node, '/vms/' + record.get('vmid') + '/configure', {
                            mode: values.mode || 'auto', phc_device: values.phc_device || '',
                            install_chrony: values.install_chrony === 'on' || values.install_chrony === true
                        });
                    }).then(function (result) {
                        if (!started || !live(generation)) { return; }
                        updateRecord(record, result.data); if (!win.destroyed) { win.close(); }
                        state.note = pvetkGettext('Refresh VM inventory before the next action.');
                        P.message('Time Sync', result.data && result.data.message ? P.escape(result.data.message) : inspectHtml(result.data || {}), Ext.Msg.INFO);
                    }).catch(function (error) { failure(error, generation, started); })
                        .finally(function () { if (!win.destroyed) { win.setLoading(false); } if (live(generation)) { busy(false); } });
                });
            }).catch(function (error) { failure(error, generation, false); })
                .finally(function () { if (live(generation)) { busy(false); } });
        }
        function disableSelected() {
            var context = begin('disable'); if (!context) { return; }
            var record = context.record, generation = context.generation;
            readiness(record, 'disable', generation).then(function () {
                if (!live(generation)) { return; }
                busy(false);
                Ext.Msg.confirm(pvetkGettext('Disable managed time source'), P.escape(pvetkGettext('Node') + ': ' + node + ' · ' + pvetkGettext('VM') + ' ' + record.get('vmid') + '. '
                    + pvetkGettext('Remove only configuration managed by this plugin?')), function (answer) {
                    if (answer !== 'yes' || !live(generation) || state.busy || !fresh()) { update(); return; }
                    var started = false; busy(true);
                    readiness(record, 'disable', generation).then(function () {
                        started = true; invalidate('Removing managed VM time source...');
                        return P.api.post(node, '/vms/' + record.get('vmid') + '/disable', {});
                    }).then(function () { if (live(generation)) { state.note = pvetkGettext('Refresh VM inventory before the next action.'); } })
                        .catch(function (error) { failure(error, generation, started); })
                        .finally(function () { if (live(generation)) { busy(false); } });
                });
            }).catch(function (error) { failure(error, generation, false); })
                .finally(function () { if (live(generation)) { busy(false); } });
        }
        grid.getSelectionModel().on('selectionchange', update);
        panel.on('afterrender', function () { reload(); panel.vmTimeSyncTimer = Ext.TaskManager.start({run: update, interval: 1000}); });
        panel.on('activate', function () { if (!state.loaded) { reload(); } });
        panel.on('beforedestroy', function () { state.generation += 1; if (panel.vmTimeSyncTimer) { Ext.TaskManager.stop(panel.vmTimeSyncTimer); } });
        update(); return panel;
    }
    P.inspectHtml = inspectHtml;
    P.views.vms = {itemId: 'pvetk-timesync-vms', text: pvetkGettext('VM Time Sync'), iconCls: 'fa fa-desktop', factory: factory};
})();
