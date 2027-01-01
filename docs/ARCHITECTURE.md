# Architettura KaraokeManager

KaraokeManager è organizzato in **4 layer** con dipendenze unidirezionali:
UI → Service → Engine → Data. Nessun layer inferiore importa da quelli superiori.

## Schema a layer

```
┌─────────────────────────────────────────────────────────────────────┐
│                              UI (PyQt6)                             │
│  main_window  search_widget  queue_widget  hdmi_window              │
│  dj_console_window  dj_runtime_widget  dj_library_widget  ...       │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ segnali / chiamate dirette
┌──────────────────────────────▼──────────────────────────────────────┐
│                            SERVICE                                  │
│  player_service  queue_service  library_service  playlist_service   │
│  search_service  download_service  filler_service                   │
│  app_mode_service  karaoke_playback_flow  dj_playback_flow          │
│  dj_runtime_service  external_display_coordinator                   │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ astrazione su engine e DB
┌──────────────────────────────▼──────────────────────────────────────┐
│                            ENGINE                                   │
│  mpv_engine (Windows/macOS)  vlc_engine  ytdlp_engine                │
│  search_engine  display_manager                                     │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ SQL / file system
┌──────────────────────────────▼──────────────────────────────────────┐
│                             DATA                                    │
│  db_core  schema.sql  (SQLite: tracks, playlists, sessions, ...)   │
└─────────────────────────────────────────────────────────────────────┘
```

Il punto di ingresso `main.py` costruisce il grafo delle dipendenze, collega i
segnali Qt e avvia il loop eventi. Non contiene logica di dominio.

Su Windows e macOS la riproduzione usa mpv.

---

## Moduli principali per layer

### UI (`ui/`)

| Modulo | Ruolo |
|--------|-------|
| `main_window.py` | Finestra principale karaoke: player, coda, ricerca, libreria, tono |
| `video_output_widget.py` | Riquadro anteprima: HWND su Windows, widget OpenGL Qt su macOS |
| `search_widget.py` | Ricerca unificata locale + YouTube (karaoke) |
| `queue_widget.py` | Visualizzazione e gestione coda sessione |
| `playlist_widget.py` | CRUD playlist karaoke |
| `library_widget.py` | Catalogo brani karaoke |
| `hdmi_window.py` | Output video su monitor esterno e overlay di annuncio |
| `skin_service.py` | Skin Classica / Plancia serata, persistenza all'avvio |
| `theme_service.py` | Tema chiaro/scuro e foglio di stile della skin attiva |
| `dj_console_window.py` | Finestra DJ autonoma (tab Runtime / Libreria / Playlist / Ricerca) |
| `dj_runtime_widget.py` | Coda runtime DJ in memoria |
| `dj_library_widget.py` | Import e scan catalogo DJ |
| `dj_playlist_widget.py` | Playlist persistenti DJ |
| `dj_search_widget.py` | Ricerca e download YouTube DJ |

### Service (`services/`)

| Modulo | Ruolo |
|--------|-------|
| `player_service.py` | Riproduzione primaria + secondaria, tono, segnali track |
| `queue_service.py` | Coda karaoke per sessione corrente |
| `library_service.py` | Catalogo brani, import/scan, filtro `track_type` |
| `playlist_service.py` | Playlist persistenti con validazione `mode` |
| `search_service.py` | Ricerca asincrona (worker Qt), trigger download |
| `download_service.py` | Download yt-dlp in background, metadati dalla stessa richiesta |
| `filler_service.py` | Sottofondo automatico tra i brani karaoke |
| `app_mode_service.py` | Stato condiviso modalità `karaoke` / `dj` |
| `karaoke_playback_flow.py` | Flow controller comandi playback karaoke |
| `dj_playback_flow.py` | Flow controller comandi playback DJ |
| `dj_runtime_service.py` | Runtime DJ in memoria (shuffle, loop, coda) |
| `external_display_coordinator.py` | Coordinamento dual monitor e HDMI |

### Engine (`engines/`)

| Modulo | Ruolo |
|--------|-------|
| `mpv_engine.py` | Motore Windows e macOS: embed `--wid` su Windows; su macOS anteprima libmpv nel widget Qt e TV che copre lo schermo esterno senza Space a schermo intero, cache eventi, tono Rubber Band |
| `mpv_lib.py` | Carica libmpv nel processo Qt su macOS: un mpv separato non può incorporarsi nella NSView |
| `vlc_engine.py` | Wrapper python-vlc, usato solo se manca mpv |
| `ytdlp_engine.py` | Stream, download e metadati YouTube in un solo `extract_info` quando si scarica |
| `search_engine.py` | Ricerca fuzzy locale + query YouTube per `track_type` |
| `display_manager.py` | Enumerazione schermi disponibili |

### Data (`db/`)

| Modulo | Ruolo |
|--------|-------|
| `db_core.py` | Connessione SQLite, migrazioni, backup |
| `schema.sql` | Schema: `tracks`, `playlists`, `playlist_tracks`, `sessions`, … |

---

## Decisioni architetturali

### Dual monitor — secondo lettore senza audio

Il player usa due istanze dello stesso motore:

- **Primario**: audio + video nel widget principale (`MainWindow`)
- **Secondario**: solo video su `HdmiWindow`

Su Windows e macOS `MpvEngine.clone()` crea un secondo processo mpv con `--no-audio`,
agganciato all'orologio del primario.
Il secondario non usa `set_mute()`: il silenzio è garantito all'avvio del lettore.

Alla riaccensione HDMI il secondario riparte dalla posizione del brano in corso.
Il processo mpv del secondo schermo non viene chiuso quando il monitor
si spegne: resta in pausa e, al ritorno, fa un solo salto.

### Tono dal vivo

Solo karaoke, su Windows e macOS. `PlayerService.set_semitones()` arriva a mpv.
A tono zero Rubber Band è spento. Il primo scostamento inserisce il filtro;
i clic successivi aggiornano il pitch. L'intervallo è −5…+5 semitoni.
La velocità è indipendente, da 50% a 150%. I clic rapidi del tono sono
raggruppati (`PITCH_DEBOUNCE_MS`). Ogni nuovo brano riparte da tono 0 e
velocità 100%, salvo richiamo da playlist: lì `playlist_tracks` conserva
`pitch_offset` e `tempo_ratio`, e la coda li riprende solo se
`playlist_id` è valorizzato.

### Download YouTube

`DownloadService` scarica il file e legge titolo, artista e durata dalla stessa
risposta yt-dlp. Il file arriva prima con l'id YouTube, poi prende il nome
`Artista - Titolo [id]`. `extract_metadata()` resta per l'aggiornamento
dell'archivio, che non scarica di nuovo il video.

### Database unico con `track_type`

Un solo file SQLite (`data/karaoke.db`) per karaoke e DJ. La colonna `track_type`
(`'karaoke'` | `'dj'`) separa i cataloghi a livello di query. Stesso path fisico
può esistere come entrambi i tipi; le playlist validano `mode` ↔ `track_type`.

### Finestra DJ separata

`DjConsoleWindow` è una finestra autonoma (`Qt.Window`), non un pannello di
`MainWindow`. Il toggle avviene in `main.py` via segnale `dj_console_toggle_requested`
(show/hide). La geometria è persistita in `QSettings`.

### Flow controller separati

`KaraokePlaybackFlow` e `DjPlaybackFlow` sono controller distinti. Entrambi
ricevono gli eventi player, ma agiscono solo quando `AppModeService.get_mode()`
corrisponde. Questo evita accoppiamento tra coda karaoke e runtime DJ.

### `AppModeService` condiviso

Un'unica istanza di `AppModeService` è iniettata in `MainWindow`, `DjConsoleWindow`
e nei flow controller. Il cambio modalità propaga `mode_changed` a tutti i
consumatori (pill UI, abilitazione controlli player, guard nei flow).

### Skin e overlay HDMI

`SkinService` ripristina all'avvio la skin salvata alla chiusura. I fogli QSS
descrivono anche l'overlay HDMI (`hdmiOverlay`, `hdmiLogo`, `hdmiTitle`, `hdmiSinger`,
`hdmiNext`): l'annuncio sul televisore resta scuro e a caratteri grandi.
Quando non c'è un filmato, Stop compreso, il televisore mostra il logo
`assets/karaoke_manager_logo.png` invece del desktop o di uno schermo nero.
Su macOS il filmato del televisore resta sullo Space normale. A riposo il logo
sta sopra mpv e copre il televisore prima che il filmato si nasconda.

---

## Bootstrap (`main.py`)

Ordine di avvio:

1. Migrazione DB + servizi core (senza player)
2. `SkinService` + `ThemeService`, poi `MainWindow` + `HdmiWindow` + coordinatori
3. Engine mpv + yt-dlp + `SearchService` karaoke e DJ (download condiviso)
4. `DjConsoleWindow` con tutte le dipendenze
5. Wiring segnali, `set_player`, `show()`, inizializzazione HDMI

I lettori DJ e Preparazione partono solo quando si apre la relativa finestra
o si ascolta un brano.

In modalità `--dry-run` il motore video è disabilitato; `_DryRunDownloadService`
espone gli stessi segnali Qt di `DownloadService` per compatibilità con la consolle DJ.
