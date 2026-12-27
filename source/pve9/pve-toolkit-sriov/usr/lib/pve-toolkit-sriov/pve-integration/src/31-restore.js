/* Node-local persisted PF/VF restore, reviewed independently of file backup rollback. */
(function () {
    'use strict';
    function tr(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.SRIOV;
    function enc(value) { return Ext.String.htmlEncode(String(value === undefined ? '' : value)); }
    function pci(value) { return typeof value === 'string' && /^(?:0000:)?[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]$/.test(value); }
    function count(value) { return Number.isSafeInteger(value) && value >= 0 && value <= 255; }
    function validMacObservation(row, desired) {
        var macs = row.observed_macs;
        if (!macs || typeof macs !== 'object' || Array.isArray(macs)
            || Object.keys(macs).length !== row.current_vfs || typeof row.mac_drift !== 'boolean'
            || (row.desired_vfs > 0 && !/^(?:[0-9a-f]{2}:){4}[0-9a-f]{2}$/.test(desired.mac_prefix))) return false;
        var mismatch = false;
        for (var i=0; i<row.current_vfs; i++) {
            var value = macs[String(i)];
            if (typeof value !== 'string' || !/^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$/.test(value)) return false;
            if (value !== desired.mac_prefix + ':' + i.toString(16).padStart(2,'0')) mismatch = true;
        }
        return row.mac_drift === (row.current_vfs === row.desired_vfs && mismatch);
    }
    function validScope(scope,node) {
        if (!scope || scope.node !== node || scope.operation !== 'persisted-vf-restore' || !Array.isArray(scope.rows)
            || !Array.isArray(scope.desired) || scope.rows.length !== scope.desired.length || !Array.isArray(scope.vmids)
            || scope.vmids.some(function(v){return !Number.isSafeInteger(v) || v<1 || v>999999999;}) || new Set(scope.vmids).size!==scope.vmids.length) { return false; }
        var seen = {};
        return scope.rows.every(function (row,index) {
            var desired = scope.desired[index];
            if (!row || !pci(row.pci) || seen[row.pci] || !desired || desired.pci !== row.pci || desired.iface_hint === undefined
                || !/^[A-Za-z0-9_.:-]{1,15}$/.test(row.iface || '') || !count(row.current_vfs) || !count(row.desired_vfs)
                || !Number.isSafeInteger(row.max_vfs) || row.max_vfs > 65535 || row.max_vfs < row.current_vfs || row.desired_vfs > row.max_vfs || desired.vf_count !== row.desired_vfs
                || typeof desired.reset_vfs !== 'boolean' || typeof desired.mac_prefix !== 'string'
                || row.recovery_needed !== undefined && typeof row.recovery_needed !== 'boolean'
                || typeof row.blocked !== 'boolean' || typeof row.changed !== 'boolean' || typeof row.reason !== 'string'
                || !validMacObservation(row, desired) || row.changed !== (row.current_vfs !== row.desired_vfs || row.mac_drift) || !Array.isArray(row.vfs)
                || row.vfs.length !== row.current_vfs || row.vfs.some(function (v) {return !pci(v);})
                || new Set(row.vfs).size !== row.vfs.length || !Array.isArray(row.owners)
                || row.owners.some(function (o) {return !o || !pci(o.pci) || !Number.isSafeInteger(o.vmid) || o.vmid < 1
                    || typeof o.name !== 'string' || typeof o.lock !== 'string' || typeof o.hostpci !== 'string'
                    || ['running','stopped'].indexOf(o.status) < 0;})
                || row.blocked !== ((row.changed || row.recovery_needed === true) && row.owners.some(function(o) {return o.status !== 'stopped' || !!o.lock;}))) { return false; }
            seen[row.pci] = true; return true;
        });
    }
    function impact(row) {
        return row.owners.map(function (owner) {
            return tr('VM') + ' ' + owner.vmid + (owner.name ? ' (' + owner.name + ')' : '') + ': '
                + tr(owner.status === 'running' ? 'Running' : 'Stopped') + (owner.lock ? ' · ' + owner.lock : '');
        }).join('; ') || tr('No VM assignments');
    }
    function open(node,reloadInventory) {
        var state = {generation:0,busy:false,loaded:false,allowed:false,sampled:0,scope:null,started:0,note:''};
        var observer=null,timer;
        var store=Ext.create('Ext.data.Store',{fields:['pci','iface','current_vfs','desired_vfs','owners','blocked','changed','mac_drift','recovery_needed','reason','outcome'],sorters:[{property:'pci',direction:'ASC'}]});
        var context=Ext.create('Ext.Component',{padding:10,ariaRole:'status',autoEl:{tag:'div',role:'status','aria-live':'polite'}});
        var details=Ext.create('Ext.Component',{padding:10,scrollable:true,height:100,html:''});
        var grid=Ext.create('Ext.grid.Panel',{border:false,flex:1,store:store,scrollable:true,
            viewConfig:{emptyText:tr('No persisted adapters. Configure an adapter first.'),deferEmptyText:false},columns:[
                {text:'PCI',dataIndex:'pci',width:110,renderer:enc},
                {text:tr('Interface'),dataIndex:'iface',width:105,renderer:enc},
                {text:tr('Current VFs'),dataIndex:'current_vfs',width:95},
                {text:tr('Desired VFs'),dataIndex:'desired_vfs',width:130},
                {text:tr('VM impact'),dataIndex:'owners',flex:1,minWidth:150,renderer:function(v,m,r){return enc(impact(r.data));}},
                {text:tr('Status'),dataIndex:'outcome',width:130,cellWrap:true,renderer:enc}
            ]});
        var win=Ext.create('Ext.window.Window',{title:tr('Restore persisted VFs'),modal:true,
            width:Math.min(1000,window.innerWidth-40),height:Math.min(560,window.innerHeight-50),resizable:true,
            layout:{type:'vbox',align:'stretch'},items:[context,grid,details],buttons:[
                {text:tr('Reload'),itemId:'reload',iconCls:'fa fa-refresh',handler:reload},
                {text:tr('Review & restore'),itemId:'restore',disabled:true,iconCls:'fa fa-undo',handler:review},
                {text:tr('Close'),handler:function(){win.close();}}
            ]});
        function live(generation){return !win.destroyed && state.generation === generation;}
        function fresh(){return state.loaded && performance.now()-state.sampled < S.reviewWindowMs;}
        function update(message){
            if(win.destroyed)return;
            if(typeof message==='string')state.note=message;
            win.down('#restore').setDisabled(state.busy || !fresh() || !state.allowed);
            win.down('#reload').setDisabled(state.busy);
            context.update('<b>'+enc(tr('Node'))+': '+enc(node)+'</b> · '+enc(state.note || (state.busy ? tr('Operation in progress')
                +' · '+Math.floor((performance.now()-state.started)/1000)+' s' : !fresh() ? tr('Reload required')
                    : !state.allowed ? tr('Read only or blocked: inspect adapter reasons and recovery status.') : tr('Fresh readiness'))));
        }
        function showDetails(){
            var record=grid.getSelectionModel().getSelection()[0];
            if(record)details.update('<b>'+enc(record.get('pci'))+'</b><br>'+enc(impact(record.data))+'<br>'
                +enc(tr('Native configuration locks cover PF/VF owner VMs only; new assignments, VM arrival, migration and direct root changes require separate coordination.'))+'<br>'+enc(record.get('recovery_needed')?tr('Interrupted restore: original VF ownership remains protected. Review restores the desired count and reapplies MACs; no automatic rollback.'):'')+'<br>'
                +enc(record.get('reason') ? PVEToolkitI18n.diagnostic(tr(record.get('reason'))) : record.get('recovery_needed') ? '' : tr('VF count changes may reset networking. Reviewed MAC drift can reapply MACs even when counts match.')));
        }
        function failure(error,generation){
            if(!live(generation))return;
            state.busy=false;state.loaded=false;state.allowed=false;update(tr('Check Jobs and reload before another action'));
            S.msgAlert(tr('Restore persisted VFs'),node+': '+S.errorText(error));
        }
        function readiness(data){return data && data.schema===1 && data.node===node && data.read_only===true
            && data.execution_rechecks_permissions===true && typeof data.recovery_required==='boolean'
            && data.actions && typeof data.actions.restore==='boolean' && validScope(data.scope,node);}
        function reload(){
            if(win.destroyed || state.busy)return;
            var generation=++state.generation,started=performance.now();state.loaded=false;state.allowed=false;state.busy=true;state.started=started;state.note='';update();grid.setLoading(true);
            S.api.get(node,'/restore/readiness').then(function(result){
                if(!live(generation))return;
                var data=result.data;
                if(!readiness(data) || data.actions.restore && (data.recovery_required || !data.scope.rows.length || data.scope.rows.some(function(r){return r.blocked;})))throw Error(tr('Invalid readiness response'));
                state.scope=data.scope;state.sampled=started;state.loaded=true;state.allowed=data.actions.restore;
                store.loadData(data.scope.rows.map(function(row){return Object.assign({},row,{outcome:tr(row.blocked?'Blocked':row.recovery_needed?'Recovery required':row.mac_drift?'MAC drift':row.changed?'Action required':'No changes')});}));
                if(store.getCount())grid.getSelectionModel().select(0);
                if(data.recovery_required)details.update(enc(tr('Manual recovery required; mutations blocked. Do not reboot.')));
                else if(store.getCount())showDetails();
                else details.update(enc(tr('No persisted adapters. Configure an adapter first.')));
            }).catch(function(error){if(live(generation)){store.removeAll();
                grid.getView().emptyText='<div class="x-grid-empty">'+enc(S.failure(error).text)+'</div>';grid.getView().refresh();
                failure(S.failure(error).text,generation);}})
                .finally(function(){if(live(generation)){state.busy=false;grid.setLoading(false);update();}});
        }
        function showResult(job,scope){
            var result=job.result,seen={};
            if(!result || result.node!==node || typeof result.ok!=='boolean' || !Array.isArray(result.results)
                || result.results.length!==scope.rows.length || result.results.some(function(row){
                    if(!row || seen[row.pci] || !scope.rows.some(function(r){return r.pci===row.pci;})
                        || ['applied','verified','failed','not_attempted'].indexOf(row.status)<0
                        || typeof row.changed!=='boolean' && !(row.status==='failed' && row.changed===null))return true;
                    seen[row.pci]=true;return false;
                }) || result.ok !== result.results.every(function(r){return ['applied','verified'].indexOf(r.status)>=0;})
                || (job.state==='success') !== result.ok)throw Error(tr('Invalid server response'));
            var labels={applied:tr('Applied'),verified:tr('Verified'),failed:tr('Failed'),not_attempted:tr('Not attempted')};
            store.loadData(scope.rows.map(function(row){var out=result.results.find(function(r){return r.pci===row.pci;});
                return Object.assign({},row,{outcome:labels[out.status],reason:out.error || ''});}));
            if(store.getCount())grid.getSelectionModel().select(0);showDetails();
            return result.ok;
        }
        function review(){
            if(win.destroyed || state.busy || !fresh() || !state.allowed){update();return;}
            var generation=state.generation,scope=state.scope,started=performance.now(),answered=false;
            state.busy=true;state.started=started;update();
            S.api.post(node,'/restore/plan',{}).then(function(planned){
                if(!live(generation))return;
                if(!planned || planned.schema!==1 || planned.node!==node || !validScope(planned.data,node)
                    || !S.sameData(planned.data,scope) || !/^[A-Za-z0-9_-]{32}$/.test(planned.confirm_token || '')
                    || !Number.isInteger(planned.confirm_expires) || planned.confirm_expires<=Date.now()/1000 || !fresh())throw Error(tr('Restore scope changed. Reload and review again.'));
                var nativeImpact=tr('Native start and config updates for these local VMs may wait or time out during restore:')+' '+(Array.from(new Set(scope.rows.reduce(function(ids,row){return ids.concat(row.owners.map(function(o){return o.vmid;}));},[]))).sort(function(a,b){return a-b;}).join(', ') || tr('None'));
                var message='<b>'+enc(tr('Node'))+': '+enc(node)+'</b><div style="max-height:200px;overflow:auto">'
                    +scope.rows.map(function(row){return enc(row.pci+' / '+row.iface+' · '+row.current_vfs+' → '+row.desired_vfs)+(row.mac_drift?' · '+enc(tr('MAC drift')):'')+'<br>'+enc(impact(row));}).join('<br><br>')+'</div><br>'
                    +enc(tr('VF count changes may reset networking. Reviewed MAC drift can reapply MACs even when counts match.'))+'<br>'
                    +enc(tr('No automatic reboot or rollback. A partial failure requires reviewing Jobs and current adapter state.'))+'<br><br><div style="max-height:100px;overflow:auto;overflow-wrap:anywhere">'+enc(nativeImpact)+'</div>';
                S.msgConfirm(tr('Restore persisted VFs'),message,function(choice){
                    if(answered)return;answered=true;
                    if(!live(generation))return;
                    if(choice!=='yes'){state.busy=false;update();return;}
                    if(!fresh() || performance.now()-started>=S.reviewWindowMs || planned.confirm_expires<=Date.now()/1000){failure(Error(tr('Reload required')),generation);return;}
                    state.loaded=false;state.allowed=false;update();
                    S.api.post(node,'/restore/apply',{confirm_token:planned.confirm_token}).then(function(accepted){
                        if(!live(generation))return;
                        if(!accepted.data || !/^[a-f0-9]{32}$/.test(accepted.data.id || ''))throw Error(tr('Invalid server response'));
                        observer=S.pollJob(node,accepted.data.id,function(job){
                            if(!live(generation))return;observer=null;
                            if(job.state!=='success' && !job.result){failure(Error(job.error || tr('Unknown error')),generation);return;}
                            try{
                                var ok=showResult(job,scope);state.busy=false;state.loaded=false;state.allowed=false;
                                update(ok ? tr('Completed') : tr('Partial failure: check each adapter and reload before retrying.'));
                                if(reloadInventory)reloadInventory();
                                if(ok)reload();
                            }catch(error){failure(error,generation);}
                        },function(error){observer=null;failure(error,generation);});
                    }).catch(function(error){failure(error,generation);});
                });
            }).catch(function(error){failure(error,generation);});
        }
        grid.getSelectionModel().on('selectionchange',showDetails);
        win.on('destroy',function(){state.generation++;if(timer)Ext.TaskManager.stop(timer);if(observer)observer();});
        win.persistedRestore={state:state,store:store,grid:grid,details:details,context:context,reload:reload,review:review,update:update};
        win.show();timer=Ext.TaskManager.start({interval:1000,run:function(){update();}});reload();return win;
    }
    S.persistedRestore={open:open,validScope:validScope};
}());
