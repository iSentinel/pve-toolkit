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

    function observedNodes(states, nodes) {
        // Visible inventory is not proof of complete cluster membership.
        if (!states || !Array.isArray(nodes) || !nodes.length || nodes.length > 32) { return null; }
        var names = new Set();
        for (var row of nodes) {
            if (!row || typeof row.node !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/.test(row.node) ||
                names.has(row.node) || !Object.prototype.hasOwnProperty.call(states, row.node) ||
                !states[row.node] || typeof states[row.node].online !== 'boolean') { return null; }
            names.add(row.node);
        }
        return Array.from(names).sort();
    }

    // The readiness producer has a fixed set of diagnostic requirements.
    var prerequisiteScopes = {
        Runtime: {'Matching Suite / Core / QA payload':'runtime'},
        Packages: {'Suite modules':'runtime','pve-toolkit-core':'runtime',
            'pve-toolkit-addon-qa':'runtime','pve-toolkit-storage':'runtime',
            'pve-toolkit-sriov':'runtime','pve-toolkit-timesync':'runtime','pve-toolkit-vnvme':'runtime'},
        Tools: {pvesh:'runtime',qm:'stage',ssh:'runtime',tar:'runtime',nvme:'stage',
            multipath:'stage',ip:'stage',iperf3:'performance',ib_write_bw:'performance',
            ib_send_lat:'performance',chronyc:'stage','pve-toolkit-sriovctl':'stage',
            'python3-loguru':'runtime','python3-cryptography':'runtime'},
        'SR-IOV': {'Configured physical functions and VFs':'stage',
            'IOMMU / packages / modules / boot state':'stage','Local preflight':'stage'},
        VM: {'Disposable test VM candidates':'stage'},
        Storage: {'Remote LUNs and paths':'stage'},
        Topology: {'Exactly four paths per LUN':'stage','Three-node scenarios':'stage'},
        Lab: {'SSH / guest agent / fault control':'stage'},
        Cluster: {'Visible cluster nodes':'runtime'}
    };

    function prerequisiteTimestamp(value) {
        if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$/.test(value)) { return false; }
        var stamp = Date.parse(value);
        return Number.isFinite(stamp) && new Date(stamp).toISOString() === value.slice(0,19)+'.000Z';
    }

    function completePrerequisiteClaims(seen) {
        var required = ['Runtime','Tools','VM','Storage','Lab','Cluster'];
        if (!required.every(category=>Object.keys(prerequisiteScopes[category]).every(
            name=>seen.has(category+'/'+name)))) { return false; }
        if (!seen.has('Topology/Exactly four paths per LUN')) { return false; }
        var packages = Object.keys(prerequisiteScopes.Packages).filter(name=>name !== 'Suite modules');
        var count = packages.filter(name=>seen.has('Packages/'+name)).length;
        return seen.has('Packages/Suite modules') ? count === 0 : count === packages.length;
    }

    function prerequisiteProjection(data,node) {
        if (!data || data.ok !== true || data.read_only !== true || data.qualification_pass !== false ||
            data.node !== node || typeof data.runtime_ready !== 'boolean' ||
            !['Ready','Partial','Action required'].includes(data.state) || !prerequisiteTimestamp(data.checked_at) ||
            !Array.isArray(data.checks) || !data.checks.length || data.checks.length > 32) { return null; }
        var seen = new Set(), projected = [];
        for (var row of data.checks) {
            if (!row || typeof row.category !== 'string' || typeof row.requirement !== 'string' ||
                !Object.prototype.hasOwnProperty.call(prerequisiteScopes,row.category) ||
                !Object.prototype.hasOwnProperty.call(prerequisiteScopes[row.category],row.requirement) ||
                prerequisiteScopes[row.category][row.requirement] !== row.scope ||
                !['Ready','Unknown','Action required'].includes(row.state) ||
                typeof row.reason !== 'string' || row.reason.length > 1600 ||
                typeof row.action !== 'string' || row.action.length > 512) { return null; }
            var key = row.category + '/' + row.requirement;
            if (seen.has(key)) { return null; }
            seen.add(key);
            projected.push({node:node,category:row.category,requirement:row.requirement,
                scope:row.scope,checked_at:data.checked_at,
                state:row.state === 'Ready' ? tr('Reported ready (unverified)') : tr(row.state),
                reason:tr('Server-reported diagnostic claim; native authority and freshness not verified.'),
                action:tr('Verify prerequisites independently; QA execution remains held.')});
        }
        var blocked = data.checks.some(row=>row.state === 'Action required');
        var unknown = data.checks.some(row=>row.state === 'Unknown');
        var runtimeReady = !data.checks.some(row=>row.scope === 'runtime' && row.state !== 'Ready');
        if (!completePrerequisiteClaims(seen) || data.state !== (blocked?'Action required':unknown?'Partial':'Ready') ||
            data.runtime_ready !== runtimeReady) { return null; }
        return projected;
    }

    function unavailablePrerequisite(node) {
        return {node:node,category:tr('Node'),requirement:tr('QA prerequisites'),
            state:tr('Unavailable'),reason:tr('Observation unavailable or invalid.'),
            action:tr('Refresh read-only prerequisites; QA execution remains held.'),scope:'node'};
    }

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
            me.listeners={afterrender:function(){me.reload();},beforedestroy:function(){++me.generation;window.clearTimeout(me.previewTimer);}};
            Ext.window.Window.prototype.initComponent.call(me);
        },
        projectPrerequisites: prerequisiteProjection,
        reload:function(){
            var me=this,g=++me.generation,started=performance.now();
            var current=function(){return S.alive(me)&&g===me.generation;};
            window.clearTimeout(me.previewTimer);
            me.checkedAt=null;me.store.removeAll();me.details.update('');
            me.grid.setLoading(true);me.refreshBtn.setDisabled(true);
            me.note.update(S.escape(tr('Loading read-only prerequisites for visible cluster nodes...')));
            function unavailable(message){
                if(!current()){return;}
                ++me.generation;window.clearTimeout(me.previewTimer);me.checkedAt=null;
                me.store.removeAll();me.details.update('');me.grid.setLoading(false);me.refreshBtn.setDisabled(false);
                me.note.update(S.escape(tr(message)));
            }
            function deadline(){unavailable('Prerequisite observation unavailable or expired. Recheck read-only status.');}
            me.previewTimer=window.setTimeout(deadline,60000);
            function withinBudget(){
                if(!current()){return false;}
                if(performance.now()-started>=60000){deadline();return false;}
                return true;
            }
            S.loadClusterNodeStates(function(states,nodes){
                if(!withinBudget()){return;}
                var names=observedNodes(states,nodes);
                if(!names){deadline();return;}
                S.mapLimit(names,function(node,next){
                    if(!withinBudget()||!states[node].online){next([unavailablePrerequisite(node)]);return;}
                    S.api(node,'pve-toolkit-qa-prerequisites','GET',{},function(data){
                        next(withinBudget()?(prerequisiteProjection(data,node)||[unavailablePrerequisite(node)]):[]);
                    },function(){next([unavailablePrerequisite(node)]);},55000);
                },function(results){
                    if(!withinBudget()){return;}
                    window.clearTimeout(me.previewTimer);
                    me.store.loadData([].concat.apply([],results));me.checkedAt=performance.now();
                    me.grid.setLoading(false);me.refreshBtn.setDisabled(false);
                    me.note.update(S.escape(tr('Visible node diagnostic claims only. Membership, freshness and QA admission not verified.')));
                    me.previewTimer=window.setTimeout(deadline,60000);
                },current);
            },deadline,true);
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
                    tr('QA execution is held. Refresh to observe retained claims.')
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
                viewConfig: {emptyText: tr('No retained job claims available. Refresh read-only status.'), deferEmptyText: false, enableTextSelection: true},
                columns: [
                    {text: tr('Node'), dataIndex: 'node', flex: 1, minWidth: 130, renderer: cell},
                    {text: tr('Job claim'), dataIndex: 'status', width: 95, renderer: function(v, meta) {var label=state(v || 'unknown');cell(label,meta);return S.badge('warning',label);}},
                    {text: tr('Qualification claim'), dataIndex: 'qualification_status', width: 125, renderer: function(v, meta) {var label=v==='delegated'?tr('Observer evidence'):(v==='pending'?tr('Evidence required'):state(v || 'unknown'));cell(label,meta);return S.badge('warning',label);}},
                    {text: tr('Reported progress'), dataIndex: 'progress', width: 85, renderer: function(v) {return typeof v === 'number' && Number.isFinite(v) ? Math.round(v)+'%' : tr('Unknown');}},
                    {text: tr('Admission'), dataIndex: 'next', flex: 2, minWidth: 180, renderer: cell}
                ],
                listeners: {selectionchange: function(model, rows) {me.renderDetails(rows[0]);}, rowdblclick: function() {me.details.expand();}}
            });
            me.details = Ext.create('Ext.panel.Panel', {
                title: tr('Selected node details'), height: 170, minHeight: 100,
                collapsible: true, scrollable: true, bodyPadding: 8,
                html: S.escape(tr('Select a node to inspect retained diagnostic claims.'))
            });
        },

        createActions: function () {
            var me = this;
            me.refreshBtn = Ext.create('Ext.button.Button', {text: tr('Refresh campaign'), iconCls:'fa fa-refresh', handler:function(){if(!me.starting&&!me.resetting){me.restoreCampaign();}}});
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
                text: tr('Download last cluster archive'), iconCls: 'fa fa-download', disabled: true,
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
            result.on('change', function () { me.invalidateContext(); });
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
                scrollable: true, bodyPadding: 12, layout: 'anchor', listeners: {hide: function () { me.invalidateContext(); }}, items: me.automationFields.concat([
                    {xtype: 'displayfield', value: tr('Signed evidence must match the approved policy, build, campaign and round. Schema presence is not browser test evidence.')},
                    me.contextSummary, {xtype: 'grid', anchor: '100%', height: 170, store: me.contextStore,
                        viewConfig: {deferEmptyText: false, emptyText: S.escape(tr('No context preview available.'))},
                        columns: [{text: tr('Object'), dataIndex: 'name', width: 180, renderer: cell}, {text: tr('Details'), dataIndex: 'value', flex: 1, renderer: cell}]},
                    {xtype: 'displayfield', value: tr('Diagnostic references only. QA execution is held.')}]),
                buttons: [{text: tr('Reload policy and evidence preview'), handler: function () { me.loadContext(); }},
                    {text: tr('Close'), handler: function () { me.automationContext.hide(); }}]});
            me.tbar.items.splice(1, 0, {text: tr('QA automation context'), iconCls: 'fa fa-cog', handler: function () { me.automationContext.show(); }});
        },

        contextValues: function () {
            var fields = this.automationFields, params = {};
            ['policy', 'evidence', 'campaign', 'round'].forEach(function (key, index) {
                if (fields[index].getValue()) { params[key] = fields[index].getValue(); }
            });
            return params;
        },

        invalidateContext: function () {
            this.contextSerial = (this.contextSerial || 0) + 1;
            if (this.contextStore) { this.contextStore.removeAll(); }
            if (this.contextSummary) { this.contextSummary.setValue(tr('Context changed. Reload the read-only preview.')); }
            if (this.automationContext) { this.automationContext.setLoading(false); }
        },

        contextProjection: function (data, node, params) {
            // Only diagnostic claims from the held API contract are displayed.
            if (!data || data.ok !== true || data.node !== node || data.read_only !== true ||
                data.launch_authorized !== false || data.authority_verified !== false ||
                data.evidence_verified !== false || data.publication_allowed !== false ||
                data.catalog_complete_verified !== false || data.bounded_catalog !== 64 ||
                !['observed-held','unavailable'].includes(data.catalog_state) ||
                typeof data.signature_bytes_match !== 'boolean' ||
                !Array.isArray(data.policies) || data.policies.length > 64 ||
                !Array.isArray(data.references) || data.references.length > 64) { return null; }
            var policyIds = new Set(), referenceIds = new Set(), policies = [], references = [];
            for (var p of data.policies) {
                if (!p || typeof p.id !== 'string' || !/^[a-f0-9]{32}$/.test(p.id) ||
                    p.authority_verified !== false || policyIds.has(p.id)) { return null; }
                policyIds.add(p.id); policies.push({reference:p.id,label:p.id+' · '+tr('Not verified')});
            }
            for (var r of data.references) {
                if (!r || typeof r.reference !== 'string' || !/^[a-f0-9]{64}$/.test(r.reference) ||
                    r.verified !== false || referenceIds.has(r.reference)) { return null; }
                referenceIds.add(r.reference); references.push({reference:r.reference,label:r.reference+' · '+tr('Not verified')});
            }
            if (data.catalog_state === 'unavailable' && (policies.length || references.length || data.signature_bytes_match)) { return null; }
            params = params || {};
            if (data.signature_bytes_match && (!params.policy || !params.evidence || !params.campaign || !params.round ||
                data.policy_id !== params.policy || !policyIds.has(params.policy) || !referenceIds.has(params.evidence))) { return null; }
            return {policies:policies,references:references,signature_bytes_match:data.signature_bytes_match,
                catalog_state:data.catalog_state};
        },

        loadContext: function () {
            var me = this, node = me.coordinatorNode || me.nodename || (window.Proxmox && Proxmox.NodeName);
            me.invalidateContext();
            me.policyField.store.removeAll(); me.browserEvidenceField.store.removeAll();
            var params = me.contextValues(), serial = ++me.contextSerial;
            if (!node || me.automationFields.some(function(f){return !f.isValid();})) {
                me.contextSummary.setValue(tr('Select the coordinator and valid context references first.')); return;
            }
            me.automationContext.setLoading(tr('Loading diagnostic evidence preview...'));
            function current(){return S.alive(me) && serial === me.contextSerial && me.automationContext.isVisible();}
            function failed(){
                if (!current()) { return; }
                me.automationContext.setLoading(false);
                me.contextSummary.setValue(tr('Context preview unavailable. No authority or evidence was accepted.'));
            }
            S.api(node,'pve-toolkit-qa-context','GET',params,function(data){
                if (!current()) { return; }
                var projected = me.contextProjection(data,node,params);
                if (!projected) { failed(); return; }
                me.automationContext.setLoading(false);
                me.policyField.store.loadData(projected.policies);
                me.browserEvidenceField.store.loadData(projected.references);
                if (current()) { me.renderContext(projected); }
            },failed,60000);
        },

        renderContext: function (data) {
            var rows = [{name:tr('Authority'),value:tr('Not verified')},
                {name:tr('Signature and artifact bytes'),value:data.signature_bytes_match === true ?
                    tr('Match (supplied policy only)') : tr('Not verified')},
                {name:tr('Catalog completeness'),value:tr('Not verified')},
                {name:tr('Execution'),value:tr('HOLD')}];
            this.contextStore.loadData(rows);
            this.contextSummary.setValue(S.escape(tr('Read-only held preview; up to 64 catalog entries. Signature agreement is not authority.')));
        },

        initComponent: function () {
            var me = this;
            me.initializeState(); me.createResults(); me.createActions(); me.createAutomationContext();
            me.items = [me.summary, me.grid, me.details];
            me.listeners = {
                afterrender: function () { me.restoreCampaign(); },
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
            if(!row){me.details.update(S.escape(tr('Select a node to inspect retained diagnostic claims.')));return;}
            var labels=[[tr('Node'),'node'],[tr('Scope'),'scope'],[tr('Phase'),'phase'],[tr('Admission'),'next'],[tr('Reported job ID'),'observed'],[tr('Blocker'),'blocker']];
            me.details.update('<dl>'+labels.map(function(pair){return '<dt><b>'+S.escape(tr(pair[0]))+'</b></dt><dd style="margin:0 0 6px;white-space:pre-wrap;overflow-wrap:anywhere;user-select:text">'+S.escape(row.get(pair[1])||tr('Not available'))+'</dd>';}).join('')+'</dl>');
        },

        resetCampaign: function() {
            // Native execution, archive collection and download remain unqualified.
            return;
        },

        observedNodes: observedNodes,

        recoverableJob: function (data, node) {
            // Keep a narrow, typed projection. Never restore action instructions.
            if (!data || data.ok !== true || data.lifecycle_verified !== false ||
                data.removal_held !== true || data.multiple_active_claims !== false) { return null; }
            var job = data.active || data.latest;
            if (!job || job.lifecycle_verified !== false || job.campaign_reset ||
                (job.node !== undefined && job.node !== node) ||
                (job.kind !== undefined && job.kind !== 'qualification') ||
                typeof job.job !== 'string' || !/^[a-f0-9]{32}$/.test(job.job) ||
                typeof job.campaign_id !== 'string' || !/^[a-f0-9]{32}$/.test(job.campaign_id) ||
                !['queued','starting','running','done','error','cancelled','deferred'].includes(job.status) ||
                (data.active && !['queued','starting','running'].includes(job.status))) { return null; }
            var q = ['pass','error','pending','delegated','unknown'].includes(job.qualification_status) ?
                job.qualification_status : 'unknown';
            var progress = typeof job.progress === 'number' && Number.isFinite(job.progress) &&
                job.progress >= 0 && job.progress <= 100 ? job.progress : null;
            return {job:job.job,campaign_id:job.campaign_id,status:job.status,
                qualification_status:q,progress:progress,lifecycle_verified:false};
        },

        renderJobs: function () {
            var me = this;
            if (!S.alive(me)) { return; }
            var selected = me.grid.getSelectionModel().getSelection()[0];
            var rows = Object.keys(me.jobs).sort().map(function(node) {
                var job = me.jobs[node];
                return {node:node,status:job.status || 'unknown',
                    qualification_status:job.qualification_status || 'unknown',
                    progress:job.progress === undefined ? null : job.progress,
                    scope:job.campaign_id || tr('Unavailable'),
                    next:tr('HOLD — no execution authorized'),
                    phase:tr('Historical claim only'),
                    observed:job.job || tr('Unavailable'),
                    blocker:tr('Lifecycle and native authority not verified')};
            });
            me.store.loadData(rows, false);
            var selectedRow = selected && me.store.findRecord('node',selected.get('node'),0,false,true,true);
            if (selectedRow) { me.grid.getSelectionModel().select(selectedRow); } else { me.renderDetails(null); }
            var message = me.observationMessage || tr('Retained status unavailable. Refresh the read-only observation.');
            me.summary.update(S.statusHtml('warning',tr('QA execution and archive download are held. Retained claims are not verified.')) +
                S.statusHtml('info',message));
            [me.runBtn,me.continueBtn,me.cancelBtn,me.newBtn,me.downloadBtn].forEach(function(btn){btn.setDisabled(true);});
        },

        applyRecoveredCampaign: function (names, rows) {
            var me = this, jobs = Object.create(null), seen = new Set(), campaigns = new Set();
            names.forEach(function(node){jobs[node] = {status:'unknown'};});
            rows.forEach(function(row){
                if (!row || !Object.prototype.hasOwnProperty.call(jobs,row.node)) { return; }
                if (seen.has(row.node)) { jobs[row.node] = {status:'unknown'}; return; }
                seen.add(row.node);
                var job = me.recoverableJob(row.data,row.node);
                if (job) { jobs[row.node] = job; }
            });
            Object.keys(jobs).forEach(function(node){if(jobs[node].campaign_id){campaigns.add(jobs[node].campaign_id);}});
            me.jobs = jobs;
            me.campaignId = null;
            me.recoveryComplete = false;
            me.observationMessage = campaigns.size > 1 ? tr('Conflicting historical campaign claims. No campaign selected.') :
                tr('Visible node observations only; no complete membership, freshness or qualification verified.');
            me.renderJobs();
            return false;
        },

        restoreCampaign: function (done) {
            var me = this, generation = ++me.generation;
            var current = function(){return me.current(generation);};
            window.clearTimeout(me.pollTimer);
            me.invalidateContext();
            me.jobs = Object.create(null); me.campaignId = null; me.coordinatorNode = null;
            me.recoveryComplete = false; me.lastArchive = null;
            me.observationMessage = tr('Loading read-only retained claims...'); me.renderJobs();
            function fail(){
                if (!current()) { return; }
                ++me.generation; window.clearTimeout(me.pollTimer);
                me.jobs = Object.create(null); me.coordinatorNode = null;
                me.invalidateContext();
                me.observationMessage = tr('Retained status unavailable. Refresh the read-only observation.');
                me.renderJobs(); if (done) { done(false); }
            }
            me.pollTimer = window.setTimeout(fail,45000);
            S.loadClusterNodeStates(function(states,nodes){
                if (!current()) { return; }
                var names = me.observedNodes(states,nodes);
                if (!names) { fail(); return; }
                me.coordinatorNode = names[0];
                S.mapLimit(names,function(node,next){
                    if (!current() || !states[node].online) { next({node:node}); return; }
                    S.api(node,'pve-toolkit-qa-status','GET',{},function(data){
                        next({node:node,data:data});
                    },function(){next({node:node});},8000);
                },function(rows){
                    if (!current()) { return; }
                    window.clearTimeout(me.pollTimer);
                    me.applyRecoveredCampaign(names,rows);
                    me.pollTimer = window.setTimeout(function(){
                        if (!current()) { return; }
                        ++me.generation; me.jobs = Object.create(null);
                        me.observationMessage = tr('Retained observation expired. Refresh read-only status.');
                        me.renderJobs();
                    },60000);
                    if (done) { done(false); }
                },current);
            },fail,true);
        },

        start: function (advance) {
            // Native execution, archive collection and download remain unqualified.
            return;
        },

        poll: function () {
            // Historical claims never schedule further requests automatically.
            return;
        },

        finishCluster: function () {
            // Native execution, archive collection and download remain unqualified.
            return;
        },

        pollArchive: function (jobId) {
            // Native execution, archive collection and download remain unqualified.
            return;
        },

        cancel: function() {
            // Native execution, archive collection and download remain unqualified.
            return;
        },

        refreshLatest: function () {
            // Legacy archive metadata cannot authorize a download or prove identity.
            this.lastArchive = null;
        },

        downloadLast: function () {
            // Native execution, archive collection and download remain unqualified.
            return;
        }
    });

    S.supportExtensions.push({
        xtype: 'pveToolkitFullQualification',
        title: tr('Full Qualification'),
        iconCls: 'fa fa-check-square-o'
    });
}());
