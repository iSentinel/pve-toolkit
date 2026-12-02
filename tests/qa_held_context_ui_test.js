/* Exercise QA context and held effect methods in an isolated ExtJS mock. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const file = path.join(__dirname, '../addons/qa/pve-toolkit-addon-qa/usr/share/pve-manager/js/pve-toolkit-pve-optional-qa-support.js');
const source = fs.readFileSync(file, 'utf8');
function fixture(overrides = {}, timers = {}) {
    const classes = {};
    const S = {escape: value => value, api: () => assert.fail('unexpected API'),
        saveDownload: () => assert.fail('unexpected download'), alive: () => true, ...overrides};
    const Ext = {define: (name, definition) => { classes[name] = definition; }};
    vm.runInNewContext(source, {window: {PVEToolkit: S, ...timers}, Ext, gettext: value => value});
    return classes['PVEToolkit.FullQualification'];
}
test('signature agreement is never rendered as authority', () => {
    const qa = fixture();
    let rows, summary;
    qa.renderContext.call({contextStore: {loadData: value => { rows = value; }},
        contextSummary: {setValue: value => { summary = value; }}},
    {authority_verified: true, evidence_verified: true, signature_bytes_match: true});
    assert.equal(rows.find(row => row.name === 'Authority').value, 'Not verified');
    assert.equal(rows.find(row => row.name === 'Execution').value, 'HOLD');
    assert.equal(rows.find(row => row.name === 'Signature and artifact bytes').value,
        'Match (supplied policy only)');
    assert.match(summary, /not authority/);
});
test('direct UI effects refuse without API or download', () => {
    const qa = fixture();
    for (const name of ['resetCampaign', 'start', 'finishCluster', 'pollArchive', 'cancel', 'downloadLast']) {
        assert.equal(qa[name].call({}, true), undefined);
    }
});

function retained(overrides = {}) {
    return {ok:true,lifecycle_verified:false,removal_held:true,multiple_active_claims:false,
        latest:{job:'a'.repeat(32),campaign_id:'b'.repeat(32),status:'done',
            qualification_status:'pass',progress:100,lifecycle_verified:false,...overrides}};
}

test('retained projection strips arbitrary instructions and unverified fields', () => {
    const qa = fixture();
    const data = retained({qualification:{next:{standalone_command:'danger'}},support_bundle:{file:'secret'}});
    const job = qa.recoverableJob(data,'node1');
    assert.equal(job.qualification_status,'pass');
    assert.equal(job.lifecycle_verified,false);
    assert.equal(job.progress,100);
    assert.equal(job.qualification,undefined);
    assert.equal(job.support_bundle,undefined);
    for (const value of [retained({node:'node2'}),retained({job:'bad'}),retained({lifecycle_verified:true}),
        {...data,multiple_active_claims:true},{...data,removal_held:false},
        {...data,active:data.latest}]) {
        assert.equal(qa.recoverableJob(value,'node1'),null);
    }
    assert.equal(qa.recoverableJob(retained({progress:'100'}),'node1').progress,null);
});

test('visible census rejects duplicate, invalid or ambiguous nodes', () => {
    const qa = fixture(), states = {node1:{online:true},node2:{online:false}};
    assert.deepEqual(Array.from(qa.observedNodes(states,[{node:'node2'},{node:'node1'}])),['node1','node2']);
    assert.equal(qa.observedNodes(states,[{node:'node1'},{node:'node1'}]),null);
    assert.equal(qa.observedNodes({node1:{online:'false'}},[{node:'node1'}]),null);
    assert.equal(qa.observedNodes(states,Array(33).fill({node:'node1'})),null);
});

test('conflicting and missing claims never restore a selected campaign', () => {
    const qa = fixture();
    const me = {...qa,renderJobs(){},campaignId:'old',recoveryComplete:true};
    assert.equal(me.applyRecoveredCampaign(['node1','node2','node3'],[
        {node:'node1',data:retained()},{node:'node2',data:retained({campaign_id:'c'.repeat(32)})}]),false);
    assert.equal(me.campaignId,null);
    assert.equal(me.recoveryComplete,false);
    assert.equal(me.jobs.node3.status,'unknown');
    assert.match(me.observationMessage,/Conflicting historical/);
    me.applyRecoveredCampaign(['node1'],[{node:'node1',data:retained()},{node:'node1',data:retained()}]);
    assert.equal(me.jobs.node1.status,'unknown');
    assert.equal(me.poll(),undefined);
    me.lastArchive = {file:'old'};
    me.refreshLatest();
    assert.equal(me.lastArchive,null);
});

function context(overrides = {}) {
    return {ok:true,node:'node1',read_only:true,launch_authorized:false,authority_verified:false,
        evidence_verified:false,publication_allowed:false,catalog_complete_verified:false,bounded_catalog:64,
        catalog_state:'observed-held',signature_bytes_match:false,policies:[],references:[],...overrides};
}

test('context projection bounds and validates every reference and refuses positive authority', () => {
    const qa = fixture(), id = 'a'.repeat(32), ref = 'b'.repeat(64);
    const policy = {id,authority_verified:false,nodes:['<img>']}, evidence = {reference:ref,verified:false};
    const data = context({policies:[policy],references:[evidence],policy_id:id,signature_bytes_match:true});
    const params = {policy:id,evidence:ref,campaign:'c'.repeat(32),round:'d'.repeat(32)};
    const result = qa.contextProjection(data,'node1',params);
    assert.equal(result.signature_bytes_match,true);
    assert.equal(result.policies[0].label,id+' · Not verified');
    assert.equal(qa.contextProjection(data,'node1',{}),null);
    for (const bad of [{...data,publication_allowed:true},{...data,policies:[policy,policy]},
        {...data,references:[{...evidence,verified:true}]},{...data,catalog_state:'unavailable'},
        {...data,policies:Array(65).fill(policy)},{...data,node:'node2'}]) {
        assert.equal(qa.contextProjection(bad,'node1',params),null);
    }
});

test('stale context callbacks cannot clear the newer request loading state', () => {
    const requests = [], masks = [], renders = [], qa = fixture({api:(...args) => requests.push(args)});
    const store = {removeAll(){},loadData(){}};
    const me = {...qa,nodename:'node1',contextValues:()=>({}),automationFields:[{isValid:()=>true}],
        contextStore:store,policyField:{store},browserEvidenceField:{store},
        contextSummary:{setValue(){}},automationContext:{setLoading:v=>masks.push(v),isVisible:()=>true},
        renderContext:v=>renders.push(v)};
    me.loadContext(); me.loadContext();
    assert.equal(requests[1][6],60000);
    const before = masks.length;
    requests[0][4](context()); requests[0][5]({});
    assert.equal(masks.length,before);
    assert.equal(renders.length,0);
    requests[1][4](context());
    assert.equal(masks.at(-1),false);
    assert.equal(renders.length,1);
});

test('manual refresh invalidates old responses and expires retained claims', () => {
    const census = [], requests = [], timers = new Map(); let sequence = 0;
    const qa = fixture({loadClusterNodeStates:(ok,fail,force)=>census.push({ok,fail,force}),
        mapLimit:(items,worker,finish,current)=>{
            const rows=[]; items.forEach(node=>worker(node,row=>{rows.push(row);if(rows.length===items.length&&current())finish(rows);}));
        },api:(...args)=>requests.push(args)}, {
        setTimeout:(fn,ms)=>{timers.set(++sequence,{fn,ms});return sequence;},clearTimeout:id=>timers.delete(id)});
    const me = {...qa,generation:0,renderJobs(){}};
    const states = {node1:{online:true}};
    me.restoreCampaign(); census[0].ok(states,[{node:'node1'}]);
    me.restoreCampaign(); census[1].ok(states,[{node:'node1'}]);
    assert.equal(census[1].force,true);
    assert.equal(requests[1][2],'GET'); assert.equal(requests[1][6],8000);
    requests[0][4](retained()); assert.equal(Object.keys(me.jobs).length,0);
    requests[1][4](retained()); assert.equal(me.jobs.node1.status,'done');
    assert.equal(me.campaignId,null); assert.equal(me.recoveryComplete,false);
    const expiry = timers.get(me.pollTimer); assert.equal(expiry.ms,60000);
    expiry.fn(); assert.equal(Object.keys(me.jobs).length,0);
    assert.match(me.observationMessage,/expired/);
    me.restoreCampaign(); const deadline=timers.get(me.pollTimer); assert.equal(deadline.ms,45000);
    deadline.fn(); census[2].ok(states,[{node:'node1'}]);
    assert.equal(requests.length,2);
});
