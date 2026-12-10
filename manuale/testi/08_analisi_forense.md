# Analisi forense

L'analisi forense è l'archivio ragionato di tutto ciò che le telecamere hanno visto: chi è passato, quali veicoli,
quali animali e oggetti, e com'erano le giornate. Più classifichi, più SentiaVMS impara a riconoscere da solo chi è di
casa, e meno avvisi inutili ricevi.

Le schede in alto: **Da classificare**, **Persone**, **Veicoli**, **Imparati**, **Da archiviare**, **Quadro**.

## Da classificare

Qui arrivano le rilevazioni che il sistema non sa ancora attribuire: eventi con persone, figure viste dalle telecamere,
veicoli. A sinistra l'elenco, con filtri per tipo (eventi registrati, presenze), telecamera e genere; a destra la scena
con la figura evidenziata nel **riquadro giallo**.

![Da classificare: la figura da classificare è nel riquadro giallo](da_classificare.png)

Per ogni figura scegli il **gruppo**:

| Gruppo | Quando |
|---|---|
| Familiari | chi vive in casa |
| Vicini | vicini, parenti, persone note che passano spesso |
| Sconosciuti | chi non conosci |
| Animali | il cane di casa, un gatto, un animale selvatico |
| Oggetti | qualcosa di fermo scambiato per una figura (un telo, un vaso, un cespuglio) |
| Disturbo | pioggia, nebbia, insetti, riflessi |

Puoi dare anche un **nome** (facoltativo): scrivilo, oppure usa **Nomi già usati** o **Scegli fra le persone…**. Con un
nome, tutte le immagini di quella persona si raccolgono insieme nella scheda Persone.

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

Quando è molto sicuro, SentiaVMS assegna da solo un passaggio a una persona già classificata (per esempio la stessa
persona, vista lo stesso giorno, con gli stessi vestiti). Queste assegnazioni si **verificano dopo**: nelle schede
Persone e Veicoli il filtro **Da verificare** le mostra, con «È …» per confermare o «È un altro…» per correggere.

## Persone

L'elenco di tutte le persone classificate, con il gruppo, il numero di passaggi e l'ultimo. Selezionane una per vedere
la scheda: anteprima, gruppo, **Abitudini** (dall'analisi dei comportamenti) e tutte le **immagini**.

![La scheda di una persona](persone.png)

- **Rinomina** con la matita accanto al nome; il gruppo si cambia dal menu.
- **Anteprima**: la stella su un'immagine la sceglie come foto della persona.
- **Staccare**: seleziona le immagini che non sono di questa persona e staccale; tornano a sé.
- **Unire**: ⌘-clic su due o più persone a sinistra, poi **Associa le selezionate…**. Quando il sistema pensa che due
  schede siano la stessa persona ma non ne è sicuro, lo propone in **Possibili stesse persone**: «Unisci» o «Sono
  diverse».
- **Tutte le immagini di … sono in realtà…** sposta l'intera persona in un'altra identità o in un altro gruppo.

Le persone senza nome compaiono come «Vicino senza nome 3», «Sconosciuto senza nome 1» e così via.

> [!nota] I **familiari** riconosciuti con sicurezza non fanno scattare «Estraneo nella proprietà». Per questo conviene
> classificare con cura le prime settimane: è così che il sistema impara chi è di casa.

## Veicoli

Funziona come Persone. I veicoli si riconoscono dalla **targa**, quando la telecamera è abbastanza vicina da leggerla,
e da **forma e colore**. La targa si può scrivere a mano nella scheda del veicolo. Per i veicoli non arrivano mai
avvisi: servono all'analisi.

## Imparati

Gli **animali** e gli **oggetti** che il sistema ha imparato. Per gli oggetti fermi (un telo, un vaso) significa che
non diventeranno più eventi; per gli animali che il sistema li riconosce quando tornano. Filtri: Tutti, Oggetti,
Animali, **Da sistemare**. **Dimentica** fa ripartire da zero un oggetto o un animale imparato per errore.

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
