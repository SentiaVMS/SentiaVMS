# Simulazione di presenza

Quando sei via, SentiaVMS può accendere e spegnere le luci di casa la sera, in modo diverso ogni giorno, perché la casa
sembri abitata. Usa le prese e gli interruttori **Shelly**, attraverso l'account Shelly Cloud.

![La simulazione di presenza](presenza.png)

## Prepararla

1. **Impostazioni › Shelly Cloud**: incolla la chiave di autorizzazione e l'indirizzo del server (nell'app Shelly:
   Impostazioni utente › Chiave di autorizzazione cloud).
2. **Impostazioni › Simulazione presenza** › **Aggiorna elenco dal cloud Shelly**.
3. **Aggiungi dispositivo** o **Aggiungi una stanza** e scegli, per ogni luce, il comportamento:
   - **Zona giorno**: a lungo, con pause;
   - **Passaggio**: pochi minuti, più volte;
   - **Camera da letto**: a fine serata;
   - **Occasionale**: una volta, non tutte le sere;
   - **Tutta la sera**: dall'inizio alla fine.
4. Scegli l'**inizio della serata** (di solito al tramonto, più qualche minuto), la **fine**, la **variazione casuale** e
   quante **stanze accese insieme al massimo**.
5. Accendi **Simulazione attiva** e salva.

**Anteprima del programma** mostra cosa succederebbe stasera. La riga «Prossima sera simulata» dice quando parte.

## Quando

In **Quando** scegli **Ogni sera**, **Alcuni giorni** (della settimana) o **Periodi** (dal… al…, per le vacanze). Con
**Anche al mattino (se è buio)** si accendono alcune luci anche la mattina presto. Il tramonto si calcola ogni giorno
per la località di casa (Impostazioni › Generale).

## Come si comporta

- Negli orari della simulazione le luci scelte **seguono il programma**: se una è accesa o spenta quando non dovrebbe,
  viene rimessa a posto. Alla fine della serata tutto viene spento.
- **Fuori da quegli orari non tocca niente**.
- Ogni accensione ha un timer sul dispositivo: se il Mac si ferma, le luci si spengono da sole.
- **Luci quando c'è un estraneo**: con la simulazione accesa e al buio, un «Estraneo nella proprietà» accende tutte le
  luci della simulazione per qualche minuto.
- Da Telegram si accende e spegne con **Presenza: accendi / spegni** nel menu del bot.
