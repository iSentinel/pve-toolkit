/* The real status functions of the Core UI, for the tests of other pages. */
'use strict';
const vm = require('node:vm');
const i18n = require('./i18n_runtime');
const core = require('./core_ui_source');

// Return the functions together with the timers that a page has started.
// Call timers.get(id)() to let the data of a page become old.
module.exports = (requestOnce) => {
    const timers = new Map();
    let last = 0;
    const window = {setTimeout: run => {timers.set(++last, run); return last;}, clearTimeout: id => timers.delete(id)};
    const context = {window, performance, gettext: String,
        Ext: {define() {}, isArray: Array.isArray, String: {htmlEncode: String}, Array: {each: (rows, run) => rows.forEach(run)}}};
    vm.runInNewContext(i18n + core, context);
    if (requestOnce) { window.PVEToolkit.requestOnce = requestOnce; }
    const {apiStatus, failure, isFresh, overallState, staleTimer, staleText, staleMs, statusHtml, alive} = window.PVEToolkit;
    return {sanPaths: window.PVEToolkit.sanPaths, guestStorage: window.PVEToolkit.guestStorage, mapLimit: window.PVEToolkit.mapLimit, nodeRequest: window.PVEToolkit.nodeRequest,
        setTimeout: window.setTimeout, clearTimeout: window.clearTimeout,
        formatBytes: window.PVEToolkit.formatBytes, pct: window.PVEToolkit.pct,
        isConnectionStorage: window.PVEToolkit.isConnectionStorage,
        timers, apiStatus, failure, isFresh, overallState, staleTimer, staleText, staleMs, statusHtml, alive};
};
