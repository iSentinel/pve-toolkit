/* Test the shared read-only native PVE task observer. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const share = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share');
const core = fs.readFileSync(path.join(share, 'pve-toolkit/ui/suite-core.js'), 'utf8');
const upid = 'UPID:pve01:00000001:100000002:00000003:pvetoolkittimesync:101:operator@pam!test:';
const identity = {upid,node:'pve01',pid:1,pstart:0x100000002,starttime:3,type:'pvetoolkittimesync',id:'101',user:'operator@pam'};
function fixture() {
    const requests = [], timers = [];
    let now = 0;
    const window = {performance:{now:()=>now},setTimeout:fn=>timers.push(fn)};
    vm.runInNewContext(core, {window,Ext:{define(){}},gettext:v=>v,
        Proxmox:{Utils:{API2Request:r=>requests.push(r)}}});
    return {S:window.PVEToolkit,requests,timers,advance:n=>{now+=n;}};
}
const status = (r, data) => r.success({result:{data}});
test('exact native identity and successful terminal status resolve', async () => {
    const {S,requests} = fixture();
    const promise = S.watchTask('pve01',upid,{quiet:true});
    assert.equal(requests[0].method,'GET'); assert.equal(requests[0].timeout,15000);
    status(requests[0],{...identity,status:'stopped',exitstatus:'OK'});
    assert.equal((await promise).upid,upid);
});
test('foreign and incomplete task status cannot prove success', async () => {
    for (const data of [{...identity,upid:upid.replace('!test','!other')},
        {...identity,node:'other'}, {...identity,pstart:2}, {...identity,id:'102'},
        {...identity,user:'other@pam'}, {...identity,user:undefined}, {...identity,tokenid:'other'},
        {status:'stopped',exitstatus:'OK'}, {...identity,status:'unknown'},
        {...identity,status:'stopped',exitstatus:undefined}]) {
        const {S,requests,timers} = fixture();
        const promise = S.watchTask('pve01',upid,{quiet:true});
        status(requests[0],{status:'stopped',exitstatus:'OK',...data});
        await assert.rejects(promise,/unverified/); assert.equal(timers.length,0);
    }
});
test('duplicate callbacks cannot schedule another poll or change outcome', async () => {
    const {S,requests,timers} = fixture();
    const promise = S.watchTask('pve01',upid,{quiet:true});
    status(requests[0],{...identity,status:'running'});
    requests[0].failure({}); status(requests[0],{...identity,status:'stopped',exitstatus:'OK'});
    assert.equal(timers.length,1); timers.shift()();
    status(requests[1],{...identity,status:'stopped',exitstatus:'OK'});
    assert.equal((await promise).status,'stopped'); assert.equal(timers.length,0);
});
test('late successful status after observation deadline is rejected', async () => {
    const {S,requests,advance} = fixture();
    const promise = S.watchTask('pve01',upid,{quiet:true});
    advance(1800001); status(requests[0],{...identity,status:'stopped',exitstatus:'OK'});
    await assert.rejects(promise,/timed out/);
});
test('invalid input node prevents any request', async () => {
    const {S,requests} = fixture();
    await assert.rejects(S.watchTask('other',upid,{quiet:true}),/Invalid/);
    assert.equal(requests.length,0);
});

test('normalized API token identity and exact UPID are verified', async () => {
    const {S,requests} = fixture();
    const promise = S.watchTask('pve01',upid,{quiet:true});
    status(requests[0],{...identity,tokenid:'test',status:'stopped',exitstatus:'OK'});
    assert.equal((await promise).upid,upid);
});
test('unexpected token on a non-token task is rejected', async () => {
    const {S,requests} = fixture();
    const plain = upid.replace('!test','');
    const promise = S.watchTask('pve01',plain,{quiet:true});
    status(requests[0],{...identity,upid:plain,tokenid:'test',status:'stopped',exitstatus:'OK'});
    await assert.rejects(promise,/unverified/);
});
