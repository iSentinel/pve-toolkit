/* PVE Toolkit Core: follow a native PVE task until it ends. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    function nativeTaskIdentity(node, upid) {
        if (typeof upid !== 'string' || upid.length > 512) { return null; }
        var match = /^UPID:([a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?):([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8,9}):([0-9A-Fa-f]{8}):([^:\s/]+):([^:\s/]*):([^:\s/]+):$/.exec(upid);
        if (!match || match[0] !== upid || match[1] !== node ||
                ![2, 3, 4].every(function (i) { return parseInt(match[i], 16) > 0; })) { return null; }
        var owner = match[7].split('!');
        if (owner.length > 2 || !owner[0] || (owner.length === 2 && !owner[1])) { return null; }
        return {upid:upid, node:node, pid:parseInt(match[2],16), pstart:parseInt(match[3],16),
            starttime:parseInt(match[4],16), type:match[5], id:match[6], user:owner[0], tokenid:owner[1]};
    }
    function matchingTaskStatus(identity, data) {
        // PVE 9.3 splits the token principal into user and tokenid. The full
        // UPID always binds the token; tokenid is absent from the return schema.
        return data && typeof data === 'object' && !Array.isArray(data) &&
            Object.keys(identity).every(function (key) {
                return key === 'tokenid' && data.tokenid === undefined || data[key] === identity[key];
            }) && (data.status === 'running' || (data.status === 'stopped' &&
                typeof data.exitstatus === 'string' && data.exitstatus.length > 0));
    }
    S.watchTask = function (node, upid, options) {
        return new Promise(function (resolve, reject) {
            var identity = nativeTaskIdentity(node, upid);
            if (!identity) { reject(new Error(pvetkGettext('Invalid PVE task identifier'))); return; }
            if (!(options && options.quiet)) { Ext.create('Proxmox.window.TaskViewer', {upid:upid}).show(); }
            var clock = window.performance && typeof window.performance.now === 'function' ? function () { return window.performance.now(); } : Date.now;
            var started = clock(), retries = 0;
            function expired() {
                if (clock() - started <= 1800000) { return false; }
                reject(new Error(pvetkGettext('Task monitoring timed out; inspect the retained PVE task')));
                return true;
            }
            function poll() {
                if (expired()) { return; }
                var received = false;
                Proxmox.Utils.API2Request({url:'/nodes/'+encodeURIComponent(node)+'/tasks/'+encodeURIComponent(upid)+'/status', method:'GET', timeout:15000,
                    success:function (r) {
                        if (received) { return; } received = true;
                        if (expired()) { return; }
                        var data = r && r.result && r.result.data;
                        if (!matchingTaskStatus(identity, data)) { reject(new Error(pvetkGettext('Task status identity or outcome unverified'))); return; }
                        retries = 0;
                        if (data.status === 'stopped') {
                            if (data.exitstatus === 'OK') { resolve(data); }
                            else { reject(new Error(data.exitstatus)); }
                        } else { window.setTimeout(poll, 1500); }
                    },
                    failure:function (r) {
                        if (received) { return; } received = true;
                        if (expired()) { return; }
                        retries += 1;
                        if (retries < 4) { window.setTimeout(poll, 1500); }
                        else { reject(new Error(S.apiErrorMessage(r, pvetkGettext('Task status unavailable; inspect the PVE task')))); }
                    }
                });
            }
            poll();
        });
    };
}());
