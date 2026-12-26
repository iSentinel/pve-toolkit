    // Before every reading the collector checks the UPS for a moment.
    function checkRunning(row) {
        return row.state === 'busy' || row.report?.owner_state === 'check_running';
    }

    // Keep the reading from before while the collector checks the UPS. It
    // still becomes too old in time.
    function keepReadings(report, before) {
        return {...report, devices: report.devices.map(row => checkRunning(row) &&
            before?.devices.find(old => old.device === row.device) || row)};
    }

    // Ask one node for its summary. Never fails: "problem" says what is wrong.
    async function askNode(suite, {node, status}, before) {
        let problem = {offline: 'Node is offline', online: null}[status];
        if (problem === undefined) {problem = 'Node status is unknown';}
        if (problem) {return {node, report: null, problem};}
        try {
            const report = root.upsSummaryReport(await request(suite, node, {report: 'summary'}), node);
            if (report) {return {node, report: keepReadings(report, before), problem: null};}
        } catch (response) {
            problem = REFUSALS[suite.apiStatus(response)];
        }
        return {node, report: null, problem: problem || 'The node gives no usable answer'};
    }

    // The check of the collector takes less than half a second.
    const CHECK_WAIT_MS = 1500;

    // The newest answer of each node that the overview has asked for.
    const overviewAnswers = new Map();

    // Ask for the summary of a node for the overview. A new page has no
    // earlier reading, so it waits once for the check of the collector.
    async function overviewReport(suite, node, again = true) {
        try {
            const answer = root.upsSummaryReport(await request(suite, node, {report: 'summary'}), node);
            if (!answer) {throw new Error('Invalid server response');}
            const report = keepReadings(answer, overviewAnswers.get(node));
            if (again && report.devices.some(checkRunning)) {
                await new Promise(resolve => {root.setTimeout(resolve, CHECK_WAIT_MS);});
                return await overviewReport(suite, node, false);
            }
            overviewAnswers.set(node, report);
            return report;
        } catch (error) {
            // A refused or invalid answer breaks continuity, including
            // when the first subsequent collector check is still busy.
            overviewAnswers.delete(node);
            throw error;
        }
    }

    // The overview calls this for a node that it could not ask.
    function forgetNode(node) {
        overviewAnswers.delete(node);
    }

    // What the overview of the Toolkit lists about the UPSes of one node:
    // {severity, object, message, advice}. A refused request is passed on.
    async function nodeProblems(suite, node, t) {
        const report = await overviewReport(suite, node);
        const answer = {node, report, problem: null};
        const look = t('Look at the page Power Management of the node');
        const rows = unitRows([answer], t).filter(row => ['warning', 'error'].includes(row.kind)).map(row => ({
            severity: row.kind === 'error' ? 'critical' : 'warning', object: t('UPS') + ' ' + row.ups, message: row.state,
            advice: row.mode === 'battery' ? t('Check the mains power. If it does not return soon, shut down the guests') : look,
        }));
        // Without a UPS that powers the node, upsmon may be off on purpose.
        const {kind, service} = nodeRow(answer, t);
        if (report.powered_by.length && ['warning', 'muted'].includes(kind)) {
            const remedy = REMEDIES[report.service];
            rows.push({severity: 'warning', object: null, message: service, advice: remedy ? t(remedy) : look});
        }
        return rows;
    }

