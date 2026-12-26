/* Host readiness, boot/IOMMU configuration, and firmware management. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var S = window.SRIOV;

    function alive(component) {
        return component && !component.destroyed;
    }

    function encode(value) {
        return Ext.String.htmlEncode(String(value === undefined ? '' : value));
    }

    function list(values) {
        return values && values.length ? encode(values.join(', ')) : encode(pvetkGettext('None'));
    }
    function detail(label, value) {
        return '<p><b>' + encode(pvetkGettext(label)) + ':</b> ' + value + '</p>';
    }
    function render(report) {
        var boot = report.boot, yes = encode(pvetkGettext('Yes')), no = encode(pvetkGettext('No'));
        var warnings = (boot.warnings || []).map(text => encode(PVEToolkitI18n.diagnostic(text))).join('<br>');
        return '<div style="padding:12px;overflow-wrap:anywhere">'
            + '<h3>' + encode(pvetkGettext('Host readiness')) + '</h3>'
            + detail('CPU vendor', encode(report.cpu_vendor))
            + detail('Missing packages', list(report.missing_packages))
            + detail('Missing IOMMU parameters', list(report.missing_iommu_params))
            + detail('Missing persistent modules', list(report.missing_modules))
            + '<h3>' + encode(pvetkGettext('Boot / IOMMU')) + '</h3>'
            + detail('Bootloader', encode(boot.bootloader))
            + detail('Configuration', encode(boot.config_file))
            + detail('Configured baseline', '<code>' + encode(boot.configured_cmdline) + '</code>')
            + detail('Effective configured', '<code>' + encode(boot.effective_configured_cmdline || boot.configured_cmdline) + '</code>')
            + detail('Running kernel', '<code>' + encode(boot.active_cmdline) + '</code>')
            + detail('Recommended IOMMU', list(boot.recommended_params))
            + (warnings ? detail('Warning', warnings) : '')
            + (boot.safe_fix_available ? detail('Safe fix', encode(PVEToolkitI18n.diagnostic(boot.safe_fix_summary))) : '')
            + detail('Missing from configuration', list(boot.missing_configured_params))
            + detail('Missing from running kernel', list(boot.missing_active_params))
            + detail('Reboot required', boot.reboot_required ? yes : no)
            + '<h3>' + encode(pvetkGettext('Firmware')) + '</h3>'
            + detail('Tool', encode(report.firmware_tool))
            + detail('Online update', encode(pvetkGettext(report.firmware_update_supported ? 'Available' : 'Unavailable')))
            + '<ul>' + report.firmware.map(function (item) {
                return '<li>' + encode(PVEToolkitI18n.format('{0} {1}: installed {2}, available {3}',
                    [item.device_type, item.device, item.current, item.available]))
                    + (item.update_required ? ' · ' + encode(pvetkGettext('Update available')) : '') + '</li>';
            }).join('') + '</ul>'
            + (report.firmware_query_error ? detail('Firmware query', encode(report.firmware_query_error)) : '')
            + '</div>';
    }

    function mergeRecommended(cmdline, recommended) {
        var values = String(cmdline || '').trim().split(/\s+/).filter(Boolean);
        (recommended || []).forEach(function (item) {
            if (values.indexOf(item) === -1) { values.push(item); }
        });
        return values.join(' ');
    }

    function factory(node) {
        var state = {generation: 0, busy: false, loaded: false, sampled: 0, snapshot: null};
        var pollCancel = null, editor = null, timer;
        var context = Ext.create('Ext.Component', {padding: 10, ariaRole: 'status',
            autoEl: {tag: 'div', role: 'status', 'aria-live': 'polite'}});
        var panel = Ext.create('Ext.panel.Panel', {
            border: false, layout: {type: 'vbox', align: 'stretch'},
            tbar: {enableOverflow: true, items: [
                {text: pvetkGettext('Reload'), itemId: 'reload', iconCls: 'fa fa-refresh', handler: reload},
                {text: pvetkGettext('Apply safe fixes'), itemId: 'repair', disabled: true,
                    iconCls: 'fa fa-wrench', handler: function () { prepare('repair'); }},
                {text: pvetkGettext('Edit boot / IOMMU'), itemId: 'boot', disabled: true,
                    iconCls: 'fa fa-cog', handler: openBoot}, '-',
                {text: pvetkGettext('Install mlxup'), itemId: 'install_mlxup', disabled: true,
                    iconCls: 'fa fa-download', handler: function () { prepare('install_mlxup'); }},
                {text: pvetkGettext('Update firmware online'), itemId: 'firmware', disabled: true,
                    iconCls: 'fa fa-cloud-download', handler: function () { prepare('firmware'); }}
            ]}, items: [context, {xtype: 'panel', itemId: 'report', flex: 1, scrollable: true,
                border: false, html: encode(pvetkGettext('Loading'))}]
        });
        function fresh() { return state.loaded && performance.now() - state.sampled < 15000; }
        function permitted(action) { return fresh() && state.snapshot.actions[action] === true; }
        function update(message) {
            if (!alive(panel)) { return; }
            context.update('<b>' + encode(pvetkGettext('Node')) + ': ' + encode(node) + '</b> · '
                + encode(message || (state.busy ? pvetkGettext('Operation in progress')
                    : fresh() ? pvetkGettext('Fresh readiness') : pvetkGettext('Reload required'))));
            ['boot', 'repair', 'install_mlxup', 'firmware'].forEach(function (action) {
                panel.down('#' + action).setDisabled(state.busy || !permitted(action));
            });
            panel.down('#reload').setDisabled(state.busy);
            if (alive(editor)) {
                editor.down('#review').setDisabled(state.busy || !permitted('boot')
                    || !editor.down('form').getForm().isValid());
                editor.down('#refresh').setDisabled(state.busy);
                editor.down('#recommended').setDisabled(state.busy || !permitted('boot'));
                editor.down('[name=cmdline]').setReadOnly(state.busy);
                editor.down('#scope').update(context.html);
            }
        }
        function invalidate(error) {
            state.loaded = false; state.busy = false;
            update(pvetkGettext('Check Jobs and reload before another action'));
            S.msgAlert(pvetkGettext('Host operation'), encode(node) + ': ' + S.errorText(error));
        }
        function valid(dto) {
            var actions = ['boot', 'repair', 'install_mlxup', 'firmware'];
            return dto && dto.schema === 1 && dto.node === node && dto.read_only === true
                && dto.execution_rechecks_permissions === true && dto.actions
                && actions.every(function (a) { return typeof dto.actions[a] === 'boolean'; })
                && dto.report && dto.report.boot && typeof dto.report.boot.supported === 'boolean'
                && ['configured_cmdline', 'config_file', 'bootloader', 'active_cmdline'].every(function (a) {
                    return typeof dto.report.boot[a] === 'string';
                }) && Array.isArray(dto.report.boot.recommended_params)
                && dto.report.boot.recommended_params.every(function (x) { return typeof x === 'string'; })
                && ['missing_packages', 'missing_modules', 'missing_iommu_params'].every(function (a) {
                    return Array.isArray(dto.report[a]) && dto.report[a].every(function (x) { return typeof x === 'string'; });
                }) && Array.isArray(dto.report.firmware) && dto.report.firmware.every(function (x) {
                    return x && ['device', 'current', 'available', 'device_type'].every(function (key) { return typeof x[key] === 'string'; });
                }) && typeof dto.report.firmware_update_supported === 'boolean';
        }
        function reload() {
            if (!alive(panel) || state.busy) { return Promise.resolve(false); }
            var generation = ++state.generation, started = performance.now();
            state.loaded = false; state.busy = true; update();
            return S.api.get(node, '/preflight/readiness').then(function (result) {
                if (!alive(panel) || generation !== state.generation) { return false; }
                if (!valid(result.data)) { throw new Error(pvetkGettext('Invalid readiness response')); }
                state.snapshot = result.data; state.sampled = started; state.loaded = true;
                panel.down('#report').update(render(result.data.report));
                if (alive(editor)) { editor.down('#baseline').setValue(encode(result.data.report.boot.configured_cmdline)); }
                return fresh();
            }).catch(function (error) {
                if (alive(panel) && generation === state.generation) {
                    state.loaded = false;
                    panel.down('#report').update('<p>' + encode(S.errorText(error)) + '</p>');
                }
                return false;
            }).finally(function () {
                if (alive(panel) && generation === state.generation) { state.busy = false; update(); }
            });
        }
        function openBoot() {
            if (state.busy || alive(editor)) { return; }
            reload().then(function (ok) {
                if (!alive(panel) || !ok || !permitted('boot')) { return; }
                var boot = state.snapshot.report.boot;
                editor = Ext.create('Ext.window.Window', {
                    title: pvetkGettext('Boot / IOMMU parameters') + ' · ' + node,
                    modal: true, width: 760, maxHeight: Math.max(300, Ext.getBody().getViewSize().height - 40),
                    layout: 'fit', scrollable: true,
                    items: [{xtype: 'form', bodyPadding: 12, defaults: {anchor: '100%', labelWidth: 150}, items: [
                        {xtype: 'component', itemId: 'scope', ariaRole: 'status',
                            autoEl: {tag: 'div', role: 'status', 'aria-live': 'polite'}},
                        {xtype: 'displayfield', fieldLabel: pvetkGettext('Bootloader'), value: encode(boot.bootloader)},
                        {xtype: 'displayfield', fieldLabel: pvetkGettext('Configuration'), value: encode(boot.config_file)},
                        {xtype: 'displayfield', itemId: 'baseline', fieldLabel: pvetkGettext('Configured baseline'), value: encode(boot.configured_cmdline)},
                        {xtype: 'textarea', name: 'cmdline', fieldLabel: pvetkGettext('Boot parameters'),
                            value: boot.configured_cmdline, allowBlank: false, grow: true,
                            listeners: {change: function () { update(); }}},
                        {xtype: 'displayfield', fieldLabel: pvetkGettext('Running kernel'), value: encode(boot.active_cmdline)}
                    ]}], buttons: [
                        {text: pvetkGettext('Reload'), itemId: 'refresh', handler: reload},
                        {text: pvetkGettext('Use recommended IOMMU'), itemId: 'recommended', handler: function () {
                            if (!state.busy && permitted('boot')) {
                                var field = editor.down('[name=cmdline]');
                                field.setValue(mergeRecommended(field.getValue(), state.snapshot.report.boot.recommended_params));
                            }
                        }},
                        {text: pvetkGettext('Review and apply'), itemId: 'review', handler: function () {
                            prepare('boot', editor.down('[name=cmdline]').getValue(), editor);
                        }},
                        {text: pvetkGettext('Cancel'), handler: function () { editor.close(); }}
                    ], listeners: {destroy: function () {
                        state.generation++;
                        if (pollCancel) { pollCancel(); pollCancel = null; }
                        state.busy = false; state.loaded = false; editor = null; update();
                    }}
                });
                editor.show(); update(); editor.center();
            });
        }
        function planValid(action, planned, cmdline) {
            if (!planned || planned.schema !== 1 || planned.node !== node
                || !/^[A-Za-z0-9_-]{32}$/.test(planned.confirm_token || '')
                || !Number.isInteger(planned.confirm_expires) || planned.confirm_expires <= Date.now() / 1000) { return false; }
            var data = planned.data, report = state.snapshot.report;
            if (!data) { return false; }
            if (action === 'boot') {
                return data.config_file === report.boot.config_file && data.bootloader === report.boot.bootloader
                    && data.before_cmdline === String(report.boot.configured_cmdline).trim().split(/\s+/).join(' ')
                    && data.after_cmdline === String(cmdline).trim().split(/\s+/).join(' ')
                    && typeof data.reboot_required === 'boolean' && Array.isArray(data.added) && Array.isArray(data.removed);
            }
            if (action === 'firmware') {
                return data.tool === report.firmware_tool && data.online === true && data.reboot_required === true
                    && JSON.stringify(data.devices) === JSON.stringify(report.firmware);
            }
            return data.node === node && data.runtime_restore === false
                && JSON.stringify(data.boot) === JSON.stringify(report.boot)
                && ['missing_packages', 'missing_modules', 'missing_iommu_params'].every(function (key) {
                    return JSON.stringify(data[key]) === JSON.stringify(report[key]);
                }) && data.cpu_vendor === report.cpu_vendor;
        }
        function description(action, planned) {
            var data = planned && planned.data;
            var prefix = '<b>' + encode(pvetkGettext('Node')) + ': ' + encode(node) + '</b><br>';
            if (action === 'boot') {
                return prefix + encode(data.config_file) + '<br><code>' + encode(data.before_cmdline)
                    + ' → ' + encode(data.after_cmdline) + '</code><br>'
                    + encode(pvetkGettext('Boot configuration will be backed up and changed. Reboot required.'));
            }
            if (action === 'firmware') {
                return prefix + encode(data.tool) + '<br>' + data.devices.map(function (device) {
                    return encode(PVEToolkitI18n.format('{0}: installed {1}, available {2}',
                        [device.device, device.current, device.available]));
                }).join('<br>') + '<br>' + encode(pvetkGettext('Downloads and flashes NVIDIA firmware. Reboot or power cycle may be required. Firmware rollback is manual.'));
            }
            if (action === 'install_mlxup') {
                return prefix + encode(pvetkGettext('Download and install the NVIDIA mlxup utility on this node.'));
            }
            return prefix + encode(pvetkGettext('Repair packages, boot parameters and modules. Restore persisted VFs separately from Adapters. A reboot may be required.'))
                + '<br>' + encode(data.missing_packages.join(', ')) + '<br>' + encode(data.missing_modules.join(', '))
                + '<br>' + encode(data.missing_iommu_params.join(', '));
        }
        function prepare(action, cmdline, owner) {
            if (!alive(panel) || state.busy || !permitted(action)) { update(); return; }
            state.busy = true; update();
            var generation = state.generation, started = performance.now();
            var route = {boot: '/boot/plan', firmware: '/firmware/update/plan', repair: '/preflight/repair/plan'}[action];
            var promise = route ? S.api.post(node, route, action === 'boot' ? {cmdline: cmdline} : {}) : Promise.resolve(null);
            promise.then(function (planned) {
                if (!alive(panel) || generation !== state.generation || (owner && !alive(owner))) { return; }
                if (!fresh() || (route && !planValid(action, planned, cmdline))) {
                    throw new Error(pvetkGettext('State changed. Reload and review a new plan.'));
                }
                if (action === 'boot' && !planned.data.reboot_required) { state.busy = false; update(); return; }
                var answered = false;
                S.msgConfirm(pvetkGettext('Review host operation'), description(action, planned), function (choice) {
                    if (answered) { return; } answered = true;
                    if (!alive(panel) || generation !== state.generation || (owner && !alive(owner))) { return; }
                    if (choice !== 'yes') { state.busy = false; update(); return; }
                    if (!fresh() || performance.now() - started >= 15000 || !permitted(action)
                        || (planned && planned.confirm_expires <= Date.now() / 1000)) {
                        invalidate(new Error(pvetkGettext('State changed. Reload and review a new plan.'))); return;
                    }
                    apply(action, cmdline, planned, generation, owner);
                });
            }).catch(function (error) {
                if (alive(panel) && generation === state.generation) { invalidate(error); }
            });
        }
        function apply(action, cmdline, planned, generation, owner) {
            var route = {boot: '/boot/apply', firmware: '/firmware/update/apply',
                repair: '/preflight/repair/apply', install_mlxup: '/firmware/install-mlxup'}[action];
            var body = planned ? {confirm_token: planned.confirm_token} : {};
            if (action === 'boot') { body.cmdline = cmdline; }
            S.api.post(node, route, body).then(function (result) {
                if (!alive(panel) || generation !== state.generation) { return; }
                var job = result.data;
                if (!job || !/^[a-f0-9]{32}$/.test(job.id || '')) { throw new Error(pvetkGettext('Invalid task response')); }
                pollCancel = S.pollJob(node, job.id, function (finished) {
                    if (!alive(panel) || generation !== state.generation) { return; }
                    pollCancel = null;
                    if (finished.state !== 'success' || (finished.result && finished.result.ok === false)) {
                        invalidate(new Error(finished.error || pvetkGettext('Host operation failed'))); return;
                    }
                    state.busy = false;
                    if (owner && alive(owner)) { owner.close(); }
                    reload();
                    S.msgAlert(pvetkGettext('Host operation'), encode(node) + ': ' + encode(pvetkGettext('Completed. Review reboot requirements in readiness.')));
                }, function (error) {
                    if (alive(panel) && generation === state.generation) { pollCancel = null; invalidate(error); }
                });
            }).catch(function (error) {
                if (alive(panel) && generation === state.generation) { invalidate(error); }
            });
        }
        panel.on('afterrender', function () {
            reload(); timer = Ext.TaskManager.start({interval: 1000, run: function () { update(); }});
        });
        panel.on('destroy', function () {
            state.generation++;
            if (timer) { Ext.TaskManager.stop(timer); }
            if (pollCancel) { pollCancel(); }
            if (alive(editor)) { editor.close(); }
        });
        panel.hostPreflight = {state: state, reload: reload, update: update, openBoot: openBoot,
            prepare: prepare, editor: function () { return editor; }};
        return panel;
    }

    S.views.preflight = {
        itemId: 'sriov-preflight', text: pvetkGettext('Preflight / Firmware'),
        iconCls: 'fa fa-check-circle', factory: factory
    };
}());
