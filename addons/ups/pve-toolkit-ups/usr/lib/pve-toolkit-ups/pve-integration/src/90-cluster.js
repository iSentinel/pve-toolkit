    async function askCluster(suite, before) {
        const nodes = await new Promise((resolve, reject) => {
            suite.loadClusterNodeStates(states => resolve(Object.values(states)), reject, true);
        });
        nodes.sort((a, b) => a.node.localeCompare(b.node));
        const last = node => before.find(answer => answer.node === node)?.report;
        return new Promise(resolve => {
            suite.mapLimit(nodes, (row, done) => {askNode(suite, row, last(row.node)).then(done);}, resolve);
        });
    }

    // Build a new object from counts only. Even status text can contain
    // names and addresses. Count shared sources once, as in the table.
    function clusterCounts(answers, finished) {
        const units = unitRows(answers, String);
        const modes = ['online', 'battery', 'bypass', 'off', 'unknown'];
        const answered = answers.filter(row => row.report);
        const count = match => units.filter(match).length;
        return {
            schema: 'ups-cluster-counts-v1',
            refreshed_at: new Date(finished).toISOString(),
            nodes: {
                total: answers.length,
                answered: answered.length,
                upsmon_running: answered.filter(row => row.report.service === 'upsmon_running').length,
            },
            sources: {
                total: units.length,
                ...Object.fromEntries(modes.map(mode => [mode, count(row => row.mode === mode)])),
                unavailable: count(row => !modes.includes(row.mode)),
                warning: count(row => row.kind === 'warning'),
                critical: count(row => row.kind === 'error'),
            },
        };
    }

    // A new charge value must not repeat the status announcement or
    // disturb the selection in the nodes table. Remember successful paints.
    function clusterRenderer(suite, panel) {
        let status;
        const shown = new Map();
        function table(id, rows) {
            const text = JSON.stringify(rows);
            if (shown.get(id) === text) {return;}
            panel.down(id).getStore().loadData(rows);
            shown.set(id, text);
        }
        return rows => {
            if (!suite.alive(panel)) {return;}
            const html = suite.statusHtml(rows.status.kind, rows.status.text);
            if (html !== status) {
                panel.down('#upsClusterStatus').update(html);
                status = html;
            }
            table('#upsClusterUnits', rows.units);
            table('#upsClusterNodes', rows.nodes);
        };
    }

    // Read all nodes and show them in "panel". load() asks the nodes now,
    // tick() only when it is time, and updates readings that became too old.
    function clusterSession(suite, t, panel) {
        let answers = [];
        let running = null;
        let saving = false;
        let finished = 0;
        const show = clusterRenderer(suite, panel);
        const ready = () => answers.some(row => row.report);
        const due = () => Date.now() < finished || Date.now() - finished >= CLUSTER_REFRESH_MS;
        const canSave = () => ready() && suite.alive(panel) && !root.document?.hidden;
        async function refresh() {
            try {
                answers = await askCluster(suite, answers);
                show(root.upsClusterRows(answers, t));
            } catch {
                answers = [];
                show({units: [], nodes: [], status: {kind: 'error', text: t('The nodes of the cluster cannot be read')}});
            }
            finished = Date.now();
            // The button stays as it is while the nodes are read: a button
            // that is switched off loses the keyboard focus.
            if (suite.alive(panel)) {panel.down('#upsClusterDownload').setDisabled(!ready());}
        }
        function load() {
            running = running || refresh().finally(() => {running = null;});
            return running;
        }
        function tick() {
            if (root.document?.hidden) {return;}
            // Also while a slow node is asked: readings grow old meanwhile.
            if (answers.length) {show(root.upsClusterRows(answers, t));}
            if (due()) {load();}
        }
        async function download() {
            if (saving || !canSave()) {return;}
            saving = true;
            try {
                if (running || due()) {await load();}
            } finally {
                saving = false;
            }
            if (!canSave()) {return;}
            suite.downloadText('ups-cluster-summary.json', JSON.stringify(clusterCounts(answers, finished), null, 2));
        }
        return {load, tick, download};
    }

    // Build the page of the Datacenter.
    function createCluster(suite, t) {
        const encode = Ext.String.htmlEncode;
        const units = clusterGrid('upsClusterUnits', t('UPS devices'), {
            ups: t('UPS'), place: t('Connected to'), state: t('State'), charge: t('Charge, %'),
            runtime: t('Time left'), powers: t('Powers nodes'),
        }, 'state', suite, t, {runtime: value => duration(value, t)});
        const nodes = clusterGrid('upsClusterNodes', t('Nodes'), {
            node: t('Node'), powered: t('Powered by'), service: t('Shutdown by NUT'),
        }, 'service', suite, t);
        const panel = Ext.create('Ext.panel.Panel', {
            border: false, layout: {type: 'vbox', align: 'stretch'}, items: [
                {xtype: 'component', itemId: 'upsClusterStatus', margin: '12 12 0 12', maxHeight: 160,
                    ariaRole: 'status', ariaAttributes: {'aria-live': 'polite', 'aria-atomic': 'true'},
                    scrollable: 'y', html: suite.statusHtml('info', 'Loading')},
                {xtype: 'component', margin: 12, html: encode(t('This page only reads. The page "Power Management" of a node shows its history and checks the shutdown settings in detail.'))},
                units, nodes],
            tbar: [{text: t('Refresh'), iconCls: 'fa fa-refresh', handler: () => ui.load()},
                {itemId: 'upsClusterDownload', text: t('Export observation report'), iconCls: 'fa fa-download',
                    tooltip: t('Download JSON'), disabled: true, handler: () => ui.download()}, '->',
                {xtype: 'tbtext', text: encode(t('Updates automatically'))}],
            listeners: {
                afterrender() {
                    ui.load();
                    timer = root.setInterval(ui.tick, CLUSTER_TICK_MS);
                },
                beforedestroy() {root.clearInterval(timer);},
            },
        });
        const ui = clusterSession(suite, t, panel);
        let timer;
        return panel;
    }

    // Core checks that the executing script came from its verified load.
    root.PVEToolkitUPS = {create, createCluster, nodeProblems, forgetNode, integrity: root.document?.currentScript?.integrity};
