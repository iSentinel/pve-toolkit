    function validate(report) {
        const info = report && report.diagnostics;
        if (!report || report.schema !== 'ups-history-v1' || !info ||
            info.maintenance_allowed !== false || info.shutdown_allowed !== false ||
            !Array.isArray(info.findings) || !Array.isArray(report.samples) ||
            !report.samples.length || report.samples.length > KEEP_SAMPLES ||
            !ownerContract(report)) {
            throw new Error('Unsupported UPS history');
        }
        const source = report.samples[0].source;
        let last = '';
        for (const row of report.samples) {
            if (row.source !== source || !Array.isArray(row.events) ||
                !Number.isFinite(Date.parse(row.time)) || row.time <= last ||
                (row.snapshot !== null && !Array.isArray(row.snapshot.flags))) {
                throw new Error('Invalid UPS sample');
            }
            last = row.time;
        }
    }

    // Older nodes send no "current_reading_withheld"; their readings are
    // never withheld. A withheld reading stays in the history but is not
    // shown as current, because a different or unconfirmed UPS may have
    // given it.
    function withheld(report) {
        return report.current_reading_withheld === true;
    }

    // Owner states under which the newest reading must be withheld.
    const WITHHELD_STATES = ['changed', 'unconfirmed', 'check_running'];

    // A report from a newer node sends all three owner fields, and they
    // must agree: owner_ready only for "confirmed", withheld exactly for
    // the WITHHELD_STATES, and a withheld reading is never recent. An
    // unverified or unknown owner is not withheld. An older node sends
    // none of the three; any other mix is refused.
    function ownerContract(report) {
        const fields = [report.owner_state, report.owner_ready,
            report.current_reading_withheld];
        const given = fields.filter(value => value !== undefined).length;
        if (given === 0) {return true;}
        if (given !== 3 || !Object.hasOwn(OWNERS, report.owner_state)) {return false;}
        const withheldState = WITHHELD_STATES.includes(report.owner_state);
        return report.owner_ready === (report.owner_state === 'confirmed') &&
            report.current_reading_withheld === withheldState &&
            (!withheldState || report.recent_sample === false);
    }

    // Plain words for the owner states a node reports.
    const OWNERS = {
        confirmed: 'Confirmed by serial number',
        unverified: 'Not verified: the UPS reports no serial number',
        unknown: 'Unknown: not enrolled, or an older history',
        changed: 'A different UPS answered',
        unconfirmed: 'Not confirmed',
        check_running: 'Check in progress',
    };

    // Name why the newest reading is not shown, from the node's findings.
    function withheldLabel(report, t) {
        const findings = report.diagnostics.findings;
        const cause = ['device_changed', 'owner_check_running'].find(
            code => findings.includes(code)) || 'owner_unconfirmed';
        return t('Current values are hidden') + ': ' + words(cause, t);
    }

