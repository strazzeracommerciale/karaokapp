#!/bin/bash
# Applica un aggiornamento Mac da .dmg dopo la chiusura di KaraokeManager.
# Uso: apply_update_mac.sh <dmg> <KaraokeManager.app> <pid>
set -euo pipefail

DMG="${1:?dmg mancante}"
APP_DEST="${2:?app mancante}"
WAIT_PID="${3:?pid mancante}"

if [[ ! -f "$DMG" ]]; then
    echo "DMG non trovato: $DMG" >&2
    exit 1
fi

for _ in $(seq 1 150); do
    if ! kill -0 "$WAIT_PID" 2>/dev/null; then
        break
    fi
    sleep 0.2
done

MOUNT="$(mktemp -d /tmp/karok-update-XXXXXX)"
cleanup() {
    hdiutil detach "$MOUNT" -quiet >/dev/null 2>&1 || true
    rmdir "$MOUNT" >/dev/null 2>&1 || true
}
trap cleanup EXIT

hdiutil attach -nobrowse -readonly -mountpoint "$MOUNT" "$DMG" >/dev/null
if [[ ! -d "$MOUNT/KaraokeManager.app" ]]; then
    echo "KaraokeManager.app assente nel dmg" >&2
    exit 1
fi

STAGING="${APP_DEST}.new"
rm -rf "$STAGING"
cp -R "$MOUNT/KaraokeManager.app" "$STAGING"
rm -rf "$APP_DEST"
mv "$STAGING" "$APP_DEST"
xattr -cr "$APP_DEST" >/dev/null 2>&1 || true
open "$APP_DEST"
