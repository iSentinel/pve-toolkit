    // Shared limits. tests/test_ups_limits.py checks that they match the
    // Python helper and the Perl route, so change them in all places.
    const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;
    const MAX_DEVICES = 16;
    const MAX_SAMPLES = 120;
    const KEEP_SAMPLES = 1440;
    const MAX_OUTAGES = 500;
    // So many times without messages of upsmon are named, the newest ones.
    const SHOWN_GAPS = 3;
    // The totals of the power cut log are given for these numbers of days.
    const PERIODS = {30: 'Last 30 days', 365: 'Last 365 days'};
    // How many points the charts of these periods have.
    const TREND_POINTS = {month: 720, year: 365};
    // Events after which the chart line must not be joined.
    const BREAKS = ['sampling_gap', 'reboot', 'clock_jump', 'clock_unknown'];
    // A reading of this age (in milliseconds) is no longer current. The
    // collector asks once a minute, so this means three missed readings. The
    // Python helper uses the same limit (FRESH_SECONDS), and the same time
    // for a gap (GAP_SECONDS), which only begins after it.
    const STALE_MS = 180000;
    // How often an open tab asks the node again.
    const REFRESH_MS = 20000;
    // The shutdown check keeps one of the few PVE API workers busy for some
    // seconds, and settings change rarely, so it is repeated less often.
    const CHECK_MS = 300000;
    const MAX_CHECKS = 100;

    // Plain words for every code a node reports as an event, a finding, a
    // power state or a driver error. tests/test_ups_limits.py checks that
    // no code of the Python helper is missing here.
    const LABELS = {
        mode_online: 'On mains power',
        mode_battery: 'On battery',
        mode_bypass: 'Bypass: the load is not protected',
        mode_off: 'UPS output is off',
        mode_unknown: 'Unknown power state',
        low_battery: 'Battery low',
        calibration: 'Battery calibration',
        overload: 'Overload',
        replace_battery: 'Battery needs replacing',
        alarm: 'UPS alarm',
        forced_shutdown: 'Forced shutdown announced',
        charging: 'Battery charging',
        discharging: 'Battery discharging',
        unavailable: 'No reading from the UPS',
        driver_disconnected: 'UPS driver disconnected',
        driver_starting: 'UPS driver starting',
        driver_stale: 'UPS driver data is out of date',
        communication_restored: 'Readings are back',
        sampling_gap: 'Pause in collection',
        reboot: 'Node restarted',
        clock_jump: 'Node clock was changed',
        clock_unknown: 'Time since the previous reading is uncertain',
        missing_charge_percent: 'Battery charge not reported',
        missing_runtime_seconds: 'Battery time left not reported',
        missing_load_percent: 'Load not reported',
        load_above_100_percent: 'Load above 100 %',
        stale_or_future_sample: 'No recent reading',
        current_reading_withheld: 'Current values are hidden',
        device_changed: 'A different UPS answered',
        owner_unconfirmed: 'UPS not confirmed',
        owner_check_running: 'UPS check in progress',
        owner_unknown: 'UPS not enrolled, or an older history',
        identity_unverified: 'UPS reports no serial number',
    };

    // UPS status flags that need attention, and their code in LABELS.
    const WARNINGS = {
        LB: 'low_battery', CAL: 'calibration', OVER: 'overload',
        RB: 'replace_battery', ALARM: 'alarm', FSD: 'forced_shutdown',
    };
    // Other common flags. Their words are only shown as details.
    const DETAILS = {
        ...WARNINGS, CHRG: 'charging', DISCHRG: 'discharging',
    };
    // The power state already says what these flags mean.
    const POWER_FLAGS = ['OL', 'OB', 'OFF', 'BYPASS'];
    // Findings that are normal, or that the heading already explains.
    const NORMAL = ['mode_online', 'charging', 'discharging', 'current_reading_withheld'];

    // Say one code in plain words. An unknown code from a newer node is
    // shown as it is, so nothing gets lost.
    function words(code, t) {
        const base = code.replace(/_(active|cleared)$/, '');
        const text = Object.hasOwn(LABELS, base) ? t(LABELS[base]) : base.replaceAll('_', ' ');
        return code.endsWith('_cleared') ? t('Ended') + ': ' + text : text;
    }

    function wordList(codes, t) {
        return codes.map(code => words(code, t)).join('; ');
    }

    function flagWords(flags, t) {
        return flags.filter(flag => !POWER_FLAGS.includes(flag))
            .map(flag => Object.hasOwn(DETAILS, flag) ? words(DETAILS[flag], t) : flag).join('; ');
    }

