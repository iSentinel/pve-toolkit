/* Name the parts of the host clock state that the node could not read. */
(function () {
    'use strict';
    function tr(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var P = window.PVEToolkitTimeSync;
    var SIGNALS = {chrony_active: 'Chrony active', ntp_synchronized: 'Host synchronized', source_health: 'Reported usable sources'};

    // An unknown value is not "No". The reason helps to repair the reading.
    P.missingHtml = function (data) {
        var errors = data.observation_errors || {};
        var rows = Object.keys(SIGNALS).filter(function (key) { return typeof errors[key] === 'string'; });
        if (!rows.length) { return ''; }
        return '<div role="status" class="pvetk-timesync-status-box pvetk-timesync-status-warning"><b>'
            + P.escape(tr('A part of the time state could not be read')) + '</b><ul>'
            + rows.map(function (key) {
                return '<li>' + P.escape(tr(SIGNALS[key]) + ': ' + errors[key]) + '</li>';
            }).join('') + '</ul></div>';
    };
}());
