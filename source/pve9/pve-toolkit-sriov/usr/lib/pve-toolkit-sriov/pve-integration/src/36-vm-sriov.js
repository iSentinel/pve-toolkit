/* VM-level SR-IOV assignment: bounded observations and one reviewed submission. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.SRIOV;
    var pciPattern = /^(?:0000:)?[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$/;
    function html(value) { return Ext.String.htmlEncode(String(value)); }
    function now() { return performance.now(); }
    function pciList(values) {
        return Array.isArray(values) && values.every(function (v) { return typeof v === 'string' && pciPattern.test(v); })
            && new Set(values).size === values.length;
    }
    function same(a, b) { return JSON.stringify(a.slice().sort()) === JSON.stringify(b.slice().sort()); }
    function validState(data, node, vmid) {
        if (!data || data.schema !== 1 || data.node !== node || data.vmid !== Number(vmid)
            || data.read_only !== true || data.execution_rechecks_permissions !== true
            || !data.actions || typeof data.actions.apply !== 'boolean'
            || ['running', 'stopped', 'paused', 'unknown'].indexOf(data.vm_status) < 0
            || data.modifiable !== (data.vm_status === 'stopped')
            || !Array.isArray(data.adapters)) { return false; }
        var pfs = new Set(), allVfs = new Set();
        return data.adapters.every(function (pf) {
            if (!pf || typeof pf.pf_pci !== 'string' || !pciPattern.test(pf.pf_pci) || pfs.has(pf.pf_pci)
                || typeof pf.label !== 'string' || !Array.isArray(pf.vfs) || pf.active_vfs !== pf.vfs.length) { return false; }
            pfs.add(pf.pf_pci);
            return pf.vfs.every(function (vf) {
                if (!vf || typeof vf.vf_pci !== 'string' || !pciPattern.test(vf.vf_pci) || allVfs.has(vf.vf_pci)
                    || vf.pf_pci !== pf.pf_pci || !Number.isInteger(vf.vf_index) || vf.vf_index < 0
                    || ['selected', 'assigned_to_current', 'locked', 'conflict'].some(function (key) { return typeof vf[key] !== 'boolean'; })) { return false; }
                allVfs.add(vf.vf_pci); return true;
            });
        });
    }
    function planHtml(plan) {
        return '<b>' + html(pvetkGettext('Node')) + ':</b> ' + html(plan.node)
            + '<br><b>VM:</b> ' + html(plan.vmid) + '<br><b>PF:</b> ' + html(plan.pf_pci)
            + '<br><b>' + html(pvetkGettext('Add')) + ':</b> ' + html(plan.added.join(', ') || pvetkGettext('None'))
            + '<br><b>' + html(pvetkGettext('Remove')) + ':</b> ' + html(plan.removed.join(', ') || pvetkGettext('None'));
    }
    function ownerText(record) {
        var message = record.get('conflict') ? PVEToolkitI18n.diagnostic(record.get('conflict_reason')) || pvetkGettext('VF assignment conflict')
            : record.get('locked') ? PVEToolkitI18n.diagnostic(record.get('locked_reason')) || pvetkGettext('In use')
            : record.get('assigned_to_current') ? Ext.String.format(pvetkGettext('Assigned to this VM ({0})'), record.get('hostpci') || 'hostpci')
            : pvetkGettext('Available');
        return '<span class="' + (record.get('conflict') ? 'sriov-text-error' : record.get('locked') ? 'sriov-muted' : 'sriov-text-success') + '">' + html(message) + '</span>';
    }
    function selectedVfs(store) {
        var result = [];
        store.each(function (record) { if (record.get('selected')) { result.push(record.get('vf_pci')); } });
        return result.sort();
    }
    function factory(node, vmid) {
        var state = { generation: 0, busy: false, loaded: false, allowed: false, sampled: 0, vmStatus: 'unknown', note: '' };
        var pending = {}, panel, loadingRows = false;
        var base = '/vms/' + encodeURIComponent(vmid) + '/sriov';
        var adapters = Ext.create('Ext.data.Store', { fields: ['pf_pci', 'pf_iface', 'active_vfs', 'label', 'vfs', 'conflict_count'], sorters: [{ property: 'pf_pci', direction: 'ASC' }] });
        var vfs = Ext.create('Ext.data.Store', { fields: ['pf_pci', 'vf_index', 'vf_pci', 'vf_mac', 'selected', 'assigned_to_current', 'hostpci', 'locked', 'locked_reason', 'conflict', 'conflict_reason'], sorters: [{ property: 'vf_index', direction: 'ASC' }] });
        var scope = Ext.create('Ext.Component', { margin: '0 0 8 0', ariaRole: 'status', autoEl: { tag: 'div', role: 'status', 'aria-live': 'polite' } });
        var adapter = Ext.create('Ext.form.field.ComboBox', {
            fieldLabel: pvetkGettext('Network adapter'), labelWidth: 130, store: adapters, queryMode: 'local', editable: false,
            displayField: 'label', valueField: 'pf_pci', anchor: '100%', emptyText: pvetkGettext('Select a physical SR-IOV adapter'),
            listConfig: { getInnerTpl: function () { return '{label:htmlEncode}'; } }
        });
        var grid = Ext.create('Ext.grid.Panel', {
            store: vfs, border: false, columns: [
                { xtype: 'checkcolumn', text: pvetkGettext('Use'), dataIndex: 'selected', width: 125,
                    listeners: { beforecheckchange: function (column, row, checked, record) { return !state.busy && fresh() && !(checked && record.get('locked')); } } },
                { text: 'VF', dataIndex: 'vf_index', width: 55 },
                { text: 'PCI', dataIndex: 'vf_pci', width: 125, renderer: html },
                { text: 'MAC', dataIndex: 'vf_mac', width: 155, renderer: function (value) { return html(value || '-'); } },
                { text: pvetkGettext('Assignment'), dataIndex: 'locked_reason', flex: 1, minWidth: 200, cellWrap: true, renderer: function (value, meta, record) { return ownerText(record); } }
            ], viewConfig: { emptyText: pvetkGettext('No active VFs are available on the selected adapter.'), deferEmptyText: false }
        });
        var applyButton = Ext.create('Ext.button.Button', { text: pvetkGettext('Apply VF selection'), iconCls: 'fa fa-check', disabled: true, handler: applySelection });
        var reloadButton = Ext.create('Ext.button.Button', { text: pvetkGettext('Reload'), iconCls: 'fa fa-refresh', handler: reload });
        panel = Ext.create('Ext.panel.Panel', {
            border: false, layout: 'border',
            items: [{ xtype: 'panel', region: 'north', border: false, bodyPadding: '8 10', layout: 'anchor', items: [scope, adapter] },
                { xtype: 'panel', region: 'center', layout: 'fit', border: false, items: [grid] }],
            tbar: { enableOverflow: true, items: [reloadButton, applyButton, '->', window.PVEToolkit.sourceButton()] }
        });
        function alive(generation) { return !panel.destroyed && !panel.destroying && generation === state.generation; }
        function fresh() { return state.loaded && now() - state.sampled < S.reviewWindowMs; }
        function conflict() { var found = false; vfs.each(function (r) { if (r.get('selected') && r.get('conflict')) { found = true; } }); return found; }
        function permitted() { return fresh() && state.allowed && state.vmStatus === 'stopped' && !!adapter.getValue() && !conflict(); }
        function update() {
            if (panel.destroyed || panel.destroying) { return; }
            applyButton.setDisabled(state.busy || !permitted()); reloadButton.setDisabled(state.busy);
            adapter.setDisabled(state.busy); grid.down('checkcolumn').setDisabled(state.busy || !fresh());
            var reason = state.note || (state.busy ? pvetkGettext('Operation in progress.') : !fresh() ? pvetkGettext('VF inventory is stale or unverified. Reload before changing assignments.')
                : !state.allowed ? pvetkGettext('SR-IOV assignment permission is unavailable.') : state.vmStatus !== 'stopped' ? pvetkGettext('Stop the VM before changing SR-IOV VFs.')
                : conflict() ? pvetkGettext('Uncheck conflicting VFs before applying this selection.') : pvetkGettext('VFs assigned to other VMs are locked.'));
            scope.update(html(Ext.String.format(pvetkGettext('Scope: VM {0}; node {1}; state {2}.'), vmid, node, window.PVEToolkitI18n ? PVEToolkitI18n.state(state.vmStatus) : state.vmStatus)) + '<br>' + html(reason));
        }
        function invalidate(message) { state.loaded = false; state.allowed = false; state.note = message; }
        function finish(generation) { if (alive(generation)) { state.busy = false; S.setLoadingSafe(panel, false); update(); } }
        function fail(generation, error) {
            if (!alive(generation)) { return; }
            invalidate(pvetkGettext('Result is unverified. Reload VM state and review Jobs before retrying.'));
            finish(generation); S.msgAlert(pvetkGettext('VM SR-IOV'), S.errorText(error));
        }
        function selectAdapter(record) {
            loadingRows = true;
            var pf = record && record.get('pf_pci');
            vfs.loadData(record ? (record.get('vfs') || []).map(function (item) {
                var copy = Ext.apply({}, item);
                if (pending[pf]) { copy.selected = pending[pf].indexOf(copy.vf_pci) >= 0; }
                return copy;
            }) : []);
            loadingRows = false; update();
        }
        function reload() {
            if (state.busy || panel.destroyed || panel.destroying) { return; }
            var requested = now(), generation = ++state.generation; state.busy = true; invalidate(''); update(); S.setLoadingSafe(panel, true);
            S.api.get(node, base).then(function (result) {
                if (!alive(generation)) { return; }
                if (!validState(result.data, node, vmid)) { throw Error(pvetkGettext('SR-IOV inventory does not match the selected VM and node.')); }
                var data = result.data; pending = {}; adapters.loadData(data.adapters);
                state.vmStatus = data.vm_status; state.allowed = data.actions.apply; state.loaded = true; state.sampled = requested; state.note = '';
                var record = adapters.findRecord('pf_pci', adapter.getValue(), 0, false, true, true) || adapters.getAt(0);
                adapter.setValue(record ? record.get('pf_pci') : null); selectAdapter(record);
            }).catch(function (error) { fail(generation, S.failure(error).text); }).finally(function () { finish(generation); });
        }
        function applySelection() {
            if (state.busy || !permitted()) { return; }
            var generation = state.generation, pf = adapter.getValue(), desired = selectedVfs(vfs);
            var row = adapters.findRecord('pf_pci', pf, 0, false, true, true);
            var current = row.get('vfs').filter(function (vf) { return vf.assigned_to_current; }).map(function (vf) { return vf.vf_pci; });
            var body = { pf_pci: pf, vf_pcis: desired };
            function reviewed() { return alive(generation) && permitted() && adapter.getValue() === pf && same(selectedVfs(vfs), desired); }
            state.busy = true; state.note = ''; update(); S.setLoadingSafe(panel, true);
            S.api.post(node, base + '/plan', body).then(function (result) {
                if (!alive(generation)) { return; }
                var plan = result.data;
                if (!reviewed() || !plan || plan.node !== node || plan.vmid !== Number(vmid) || plan.pf_pci !== pf || plan.vm_status !== 'stopped'
                    || plan.requires_stopped_vm !== true || typeof plan.changed !== 'boolean'
                    || !['desired_vfs', 'current_vfs', 'added', 'removed'].every(function (key) { return pciList(plan[key]); })
                    || !same(plan.desired_vfs, desired) || !same(plan.current_vfs, current)
                    || !same(plan.added, desired.filter(function (v) { return current.indexOf(v) < 0; }))
                    || !same(plan.removed, current.filter(function (v) { return desired.indexOf(v) < 0; }))
                    || plan.changed !== !!(plan.added.length || plan.removed.length)
                    || typeof result.confirm_token !== 'string' || !/^[A-Za-z0-9_-]{32}$/.test(result.confirm_token)
                    || !Number.isInteger(result.confirm_expires) || result.confirm_expires <= 0) { throw Error(pvetkGettext('Reviewed SR-IOV plan is stale or does not match the selection.')); }
                S.setLoadingSafe(panel, false);
                if (!plan.changed) { finish(generation); S.msgAlert(pvetkGettext('VM SR-IOV'), pvetkGettext('No configuration changes are required.')); return; }
                body.confirm_token = result.confirm_token;
                var answered = false;
                S.msgConfirm(pvetkGettext('Apply VM SR-IOV assignment?'), planHtml(plan), function (choice) {
                    if (answered || !alive(generation)) { return; } answered = true;
                    if (choice !== 'yes') { finish(generation); return; }
                    if (!reviewed()) { fail(generation, Error(pvetkGettext('Reviewed SR-IOV plan is stale or does not match the selection.'))); return; }
                    invalidate(pvetkGettext('Operation in progress.')); update(); S.setLoadingSafe(panel, true);
                    S.api.post(node, base + '/apply', body).then(function (reply) {
                        if (!alive(generation)) { return; }
                        panel.sriovPollCancel = S.pollJob(node, reply.data && reply.data.id, function (job) {
                            if (!alive(generation)) { return; }
                            if (job.state !== 'success') { fail(generation, Error(job.error || pvetkGettext('Unknown error'))); return; }
                            finish(generation); reload(); S.msgAlert(pvetkGettext('VM SR-IOV'), pvetkGettext('Virtual Function assignment updated.'));
                        }, function (error) { fail(generation, error); });
                    }).catch(function (error) { fail(generation, error); });
                });
            }).catch(function (error) { fail(generation, error); });
        }
        adapter.on('change', function (field, value) { selectAdapter(adapters.findRecord('pf_pci', value, 0, false, true, true)); });
        vfs.on('update', function () { if (!loadingRows && adapter.getValue()) { pending[adapter.getValue()] = selectedVfs(vfs); } update(); });
        panel.on('afterrender', function () { reload(); panel.sriovStatusTask = Ext.TaskManager.start({ run: update, interval: 1000 }); });
        panel.on('destroy', function () { state.generation++; if (panel.sriovPollCancel) { panel.sriovPollCancel(); } if (panel.sriovStatusTask) { Ext.TaskManager.stop(panel.sriovStatusTask); } });
        panel.vmSriov = { state: state, grid: grid, scope: scope, adapter: adapter, apply: applySelection, reload: reload, update: update, validState: validState };
        update(); return panel;
    }
    S.views.vmsriov = { itemId: 'sriov-vm-settings', text: 'SR-IOV', iconCls: 'fa fa-sitemap', factory: factory };
})();
