# Live view

La Live view mostra le telecamere in diretta. A sinistra scegli quali vedere; i riquadri si dispongono da soli in una
griglia. La scelta e la disposizione si salvano da sole.

![La Live view con tre telecamere](live.png)

## Nella griglia

- **Trascina** un riquadro su un altro per scambiarne la posizione.
- **Doppio clic** o il pulsante in alto a destra del riquadro: **pieno riquadro**. Esc torna alla griglia.
- **Alta qualità** (in alto a destra della finestra): immagine più nitida per tutte, Mac più impegnato. Senza, la
  griglia usa il flusso leggero e l'immagine diventa nitida quando ingrandisci una telecamera.
- **Apri in una nuova finestra** (il primo pulsante in alto a destra) stacca la Live view in una finestra a parte, da
  tenere per esempio su un secondo schermo.

In basso su ogni riquadro, il nome e le **icone di stato**: telecamera accesa, registrazione continua, Telegram, Alexa,
allarme, automazioni. Verde = in uso, grigio = spento. Un clic su un'icona spiega cosa fa quella telecamera e per quali
eventi avvisa, con **Apri impostazioni di questa telecamera**.

## I pulsanti del riquadro

In alto a destra di ogni riquadro:

| Pulsante | Cosa fa |
|---|---|
| Sole | **compensazione delle alte luci**: riduce i bagliori di fari e lampioni (automatica › sempre accesa › spenta). Vale solo per la Live view |
| Macchina fotografica | **screenshot** a piena risoluzione nella cartella SCREENSHOT della telecamera |
| Cerchio | **clip di 10 secondi** a piena risoluzione nella cartella CLIP della telecamera |
| Frecce | pieno riquadro / riduci |

Clip e screenshot si ritrovano in **Eventi e registrazioni** e non si cancellano da soli: li elimini tu.

## A pieno riquadro

![Una telecamera a pieno riquadro](live_pieno.png)

- **Mirino**: mostra cosa riconosce il sistema, con i riquadri sopra il video. Rosso: persona che conta; giallo
  tratteggiato: persona che non conta (troppo piccola o sfocata); azzurro: altri oggetti. Se la telecamera ha aree
  disegnate, compaiono anche quelle. Se la telecamera non è in analisi, SentiaVMS chiede conferma e la analizza solo
  per la Live view, senza eventi né avvisi.
- **Comandi di movimento**: sulle telecamere motorizzate compare una croce di frecce. Tieni premuta una freccia per
  muovere la telecamera; quando la lasci si ferma.

> [!attenzione] Se giri una telecamera che ha aree disegnate, le aree non corrispondono più finché non torna nella
> posizione di prima. SentiaVMS lo segnala.

## Se il video non arriva

Il riquadro dice la causa in parole semplici (telecamera spenta, indirizzo o password sbagliati, telecamera non
raggiungibile) e riprova da solo ogni pochi secondi. Controlla che la telecamera sia accesa e in rete, poi usa **Prova
collegamento** nella sua scheda.
