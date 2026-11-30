"""
qemu_args.py - structured QEMU NVMe args model.

Central parser and renderer for all QEMU NVMe args.
All actions (create, add-extra, migrate, set-params, verify, repair, show)
must use this module instead of parsing the raw args string themselves.

Parse -> modify -> render pipeline:

    vm = VMArgs.parse(args_str)
    vm = vm.strip_legacy_lbads()
    vm = vm.normalize_drives(StorageParams.lvm())
    rendered = vm.render()
    changes = vm.diff(original)
"""

from __future__ import annotations

import re
import shlex
from copy import deepcopy
from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Spec splitting
# ---------------------------------------------------------------------------


def split_qemu_spec(spec: str) -> list[str]:
    """Split a QEMU comma-separated option spec, respecting backslash-escaped commas."""
    if not spec:
        return []
    parts: list[str] = []
    current = []
    i = 0
    while i < len(spec):
        ch = spec[i]
        if ch == '\\' and i + 1 < len(spec) and spec[i + 1] == ',':
            current.append('\\,')
            i += 2
        elif ch == ',':
            parts.append(''.join(current))
            current = []
            i += 1
        else:
            current.append(ch)
            i += 1
    if current:
        parts.append(''.join(current))
    return parts


def spec_to_dict(spec: str) -> tuple[list[str], dict[str, str]]:
    """Parse a QEMU spec into (ordered_keys, {key: value}).

    The first element may be a bare keyword (e.g. 'nvme', 'nvme-ns', 'nvme-ns').
    """
    parts = split_qemu_spec(spec)
    order: list[str] = []
    values: dict[str, str] = {}
    for p in parts:
        if '=' in p:
            k, v = p.split('=', 1)
            order.append(k)
            values[k] = v
        else:
            order.append(p)
            values[p] = ''
    return order, values


def unique_order(keys: list[str]) -> list[str]:
    """Return keys without duplicates while keeping the first occurrence."""
    result: list[str] = []
    seen: set[str] = set()
    for key in keys:
        if key in seen:
            continue
        seen.add(key)
        result.append(key)
    return result


def dict_to_spec(order: list[str], values: dict[str, str]) -> str:
    """Render ordered key/value pairs as a QEMU option spec."""
    parts = []
    for k in order:
        v = values.get(k, '')
        parts.append(f'{k}={v}' if v != '' else k)
    return ','.join(parts)


def normalize_eui64(value: str, *, qemu_input: bool = False) -> str:
    """Return EUI-64 as canonical 16-digit hexadecimal text.

    The public API accepts the conventional 16 hexadecimal digits, while QEMU's
    nvme-ns property is a UINT64. Existing QEMU args therefore normally contain
    a decimal integer. Legacy plugin builds emitted bare hexadecimal text, which
    QEMU rejects when A-F digits are present.
    """
    text = str(value or '').strip().lower()
    if not text:
        return ''
    try:
        if text.startswith('0x'):
            number = int(text, 16)
        elif qemu_input and text.isdigit():
            number = int(text, 10)
        elif re.fullmatch(r'[0-9a-f]{1,16}', text):
            number = int(text, 16)
        else:
            return text
    except ValueError:
        return text
    if number < 0 or number > 0xFFFFFFFFFFFFFFFF:
        return text
    return f'{number:016x}'


def render_eui64_uint64(value: str) -> str:
    """Render canonical EUI-64 as the decimal UINT64 expected by QEMU."""
    canonical = normalize_eui64(value)
    if not re.fullmatch(r'[0-9a-f]{16}', canonical):
        return value
    return str(int(canonical, 16))


# ---------------------------------------------------------------------------
# Storage drive params
# ---------------------------------------------------------------------------


@dataclass
class DriveParams:
    """QEMU -drive parameters for a given storage type."""
    if_: str = 'none'
    format: str = 'raw'
    cache: str = 'none'
    aio: str = 'native'

    def as_dict(self) -> dict[str, str]:
        """Return drive parameters as QEMU key/value pairs."""
        return {'if': self.if_, 'format': self.format,
                'cache': self.cache, 'aio': self.aio}

    @classmethod
    def lvm(cls) -> 'DriveParams':
        """Return defaults for LVM-backed raw volumes."""
        return cls(if_='none', format='raw', cache='none', aio='native')

    @classmethod
    def zfs(cls) -> 'DriveParams':
        """Return defaults for ZFS zvol-backed raw volumes."""
        return cls(if_='none', format='raw', cache='none', aio='io_uring')

    @classmethod
    def dir(cls, fmt: str = 'qcow2') -> 'DriveParams':
        """Return defaults for file-based storage."""
        return cls(if_='none', format=fmt, cache='writeback', aio='io_uring')

    @classmethod
    def for_file(cls, file_path: str) -> 'DriveParams':
        """Infer drive params from file path (fallback heuristic)."""
        if file_path.endswith('.qcow2') or file_path.endswith('.qed'):
            return cls.dir('qcow2')
        if file_path.endswith('.vmdk'):
            return cls.dir('vmdk')
        if '/zvol/' in file_path or 'zfs' in file_path.lower():
            return cls.zfs()
        return cls.lvm()


# ---------------------------------------------------------------------------
# Dataclasses for the three NVMe device types
# ---------------------------------------------------------------------------

MANAGED_DRIVE_KEYS = {'if', 'format', 'cache', 'aio'}


@dataclass
class DriveSpec:
    """Represents a single -drive ... entry."""
    id: str                          # e.g. 'nvm0'
    file: str                        # e.g. '/dev/<vg>/vm-<vmid>-disk-2'
    params: DriveParams = field(default_factory=DriveParams.lvm)
    extra: dict[str, str] = field(default_factory=dict)  # any non-managed keys

    @property
    def nvme_index(self) -> int | None:
        """Return the numeric suffix from the drive id."""
        m = re.search(r'[0-9]+$', self.id)
        return int(m.group()) if m else None

    def render(self) -> str:
        """Render this drive as a QEMU -drive spec."""
        kv: dict[str, str] = {'file': self.file}
        kv.update(self.params.as_dict())
        kv.update(self.extra)
        kv['id'] = self.id
        order = ['file', *self.managed_order(), *self.extra, 'id']
        return dict_to_spec(unique_order(order), kv)

    def managed_order(self) -> list[str]:
        """Return managed drive keys that carry a value.

        QEMU reads a bare 'format' token as format=on, so an unknown value must
        stay out of the rendered spec instead of becoming an invalid option.
        """
        values = self.params.as_dict()
        return [key for key in ('if', 'format', 'cache', 'aio') if values.get(key)]

    def is_complete(self) -> bool:
        """Returns True if if=none and format= are present (required for QEMU)."""
        return self.params.if_ == 'none' and bool(self.params.format)

    @classmethod
    def parse(cls, spec: str) -> 'DriveSpec':
        """Parse one QEMU -drive spec."""
        order, values = spec_to_dict(spec)
        drive_id = values.get('id', '')
        file_path = values.get('file', '')
        p = DriveParams(
            if_=values.get('if', 'none'),
            format=values.get('format', ''),
            cache=values.get('cache', 'none'),
            aio=values.get('aio', 'native'),
        )
        extra = {k: v for k, v in values.items()
                 if k not in MANAGED_DRIVE_KEYS and k not in ('file', 'id')}
        return cls(id=drive_id, file=file_path, params=p, extra=extra)


@dataclass
class NvmeController:
    """Represents a -device nvme,... entry."""
    id: str           # e.g. 'nvme0'
    serial: str = ''
    use_intel_id: bool = False
    ocp: bool = False
    extra: dict[str, str] = field(default_factory=dict)

    def render(self) -> str:
        """Render this controller as a QEMU -device spec."""
        kv: dict[str, str] = {}
        order = ['nvme', 'id', 'serial']
        kv['nvme'] = ''
        kv['id'] = self.id
        if self.serial:
            kv['serial'] = self.serial
        if self.use_intel_id:
            kv['use-intel-id'] = 'on'
            order.append('use-intel-id')
        if self.ocp:
            kv['ocp'] = 'on'
            order.append('ocp')
        for k, v in self.extra.items():
            kv[k] = v
            order.append(k)
        return dict_to_spec(unique_order(order), kv)

    @classmethod
    def parse(cls, spec: str) -> 'NvmeController':
        """Parse one QEMU NVMe controller spec."""
        order, values = spec_to_dict(spec)
        extra = {k: v for k, v in values.items()
                 if k not in ('nvme', 'id', 'serial', 'use-intel-id', 'ocp')}
        return cls(
            id=values.get('id', ''),
            serial=values.get('serial', ''),
            use_intel_id=values.get('use-intel-id', '') == 'on',
            ocp=values.get('ocp', '') == 'on',
            extra=extra,
        )


MANAGED_NS_KEYS = {'lbads', 'logical_block_size', 'physical_block_size'}


@dataclass
class NvmeNamespace:
    """Represents a -device nvme-ns,... entry."""
    drive: str          # e.g. 'nvm0'
    bus: str            # e.g. 'nvme0'
    nsid: str = '1'
    uuid: str = ''
    nguid: str = ''
    eui64: str = ''
    eui64_raw: str = ''
    logical_block_size: str = ''    # '4096', '512', or '' (QEMU default 512)
    physical_block_size: str = ''
    lbads_legacy: str = ''          # non-empty if legacy lbads= was present
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def nvme_index(self) -> int | None:
        """Return the numeric suffix from the namespace drive id."""
        m = re.search(r'[0-9]+$', self.drive)
        return int(m.group()) if m else None

    @property
    def has_legacy_lbads(self) -> bool:
        """Return True when the old lbads option was parsed."""
        return bool(self.lbads_legacy)

    @property
    def effective_block_size(self) -> str:
        """Returns the effective logical block size (or '512' as QEMU default)."""
        return self.logical_block_size or '512'

    @property
    def needs_eui64_numeric_repair(self) -> bool:
        """Return True for legacy bare-hex EUI-64 values rejected by QEMU."""
        raw = self.eui64_raw.strip()
        return bool(raw and re.search(r'[a-fA-F]', raw) and not raw.lower().startswith('0x'))

    def render(self) -> str:
        """Render this namespace as a QEMU -device spec."""
        kv: dict[str, str] = {}
        order = ['nvme-ns', 'drive', 'bus', 'nsid']
        kv['nvme-ns'] = ''
        kv['drive'] = self.drive
        kv['bus'] = self.bus
        kv['nsid'] = self.nsid
        for k, v in (('uuid', self.uuid), ('nguid', self.nguid)):
            if v:
                kv[k] = v
                order.append(k)
        if self.eui64:
            kv['eui64'] = render_eui64_uint64(self.eui64)
            order.append('eui64')
        for k, v in self.extra.items():
            kv[k] = v
            order.append(k)
        # Never emit lbads= - always use logical/physical_block_size
        if self.logical_block_size:
            kv['logical_block_size'] = self.logical_block_size
            kv['physical_block_size'] = self.physical_block_size or self.logical_block_size
            order.extend(['logical_block_size', 'physical_block_size'])
        return dict_to_spec(unique_order(order), kv)

    @classmethod
    def parse(cls, spec: str) -> 'NvmeNamespace':
        """Parse one QEMU NVMe namespace spec."""
        _, values = spec_to_dict(spec)
        known = {'nvme-ns', 'drive', 'bus', 'nsid', 'uuid', 'nguid', 'eui64',
                 'lbads', 'logical_block_size', 'physical_block_size'}
        extra = {k: v for k, v in values.items() if k not in known}
        return cls(
            drive=values.get('drive', ''),
            bus=values.get('bus', ''),
            nsid=values.get('nsid', '1'),
            uuid=values.get('uuid', ''),
            nguid=values.get('nguid', ''),
            eui64=normalize_eui64(values.get('eui64', ''), qemu_input=True),
            eui64_raw=values.get('eui64', ''),
            logical_block_size=values.get('logical_block_size', ''),
            physical_block_size=values.get('physical_block_size', ''),
            lbads_legacy=values.get('lbads', ''),
            extra=extra,
        )


# ---------------------------------------------------------------------------
# VMArgs - top-level model
# ---------------------------------------------------------------------------


@dataclass
class VMArgs:
    """Structured representation of a VM's QEMU args: string.

    Maintains insertion order of all three device types.
    Non-NVMe tokens are preserved verbatim in other_tokens.
    """
    drives: list[DriveSpec] = field(default_factory=list)
    controllers: list[NvmeController] = field(default_factory=list)
    namespaces: list[NvmeNamespace] = field(default_factory=list)
    other_tokens: list[str] = field(default_factory=list)

    # ------------------------------------------------------------------
    # Parse
    # ------------------------------------------------------------------

    @classmethod
    def parse(cls, args_str: str) -> 'VMArgs':
        """Parse a raw QEMU args: string into a VMArgs model."""
        tokens = shlex.split(args_str)
        vm = cls()
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok == '-drive' and i + 1 < len(tokens):
                spec = tokens[i + 1]
                _, values = spec_to_dict(spec)
                if values.get('id', '').startswith('nvm'):
                    vm.drives.append(DriveSpec.parse(spec))
                else:
                    vm.other_tokens.extend([tok, tokens[i + 1]])
                i += 2
            elif tok == '-device' and i + 1 < len(tokens):
                spec = tokens[i + 1]
                _, values = spec_to_dict(spec)
                kind = list(values.keys())[0] if values else ''
                if kind == 'nvme' and 'id' in values and values.get('id', '').startswith('nvme'):
                    vm.controllers.append(NvmeController.parse(spec))
                elif kind == 'nvme-ns':
                    vm.namespaces.append(NvmeNamespace.parse(spec))
                else:
                    vm.other_tokens.extend([tok, tokens[i + 1]])
                i += 2
            else:
                vm.other_tokens.append(tok)
                i += 1
        return vm

    # ------------------------------------------------------------------
    # Render
    # ------------------------------------------------------------------

    def render(self) -> str:
        """Render back to a QEMU args string."""
        return _render_vm_args(self)

    # ------------------------------------------------------------------
    # Diff
    # ------------------------------------------------------------------

    def diff(self, other: 'VMArgs') -> list[dict[str, object]]:
        """Return change records comparing self (new) to other (old)."""
        return _diff_vm_args(self, other)

    # ------------------------------------------------------------------
    # Transformations (all return new VMArgs, original unchanged)
    # ------------------------------------------------------------------

    def strip_legacy_lbads(self) -> 'VMArgs':
        """Remove invalid lbads= from all namespaces; preserve logical/physical_block_size."""
        vm = deepcopy(self)
        for ns in vm.namespaces:
            if ns.lbads_legacy:
                # If logical_block_size not yet set, infer from lbads exponent
                if not ns.logical_block_size and ns.lbads_legacy.isdigit():
                    bs = str(2 ** int(ns.lbads_legacy))
                    ns.logical_block_size = bs
                    ns.physical_block_size = bs
                ns.lbads_legacy = ''
        return vm

    def normalize_drives(self, params: DriveParams | None = None) -> 'VMArgs':
        """Ensure all NVMe -drive specs have if=none, format=, cache=, aio=.

        Missing keys are added; existing keys are preserved.
        """
        vm = deepcopy(self)
        for d in vm.drives:
            inferred = params or DriveParams.for_file(d.file)
            if d.is_complete():
                continue  # already complete; never override existing values
            # Fill missing managed keys from inferred params
            d.params.if_ = 'none'
            if not d.params.format:
                d.params.format = inferred.format
            if not d.params.cache:
                d.params.cache = inferred.cache
            elif d.params.cache == 'none' and inferred.cache not in ('none', ''):
                d.params.cache = inferred.cache
            if not d.params.aio:
                d.params.aio = inferred.aio
            elif d.params.aio == 'native' and inferred.aio not in ('native', ''):
                d.params.aio = inferred.aio
        return vm

    def set_block_size(self, lbads: int,
                       indices: list[int] | None = None) -> 'VMArgs':
        """Set logical/physical_block_size from an lbads exponent.

        indices: list of nvme indices to update; None = all namespaces.
        """
        bs = str(2 ** lbads)
        vm = deepcopy(self)
        for ns in vm.namespaces:
            if indices is None or ns.nvme_index in indices:
                ns.logical_block_size = bs
                ns.physical_block_size = bs
                ns.lbads_legacy = ''  # strip any leftover legacy param
        return vm

    def set_4k(self, indices: list[int] | None = None) -> 'VMArgs':
        """Upgrade 512B namespaces to 4K. Only changes namespaces currently at 512B."""
        vm = deepcopy(self)
        for ns in vm.namespaces:
            if indices is not None and ns.nvme_index not in indices:
                continue
            current = ns.logical_block_size or '512'
            if current in ('512', ''):
                ns.logical_block_size = '4096'
                ns.physical_block_size = '4096'
                ns.lbads_legacy = ''
        return vm

    def strip_controller_flag(self, flag: str) -> 'VMArgs':
        """Remove a flag from all NvmeController entries (e.g. 'use-intel-id', 'ocp')."""
        vm = deepcopy(self)
        for ctrl in vm.controllers:
            if flag == 'use-intel-id':
                ctrl.use_intel_id = False
            elif flag == 'ocp':
                ctrl.ocp = False
            else:
                ctrl.extra.pop(flag, None)
        return vm

    def strip_block_size_params(self) -> 'VMArgs':
        """Remove all block-size params (logical/physical_block_size, lbads) from namespaces."""
        vm = deepcopy(self)
        for ns in vm.namespaces:
            ns.logical_block_size = ''
            ns.physical_block_size = ''
            ns.lbads_legacy = ''
        return vm

    def replace_drive_path(self, drive_id: str, new_path: str,
                           new_params: DriveParams | None = None) -> 'VMArgs':
        """Replace file= path (and optionally drive params) for a specific drive."""
        vm = deepcopy(self)
        for d in vm.drives:
            if d.id == drive_id:
                d.file = new_path
                if new_params:
                    d.params = new_params
        return vm

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def has_legacy_lbads(self) -> bool:
        """Return True when any namespace uses legacy lbads."""
        return any(ns.has_legacy_lbads for ns in self.namespaces)

    def has_incomplete_drives(self) -> bool:
        """Return True when any drive misses required parameters."""
        return any(not d.is_complete() for d in self.drives)

    def block_sizes(self) -> list[str]:
        """Return unique effective block sizes across all namespaces."""
        return sorted({ns.effective_block_size for ns in self.namespaces})

    def layout(self) -> list[dict[str, object]]:
        """Return structured layout (used by show action)."""
        drive_map = {d.id: d for d in self.drives}
        rows = []
        for ns in sorted(self.namespaces, key=_namespace_sort_key):
            drv = drive_map.get(ns.drive)
            rows.append({
                'idx':                 str(ns.nvme_index) if ns.nvme_index is not None else '?',
                'ctrl':                ns.bus,
                'drive':               ns.drive,
                'nsid':                ns.nsid,
                'logical_block_size':  ns.logical_block_size,
                'physical_block_size': ns.physical_block_size,
                'file':                drv.file if drv else '',
                'format': drv.params.format if drv else '',
                'if_missing': not drv.is_complete() if drv else True,
                'legacy_lbads': ns.has_legacy_lbads,
                'no_drive':            drv is None,
            })
        return rows


def _namespace_sort_key(ns: NvmeNamespace) -> int:
    """Return a stable sort key for namespace rows."""
    return ns.nvme_index if ns.nvme_index is not None else 999

# ---------------------------------------------------------------------------
# VMArgs render and diff helpers
# ---------------------------------------------------------------------------


def _render_vm_args(vm: VMArgs) -> str:
    """Render a VMArgs object to a QEMU args string."""
    parts: list[str] = []
    state = _RenderState(vm)
    for index in _namespace_indices(vm):
        _append_index_group(parts, state, index)
    _append_orphan_specs(parts, state)
    parts.extend(vm.other_tokens)
    return ' '.join(shlex.quote(token) for token in parts)


@dataclass
class _RenderState:
    """Mutable render state used while emitting args."""

    vm: VMArgs
    emitted_drives: set = field(default_factory=set)
    emitted_ctrls: set = field(default_factory=set)
    emitted_ns: set = field(default_factory=set)

    @property
    def drive_map(self) -> dict[str, DriveSpec]:
        """Return drives by ID."""
        return {drive.id: drive for drive in self.vm.drives}

    @property
    def ctrl_map(self) -> dict[str, NvmeController]:
        """Return controllers by ID."""
        return {ctrl.id: ctrl for ctrl in self.vm.controllers}


def _namespace_indices(vm: VMArgs) -> list[int]:
    """Return namespace indices in render order."""
    indices = {ns.nvme_index for ns in vm.namespaces if ns.nvme_index is not None}
    return sorted(indices)


def _append_index_group(parts: list[str], state: _RenderState, index: int) -> None:
    """Append all entries linked to one NVMe index."""
    for ns in [item for item in state.vm.namespaces if item.nvme_index == index]:
        _append_drive(parts, state, ns.drive)
        _append_controller(parts, state, ns.bus)
        _append_namespace(parts, state, ns)


def _append_drive(parts: list[str], state: _RenderState, drive_id: str) -> None:
    """Append one drive if it was not emitted yet."""
    drive = state.drive_map.get(drive_id)
    if drive and drive.id not in state.emitted_drives:
        parts.extend(['-drive', drive.render()])
        state.emitted_drives.add(drive.id)


def _append_controller(parts: list[str], state: _RenderState, ctrl_id: str) -> None:
    """Append one controller if it was not emitted yet."""
    ctrl = state.ctrl_map.get(ctrl_id)
    if ctrl and ctrl.id not in state.emitted_ctrls:
        parts.extend(['-device', ctrl.render()])
        state.emitted_ctrls.add(ctrl.id)


def _append_namespace(parts: list[str], state: _RenderState, ns: NvmeNamespace) -> None:
    """Append one namespace if it was not emitted yet."""
    if id(ns) in state.emitted_ns:
        return
    parts.extend(['-device', ns.render()])
    state.emitted_ns.add(id(ns))


def _append_orphan_specs(parts: list[str], state: _RenderState) -> None:
    """Append drives and controllers not referenced by namespaces."""
    for drive in state.vm.drives:
        if drive.id not in state.emitted_drives:
            parts.extend(['-drive', drive.render()])
    for ctrl in state.vm.controllers:
        if ctrl.id not in state.emitted_ctrls:
            parts.extend(['-device', ctrl.render()])


def _diff_vm_args(new: VMArgs, old: VMArgs) -> list[dict[str, object]]:
    """Return a list of change records for two VMArgs objects."""
    if new.render() == old.render():
        return []
    changes: list[dict[str, object]] = []
    changes.extend(_diff_drives(new, old))
    changes.extend(_diff_controllers(new, old))
    changes.extend(_diff_namespaces(new, old))
    changes.extend(_diff_normalized_drives(new, old))
    return changes


def _diff_controllers(new: VMArgs, old: VMArgs) -> list[dict[str, object]]:
    """Return controller add or modify records."""
    changes: list[dict[str, object]] = []
    old_controllers = {ctrl.id: ctrl for ctrl in old.controllers}
    for ctrl in new.controllers:
        changes.extend(_diff_one_controller(ctrl, old_controllers.get(ctrl.id)))
    return changes


def _diff_one_controller(
    ctrl: NvmeController,
    old: NvmeController | None,
) -> list[dict[str, object]]:
    """Return diff for one NVMe controller."""
    if old is None:
        return [{'type': 'add_controller', 'controller': ctrl.id, 'after': ctrl.render()}]
    if ctrl.render() != old.render():
        return [{
            'type': 'modify_controller',
            'controller': ctrl.id,
            'before': old.render(),
            'after': ctrl.render(),
        }]
    return []


def _diff_drives(new: VMArgs, old: VMArgs) -> list[dict[str, object]]:
    """Return drive add or modify records."""
    changes: list[dict[str, object]] = []
    old_drives = {drive.id: drive for drive in old.drives}
    for drive in new.drives:
        changes.extend(_diff_one_drive(drive, old_drives.get(drive.id)))
    return changes


def _diff_one_drive(drive: DriveSpec, old: DriveSpec | None) -> list[dict[str, object]]:
    """Return diff for one drive."""
    if old is None:
        return [{'type': 'add_drive', 'drive': drive.id, 'after': drive.render()}]
    if _is_normalized(old, drive):
        return []
    if drive.render() != old.render():
        return [{
            'type': 'modify_drive',
            'drive': drive.id,
            'before': old.render(),
            'after': drive.render(),
        }]
    return []


def _diff_namespaces(new: VMArgs, old: VMArgs) -> list[dict[str, object]]:
    """Return namespace change records."""
    changes: list[dict[str, object]] = []
    old_ns = {ns.drive: ns for ns in old.namespaces}
    for ns in new.namespaces:
        changes.extend(_diff_one_namespace(ns, old_ns.get(ns.drive)))
    return changes


def _diff_one_namespace(ns: NvmeNamespace, old: NvmeNamespace | None) -> list[dict[str, object]]:
    """Return diff for one namespace."""
    if old is None:
        return [{'type': 'add_namespace', 'drive': ns.drive, 'after': ns.render()}]
    changes = _namespace_field_changes(ns, old)
    return [{'type': 'modify_namespace', 'drive': ns.drive, 'changes': changes}] if changes else []


def _namespace_field_changes(ns: NvmeNamespace, old: NvmeNamespace) -> dict[str, object]:
    """Return field-level namespace changes."""
    changes: dict[str, object] = {}
    if ns.logical_block_size != old.logical_block_size:
        changes['logical_block_size'] = _before_after(old.logical_block_size, ns.logical_block_size)
    if old.has_legacy_lbads and not ns.has_legacy_lbads:
        changes['lbads_removed'] = {'before': f'lbads={old.lbads_legacy}', 'after': ''}
    return changes


def _before_after(old: str, new: str) -> dict[str, str]:
    """Return a standard before/after record."""
    return {'before': old or '512(default)', 'after': new or '512(default)'}


def _diff_normalized_drives(new: VMArgs, old: VMArgs) -> list[dict[str, object]]:
    """Return records for drives normalized by the toolkit."""
    changes: list[dict[str, object]] = []
    old_drives = {drive.id: drive for drive in old.drives}
    for drive in new.drives:
        old_drive = old_drives.get(drive.id)
        if old_drive and _is_normalized(old_drive, drive):
            changes.append(_normalized_drive_record(drive, old_drive))
    return changes


def _is_normalized(old: DriveSpec, new: DriveSpec) -> bool:
    """Return True when a drive changed from incomplete to complete.

    Such a change is reported once as a normalization record instead of a
    second generic drive modification record.
    """
    return not old.is_complete() and new.is_complete()


def _normalized_drive_record(drive: DriveSpec, old: DriveSpec) -> dict[str, object]:
    """Build one normalization change record."""
    return {
        'type': 'normalize_drive_params',
        'drive': drive.id,
        'before': old.render(),
        'after': drive.render(),
    }
