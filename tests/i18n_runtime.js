/* The translation runtime that every page of the toolkit loads first.
 *
 * Tests run it in their own context before the page code:
 *     vm.runInContext(require('./i18n_runtime'), context);
 * Texts stay English unless the context has Proxmox.defaultLang = 'ru'.
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');

const bundle = fs.readFileSync(path.join(__dirname,
    '../source/pve9/pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit.js'), 'utf8');
const end = '/* PVE_TOOLKIT I18N GENERATED END */\n';
// The bundle starts with the runtime; the page code follows this mark.
// In a browser every property of window is also a global name.
module.exports = bundle.slice(0, bundle.indexOf(end) + end.length) +
    'var PVEToolkitI18n = window.PVEToolkitI18n;\n';
