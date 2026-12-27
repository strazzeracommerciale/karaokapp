#!/usr/bin/env bash
# Build KaraokeManager per macOS: .app bundle + .dmg (uso interno, non firmato).
#
# Prerequisiti (su Mac):
#   - macOS Ventura 13+ consigliato
#   - Python 3.12
#   - mpv.app con Rubber Band (accanto al progetto o MPV_APP=...)
#   - ffmpeg arm64 (bin/ffmpeg del progetto, oppure nel PATH)
#
# Uso:
#   cd karaoke_manager
#   chmod +x build/build_macos.sh
#   ./build/build_macos.sh                  # arm64 (default su Apple Silicon)
#   ./build/build_macos.sh arm64
#   ./build/build_macos.sh x86_64
#   SKIP_DMG=1 ./build/build_macos.sh       # solo .app, senza .dmg
#
# Output:
#   dist/KaraokeManager.app
#   dist/KaraokeManager-<version>-macOS-<arch>.dmg
#
# Dati utente a runtime (non nel bundle):
#   ~/Library/Application Support/KaraokeManager/

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

HOST_ARCH="$(uname -m)"
ARCH="${1:-$HOST_ARCH}"
SKIP_DMG="${SKIP_DMG:-0}"
MPV_APP="${MPV_APP:-$ROOT/mpv.app}"
if [[ ! -d "$MPV_APP" && -d "/Users/fabriziostrazzera/karokapp-dev/src/karaoke_manager/mpv.app" ]]; then
    MPV_APP="/Users/fabriziostrazzera/karokapp-dev/src/karaoke_manager/mpv.app"
fi

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "Errore: eseguire questo script su macOS." >&2
    exit 1
fi

if [[ -x "$ROOT/../../venv/bin/python" ]]; then
    PYTHON="$ROOT/../../venv/bin/python"
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
    PYTHON="$ROOT/.venv/bin/python"
else
    PYTHON="${PYTHON:-python3}"
fi

echo "==> KaraokeManager macOS build (arch=$ARCH, root=$ROOT, python=$PYTHON)"

echo "==> Dipendenze Python..."
"$PYTHON" -m pip install --upgrade pip --quiet
"$PYTHON" -m pip install -r requirements.txt -r requirements-dev.txt --quiet

export KM_TARGET_ARCH="$ARCH"
echo "==> PyInstaller (KM_TARGET_ARCH=$KM_TARGET_ARCH)..."
"$PYTHON" -m PyInstaller build/KaraokeManager_mac.spec --noconfirm --clean

APP="$ROOT/dist/KaraokeManager.app"
MACOS="$APP/Contents/MacOS"

if [[ ! -f "$MACOS/KaraokeManager" ]]; then
    echo "Errore: build fallita, eseguibile non trovato in $MACOS" >&2
    exit 1
fi

echo "==> Copia ffmpeg..."
BIN="$MACOS/bin"
mkdir -p "$BIN"
FFMPEG_SRC=""
if [[ -x "$ROOT/bin/ffmpeg" ]]; then
    FFMPEG_SRC="$ROOT/bin/ffmpeg"
elif command -v ffmpeg >/dev/null 2>&1; then
    FFMPEG_SRC="$(command -v ffmpeg)"
fi
if [[ -z "$FFMPEG_SRC" ]]; then
    echo "Errore: ffmpeg non trovato. Mettilo in bin/ffmpeg oppure nel PATH." >&2
    exit 1
fi
cp "$FFMPEG_SRC" "$BIN/ffmpeg"
chmod +x "$BIN/ffmpeg"
if [[ -x "$ROOT/bin/ffprobe" ]]; then
    cp "$ROOT/bin/ffprobe" "$BIN/ffprobe"
    chmod +x "$BIN/ffprobe"
elif command -v ffprobe >/dev/null 2>&1; then
    cp "$(command -v ffprobe)" "$BIN/ffprobe"
    chmod +x "$BIN/ffprobe"
fi
chmod -R u+w "$BIN"

echo "==> Copia mpv.app..."
if [[ ! -x "$MPV_APP/Contents/MacOS/mpv" ]]; then
    echo "Errore: mpv non trovato in '$MPV_APP'." >&2
    echo "Copia mpv.app con Rubber Band nella cartella del progetto, oppure: MPV_APP=/path/mpv.app $0" >&2
    exit 1
fi
rm -rf "$MACOS/mpv.app"
cp -R "$MPV_APP" "$MACOS/mpv.app"
chmod +x "$MACOS/mpv.app/Contents/MacOS/mpv"

echo "==> Copia script aggiornamento Mac..."
cp "$ROOT/build/apply_update_mac.sh" "$MACOS/apply_update_mac.sh"
chmod +x "$MACOS/apply_update_mac.sh"

echo "==> Verifica architetture..."
_check_arch_match() {
    local file="$1"
    if [[ ! -f "$file" ]] || ! command -v lipo >/dev/null 2>&1; then
        return
    fi
    local archs
    archs="$(lipo -archs "$file" 2>/dev/null || echo "?")"
    echo "    $(basename "$file"): $archs (host=$HOST_ARCH)"
    if [[ "$ARCH" == "arm64" && "$archs" != *"arm64"* ]]; then
        echo "Errore: $(basename "$file") non contiene arm64" >&2
        exit 1
    fi
    if [[ "$ARCH" == "x86_64" && "$archs" != *"x86_64"* ]]; then
        echo "Errore: $(basename "$file") non contiene x86_64" >&2
        exit 1
    fi
}
_check_arch_match "$MACOS/KaraokeManager"
_check_arch_match "$MACOS/mpv.app/Contents/MacOS/mpv"
_check_arch_match "$BIN/ffmpeg"

echo "==> Firma ad-hoc (evita errore «app danneggiata» su Gatekeeper)..."
xattr -cr "$APP"
while IFS= read -r -d '' file; do
    codesign --force --sign - "$file" 2>/dev/null || true
done < <(find "$MACOS" -type f \( -name "*.dylib" -o -name "*.so" \) -print0)
while IFS= read -r -d '' file; do
    if [[ -x "$file" ]] || file "$file" | grep -q "Mach-O"; then
        codesign --force --sign - "$file" 2>/dev/null || true
    fi
done < <(find "$MACOS" -type f -print0)
codesign --force --deep --sign - "$APP"
xattr -cr "$APP"

APP_VERSION="$("$PYTHON" -c "import config; print(config.APP_VERSION)")"

if [[ "$SKIP_DMG" == "1" ]]; then
    echo ""
    echo "Build completata: $APP"
    echo "Dati utente: ~/Library/Application Support/KaraokeManager/"
    exit 0
fi

echo "==> Creazione .dmg..."
DMG_NAME="KaraokeManager-${APP_VERSION}-macOS-${ARCH}.dmg"
STAGING="$ROOT/dist/dmg-staging"
DMG_OUT="$ROOT/dist/$DMG_NAME"

rm -rf "$STAGING" "$DMG_OUT"
mkdir -p "$STAGING"
cp -R "$APP" "$STAGING/"
ln -s /Applications "$STAGING/Applications"

hdiutil create -volname "KaraokeManager" -srcfolder "$STAGING" -ov -format UDZO "$DMG_OUT"
rm -rf "$STAGING"

echo ""
echo "Build completata:"
echo "  App:  $APP"
echo "  DMG:  $DMG_OUT"
echo ""
echo "Installazione (uso interno, non firmato):"
echo "  1. Apri il .dmg e trascina KaraokeManager.app in Applicazioni"
echo "  2. Al primo avvio: tasto destro su KaraokeManager -> Apri -> Apri"
echo "  3. Database e download: ~/Library/Application Support/KaraokeManager/"
