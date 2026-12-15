/* SR-IOV calls to the native PVE node API: /nodes/{node}/toolkit/sriov/... */
(function () {
    'use strict';

    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.SRIOV = window.SRIOV || {};

    // Send one request through the shared PVE Toolkit helper. The answer
    // is the SR-IOV service reply: {data: ...} plus fields such as
    // confirm_token. Errors carry the HTTP status in error.status.
    function request(method, node, path, body) {
        var suite = window.PVEToolkit;
        if (!suite || typeof suite.toolkitRequest !== 'function') {
            return Promise.reject(new Error(pvetkGettext('PVE Toolkit Core is not loaded.')));
        }
        return suite.toolkitRequest(node, 'sriov' + path, method, body);
    }

    S.api = {
        get: function (node, path) { return request('GET', node, path); },
        post: function (node, path, body) { return request('POST', node, path, body); }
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
