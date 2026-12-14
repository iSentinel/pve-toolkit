/* Offline native acceptance and result correlation. */
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.join(__dirname, '../source/pve9');
const fragment = fs.readFileSync(path.join(root, 'pve-toolkit-timesync/usr/lib/pve-toolkit-timesync/pve-integration/src/10-api.js'), 'utf8');
const asset = fs.readFileSync(path.join(root, 'pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit-pve-timesync.js'), 'utf8');
const id = 'a'.repeat(64);
const upid = 'UPID:pve01:00000001:100000002:00000003:pvetoolkittimesync:101:operator@pam!test:';
function fixture(value) {
    const P = {}, requests = [], watched = [];
    const suite = {api(n,r,m,p,success) { requests.push({n,r,m,p}); success({upid:value,task_id:id}); },
        watchTask(n,u) { watched.push({n,u}); return Promise.resolve(); },
        toolkitRequest(n,path,m) { requests.push({n,path,m}); return Promise.resolve({data:{}}); }};
    vm.runInNewContext(fragment, {window:{PVEToolkitTimeSync:P,PVEToolkit:suite},gettext:v=>v});
    return {P,requests,watched};
}
test('native result GET uses the exact accepted UPID', async () => {
    const {P,requests,watched} = fixture(upid);
    await P.api.post('pve01','/vms/101/inspect',{});
    assert.equal(watched[0].u,upid);
    assert.equal(requests[1].m,'GET');
    assert.ok(requests[1].path.startsWith('timesync/tasks/'+id+'?'));
    assert.equal(new URL('http://test/'+requests[1].path).searchParams.get('upid'),upid);
});
test('foreign or malformed native task acceptance never polls or retries', async () => {
    for (const bad of [upid.replace('pve01','other'),upid.replace(':101:',':102:'),
        upid.replace('pvetoolkittimesync','oldtype'),upid.replace('00000001','00000000'),upid+'\n']) {
        const {P,requests,watched} = fixture(bad);
        await assert.rejects(P.api.post('pve01','/vms/101/inspect',{}));
        assert.equal(watched.length,0); assert.equal(requests.length,1);
    }
});
test('native binding fragment is in the packaged asset', () => assert.ok(asset.includes(fragment)));
test('missing native route never retries a direct HTTP operation', async () => {
    const P = {}, requests = [];
    const suite = {api(n,r,m,p,ok,fail) { requests.push(r); fail({status:404}); },
        watchTask() { throw Error('unexpected watch'); }, missingTaskRoute() { return true; },
        toolkitRequest() { throw Error('unexpected fallback request'); }};
    vm.runInNewContext(fragment, {window:{PVEToolkitTimeSync:P,PVEToolkit:suite},gettext:v=>v});
    await assert.rejects(P.api.post('pve01','/host/configure',{}));
    assert.deepEqual(requests,['timesync/task']);
});
test('missing native watcher refuses active inspection but permits inventory', async () => {
    const P = {}, requests = [];
    // Core helper only: no native task runner or task watcher available.
    const suite = {toolkitRequest(n,path,m) { requests.push({n,path,m}); return Promise.resolve({data:[]}); }};
    vm.runInNewContext(fragment, {window:{PVEToolkitTimeSync:P,PVEToolkit:suite},gettext:v=>v});
    await assert.rejects(P.api.get('pve01','/vms?inspect=1'));
    await assert.rejects(P.api.post('pve01','/vms/101/disable',{}));
    await assert.rejects(P.api.post('pve01','/unknown',{}));
    await P.api.get('pve01','/vms');
    assert.equal(requests.length,1); assert.equal(requests[0].m,'GET');
    assert.equal(requests[0].path,'timesync/vms');
});
test('held support archive routes never call native or direct APIs', async () => {
    const {P,requests,watched} = fixture(upid);
    await assert.rejects(P.api.post('pve01','/support/bundle',{}));
    await assert.rejects(P.api.get('pve01','/support/bundle/last'));
    await assert.rejects(P.api.get('pve01','/support/bundle/download?filename=old'));
    assert.equal(requests.length,0); assert.equal(watched.length,0);
    const logs = fs.readFileSync(path.join(root,'pve-toolkit-timesync/usr/lib/pve-toolkit-timesync/pve-integration/src/50-logs.js'),'utf8');
    assert.ok(asset.includes(logs)); assert.ok(!logs.includes('/support/bundle'));
});

test('retired module log route never sends a request', async () => {
    const {P, requests, watched} = fixture(upid);
    await assert.rejects(P.api.get('pve01', '/logs?source=audit'));
    await assert.rejects(P.api.get('pve01', '/logs/download'));
    assert.equal(requests.length,0); assert.equal(watched.length,0);
});
