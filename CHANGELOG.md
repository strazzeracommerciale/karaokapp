# Registro versioni

Lavoro sulla copia locale. Ogni versione elenca cosa è stato aggiornato, aggiunto o corretto
rispetto alla precedente. La pubblicazione su GitHub avviene solo quando viene chiesta.

La versione 3.0.2 è la release corrente.

## 3.0.2

- Corretto la ricerca locale: compaiono solo i brani con file presente, e restano fuori i titoli che non contengono le parole della ricerca. Prima una riga senza video poteva uscire come `[LOCAL]` e un titolo lontano passava lo stesso.
- Corretto il download automatico in coda: se il video YouTube non c'è più, resta un solo avviso di riproduzione. Prima si aprivano due finestre per lo stesso errore.
- Corretto Rimuovi in coda: se nessuna riga è selezionata, toglie il primo brano. Prima il pulsante non faceva nulla.
- Aggiornato DJ e Preparazione: chiudendo la finestra si spegne anche il processo mpv di quella finestra. Prima restava acceso insieme al karaoke e al sottofondo.
- Corretto il download YouTube: file e metadati arrivano dalla stessa richiesta di rete. Prima ogni brano leggeva titolo e durata, poi rifaceva la stessa lettura per scaricare. Il file prende il nome Artista - Titolo dopo il download.
- Aggiornato l'overlay HDMI: colori e corpi dell'annuncio arrivano dai fogli di stile di tema e skin. Prima erano scritti a mano nella finestra del televisore.
- Aggiornata la documentazione: README, architettura e nota sul tono descrivono mpv su Windows e il cambio di tonalità a brano partito. Su macOS resta VLC, in standby.
- Aggiunta una build Windows di prova in CI, avviabile a mano e sul push in main, che scarica mpv e verifica il pacchetto senza pubblicare una release.
- Aggiunta la skin Plancia serata, selezionabile da File → Skin insieme alla Classica. Il palco mostra chi canta e il brano, la coda diventa a schede e il sottofondo scende in basso. All'avvio riparte la skin usata alla chiusura precedente. Altre skin si potranno aggiungere allo stesso menu.
- Corretto lo slider di scorrimento: la durata del brano torna ad arrivare dalla cache di mpv, quindi spostare la barra fa avanzare o tornare indietro il brano. Prima l'evento di durata poteva perdersi insieme alla risposta del comando, la barra si muoveva e il brano restava fermo.
- Corretto il secondo schermo: il confronto usa la posizione stimata dei due lettori e ignora scarti sotto i 400 ms. Prima, sul portatile, cache sfasate facevano saltare il TV anche di 160–280 ms, più volte al minuto.
- Corretto il dialogo con mpv: posizione, durata e fine brano arrivano come eventi, senza tre richieste ogni quarto di secondo. Se gli eventi si fermano, resta una lettura di riserva con attesa più lunga.
- Aggiornato il cambio di tono: il primo scostamento accende Rubber Band, i clic successivi cambiano solo il pitch. Tornare all'originale spegne di nuovo il filtro. Il buffer audio sale a 1 secondo, così il primo innesto lascia meno buchi.
- Corretto il download in background: la priorità del thread si abbassa davvero. Prima Windows rispondeva errore 6 perché l'handle del thread era troncato.
- Corretto il dialogo con mpv: posizione e durata si leggono fuori dal thread dell'interfaccia e, se mpv non risponde, restano gli ultimi valori validi. Prima un ritardo poteva bloccare la UI e far saltare i ±5 secondi verso l'inizio.
- Aggiornato l'avvio: i lettori DJ e Preparazione partono solo quando si apre la relativa finestra o si ascolta un brano. Il secondo schermo non avvia il controllo di sincronia finché non carica un video.
- Aggiornato il cambio di tono: i clic rapidi si raggruppano e l'etichetta mostra il valore che mpv ha davvero accettato.
- Corretto il ritorno del secondo schermo: alla riaccensione il video parte dalla posizione del brano in corso, senza passare da zero.
- Corretto ricerca e YouTube: una nuova ricerca non aspetta più quella precedente, lo stream si risolve in background, ogni thread usa la propria connessione al database e download/ffmpeg lavorano a priorità più bassa della riproduzione.
- Corretto l'audio a tonalità originale: Rubber Band resta spento finché non si cambia il tono, così la voce non viene rielaborata.
- Corretto il secondo schermo: usa la decodifica hardware e, se il brano è già caricato, salta al punto giusto invece di restare indietro. Prima, su questo portatile, il video TV si bloccava e poi saltava anche di decine di secondi.
- Aggiornato il cambio di tono: il filtro si ricostruisce ancora, perché mpv non accetta il cambio al volo, ma parte solo quando il tono non è zero e il secondo schermo non occupa più il processore in software.

## 3.0.1

- Corretto «Inizia da qui»: il punto di inizio veniva passato a mpv nel campo sbagliato, il caricamento rispondeva «invalid parameter» e il brano non partiva più. Il punto già salvato resta valido.

## 3.0.0

- Aggiornato il motore di riproduzione su Windows: al posto di VLC c'è mpv con Rubber Band. Il tono si cambia a brano partito, un semitono alla volta, da −5 a +5, senza cambiare la velocità. Su macOS resta VLC.
- Aggiunti i pulsanti del tono sotto i controlli del brano karaoke.
- Aggiornato il secondo schermo: il lettore resta acceso quando il monitor si spegne e, alla riaccensione, si aggancia una volta sola alla posizione del brano.
- Corretto il sottofondo: scegliendo il file la musica parte subito, se in quel momento non c'è un brano karaoke in corso.
- Aggiornata la build Windows: il pacchetto include lo stesso mpv provato in ascolto (28 settembre 2026, senza AVX2), più vulkan-1.dll e d3dcompiler_43.dll.

## 2.2.8

- Aggiunta la barra dei menu in alto: File, Visualizza, Aiuto. I pulsanti della serata restano al loro posto.
- Aggiunto in File: Sfoglia libreria, Importa libreria, Esporta libreria, Esci.
- Aggiunto in Visualizza: tema chiaro, tema scuro, monitor esterno, consolle DJ, preparazione.
- Aggiunto in Aiuto: Cerca aggiornamenti e Informazioni, che mostra il numero di versione.
- Aggiornato il riconoscimento di artista e titolo. Il programma non si fida più di un solo formato: cerca il brano nel catalogo iTunes e lo accetta solo se artista e titolo compaiono entrambi nel titolo originale del video. Una prova su 51 brani di canali diversi ha dato artista e brano giusti, senza nomi invertiti e senza tag dei canali. Se il catalogo non conferma, il brano resta senza spunta. Una correzione già confermata a mano non viene sovrascritta.
