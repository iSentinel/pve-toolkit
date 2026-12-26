/* Serve the real PVE web interface with PVE Toolkit from local files.
 *
 * The browser asks for https://pve.invalid/. Every request is answered here,
 * inside the test, so nothing leaves the machine and no PVE node is needed.
 */
'use strict';
const {createHash} = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const ORIGIN = 'https://pve.invalid';
const ROOT = path.resolve(__dirname, '../..');
const CORE = path.join(ROOT, 'source/pve9/pve-toolkit-core/usr/share/pve-manager');
const STORAGE = path.join(ROOT, 'source/pve9/pve-toolkit-storage/usr/share/pve-manager');
const UPS = path.join(ROOT, 'addons/ups/pve-toolkit-ups/usr/share/pve-manager');
// The same lines that integration.py adds to index.html.tpl.
const TOOLKIT_LINES = '<script type="text/javascript" src="/pve2/js/pve-toolkit.js"></script>\n' +
    '<link rel="stylesheet" href="/pve2/css/pve-toolkit-storage.css" />\n';

// Which folders answer an address. The first folder that has the file wins.
// The PVE part is the same as in PVE/Service/pveproxy.pm.
function folders(packages, icons) {
    const share = path.join(packages, 'usr/share');
    const widgets = path.join(share, 'javascript/proxmox-widget-toolkit');
    const manager = path.join(share, 'pve-manager');
    const own = [CORE, STORAGE, UPS];
    return [
        ['/pve2/ext6/', [path.join(share, 'javascript/extjs')]],
        ['/pve2/fa/', [icons]],
        ['/pve2/locale/', [path.join(share, 'pve-i18n')]],
        ['/pve2/images/', [path.join(manager, 'images')]],
        ['/pve2/css/', [...own, manager].map(folder => path.join(folder, 'css'))],
        ['/pve2/js/', [...own, manager].map(folder => path.join(folder, 'js'))],
        ['/pwt/', [widgets]],
        ['/proxmoxlib.js', [path.join(widgets, 'proxmoxlib.js')]],
        ['/qrcode.min.js', [path.join(share, 'javascript/qrcodejs/qrcode.min.js')]],
    ];
}

function findFile(map, address) {
    const entry = map.find(([prefix]) => address.startsWith(prefix));
    if (!entry) { return null; }
    const [prefix, places] = entry;
    return places.map(place => path.join(place, address.slice(prefix.length)))
        .find(file => fs.statSync(file, {throwIfNoEntry: false})?.isFile()) || null;
}

// Fill in index.html.tpl. PVE uses the Perl Template Toolkit; this file needs
// only IF, ELSE, END and plain values. Inner blocks are replaced first.
function fillTemplate(text, values, conditions) {
    const block = /\[%-?\s*IF ([^%]+?)\s*-?%\]((?:(?!\[%-?\s*(?:IF|END)\b)[^])*)\[%-?\s*END\s*-?%\]/;
    for (let match = block.exec(text); match; match = block.exec(text)) {
        if (!(match[1] in conditions)) { throw new Error('unknown condition in index.html.tpl: ' + match[1]); }
        const [yes, no = ''] = match[2].split(/\[%-?\s*ELSE\s*-?%\]/);
        text = text.replace(block, () => conditions[match[1]] ? yes : no);
    }
    return text.replace(/\[%\s*([\w.]+)\s*%\]/g, (whole, name) => values[name] ?? '');
}

function indexPage(packages, {language, theme}) {
    const template = fs.readFileSync(path.join(packages, 'usr/share/pve-manager/index.html.tpl'), 'utf8');
    const anchor = /^.*\/pve2\/js\/pvemanagerlib\.js.*\n/m;
    if (!anchor.test(template)) { throw new Error('index.html.tpl does not load pvemanagerlib.js'); }
    return fillTemplate(template.replace(anchor, line => line + TOOLKIT_LINES), {
        lang: language, theme, nodename: 'pve1', arch: 'x86_64', username: 'root@pam', token: 'test',
    }, {
        "theme != 'crisp'": theme !== 'crisp', "theme != 'auto'": theme !== 'auto',
        langfile: language !== 'en', debug: false,
    });
}

// The checksum that a node reports for the UPS script; Core compares it.
function upsIntegrity() {
    const script = fs.readFileSync(path.join(UPS, 'js/pve-toolkit-ups.js'));
    return 'sha256-' + createHash('sha256').update(script).digest('base64');
}

// Put an answer into the form that the PVE API uses.
function apiReply(answer) {
    if (answer === undefined) {
        return {status: 501, json: {success: 0, status: 501, message: 'no sample answer', data: null}};
    }
    return {json: {success: 1, status: 200, data: answer}};
}

// Answer all requests of a browser context. Problems go to "report".
async function serve(context, options, answer, report) {
    const map = folders(options.packages, options.icons);
    const index = indexPage(options.packages, options);
    await context.route('**/*', async route => {
        const request = route.request(), url = new URL(request.url());
        if (url.origin !== ORIGIN) {
            report('request to another host: ' + url.origin);
            return route.abort();
        }
        if (url.pathname === '/') { return route.fulfill({contentType: 'text/html', body: index}); }
        const api = /^\/api2\/(?:extjs|json)(\/.*)$/.exec(url.pathname);
        if (api) {
            const data = answer(request.method(), decodeURIComponent(api[1]), url.searchParams);
            if (data === undefined) { report(`no sample answer for ${request.method()} ${api[1]}${url.search}`); }
            return route.fulfill(apiReply(data));
        }
        const file = findFile(map, url.pathname);
        if (!file) {
            // The logos font is not needed: no Toolkit page uses it.
            if (!url.pathname.startsWith('/pve2/font-logos/')) { report('file not found: ' + url.pathname); }
            return route.fulfill({status: 404, body: ''});
        }
        return route.fulfill({path: file});
    });
}

module.exports = {ORIGIN, fillTemplate, findFile, serve, upsIntegrity};
