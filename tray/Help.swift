// Spiegazioni delle voci di configurazione, mostrate dal pulsante "i" nella finestra Impostazioni.
// Chiave: "sezione.voce" (la sezione e' la chiave in config.json, "telecamera" per le camere,
// "" per Generale); se manca si usa la sola "voce".

let helpTexts: [String: String] = [
    "filtro_nebbia.modalita": L("""
Con la nebbia la luce a infrarossi della telecamera illumina le goccioline: l'immagine diventa un velo grigio e il \
riconoscimento può scambiare per una persona cose ferme (un tetto, un cespuglio).
Automatico: il programma misura la nebbia nell'immagine ogni pochi secondi e accende il filtro solo quando c'è. \
Acceso: sempre attivo. Spento: mai.
"""),
    "filtro_nebbia.sensibilita": L("""
Quanto è severo il filtro quando è attivo. Più a destra: servono figure più sicure e chi resta fermo viene \
scartato anche quando il modello è abbastanza convinto; al massimo serve anche un voto in più alla seconda verifica. \
Troppo a destra si rischia di perdere una persona lontana e immobile nella nebbia.
"""),
    // ------------------------------------------------------------ Generale
    "cartella_registrazioni": L("""
        Cartella in cui vengono salvate le registrazioni. Dentro ci sarà una cartella per ogni telecamera, \
        con anno/mese/giorno (filmati continui ed EVENTS), CLIP e SCREENSHOT.
        Il simbolo ~ indica la tua cartella utente (es. ~/Movies/SentiaVMS, la cartella Filmati).
        Scegliendo un'altra cartella, al «Salva» l'app ci sposta da sola le registrazioni già fatte (e l'archivio \
        dell'analisi, se sta qui dentro): sullo stesso disco è immediato, su un altro disco copia mentre la sorveglianza \
        continua, la ferma solo per un momento alla fine e cancella gli originali solo dopo aver controllato la copia. \
        Se lo spostamento non si può fare (spazio insufficiente, disco non scrivibile) non si tocca niente e lo si dice qui.
        """),
    "cartella_analisi": L("""
        Cartella dell'archivio permanente dell'analisi: persone, veicoli, comportamenti, classificazioni e prove che \
        hai tenuto. Se non la scegli sta dentro la cartella delle registrazioni (cartella FORENSE).
        Può stare su un altro disco, anche esterno, purché sempre collegato: senza il disco l'analisi si ferma. Una \
        cartella di rete no (i database non ci funzionano bene).
        Al «Salva» l'app ci sposta da sola l'archivio, controlla ogni file con la sua impronta e i database, e solo \
        dopo cancella la copia di prima.
        """),
    "giorni_conservazione_predefiniti": L("""
        Quanti giorni di registrazioni tenere per le telecamere che non hanno un valore proprio.
        1 = si tengono oggi e ieri; i giorni più vecchi (filmati continui ed EVENTS) vengono cancellati \
        in automatico ogni 10 minuti. Clip e screenshot non vengono mai cancellati in automatico.
        """),
    "spazio_libero_minimo_gb": L("""
        Spazio libero minimo sul disco, in GB. Se si scende sotto, il programma cancella i giorni di \
        registrazione più vecchi (mai quello di oggi) finché non torna sopra la soglia.
        Protegge il Mac dal riempimento del disco.
        """),
    "resta_in_background": L("""
        Acceso: chiudere la finestra (pulsante rosso, ⌘W, ⌘Q o «Esci» dal Dock) chiude solo la finestra; restano \
        l'icona nella barra dei menu, la sorveglianza e il bot Telegram. Per chiudere tutto si usa la voce dell'icona \
        «Esci da SentiaVMS…».
        Spento: chiudere la finestra chiude tutto il programma, sorveglianza compresa, sempre dopo una conferma.
        Vale subito dopo «Salva».
        """),
    "modello_scelta": L("""
    SentiaVMS usa un modello di intelligenza artificiale per controllare ogni rilevamento prima di avvisarti (la «seconda verifica») e per l'assistente in chat.
    Modello completo: il più accurato, riduce molto i falsi allarmi; occupa circa 60 GB di memoria e serve un Mac che ne abbia almeno 96.
    Modello leggero: funziona bene anche su Mac con meno memoria (da 24 GB), ma sbaglia più spesso: può scambiare più facilmente un animale o un oggetto per una persona. Con questo modello l'assistente in chat ricorda meno e richiede un Mac con almeno 32 GB.
    SentiaVMS guarda memoria, processore e grafica di questo Mac e ti dice quale ti consiglia.
    Le regole, le soglie e tutte le altre impostazioni sono le stesse con i due modelli: puoi passare dall'uno all'altro quando vuoi, senza riavviare niente. Al cambio puoi liberare lo spazio del modello che non usi più (per riusarlo andrà scaricato di nuovo) oppure tenerlo.
    """),
    "cerca_aggiornamenti": L("""
        Acceso: all'avvio e poi ogni ora l'app chiede al sito del progetto (GitHub) qual è l'ultima versione \
        pubblicata. La richiesta non contiene niente di tuo: né impostazioni, né nomi, né immagini.
        Se c'è una versione nuova compare un pallino accanto all'icona e sulla voce in fondo al menu: da lì vedi \
        cosa cambia e decidi tu se e quando installarla.
        Spento: nessun controllo automatico; puoi sempre controllare a mano dalla stessa voce del menu.
        Vale subito dopo «Salva».
        """),
    "apri_all_accesso": L("""
        Acceso: quando entri nel Mac SentiaVMS parte da sola, con la sola icona nella barra dei menu (finestra chiusa), e \
        accende la sorveglianza: analizzano le telecamere accese nelle impostazioni, le altre restano spente.
        Spento: dopo l'accesso al Mac non c'è sorveglianza finché non apri SentiaVMS.
        Vale dal prossimo accesso, dopo «Salva».
        """),
    "ffmpeg": L("Percorso del programma ffmpeg usato per leggere gli stream. Vuoto = quello installato con Homebrew."),

    // ------------------------------------------------------------ Eventi e spezzoni
    "eventi.secondi_prima_rilevamento": L("""
        Secondi di video salvati PRIMA del momento in cui la persona viene rilevata.
        Sono tenuti solo in memoria (RAM), mai su disco, finché non c'è un evento.
        Esempio: 5 = lo spezzone parte circa 5 s prima del rilevamento (fino a 4 s in più per arrivare \
        a un fotogramma completo).
        """),
    "eventi.secondi_dopo_fine_rilevamento": L("""
        Secondi di video che si continuano a registrare DOPO l'ultimo rilevamento della persona.
        Se la persona ricompare in questo tempo, l'evento continua. Valori più alti = meno eventi \
        spezzati, spezzoni più lunghi.
        """),
    "eventi.soglia_confidenza": L("""
        Sicurezza minima (da 0 a 1) con cui il modello deve riconoscere una persona perché il \
        rilevamento conti. 0,5 = valore equilibrato.
        Più bassa: vede anche persone lontane o al buio, ma più falsi allarmi. Più alta: meno falsi \
        allarmi, ma può perdere persone lontane.
        """),
    "eventi.fotogrammi_conferma": L("""
        Quanti rilevamenti servono per aprire un evento, entro il tempo indicato sotto.
        Evita che un singolo fotogramma sbagliato (un'ombra, una foglia) apra un evento.
        """),
    "eventi.finestra_conferma_secondi": L("""
        Tempo entro cui devono avvenire i rilevamenti richiesti per aprire un evento.
        Esempio: 3 rilevamenti entro 2 secondi.
        """),
    "eventi.fotogrammi_al_secondo_analisi": L("""
        Quanti fotogrammi al secondo vengono analizzati dal modello per ogni telecamera.
        5 = buon compromesso. Più alto = reazione più rapida ma più carico sul Mac.
        """),
    "eventi.altezza_minima_persona_px": L("""
        Altezza minima (in pixel, riferita allo stream principale 2880x1616) di una figura per \
        essere considerata. Scarta rilevamenti minuscoli e lontanissimi, spesso sbagliati.
        """),
    "eventi.durata_massima_secondi": L("""
        Durata massima di un evento: dopo questo tempo lo spezzone viene chiuso anche se la persona \
        è ancora presente (se resta, si apre subito un nuovo evento).
        """),
    "eventi.log_rilevamenti": L("""
        Scrive nel registro ogni figura vista e la velocità dell'analisi. Serve per le prove \
        e per la schermata Prestazioni; il registro cresce di più.
        """),

    // ------------------------------------------------------------ Riconoscimento persone
    "riconoscimento.modello": L("Il modello che cerca le persone nelle immagini, sul Mac. Da cambiare solo sapendo cosa si fa."),
    "riconoscimento.dispositivo": L("Dove gira il modello: la scheda grafica del Mac (consigliato) o il processore (molto più lento)."),
    "riconoscimento.tasselli": L("""
        Oltre all'immagine intera, l'inquadratura viene divisa in colonne x righe di tasselli \
        analizzati a parte: così le persone lontane (piccole) vengono viste molto meglio.
        2, 2 = 4 tasselli. Più tasselli = più precisione sulle persone lontane ma più calcolo.
        """),
    "riconoscimento.tasselli_ogni_fotogrammi": L("""
        Ogni quanti fotogrammi analizzare anche i tasselli (le persone lontane). L'immagine intera \
        (persone vicine) si analizza sempre.
        1 = tasselli a ogni fotogramma: massima attenzione alle persone lontane, ma con due telecamere la scheda grafica \
        non regge 5 fotogrammi al secondo (scende a circa 3 per telecamera).
        2 = un fotogramma sì e uno no: persone vicine a 5 al secondo, lontane a circa 2,5.
        """),
    "riconoscimento.sovrapposizione_tasselli": L("""
        Quanto si sovrappongono i tasselli (0,15 = 15%), per non tagliare a metà una persona che sta \
        sul bordo fra due tasselli.
        """),

    // ------------------------------------------------------------ Seconda verifica
    "verifica_vlm.attiva": L("""
        Seconda verifica con un modello che "guarda" l'immagine e risponde se c'è una persona, un \
        animale o altro, sul Mac. Serve a scartare cane, gatti e oggetti scambiati \
        per persone.
        Spenta: nessuna persona viene confermata, quindi l'evento «Estraneo nella proprietà» (con le sue \
        notifiche, l'allarme, le automazioni e le luci della simulazione) non scatta mai. Il rilevamento \
        dell'accecamento non dipende dalla seconda verifica.
        """),
    "verifica_vlm.modello": L("Non si sceglie più: la seconda verifica usa lo stesso modello dell'assistente, sul Mac."),
    "verifica_vlm.fotogrammi_max": L("""
        Quanti fotogrammi diversi dello stesso evento possono essere sottoposti alla verifica (un \
        voto ciascuno, circa 1,6 s per voto).
        """),
    "verifica_vlm.voti_persona_minimi": L("""
        Quanti voti "persona" servono per confermare l'evento come PERSONA.
        2 = una persona lontana, a volte vista male, viene comunque confermata; un animale quasi mai.
        La conferma serve all'evento «Estraneo nella proprietà» e all'Analisi forense.
        """),
    "verifica_vlm.intervallo_secondi": L("Tempo minimo fra due fotogrammi sottoposti alla verifica, per votare su immagini diverse."),
    "verifica_vlm.eredita_conferma_secondi": L("""
        Se un evento comincia entro questi secondi dalla fine di uno confermato PERSONA, eredita la \
        conferma (è la stessa persona che continua a muoversi).
        Evita di perdere una passeggiata spezzata in più eventi.
        """),

    // ------------------------------------------------------------ Analisi giornaliera
    "indagine.telecamere": L("""
        Le telecamere esterne di cui si raccolgono le presenze per l'analisi giornaliera. Si raccoglie solo \
        mentre la telecamera è accesa.
        """),
    "indagine.ora_elaborazione": L("""
        Ora del mattino in cui il programma rilegge la giornata finita (dall'alba all'alba) e prepara l'analisi \
        giornaliera. Scrivila come 09:30.
        """),
    "indagine.notte_fonda": L("""
        Ore della notte in cui un passaggio vale come segnale «notte fonda» nel resoconto giornaliero. Può anche \
        andare oltre la mezzanotte (per esempio dalle 23:30 alle 06:00).
        """),

    // ------------------------------------------------------------ Persone note
    "persone_note.attiva": L("""
        Acceso: se la persona confermata è riconosciuta con sicurezza come un familiare, non è un estraneo e \
        non parte nessuna notifica. Vicini e altre persone note fanno invece scattare «Estraneo nella \
        proprietà» se entrano in un'area «dentro»; nel dubbio la notifica parte. L'evento resta registrato \
        e lo ritrovi nella finestra «Analisi forense».
        Spento: nessuno viene riconosciuto, l'avviso parte per chiunque entri in un'area «dentro».
        """),
    "persone_note.probabilita_minima": L("""
        Quanto dev'essere sicuro il riconoscimento di un familiare (vestiti, colori, corporatura) perché \
        l'avviso non scatti. Più alto = più prudente: nel dubbio l'avviso parte. Fra giorni diversi \
        (vestiti cambiati) la stima si abbassa da sola.
        """),
    "persone_note.secondi_osservazione": L("""
        Quando il silenzio è possibile (di giorno, allarme disinserito, una sola persona), dopo la conferma il \
        sistema osserva la persona fino a questi secondi e raccoglie solo immagini buone (grande, intera, \
        nitida) prima di decidere se è un familiare: più affidabile, ma foto e automazioni partono \
        qualche secondo dopo. Col buio o con l'allarme inserito non aspetta mai.
        """),
    "persone_note.passaggi_simili_minimi": L("""
        Quante volte lo stesso familiare dev'essere già stato classificato da te con un aspetto simile. \
        Con 2, una sola somiglianza per caso non basta.
        """),
    "persone_note.anche_col_buio": L("""
        Spento (consigliato): col buio avvisa sempre, anche per i familiari. Di notte l'infrarosso \
        cancella i colori e il riconoscimento è meno sicuro.
        """),
    "persone_note.mai_con_centrale_armata": L("""
        Acceso (consigliato): con l'allarme inserito (o se lo stato della centrale non si legge) avvisa \
        sempre, anche per i familiari.
        """),
    "veicoli.attiva": L("""
        Acceso: le telecamere con «Riconosci auto, moto e furgoni» seguono i veicoli. Un veicolo fermo \
        (parcheggiato) non fa eventi; quando si muove (arriva, parte, passa o fa manovra) si registra uno \
        spezzone con la foto nella cartella VEICOLI del giorno. Usa lo stesso modello delle persone, senza \
        lavoro in più per la scheda grafica.
        """),
    "veicoli.notifica_telegram": L("""
        I veicoli non inviano notifiche: restano registrati per l'Analisi forense, dove si classificano. \
        Non fanno mai partire allarme, automazioni o Alexa.
        """),
    "veicoli.noti_senza_notifica": L("""
        I veicoli non inviano notifiche: questa voce cambia solo come il passaggio di un veicolo noto \
        (targa nell'elenco, al massimo un carattere diverso) viene segnato nell'Analisi forense.
        """),
    "veicoli.mai_col_buio": L("""
        I veicoli non inviano notifiche: questa voce cambia solo come il passaggio viene segnato \
        nell'Analisi forense.
        """),
    "veicoli.mai_con_centrale_armata": L("""
        I veicoli non inviano notifiche: questa voce cambia solo come il passaggio viene segnato \
        nell'Analisi forense.
        """),
    "veicoli.lettura_targhe": L("""
        Legge la targa sul Mac (nessun servizio esterno). La targa vale solo se la lettura è sicura e si \
        legge solo se è abbastanza grande nell'immagine: con un grandangolo fino a circa 7 m, con un \
        teleobiettivo fino a circa 18 m. Senza targa il veicolo si riconosce solo come suggerimento, dalla \
        forma e dal colore.
        """),
    "veicoli.confidenza_minima_targa": L("""
        Sicurezza minima della lettura (media dei caratteri) perché la targa conti per riconoscere un \
        veicolo noto o per salvarlo; in più la stessa targa deve essere letta in almeno due fotogrammi. \
        Più in alto = meno letture, ma più affidabili.
        """),
    "persone_note.anche_allarme_e_automazioni": L("""
        Non conta più: un familiare riconosciuto non è un estraneo, quindi non partono né le notifiche né \
        l'allarme né le automazioni.
        """),
    // ------------------------------------------------------------ Filtro oggetto fisso
    "oggetto_fisso.attivo": L("""
        Scarta gli "eventi" in cui il riquadro non si sposta mai e la confidenza resta bassa: tipico \
        di oggetti scambiati per persone (es. un telo o un cespuglio).
        Una persona che si ferma subito dopo un evento confermato resta comunque confermata.
        """),
    "oggetto_fisso.punteggio_massimo": L("""
        Se durante tutto l'evento la confidenza non supera mai questo valore e il riquadro non si \
        muove, l'evento è considerato un oggetto fisso.
        """),
    "oggetto_fisso.sovrapposizione_minima": L("""
        Quanto il riquadro deve restare sovrapposto alla posizione iniziale (0–1) per essere \
        considerato "fermo". 0,6 = si considera mosso appena si sposta di circa metà della sua larghezza.
        """),

    // ------------------------------------------------------------ Filtro sfocati (insetti)
    "filtro_sfocati.attivo": L("""
        Ignora i rilevamenti grandi e del tutto sfocati: moscerini, falene e ragnatele proprio davanti \
        all'obiettivo, che di notte l'infrarosso illumina e il modello può scambiare per persone.
        Una persona, anche vicina e sovraesposta dall'IR, ha comunque contorni nitidi e non viene toccata.
        """),
    "filtro_sfocati.altezza_minima_px": L("""
        Il filtro guarda solo i riquadri alti almeno così (pixel dello stream principale 2880x1616): \
        gli insetti vicini all'obiettivo appaiono grandi. Le persone lontane, piccole e naturalmente \
        poco nitide, non vengono mai scartate.
        """),
    "filtro_sfocati.nitidezza_minima": L("""
        Sotto questa nitidezza una macchia grande viene ignorata. Le persone hanno contorni nitidi e non \
        vengono toccate.
        """),

    // ------------------------------------------------------------ Notifiche Telegram
    "notifiche_telegram.bot_token": L("""
        Token del bot, dato da @BotFather in Telegram (/newbot, oppure /mybots → API Token).
        Formato: numero:lettere. Incollalo, non ricopiarlo a mano. Chi ha il token può usare il bot: \
        se finisce in mani sbagliate, rigeneralo con /revoke in BotFather.
        """),
    "notifiche_telegram.utenti": L("""
        Chi riceve le notifiche: nome utente Telegram (es. @mario). Ognuno deve aprire il bot in \
        Telegram e premere Avvia una volta, altrimenti Telegram non permette al bot di scrivergli. \
        Poi prova con "Invia messaggio di prova".
        «Famiglia»: tutti i permessi e tutte le telecamere. «Vicino»: solo le foto degli eventi delle \
        telecamere scelte. Se aggiungi persone esterne alla famiglia, invia loro solo immagini della tua \
        proprietà, e solo se la legge del tuo paese lo consente. Con «Permessi…» scegli per ognuno: domanda dell'allarme, automazioni, comandi \
        del bot (e messaggi di servizio, come l'inizio della simulazione di presenza) e telecamere.
        Le foto arrivano senza pulsanti: chi è e com'è il comportamento si decide solo nell'app, in \
        «Da classificare» nella finestra «Analisi forense».
        «Promemoria degli elementi da classificare»: solo chi ha questa spunta (nessuno finché non la \
        metti, nemmeno la Famiglia) riceve un messaggio al giorno, alle 9:30 (mai prima di mezz'ora dopo \
        l'alba), con il numero di rilevazioni ancora da classificare. Se non resta niente, niente messaggio.
        """),
    "notifiche_telegram.solo_persone_confermate": L("""
        Gli avvisi partono solo per i due eventi che inviano notifiche; «Estraneo nella proprietà» richiede \
        già una persona confermata. Acceso (consigliato): niente avvisi per eventi non confermati.
        Spento: possono arrivare anche spezzoni di eventi non confermati (più messaggi, anche per animali \
        o falsi allarmi).
        """),
    "notifiche_telegram.intervallo_minimo_foto_secondi": L("""
        Tempo minimo fra due foto immediate della stessa telecamera, per evitare raffiche.
        Lo spezzone dell'evento arriva comunque.
        """),

    "notifiche_telegram.comandi_telecamere": L("""
        Nomi delle telecamere che si possono attivare o disattivare dal telefono. Scrivi un messaggio \
        qualsiasi al bot: risponde con lo stato e i pulsanti «Attiva» e «Disattiva».
        Cambia solo l'interruttore «Attiva» di queste telecamere (tutto il resto resta com'è); quando \
        le telecamere cambiate mandano il video arriva la conferma.
        Il bot risponde solo agli utenti dell'elenco qui sopra.
        """),

    // ------------------------------------------------------------ Allarme (centrale)
    "allarme_tuya.modalita_prova": L("""
        Acceso: tutto funziona (messaggi, pulsanti, conto alla rovescia) ma l'SOS NON viene inviato \
        alla centrale; su Telegram arriva "[PROVA] qui sarebbe partito l'SOS".
        Spegnere solo dopo aver provato e quando si vuole la sirena vera.
        """),
    "allarme_tuya.solo_se_centrale_armata": L("""
        Acceso: l'allarme scatta solo se la centrale è Armata o Armata in casa; da disarmata arriva \
        solo l'avviso dell'evento.
        Spento: scatta anche a centrale disarmata (dopo il ritardo, annullabile).
        Non vale se è acceso «Suona solo se confermato da Telegram».
        """),
    "allarme_tuya.conferma_da_telegram": L("""
        Acceso: all'evento (per esempio «Estraneo nella proprietà») arriva un messaggio con «Suona allarme» e «Ignora». L'SOS parte \
        SOLO se un destinatario preme «Suona allarme», qualunque sia lo stato della centrale. Se \
        nessuno risponde, non suona.
        Spento: allarme automatico con conto alla rovescia (vedi Ritardo).
        Non vale con le Notifiche Telegram spente: in quel caso si usa il conto alla rovescia.
        """),
    "allarme_tuya.ritardo_secondi": L("""
        Allarme automatico: secondi di attesa prima dell'SOS. Nel frattempo arriva un messaggio con \
        «Suona subito» e «Annulla»; anche disarmare la centrale annulla.
        Serve a non far suonare la sirena quando rientri a casa e la telecamera ti vede prima che tu disarmi.
        """),
    "allarme_tuya.intervallo_minimo_minuti": L("Dopo un SOS, per questi minuti non ne viene inviato un altro (evita ripetizioni continue)."),
    "allarme_tuya.device_id": L("Identificativo Tuya della centrale (letto dal cloud). Non modificare."),
    "allarme_tuya.ip": L("Indirizzo della centrale nella rete di casa. Se il router gliene assegna un altro, va aggiornato qui (meglio riservarlo nel DHCP del router)."),
    "allarme_tuya.local_key": L("Chiave per comandare la centrale in rete locale (letta dal cloud). Cambia se la centrale viene ricollegata all'app: in quel caso va riletta."),
    "allarme_tuya.versione_protocollo": L("Versione del protocollo Tuya locale della centrale (3.3). Non modificare."),

    // ------------------------------------------------------------ Automazioni
    "azioni_tuya.annulla_da_telegram": L("""
        Acceso (e notifiche Telegram attive): a ogni intervento arriva su Telegram un messaggio con \
        «Annulla e ripristina»: premendolo tutti i dispositivi tornano subito allo stato finale e le \
        azioni non ancora partite non partono. Ogni azione rientra da sola dopo la sua "durata con \
        Telegram" (0 = mai: resta finché qualcuno preme il pulsante).
        Se il messaggio non arriva a nessuno entro 30 s, vale la durata senza Telegram.
        Spento (o Telegram non configurato): ogni dispositivo torna allo stato finale dopo la durata senza Telegram.
        """),
    "azioni_tuya.pausa_dopo_annulla_minuti": L("""
        Dopo un «Annulla e ripristina», per questi minuti i nuovi eventi non riaccendono nulla. \
        Serve quando sei tu nell'area inquadrata: annulli una volta e le automazioni non ripartono a ogni passo. \
        Al primo evento durante la pausa arriva su Telegram un avviso con il pulsante «Attiva adesso», \
        che chiude la pausa e accende subito.
        """),
    "azioni_tuya.azione.attiva": L("Spenta: l'azione resta salvata ma non viene eseguita."),
    "azioni_tuya.azione.dispositivo": L("""
        Dispositivo da comandare, dagli elenchi Tuya e Shelly (Aggiorna l'elenco dei dispositivi). I Tuya \
        si comandano in rete locale (conviene riservare il loro IP nel router), gli Shelly dal cloud Shelly \
        (solo acceso/spento). I dispositivi con «sparo» nel nome sono esclusi per sicurezza e non compaiono.
        """),
    "azioni_tuya.azione.funzione": L("Quale funzione del dispositivo comandare. Per un interruttore semplice è «Interruttore» (acceso/spento)."),
    "azioni_tuya.azione.stato": L("Stato in cui portare il dispositivo quando scatta l'evento (es. luce accesa)."),
    "azioni_tuya.azione.stato_finale": L("""
        Stato in cui riportare il dispositivo al rientro: allo scadere della durata o con \
        «Annulla e ripristina» su Telegram (es. luce spenta).
        """),
    "azioni_tuya.azione.ritardo_secondi": L("Secondi di attesa fra l'evento («Estraneo nella proprietà» o «Telecamera accecata o oscurata») e il comando. 0 = subito. Durante l'attesa «Annulla e ripristina» impedisce il comando."),
    "azioni_tuya.azione.durata_con_telegram_secondi": L("""
        Durata CON Telegram (quando arriva il messaggio con «Annulla e ripristina»): secondi dopo \
        l'ultimo rilevamento al termine dei quali il dispositivo torna da solo allo stato finale \
        (per un estraneo finché resta in vista il tempo riparte; per una telecamera accecata si conta dal comando).
        0 = disattivo: nessun rientro automatico, il dispositivo resta così finché qualcuno preme \
        «Annulla e ripristina» (e senza timer interno del relè: se il Mac si blocca va spento dall'app).
        Il pulsante funziona sempre, anche prima dello scadere.
        """),
    "azioni_tuya.azione.resta_attiva_con_allarme": L("""
    Acceso: quando confermi l'effrazione da Telegram (pulsante «Suona allarme» della domanda dell'allarme, o «Suona subito» \
    durante il conto alla rovescia), questa azione non rientra più da sola, qualunque durata sia impostata: resta nello \
    stato finché qualcuno preme «Annulla e ripristina», che su Telegram c'è sempre. Se era già rientrata viene rimessa \
    nello stato. Lo scadere del conto alla rovescia senza risposta non conta come conferma. Serve «Allarme» scelto \
    per un evento attivo nella sezione «Notifiche» della telecamera e Telegram configurato.
    """),
    "azioni_tuya.azione.avviso_dopo_secondi": L("""
        Secondi dopo il comando al termine dei quali arriva su Telegram il testo dell'avviso, se il \
        dispositivo è ancora nello stato impostato. 0 = nessun avviso.
        Utile per i dispositivi che hanno bisogno di tempo prima di essere pronti dopo l'accensione.
        La durata deve essere più lunga dell'avviso, altrimenti il dispositivo rientra prima di essere pronto.
        """),
    "azioni_tuya.azione.testo_avviso": L("Testo del messaggio Telegram dell'avviso (es. \"Dispositivo pronto\")."),
    "azioni_tuya.azione.durata_secondi": L("""
        Secondi dopo l'ultimo rilevamento al termine dei quali il dispositivo torna allo stato finale. \
        Per un estraneo, finché resta in vista il tempo riparte; per una telecamera accecata si conta dal comando.
        Questa è la durata SENZA Telegram: vale quando non c'è il pulsante per annullare (Telegram non configurato, \
        «Annulla da Telegram» spento o messaggio non consegnato).
        Sicurezza: se l'interruttore ha un timer interno, gli viene dato anche quello (durata + 30 s), \
        così rientra da solo anche se il Mac si spegne. Quando il programma si ferma tutto rientra subito.
        """),

    // ------------------------------------------------------------ Tuya Cloud
    "tuya.endpoint": L("La regione scelta quando hai creato il progetto su platform.tuya.com (per l'Italia: Europa centrale)."),
    "tuya.client_id": L("Access ID del tuo progetto su platform.tuya.com (Cloud → Development → Overview)."),
    "tuya.secret": L("Access Secret del tuo progetto su platform.tuya.com. Da tenere riservato."),

    // ------------------------------------------------------------ Log
    "log.ore_conservazione": L("""
        Per quanto tenere il registro del programma: serve a capire cosa è successo in caso di problemi. \
        I file più vecchi si cancellano da soli.
        """),

    // ------------------------------------------------------------ Telecamere
    "telecamera.nome": L("""
        Nome della telecamera: è anche il nome della sua cartella di registrazioni.
        Cambiandolo, le registrazioni nuove andranno in una cartella nuova; quella col nome vecchio non viene più \
        cancellata per età (solo se manca spazio sul disco): toglila da «Spazio su disco» quando non serve più. \
        Al salvataggio gli elenchi delle impostazioni che la nominano (destinatari Telegram, programmazioni, \
        analisi giornaliera) si aggiornano da soli; gli oggetti fermi già imparati dalla memoria della scena \
        restano col nome vecchio e la telecamera li reimpara da capo (quelli insegnati a mano vanno insegnati \
        di nuovo).
        """),
    "telecamera.url": L("""
        Indirizzo dello stream video in rete locale (RTSP). Esterne: rtsp://IP:554/stream1; interne: \
        rtsp://IP:8554/profile0. Se la telecamera ha la password ONVIF: rtsp://admin:password@IP:8554/profile0.
        La live view usa da sola il flusso leggero (stream2 / profile1).
        EZVIZ: rtsp://admin:CODICE@IP:554/Streaming/Channels/101 (obiettivo 1) e .../201 (obiettivo 2); CODICE = \
        codice di verifica a 6 lettere sull'etichetta della telecamera; RTSP va acceso nell'app EZVIZ (Impostazioni -> \
        Visualizzazione LAN -> camera -> ingranaggio -> Impostazioni servizio locale). Flusso leggero: 102 / 202.
        """),
    "shelly": L("Collegamento al cloud Shelly: serve alla simulazione di presenza e alle automazioni per accendere e spegnere luci e prese."),
    "shelly.auth_key": L("""
        Chiave dall'app Shelly Smart Control: Impostazioni utente -> Chiave di autorizzazione cloud. \
        Cambia se cambi la password dell'account Shelly. Non condividerla.
        """),
    "shelly.server_uri": L("Indirizzo del server mostrato nella stessa pagina della chiave (es. shelly-103-eu.shelly.cloud)."),
    "simulazione_presenza": L("""
        Accende e spegne luci e prese Shelly come se in casa ci fosse qualcuno: ogni sera orari diversi, \
        stanze accese a turno, passaggi brevi in bagno o corridoio, la camera da letto per ultima. \
        Si accende e spegne anche dal bot Telegram (scrivi un messaggio al bot: "Presenza ON/OFF").
        """),
    "simulazione_presenza.attiva": L("""
        Simulazione in corso. Si cambia anche dal bot Telegram senza riavviare la sorveglianza. Spegnendola, \
        le luci accese dalla simulazione si spengono entro 20 secondi; quelle accese da qualcuno non vengono toccate.
        """),
    "simulazione_presenza.inizio": L("\"tramonto\" (calcolato ogni giorno dalle coordinate di casa) oppure un'ora fissa, es. 18:30."),
    "simulazione_presenza.minuti_dopo_tramonto": L("Con inizio \"tramonto\": minuti dopo il tramonto (anche negativi: prima)."),
    "simulazione_presenza.fine": L("Ora in cui si va a letto, es. 23:30 (anche dopo mezzanotte, es. 00:30). Dopo la fine resta accesa per un po' la camera da letto."),
    "simulazione_presenza.variazione_casuale_minuti": L("""
        Inizio e fine si spostano a caso ogni sera di più o meno questi minuti, perché da fuori non si \
        veda una routine fissa (le prese a tempo si riconoscono proprio perché sono sempre uguali).
        """),
    "simulazione_presenza.mattina": L("Accende qualche luce anche al mattino presto, solo finché fuori è buio (in inverno)."),
    "simulazione_presenza.mattina_inizio": L("Inizio del mattino simulato, es. 06:45."),
    "simulazione_presenza.mattina_fine": L("Fine del mattino simulato (prima, se fa giorno prima)."),
    "simulazione_presenza.massimo_accese_insieme": L("""
        Quante stanze al massimo accese nello stesso momento (zona giorno, passaggi, visite). Una casa vera \
        non ha tutte le luci accese insieme. Non contano le luci "tutta la sera".
        """),
    "simulazione_presenza.latitudine": L("Coordinate di casa per l'ora del tramonto e dell'alba (bastano due decimali). 0 = non impostate: inizio alle 18."),
    "simulazione_presenza.longitudine": L("Coordinate di casa per l'ora del tramonto e dell'alba (bastano due decimali)."),
    "simulazione_presenza.luci_su_intrusione": L("""
        Con la simulazione attiva, in una sera programmata e col buio, l'evento «Estraneo nella proprietà» \
        accende tutte le luci della simulazione: chi si avvicina vede la casa \"svegliarsi\". Avviso su Telegram.
        Vale solo per le telecamere con l'evento «Estraneo nella proprietà» attivo e «Automazioni» scelto \
        (scheda della telecamera, sezione «Notifiche»).
        """),
    "simulazione_presenza.minuti_luci_intrusione": L("Per quanti minuti restano accese dopo l'ultimo estraneo."),
    "telecamera.onvif": L("""
        Movimento della telecamera (es. EZVIZ): frecce a pieno riquadro nella Live view. Utente e password \
        sono quelli dell'indirizzo della telecamera. Per le EZVIZ a due obiettivi va sull'obiettivo mobile.
        """),
    "telecamera.avvio_analisi.solo_su_evento": L("""
    Sempre: ogni immagine viene controllata (il Mac lavora di più). Solo su evento: il video resta qualche secondo \
    in memoria, senza scrivere file, e l'analisi parte quando la telecamera segnala uno degli eventi scelti, a \
    partire dai secondi già in memoria, così si vede anche l'inizio. Se la telecamera non si accorge della persona \
    (lontana, al buio, rilevamento poco affidabile) l'analisi non parte e la persona non viene vista: «Movimento» è \
    più sicuro di «Figura umana». Con «Solo su evento» non funziona il controllo «Telecamera accecata o oscurata». \
    Se il collegamento con gli eventi della telecamera si interrompe per più di un minuto e mezzo, il programma \
    analizza di continuo finché non torna. Se il rilevamento viene spento sulla telecamera (anche dall'app Smart Life) gli eventi \
    smettono e l'analisi non parte. Sulle telecamere Tuya il rilevamento del movimento e della figura umanoide si accende \
    da questa scheda, scegliendo «Solo su evento»; il «filtro umanoide» limita il movimento alle persone.
    """),
    "telecamera.inseguimento": L("""
    Inseguimento automatico della telecamera Tuya (funzione «Inseguimento» dell'app Smart Life): la telecamera ruota \
    da sola per seguire chi si muove. Cambiando l'interruttore viene applicato subito alla telecamera dal cloud Tuya; il \
    programma lo riallinea a questa impostazione a ogni avvio (se nell'app lo cambi, al riavvio torna come qui). \
    Attenzione: la visuale cambia, quindi il filtro «oggetto fisso» e le posizioni preimpostate del PTZ possono \
    comportarsi diversamente, e le aree della proprietà non corrispondono più all'immagine: l'avviso «Estraneo» può \
    non scattare per chi entra o scattare per chi resta fuori.
    """),
    "telecamera.avvio_analisi.secondi_buffer": L("""
    Secondi di stream tenuti in memoria e analizzati quando arriva l'evento (l'evento della telecamera arriva dopo che \
    la persona è già comparsa). Più secondi = più arretrato da recuperare: l'analisi raggiunge la diretta in circa \
    0,7 volte questo tempo.
    """),
    "telecamera.avvio_analisi.secondi_dopo_evento": L("Per quanti secondi l'analisi continua dopo la fine dell'ultimo evento della telecamera (o dopo un evento senza fine, come quelli Tuya). Uno spezzone già aperto continua comunque fino alla sua chiusura. Interne (ONVIF, con inizio e fine): 20 s. Esterne (eventi Tuya, un segnale singolo e poi la telecamera resta muta qualche minuto): 120 s, impostati da soli scegliendo «Solo su evento»."),
    "telecamera.onvif.porta": L("Porta del servizio ONVIF della telecamera: 80 per le EZVIZ."),
    "telecamera.onvif.profilo": L("""
        Profilo ONVIF da muovere. Vuoto = il primo che dichiara il PTZ. Serve solo se la telecamera ne ha \
        più di uno con il PTZ.
        """),
    "telecamera.onvif.velocita": L("Velocità del movimento, da 0,1 (lento) a 1 (massima)."),
    "telecamera.attiva": L("""
        Accesa: la telecamera è in sorveglianza: riconosce persone e veicoli (e registra di continuo, se scelto). \
        Gli avvisi partono solo per gli eventi attivi nella sezione «Notifiche».
        Spenta: nessuna registrazione, analisi o notifica; resta visibile nella Live view.
        """),
    "telecamera.registrazione_continua": L("""
        Acceso: si registra tutto il giorno in un file per giorno.
        Spento: si salvano solo gli spezzoni degli eventi.
        """),
    "telecamera.giorni_conservazione": L("""
        Giorni di registrazioni da tenere per questa telecamera. 1 = oggi e ieri.
        Vale per filmati continui ed eventi; clip e screenshot restano finché non li elimini dal menu.
        """),
    "telecamera.notifiche.accecamento": L("""
        La telecamera viene abbagliata da una luce diretta (torcia, faro), coperta, spruzzata o perde \
        all'improvviso nitidezza: chi vuole entrare senza essere visto spesso fa proprio questo. \
        Acceso: questa telecamera controlla se viene accecata (sensibilità in «Protezione dell'inquadratura»). \
        Poi scegli dove inviarlo (Telegram, Alexa) e cosa far partire (Allarme, Automazioni); senza nessuna scelta \
        l'evento finisce solo nel registro e nell'analisi. Fra due avvisi della stessa telecamera c'è la pausa scelta qui.
        """),
    "telecamera.notifiche.estraneo": L("""
        Una persona confermata dalla seconda verifica entra con i piedi in un'area «dentro» disegnata per \
        questa telecamera (conta dove poggia i piedi, non il busto) e non è riconosciuta con sicurezza come \
        familiare. Se il riconoscimento è incerto l'avviso \
        parte lo stesso (meglio un avviso in più). Senza aree «dentro» questo evento non può scattare. \
        Acceso: questa telecamera riconosce l'evento. Poi scegli dove inviarlo: Telegram (foto e spezzone), \
        Alexa (annuncio); e cosa far partire: Allarme (secondo le regole della centrale), Automazioni (gli \
        interruttori della pagina Automazioni). Senza nessuna scelta l'evento finisce solo nel registro e \
        nell'analisi. Fra due avvisi della stessa telecamera c'è la pausa scelta qui.
        """),
    "protezione.accecamento": L("""
        Il programma confronta ogni immagine con quelle di poco prima: se diventa all'improvviso quasi bianca \
        (luce diretta), quasi nera o uniforme (obiettivo coperto o spruzzato) o perde molta nitidezza, nasce \
        l'evento «Telecamera accecata o oscurata». Il controllo si accende con l'evento, nella sezione «Notifiche» \
        della telecamera; qui si sceglie quanto deve essere sensibile. Funziona solo mentre la telecamera è in \
        analisi continua («Quando analizzare» su «Sempre»): con «Solo su evento» non funziona.
        """),
    "accecamento.sensibilita": L("""
        Quanto deve cambiare l'immagine per far scattare l'avviso. Più sensibile: avvisa prima, ma anche \
        per un faro d'auto che passa o un cambio di luce brusco. Meno sensibile: solo per accecamenti netti.
        """),
    "protezione.hlc": L("""
        Compensazione delle alte luci: comprime le zone molto chiare (fari, lampioni, torce) così il resto \
        dell'immagine resta leggibile e il contrasto attorno al bagliore migliora. È automatica: si applica \
        solo di notte o con scena buia e solo se ci sono bagliori (con luce normale peggiorerebbe l'immagine). \
        Vale per le immagini analizzate dal programma e per la Live view, dove il pulsante col sole permette di \
        confrontare l'immagine con e senza; i filmati registrati non cambiano.
        """),
    "hlc.intensita": L("""
        Quanto attenuare le alte luci. Leggera: cambia poco l'immagine. Forte: i bagliori si attenuano molto, \
        ma le zone chiare normali (un muro al sole) diventano più grigie.
        """),
    "simulazione_presenza.programmazione": L("""
        In quali sere la simulazione lavora, se è accesa: ogni sera, solo in alcuni giorni della settimana \
        o solo in uno o più periodi (per esempio le vacanze). La serata conta per il giorno in cui inizia, \
        anche se finisce dopo mezzanotte. Dal bot Telegram «Presenza ON/OFF» la accende o spegne del tutto.
        Vale solo per le luci della simulazione: le telecamere hanno i loro giorni nella pagina «Programmazioni».
        """),
    "notifiche_alexa.token": L("""
        Il codice API di Voice Monkey: sul sito voicemonkey.io › Console › API (il «token»). \
        Serve anche la skill Voice Monkey attiva nell'app Alexa.
        """),
    "notifiche_alexa.dispositivi": L("""
        Gli identificativi degli Echo come li hai chiamati in Voice Monkey › Devices (uno per riga). \
        Ogni Echo conta come un invio nel limite mensile del piano Voice Monkey.
        """),
    "notifiche_alexa.frase": L("Frase di riserva, usata solo se un annuncio non ha una frase propria. {camera} diventa il nome della telecamera, {ora} l'ora dell'evento."),
    // D039: frasi vere dei due eventi (alexa: notifiche_alexa.frasi.*; events.py ha gli stessi predefiniti)
    "notifiche_alexa.frasi.estraneo": L("Cosa dice Alexa quando scatta «Estraneo nella proprietà» su una telecamera che lo invia su Alexa. Se è vuota: «Attenzione: estraneo nella proprietà», con il nome della telecamera e l'ora."),
    "notifiche_alexa.frasi.accecamento": L("Cosa dice Alexa quando una telecamera che invia questo evento su Alexa viene accecata o oscurata. Se è vuota: «Attenzione: telecamera … accecata», con il nome della telecamera e l'ora."),
    "notifiche_alexa.mostra_foto": L("""
        Acceso: la foto col riquadro (la stessa di Telegram) compare sugli Echo Show. Per farla vedere \
        all'Echo viene caricata nel tuo spazio Cloudflare R2 con un nome casuale impossibile da indovinare \
        e cancellata al primo annuncio dopo il tempo di conservazione indicato nelle Avanzate.
        """),
    "notifiche_alexa.secondi_a_schermo": L("Per quanto la foto resta sullo schermo degli Echo Show (indicativo: decide l'Echo)."),
    "notifiche_alexa.solo_persone_confermate": L("""
        Gli annunci partono solo per i due eventi che inviano notifiche; «Estraneo nella proprietà» richiede \
        già una persona confermata. Acceso (consigliato): mai annunci per eventi non confermati.
        """),
    "notifiche_alexa.intervallo_minimo_secondi": L("Non più di un annuncio dello stesso tipo in questo tempo, anche da telecamere diverse (un accecamento non è zittito da un estraneo)."),
    "notifiche_alexa.minuti_link": L("Solo per gli spazi senza indirizzo pubblico: dopo questo tempo il link alla foto non funziona più. Con l'indirizzo pubblico (il caso normale) non ha effetto."),
    "notifiche_alexa.minuti_conservazione_foto": L("Le foto più vecchie vengono cancellate dallo spazio R2 a ogni nuovo annuncio."),
    "notifiche_alexa.cloudflare_r2": L("""
        I dati del tuo spazio Cloudflare R2: Account ID (pagina R2 di Cloudflare), Access Key ID e Secret \
        Access Key (Manage R2 API Tokens, permesso «Object Read & Write» solo su questo bucket) e nome del bucket.
        """),
    "telecamera.tuya": L("Dati per comandare la telecamera in rete locale (movimento PTZ nella live view). Letti dal cloud: non modificare."),
    "telecamera.tuya.device_id": L("Identificativo Tuya della telecamera (letto dal cloud)."),
    "telecamera.tuya.local_key": L("Chiave per comandare la telecamera in rete locale (PTZ). Cambia se la telecamera viene ricollegata all'app."),
    "telecamera.tuya.versione_protocollo": L("Versione del protocollo Tuya locale: 3.3 esterne, 3.4 interne."),
    "telecamera.tuya.nome_app": L("Nome della telecamera nell'app Smart Life (solo promemoria)."),
]

func helpText(_ context: String, _ key: String) -> String? {
    helpTexts[context.isEmpty ? key : context + "." + key] ?? helpTexts[key]
}
