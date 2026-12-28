/* PVE Toolkit Core: read one QEMU guest directly, including pending changes. */
(function () {
    'use strict';
    const S = window.PVEToolkit;
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    const V = S.vmManager = {};
    const own = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
    const object = value => !!value && typeof value === 'object' && !Array.isArray(value);
    const revision = value => typeof value === 'string' && /^[a-f0-9]{40,64}$/.test(value);
    const disk = /^(?:(?:ide|scsi|sata|virtio|unused)[0-9]{1,3}|efidisk0|tpmstate0|vmstate|cdrom)$/;
    const pci = /^hostpci[0-9]{1,2}$/;
    const fields = ['machine', 'bios', 'ostype', 'cpu', 'sockets', 'cores', 'vcpus', 'memory', 'balloon',
        'numa', 'hugepages', 'scsihw', 'template', 'lock'];
    const tracked = key => fields.includes(key) || disk.test(key) || pci.test(key);
    const unknown = () => tr('Not verified');

    const G = S.guestStorage, services = S.guestServices;
    V.validGuest = G.validGuest;

    function storageId(value, visible) {
        const id = G.volume('qemu', value)?.storage;
        return id && visible.has(id) ? id : unknown();
    }

    // Only allowlisted fields and validated tokens enter the Ext store.
    function display(key, value, visible) {
        if (value === undefined) { return '—'; }
        if (!['string', 'number'].includes(typeof value) || String(value).length > 8192) { return unknown(); }
        const text = String(value);
        if (disk.test(key)) { return storageId(text, visible); }
        if (pci.test(key)) {
            if (/(^|,)mapping=[A-Za-z][A-Za-z0-9_.-]*(,|$)/.test(text)) { return tr('PCI mapping'); }
            return /^(host=)?([a-f0-9]{4}:)?[a-f0-9]{2}:[a-f0-9]{2}(\.[0-7])?([,;]|$)/i.test(text)
                ? tr('PCI passthrough') : unknown();
        }
        if (['memory', 'balloon', 'sockets', 'cores', 'vcpus', 'numa', 'template'].includes(key)) {
            const number = key === 'memory' ? S.vmPlan.memory(text) : text;
            if (number === null || !/^[0-9]{1,12}$/.test(number)) { return unknown(); }
            return number + (['memory', 'balloon'].includes(key) ? ' MiB' : '');
        }
        const token = text.split(',')[0].replace(/^(?:type|cputype)=/, '');
        return /^[a-zA-Z0-9][a-zA-Z0-9_.+:-]{0,95}$/.test(token) ? token : unknown();
    }

    function pendingMap(data) {
        if (!Array.isArray(data) || data.length > 2048) { return null; }
        const changes = new Map(), seen = new Set();
        for (const entry of data) {
            if (typeof entry?.key !== 'string' || !entry.key || seen.has(entry.key) ||
                ![undefined, 0, 1, 2, '0', '1', '2'].includes(entry.delete)) { return null; }
            seen.add(entry.key);
            const removal = Number(entry.delete || 0);
            if (removal && own(entry, 'pending')) { return null; }
            if (removal || own(entry, 'pending')) { changes.set(entry.key, entry); }
        }
        return changes;
    }

    function settingRows(current, effective, changes, visible) {
        const rows = [];
        const slots = new Set([...Object.keys(current), ...Object.keys(effective), ...changes.keys()]);
        const keys = [...fields, ...[...slots].filter(k => disk.test(k)).sort(), ...[...slots].filter(k => pci.test(k)).sort()];
        for (const key of keys) {
            const change = changes.get(key), remove = Number(change?.delete || 0);
            const before = current[key], after = effective[key];
            if (before === undefined && after === undefined && !change) { continue; }
            // Pending can change the backing volume without changing the storage ID.
            if (!change && before !== after) { return null; }
            if (change && (String(change.value) !== String(before) ||
                (remove ? after !== undefined : after === undefined || String(change.pending) !== String(after)))) {
                return null;
            }
            const group = disk.test(key) ? tr('Disk slots and storage') : pci.test(key) ?
                tr('PCI devices') : tr('Configuration');
            const pending = remove === 2 ? tr('Force removal pending') : remove ? tr('Removal pending') :
                change ? tr('Pending change') : '—';
            rows.push({group, key, current: display(key, before, visible),
                next: change ? display(key, after, visible) : '—', note: pending});
        }
        return rows;
    }

    function version(value) {
        return typeof value === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9.+:~_-]{0,95}$/.test(value) ? value : unknown();
    }

    function hasPrivilege(access, vmid, key) {
        const permissions = access?.['/vms/' + vmid];
        // A zero propagation bit still grants the privilege on this path.
        return object(permissions) && own(permissions, key) &&
            [0, 1, false, true, '0', '1'].includes(permissions[key]);
    }

    function capabilities(versions, access, vmid) {
        const rows = [];
        for (const key of ['pve-manager', 'qemu-server', 'pve-qemu-kvm']) {
            const found = Array.isArray(versions) ? versions.filter(row => row?.Package === key) : [];
            const installed = found.length === 1 && found[0].CurrentState === 'Installed';
            // PVE calls the currently installed version OldVersion. Version may be a candidate.
            rows.push({group: tr('Installed packages'), key, current: installed ? version(found[0].OldVersion) : unknown()});
        }
        for (const key of ['VM.Audit', 'VM.Config.CPU', 'VM.Config.Memory', 'VM.Config.Disk',
            'VM.Config.Network', 'VM.Config.HWType', 'VM.Migrate']) {
            const present = hasPrivilege(access, vmid, key);
            rows.push({group: tr('VM permissions'), key, current: present ? tr('Granted') : unknown()});
        }
        return rows;
    }

    function overview(vm, current, status, changes, scope) {
        const group = tr('VM Manager');
        const row = (key, value, note) => ({group, key, current: value, note});
        const runtime = ['running', 'stopped', 'paused', 'suspended'].includes(status.status) ? status.status : unknown();
        const extra = [...changes.keys()].filter(key => !tracked(key)).length;
        const rows = [
            row(tr('VM'), vm.vmid + ' · ' + vm.node, tr('Read only')),
            row(tr('Runtime status'), runtime, tr('Observed separately from configuration')),
            row(tr('Pending changes'), String(changes.size), tr('Other settings') + ': ' + extra),
            row(tr('Storage inventory'), scope ? String(scope.ids.length) : unknown(), tr('Visible storage configurations')),
        ];
        if (runtime === 'running') {
            if (status.qmpstatus !== undefined) { rows.push(row('QMP', version(status.qmpstatus))); }
            rows.push(row(tr('Running machine'), version(status['running-machine'])));
            rows.push(row(tr('Running QEMU'), version(status['running-qemu'])));
        }
        if (own(current, 'args') || changes.has('args')) {
            rows.push(row('args', changes.has('args') ? tr('Pending change') : tr('Present'), tr('Custom arguments hidden. Check Virtual NVMe separately.')));
        }
        return rows;
    }

    function annotateDisks(rows, scope) {
        for (const row of rows) {
            if (!disk.test(row.key)) { continue; }
            const stores = [row.current, row.next].filter(id => scope?.stores[id]);
            if (!stores.length) { continue; }
            const notes = row.note === '—' ? [] : [row.note];
            notes.push(...[...new Set(stores)].map(id => id + ' · ' + G.backend(scope, id)));
            row.note = notes.join(' · ');
        }
    }

    function planRows(vm, draft, first, middle, last, changes, settings, scope, target) {
        const current = first[0], [effective, , status] = middle, recheck = last[4];
        const guest = {...vm, type: 'qemu'};
        if (!object(recheck) || String(recheck.vmid) !== String(vm.vmid) ||
            (recheck.node !== undefined && recheck.node !== vm.node) ||
            recheck.status !== status.status || recheck.qmpstatus !== status.qmpstatus ||
            recheck.lock !== status.lock) { return null; }
        const before = services.sample(guest, first.slice(2, 4));
        const after = services.sample(guest, last.slice(2, 4));
        const can = key => hasPrivilege(middle[4], vm.vmid, key);
        const context = {current, effective, draft, changes, can, runtime: status.status, runtimeLock: status.lock};
        const plan = S.vmPlan.rows(context, settings, services.rows(guest, before, after));
        if (!target) { return plan; }
        const config = S.vmDestination.placement(first[1], last[1], scope);
        const destination = S.vmDestination.rows({...context, target, scope, config, disk,
            blocked: S.vmPlan.blocked(context)}, settings, first[4], last[5], middle.slice(5));
        return destination && [...destination, ...plan];
    }

    V.project = function (vm, first, middle, last, input = null, target = '') {
        const [current, storage] = first, [effective, pending, status, versions, access] = middle;
        const [final, finalStorage] = last;
        if (![current, effective, final].every(c => object(c) && revision(c.digest) && Object.keys(c).length <= 2048) ||
            !object(status) || String(status.vmid) !== String(vm.vmid) ||
            (status.node !== undefined && status.node !== vm.node)) { return null; }
        if (current.digest !== effective.digest || current.digest !== final.digest) { return null; }
        if (Array.isArray(pending) && pending.some(item => item?.key === 'digest' &&
            item.value !== current.digest)) { return null; }
        const changes = pendingMap(pending);
        if (!changes) { return null; }
        const scope = G.scope(storage);
        const verified = JSON.stringify(scope) === JSON.stringify(G.scope(finalStorage)) ? scope : null;
        const rows = settingRows(current, effective, changes, new Set(verified?.ids));
        if (!rows) { return null; }
        if (!target && middle.length === 7) {
            annotateDisks(rows, verified);
            const context = {vm, scope: verified, current, changes, runtime: status.status};
            rows.push(...S.vmDevices.project(context, middle[5], middle[6]));
        }
        const grants = capabilities(versions, access, vm.vmid);
        let plan = [];
        if (input !== null || target) {
            const draft = input === null ? {} : S.vmPlan.parse(input);
            if (!draft || (target && !S.vmDestination.valid(vm, target))) { return null; }
            plan = planRows(vm, draft, first, middle, last, changes, rows, verified, target);
            if (!plan) { return null; }
        }
        return [...overview(vm, current, status, changes, verified), ...plan, ...rows, ...grants]
            .map((row, order) => ({next: '—', note: '—', proposal: '—', ...row, order}));
    };

    // Requests have separate timeouts and share the Toolkit queue. No raw error
    // body, disk options, guest name or QEMU command line is passed to the grid.
    function reader(node, base, alive, finish) {
        function request(url, next) {
            const send = url.startsWith('/nodes/') ? S.nodeRequest : S.requestOnce;
            send({url, method: 'GET', timeout: 8000,
                success: reply => { if (alive()) { next(reply?.result?.data); } },
                failure: reply => {
                    if (!alive()) { return; }
                    if (url === base + '/migrate' || url.endsWith('/toolkit/numa-memory')) {
                        next(S.failure(reply).reason === 'forbidden' ? S.vmDestination.denied : null);
                        return;
                    }
                    if (services.urls.includes(url)) { next(services.failure(reply)); return; }
                    if (url.startsWith(node + '/toolkit/')) { next(S.vmDevices.failure(reply)); return; }
                    if (!url.startsWith(base + '/')) { next(null); return; }
                    const reason = S.failure(reply).reason;
                    finish(null, reason === 'forbidden' ? tr('No permission') :
                        reason === 'timeout' ? tr('Timed out') : tr('No answer'));
                }});
        }
        return (urls, next) => S.mapLimit(urls, request, next, alive);
    }

    V.read = function (vm, done, devices = false, input = null, target = '') {
        let active = true;
        const stop = () => { active = false; window.clearTimeout(timer); };
        const finish = (rows, error) => { if (active) { stop(); done(rows, error); } };
        const timer = window.setTimeout(() => finish(null, tr('Timed out')), 45000);
        const draft = input === null ? null : S.vmPlan.parse(input);
        if (!V.validGuest(vm.node, vm.vmid) || (input !== null && !draft) ||
            (target !== '' && (devices || !S.vmDestination.valid(vm, target)))) {
            finish(null, tr('Invalid server response'));
            return stop;
        }
        const node = '/nodes/' + vm.node, base = node + '/qemu/' + vm.vmid;
        const edges = [base + '/config?current=1', '/storage'];
        const middle = [base + '/config', base + '/pending', base + '/status/current',
            node + '/apt/versions', '/access/permissions?path=/vms/' + vm.vmid];
        if (devices) {
            middle.push(node + '/toolkit/virtual-nvme/layout?vmid=' + vm.vmid,
                node + '/toolkit/sriov/vms/' + vm.vmid + '/sriov');
        }
        if (draft || target) { edges.push(...services.urls); }
        const lastReads = draft || target ? [...edges, base + '/status/current'] : [...edges];
        if (target) { edges.push('/nodes'); lastReads.push('/nodes'); }
        const batch = reader(node, base, () => active, finish);
        batch(edges, first => {
            if (!revision(first[0]?.digest)) { finish(null, tr('Invalid server response')); return; }
            if (target) { middle.push(...S.vmDestination.reads(vm, target, first[4], first[1])); }
            batch(middle, results => batch(lastReads, last => {
                const rows = V.project(vm, first, results, last, draft, target);
                finish(rows, rows ? null : tr('Stale snapshot. Refresh to verify current state.'));
            }));
        });
        return stop;
    };

    function provider(panel, id) {
        const parent = panel.ownerCt;
        return parent?.hstateid === 'kvmtab' && parent.savedItems?.[id] &&
            typeof parent.selectById === 'function' ? parent : null;
    }

    function link(panel, id, text) {
        return {text, itemId: 'open-' + id, disabled: true,
            handler: () => provider(panel, id)?.selectById(id)};
    }

    function column(text, dataIndex, flex) {
        return {text, dataIndex, flex, cellWrap: true, renderer(value, meta) {
            meta.tdStyle = 'overflow-wrap:anywhere';
            return S.escape(value);
        }};
    }

    Ext.define('PVEToolkit.VMManager', {
        extend: 'Ext.grid.Panel', alias: 'widget.pveToolkitVMManager', border: false,
        initComponent: function () {
            const me = this;
            me.expire = S.staleTimer(me, () => me.replace(null, S.staleText()));
            Ext.apply(me, {
                store: Ext.create('Ext.data.Store', {
                    fields: ['group', 'key', 'current', 'next', 'proposal', 'note', 'order'],
                    grouper: {property: 'group', sortProperty: 'order'},
                    sorters: [{property: 'order', direction: 'ASC'}],
                }),
                features: [{ftype: 'grouping', groupHeaderTpl: '{name:htmlEncode}',
                    startCollapsed: false, enableGroupingMenu: false}],
                viewConfig: {enableTextSelection: true, markDirty: false},
                columns: [column(tr('Setting'), 'key', 2), column(tr('Current'), 'current', 2),
                    column(tr('After pending changes'), 'next', 2),
                    {...column(tr('Proposal'), 'proposal', 2), itemId: 'vmProposal', hidden: true},
                    column(tr('Details'), 'note', 3)],
                tbar: {enableOverflow: true, items: [
                    {text: tr('Refresh'), iconCls: 'fa fa-refresh', handler: () => me.reload()},
                    link(me, 'virtual-nvme', 'Virtual NVMe'), link(me, 'sriov-vm-settings', 'SR-IOV'),
                    {text: tr('Inspect devices'), iconCls: 'fa fa-microchip', handler: () => me.reload(true)},
                    {text: tr('Preview CPU and memory'), iconCls: 'fa fa-calculator', handler: () => S.vmPlan.open(me)},
                ]},
                bbar: [{xtype: 'component', flex: 1, html: S.escape(tr('Read only. Disk slots show visible storage IDs. A reference does not verify access to the volume.'))}],
                listeners: {afterrender: () => me.reload(), beforedestroy: () => { me.cancelRead?.(); me.expire(false); }},
            });
            Ext.grid.Panel.prototype.initComponent.call(me);
        },
        replace: function (rows, reason) {
            this.down('#vmProposal')?.setVisible?.(!!rows?.some(row => row.proposal !== '—'));
            this.getStore().loadData(rows || [{group: tr('VM Manager'), key: tr('Status'), current: reason}]);
            this.expire(Boolean(rows));
            for (const id of ['virtual-nvme', 'sriov-vm-settings']) {
                this.down('#open-' + id)?.setDisabled(!rows || !provider(this, id));
            }
        },
        reload: function (devices = false, draft = null, target = '') {
            this.cancelRead?.();
            const vm = {node: this.nodename, vmid: this.vmid};
            this.replace(null, tr('Loading...'));
            this.cancelRead = V.read(vm, (rows, message) => {
                if (!S.alive(this)) { return; }
                const selected = this.pveSelNode?.data;
                if (this.nodename !== vm.node || this.vmid !== vm.vmid || (selected &&
                    (selected.node !== vm.node || String(selected.vmid) !== String(vm.vmid)))) {
                    this.replace(null, S.staleText());
                    return;
                }
                this.replace(rows, message);
            }, devices, draft, target);
        },
    });
}());
