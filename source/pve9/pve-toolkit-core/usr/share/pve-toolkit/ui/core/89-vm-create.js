/* VM-04. A new guest starts with an empty identity. No create payload. */
(function () {
    'use strict';
    const S = window.PVEToolkit, C = S.vmCreate = S.vmCreate || {};
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    const unknown = () => tr('Not verified');
    const line = (key, current, note, blocked = false) => ({key, current, note, blocked});
    const enabled = value => [1, '1', true].includes(value);
    const disabled = value => [0, '0', false].includes(value);
    const integer = (v, min, max) => ['string', 'number'].includes(typeof v) &&
        /^[1-9][0-9]{0,9}$/.test(String(v)) && Number(v) >= min && Number(v) <= max;
    const one = (list, match) => {
        const found = Array.isArray(list) && list.length <= 16384 ? list.filter(match) : [];
        return found.length === 1 ? found[0] : null;
    };

    const basic = {os: 'linux', machine: 'q35', firmware: 'ovmf', tpm: 'off', secure: 'off',
        cpu: 'x86-64-v2-AES', sockets: 1, cores: 2, memory: 4096, numa: 'off', pages: 'off', disk: 32, controller: 'virtio-scsi-single'};
    C.profiles = Object.freeze({
        linux: Object.freeze(basic),
        win11: Object.freeze({...basic, os: 'win11', tpm: '2.0', secure: 'on', cores: 4, memory: 8192, disk: 80}),
        storage: Object.freeze({...basic, cores: 8, memory: 16384, disk: 128, cpu: 'host'}),
        latency: Object.freeze({...basic, cores: 4, memory: 8192, cpu: 'host', numa: 'on', pages: '1024'}),
    });

    C.parse = function (raw) {
        if (!raw || typeof raw !== 'object' || Array.isArray(raw)) { return null; }
        const ids = ['vmid', 'pool', 'storage', 'bridge', 'vlan'];
        const keys = [...Object.keys(basic), ...ids];
        if (Object.keys(raw).some(k => !keys.includes(k))) { return null; }
        const input = {...Object.fromEntries(ids.map(k => [k, ''])), ...raw};
        if (ids.some(k => typeof input[k] !== 'string')) { return null; }
        const {vmid, pool, storage, bridge, vlan} = input;
        if ((vmid && !integer(vmid, 100, 999999999)) || (vlan && (!bridge || !integer(vlan, 1, 4094))) ||
            (pool && !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(pool)) ||
            (storage && !/^[A-Za-z][A-Za-z0-9_.-]{0,254}$/.test(storage)) ||
            (bridge && !/^[A-Za-z][A-Za-z0-9_.-]{0,14}$/.test(bridge))) { return null; }
        const options = {controller: ['virtio-scsi-single', 'virtio-scsi-pci'], os: ['linux', 'win11'], machine: ['q35', 'i440fx'], firmware: ['ovmf', 'seabios'],
            cpu: ['x86-64-v2-AES', 'host'], tpm: ['off', '2.0'], secure: ['on', 'off'], numa: ['on', 'off'], pages: ['off', 'any', '2', '1024']};
        if (Object.keys(options).some(k => !options[k].includes(input[k]))) { return null; }
        for (const [k, min, max] of [['sockets', 1, 8], ['cores', 1, 256], ['memory', 16, 2147483647], ['disk', 1, 1048576]]) {
            if (!integer(input[k], min, max)) { return null; }
            input[k] = Number(input[k]);
        }
        return Object.freeze(input);
    };

    function platform(p) {
        const windows = p.os === 'win11', efi = p.firmware === 'ovmf';
        const conflict = (p.secure === 'on' && !efi) || (windows && (!efi || p.tpm !== '2.0' ||
            p.secure !== 'on' || p.memory < 4096 || p.cores * p.sockets < 2 || p.disk < 64));
        return [
            line(tr('Guest profile'), windows ? 'Windows 11' : 'Linux',
                conflict ? tr('Review firmware, TPM and profile minimums') : tr('Installation media not selected'), conflict),
            line(tr('Machine'), p.machine, tr('Check installed schema and host capacity')),
            line(tr('Firmware'), efi ? 'OVMF' : 'SeaBIOS', efi ? tr('EFI disk required') : '—'),
            line('Secure Boot', p.secure === 'on' ? tr('Enabled') : tr('Off'), tr('Verify enrolled keys')),
            line('TPM', p.tpm === 'off' ? tr('Off') : p.tpm, p.tpm === 'off' ? '—' : tr('TPM state disk required')),
            line(tr('Disk controller'), p.controller, tr('Check guest drivers')),
            line('CPU', p.cpu, p.cpu === 'host' ? tr('Check CPU compatibility before migration') : tr('CPU flags not verified')),
            line(tr('Sockets') + ' × ' + tr('Cores per socket'), p.sockets + ' × ' + p.cores, tr('Proposed topology')),
        ];
    }

    function idRow(id, answer) {
        const key = 'VMID';
        if (answer === C.occupied) { return line(key, tr('Blocked'), tr('VMID already in use'), true); }
        if (answer === C.rejected) { return line(key, tr('Blocked'), tr('VMID rejected by PVE'), true); }
        if (!id || !integer(answer, 100, 999999999) || String(answer) !== id) {
            return line(key, unknown(), tr('No ID reserved'));
        }
        return line(key, id, tr('Free at last check. No ID reserved.'));
    }

    function privilege(path, name, data) {
        const acl = data?.[path];
        const granted = acl && Object.prototype.hasOwnProperty.call(acl, name) &&
            (enabled(acl[name]) || disabled(acl[name]));
        return line(name, granted ? tr('Granted') : unknown(), tr('Check permissions again before creation'));
    }

    function storageRows(p, node, data) {
        const {storage: id, disk} = p, key = tr('Disk storage');
        const size = line('scsi0', disk + ' GiB', tr('New disk only. EFI and TPM space excluded.'));
        const scope = S.guestStorage.scope(data.config);
        const config = scope?.stores[id] && one(data.config, r => r?.storage === id);
        if (!config) { return [size, line(key, unknown(), tr('Select a visible storage for VM disks'))]; }
        const entry = one(data.space, r => r?.node === node && r.storage === id && r.type === 'storage');
        const restricted = typeof config.nodes === 'string' && config.nodes.split(',').every(S.guestStorage.validNode);
        const content = typeof config.content === 'string' && /^[a-z0-9-]+(,[a-z0-9-]+)*$/.test(config.content);
        const blocked = enabled(config.disable) || (restricted && !config.nodes.split(',').includes(node)) ||
            (content && !config.content.split(',').includes('images'));
        const uncertain = !content || (config.nodes !== undefined && !restricted) ||
            (config.disable !== undefined && !disabled(config.disable)) || !entry || entry.status !== 'available' ||
            !config.type || config.type !== entry.plugintype;
        const state = blocked ? tr('Storage disabled, excluded or missing images content') :
            uncertain ? unknown() : tr('Available');
        const rows = [size, line(key, id, state, blocked)];
        if (!blocked && !uncertain && Number.isSafeInteger(entry.disk) && Number.isSafeInteger(entry.maxdisk) &&
            entry.maxdisk > 0 && entry.disk >= 0 && entry.disk <= entry.maxdisk) {
            const free = Math.floor((entry.maxdisk - entry.disk) / 1048576);
            const short = Math.max(0, disk * 1024 - free);
            rows.push(line(tr('Reported free space'), free + ' MiB', short ? tr('Shortfall') + ': ' + short + ' MiB' :
                tr('Allocation and thin pool metadata not verified')));
        }
        rows.push(privilege('/storage/' + id, 'Datastore.AllocateSpace', data.diskAcl));
        const base = scope.stores[id].base;
        if (base) {
            const report = S.sanPaths.inspect({id: base, type: scope.stores[base].type, digest: scope.digest},
                Array.isArray(data.paths) && data.paths.length <= 16384 ? data.paths.filter(r => r?.storage === base) : null);
            rows.push(line(base, report.value, report.level === 'neutral' ? tr('Observed') : tr('Review multipath details'),
                report.level === 'error'));
        } else if (base === null) { rows.push(line(tr('Storage connection'), unknown(), tr('Incomplete observation'))); }
        return rows;
    }

    function network(p, bridges) {
        const key = tr('Network bridge');
        if (!p.bridge) { return line(key, '—', tr('No network adapter planned')); }
        const row = one(bridges, r => r?.iface === p.bridge);
        if (!row) { return line(key, unknown(), tr('No visible entry')); }
        const vlan = p.vlan ? ' · VLAN ' + p.vlan : '';
        const note = disabled(row.active) ? tr('Bridge inactive') :
            enabled(row.active) ? tr('Verify VLAN and network permissions') : unknown();
        return line(key, p.bridge + vlan, note, disabled(row.active));
    }

    C.project = function (node, p, data) {
        const id = idRow(data.id, data.confirm);
        const pool = p.pool && one(data.pools, r => r?.poolid === p.pool);
        const identity = [id, line(tr('Resource pool'), !p.pool ? '—' : pool ? p.pool : unknown(), tr('Optional'))];
        if (data.id && (!p.pool || pool)) {
            identity.push(privilege(p.pool ? '/pool/' + p.pool : '/vms/' + data.id, 'VM.Allocate', data.vmAcl));
        }
        const config = {sockets: p.sockets, cores: p.cores, memory: p.memory, numa: p.numa === 'on' ? 1 : 0};
        if (p.pages !== 'off') { config.hugepages = p.pages; }
        const topology = S.vmNuma.rows({target: node, effective: config, draft: {}}, data.numa);
        const groups = [
            [tr('New virtual machine'), identity],
            [tr('Platform'), platform(p)],
            [tr('Host capacity'), [...S.vmDestination.resources(data.host, config, {}),
                line('NUMA', config.numa ? tr('Enabled') : tr('Off'), !config.numa && config.hugepages ?
                    tr('Huge pages require NUMA') : tr('Huge pages') + ': ' +
                    (config.hugepages ? p.pages + (p.pages === 'any' ? '' : ' MiB') : tr('Off')),
                    !config.numa && !!config.hugepages), ...topology]],
            [tr('Storage and network'), [...storageRows(p, node, data), network(p, data.bridges)]],
        ];
        const blocked = groups.some(([, rows]) => rows.some(r => r.blocked));
        identity.unshift(line(node, blocked ? tr('Blocked') : tr('Review'), tr('Preview only. No VM created.')));
        return groups.flatMap(([group, rows]) => rows.map(r => ({group, ...r})))
            .map((r, order) => ({...r, order}));
    };
}());
