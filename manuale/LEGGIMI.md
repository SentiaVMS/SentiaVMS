# Manuale utente: come si aggiorna

Il manuale nasce da testi semplici: si corregge un file, si rilancia un comando, e PDF e indice dell'assistente
escono aggiornati insieme.

| Cosa | Dove |
|---|---|
| Testi, un file per capitolo (l'ordine è quello del nome) | `testi/NN_nome.md` |
| Schermate dell'app per i README (dati di fantasia; nel manuale NON si mettono) | `immagini/*.png` |
| Disegni | `illustrazioni/*.svg` (il PNG accanto si rigenera da solo) |
| Aspetto del PDF | `stile.css` |
| Costruzione | `crea_manuale.py` |
| Risultato | `SentiaVMS_Manuale.pdf` e `indice.json` (da non modificare a mano) |

## Ricostruire

```bash
python3 manuale/crea_manuale.py
```

Serve Google Chrome in Applicazioni (stampa il PDF). Con `pdftotext` (Homebrew: `brew install poppler`) l'indice ha
anche i numeri di pagina. Le marche delle telecamere nel capitolo 4 si leggono da `catalogo_telecamere.json`: non si
scrivono a mano.

Il pacchetto (`distribuzione/pacchetto.sh`) copia nell'app il PDF (menu Aiuto › Manuale utente), `indice.json` e le
immagini: l'assistente li consulta con lo strumento `manuale`. Dopo aver cambiato i testi, ricostruisci il manuale
prima del pacchetto.

## Scrivere

- `# Titolo` = capitolo, `## Sezione` (entra nell'indice e diventa una sezione per l'assistente), `### Sottosezione`.
- `**grassetto**` per pulsanti e voci dell'app, con le parole esatte dell'interfaccia; `«…»` per i testi che compaiono.
- Elenchi con `-` o `1.`, sottoelenchi rientrati di 3 spazi; tabelle con `|`.
- Riquadri: `> [!nota] …`, `> [!suggerimento] …`, `> [!attenzione] …`.
- Immagini su una riga sola: `![Didascalia](nome.png)`; `{media}` dopo la parentesi la rende più stretta (finestre
  piccole), `{alta}` la mette in una pagina a sé (schermate lunghe).
- Solo nomi di fantasia (telecamere «Ingresso», «Cortile», persone «Anna», «Dario»…): il controllo dei dati
  personali gira anche su questi file prima di ogni commit.

## Rifare le schermate dei README

Il manuale è solo testo, più i disegni: niente schermate dell'app, che andrebbero rifatte a ogni versione. Le poche
schermate in `immagini/` servono solo ai README (`assistente`, `avvisi`, `da_classificare`, `eventi`, `live`).

```bash
manuale/strumenti/cattura.sh            # tutte
manuale/strumenti/cattura.sh live eventi  # solo alcune
```

Lo script crea una casa di fantasia (`strumenti/dati_di_prova.py`: impostazioni, eventi, archivio, una conversazione),
fa girare telecamere finte in rete locale (`strumenti/rtsp_finto.py`) e apre una **copia** dell'app, compilata dai
sorgenti, con quei dati. L'app installata, le sue impostazioni e le registrazioni vere non vengono toccate. L'elenco
delle schermate (pagina dell'app, attesa, argomenti) è in testa a `cattura.sh`. Lo schermo deve restare acceso e
conviene che le finestre si aprano su uno schermo Retina.

## Altre lingue

Le traduzioni del manuale stanno in `manuale/<lingua>/` con la stessa forma (`testi/`, `immagini/`,
`illustrazioni/`) e gli stessi nomi dei file: `python3 manuale/crea_manuale.py --lingua en` (o `--tutte`). Le
schermate in un'altra lingua: `MANUALE_LINGUA=en manuale/strumenti/cattura.sh`. Regole e glossario delle traduzioni in
[../lingue/LEGGIMI.md](../lingue/LEGGIMI.md).
