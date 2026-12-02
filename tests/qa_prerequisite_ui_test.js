/* Offline tests for the held prerequisite preview. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../addons/qa/pve-toolkit-addon-qa/usr/share/pve-manager/js/pve-toolkit-pve-optional-qa-support.js'), 'utf8');

function report() {
    const checks = [];
    function add(category, requirement, scope, state = 'Ready') {
        checks.push({category,requirement,scope,state,reason:'raw secret',action:'raw command'});
    }
    add('Runtime','Matching Suite / Core / QA payload','runtime');
    add('Packages','Suite modules','runtime','Unknown');
    for (const name of ['pvesh','ssh','tar','python3-loguru','python3-cryptography']) add('Tools',name,'runtime');
    for (const name of ['qm','nvme','multipath','ip','chronyc','pve-toolkit-sriovctl']) add('Tools',name,'stage');
    for (const name of ['iperf3','ib_write_bw','ib_send_lat']) add('Tools',name,'performance');
    add('VM','Disposable test VM candidates','stage','Unknown');
    add('Storage','Remote LUNs and paths','stage','Unknown');
    add('Topology','Exactly four paths per LUN','stage','Unknown');
    add('Lab','SSH / guest agent / fault control','stage','Unknown');
    add('Cluster','Visible cluster nodes','runtime','Unknown');
    return {ok:true,read_only:true,qualification_pass:false,node:'node1',runtime_ready:false,
        state:'Partial',checked_at:'2026-12-02T03:00:00+00:00',checks};
}
function fixture() {
    const classes = {}, requests = [], census = [], timers = new Map();
    let seq = 0, now = 0, rows = [], note = '', loading = false;
    const S = {escape:v=>v,alive:()=>true,api:(...args)=>requests.push(args),
        loadClusterNodeStates:(ok,fail,force)=>census.push({ok,fail,force}),
        mapLimit:(names,worker,finish,current)=>{
            const results=[]; names.forEach(node=>worker(node,row=>{
                results.push(row); if(results.length===names.length&&current())finish(results);
            }));
        }};
    vm.runInNewContext(source,{window:{PVEToolkit:S,
        setTimeout:(fn,ms)=>{timers.set(++seq,{fn,ms});return seq;},
        clearTimeout:id=>timers.delete(id)},Ext:{define:(name,def)=>{classes[name]=def;}},
        performance:{now:()=>now},gettext:v=>v});
    const qa=classes['PVEToolkit.QAPrerequisites'];
    const me={...qa,generation:0,store:{removeAll:()=>{rows=[];},loadData:v=>{rows=v;}},
        details:{update(){}},note:{update:v=>{note=v;}},grid:{setLoading:v=>{loading=v;}},
        refreshBtn:{setDisabled(){}}};
    return {me,requests,census,timers,rows:()=>rows,note:()=>note,loading:()=>loading,advance:ms=>{now+=ms;}};
}

test('prerequisite projection requires complete diagnostic claims and strips arbitrary text',()=>{
    const {me}=fixture(), data=report();
    const rows=me.projectPrerequisites(data,'node1');
    assert.equal(rows.length,data.checks.length);
    assert.equal(rows[0].state,'Reported ready (unverified)');
    assert.doesNotMatch(JSON.stringify(rows),/raw secret|raw command/);
    for(const bad of [{...data,qualification_pass:true},{...data,node:'node2'},
        {...data,checked_at:'2026-02-30T03:00:00+00:00'}, {...data,runtime_ready:true},
        {...data,checks:data.checks.slice(1)}, {...data,checks:[...data.checks,data.checks[0]]},
        {...data,checks:Array(33).fill(data.checks[0])},
        {...data,checks:[{...data.checks[0],scope:'stage'},...data.checks.slice(1)]},
        {...data,checks:[{...data.checks[0],reason:42},...data.checks.slice(1)]}]) {
        assert.equal(me.projectPrerequisites(bad,'node1'),null);
    }
});

test('duplicate or oversized inventory is refused before per-node GET',()=>{
    const f=fixture(), states={node1:{online:true}};
    for(const nodes of [[{node:'node1'},{node:'node1'}],Array(33).fill({node:'node1'})]) {
        f.me.reload(); f.census.at(-1).ok(states,nodes);
        assert.equal(f.requests.length,0); assert.equal(f.loading(),false);
        assert.match(f.note(),/unavailable or expired/);
    }
});

test('late callbacks cannot replace newer results or expired rows',()=>{
    const f=fixture(), states={node1:{online:true}};
    f.me.reload(); f.census[0].ok(states,[{node:'node1'}]);
    f.me.reload(); f.census[1].ok(states,[{node:'node1'}]);
    assert.equal(f.requests[1][6],55000);
    f.requests[0][4](report()); assert.equal(f.rows().length,0); assert.equal(f.loading(),true);
    f.requests[1][4](report()); assert.equal(f.rows().length,report().checks.length);
    assert.equal(f.loading(),false);
    f.timers.get(f.me.previewTimer).fn(); assert.equal(f.rows().length,0);
    f.me.reload(); f.census[2].ok(states,[{node:'node1'}]); f.advance(60000);
    f.requests[2][4](report()); assert.equal(f.rows().length,0); assert.equal(f.loading(),false);
});

test('invalid API and offline claims never echo server errors',()=>{
    const f=fixture(); f.me.reload();
    f.census[0].ok({node1:{online:true},node2:{online:false}},[{node:'node1'},{node:'node2'}]);
    f.requests[0][5]({error:'secret'});
    assert.equal(f.rows().length,2);
    assert.ok(f.rows().every(row=>row.state==='Unavailable'));
    assert.doesNotMatch(JSON.stringify(f.rows()),/secret/);
});
