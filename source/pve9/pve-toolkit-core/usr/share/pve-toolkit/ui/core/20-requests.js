/* PVE Toolkit Core: calls to the native PVE API: limits, repeats and answers. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
    S.compact = function (params) {
        var out = {};
        Ext.Object.each(params || {}, function (k, v) {
            if (v !== undefined && v !== null && v !== '') { out[k] = v; }
        });
        return out;
    };
    // PVE often answers a refused request with HTTP 200 and puts the real
    // status, for example 403, into the body.
    S.apiStatus = function (response) {
        var value = response && (response.status || (response.response && response.response.status));
        var result = response && response.result;
        if (Number(value) === 200 && result && (result.success === false || result.success === 0)) { value = result.status; }
        value = Number(value || 0);
        return isFinite(value) ? value : 0;
    };
    S.nodeApiBackoff = {};
    S.nodeApiBackoffBaseMs = 30000;
    S.nodeApiBackoffMaxMs = 120000;
    S.nodeApiAvailable = function (node) {
        var row = S.nodeApiBackoff[node];
        return !row || !row.until || Date.now() >= row.until;
    };
    S.noteNodeApiSuccess = function (node) { delete S.nodeApiBackoff[node]; };
    S.noteNodeApiFailure = function (node, response) {
        var status = S.apiStatus(response), row, failures, delay;
        if ([595, 596, 599].indexOf(status) < 0) { return false; }
        row = S.nodeApiBackoff[node] || {};
        failures = Math.max(0, Number(row.failures || 0)) + 1;
        delay = Math.min(S.nodeApiBackoffMaxMs,
            S.nodeApiBackoffBaseMs * Math.pow(2, Math.min(failures - 1, 2)));
        S.nodeApiBackoff[node] = {failures:failures, status:status, until:Date.now() + delay};
        return true;
    };
    // Path of a PVE Toolkit method in the native node API, for example
    // /nodes/pve1/toolkit/modules or /nodes/pve1/toolkit/sriov/adapters.
    S.toolkitPath = function (node, endpoint) {
        return '/nodes/' + encodeURIComponent(node) + '/toolkit/' + endpoint;
    };
    // Form fields for a native API call. Lists are sent as one
    // comma-separated value; the API splits them again. PVE accepts only
    // 1 and 0 for a boolean, not true and false.
    S.toolkitParams = function (params) {
        var out = {};
        Ext.Object.each(S.compact(params), function (key, value) {
            out[key] = Array.isArray(value) ? value.join(',')
                : typeof value === 'boolean' ? (value ? 1 : 0) : value;
        });
        return out;
    };
    // Error object for a failed module call: message plus HTTP status,
    // the node and the raw answer, so callers can show or inspect it.
    S.toolkitError = function (node, status, message, body) {
        var error = new Error(message);
        error.status = Number(status) || 0;
        error.httpStatus = error.status;
        error.code = error.status === 200 ? 'invalid_response' : 'api_error';
        error.node = node;
        error.body = body;
        return error;
    };
    // How often a call is repeated that a busy node has refused.
    S.busyRetries = 2;
    // A busy API worker refuses a call before it starts (limited() in
    // Bridge.pm). So any call, also one that changes something, can be sent
    // again. Other errors with status 503 are not repeated.
    S.refusedAsBusy = function (response) {
        var message = response && response.result && response.result.message;
        return S.apiStatus(response) === 503 &&
            /busy with other Toolkit requests; nothing was started/.test(message || '');
    };
    // How many reads all open views together may have running on one node.
    S.readLimit = 4;
    // No inherited names, because a node may be called "constructor".
    S.nodeReads = Object.create(null);
    // Start a read now, or as soon as an earlier read from the same node has
    // ended. "start" gets a function that it calls when the read has ended.
    S.queueRead = function (node, start) {
        var queue = S.nodeReads[node] = S.nodeReads[node] || {running: 0, waiting: []};
        function next() {
            while (queue.running < S.readLimit && queue.waiting.length) {
                queue.running += 1;
                queue.waiting.shift()();
            }
        }
        queue.waiting.push(function () {
            start(function () {
                queue.running -= 1;
                next();
            });
        });
        next();
    };
    // Send one call to the native API. Exactly one of the functions "success"
    // and "failure" runs, and only once. PVE reports nothing when an answer is
    // not JSON, for example the sign-in page of a proxy. Report it here, so
    // that no page waits forever and a read does not keep its place.
    S.requestOnce = function (options) {
        var ended = false;
        function finish(report, response) {
            if (ended) { return; } ended = true;
            window.clearTimeout(guard);
            if (report) { report(response); }
        }
        var guard = window.setTimeout(function () {
            finish(options.failure, {status: 200, htmlStatus: pvetkGettext('Invalid server response')});
        }, (options.timeout || 30000) + 5000);
        Proxmox.Utils.API2Request(Object.assign({}, options, {
            success: function (response) { finish(options.success, response); },
            failure: function (response) { finish(options.failure, response); }
        }));
    };
    // Send a call to the native API and repeat it after 1 to 3 seconds while
    // the node is busy. The random part keeps open pages from asking together.
    // Reads wait for their turn. Other calls, such as a change or a cancel,
    // start at once.
    S.nodeRequest = function (options) {
        var left = S.busyRetries;
        function send(done) {
            S.requestOnce(Object.assign({}, options, {
                success: function (response) {
                    done();
                    if (options.success) { options.success(response); }
                },
                failure: function (response) {
                    if (left > 0 && S.refusedAsBusy(response)) {
                        left -= 1;
                        window.setTimeout(function () { send(done); }, 1000 + Math.random() * 2000);
                        return;
                    }
                    done();
                    if (options.failure) { options.failure(response); }
                }
            }));
        }
        if (options.method === 'GET') { S.queueRead(options.url.split('/')[2], send); }
        else { send(function () {}); }
    };
    // Call a module method of the native node API and return a Promise.
    // "path" is relative to /nodes/{node}/toolkit/, e.g. 'sriov/status'.
    // The Promise resolves with the module answer, which always has a
    // "data" member (and sometimes more, such as "confirm_token").
    S.toolkitRequest = function (node, path, method, params) {
        return new Promise(function (resolve, reject) {
            S.nodeRequest({
                url: S.toolkitPath(node, path), method: method || 'GET',
                params: S.toolkitParams(params), timeout: 60000,
                success: function (r) {
                    var answer = r && r.result && r.result.data;
                    if (!answer || typeof answer !== 'object' || Array.isArray(answer) ||
                        !Object.prototype.hasOwnProperty.call(answer, 'data')) {
                        reject(S.toolkitError(node, 200, pvetkGettext('Invalid server response'), answer));
                        return;
                    }
                    S.noteNodeApiSuccess(node);
                    resolve(answer);
                },
                failure: function (r) {
                    S.noteNodeApiFailure(node, r);
                    var error = S.toolkitError(node, S.apiStatus(r),
                        S.apiErrorMessage(r, pvetkGettext('Request failed')), r && r.result);
                    // S.failure() tells a timeout of the browser by this mark.
                    error.timedout = !!(r && (r.timedout || r.response && r.response.timedout));
                    reject(error);
                }
            });
        });
    };
    S.api = function (node, endpoint, method, params, ok, fail, timeout) {
        S.nodeRequest({
            url: S.toolkitPath(node, endpoint),
            method: method || 'GET', params: S.compact(params), timeout: timeout || 30000,
            success: function (r) {
                S.noteNodeApiSuccess(node);
                if (ok) { ok((r.result && r.result.data) || {}); }
            },
            failure: function (r) {
                S.noteNodeApiFailure(node, r);
                if (fail) { fail(r); } else { Ext.Msg.alert(pvetkGettext('Error'), r.htmlStatus || 'Request failed'); }
            }
        });
    };
    S.clusterApi = function (path, ok, fail, timeout) {
        S.requestOnce({
            url: path, method: 'GET', timeout: timeout || 30000,
            success: function (r) { if (ok) { ok((r.result && r.result.data) || []); } },
            failure: function (r) { if (fail) { fail(r); } }
        });
    };
}());
