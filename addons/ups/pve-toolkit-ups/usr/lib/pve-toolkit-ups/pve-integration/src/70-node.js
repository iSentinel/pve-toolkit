    // Why a node gave no data, by HTTP status.
    const REFUSALS = {
        400: 'The UPS package on this node is older and gives no summary',
        403: 'You have no permission to read this node',
        501: 'The UPS package is not installed on this node',
    };

    // Name the reason of a failed request. Core knows the timeouts.
    function refusal(suite, response) {
        const {reason, text} = suite.failure(response);
        return REFUSALS[suite.apiStatus(response)] ||
            (['timeout', 'unreachable'].includes(reason) ? text : null);
    }

    function request(suite, node, params = {}, timeout = 10000) {
        return new Promise((resolve, reject) => {
            suite.api(node, 'ups', 'GET', params, resolve, reject, timeout);
        });
    }

    // Read the history and the power cuts of one UPS at the same time. The
    // history is still shown when only the power cuts cannot be read.
    async function readDevice(suite, node, device) {
        const [report, log] = await Promise.all([
            request(suite, node, {device}),
            request(suite, node, {device, report: 'outages'}).catch(() => null),
        ]);
        return {...report, outages: root.upsOutageLog(log, node, device)};
    }

    // Readable labels for the device states the node reports.
    const STATES = {
        ok: 'readable', busy: 'in use', unreadable: 'damaged or unknown format',
        not_checked: 'not checked in time',
    };

    // Older nodes send no "states". Newer ones name every device once,
    // and the names marked "ok" must be exactly the readable devices.
    function unavailableStates(data, names, skipped) {
        if (data.states === undefined) {return null;}
        const rows = data.states;
        if (!Array.isArray(rows) || rows.length !== names.length + skipped ||
            new Set(rows.map(row => row?.device)).size !== rows.length ||
            rows.some(row => typeof row?.device !== 'string' || !NAME.test(row.device) ||
                !Object.hasOwn(STATES, row.state)) ||
            rows.filter(row => row.state === 'ok').map(row => row.device).sort().join('\n') !==
                [...names].sort().join('\n')) {
            throw new Error('Invalid device states');
        }
        return rows.filter(row => row.state !== 'ok');
    }

    // Check the device list. "unavailable" counts devices whose history
    // cannot be read now, so an empty node and unreadable histories get
    // different messages.
    root.upsDeviceInventory = function (data, node) {
        const names = data.devices;
        const skipped = data.unavailable;
        if (data.schema !== 'ups-devices-v1' || data.node !== node ||
            !Array.isArray(names) || names.length > MAX_DEVICES || new Set(names).size !== names.length ||
            names.some(name => typeof name !== 'string' || !NAME.test(name)) ||
            !Number.isInteger(skipped) || skipped < 0 || names.length + skipped > MAX_DEVICES) {
            throw new Error('Invalid device inventory');
        }
        const problems = unavailableStates(data, names, skipped);
        let message = '';
        if (!names.length) {
            message = skipped ? 'The saved UPS histories cannot be read' :
                'No UPS is enrolled on this node. The README of the pve-toolkit-ups package shows how to add one.';
        }
        return {names, message, skipped, problems};
    };

    // Name each unavailable device and why, or only the count from an
    // older node that does not report states.
    root.upsUnavailableText = function (skipped, problems, t) {
        if (!skipped) {return '';}
        const label = t('Histories that cannot be read') + ': ';
        if (!problems) {return label + skipped;}
        return label + problems.map(row => row.device + ' (' + t(STATES[row.state]) + ')')
            .join(', ');
    };

    // Clear the previous count before a request that may be denied.
    function resetDevices(picker, notice) {
        notice.setText('');
        picker.setDisabled(true);
        picker.clearValue();
        picker.getStore().removeAll();
    }

    // Keep readable devices selectable even if other histories are missing.
    // An unchanged list is left alone, so an open drop-down stays open.
    function showDevices(picker, notice, names, text) {
        const store = picker.getStore();
        notice.setText(Ext.String.htmlEncode(text));
        if (store.getRange().map(row => row.get('id')).join('\n') !== names.join('\n')) {
            store.loadData(names.map(id => ({id})));
        }
        picker.setDisabled(false);
    }

    // Read the devices and the chosen history of one node into "body".
    // load(name) starts over with a blank page. tick() is the automatic
    // refresh: it keeps the page until the new data has arrived.
    function session(node, suite, t, body, picker, notice) {
        let generation = 0;
        let preferred;
        let busy = false;
        let view = null;
        let empty = null;
        let checked = 0;
        let answers;
        // The values for the charts of one device, by period.
        let trends = {device: null, asked: 0};
        const checkTab = () => root.upsShutdownTab(answers, t, Ext.String.htmlEncode);
        const trendTab = period => root.upsTrendTab(period, () => trends[period], t, Ext.String.htmlEncode);
        const moreTabs = () => [...Object.keys(TREND_POINTS).map(trendTab), checkTab()];
        function display(config, message = 'No data to show for this UPS', kind = 'info') {
            if (!suite.alive(body)) {return;}
            if (config && view) {
                repaint(view, config);
                return;
            }
            const full = config && {...config, items: [...config.items, ...moreTabs()]};
            empty = null;
            body.removeAll(true);
            const shown = body.add(full || {xtype: 'component', padding: 16,
                html: suite.statusHtml(kind, message)});
            view = config ? shown : null;
        }
        // A node without an own UPS can still be shut down by the NUT
        // server of another one, so the check is shown below the message.
        // A refresh with the same message leaves the page as it is.
        function displayEmpty(message, kind) {
            if (message === empty) {return;}
            controller.clear();
            if (!suite.alive(body)) {return;}
            empty = message;
            body.removeAll(true);
            body.add({xtype: 'container', layout: {type: 'vbox', align: 'stretch'}, items: [
                {xtype: 'component', padding: 16, html: suite.statusHtml(kind, message)},
                {...checkTab(), flex: 1}]});
        }
        // Run the shutdown check on its own, so a slow one never delays
        // the readings. "checked" is the time of the last start.
        async function check() {
            const started = checked = Date.now();
            const found = await request(suite, node, {report: 'shutdown'}, 20000)
                .then(data => root.upsShutdownReport(data, node), () => null);
            if (started !== checked) {return;}
            answers = found;
            const tab = suite.alive(body) && body.down('#upsShutdown');
            if (tab) {paint(tab, checkTab());}
        }
        // Read the values for the charts on their own, too. They change once
        // an hour, so they are read as rarely as the shutdown check.
        function readTrends(device) {
            if (device === trends.device && Date.now() - trends.asked < CHECK_MS) {return;}
            const mine = {...(device === trends.device ? trends : {}), device, asked: Date.now()};
            trends = mine;
            for (const period of Object.keys(TREND_POINTS)) {
                request(suite, node, {device, report: period})
                    .then(data => root.upsTrendReport(data, node, device, period), () => null)
                    .then(found => {
                        if (trends !== mine) {return;}
                        trends[period] = found;
                        const tab = suite.alive(body) && body.down('#upsTrend-' + period);
                        if (tab) {paint(tab, trendTab(period));}
                    });
            }
        }
        const controller = root.upsHistoryController(
            (host, name) => readDevice(suite, host, name), display, t, Ext.String.htmlEncode);
        function blank(message, kind) {
            controller.clear();
            display(null, message, kind);
        }
        async function update(ticket, keep) {
            const data = await request(suite, node);
            const {names, message, skipped, problems} = root.upsDeviceInventory(data, node);
            if (ticket !== generation || !suite.alive(body)) {return;}
            const text = root.upsUnavailableText(skipped, problems, t);
            if (message) {
                resetDevices(picker, notice);
                notice.setText(Ext.String.htmlEncode(text));
                displayEmpty(message, skipped ? 'warning' : 'info');
                return;
            }
            showDevices(picker, notice, names, text);
            if (!preferred) {preferred = names[0];}
            if (!names.includes(preferred)) {
                blank('This UPS is not available now. Select another one.', 'warning');
                return;
            }
            picker.setValue(preferred);
            readTrends(preferred);
            await controller.refresh(node, preferred, keep);
        }
        async function load(name, keep = false) {
            const ticket = ++generation;
            if (name) {preferred = name;}
            busy = true;
            if (!keep) {trends.asked = 0;}
            if (!keep || Date.now() - checked >= CHECK_MS) {check();}
            if (!keep) {
                controller.clear();
                resetDevices(picker, notice);
                body.setLoading(true);
            }
            try {
                await update(ticket, keep);
            } catch (response) {
                if (ticket === generation && suite.alive(body)) {
                    resetDevices(picker, notice);
                    blank(refusal(suite, response) ||
                        'No answer: the node cannot be reached, access is denied or the UPS package was removed.',
                    suite.failure(response).kind);
                }
            } finally {
                if (ticket === generation) {
                    busy = false;
                    if (suite.alive(body)) {body.setLoading(false);}
                }
            }
        }
        function tick() {
            // Do not ask for a page nobody sees or while a request runs.
            if (!busy && !root.document?.hidden) {load(null, true);}
        }
        return {load, tick, close() {generation++; controller.clear();}};
    }

    // Build the node tab. Core destroys it when another tab is opened,
    // which also ends the automatic refresh.
    function create(node, suite, t) {
        const picker = Ext.create('Ext.form.field.ComboBox', {
            fieldLabel: t('UPS'), labelWidth: 35, width: 235,
            queryMode: 'local', editable: false, forceSelection: true,
            store: {fields: ['id'], data: []}, valueField: 'id', displayField: 'id',
        });
        const body = Ext.create('Ext.panel.Panel', {layout: 'fit', border: false});
        const notice = Ext.create('Ext.toolbar.TextItem', {text: ''});
        const ui = session(node, suite, t, body, picker, notice);
        let timer;
        picker.on('select', () => ui.load(picker.getValue()));
        return Ext.create('Ext.panel.Panel', {
            layout: 'fit', border: false, items: [body],
            tbar: [picker, {text: t('Refresh'), iconCls: 'fa fa-refresh',
                handler: () => ui.load(picker.getValue())}, notice, '->',
            {xtype: 'tbtext', text: Ext.String.htmlEncode(t('Updates automatically'))}],
            listeners: {
                afterrender() {
                    ui.load(null);
                    timer = root.setInterval(ui.tick, REFRESH_MS);
                },
                beforedestroy() {
                    root.clearInterval(timer);
                    ui.close();
                },
            },
        });
    }

