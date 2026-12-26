/* PVE Toolkit diagnostics UI — lazy-loaded by Core. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    function gettext(text){return window.PVEToolkitI18n?window.PVEToolkitI18n.translate(text):window.gettext(text);}
    if (!S) { return; }

    // Current diagnostic observations only; never synchronize browser-derived state.
    Ext.define('PVEToolkit.Alerts', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitAlerts',
        border: false, layout: 'border',
        initComponent: function() {
            var me = this;
            me.allAlerts = [];
            me.store = Ext.create('Ext.data.Store', {
                fields: ['severity', 'source', 'resource', 'message', 'value']
            });
            me.summary = Ext.create('Ext.Component', {
                region: 'north', height: 95, padding: 12, scrollable: true,
                autoEl: {tag: 'div', 'aria-live': 'polite'}, html: ''
            });
            me.search = Ext.create('Ext.form.field.Text', {
                emptyText: gettext('Search observations...'), width: 220,
                enableKeyEvents: true, listeners: {keyup: function() { me.applyFilters(); }}
            });
            me.severity = Ext.create('Ext.form.field.ComboBox', {
                width: 190, editable: false, queryMode: 'local', valueField: 'value',
                displayField: 'text', value: 'all', store: {fields: ['value', 'text'], data: [
                    {value: 'all', text: gettext('All severity')},
                    {value: 'critical', text: gettext('Critical')},
                    {value: 'warning', text: gettext('Warning')},
                    {value: 'info', text: gettext('Info')}]},
                listeners: {change: function() { me.applyFilters(); }}
            });
            var render = function(value) { return S.escape(value === null || value === undefined ? '' : value); };
            var translated = function(value) { return render(gettext(value)); };
            me.grid = Ext.create('Ext.grid.Panel', {
                region: 'center', store: me.store,
                viewConfig: {deferEmptyText: false, enableTextSelection: true,
                    emptyText: gettext('No observations in this view. This does not establish cluster health.')},
                columns: [{text: gettext('Severity'), dataIndex: 'severity', width: 150, renderer: translated},
                    {text: gettext('Source'), dataIndex: 'source', width: 150, renderer: translated},
                    {text: gettext('Resource'), dataIndex: 'resource', flex: 1, cellWrap: true, renderer: render},
                    {text: gettext('Message'), dataIndex: 'message', flex: 2, cellWrap: true, renderer: translated},
                    {text: gettext('Value'), dataIndex: 'value', width: 125, renderer: translated}]
            });
            me.tbar = [{text: gettext('Refresh'), iconCls: 'fa fa-refresh',
                handler: function() { me.reload(); }}, me.search, me.severity];
            me.items = [me.summary, me.grid];
            me.listeners = {afterrender: function() { me.reload(); },
                beforedestroy: function() { me.alertRequest = (me.alertRequest || 0) + 1; }};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        applyFilters: function() {
            var query = String(this.search.getValue() || '').toLowerCase();
            var severity = this.severity.getValue();
            this.store.loadData(this.allAlerts.filter(function(row) {
                var text = [row.source, row.resource, row.message, row.value].join(' ').toLowerCase();
                return (!query || text.indexOf(query) >= 0) &&
                    (severity === 'all' || row.severity === severity);
            }), false);
        },
        reload: function() {
            var me = this, request = me.alertRequest = (me.alertRequest || 0) + 1;
            me.shown = me.shown || S.staleTimer(me, function() {
                me.summary.update(S.statusHtml('warning', S.staleText()));
            });
            me.shown(false);
            me.allAlerts = [];
            me.store.removeAll();
            me.grid.setLoading(true);
            me.summary.update(S.statusHtml('loading', gettext('Evaluating visible cluster observations...')));
            function current() { return S.alive(me) && request === me.alertRequest; }
            function failed(response) {
                if (!current()) { return; }
                me.grid.setLoading(false);
                me.summary.update(S.statusHtml('warning', gettext('Observation unavailable. Cluster health is unknown.') +
                    (response ? ' ' + S.failure(response, '').text : '')));
            }
            S.loadSnapshot(function(snapshot) {
                if (!current()) { return; }
                if (!snapshot || !Array.isArray(snapshot.alerts) ||
                    !snapshot.alerts.every(function(row) { return row && typeof row === 'object'; })) {
                    failed(); return;
                }
                me.allAlerts = snapshot.alerts;
                me.applyFilters();
                me.grid.setLoading(false);
                me.shown(true);
                me.summary.update(S.statusHtml('info', gettext(snapshot.complete === true ?
                    'Current observations within available API visibility; no history is written.' :
                    'Incomplete observation; no history is written. Missing entries do not establish health.')));
            }, failed);
        }
    });

    S.doctorNodeCache = S.doctorNodeCache || {};
    S.loadDoctorNode = S.loadDoctorNode || function(node, force, success, failure) {
        var now=Date.now(),entry=S.doctorNodeCache[node]||{waiters:[]};
        S.doctorNodeCache[node]=entry;
        if(!force&&entry.data&&now-(entry.ts||0)<5000){Ext.defer(function(){success(entry.data);},1);return;}
        entry.waiters.push({success:success,failure:failure});
        if(entry.loading){return;}
        entry.loading=true;
        S.api(node,'doctor','GET',{},function(data){
            var waiters=entry.waiters.splice(0);entry.loading=false;entry.data=data;entry.ts=Date.now();
            Ext.Array.each(waiters,function(waiter){waiter.success(data);});
        },function(response){
            var waiters=entry.waiters.splice(0);entry.loading=false;entry.data=null;entry.ts=0;
            Ext.Array.each(waiters,function(waiter){waiter.failure(response);});
        });
    };

    /* Exact-target native preview; consent is never carried across state changes. */
    Ext.define('PVEToolkit.MaintenanceWindow', {
        extend:'Ext.window.Window',modal:true,width:880,height:620,layout:{type:'vbox',align:'stretch'},bodyPadding:10,
        initComponent:function(){
            var me=this,size=Ext.getBody().getViewSize();me.width=Math.min(me.width,size.width-32);me.height=Math.min(me.height,size.height-40);
            me.generation=0;me.busy=false;me.previewData=null;me.sampled=null;
            me.form=Ext.create('Ext.form.Panel',{border:false,bodyPadding:0,defaults:{labelWidth:150,anchor:'100%'},items:me.targetFields});
            me.note=Ext.create('Ext.Component',{height:135,scrollable:true,ariaRole:'status',autoEl:{tag:'div','aria-live':'polite'},html:S.statusHtml('info',gettext('Select an exact target and check before applying.'))});
            me.store=Ext.create('Ext.data.Store',{fields:['node','target','kind','state','reason']});
            me.grid=Ext.create('Ext.grid.Panel',{flex:1,minHeight:90,store:me.store,viewConfig:{enableTextSelection:true,emptyText:gettext('Not checked'),deferEmptyText:false},columns:[
                {text:gettext('Node'),dataIndex:'node',width:150,renderer:S.escape},
                {text:gettext('Target'),dataIndex:'target',flex:2,cellWrap:true,renderer:function(v,m){m.tdAttr='data-qtip="'+S.escape(S.escape(v))+'"';return S.escape(v);}},
                {text:gettext('Status'),dataIndex:'state',width:150,renderer:function(v,m,r){return S.stateHtml(r.get('kind')||'info',v);}},
                {text:gettext('Reason'),dataIndex:'reason',flex:1,renderer:function(v,m){var text=S.diagnostic(v);m.tdAttr='data-qtip="'+S.escape(S.escape(text))+'"';return S.escape(text);}}]});
            me.consent=Ext.create('Ext.form.field.Checkbox',{boxLabel:me.consentText,value:false,disabled:true,margin:'10 0',listeners:{change:function(){me.updateGate();}}});
            me.checkBtn=Ext.create('Ext.button.Button',{text:gettext('Check prerequisites'),iconCls:'fa fa-refresh',handler:function(){me.loadPreview();}});
            me.applyBtn=Ext.create('Ext.button.Button',{text:me.applyText,iconCls:me.destructive?'fa fa-trash':'fa fa-check',cls:me.destructive?'pvetk-btn-danger':'',disabled:true,handler:function(){me.applyPreview();}});
            me.verifyBtn=Ext.create('Ext.button.Button',{text:gettext('Verify result'),disabled:true,hidden:!me.verifyAction,handler:function(){me.runOperation(true);}});
            me.buttons=[me.checkBtn,me.applyBtn,me.verifyBtn,{text:gettext('Close'),handler:function(){me.close();}}];
            me.items=[me.form,me.note,me.grid,me.consent];
            me.form.query('field').forEach(function(field){field.on('change',function(){me.invalidate();});});
            me.listeners={afterrender:function(){me.timer=window.setInterval(function(){me.updateGate();},500);if(me.initialLoad){me.initialPending=true;me.updateGate();me.initialLoad(me);}},beforedestroy:function(){me.generation++;window.clearInterval(me.timer);}};
            Ext.window.Window.prototype.initComponent.call(me);
        },
        invalidate:function(){var me=this;me.generation++;me.previewData=null;me.sampled=null;me.consent.setValue(false);me.consent.setDisabled(true);me.store.removeAll();me.verifyBtn.setDisabled(true);me.updateGate();me.note.update(S.statusHtml('info',gettext('Selection changed. Check and confirm the current target.')));},
        canModify:function(){var caps=Ext.state.Manager.get('GuiCap')||{};return !!(caps.nodes&&caps.nodes['Sys.Modify'])&&(!this.requireStorageAllocate||!!(caps.storage&&caps.storage['Datastore.Allocate']));},
        updateGate:function(){var me=this,modify=me.canModify(),fresh=me.sampled!==null&&performance.now()-me.sampled<=30000;
            me.applyBtn.setDisabled(!modify||me.busy||me.initialPending||!fresh||!me.previewData||me.previewData.eligible!==true||!me.consent.getValue());
            me.checkBtn.setDisabled(me.busy||me.initialPending);me.form.setDisabled(me.busy||me.initialPending);
            if(!fresh&&me.previewData){me.consent.setValue(false);me.consent.setDisabled(true);me.note.update(S.statusHtml('warning',gettext('Preview is stale. Check and confirm again.')));}
        },
        loadPreview:function(){var me=this;if(me.busy||me.initialPending||!me.form.getForm().isValid()){return;}me.invalidate();var generation=me.generation,values=me.form.getForm().getValues();me.busy=true;me.updateGate();me.grid.setLoading(gettext('Loading'));
            me.previewAction(values,function(data){if(!S.alive(me)||generation!==me.generation){return;}me.busy=false;me.grid.setLoading(false);
                if(!data||data.ok!==true||!/^[a-f0-9]{64}$/.test(data.fingerprint||'')){me.note.update(S.statusHtml('warning',data&&data.error||gettext('Preflight is unavailable. No changes were made.')));me.updateGate();return;}
                me.previewData=data;if(me.afterPreview){me.afterPreview(data);}me.previewValues=Ext.clone(values);me.sampled=performance.now();var display=me.describe(data);me.store.loadData(display.rows);
                me.note.update(S.statusHtml(data.eligible===true?'info':'warning',display.message));me.consent.setDisabled(data.eligible!==true);me.verifyBtn.setDisabled(!me.canModify()||!(data.pending_verification||data.retained));me.updateGate();
            },function(r){if(!S.alive(me)||generation!==me.generation){return;}me.busy=false;me.grid.setLoading(false);me.note.update(S.statusHtml('warning',S.apiErrorMessage(r,'Preflight failed')));me.updateGate();});
        },
        applyPreview:function(){this.updateGate();if(this.applyBtn.disabled){return;}this.runOperation(false);},
        runOperation:function(verify){var me=this;if(me.busy||!me.previewData||!me.canModify()||(verify&&me.verifyBtn.disabled)){return;}if(!verify){me.updateGate();if(me.applyBtn.disabled){return;}}
            var data=Ext.clone(me.previewData),values=Ext.clone(me.previewValues),generation=++me.generation;me.busy=true;me.sampled=null;me.consent.setValue(false);me.consent.setDisabled(true);me.verifyBtn.setDisabled(true);me.updateGate();
            (verify?me.verifyAction:me.mutationAction)(values,data,function(upid){if(!S.alive(me)||generation!==me.generation){return;}
                S.watchTask(me.taskNode(values),upid).then(function(){finish(true);},function(error){finish(false,error);});
            },function(error){finish(false,error);});
            function finish(ok,error){if(!S.alive(me)||generation!==me.generation){return;}me.busy=false;me.previewData=null;me.store.removeAll();me.note.update(S.statusHtml(ok?'success':'warning',ok?gettext('Task completed. Reload and check the resulting state.'):S.apiErrorMessage(error,error&&error.message||gettext('Task failed or verification is incomplete. Inspect the task and retained operation.'))));me.updateGate();if(me.afterOperation){me.afterOperation(ok);}if(me.initialLoad){me.initialPending=true;me.updateGate();me.initialLoad(me);} }
        }
    });
    S.maintenanceRead=function(node,route,params,ok,fail){
        var attempts=0;function read(){if(++attempts>3){fail({htmlStatus:'Preview remains pending; inspect the task and reload.'});return;}S.api(node,route,'GET',params,function(data){
            if(data&&data.pending&&data.upid){S.watchTask(node,data.upid,{quiet:true}).then(read,function(error){fail({htmlStatus:error.message});});}
            else ok(data);
        },fail);}read();
    };

    S.openSSHRepair=function(source,peer,after){
        var targets=[source,peer].map(function(node){return {node:node};});
        Ext.create('PVEToolkit.MaintenanceWindow',{title:gettext('Verified SSH repair'),
            targetFields:[{xtype:'combo',name:'target',fieldLabel:gettext('Repair node'),store:{fields:['node'],data:targets},valueField:'node',displayField:'node',queryMode:'local',editable:false,allowBlank:false,value:source}],
            consentText:gettext('I confirm publishing the verified local keys for this node.'),applyText:gettext('Repair SSH'),
            previewAction:function(v,ok,fail){S.api(v.target,'ssh-repair-preview','GET',{verifier:v.target===source?peer:source},ok,fail);},
            describe:function(d){return {message:gettext('Node')+': '+d.node+' → '+d.verifier+' · '+gettext('Host key')+': '+d.host_fingerprint+' · '+gettext('Authentication key')+': '+d.auth_fingerprint+' · '+gettext('Only existing local keys are published. Both SSH directions must pass; certificates and login policy are unchanged.'),rows:[{node:d.node,target:d.verifier,kind:d.pending_verification?'warning':'success',state:d.pending_verification?gettext('Verification required'):gettext('Ready'),reason:gettext('Native PVE identity and matching local private/public keys')}]};},
            mutationAction:function(v,d,ok,fail){S.api(v.target,'ssh-repair-repair','POST',{verifier:d.verifier,expected:d.fingerprint,confirmed:true},ok,fail);},
            verifyAction:function(v,d,ok,fail){S.api(v.target,'ssh-repair-verify','POST',{verifier:d.verifier},ok,fail);},taskNode:function(v){return v.target;},afterOperation:after
        }).show();
    };
    Ext.define('PVEToolkit.SSHTrust', {
        extend:'Ext.window.Window', title:gettext('SSH trust between PVE nodes'), width:850, height:430, modal:true,
        layout:{type:'vbox',align:'stretch'}, bodyPadding:10,
        initComponent:function(){
            var me=this; me.generation=0;me.loading=false;me.running=false;me.sampled=null;me.inventoryValid=false;me.checkTTL=60000;var size=Ext.getBody().getViewSize();me.width=Math.min(me.width,size.width-32);me.height=Math.min(me.height,size.height-40);
            me.note=Ext.create('Ext.Component',{height:100,scrollable:true,ariaRole:'status',autoEl:{tag:'div','aria-live':'polite'},html:S.statusHtml('info',gettext('Node')+': '+me.nodename+' · '+gettext('Directed check; reverse trust requires a separate check. No keys are edited.'))});
            me.store=Ext.create('Ext.data.Store',{fields:['peer','state','pin','reason','online','fingerprint'],sorters:['peer']});
            function column(label,key,flex){return {text:gettext(label),dataIndex:key,flex:flex||1,minWidth:key==='pin'?160:110,cellWrap:key==='reason',renderer:function(v,meta){var text=key==='peer'?String(v||''):gettext(String(v||'Unknown'));meta.tdAttr='data-qtip="'+S.escape(S.escape(text))+'"';return S.escape(text);}};}
            me.grid=Ext.create('Ext.grid.Panel',{flex:1,store:me.store,columns:[column('Peer','peer'),column('Status','state'),column('Native host-key pin','pin'),column('Reason','reason',3)],viewConfig:{emptyText:gettext('No peer nodes available.'),deferEmptyText:false,enableTextSelection:true},listeners:{selectionchange:function(){me.updateActions();}}});
            me.runBtn=Ext.create('Ext.button.Button',{text:gettext('Check SSH trust'),disabled:true,handler:function(){me.runCheck();}});
            me.refreshBtn=Ext.create('Ext.button.Button',{text:gettext('Refresh'),handler:function(){me.reload();}});
            me.guideBtn=Ext.create('Ext.button.Button',{text:gettext('Repair SSH trust guide'),disabled:true,handler:function(){me.repairGuide();}});
            me.repairBtn=Ext.create('Ext.button.Button',{text:gettext('Verified SSH repair'),disabled:true,handler:function(){var row=me.grid.getSelectionModel().getSelection()[0];if(row){S.openSSHRepair(me.nodename,row.get('peer'),function(){if(S.alive(me)){me.lastCheck=null;me.reload();}});}}});
            me.buttons=[me.refreshBtn,me.runBtn,me.repairBtn,me.guideBtn,{text:gettext('Close'),handler:function(){me.close();}}];me.items=[me.note,me.grid];
            me.listeners={afterrender:function(){me.reload();me.freshnessTimer=window.setInterval(function(){if(S.alive(me)){me.updateActions();}},1000);},beforedestroy:function(){me.generation++;window.clearInterval(me.freshnessTimer);}};
            Ext.window.Window.prototype.initComponent.call(me);
        },
        updateActions:function(){
            var me=this,row=me.grid.getSelectionModel().getSelection()[0],caps=Ext.state.Manager.get('GuiCap')||{},modify=!!(caps.nodes&&caps.nodes['Sys.Modify']);
            var age=me.sampled===null?null:Math.max(0,performance.now()-me.sampled),stale=age===null||age>15000;
            me.runBtn.setDisabled(me.loading||me.running||!modify||!row||!row.get('online')||stale);me.refreshBtn.setDisabled(me.running);me.repairBtn.setDisabled(me.loading||me.running||!modify||!row||!row.get('online')||stale);me.guideBtn.setDisabled(me.loading||me.running||!row);
            if(me.inventoryValid&&!me.loading&&!me.running){
                var text=gettext('Node')+': '+me.nodename+' · '+gettext('Directed check; reverse trust requires a separate check. No keys are edited.');
                text+=' · '+(stale?gettext('SSH inventory is stale. Refresh before checking.'):PVEToolkitI18n.format('Inventory age: {0} s',[Math.floor(age/1000)]));
                if(me.lastCheck){text+=' · '+PVEToolkitI18n.format('Last directed check: {0} → {1}, {2}',[me.nodename,me.lastCheck.peer,me.lastCheck.checkedUTC]);}
                me.note.update(S.statusHtml(stale?'warning':'info',text));
                if(me.lastCheck&&performance.now()-me.lastCheck.sampled>me.checkTTL){var record=me.store.findRecord('peer',me.lastCheck.peer,0,false,true,true);if(record&&record.get('fingerprint')===me.lastCheck.fingerprint){record.set({state:'Unknown',reason:gettext('Last directed check is older than 60 s; run a new check. Reverse direction is not verified.')});}}
            }
        },
        reload:function(){var me=this,g=++me.generation;if(me.running){return;}me.loading=true;me.sampled=null;me.inventoryValid=false;me.store.removeAll();me.updateActions();me.grid.setLoading(gettext('Loading'));S.api(me.nodename,'ssh-trust','GET',{},function(data){if(!S.alive(me)||g!==me.generation){return;}me.loading=false;me.grid.setLoading(false);if(!data||data.source!==me.nodename||!Array.isArray(data.peers)){me.note.update(S.statusHtml('warning',gettext('SSH inventory identity is invalid; refresh before checking.')));me.updateActions();return;}me.sampled=performance.now();me.inventoryValid=true;if(me.lastCheck&&!data.peers.some(function(row){return row.peer===me.lastCheck.peer&&row.fingerprint===me.lastCheck.fingerprint;})){me.lastCheck=null;}var rows=data.peers.map(function(row){var result=me.lastCheck;if(result&&performance.now()-result.sampled<=me.checkTTL&&result.peer===row.peer&&result.fingerprint===row.fingerprint){return Ext.apply(Ext.apply({},row),{state:result.state,reason:result.reason});}return row;});me.store.loadData(rows);me.note.update(S.statusHtml('info',gettext('Node')+': '+me.nodename+' · '+gettext('Directed check; reverse trust requires a separate check. No keys are edited.')));me.updateActions();},function(r){if(!S.alive(me)||g!==me.generation){return;}me.loading=false;me.grid.setLoading(false);me.note.update(S.statusHtml('warning',gettext('Cluster API inventory unavailable')+': '+S.apiErrorMessage(r,'Unavailable')));me.updateActions();});},
        runCheck:function(){var me=this,row=me.grid.getSelectionModel().getSelection()[0];me.updateActions();if(me.runBtn.disabled||!row){return;}var peer=row.get('peer'),fingerprint=row.get('fingerprint');Ext.Msg.confirm(gettext('Check SSH trust'),S.escape(me.nodename+' → '+peer)+'<br>'+gettext('Authenticate using native PVE peer identity and run /bin/true. No configuration is changed.'),function(answer){if(answer!=='yes'||!S.alive(me)){return;}me.updateActions();if(me.runBtn.disabled||me.grid.getSelectionModel().getSelection()[0]!==row){return;}me.running=true;me.updateActions();S.api(me.nodename,'ssh-trust-check','POST',{peer:peer,expected:fingerprint},function(upid){S.watchTask(me.nodename,upid).then(function(){if(S.alive(me)){me.lastCheck={peer:peer,fingerprint:fingerprint,state:'Healthy',checkedUTC:new Date().toISOString(),sampled:performance.now(),reason:gettext('Directed check passed; reverse direction is not verified.')};me.running=false;me.reload();me.note.update(S.statusHtml('success',me.nodename+' → '+peer+' · '+gettext('SSH check passed; reverse direction is not verified.')));}},failed);},failed);function failed(r){if(S.alive(me)){me.lastCheck=null;me.running=false;me.sampled=null;me.inventoryValid=false;me.note.update(S.statusHtml('warning',me.nodename+' → '+peer+': '+S.apiErrorMessage(r,r&&r.message||'SSH check failed')));me.updateActions();}}});},
        repairGuide:function(){var me=this,row=me.grid.getSelectionModel().getSelection()[0];if(!row){return;}Ext.Msg.show({title:gettext('Repair SSH trust guide'),width:700,buttons:Ext.Msg.OK,msg:S.escape(me.nodename+' → '+row.get('peer'))+'<br>'+gettext('Verify peer identity first. For authentication rejection inspect authorized_keys, the selected key and effective root login policy. For a host-key mismatch verify the peer fingerprint out of band and follow native Proxmox cluster recovery. Do not blindly delete known_hosts or accept a new key. Run this check again in both directions after repair.')+'<br><br>'+gettext('This guide does not change trust, certificates, node membership or VM configuration.')});}
    });

    Ext.define('PVEToolkit.Doctor', {
        extend:'Ext.panel.Panel', alias:'widget.pveToolkitDoctor', border:false, layout:'border', cls:'pvetk-suite-diagnostics-panel',
        initComponent:function(){
            var me=this;me.doctorRequest=0;me.store=Ext.create('Ext.data.Store',{fields:['node','ok','state','core','api','packages','errors','warnings','qa','detail','help']});
            me.helpBtn=Ext.create('Ext.button.Button',{text:gettext('Troubleshooting'),iconCls:'fa fa-life-ring',disabled:true,handler:function(){me.showTroubleshooting();}});
            me.grid=Ext.create('Ext.grid.Panel',{region:'center',border:false,store:me.store,viewConfig:{enableTextSelection:true,emptyText:gettext('No current node results. Refresh the cluster observation.'),deferEmptyText:false},columns:[{text:gettext('Node'),dataIndex:'node',width:150, renderer: function(v) { return Ext.String.htmlEncode(String(v === null || v === undefined ? '' : v)); } },{text:gettext('Status'),dataIndex:'state',width:145,renderer:function(v){return S.stateHtml(v==='Healthy'?'success':'warning',PVEToolkitI18n.state(v||'Unknown'));}},{text:gettext('Core'),dataIndex:'core',hidden:true,width:105, renderer: function(v) { return Ext.String.htmlEncode(String(v === null || v === undefined ? '' : v)); } },{text:'API',dataIndex:'api',hidden:true,width:90,renderer:function(v){return S.badge(v?'success':'critical',v?'Available':'Failed');}},{text:gettext('Configured packages'),dataIndex:'packages',hidden:true,width:150, renderer: function(v) { return Ext.String.htmlEncode(String(v === null || v === undefined ? '' : v)); } },{text:gettext('Errors'),dataIndex:'errors',width:75, renderer: function(v) { return Ext.String.htmlEncode(String(v === null || v === undefined ? '' : v)); } },{text:gettext('Warnings'),dataIndex:'warnings',width:125, renderer: function(v) { return Ext.String.htmlEncode(String(v === null || v === undefined ? '' : v)); } },{text:gettext('QA'),dataIndex:'qa',width:145,renderer:function(v){return S.escape(PVEToolkitI18n.state(v||'Unknown'));}},{text:gettext('Details'),dataIndex:'detail',flex:1,minWidth:160,cellWrap:true,renderer:function(v,m){m.tdAttr='data-qtip="'+S.escape(S.escape(v||''))+'"';return S.escape(S.diagnostic(v));} }],listeners:{selectionchange:function(model,rows){me.helpBtn.setDisabled(!rows.length||!rows[0].get('help'));}}});
            me.note=Ext.create('Ext.Component',{region:'north',height:95,scrollable:true,padding:'10 14',ariaRole:'status',autoEl:{tag:'div','aria-live':'polite','aria-atomic':'true'},html:S.statusHtml('info',gettext('Suite doctor')+' · '+PVEToolkitI18n.format('Cluster via node {0}: package configuration, services and API availability are checked separately.',[me.nodename])+' · '+gettext('Download JSON preserves original diagnostic evidence.'))});
            me.downloadBtn=Ext.create('Ext.button.Button',{text:gettext('Download JSON'),iconCls:'fa fa-download',disabled:true,handler:function(){me.downloadJson();}});
            me.tbar=[{text:gettext('SSH trust'),iconCls:'fa fa-key',handler:function(){var row=me.grid.getSelectionModel().getSelection()[0],node=row&&row.get('node')||me.nodename;if(node){Ext.create('PVEToolkit.SSHTrust',{nodename:node}).show();}}},{text:gettext('Run doctor'),iconCls:'fa fa-stethoscope',handler:function(){me.reload(true);}},me.downloadBtn,me.helpBtn];me.items=[me.note,me.grid];me.listeners={afterrender:function(){me.reload(false);},beforedestroy:function(){me.doctorRequest++;}};Ext.panel.Panel.prototype.initComponent.call(me);
        },
        loadNode:function(node,done,force){S.loadDoctorNode(node,!!force,function(data){var summary=data.summary||{},api=data.api||{},qa=data.qa_support||{},failures=data.failures||[],first=failures.length?failures[0]:{};done({node:node,ok:data.ok===true&&api.available===true&&summary.errors===0&&summary.warnings===0,state:summary.errors>0?'Failed':(summary.warnings>0?'Warning':(data.ok===true&&api.available===true&&summary.errors===0&&summary.warnings===0?'Healthy':'Unknown')),core:data.core_version||'',api:!!api.available,packages:summary.configured_packages||0,errors:summary.errors||0,warnings:summary.warnings||0,qa:qa.state||'Unknown',detail:first.message||api.error||(qa.warnings||[]).join('; ')||'',help:first.help||qa.help||'',raw:data});},function(r){done({node:node,ok:false,state:'Unavailable',core:'Unavailable',api:false,packages:0,errors:1,warnings:0,detail:S.failure(r,gettext('Doctor API unavailable')).text,help:'',raw:{node:node,ok:false,error:r&&r.result&&r.result.message||r&&r.htmlStatus||r&&r.statusText||'Doctor API unavailable',result:r&&r.result||null,status:r&&r.status||0,html_status:r&&r.htmlStatus||''}});});},
        showTroubleshooting:function(){var me=this,row=me.grid.getSelectionModel().getSelection()[0];if(!row||!row.get('help')){return;}Ext.Msg.show({title:gettext('Troubleshooting'),msg:'<b>'+S.escape(S.diagnostic(row.get('detail')||gettext('Doctor failure')))+'</b><br><span class="pvetk-suite-mono">'+S.escape(row.get('help'))+'</span>',buttons:Ext.Msg.OK,width:720});},
        finishObservation:function(rows){var me=this;me.shown(rows.length>0);rows.sort(function(a,b){return a.node.localeCompare(b.node);});me.rows=rows;me.store.loadData(rows,false);me.grid.setLoading(false);me.downloadBtn.setDisabled(!rows.length);var healthy=rows.filter(function(row){return row.ok===true;}).length;me.note.update(S.statusHtml(!rows.length?'warning':healthy===rows.length?'success':'warning',rows.length?PVEToolkitI18n.format('Cluster via node {0}: {1} node(s), {2} healthy, {3} require attention.',[me.nodename,rows.length,healthy,rows.length-healthy]):PVEToolkitI18n.format('Cluster via node {0}: no nodes returned; state is unknown.',[me.nodename])));},
        reload:function(force){
            var me=this,request=++me.doctorRequest,current=function(){return S.alive(me)&&request===me.doctorRequest;};
            me.shown=me.shown||S.staleTimer(me,function(){me.note.update(S.statusHtml('warning',S.staleText()));});me.shown(false);
            me.rows=[];me.store.removeAll();me.helpBtn.setDisabled(true);me.downloadBtn.setDisabled(true);Proxmox.Utils.setErrorMask(me.grid,false);
            me.note.update(S.statusHtml('loading',PVEToolkitI18n.format('Cluster via node {0}: checking current node results. Previous results were cleared.',[me.nodename])));
            me.grid.setLoading(gettext('Running suite doctor...'));
            S.loadClusterNodeStates(function(states,nodeRows){
                if(!current()){return;}var pending=nodeRows.length,rows=[];if(!pending){me.finishObservation([]);return;}
                function complete(row){if(!current()){return;}rows.push(row);if(!--pending){me.finishObservation(rows);}}
                Ext.Array.each(nodeRows,function(row){if(!(states[row.node]||{}).online){complete({node:row.node,ok:false,state:'Unavailable',core:'Offline',api:false,packages:0,errors:0,warnings:1,detail:'Offline / temporarily unavailable',raw:{node:row.node,ok:false,offline:true}});return;}me.loadNode(row.node,complete,force);});
            },function(r){if(current()){me.grid.setLoading(false);var message=S.failure(r,gettext('Unable to list nodes')).text;me.note.update(S.statusHtml('warning',gettext('Cluster')+' · '+message));Proxmox.Utils.setErrorMask(me.grid,message);}});
        },
        downloadJson:function(){var me=this,payload={suite_version:S.suiteVersion,core_version:S.version,generated:new Date().toISOString(),nodes:Ext.Array.map(me.rows||[],function(r){return r.raw;})};S.downloadText('pve-toolkit-doctor-'+me.nodename+'.json',JSON.stringify(payload,null,2)+'\n');}
    });

    S.logLevel = function (value, raw) {
        var level=String(value||'').toUpperCase(),text=String(raw||'');
        if(level){return level;}
        if(/\b(CRITICAL|FATAL|PANIC)\b/i.test(text)){return 'CRITICAL';}
        if(/\b(ERROR|FAILED|FAILURE|EXCEPTION|TRACEBACK)\b/i.test(text)){return 'ERROR';}
        if(/\b(WARN|WARNING)\b/i.test(text)){return 'WARNING';}
        if(/\b(DEBUG|TRACE)\b/i.test(text)){return 'DEBUG';}
        return 'INFO';
    };
    S.logBadgeKind = function (level) {
        level=String(level||'').toUpperCase();
        if(level==='CRITICAL'||level==='FATAL'||level==='ERROR'){return 'critical';}
        if(level==='WARNING'||level==='WARN'){return 'warning';}
        // Bucket names match the level filter values (all/critical/warning/info/debug).
        if(level==='INFO'||level==='NOTICE'){return 'info';}
        return 'debug';
    };
    S.parseLogLine = function (line, source) {
        var raw=String(line||''),obj=null,row={timestamp:'',level:'INFO',source:source||'',action:'',message:'',context:'',raw:raw,sort_time:0},known={},extras={},match;
        try { obj=JSON.parse(raw); } catch (ignore) { obj=null; }
        if(obj && typeof obj==='object' && !Ext.isArray(obj)){
            row.timestamp=String(obj.timestamp||obj.time||obj.datetime||'');
            row.sort_time=Date.parse(row.timestamp)||0;
            row.level=S.logLevel(obj.level||obj.severity||'',raw);
            row.action=String(obj.action||obj.operation||obj.event||obj.component||obj.unit||'');
            row.message=String(obj.message||obj.error||obj.status||'');
            known={timestamp:1,time:1,datetime:1,level:1,severity:1,action:1,operation:1,event:1,component:1,unit:1,message:1,error:1,status:1};
            Ext.Object.each(obj,function(k,v){if(!known[k]&&v!==undefined&&v!==null&&v!==''){extras[k]=v;}});
            if(obj.error && row.message!==String(obj.error)){extras.error=obj.error;}
            try { row.context=Ext.Object.getKeys(extras).length?JSON.stringify(extras):''; } catch (ignore2) { row.context=''; }
            if(!row.message){row.message=row.action||raw;}
            return row;
        }
        match=raw.match(/^(\d{4}-\d{2}-\d{2}T\S+)\s+\S+\s+([^:\[]+)(?:\[\d+\])?:\s*(.*)$/);
        if(match){row.timestamp=match[1];row.action=match[2];row.message=match[3];}
        else { row.message=raw; }
        row.level=S.logLevel('',raw);
        row.sort_time=Date.parse(row.timestamp)||0;
        return row;
    };

    // Native journal entries use microsecond timestamps and syslog priorities.
    S.nativeJournalRows = function(data, source) {
        if (!Array.isArray(data) || data.length > 3002) { return null; }
        var rows = [], levels = ['CRITICAL', 'CRITICAL', 'CRITICAL', 'ERROR',
            'WARNING', 'NOTICE', 'INFO', 'DEBUG'];
        for (var entry of data) {
            if (!entry || typeof entry !== 'object' || Array.isArray(entry)) { return null; }
            if ((entry.ty === 'cursor' && typeof entry.c === 'string') ||
                (entry.ty === 'host' && typeof entry.h === 'string')) { continue; }
            if (entry.ty !== undefined || !Number.isSafeInteger(entry.t) || entry.t < 0 ||
                !Number.isInteger(entry.p) || entry.p < 0 || entry.p > 7 ||
                typeof entry.id !== 'string' || typeof entry.msg !== 'string') { return null; }
            var date = new Date(entry.t / 1000);
            rows.push({timestamp: date.toISOString(), sort_time: date.getTime(),
                level: levels[entry.p], source: source, action: entry.id,
                message: entry.msg, context: '', raw: JSON.stringify(entry)});
            if (rows.length > 1000) { return null; }
        }
        return rows;
    };

    S.loadDiagnosticLogs = function(node, source, success, failure) {
        if (typeof node !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(node)) {
            failure(); return;
        }
        var units = {pveproxy: 'pveproxy', pvedaemon: 'pvedaemon',
            timesync: 'pve-toolkit-timesyncd', sriov: 'pve-toolkit-sriovd', 'sriov-restore': 'pve-toolkit-sriov-restore',
            'virtual-nvme-activation': 'pve-toolkit-vnvme-activate', chrony: 'chrony'};
        if (Object.prototype.hasOwnProperty.call(units, source)) {
            Proxmox.Utils.API2Request({url: '/nodes/' + encodeURIComponent(node) + '/journal',
                method: 'GET', timeout: 15000,
                params: {unit: units[source], lastentries: 1000, structured: 1},
                success: function(response) {
                    var rows = S.nativeJournalRows(response && response.result && response.result.data, source);
                    if (rows === null) { failure(); return; }
                    success(rows);
                }, failure: failure});
            return;
        }
        if (source !== 'suite') {
            failure(); return;
        }
        S.api(node, 'logs', 'GET', {source: source, lines: 1000}, function(data) {
            if (!data || data.ok !== true || !Array.isArray(data.lines) ||
                data.lines.length > 1000 || !data.lines.every(function(line) { return typeof line === 'string'; })) {
                failure(); return;
            }
            success(data.lines.map(function(line) { return S.parseLogLine(line, source); }));
        }, failure);
    };

    S.logContextSummary = function(value) {
        var obj, parts=[];
        try { obj=JSON.parse(value||'{}'); } catch(ignore) { return pvetkGettext('Details available'); }
        if (!obj || typeof obj !== 'object' || Array.isArray(obj)) { return pvetkGettext('Details available'); }
        ['node','module','host','traddr','controller','job','vmid','phase'].forEach(function(key){
            if(obj[key]!==undefined&&obj[key]!==null&&typeof obj[key]!=='object') { parts.push(key+': '+String(obj[key])); }
        });
        if(obj.current&&typeof obj.current==='object') {
            parts.push(pvetkGettext('Current')+': '+String(obj.current.state||obj.current.package_status||obj.current.readiness_reason||obj.current.version||''));
        }
        return parts.length?parts.join(' · '):(Object.keys(obj).length+' '+pvetkGettext('context fields'));
    };
    S.logContextRows = function(value) {
        var obj,rows=[];
        try { obj=JSON.parse(value||'{}'); } catch(ignore) { return [{key:pvetkGettext('Context'),value:String(value||'')}]; }
        function visit(key,value,depth) {
            if(rows.length>=150) { return; }
            if(value&&typeof value==='object'&&depth<3) {
                Object.keys(value).forEach(function(k){visit(key?key+'.'+k:k,value[k],depth+1);});
            } else {
                rows.push({key:key,value:value&&typeof value==='object'?pvetkGettext('See technical details'):String(value===null?'null':value)});
            }
        }
        visit('',obj,0);return rows;
    };

    // Metadata only: this report is not a server-side support archive.
    S.logObservationReport = function(scope, rows) {
        if (!scope || typeof scope.node !== 'string' ||
            !/^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(scope.node) ||
            !['suite','sriov','sriov-restore','timesync','virtual-nvme-activation','pveproxy','pvedaemon','chrony'].includes(scope.source) ||
            typeof scope.observedAt !== 'string' ||
            !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(scope.observedAt) ||
            !Number.isFinite(Date.parse(scope.observedAt)) ||
            !Array.isArray(rows) || rows.length > 1000) { return null; }
        var counts = {critical:0, warning:0, info:0, debug:0, unknown:0};
        for (var row of rows) {
            if (!row || typeof row !== 'object' || Array.isArray(row)) { return null; }
            var level = typeof row.level === 'string' ? row.level.toUpperCase() : '';
            var bucket = ['EMERG','ALERT','CRIT','CRITICAL','ERROR','ERR'].includes(level) ? 'critical' :
                ['WARN','WARNING'].includes(level) ? 'warning' :
                ['NOTICE','INFO'].includes(level) ? 'info' : level === 'DEBUG' ? 'debug' : 'unknown';
            counts[bucket]++;
        }
        return ['PVE Toolkit — Log observation report', 'Schema: pve-toolkit/log-observation/1',
            'Node: ' + scope.node, 'Source: ' + scope.source, 'Received (browser UTC): ' + scope.observedAt,
            'Visible records: ' + rows.length, 'Critical/error: ' + counts.critical,
            'Warning: ' + counts.warning, 'Info/notice: ' + counts.info, 'Debug: ' + counts.debug,
            'Unknown level: ' + counts.unknown,
            'Scope: current filtered observation only; not complete history, current health or a support bundle.',
            'Messages, context, search terms and raw records are excluded.'].join('\n') + '\n';
    };

    Ext.define('PVEToolkit.Logs', {
        extend:'Ext.panel.Panel', alias:'widget.pveToolkitLogs', border:false, layout:'border', cls:'pvetk-suite-diagnostics-panel pvetk-suite-support-panel',
        initComponent:function(){
            var me=this;
            me.allLogRows=[]; me.logState='unknown'; me.logScope=null;
            me.store=Ext.create('Ext.data.Store',{fields:['timestamp','level','source','action','message','context','raw',{name:'sort_time',type:'number'}],sorters:[{property:'sort_time',direction:'DESC'}]});
            me.source=Ext.create('Ext.form.field.ComboBox',{ariaLabel:gettext('Log source'),fieldLabel:gettext('Source'),labelWidth:70,width:290,editable:false,queryMode:'local',valueField:'value',displayField:'text',value:'suite',store:{fields:['value','text'],data:[{value:'suite',text:gettext('Toolkit core')},{value:'sriov',text:gettext('SR-IOV service')},{value:'sriov-restore',text:gettext('SR-IOV boot restore')},{value:'timesync',text:gettext('Time Sync service')},{value:'chrony',text:'Chrony'},{value:'virtual-nvme-activation',text:gettext('Virtual NVMe boot activation')},{value:'pveproxy',text:'pveproxy'},{value:'pvedaemon',text:'pvedaemon'}]},listeners:{change:function(){me.reloadLogs();}}});
            me.level=Ext.create('Ext.form.field.ComboBox',{ariaLabel:gettext('Log level'),width:125,editable:false,queryMode:'local',valueField:'value',displayField:'text',value:'all',store:{fields:['value','text'],data:[{value:'all',text:gettext('All levels')},{value:'critical',text:gettext('Critical / Error')},{value:'warning',text:gettext('Warning')},{value:'info',text:gettext('Info')},{value:'debug',text:gettext('Debug')}]},listeners:{change:function(){me.applyLogFilters();}}});
            me.search=Ext.create('Ext.form.field.Text',{width:230,emptyText:gettext('Search logs...'),ariaLabel:gettext('Search logs'),enableKeyEvents:true,listeners:{keyup:function(){me.applyLogFilters();}}});
            me.summaryBox=Ext.create('Ext.Component',{region:'north',minHeight:56,padding:'9 12',cls:'pvetk-suite-log-summary',html:gettext('Loading log summary...')});
            me.detailBtn=Ext.create('Ext.button.Button',{text:pvetkGettext('View details'),iconCls:'fa fa-info-circle',disabled:true,handler:function(){me.showLogRecord();}});
            me.grid=Ext.create('Ext.grid.Panel',{region:'center',border:false,cls:'pvetk-suite-log-grid',store:me.store,viewConfig:{stripeRows:true,enableTextSelection:true,emptyText:pvetkGettext('No log records match the current filters.'),deferEmptyText:false,getRowClass:function(record){return 'pvetk-suite-log-row-'+S.logBadgeKind(record.get('level'));}},columns:[
                {text:gettext('Time'),dataIndex:'timestamp',width:190,renderer:function(v){return '<span class="pvetk-suite-mono pvetk-suite-log-time">'+S.escape(v||'—')+'</span>'; }},
                {text:gettext('Level'),dataIndex:'level',width:125,renderer:function(v){return S.badge(S.logBadgeKind(v),String(v||'INFO').toUpperCase());}},
                {text:gettext('Action / unit'),dataIndex:'action',width:215,renderer:function(v){return '<span class="pvetk-suite-log-action">'+S.escape(v||'—')+'</span>'; }},
                {text:gettext('Message'),dataIndex:'message',flex:2,minWidth:260,renderer:function(v,meta,rec){var raw=rec.get('raw')||'';meta.tdAttr='data-qtip="'+S.escape(S.escape(String(v||'').slice(0,500)))+'"';return S.escape(v||'');}},
                {text:pvetkGettext('Context'),dataIndex:'context',flex:1,minWidth:160,renderer:function(v,meta){var summary=v?S.logContextSummary(v):'—';meta.tdAttr='data-qtip="'+S.escape(S.escape(summary))+'"';return '<span class="pvetk-suite-log-context">'+S.escape(summary)+'</span>';}}
            ],listeners:{selectionchange:function(sm,records){me.detailBtn.setDisabled(!records.length);},itemdblclick:function(view,record){me.showLogRecord(record);},afterrender:function(grid){grid.el.on('keydown',function(event){if(event.getKey()===event.ENTER){event.stopEvent();me.showLogRecord();}});}}});
            me.logDownloadBtn=Ext.create('Ext.button.Button',{text:gettext('Download visible log'),disabled:true,iconCls:'fa fa-file-text-o',handler:function(){me.downloadVisibleLog();}});
            me.reportDownloadBtn=Ext.create('Ext.button.Button',{text:gettext('Export observation report'),disabled:true,iconCls:'fa fa-list-alt',handler:function(){me.downloadObservationReport();}});
            me.tbar={enableOverflow:true,items:[{text:gettext('Refresh logs'),iconCls:'fa fa-refresh',handler:function(){me.reloadLogs();}},me.source,me.level,me.search,{text:gettext('Clear filters'),iconCls:'fa fa-eraser',handler:function(){me.level.setValue('all');me.search.setValue('');me.applyLogFilters();}},me.logDownloadBtn,me.reportDownloadBtn]};
            me.items=[me.summaryBox,me.grid];
            me.bbar=[me.detailBtn,'-', {xtype:'tbtext',text:pvetkGettext('Select a record and press Enter or View details.')}];
            me.listeners={afterrender:function(){me.reloadLogs();}};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        showLogRecord:function(record){
            var me=this;record=record||me.grid.getSelectionModel().getSelection()[0];if(!record){return;}
            var data=Ext.apply({},record.data),raw=String(data.raw||''),formatted=raw;
            try { formatted=JSON.stringify(JSON.parse(raw),null,2); } catch(ignore) {}
            var store=Ext.create('Ext.data.Store',{fields:['key','value'],data:S.logContextRows(data.context),sorters:[{property:'key',direction:'ASC'}]});
            Ext.create('Ext.window.Window',{title:pvetkGettext('Log record'),modal:true,resizable:true,layout:{type:'vbox',align:'stretch'},bodyPadding:10,
                width:Math.min(950,Ext.Element.getViewportWidth()-40),height:Math.min(650,Ext.Element.getViewportHeight()-80),
                items:[{xtype:'displayfield',fieldLabel:pvetkGettext('Scope'),labelWidth:70,renderer:function(value){return S.escape(value);},value:pvetkGettext('Node')+': '+String(me.nodename)+' · '+String(data.source||'')+' · '+String(data.timestamp||''),fieldStyle:'overflow-wrap:anywhere'},
                    {xtype:'textareafield',fieldLabel:pvetkGettext('Message'),labelWidth:70,readOnly:true,height:84,value:String(data.action||'')+' · '+String(data.level||'')+'\n'+String(data.message||'')},
                    {xtype:'grid',cls:'pvetk-suite-log-detail-grid',flex:1,store:store,border:true,viewConfig:{enableTextSelection:true,emptyText:pvetkGettext('No additional context.'),deferEmptyText:false},columns:[
                        {text:pvetkGettext('Field'),dataIndex:'key',width:240,renderer:function(v){return S.escape(v);}},
                        {text:pvetkGettext('Value'),dataIndex:'value',flex:1,renderer:function(v,meta){meta.tdAttr='data-qtip="'+S.escape(S.escape(v))+'"';return S.escape(v);}}]},
                    {xtype:'fieldset',title:pvetkGettext('Technical details'),collapsible:true,collapsed:true,layout:'anchor',items:[{xtype:'textareafield',anchor:'100%',readOnly:true,height:140,value:formatted}]}],
                buttons:[{text:pvetkGettext('Download record'),iconCls:'fa fa-download',handler:function(){S.downloadText('pve-toolkit-log-record.txt',raw+'\n');}},
                    {text:pvetkGettext('Close'),handler:function(button){button.up('window').close();}}]}).show();
        },
        applyLogFilters:function(){
            var me=this; if (me.logState !== 'ready') { return; }
            var q=String(me.search.getValue()||'').toLowerCase(),filter=me.level.getValue(),rows=Ext.Array.filter(me.allLogRows||[],function(row){var level=String(row.level||'').toUpperCase(),bucket=S.logBadgeKind(level),text=((row.timestamp||'')+' '+(row.action||'')+' '+(row.message||'')+' '+(row.context||'')+' '+(row.raw||'')).toLowerCase();return(!q||text.indexOf(q)>=0)&&(filter==='all'||bucket===filter);});
            me.store.loadData(rows,false);me.detailBtn.setDisabled(true);me.logDownloadBtn.setDisabled(!rows.length);me.reportDownloadBtn.setDisabled(!me.currentLogScope());me.renderLogSummary(rows);
        },
        renderLogSummary:function(rows){
            var c={critical:0,warning:0,info:0,debug:0},sourceText=this.source.getRawValue?this.source.getRawValue():this.source.getValue();
            Ext.Array.each(rows||[],function(row){var k=S.logBadgeKind(row.level);c[k]=(c[k]||0)+1;});
            function badge(kind,name,count){return S.badge(kind,gettext(name)+': '+count);}
            this.summaryBox.update('<div class="pvetk-suite-log-summary-inner"><div><b>'+S.escape(pvetkGettext('Node')+': '+this.nodename+' · '+(sourceText||gettext('Logs')))+'</b><span>'+PVEToolkitI18n.html('Records shown: {0}. This is a log, not the current state.',[(rows||[]).length])+'</span></div><div class="pvetk-suite-log-summary-badges">'+badge('critical','Errors',c.critical)+badge('warning','Warnings',c.warning)+badge('info','Info',c.info)+(c.debug?badge('debug','Debug',c.debug): '')+'</div></div>');
        },
        reloadLogs:function(){
            var me=this;if(!me.grid){return;}
            var generation=(me.logGeneration||0)+1,source=me.source.getValue(),node=me.nodename;me.logGeneration=generation;me.logState='pending';me.logScope=null;
            me.detailBtn.setDisabled(true);me.logDownloadBtn.setDisabled(true);me.reportDownloadBtn.setDisabled(true);me.grid.setLoading(pvetkGettext('Loading logs...'));Proxmox.Utils.setErrorMask(me.grid,false);
            me.allLogRows=[];me.store.removeAll();me.summaryBox.update(S.statusHtml('loading',pvetkGettext('Node')+': '+me.nodename+' · '+source));
            S.loadDiagnosticLogs(me.nodename,source,function(rows){
                if(!S.alive(me)||generation!==me.logGeneration||me.logState!=='pending'){return;}
                if(me.nodename!==node||me.source.getValue()!==source){return;}
                me.logScope={node:node,source:source,generation:generation,observedAt:new Date().toISOString()};
                me.logState='ready';me.grid.setLoading(false);me.allLogRows=rows;me.applyLogFilters();
            },function(r){
                if(!S.alive(me)||generation!==me.logGeneration||me.logState!=='pending'){return;}
                me.logState='unavailable';me.grid.setLoading(false);me.allLogRows=[];me.store.removeAll();me.detailBtn.setDisabled(true);me.logDownloadBtn.setDisabled(true);me.reportDownloadBtn.setDisabled(true);
                var failure=S.failure(r,pvetkGettext('Logs unavailable')),message=failure.text;
                me.summaryBox.update(S.statusHtml(failure.kind,pvetkGettext('Node')+': '+me.nodename+' · '+source+' · '+message));Proxmox.Utils.setErrorMask(me.grid,message);
            });
        },
        currentLogScope:function(){
            var scope=this.logScope;
            return S.alive(this)&&this.logState==='ready'&&scope&&scope.generation===this.logGeneration&&
                scope.node===this.nodename&&scope.source===this.source.getValue()?scope:null;
        },
        downloadObservationReport:function(){
            var scope=this.currentLogScope(),rows=[];
            if(!scope){return;}
            this.store.each(function(record){rows.push({level:record.get('level')});});
            var report=S.logObservationReport(scope,rows);
            if(report!==null){S.downloadText('pve-toolkit-'+scope.node+'-'+scope.source+'-observation.txt',report);}
        },
        downloadVisibleLog:function(){var me=this,lines=[];if(!me.currentLogScope()){return;}me.store.each(function(record){lines.push(record.get('raw')||'');});if(!lines.length){return;}S.downloadText('pve-toolkit-'+me.nodename+'-'+me.source.getValue()+'-log.txt',lines.join('\n')+'\n');}
    });

    Ext.define('PVEToolkit.Support', {
        extend:'Ext.tab.Panel', alias:'widget.pveToolkitSupport', border:false, activeTab:0, deferredRender:true,
        initComponent:function(){
            var me=this;
            me.items=[
                {xtype:'pveToolkitLogs',title:gettext('Logs & Bundles'),iconCls:'fa fa-file-text-o',nodename:me.nodename},
                {xtype:'pveToolkitAlerts',title:gettext('Health observations'),iconCls:'fa fa-bell',nodename:me.nodename},
                {xtype:'pveToolkitDoctor',title:gettext('Doctor'),iconCls:'fa fa-stethoscope',nodename:me.nodename}
            ];
            Ext.Array.each(S.supportExtensions || [], function(extension) {
                var config = Ext.apply({}, extension);
                config.nodename = me.nodename;
                me.items.push(config);
            });
            Ext.tab.Panel.prototype.initComponent.call(me);
        }
    });
}());
