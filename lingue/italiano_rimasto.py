#!/usr/bin/env python3
"""Testi rimasti in italiano (o senza traduzione) nelle schermate di un'altra lingua.

    python3 lingue/italiano_rimasto.py manuale/en/immagini/*.png

Legge il testo delle immagini (manuale/strumenti/leggi_testo.swift, compilato al primo uso) e segnala le righe:
  - in MAIUSCOLO: scritte fisse senza traduzione (le catture usano -NSShowNonLocalizedStrings YES);
  - con parole tipiche dell'italiano: testi non ancora marcati con L() / t().
I nomi di fantasia delle schermate (telecamere, persone) e i nomi propri non contano.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

QUI = Path(__file__).resolve().parent
SORGENTE = QUI.parent / "manuale" / "strumenti" / "leggi_testo.swift"
ITALIANO = set("""il lo la le gli un una uno del della delle dei degli nel nella nelle sul sulla alla alle dal dalla
con per che non sono come quando dove anche solo questa questo queste questi tutte tutti ogni dopo prima senza
telecamera telecamere registrazioni impostazioni avvisi notifiche giorni ore minuti secondi spenta spento accesa
acceso attiva attivo salva annulla chiudi apri scegli mostra elimina aggiungi persone persona veicoli evento eventi
cartella disco spazio allarme centrale automazioni presenza sorveglianza programma oggi ieri liberi""".split())
NOMI = set("Ingresso Cortile Vialetto Soggiorno Anna Dario Marta Borgo Esempio SentiaVMS".lower().split())


def lettore() -> Path:
    out = Path(tempfile.gettempdir()) / "sentiavms-leggi_testo"
    if not out.exists() or out.stat().st_mtime < SORGENTE.stat().st_mtime:
        subprocess.run(["swiftc", "-O", "-o", str(out), str(SORGENTE)], check=True, capture_output=True)
    return out


def sospette(riga: str) -> str | None:
    parole = [p.lower() for p in re.findall(r"[A-Za-zÀ-ÿ']+", riga)]
    if not parole or all(p in NOMI for p in parole):
        return None
    lettere = re.sub(r"[^A-Za-zÀ-ÿ]", "", riga)
    if len(lettere) >= 6 and lettere.isupper():
        return "MAIUSCOLO"
    if re.search(r"[àèéìòù]", riga) or sum(p in ITALIANO for p in parole) >= max(1, len(parole) // 4):
        return "italiano"
    return None


def main() -> int:
    immagini = [Path(a) for a in sys.argv[1:]]
    if not immagini:
        print(__doc__)
        return 2
    subprocess.run([str(lettore()), *map(str, immagini)], check=True)
    totale = 0
    for im in immagini:
        righe = Path(str(im) + ".txt").read_text().splitlines()
        Path(str(im) + ".txt").unlink()
        trovate = [(t, r) for r in righe if (t := sospette(r))]
        totale += len(trovate)
        if trovate:
            print(f"\n{im.name}")
            for t, r in trovate:
                print(f"  [{t}] {r}")
    print(f"\n{totale} righe da controllare")
    return 1 if totale else 0


if __name__ == "__main__":
    sys.exit(main())
