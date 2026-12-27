    // The page of the Datacenter: the UPSes of all nodes and which nodes
    // they power. Every node is asked for a short summary of its own.
    const CLUSTER_REFRESH_MS = 30000;
    // The open page checks this often whether a refresh is due and whether
    // a shown reading has become too old.
    const CLUSTER_TICK_MS = 5000;
    // Smallest width of each column. Free width is shared in the same ratio:
    // ExtJS makes a table too wide if a share is less than the smallest width.
    // Both tables fit next to the menus of PVE in a window of 1280 pixels.
    const CLUSTER_WIDTHS = {
        ups: 80, place: 100, state: 155, charge: 85, runtime: 85, powers: 110,
        node: 100, powered: 180, service: 320,
    };

    function oneReading(report, node, device) {
        try {
            validate(report);
            return report.samples.length === 1 && report.node === node &&
                report.samples[0].source === 'nut:' + device;
        } catch {
            return false;
        }
    }

    // Check the summary of one node. Anything unexpected gives null.
    root.upsSummaryReport = function (data, node) {
        const text = value => typeof value === 'string' && value.length > 0 && value.length < 256;
        const name = value => text(value) && NAME.test(value);
        // Older nodes do not send how much each UPS counts for upsmon.
        const optional = (value, least) => value == null || Number.isInteger(value) && value >= least;
        const ok = data && data.schema === 'ups-summary-v1' && data.node === node && text(data.service) &&
            Array.isArray(data.devices) && data.devices.length <= MAX_DEVICES &&
            data.devices.every(row => row && name(row.device) && Object.hasOwn(STATES, row.state) &&
                (row.state === 'ok' ? oneReading(row.report, node, row.device) : row.report === null)) &&
            Array.isArray(data.powered_by) && data.powered_by.length <= MAX_DEVICES &&
            optional(data.minimum_supplies, 0) &&
            data.powered_by.every(row => row && name(row.ups) && optional(row.power, 1) &&
                (row.port === null || Number.isInteger(row.port) && row.port >= 0 && row.port < 100000) &&
                (row.node === null ? text(row.host) : text(row.node) && row.host === null));
        if (!ok) {return null;}
        // Duplicate rows must not overwrite a critical reading or duplicate
        // the power dependency of a node in the cluster tables.
        const devices = new Set(data.devices.map(row => row.device));
        const sources = new Set(data.powered_by.map(row =>
            JSON.stringify([row.ups, row.node, row.host, row.port])));
        return devices.size === data.devices.length &&
            sources.size === data.powered_by.length ? data : null;
    };

    // The state of one enrolled UPS in one line and its current values.
    function unitReading(device, node, t) {
        if (device.state !== 'ok') {
            return {kind: 'warning', state: t('The saved readings cannot be read') + ': ' + t(STATES[device.state])};
        }
        const {report} = device;
        const [latest] = report.samples;
        let reason = null;
        if (withheld(report)) {
            reason = withheldLabel(report, t);
        } else if (!liveState(report, node, device.device)?.live) {
            reason = t(collectionStopped(report) ? 'Collection has stopped' : 'No recent reading');
        }
        const {kind, text} = headline(report, reason, t);
        const values = reason === null && latest.snapshot || {};
        return {kind, state: text, mode: values.mode, calibrating: values.flags?.includes('CAL'), charge: values.charge_percent, runtime: values.runtime_seconds};
    }

    // Where a UPS is connected. The port is only shown if it is unusual.
    function placeName({node, host, port}) {
        const place = node || host;
        return port === null ? place : (place.includes(':') ? '[' + place + ']' : place) + ':' + port;
    }

    // The settings only tell what should happen when a UPS fails. It is true
    // now if upsmon runs with these settings and the UPSes supply power.
    const WITH_SETTINGS = ['upsmon_running', 'upsmon_not_at_boot'];

    function sourceId({ups, node, host, port}) {
        return JSON.stringify([ups, node, host, port]);
    }

    // Tell whether the settings of upsmon keep the node running if this UPS
    // fails, because its other UPSes are enough. null means not known.
    function runsWithout(report, source) {
        if (!report.minimum_supplies || report.powered_by.some(row => row.power == null)) {return null;}
        const total = report.powered_by.reduce((sum, row) => sum + row.power, 0);
        return total - source.power >= report.minimum_supplies;
    }

    // Tell the same for this moment: only the other UPSes with a current
    // reading on mains power count. "works" tells which ones have it.
    function confirmedWithout(report, source, works) {
        const total = report.powered_by.filter(row => row !== source && works(row))
            .reduce((sum, row) => sum + row.power, 0);
        return WITH_SETTINGS.includes(report.service) && total >= report.minimum_supplies;
    }

    // Name the nodes that a UPS powers. The list may be incomplete while
    // some nodes do not answer.
    function poweredNodes(powers, answers, works, t) {
        const names = powers.map(({report, source}) => !runsWithout(report, source) ? report.node :
            report.node + ' (' + t('runs on without it by its settings') +
                (confirmedWithout(report, source, works) ? '' : ', ' + t('not confirmed now')) + ')');
        const text = names.join(', ') || t('No node known');
        return answers.every(answer => answer.report) ? text : text + '; ' + t('not all nodes answered');
    }

    // One row for each UPS. A UPS is known by its name and by the NUT server
    // it is connected to, so all nodes that name it lead to the same row.
    // The saved readings always come from the usual port of a node.
    function unitRows(answers, t) {
        const rows = new Map();
        const reports = new Map(answers.map(answer => [answer.node, answer]));
        function unit({ups, node, host, port}) {
            const id = sourceId({ups, node, host, port});
            const owner = reports.get(node);
            const place = placeName({node, host, port});
            if (!rows.has(id)) {
                rows.set(id, {id, ups, place: node ? place : t('Other system') + ': ' + place, powers: [],
                    kind: 'info', state: owner?.problem ? t(owner.problem) : t('No readings are collected'),
                    open: owner?.report ? node : null});
            }
            return rows.get(id);
        }
        for (const {node, report} of answers.filter(answer => answer.report)) {
            for (const device of report.devices) {
                Object.assign(unit({ups: device.device, node, host: null, port: null}), unitReading(device, node, t));
            }
            for (const source of report.powered_by) {
                unit(source).powers.push({report, source});
            }
        }
        const works = source => rows.get(sourceId(source)).mode === 'online';
        return [...rows.values()].map(row => ({...row, powers: poweredNodes(row.powers, answers, works, t)}));
    }

    // What the settings allow when one of several UPSes of a node fails, and
    // what keeps this from being confirmed now.
    function supplyHint(report, works, t) {
        const sources = report.powered_by;
        const spare = sources.map(row => runsWithout(report, row));
        if (sources.length < 2 || spare.includes(null)) {return '';}
        const unclear = [...(WITH_SETTINGS.includes(report.service) ? [] : ['upsmon']),
            ...sources.filter(row => !works(row)).map(row => row.ups)];
        return ': ' + t(spare.every(Boolean) ? 'by the settings any one of them may fail' :
            'by the settings not every one of them may fail') +
            (unclear.length ? '; ' + t('not confirmed now') + ': ' + unclear.join(', ') : '');
    }

    // One row for each node: its UPSes, and whether upsmon runs there.
    // "works" tells whether a UPS has a current reading on mains power.
    function nodeRow({node, report, problem}, t, works = () => false) {
        if (!report) {return {id: node, node, kind: 'muted', service: t(problem), open: null};}
        const code = report.service;
        const sources = report.powered_by;
        return {
            id: node, node, open: node,
            kind: {upsmon_running: 'success', upsmon_unknown: 'muted'}[code] || 'warning',
            service: Object.hasOwn(ANSWERS, code) ? t(ANSWERS[code]) : code,
            powered: sources.map(row => row.ups + ' (' + placeName(row) + ')').join(', ') + supplyHint(report, works, t) ||
                t('No UPS known'),
        };
    }

    // The line above the tables. It is only green if all data is there, no
    // UPS has a problem and upsmon runs on every node. A node without a UPS
    // may be meant to be so, so that alone is not a warning.
    function clusterStatus(units, nodes, answers, t) {
        const answered = answers.every(answer => answer.report);
        const problems = units.filter(row => ['warning', 'error'].includes(row.kind));
        const texts = problems.map(row => row.ups + ' (' + row.place + '): ' + row.state);
        const failing = nodes.filter((row, i) => row.kind === 'warning' && answers[i].report.powered_by.length);
        if (failing.length) {
            texts.push(t('The shutdown by NUT needs attention on') + ': ' + failing.map(row => row.node).join(', '));
        }
        if (texts.length) {
            return {kind: problems.some(row => row.kind === 'error') ? 'error' : 'warning', text: texts.join('; ')};
        }
        if (!units.length) {
            return {kind: 'info', text: t(answered ?
                'No UPS is known in this cluster. The README of the pve-toolkit-ups package shows how to add one.' :
                'No UPS is known, but some nodes gave no answer')};
        }
        if (!answered || [...units, ...nodes].some(row => ['info', 'muted'].includes(row.kind))) {
            return {kind: 'info', text: t('No UPS reports a problem, but some data is missing')};
        }
        return nodes.every(row => row.kind === 'success') ?
            {kind: 'success', text: t('Every UPS is on mains power, and upsmon runs on every node')} :
            {kind: 'info', text: t('No UPS reports a problem, but NUT does not shut down every node')};
    }

    // "answers" holds {node, report, problem} for each node of the cluster.
    // Without a report, "problem" says why there is none.
    root.upsClusterRows = function (answers, t) {
        const units = unitRows(answers, t);
        const online = new Set(units.filter(row => row.mode === 'online').map(row => row.id));
        const nodes = answers.map(answer => nodeRow(answer, t, source => online.has(sourceId(source))));
        return {units, nodes, status: clusterStatus(units, nodes, answers, t)};
    };

    // Open the UPS page of a node. Its menu has the entry from the start
    // only if the packages of the node are known, so they are read first.
    function openNode(suite, node) {
        const open = () => suite.openPage({select: 'node/' + node, tab: 'pve-toolkit-ups'});
        if (node) {suite.loadInventory(node, open, open);}
    }

    // A table of this page. The column "marked" gets the icon of the row.
    function clusterGrid(id, title, fields, marked, suite, t, formats) {
        const encode = Ext.String.htmlEncode;
        const config = grid(title, fields, [], encode, t, formats);
        for (const column of config.columns) {
            column.flex = column.minWidth = CLUSTER_WIDTHS[column.dataIndex];
            const write = column.renderer;
            column.renderer = (value, meta, record) => {
                // Break a long name instead of cutting it off.
                meta.tdStyle = 'overflow-wrap:anywhere';
                return column.dataIndex !== marked ? write(value) : '<span class="pvetk-state pvetk-state-' +
                    record.get('kind') + '" style="white-space:normal">' + write(value) + '</span>';
            };
        }
        config.columns.push({xtype: 'actioncolumn', width: 40, align: 'center', menuDisabled: true, items: [{
            iconCls: 'fa fa-chevron-right', tooltip: t('Open the page of this node'),
            isActionDisabled: (view, row, col, item, record) => !record.get('open'),
            handler: (view, row, col, item, event, record) => openNode(suite, record.get('open')),
        }]});
        return {...config, itemId: id, flex: 1, store: {fields: ['id', 'kind', 'open', ...Object.keys(fields)], data: []},
            viewConfig: {preserveScrollOnRefresh: true, deferEmptyText: false, emptyText: encode(t('No data'))},
            listeners: {itemdblclick: (view, record) => openNode(suite, record.get('open'))}};
    }

