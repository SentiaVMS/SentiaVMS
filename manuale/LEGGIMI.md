# Manuale utente: come si aggiorna

Il manuale nasce da testi semplici: si corregge un file, si rilancia un comando, e PDF e indice dell'assistente
escono aggiornati insieme.

| Cosa | Dove |
|---|---|
| Testi, un file per capitolo (l'ordine è quello del nome) | `testi/NN_nome.md` |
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

## Niente schermate

Manuale e README sono solo testo, più i disegni: le schermate dell'app non si mettono (andrebbero rifatte a ogni
versione). `strumenti/cattura.sh` resta per controllare a vista l'app e le traduzioni: apre una **copia** dell'app
con una casa di fantasia (`strumenti/dati_di_prova.py`, telecamere finte `strumenti/rtsp_finto.py`) e salva le
schermate in `immagini/`, che non entra nel repository.

## Altre lingue

Le traduzioni del manuale stanno in `manuale/<lingua>/` con la stessa forma (`testi/`, `immagini/`,
`illustrazioni/`) e gli stessi nomi dei file: `python3 manuale/crea_manuale.py --lingua en` (o `--tutte`). Regole e glossario delle traduzioni in
[../lingue/LEGGIMI.md](../lingue/LEGGIMI.md).
