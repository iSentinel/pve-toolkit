/* PVE Toolkit Core: cards that load a module or a script when they are opened. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    S.alertRowsHtml = function (alerts, limit) {
        var rows=[];
        Ext.Array.each((alerts || []).slice(0, limit || 8), function(a){
            rows.push('<tr><td>'+S.badge(a.severity,a.severity)+'</td><td>'+S.escape(a.message)+'</td><td>'+S.escape(a.resource)+'</td><td>'+S.escape(a.value)+'</td></tr>');
        });
        if(!rows.length){rows.push('<tr><td colspan="4"><span class="pvetk-suite-muted">No active suite/resource alerts.</span></td></tr>');}
        return rows.join('');
    };
    S.moduleCell = function (row, id) {
        var mod = (row.modules || {})[id], observation = S.moduleObservation(row, id);
        if (observation.state !== 'Healthy') { return S.stateHtml(observation.state === 'Absent' ? 'muted' : 'warning', pvetkGettext(observation.state) + ': ' + observation.reason); }
        return S.stateHtml('success', mod.version || pvetkGettext('Healthy'));
    };

    Ext.define('PVEToolkit.ModuleCard', {
        extend:'Ext.panel.Panel', alias:'widget.pveToolkitModuleCard', border:false, layout:'fit',
        initComponent:function(){
            var me=this; me.items=[{xtype:'component',padding:20,html:S.statusHtml('loading','Checking module availability...')}];
            me.listeners={afterrender:function(){me.loadModule();}}; Ext.panel.Panel.prototype.initComponent.call(me);
        },
        loadModule:function(){
            var me=this, meta=S.modules[me.moduleId]; if(!meta){return;} me.setLoading(pvetkGettext('Checking PVE Toolkit module...'));
            S.loadInventory(me.nodename,function(map){
                if(!S.alive(me)){return;} me.setLoading(false); var row=map[me.moduleId]; me.removeAll(true);
                if(!row || !row.installed || row.ready === false){me.add({xtype:'component',padding:20,html:S.statusHtml('warning',((row && row.readiness_reason) || PVEToolkitI18n.format('{0} is not installed', [meta.title]))+' · '+pvetkGettext('Node')+': '+me.nodename)});return;}
                S.ensureModuleReady(meta,row,function(loaded){if(!S.alive(me)){return;}S.addModuleView(me,function(){return loaded.makeConfig(me.nodename);},meta.title);},function(message){if(S.alive(me)){me.add({xtype:'component',padding:20,html:S.statusHtml('error',message||('Unable to load '+meta.title+' UI.'))});}});
            },function(resp){if(S.alive(me)){me.setLoading(false);me.removeAll(true);me.add({xtype:'component',padding:20,html:S.statusHtml('error',(resp&&resp.htmlStatus)||'Suite API unavailable on this node.')});}});
        }
    });

    Ext.define('PVEToolkit.LazyAssetCard', {
        extend:'Ext.panel.Panel', alias:'widget.pveToolkitLazyAssetCard', border:false, layout:'fit',
        initComponent:function(){
            var me=this;
            me.items=[{xtype:'component',padding:20,html:S.statusHtml('loading',PVEToolkitI18n.format('Loading {0}...',[me.assetTitle||'PVE Toolkit']))}];
            me.listeners={afterrender:function(){me.loadAsset();}};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        assetReady:function(){var me=this;return !!(me.targetClass && Ext.ClassManager.get(me.targetClass));},
        loadAsset:function(){
            var me=this;
            if(me.assetReady()){me.mountAsset();return;}
            me.setLoading(PVEToolkitI18n.format('Loading {0}...',[me.assetTitle||'PVE Toolkit']));
            S.loadScriptOnce(me.scriptId,me.asset+'?ver='+encodeURIComponent(S.version),function(){
                if(!S.alive(me)){return;}
                if(!me.assetReady()){me.showAssetError(PVEToolkitI18n.format('{0} was loaded but did not start.',[me.assetTitle||'PVE Toolkit']));return;}
                me.mountAsset();
            },function(message){if(S.alive(me)){me.showAssetError(message||PVEToolkitI18n.format('Unable to load {0}.',[me.assetTitle||'PVE Toolkit']));}});
        },
        showAssetError:function(message){
            var me=this;me.setLoading(false);me.removeAll(true);
            me.add({xtype:'component',padding:20,html:S.statusHtml('error',message)});
        },
        mountAsset:function(){
            var me=this;me.setLoading(false);me.removeAll(true);
            try{me.add({xtype:me.targetXtype,nodename:me.nodename});}
            catch(error){me.showAssetError(PVEToolkitI18n.format('Unable to open {0}: {1}',[me.assetTitle||'PVE Toolkit',error.message]));}
        }
    });
}());
