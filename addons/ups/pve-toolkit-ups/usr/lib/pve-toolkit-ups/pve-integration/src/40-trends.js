    // The tabs with the charts of a month and a year.
    const TREND_TITLES = {month: '30 days', year: '365 days'};
    // The measurements in the order of the page. "full" is the smallest top
    // of a chart that starts at zero. Without it the chart shows only the
    // span of the values, because changes of the voltage are small.
    const TREND_METRICS = {
        charge_percent: {title: 'Battery charge', column: 'charge', full: 100},
        load_percent: {title: 'Load', column: 'load', full: 100},
        runtime_seconds: {title: 'Battery time left', column: 'runtime', full: 60},
        input_volts: {title: 'Input voltage', column: 'input'},
        output_volts: {title: 'Output voltage', column: 'output'},
    };

    // Check the values for the charts. Anything unexpected gives null.
    root.upsTrendReport = function (data, node, device, period) {
        const points = TREND_POINTS[period];
        const step = {month: 3600, year: 86400}[period];
        const list = value => Array.isArray(value) && value.length === points;
        const amount = value => Number.isFinite(value) && value >= 0;
        const metric = value => value && ['low', 'mean', 'high'].every(key => list(value[key])) &&
            value.mean.every((mean, i) => mean === null ? value.low[i] === null && value.high[i] === null :
                amount(mean) && amount(value.low[i]) && value.low[i] <= mean && mean <= value.high[i] && amount(value.high[i]));
        const ok = data && data.schema === 'ups-trend-v1' && data.node === node && data.device === device &&
            data.period === period && data.step_seconds === step && Number.isFinite(Date.parse(data.start)) &&
            list(data.coverage_percent) && data.coverage_percent.every(value => amount(value) && value <= 100) &&
            data.metrics && Object.keys(TREND_METRICS).every(name => metric(data.metrics[name]));
        return ok ? data : null;
    };

    function metricFormat(name, t) {
        if (name === 'runtime_seconds') {return value => duration(value, t);}
        return name.endsWith('_volts') ? value => value + ' ' + t('V') : percent;
    }

    // The values of one point: the mean, then the lowest and the highest.
    function trendValue(data, name, index, t) {
        const {low, mean, high} = data.metrics[name];
        if (mean[index] === null) {return null;}
        const format = metricFormat(name, t);
        const limits = [...new Set([format(low[index]), format(high[index])])].join(' – ');
        return format(mean[index]) + ' (' + limits + ')';
    }

    function trendTime(data, index) {
        return localTime(Date.parse(data.start) + index * data.step_seconds * 1000).slice(0, 16);
    }

    // The bottom and the top of one chart.
    function trendRange(low, high, full) {
        const [least, most] = [low, high].map((values, i) =>
            values.reduce((a, b) => b === null ? a : i ? Math.max(a, b) : Math.min(a, b), i ? 0 : Infinity));
        return full ? [0, Math.max(full, most)] : [Math.max(0, Math.floor(least - 5)), Math.ceil(most + 5)];
    }

    // Draw one chart: a band from the lowest to the highest value and a line
    // for the mean. Points without readings leave a gap in both.
    function trendChart(data, name, t, encode) {
        const {low, mean, high} = data.metrics[name];
        const {full} = TREND_METRICS[name];
        if (mean.every(value => value === null)) {return '<div>—</div>';}
        const [bottom, top] = trendRange(low, high, full);
        const x = i => (1000 * i / mean.length).toFixed(1);
        const y = value => (100 - 100 * (value - bottom) / (top - bottom)).toFixed(1);
        const line = [];
        const band = [];
        for (let i = 0; i < mean.length; i++) {
            if (mean[i] === null) {continue;}
            const first = i;
            while (i + 1 < mean.length && mean[i + 1] !== null) {i++;}
            const run = Array.from({length: i - first + 1}, (_, k) => first + k);
            // Each point is as wide as its time span, also a single one.
            const edge = values => run.map(k => x(k) + ',' + y(values[k]) + ' ' + x(k + 1) + ',' + y(values[k]));
            line.push('M' + edge(mean).join(' L'));
            band.push('M' + edge(high).join(' L') + ' L' + run.reverse().map(k =>
                x(k + 1) + ',' + y(low[k]) + ' ' + x(k) + ',' + y(low[k])).join(' L') + 'Z');
        }
        const colour = 'var(--pvetk-token-info-icon, Highlight)';
        const format = metricFormat(name, t);
        const row = 'display:flex;justify-content:space-between;opacity:.75;font-size:11px';
        return '<div style="' + row + '"><span>' + encode(format(top)) + '</span></div>' +
            '<svg data-metric="' + name + '" width="100%" height="90" viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">' +
            '<path d="M0 0H1000 M0 50H1000 M0 100H1000" stroke="currentColor" opacity=".14" vector-effect="non-scaling-stroke"/>' +
            '<path d="' + band.join(' ') + '" style="fill:' + colour + '" opacity=".25"/>' +
            '<path fill="none" stroke-width="2" style="stroke:' + colour + '" vector-effect="non-scaling-stroke" d="' +
            line.join(' ') + '"/><path data-cursor="1" fill="none" stroke="currentColor" vector-effect="non-scaling-stroke"/></svg>' +
            '<div style="' + row + '"><span>' + encode(format(bottom)) + '</span></div>' +
            '<div style="' + row + '"><span>' + encode(trendTime(data, 0)) + '</span><span>' +
            encode(trendTime(data, mean.length)) + '</span></div>' +
            '<input type="range" style="width:100%;margin:0" data-trend="' + name + '" min="0" max="' +
            (mean.length - 1) + '" value="' + (mean.length - 1) + '" data-start="' + Date.parse(data.start) +
            '" data-step="' + data.step_seconds * 1000 + '" aria-label="' + encode(t(TREND_METRICS[name].title)) +
            '" aria-valuetext="' + encode(pointText(data, name, mean.length - 1, t, true)) + '">';
    }

    function pointText(data, name, index, t, includeCoverage = false) {
        const value = trendValue(data, name, index, t);
        const coverage = value && includeCoverage ? '. ' + t('Time with readings') + ': ' +
            percent(data.coverage_percent[index]) : '';
        return trendTime(data, index) + ': ' + (value || t('No readings')) + coverage;
    }

    // Keep the keyboard selection independent of a temporary mouse preview.
    function trendControls(dom, read, t) {
        let current;
        function show(control, preview) {
            const data = read();
            const card = control?.closest('.pvetk-suite-module-card');
            if (current && current !== card) {
                current.querySelector('[data-cursor]').removeAttribute('d');
                current.querySelector('[data-value]').textContent = '\u00a0';
            }
            current = card;
            if (!card || !data) {return;}
            const index = preview ?? control.valueAsNumber;
            const name = control.dataset.trend;
            const text = pointText(data, name, index, t);
            if (preview === undefined) {control.setAttribute('aria-valuetext', pointText(data, name, index, t, true));}
            const x = 1000 * (index + 0.5) / data.coverage_percent.length;
            card.querySelector('[data-cursor]').setAttribute('d', 'M' + x + ' 0V100');
            card.querySelector('[data-value]').textContent = text;
        }
        const focused = () => dom.querySelector('input[data-trend]:focus');
        for (const type of ['focusin', 'input']) {
            dom.addEventListener(type, event => show(event.target.closest('input[data-trend]')));
        }
        dom.addEventListener('focusout', () => show(null));
        dom.addEventListener('mouseleave', () => show(focused()));
        dom.addEventListener('mousemove', event => {
            const chart = event.target.closest?.('svg[data-metric]');
            if (!chart) {show(focused()); return;}
            const box = chart.getBoundingClientRect();
            if (!box.width) {return;}
            const control = chart.closest('.pvetk-suite-module-card').querySelector('input[data-trend]');
            const count = Number(control.max) + 1;
            show(control, Math.min(count - 1, Math.max(0, Math.floor(count * (event.clientX - box.left) / box.width))));
        });
    }

    // Follow the selected hour/day as the rolling window advances.
    function updateCharts(component, html) {
        const dom = component.getEl?.()?.dom;
        const old = dom?.querySelector('input[data-trend]:focus');
        component.update(html);
        if (!old) {return;}
        const next = dom.querySelector('input[data-trend="' + old.dataset.trend + '"]');
        if (!next) {return;}
        const shift = (Number(next.dataset.start) - Number(old.dataset.start)) / Number(next.dataset.step);
        next.valueAsNumber = Math.round(old.valueAsNumber - shift);
        next.focus({preventScroll: true});
    }

    function trendSummary(data, period, t, encode) {
        if (data === undefined) {return encode(t('Loading'));}
        if (!data) {return encode(t('The values for the charts cannot be read on this node.'));}
        if (!data.since) {return encode(t('The values start with the next reading.'));}
        const cards = Object.entries(TREND_METRICS).map(([name, {title}]) =>
            '<div class="pvetk-suite-module-card" style="min-width:0;max-width:none">' + encode(t(title)) +
            '<div data-value="1" aria-hidden="true" style="font-size:12px;line-height:15px;min-height:30px">\u00a0</div>' + trendChart(data, name, t, encode) + '</div>').join('');
        return encode(t('Recorded since') + ': ' + localTime(data.since)) + '<br>' +
            encode(t(period === 'month' ? 'Each point covers one hour.' : 'Each point covers 24 hours.') + ' ' +
                t('The line is the mean, the band goes from the lowest to the highest value. A gap means that there are no readings.')) +
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(205px,1fr));gap:10px;margin-top:10px">' +
            cards + '</div>';
    }

    // The tab with the charts of a month or a year and their values as a
    // table. read() returns the newest values: undefined while they are
    // loading, null if the node gave no usable answer.
    root.upsTrendTab = function (period, read, t, encode) {
        const data = read();
        const rows = [];
        for (let i = data ? data.coverage_percent.length - 1 : -1; i >= 0; i--) {
            const row = {time: trendTime(data, i), coverage: data.coverage_percent[i]};
            for (const [name, {column}] of Object.entries(TREND_METRICS)) {row[column] = trendValue(data, name, i, t);}
            if (Object.values(TREND_METRICS).some(({column}) => row[column] !== null)) {rows.push(row);}
        }
        const names = Object.fromEntries(Object.values(TREND_METRICS).map(({title, column}) => [column, t(title)]));
        const tab = grid(t(TREND_TITLES[period]), {time: t('From'), coverage: t('Time with readings'), ...names},
            rows, encode, t, {coverage: percent});
        return {...tab, itemId: 'upsTrend-' + period, dockedItems: [{xtype: 'component',
            itemId: 'upsTrendCharts-' + period, dock: 'top', padding: 12, maxHeight: 320, scrollable: 'y',
            html: trendSummary(data, period, t, encode),
            listeners: {afterrender: view => trendControls(view.getEl().dom, read, t)}}]};
    };

