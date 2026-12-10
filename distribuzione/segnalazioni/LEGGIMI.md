# Servizio delle segnalazioni

Riceve le segnalazioni inviate dall'app («Segnala un problema…») e le salva in un repository GitHub **privato**:
il file con i dati per l'analisi in `segnalazioni/<codice>.zip`, la descrizione come issue con l'etichetta
«segnalazione». Il codice di accesso a GitHub sta solo nel servizio, mai nell'app.

Messa in linea (una volta):

1. Repository privato per le segnalazioni (nome in `wrangler.toml`, voce `REPO`) con l'etichetta «segnalazione».
2. Codice di accesso «fine-grained» di GitHub limitato a quel solo repository, permessi *Contents* e *Issues* in
   lettura e scrittura.
3. Da questa cartella: `npx wrangler login`, `npx wrangler deploy`, `npx wrangler secret put GITHUB_TOKEN`.
4. Indirizzo stampato da `deploy` + `/segnalazione` in `ENDPOINT` di `segnalazione.py` (oggi https://sentiavms-segnalazioni.segnalazioni.workers.dev), poi nuovo pacchetto.

Protezioni: al massimo 3 segnalazioni al minuto per indirizzo, file fino a 6 MB, testo fino a 60.000 caratteri,
repository ed etichetta fissi, nessun dettaglio degli errori nelle risposte.
