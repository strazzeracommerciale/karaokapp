# Build macOS — KaraokeManager

Guida per costruire `KaraokeManager.app` sul MacBook Apple Silicon.

La riproduzione usa **mpv** con Rubber Band, come su Windows, compreso il tono dal vivo.
I dati utente restano in `~/Library/Application Support/KaraokeManager/`.

## Build locale

| Aspetto | Decisione | Motivo |
|---------|-----------|--------|
| Formato | `.app` e `.dmg` drag-and-drop | Uso interno, firma ad-hoc |
| Dati utente | `~/Library/Application Support/KaraokeManager/` | Il bundle in `/Applications` non è scrivibile |
| Binari app | Accanto all'eseguibile nel `.app` (`mpv.app/`, `bin/ffmpeg`) | Read-only, come su Windows |
| Architettura | `arm64` di default su Apple Silicon | Il Mac di sviluppo è M1 |

## Prerequisiti (Mac di build)

1. **macOS Ventura 13+**
2. **Python 3.12**
3. **mpv.app** con Rubber Band, nella cartella del progetto
4. **ffmpeg** in `bin/ffmpeg` oppure nel PATH

## Build

```bash
cd karaoke_manager
chmod +x build/build_macos.sh
./build/build_macos.sh              # architettura del Mac
./build/build_macos.sh arm64        # solo Apple Silicon
SKIP_DMG=1 ./build/build_macos.sh   # solo .app, senza .dmg
```

Output:

- `dist/KaraokeManager.app`
- `dist/KaraokeManager-3.0.3-macOS-arm64.dmg`

## Dove finiscono i dati

```
~/Library/Application Support/KaraokeManager/
├── data/karaoke.db
├── media/downloads/          # karaoke YouTube
├── media/dj/downloads/       # brani DJ
└── logs/karaoke_manager.log
```

Il `.app` resta immutabile; aggiornare l'app non cancella libreria e database.

## Verifica architetture

```bash
lipo -archs dist/KaraokeManager.app/Contents/MacOS/KaraokeManager
lipo -archs dist/KaraokeManager.app/Contents/MacOS/mpv.app/Contents/MacOS/mpv
lipo -archs dist/KaraokeManager.app/Contents/MacOS/bin/ffmpeg
```

## Risoluzione problemi

| Problema | Azione |
|----------|--------|
| Gatekeeper blocca l'app | Tasto destro → Apri (prima volta) |
| Video nero o fuori margine | Verificare che `mpv.app` sia in `Contents/MacOS`; il TV deve andare a schermo intero mpv e l'anteprima restare nel riquadro Qt. Click, Alt+X o Esc ingrandiscono il riquadro. Controllare `logs/karaoke_manager.log` |
| yt-dlp / SSL | `certifi` incluso; verificare connessione rete |
| Tono spento | mpv deve includere Rubber Band |

## Firma (futuro)

File preparato: `build/entitlements.plist`. Con Apple Developer account si potranno aggiungere `codesign` e `notarytool` allo script.
