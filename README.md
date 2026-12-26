# KaraokeManager

![Python](https://img.shields.io/badge/Python-3.12-blue)
![PyQt6](https://img.shields.io/badge/PyQt6-6.7-green)
![mpv](https://img.shields.io/badge/mpv-Windows-orange)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

Applicazione desktop professionale per la gestione di serate karaoke e DJ.
Unifica ricerca, download, riproduzione e playlist in un'unica interfaccia,
con supporto dual monitor e consolle DJ dedicata.

## Funzionalità principali

- Ricerca unificata locale + YouTube
- Download automatico in background
- Dual monitor (schermo esterno HDMI)
- Tono dal vivo in karaoke, da −5 a +5 semitoni, senza cambiare la velocità
- Consolle DJ separata
- Playlist karaoke e DJ
- Sottofondo automatico durante le pause
- Skin Classica e Plancia serata, con ripristino all'avvio dell'ultima scelta

## Requisiti

Sviluppo su Windows:

- Python 3.12
- mpv nella cartella `mpv\` (lo script di build lo scarica e ne verifica gli hash)
- ffmpeg (richiesto da yt-dlp per unire audio e video)
- VLC 64-bit sul PC di build: il pacchetto Windows include ancora le librerie VLC

Su macOS, in standby, la riproduzione resta su VLC.

## Installazione (sviluppo)

```bash
git clone https://github.com/strazzeracommerciale/karaokapp.git
cd karaoke_manager
pip install -r requirements.txt
python main.py
```

Su Windows `main.py` cerca `mpv\mpv.exe` accanto al programma. Per prepararlo:

```powershell
.\build\fetch_mpv.ps1
```

## Distribuzione su altro PC (Windows)

È possibile creare un **installer unico** che include l'app, Python, PyQt6, yt-dlp, ffmpeg, mpv e le librerie VLC — senza che l'utente finale installi nulla manualmente.

### Sul PC di build (una tantum)

Prerequisiti:

- Python 3.12
- [VLC 64-bit](https://www.videolan.org/vlc/)
- ffmpeg nel PATH (`winget install Gyan.FFmpeg`)
- (consigliato) [Inno Setup 6](https://jrsoftware.org/isinfo.php) per generare un `.exe` di setup

```powershell
cd karaoke_manager
.\build\build_windows.ps1
```

`build_windows.ps1` richiama `fetch_mpv.ps1`, che scarica il motore del 28 settembre 2026 (x86_64 senza AVX2) dalla release `runtime-mpv-20260928` e controlla gli hash.

Output:

| File/cartella | Descrizione |
|---------------|-------------|
| `dist\KaraokeManager\` | Versione portabile (copiabile su chiavetta) |
| `dist\KaraokeManager-Setup.exe` | Installer per l'utente finale (se Inno Setup è installato) |

Il pacchetto include **PyQt6**, **yt-dlp**, **ffmpeg**, **mpv** e i **plugin VLC**. L’installer può impiegare circa un minuto prima della prima finestra mentre decomprime l’archivio.

**Errore `python313.dll conflicts` all’avvio:** di solito c’è un’altra installazione Python sul PC che interferisce. Usa un installer **2.2.1+** (build con isolamento DLL) oppure, come workaround, rimuovi temporaneamente Python dal PATH di sistema.

### Sul PC di destinazione

1. Eseguire `KaraokeManager-Setup.exe` (oppure copiare la cartella `KaraokeManager`).
2. Avviare **KaraokeManager** dal menu Start o dal collegamento desktop.
3. Database, download e log restano in `data\`, `media\` e `logs\` accanto al programma.

Non serve Python, pip, VLC, mpv o ffmpeg separati: sono già inclusi nel pacchetto.

### Aggiornamenti online (portatile / installazione Windows)

Dalla **2.2.6** in poi gli aggiornamenti sono chirurgici: la prima installazione resta `KaraokeManager-Setup.exe`, poi l'app scarica solo i file cambiati.

1. All'avvio controlla GitHub (al massimo ogni 24 h).
2. Se c'è una versione nuova, il pulsante diventa **Aggiorna a X.Y**.
3. **Un solo click** → download, chiusura app, copia dei file cambiati (libreria e impostazioni restano).

Il delta non include e non cancella `data\`, `media\`, `logs\` né `github_update_token.txt`.

Il repository degli aggiornamenti è **https://github.com/strazzeracommerciale/karaokapp** (pubblico). L'app non ha bisogno di un token per leggere le release. Se il repo viene reso privato, serve un Personal Access Token con permesso **Contents: Read** nel secret GitHub Actions `KAROKAPP_UPDATE_TOKEN`: la build lo include in `github_update_token.txt`.

**Prima installazione della 2.2.4:** le versioni precedenti cercavano il repository con il nome sbagliato (`karokapp`) e mostravano errore 404. Installa **una volta** `KaraokeManager-Setup.exe` della release **v2.2.4**. Da lì il pulsante Aggiorna funziona da solo.

Pubblicare una release:

1. Allinea `APP_VERSION` in `config.py` e `build/installer.iss`.
2. Esegui `python build/update_package.py verify --dist dist/KaraokeManager`.
3. Commit, push, tag `v3.0.2` (o successivo), push del tag.
4. Se il repo è privato, imposta il secret `KAROKAPP_UPDATE_TOKEN`.
5. Il workflow `release-windows.yml` allega `KaraokeManager-Setup.exe`, `manifest.json` e l'eventuale delta alla GitHub Release.

Prima del tag si può lanciare **Actions → Build Windows**: scarica mpv, costruisce l'installer e verifica il pacchetto, senza pubblicare. Lo stesso controllo parte anche a ogni push su `main`.

Per saltare la creazione dell'installer: `.\build\build_windows.ps1 -SkipInstaller`

Per VLC installato in percorso non standard: `.\build\build_windows.ps1 -VlcPath "D:\VLC"`

## Tono dal vivo

In karaoke, su Windows, il tono si cambia a brano partito. Il primo scostamento accende Rubber Band in mpv; i clic successivi aggiornano solo il pitch. Tornare a zero spegne il filtro, così l'originale non viene rielaborato. Dettaglio: [`docs/PITCH_SHIFT_ROADMAP.md`](docs/PITCH_SHIFT_ROADMAP.md).

## macOS — in standby

La release macOS è **sospesa**. Su Mac compaiono troppi ostacoli (Gatekeeper, VLC Intel vs Apple Silicon, strumenti di sviluppo) rispetto al tempo disponibile.

**Piattaforma supportata per l'uso operativo: Windows** (`KaraokeManager-Setup.exe`).

Il codice resta cross-platform (`python main.py` in sviluppo su Mac resta possibile, con VLC). Script e workflow GitHub per il `.dmg` restano nel repo ma la build **non parte più automaticamente**; si riprenderà solo se servirà davvero.

## Struttura del progetto

Architettura a 4 layer:

| Layer | Cartella | Responsabilità |
|-------|----------|----------------|
| **UI** | `ui/` | Widget PyQt6, finestre, segnali utente |
| **Service** | `services/` | Logica applicativa, orchestrazione, stato |
| **Engine** | `engines/` | mpv su Windows, VLC su macOS, yt-dlp, ricerca fuzzy, display |
| **Data** | `db/` | Schema SQLite, migrazioni, persistenza |

Documentazione dettagliata: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

## Licenza

Distribuito sotto licenza MIT. Vedi [LICENSE](LICENSE).
