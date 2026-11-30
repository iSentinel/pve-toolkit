/* PVE Virtual NVMe Manager - load last. */
(function () {
    'use strict';
    var V = window.PVEToolkitVirtualNVMe;
    if (!V) {
        return;
    }
    try {
        V.installVmTab();
    } catch (error) {
        V.warn('integration disabled: ' + error.message);
    }
}());
