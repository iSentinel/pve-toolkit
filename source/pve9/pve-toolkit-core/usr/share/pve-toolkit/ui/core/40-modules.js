/* PVE Toolkit Core: register the modules and load their scripts. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    S.registerModule = function (meta) {
        if (!meta || !meta.id || typeof meta.makeConfig !== 'function') { return; }
        if (!S.modules[meta.id]) { S.order.push(meta.id); }
        S.modules[meta.id] = meta;
        S.order.sort(function (left, right) {
            return S.number((S.modules[left] || {}).order) -
                S.number((S.modules[right] || {}).order);
        });
    };
    S.loadScriptOnce = function (id, url, ok, fail, integrity) {
        var existing = document.getElementById(id), script = existing, timer;
        // A single tab can only use one implementation of a global module.
        if (integrity && existing && existing.integrity !== integrity) {
            fail();
            return;
        }
        if (existing && existing.getAttribute('data-loaded') === '1') { ok(); return; }
        if (!script) {
            script = document.createElement('script');
            if (integrity) {
                if (!('integrity' in script)) { fail(); return; }
                script.integrity = integrity;
            }
            script.id = id; script.src = url; script.async = false;
        }
        function cleanup() {
            window.clearTimeout(timer);
            script.removeEventListener('load', loaded); script.removeEventListener('error', failed);
        }
        function loaded() { cleanup(); script.setAttribute('data-loaded', '1'); ok(); }
        function failed() {
            cleanup();
            if (script.parentNode) { script.parentNode.removeChild(script); }
            if (fail) { fail(PVEToolkitI18n.format('Unable to load {0}. Check the connection to the node and try again.', [url])); }
        }
        script.addEventListener('load', loaded, {once:true});
        script.addEventListener('error', failed, {once:true});
        timer = window.setTimeout(failed, 30000);
        if (!existing) { document.head.appendChild(script); }
    };
    // Per-operation queue. Completion order never changes the input/result mapping.
    S.mapLimit = function (items, worker, finish, alive) {
        var next = 0, active = 0, complete = 0, results = [], pumping = false;
        function pump() {
            if (pumping || (alive && !alive())) { return; }
            pumping = true;
            while (active < 4 && next < items.length && (!alive || alive())) {
                (function (index) {
                    var settled = false; active += 1;
                    worker(items[index], function (result) {
                        if (settled) { return; } settled = true;
                        results[index] = result; active -= 1; complete += 1;
                        if (complete === items.length) { if (!alive || alive()) { finish(results); } }
                        else { pump(); }
                    });
                }(next++));
            }
            pumping = false;
        }
        if (!items.length) { finish([]); return; }
        pump();
    };
    S.ensureModuleReady = function (meta, row, ok, fail) {
        if (!meta.asset || !meta.ready || meta.ready()) { ok(S.modules[meta.id] || meta); return; }
        S.loadScriptOnce('pve-toolkit-module-' + meta.id, meta.asset + '?ver=' + encodeURIComponent((row && row.version) || ''), function () {
            var loaded = S.modules[meta.id] || meta;
            if (loaded.ready && !loaded.ready()) { if (fail) { fail(PVEToolkitI18n.format('{0} was loaded but did not start.', [meta.title])); } return; }
            ok(loaded);
        }, fail);
    };
    S.registerModule({
        id:'initiator', title: pvetkGettext('Storage inventory'), iconCls:'fa fa-exchange', order:10,
        description:'Read-only native SAN observation. Use native PVE views for management.',
        asset:'/pve2/js/pve-toolkit-storage.js',
        ready:function(){ return !!Ext.ClassManager.get('PVE.PVEToolkitStorage.NativeSan'); },
        makeConfig:function(node){
            if(!this.ready()){ throw new Error('Storage inventory UI asset is not loaded.'); }
            return {xtype:'pveToolkitNativeSan',nodename:node};
        }
    });

    S.registerModule({
        id:'timesync', title: pvetkGettext('Time Sync'), iconCls:'fa fa-clock-o', order:40,
        description:'Host Chrony, VMClock, KVM PTP and hardware PHC management.',
        asset:'/pve2/js/pve-toolkit-pve-timesync.js',
        ready:function(){
            return !!(window.PVEToolkitTimeSync && window.PVEToolkitTimeSync.views &&
                window.PVEToolkitTimeSync.views.overview && window.PVEToolkitTimeSync.views.host &&
                window.PVEToolkitTimeSync.views.vms);
        },
        makeConfig:function(node){
            if(!this.ready()){throw new Error('Time Sync UI asset is not loaded.');}
            function tab(key){
                var view=window.PVEToolkitTimeSync.views[key],cfg=view.factory(node);
                cfg.title=view.text;cfg.iconCls=view.iconCls;cfg.itemId='suite-'+view.itemId;return cfg;
            }
            return {xtype:'tabpanel',border:false,activeTab:0,items:[tab('overview'),tab('host'),tab('vms')]};
        }
    });
}());
