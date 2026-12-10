"""Prova del riconoscimento fisionomico (fisionomia.py) sugli eventi veri del 21/11/2026.

Persone riconosciute a occhio da Claude guardando i ritagli (stessa giornata, vestiti uguali):
  sei persone (A-F) distinte da abbigliamento e accessori diversi, viste da piu' telecamere;
  una di loro non classificata.
Misura: il passaggio piu' simile e' della stessa persona? Quante coppie di persone diverse superano p >= 0,8?
Impronte in una cartella temporanea (niente registro, niente FORENSE). Uso: .venv/bin/python prove/prova_fisionomia.py
"""
import itertools
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fisionomia as F  # noqa: E402
import registro_eventi as R  # noqa: E402

C, K = "Telecamera esterna 1_2026-11-21_", "Telecamera esterna 2_2026-11-21_"
PEOPLE = {
    "A": [C + t for t in ("15-50-56", "15-51-09", "15-53-20", "15-54-08", "15-55-37", "15-56-04", "15-57-59", "15-59-49",
                          "16-00-32", "16-02-01", "16-03-30", "16-08-31", "16-08-57", "16-13-23", "16-15-58", "16-17-37",
                          "16-23-08", "16-24-57", "16-26-57", "16-36-31")],
    "B": [C + "15-12-45", C + "15-13-42"],
    "C": [K + t for t in ("16-30-43", "16-31-23", "16-54-36", "16-55-41")],
    "D": [K + t for t in ("15-47-44", "16-14-00", "16-22-19", "16-24-04")],
    "E": [K + t for t in ("16-39-45", "16-42-46", "17-06-00", "17-06-55", "17-07-33")],
    "F": [K + "14-32-30", K + "14-33-25"],
}


def main():
    tmp = Path(tempfile.mkdtemp(prefix="fisionomia_"))
    F.prints_dir = lambda cfg, ev: tmp
    F.compare = lambda cfg, ev, *a: {}
    cfg = json.loads(F.percorsi.config().read_text())
    ident = {e: k for k, v in PEOPLE.items() for e in v}
    rows = {r["evento"]: r for r in R.read(cfg, kinds=("esito",)) if r["evento"] in ident}
    floors = {c: F.floor_model(cfg, c) for c in ("Telecamera esterna 1", "Telecamera esterna 2")}
    for e in ident:
        if e in rows:
            F.process(cfg, rows[e], floors)
    P = {e: F.load_print(cfg, e) for e in ident}
    P = {e: p for e, p in P.items() if p}
    right = 0
    for e in P:
        best = max((x for x in P if x != e), key=lambda x: F.probability(F.similarity(P[e], P[x]), True))
        right += ident[best] == ident[e]
    same = diff = same80 = diff80 = 0
    for a, b in itertools.combinations(P, 2):
        p = F.probability(F.similarity(P[a], P[b]), True)
        if ident[a] == ident[b]:
            same += 1
            same80 += p >= 0.8
        else:
            diff += 1
            diff80 += p >= 0.8
    print(f"eventi con impronta {len(P)}/{len(ident)}; passaggio piu' simile della stessa persona {right}/{len(P)}")
    print(f"p >= 0,8: stessa persona {same80}/{same}, persone diverse {diff80}/{diff}")
    ok = right >= 0.95 * len(P) and diff80 == 0
    print("OK" if ok else "DA RIVEDERE")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
