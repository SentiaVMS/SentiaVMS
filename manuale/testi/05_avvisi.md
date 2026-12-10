# Avvisi e canali

## I due eventi che avvisano

SentiaVMS analizza tutto quello che vede, ma **avvisa solo per due eventi**. Tutto il resto (persone fuori dalla
proprietà, veicoli, animali) resta registrato per l'analisi forense, senza disturbarti.

**Estraneo nella proprietà.** Scatta quando:

1. il riconoscimento trova una persona;
2. la **seconda verifica**, un modello più grande, guarda di nuovo le immagini e conferma che è davvero una persona (e
   non un cane, un'ombra o un telo mosso dal vento);
3. la persona mette i piedi in un'**area «dentro»** disegnata per quella telecamera;
4. non è riconosciuta con sicurezza come un familiare. Se il riconoscimento è incerto, di notte, con più persone o con
   un vicino, l'avviso parte comunque: meglio un avviso in più che uno in meno.

**Telecamera accecata o oscurata.** Scatta quando una telecamera viene abbagliata da una luce diretta, coperta,
spruzzata, o perde all'improvviso nitidezza, per almeno qualche secondo. Quando l'immagine torna normale arriva un
messaggio di rientro. Funziona sulle telecamere accese con l'analisi continua.

![Il percorso di un avviso «Estraneo nella proprietà»](percorso_avviso.svg)

## Dove si sceglie

Ogni telecamera decide per sé, nella sua scheda, sezione **Notifiche**: per ognuno dei due eventi un interruttore,
**Invia su** (Telegram, Alexa), **Fa partire** (Allarme (centrale), Automazioni) e la **pausa fra due avvisi** (per
non ricevere dieci messaggi per lo stesso passaggio).

La pagina **Cosa ti avvisa** (Impostazioni, in cima a «Notifiche e reazioni») riassume tutto: per ogni telecamera dice
se è pronta, per quali eventi e su quali canali, oppure cosa manca.

![«Cosa ti avvisa»: lo stato degli avvisi di tutte le telecamere](avvisi.png)

> [!nota] «Pronta» vuol dire che l'avviso arriva davvero: la telecamera è accesa, l'evento è attivo, c'è un'area
> «dentro», il canale è configurato e qualcuno lo riceve. Se manca qualcosa, la riga lo dice con il pulsante per
> sistemarlo.

## Telegram

Telegram è il canale principale: arrivano la foto della persona con il riquadro, poi il filmato dell'evento, e i
pulsanti per rispondere (per esempio fermare l'allarme o le automazioni).

**Collegare il bot.**

1. In Telegram apri **@BotFather**, scrivi `/newbot` e segui le istruzioni: alla fine ricevi il **codice del bot**.
2. In SentiaVMS apri **Impostazioni › Notifiche Telegram** e incolla il codice in **Codice del bot**.
3. In **Chi riceve le notifiche** aggiungi il nome utente Telegram di ogni persona (per esempio `@nome`).
4. Ogni persona apre il bot in Telegram e preme **Avvia**: accanto al suo nome compare «collegato».
5. Premi **Invia messaggio di prova**.

![Il bot e chi riceve le notifiche](telegram.png)

**Permessi delle persone.** Alla persona che aggiungi dai un ruolo: **Famiglia** riceve tutto e può comandare la casa;
**Vicino** riceve solo le foto delle telecamere scelte, senza allarme, automazioni o comandi. Con **Permessi…** si
sceglie voce per voce: allarme, automazioni, comandi, telecamere viste.

> [!suggerimento] Con i vicini che collaborano alla sicurezza della via, scegli per loro solo le telecamere esterne:
> vedranno chi passa davanti a casa, mai l'interno.

## Alexa

SentiaVMS può far annunciare gli avvisi dagli Echo di casa, con la foto sugli Echo Show. Serve un account gratuito di
**Voice Monkey**, il servizio che fa parlare gli Echo. **Impostazioni › Notifiche Alexa › Configura Alexa…** apre una
procedura guidata, un passo alla volta, con i pulsanti per aprire le pagine giuste. Per la foto sugli Echo Show la
procedura aiuta a creare uno spazio gratuito su Cloudflare R2, dove la foto resta solo per poco tempo.

![Account Alexa, Echo e frasi degli annunci](alexa.png)

In **Cosa dice Alexa** scrivi l'inizio della frase per ogni evento e scegli se dire quale telecamera e l'ora: sotto
vedi l'anteprima («Alexa dirà: …»). Alexa solo annuncia: le risposte si danno da Telegram.

## Allarme (centrale)

Se hai una centrale d'allarme Tuya, SentiaVMS può farla suonare. **Impostazioni › Allarme (centrale)** › **Scegli la
centrale dal tuo account Tuya…** (serve Tuya Cloud collegato).

![La centrale d'allarme e le sue regole](allarme.png)

- **Modalità prova**: accesa, non suona mai e scrive solo cosa avrebbe fatto. Comincia così.
- **Suona solo se confermato da Telegram**: con la foto arriva la domanda «Suona allarme» / «Ignora»; la sirena parte
  solo se qualcuno preme «Suona allarme».
- **Solo se la centrale è armata** e **Tempo per annullare prima della sirena**: senza conferma da Telegram, parte un
  conto alla rovescia annullabile, e solo con la centrale armata.
- **Non suonare di nuovo prima di**: tempo minimo fra due allarmi.

> [!attenzione] L'allarme vero suona solo se lo decide una persona su Telegram, a meno che tu non spenga «Suona solo se
> confermato da Telegram». L'assistente e le app collegate non possono mai comandare la centrale.

## Automazioni

Le automazioni accendono interruttori **Tuya** o **Shelly** quando una telecamera lo fa partire: un faro, le luci del
portico, una sirena da esterno. **Impostazioni › Automazioni › Aggiungi azione**: scegli il dispositivo, cosa fare
(acceso / spento), dopo quanto e per quanto tempo; poi torna com'era.

![Le automazioni](automazioni.png)

- Con **Annulla da Telegram**, il messaggio dell'avviso ha il pulsante «Annulla e ripristina» che riporta subito i
  dispositivi allo stato di partenza.
- **Dopo un annullamento resta fermo per**: per qualche minuto le automazioni non ripartono (arriva comunque l'avviso,
  con il pulsante «Attiva adesso»).
- Quando un'azione ha una durata, anche il dispositivo riceve un timer di sicurezza: se il Mac si ferma, torna da
  solo allo stato di partenza. Un'azione che resta accesa fino a «Annulla e ripristina» non ha questo timer.

Per vedere i dispositivi servono i collegamenti **Tuya Cloud** e **Shelly Cloud** (Impostazioni › Collegamenti); poi
**Aggiorna l'elenco dei dispositivi**. I comandi viaggiano in rete locale quando possibile.

## Programmazioni

Una programmazione accende alcune telecamere solo in certi giorni e orari, anche se nella loro scheda sono spente: per
esempio le esterne **ogni notte, dal tramonto all'alba**. Cosa inviano e cosa fanno partire lo decide sempre la loro
scheda. Quando la programmazione finisce, o la interrompi, le telecamere tornano come erano.

![Una programmazione notturna](programmazioni.png)

**Nuova programmazione…** chiede il nome, quando (ogni giorno, alcuni giorni della settimana, date o periodi; tutto il
giorno, di notte, di giorno o in certi orari) e quali telecamere. Alba e tramonto si calcolano ogni giorno per la
località di casa (Impostazioni › Generale). **Interrompi ora** ferma l'occorrenza in corso; si può fare anche da
Telegram. A ogni inizio e fine arriva un messaggio su Telegram.
