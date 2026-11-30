/* Optional PVE Toolkit QA/support UI. */
(function () {
    'use strict';
    var S = window.PVEToolkit;
    if (!S) { return; }
    function tr(text) { return window.PVEToolkitI18n ? PVEToolkitI18n.translate(text) : gettext(text); }
    function fmt(text, values) { return PVEToolkitI18n.format(text, values); }
    function state(text) { return PVEToolkitI18n.state(text); }
    function cell(value, meta) { var text=String(value === null || value === undefined ? '' : value); if(meta){meta.tdAttr='data-qtip="'+S.escape(text)+'"';} return S.escape(text); }
    S.supportExtensions = S.supportExtensions || [];

    Ext.define('PVEToolkit.QAPrerequisites', {
        extend:'Ext.window.Window', title:tr('QA prerequisites'), modal:true, layout:{type:'vbox',align:'stretch'},
        initComponent:function(){
            var me=this,size=Ext.getBody().getViewSize();me.width=Math.min(1000,size.width-32);me.height=Math.min(700,size.height-32);me.generation=0;me.checkedAt=null;
            me.store=Ext.create('Ext.data.Store',{fields:['node','category','requirement','state','reason','action','scope','checked_at'],sorters:['node','category']});
            me.note=Ext.create('Ext.Component',{padding:8,ariaRole:'status',autoEl:{tag:'div','aria-live':'polite'},html:S.escape(tr('Read-only cluster preparation snapshot. No tests or configuration changes.'))});
            me.details=Ext.create('Ext.panel.Panel',{title:tr('Selected prerequisite details'),height:145,collapsible:true,scrollable:true,bodyPadding:8});
            me.grid=Ext.create('Ext.grid.Panel',{flex:1,store:me.store,viewConfig:{enableTextSelection:true,emptyText:tr('No preparation results. Recheck configured nodes.'),deferEmptyText:false},columns:[
                {text:tr('Node'),dataIndex:'node',width:155,renderer:cell},
                {text:tr('Category'),dataIndex:'category',width:105,renderer:function(v,m){return cell(tr(v),m);}},
                {text:tr('State'),dataIndex:'state',width:165,renderer:function(v,m){return cell(tr(v),m);}},
                {text:tr('Requirement'),dataIndex:'requirement',flex:1,renderer:cell},
                {text:tr('Next step'),dataIndex:'action',flex:2,renderer:cell}
            ],listeners:{selectionchange:function(model,rows){var row=rows[0];me.details.update(row?'<dl>'+[['reason','Observed'],['action','Next step'],['checked_at','Checked at'],['scope','Scope'],['node','Node'],['requirement','Requirement'],['state','State']].map(function(pair){var key=pair[0];return '<dt><b>'+S.escape(tr(pair[1]))+'</b></dt><dd style="margin:0 0 6px;white-space:pre-wrap;overflow-wrap:anywhere;user-select:text">'+S.escape(row.get(key)||tr('Unknown'))+'</dd>';}).join('')+'</dl>':S.escape(tr('Select a prerequisite for its observed state and next step.')));}}});
            me.refreshBtn=Ext.create('Ext.button.Button',{text:tr('Recheck prerequisites'),iconCls:'fa fa-refresh',handler:function(){me.reload();}});
            me.buttons=[me.refreshBtn,{text:tr('Close'),handler:function(){me.close();}}];me.items=[me.note,me.grid,me.details];
            me.listeners={afterrender:function(){me.reload();me.freshnessTask=Ext.TaskManager.start({interval:1000,run:function(){if(me.checkedAt!==null&&performance.now()-me.checkedAt>60000){me.note.update(S.escape(tr('Stale preparation snapshot. Recheck prerequisites before preparing or running tests.')));}}});},beforedestroy:function(){++me.generation;if(me.freshnessTask){Ext.TaskManager.stop(me.freshnessTask);}}};
            Ext.window.Window.prototype.initComponent.call(me);
        },
        reload:function(){
            var me=this,g=++me.generation,current=function(){return S.alive(me)&&g===me.generation;};me.checkedAt=null;me.store.removeAll();me.grid.setLoading(true);me.refreshBtn.setDisabled(true);
            me.note.update(S.escape(tr('Loading read-only prerequisites for configured cluster nodes...')));
            function append(node,data,error){
                if(!current()){return;}
                if(me.checkedAt===null){me.checkedAt=performance.now();}
                if(error||!data||!Array.isArray(data.checks)||data.node!==node){me.store.add({node:node,category:tr('Node'),requirement:tr('QA prerequisites'),state:error?tr('Unavailable'):tr('Action required'),reason:error||(data&&data.compatibility&&data.compatibility.errors||[]).join('; ')||tr('Matching QA prerequisite API is unavailable'),action:tr('Restore node/API access and install matching Suite and QA, then recheck'),scope:'node'});}
                else{Ext.Array.each(data.checks,function(row){me.store.add(Ext.apply(Ext.apply({},row),{node:node,checked_at:data.checked_at}));});}
                me.note.update(S.escape(tr('Read-only cluster preparation snapshot. No tests or configuration changes.'))+' · '+S.escape(fmt('{0} prerequisites observed',[me.store.getCount()]))+' · '+S.escape(tr('Each node has its own check timestamp. Unknown checks require further verification; this is not qualification PASS.')));
            }
            function finished(){if(current()){me.grid.setLoading(false);me.refreshBtn.setDisabled(false);}}
            S.loadClusterNodeStates(function(states,nodes){
                if(!current()){return;}
                var all=nodes||[];
                if(!all.length){append('?',null,tr('Configured node inventory unavailable'));finished();return;}
                S.mapLimit(all,function(row,next){
                    if(!current()){next({});return;}
                    if(!states[row.node]||!states[row.node].online){append(row.node,null,tr('Offline / temporarily unavailable'));next({});return;}
                    S.api(row.node,'pve-toolkit-qa-prerequisites','GET',{},function(data){append(row.node,data);next({});},function(r){append(row.node,null,S.apiErrorMessage(r,tr('QA prerequisite probe failed')));next({});},60000);
                },finished,current);
            },function(r){if(current()){append('?',null,S.apiErrorMessage(r,tr('Configured node inventory unavailable')));finished();}},true);
        }
    });

    Ext.define('PVEToolkit.FullQualification', {
        extend: 'Ext.panel.Panel',
        alias: 'widget.pveToolkitFullQualification',
        border: false,
        layout: { type: 'vbox', align: 'stretch' },
        bodyPadding: 12,

        initializeState: function () {
            var me = this;
            me.jobs = {};
            me.unavailableNodes = {};
            me.nodeCompatibility = {};
            me.compatibility = null;
            me.campaignId = null;
            me.coordinatorNode = null;
            me.recoveryComplete = false;
            me.pollFailures = {};
            me.generation = 0;
            me.restoreGeneration = 0;
            me.archiveGeneration = 0;
            me.resetting = false;
            me.resetAcknowledged = {};
            me.lastArchive = null;
            me.archiveJob = null;
            me.archivePollFailures = 0;
            me.starting = false;
        },

        createResults: function () {
            var me = this;
            me.summary = Ext.create('Ext.Component', {
                maxHeight: 180,
                scrollable: true,
                ariaRole: 'status',
                autoEl: {tag: 'div', 'aria-live': 'polite'},
                html: S.statusHtml(
                    'info',
                    tr('Ready to run the complete Suite qualification on every online cluster node.')
                )
            });
            me.store = Ext.create('Ext.data.Store', {
                fields: ['node', 'status', 'qualification_status', 'progress', 'phase', 'next', 'required', 'observed', 'blocker', 'bundle', 'scope', 'error']
                ,sorters: ['node']
            });
            me.grid = Ext.create('Ext.grid.Panel', {
                flex: 1,
                minHeight: 260,
                store: me.store,
                viewConfig: {emptyText: tr('No qualification jobs available. Refresh campaign status before running checks.'), deferEmptyText: false, enableTextSelection: true},
                columns: [
                    {text: tr('Node'), dataIndex: 'node', flex: 1, minWidth: 130, renderer: cell},
                    {text: tr('Job'), dataIndex: 'status', width: 95, renderer: function(v, meta) {var label=state(v || 'unknown');cell(label,meta);return S.badge(v === 'done' ? 'success' : (v === 'error' ? 'critical' : 'info'),label);}},
                    {text: tr('Qualification'), dataIndex: 'qualification_status', width: 125, renderer: function(v, meta) {var label=v==='delegated'?tr('Observer evidence'):(v==='pending'?tr('Evidence required'):state(v || 'unknown'));cell(label,meta);return S.badge(v === 'pass' ? 'success' : (v === 'error' ? 'critical' : 'warning'),label);}},
                    {text: tr('Progress'), dataIndex: 'progress', width: 85, renderer: function(v) {return Math.round(S.number(v || 0))+'%';}},
                    {text: tr('Next qualification action'), dataIndex: 'next', flex: 2, minWidth: 180, renderer: cell}
                ],
                listeners: {selectionchange: function(model, rows) {me.renderDetails(rows[0]);}, rowdblclick: function() {me.details.expand();}}
            });
            me.details = Ext.create('Ext.panel.Panel', {
                title: tr('Selected node details'), height: 170, minHeight: 100,
                collapsible: true, scrollable: true, bodyPadding: 8,
                html: S.escape(tr('Select a node to inspect topology, blockers and support evidence.'))
            });
        },

        createActions: function () {
            var me = this;
            me.refreshBtn = Ext.create('Ext.button.Button', {text: tr('Refresh campaign'), iconCls:'fa fa-refresh', handler:function(){if(!me.starting&&!me.resetting){me.restoreCampaign();me.refreshLatest();}}});
            me.runBtn = Ext.create('Ext.button.Button', {
                text: tr('Run full qualification'), iconCls: 'fa fa-play', disabled:true,
                handler: function () { Ext.Msg.confirm(tr('Qualification'), tr('Run checks for this campaign?'), function(a) { if (a === 'yes' && S.alive(me)) { me.start(false); } }); }
            });
            me.continueBtn = Ext.create('Ext.button.Button', {
                text: tr('Continue qualification'), iconCls: 'fa fa-step-forward', disabled:true,
                handler: function () { Ext.Msg.confirm(tr('Continue qualification'), tr('Capture the next evidence step after preparing the requested lab state?'), function(a) { if (a === 'yes' && S.alive(me)) { me.start(true); } }); }
            });
            me.cancelBtn = Ext.create('Ext.button.Button', {
                text: tr('Cancel'), iconCls: 'fa fa-stop', disabled: true,
                handler: function () { Ext.Msg.confirm(tr('Cancel qualification'), tr('Stop active checks for this campaign?'), function(a) { if (a === 'yes' && S.alive(me)) { me.cancel(); } }); }
            });
            me.downloadBtn = Ext.create('Ext.button.Button', {
                text: tr('Download last cluster archive'), iconCls: 'fa fa-download',
                handler: function () { me.downloadLast(); }
            });
            me.newBtn = Ext.create('Ext.button.Button', {
                text: tr('New campaign'), iconCls:'fa fa-plus', disabled:true,
                handler:function(){me.resetCampaign();}
            });
            me.prerequisitesBtn=Ext.create('Ext.button.Button',{text:tr('Check prerequisites'),iconCls:'fa fa-list',handler:function(){Ext.create('PVEToolkit.QAPrerequisites',{}).show();}});
            me.tbar = {overflowHandler:'menu',items:[me.prerequisitesBtn,me.runBtn,me.continueBtn,me.cancelBtn,me.newBtn,me.refreshBtn,'-',me.downloadBtn]};
        },

        referenceField: function (label, length, picker) {
            // Идентификатор остаётся доступным для копирования и ручного ввода.
            var me = this, field = {fieldLabel: label, labelWidth: 180, anchor: '100%', allowBlank: true,
                regex: new RegExp('^(?:[a-f0-9]{' + length + '})?$'), regexText: tr('Use the exact lowercase hexadecimal reference.'),
                maxLength: length, enforceMaxLength: true};
            if (picker) { Ext.apply(field, {queryMode: 'local', editable: true, valueField: 'reference', displayField: 'reference',
                store: {fields: ['reference', 'label'], data: []}, listConfig: {itemTpl: '{label:htmlEncode}'}}); }
            var result = Ext.create(picker ? 'Ext.form.field.ComboBox' : 'Ext.form.field.Text', field);
            result.on('change', function () {
                me.contextSerial = (me.contextSerial || 0) + 1;
                if (me.contextSummary) { me.contextSummary.setValue(tr('Context changed. Reload the read-only preview.')); }
            });
            return result;
        },

        createAutomationContext: function () {
            var me = this;
            me.policyField = me.referenceField(tr('Lab policy ID'), 32, true);
            me.browserEvidenceField = me.referenceField(tr('Signed browser evidence SHA256'), 64, true);
            me.automationCampaignField = me.referenceField(tr('Campaign ID'), 32, false);
            me.automationRoundField = me.referenceField(tr('Round ID'), 32, false);
            me.automationFields = [me.policyField, me.browserEvidenceField, me.automationCampaignField, me.automationRoundField];
            me.contextSummary = Ext.create('Ext.form.field.Display', {anchor: '100%', value: tr('Context changed. Reload the read-only preview.')});
            me.contextStore = Ext.create('Ext.data.Store', {fields: ['name', 'value']});
            me.automationContext = Ext.create('Ext.window.Window', {title: tr('QA automation context'), closeAction: 'hide', modal: true,
                width: Math.min(760, Ext.getBody().getViewSize().width - 60), maxHeight: Ext.getBody().getViewSize().height - 60,
                scrollable: true, bodyPadding: 12, layout: 'anchor', listeners: {hide: function () { me.contextSerial = (me.contextSerial || 0) + 1; me.automationContext.setLoading(false); }}, items: me.automationFields.concat([
                    {xtype: 'displayfield', value: tr('Signed evidence must match the approved policy, build, campaign and round. Schema presence is not browser test evidence.')},
                    me.contextSummary, {xtype: 'grid', anchor: '100%', height: 170, store: me.contextStore,
                        viewConfig: {deferEmptyText: false, emptyText: S.escape(tr('No context preview available.'))},
                        columns: [{text: tr('Object'), dataIndex: 'name', width: 180, renderer: cell}, {text: tr('Details'), dataIndex: 'value', flex: 1, renderer: cell}]},
                    {xtype: 'displayfield', value: tr('These values apply to the next run. No job is started in this window.')}]),
                buttons: [{text: tr('Reload policy and evidence preview'), handler: function () { me.loadContext(); }},
                    {text: tr('Close'), handler: function () { me.contextSerial = (me.contextSerial || 0) + 1; me.automationContext.setLoading(false); me.automationContext.hide(); }}]});
            me.tbar.items.splice(1, 0, {text: tr('QA automation context'), iconCls: 'fa fa-cog', handler: function () { me.automationContext.show(); }});
        },

        contextValues: function () {
            var fields = this.automationFields, params = {};
            ['policy', 'evidence', 'campaign', 'round'].forEach(function (key, index) {
                if (fields[index].getValue()) { params[key] = fields[index].getValue(); }
            });
            return params;
        },

        loadContext: function () {
            var me = this, node = me.coordinatorNode || me.nodename || (window.Proxmox && Proxmox.NodeName);
            var params = me.contextValues(), serial = (me.contextSerial || 0) + 1;
            me.contextSerial = serial; me.contextStore.removeAll();
            if (!node || me.automationFields.some(function (f) { return !f.isValid(); })) { me.contextSummary.setValue(tr('Select the coordinator and valid context references first.')); return; }
            me.automationContext.setLoading(tr('Loading authority and evidence preview...'));
            function current() { return S.alive(me) && serial === me.contextSerial && me.automationContext.isVisible(); }
            function failed() { if (S.alive(me)) { me.automationContext.setLoading(false); } if (current()) { me.contextSummary.setValue(tr('Context preview unavailable. No authority or evidence was accepted.')); } }
            S.api(node, 'pve-toolkit-qa-context', 'GET', params, function (data) {
                if (!current()) { if (S.alive(me)) { me.automationContext.setLoading(false); } return; }
                me.automationContext.setLoading(false);
                if (data.ok !== true || data.node !== node || data.read_only !== true || data.launch_authorized !== false || !Array.isArray(data.policies) || !Array.isArray(data.references)) { failed(); return; }
                me.policyField.store.loadData(data.policies.filter(function (r) { return r && /^[a-f0-9]{32}$/.test(r.id); }).map(function (r) { return {reference: r.id, label: r.id + ' · ' + (r.nodes || []).join(', ')}; }));
                me.browserEvidenceField.store.loadData(data.references.filter(function (r) { return r && /^[a-f0-9]{64}$/.test(r.reference); }).map(function (r) { return {reference: r.reference, label: r.reference + ' · ' + tr('Not verified')}; }));
                me.renderContext(data);
            }, failed, true, 60000);
        },

        renderContext: function (data) {
            var rows = [], me = this, labels = {observe: tr('Observe only'), 'capture-evidence': tr('Capture evidence'), 'capture-prepared': tr('Capture prepared state')};
            [[tr('Actor'), data.actor], [tr('Nodes'), (data.nodes || []).join(', ')], [tr('VM IDs'), (data.vmids || []).join(', ')],
                [tr('Storage'), (data.storages || []).join(', ')], [tr('Allowed operations'), (data.allowed_operations || []).map(function (v) { return labels[v] || v; }).join(', ')],
                [tr('Expires'), data.expires_at ? new Date(data.expires_at * 1000).toISOString() : ''],
                [tr('Authority'), data.authority_verified === true ? tr('Verified') : tr('Not verified')],
                [tr('Signed browser evidence SHA256'), data.evidence_verified === true ? tr('Verified') : tr('Not verified')]].forEach(function (row) { rows.push({name: row[0], value: row[1] || '-'}); });
            if (data.evidence_error) { rows.push({name: tr('Reason'), value: tr(data.evidence_error)}); }
            me.contextStore.loadData(rows);
            me.contextSummary.setValue(S.escape(tr('Read-only preview; up to 64 catalog entries. Launch rechecks authority, resources and evidence.')));
        },

        initComponent: function () {
            var me = this;
            me.initializeState(); me.createResults(); me.createActions(); me.createAutomationContext();
            me.items = [me.summary, me.grid, me.details];
            me.listeners = {
                afterrender: function () { me.restoreCampaign(); me.refreshLatest(); },
                beforedestroy: function () {
                    if(me.automationContext&&!me.automationContext.destroyed)me.automationContext.destroy();
                    me.generation += 1;
                    me.restoreGeneration += 1;
                    me.archiveGeneration += 1;
                    window.clearTimeout(me.pollTimer);
                    window.clearTimeout(me.archivePollTimer);
                }
            };
            Ext.panel.Panel.prototype.initComponent.call(me);
        },

        current: function(generation) {return S.alive(this) && generation === this.generation;},

        renderDetails: function(row) {
            var me=this;
            if(!me.details){return;}
            if(!row){me.details.update(S.escape(tr('Select a node to inspect topology, blockers and support evidence.')));return;}
            var labels=[[tr('Node'),'node'],[tr('Scope'),'scope'],[tr('Phase'),'phase'],[tr('Next qualification action'),'next'],[tr('Required topology'),'required'],[tr('Observed'),'observed'],[tr('Blocker'),'blocker'],[tr('Support bundle'),'bundle']];
            me.details.update('<dl>'+labels.map(function(pair){return '<dt><b>'+S.escape(tr(pair[0]))+'</b></dt><dd style="margin:0 0 6px;white-space:pre-wrap;overflow-wrap:anywhere;user-select:text">'+S.escape(row.get(pair[1])||tr('Not available'))+'</dd>';}).join('')+'</dl>');
        },

        resetCampaign: function() {
            var me=this,caps=Ext.state.Manager.get('GuiCap')||{},campaign=me.campaignId;
            if(!campaign||me.starting||me.resetting||!(caps.nodes&&caps.nodes['Sys.Modify'])||Object.keys(me.jobs).some(function(node){return ['queued','running','starting'].indexOf(me.jobs[node].status)>=0;})){return;}
            var nodes=Object.keys(me.jobs).filter(function(node){return me.resetAcknowledged[node]!==campaign;}).sort(),generation=me.generation;
            if(!nodes.length){return;}
            Ext.Msg.confirm(tr('New campaign'),S.escape(fmt('Archive inactive campaign {0} on nodes {1}? Job evidence is retained.',[campaign,nodes.join(', ')])),function(answer){
                if(answer!=='yes'||!me.current(generation)||me.campaignId!==campaign||me.resetting){return;}
                var g=++me.generation;++me.restoreGeneration;me.resetting=true;me.renderJobs();
                S.mapLimit(nodes,function(node,next){
                    if(!me.current(g)){next({node:node,ok:false,error:tr('View changed; request was not sent.')});return;}
                    S.api(node,'pve-toolkit-qa-campaign-reset','POST',{confirmation:'RESET '+campaign},function(){next({node:node,ok:true});},function(r){next({node:node,ok:false,error:S.apiErrorMessage(r,tr('Reset refused; finish active jobs. Completed resets retain evidence.'))});});
                },function(rows){
                    if(!me.current(g)){return;}
                    me.resetting=false;
                    rows.forEach(function(row){if(row.ok){me.resetAcknowledged[row.node]=campaign;}});
                    var failed=rows.filter(function(row){return !row.ok;});
                    // Keep campaign identity on a partial reset, so failed nodes can be retried explicitly.
                    if(!failed.length){me.campaignId=null;me.resetAcknowledged={};me.jobs={};me.nodeCompatibility={};me.compatibility=null;me.restoreCampaign();}
                    else {me.renderJobs();}
                    Ext.Msg.show({title:tr('New campaign'),buttons:Ext.Msg.OK,width:Math.min(700,Ext.getBody().getViewSize().width-32),msg:S.escape(tr(failed.length?tr('Campaign cleanup partially completed. Evidence is retained. Retry failed nodes after resolving their errors.'):tr('Campaign workspace archived. Job evidence is retained.')))+'<br><br>'+rows.map(function(row){return S.escape(row.node+': '+(row.ok?tr('Archived'):row.error));}).join('<br>')});
                });
            });
        },

        nextText: function (data) {
            var next = data && data.next || {}, text = next.operator_instruction || next.section || '';
            if (next.action_class === 'external-controller-required') {
                return tr('Standalone controller')+': '+text;
            }
            if (next.action_class === 'capture-ready') { return tr('Ready')+': '+text; }
            if (next.action_class === 'unsupported-topology') { return tr('Topology')+': '+text; }
            return text;
        },

        standaloneCard: function () {
            var jobs = this.jobs || {}, names = Object.keys(jobs).sort(), card = '';
            Ext.Array.each(names, function (node) {
                var next = jobs[node] && jobs[node].qualification && jobs[node].qualification.next || {};
                if (card || next.action_class !== 'external-controller-required') { return; }
                card = '<div class="pvetk-suite-bundle-card"><b>' + S.escape(tr('Standalone lifecycle:')) + '</b> ' +
                    S.escape(next.operator_instruction || '') + '<br><code>' +
                    S.escape(next.standalone_command || '') + '</code><br>' +
                    '' + S.escape(tr('After preparing the requested cluster state:')) + '<br><code>' +
                    S.escape(next.standalone_advance_command || '') + '</code></div>';
            });
            return card;
        },

        compatibilityText: function () {
            var c = this.compatibility;
            var scope='<div class="pvetk-suite-bundle-card">'+S.escape(fmt('Scope: cluster; coordinator {0}; campaign {1}',[this.coordinatorNode || '?',this.campaignId || tr('New')]))+'</div>';
            if (!c) { return scope; }
            return scope+'<div class="pvetk-suite-bundle-card"><b>' + S.escape(tr('Qualification runtime:')) + '</b> Suite ' +
                S.escape(c.suite_version || '?') + ' / QA ' + S.escape(c.package_version || '?') +
                ' / Core ' + S.escape(c.core_version || '?') + ' / payload ' +
                S.escape(String(c.qualification_payload_sha256 || '').slice(0, 16)) + '</div>';
        },

        renderJobs: function () {
            var me = this, rows = [], names = Array.from(new Set(Object.keys(me.jobs).concat(Object.keys(me.unavailableNodes||{})))).sort();
            if(!S.alive(me)){return;}
            var selected=me.grid.getSelectionModel().getSelection()[0],selectedNode=selected&&selected.get('node');
            var coordinatorJob = me.jobs[me.coordinatorNode] || {};
            var next = coordinatorJob.qualification && coordinatorJob.qualification.next || {};
            var capability = next.capability || {};
            var observed = capability.observed || {};
            var requirement = capability.required || next.case || {};
            var progress = coordinatorJob.qualification && coordinatorJob.qualification.progress || {};
            var matrix = progress.fault_matrix && progress.fault_matrix[coordinatorJob.qualification.local_platform] || {};
            var active = 0, pending = 0, unsupported = 0, ready = 0, failed = 0, passed = 0, unknown=0, uncertain=0;
            Ext.Array.each(names, function (node) {
                var job = me.jobs[node] || {status:'unavailable',error:tr('Offline / temporarily unavailable')}, bundle = job.support_bundle || {};
                var qstatus = job.qualification_status || '';
                if(job.poll_error||job.status==='unknown'||job.status==='unavailable'){uncertain+=1;}
                if(job.poll_error||!qstatus||qstatus==='unknown'||job.status==='unknown'||job.status==='unavailable'){unknown+=1;}
                if (['queued', 'running', 'starting'].indexOf(job.status) >= 0) { active += 1; }
                if (qstatus === 'pending') {
                    var jobNext = job.qualification && job.qualification.next || {};
                    if (node === me.coordinatorNode || !me.coordinatorNode) {
                        if (jobNext.action_class === 'capture-ready') { ready += 1; }
                        else if (jobNext.action_class === 'unsupported-topology') { unsupported += 1; }
                        else { pending += 1; }
                    }
                }
                if (qstatus === 'error' || job.status === 'error') { failed += 1; }
                if (qstatus === 'pass' && (node === me.coordinatorNode || !me.coordinatorNode)) { passed += 1; }
                var phase = job.phase || '';
                if (job.poll_error) {
                    phase = (phase ? phase + ' / ' : '') + fmt('Status retry {0}: {1}',[job.poll_failures || 1,job.poll_error]);
                }
                rows.push({
                    node: node,
                    status: job.poll_error?'unknown':(job.status || 'unknown'),
                    scope: fmt('Cluster campaign {0}; coordinator {1}; node {2}',[me.campaignId || job.campaign_id || '?',me.coordinatorNode || '?',node]),
                    qualification_status: job.poll_error?'unknown':qstatus,
                    progress: job.progress || 0,
                    phase: phase,
                    next: job.cancel_error || job.poll_error || job.error || (job.qualification && job.qualification.error) || (qstatus === 'error' && job.qualification_stderr) ||
                        ((me.coordinatorNode && node !== me.coordinatorNode) ?
                        fmt('Observer evidence only; follows coordinator {0}',[me.coordinatorNode]) : me.nextText(job.qualification)),
                    required: node === me.coordinatorNode && requirement.paths ?
                        fmt('{0} nodes / {1} LUNs / exactly {2} paths',[requirement.nodes,requirement.luns,requirement.paths]) : '',
                    observed: node === me.coordinatorNode && observed.available ?
                        fmt('{0} nodes / {1} LUNs / paths {2}',[observed.online_nodes,observed.total_luns,(observed.path_counts || []).join(', ')]) : '',
                    blocker: node === me.coordinatorNode && capability.status === 'CAPABILITY_UNKNOWN' ?
                        tr('Healthy baseline unavailable') :
                        (node === me.coordinatorNode && next.action_class === 'unsupported-topology' ?
                            tr('Insufficient topology') : (node === me.coordinatorNode && next.action_class === 'operator-required' ? tr('Operator fault required') : '')),
                    bundle: bundle.file || ''
                });
            });
            me.store.loadData(rows, false);
            var selectedRow=me.store.findRecord('node',selectedNode,0,false,true,true);
            if(selectedRow){me.grid.getSelectionModel().select(selectedRow);}else{me.renderDetails(null);}
            var kind = failed ? 'critical' : (active ? 'info' : ((pending || unsupported) ? 'warning' : (ready ? 'info' : 'success')));
            var msg = failed ? (active ? tr('Qualification failed; support evidence is still being collected.') :
                    fmt('{0} node(s) reported an error.',[failed])) :
                (active ? fmt('Qualification is running on {0} node(s).',[active]) :
                    (unsupported ? tr('Required topology is not available; see Required topology, Observed, and Blocker below.') :
                    (pending ? fmt('{0} node(s) require an operator action before qualification can continue.',[pending]) :
                        (ready ? fmt('{0} node(s) have verified topology and are ready to capture; click Continue qualification.',[ready]) :
                            fmt('{0} node(s) passed this qualification step.',[passed])))));
            if(!failed&&!active&&unknown){kind='warning';msg=fmt('Partial / unknown: {0} node(s) have unavailable status or incomplete evidence.',[unknown]);}
            if(uncertain&&active){kind='warning';msg=fmt('Status is unavailable on {0} node(s); {1} job(s) were last reported active. Retry status before starting or archiving a campaign.',[uncertain,active]);}
            if(!names.length){kind='info';msg=tr('No qualification jobs available. Refresh campaign status before running checks.');}
            var archive = me.lastArchive ?
                '<div class="pvetk-suite-bundle-card"><b>' + S.escape(tr('Cluster archive:')) + '</b> ' +
                S.escape(me.lastArchive.file || '') + ' (' + S.formatBytes(me.lastArchive.size || 0) + ')</div>' : '';
            var counts = matrix.cases_total ? '<div class="pvetk-suite-bundle-card"><b>' + S.escape(tr('Cases covered:')) + '</b> ' +
                (matrix.cases_covered === undefined ? matrix.cases_completed : matrix.cases_covered) +
                '/' + matrix.cases_total + ' &nbsp; <b>' + S.escape(tr('Applicable steps:')) + '</b> ' +
                matrix.steps_completed + '/' + (matrix.steps_applicable_total === undefined ?
                    matrix.steps_total : matrix.steps_applicable_total) + ' &nbsp; <b>' + S.escape(tr('Passed:')) + '</b> ' +
                matrix.cases_passed + ' &nbsp; <b>' + S.escape(tr('N/A:')) + '</b> ' + matrix.cases_not_applicable +
                (matrix.cases_not_applicable ? '<br>'+S.escape(tr('Adaptive coverage: N/A cases are not PASS and do not satisfy strict release acceptance.')) : '') +
                '</div>' : '';
            var rejected = (capability.rejected_luns || []).map(function (row) {
                return S.escape(row.id + ': ' + row.reason);
            }).join('<br>');
            if (rejected) { counts += '<div class="pvetk-suite-bundle-card"><b>' + S.escape(tr('Baseline LUNs incompatible with case:')) + '</b><br>' + rejected + '</div>'; }
            me.summary.update(S.statusHtml(kind, msg) + counts + me.compatibilityText() +
                me.standaloneCard() + archive);
            me.cancelBtn.setDisabled(!active);
            var incompatible=me.compatibilityProblem(me.compatibility), caps=Ext.state.Manager.get('GuiCap')||{}, modify=!!(caps.nodes&&caps.nodes['Sys.Modify']), retained=coordinatorJob.compatibility||{}, campaignProblem=me.campaignId&&me.compareCompatibility(me.compatibility||{},retained), workspaceMismatch=coordinatorJob.qualification&&coordinatorJob.qualification.code==='workspace_provenance_mismatch';
            Ext.Object.each(me.nodeCompatibility||{},function(node,meta){var problem=me.compatibilityProblem(meta);if(problem){incompatible += (incompatible?'; ':'')+node+': '+problem;}});
            me.runBtn.setDisabled(active || me.starting || me.resetting || !me.recoveryComplete || !!incompatible || !modify || !!campaignProblem || !!workspaceMismatch);
            me.continueBtn.setDisabled(active || me.starting || me.resetting || !me.recoveryComplete || !me.campaignId || !!incompatible || !modify || !!campaignProblem || !!workspaceMismatch);
            if(workspaceMismatch){incompatible += (incompatible?'; ':'')+tr('Saved campaign matrix differs. Use New campaign to archive it explicitly; evidence is retained.');}
            if(campaignProblem){incompatible += (incompatible?'; ':'')+tr('Retained campaign belongs to another payload. Use New campaign to archive it explicitly; evidence is retained.');}
            if(me.automationFields)me.automationFields.forEach(function(field){field.setReadOnly(active || me.starting || me.resetting || !modify);});
            me.cancelBtn.setDisabled(!active||me.resetting||!modify);me.refreshBtn.setDisabled(me.starting||me.resetting);me.newBtn.setDisabled(active||me.starting||me.resetting||!modify||!me.campaignId);
            if(incompatible){me.summary.update(S.statusHtml('warning',fmt('QA update required: {0}',[incompatible]))+me.compatibilityText()+archive);}
        },

        compatibilityProblem: function (meta) {
            if (!meta || !meta.ok) {
                return (meta && (meta.errors || [meta.error]) || []).filter(Boolean).join('; ') || tr('qualification runtime is incompatible');
            }
            var required = [
                'suite_version', 'flavor', 'package_version', 'core_version',
                'manifest_sha256', 'runner_sha256', 'qualification_payload_sha256'
            ];
            for (var i = 0; i < required.length; i += 1) {
                if (!meta[required[i]]) { return fmt('Missing compatibility field: {0}',[required[i]]); }
            }
            return '';
        },

        compareCompatibility: function (reference, current) {
            var fields = [
                'suite_version', 'flavor', 'package_version', 'core_version',
                'manifest_sha256', 'runner_sha256', 'qualification_payload_sha256'
            ];
            for (var i = 0; i < fields.length; i += 1) {
                if (String(reference[fields[i]] || '') !== String(current[fields[i]] || '')) {
                    return fmt('{0} differs across cluster nodes',[fields[i]]);
                }
            }
            return '';
        },

        preflight: function (done, fail) {
            var me = this,generation=me.generation;
            S.loadClusterNodeStates(function (states, nodes) {
                if(!me.current(generation)){return;}
                var online = Ext.Array.filter(nodes || [], function (row) {
                    return states[row.node] && states[row.node].online;
                });
                me.unavailableNodes={};Ext.Array.each(nodes||[],function(row){if(!states[row.node]||!states[row.node].online){me.unavailableNodes[row.node]=true;}});
                me.coordinatorNode = me.coordinatorFromNodes(nodes || []);
                if (!me.coordinatorNode || !states[me.coordinatorNode] || !states[me.coordinatorNode].online) {
                    Ext.Msg.alert(tr('Full Qualification'), S.escape(fmt('Qualification coordinator is offline; restore {0} before continuing.',[me.coordinatorNode || tr('Coordinator node')])));
                    if (fail) { fail(tr('Qualification coordinator is offline.')); }
                    return;
                }
                if (online.length !== (nodes || []).length) {
                    if (fail) { fail(tr('All configured cluster nodes must be online before QA admission.')); }
                    return;
                }
                if (!online.length) {
                    Ext.Msg.alert(tr('Full Qualification'), tr('No online cluster nodes are available.'));
                    if (fail) { fail(tr('No online cluster nodes are available.')); }
                    return;
                }
                S.mapLimit(online, function (row, next) {
                    if(!me.current(generation)){next({node:row.node,ok:false,error:tr('View changed; request was not sent.')});return;}
                    S.api(row.node, 'pve-toolkit-qa-status', 'GET', {}, function (data) {
                        var meta = data && data.compatibility || {};
                        var problem = me.compatibilityProblem(meta);
                        next({ node: row.node, ok: !problem, error: problem, compatibility: meta });
                    }, function (response) {
                        next({
                            node: row.node,
                            ok: false,
                            error: S.apiErrorMessage(response,tr('QA/support module unavailable'))
                        });
                    });
                }, function (results) {
                    if(!me.current(generation)){return;}
                    var errors = [], reference = null;
                    me.nodeCompatibility = {};
                    Ext.Array.each(results, function (row) {
                        if (!row.ok) {
                            errors.push(row.node + ': ' + row.error);
                            return;
                        }
                        me.nodeCompatibility[row.node] = row.compatibility;
                        if (!reference) {
                            reference = row.compatibility;
                            return;
                        }
                        var mismatch = me.compareCompatibility(reference, row.compatibility);
                        if (mismatch) { errors.push(row.node + ': ' + mismatch); }
                    });
                    if (errors.length) {
                        Ext.Msg.alert(
                            tr('Full Qualification'),
                            tr('Install the same compatible pve-toolkit-addon-qa payload on every online cluster node first.<br><br>') +
                            S.escape(errors.join('\n'))
                        );
                        if (fail) { fail(errors.join('; ')); }
                        return;
                    }
                    me.compatibility = reference;
                    done(online);
                });
            }, function (response) {
                if(!me.current(generation)){return;}
                var reason = S.apiErrorMessage(response,tr('Unable to list cluster nodes'));
                Ext.Msg.alert(tr('Full Qualification'), S.escape(reason));
                if (fail) { fail(reason); }
            });
        },


        coordinatorFromNodes: function (nodes) {
            var names = Ext.Array.map(nodes || [], function (row) { return row.node; }).filter(Boolean);
            names.sort();
            return names[0] || null;
        },

        newCampaignId: function () {
            var bytes = new Uint8Array(16), out = '', i;
            if (window.crypto && window.crypto.getRandomValues) {
                window.crypto.getRandomValues(bytes);
            } else {
                for (i = 0; i < bytes.length; i += 1) { bytes[i] = Math.floor(Math.random() * 256); }
            }
            for (i = 0; i < bytes.length; i += 1) { out += ('0' + bytes[i].toString(16)).slice(-2); }
            return out;
        },

        recoverableJob: function (data) {
            var job = data && (data.active || data.latest) || null;
            if (!job || !job.job || !job.campaign_id || job.campaign_reset) { return null; }
            if (data.active) { return job; }
            return job; // Retained failed/cancelled campaigns remain explicitly archivable.
        },

        restoreCampaign: function (done) {
            var me = this,generation=me.generation,restore=++me.restoreGeneration;
            var current=function(){return me.current(generation)&&restore===me.restoreGeneration;};
            me.admissionPartial=false;me.admissionRound=null;
            me.recoveryComplete = false;me.runBtn.setDisabled(true);me.continueBtn.setDisabled(true);
            S.loadClusterNodeStates(function (states, nodes) {
                if(!current()){return;}
                var online = Ext.Array.filter(nodes || [], function (row) {
                    return states[row.node] && states[row.node].online;
                });
                me.unavailableNodes={};Ext.Array.each(nodes||[],function(row){if(!states[row.node]||!states[row.node].online){me.unavailableNodes[row.node]=true;}});
                me.coordinatorNode = me.coordinatorFromNodes(nodes || []);
                if (!me.coordinatorNode || !states[me.coordinatorNode] || !states[me.coordinatorNode].online) {
                    me.recoveryComplete = false;me.compatibility=null;me.renderJobs();
                    me.summary.update(S.statusHtml('warning',tr('Qualification coordinator is offline.')));
                    if (done) { done(false); }
                    return;
                }
                S.mapLimit(online, function (row, next) {
                    if(!current()){next({node:row.node,data:{}});return;}
                    S.api(row.node, 'pve-toolkit-qa-status', 'GET', {}, function (data) {
                        if(!current()){next();return;}
                        data = data || {};
                        var admission=data.admission||{}, entry=(admission.jobs||{})[row.node];
                        if(admission.campaign&&!admission.retired){
                            if(admission.reset_started){
                                me.campaignId=admission.campaign;me.recoveryComplete=false;
                                (admission.reset_nodes||[]).forEach(function(node){me.resetAcknowledged[node]=admission.campaign;});
                            }
                            me.admissionRound=admission.round;me.admissionAdvance=!!admission.advance;
                            if(admission.automation && !me.policyField.getValue())me.policyField.setValue(admission.automation.policy_id || '');
                            if(admission.automation && (admission.nodes||[]).some(function(n){return !(admission.jobs||{})[n];})){
                                me.automationCampaignField.setValue(admission.campaign);me.automationRoundField.setValue(admission.round);me.browserEvidenceField.setValue(admission.automation.browser_evidence || '');
                            }
                            me.admissionPartial=(admission.nodes||[]).some(function(node){return !(admission.jobs||{})[node];});
                            if(entry&&!admission.reset_started){
                                S.api(row.node,'pve-toolkit-qa-run-status','GET',{job:entry.job},function(job){
                                    if(!current()){next();return;}
                                    if(job&&job.job===entry.job&&job.campaign_id===admission.campaign&&job.admission_round===admission.round){data.active=null;data.latest=job;}
                                    else {data.active=null;data.latest={job:entry.job,campaign_id:admission.campaign,status:'unknown',qualification_status:'unknown',error:tr('Reserved QA launch outcome is unknown; refresh evidence without replaying.'),compatibility:data.compatibility};}
                                    next({node:row.node,data:data});
                                },function(){if(!current()){next();return;}data.active=null;data.latest={job:entry.job,campaign_id:admission.campaign,status:'unknown',qualification_status:'unknown',error:tr('Reserved QA launch outcome is unknown; refresh evidence without replaying.'),compatibility:data.compatibility};next({node:row.node,data:data});});
                                return;
                            }
                            if(admission.reset_started){
                                data.active=null;data.latest=Ext.apply({},data.latest||{});
                                if((admission.reset_nodes||[]).indexOf(row.node)>=0){data.latest={campaign_id:admission.campaign,campaign_reset:true};}
                                else if(!data.latest.campaign_id){data.latest={job:'unstarted',campaign_id:admission.campaign,status:'deferred',qualification_status:'pending',admission_unstarted:true,compatibility:data.compatibility};}
                                next({node:row.node,data:data});return;
                            }
                            data.active=null;data.latest={job:'unstarted',campaign_id:admission.campaign,status:'deferred',qualification_status:'pending',admission_unstarted:true,compatibility:data.compatibility,error:tr('This node was not started in the admitted round. Continue resumes only unstarted nodes.')};
                        }
                        next({node: row.node, data: data});
                    }, function (r) { next({node:row.node,data:{compatibility:{ok:false,errors:[S.apiErrorMessage(r,tr('QA/support module unavailable'))]}}}); });
                }, function (rows) {
                    if(!current()){return;}
                    me.recoveryComplete = true;
                    var restored = me.applyRecoveredCampaign(online, rows);
                    if (done) { done(restored); }
                });
            }, function (r) {
                if(!current()){return;}
                me.recoveryComplete = false;me.compatibility=null;me.renderJobs();
                me.summary.update(S.statusHtml('warning',S.apiErrorMessage(r,tr('Unable to list cluster nodes'))));
                me.recoveryComplete = false;
                if (done) { done(false); }
            });
        },

        applyRecoveredCampaign: function (online, rows) {
            var me = this, jobs = {}, meta = {}, active = false, pending = false, coordinatorJob = null;
            Ext.Array.each(rows, function (row) {
                var job = me.recoverableJob(row.data), c = row.data.compatibility || {};
                meta[row.node] = c;
                if (row.node === me.coordinatorNode) { coordinatorJob = job; }
            });
            if (!coordinatorJob) {
                // A partial reset can archive the coordinator before another node
                // succeeds. Recover the remaining campaign without run admission.
                var retained=rows.map(function(row){return {node:row.node,job:me.recoverableJob(row.data)};}).filter(function(row){return !!row.job;});
                var ids=Array.from(new Set(retained.map(function(row){return row.job.campaign_id;})));
                me.compatibility=meta[me.coordinatorNode]||null;me.nodeCompatibility=meta;
                if(ids.length){
                    me.recoveryComplete=false;me.jobs={};me.campaignId=ids.length===1?ids[0]:null;
                    retained.forEach(function(row){me.jobs[row.node]=Ext.apply({node:row.node},row.job);if(['queued','running','starting'].indexOf(row.job.status)>=0){active=true;}});
                    rows.forEach(function(row){
                        var old=row.data.active||row.data.latest||{};
                        if(me.campaignId&&old.campaign_reset&&old.campaign_id===me.campaignId){me.resetAcknowledged[row.node]=me.campaignId;}
                        if(!me.jobs[row.node]){me.jobs[row.node]={node:row.node,status:me.resetAcknowledged[row.node]===me.campaignId&&me.campaignId?'archived':'unknown',qualification_status:'unknown',compatibility:meta[row.node],error:ids.length===1?(me.resetAcknowledged[row.node]===me.campaignId?tr('Coordinator workspace is already archived; finish cleanup on remaining nodes.'):fmt('Retained campaign evidence unavailable on {0}',[row.node])):tr('Conflicting retained campaign IDs. Resolve each node campaign before starting new qualification.')};}
                    });
                    me.renderJobs();if(active){me.poll(++me.generation);}return active;
                }
                // Freshly verified absence can admit a new run; a missing response
                // cannot silently revive a previously selected campaign.
                if(!me.campaignId){me.jobs={};}else{me.recoveryComplete=false;if(me.jobs[me.coordinatorNode]){me.jobs[me.coordinatorNode]=Ext.apply(Ext.apply({},me.jobs[me.coordinatorNode]),{status:'unknown',qualification_status:'unknown',error:fmt('Retained campaign evidence unavailable on {0}',[me.coordinatorNode])});}}
                Ext.Array.each(rows,function(row){if(!me.jobs[row.node]){me.jobs[row.node]={node:row.node,status:'unknown',error:me.compatibilityProblem(meta[row.node])};}});
                me.renderJobs();return false;
            }
            me.campaignId = coordinatorJob.campaign_id;
            Ext.Array.each(rows, function (row) {
                var job = me.recoverableJob(row.data);
                if (!job || job.campaign_id !== me.campaignId) {jobs[row.node]={node:row.node,status:'unknown',error:fmt('Retained campaign evidence unavailable on {0}',[row.node])};return;}
                jobs[row.node] = Ext.apply({node: row.node}, job);
                if(job.status==='unknown'){me.recoveryComplete=false;}
                if (['queued', 'running', 'starting'].indexOf(job.status) >= 0) { active = true; }
                if (row.node === me.coordinatorNode && job.qualification_status === 'pending') { pending = true; }
            });
            if (!jobs[me.coordinatorNode]) { return false; }
            me.jobs = jobs; me.nodeCompatibility = meta;
            me.compatibility = meta[me.coordinatorNode] || null;
            me.renderJobs();
            if (active) { me.poll(++me.generation); }
            return active || pending || coordinatorJob.qualification_status === 'pass';
        },

        pollDelay: function () {
            var me = this, maxFailures = 0;
            Ext.Object.each(me.pollFailures, function (node, count) {
                maxFailures = Math.max(maxFailures, Number(count || 0));
            });
            if (!maxFailures) { return 1500; }
            return Math.min(15000, 1500 * Math.pow(2, Math.min(maxFailures, 4)));
        },

        start: function (advance) {
            var me = this;
            var caps=Ext.state.Manager.get('GuiCap')||{};if(!(caps.nodes&&caps.nodes['Sys.Modify'])){return;}
            if (me.starting || Object.keys(me.jobs).some(function (node) {
                return ['queued', 'running', 'starting'].indexOf((me.jobs[node] || {}).status) >= 0;
            })) { return; }
            if (advance && !me.campaignId) {
                me.restoreCampaign(function (restored) {
                    if (restored) { me.start(true); return; }
                    Ext.Msg.alert(tr('Full Qualification'), tr('No retained coordinator campaign is available. Use Run full qualification only for a new campaign.'));
                });
                return;
            }
            if(me.resetting||!me.recoveryComplete||me.compatibilityProblem(me.compatibility)){return;}
            if(me.automationFields.some(function(field){return !field.isValid();})){me.automationContext.show();return;}
            var automation={lab_policy:me.policyField.getValue(),browser_evidence:me.browserEvidenceField.getValue(),campaign:me.automationCampaignField.getValue(),round:me.automationRoundField.getValue()};
            if(automation.browser_evidence && (!automation.lab_policy || !automation.round || !(me.campaignId || automation.campaign))){
                me.automationContext.show();Ext.Msg.alert(tr('Full Qualification'),tr('Signed browser evidence requires a lab policy and exact campaign/round IDs.'));return;
            }
            if(me.campaignId && automation.campaign && me.campaignId!==automation.campaign){Ext.Msg.alert(tr('Full Qualification'),tr('Automation campaign does not match retained evidence.'));return;}
            if(!me.admissionPartial && automation.round && automation.round===me.admissionRound){Ext.Msg.alert(tr('Full Qualification'),tr('Use a fresh round ID for new evidence.'));return;}
            var generation = ++me.generation;
            ++me.restoreGeneration;
            window.clearTimeout(me.pollTimer);
                    window.clearTimeout(me.archivePollTimer);
            me.starting = true;me.renderJobs();
            me.runBtn.setDisabled(true);
            me.continueBtn.setDisabled(true);
            me.summary.update(S.statusHtml('loading', tr('Preparing cluster qualification...')));
            me.preflight(function (nodes) {
                if (!me.current(generation)) { return; }
            if (!me.campaignId) { me.campaignId = automation.campaign || me.newCampaignId(); }
            var attempt = me.admissionPartial && me.admissionRound ? me.admissionRound : automation.round || me.newCampaignId();
            var roundAdvance = me.admissionPartial ? me.admissionAdvance : !!advance;
            me.jobs = {};
            me.pollFailures = {};
            me.lastArchive = null;
            me.archiveJob = null;
            me.archivePollFailures = 0;

                var unknown=false;
                var launch=function(row,next){
                    if(!me.current(generation)){next();return;}
                    me.jobs[row.node] = { node: row.node, status: 'starting', progress: 0 };
                    var params={campaign:me.campaignId,round:attempt,advance:(roundAdvance && row.node===me.coordinatorNode)?1:0};
                    if(automation.lab_policy)params.lab_policy=automation.lab_policy;
                    if(automation.browser_evidence)params.browser_evidence=automation.browser_evidence;
                    S.api(row.node, 'pve-toolkit-qa-run-start', 'POST', params, function (data) {
                        if(!me.current(generation)){next();return;}
                        me.jobs[row.node] = Ext.apply({ node: row.node }, data || {});
                        next();
                    }, function (response) {
                        if(!me.current(generation)){next();return;}
                        unknown=true;me.recoveryComplete=false;
                        me.jobs[row.node] = {
                            node: row.node,
                            status: 'unknown',
                            qualification_status: 'unknown',
                            error: S.apiErrorMessage(response,tr('Unable to start'))
                        };
                        next();
                    });
                };
                var complete=function(){
                    if(!me.current(generation)){return;}
                    me.starting = false;
                    me.renderJobs();
                    if(unknown){me.restoreCampaign();}else{me.poll(generation);}
                };
                var coordinator=nodes.filter(function(row){return row.node===me.coordinatorNode;})[0];
                launch(coordinator,function(){
                    if(!me.current(generation)){return;}
                    if(unknown){complete();return;}
                    S.mapLimit(nodes.filter(function(row){return row.node!==me.coordinatorNode;}),launch,complete);
                });
            }, function (reason) {
                if (!me.current(generation)) { return; }
                me.starting = false;
                me.summary.update(S.statusHtml('error', reason));
                me.compatibility=null;me.recoveryComplete=false;
                me.runBtn.setDisabled(true);me.continueBtn.setDisabled(true);
            });
        },

        validJobStatus: function (data, job) {
            return !!data && Ext.isObject(data) && data.job === job.job &&
                data.campaign_id === this.campaignId &&
                (!data.kind || data.kind === 'qualification') &&
                ['queued','starting','running','done','error','cancelled','deferred'].indexOf(data.status) >= 0 &&
                typeof data.progress === 'number' && isFinite(data.progress) && data.progress >= 0 && data.progress <= 100;
        },

        poll: function (generation) {
            var me = this;
            var names = Object.keys(me.jobs).filter(function (node) {
                return !me.jobs[node].admission_unstarted && me.jobs[node].job && ['queued', 'running', 'starting'].indexOf(me.jobs[node].status) >= 0;
            });
            if (!me.current(generation)) { return; }
            if (!names.length) {
                me.renderJobs();
                me.finishCluster();
                return;
            }
            S.mapLimit(names, function (node, next) {
                if(!me.current(generation)){next();return;}
                var job = me.jobs[node];
                S.api(node, 'pve-toolkit-qa-run-status', 'GET', { job: job.job }, function (data) {
                    if(!me.current(generation)){next();return;}
                    if (!me.validJobStatus(data, job)) {
                        me.pollFailures[node] = Number(me.pollFailures[node] || 0) + 1;
                        job.poll_failures = me.pollFailures[node];
                        job.poll_error = tr('Invalid job status for this node or campaign. Retained evidence was kept; refresh campaign status.');
                        next();
                        return;
                    }
                    me.pollFailures[node] = 0;
                    me.jobs[node] = Ext.apply({ node: node, cancel_error:job.cancel_error }, data);
                    next();
                }, function (response) {
                    if(!me.current(generation)){next();return;}
                    me.pollFailures[node] = Number(me.pollFailures[node] || 0) + 1;
                    job.poll_failures = me.pollFailures[node];
                    job.poll_error = S.apiErrorMessage(response,tr('Transient status request failed'));
                    next();
                });
            }, function () {
                if(!me.current(generation)){return;}
                me.renderJobs();
                me.pollTimer = window.setTimeout(function () { me.poll(generation); }, me.pollDelay());
            });
        },

        memberEvidence: function (node) {
            var job = this.jobs[node] || {};
            var bundle = job.support_bundle || {};
            var meta = this.nodeCompatibility[node] || job.compatibility || {};
            if (!bundle.ok || !bundle.file) { return null; }
            return {
                node: node,
                file: bundle.file,
                job: job.job || '',
                campaign_id: job.campaign_id || this.campaignId || '',
                job_status: job.status || '',
                qualification_status: job.qualification_status || '',
                qualification_exit: job.qualification_exit,
                phase: job.phase || '',
                completed_utc: job.completed_utc || '',
                suite_version: meta.suite_version || '',
                flavor: meta.flavor || '',
                qa_package_version: meta.package_version || '',
                core_version: meta.core_version || '',
                manifest_sha256: meta.manifest_sha256 || '',
                runner_sha256: meta.runner_sha256 || '',
                qualification_payload_sha256: meta.qualification_payload_sha256 || ''
            };
        },

        finishCluster: function () {
            var me = this, names = Object.keys(me.jobs).sort(), members = [],generation=me.generation;
            if (!S.alive(me)||me.archiveJob||me.archiveQueuedGeneration===generation) { return; }
            var coordinator = me.jobs[me.coordinatorNode] || {};
            if (coordinator.qualification_status !== 'pass') { me.renderJobs(); return; }
            Ext.Array.each(names, function (node) {
                var row = me.memberEvidence(node);
                if (row) { members.push(row); }
            });
            if (!names.length || members.length !== names.length) {
                me.summary.update(
                    S.statusHtml('warning', tr('Qualification finished, but a consolidated archive could not be created because one or more node support bundles are missing.')) +
                    me.compatibilityText()
                );
                return;
            }
            me.summary.update(S.statusHtml('loading', tr('Queueing consolidated cluster support archive...')) + me.compatibilityText());
            me.archiveQueuedGeneration=generation;
            S.api(me.coordinatorNode, 'pve-toolkit-qa-cluster-archive', 'POST', {
                members: Ext.encode(members)
            }, function (data) {
                if(!me.current(generation)){return;}
                if (data && data.deferred) {
                    me.archiveJob = null;
                    me.summary.update(
                        S.statusHtml('warning', data.reason || tr('Cluster archive deferred until all cluster nodes are online.')) +
                        me.compatibilityText()
                    );
                    return;
                }
                if (!data || !data.job) {
                    me.summary.update(S.statusHtml('error', tr('Cluster archive job was not queued.')) + me.compatibilityText());
                    return;
                }
                me.archiveJob = data;
                me.archivePollFailures = 0;
                me.pollArchive(data.job);
            }, function (response) {
                if(!me.current(generation)){return;}
                me.summary.update(
                    S.statusHtml('error', S.apiErrorMessage(response,tr('Unable to queue cluster archive'))) +
                    me.compatibilityText()
                );
            });
        },

        pollArchive: function (jobId) {
            var me = this, generation = me.generation;
            if (!S.alive(me)) { return; }
            S.api(me.coordinatorNode, 'pve-toolkit-qa-run-status', 'GET', { job: jobId }, function (data) {
                if (!S.alive(me) || generation !== me.generation) { return; }
                me.archivePollFailures = 0;
                me.archiveJob = data || {};
                if (data && ['queued', 'running', 'starting'].indexOf(data.status) >= 0) {
                    me.summary.update(
                        S.statusHtml('loading', fmt('Building consolidated cluster support archive: {0}% ({1})',[Math.round(S.number(data.progress || 0)),state(data.phase || 'running')])) +
                        me.compatibilityText()
                    );
                    me.archivePollTimer = window.setTimeout(function () { if (S.alive(me) && generation === me.generation) { me.pollArchive(jobId); } }, 1500);
                    return;
                }
                if (data && data.status === 'done' && data.file) {
                    me.lastArchive = data;
                    me.archiveJob = null;
                    me.renderJobs();
                    S.saveDownload(
                        me.coordinatorNode || me.nodename, 'pve-toolkit-support-bundle-download',
                        { file: data.file }, data.file
                    );
                    return;
                }
                if (data && data.status === 'deferred') {
                    me.archiveJob = null;
                    me.summary.update(
                        S.statusHtml('warning', data.reason || tr('Cluster archive deferred until all cluster nodes are online.')) +
                        me.compatibilityText()
                    );
                    return;
                }
                me.summary.update(
                    S.statusHtml('error', data && data.error || tr('Cluster archive job failed.')) +
                    me.compatibilityText()
                );
            }, function (response) {
                if (!S.alive(me) || generation !== me.generation) { return; }
                me.archivePollFailures += 1;
                if (me.archivePollFailures <= 4) {
                    me.archivePollTimer = window.setTimeout(function () { if (S.alive(me) && generation === me.generation) { me.pollArchive(jobId); } }, Math.min(15000, 1500 * Math.pow(2, me.archivePollFailures)));
                    return;
                }
                me.summary.update(
                    S.statusHtml('error', S.apiErrorMessage(response,tr('Unable to read cluster archive status'))) +
                    me.compatibilityText()
                );
            });
        },

        cancel: function() {
            var me=this,caps=Ext.state.Manager.get('GuiCap')||{};
            if(!(caps.nodes&&caps.nodes['Sys.Modify'])||me.resetting){return;}
            var names=Object.keys(me.jobs).filter(function(node){return me.jobs[node].job&&['queued','running','starting'].indexOf(me.jobs[node].status)>=0;});
            var generation=++me.generation;++me.restoreGeneration;
            window.clearTimeout(me.pollTimer);window.clearTimeout(me.archivePollTimer);me.cancelBtn.setDisabled(true);
            S.mapLimit(names,function(node,next){
                if(!me.current(generation)){next();return;}
                S.api(node,'pve-toolkit-qa-run-cancel','POST',{job:me.jobs[node].job},function(data){if(me.current(generation)){me.jobs[node]=Ext.apply({node:node},data||{});}next();},function(r){if(me.current(generation)){me.jobs[node].cancel_error=S.apiErrorMessage(r,tr('Cancellation request failed'));me.jobs[node].poll_error=me.jobs[node].cancel_error;me.jobs[node].poll_failures=1;}next();});
            },function(){if(me.current(generation)){me.renderJobs();me.poll(generation);}});
        },

        refreshLatest: function () {
            var me = this,generation=me.generation,request=++me.archiveGeneration;
            S.api(me.coordinatorNode || me.nodename, 'pve-toolkit-support-bundle-last', 'GET', {}, function (data) {
                if (me.current(generation) && request===me.archiveGeneration && data && data.file && String(data.file).indexOf('cluster-support') >= 0) {
                    me.lastArchive = data;
                    me.renderJobs();
                }
            }, function () {});
        },

        downloadLast: function () {
            var me = this,generation=me.generation;
            if (me.lastArchive && me.lastArchive.file) {
                S.saveDownload(
                    me.coordinatorNode || me.nodename,
                    'pve-toolkit-support-bundle-download',
                    { file: me.lastArchive.file },
                    me.lastArchive.file
                );
                return;
            }
            S.api(me.coordinatorNode || me.nodename, 'pve-toolkit-support-bundle-last', 'GET', {}, function (data) {
                if(!me.current(generation)){return;}
                if (data && data.file) {
                    me.lastArchive = data;
                    me.renderJobs();
                    S.saveDownload(
                        me.coordinatorNode || me.nodename,
                        'pve-toolkit-support-bundle-download',
                        { file: data.file },
                        data.file
                    );
                }
            }, function (response) {
                if(!me.current(generation)){return;}
                Ext.Msg.alert(tr('Full Qualification'),S.escape(S.apiErrorMessage(response,tr('No retained cluster archive'))));
            });
        }
    });

    S.supportExtensions.push({
        xtype: 'pveToolkitFullQualification',
        title: tr('Full Qualification'),
        iconCls: 'fa fa-check-square-o'
    });
}());
