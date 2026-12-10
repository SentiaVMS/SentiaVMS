# Impostazioni di sistema

## Generale

![Impostazioni › Generale](generale.png)

- **Cartella delle registrazioni**: dove finiscono eventi, registrazioni, clip e screenshot. Di serie `~/Movies/SentiaVMS`.
- **Cartella dell'analisi**: l'archivio permanente di persone, veicoli, comportamenti e prove tenute. Di serie dentro
  la cartella delle registrazioni. Va bene anche un disco esterno sempre collegato; una cartella di rete no.

  Cambiando una cartella, SentiaVMS **sposta i dati** da solo: sullo stesso disco subito, su un altro disco copiandoli
  mentre la sorveglianza continua, e cancella gli originali solo dopo aver verificato la copia.
- **Conserva le registrazioni per (nuove telecamere)**: il valore di partenza per le telecamere che aggiungi.
- **Tieni sempre liberi sul disco**: la riserva di spazio (di serie 20 GB).
- **Modello**: quale modello controlla i rilevamenti e risponde in chat, **completo** (il più accurato, per Mac con
  almeno 96 GB di memoria) o **leggero** (per Mac da 24 GB, meno accurato). Il riquadro «Il tuo Mac» dice quale è
  consigliato. Il cambio vale subito, senza riavviare niente, e tutte le altre impostazioni restano uguali. Al cambio
  SentiaVMS chiede se **liberare lo spazio** del modello che non usi più: se lo liberi, per riusarlo andrà scaricato di
  nuovo; se lo tieni puoi tornare indietro quando vuoi. Un modello non ancora scaricato si scarica dall'assistente di
  installazione, che poi passa da solo a quel modello.
- **Resta attiva in background quando chiudi la finestra**, **Apri l'app all'accesso al Mac** e **Cerca gli
  aggiornamenti da sola** (capitolo «Installazione»).
- **Località di casa**: il comune, per alba e tramonto (programmazioni notturne, simulazione di presenza, buio).
  **Cambia località…** cerca il comune per nome.

## Spazio su disco

Quanto occupano le registrazioni, per quanto basterà lo spazio e cosa si può eliminare. Si apre anche dall'icona ›
**Spazio su disco…**.

![Spazio su disco](spazio.png)

- **Disco del Mac**: registrazioni, programma e modelli, analisi forense, altro, libero e riserva.
- **Registrazioni** per tipo e **Quanto durerà**: la previsione dello spazio libero nei prossimi giorni.
- **Giorno per giorno**: quanto è stato registrato ogni giorno.
- **Telecamere**: lo spazio di ognuna, con **Conserva per** modificabile.
- **Pulizia automatica**: sotto la riserva, con le telecamere accese, si cancellano i giorni più vecchi (mai oggi).
  Cancella per sempre, senza passare dal Cestino. Clip e screenshot non vengono mai toccati.
- **Libera spazio…** / **Scegli cosa eliminare…**: scegli tu cosa (eventi, registrazioni, clip, screenshot), di quali
  telecamere e di quale periodo; vedi prima l'anteprima e i file vanno nel **Cestino**.

## Prestazioni

Come sta lavorando il Mac mentre sorveglia: processore, scheda grafica, memoria, disco, rete e quanto consuma la
sorveglianza, con grafici in tempo reale. **Dettagli tecnici** mostra i valori per esperti.

## Registro del programma

Le ultime righe del registro di SentiaVMS, utili quando qualcosa non va. Lo apri anche dall'icona › Avanzate › **Apri il
registro del programma**. Se devi segnalarci un problema non serve copiarlo: lo allega da sola la segnalazione
(capitolo «Problemi e segnalazioni»).

## Precisione (per esperti)

Il gruppo **Precisione (per esperti)** contiene le regolazioni del riconoscimento: soglia di riconoscimento delle
persone, seconda verifica, filtro oggetto fisso, filtro sfocati (insetti davanti all'obiettivo di notte), filtro
nebbia. I valori di serie vanno bene quasi sempre: i cursori mostrano il valore **Consigliato**.
