#!/usr/bin/env python3
"""Scrive i file di traduzione dell'app dai cataloghi lingue/<lingua>.json.

    python3 lingue/genera.py <cartella Resources dell'app>

Per ogni catalogo: <Resources>/<lingua>.lproj/Localizable.strings (UTF-8; vuote le traduzioni mancanti: restano in
italiano). Piu' it.lproj vuoto: l'italiano e' la lingua dei testi nel codice, e la cartella serve a macOS per sapere
che l'app lo parla (la lingua di riserva del pacchetto e' l'inglese). Usato da distribuzione/pacchetto.sh e dalle
catture del manuale.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

QUI = Path(__file__).resolve().parent


def strings(cat: dict) -> str:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
    righe = [f'"{esc(k)}" = "{esc(v)}";' for k, v in sorted(cat.items()) if v]
    return "/* generato da lingue/genera.py: non modificare */\n" + "\n".join(righe) + "\n"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    res = Path(sys.argv[1])
    lingue = ["it"]
    (res / "it.lproj").mkdir(parents=True, exist_ok=True)
    (res / "it.lproj" / "Localizable.strings").write_text("/* italiano: i testi sono nel codice */\n")
    for f in sorted(QUI.glob("*.json")):
        cat = json.loads(f.read_text())
        d = res / f"{f.stem}.lproj"
        d.mkdir(parents=True, exist_ok=True)
        (d / "Localizable.strings").write_text(strings(cat))
        lingue.append(f.stem)
        print(f"{f.stem}.lproj: {sum(1 for v in cat.values() if v)} traduzioni")
    print("lingue:", " ".join(lingue))
    return 0


if __name__ == "__main__":
    sys.exit(main())
