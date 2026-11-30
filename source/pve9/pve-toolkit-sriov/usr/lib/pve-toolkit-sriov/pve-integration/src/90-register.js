/* Load last: register compact grouped SR-IOV views in the PVE node menu. */
(function () {
    'use strict';
    try {
        window.SRIOV.installMenu([
            'summary',
            'hardware',
            'healthfirmware',
            'operations'
        ]);
        window.SRIOV.installVmMenu('vmsriov');
    } catch (e) {
        if (window.SRIOV) {
            window.SRIOV.warn('menu registration disabled: ' + window.SRIOV.errorText(e));
        }
    }
})();
