# Server MCP: collegare un assistente esterno

Un assistente AI che usi già, per esempio Claude, può collegarsi a SentiaVMS con il protocollo **MCP** per interrogare
telecamere, eventi, registrazioni e archivio, e, se lo permetti, comandare il programma. Il server c'è solo mentre
l'app è aperta.

![Impostazioni › Server MCP](mcp.png)

> [!nota] L'**assistente della chat** di SentiaVMS non ha bisogno di questo interruttore: ha un accesso tutto suo, solo
> su questo Mac. L'interruttore e i permessi di questa pagina valgono solo per le altre app.

## Accenderlo

1. **Impostazioni › Server MCP › Attiva il server MCP**.
2. Scegli **cosa può fare chi si collega**:
   - **Solo leggere**: stato, telecamere, eventi, foto, spezzoni, archivio, analisi; non cambia niente;
   - **Leggere e comandare**: anche accendere e spegnere telecamere, classificare, salvare clip e screenshot, mandare un
     messaggio su Telegram;
   - **Tutto, anche le impostazioni**: anche modificare le impostazioni.
3. **Può cambiare allarme, automazioni e destinatari Telegram**: di serie no, anche con «Tutto».
4. **Da dove**: **Solo da questo Mac** (consigliato) o dalla rete di casa. Il **codice di accesso** è generato da
   SentiaVMS: **Mostra**, **Copia**, **Rigenera…**.
5. Premi **Salva**.

> [!attenzione] In nessun caso un assistente può comandare la centrale d'allarme o i dispositivi delle automazioni: non
> esistono strumenti per farlo.

## Collegare Claude

In fondo alla pagina, **Come collegare un assistente** mostra i comandi pronti da copiare, già con i percorsi giusti del
tuo Mac:

- **Claude Code** (consigliato): un comando da eseguire nel Terminale. Usa il «ponte» dell'app, così il codice di
  accesso non va scritto da nessuna parte.
- **Claude Desktop**: le righe da aggiungere al file di configurazione di Claude, poi si riapre Claude.
- **Altri client**: l'indirizzo HTTP con il codice di accesso nell'intestazione. Contiene il codice: non condividerlo.

In **Strumenti disponibili all'assistente** c'è l'elenco completo di ciò che un assistente può fare; la pagina mostra
anche le ultime richieste ricevute.
