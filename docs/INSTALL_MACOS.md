# Installare KaraokeManager su Mac

Guida per un Mac Apple Silicon. La riproduzione usa mpv, come su Windows, compreso il tono dal vivo.

## Scaricare da GitHub

1. Apri la release: [https://github.com/strazzeracommerciale/karaokapp/releases/latest](https://github.com/strazzeracommerciale/karaokapp/releases/latest)
2. Scarica `KaraokeManager-3.0.3-macOS-arm64.dmg`
3. Apri il disco e trascina **KaraokeManager** nella cartella **Applicazioni**
4. Tasto destro su **KaraokeManager** → **Apri** → **Apri**

Link diretto al file della 3.0.3:

`https://github.com/strazzeracommerciale/karaokapp/releases/download/v3.0.3/KaraokeManager-3.0.3-macOS-arm64.dmg`

Se Gatekeeper blocca l'app non firmata:

```bash
xattr -cr /Applications/KaraokeManager.app
codesign --force --deep --sign - /Applications/KaraokeManager.app
```

## Costruire l'app

Sul Mac, dalla cartella del progetto:

```bash
./build/build_macos.sh arm64
```

Poi apri `dist/KaraokeManager.app`. I dettagli sono in [`BUILD_MACOS.md`](BUILD_MACOS.md).

## Dove finiscono i dati

```
~/Library/Application Support/KaraokeManager/
```

Libreria, download e log restano lì. Sostituire l'app non cancella i brani.

## Problemi comuni

| Problema | Soluzione |
|----------|-----------|
| App danneggiata / sviluppatore non identificato | Tasto destro → Apri, oppure i comandi `xattr` e `codesign` sopra |
| Video nero | Controlla che `mpv.app` sia dentro il bundle e leggi `logs/karaoke_manager.log` |
| Tono non disponibile | Serve mpv con Rubber Band |
| Download YouTube senza ffmpeg | Nel bundle deve esserci `Contents/MacOS/bin/ffmpeg` |
