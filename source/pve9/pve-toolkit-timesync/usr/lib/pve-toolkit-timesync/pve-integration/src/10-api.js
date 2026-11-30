/* Same-origin API helper. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var P = window.PVEToolkitTimeSync;
    var BASE = '/pve-toolkit-timesync';

    function csrfToken() {
        if (window.Proxmox && Proxmox.CSRFPreventionToken) {
            return Proxmox.CSRFPreventionToken;
        }
        if (window.PVE && PVE.CSRFPreventionToken) {
            return PVE.CSRFPreventionToken;
        }
        return window.CSRFPreventionToken || '';
    }

    // HTTP success is transport evidence, not confirmation of an API operation.
    function apiError(response, payload, node, invalid) {
        var object = payload && typeof payload === 'object' && !Array.isArray(payload) ? payload : {};
        var detail = object.error && typeof object.error === 'object' ? object.error : {};
        var message = typeof detail.message === 'string' && detail.message ? detail.message :
            (typeof object.error === 'string' && object.error ? object.error :
            (typeof object.message === 'string' && object.message ? object.message :
            (invalid ? pvetkGettext('Invalid server response') : ('HTTP ' + response.status))));
        var error = new Error(message);
        var status = object.status;
        error.status = typeof status === 'number' && status % 1 === 0 && status >= 400 && status <= 599 ? status : response.status;
        error.httpStatus = response.status;
        error.code = typeof detail.code === 'string' ? detail.code : (invalid ? 'invalid_response' : 'api_error');
        error.node = typeof detail.node === 'string' && detail.node ? detail.node : node;
        error.body = payload;
        error.pvetkTimesyncUnavailable = error.code === 'plugin_unavailable' || error.status === 501 ||
            (error.status === 404 && /method.*not implemented|plugin.*not installed|not available on node/i.test(message));
        return error;
    }

    function decodeResponse(response, text, node) {
        var payload;
        try { payload = JSON.parse(text); }
        catch (e) { throw apiError(response, {error:{message:pvetkGettext('Invalid server response')}, raw:text}, node, true); }
        var object = payload && typeof payload === 'object' && !Array.isArray(payload);
        var own = function (name) { return object && Object.prototype.hasOwnProperty.call(payload, name); };
        var invalid = !object || !own('data');
        var failed = own('error') && payload.error !== null;
        ['success', 'ok'].forEach(function (name) {
            if (own(name) && payload[name] !== true && payload[name] !== 1) { failed = true; }
        });
        if (own('errors') && payload.errors !== null) { failed = true; }
        if (own('status') && typeof payload.status === 'number' && payload.status >= 400) { failed = true; }
        if (!response.ok || invalid || failed) { throw apiError(response, payload, node, invalid); }
        return payload;
    }

    function nativeTaskMatches(upid, node, vmid) {
        if (typeof upid !== 'string' || upid.length > 512) { return false; }
        var match = /^UPID:([a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?):([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8,9}):([0-9A-Fa-f]{8}):pvetoolkittimesync:([^:\s/]*):([^:\s/]+):$/.exec(upid);
        return !!match && match[0] === upid && match[1] === node && match[5] === vmid &&
            [2, 3, 4].every(function (i) { return parseInt(match[i], 16) > 0; });
    }

    function request(method, node, path, body) {
        if (/^\/logs(?:[/?]|$)/.test(path)) {
            return Promise.reject(new Error(pvetkGettext('Use native PVE journal or task logs.')));
        }
        if (/^\/support\/bundle(?:[/?]|$)/.test(path)) {
            return Promise.reject(new Error(pvetkGettext('Support archive admission is held.')));
        }
        var suite = window.PVEToolkit, vm = /^\/vms\/(\d+)\/(configure|disable|inspect)$/.exec(path);
        var action = method === 'POST' && vm ? 'vm.' + vm[2] :
            (method === 'POST' && path === '/host/configure' ? 'host.configure' :
            (method === 'GET' && path === '/vms?inspect=1' ? 'node.inspect' : ''));
        if (action) {
            if (!suite || typeof suite.api !== 'function' || typeof suite.watchTask !== 'function') {
                return Promise.reject(new Error(pvetkGettext('Native Time Sync task unavailable.')));
            }
            return new Promise(function (resolve, reject) {
                var received = false;
                suite.api(node, 'pve-toolkit-timesync-task', 'POST', {action:action, vmid:vm ? vm[1] : undefined, payload:JSON.stringify(body || {})},
                    function (task) {
                        if (received) { return; }
                        received = true;
                        // An incomplete acceptance response may still represent a started task.
                        // Reject it; never retry POST or fall back to the legacy mutation route.
                        if (!task || typeof task.upid !== 'string' ||
                            !nativeTaskMatches(task.upid, node, vm ? vm[1] : '') ||
                            typeof task.task_id !== 'string' || !/^[0-9a-f]{64}$/.test(task.task_id)) {
                            reject(apiError({status:200}, {error:{message:pvetkGettext('Task acceptance is unverified. Check node Tasks before retrying.')}, data:task}, node, true));
                            return;
                        }
                        try {
                            Promise.resolve(suite.watchTask(node, task.upid, {quiet: /inspect$/.test(action)})).then(function () {
                                return request('GET', node, '/tasks/'+task.task_id+'?upid='+encodeURIComponent(task.upid));
                            }).then(resolve).catch(reject);
                        } catch (e) { reject(e); }
                    }, function (r) {
                        if (received) { return; }
                        received = true;
                        try {
                            var payload = r && r.result && typeof r.result === 'object' ? r.result : {};
                            var error = apiError({status:r && typeof r.status === 'number' ? r.status : 0}, payload, node, false);
                            error.message = suite.apiErrorMessage ? suite.apiErrorMessage(r, pvetkGettext('Time Sync task could not start')) :
                                (typeof payload.message === 'string' && payload.message || r && r.statusText || pvetkGettext('Time Sync task could not start'));
                            reject(error);
                        } catch (e) { reject(e); }
                    });
            });
        }

        if (method !== 'GET') {
            return Promise.reject(new Error(pvetkGettext('Native Time Sync task required.')));
        }
        var headers = { Accept: 'application/json' };
        var options = { method: method, credentials: 'include', headers: headers };
        if (method !== 'GET') {
            headers.CSRFPreventionToken = csrfToken();
        }
        if (body !== undefined && body !== null) {
            headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(body);
        }
        var url = BASE + '/api/nodes/' + encodeURIComponent(node) + '/v1' + path;
        return fetch(url, options).then(function (response) {
            return response.text().then(function (text) {
                return decodeResponse(response, text, node);
            });
        });
    }

    P.api = {
        get: function (node, path) { return request('GET', node, path); },
        post: function (node, path, body) { return request('POST', node, path, body); }
    };
})();
