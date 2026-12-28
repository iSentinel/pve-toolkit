/* Optional, read-only provider projections for a selected QEMU guest. */
(function () {
    'use strict';
    const S = window.PVEToolkit, G = S.guestStorage;
    const devices = S.vmDevices = {};
    const failed = Symbol('provider failure');
    function tr(text) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(text) : gettext(text); }
    const unknown = () => tr('Not verified');
    const pci = value => typeof value === 'string' && /^(?:0000:)?[\da-f]{2}:[01][\da-f]\.[0-7]$/i.test(value)
        ? value.toLowerCase().replace(/^0000:/, '') : null;
    const validNumber = value => Number.isSafeInteger(value) && value >= 0 && value <= 4294967295;
    // The current engine returns the namespace ID and block sizes as decimal strings.
    function positive(value) {
        if (typeof value === 'string' && /^[1-9][0-9]{0,9}$/.test(value)) { value = Number(value); }
        return validNumber(value) && value > 0 ? value : null;
    }

    const line = (group, key, current, note = '—') => ({group, key, current, note});
    const unavailable = (group, data) => [line(group, tr('Status'), data?.[failed] || unknown())];

    devices.failure = function (response) {
        const reason = S.failure(response).reason;
        const message = reason === 'forbidden' ? tr('No permission') : reason === 'timeout' ? tr('Timed out') :
            [404, 501].includes(S.apiStatus(response)) ? tr('Provider unavailable') : tr('No answer');
        return {[failed]: message};
    };

    function namespace(item, context) {
        const {scope, current, changes} = context;
        const key = '#' + item.index + (positive(item.nsid) ? ' · NSID ' + item.nsid : '');
        const info = [];
        const slot = item.slot;
        const backing = typeof slot === 'string' && /^unused[0-9]{1,3}$/.test(slot) && G.volume('qemu', current[slot]);
        const match = item.linked && backing && backing.ref === item.volid && scope?.stores[backing.storage];
        if (!item.linked) { info.push(tr('Unlinked namespace')); }
        else if (!match) { info.push(tr('Backing disk not verified')); }
        else { info.push(G.backend(scope, backing.storage)); }
        if (!item.path_exists) { info.push(tr('Backing path missing')); }
        if (item.state !== 'ok') { info.push(tr('Provider warning')); }
        if (changes.has('args') || (item.linked && changes.has(slot))) { info.push(tr('Pending change')); }
        const logical = positive(item.logical_block_size), physical = positive(item.physical_block_size);
        if (logical && physical && physical >= logical) {
            info.push(tr('Logical / physical') + ' ' + logical + ' / ' + physical + ' B');
        }
        return line('Virtual NVMe', key, match ? slot + ' · ' + backing.storage : unknown(), info.join(' · '));
    }

    function layout(context, reply) {
        const data = reply?.data, group = 'Virtual NVMe';
        const bad = () => unavailable(group, reply);
        if (reply?.status !== 'ok' || reply.action !== 'layout' || !G.validGuest(context.vm.node, reply.vmid) ||
            String(reply.vmid) !== String(context.vm.vmid) || data?.status !== context.runtime ||
            !Array.isArray(data.devices) || data.devices.length > 4096) { return bad(); }
        const seen = new Set(), result = [];
        for (const item of data.devices) {
            if (!validNumber(item?.index) || seen.has(item.index) || typeof item.linked !== 'boolean' ||
                typeof item.path_exists !== 'boolean' || !['ok', 'warning'].includes(item.state)) { return bad(); }
            seen.add(item.index);
            result.push(namespace(item, context));
        }
        const report = data.operation_recovery;
        const lock = report?.read_only === true && String(report.vmid) === String(context.vm.vmid) &&
            typeof report.blocked === 'boolean' && (report.blocked || report.state === 'clear')
            ? (report.blocked ? tr('Blocked') : tr('None')) : unknown();
        return [line(group, tr('Namespaces reported'), String(result.length), tr('Operation lock') + ': ' + lock), ...result];
    }

    // A named mapping or a grouped PCI address does not prove an exact VF match.
    function assignment(context, vf, pf) {
        const slot = vf.hostpci, config = context.current[slot];
        const host = typeof config === 'string' && config.split(',').filter(part => !part.includes('=') ||
            part.startsWith('host=') || part.startsWith('mapping='));
        const direct = host?.length === 1 && pci(host[0].replace(/^host=/, ''));
        const note = [];
        if (vf.conflict) { note.push(tr('Conflicting ownership')); }
        else if (vf.locked) { note.push(tr('Locked')); }
        if (direct && direct === pci(vf.vf_pci)) { note.push(tr('PCI address matches')); }
        else if (direct) { note.push(tr('PCI address mismatch')); }
        else { note.push(tr('PCI address not verified')); }
        if (context.changes.has(slot)) { note.push(tr('Pending change')); }
        return line('SR-IOV', slot, 'PF #' + pf + ' · VF ' + vf.vf_index, note.join(' · '));
    }

    function collectVfs(context, data) {
        const pfs = new Set(), vfs = new Set(), slots = new Set(), result = [];
        for (const pf of data.adapters) {
            const address = pci(pf?.pf_pci), indices = new Set();
            if (!address || pfs.has(address) || !Array.isArray(pf.vfs) ||
                pf.active_vfs !== pf.vfs.length || vfs.size + pf.vfs.length > 4096) { return null; }
            pfs.add(address);
            for (const vf of pf.vfs) {
                const id = pci(vf?.vf_pci);
                if (!id || vfs.has(id) || pci(vf.pf_pci) !== address || !validNumber(vf.vf_index) ||
                    indices.has(vf.vf_index) || ['selected', 'assigned_to_current', 'locked', 'conflict']
                        .some(key => typeof vf[key] !== 'boolean') || vf.selected !== vf.assigned_to_current ||
                    (vf.conflict && !vf.assigned_to_current)) { return null; }
                vfs.add(id);
                indices.add(vf.vf_index);
                if (!vf.assigned_to_current) { continue; }
                if (typeof vf.hostpci !== 'string' || !/^hostpci[0-9]{1,2}$/.test(vf.hostpci) ||
                    slots.has(vf.hostpci)) { return null; }
                slots.add(vf.hostpci);
                result.push(assignment(context, vf, pfs.size));
            }
        }
        if ([...pfs].some(id => vfs.has(id))) { return null; }
        return [line('SR-IOV', tr('Assigned / reported VFs'), result.length + ' / ' + vfs.size,
            tr('Physical functions') + ': ' + pfs.size), ...result];
    }

    function sriov(context, reply) {
        const data = reply?.data, bad = () => unavailable('SR-IOV', reply);
        if (data?.schema !== 1 || data.node !== context.vm.node || data.vmid !== Number(context.vm.vmid) ||
            data.read_only !== true || data.execution_rechecks_permissions !== true ||
            typeof data.actions?.apply !== 'boolean' || data.vm_status !== context.runtime ||
            data.modifiable !== (context.runtime === 'stopped') || !Array.isArray(data.adapters) ||
            data.adapters.length > 256) { return bad(); }
        return collectVfs(context, data) || bad();
    }

    devices.project = function (context, nvme, vf) {
        if (!['running', 'paused', 'stopped'].includes(context.runtime)) {
            return [...unavailable('Virtual NVMe', nvme), ...unavailable('SR-IOV', vf)];
        }
        return [...layout(context, nvme), ...sriov(context, vf)];
    };
}());
