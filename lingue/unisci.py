#!/usr/bin/env python3
"""Unisce traduzioni nuove al catalogo di una lingua.

    python3 lingue/unisci.py en parte1.json parte2.json ...      [--prova]

Ogni parte e' un JSON {chiave italiana: traduzione}. Si aggiungono le chiavi nuove; una chiave gia' tradotta in modo
diverso (nel catalogo o fra due parti) NON si sovrascrive: si elenca come conflitto da decidere a mano. Segnaposti
diversi fra chiave e traduzione (%lld, %@, {nome}) = traduzione scartata e segnalata. --prova = solo il resoconto.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

QUI = Path(__file__).resolve().parent
sys.path.insert(0, str(QUI))
from copertura import segnaposti  # noqa: E402


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 2:
        print(__doc__)
        return 2
    lingua, parti = args[0], [Path(a) for a in args[1:]]
    f = QUI / f"{lingua}.json"
    cat = json.loads(f.read_text()) if f.exists() else {}
    nuove, conflitti, scartate = {}, [], []
    for p in parti:
        for k, v in json.loads(p.read_text()).items():
            if not v:
                continue
            if segnaposti(k) != segnaposti(v):
                scartate.append((p.name, k, v))
                continue
            prima = cat.get(k) or nuove.get(k)
            if prima and prima != v:
                conflitti.append((p.name, k, prima, v))
                continue
            if not cat.get(k):
                nuove[k] = v
    for nome, k, v in scartate:
        print(f"SEGNAPOSTI DIVERSI ({nome}): {k!r} -> {v!r}")
    for nome, k, a, b in conflitti:
        print(f"CONFLITTO ({nome}): {k!r}\n    tenuta:  {a!r}\n    scartata: {b!r}")
    print(f"{len(nuove)} traduzioni nuove, {len(conflitti)} conflitti, {len(scartate)} scartate")
    if "--prova" not in sys.argv and nuove:
        cat.update(nuove)
        f.write_text(json.dumps(dict(sorted(cat.items(), key=lambda x: x[0].lower())), ensure_ascii=False, indent=1)
                     + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
