/* PVE Toolkit Core: save an answer or a text as a file. */
(function () {
    'use strict';
    var S = window.PVEToolkit;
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
}());
