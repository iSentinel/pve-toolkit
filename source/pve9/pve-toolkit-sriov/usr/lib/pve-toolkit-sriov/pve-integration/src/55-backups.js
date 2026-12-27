/* Reviewed restoration of retained host configuration snapshots. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.SRIOV;
    function encode(value) { return Ext.String.htmlEncode(String(value === undefined ? '' : value)); }
    function factory(node) {
        var state = {generation: 0, busy: false, loaded: false, sampled: 0, allowed: false};
        var observer = null, timer;
        var store = Ext.create('Ext.data.Store', {fields: ['id', 'created_at', 'reason', 'actor'], sorters: [{property: 'created_at', direction: 'DESC'}]});
        var context = Ext.create('Ext.Component', {padding: 10, ariaRole: 'status', autoEl: {tag: 'div', role: 'status', 'aria-live': 'polite'}});
        var grid = Ext.create('Ext.grid.Panel', {border: false, store: store, flex: 1,
            viewConfig: {emptyText: pvetkGettext('No retained backups'), deferEmptyText: false},
            columns: [
                {text: pvetkGettext('Created'), dataIndex: 'created_at', width: 220, renderer: function (value) { return encode(S.localTime(value)); }},
                {text: pvetkGettext('Reason'), dataIndex: 'reason', width: 270, renderer: function (value) { return encode(S.operationName(value)); }},
                {text: pvetkGettext('User'), dataIndex: 'actor', width: 160, cellWrap: true, renderer: encode},
                {text: pvetkGettext('Backup ID'), dataIndex: 'id', flex: 1, minWidth: 250, renderer: encode}
            ]});
        var panel = Ext.create('Ext.panel.Panel', {border: false, layout: {type: 'vbox', align: 'stretch'}, items: [context,grid],
            tbar: {enableOverflow: true, items: [
                {text: pvetkGettext('Reload'), itemId: 'reload', iconCls: 'fa fa-refresh', handler: reload},
                {text: pvetkGettext('Restore selected'), itemId: 'restore', disabled: true, iconCls: 'fa fa-undo', handler: restore}
            ]}});
        var note = S.readNote(grid);
        function live(generation) { return !panel.destroyed && generation === state.generation; }
        function fresh() { return state.loaded && performance.now() - state.sampled < S.reviewWindowMs; }
        function selected() { return grid.getSelectionModel().getSelection()[0]; }
        function update(message) {
            if (panel.destroyed) { return; }
            panel.down('#reload').setDisabled(state.busy);
            panel.down('#restore').setDisabled(state.busy || !fresh() || !state.allowed || !selected());
            grid.setDisabled(state.busy);
            context.update('<b>' + encode(pvetkGettext('Node')) + ': ' + encode(node) + '</b> · '
                + encode(message || (state.busy ? pvetkGettext('Operation in progress') : fresh() ? pvetkGettext('Fresh readiness') : pvetkGettext('Reload required')))
                + (state.recovery ? '<br>' + encode(pvetkGettext('Manual recovery is required. Review retained original files and recovery status before restoring. Restoration does not reboot the node.')) : '')); 
        }
        function invalidate(error) {
            state.loaded = false; state.allowed = false; state.busy = false;
            update(pvetkGettext('Check Jobs and reload before another action'));
            S.msgAlert(pvetkGettext('Restore SR-IOV configuration'), node + ': ' + S.errorText(error));
        }
        function envelope(data) {
            return data && data.schema === 1 && data.node === node && data.read_only === true
                && data.execution_rechecks_permissions === true && data.actions && typeof data.actions.restore === 'boolean';
        }
        function validScope(scope,id) {
            return scope && scope.backup_id === id && /^[a-f0-9]{64}$/.test(scope.snapshot_sha256 || '')
                && /^[a-f0-9]{64}$/.test(scope.current_sha256 || '') && typeof scope.config_restore === 'boolean'
                && typeof scope.reboot_required === 'boolean' && Array.isArray(scope.files)
                && scope.files.every(function (p) { return ['/etc/default/grub', '/etc/kernel/cmdline', '/etc/modules'].indexOf(p) >= 0; });
        }
        function reload() {
            if (panel.destroyed || state.busy) { return; }
            var generation = ++state.generation, started = performance.now();
            state.loaded = false; state.allowed = false; state.busy = true; update(); note.loading();
            S.api.get(node, '/backups/readiness').then(function (result) {
                if (!live(generation)) { return; }
                var data = result.data, ids = {};
                if (!envelope(data) || typeof data.recovery_required !== 'boolean' || !Array.isArray(data.rows)
                    || data.rows.some(function (row) {
                        if (!row || !/^[0-9TZabcdefghijklmnopqrstuvwxyz-]+$/.test(row.id || '') || ids[row.id]
                            || ['created_at','reason','actor'].some(function (key) { return typeof row[key] !== 'string'; })) { return true; }
                        ids[row.id] = true; return false;
                    })) { throw new Error(pvetkGettext('Invalid readiness response')); }
                store.loadData(data.rows); state.loaded = true; state.sampled = started; state.allowed = data.actions.restore;
                state.recovery = data.recovery_required; note.loaded();
            }).catch(function (error) { if (live(generation)) { store.removeAll(); note.failed(error); } })
                .finally(function () { if (live(generation)) { state.busy = false; update(); } });
        }
        function restore() {
            var record = selected();
            if (panel.destroyed || state.busy || !fresh() || !state.allowed || !record) { update(); return; }
            var id = record.get('id'), generation = state.generation, started = performance.now(), scope;
            state.busy = true; update();
            S.api.get(node, '/backups/readiness/' + encodeURIComponent(id)).then(function (result) {
                if (!live(generation)) { return; }
                var data = result.data;
                if (!envelope(data) || data.actions.restore !== true || !validScope(data.scope,id) || !fresh()) {
                    throw new Error(pvetkGettext('State changed. Reload and review a new plan.'));
                }
                scope = data.scope;
                return S.api.post(node, '/backups/restore/plan', {backup_id: id});
            }).then(function (planned) {
                if (!live(generation) || !scope) { return; }
                if (!planned || planned.node !== node || planned.schema !== 1 || !fresh()
                    || performance.now() - started >= S.reviewWindowMs || !S.sameData(planned.data, scope)
                    || !/^[A-Za-z0-9_-]{32}$/.test(planned.confirm_token || '') || !Number.isInteger(planned.confirm_expires)
                    || planned.confirm_expires <= Date.now()/1000) { throw new Error(pvetkGettext('State changed. Reload and review a new plan.')); }
                var answered = false;
                S.msgConfirm(pvetkGettext('Restore SR-IOV configuration'), '<b>' + encode(pvetkGettext('Node')) + ': ' + encode(node)
                    + '</b><br>' + encode(pvetkGettext('Backup ID')) + ': ' + encode(id) + '<br>' + scope.files.map(encode).join('<br>')
                    + '<br>' + encode(pvetkGettext('Replaces saved SR-IOV and boot configuration. Bootloader and initramfs may be rebuilt. Review the result before rebooting. Original files are retained for rollback on failure.')),
                    function (answer) {
                        if (answered) { return; } answered = true;
                        if (!live(generation)) { return; }
                        if (answer !== 'yes') { state.busy = false; update(); return; }
                        if (!fresh() || performance.now()-started >= S.reviewWindowMs || planned.confirm_expires <= Date.now()/1000
                            || !selected() || selected().get('id') !== id) {
                            invalidate(new Error(pvetkGettext('State changed. Reload and review a new plan.'))); return;
                        }
                        S.api.post(node, '/backups/restore/apply', {backup_id: id, confirm_token: planned.confirm_token}).then(function (result) {
                            if (!live(generation)) { return; }
                            var job = result.data;
                            if (!job || !/^[a-f0-9]{32}$/.test(job.id || '')) { throw new Error(pvetkGettext('Invalid task response')); }
                            observer = S.pollJob(node, job.id, function (finished) {
                                if (!live(generation)) { return; } observer = null;
                                if (finished.state !== 'success' || finished.result && finished.result.ok === false) {
                                    invalidate(new Error(finished.error || pvetkGettext('Host operation failed'))); return;
                                }
                                state.busy = false; reload();
                                S.msgAlert(pvetkGettext('Restore SR-IOV configuration'), node + ': ' + pvetkGettext('Completed. Review reboot requirements in readiness.'));
                            }, function (error) { if (live(generation)) { observer = null; invalidate(error); } });
                        }).catch(function (error) { if (live(generation)) { invalidate(error); } });
                    });
            }).catch(function (error) { if (live(generation)) { invalidate(error); } });
        }
        grid.getSelectionModel().on('selectionchange', function () { update(); });
        panel.on('afterrender', function () { reload(); timer = Ext.TaskManager.start({interval:1000,run:function () { update(); }}); });
        panel.on('destroy', function () { state.generation++; if(timer)Ext.TaskManager.stop(timer); if(observer)observer(); });
        panel.backups = {state:state,store:store,grid:grid,reload:reload,restore:restore,update:update};
        return panel;
    }
    S.views.backups = {itemId:'sriov-backups',text:pvetkGettext('Backups / Rollback'),iconCls:'fa fa-history',factory:factory};
}());
