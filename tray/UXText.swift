import Foundation

/// Testi dell'interfaccia (analisi UX 20/11): introduzioni brevi delle sezioni al posto delle note da sviluppatore
/// del config (_nota / _nota_tecnica, che restano nel file ma non si mostrano), etichette che dipendono dal contesto
/// e voci tecniche da tenere in "Avanzate".

/// Una o due frasi per sezione: cosa fa e quando serve toccarla.
let sectionIntros: [String: String] = [
    "generale": "Dove finiscono registrazioni e spezzoni, quanto spazio tenere libero sul disco, dove si trova la casa e come si comporta l'app quando chiudi la finestra o entri nel Mac.",
    "eventi": "Come nasce un evento: quanti rilevamenti servono per aprirlo e quanti secondi tenere prima e dopo nello spezzone.",
    // pagina di solo riepilogo (revisione UX 26/11): una riga per telecamera, nessun interruttore duplicato
    "avvisi": "Per ogni telecamera: se gli avvisi dei due eventi («Estraneo nella proprietà» e «Telecamera accecata o oscurata») partiranno davvero e, se no, cosa manca. I pulsanti portano alla voce da sistemare.",
    "riconoscimento": "Il modello che cerca le persone nelle immagini, sul Mac e senza cloud. Di solito non c'è niente da cambiare.",
    "verifica_vlm": "Un secondo modello (lo stesso dell'assistente) guarda ogni evento e decide se è davvero una persona o un animale (per esempio un cane o un gatto). Da questa conferma dipende l'evento «Estraneo nella proprietà» (notifiche, allarme e automazioni).",
    "persone_note": "Quando la persona confermata è riconosciuta con sicurezza come un familiare, non è un estraneo: nessuna notifica. Vicini e altre persone note invece fanno scattare «Estraneo nella proprietà» se entrano in un'area «dentro»; nel dubbio la notifica parte. Tutto resta registrato per l'analisi forense.",
    "veicoli": "Auto, moto e furgoni che arrivano, partono o passano (quelli parcheggiati non contano): spezzone e foto, tipo, colore e targa quando è leggibile. Restano registrati per l'analisi forense (finestra «Analisi forense»): i veicoli non inviano notifiche e non fanno mai partire allarme, automazioni o Alexa.",
    "indagine": "Raccoglie le presenze viste dalle telecamere esterne mentre sono accese per l'analisi dei comportamenti di ogni giornata (abitudini, ricorrenze, permanenze). Risultati nella finestra «Analisi forense», schede «Da archiviare» e «Quadro».",
    "oggetto_fisso": "Scarta le «persone» che non si muovono mai, come un telo o un cespuglio scambiati per una figura.",
    "filtro_sfocati": "Scarta le macchie grandi e sfocate davanti all'obiettivo, come i moscerini illuminati dall'infrarosso di notte.",
    "notifiche_telegram": "Il bot e chi lo riceve. Appena è configurato (codice del bot e almeno un destinatario) Telegram resta sempre acceso: arrivano i messaggi del programma e gli avvisi dei due eventi («Telecamera accecata o oscurata» ed «Estraneo nella proprietà») dalle telecamere che li inviano su Telegram, scelto nella loro scheda. Scrivendo al bot si accendono e spengono le telecamere e la simulazione di presenza.",
    "notifiche_alexa": "Gli account Alexa e gli Echo. Un annuncio per i due eventi che inviano notifiche («Telecamera accecata o oscurata» ed «Estraneo nella proprietà»), dalle telecamere che li inviano su Alexa (scelto nella loro scheda), con la foto sugli Echo Show. Solo notifica: le risposte si danno da Telegram.",
    "allarme_tuya": "La centrale d'allarme e cosa fa quando la fa partire una telecamera: «Allarme» scelto per «Estraneo nella proprietà» o «Telecamera accecata o oscurata» nella sua scheda.",
    "azioni_tuya": "Interruttori Tuya e Shelly da comandare quando li fa partire una telecamera («Automazioni» scelto per un evento nella sua scheda), e quando riportarli allo stato di partenza.",
    "tuya": "Le chiavi del progetto sul cloud Tuya. Servono per leggere nomi e chiavi dei dispositivi e per accendere o spegnere funzioni delle telecamere.",
    "smart_life": "Collegamento al tuo account Smart Life, come l'app. Oggi il servizio non lo usa: resta per provare gli eventi delle telecamere.",
    "shelly": "La chiave del cloud Shelly: serve per accendere e spegnere luci e prese Shelly dalla simulazione di presenza e dalle automazioni.",
    "simulazione_presenza": "Accende e spegne le luci di casa la sera, in modo diverso ogni giorno, per far sembrare la casa abitata.",
    "log": "Per quanto tempo tenere il registro del programma sul disco.",
]

/// Etichette che dipendono dalla sezione ("contesto.chiave"): prima di fieldLabels.
let contextLabels: [String: String] = [
    "verifica_vlm.attiva": "Seconda verifica attiva",
    "persone_note.attiva": "Non avvisare quando riconosce un familiare",
    "persone_note.passaggi_simili_minimi": "Già vista e classificata da te almeno",
    "persone_note.anche_col_buio": "Anche col buio",
    "persone_note.mai_con_centrale_armata": "Mai con l'allarme inserito",
    "persone_note.anche_allarme_e_automazioni": "Niente allarme e automazioni per i familiari",
    "indagine.attiva": "Raccolta attiva",
    "indagine.telecamere": "Telecamere incluse (solo esterne)",
    "indagine.solo_indagine": "Anche a sorveglianza ferma (solo indagine, nessuna uscita)",
    "indagine.avvisi_telegram": "Avvisi dell'indagine anche su Telegram (solo notifica)",
    "indagine.avvisi_anche_a_sorveglianza_ferma": "Avvisi anche a sorveglianza ferma",
    "indagine.ora_elaborazione": "Ora dell'elaborazione del giorno",
    "indagine.notte_fonda": "Notte fonda (segnale del resoconto giornaliero)",
    "indagine.soglia_raccolta": "Soglia di raccolta",
    "indagine.nebbia_contrasto_infrarosso": "Nebbia all'infrarosso: contrasto sotto",
    "indagine.nebbia_punteggio_minimo": "Con la nebbia, punteggio minimo di una presenza",
    "veicoli.attiva": "Riconosci i veicoli in movimento",
    "veicoli.notifica_telegram": "Foto su Telegram per i veicoli non noti",
    "veicoli.noti_senza_notifica": "Non avvisare per i veicoli noti (riconosciuti dalla targa)",
    "veicoli.mai_col_buio": "Mai col buio",
    "veicoli.mai_con_centrale_armata": "Mai con l'allarme inserito",
    "veicoli.lettura_targhe": "Leggi le targhe (sul Mac)",
    "oggetto_fisso.attivo": "Filtro attivo",
    "filtro_sfocati.attivo": "Filtro attivo",
    "notifiche_alexa.token": "Codice di Voice Monkey",
    "notifiche_alexa.dispositivi": "Echo che ricevono l'annuncio",
    "notifiche_alexa.solo_persone_confermate": "Solo persone confermate dalla seconda verifica",
    "simulazione_presenza.attiva": "Simulazione attiva",
    "telecamera.attiva": "Telecamera accesa",
    "telecamera.tuya.device_id": "Identificativo Tuya della telecamera",
    "verifica_vlm.modello": "Modello della seconda verifica",
    "riconoscimento.modello": "Modello di riconoscimento",
]

/// Titolo della pagina di riepilogo «avvisi» (in testa al gruppo «Notifiche e reazioni»).
let alertsSummaryTitle = "Cosa ti avvisa"

func fieldTitle(_ context: String, _ key: String) -> String {
    contextLabels[context + "." + key] ?? label(key)
}

/// Voci tecniche: in fondo alla sezione in un gruppo "Avanzate" chiuso.
let advancedKeys: [String: Set<String>] = [
    "eventi": ["fotogrammi_al_secondo_analisi", "altezza_minima_persona_px", "durata_massima_secondi", "log_rilevamenti"],
    "riconoscimento": ["dispositivo", "tasselli_ogni_fotogrammi"],
    "indagine": ["soglia_raccolta", "presenza_secondi", "presenza_pausa_secondi", "presenza_punteggio", "presenza_secondi_distinti",
                 "nebbia_contrasto_infrarosso", "nebbia_punteggio_minimo",
                 "memoria_secondi", "episodio_pausa_secondi", "episodio_altre_telecamere_secondi"],
    "veicoli": ["soglia", "secondi_prima", "secondi_quiete", "durata_massima_secondi", "confidenza_minima_targa"],
    "verifica_vlm": ["intervallo_secondi"],
    "oggetto_fisso": ["sovrapposizione_minima"],
    "filtro_sfocati": ["altezza_minima_px", "nitidezza_minima"],
    "allarme_tuya": ["device_id", "ip", "local_key", "versione_protocollo"],
    "tuya": ["endpoint"],
    "notifiche_alexa": ["minuti_link", "minuti_conservazione_foto"],
]

/// Voci che non si mostrano (valore tecnico che non va toccato, o riunite in una frase).
let hiddenKeys: [String: Set<String>] = [
    "riconoscimento": ["sovrapposizione_tasselli"],
    // notifiche: versione 1 (ora sulla telecamera); se resta in un file non convertito non si mostra
    "eventi": ["fotogrammi_conferma", "finestra_conferma_secondi", "notifiche"],
    // 26/11: i veicoli non inviano piu' notifiche (notifiche.py, veicoli.py tg_on = False): queste voci non fanno nulla
    "veicoli": ["notifica_telegram", "noti_senza_notifica", "mai_col_buio", "mai_con_centrale_armata"],
    // 4/12: «modello» non si sceglie piu': la seconda verifica usa il modello condiviso con la chat (modello_condiviso.py)
    "verifica_vlm": ["fotogrammi_max", "voti_persona_minimi", "modello"],
    // 26/11: notificano solo accecamento ed estraneo: queste voci non contano piu'
    // «attiva»/«attivo»/«avvisi_telegram»: interruttori generali della versione 1 (tolti dalla conversione del 2/12:
    // si sceglie tutto sulla telecamera); in un file non convertito non si mostrano
    "notifiche_telegram": ["comandi_telecamere", "solo_persone_confermate", "intervallo_minimo_foto_secondi", "attiva"],
    "notifiche_alexa": ["solo_persone_confermate", "attiva"],
    "allarme_tuya": ["attivo"],
    "azioni_tuya": ["attivo"],
    "simulazione_presenza": ["avvisi_telegram"],
    "persone_note": ["anche_allarme_e_automazioni"],
    // 25/11 classificazione unica: niente avvisi dell'indagine su Telegram, niente ricalcolo di episodi/schemi
    "indagine": ["avvisi_telegram", "avvisi_anche_a_sorveglianza_ferma", "sensibilita", "solo_indagine"],
]

/// Indirizzo RTSP con la password nascosta: rtsp://utente:••••@host...
func maskedURL(_ url: String) -> (masked: String, hasSecret: Bool) {
    guard let r = url.range(of: #"//([^:/@]+):([^@]*)@"#, options: .regularExpression) else { return (url, false) }
    let part = String(url[r])
    guard let colon = part.dropFirst(2).firstIndex(of: ":") else { return (url, false) }
    let user = part[part.index(part.startIndex, offsetBy: 2)..<colon]
    return (url.replacingCharacters(in: r, with: "//\(user):••••@"), true)
}
