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
}());
