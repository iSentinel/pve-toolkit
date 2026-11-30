# shellcheck shell=sh
# Shared maintainer-script lifecycle. Caller must use set -e.
pvetk_systemd_available() { [ -d /run/systemd/system ]; }
pvetk_daemon_reload() {
    if pvetk_systemd_available; then
        timeout 150 systemctl daemon-reload
    else
        echo 'PVE Toolkit: systemd is not running; service actions deferred until boot.' >&2
    fi
}
pvetk_enable() {
    for pvetk_unit in "$@"; do
        # Preserve an administrator's disabled service on subsequent upgrades.
        if deb-systemd-helper debian-installed "$pvetk_unit"; then
            deb-systemd-helper update-state "$pvetk_unit"
        elif [ "${PVETK_UPGRADE:-no}" = yes ]; then
            pvetk_enabled=$(systemctl is-enabled "$pvetk_unit" 2>/dev/null || true)
            case "$pvetk_enabled" in
                disabled|masked|masked-runtime)
                    echo "PVE Toolkit: preserving administrator state $pvetk_enabled for $pvetk_unit" >&2
                    deb-systemd-helper update-state "$pvetk_unit"
                    ;;
                *) deb-systemd-helper enable "$pvetk_unit" ;;
            esac
        else
            deb-systemd-helper enable "$pvetk_unit"
        fi
    done
}
pvetk_service() {
    pvetk_systemd_available || return 0
    # The Debian wrapper honours policy-rc.d and disabled units. Failures of
    # required service operations are deliberately propagated to dpkg.
    timeout 150 deb-systemd-invoke "$@"
}
pvetk_refresh() { /usr/sbin/pve-toolkit-pve-refresh; }
pvetk_request_refresh() {
    # Named dpkg triggers coalesce module refresh requests into one Core-owned
    # integration refresh at the end of the package transaction.
    if command -v dpkg-trigger >/dev/null 2>&1; then
        dpkg-trigger --no-await pve-toolkit-pve-refresh
    else
        pvetk_refresh
    fi
}

pvetk_defer_pve_refresh() { /usr/bin/python3 /usr/share/pve-toolkit/deferred_refresh.py "$@"; }
