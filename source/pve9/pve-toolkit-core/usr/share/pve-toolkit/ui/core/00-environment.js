/* PVE Toolkit Core: version, theme, ExtJS check and error texts. */
(function () {
    'use strict';
    var S = window.PVEToolkit = window.PVEToolkit || {};
    S.version = '0.1.0';
    S.suiteVersion = '0.1.0';
    // The licence (AGPL-3.0, section 13) asks for an offer of the source code.
    // Whoever changes the Toolkit puts the address of the changed source here.
    S.sourceUrl = 'https://github.com/iSentinel/pve-toolkit';
    // "noreferrer" keeps the address of the PVE node away from that site.
    S.openSource = function () { window.open(S.sourceUrl, '_blank', 'noopener,noreferrer'); };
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
}());
