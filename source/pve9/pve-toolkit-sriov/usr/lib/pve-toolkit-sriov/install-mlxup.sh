#!/usr/bin/env bash
set -euo pipefail

VERSION="${MLXUP_VERSION:-4.34.0}"
DOWNLOAD_TIMEOUT="${MLXUP_DOWNLOAD_TIMEOUT:-20}"
DOWNLOAD_TRIES="${MLXUP_DOWNLOAD_TRIES:-2}"
TOTAL_TIMEOUT="${MLXUP_TOTAL_TIMEOUT:-75}"
URL="${MLXUP_URL:-https://www.mellanox.com/downloads/firmware/mlxup/${VERSION}/SFX/linux_x64/mlxup}"
DEST="${MLXUP_DEST:-/usr/local/bin/mlxup}"
STATE_DIR="${MLXUP_STATE_DIR:-/var/lib/pve-toolkit-sriov}"
MARKER="$STATE_DIR/mlxup-managed"

if command -v mstfwmanager >/dev/null 2>&1 || command -v mlxfwmanager >/dev/null 2>&1; then
    echo "pve-toolkit-sriov: MFT firmware manager already installed; mlxup not required"
    exit 0
fi
if command -v mlxup >/dev/null 2>&1; then
    echo "pve-toolkit-sriov: mlxup already available at $(command -v mlxup)"
    exit 0
fi
if [ "$(dpkg --print-architecture 2>/dev/null || true)" != "amd64" ]; then
    echo "pve-toolkit-sriov: mlxup linux_x64 fallback is only installed on amd64" >&2
    exit 0
fi


if ! command -v wget >/dev/null 2>&1; then
    echo "pve-toolkit-sriov: optional mlxup download requires wget; install it with: apt install wget" >&2
    exit 1
fi
CA_BUNDLE="${SSL_CERT_FILE:-/etc/ssl/certs/ca-certificates.crt}"
if [ ! -r "$CA_BUNDLE" ]; then
    echo "pve-toolkit-sriov: optional mlxup download requires CA certificates; install them with: apt install ca-certificates" >&2
    exit 1
fi

mkdir -p "$(dirname "$DEST")" "$STATE_DIR"
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
timeout "$TOTAL_TIMEOUT" wget --quiet --https-only --timeout="$DOWNLOAD_TIMEOUT" --tries="$DOWNLOAD_TRIES" -O "$tmp" "$URL"
[ -s "$tmp" ] || { echo "pve-toolkit-sriov: downloaded mlxup is empty" >&2; exit 1; }
magic="$(od -An -tx1 -N4 "$tmp" | tr -d ' \n')"
[ "$magic" = "7f454c46" ] || { echo "pve-toolkit-sriov: mlxup download is not an ELF binary" >&2; exit 1; }
chmod 0755 "$tmp"
install -m 0755 "$tmp" "$DEST"
sha256sum "$DEST" | awk '{print $1}' > "$MARKER"
echo "pve-toolkit-sriov: installed mlxup ${VERSION} to ${DEST}"
