# Registro versioni

Lavoro sulla copia locale. Ogni versione elenca cosa è stato aggiornato, aggiunto o corretto
rispetto alla precedente. La pubblicazione su GitHub avviene solo quando viene chiesta.

La versione 3.0.3 è la release corrente.

## 3.0.3

- Corretto su macOS lo stream YouTube: video e audio partono insieme anche quando YouTube li manda separati. Prima l'anteprima riceveva l'elenco audio come testo JSON, mpv non apriva la traccia e restava solo il filmato muto.
- Corretto su macOS il mute dell'anteprima: se CoreAudio non ha ancora elencato il flusso ma l'uscita è il jack o le cuffie, l'audio si sblocca. Prima il lettore restava muto e in serata sembrava che il brano non fosse partito.
- Aggiornato l'avvio: se il monitor esterno era acceso, al riavvio il televisore torna subito sul brano. Prima restava spento e sul TV il brano sembrava non partire.
- Corretto su macOS l'audio delle cuffie integrate: l'uscita jack viene riconosciuta anche con l'identificativo BuiltInHeadphoneOutputDevice.
- Aggiunto sul desktop del Mac il collegamento a KaraokeManager, così il programma si riapre anche dopo una reinstallazione.
- Aggiunto sul televisore il logo di KaraokeManager quando non c'è un filmato: resta visibile tra un brano e l'altro e dopo Stop. Prima per un momento compariva il desktop, e dopo Stop il TV restava nero. Il filmato resta sullo stesso schermo del logo, così Stop e Skip non scoprono il desktop.
- Corretto il tono: caricare un nuovo brano riporta la tonalità a 0. Prima l'impostazione restava anche sui brani successivi.
- Aggiunto in playlist il salvataggio di tonalità e velocità: valgono solo se il brano è richiamato da quella playlist, non dalla libreria. Accanto al titolo compaiono tono e percentuale quando non sono quelli originali.
- Aggiunto il controllo velocità in karaoke, a passi del 5% tra 50% e 150%, senza cambiare il tono.
- Corretto Skip su macOS: dopo il salto l'annuncio resta sul televisore e, al Play, il filmato torna a schermo intero. Prima una finestra HDMI finiva a sinistra del Mac e copriva i tasti, e il brano successivo partiva senza video perché il lettore del TV era rimasto senza traccia.
- Corretto il cambio skin durante un brano: passare alla Plancia non chiude più il programma e il lettore del televisore si spegne con la finestra. Prima il riquadro OpenGL veniva spostato mentre mpv disegnava ancora, e il processo usciva.
- Corretto Spazio: con un brano annunciato e pronto, la barra avvia la riproduzione anche se il cursore è nel campo Cerca. Prima lo spazio finiva nel testo e il brano restava fermo.
- Corretto l'anteprima su macOS: il video è incorporato nel riquadro Qt, come su Windows. Si ingrandisce e si ripristina con un click sul filmato, con Alt+X o con Esc. Prima mpv apriva una finestra propria sopra l'interfaccia, perché un processo separato non può disegnare nel widget del programma.
- Corretto l'anteprima su macOS: i comandi al lettore non bloccano più l'interfaccia, e chiudere la finestra spegne anche il video incorporato. Prima il programma poteva restare fermo o aperto dopo la chiusura.
- Corretto l'anteprima su macOS: il lettore incorporato non apre più una finestra propria «No file - mpv». Prima `force-window` creava quella finestra anche con il video agganciato al riquadro Qt.
- Corretto l'anteprima su macOS: il filmato parte e resta nel riquadro, e un click lo ingrandisce o lo ripristina anche mentre mpv è agganciato. Prima il thread principale restava fermo sul controllo audio mentre il video aspettava Cocoa, e il click non arrivava al programma.
- Corretto l'anteprima su macOS: il video è disegnato nel widget Qt dell'interfaccia, e il riquadro si ingrandisce o si comprime con il click, Alt+X o Esc. Prima mpv 0.42 apriva una finestra propria 360×240, perché quella versione su Mac non incorpora ancora il video nella vista del programma.
- Corretto il monitor esterno su macOS: se un brano è già caricato, all'accensione il televisore lo riceve anche quando il controllo di riproduzione non risultava attivo. Prima mpv del televisore partiva e restava senza filmato.
- Corretto l'anteprima su macOS: il video segue subito la finestra del programma quando la si sposta o ridimensiona, e torna sul riquadro se la finestra mpv si allontana. Prima restava alle vecchie coordinate dello schermo fino al controllo successivo, e una volta spostata non rientrava.
- Corretto il video su macOS: all'accensione del monitor esterno il filmato va a schermo intero sul televisore, senza pezzi fuori margine. L'anteprima sul portatile resta nel riquadro del programma e non si può trascinare. Prima la geometria insieme allo schermo TV spostava la finestra oltre il bordo, l'anteprima nasceva 30 punti più in basso per la menu bar e restava una finestra mpv slegata, perché Accessibilità non spostava il pacchetto installato. Lo schermo intero parte solo dopo che la finestra è già sul televisore, così la consolle sul Mac resta visibile.
- Corretto Aggiorna: il pulsante interroga sempre GitHub e installa l'ultima release, anche se nello stesso giorno ne sono uscite più di una. Se la versione è già quella pubblicata ma i file della release sono stati sostituiti, confronta gli hash del manifest con l'installazione e applica il delta o il pacchetto aggiornato. Prima un controllo restava in cache fino a 24 ore e, a parità di versione, diceva che il programma era già aggiornato.
- Aggiunto in coda l'avanzamento del download YouTube: percentuale sulla riga e una barra sottile sotto il titolo, così si vede se il brano è pronto prima di farlo partire. Prima compariva solo «in download», senza sapere quanto mancava.
- Corretto l'uso senza rete: ricerca, download e stream YouTube si fermano dopo un timeout breve. I brani locali restano cercabili e riproducibili, e la coda segnala che YouTube non è raggiungibile senza bloccare la serata.
- Aggiunto il pacchetto macOS: un Mac Apple Silicon scarica `KaraokeManager-3.0.3-macOS-arm64.dmg` dalla release GitHub, apre il disco e trascina KaraokeManager in Applicazioni. Prima la release pubblica aveva solo l'installer Windows.
- Debito tecnico: sul Mac, se uno script di prova chiede ad Accessibilità l'intero albero Qt (`entire contents`), Python 3.12 può uscire con SIGSEGV in libqcocoa. L'uso normale della consolle non riproduce il crash. Le prove devono leggere solo finestra, pulsanti e una riga di lista.
- Corretto Play/Pause a riposo: se non c'è un brano karaoke, il sottofondo continua. Prima il pulsante lo metteva in pausa e la musica restava muta.
- Corretto Stop nella consolle DJ: titolo e artista tornano a «Nessun brano». Prima restava visibile l'ultimo brano fermato.
- Corretto l'ascolto in Preparazione: il sottofondo si mette in pausa e riprende allo stop. Prima le due musiche potevano sovrapporsi, e dopo un altro stop il sottofondo restava spento.
- Corretto il sottofondo: se il karaoke parte e si ferma durante la dissolvenza, la musica di pausa riprende. Prima restava in pausa a volume zero, perché la ripresa veniva ignorata finché il fade non era finito.
- Corretto le frecce su macOS: destra e sinistra spostano il brano, su e giù cambiano il volume. Prima Qt le leggeva come tasti del tastierino e le scorciatoie non partivano.
- Corretto il controllo aggiornamenti su macOS: se manca il pacchetto, l'avviso indica il dmg Mac. Prima il log cercava l'installer Windows.
- Corretto Sfoglia libreria: ogni riga mostra di nuovo titolo e artista. Prima, sul Mac, una riga sì e una no restava coperta da un riquadro bianco.
- Corretto l'avvio su macOS: la finestra principale si apre a schermo intero e l'anteprima resta agganciata al riquadro video. A brano fermo le finestre mpv spariscono, e al riavvio il televisore torna coperto. Prima il programma restava in una finestra piccola e mpv, sul Retina, nasceva a metà misura e restava a galleggiare sul desktop.
- Aggiornato l'audio di karaoke e sottofondo: mpv parte muto, si sblocca solo quando CoreAudio sta davvero sul jack analogico e ci torna in silenzio se il sistema o un cambio dispositivo prova a spostarlo. Prima la proprietà di mpv poteva restare sul jack mentre il TV riceveva l'audio, e reimpostare lo stesso dispositivo non riagganciava l'uscita.
- Corretto il monitor esterno su macOS: da quando è acceso la finestra del televisore sta sopra la menu bar, così spariscono File, Modifica e il desktop. Prima quelle voci restavano visibili in alto.
- Corretto il video su macOS: il televisore resta sullo Space normale, mpv nasce già su quello schermo senza `--wid` e copre l'immagine. Prima il fullscreen nativo e `--wid` lasciavano la finestra fuori schermo, e il TV restava nero.
- Aggiunto su macOS lo stesso motore mpv di Windows: socket Unix, video incorporato, tono dal vivo da −5 a +5 e clone senza audio per il secondo schermo. Prima fuori da Windows partiva VLC e i controlli del tono restavano spenti.
- Corretto l'avvio su macOS: libVLC si carica solo se serve un motore VLC. Prima il VLC Intel installato sul Mac bloccava l'avvio anche con mpv.
- Corretto la chiusura su macOS: chiudere la finestra principale spegne anche mpv. Prima il processo usciva senza cleanup e il lettore restava acceso.
- Corretto la ricerca locale: una query come «occhi di gatto» trova il brano anche in una libreria grande. Prima restavano solo i primi cinque titoli fuzzy, spesso scartati, e il risultato giusto spariva.
- Aggiornata la skin Plancia: su macOS usa i font di sistema Apple, con Segoe UI di riserva su Windows. Prima Qt cercava Segoe UI, assente sul Mac, e perdeva tempo a sostituirla.
- Aggiornati i fogli di stile: su macOS l'interfaccia usa i font Apple, su Windows Segoe UI. Prima Qt cercava famiglie assenti e perdeva tempo a sostituirle.
- Corretto l'avvio del pacchetto macOS: il controllo iniziale cerca mpv.app e ffmpeg. Prima pretendeva le librerie VLC e ffmpeg.exe, quindi l'app frozen sul Mac si sarebbe fermata subito.
- Aggiornata la build macOS: il pacchetto `.app` include mpv.app e ffmpeg arm64. Prima copiava VLC e non poteva riprodurre con tono dal vivo.
- Aggiunto su macOS il pulsante Aggiorna: scarica il `.dmg` della release e sostituisce l'app dopo la chiusura, senza toccare libreria e database. Prima gli aggiornamenti online esistevano solo su Windows.
- Aggiornata la documentazione: README, architettura e nota sul tono descrivono mpv anche su macOS.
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

## 3.0.2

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
