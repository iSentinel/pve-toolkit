    // Show a time in the time zone of the browser, like PVE does.
    function localTime(value) {
        const time = new Date(value);
        return new Date(time.getTime() - time.getTimezoneOffset() * 60000)
            .toISOString().slice(0, 19).replace('T', ' ');
    }

    // Round down, so the UPS never seems to last longer than it reported.
    function duration(seconds, t) {
        if (seconds < 60) {return Math.floor(seconds) + ' ' + t('s');}
        const minutes = Math.floor(seconds / 60);
        if (minutes < 60) {return minutes + ' ' + t('min');}
        return Math.floor(minutes / 60) + ' ' + t('h') + ' ' + minutes % 60 + ' ' + t('min');
    }

    function percent(value) {
        return value + ' %';
    }

    // Keep the horizontal distance proportional to elapsed time.
    // A missing sample must leave a visible break in the line. The chart
    // starts at zero and reaches at least up to "scale".
    function trend(rows, field, format, scale, encode) {
        const values = rows.map(row => row.snapshot?.[field]);
        const known = values.filter(value => Number.isFinite(value) && value >= 0);
        if (!known.length) {return '—';}
        const top = Math.max(scale, ...known);
        const start = Date.parse(rows[0].time);
        const span = Date.parse(rows.at(-1).time) - start || 1;
        let previous = null;
        const points = [];
        rows.forEach((row, i) => {
            const value = values[i];
            if (!Number.isFinite(value) || value < 0) {
                previous = null;
                return;
            }
            const stamp = Date.parse(row.time);
            const x = 3 + 194 * (stamp - start) / span;
            const y = 61 - 58 * (value / top);
            const move = previous === null || stamp - previous > STALE_MS ||
                row.events.some(event => BREAKS.includes(event));
            points.push((move ? 'M' : 'L') + x.toFixed(3) + ',' + y.toFixed(2));
            if (move) {points.push('l0.01,0');}
            previous = stamp;
        });
        const [low, high] = [format(Math.min(...known)), format(Math.max(...known))];
        const label = encode(low === high ? low : low + ' – ' + high);
        return '<svg width="100%" height="68" viewBox="0 0 200 64" ' +
            'preserveAspectRatio="none" aria-hidden="true">' +
            '<path d="M3 3H197 M3 32H197 M3 61H197" stroke="currentColor" opacity=".14"/>' +
            '<path fill="none" stroke-width="2" stroke-linecap="round" ' +
            'style="stroke:var(--pvetk-token-info-icon, Highlight)" ' +
            'vector-effect="non-scaling-stroke" d="' + points.join(' ') + '"/></svg>' + label;
    }

