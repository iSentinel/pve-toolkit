    // The caller provides the Toolkit translator and Ext.String.htmlEncode.
    // historyOnly keeps the charts and tables but blanks every current
    // value, for a report whose newest reading is no longer recent.
    // Reports without "outages", such as saved ones, get no tab for them.
    root.upsHistoryView = function (report, translate, encode, historyOnly = false) {
        validate(report);
        const t = translate;
        const rows = report.samples.map(row => historyRow(row, t)).reverse();
        const overview = overviewRows(report, historyOnly, t);
        return {xtype: 'tabpanel', activeTab: 0, items: [
            {...grid(t('Overview'), {name: t('Field'), value: t('Value')}, overview, encode, t),
                dockedItems: [summary(report, historyOnly, t, encode)]},
            grid(t('History'), {
                time: t('Time'), mode: t('Power state'), details: t('Details'),
                charge: t('Charge, %'), load: t('Load, %'), runtime: t('Battery time left'),
                input: t('Input, V'), output: t('Output, V'),
            }, rows, encode, t, {runtime: value => duration(value, t)}),
            grid(t('Events'), {time: t('Time'), events: t('Event')},
                rows.filter(row => row.events), encode, t),
            ...(report.outages === undefined ? [] : [outageTab(report.outages, t, encode)]),
        ]};
    };

    // Only repaint the tabs supplied by this reading. The charts and
    // shutdown check have their own requests and keep their keyboard focus.
    function repaint(view, config) {
        config.items.forEach((item, index) => paint(view.items.items[index], item));
    }

    function paint(tab, config) {
        tab.getStore().loadData(config.store.data);
        for (const {itemId, html} of config.dockedItems || []) {
            const component = tab.down('#' + itemId);
            if (itemId.startsWith('upsTrendCharts-')) {updateCharts(component, html);}
            else {component.update(html);}
        }
    }

    // Decide how a report may be shown on this node and device:
    // null refuses it (wrong node or device, a newest sample in the
    // future, or a recent flag that the samples contradict). Otherwise
    // the result says whether the newest reading is current ("live") and
    // until when ("deadline"). A newest reading that is 180 seconds old
    // or more, or that the node no longer calls recent, is history only:
    // charts and tables stay, every current value is blank.
    // An unavailable poll can be recent. Its charts remain historical and
    // the measurement cards must never reuse values from a previous poll.
    function liveState(report, node, device) {
        if (report.node !== node || report.samples.length > MAX_SAMPLES ||
            report.samples[0].source !== 'nut:' + device) {return null;}
        const latest = report.samples.at(-1);
        // A withheld reading is shown as history only, never as recent.
        const usable = latest.snapshot !== null && !withheld(report);
        if (report.recent_sample && !usable) {return null;}
        const stamp = Date.parse(latest.time);
        const age = Date.now() - stamp;
        if (age < 0) {return null;}
        const deadline = stamp + STALE_MS;
        const live = age < STALE_MS && report.recent_sample === usable;
        return {live, deadline: live ? deadline : null};
    }

    // Clear the old node's data before reading another device. A refresh
    // with "keep" leaves the report of the same device in place until the
    // new one has arrived, so the page does not flicker.
    root.upsHistoryController = function (read, display, translate, encode) {
        let generation = 0;
        let expiry;
        let shown = false;

        function show(view) {
            if (expiry !== undefined) {root.clearTimeout(expiry);}
            expiry = undefined;
            shown = view !== null;
            display(view);
        }

        // When the newest reading gets too old, keep the same report as
        // history only. A newer request or clear() cancels this.
        function expire(requested, deadline, report) {
            if (requested !== generation) {return;}
            const remaining = deadline - Date.now();
            if (remaining <= 0) {
                show(root.upsHistoryView(report, translate, encode, true));
            } else {
                expiry = root.setTimeout(
                    () => expire(requested, deadline, report), remaining);
            }
        }

        function clear() {
            generation += 1;
            show(null);
        }

        async function refresh(node, device, keep = false) {
            if (!keep) {clear();}
            const requested = generation;
            try {
                const report = await read(node, device);
                if (requested !== generation) {return false;}
                const state = liveState(report, node, device);
                if (!state) {
                    clear();
                    return false;
                }
                const view = root.upsHistoryView(report, translate, encode, !state.live);
                // The collector checks the UPS for a moment every minute.
                // Keep the page as it is until that short check is over.
                if (shown && report.owner_state === 'check_running') {return true;}
                show(view);
                if (state.live) {expire(requested, state.deadline, report);}
                return true;
            } catch {
                if (requested === generation) {clear();}
                return false;
            }
        }
        return {clear, refresh};
    };

