/* PVE Toolkit common UI core. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit = window.PVEToolkit || {};
    S.version = '0.1.0';
    S.suiteVersion = '0.1.0';
    S.ensureStyle = function (href) {
        if (typeof document === 'undefined' || !document.head ||
                typeof document.getElementsByTagName !== 'function' ||
                typeof document.createElement !== 'function') { return; }
        var links = document.getElementsByTagName('link'), i;
        for (i = 0; i < links.length; i += 1) {
            if (String(links[i].href || '').indexOf(href.split('?')[0]) >= 0) { return; }
        }
        var link = document.createElement('link');
        link.rel = 'stylesheet'; link.type = 'text/css'; link.href = href;
        document.head.appendChild(link);
    };
    S.ensureStyle('/pve2/css/pve-toolkit.css?ver=' + S.version);
    // Mirror the active PVE theme (crisp, proxmox-dark or auto) as a class on <html>.
    // proxmox-dark sets "color-scheme: dark" on :root, so the computed value is authoritative.
    S.syncTheme = function () {
        if (typeof document === 'undefined' || !document.documentElement || !window.getComputedStyle) { return; }
        var root = document.documentElement, scheme = String(window.getComputedStyle(root).colorScheme || '');
        var dark = /(^|\s)dark(\s|$)/.test(scheme) && !/light/.test(scheme);
        root.classList.toggle('pvetk-theme-dark', dark);
        root.classList.toggle('pvetk-theme-light', !dark);
    };
    S.syncTheme();
    if (typeof window !== 'undefined' && window.matchMedia) {
        (function () {
            var mq = window.matchMedia('(prefers-color-scheme: dark)'), onChange = function () { window.setTimeout(S.syncTheme, 50); };
            if (mq.addEventListener) { mq.addEventListener('change', onChange); } else if (mq.addListener) { mq.addListener(onChange); }
        }());
    }
    if (window.Ext && Ext.onReady) { Ext.onReady(S.syncTheme); }
    S.uiEnvironment = function () {
        var v = window.Ext && Ext.getVersion && Ext.getVersion('ext');
        var major = v && (v.getMajor ? v.getMajor() : v.major);
        return {version:v ? String(v) : 'unknown', toolkit:window.Ext && Ext.toolkit || 'classic',
            supported: Number(major) === 7 && (!Ext.toolkit || Ext.toolkit === 'classic')};
    };
    // Only an explicit PVE route-not-implemented response permits legacy replay.
    // Network errors, ACL failures, validation failures and started tasks never do.
    S.missingTaskRoute = function (response, endpoint) {
        var nested = response && response.response, result = response && response.result;
        var status = S.apiStatus(response);
        if (response && (response.aborted || response.timedout) || nested && (nested.aborted || nested.timedout)) { return false; }
        if (result && (result.success === true || result.success === 1 || result.data !== undefined && result.data !== null)) { return false; }
        if (status !== 404 && status !== 501) { return false; }
        var message = result && typeof result.message === 'string' ? result.message :
            [response && response.statusText, response && response.htmlStatus].join('\n');
        message = message.replace(/&amp;(?=#39;|#x27;|quot;)/gi, '&').replace(/&#39;|&#x27;|&quot;/gi, '"');
        var route = message.match(/Method ['"]POST \/nodes\/[^/'"\s]+\/toolkit\/([^'"\s]+)['"] not implemented/i);
        return !!route && route[1] === endpoint;
    };
    S.diagnostic = function (value) { return window.PVEToolkitI18n && PVEToolkitI18n.diagnostic ? PVEToolkitI18n.diagnostic(value) : String(value === null || value === undefined ? '' : value); };
    S.apiErrorMessage = function (response, fallback) {
        // Errors are plain text. Callers escape exactly once at the display boundary.
        var result = response && response.result;
        if (result && typeof result.message === 'string' && result.message) { return S.diagnostic(result.message); }
        var message = response && (response.htmlStatus || response.statusText);
        if (!message) { return S.diagnostic(fallback); }
        return S.diagnostic(String(message).replace(/<br\s*\/?\s*>/gi, '\n').replace(/<[^>]*>/g, '')
            .replace(/&amp;(?=#39;|#x27;|quot;|lt;|gt;|amp;)/gi, '&')
            .replace(/&#39;|&#x27;/gi, "'").replace(/&quot;/gi, '"')
            .replace(/&lt;/gi, '<').replace(/&gt;/gi, '>').replace(/&amp;/gi, '&'));
    };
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
    S.modules = S.modules || {};
    S.order = S.order || [];
    S.alive = function (c) { return c && !c.destroyed && !c.destroying && !c.isDestroyed; };
    // Add a module view to its card. When a view fails while it is built,
    // ExtJS leaves layouts suspended and every later view stays blank.
    // Restore the earlier suspend count, then show the error on the card.
    S.addModuleView = function (card, makeConfig, title) {
        var before = Ext.Component.layoutSuspendCount || 0, guard = 0;
        try { card.add(makeConfig()); } catch (e) {
            while ((Ext.Component.layoutSuspendCount || 0) > before && guard++ < 32) { Ext.resumeLayouts(true); }
            card.add({xtype:'component',padding:20,html:S.statusHtml('error',PVEToolkitI18n.format('Unable to open {0}: {1}',[title,e.message]))});
        }
    };
    S.escape = function (v) { return Ext.String.htmlEncode(String(v === undefined || v === null ? '' : v)); };

    S.showOperationalReport = function (config) {
        var rows = config.rows || [], esc = S.escape;
        var store = Ext.create('Ext.data.Store', {
            fields: ['node', 'object', 'status', 'message'], data: rows,
            sorters: [{property: 'node', direction: 'ASC'}]
        });
        function cell(value, meta) {
            var text = String(value === undefined || value === null ? '' : value);
            // Encoded twice: the tooltip decodes the attribute once and shows the rest as HTML.
            meta.tdAttr = 'data-qtip="' + esc(esc(text)) + '"';
            return esc(text);
        }
        return Ext.create('Ext.window.Window', {
            title: config.title, modal: true, resizable: true, layout: 'anchor',
            width: Math.min(900, window.innerWidth - 40), height: Math.min(620, window.innerHeight - 80),
            scrollable: true, bodyPadding: 10,
            items: [{xtype: 'component', itemId: 'operationSummary', margin: '0 0 10 0',
                html: '<div role="status" aria-live="polite"><b>' + esc(config.scope || pvetkGettext('Unknown')) +
                    '</b><br>' + esc(config.summary || '') + '</div>'},
                {xtype: 'grid', itemId: 'operationResults', height: 280, anchor: '100%', store: store,
                    selModel: {mode: 'SINGLE'}, scrollable: true,
                    viewConfig: {deferEmptyText: false, emptyText: esc(pvetkGettext('No records available.'))},
                    columns: [{text: pvetkGettext('Node'), dataIndex: 'node', width: 110, renderer: cell},
                        {text: pvetkGettext('Object'), dataIndex: 'object', flex: 1, minWidth: 120, renderer: cell},
                        {text: pvetkGettext('Status'), dataIndex: 'status', width: 130, renderer: cell},
                        {text: pvetkGettext('Reason'), dataIndex: 'message', flex: 2, minWidth: 160, renderer: cell}]},
                {xtype: 'fieldset', itemId: 'operationTechnicalDetails', title: pvetkGettext('Technical details'),
                    collapsible: true, collapsed: true, anchor: '100%',
                    items: [{xtype: 'textareafield', readOnly: true, anchor: '100%', height: 180,
                        fieldLabel: pvetkGettext('Details'), labelAlign: 'top', value: JSON.stringify(config.details || {}, null, 2)}]}],
            buttons: [{text: pvetkGettext('Close'), handler: function (button) { button.up('window').close(); }}]
        }).show();
    };
    S.number = function (v) { v = Number(v); return isFinite(v) ? v : 0; };
    S.pct = function (used, total) { return total > 0 ? Math.max(0, Math.min(100, (used / total) * 100)) : 0; };
    S.formatPct = function (v) { return Math.round(S.number(v)) + '%'; };
    S.formatBytes = function (bytes) {
        var value = S.number(bytes), units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'], i = 0;
        while (value >= 1024 && i < units.length - 1) { value /= 1024; i += 1; }
        return (value >= 100 || i === 0 ? value.toFixed(0) : value.toFixed(1)) + ' ' + units[i];
    };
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
    // comma-separated value; the API splits them again.
    S.toolkitParams = function (params) {
        var out = {};
        Ext.Object.each(S.compact(params), function (key, value) {
            out[key] = Array.isArray(value) ? value.join(',') : value;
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
    // Send a call to the native API and repeat it after 1 to 3 seconds while
    // the node is busy. The random part keeps open pages from asking together.
    // Reads wait for their turn. Other calls, such as a change or a cancel,
    // start at once.
    S.nodeRequest = function (options) {
        var left = S.busyRetries;
        function send(done) {
            var ended = false;
            function finish(report, response) {
                if (ended) { return; } ended = true;
                window.clearTimeout(guard);
                done();
                if (report) { report(response); }
            }
            // PVE reports nothing when an answer is not JSON, for example the
            // sign-in page of a proxy. Report it here, so that no page waits
            // forever and a read does not keep its place.
            var guard = window.setTimeout(function () {
                finish(options.failure, {status: 200, htmlStatus: pvetkGettext('Invalid server response')});
            }, (options.timeout || 30000) + 5000);
            Proxmox.Utils.API2Request(Object.assign({}, options, {
                success: function (response) { finish(options.success, response); },
                failure: function (response) {
                    if (!ended && left > 0 && S.refusedAsBusy(response)) {
                        ended = true;
                        left -= 1;
                        window.clearTimeout(guard);
                        window.setTimeout(function () { send(done); }, 1000 + Math.random() * 2000);
                        return;
                    }
                    finish(options.failure, response);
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
                    reject(S.toolkitError(node, S.apiStatus(r),
                        S.apiErrorMessage(r, pvetkGettext('Request failed')), r && r.result));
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
        Proxmox.Utils.API2Request({
            url: path, method: 'GET', timeout: timeout || 30000,
            success: function (r) { if (ok) { ok((r.result && r.result.data) || []); } },
            failure: function (r) { if (fail) { fail(r); } }
        });
    };
    S.clusterNodeStates = {};
    S.clusterNodeRows = [];
    S.clusterNodeStatesAt = 0;
    S.clusterNodeStatesTtl = 2000;
    S.clusterNodeStateWaiters = [];
    S.invalidateClusterNodeStates = function () {
        S.clusterNodeStatesAt = 0;
    };
    // A malformed node census must not become a smaller, apparently valid one.
    S.rejectClusterNodeStates = function () {
        S.clusterNodeStates = Object.create(null);
        S.clusterNodeRows = [];
        S.invalidateClusterNodeStates();
        return null;
    };
    S.setClusterNodeStates = function (rows, nodesOnly) {
        var states = Object.create(null), nodeRows = [];
        if (!Array.isArray(rows) || !rows.length || rows.length > 16384) {
            return S.rejectClusterNodeStates();
        }
        for (var row of rows) {
            if (!row || typeof row !== 'object' || Array.isArray(row)) {
                return S.rejectClusterNodeStates();
            }
            if (!nodesOnly && typeof row.type === 'string' && row.type !== 'node') { continue; }
            if ((row.type !== undefined && row.type !== 'node') ||
                typeof row.node !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(row.node) ||
                Object.prototype.hasOwnProperty.call(states, row.node) || nodeRows.length >= 256) {
                return S.rejectClusterNodeStates();
            }
            var status = ['online', 'offline', 'unknown'].includes(row.status) ? row.status : 'unknown';
            if (Object.prototype.hasOwnProperty.call(row, 'online') &&
                (![true, false, 0, 1].includes(row.online) || status === 'unknown' ||
                    Boolean(row.online) !== (status === 'online'))) {
                return S.rejectClusterNodeStates();
            }
            nodeRows.push(row);
            states[row.node] = {node:row.node, online:status === 'online', status:status, raw:row};
        }
        if (!nodeRows.length) { return S.rejectClusterNodeStates(); }
        S.clusterNodeStates = states;
        S.clusterNodeRows = nodeRows;
        S.clusterNodeStatesAt = Date.now();
        return states;
    };
    S.loadClusterNodeStates = function (ok, fail, force) {
        var age = Date.now() - S.clusterNodeStatesAt,
            fresh = !force && S.clusterNodeStatesAt > 0 && age >= 0 && age < S.clusterNodeStatesTtl;
        if (fresh) {
            var cached = S.clusterNodeStates, cachedRows = S.clusterNodeRows, observedAt = S.clusterNodeStatesAt;
            Ext.defer(function () {
                var elapsed = Date.now() - observedAt;
                if (cached !== S.clusterNodeStates || observedAt !== S.clusterNodeStatesAt ||
                    elapsed < 0 || elapsed >= S.clusterNodeStatesTtl) {
                    if (fail) { fail({result:{message:'Cluster node observation expired'}}); }
                } else if (ok) { ok(cached, cachedRows); }
            }, 0);
            return;
        }
        if (S.clusterNodeStateWaiters.length) {
            S.clusterNodeStateWaiters.push({ok:ok, fail:fail});
            return;
        }
        S.clusterNodeStateWaiters.push({ok:ok, fail:fail});
        S.clusterApi('/cluster/resources?type=node', function (rows) {
            var waiters = S.clusterNodeStateWaiters.slice();
            S.clusterNodeStateWaiters.length = 0;
            var observed = S.setClusterNodeStates(rows, true), observedRows = S.clusterNodeRows;
            Ext.Array.each(waiters, function (waiter) {
                if (!observed) {
                    if (waiter.fail) { waiter.fail({result:{message:'Invalid cluster node observation'}}); }
                } else if (waiter.ok) { waiter.ok(observed, observedRows); }
            });
        }, function (response) {
            var waiters = S.clusterNodeStateWaiters.slice();
            S.clusterNodeStateWaiters.length = 0;
            S.rejectClusterNodeStates();
            Ext.Array.each(waiters, function (waiter) {
                if (waiter.fail) { waiter.fail(response); }
            });
        });
    };
    S.onlineClusterNodes = function (ok, fail) {
        S.loadClusterNodeStates(function (states, rows) {
            var online = Ext.Array.filter(rows || [], function (row) {
                return row && row.node && states[row.node] && states[row.node].online && S.nodeApiAvailable(row.node);
            });
            if (ok) { ok(online, states); }
        }, fail);
    };
    S.nodeOnline = function (node) {
        var state = S.clusterNodeStates && S.clusterNodeStates[node];
        return !!(state && state.online);
    };
    S.query = function (params) {
        var parts = [];
        Ext.Object.each(params || {}, function (k, v) {
            if (v !== undefined && v !== null && v !== '') { parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(v)); }
        });
        return parts.length ? '?' + parts.join('&') : '';
    };
    S.downloadUrl = function (node, endpoint, params) {
        return '/api2/json' + S.toolkitPath(node, endpoint) + S.query(params);
    };
    S.safeFilename = function (value) { return String(value || 'pve-toolkit-support.tar.gz').replace(/[\\/:*?"<>|]+/g, '_'); };
    S.saveBlob = function (blob, filename) {
        var link = document.createElement('a'), url = URL.createObjectURL(blob);
        link.href = url; link.download = S.safeFilename(filename); link.style.display = 'none';
        document.body.appendChild(link); link.click(); document.body.removeChild(link);
        window.setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
    };
    S.downloadText = function (filename, text) { S.saveBlob(new Blob([String(text || '')], {type:'text/plain;charset=utf-8'}), filename); };
    S.navigateDownload = function (node, endpoint, params) {
        window.location.assign(S.downloadUrl(node, endpoint, params));
        return true;
    };
    S.saveDownload = function (node, endpoint, params, filename, prefetched, onError) {
        try { return S.navigateDownload(node, endpoint, params); }
        catch (error) { if (onError) { onError(error); } return false; }
    };
    S.statusHtml = function (kind, text) {
        return '<div class="pvetk-suite-status pvetk-suite-status-' + S.escape(kind || 'info') + '">' + S.escape(pvetkGettext(text || '')) + '</div>';
    };
    // Grid-friendly state: PVE-style icon + text instead of a filled pill.
    S.stateHtml = function (kind, text) {
        return '<span class="pvetk-state pvetk-state-' + S.escape(kind || 'info') + '">' + S.escape(pvetkGettext(text || '')) + '</span>';
    };
    S.overviewKinds = {Healthy:'success', Available:'success', Partial:'warning', 'Action required':'warning', Degraded:'critical',
        Unavailable:'critical', Failed:'critical', Unknown:'muted', Absent:'muted', critical:'critical', warning:'warning', info:'info'};
    S.overviewKind = function (state) { return Object.prototype.hasOwnProperty.call(S.overviewKinds, state) ? S.overviewKinds[state] : 'info'; };
    // Neutral lifecycle chip (active / acknowledged / resolved).
    S.chip = function (state, text) {
        return '<span class="pvetk-suite-chip pvetk-suite-chip-' + S.escape(state || 'active') + '">' + S.escape(pvetkGettext(text || state || '')) + '</span>';
    };
    S.badge = function (kind, text) {
        return '<span class="pvetk-suite-badge pvetk-suite-badge-' + S.escape(kind || 'info') + '">' + S.escape(pvetkGettext(text || '')) + '</span>';
    };
    S.bar = function (value, label) {
        if (S.rrdNumber(value) === null) { return S.statusHtml('warning', pvetkGettext('Unknown')); }
        var pct = Math.max(0, Math.min(100, S.number(value)));
        // Utilisation colouring: >=80% warning, >=90% critical (CPU alert thresholds; RAM/storage alerts use 85/95).
        var level = pct >= 90 ? ' critical' : (pct >= 80 ? ' warning' : '');
        return '<div class="pvetk-suite-bar-row"><span>' + S.escape(label || '') + '</span><div class="pvetk-suite-bar' + level + '"><i style="width:' + pct.toFixed(1) + '%"></i></div><b>' + S.formatPct(pct) + '</b></div>';
    };
    S.gauge = function (value, title, detail) {
        if (S.rrdNumber(value) === null) { return S.statusHtml('warning', pvetkGettext('Unknown')); }
        var pct = Math.max(0, Math.min(100, S.number(value)));
        return '<div class="pvetk-suite-gauge-card"><div class="pvetk-suite-gauge" style="--pvetk-value:' + pct.toFixed(1) + '"><div><b>' + S.formatPct(pct) + '</b><span>' + S.escape(title) + '</span></div></div><small>' + S.escape(detail || '') + '</small></div>';
    };
    S.registerModule = function (meta) {
        if (!meta || !meta.id || typeof meta.makeConfig !== 'function') { return; }
        if (!S.modules[meta.id]) { S.order.push(meta.id); }
        S.modules[meta.id] = meta;
        S.order.sort(function (left, right) {
            return S.number((S.modules[left] || {}).order) -
                S.number((S.modules[right] || {}).order);
        });
    };
    S.loadScriptOnce = function (id, url, ok, fail, integrity) {
        var existing = document.getElementById(id), script = existing, timer;
        // A single tab can only use one implementation of a global module.
        if (integrity && existing && existing.integrity !== integrity) {
            fail();
            return;
        }
        if (existing && existing.getAttribute('data-loaded') === '1') { ok(); return; }
        if (!script) {
            script = document.createElement('script');
            if (integrity) {
                if (!('integrity' in script)) { fail(); return; }
                script.integrity = integrity;
            }
            script.id = id; script.src = url; script.async = false;
        }
        function cleanup() {
            window.clearTimeout(timer);
            script.removeEventListener('load', loaded); script.removeEventListener('error', failed);
        }
        function loaded() { cleanup(); script.setAttribute('data-loaded', '1'); ok(); }
        function failed() {
            cleanup();
            if (script.parentNode) { script.parentNode.removeChild(script); }
            if (fail) { fail(PVEToolkitI18n.format('Unable to load {0}. Check the connection to the node and try again.', [url])); }
        }
        script.addEventListener('load', loaded, {once:true});
        script.addEventListener('error', failed, {once:true});
        timer = window.setTimeout(failed, 30000);
        if (!existing) { document.head.appendChild(script); }
    };
    // Per-operation queue. Completion order never changes the input/result mapping.
    S.mapLimit = function (items, worker, finish, alive) {
        var next = 0, active = 0, complete = 0, results = [], pumping = false;
        function pump() {
            if (pumping || (alive && !alive())) { return; }
            pumping = true;
            while (active < 4 && next < items.length && (!alive || alive())) {
                (function (index) {
                    var settled = false; active += 1;
                    worker(items[index], function (result) {
                        if (settled) { return; } settled = true;
                        results[index] = result; active -= 1; complete += 1;
                        if (complete === items.length) { if (!alive || alive()) { finish(results); } }
                        else { pump(); }
                    });
                }(next++));
            }
            pumping = false;
        }
        if (!items.length) { finish([]); return; }
        pump();
    };
    S.ensureModuleReady = function (meta, row, ok, fail) {
        if (!meta.asset || !meta.ready || meta.ready()) { ok(S.modules[meta.id] || meta); return; }
        S.loadScriptOnce('pve-toolkit-module-' + meta.id, meta.asset + '?ver=' + encodeURIComponent((row && row.version) || ''), function () {
            var loaded = S.modules[meta.id] || meta;
            if (loaded.ready && !loaded.ready()) { if (fail) { fail(PVEToolkitI18n.format('{0} was loaded but did not start.', [meta.title])); } return; }
            ok(loaded);
        }, fail);
    };


    S.registerModule({
        id:'initiator', title: pvetkGettext('Storage inventory'), iconCls:'fa fa-exchange', order:10,
        description:'Read-only native SAN observation. Use native PVE views for management.',
        asset:'/pve2/js/pve-toolkit-storage.js',
        ready:function(){ return !!Ext.ClassManager.get('PVE.PVEToolkitStorage.NativeSan'); },
        makeConfig:function(node){
            if(!this.ready()){ throw new Error('Storage inventory UI asset is not loaded.'); }
            return {xtype:'pveToolkitNativeSan',nodename:node};
        }
    });

    S.registerModule({
        id:'timesync', title: pvetkGettext('Time Sync'), iconCls:'fa fa-clock-o', order:40,
        description:'Host Chrony, VMClock, KVM PTP and hardware PHC management.',
        asset:'/pve2/js/pve-toolkit-pve-timesync.js',
        ready:function(){
            return !!(window.PVEToolkitTimeSync && window.PVEToolkitTimeSync.views &&
                window.PVEToolkitTimeSync.views.overview && window.PVEToolkitTimeSync.views.host &&
                window.PVEToolkitTimeSync.views.vms);
        },
        makeConfig:function(node){
            if(!this.ready()){throw new Error('Time Sync UI asset is not loaded.');}
            function tab(key){
                var view=window.PVEToolkitTimeSync.views[key],cfg=view.factory(node);
                cfg.title=view.text;cfg.iconCls=view.iconCls;cfg.itemId='suite-'+view.itemId;return cfg;
            }
            return {xtype:'tabpanel',border:false,activeTab:0,items:[tab('overview'),tab('host'),tab('vms')]};
        }
    });

    S.moduleInventory = {};
    S.moduleInventoryData = {};
    S.moduleInventoryAt = {};
    S.moduleInventoryWaiters = Object.create(null);
    S.moduleInventoryTtl = 3000;
    S.invalidateModuleInventory = function (node) {
        if (node) {
            delete S.moduleInventoryAt[node];
            delete S.moduleInventoryData[node];
            delete S.moduleInventory[node];
            return;
        }
        S.moduleInventory = {};
        S.moduleInventoryData = {};
        S.moduleInventoryAt = {};
    };
    S.loadInventory = function (node, cb, fail, force) {
        var now = Date.now(), at = S.moduleInventoryAt[node] || 0;
        if (!force && at && (now - at) < S.moduleInventoryTtl && S.moduleInventoryData[node]) {
            Ext.defer(function () { cb(S.moduleInventory[node] || {}, S.moduleInventoryData[node]); }, 0);
            return;
        }
        if (S.moduleInventoryWaiters[node]) {
            S.moduleInventoryWaiters[node].push({ok:cb, fail:fail});
            return;
        }
        S.moduleInventoryWaiters[node] = [{ok:cb, fail:fail}];
        S.api(node, 'modules', 'GET', {}, function (data) {
            var valid = !!data && Ext.isArray(data.modules), ids = Object.create(null);
            if (valid) { Ext.Array.each(data.modules, function (row) {
                if (!row || typeof row.id !== 'string' || !/^[a-z][a-z0-9-]*$/.test(row.id) || ids[row.id]) { valid = false; return; }
                ids[row.id] = true;
            }); }
            if (!valid) {
                var invalidWaiters = S.moduleInventoryWaiters[node] || [];
                delete S.moduleInventoryWaiters[node]; S.invalidateModuleInventory(node);
                Ext.Array.each(invalidWaiters, function (waiter) { if (waiter.fail) { waiter.fail({result: {message: 'Invalid module inventory response'}}); } });
                return;
            }
            var map = {}, waiters = S.moduleInventoryWaiters[node] || [];
            Ext.Array.each(data.modules || [], function (m) { map[m.id] = m; });
            S.moduleInventory[node] = map;
            S.moduleInventoryData[node] = data;
            S.moduleInventoryAt[node] = Date.now();
            delete S.moduleInventoryWaiters[node];
            Ext.Array.each(waiters, function (waiter) { if (waiter.ok) { waiter.ok(map, data); } });
        }, function (response) {
            var waiters = S.moduleInventoryWaiters[node] || [];
            delete S.moduleInventoryWaiters[node];
            S.invalidateModuleInventory(node);
            Ext.Array.each(waiters, function (waiter) { if (waiter.fail) { waiter.fail(response); } });
        });
    };
    // The row of a node without a module list. A user without the permission
    // cannot repair anything, so "forbidden" is not a problem of the node.
    S.failedInventory = function (node, response) {
        var forbidden = S.apiStatus(response) === 403;
        return {node: node, api: false, core: '', modules: {}, forbidden: forbidden,
            error: forbidden ? pvetkGettext('You have no permission to read this node') : S.apiErrorMessage(response, 'Suite API unavailable')};
    };
    S.loadClusterInventories = function (nodes, cb) {
        S.loadClusterNodeStates(function (states) {
            S.mapLimit(nodes, function (node, done) {
                if ((states[node] && !states[node].online) || !S.nodeApiAvailable(node)) {
                    done({node:node, api:false, offline:!!(states[node] && states[node].status === 'offline'), core:'', modules:{},
                        error:states[node] && states[node].status === 'offline' ? 'Node is offline' : 'Node API is temporarily unavailable'});
                    return;
                }
                S.loadInventory(node, function (map, data) {
                    done({node:node, api:true, core:data.core_version || '', core_status:data.core_package_status, core_observed:data.core_observed_version, modules:map});
                }, function (error) { done(S.failedInventory(node, error)); });
            }, cb);
        }, function () {
            S.mapLimit(nodes, function (node, done) {
                S.loadInventory(node, function (map, data) {
                    done({node:node, api:true, core:data.core_version || '', core_status:data.core_package_status, core_observed:data.core_observed_version, modules:map});
                }, function (error) { done(S.failedInventory(node, error)); });
            }, cb);
        });
    };
    // One problem. "next" adds what the overview shows with it: "node" (one
    // name or several), "advice" (what to do) and "open", the place to go to:
    // {select: id in the PVE resource tree, tab: tab of a node page},
    // {select: 'root', dctab: tab of the Datacenter} or
    // {overview: itemId of a tab of the overview itself}.
    S.alert = function (severity, source, resource, message, value, next) {
        return Object.assign({severity:severity, status:'active', source:source, resource:resource, message:message, value:value || ''}, next);
    };
    // Next step for a problem of one node that is solved on a tab of its page.
    S.nodeStep = function (node, tab, advice) {
        return {node: node, advice: advice, open: {select: 'node/' + node, tab: tab}};
    };
    // Open a page of the PVE web interface the way PVE does it: a node page
    // takes its tab from the state "nodetab", the Datacenter from "dctab".
    // The third argument reports the
    // change, which is needed when the page of this node is open already.
    S.openPage = function (target) {
        var workspace = Ext.ComponentQuery.query('pveStdWorkspace')[0];
        if (!workspace) { return; }
        if (target.tab) { Ext.state.Manager.getProvider().set('nodetab', {value: target.tab}, true); }
        if (target.dctab) { Ext.state.Manager.getProvider().set('dctab', {value: target.dctab}, true); }
        workspace.selectById(target.select);
    };
    S.moduleAdvice = {
        'Action required': 'Finish the package setup in the node shell: dpkg --configure -a',
        Degraded: 'Reinstall the package of this module on the node',
        Unknown: 'Check the packages in the node shell: dpkg --audit'
    };
    S.severityRank = {critical: 0, warning: 1, info: 2};
    // Readiness is positive evidence; installation alone is not sufficient.
    S.moduleObservation = function (inventory, id) {
        var mod = inventory && inventory.modules && inventory.modules[id];
        if (!inventory || !inventory.api) { return {state: 'Unavailable', reason: inventory && inventory.error || pvetkGettext('Suite API unavailable')}; }
        if (!mod) { return {state: 'Unknown', reason: pvetkGettext('Module observation is missing')}; }
        if (mod.ready === true && mod.installed === true) {
            return {state: 'Healthy', reason: pvetkGettext('Configured package and runtime are ready')};
        }
        var state = mod.state === 'absent' ? 'Absent' : mod.state === 'unconfigured' ? 'Action required' :
            mod.state === 'unknown' || mod.ready === undefined ? 'Unknown' : 'Degraded';
        return {state: state, reason: mod.readiness_reason || pvetkGettext('Readiness has not been verified')};
    };
    // These storages only connect the node to volumes. PVE reports the size 0
    // for them, so they count as available but not in the capacity.
    S.isConnectionStorage = function (row) {
        return row.plugintype === 'iscsi' || row.plugintype === 'iscsidirect' || row.plugintype === 'nvmeof';
    };
    // "san" is the optional answer of S.loadSanStatus.
    S.buildSnapshot = function (resources, inventories, san) {
        var nodes = [], vms = [], observations = [], inventory = {}, alerts = [], moduleVersions = {},
            maxCpu = 0, usedCpu = 0, maxMem = 0, usedMem = 0, maxDisk = 0, usedDisk = 0,
            down = {}, statesComplete = true, cpuComplete = true, memComplete = true, diskComplete = true, observedNodes = 0, readyNodes = 0, unknownModules = 0;
        Ext.Array.each(inventories || [], function (row) { inventory[row.node] = row; });
        Ext.Array.each(resources || [], function (row) {
            if (!row) { return; }
            if (row.type === 'node') { nodes.push(row); }
            else if (row.type === 'qemu' || row.type === 'lxc') { vms.push(row); }
            else if (row.type === 'storage') { observations.push(row); }
        });
        Ext.Array.each(nodes, function (node) {
            var online = node.status === 'online', rawCpu = S.rrdNumber(node.cpu), rawMem = S.rrdNumber(node.mem),
                cores = S.rrdNumber(node.maxcpu), total = S.rrdNumber(node.maxmem), inv = inventory[node.node],
                cpu = online && rawCpu !== null && cores > 0 ? rawCpu * 100 : null,
                mem = online && rawMem !== null && total > 0 ? S.pct(rawMem, total) : null;
            if (cpu === null) { cpuComplete = false; } else { maxCpu += cores; usedCpu += rawCpu * cores; }
            if (mem === null) { memComplete = false; } else { maxMem += total; usedMem += rawMem; }
            function problem(severity, source, message, value, tab, advice) {
                alerts.push(S.alert(severity, source, node.node, message, value, S.nodeStep(node.node, tab, advice)));
            }
            // A node that does not answer is one problem, not one per check
            // and storage.
            if (!online) { down[node.node] = true; }
            if (node.status === 'offline') { problem('critical', 'Proxmox', 'Node is offline', 'offline', 'summary', 'Check the power and the network of the node'); return; }
            if (!online) { problem('warning', 'Proxmox', 'Node status is unknown', 'Unknown', 'summary', 'Check the cluster network and the service pvestatd on the node'); return; }
            if (cpu !== null && cpu >= 80) { problem(cpu >= 90 ? 'critical' : 'warning', 'Resources', 'Node CPU utilization is high', S.formatPct(cpu), 'summary', 'Find the guest that uses the CPU, limit it or move it to another node'); }
            if (mem !== null && mem >= 85) { problem(mem >= 95 ? 'critical' : 'warning', 'Resources', 'Node memory utilization is high', S.formatPct(mem), 'summary', 'Stop guests or move them to another node'); }
            if (inv && inv.forbidden) { statesComplete = false; return; }
            if (!inv || !inv.api) { problem('warning', 'PVE Toolkit', inv && inv.error || 'Suite API unavailable', 'Unavailable', 'services', 'Check that PVE Toolkit is installed on the node and that pvedaemon and pveproxy run'); return; }
            observedNodes += 1;
            if (inv.core && inv.core !== S.version) { problem('warning', 'PVE Toolkit', 'Core version differs from this UI', inv.core + ' / ' + S.version, 'summary', 'Install the same PVE Toolkit version on all nodes, then reload this page'); }
            var nodeReady = !!inv.core;
            if (!inv.core) { unknownModules += 1; problem('warning', 'PVE Toolkit', 'Core package configuration has not been verified', 'Unknown', 'summary', S.moduleAdvice['Action required']); }
            Ext.Array.each(S.order, function (id) {
                var mod = inv.modules[id], status = S.moduleObservation(inv, id);
                if (status.state === 'Unknown') { unknownModules += 1; }
                if (status.state !== 'Healthy' && status.state !== 'Absent') { nodeReady = false; problem(status.state === 'Degraded' ? 'critical' : 'warning', S.modules[id].title, status.reason, status.state, 'summary', S.moduleAdvice[status.state]); }
                if (!mod) { return; }
                if (mod.version) { moduleVersions[id] = moduleVersions[id] || {}; moduleVersions[id][mod.version] = true; }
            });
            // What suite-attention.js found inside the modules.
            alerts = alerts.concat(inv.problems || []);
            if (inv.unchecked) { statesComplete = false; }
            if (nodeReady) { readyNodes += 1; }
        });
        if (san) {
            alerts = alerts.concat(S.sanProblems(san, Ext.Array.map(Ext.Array.filter(nodes, function (node) { return !down[node.node]; }), function (node) { return node.node; })));
            if (san.unchecked) { statesComplete = false; }
        }
        // Keep all per-node observations. Deduplicate only the capacity total.
        var storages = [], shared = {};
        Ext.Array.each(observations, function (storage) {
            if (!storage.shared) { storages.push(storage); return; }
            var key = storage.storage || storage.id;
            (shared[key] = shared[key] || []).push(storage);
        });
        Ext.Object.each(shared, function (key, rows) {
            var first = Object.assign({}, rows[0]), used = [], sizes = [], seen = {}, missing = [], differs = false, complete = rows.length > 0, connection = S.isConnectionStorage(first);
            Ext.Array.each(rows, function (row) {
                var u=S.rrdNumber(row.disk), n=S.rrdNumber(row.maxdisk);
                if (!row.node || seen[row.node] || row.status !== 'available' || !connection && (u===null || !(n>0))) { complete=false; if (!down[row.node]) { missing.push(row.node); } }
                else if (!connection) { used.push(u); sizes.push(n); }
                seen[row.node]=true;
            });
            if(sizes.length){
                var size=Math.max.apply(null,sizes), tolerance=Math.max(1073741824,size*0.01);
                if(Math.max.apply(null,sizes)-Math.min.apply(null,sizes)>size*0.01 || Math.max.apply(null,used)-Math.min.apply(null,used)>tolerance){complete=false;differs=true;}
                if(complete){first.maxdisk=size;first.disk=Math.max.apply(null,used);}
            }
            storages.push(first);
            if (!complete) { diskComplete = false; }
            if (missing.length || differs) {
                alerts.push(S.alert('warning', 'Storage', key, 'Shared storage observations are unavailable or inconsistent; inspect per-node visibility', 'Inconsistent',
                    {node: (missing.length ? missing : Ext.Array.map(rows, function (row) { return row.node; })).join(', '),
                        advice: 'Compare this storage on all nodes and restore the connection where it is missing', open: {overview: 'overviewStorage'}}));
            }
        });
        Ext.Array.each(storages, function (storage) {
            var used = S.rrdNumber(storage.disk), size = S.rrdNumber(storage.maxdisk);
            if (!storage.shared && storage.status !== 'available' && !down[storage.node]) {
                alerts.push(S.alert('warning', 'Storage', storage.storage || storage.id, 'Storage is not available on the node', 'Unavailable',
                    {node: storage.node, advice: 'Check the disk or the connection of this storage on the node', open: {select: storage.id}}));
            }
            if (storage.status === 'available' && S.isConnectionStorage(storage)) { return; }
            if (used === null || !(size > 0) || storage.status !== 'available') { diskComplete = false; return; }
            maxDisk += size; usedDisk += used;
            var pct = S.pct(used, size);
            if (pct >= 85) { alerts.push(S.alert(pct >= 95 ? 'critical' : 'warning', 'Storage', storage.storage || storage.id, 'Storage utilization is high', S.formatPct(pct),
                {node: storage.shared ? '' : storage.node, advice: 'Delete data that is not needed or extend the storage', open: {select: storage.id}})); }
        });
        Ext.Object.each(moduleVersions, function (id, versions) {
            if (Ext.Object.getKeys(versions).length > 1) { alerts.push(S.alert('warning', 'PVE Toolkit', id, 'Mixed module versions detected', Ext.Object.getKeys(versions).join(', '),
                {advice: 'Install the same PVE Toolkit version on all nodes, then reload this page', open: {overview: 'overviewModules'}})); }
        });
        alerts.sort(function (a, b) { return S.severityRank[a.severity] - S.severityRank[b.severity]; });
        // A critical problem comes before missing data: the state must not
        // look better than the list below it.
        var counts = S.severityCounts(alerts), state = !nodes.length ? 'Unknown' : !observedNodes && statesComplete ? 'Unavailable' :
            counts.critical ? 'Degraded' : !observedNodes ? 'Unknown' :
            observedNodes !== nodes.length || (unknownModules > 0 && readyNodes > 0) ? 'Partial' : unknownModules > 0 ? 'Unknown' : counts.warning ? 'Action required' : statesComplete ? 'Healthy' : 'Partial';
        return {resources: resources || [], nodes: nodes, vms: vms, storages: storages, storageObservations: observations,
            inventories: inventories || [], inventory: inventory, san: san, alerts: alerts, state: state, observedNodes: observedNodes, readyNodes: readyNodes, complete: nodes.length > 0 && storages.length > 0 && observedNodes === nodes.length && unknownModules === 0 && statesComplete && cpuComplete && memComplete && diskComplete,
            cpu: nodes.length && cpuComplete && maxCpu > 0 ? S.pct(usedCpu, maxCpu) : null,
            ram: nodes.length && memComplete && maxMem > 0 ? S.pct(usedMem, maxMem) : null,
            storage: storages.length && diskComplete && maxDisk > 0 ? S.pct(usedDisk, maxDisk) : null,
            usedMem: usedMem, maxMem: maxMem, usedDisk: usedDisk, maxDisk: maxDisk,
            runningVms: Ext.Array.filter(vms, function (v) { return v.status === 'running'; }).length};
    };
    S.scopeSnapshot = function (snapshot, node) {
        return S.buildSnapshot(Ext.Array.filter(snapshot.resources || [], function (row) { return row.node === node; }),
            Ext.Array.filter(snapshot.inventories || [], function (row) { return row.node === node; }), snapshot.san);
    };
    // "extend" may add more data to the inventories before they are used, and
    // gives the state of the SAN paths to the function that it calls at the end.
    S.loadSnapshot = function (cb, fail, extend) {
        S.clusterApi('/cluster/resources', function (resources) {
            if (!Ext.isArray(resources)) { if (fail) { fail({result: {message: 'Invalid cluster resource response'}}); } return; }
            var nodeNames = [];
            if (!S.setClusterNodeStates(resources, false)) {
                if (fail) { fail({result:{message:'Invalid cluster node observation'}}); }
                return;
            }
            Ext.Array.each(S.clusterNodeRows, function (row) { nodeNames.push(row.node); });
            S.loadClusterInventories(nodeNames, function (inventories) {
                function finish(san) { cb(S.buildSnapshot(resources, inventories, san)); }
                if (extend) { extend(inventories, finish); } else { finish(); }
            });
        }, fail);
    };
    S.base64Json = function (value) {
        return window.btoa(unescape(encodeURIComponent(JSON.stringify(value || []))));
    };
    S.formatBits = function (bps) {
        var value=S.number(bps),units=['bit/s','Kbit/s','Mbit/s','Gbit/s','Tbit/s'],i=0;
        while(value>=1000&&i<units.length-1){value/=1000;i+=1;}
        return (value>=100||i===0?value.toFixed(0):value.toFixed(2))+' '+units[i];
    };
    S.loadNodeRrd = function (node, timeframe, cb, fail) {
        S.clusterApi('/nodes/'+encodeURIComponent(node)+'/rrddata'+S.query({timeframe:timeframe,cf:'AVERAGE'}), cb, fail);
    };
    // Unknown RRD samples are gaps, never measurements of zero utilization.
    S.rrdNumber = function (value) {
        if (value === null || value === undefined || typeof value === 'boolean' || String(value).trim() === '') { return null; }
        var n = Number(value); return isFinite(n) && n >= 0 ? n : null;
    };
    S.rrdPoints = function (rows) {
        var points=[];
        Ext.Array.each(rows||[],function(row){
            if(!row||!S.rrdNumber(row.time)){return;}
            var cpu=S.rrdNumber(row.cpu),used=S.rrdNumber(row.memused === undefined ? row.mem : row.memused),total=S.rrdNumber(row.memtotal === undefined ? row.maxmem : row.memtotal);
            points.push({time:Number(row.time),cpu:cpu===null?null:cpu*100,mem:used!==null&&total>0?S.pct(used,total):null,
                usedMem:used,maxmem:total,maxcpu:S.rrdNumber(row.maxcpu),netin:S.rrdNumber(row.netin),netout:S.rrdNumber(row.netout)});
        });
        return points.sort(function(a,b){return a.time-b.time;});
    };
    S.aggregateRrd = function (nodes, timeframe, cb) {
        var pending=nodes.length,buckets={},errors=[];
        if(!pending){cb([],errors);return;}
        Ext.Array.each(nodes,function(node){
            S.loadNodeRrd(node,timeframe,function(rows){
                Ext.Array.each(S.rrdPoints(rows),function(row){
                    var b=buckets[row.time]=buckets[row.time]||{time:row.time,cpuUsed:0,maxcpu:0,mem:0,maxmem:0,cpuNodes:0,memNodes:0};
                    if(row.cpu!==null&&row.maxcpu>0){b.cpuUsed+=row.cpu*row.maxcpu;b.maxcpu+=row.maxcpu;b.cpuNodes+=1;}
                    if(row.mem!==null){b.mem+=row.usedMem;b.maxmem+=row.maxmem;b.memNodes+=1;}
                });
                pending-=1;if(!pending){finish();}
            },function(r){errors.push(node+': '+((r&&r.htmlStatus)||'RRD unavailable'));pending-=1;if(!pending){finish();}});
        });
        function finish(){
            var points=[];
            Ext.Object.each(buckets,function(key,b){points.push({time:b.time,
                cpu:b.cpuNodes===nodes.length?b.cpuUsed/b.maxcpu:null,
                mem:b.memNodes===nodes.length?S.pct(b.mem,b.maxmem):null});});
            points.sort(function(a,b){return a.time-b.time;});cb(points,errors);
        }
    };
    S.historyChart = function (points, note) {
        points=(points||[]).slice().sort(function(a,b){return a.time-b.time;});
        var available=Ext.Array.filter(points,function(p){return S.rrdNumber(p.cpu)!==null||S.rrdNumber(p.mem)!==null;});
        if(!available.length){return S.statusHtml('warning',(note?note+' · ':'')+'No complete RRD measurements are available for the selected scope/time range.');}
        var w=920,h=236,padL=44,padR=14,padT=14,padB=30,innerW=w-padL-padR,innerH=h-padT-padB;
        var first=points[0].time,last=points[points.length-1].time,step=Infinity;
        Ext.Array.each(points,function(p,i){if(i&&p.time>points[i-1].time){step=Math.min(step,p.time-points[i-1].time);}});
        function path(field){
            var out=[],connected=false,previous=null;
            Ext.Array.each(points,function(row){
                var value=S.rrdNumber(row[field]);
                if(value===null){connected=false;return;}
                if(previous!==null&&row.time-previous>step*1.5){connected=false;}
                var v=Math.min(100,value),x=padL+(last===first?innerW/2:(row.time-first)/(last-first)*innerW),y=padT+(1-v/100)*innerH;
                out.push((connected?'L':'M')+x.toFixed(1)+' '+y.toFixed(1));connected=true;previous=row.time;
                // A zero-length line with round caps keeps isolated samples visible.
                out.push('L'+x.toFixed(1)+' '+y.toFixed(1));
            });return out.join(' ');
        }
        function label(ts){return Ext.Date.format(new Date(ts*1000),'m-d H:i');}
        var grid=[],i;for(i=0;i<=4;i+=1){var y=padT+(i/4)*innerH,val=100-i*25;grid.push('<line x1="'+padL+'" y1="'+y+'" x2="'+(w-padR)+'" y2="'+y+'" class="pvetk-suite-chart-grid"/><text x="4" y="'+(y+4)+'">'+val+'%</text>');}
        return '<div class="pvetk-suite-history"><div class="pvetk-suite-chart-legend"><span><i class="cpu"></i>CPU</span><span><i class="ram"></i>Memory</span><span class="pvetk-suite-muted">'+S.escape(note||'RRD AVERAGE')+' · Gaps mean unavailable samples</span></div><svg viewBox="0 0 '+w+' '+h+'" role="img" aria-label="RRD CPU and memory history">'+grid.join('')+'<path d="'+path('cpu')+'" class="pvetk-suite-chart-line cpu" stroke-linecap="round"/><path d="'+path('mem')+'" class="pvetk-suite-chart-line ram" stroke-linecap="round"/><text x="'+padL+'" y="'+(h-6)+'">'+S.escape(label(first))+'</text><text text-anchor="end" x="'+(w-padR)+'" y="'+(h-6)+'">'+S.escape(label(last))+'</text></svg></div>';
    };
    S.severityCounts = function (alerts) {
        var counts={critical:0,warning:0,info:0,total:0};
        Ext.Array.each(alerts || [], function(a){counts.total+=1;if(counts[a.severity]!==undefined){counts[a.severity]+=1;}});
        return counts;
    };
    S.alertRowsHtml = function (alerts, limit) {
        var rows=[];
        Ext.Array.each((alerts || []).slice(0, limit || 8), function(a){
            rows.push('<tr><td>'+S.badge(a.severity,a.severity)+'</td><td>'+S.escape(a.message)+'</td><td>'+S.escape(a.resource)+'</td><td>'+S.escape(a.value)+'</td></tr>');
        });
        if(!rows.length){rows.push('<tr><td colspan="4"><span class="pvetk-suite-muted">No active suite/resource alerts.</span></td></tr>');}
        return rows.join('');
    };
    S.moduleCell = function (row, id) {
        var mod = (row.modules || {})[id], observation = S.moduleObservation(row, id);
        if (observation.state !== 'Healthy') { return S.stateHtml(observation.state === 'Absent' ? 'muted' : 'warning', pvetkGettext(observation.state) + ': ' + observation.reason); }
        return S.stateHtml('success', mod.version || pvetkGettext('Healthy'));
    };

    Ext.define('PVEToolkit.ModuleCard', {
        extend:'Ext.panel.Panel', alias:'widget.pveToolkitModuleCard', border:false, layout:'fit',
        initComponent:function(){
            var me=this; me.items=[{xtype:'component',padding:20,html:S.statusHtml('loading','Checking module availability...')}];
            me.listeners={afterrender:function(){me.loadModule();}}; Ext.panel.Panel.prototype.initComponent.call(me);
        },
        loadModule:function(){
            var me=this, meta=S.modules[me.moduleId]; if(!meta){return;} me.setLoading(pvetkGettext('Checking PVE Toolkit module...'));
            S.loadInventory(me.nodename,function(map){
                if(!S.alive(me)){return;} me.setLoading(false); var row=map[me.moduleId]; me.removeAll(true);
                if(!row || !row.installed || row.ready === false){me.add({xtype:'component',padding:20,html:S.statusHtml('warning',((row && row.readiness_reason) || PVEToolkitI18n.format('{0} is not installed', [meta.title]))+' · '+pvetkGettext('Node')+': '+me.nodename)});return;}
                S.ensureModuleReady(meta,row,function(loaded){if(!S.alive(me)){return;}S.addModuleView(me,function(){return loaded.makeConfig(me.nodename);},meta.title);},function(message){if(S.alive(me)){me.add({xtype:'component',padding:20,html:S.statusHtml('error',message||('Unable to load '+meta.title+' UI.'))});}});
            },function(resp){if(S.alive(me)){me.setLoading(false);me.removeAll(true);me.add({xtype:'component',padding:20,html:S.statusHtml('error',(resp&&resp.htmlStatus)||'Suite API unavailable on this node.')});}});
        }
    });

    Ext.define('PVEToolkit.LazyAssetCard', {
        extend:'Ext.panel.Panel', alias:'widget.pveToolkitLazyAssetCard', border:false, layout:'fit',
        initComponent:function(){
            var me=this;
            me.items=[{xtype:'component',padding:20,html:S.statusHtml('loading',PVEToolkitI18n.format('Loading {0}...',[me.assetTitle||'PVE Toolkit']))}];
            me.listeners={afterrender:function(){me.loadAsset();}};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        assetReady:function(){var me=this;return !!(me.targetClass && Ext.ClassManager.get(me.targetClass));},
        loadAsset:function(){
            var me=this;
            if(me.assetReady()){me.mountAsset();return;}
            me.setLoading(PVEToolkitI18n.format('Loading {0}...',[me.assetTitle||'PVE Toolkit']));
            S.loadScriptOnce(me.scriptId,me.asset+'?ver='+encodeURIComponent(S.version),function(){
                if(!S.alive(me)){return;}
                if(!me.assetReady()){me.showAssetError(PVEToolkitI18n.format('{0} was loaded but did not start.',[me.assetTitle||'PVE Toolkit']));return;}
                me.mountAsset();
            },function(message){if(S.alive(me)){me.showAssetError(message||PVEToolkitI18n.format('Unable to load {0}.',[me.assetTitle||'PVE Toolkit']));}});
        },
        showAssetError:function(message){
            var me=this;me.setLoading(false);me.removeAll(true);
            me.add({xtype:'component',padding:20,html:S.statusHtml('error',message)});
        },
        mountAsset:function(){
            var me=this;me.setLoading(false);me.removeAll(true);
            try{me.add({xtype:me.targetXtype,nodename:me.nodename});}
            catch(error){me.showAssetError(PVEToolkitI18n.format('Unable to open {0}: {1}',[me.assetTitle||'PVE Toolkit',error.message]));}
        }
    });

    // Observation-first workspace: values are not readiness or write admission.
    S.workspaceSummary = function (scope, snapshot, count, origin) {
        function metric(value) {
            return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100
                ? S.formatPct(value) : pvetkGettext('Unknown');
        }
        function card(label, value) {
            return '<div class="pvt-workspace-metric"><span>' + S.escape(pvetkGettext(label)) +
                '</span><strong>' + S.escape(value) + '</strong></div>';
        }
        var coverage = Number.isSafeInteger(snapshot.observedNodes) && snapshot.observedNodes >= 0 &&
            Array.isArray(snapshot.nodes) && snapshot.observedNodes <= snapshot.nodes.length
            ? snapshot.observedNodes + ' / ' + snapshot.nodes.length : pvetkGettext('Unknown');
        var observations = Number.isSafeInteger(count) && count >= 0 ? count : pvetkGettext('Unknown');
        return '<div class="pvt-workspace-header"><div><strong>PVE Toolkit</strong>' +
            '<span>' + S.escape(scope) + (origin ? ' · ' + S.escape(pvetkGettext('Opened from node')) + ': ' + S.escape(origin) : '') +
            '</span></div><span class="pvt-workspace-version">' + S.escape(S.version) + '</span></div>' +
            '<div class="pvt-workspace-state">' + S.escape(pvetkGettext('Observation status')) + ': ' +
            S.escape(pvetkGettext(snapshot.state || 'Unknown')) + '</div><div class="pvt-workspace-metrics">' +
            card('Nodes observed', coverage) + card('Requires attention', observations) + card('CPU', metric(snapshot.cpu)) +
            card('Memory', metric(snapshot.ram)) + card('Storage', metric(snapshot.storage)) + '</div>';
    };

    // The optional UPS tab is offered only for a ready node-local package.
    S.upsReady = function (ups) {
        return !!(ups && ups.installed === true && ups.ready === true &&
            ups.package === 'pve-toolkit-ups' && ups.version &&
            typeof ups.ui_integrity === 'string' && /^sha256-[A-Za-z0-9+/]{43}=$/.test(ups.ui_integrity));
    };

    // Load the UPS script named by the node's own digest. A script from an
    // earlier load or another build is refused, never used instead.
    S.loadUPS = function (ups, ok, fail) {
        var integrity = ups.ui_integrity;
        var url = '/pve2/js/pve-toolkit-ups.js?ver=' + encodeURIComponent(ups.version) +
            '&integrity=' + encodeURIComponent(integrity);
        S.loadScriptOnce('pve-toolkit-ups-ui', url, function () {
            var ui = window.PVEToolkitUPS;
            if (!ui || ui.integrity !== integrity || typeof ui.create !== 'function') { fail(); return; }
            ok(ui);
        }, fail, integrity);
    };

    // The node tab, or with "clusterScope" the page of the Datacenter; then
    // "nodename" is the node that serves the web interface. The package is
    // checked again each time the page is opened, because the menu entry may
    // be older than the last package change.
    Ext.define('PVEToolkit.UPSCard', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitUPSCard', border: false, layout: 'fit',
        initComponent: function () {
            var me = this;
            me.items = [{xtype: 'component', padding: 20, html: S.statusHtml('loading', 'Loading')}];
            me.listeners = {afterrender: function () { me.loadView(); }};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        showError: function (message) {
            var me = this; if (!S.alive(me)) { return; }
            me.removeAll(true);
            me.add({xtype: 'component', padding: 20, html: S.statusHtml('error', message)});
        },
        loadView: function () {
            var me = this;
            S.loadInventory(me.nodename, function (map) {
                if (!S.alive(me)) { return; }
                if (!S.upsReady(map.ups)) { me.showError('The UPS package is not ready on this node.'); return; }
                S.loadUPS(map.ups, function (ui) {
                    if (!S.alive(me)) { return; }
                    me.removeAll(true);
                    S.addModuleView(me, function () {
                        return me.clusterScope ? ui.createCluster(S, pvetkGettext) : ui.create(me.nodename, S, pvetkGettext);
                    },
                        pvetkGettext('Power Management'));
                }, function () {
                    me.showError('Cannot load the matching UPS interface. Check the web node and selected node packages, then reload this page.');
                });
            }, function () { me.showError('Suite API unavailable'); });
        }
    });

    // Add the UPS entry to a menu that is already shown. insertNodes
    // is the PVE function for entries that are known only later. Without
    // the package, or without an answer, the menu stays as it is.
    S.upsMenuItem = function (node, clusterScope) {
        return {xtype: 'pveToolkitUPSCard', title: pvetkGettext('Power Management'), iconCls: 'fa fa-plug',
            itemId: 'pve-toolkit-ups', groups: ['pve-toolkit-root'], nodename: node, clusterScope: clusterScope};
    };
    // "known" means that the menu has the entry already. The question is
    // still asked, so that the entry is gone next time if the package is.
    S.addUPSMenu = function (panel, node, known, clusterScope) {
        S.loadInventory(node, function (map) {
            if (!known && S.alive(panel) && S.upsReady(map.ups) && typeof panel.insertNodes === 'function') {
                panel.insertNodes([S.upsMenuItem(node, clusterScope)]);
            }
        });
    };

    // The overview reads its data again after this time. Data that could not
    // be renewed for longer than the second time is marked as stale.
    S.overviewRefreshMs = 30000;
    S.overviewStaleMs = 75000;

    Ext.define('PVEToolkit.Overview', {
        extend: 'Ext.panel.Panel', alias: 'widget.pveToolkitOverview', border: false, layout: 'border',
        initComponent: function () {
            var me = this;
            me.generation = 0; me.pending = false; me.sampleAt = null; me.finishedAt = null;
            function text(value, meta) { var escaped = S.escape(value === null || value === undefined ? pvetkGettext('Unknown') : String(value)); meta.tdAttr = 'data-qtip="' + S.escape(escaped) + '"'; meta.tdStyle = 'overflow-wrap:anywhere'; return escaped; }
            // Long texts go to the next line, a single long word too: a cut
            // name could be another node or adapter.
            function column(label, field, flex) { return {text: pvetkGettext(label), dataIndex: field, flex: flex || 1, minWidth: field === 'node' ? 110 : 95, cellWrap: true, sortable: true, renderer: text}; }
            function stateColumn(label, field) { return {text: pvetkGettext(label), dataIndex: field, flex: 1, minWidth: 180, cellWrap: true, sortable: true, renderer: function (value, meta, record) {
                text(value, meta); return S.stateHtml(record.get('kind') || 'info', value === null || value === undefined ? pvetkGettext('Unknown') : String(value)); }}; }
            // In the list of problems only the two columns with texts grow. A
            // PVE window of 1280 px leaves 670 px for all columns; there each
            // of them has room for its longest usual word.
            function fixed(width, config) { return Object.assign(config, {flex: null, width: width, minWidth: 95}); }
            function growing(width, config) { return Object.assign(config, {flex: width, minWidth: width}); }
            // Rows have a fixed "id", so a refresh keeps the selected row.
            function grid(id, title, fields, columns) {
                return {xtype: 'grid', itemId: id, title: pvetkGettext(title), border: false,
                    store: Ext.create('Ext.data.Store', {fields: fields, sorters: [{property: 'node', direction: 'ASC'}]}),
                    columns: columns, viewConfig: {emptyText: pvetkGettext('No observations available'), deferEmptyText: false, preserveScrollOnRefresh: true},
                    listeners: {itemdblclick: function (view, record) { me.showDetails(record); }, selectionchange: function () { me.updateDetails(); },
                        itemkeydown: function (view, record, item, index, event) { if (event.getKey() === event.ENTER) { me.showDetails(record); } }}};
            }
            var problems = grid('overviewAlerts', 'Requires attention', ['id', 'rank', 'node', 'kind', 'severity', 'object', 'message', 'advice', 'open', 'raw'], [
                fixed(145, stateColumn('Severity', 'severity')), fixed(100, column('Node', 'node')), fixed(115, column('Object', 'object')),
                growing(136, column('Problem', 'message')), growing(124, column('What to do', 'advice')),
                // Focus on this cell would scroll the list under the mouse, and the
                // click would be lost. The button "Go to" works with the keyboard.
                {xtype: 'actioncolumn', width: 40, align: 'center', menuDisabled: true, cellFocusable: false, items: [{iconCls: 'fa fa-chevron-right', tooltip: pvetkGettext('Open the page for this problem'),
                    handler: function (view, row, col, item, event, record) { me.openRecord(record); }}]}]);
            problems.store.sort([{property: 'rank', direction: 'ASC'}, {property: 'node', direction: 'ASC'}]);
            me.summary = Ext.create('Ext.Component', {region: 'north', padding: 10, ariaRole: 'status', html: '<div role="status" aria-live="polite">' + S.escape(pvetkGettext('Loading')) + '</div>'});
            me.tabs = Ext.create('Ext.tab.Panel', {region: 'center', border: false, listeners: {tabchange: function () { me.updateDetails(); }}, items: [
                problems,
                grid('overviewNodes', 'Nodes', ['id', 'node', 'kind', 'state', 'reason', 'core', 'cpu', 'ram', 'raw'], [column('Node', 'node'), stateColumn('Status', 'state'), column('Core', 'core'), column('CPU', 'cpu'), column('Memory', 'ram'), column('Reason', 'reason', 2)]),
                grid('overviewModules', 'Capabilities', ['id', 'node', 'kind', 'module', 'state', 'version', 'reason', 'raw'], [column('Node', 'node'), column('Module', 'module', 1.5), stateColumn('Status', 'state'), column('Version', 'version'), column('Reason', 'reason', 2)]),
                grid('overviewStorage', 'Storage visibility', ['id', 'node', 'kind', 'storage', 'state', 'size', 'reason', 'raw'], [column('Node', 'node'), column('Storage', 'storage'), stateColumn('Status', 'state'), column('Size', 'size'), column('Reason', 'reason', 2)])
            ]});
            me.refreshButton = Ext.create('Ext.button.Button', {text: pvetkGettext('Refresh'), iconCls: 'fa fa-refresh', handler: function () { me.reload(); }});
            me.detailsButton = Ext.create('Ext.button.Button', {text: pvetkGettext('View details'), iconCls: 'fa fa-info-circle', disabled: true,
                handler: function () { me.showDetails(me.selectedRecord()); }});
            me.openButton = Ext.create('Ext.button.Button', {text: pvetkGettext('Go to'), iconCls: 'fa fa-chevron-right', disabled: true,
                tooltip: pvetkGettext('Open the page for this problem'), handler: function () { me.openRecord(me.selectedRecord()); }});
            me.tbar = {enableOverflow: true, items: [me.refreshButton, me.detailsButton, me.openButton, '->',
                {xtype: 'tbtext', text: S.escape(pvetkGettext('Updates automatically'))}]};
            me.items = [me.summary, me.tabs];
            me.listeners = {afterrender: function () { me.reload(); me.freshnessTask = Ext.TaskManager.start({run: function () { me.tick(); }, interval: 1000}); },
                beforedestroy: function () { me.generation += 1; if (me.freshnessTask) { Ext.TaskManager.stop(me.freshnessTask); } }};
            Ext.panel.Panel.prototype.initComponent.call(me);
        },
        scopeText: function () { return !this.clusterScope && this.nodename ? pvetkGettext('Node') + ': ' + this.nodename : pvetkGettext('Datacenter'); },
        selectedRecord: function () { return this.tabs.getActiveTab().getSelectionModel().getSelection()[0]; },
        updateDetails: function () {
            var me = this; if (!me.openButton || !me.tabs.getActiveTab()) { return; }
            var record = me.selectedRecord();
            me.detailsButton.setDisabled(!record);
            me.openButton.setDisabled(!record || !record.get('open'));
        },
        openRecord: function (record) {
            var me = this, target = record && record.get('open');
            if (!target) { return; }
            if (target.overview) { me.tabs.setActiveTab(me.down('#' + target.overview)); } else { S.openPage(target); }
        },
        showDetails: function (record) {
            var me = this; if (!record) { return; }
            var raw = record.get('raw') || {}, reason = record.get('reason') || record.get('message') || '';
            S.showOperationalReport({title: pvetkGettext('Details'), scope: me.scopeText() + ' / ' + (record.get('node') || pvetkGettext('Unknown')),
                summary: me.sampleAt !== null && performance.now() - me.sampleAt < S.overviewStaleMs ? record.get('state') || record.get('severity') : pvetkGettext('Stale'),
                rows: [{node: record.get('node') || '', object: record.get('module') || record.get('storage') || record.get('object') || record.get('node'), status: record.get('state') || record.get('severity'), message: reason}], details: raw});
        },
        // Runs every second. A page that nobody sees asks nothing; it reads
        // the data again as soon as it is shown.
        tick: function () {
            var me = this; if (!S.alive(me)) { return; }
            me.updateFreshness();
            if (!me.pending && me.finishedAt !== null && performance.now() - me.finishedAt >= S.overviewRefreshMs && !document.hidden && me.isVisible(true)) { me.reload(true); }
        },
        // Write the summary only when it changed, so that a screen reader does
        // not read the same text again after every refresh.
        updateFreshness: function () {
            var me = this; if (me.sampleAt === null) { return; }
            var stale = performance.now() - me.sampleAt >= S.overviewStaleMs;
            var html = '<div role="status" aria-live="polite" class="pvetk-overview-summary pvetk-overview-summary-' + S.escape(stale ? 'muted' : me.summaryKind || 'info') + '">' + me.summaryHtml + '<div class="pvt-workspace-freshness">' + S.escape(pvetkGettext(stale ? 'Stale snapshot. Refresh to verify current state.' : me.freshText)) + '</div></div>';
            if (html !== me.shownHtml) { me.shownHtml = html; me.summary.update(html); }
        },
        // An empty list of problems must not look healthy without the data.
        setProblemText: function (message) {
            this.down('#overviewAlerts').getView().emptyText = '<div class="x-grid-empty">' + S.escape(pvetkGettext(message)) + '</div>';
        },
        renderPage: function (snapshot) {
            var me = this; if (me.nodename && !me.clusterScope) { snapshot = S.scopeSnapshot(snapshot, me.nodename); }
            var rows = [], modules = [], visibility = [], counts = S.severityCounts(snapshot.alerts);
            function metric(value) { return value === null ? pvetkGettext('Unknown') : S.formatPct(value); }
            Ext.Array.each(snapshot.nodes, function (node) {
                var inv = snapshot.inventory[node.node], online = node.status === 'online', cpu = S.rrdNumber(node.cpu), used = S.rrdNumber(node.mem), size = S.rrdNumber(node.maxmem), state = !online ? node.status === 'offline' ? 'Unavailable' : 'Unknown' : !inv || !inv.api ? 'Unavailable' : !inv.core ? 'Unknown' : 'Healthy';
                Ext.Array.each(S.order, function (id) {
                    var obs = online ? S.moduleObservation(inv, id) : {state: 'Unavailable', reason: pvetkGettext(node.status === 'offline' ? 'Node is offline' : 'Node status is unknown')}, mod = inv && inv.modules[id];
                    if (state === 'Healthy' && obs.state !== 'Healthy' && obs.state !== 'Absent') { state = obs.state; }
                    modules.push({id: node.node + '|' + id, node: node.node, kind: S.overviewKind(obs.state), module: S.modules[id].title, state: pvetkGettext(obs.state), version: mod && (mod.version || mod.observed_version) || pvetkGettext('Unknown'), reason: obs.reason, raw: mod || inv || node});
                });
                rows.push({id: node.node, node: node.node, kind: S.overviewKind(state), state: pvetkGettext(state), reason: node.status === 'offline' ? pvetkGettext('Node is offline') : inv && inv.error || (inv && inv.api && !inv.core ? pvetkGettext('Core package configuration has not been verified') : state === 'Healthy' ? pvetkGettext('Configured package and runtime are ready') : pvetkGettext('Inspect module and node observations')),
                    core: inv && inv.core || pvetkGettext('Unknown'), cpu: metric(online && cpu !== null && S.rrdNumber(node.maxcpu) > 0 ? cpu * 100 : null),
                    ram: metric(online && used !== null && size > 0 ? S.pct(used, size) : null), raw: {resource: node, inventory: inv}});
            });
            Ext.Array.each(snapshot.storageObservations, function (row) {
                var inv = snapshot.inventory[row.node], available = row.status === 'available' && inv && inv.api;
                visibility.push({id: row.id, node: row.node, kind: available ? 'success' : row.status === 'unavailable' ? 'critical' : 'muted', storage: row.storage || row.id, state: pvetkGettext(available ? 'Available' : row.status === 'unavailable' ? 'Unavailable' : 'Unknown'),
                    size: S.rrdNumber(row.maxdisk) > 0 ? S.formatBytes(row.maxdisk) : S.isConnectionStorage(row) ? '—' : pvetkGettext('Unknown'), reason: pvetkGettext(available ? 'Reported availability; not an I/O test' : 'Storage or node observation is unavailable'), raw: row});
            });
            me.down('#overviewNodes').store.loadData(rows); me.down('#overviewModules').store.loadData(modules);
            me.down('#overviewStorage').store.loadData(visibility);
            me.setProblemText(snapshot.complete ? 'No problems found' : 'No problems found, but some data is missing');
            // Only numbers and versions add something to the problem text.
            function problemText(row) { return pvetkGettext(row.message) + (/\d/.test(row.value) ? ': ' + row.value : ''); }
            me.down('#overviewAlerts').store.loadData(Ext.Array.map(snapshot.alerts, function (row) {
                return {id: [row.source, row.node, row.resource, row.message].join('|'), rank: S.severityRank[row.severity], kind: S.overviewKind(row.severity), severity: pvetkGettext(row.severity),
                    node: row.node || pvetkGettext('All nodes'), object: row.resource === row.node ? pvetkGettext(row.source) : row.resource,
                    message: problemText(row), advice: pvetkGettext(row.advice), open: row.open, raw: row};
            }));
            me.summaryKind = S.overviewKind(snapshot.state);
            me.freshText = snapshot.complete ? 'Fresh snapshot of readiness, resources and module states.' : 'Fresh snapshot, but some data is missing.';
            me.summaryHtml = S.workspaceSummary(me.scopeText(), snapshot, counts.total,
                me.clusterScope ? me.nodename : null);
            me.sampleAt = performance.now(); me.updateFreshness(); me.updateDetails();
        },
        // Remove all values: they must not look current while the page loads or
        // when the cluster gives no answer.
        clearPage: function (message) {
            var me = this; me.sampleAt = null; me.shownHtml = null;
            me.setProblemText('No observations available');
            Ext.Array.each(me.tabs.items.items, function (grid) { grid.store.removeAll(); });
            me.summary.update(S.escape(me.scopeText() + ' · ' + message)); me.updateDetails();
        },
        // "keep" is the automatic refresh: the page stays as it is until the
        // new data has arrived.
        reload: function (keep) {
            var me = this; if (me.pending) { return; }
            var generation = ++me.generation; me.pending = true; me.refreshButton.setDisabled(true);
            if (!keep) { me.clearPage(pvetkGettext('Loading')); me.tabs.setLoading(true); S.invalidateModuleInventory(); }
            function finish() { if (!S.alive(me) || generation !== me.generation) { return false; } me.pending = false; me.finishedAt = performance.now(); me.refreshButton.setDisabled(false); me.tabs.setLoading(false); return true; }
            S.loadSnapshot(function (snapshot) { if (finish()) { me.renderPage(snapshot); } }, function (error) {
                if (finish()) { me.clearPage(pvetkGettext('Unavailable') + ': ' + S.apiErrorMessage(error, pvetkGettext('Cluster resources unavailable'))); }
            }, function (inventories, done) {
                S.loadProblems(inventories, me.clusterScope ? null : me.nodename, done);
            });
        }
    });

    S.installMenu = function () {
        if(!window.PVE || !PVE.panel || !PVE.panel.Config){return;}
        var proto=PVE.panel.Config.prototype;if(proto.pveToolkitMenuPatched){return;}var original=proto.initComponent;
        proto.initComponent=function(){
            var me=this,caps=Ext.state.Manager.get('GuiCap')||{},nodeCaps=caps.nodes||{},upsNode=null,upsKnown=false,upsCluster=false;
            if (caps.dc && caps.dc['Sys.Audit'] && me.hstateid === 'dctab' && Ext.isArray(me.items)) {
                var hasDcSuite = Ext.Array.some(me.items, function (item) { return item.itemId === 'pve-toolkit-root'; });
                if (!hasDcSuite) {
                    me.items.push({xtype: 'pveToolkitOverview', title: pvetkGettext('PVE Toolkit'), iconCls: 'fa fa-wrench', itemId: 'pve-toolkit-root', expandedOnInit: true, clusterScope: true});
                    me.items.push({xtype: 'pveToolkitLazyAssetCard', title: pvetkGettext('Performance'), iconCls: 'fa fa-line-chart', itemId: 'pve-toolkit-performance', groups: ['pve-toolkit-root'], assetTitle: 'Performance', asset: '/pve2/js/pve-toolkit-pve-performance.js', scriptId: 'pve-toolkit-performance-ui', targetClass: 'PVEToolkit.Performance', targetXtype: 'pveToolkitPerformance'});
                    // PVE looks up a request on the node that serves this page, so that node needs the package.
                    upsNode = Proxmox.NodeName; upsCluster = true;
                }
            }
            if(nodeCaps['Sys.Audit']&&me.hstateid==='nodetab'&&me.pveSelNode&&me.pveSelNode.data&&me.pveSelNode.data.node&&Ext.isArray(me.items)){
                var node=me.pveSelNode.data.node,exists=false;Ext.Array.each(me.items,function(i){if(i.itemId==='pve-toolkit-root'){exists=true;}});
                if(!exists){
                    me.items.push({xtype:'pveToolkitOverview',title: pvetkGettext('PVE Toolkit'),iconCls:'fa fa-wrench',itemId:'pve-toolkit-root',expandedOnInit:true,nodename:node});
                    me.items.push({xtype:'pveToolkitLazyAssetCard',title: pvetkGettext('Performance'),iconCls:'fa fa-line-chart',itemId:'pve-toolkit-performance',groups:['pve-toolkit-root'],nodename:node,assetTitle:'Performance',asset:'/pve2/js/pve-toolkit-pve-performance.js',scriptId:'pve-toolkit-performance-ui',targetClass:'PVEToolkit.Performance',targetXtype:'pveToolkitPerformance'});
                    Ext.Array.each(S.order,function(id){var meta=S.modules[id];me.items.push({xtype:'pveToolkitModuleCard',title:meta.title,iconCls:meta.iconCls||'fa fa-puzzle-piece',itemId:'pve-toolkit-'+id,groups:['pve-toolkit-root'],nodename:node,moduleId:id});});
                    me.items.push({xtype:'pveToolkitLazyAssetCard',title: pvetkGettext('Diagnostics'),iconCls:'fa fa-life-ring',itemId:'pve-toolkit-support',groups:['pve-toolkit-root'],nodename:node,assetTitle:'Diagnostics',asset:'/pve2/js/pve-toolkit-pve-diagnostics.js',scriptId:'pve-toolkit-diagnostics-ui',targetClass:'PVEToolkit.Support',targetXtype:'pveToolkitSupport'});
                    upsNode = node;
                }
            }
            if (upsNode) {
                // A node seen before keeps its entry in the first menu, so PVE can reopen the tab.
                upsKnown = S.upsReady((S.moduleInventory[upsNode] || {}).ups);
                if (upsKnown) { me.items.push(S.upsMenuItem(upsNode, upsCluster)); }
            }
            var result = original.apply(me,arguments);
            if (upsNode) { S.addUPSMenu(me, upsNode, upsKnown, upsCluster); }
            return result;
        };
        proto.pveToolkitMenuPatched=true;
    };
}());

