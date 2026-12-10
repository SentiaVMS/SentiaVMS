# Lingue di SentiaVMS

L'interfaccia, i messaggi (Telegram, Alexa) e il manuale si traducono da un catalogo per lingua. L'italiano è la lingua
in cui il codice è scritto; la prima traduzione è l'inglese.

## Come funziona

- **Il testo italiano è la chiave.** Nel codice i testi restano scritti in italiano, identici a prima; il catalogo
  `lingue/<lingua>.json` dice come si scrivono in un'altra lingua (`"Salva": "Save"`). Un testo senza traduzione si
  mostra in italiano: niente si rompe mentre la traduzione è a metà.
- **Un solo catalogo per l'app e per il programma.** Dall'app Swift (`tray/Language.swift`) e dagli script Python
  (`lingua.py`).
- **Una sola impostazione.** Impostazioni › Generale › **Lingua** (voce `generale.lingua`: `sistema`, `it`, `en`). «Come
  il Mac» usa la lingua del Mac se c'è, altrimenti l'inglese. L'app la applica alla prossima apertura; il programma
  (Telegram, Alexa) subito.

## Come si marca un testo

| Dove | Come |
|---|---|
| SwiftUI, scritta fissa | niente da fare: `Text("Salva")`, `Button("Annulla")`, `Toggle("…")`, `.help("…")` si traducono da sole, anche con valori dentro (`Text("Tieni \(n) giorni")` -> chiave `Tieni %lld giorni`) |
| Swift, testo passato come variabile (titolo dato a una funzione, voce di menu, avviso, tabelle) | `L("Apri il registro del programma")`, scritto **dove nasce il testo**, non dove si mostra |
| Swift, testo con valori fuori da SwiftUI | `L("Analisi forense… (%lld da classificare)", n)` (`%lld` numeri interi, `%@` testi) |
| Swift, scelta fra due testi | `cond ? L("a") : L("b")` (non `L(cond ? "a" : "b")`, che lo strumento non vede) |
| Stessa parola, due significati | `L("Annulla", contesto: "menu Modifica")` -> chiave `Annulla\|menu Modifica` |
| Python | `t("Sorveglianza pronta")`, con valori `t("{n} telecamere accese", n=3)` |

Restano in italiano, per scelta: i testi per i modelli (prompt della seconda verifica e dell'assistente, descrizioni
degli strumenti MCP: sono misurati e tarati), il registro del programma e i valori salvati nei file (gruppi,
nomi delle voci del config, esiti nei nomi dei file, dati dei pulsanti di Telegram).

## Strumenti

```bash
python3 lingue/copertura.py                   # quanti testi sono tradotti, file per file
python3 lingue/copertura.py --mancanti tray/Settings.swift
python3 lingue/copertura.py --nuove tray/Settings.swift   # JSON da tradurre
python3 lingue/copertura.py --verifica        # segnaposti diversi, traduzioni non più usate
python3 lingue/genera.py <Resources dell'app> # file di traduzione dell'app (lo fa pacchetto.sh)
MANUALE_LINGUA=en manuale/strumenti/cattura.sh generale   # schermata in inglese
```

Nelle schermate in inglese le scritte fisse senza traduzione compaiono in **MAIUSCOLO** (opzione di macOS
`-NSShowNonLocalizedStrings YES`). I testi passati come variabile e non ancora avvolti in `L()` restano invece in
italiano normale: si cercano leggendo la schermata.

## Manuale

Testi inglesi in `manuale/en/testi/` con gli stessi nomi dei file italiani, schermate in `manuale/en/immagini/`,
disegni in `manuale/en/illustrazioni/`. `python3 manuale/crea_manuale.py --lingua en` costruisce
`manuale/en/SentiaVMS_Manual.pdf` e `manuale/en/indice.json` (per l'assistente); ciò che manca si prende
dall'italiano, e lo script lo dice.

## Glossario italiano -> inglese

Le parole dell'app hanno sempre la stessa traduzione.

| Italiano | English |
|---|---|
| programma (acceso / spento) | program (on / off) |
| sorveglianza (attiva / ferma) | surveillance (active / stopped) |
| telecamera accesa / spenta | camera on / off |
| Estraneo nella proprietà | Stranger on the property |
| Telecamera accecata o oscurata | Camera blinded or covered |
| area «dentro» / «fuori» | «inside» / «outside» area |
| obiettivo principale / di dettaglio | main lens / detail lens |
| Seconda verifica | Second check |
| Live view | Live view |
| Eventi e registrazioni | Events and recordings |
| Analisi forense | Forensic analysis |
| Da classificare | To classify |
| Analisi dei comportamenti | Behaviour analysis |
| Impostazioni | Settings |
| Salva / Salva e applica | Save / Save and apply |
| Cosa ti avvisa | What alerts you |
| Centrale d'allarme | Alarm panel |
| Automazioni | Automations |
| Simulazione di presenza | Presence simulation |
| familiari / vicini / sconosciuti / animali / oggetti / disturbi | family / neighbours / strangers / animals / objects / noise |
| Codice del bot | Bot token |

## Cose da sapere (emerse traducendo tutta l'app)

- **Testi confrontati nella logica**: se un testo mostrato serve anche a decidere (`hasPrefix`, `==`, `contains`), il
  confronto si fa con `L("…")` dello stesso testo oppure con un campo apposito (es. `avvisi` di `sorveglianza.py
  --imposta`), mai sul testo italiano: in inglese smetterebbe di funzionare. Restano italiani i valori interni che
  l'app confronta (es. «pronto» di anteprima.py, «ERRORE » di smartlife.py, gli stati di `cameraBadge`, tradotti solo
  dove si mostrano con `StatusTag.shown`).
- **Plurali**: due chiavi intere («1 evento» / «%lld eventi»), mai pezzi di frase.
- **Testi che vengono da file o elenchi** (catalogo delle marche `catalogo_telecamere.json`, gruppi di `modelli.json`,
  frasi di Alexa, etichette per l'accessibilità): passano da `L(variabile)` / `t(variabile)`; il catalogo delle marche
  è nell'inventario di `copertura.py`, gli altri compaiono fra le «traduzioni non più usate» di `--verifica` ma NON
  vanno tolti.
- **Tipo dei segnaposti**: `copertura.py` stima %lld / %@ dal nome del valore; se sbaglia, nel catalogo va la chiave con
  il tipo vero (`Text("\(n)")` con n Int = %lld). Il riepilogo conta come tradotta la frase con il tipo giusto.
- **Valori salvati**: nomi proposti che l'utente può cambiare (es. «Nuova telecamera», «Area N», «Casa» dell'account
  Alexa) nascono nella lingua dell'app; i valori che il programma confronta (gruppi, esiti, giorni lun..dom, nomi
  delle funzioni dei dispositivi) restano italiani.
- **Date e numeri**: `Locale(identifier: currentInterfaceLanguage)` (in italiano identico a prima); Python sceglie le
  tabelle con `lingua.attuale()`.
- **Alexa** parla nella lingua del programma (`alexa.voice_language`: it-IT / en-GB); una frase lasciata come quella
  predefinita italiana viene detta tradotta.
- **Assistente**: risponde nella lingua in cui scrive l'utente (regola nel prompt; il prompt resta italiano).
- `unisci.py` unisce le traduzioni nuove senza sovrascrivere quelle esistenti e segnala i conflitti.

## Stato

10/12: tradotta in inglese TUTTA l'interfaccia (3.850 testi, `copertura.py` 100%), i messaggi del programma per
l'utente (Telegram, bot, allarme, automazioni, guasti, programmazioni, presenza, Alexa, assistente, errori mostrati),
il catalogo delle marche, il manuale con disegni e schermate, la guida del disco di installazione (bilingue) e il
README (inglese in README.md, italiano in README.it.md). Restano italiani per scelta: prompt dei modelli e descrizioni degli strumenti MCP, registro del
programma, valori salvati nei file.
Nomi dei menu delle app di alcuni produttori nel catalogo delle marche (Imou, eufy, eWeLink, Jooan, Avigilon, Mobotix,
Grandstream, Foscam, Wisenet, i-PRO, Sony, Synology) tradotti alla lettera: da verificare sulle app inglesi.
