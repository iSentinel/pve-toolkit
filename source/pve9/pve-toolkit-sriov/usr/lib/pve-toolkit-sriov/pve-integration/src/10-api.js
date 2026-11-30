/* Same-origin API helper for the loopback pve-toolkit-sriovd service. */
(function () {
    'use strict';

    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.SRIOV = window.SRIOV || {};
    var BASE = '/pve-toolkit-sriov';

    function csrfToken() {
        if (window.Proxmox && Proxmox.CSRFPreventionToken) {
            return Proxmox.CSRFPreventionToken;
        }
        if (window.PVE && PVE.CSRFPreventionToken) {
            return PVE.CSRFPreventionToken;
        }
        return window.CSRFPreventionToken || '';
    }

    function nodeBase(node) {
        return BASE + '/api/nodes/' + encodeURIComponent(node) + '/v1';
    }


    function compactParams(body) {
        var result = {};
        Object.keys(body || {}).forEach(function (key) {
            var value = body[key];
            if (value === undefined || value === null || value === '') {
                return;
            }
            result[key] = value;
        });
        return result;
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

    function request(method, node, path, body) {
        var headers = { Accept: 'application/json' };
        var options = {
            method: method,
            credentials: 'include',
            headers: headers
        };
        if (method !== 'GET') {
            headers.CSRFPreventionToken = csrfToken();
        }
        if (body !== undefined && body !== null) {
            headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(compactParams(body));
        }
        return fetch(nodeBase(node) + path, options).then(function (response) {
            return response.text().then(function (text) {
                return decodeResponse(response, text, node);
            });
        });
    }

    S.api = {
        get: function (node, path) { return request('GET', node, path); },
        post: function (node, path, body) { return request('POST', node, path, body); },
        downloadUrl: function (node, path) { return nodeBase(node) + path; },
        download: function (node, path) {
            var link = document.createElement('a');
            link.href = nodeBase(node) + path;
            link.style.display = 'none';
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
        }
    };

    function pollDelay(attempts) {
        if (attempts < 5) { return 1000; }
        if (attempts < 15) { return 2000; }
        return 3000;
    }

    S.pollJob = function (node, jobId, callback, failure, options) {
        var attempts = 0, started = performance.now(), done = false, pollTimer = null, deadlineTimer = null;
        var timeout = options && options.timeoutMs;
        if (typeof timeout !== 'number' || !isFinite(timeout) || timeout <= 0) { timeout = 1800000; }
        function cancel() {
            done = true;
            if (pollTimer !== null) { clearTimeout(pollTimer); pollTimer = null; }
            if (deadlineTimer !== null) { clearTimeout(deadlineTimer); deadlineTimer = null; }
        }
        function fail(message, job) {
            if (done) { return; } cancel();
            var error = message instanceof Error ? message : new Error(message);
            error.node = node; error.jobId = jobId;
            if (job !== undefined) { error.body = {data: job}; }
            failure(error);
        }
        function uncertain(job) { fail(pvetkGettext('SR-IOV job result is unverified. Refresh node state and review Jobs before retrying.'), job); }
        function expired() { return performance.now() - started >= timeout; }
        function watchDeadline() {
            if (done) { return; }
            if (expired()) { uncertain(); return; }
            deadlineTimer = setTimeout(watchDeadline, Math.max(1, timeout - (performance.now() - started)));
        }
        if (typeof jobId !== 'string' || !/^[a-f0-9]{32}$/.test(jobId)) { uncertain(); return cancel; }
        var poll = function () {
            if (done) { return; }
            if (expired()) { uncertain(); return; }
            S.api.get(node, '/jobs/' + encodeURIComponent(jobId)).then(function (result) {
                if (done) { return; }
                var job = result && result.data;
                if (!job || typeof job !== 'object' || Array.isArray(job) || job.id !== jobId
                    || ['queued', 'running', 'success', 'failed', 'interrupted'].indexOf(job.state) < 0) { uncertain(job); return; }
                if (expired() || job.state === 'interrupted') { uncertain(job); return; }
                if (job.state === 'success' || job.state === 'failed') { cancel(); callback(job); return; }
                attempts += 1;
                pollTimer = setTimeout(poll, Math.min(pollDelay(attempts), Math.max(0, timeout - (performance.now() - started))));
            }).catch(function (error) { fail(error); });
        };
        deadlineTimer = setTimeout(watchDeadline, timeout);
        poll(); return cancel;
    };

})();
