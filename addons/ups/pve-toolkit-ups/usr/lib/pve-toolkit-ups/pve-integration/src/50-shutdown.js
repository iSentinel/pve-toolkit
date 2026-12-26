    // Plain words for every answer of the shutdown check, and what to do
    // about it. tests/test_ups_limits.py checks that no code is missing.
    const ANSWERS = {
        upsmon_running: 'upsmon runs and starts with the node',
        upsmon_missing: 'upsmon is not set up, so a power cut never shuts this node down',
        upsmon_stopped: 'upsmon does not run, so a power cut never shuts this node down',
        upsmon_not_at_boot: 'upsmon runs now but does not start with the node',
        upsmon_unknown: 'The state or the settings of upsmon cannot be read',
        settings_changed: 'upsmon.conf was changed after upsmon had started, so upsmon may still use the older settings',
        no_shutdown_command: 'upsmon has no shutdown command',
        command_missing: 'The program in SHUTDOWNCMD does not exist or cannot be started',
        command_unverified: 'SHUTDOWNCMD is not a usual shutdown command, so its effect is not known',
        command_usual: 'SHUTDOWNCMD is a usual shutdown command. It was not run',
        never_shuts_down: 'MINSUPPLIES is 0, so upsmon never shuts this node down',
        supplies_too_few: 'MINSUPPLIES is higher than the sum of all power values, so upsmon ends with an error',
        supplies_spare: 'This node has more UPSes than it needs and shuts down only when too few are left',
        supplies_all_needed: 'Not every UPS of this node may fail: the node shuts down when one that it needs has a low battery',
        no_monitor: 'upsmon watches no UPS that powers this node',
        ups_not_watched: 'Readings are collected, but upsmon does not watch this UPS',
        ups_no_answer: 'The NUT server does not answer for this UPS',
        not_signed_in: 'upsmon is not signed in to the NUT server of this UPS',
        sign_in_unclear: 'Other systems are signed in to the NUT server of this UPS, but not the address of this node',
        role_primary: 'This node is set up as the primary: it waits for the others and switches the UPS off',
        role_secondary: 'This node is set up as a secondary of a UPS on another system',
        should_be_primary: 'The UPS is connected to this node, but upsmon is only a secondary',
        should_be_secondary: 'The UPS is connected to another system, but upsmon is the primary here',
        battery_enough: 'The battery lasts long enough after the low battery signal',
        battery_estimate: 'The battery probably lasts long enough, but the UPS does not report the time left at low battery',
        battery_short: 'The battery may be empty before the shutdown is complete',
        battery_unknown: 'The UPS does not report how long the battery lasts after the low battery signal',
        guests_unknown: 'The guests and the HA settings of this node cannot be read',
        guests_locked: 'Locked guests are not shut down',
        duration_ok: 'Longest time to shut down the node with its running guests',
        duration_long: 'The shutdown may take longer than 30 minutes. The system then switches the node off at once',
        ha_none: 'No running guest is managed by HA',
        ha_stops: 'HA stops its guests and no other node starts them again',
        ha_restarts: 'Other nodes start the HA guests of this node again, even if they lose power as well',
        ha_migrates: 'HA moves its guests to other nodes first. If none can take them, the shutdown waits',
        ha_frozen: 'HA is disarmed with "freeze", so nothing shuts its guests down',
    };
    const REMEDIES = {
        upsmon_missing: 'Install nut-client and set up /etc/nut/upsmon.conf',
        upsmon_stopped: 'Set MODE in /etc/nut/nut.conf, then run: systemctl enable --now nut.target nut-monitor',
        upsmon_not_at_boot: 'Run: systemctl enable nut.target nut-monitor',
        settings_changed: 'Run: systemctl restart nut-monitor',
        no_shutdown_command: 'Set SHUTDOWNCMD in /etc/nut/upsmon.conf',
        command_missing: 'Correct the path of the program in SHUTDOWNCMD in /etc/nut/upsmon.conf',
        command_unverified: 'Try the command when the node may go down, or use: /sbin/shutdown -h +0',
        supplies_too_few: 'Lower MINSUPPLIES in /etc/nut/upsmon.conf, or correct the power values of the MONITOR lines',
        never_shuts_down: 'Set MINSUPPLIES in /etc/nut/upsmon.conf to 1 or more',
        no_monitor: 'Add a MONITOR line with a power value of 1 or more to /etc/nut/upsmon.conf',
        ups_not_watched: 'If this UPS powers the node, add a MONITOR line for it to /etc/nut/upsmon.conf',
        ups_no_answer: 'Check the driver and the NUT server of this UPS',
        not_signed_in: 'Compare the user and the password in /etc/nut/upsmon.conf with upsd.users on the NUT server',
        sign_in_unclear: 'Compare the user and the password in /etc/nut/upsmon.conf with upsd.users on the NUT server. With address translation (NAT) look for "Login on UPS" in the journal of nut-monitor',
        should_be_primary: 'Change secondary to primary in the MONITOR line and in upsd.users',
        should_be_secondary: 'Change primary to secondary in the MONITOR line and in upsd.users',
        battery_estimate: 'Set ignorelb and override.battery.runtime.low in /etc/nut/ups.conf on the NUT server to the time needed or more',
        battery_short: 'Set ignorelb and override.battery.runtime.low in /etc/nut/ups.conf on the NUT server to the time needed or more, or shorten the shutdown timeouts of the guests',
        battery_unknown: 'Set ignorelb and override.battery.runtime.low in /etc/nut/ups.conf on the NUT server, if the UPS reports the time left',
        guests_locked: 'Wait for the running task, or remove a lock that was left behind: qm unlock ID, pct unlock ID',
        duration_long: 'Shorten the shutdown timeouts of the guests under Options, Start/Shutdown order',
        ha_restarts: 'If the whole cluster depends on the UPS, set the HA shutdown policy to freeze under Datacenter, Options',
        ha_migrates: 'Set the HA shutdown policy to freeze under Datacenter, Options',
        ha_frozen: 'Run: ha-manager crm-command arm-ha',
    };
    // The states of one answer: the word and the colour of the summary.
    const RATINGS = {ok: 'Ready', warning: 'Please check', fail: 'Must be fixed', unknown: 'Not known'};
    const VERDICTS = {
        ready: ['success', 'No problem found in the shutdown settings. A real shutdown was not tested'],
        attention: ['warning', 'Some answers need a look before you rely on the shutdown'],
        not_ready: ['error', 'This node is not ready to be shut down in a power cut'],
    };

    // Check the answers of the node. Anything unexpected gives null.
    root.upsShutdownReport = function (data, node) {
        const amounts = ['seconds', 'needed_seconds', 'available_seconds', 'guests', 'others', 'supplies', 'spare'];
        const ok = data && data.schema === 'ups-shutdown-v1' && data.node === node &&
            Object.hasOwn(VERDICTS, data.result) && Number.isFinite(Date.parse(data.checked_at)) &&
            Array.isArray(data.checks) && data.checks.length && data.checks.length <= MAX_CHECKS &&
            data.checks.every(row => row && typeof row.code === 'string' && Object.hasOwn(RATINGS, row.state) &&
                (row.ups === undefined || (typeof row.ups === 'string' && NAME.test(row.ups))) &&
                amounts.every(key => row[key] === undefined || (Number.isFinite(row[key]) && row[key] >= 0)));
        return ok ? data : null;
    };

    // One row of the table. The numbers follow the words. Times are given
    // in seconds, as they have to be entered in /etc/nut/ups.conf.
    function shutdownRow(row, t) {
        const time = value => value + '\u00a0' + t('s');
        const numbers = [['seconds', 'Time', time], ['available_seconds', 'Time left at low battery', time],
            ['needed_seconds', 'Time needed', time], ['guests', 'Guests', String],
            ['others', 'Other systems signed in', String], ['supplies', 'UPSes', String],
            ['spare', 'May fail at the same time', String],
        ].filter(([key]) => row[key] !== undefined).map(([key, label, format]) => t(label) + ': ' + format(row[key]));
        const known = Object.hasOwn(ANSWERS, row.code);
        return {
            state: t(RATINGS[row.state]), about: row.ups || t('Node'),
            answer: [known ? t(ANSWERS[row.code]) : row.code, ...numbers].join(' · '),
            remedy: Object.hasOwn(REMEDIES, row.code) ? t(REMEDIES[row.code]) : '',
        };
    }

    // The tab with the shutdown check. "report" is undefined until the node
    // has answered and null if it gave no usable answer.
    root.upsShutdownTab = function (report, t, encode) {
        let [kind, text] = ['info', 'The shutdown settings are being checked'];
        if (report === null) {[kind, text] = ['warning', 'The shutdown check gave no answer on this node'];}
        if (report) {[kind, text] = VERDICTS[report.result];}
        const lines = report ? [t('Last check') + ': ' + localTime(report.checked_at),
            t('This is a check of settings and worst case times. Nothing is changed. Try a real shutdown before you rely on it.')] : [];
        return {...grid(t('Shutdown'), {
            state: t('State'), about: t('Concerns'), answer: t('Result'), remedy: t('What to do'),
        }, (report ? report.checks : []).map(row => shutdownRow(row, t)), encode, t),
        itemId: 'upsShutdown', dockedItems: [{xtype: 'component', itemId: 'upsShutdownSummary', dock: 'top',
            padding: 12, html: '<div role="status" class="pvetk-suite-status pvetk-suite-status-' + kind +
                '"><b style="font-weight:600">' + encode(t(text)) + '</b></div>' +
                lines.map(line => '<div style="margin-top:8px">' + encode(line) + '</div>').join('')}]};
    };

