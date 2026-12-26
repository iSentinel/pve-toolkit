/* PVE Toolkit Core: icons, colours and bars for a state. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var S = window.PVEToolkit;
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

    // The status format of all pages. It has three separate parts:
    //   severity: "ok", "warning" or "critical", the worst thing that was found;
    //   coverage: "complete", "partial" or "none", how much could be read;
    //   the age of the data, see isFresh() and staleTimer().
    // Missing data is never healthy, and it never hides a critical problem.
    S.overallState = function (severity, coverage) {
        if (severity === 'critical') { return 'Degraded'; }
        if (coverage !== 'partial' && coverage !== 'complete') { return 'Unknown'; }
        if (severity === 'warning') { return 'Action required'; }
        if (coverage === 'partial') { return 'Partial'; }
        return severity === 'ok' ? 'Healthy' : 'Unknown';
    };
    // Pages that are refreshed by hand call their data old after this time.
    S.staleMs = 300000;
    // "sampledAt" is the value of performance.now() when the data was read,
    // or null without data.
    S.isFresh = function (sampledAt, maxAgeMs) {
        return sampledAt !== null && performance.now() - sampledAt < maxAgeMs;
    };
    // Returns a function. Call it with true when new data is shown: onStale()
    // runs once the data is too old. Call it with false when the data is gone.
    S.staleTimer = function (panel, onStale) {
        var timer = null;
        return function (hasData) {
            window.clearTimeout(timer);
            timer = hasData ? window.setTimeout(function () { if (S.alive(panel)) { onStale(); } }, S.staleMs) : null;
        };
    };
    S.staleText = function () { return pvetkGettext('Stale snapshot. Refresh to verify current state.'); };
    // Why a request gave no data: the colour of the message and its text. A
    // user without the permission cannot repair anything, so that is no error.
    S.failure = function (response, fallback) {
        var status = S.apiStatus(response), nested = response && response.response;
        if (status === 401 || status === 403) {
            return {reason: 'forbidden', kind: 'info', text: pvetkGettext('You have no permission to read this node')};
        }
        if (response && response.timedout || nested && nested.timedout || status === 504 || status === 596) {
            return {reason: 'timeout', kind: 'warning', text: pvetkGettext('The node did not answer in time')};
        }
        if (status === 595) {
            return {reason: 'unreachable', kind: 'warning', text: pvetkGettext('The node cannot be reached')};
        }
        return {reason: 'failed', kind: 'error', text: S.apiErrorMessage(response, fallback)};
    };
}());
