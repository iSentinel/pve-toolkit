/* SR-IOV reads in the common status format of the Core package. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var S = window.SRIOV;

    // Why a read gave no data: {reason, kind, text}, see PVEToolkit.failure().
    S.failure = function (error) { return window.PVEToolkit.failure(error, S.errorText(error)); };

    S.failureHtml = function (error) {
        var failure = S.failure(error);
        return window.PVEToolkit.statusHtml(failure.kind, failure.text);
    };

    // The line above a view. It tells why the data is missing or that it is
    // old. A table without data shows its "no records" text only after a
    // successful read. Call loading(), then loaded() or failed(error). loaded() takes a
    // text when a part of the data is missing.
    S.readNote = function (panel) {
        var suite = window.PVEToolkit;
        var view = panel.getView ? panel.getView() : null, emptyText = view && view.emptyText;
        var note = panel.addDocked({xtype: 'component', dock: 'top', hidden: true, padding: '4 12'})[0];
        function show(html) { note.update('<div role="status" aria-live="polite">' + html + '</div>'); note.show(); }
        var shown = suite.staleTimer(panel, function () { show(suite.statusHtml('warning', suite.staleText())); });
        return {
            loading: function () { shown(false); note.hide(); },
            loaded: function (missing) {
                if (view) { view.emptyText = emptyText; view.refresh(); }
                if (missing) { show(suite.statusHtml('warning', missing)); }
                shown(true);
            },
            failed: function (error) {
                if (view) { view.emptyText = ''; view.refresh(); }
                show(S.failureHtml(error));
            }
        };
    };
})();
