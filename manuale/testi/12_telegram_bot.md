# Il bot di Telegram

Oltre a ricevere gli avvisi, con il bot di Telegram comandi la sorveglianza quando sei fuori casa.

## Il menu

Scrivi un messaggio qualsiasi al bot: ti risponde (solo a te) con lo stato delle telecamere, divise in esterne e
interne, e i pulsanti utili in quel momento:

- **▶️ Avvia** / **⏹ Ferma** tutte, le esterne o le interne;
- **Scegli le telecamere…**: le telecamere con una spunta ciascuna, poi **Applica** (un solo cambio);
- **Presenza: accendi / spegni**: la simulazione di presenza;
- **⏹ Interrompi «…»**: ferma la programmazione in corso;
- **Chiudi**.

Prima di spegnere una o più telecamere il bot chiede conferma. Dopo un cambio arriva **Sorveglianza pronta** con le
telecamere davvero collegate, e quelle che non rispondono. L'esito arriva anche agli altri destinatari, così tutti
sanno chi ha cambiato cosa.

> [!nota] Avvisi, canali, Alexa, allarme e automazioni si configurano solo nell'app sul Mac: il bot accende e spegne,
> non cambia le regole.

## I messaggi che arrivano

- **Avvisi**: la foto con il riquadro, poi il filmato dell'evento. Con un obiettivo di dettaglio, anche la sua foto
  ravvicinata e il suo filmato.
- **Domande**: «Suona allarme» / «Ignora» per la centrale, «Annulla e ripristina» per le automazioni, «Attiva adesso»
  quando le automazioni sono in pausa. Vale la prima persona che risponde; agli altri i pulsanti spariscono e arriva
  l'esito.
- **Messaggi del programma**: inizio e fine delle programmazioni, una telecamera che non manda video da qualche
  minuto, un modello che non si è caricato, lo spazio su disco sotto la riserva; e un messaggio quando il problema
  si risolve.

Solo le persone in **Chi riceve le notifiche** possono usare il bot; ognuno vede e comanda solo ciò che i suoi permessi
consentono. Un vicino che scrive al bot riceve solo una spiegazione.
