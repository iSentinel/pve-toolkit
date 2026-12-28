/* VM-03. Compare scalar proposals in memory. There is no write payload. */
(function () {
    'use strict';
    const S = window.PVEToolkit;
    const P = S.vmPlan = {};
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    const fields = ['sockets', 'cores', 'memory'];
    const own = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
    const unknown = () => tr('Not verified');
    const numeric = value => ['number', 'string'].includes(typeof value) && /^(0|[1-9][0-9]{0,9})$/.test(String(value))
        ? Number(value) : null;

    // These bounds protect the preview. The server's installed schema and the
    // host still have to be checked before an operation can be supported.
    P.parse = function (input) {
        if (!input || typeof input !== 'object' || Array.isArray(input)) { return null; }
        const result = {};
        for (const key of Object.keys(input)) {
            if (!fields.includes(key)) { return null; }
            if (input[key] === '') { continue; }
            const n = numeric(input[key]);
            if (n === null || n < (key === 'memory' ? 16 : 1) || n > 2147483647) { return null; }
            result[key] = n;
        }
        if (result.sockets && result.cores && !Number.isSafeInteger(result.sockets * result.cores)) { return null; }
        return Object.keys(result).length ? Object.freeze(result) : null;
    };

    // Read just the size component. Other nested properties stay untouched
    // and never enter the store, including unrecognized text.
    P.memory = function (raw) {
        if (typeof raw !== 'string') { return numeric(raw); }
        if (raw.length > 8192) { return null; }
        const values = raw.split(',').filter(part => /^(?:current=|size=)/.test(part) || !part.includes('='));
        return values.length === 1 ? numeric(values[0].replace(/^(?:current|size)=/, '')) : null;
    };

    function capacity(config) {
        const count = key => own(config, key) ? numeric(config[key]) : 1;
        const n = count('sockets') * count('cores');
        return !own(config, 'smp') && Number.isSafeInteger(n) && n > 0 ? n : null;
    }

    P.capacity = capacity;

    function scalar(key, config) {
        if (!own(config, key)) { return null; }
        return key === 'memory' ? P.memory(config[key]) : numeric(config[key]);
    }

    function limits(config, draft) {
        const reasons = [], checks = [];
        const projected = {...config, ...draft};
        const cpus = capacity(projected);
        if (draft.sockets || draft.cores) {
            const online = numeric(config.vcpus ?? 0);
            if (!cpus || online === null) { checks.push(tr('CPU topology not verified')); }
            else if (online > cpus) { reasons.push(tr('vcpus exceeds proposed CPU capacity')); }
        }
        if (draft.memory) {
            const balloon = numeric(config.balloon ?? 0);
            if (balloon === null) { checks.push(tr('Balloon target not verified')); }
            else if (balloon > draft.memory) { reasons.push(tr('Balloon target exceeds proposed memory')); }
            if (config.hugepages !== undefined) { checks.push(tr('Check huge page availability')); }
        }
        if (Object.keys(config).some(key => /^numa\d+$/.test(key))) { checks.push(tr('Review explicit NUMA bindings')); }
        if (own(config, 'args')) { checks.push(tr('Custom QEMU arguments require review')); }
        return {reasons, checks};
    }

    function guards({current, effective, changes, draft, can, runtime, runtimeLock}) {
        const {reasons, checks} = limits(effective, draft);
        if (runtimeLock || own(current, 'lock') || own(effective, 'lock')) { reasons.push(tr('Locked')); }
        if ([current, effective].some(c => [true, 1, '1'].includes(c.template))) { reasons.push(tr('Template')); }
        if (changes.size) { reasons.push(tr('Resolve pending changes first')); }
        if (runtime !== 'running' && runtime !== 'stopped') { checks.push(tr('Check runtime status')); }
        const required = new Set();
        for (const key of Object.keys(draft)) {
            if (own(current, key) && scalar(key, current) === null) { checks.push(key + ': ' + unknown()); }
            required.add(key === 'memory' ? 'VM.Config.Memory' : 'VM.Config.CPU');
        }
        for (const key of required) {
            if (!can(key)) {
                checks.push(key + ': ' + unknown());
            }
        }
        return {reasons, checks};
    }

    P.blocked = context => guards(context).reasons.length > 0;

    function comparison(context, settings) {
        const {current, changes, draft, effective} = context;
        const result = [];
        for (const key of fields.filter(name => own(draft, name))) {
            const row = settings.find(r => r.key === key);
            const note = [tr('Local proposal')];
            if (changes.has(key)) { note.push(row.note, tr('Pending value preserved')); }
            else if (scalar(key, current) === draft[key]) { note.push(tr('No change')); }
            result.push({group: tr('Change preview'), key, current: row?.current ?? '—', next: row?.next ?? '—',
                proposal: draft[key] + (key === 'memory' ? ' MiB' : ''), note: note.join(' · ')});
        }
        if (draft.sockets || draft.cores) {
            const count = config => String(capacity(config) ?? unknown());
            result.push({group: tr('Change preview'), key: tr('CPU capacity'), current: count(current),
                next: changes.has('cores') || changes.has('sockets') ? count(effective) : '—',
                proposal: count({...effective, ...draft}), note: tr('Sockets × cores. Missing factors default to one.')});
        }
        return result;
    }

    function effects(context, services) {
        const {runtime, current, effective, draft, changes} = context;
        const {reasons, checks} = guards(context);
        const group = tr('Impact and dependencies');
        const line = (key, current, note) => ({group, key, current, note});
        const changesCpu = ['sockets', 'cores'].some(k => own(draft, k) && scalar(k, current) !== draft[k]);
        const reducing = draft.memory && draft.memory < P.memory(current.memory);
        const pci = Object.keys(effective).some(k => /^hostpci\d+$/.test(k));
        const special = own(current, 'args') || own(effective, 'args') || changes.has('args');
        const differs = Object.keys(draft).some(k => scalar(k, current) !== draft[k]);
        const review = tr('Check installed schema and host capacity');
        const verdict = reasons.length ? tr('Blocked') : !differs ? tr('No change') : unknown();
        const offline = runtime === 'running' && (changesCpu || reducing);
        const result = [
            line(tr('Plan status'), verdict, [...reasons, ...checks, review].join(' · ')),
            line(tr('Activation'), !differs ? tr('No change') : offline ? tr('Plan a shutdown') :
                runtime === 'stopped' ? tr('VM is stopped') : unknown(), tr('Hotplug not verified')),
            line(tr('Migration'), unknown(), pci ? tr('Check PCI devices on the destination') :
                tr('Check CPU, RAM and storage on the destination')),
            line(tr('Snapshots and cloning'), unknown(), special ? tr('Keep Virtual NVMe safeguards') :
                tr('Verify storage capabilities')),
            line(tr('Backup and restore'), unknown(), special ? tr('Keep Virtual NVMe safeguards') :
                tr('Review disk exclusions and restore capacity')),
        ];
        return result.concat(services.map(row => line(row.key, row.value, row.note)));
    }

    P.rows = function (context, settings, services) {
        return [...comparison(context, settings), ...effects(context, services)];
    };

    P.open = function (panel) {
        const vmid = panel.vmid, node = panel.nodename;
        const titles = [tr('Sockets'), tr('Cores per socket'), tr('Memory (MiB)')];
        const inputs = fields.map((key, i) => ({xtype: 'textfield', itemId: key, fieldLabel: titles[i],
            labelWidth: 180, anchor: '100%', maxLength: 10, inputAttrTpl: 'inputmode="numeric"'}));
        const win = Ext.create('Ext.window.Window', {
            title: tr('Change preview') + ' · VM ' + S.escape(String(vmid)), modal: true, layout: 'anchor',
            width: Math.min(490, window.innerWidth - 32), bodyPadding: 14, itemId: 'vmPreview',
            items: [{xtype: 'component', margin: '0 0 12', html: S.escape(tr('Leave fields blank to keep settings. This preview never applies changes.'))},
                ...inputs, {xtype: 'textfield', itemId: 'target', fieldLabel: tr('Destination node'),
                    labelWidth: 180, anchor: '100%', emptyText: tr('Optional node name'), maxLength: 63},
                {xtype: 'component', itemId: 'problem', hidden: true,
                    html: S.escape(tr('Enter positive integers or another node name. Minimum memory is 16 MiB.'))}],
            buttons: [{text: tr('Cancel'), handler: () => win.close()},
                {text: tr('Preview'), itemId: 'preview', handler: () => {
                    const input = Object.fromEntries(fields.map(key => [key, win.down('#' + key).getRawValue().trim()]));
                    const draft = P.parse(input);
                    const target = win.down('#target').getRawValue().trim();
                    if ((!draft && (!target || Object.values(input).some(Boolean))) ||
                        (target && !S.vmDestination.valid({node}, target))) {
                        win.down('#problem').show();
                        return;
                    }
                    win.close();
                    if (S.alive(panel) && panel.vmid === vmid && panel.nodename === node) { panel.reload(false, draft, target); }
                }}],
        });
        win.show();
    };
}());
