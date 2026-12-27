/* Node-local chrony configuration with fresh native permission observations. */
(function () {
    'use strict';
    function tr(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    function fmt(message, values) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.format(message, values) : tr(message).replace(/\{(\d+)\}/g, function (_, i) { return String(values[i]); }); }
    var P = window.PVEToolkitTimeSync;
    function sourcesOf(value) { return String(value || '').split(/[\s,]+/).map(function (v) { return v.trim(); }).filter(Boolean); }
    function validSources(values) {
        return Array.isArray(values) && values.length <= 16 && new Set(values).size === values.length
            && values.every(value => typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,252}$/.test(value));
    }
    function statusHtml(data) {
        var health = data.source_health || {}, unknown = tr('Unknown');
        var count = Number.isSafeInteger(health.total) && health.total >= 0 && Number.isSafeInteger(health.usable)
            && health.usable >= 0 && health.usable <= health.total ? health.usable + '/' + health.total : unknown;
        var selected = typeof health.selected === 'string' && health.selected.length ? health.selected : unknown;
        var metrics = [['Selected source', selected], ['Reported usable sources', count],
            ['Chrony active', data.chrony_active === true ? tr('Yes') : data.chrony_active === false ? tr('No') : unknown]];
        return P.missingHtml(data) + '<div class="pvt-workspace-metrics">' + metrics.map(row => '<div class="pvt-workspace-metric"><span>'
            + P.escape(tr(row[0])) + '</span><strong>' + P.escape(row[1]) + '</strong></div>').join('') + '</div>'
            + '<details><summary>' + P.escape(tr('Clock diagnostics')) + '</summary><b>chronyc tracking</b><pre>'
            + P.escape(typeof data.tracking === 'string' ? data.tracking : unknown) + '</pre><b>chronyc sources</b><pre>'
            + P.escape(typeof data.sources_text === 'string' ? data.sources_text : unknown) + '</pre></details>';
    }
    function factory(node) {
        var panel, state = {generation: 0, busy: false, sampled: null, allowed: false, supported: false, loaded: false, dirty: false, note: ''};
        var sources = Ext.create('Ext.form.field.TextArea', {fieldLabel: tr('Managed NTP sources'), labelWidth: 170, anchor: '100%', height: 100, emptyText: '192.0.2.10\ntime.example.net'});
        var prefer = Ext.create('Ext.form.field.ComboBox', {fieldLabel: tr('Prefer first source'), labelWidth: 170, editable: false, forceSelection: true, queryMode: 'local', store: [['yes', tr('Yes')], ['no', tr('No')]], emptyText: tr('Choose explicitly')});
        var note = Ext.create('Ext.Component', {padding: 8, ariaRole: 'status', ariaAttributes: {'aria-live': 'polite', 'aria-atomic': 'true'}});
        var status = Ext.create('Ext.panel.Panel', {border: false, bodyPadding: 8, html: ''});
        var apply = Ext.create('Ext.button.Button', {text: tr('Apply and restart chrony'), iconCls: 'fa fa-save', disabled: true, handler: applyConfig});
        var refresh = Ext.create('Ext.button.Button', {text: tr('Refresh'), iconCls: 'fa fa-refresh', handler: reload});
        panel = Ext.create('Ext.panel.Panel', {border: false, bodyPadding: 10, layout: 'anchor', scrollable: true,
            tbar: {enableOverflow: true, items: [refresh, apply]}, items: [note,
                {xtype: 'component', padding: '0 0 10 0', html: P.escape(tr('Configure only the Toolkit-managed chrony sources. Existing Proxmox sources are retained. Applying changes restarts chrony.'))}, sources, prefer, status]});
        panel.hostClock = {state: state, sources: sources, prefer: prefer, note: note, status: status, apply: apply, refresh: refresh, reload: reload, update: update};
        function live(generation) { return !panel.destroyed && generation === state.generation; }
        function fresh() { return state.sampled !== null && performance.now() - state.sampled < 15000; }
        function canApply() { return !state.busy && state.allowed && state.supported && state.loaded && fresh() && validSources(sourcesOf(sources.getValue()))
                && ['yes', 'no'].indexOf(prefer.getValue()) >= 0; }
        function update() {
            if (panel.destroyed) { return; }
            apply.setDisabled(!canApply()); refresh.setDisabled(state.busy);
            sources.setDisabled(state.busy || !state.allowed || !state.supported); prefer.setDisabled(state.busy || !state.allowed || !state.supported);
            var reason = state.note;
            if (!state.busy && state.loaded && !fresh()) { reason = tr('Host clock observation is stale. Refresh before applying changes.'); }
            note.update(P.escape(tr('Node') + ': ' + node + ' · ' + reason));
        }
        function busy(value) { state.busy = value; panel.setLoading(value ? tr('Checking host clock and permissions...') : false); update(); }
        function reload() {
            if (panel.destroyed || state.busy) { return; }
            var generation = ++state.generation, config = null, permission = null, failed = false, settled = false, configAt = null, permissionAt = null;
            state.sampled = null; state.allowed = false; state.supported = false; state.loaded = false;
            status.update(''); state.note = tr('Checking host clock and permissions...'); busy(true);
            function complete() {
                if (!live(generation) || settled || !config || !permission) { return; }
                settled = true; state.allowed = permission.privileges['Sys.Modify'] === true;
                state.supported = config.dropin_supported === true; state.loaded = true; state.sampled = Math.min(configAt, permissionAt);
                if (!state.dirty) { sources.suspendEvents(); sources.setValue(config.managed_sources.join('\n')); sources.resumeEvents(); prefer.suspendEvents(); prefer.setValue(null); prefer.resumeEvents(); }
                status.update(statusHtml(config));
                state.note = !state.supported ? tr('Chrony confdir is unavailable. Enable it before applying managed sources.')
                    : !state.allowed ? tr('Applying sources requires Sys.Modify on this node.') : tr('Host clock and node permissions checked.');
                busy(false);
            }
            function unavailable(error) {
                if (!live(generation) || failed || settled) { return; }
                failed = true; settled = true; state.sampled = null; state.allowed = false; state.loaded = false;
                state.note = tr('Host clock or node permissions unavailable. Refresh to retry.') + ' ' + String(error && error.message || error || '');
                busy(false);
            }
            var suite = window.PVEToolkit;
            if (!suite || !suite.api || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$/.test(node) || node === 'localhost') { unavailable(tr('Choose an explicit node.')); return; }
            var permissionDone = false;
            suite.api(node, 'node-capabilities', 'GET', {}, function (data) {
                if (!live(generation) || settled || permissionDone) { return; } permissionDone = true;
                if (!data || data.node !== node || data.schema !== 1 || data.scope !== 'selected-node' || data.read_only !== true || data.execution_rechecks_permissions !== true || !data.privileges || data.privileges['Sys.Audit'] !== true || typeof data.privileges['Sys.Modify'] !== 'boolean') { unavailable(tr('Invalid node permission observation.')); return; }
                permission = data; permissionAt = performance.now(); complete();
            }, function (error) { if (!permissionDone) { permissionDone = true; unavailable(suite.apiErrorMessage ? suite.apiErrorMessage(error, tr('Permission check failed')) : error); } }, 20000);
            P.api.get(node, '/host').then(function (result) {
                if (!live(generation) || settled) { return; }
                var data = result && result.data;
                if (!data || data.node !== node || !validSources(data.managed_sources) || typeof data.dropin_supported !== 'boolean') { unavailable(tr('Invalid host clock response.')); return; }
                config = data; configAt = performance.now(); complete();
            }).catch(unavailable);
        }
        function applyConfig() {
            if (!canApply()) { update(); return; }
            var generation = state.generation, values = {sources: sourcesOf(sources.getValue()), prefer_first: prefer.getValue() === 'yes'}, serialized = JSON.stringify(values);
            Ext.Msg.confirm(tr('Apply host time sources'), P.escape(fmt('Restart chrony on node {0} and apply sources: {1}; prefer first: {2}?', [node, values.sources.join(', ') || tr('None'), values.prefer_first ? tr('Yes') : tr('No')])), function (answer) {
                if (answer !== 'yes' || !live(generation) || !canApply() || JSON.stringify({sources: sourcesOf(sources.getValue()), prefer_first: prefer.getValue() === 'yes'}) !== serialized) { update(); return; }
                state.sampled = null; state.allowed = false; state.loaded = false; state.note = tr('Applying host time sources...'); busy(true);
                P.api.post(node, '/host/configure', values).then(function () {
                    if (!live(generation)) { return; }
                    state.dirty = false; state.busy = false; panel.setLoading(false); reload();
                }).catch(function (error) {
                    if (!live(generation)) { return; }
                    status.update(''); state.note = tr('Apply result is unverified. Refresh and review the host before applying again.') + ' ' + String(error && error.message || error || ''); busy(false);
                });
            });
        }
        sources.on('change', function () { state.dirty = true; update(); }); prefer.on('change', function () { state.dirty = true; update(); });
        panel.on('afterrender', function () { reload(); panel.hostClockTimer = Ext.TaskManager.start({run: update, interval: 1000}); });
        panel.on('beforedestroy', function () { state.generation += 1; if (panel.hostClockTimer) { Ext.TaskManager.stop(panel.hostClockTimer); } });
        update(); return panel;
    }
    P.views.host = {itemId: 'pvetk-timesync-host', text: tr('Host Clock'), iconCls: 'fa fa-server', factory: factory};
})();
