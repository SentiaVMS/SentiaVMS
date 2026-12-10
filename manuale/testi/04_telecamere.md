# Telecamere

SentiaVMS legge il video delle telecamere dalla rete di casa con i protocolli **RTSP** e **ONVIF**, che quasi tutte le
telecamere IP offrono. Non passa dal cloud del produttore: la telecamera deve solo essere raggiungibile dal Mac.

## Aggiungere una telecamera

In Impostazioni, sotto l'elenco delle telecamere, premi **Aggiungi telecamera…**. Si apre una procedura in quattro
passi: Marca, Telecamera, Collegamento, Riepilogo.

### 1. Marca

Cerca la marca scrivendone il nome, oppure sceglila tra **Le più diffuse** o in **Tutte le marche**. Se non sai la
marca, o vuoi vedere cosa c'è in rete, premi **Cerca le telecamere in rete**: in circa 25 secondi SentiaVMS elenca le
telecamere che rispondono, con **Usa questa** per compilare da sola modello e indirizzo. Quelle già aggiunte sono
segnate «Già aggiunta».

![Scegli la marca della telecamera](aggiungi_marca.png){media}

Per **Tuya / Smart Life** ed **EZVIZ** il secondo passo è una ricerca automatica. Con Tuya, se hai collegato il tuo
account Tuya Cloud (Impostazioni › Tuya Cloud), l'elenco mostra le telecamere dell'account con i loro nomi, e i comandi
per muoverle arrivano già pronti.

### 2. Telecamera

Scegli il modello. Se la marca non ha un percorso fisso per il video, scegli **Ho l'indirizzo RTSP**: lo trovi nel
manuale o nell'app della telecamera.

### 3. Collegamento

In alto, **Prima di continuare** spiega cosa accendere sulla telecamera perché il Mac possa leggerla (per esempio RTSP o
ONVIF nell'app del produttore). Poi scrivi **nome**, **indirizzo IP**, **utente** e **password** e premi **Prova
collegamento**: SentiaVMS prende un fotogramma e te lo mostra. La prova serve per andare avanti.

![Collegamento: le istruzioni del produttore, poi indirizzo e credenziali](aggiungi_collegamento.png){media}

> [!suggerimento] L'indirizzo IP della telecamera lo trovi nell'app del produttore o nell'elenco dei dispositivi del
> router. Conviene **riservarlo** nel router (DHCP): così non cambia e SentiaVMS la ritrova sempre.

### 4. Riepilogo

Indica se la telecamera è **motorizzata** (si gira e si inclina: nella Live view compaiono i comandi per muoverla) e
**dove si trova**: in casa o all'esterno. La posizione serve per accendere e spegnere insieme le telecamere interne o
esterne, dal menu e da Telegram. Con **Attiva subito** la telecamera inizia ad analizzare persone e veicoli appena
salvi.

![Il riepilogo prima di aggiungere](aggiungi_riepilogo.png){media}

Premi **Aggiungi**, poi **Salva** in basso: solo allora la telecamera parte.

## Le marche nel catalogo

SentiaVMS conosce già indirizzi, utenti e passi di configurazione di queste marche:

{{marche_compatibili}}

Alcune marche **non sono compatibili** perché le loro telecamere funzionano solo con il cloud del produttore e non
offrono il video in rete locale:

{{marche_non_compatibili}}

Una telecamera di un'altra marca funziona comunque se offre RTSP: scegli **Altra marca** e scrivi l'indirizzo RTSP.

## La scheda della telecamera

Ogni telecamera ha la sua scheda nelle Impostazioni. Le sezioni sono in ordine di importanza.

![La scheda di una telecamera](telecamera.png){alta}

**Telecamera.** Nome, posizione (interna o esterna), marca e modello, indirizzo IP, utente e password. **Telecamera
accesa** la fa guardare e analizzare. **Prova collegamento** controlla che il video arrivi. **Avanzate del
collegamento** mostra l'indirizzo completo, per chi deve correggerlo a mano.

**Avvisi da questa telecamera.** Una riga dice, in parole, se la telecamera avvisa davvero e per cosa: «Pronta: ti
avvisa per Estraneo su Telegram…», oppure cosa manca, con il pulsante per sistemarlo.

**Notifiche.** I due eventi che possono avvisare, ognuno con il suo interruttore, i canali (**Telegram**, **Alexa**),
cosa far partire (**Allarme (centrale)**, **Automazioni**) e la **pausa fra due avvisi**. Il capitolo «Avvisi e canali»
li spiega in dettaglio. **Invia un avviso di prova** manda un avviso finto sui canali scelti.

**Aree della proprietà.** Le aree «dentro» e «fuori» disegnate sull'immagine (vedi sotto).

**Registrazione.** Con **Registrazione continua** spenta (di serie) si salvano solo gli eventi, con qualche secondo
prima e dopo. Accesa, la telecamera registra tutto il giorno, un file per giorno. **Conserva le registrazioni per**
quanti giorni (1 = oggi e ieri).

**Protezione dell'inquadratura.** La sensibilità del controllo dell'accecamento e la **compensazione delle alte luci
(HLC)**: di notte attenua i fari e le torce per vedere meglio chi c'è. Le registrazioni non cambiano.

**Altre regolazioni.** Voci di precisione, come il filtro nebbia (di serie automatico). Di solito non servono.

**Elimina telecamera** la toglie dalle Impostazioni; le registrazioni già fatte restano nella loro cartella.

## Le aree «dentro» e «fuori»

L'avviso «Estraneo nella proprietà» scatta quando una persona **mette i piedi** in un'area «dentro». Le aree si
disegnano sul terreno, perché conta dove la persona poggia i piedi.

1. Nella sezione **Aree della proprietà** premi **Disegna un'area**.
2. Fai clic sull'immagine per mettere i punti del contorno, seguendo la forma vera del terreno (un prato, il vialetto,
   il cortile). I punti si possono trascinare.
3. Chiudi il contorno facendo clic sul primo punto, poi scegli **Dentro la proprietà** o **Fuori**.
4. Premi **Salva**.

Tutto ciò che non è «dentro» conta come fuori dalla proprietà: serve all'analisi dei comportamenti (chi entra e chi
esce).

> [!attenzione] Le aree valgono per **quell'inquadratura**. Se la telecamera viene girata, SentiaVMS se ne accorge e
> lo segnala: le aree non corrispondono più finché la telecamera non torna in posizione. Disegna le aree solo sulle
> telecamere fisse.

Se di notte l'immagine cambia molto (infrarossi), premi **Aggiungi un'immagine (es. di notte)**: SentiaVMS riconoscerà
l'inquadratura anche al buio. **Controlla l'inquadratura attuale** verifica subito che la telecamera sia al suo posto.

## Telecamere con due obiettivi

Alcune telecamere, come la EZVIZ H9c, hanno due obiettivi: uno grandangolare fisso e uno motorizzato con zoom. In
SentiaVMS compaiono come **una sola telecamera** con due obiettivi. Nella sezione **Obiettivi** della scheda scegli i
ruoli:

- **principale**: l'obiettivo fisso, che analizza la scena e su cui si disegnano le aree;
- **di dettaglio**: l'obiettivo motorizzato. A ogni evento SentiaVMS salva anche il suo filmato, e manda la sua foto
  ravvicinata dopo quella del principale. Se in quel momento non inquadrava la persona, l'evento lo dice («non
  inquadrato») e resta valido.

## Accendere e spegnere le telecamere

Una telecamera spenta non registra, non analizza e non avvisa, ma le sue scelte restano salvate. Si accende e spegne:

- dalla scheda (**Telecamera accesa**);
- dall'icona nella barra dei menu › **Telecamere** (singole, tutte, interne, esterne, o **Scegli le telecamere…**);
- da Telegram, con il menu del bot (capitolo «Il bot di Telegram»);
- da una **programmazione**, che le accende solo in certi orari.

Prima di spegnere SentiaVMS chiede conferma, e se c'è un evento in registrazione o un'automazione in corso lo dice.
