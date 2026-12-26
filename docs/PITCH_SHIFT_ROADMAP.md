# Tono dal vivo (pitch)

## Scope
Solo modalità karaoke. Non si applica alla modalità DJ.

Su Windows il tono si cambia durante la riproduzione, senza preparare un file
temporaneo e senza cambiare la velocità del brano.

## Motore
Su Windows la riproduzione karaoke usa mpv con Rubber Band.

- Intervallo: da −5 a +5 semitoni
- A tono 0 il filtro è spento: l'audio originale non viene rielaborato
- Il primo scostamento inserisce `@rb:rubberband=pitch-scale=…:formant=preserved`
- I clic successivi aggiornano solo il pitch (`af-command`)
- Tornare a 0 toglie di nuovo il filtro
- I clic ravvicinati sono raggruppati (`PITCH_DEBOUNCE_MS`)
- L'etichetta mostra il valore che mpv ha davvero accettato

Il rapporto di frequenza è `2^(semitoni/12)`. Il formante resta preservato,
così la voce non sale di timbro insieme alla nota.

## Flusso
1. L'operatore preme +/− o azzera il tono sul player
2. `MainWindow` accumula il valore e aspetta la pausa breve dei clic
3. `PlayerService.set_semitones()` passa il valore al motore
4. mpv applica Rubber Band sul lettore che ha l'audio
5. Il secondo schermo resta senza audio e segue la posizione del primario

Su macOS, in standby, la riproduzione resta su VLC e il tono dal vivo non è
il flusso operativo.

## Cosa non si fa più
La prima ipotesi era un pre-processing con pedalboard prima di passare il file
a VLC, con un temporaneo `km_proc_` e nessun cambio a brano partito. Quel
vincolo non vale più: il cantante può correggere il tono mentre il brano è
in onda.

## Verifica
`tests/smoke/test_mpv_live.py` apre un file locale, controlla durata, seek,
cambio di tono e il lettore secondario senza audio.
