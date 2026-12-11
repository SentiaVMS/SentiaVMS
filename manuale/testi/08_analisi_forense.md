# Analisi forense

L'analisi forense è l'archivio ragionato di tutto ciò che le telecamere hanno visto: chi è passato, quali veicoli,
quali animali e oggetti, e com'erano le giornate. Più classifichi, più SentiaVMS impara a riconoscere da solo chi è di
casa, e meno avvisi inutili ricevi.

Le schede in alto: **Da classificare**, **Persone**, **Veicoli**, **Elementi che non generano eventi**, **Da archiviare**, **Quadro**.

## Da classificare

Qui arrivano le rilevazioni che il sistema non sa ancora attribuire: eventi con persone, figure viste dalle telecamere,
veicoli. A sinistra l'elenco, con filtri per tipo (eventi registrati, presenze), telecamera e genere; a destra la scena
con la figura evidenziata nel **riquadro giallo**.

**Cosa arriva qui e cosa no.** Una persona arriva solo se il sistema è riuscito a prenderne l'**impronta**, cioè
corporatura e vestiti: è ciò che gli permette di riconoscerla quando torna. Se la figura si vede troppo poco (tagliata
dal bordo, coperta, troppo lontana) l'impronta non si può prendere: quella figura non viene proposta e non si può
classificare come persona, perché anche con un nome il sistema non saprebbe riconoscerla dopo. Per lo stesso motivo
dentro una persona non restano passaggi senza impronta. Che fine fa:

- se era **dentro la proprietà** ed è stata confermata come persona, resta negli eventi e nell'analisi della giornata
  come **Persona non riconoscibile**, con foto e filmato fino all'archiviazione (se la telecamera non ha aree
  disegnate, tutta l'inquadratura vale come dentro);
- se era **fuori dalla proprietà**, o non è mai stata confermata come persona, non conta e foto e filmato vanno nel
  Cestino del Mac.

Animali, oggetti fermi e disturbi arrivano sempre: classificarli insegna al sistema a non segnalarli più.

Ciò che il sistema assegna da solo a una persona, a un veicolo, a un animale o a un oggetto già classificati vale
come una classificazione fatta da te: non devi confermarlo. Nella pagina di ogni identità le immagini sono ordinate
dalla più somigliante alla meno somigliante; se ne togli una, torna qui da classificare.


Per ogni figura scegli il **gruppo**:

| Gruppo | Quando |
|---|---|
| Familiari | chi vive in casa |
| Vicini | vicini, parenti, persone note che passano spesso |
| Sconosciuti | chi non conosci |
| Animali | il cane di casa, un gatto, un animale selvatico |
| Oggetti | qualcosa di fermo scambiato per una figura (un telo, un vaso, un cespuglio) |
| Disturbo | pioggia, nebbia, insetti, riflessi |

> [!attenzione] Dare un nome alle persone e tenerne la storia è una tua scelta, e per chi non vive in casa (vicini,
> visitatori, passanti) può essere vietato dalla legge del tuo paese. Prima di classificare persone esterne alla
> famiglia leggi le avvertenze legali (menu **Aiuto › Avvertenze legali**). Il riconoscimento può sbagliare: non è mai
> una prova di chi sia una persona.

Puoi dare anche un **nome** (facoltativo): scrivilo, oppure usa **Nomi già usati** o **Scegli fra le persone…**. Con un
nome, tutte le immagini di quella persona si raccolgono insieme nella scheda Persone. Lo stesso vale per veicoli,
animali e oggetti: **Scegli fra…** mette la figura dentro un elemento che c'è già, e le proposte **Somiglia a**
mostrano con una percentuale quelli che il sistema trova simili.

- **⌘1 … ⌘6** scelgono il gruppo; **⌘↩** salva.
- **Guarda il filmato** apre il filmato dell'evento; **Apri in Eventi e registrazioni** lo mostra nella sua pagina.
- **Selezione multipla**: ⌘-clic o ⇧-clic su più schede, poi classifica tutte insieme. Il pulsante **Seleziona anche le
  altre N schede uguali a questa** prende in un colpo le schede che il sistema ritiene uguali.
- Con **più persone nella stessa scena**, ognuna è mostrata da sola, ritagliata dal filmato, e si classifica per
  conto suo.
- Dopo il salvataggio c'è **Annulla**.

> [!suggerimento] Classificare gli **oggetti** e i **disturbi** non è tempo perso: un oggetto classificato viene
> imparato, e le prossime volte non diventa più un falso evento.

### Cosa fa il sistema da solo

Quando è molto sicuro, SentiaVMS assegna da solo una figura a una persona, a un veicolo, a un animale o a un oggetto
già classificati (per esempio la stessa persona, vista lo stesso giorno, con gli stessi vestiti). Lo fa in due soli
momenti:

- **quando arriva un evento**: un tentativo, una volta sola. Se non è abbastanza sicuro, la figura resta qui;
- quando premi **Classifica in automatico**, in alto in questa pagina: il sistema riprova con le figure che sono qui
  in quel momento (utile dopo che hai classificato un po' di schede, perché ora conosce più elementi).

Non riunisce mai da solo ciò che è già classificato: due schede che gli sembrano la stessa cosa le trovi come
proposta in **Possibili stessi…**, e decidi tu.

Queste assegnazioni valgono subito, senza la tua conferma. Se vuoi controllarle, nelle schede Persone e Veicoli il
filtro **Con immagini messe dal sistema** le mostra, con «È …» per confermare o «È un altro…» per correggere.

### Le immagini di ogni elemento

Ogni persona, veicolo, animale e oggetto tiene le immagini che servono a riconoscerlo, al massimo **40**. La regola è
la stessa per tutti:

- un'immagine che metti tu entra sempre, finché c'è posto;
- un'immagine messa dal sistema entra solo se aggiunge qualcosa (una luce diversa, un altro lato, altri vestiti);
  se è quasi uguale a una che c'è già resta contato il passaggio, ma l'immagine non si tiene;
- quando le immagini sono già 40, una nuova entra solo se è più utile della più ripetitiva fra quelle presenti, che
  esce. Un'immagine messa dal sistema non fa mai uscire una messa da te;
- se un'immagine che hai messo tu non entra perché l'elemento è pieno e non aggiunge niente, l'app te lo dice.

Un'immagine che non serve al riconoscimento non viene cancellata finché serve all'analisi della giornata: foto e
filmato restano fino a quando archivi quella giornata in **Da archiviare**.

## Persone

L'elenco di tutte le persone classificate, con il gruppo, il numero di passaggi e l'ultimo. Selezionane una per vedere
la scheda: anteprima, gruppo, **Abitudini** (dall'analisi dei comportamenti) e tutte le **immagini**.


- **Rinomina** con la matita accanto al nome; il gruppo si cambia dal menu.
- **Anteprima**: la stella su un'immagine la sceglie come foto della persona.
- **Staccare**: seleziona le immagini che non sono di questa persona e staccale; tornano in «Da classificare».
- **Spostare**: trascina un'immagine (o più immagini selezionate) sopra un'altra persona dell'elenco a sinistra per
  metterla lì. **Annulla** rimette tutto com'era, anche l'immagine che fosse uscita per farle posto.
- **Elimina questo elemento…** toglie dall'archivio la persona con tutte le sue immagini e i suoi passaggi. Non si
  può annullare; foto e filmati degli eventi non vengono toccati.
- **Unire**: ⌘-clic su due o più persone a sinistra, poi **Associa le selezionate…**. Quando il sistema pensa che due
  schede siano la stessa persona ma non ne è sicuro, lo propone in **Possibili stesse persone**: «Unisci» o «Sono
  diverse».
- **Tutte le immagini di … sono in realtà…** sposta l'intera persona in un'altra identità o in un altro gruppo.

Le persone senza nome compaiono come «Vicino senza nome 3», «Sconosciuto senza nome 1» e così via.

> [!nota] I **familiari** riconosciuti con sicurezza non fanno scattare «Estraneo nella proprietà». Per questo conviene
> classificare con cura le prime settimane: è così che il sistema impara chi è di casa.

## Veicoli

Funziona come Persone. I veicoli si riconoscono dalla **targa**, quando la telecamera è abbastanza vicina da leggerla,
e da **forma e colore**. La targa si può scrivere a mano nella scheda del veicolo. Anche qui puoi trascinare le
immagini su un altro veicolo ed eliminare un veicolo con **Elimina questo elemento…**. Per i veicoli non arrivano mai
avvisi: servono all'analisi.

## Elementi che non generano eventi

Gli **animali** e gli **oggetti** che hai classificato: il sistema li riconosce quando tornano e non li segnala più.
Quando una telecamera vede qualcosa che non è una persona e somiglia molto a uno di loro, l'evento non viene nemmeno
salvato. Vale anche per un oggetto che si sposta (un telo al vento, un vaso spostato), perché si riconosce dall'aspetto
e non solo dal punto in cui sta.
La pagina funziona come Persone e Veicoli: a sinistra l'elenco (con il filtro per animali o oggetti), a destra la
scheda con le immagini; puoi staccarle, trascinarle su un altro elemento, unire due elementi e guardare le proposte
**Possibili stessi animali o oggetti**.

- **Non ignorarlo più (dimentica)…**, per un oggetto: esce dagli oggetti e le sue immagini tornano in «Da
  classificare»; in quel punto i rilevamenti tornano ad aprire eventi.
- **Elimina questo elemento…** toglie l'animale o l'oggetto con tutte le sue immagini. Non si può annullare.

## Da archiviare: l'analisi dei comportamenti

Ogni giornata (dall'alba all'alba successiva) viene analizzata da sola, appena gli eventi con persone e veicoli di quella
giornata sono classificati. L'analisi racconta cosa hanno fatto persone e veicoli: chi è **entrato** ed **uscito**
dalla proprietà, chi è **passato**, chi si è **fermato**, quali veicoli sono **arrivati** e **ripartiti**. Ogni
comportamento è confrontato con le abitudini: **Fuori dal solito**, **Nuovo**, **Già visti**, **Come al solito**.

Per ogni giornata da archiviare:

1. leggi il **resoconto della giornata** (copertura delle telecamere, linea del tempo, allarmi, cosa ha fatto il
   sistema);
2. per i comportamenti che vuoi conservare scegli **Tieni come prova (filmato e foto)**;
3. premi **Archivia…**.

Le prove tenute vengono copiate nella cartella dell'analisi e restano finché non le togli tu (**Mostra nel Finder** per
consegnarle). Le altre registrazioni di quella giornata tornano alla pulizia automatica.

> [!attenzione] Finché una giornata non è classificata e archiviata, i suoi filmati con persone e veicoli sono
> **trattenuti**: la pulizia automatica non li cancella. Se l'archivio cresce troppo, classifica e archivia le giornate
> arretrate.

## Quadro

Il quadro riassume **cosa fanno di solito** persone e veicoli su tutte le giornate analizzate: le fasce orarie
abituali, i giorni della settimana, la permanenza tipica. Filtri per persone, veicoli, sconosciuti e **Solo con
abitudini**. Un'abitudine nasce quando un comportamento si ripete almeno 3 volte in 3 giornate diverse.
