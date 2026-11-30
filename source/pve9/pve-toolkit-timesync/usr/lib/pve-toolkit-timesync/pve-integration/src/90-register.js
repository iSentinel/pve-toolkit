/* Register Time Sync pages after all factories are loaded. */
(function () {
    'use strict';
    try {
        window.PVEToolkitTimeSync.installMenu(['overview', 'host', 'vms', 'logs']);
    } catch (e) {
        if (window.console) {
            console.warn('PTP KVM menu registration disabled:', e);
        }
    }
})();
