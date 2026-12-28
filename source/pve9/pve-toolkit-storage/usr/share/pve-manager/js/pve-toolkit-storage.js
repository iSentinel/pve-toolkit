/* PVE Toolkit — native Storage inventory. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    if (Ext.ClassManager.get('PVE.PVEToolkitStorage.NativeSan')) { return; }

    // Native SAN observation: no connection or storage mutation.
    Ext.define('PVE.PVEToolkitStorage.NativeSan', {
        extend: 'Ext.grid.Panel',
        alias: 'widget.pveToolkitNativeSan',
        border: false,

        routes: function () {
            const base = '/nodes/' + encodeURIComponent(this.nodename) + '/san/';
            return [
                ['luns', pvetkGettext('SAN LUNs'), base + 'luns'],
                ['nvmeof', pvetkGettext('NVMe-oF controllers'), base + 'nvmeof/controller'],
                ['nvme_status', pvetkGettext('NVMe-oF availability'), base + 'nvmeof/status', ['host-id', 'host-nqn', 'error']],
                ['iscsi', pvetkGettext('iSCSI targets'), base + 'iscsi/target'],
                ['iscsi_status', pvetkGettext('iSCSI availability'), base + 'iscsi/status', ['initiator-name', 'initiator-alias']],
                ['multipath', pvetkGettext('Multipath entries'), '/cluster/multipath/wwid'],
                ['toolkit_paths', pvetkGettext('NVMe/RDMA and iSER paths'), '/nodes/' + encodeURIComponent(this.nodename) + '/toolkit/storage-paths'],
                ['plugins', pvetkGettext('Plugins reported by API node'), '/plugins/storage/plugin'],
                ['storage_config', pvetkGettext('Visible storage configurations'), '/storage'],
                ['storage_status', pvetkGettext('Visible node storage status'), '/nodes/' + encodeURIComponent(this.nodename) + '/storage'],
            ];
        },

        inventoryGroup: function (section) {
            const groups = {
                plugins: pvetkGettext('Plugin registry'),
                storage_config: pvetkGettext('Storage configuration'),
                storage_status: pvetkGettext('Node storage status'),
                toolkit_paths: pvetkGettext('Toolkit storage paths'),
            };
            return groups[section] || pvetkGettext('SAN connectivity');
        },

        // Optional content metadata is descriptive, never an operation capability.
        contentLabel: function (section, item) {
            const value = section === 'plugins' ? item.content?.supported : item.content;
            const entries = typeof value === 'string' ? value.split(',') : value;
            if (!Array.isArray(entries) || entries.length > 64 || !entries.every(entry =>
                typeof entry === 'string' && /^[a-z][a-z0-9_-]{0,63}$/.test(entry))) {
                return '—';
            }
            return entries.length ? [...new Set(entries)].sort().join(', ') : '—';
        },

        // Validate the minimum native row identity and state, never retain it.
        validSanRows: function (section, data) {
            const fields = {
                luns: ['devpath', 'wwid', 'usage', 'multipath'],
                nvmeof: ['controller', 'subsysnqn', 'transport', 'portal', 'state'],
                iscsi: ['target', 'portal', 'state'],
                multipath: ['wwid'],
                toolkit_paths: ['storage', 'type', 'portal', 'state'],
            }[section];
            if (!fields) { return true; }
            const identity = {luns: 'devpath', nvmeof: 'controller', multipath: 'wwid'}[section];
            const seen = new Set();
            const validCount = value => Number.isSafeInteger(value) && value >= 0;
            const validText = (item, key) => typeof item[key] === 'string' &&
                (key === 'portal' || item[key].length > 0);
            return data.every(item => {
                if (!fields.every(key => validText(item, key))) { return false; }
                if (identity) {
                    if (seen.has(item[identity])) { return false; }
                    seen.add(item[identity]);
                }
                if (section === 'luns') {
                    return ['unused', 'lvm', 'other'].includes(item.usage) &&
                        ['none', 'pending', 'storage', 'manual', 'unmanaged', 'native'].includes(item.multipath) &&
                        (item.state === undefined || ['optimal', 'degraded', 'failed'].includes(item.state));
                }
                if (section === 'nvmeof') {
                    return /^nvme[0-9]+$/.test(item.controller) && validCount(item.namespaces);
                }
                if (section === 'iscsi') {
                    return ['logged-in', 'recovering', 'failed', 'not-connected', 'unknown'].includes(item.state) &&
                        Array.isArray(item.devices) && item.devices.length <= 4096 &&
                        item.devices.every(device => device && typeof device === 'object' &&
                            !Array.isArray(device) && validText(device, 'devpath') && validCount(device.lun));
                }
                return true;
            });
        },

        summarize: function (route, data) {
            if (route[3]) {
                const valid = data && typeof data === 'object' && !Array.isArray(data) &&
                    [0, 1, false, true].includes(data.supported) &&
                    route[3].every(key => !(key in data) || typeof data[key] === 'string');
                if (!valid) { return null; }
                return data.supported ? pvetkGettext('Available') : pvetkGettext('Not available');
            }
            if (!Array.isArray(data) || data.length > 4096 || !data.every(row => row &&
                typeof row === 'object' && !Array.isArray(row)) ||
                !this.validSanRows(route[0], data)) { return null; }
            return String(data.length);
        },

        // Words and severity of the connection states that PVE reports.
        // "neutral" is neither good nor a problem: a known target that
        // nobody asked to connect, or a volume whose state PVE leaves out.
        connectionStates: {
            luns: {
                optimal: ['OK', 'good'],
                degraded: ['Degraded', 'warning'],
                failed: ['Failed', 'error'],
            },
            nvmeof: {
                live: ['Connected', 'good'],
                new: ['Connecting', 'warning'],
                connecting: ['Reconnecting', 'warning'],
                resetting: ['Reconnecting', 'warning'],
                deleting: ['Disconnecting', 'warning'],
                'deleting-no-io': ['Disconnecting', 'warning'],
                dead: ['Failed', 'error'],
            },
            iscsi: {
                'logged-in': ['Connected', 'good'],
                recovering: ['Reconnecting', 'warning'],
                failed: ['Failed', 'error'],
                'not-connected': ['Not connected', 'neutral'],
            },
            toolkit_paths: {
                live: ['Connected', 'good'],
                waiting: ['Reconnecting', 'warning'],
                missing: ['Not connected', 'warning'],
            },
        },

        // Return the words and severity for one connection. A target can be
        // connected and still offer no volume, for example after it restarted.
        // Rows come from validSanRows, so "devices" is always a list and
        // "namespaces" a number here.
        describeConnection: function (section, item) {
            // PVE leaves out the state of a volume when it does not know it.
            if (section === 'luns' && item.state === undefined) { return ['State not reported', 'neutral']; }
            const states = this.connectionStates[section];
            const known = Object.prototype.hasOwnProperty.call(states, item.state);
            const [label, level] = known ? states[item.state] : ['Unknown', 'warning'];
            // A discovery controller lists targets and never has volumes.
            const discovery = item.subsysnqn === 'nqn.2014-08.org.nvmexpress.discovery';
            const empty = section === 'nvmeof' ? item.namespaces === 0 && !discovery :
                section === 'iscsi' ? item.devices.length === 0 :
                    section === 'toolkit_paths' && item.volumes === 0;
            return level === 'good' && empty ? ['No volumes', 'warning'] : [label, level];
        },

        // Count connections by state and keep the worst severity. Names of
        // targets, volumes and addresses are never copied.
        connectionSummary: function (section, data) {
            const summary = {text: '', level: 'good'};
            if (!this.connectionStates[section]) { return summary; }
            const counts = new Map();
            data.forEach(item => {
                const [label, level] = this.describeConnection(section, item);
                counts.set(label, (counts.get(label) || 0) + 1);
                if (level === 'error' || (level === 'warning' && summary.level !== 'error')) {
                    summary.level = level;
                }
            });
            summary.text = [...counts].map(([label, count]) =>
                pvetkGettext(label) + ': ' + count).join(', ');
            return summary;
        },

        stateLabel: function (level, section) {
            if (level === 'error' && section === 'storage_status') { return pvetkGettext('Critical'); }
            if (level === 'error') { return pvetkGettext('Failed'); }
            return level === 'warning' ? pvetkGettext('Warning') : pvetkGettext('Observed');
        },

        // Tell a refused request (no permission, not known to this PVE
        // release) from a node that did not answer. A lost connection can
        // block the node's storage commands, so no answer is a warning.
        failureReport: function (response) {
            const status = response?.result?.status ?? response?.status;
            if (window.PVEToolkit.failure(response).reason === 'forbidden') { return {value: pvetkGettext('No permission'), level: 'neutral'}; }
            const refused = (status >= 400 && status < 500) || status === 501;
            return refused ? {value: '—', level: 'neutral'} :
                {value: pvetkGettext('No answer'), level: 'warning'};
        },

        // Colour problem rows with the classes PVE uses in its own lists.
        rowClass: function (record) {
            return {warning: 'proxmox-warning-row', error: 'proxmox-invalid-row'}[record.get('level')] || '';
        },

        // Node storage reports bytes. Never sum shared pools across nodes.
        storageUsage: function (item) {
            const core = window.PVEToolkit;
            if (!core.isConnectionStorage || !core.formatBytes || !core.pct) {
                return {text: pvetkGettext('Usage') + ': ' + pvetkGettext('Unknown'), level: 'neutral'};
            }
            if (core.isConnectionStorage({plugintype: item.type})) {
                return {text: '', level: 'good'};
            }
            const {total, used} = item;
            if (!Number.isSafeInteger(total) || total <= 0 ||
                !Number.isSafeInteger(used) || used < 0 || used > total) {
                return {text: pvetkGettext('Usage') + ': ' + pvetkGettext('Unknown'), level: 'warning'};
            }
            const pct = core.pct(used, total);
            // Use the same thresholds as Overview. Do not round a nearly full pool to 100%.
            const percent = used === total ? '100%' : Math.min(99.9, Math.floor(pct * 10) / 10) + '%';
            return {
                text: pvetkGettext('Used') + ': ' + core.formatBytes(used) + ' / ' +
                    core.formatBytes(total) + ' (' + percent + ')',
                level: pct >= 95 ? 'error' : pct >= 85 ? 'warning' : 'good',
            };
        },

        // This is the configuration scope, not evidence of reachability.
        configuredNodes: function (item) {
            if (!Object.prototype.hasOwnProperty.call(item, 'nodes')) {
                return pvetkGettext('All nodes');
            }
            const nodes = typeof item.nodes === 'string' ? item.nodes.split(',') : [];
            if (!nodes.length || nodes.length > 256 || new Set(nodes).size !== nodes.length ||
                !nodes.every(node => /^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(node))) {
                return null;
            }
            return nodes.join(', ');
        },

        inventoryDetails: function (section, data, order = 0) {
            const text = value => typeof value === 'string' && value.length > 0 && value.length <= 256;
            const flag = value => [0, 1, false, true].includes(value);
            const known = ['plugins', 'storage_config', 'storage_status'];
            if (!known.includes(section)) { return []; }
            const seen = new Set();
            const rows = [];
            for (const item of data) {
                const plugin = section === 'plugins';
                const id = plugin ? item.type : item.storage;
                if (!text(id) || !text(item.type) || seen.has(id)) { return null; }
                seen.add(id);
                let value = item.type;
                let level = 'good';
                if (plugin) {
                    if (!['builtin', 'custom'].includes(item.origin)) { return null; }
                    value = item.origin === 'custom' ? pvetkGettext('Custom') : pvetkGettext('Built-in');
                } else if (section === 'storage_config') {
                    const nodes = this.configuredNodes(item);
                    value += ' · ' + pvetkGettext('Nodes') + ': ' + (nodes || pvetkGettext('Unknown'));
                    if (!nodes) { level = 'warning'; }
                } else if (section === 'storage_status') {
                    if (!flag(item.enabled) || !flag(item.active)) { return null; }
                    value += ' · ' + (!item.enabled ? pvetkGettext('Disabled') :
                        item.active ? pvetkGettext('Active') : pvetkGettext('Inactive'));
                    if (item.enabled && !item.active) { level = 'warning'; }
                    if (item.enabled && item.active) {
                        const usage = this.storageUsage(item);
                        if (usage.text) { value += ' · ' + usage.text; }
                        level = usage.level;
                    }
                }
                rows.push({id: section + ':' + rows.length,
                    section: (plugin ? pvetkGettext('Plugin') : pvetkGettext('Storage')) + ': ' + id,
                    state: this.stateLabel(level, section), level: level, value: value,
                    group: this.inventoryGroup(section),
                    order: order + rows.length + 1, content: this.contentLabel(section, item)});
            }
            return rows;
        },

        // Count distinct observed endpoints only. Multiple controllers may
        // share one portal. Neither session counts nor portals prove redundancy.
        nativePortals: function (section, items) {
            const portals = new Map();
            const live = section === 'nvmeof' ? 'live' : 'logged-in';
            for (const item of items) {
                const portal = item.portal.trim();
                if (!portal || !Object.prototype.hasOwnProperty.call(this.connectionStates[section], item.state)) {
                    return null;
                }
                const connected = item.state === live;
                if (portals.has(portal) && portals.get(portal) !== connected) { return null; }
                portals.set(portal, connected);
            }
            return Array.from(portals.values()).filter(Boolean).length + ' / ' + portals.size;
        },

        // Identities are local to this response. Only ordinal labels and
        // aggregate observations reach the store, even on an ACL change.
        nativeTargets: function (section, data, order) {
            const tcp = section === 'nvmeof';
            const groups = new Map();
            for (const item of data) {
                if (tcp && (item.transport !== 'tcp' ||
                    item.subsysnqn === 'nqn.2014-08.org.nvmexpress.discovery')) { continue; }
                const key = tcp ? item.subsysnqn : item.target;
                if (!groups.has(key)) { groups.set(key, []); }
                groups.get(key).push(item);
            }
            return Array.from(groups.values(), (items, index) => {
                const counts = this.nativePortals(section, items);
                const summary = this.connectionSummary(section, items);
                const level = counts === null && summary.level !== 'error' ? 'warning' : summary.level;
                const protocol = tcp ? 'NVMe/TCP' : 'iSCSI';
                return {
                    id: section + ':' + index, group: this.inventoryGroup(section), order: order + index + 1,
                    section: protocol + ' · ' + pvetkGettext('Target') + ' #' + (index + 1),
                    state: this.stateLabel(level), level: level, content: '—',
                    value: pvetkGettext('Portal') + ' (' + pvetkGettext('Connected') + ' / ' +
                        pvetkGettext('Observed') + '): ' + (counts || pvetkGettext('Unknown')) +
                        ' · ' + (tcp ? pvetkGettext('NVMe-oF controllers') : pvetkGettext('Sessions')) +
                        ' (' + summary.text + ')',
                };
            });
        },

        // RDMA enumerates configured paths. iSER combines sessions and saved
        // portals, so its denominator describes only this observation.
        pathCounts: function (data) {
            const groups = new Map();
            for (const item of data) {
                if (!groups.has(item.storage)) {
                    groups.set(item.storage, {type: item.type, portals: new Set(), live: 0});
                }
                const group = groups.get(item.storage);
                if (item.type !== group.type || !item.portal.trim() || group.portals.has(item.portal) ||
                    !['live', 'waiting', 'missing'].includes(item.state)) {
                    group.invalid = true;
                }
                if (item.volumes === 0) { group.empty = true; }
                group.portals.add(item.portal);
                if (item.state === 'live') { group.live++; }
            }
            return groups;
        },

        // One row for each path of the storage types of this package, and one
        // warning when nodes see different volumes behind the same storage.
        pathDetails: function (data, order) {
            const rows = [];
            const warned = new Set();
            const counts = this.pathCounts(data);
            const add = (item, level, value) => rows.push({
                id: 'toolkit_paths:' + rows.length,
                section: pvetkGettext('Storage') + ': ' + item.storage,
                state: this.stateLabel(level), level: level, value: value,
                group: this.inventoryGroup('toolkit_paths'),
                order: order + rows.length + 1, content: '—',
            });
            data.forEach(item => {
                const [label, level] = this.describeConnection('toolkit_paths', item);
                const reason = typeof item.error === 'string' ? ' · ' + this.diagnostic(item.error) : '';
                const group = counts.get(item.storage);
                if (group) {
                    const scope = group.type === 'pvetk-nvme-rdma' ?
                        pvetkGettext('Configured') : pvetkGettext('Observed');
                    const count = group.invalid ? pvetkGettext('Unknown') :
                        group.live + ' · ' + scope + ': ' + group.portals.size;
                    add(item, group.invalid || group.empty || group.live !== group.portals.size ? 'warning' : 'good',
                        pvetkGettext('Connected Paths') + ': ' + count);
                    counts.delete(item.storage);
                }
                add(item, level, item.portal + ' · ' + pvetkGettext(label) + reason);
                if (!Array.isArray(item.differs) || !item.differs.length || warned.has(item.storage)) { return; }
                warned.add(item.storage);
                add(item, 'error', pvetkGettext('Other volumes are seen on') + ': ' + item.differs.join(', '));
                rows[rows.length - 1].content = pvetkGettext('Not verified');
            });
            return rows;
        },

        // Known messages of the server are shown in the language of the page.
        diagnostic: function (message) {
            return window.PVEToolkitI18n ? window.PVEToolkitI18n.diagnostic(message) : message;
        },

        // All nodes is a separate, explicit observation. Use the cluster's
        // reported capacity instead of asking every node to activate storage.
        comparisonGet: function (url, done) {
            const core = window.PVEToolkit;
            const send = url.startsWith('/nodes/') ? core.nodeRequest : core.requestOnce;
            send({url, method: 'GET', timeout: 10000,
                success: response => {
                    const rows = response.result?.data;
                    done(Array.isArray(rows) && rows.length <= 16384 ? {rows} :
                        {error: pvetkGettext('Invalid server response')});
                },
                failure: response => {
                    const reason = core.failure(response).reason;
                    done({error: reason === 'forbidden' ? pvetkGettext('No permission') :
                        reason === 'timeout' ? pvetkGettext('Timed out') : pvetkGettext('No answer')});
                },
            });
        },

        // Keep only placement, types and the PVE revision. The second read
        // must see the same visible IDs, assignments, revision and node states.
        comparisonScope: function (config, nodes, advise) {
            const stores = [], members = new Map(), ids = new Set();
            const valid = name => typeof name === 'string' && /^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(name);
            for (const row of nodes) {
                if (!valid(row?.node) || members.has(row.node)) { return null; }
                members.set(row.node, ['online', 'offline'].includes(row.status) ? row.status : 'unknown');
            }
            if (!members.size || members.size > 64 || config.length * members.size > 4096) { return null; }
            for (const row of config) {
                if (typeof row?.storage !== 'string' || !/^[a-zA-Z][a-zA-Z0-9_.-]{0,255}$/.test(row.storage) ||
                    ids.has(row.storage) || typeof row.type !== 'string' || !row.type ||
                    ![undefined, 0, 1, false, true, '0', '1'].includes(row.disable) ||
                    typeof row.digest !== 'string' || !/^[a-f0-9]{40,64}$/.test(row.digest) ||
                    row.digest !== config[0].digest || !this.configuredNodes(row)) { return null; }
                ids.add(row.storage);
                const assigned = row.nodes ? row.nodes.split(',').sort() : null;
                for (const node of assigned || []) {
                    if (!members.has(node)) { members.set(node, 'missing'); }
                }
                stores.push({id: row.storage, type: row.type, assigned, digest: row.digest,
                    disabled: Boolean(Number(row.disable)), paths: ['pvetk-nvme-rdma', 'pvetk-iser', 'nvmeof', 'iscsi'].includes(row.type)});
            }
            if (members.size > 64 || stores.length * members.size > 4096) { return null; }
            if (advise) { this.findAliases(config, stores, members); }
            stores.sort((a, b) => a.id.localeCompare(b.id));
            return {stores, nodes: Array.from(members).sort(([a], [b]) => a.localeCompare(b))};
        },

        // Index once per answer. Duplicate storage status rows are ambiguous.
        comparisonIndex: function (reply, paths) {
            const index = new Map();
            if (reply.error) { return reply; }
            for (const row of reply.rows) {
                if (typeof row?.storage !== 'string' || (!paths && typeof row.node !== 'string')) {
                    return {error: pvetkGettext('Invalid server response')};
                }
                const key = paths ? row.storage : row.node + '/' + row.storage;
                if (!index.has(key)) { index.set(key, []); }
                index.get(key).push(row);
            }
            return {index};
        },

        // Entries are ordered by WWID on the server. Never sort them by
        // NSID, LUN or size: a swap would otherwise disappear.
        volumeLayout: function (store, paths, volumes) {
            const items = paths[0].layout;
            if (!Array.isArray(items) || items.length !== volumes || volumes > 256 ||
                paths.slice(1).some(p => p.layout !== undefined)) { return {}; }
            const scsi = ['iscsi', 'pvetk-iser'].includes(store.type);
            const addresses = [], sizes = [], blocks = [], preview = [];
            const validBlock = n => Number.isSafeInteger(n) && n >= 512 && n <= 8388608 && !(n & (n - 1));
            for (const item of items) {
                if (!item || typeof item !== 'object' || Array.isArray(item)) { return {}; }
                const {address, sectors, logical, physical} = item;
                const label = scsi ? 'LUN' : 'NSID';
                const validId = Number.isSafeInteger(address) &&
                    (scsi ? address >= 0 : address > 0 && address < 4294967295);
                if (validId) { addresses.push(address); }
                const line = [label + ' ' + (validId ? address : '?')];
                if (typeof sectors === 'string' && /^[1-9][0-9]{0,16}$/.test(sectors) &&
                    validBlock(logical) && validBlock(physical) && physical >= logical &&
                    BigInt(sectors) % BigInt(logical / 512) === BigInt(0)) {
                    sizes.push(sectors);
                    blocks.push([logical, physical]);
                    line.push(window.PVEToolkit.formatBytes(Number(sectors) * 512), logical + '/' + physical + ' B');
                } else { line.push(pvetkGettext('Block geometry is unavailable')); }
                if (preview.length < 4) { preview.push(line.join(' · ')); }
            }
            if (volumes > 4) { preview.push('+' + (volumes - 4)); }
            return {preview: preview.join(' | '),
                addresses: new Set(addresses).size === volumes ? JSON.stringify(addresses) : null,
                sizes: sizes.length === volumes ? JSON.stringify(sizes) : null,
                blocks: blocks.length === volumes ? JSON.stringify(blocks) : null};
        },

        // Never use 'differs' from the last publication. All path rows for
        // this storage must refer to a single fresh observation.
        comparisonPaths: function (store, paths) {
            const bad = {value: pvetkGettext('Unknown'), level: 'warning'};
            if (paths.length === 1 && paths[0].observation) {
                const value = paths[0].observation === 'disabled' ? pvetkGettext('Disabled') :
                    paths[0].observation === 'empty' ? pvetkGettext('Not connected') : pvetkGettext('Unknown');
                return {value, level: 'warning'};
            }
            if (!this.validSanRows('toolkit_paths', paths) || paths.some(p => p.observation)) { return bad; }
            const counts = this.pathCounts(paths).get(store.id);
            if (!counts || counts.invalid) { return bad; }
            const label = store.type === 'iscsi' ? pvetkGettext('Sessions') : pvetkGettext('Connected Paths');
            const value = label + ': ' + counts.live + ' / ' + paths.length;
            const coverage = {live: counts.live, total: paths.length};
            if (!counts.live) { return {value, level: 'error', ...coverage}; }
            const {wwid_set: fingerprint, volumes} = paths[0];
            if (paths.some(p => p.wwid_set !== fingerprint || p.volumes !== volumes)) { return bad; }
            if (volumes === 0) {
                return {value: value + ' · ' + pvetkGettext('No volumes'), volumes, ...coverage, level: 'warning'};
            }
            if (!Number.isSafeInteger(volumes) || volumes < 1 || volumes > 4096 ||
                typeof fingerprint !== 'string' || !/^[a-f0-9]{64}$/.test(fingerprint)) {
                return {value, ...coverage, level: 'warning'};
            }
            const layout = this.volumeLayout(store, paths, volumes);
            const complete = layout.addresses && layout.blocks && counts.live === paths.length;
            const health = Array.isArray(paths[0].layout) && paths[0].layout.some(item => item?.access) &&
                window.PVEToolkit.sanPaths?.inspect(store, paths);
            const kernelRisk = health && health.level !== 'neutral' ? health.level : null;
            return {value: value + (layout.preview ? ' · ' + layout.preview : ''), fingerprint, kernelRisk,
                ...layout, ...coverage, volumes, level: kernelRisk || (complete ? 'good' : 'warning')};
        },

        // Keep the native capacity reading independent of the Toolkit node
        // response. Registration does not prove that a backend is reachable.
        poolObservation: function (store, node, resources) {
            const rows = resources?.index?.get(node + '/' + store.id);
            if (!rows) { return {value: resources?.error || pvetkGettext('Not seen'), level: 'warning'}; }
            const item = rows[0];
            if (rows.length !== 1 || item.plugintype !== store.type || item.status !== 'available') {
                return {value: pvetkGettext('Unknown'), level: 'warning'};
            }
            const usage = this.storageUsage({type: store.type, total: item.maxdisk, used: item.disk});
            const value = pvetkGettext('Available') + (usage.text ? ' · ' + usage.text : '');
            return {value, level: usage.level, pressure: ['warning', 'error'].includes(usage.level) && item.maxdisk > 0 &&
                Number.isSafeInteger(item.disk) && item.disk >= 0 && item.disk <= item.maxdisk && Number.isSafeInteger(item.maxdisk)};
        },

        comparisonNode: function (store, node, status, resources, reports) {
            if (store.assigned && !store.assigned.includes(node)) {
                return {value: pvetkGettext('Not configured'), level: 'neutral', skip: true};
            }
            if (store.disabled) { return {value: pvetkGettext('Disabled'), level: 'neutral', skip: true}; }
            if (status !== 'online') {
                const value = status === 'offline' ? pvetkGettext('Node is offline') :
                    status === 'missing' ? pvetkGettext('Not seen') : pvetkGettext('Node status is unknown');
                return {value, level: 'warning', unreachable: true};
            }
            const reply = reports.get(node);
            const rows = reply?.index?.get(store.id);
            let problem = null, missing = false;
            if (!rows?.length) { problem = reply?.error || pvetkGettext('Not seen'); }
            else if (rows.some(r => r.config_digest !== store.digest)) { problem = pvetkGettext('Stale'); }
            else if (rows.length === 1 && rows[0].type === store.type && rows[0].plugin === 'missing') {
                problem = pvetkGettext('Missing');
                missing = true;
            } else if ((!store.paths && rows.length !== 1) ||
                rows.some(r => r.type !== store.type || r.plugin !== 'registered')) {
                problem = pvetkGettext('Not verified');
            }
            const plugin = pvetkGettext('Plugin') + ': ' + (problem || pvetkGettext('Available'));
            if (store.paths) {
                if (problem) { return {value: problem, level: 'warning', plugin, missing}; }
                return {...this.comparisonPaths(store, rows), plugin};
            }
            const pool = this.poolObservation(store, node, resources);
            if (problem && pool.level !== 'error') { pool.level = 'warning'; }
            return {...pool, plugin, missing};
        },

        // Compare address and geometry only between identical WWID sets.
        // A missing third node must not hide a proven pairwise mismatch.
        identityResult: function (item, expected) {
            const known = expected.filter(peer => peer.fingerprint);
            const complete = known.length >= 2 && known.length === expected.length &&
                known.every(peer => peer.volumes === item.volumes);
            const others = item.fingerprint ? known.filter(p => p.fingerprint !== item.fingerprint) : [];
            if (others.length) {
                const names = others.map(peer => peer.node).join(', ');
                return {content: pvetkGettext('Other volumes are seen on') + ': ' + names, level: 'error'};
            }
            const unverified = pvetkGettext('Not verified'), ok = pvetkGettext('OK');
            const lines = ['WWID · ' + (complete ? ok : unverified)];
            let level = item.level;
            if (item.fingerprint) {
                const labels = {addresses: pvetkGettext('Namespace / LUN'), sizes: pvetkGettext('Size'),
                    blocks: pvetkGettext('Block / Format')};
                for (const [key, label] of Object.entries(labels)) {
                    const different = known.filter(peer => item.volumes === peer.volumes &&
                        item[key] && peer[key] && item[key] !== peer[key]);
                    if (different.length) {
                        level = 'error';
                        lines.push(pvetkGettext('{0} differs across cluster nodes').replace('{0}', label) +
                            ': ' + different.map(p => p.node).join(', '));
                    } else {
                        lines.push(label + ' · ' + (complete && known.every(p => p[key]) ? ok : unverified));
                    }
                }
            }
            return {content: lines.join(' · '), level};
        },

        // Compare only literal, nonempty backend keys on the same assigned node.
        // Keep endpoints and paths local. The scope retains only visible peer IDs.
        findAliases: function (config, stores, members) {
            const fields = new Map([
                ['dir', ['path']], ['btrfs', ['path']], ['lvm', ['vgname']],
                ['lvmthin', ['vgname', 'thinpool']], ['zfspool', ['pool']],
                ['nfs', ['server', 'export']], ['cifs', ['server', 'share', 'subdir']],
                ['pbs', ['server', 'port', 'datastore', 'namespace']],
                ['nvmeof', ['subsysnqn']], ['pvetk-nvme-rdma', ['subsysnqn']],
                ['iscsi', ['target']], ['pvetk-iser', ['target']],
            ]);
            const groups = new Map();
            config.forEach((row, i) => {
                const keys = fields.get(row.type), store = stores[i];
                if (!keys || store.disabled) { return; }
                const parts = keys.map(k => row[k] ?? ({port: 8007, namespace: '/', subdir: '/'})[k]);
                if (parts.some(v => !['string', 'number'].includes(typeof v) || !String(v).trim() ||
                    String(v).length > 1024)) { return; }
                const family = ({'pvetk-iser': 'iscsi', 'pvetk-nvme-rdma': 'nvmeof'})[row.type] || row.type;
                const key = JSON.stringify([family, ...parts.map(String)]);
                if (!groups.has(key)) { groups.set(key, new Map()); }
                for (const node of store.assigned || Array.from(members.keys()).sort()) {
                    const nodes = groups.get(key);
                    if (!nodes.has(node)) { nodes.set(node, []); }
                    nodes.get(node).push(store);
                }
            });
            for (const nodes of groups.values()) {
                for (const [node, peers] of nodes) {
                    if (peers.length < 2) { continue; }
                    const ids = peers.map(peer => peer.id).sort();
                    for (const peer of peers) {
                        peer.aliases = peer.aliases || Object.create(null);
                        peer.aliases[node] = ids[0] === peer.id ? ids[1] : ids[0];
                    }
                }
            }
        },

        // Derive recommendations from typed evidence, never from translated text.
        advice: function (store, item, level, expected) {
            const notes = [];
            const alias = store.aliases?.[item.node];
            if (typeof alias === 'string') {
                notes.push(pvetkGettext('Same backend settings as {0}. Check ownership before allocating space.')
                    .replace('{0}', alias));
            }
            if (item.unreachable) {
                notes.push(pvetkGettext('Assigned node unavailable. Check cluster membership before moving guests.'));
            }
            if (item.missing) {
                notes.push(pvetkGettext('Plugin missing. Check package versions on this node before migration.'));
            }
            if (item.pressure) {
                notes.push(pvetkGettext('Space is low. Review growth and free space before allocating disks.'));
            }
            if (item.kernelRisk) {
                notes.push(pvetkGettext('Review multipath details'));
            }
            if (item.live === 0) {
                notes.push(pvetkGettext('No live path. Check connectivity before using this target.'));
            } else if (store.paths && level === 'error' && item.kernelRisk !== 'error') {
                notes.push(pvetkGettext('Volume mismatch. Check target mappings before migration.'));
            }
            if (item.volumes === 0) {
                notes.push(pvetkGettext('Connected but no volumes. Check target exports and access rules.'));
            }
            if (item.live > 0 && (item.live < item.total || item.live === 1)) {
                notes.push(pvetkGettext('Path redundancy is at risk. Check independent network paths.'));
            }
            if (store.paths && item.fingerprint && (expected.length < 2 || expected.some(p =>
                !p.fingerprint || !p.addresses || !p.blocks || p.volumes !== item.volumes))) {
                notes.push(pvetkGettext('Peer layout is unverified. Check volume identity on each assigned node.'));
            }
            if (!notes.length && level !== 'good') {
                notes.push(pvetkGettext('Incomplete evidence. Check permissions and refresh before making changes.'));
            }
            return notes;
        },

        comparisonRows: function (store, nodes, resources, reports, offset, advise) {
            const observations = nodes.map(([node, status]) =>
                ({node, ...this.comparisonNode(store, node, status, resources, reports)}));
            const expected = observations.filter(row => !row.skip);
            return (advise ? expected : observations).map((item, i) => {
                const {level, content} = store.paths && !item.skip ? this.identityResult(item, expected) :
                    {level: item.level, content: '—'};
                if (advise) {
                    const notes = this.advice(store, item, level, expected);
                    if (!notes.length) { return null; }
                    const severity = level === 'error' ? level : 'warning';
                    const evidence = [item.value, item.plugin, content].filter(v => v && v !== '—');
                    return {id: 'advice:' + store.id + ':' + item.node, order: offset + i, section: store.id + ' · ' + item.node,
                        group: this.stateLabel(severity, 'storage_status'), level: severity,
                        state: this.stateLabel(severity, 'storage_status'), value: evidence.join(' · '),
                        content: notes.join(' ')};
                }
                return {id: 'compare:' + (offset + i), order: offset + i, section: item.node,
                    group: pvetkGettext('Storage') + ': ' + store.id + ' · ' + store.type,
                    state: this.stateLabel(level, 'storage_status'), level, value: item.value,
                    content: item.plugin ? [item.plugin, content].filter(v => v !== '—').join(' · ') : content};
            }).filter(Boolean);
        },

        advisorSummary: function (rows) {
            rows.sort((a, b) => Number(b.level === 'error') - Number(a.level === 'error'));
            rows.forEach((row, i) => { row.order = i + 1; });
            rows.unshift({id: 'advisor', order: 0, group: pvetkGettext('Configuration advisor'),
                section: pvetkGettext('Visible storage configurations'), state: pvetkGettext('Partial'),
                level: 'neutral', value: pvetkGettext('Findings') + ': ' + rows.length,
                content: pvetkGettext('Use Open native Storage to review settings. This check cannot confirm safe migration or removal.')});
        },

        // Re-read both sides of the scope after the live reads. An ACL
        // change, migration of the target or offline transition voids the batch.
        readScope: function (run, done) {
            run.core.mapLimit(['/storage', '/nodes'], (url, next) => this.comparisonGet(url, next),
                ([config, nodes]) => {
                    if (config.error || nodes.error) { run.stop(config.error || nodes.error); return; }
                    const scope = this.comparisonScope(config.rows, nodes.rows, run.advise);
                    if (!scope) { run.stop(pvetkGettext('Invalid server response')); return; }
                    if (run.paths) {
                        scope.stores = scope.stores.filter(store => store.paths && !store.disabled &&
                            (!store.assigned || store.assigned.includes(run.node)));
                        scope.nodes = scope.nodes.filter(([name]) => name === run.node);
                    }
                    done(scope);
                }, run.alive);
        },

        multipathRows: function (run, stores, reply) {
            const rows = [];
            const add = (group, section, value, content, level) => {
                rows.push({id: 'paths:' + rows.length, order: rows.length, group, section, value, content,
                    level, state: this.stateLabel(level, 'storage_status')});
            };
            const note = pvetkGettext('Path states do not establish independent routes or successful I/O.');
            add(pvetkGettext('Multipath'), run.node, pvetkGettext('Partial'), note, 'neutral');
            for (const store of stores) {
                const report = run.core.sanPaths.inspect(store, reply?.index?.get(store.id));
                const group = store.id + ' · ' + store.type;
                const kind = ['iscsi', 'pvetk-iser'].includes(store.type) ? 'DM / ALUA' : 'NVMe / ANA';
                const detail = !report.devices.length ? pvetkGettext('Kernel path state not verified') : note;
                const details = [...report.devices, ...(report.timeouts || [])];
                if (rows.length + details.length >= 4096) {
                    add(group, kind, pvetkGettext('Partial'), pvetkGettext('Display limit reached'), 'warning');
                    break;
                }
                add(group, kind, reply?.error || report.value, detail, report.level);
                for (const device of details) {
                    add(group, device.label, device.value, device.note, device.level);
                }
            }
            return rows;
        },

        collectNodes: function (run, scope) {
            const {stores, nodes} = scope;
            const targets = nodes.filter(([node, status]) => status === 'online' &&
                stores.some(s => !s.disabled && (!s.assigned || s.assigned.includes(node))));
            const jobs = targets.map(([node]) => [node, '/nodes/' + encodeURIComponent(node) +
                '/toolkit/storage-paths?compare=1']);
            if (stores.some(s => !s.paths && !s.disabled)) { jobs.push([null, '/cluster/resources?type=storage']); }
            const reports = new Map();
            let progress = 0;
            run.core.mapLimit(jobs, ([node, url], next) => this.comparisonGet(url, result => {
                if (!run.alive()) { return; }
                reports.set(node, this.comparisonIndex(result, node !== null));
                run.row.set({value: pvetkGettext('Progress') + ': ' + (++progress) + ' / ' + jobs.length});
                next(true);
            }), () => this.readScope(run, latest => {
                if (this.nodename !== run.node || JSON.stringify(latest) !== JSON.stringify(scope)) {
                    run.stop(pvetkGettext('Stale snapshot. Refresh to verify current state.'));
                    return;
                }
                if (run.paths) {
                    const rows = this.multipathRows(run, stores, reports.get(run.node));
                    this.cancelComparison();
                    this.getStore().loadData(rows);
                    return;
                }
                const rows = [];
                for (const store of stores) {
                    rows.push(...this.comparisonRows(store, nodes, reports.get(null), reports, rows.length, run.advise));
                }
                if (run.advise) { this.advisorSummary(rows); }
                this.cancelComparison();
                this.getStore().loadData(rows);
            }), run.alive);
        },

        cancelComparison: function () {
            if (!this.comparison) { return; }
            window.clearTimeout(this.comparison.timer);
            this.comparison = null;
        },

        compareNodes: function (advise = false, paths = false) {
            if (this.destroyed || this.destroying || this.comparison) { return; }
            this.cancelGuestRead();
            this.sanGeneration = (this.sanGeneration || 0) + 1;
            const core = window.PVEToolkit, store = this.getStore();
            this.shown = this.shown || core.staleTimer(this, () => this.markStale());
            this.shown(true);
            const title = paths ? pvetkGettext('Multipath') :
                advise ? pvetkGettext('Configuration advisor') : pvetkGettext('All nodes');
            store.loadData([{id: 'compare', group: title, order: 0, content: '—',
                section: pvetkGettext('Storage'), state: pvetkGettext('Loading...'), value: '—'}]);
            const run = {core, advise, paths, node: this.nodename, row: store.getById('compare')};
            this.comparison = run;
            run.alive = () => this.comparison === run && !this.destroyed && !this.destroying;
            run.stop = value => {
                if (!run.alive()) { return; }
                this.cancelComparison();
                run.row.set({state: pvetkGettext('Unavailable'), level: 'warning', value});
            };
            if (!core.mapLimit || !core.nodeRequest || (paths && !core.sanPaths)) { run.stop(pvetkGettext('Not available')); return; }
            run.timer = window.setTimeout(() => run.stop(pvetkGettext('Timed out')), 45000);
            this.readScope(run, scope => {
                if (!scope.stores.length) { run.stop(pvetkGettext('No observations available.')); return; }
                if (paths && scope.nodes[0]?.[1] !== 'online') { run.stop(pvetkGettext('Not verified')); return; }
                this.collectNodes(run, scope);
            });
        },

        // Project only the guest identity and state reported for this node.
        // A duplicate VMID can indicate a move, so reject an ambiguous list.
        nodeGuests: function (data) {
            if (!Array.isArray(data) || data.length > 100000) { return null; }
            const seen = new Set(), guests = new Map();
            for (const item of data) {
                if (!item || !['qemu', 'lxc'].includes(item.type) ||
                    typeof item.node !== 'string' || !item.node ||
                    !['string', 'number'].includes(typeof item.vmid) ||
                    !/^[1-9][0-9]{2,8}$/.test(String(item.vmid))) { return null; }
                const vmid = Number(item.vmid);
                if (seen.has(vmid)) { return null; }
                seen.add(vmid);
                if (item.node === this.nodename) {
                    guests.set(vmid, {vmid, type: item.type, status: item.status});
                }
            }
            return guests;
        },

        // Never retain the configuration, backing paths, options, or a hidden
        // storage ID. An unused slot is still a configuration reference.
        guestDisks: function (type, config, visible) {
            if (!config || typeof config !== 'object' || Array.isArray(config)) { return null; }
            const keys = Object.keys(config);
            if (!keys.length || keys.length > 1024) { return null; }
            const qemu = type === 'qemu';
            const slots = qemu ? /^(?:(?:ide|scsi|virtio|sata|unused)[0-9]{1,3}|efidisk0|tpmstate0|vmstate|cdrom)$/ :
                /^(?:rootfs|(?:mp|unused)[0-9]{1,3})$/;
            const disks = new Map();
            for (const key of keys) {
                if (!slots.test(key)) { continue; }
                const value = config[key];
                if (typeof value !== 'string' || !value || value.length > 8192) { return null; }
                const prefix = qemu ? 'file=' : 'volume=';
                const parts = value.split(',');
                const files = parts.filter(part => part.startsWith(prefix) || !/^[a-zA-Z0-9_-]+=/.test(part));
                if (files.length !== 1) { return null; }
                const volume = files[0].startsWith(prefix) ? files[0].slice(prefix.length) : files[0];
                const match = /^([A-Za-z][A-Za-z0-9_.-]*):.+$/.exec(volume);
                if (!match || !visible.has(match[1])) { continue; }
                if (!disks.has(match[1])) { disks.set(match[1], []); }
                disks.get(match[1]).push(key);
            }
            return disks;
        },

        // A reference describes a configured slot, not proof of active I/O.
        guestRows: function (answers, current, group) {
            const rows = [], counts = new Map();
            let inspected = 0;
            for (const {guest, disks, error} of answers) {
                const now = current.get(guest.vmid);
                if (!now || now.type !== guest.type || !disks) {
                    const reason = error || pvetkGettext('Unknown');
                    counts.set(reason, (counts.get(reason) || 0) + 1);
                    continue;
                }
                inspected++;
                const status = now.status === 'running' ? pvetkGettext('Running') :
                    now.status === 'stopped' ? pvetkGettext('Stopped') : pvetkGettext('Unknown');
                const label = now.type === 'qemu' ? pvetkGettext('VM') : 'CT';
                for (const [storage, slots] of disks) {
                    rows.push({section: pvetkGettext('Storage') + ': ' + storage, group,
                        state: pvetkGettext('Observed'), level: 'neutral',
                        value: label + ' ' + now.vmid + ' · ' + status, content: slots.sort().join(', ')});
                }
            }
            rows.sort((a, b) => a.section.localeCompare(b.section));
            rows.forEach((row, index) => { row.id = 'guest:' + index; row.order = -200000 + index; });
            const issues = Array.from(counts, ([reason, count]) => reason + ': ' + count);
            return {rows, inspected, issues};
        },

        readGuest: function (guest, visible, done) {
            const core = window.PVEToolkit;
            const base = '/nodes/' + encodeURIComponent(this.nodename) + '/' + guest.type + '/';
            core.nodeRequest({url: base + guest.vmid + '/config?current=1', method: 'GET', timeout: 8000,
                success: response => done({guest, disks: this.guestDisks(guest.type, response.result?.data, visible)}),
                failure: response => {
                    const reason = core.failure(response).reason;
                    const error = reason === 'forbidden' ? pvetkGettext('No permission') :
                        reason === 'timeout' ? pvetkGettext('Timed out') : pvetkGettext('No answer');
                    done({guest, error});
                },
            });
        },

        dependencyRows: function (data) {
            const guest = data.guest, group = pvetkGettext('Disk dependencies');
            const type = guest.type === 'qemu' ? 'VM' : 'CT';
            const status = guest.status === 'running' ? pvetkGettext('Running') :
                guest.status === 'stopped' ? pvetkGettext('Stopped') : pvetkGettext('Unknown');
            const unknown = pvetkGettext('Not verified');
            const snapshots = data.snapshots === undefined ? unknown : data.inspected + ' / ' + data.snapshots;
            const value = pvetkGettext('Pending changes') + ': ' + (data.pending ?? unknown) +
                ' · ' + pvetkGettext('Snapshots') + ': ' + snapshots;
            const rows = [{id: 'trace', order: -3, group, section: type + ' ' + guest.vmid + ' · ' + status,
                level: 'warning', state: pvetkGettext('Partial'), value,
                content: pvetkGettext('Configuration references only. Other consumers may exist.')}];
            for (const item of data.rows) {
                rows.push({id: 'trace:' + rows.length, order: rows.length, group: item.section,
                    section: item.slot, level: item.verified ? 'neutral' : 'warning',
                    state: item.verified ? pvetkGettext('Observed') : unknown,
                    value: item.storage, content: item.backend});
            }
            data.services?.forEach((service, index) => {
                rows.push({id: 'service:' + index, order: index - 2, group: pvetkGettext('Guest services'),
                    section: service.key, level: service.warning ? 'warning' : 'neutral',
                    state: service.warning ? pvetkGettext('Review') : pvetkGettext('Observed'),
                    value: service.value, content: service.note});
            });
            return rows;
        },

        traceGuest: function (vmid) {
            if (this.destroyed || this.destroying) { return; }
            const core = window.PVEToolkit, node = this.nodename;
            this.cancelGuestRead();
            this.cancelComparison();
            const generation = this.sanGeneration = (this.sanGeneration || 0) + 1;
            this.shown = this.shown || core.staleTimer(this, () => this.markStale());
            this.shown(false);
            const message = (state, value) => this.getStore().loadData([{id: 'trace', order: 0,
                group: pvetkGettext('Disk dependencies'), section: pvetkGettext('Guests'),
                state, value, content: '—', level: 'neutral'}]);
            if (!core.guestStorage) {
                message(pvetkGettext('Unavailable'), pvetkGettext('Not verified'));
                return;
            }
            message(pvetkGettext('Loading...'), '—');
            this.stopTrace = core.guestStorage.read(node, vmid, (data, error) => {
                if (this.destroyed || this.destroying || generation !== this.sanGeneration || node !== this.nodename) {
                    return;
                }
                if (!data) { message(pvetkGettext('Unavailable'), error); return; }
                this.getStore().loadData(this.dependencyRows(data));
                this.shown(true);
            });
        },

        cancelGuestRead: function () {
            this.stopTrace?.();
            this.stopTrace = null;
            if (!this.guestRead) { return; }
            window.clearTimeout(this.guestRead.timer);
            this.guestRead = null;
        },

        // Bound the batch separately from the timeout of a single GET.
        // Recheck membership before publishing any IDs after a migration or ACL change.
        inspectGuests: function (visible, group) {
            const core = window.PVEToolkit, row = this.getStore().getById('guests');
            const run = {node: this.nodename};
            this.guestRead = run;
            const alive = () => this.guestRead === run && !this.destroyed && !this.destroying &&
                this.nodename === run.node;
            const stop = value => {
                if (!alive()) { return; }
                this.cancelGuestRead();
                row.set({state: pvetkGettext('Unavailable'), level: 'warning', value});
            };
            if (!visible.size || !core.mapLimit || !core.nodeRequest) {
                stop(pvetkGettext('Not inspected'));
                return;
            }
            run.timer = window.setTimeout(() => stop(pvetkGettext('Timed out')), 45000);
            const list = callback => core.requestOnce({
                url: '/cluster/resources?type=vm', method: 'GET', timeout: 10000,
                failure: response => stop(this.failureReport(response).value),
                success: response => {
                    if (!alive()) { return; }
                    const guests = this.nodeGuests(response.result?.data);
                    if (!guests) { stop(pvetkGettext('Invalid server response')); return; }
                    callback(guests);
                },
            });
            list(guests => {
                const batch = Array.from(guests.values()).sort((a, b) => a.vmid - b.vmid).slice(0, 128);
                let progress = 0;
                core.mapLimit(batch, (guest, done) => this.readGuest(guest, visible, result => {
                    if (!alive()) { return; }
                    row.set({value: pvetkGettext('Progress') + ': ' + (++progress) + ' / ' + batch.length});
                    done(result);
                }), answers => {
                    const show = current => this.showGuests(row, group, guests, answers, current);
                    if (answers.length) { list(show); } else { show(guests); }
                }, alive);
            });
        },

        showGuests: function (row, group, guests, answers, current) {
            this.cancelGuestRead();
            const {rows, inspected, issues} = this.guestRows(answers, current, group);
            if (answers.length < guests.size) {
                issues.push(pvetkGettext('Not inspected') + ': ' + (guests.size - answers.length));
            }
            if (current.size !== guests.size || Array.from(guests.values()).some(
                guest => current.get(guest.vmid)?.type !== guest.type)) {
                issues.push(pvetkGettext('Stale snapshot. Refresh to verify current state.'));
            }
            const text = [pvetkGettext('Inspected') + ': ' + inspected + ' / ' + guests.size, ...issues];
            if (!rows.length) { text.push(pvetkGettext('No observations available.')); }
            // Even a successful read is scoped to visible guests, not all dependencies.
            row.set({state: pvetkGettext('Partial'), value: text.join(' · '),
                level: issues.length ? 'warning' : 'neutral'});
            if (rows.length) { this.getStore().add(rows); }
        },

        // The values stay, but their state is no longer known.
        markStale: function () {
            if (this.getStore().getById('trace')) {
                this.getStore().loadData([{id: 'trace', order: 0, group: pvetkGettext('Disk dependencies'),
                    section: pvetkGettext('Guests'), state: pvetkGettext('Stale'),
                    value: window.PVEToolkit.staleText(), content: '—', level: 'neutral'}]);
                return;
            }
            this.getStore().each(row => {
                if (row.get('level')) { row.set({state: pvetkGettext('Stale'), level: 'neutral'}); }
            });
        },

        showObservation: function (route, order, data, failure, group) {
            const row = this.getStore().getById(route[0]);
            if (!row) { return; }
            let result = failure ? null : this.summarize(route, data);
            let details = [];
            if (result !== null && ['plugins', 'storage_config', 'storage_status'].includes(route[0])) {
                details = this.inventoryDetails(route[0], data, order);
                if (details === null) { result = null; }
            }
            if (result !== null && ['nvmeof', 'iscsi'].includes(route[0])) {
                details = this.nativeTargets(route[0], data, order);
            }
            if (result !== null && route[0] === 'toolkit_paths') {
                details = this.pathDetails(data, order);
            }
            if (group && route[0] === 'storage_config') {
                const visible = new Set(result === null ? [] : data.map(item => item.storage));
                this.inspectGuests(visible, group);
            }
            if (result === null) {
                const report = failure || {value: '—', level: 'neutral'};
                row.set({state: pvetkGettext('Unavailable'), value: report.value, level: report.level});
                return;
            }
            const connections = this.connectionSummary(route[0], data);
            const level = details.some(detail => detail.level === 'error') ? 'error' :
                details.some(detail => detail.level === 'warning') && connections.level !== 'error' ?
                    'warning' : connections.level;
            // Local receipt time, not a claim about the age of PVE's underlying sample.
            const updated = route[0] === 'storage_status' ?
                ' · ' + pvetkGettext('Updated') + ': ' + new Date().toISOString() : '';
            row.set({state: this.stateLabel(level, route[0]), level: level,
                value: result + (connections.text ? ' · ' + connections.text : '') + updated});
            if (details.length) { this.getStore().add(details); }
        },

        refreshSan: function (includeGuests = false) {
            const me = this;
            if (me.destroyed || me.destroying) { return; }
            if (includeGuests && me.guestRead && me.guestRead.node === me.nodename) { return; }
            me.cancelComparison();
            me.cancelGuestRead();
            const node = me.nodename;
            const generation = (me.sanGeneration || 0) + 1;
            me.sanGeneration = generation;
            if (!/^[A-Za-z0-9][A-Za-z0-9-]{0,62}$/.test(me.nodename || '')) {
                me.getStore().removeAll();
                return;
            }
            const routes = me.routes();
            me.shown = me.shown || window.PVEToolkit.staleTimer(me, () => me.markStale());
            me.shown(true);
            const initial = routes.map((route, index) => ({
                id: route[0], section: route[1], state: pvetkGettext('Loading...'), value: '—',
                group: me.inventoryGroup(route[0]), order: index * 10000, content: '—',
            }));
            const group = pvetkGettext('Guests') + ' · ' + me.nodename;
            if (includeGuests) {
                initial.unshift({id: 'guests', section: pvetkGettext('Configuration') + ' · ' + pvetkGettext('Current'),
                    group, order: -200001, content: 'VM / CT', state: pvetkGettext('Loading...'), value: '—'});
            }
            me.getStore().loadData(initial);
            routes.forEach((route, index) => {
                let completed = false;
                const update = (data, failure) => {
                    if (completed || me.destroyed || me.destroying || node !== me.nodename ||
                        generation !== me.sanGeneration) { return; }
                    completed = true;
                    me.showObservation(route, index * 10000, data, failure, includeGuests ? group : null);
                };
                window.PVEToolkit.requestOnce({url: route[2], method: 'GET', timeout: 15000,
                    success: response => update(response.result && response.result.data, null),
                    failure: response => update(null, me.failureReport(response)),
                });
            });
        },

        // Follow the native workspace navigation pattern; never open a custom editor.
        nativeStorageAccess: function () {
            const caps = Ext.state?.Manager?.get('GuiCap') || {};
            return !!(caps.storage?.['Datastore.Allocate'] || caps.dc?.['Sys.Audit']);
        },

        openNativeStorage: function () {
            if (this.destroyed || this.destroying || !this.nativeStorageAccess()) { return false; }
            const workspace = this.up('pveStdWorkspace');
            const provider = Ext.state.Manager.getProvider();
            if (!workspace || typeof workspace.selectById !== 'function' ||
                !provider || typeof provider.set !== 'function') { return false; }
            provider.set('dctab', {value: 'storage'}, true);
            workspace.selectById('root');
            return true;
        },

        initComponent: function () {
            const me = this;
            Ext.apply(me, {
                store: Ext.create('Ext.data.Store', {
                    fields: ['id', 'section', 'state', 'level', 'value', 'group', 'order', 'content'],
                    // Keep the SAN group first, where a problem is seen at once.
                    grouper: {property: 'group', sortProperty: 'order'},
                    sorters: [{property: 'order', direction: 'ASC'}],
                }),
                features: [{ftype: 'grouping', groupHeaderTpl: '{name:htmlEncode}',
                    startCollapsed: false, enableGroupingMenu: false}],
                viewConfig: {emptyText: pvetkGettext('No observations available.'),
                    deferEmptyText: false, enableTextSelection: true,
                    // Rows are filled by requests, not edited: no red corners.
                    markDirty: false,
                    getRowClass: record => me.rowClass(record)},
                // Long state lists wrap instead of being cut off.
                columns: {defaults: {cellWrap: true}, items: [
                    {text: pvetkGettext('Observation'), dataIndex: 'section', flex: 2, renderer: Ext.String.htmlEncode},
                    // Wide enough for the longest status word in Russian.
                    {text: pvetkGettext('Status'), dataIndex: 'state', flex: 1, minWidth: 140, renderer: Ext.String.htmlEncode},
                    {text: pvetkGettext('Observed value'), dataIndex: 'value', flex: 2, renderer: Ext.String.htmlEncode},
                    {text: pvetkGettext('Content'), dataIndex: 'content', flex: 2, renderer: Ext.String.htmlEncode},
                ]},
                tbar: {enableOverflow: true, items: [
                    {text: pvetkGettext('Refresh'), handler: () => me.refreshSan()},
                    {text: pvetkGettext('All nodes'), iconCls: 'fa fa-exchange',
                        tooltip: pvetkGettext('Node storage status'), handler: () => me.compareNodes()},
                    {text: pvetkGettext('Multipath'), iconCls: 'fa fa-random', handler: () => me.compareNodes(false, true)},
                    {text: pvetkGettext('Configuration advisor'), iconCls: 'fa fa-stethoscope',
                        handler: () => me.compareNodes(true)},
                    {text: pvetkGettext('Inspect visible guests'), iconCls: 'fa fa-search',
                        handler: () => me.refreshSan(true)},
                    {text: pvetkGettext('Disk dependencies'), iconCls: 'fa fa-link', handler: () => {
                        Ext.Msg.prompt(pvetkGettext('Disk dependencies'), pvetkGettext('VM or CT ID on this node'),
                            (action, input) => { if (action === 'ok') { me.traceGuest(input.trim()); } });
                    }},
                    {text: pvetkGettext('Open native Storage'), iconCls: 'fa fa-database',
                        disabled: !me.nativeStorageAccess(),
                        handler: () => me.openNativeStorage()},
                ]},
                // A component wraps the long note; a toolbar text would be cut off.
                bbar: [{xtype: 'component', flex: 1, html: pvetkGettext('Read-only inventory. Results depend on API permissions and the serving node. Missing entries do not prove absence. Manage storage, also NVMe/RDMA and iSER, in native Datacenter > Storage. Ownership and compatibility are not verified.')}],
                listeners: {afterrender: () => me.refreshSan(), beforedestroy: () => {
                    me.cancelGuestRead();
                    me.cancelComparison();
                }},
            });
            // This file runs in strict mode, where ExtJS callParent() fails.
            // Call the parent class directly instead.
            Ext.grid.Panel.prototype.initComponent.call(me);
        },
    });

    if (window.PVEToolkit) {
        window.PVEToolkit.registerModule({
            id: 'initiator', title: pvetkGettext('Storage inventory'), iconCls: 'fa fa-database', order: 10,
            description: 'Read-only native SAN observation. Use native PVE views for management.',
            ready: function () { return !!Ext.ClassManager.get('PVE.PVEToolkitStorage.NativeSan'); },
            makeConfig: function (node) { return {xtype: 'pveToolkitNativeSan', nodename: node}; },
        });
    }
}());
