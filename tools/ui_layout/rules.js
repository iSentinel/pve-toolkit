/* Layout rules. The functions here run inside the browser page.
 *
 * window.layoutProblems(root) looks at everything visible below "root" and
 * returns the problems as {rule, place, text, detail}. The rules use the real
 * positions of the texts on the screen, not the settings of the pages, so
 * they also work for pages that are added later.
 */
'use strict';

function installRules() {
    const TOLERANCE = 2;      // pixels that rounding may add
    const MIN_TABLE = 50;     // a table needs room for about two rows
    const MIN_CONTRAST = 3;   // WCAG 2.1 minimum for large text and icons

    const shorten = text => text.trim().replace(/\s+/g, ' ').slice(0, 60);

    function visible(element) {
        return element.checkVisibility({visibilityProperty: true, opacityProperty: true}) &&
            !element.closest('.x-hidden-offsets, .x-mask, [aria-hidden=true]');
    }

    // A name for the spot that is the same in every language: the column of a
    // table, otherwise the nearest part of the page.
    function place(element) {
        const owner = Ext.Component.from(element);
        const cell = element.closest('.x-grid-cell');
        const column = owner?.isXType('gridcolumn') ? owner : cell && Ext.getCmp(cell.dataset.columnid);
        if (column) { return 'column ' + (column.dataIndex || column.xtype); }
        let named = owner;
        while (named && !named.initialConfig.itemId) { named = named.up(); }
        return [named?.initialConfig.itemId, owner?.xtype].filter(Boolean).join(' ');
    }

    function overlapOf(a, b) {
        return {left: Math.max(a.left, b.left), right: Math.min(a.right, b.right),
            top: Math.max(a.top, b.top), bottom: Math.min(a.bottom, b.bottom)};
    }
    const isEmpty = box => box.right - box.left <= 0 || box.bottom - box.top <= 0;

    // Titles of columns scroll together with the table below them, and tabs
    // that do not fit get arrows. Neither is lost, so look no further there.
    const SCROLLED_BY_SCRIPT = '.x-column-header, .x-tab';

    // The place where an element may show text. A text that ends in "…" stops
    // before the inner margin of its element.
    function innerEdge(node, style) {
        const edge = node.getBoundingClientRect();
        const margin = style.textOverflow === 'ellipsis' ? parseFloat(style.paddingRight) : 0;
        return {left: edge.left, right: edge.right - margin, top: edge.top, bottom: edge.bottom};
    }

    // Follow a box up to the page. Return what is left of it on the screen,
    // whether something without a scroll bar cuts it off, and whether the
    // user can scroll to a hidden rest.
    function clip(element, box) {
        let cut = false, scrolled = false;
        for (let node = element; node && node !== document.body; node = node.parentElement) {
            const style = getComputedStyle(node), edge = innerEdge(node, style);
            const [x, y] = [style.overflowX, style.overflowY];
            if (style.position === 'fixed') { break; }
            if ((x === 'hidden' || x === 'clip') && (box.right > edge.right + TOLERANCE || box.left < edge.left - TOLERANCE) ||
                (y === 'hidden' || y === 'clip') && (box.bottom > edge.bottom + TOLERANCE || box.top < edge.top - TOLERANCE)) {
                cut = true;
            }
            if (/auto|scroll/.test(y) && (box.bottom > edge.bottom || box.top < edge.top)) { scrolled = true; }
            if (x !== 'visible' || y !== 'visible') { box = overlapOf(box, edge); }
            // Scrolled out of view, not cut off.
            if (isEmpty(box)) { return {box, cut, scrolled}; }
            if (cut || node.matches(SCROLLED_BY_SCRIPT)) { return {box, cut, scrolled}; }
        }
        // The edge of the browser window cuts too: the page itself never scrolls.
        cut = box.right > innerWidth + TOLERANCE || box.bottom > innerHeight + TOLERANCE ||
            box.left < -TOLERANCE || box.top < -TOLERANCE;
        return {box, cut, scrolled};
    }

    // Every visible text and input field below "root" with its position.
    function pieces(root) {
        const found = [], walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        const range = document.createRange();
        while (walker.nextNode()) {
            const text = shorten(walker.currentNode.data), element = walker.currentNode.parentElement;
            // "&nbsp;" keeps empty cells open and is not a text.
            if (!text || element.closest('script, style, option') || !visible(element)) { continue; }
            range.selectNodeContents(walker.currentNode);
            const full = range.getBoundingClientRect();
            if (full.width && full.height) { found.push({text, element, full, lines: [...range.getClientRects()], all: walker.currentNode.data,
                place: place(element), ...clip(element, full)}); }
        }
        for (const element of root.querySelectorAll('input, textarea')) {
            const full = element.getBoundingClientRect();
            if (full.width && full.height && visible(element)) {
                found.push({text: 'field ' + (element.value || element.placeholder || element.name), element, full, lines: [full], all: '',
                    place: place(element), ...clip(element.parentElement, full)});
            }
        }
        return found;
    }

    function cutTexts(list) {
        // A table cell may cut its text when a tooltip shows all of it.
        return list.filter(piece => piece.cut && !piece.element.closest('td[data-qtip]'))
            .map(piece => ({rule: 'cut-off', place: piece.place, text: piece.text,
                detail: `needs ${Math.ceil(piece.full.width)}x${Math.ceil(piece.full.height)} px`}));
    }

    // Compare line by line: a text that begins in the middle of a line and goes
    // on below leaves room that another text may use.
    function linesTouch(a, b) {
        return a.lines.some(one => b.lines.some(other => {
            const both = overlapOf(overlapOf(one, a.box), overlapOf(other, b.box));
            return both.right - both.left > TOLERANCE && both.bottom - both.top > TOLERANCE + 1;
        }));
    }

    function overlaps(list) {
        const problems = [], shown = list.filter(piece => !isEmpty(piece.box));
        shown.forEach((a, i) => shown.slice(i + 1).forEach(b => {
            if (linesTouch(a, b) && !a.element.contains(b.element) && !b.element.contains(a.element)) {
                problems.push({rule: 'overlap', place: a.place, text: a.text, detail: 'covers: ' + b.text});
            }
        }));
        return problems;
    }

    function lowTables(root) {
        return [...root.querySelectorAll('.x-grid-view')]
            .filter(view => visible(view) && view.querySelector('.x-grid-item'))
            .map(view => {
                const full = view.getBoundingClientRect(), {box, scrolled} = clip(view.parentElement, full);
                return {view, height: scrolled ? full.height : box.bottom - box.top};
            })
            .filter(({height}) => height < MIN_TABLE)
            .map(({view, height}) => ({rule: 'low-table', place: place(view), text: shorten(view.innerText),
                detail: `only ${Math.round(height)} px high`}));
    }

    // Let the browser turn any CSS colour into red, green, blue and opacity.
    const canvas = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
    function rgba(color) {
        canvas.clearRect(0, 0, 1, 1);
        canvas.fillStyle = color;
        canvas.fillRect(0, 0, 1, 1);
        const [r, g, b, a] = canvas.getImageData(0, 0, 1, 1).data;
        return [r, g, b, a / 255];
    }
    const mix = (top, below) => top.slice(0, 3).map((value, i) => value * top[3] + below[i] * (1 - top[3])).concat(1);

    function background(element) {
        const layers = [];
        for (let node = element; node; node = node.parentElement) {
            const style = getComputedStyle(node);
            // The colour below a picture or gradient is not known.
            if (style.backgroundImage !== 'none') { return null; }
            layers.push(rgba(style.backgroundColor));
            if (layers.at(-1)[3] === 1) { break; }
        }
        return layers.reduceRight((below, layer) => mix(layer, below), [255, 255, 255, 1]);
    }

    // PVE paints the gaps between panels grey. A text on that colour means
    // that its part of the page has no background of its own.
    function onGap(element) {
        for (let node = element; node; node = node.parentElement) {
            const style = getComputedStyle(node);
            if (style.backgroundImage !== 'none' || rgba(style.backgroundColor)[3] > 0) {
                return node.matches('.x-border-layout-ct');
            }
        }
        return false;
    }

    function gapTexts(list) {
        return list.filter(piece => onGap(piece.element)).map(piece => ({rule: 'no-background',
            place: piece.place, text: piece.text, detail: 'on the colour of the gap between panels'}));
    }

    function luminance(color) {
        const [r, g, b] = color.map(value => value / 255)
            .map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    }

    function paleTexts(list) {
        return list.flatMap(piece => {
            // PVE draws switched-off buttons and fields pale on purpose.
            if (piece.element.matches('input, textarea') ||
                piece.element.closest('.x-item-disabled, .x-btn-disabled, .x-form-empty-field')) { return []; }
            const below = background(piece.element);
            if (!below) { return []; }
            const levels = [mix(rgba(getComputedStyle(piece.element).color), below), below].map(luminance)
                .sort((a, b) => b - a);
            const contrast = (levels[0] + 0.05) / (levels[1] + 0.05);
            return contrast < MIN_CONTRAST ?
                [{rule: 'pale-text', place: piece.place, text: piece.text, detail: 'contrast ' + contrast.toFixed(1)}] : [];
        });
    }

    // Formatting signs such as "<b>" or "&lt;" belong into the page source.
    // A placeholder such as "<count>" is meant to be read.
    function rawMarkup(list) {
        return list.filter(piece => /<\/[a-z]+>|<(?:b|i|br|p|div|span|code|small|strong|em)\s*\/?>|<[a-z]+\s[^<>]*=[^<>]*>|&(?:lt|gt|amp|quot|nbsp);/i.test(piece.all))
            .map(piece => ({rule: 'raw-markup', place: piece.place, text: piece.text, detail: ''}));
    }

    // Our own error messages mean that the sample data or the page is wrong.
    function errors(root) {
        return [...root.querySelectorAll('.pvetk-suite-status-error, .pvetk-timesync-status-error, .x-message-box-error')]
            .filter(visible).map(element => ({rule: 'error-shown', place: place(element), text: shorten(element.innerText), detail: ''}));
    }

    window.layoutProblems = root => {
        const list = pieces(root);
        return [...errors(root), ...cutTexts(list), ...overlaps(list), ...lowTables(root),
            ...gapTexts(list), ...paleTexts(list), ...rawMarkup(list)];
    };
}

module.exports = {installRules};
