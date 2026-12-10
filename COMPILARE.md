# Costruire SentiaVMS dai sorgenti

Per usare SentiaVMS non serve: basta il pacchetto `SentiaVMS.dmg` delle [Releases](../../releases). Questa pagina è per chi
vuole leggere, modificare o ricostruire l'app da sé.

## Cosa serve

- Un Mac con processore Apple e macOS 14 o successivo.
- Xcode (per `swiftc` e il compilatore C) e `git`.
- Circa 5 GB liberi per costruire, più lo spazio dei modelli per usare l'app (vedi il [README](README.it.md)).

## Passi

```bash
git clone https://github.com/SentiaVMS/SentiaVMS.git
```

```bash
cd SentiaVMS
```

1. **Python e librerie** alle versioni esatte di `requirements.lock` (scarica circa 1,5 GB):

   ```bash
   distribuzione/crea_ambiente.sh
   ```

2. **ffmpeg** dai sorgenti ufficiali, senza parti GPL (qualche minuto):

   ```bash
   distribuzione/compila_ffmpeg.sh distribuzione/costruito/ffmpeg
   ```

3. **Il pacchetto**: compila l'app e mette tutto in `distribuzione/costruito/SentiaVMS.dmg`:

   ```bash
   distribuzione/pacchetto.sh
   ```

Il pacchetto è firmato senza certificato Apple: sul Mac che lo ha costruito si apre subito, su un altro Mac il
primo avvio va abilitato da Impostazioni di Sistema › Privacy e sicurezza (vedi il [README](README.it.md)). Chi ha un
certificato «Developer ID» può usare `--firma` e `--notarizza` (inizio di `pacchetto.sh`) ed evitare quel passo.

Apri il `.dmg`, trascina SentiaVMS in Applicazioni e aprila: l'assistente fa scaricare i modelli. Se hai già una
versione installata, impostazioni, registrazioni, analisi e modelli restano dove sono.

## Com'è fatto

| Cartella | Contenuto |
|---|---|
| `tray/` | L'app (Swift, SwiftUI): finestre, impostazioni, assistente di installazione |
| `*.py` | Il programma di sorveglianza e gli strumenti che l'app lancia |
| `modelli.json` | I modelli usati: file, dimensione, impronta, fonte ufficiale, licenza |
| `modelli_inclusi/` | File piccoli che accompagnano i modelli (codice e configurazioni dei loro autori) |
| `distribuzione/` | Script per costruire ambiente, ffmpeg e pacchetto; controllo dei dati personali |
| `prove/` | Prove automatiche. Molte usano filmati veri e funzionano solo dove ci sono registrazioni |

## Lingue

L'app, i messaggi (Telegram, Alexa) e il manuale si traducono da un catalogo per lingua; il testo italiano scritto nel
codice fa da chiave. Guida completa, regole e glossario in [lingue/LEGGIMI.md](lingue/LEGGIMI.md). Per aggiungere una
lingua:

1. un catalogo `lingue/<codice>.json` (testo italiano -> traduzione; un testo senza traduzione resta in italiano), da
   controllare con `python3 lingue/copertura.py`;
2. `lingue/genera.py` ne fa i file di traduzione dell'app (`pacchetto.sh` lo chiama da solo); la lingua va aggiunta
   anche alle scelte di Impostazioni › Generale › Lingua (`interfaceLanguages` in `tray/Language.swift`,
   `SUPPORTATE` in `lingua.py`);
3. il manuale in `manuale/<codice>/` (testi, schermate, disegni con gli stessi nomi dei file italiani), costruito con
   `python3 manuale/crea_manuale.py --lingua <codice>`.

## Prima di proporre una modifica

Attiva il controllo che impedisce di mettere nel repository impostazioni o dati personali presi dal Mac su cui
sviluppi (nomi di telecamere e persone, indirizzi, codici):

```bash
git config core.hooksPath distribuzione/ganci
```

Le prove che non hanno bisogno di telecamere né di modelli:

```bash
distribuzione/costruito/python/bin/python3.12 prove/prova_scarica_modelli.py
```
