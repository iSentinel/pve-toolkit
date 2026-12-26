/* The source of the Core UI, joined the way tools/build_ui_assets.py does it. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');

const folder = path.join(__dirname, '../source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core');
module.exports = fs.readdirSync(folder).filter(name => name.endsWith('.js')).sort()
    .map(name => fs.readFileSync(path.join(folder, name), 'utf8')).join('');
