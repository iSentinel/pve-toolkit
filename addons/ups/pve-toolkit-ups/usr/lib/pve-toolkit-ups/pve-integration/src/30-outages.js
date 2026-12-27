    // The times without the messages of upsmon. Older nodes do not send them.
    function gapsValid(gaps) {
        return gaps === undefined || Array.isArray(gaps) && gaps.length <= MAX_OUTAGES &&
            gaps.every(row => row && typeof row.lost === 'boolean' &&
                Date.parse(row.first) <= Date.parse(row.last));
    }

    // A line about the newest of these times, or no line.
    function gapLines(gaps, t) {
        if (!gaps?.length) {return [];}
        const times = gaps.slice(0, SHOWN_GAPS).map(row => localTime(row.first) + ' – ' + localTime(row.last) +
            (row.lost ? '' : ' (' + t('is tried again') + ')'));
        if (gaps.length > SHOWN_GAPS) {times.push(t('earlier ones') + ': ' + (gaps.length - SHOWN_GAPS));}
        return [t('The messages of upsmon could not be read for these times, so a short power cut may be missing') +
            ': ' + times.join('; ')];
    }

    // Check the log of power cuts. Anything unexpected counts as unreadable
    // and gives null, because the readings are useful without it.
    root.upsOutageLog = function (log, node, device) {
        const time = value => typeof value === 'string' && Number.isFinite(Date.parse(value));
        const amount = value => Number.isFinite(value) && value >= 0;
        const limits = (least, most) => amount(least) && (most === null || (amount(most) && most >= least));
        const periods = Object.keys(PERIODS).map(Number);
        const ok = log && log.schema === 'ups-outages-v1' && log.node === node &&
            log.device === device && (log.since === null || time(log.since)) &&
            Array.isArray(log.outages) && log.outages.length <= MAX_OUTAGES &&
            log.outages.every(row => row && time(row.started) &&
                (row.ended === null || (time(row.ended) && Date.parse(row.ended) >= Date.parse(row.started))) &&
                limits(row.min_seconds, row.max_seconds) && typeof row.earlier_enrollment === 'boolean' &&
                (row.lowest_charge_percent === null || (amount(row.lowest_charge_percent) && row.lowest_charge_percent <= 100))) &&
            Array.isArray(log.totals) && log.totals.length === periods.length &&
            periods.every(days => log.totals.some(row => row && row.days === days)) &&
            log.totals.every(row => Number.isSafeInteger(row.count) &&
                amount(row.count) && limits(row.min_seconds, row.max_seconds) &&
                limits(row.longest_min_seconds, row.longest_max_seconds)) &&
            gapsValid(log.gaps) && log.totals.find(row => row.days === 30).count <= log.totals.find(row => row.days === 365).count;
        return ok ? log : null;
    };

    // Readings show the time on battery only within limits. The lower one is
    // the time between readings on battery. It is measured and not certain:
    // mains power may have returned in between. The upper one is the time
    // between the readings on mains power around them, if both are known,
    // rounded up to the next second or minute.
    function outageTime(least, most, t) {
        if (most === null) {return t('measured') + ' ' + duration(least, t);}
        const unit = most < 60 ? 1 : 60;
        const limits = [least, Math.ceil(most / unit) * unit].map(value => duration(value, t));
        return [...new Set(limits)].join(' – ');
    }

    // The lines above the table of power cuts.
    function outageSummary(log, t, encode) {
        if (!log) {return encode(t('The log of power cuts cannot be read on this node.'));}
        if (!log.since) {return encode(t('The log starts with the next reading.'));}
        const lines = log.totals.map(row => t(PERIODS[row.days]) + ': ' +
            (row.count ? row.count + ' · ' + t('Time on battery') + ': ' +
                outageTime(row.min_seconds, row.max_seconds, t) + ' · ' + t('Longest') + ': ' +
                outageTime(row.longest_min_seconds, row.longest_max_seconds, t) : t('no power cuts recorded')));
        lines.push(t('Recorded since') + ': ' + localTime(log.since));
        lines.push(log.short_cuts_seen ?
            t('A power cut between two readings is recorded from the messages of upsmon, if it lasts longer than a few seconds.') :
            t('A power cut between two readings, up to a minute long, is not recorded, because the messages of upsmon about this UPS cannot be used on this node.'));
        lines.push(...gapLines(log.gaps, t));
        lines.push(t('The time on battery is estimated from readings. A short return of mains power between them is not noticed. "Measured" means that the upper limit is not known.'));
        return lines.map(encode).join('<br>');
    }

    // The tab with the power cuts of the last year.
    function outageTab(log, t, encode) {
        const rows = (log ? log.outages : []).map(row => ({
            started: localTime(row.started) +
                (row.earlier_enrollment ? ' (' + t('earlier enrollment') + ')' : ''),
            ended: row.ended !== null ? localTime(row.ended) :
                row.earlier_enrollment ? t('Not seen') : t('Not yet at the last reading'),
            duration: outageTime(row.min_seconds, row.max_seconds, t),
            lowest: row.lowest_charge_percent,
        }));
        return {...grid(t('Power cuts'), {
            started: t('On battery since'), ended: t('Back on mains power'),
            duration: t('Time on battery'), lowest: t('Lowest charge, %'),
        }, rows, encode, t), dockedItems: [{xtype: 'component', itemId: 'upsOutages', dock: 'top',
            padding: 12, html: outageSummary(log, t, encode)}]};
    }

