#!/usr/bin/env python3
"""Testi da tradurre e quanti sono gia' tradotti, per ogni lingua del catalogo (lingue/<lingua>.json).

Testi dell'interfaccia (chiave = il testo italiano, come compare nel codice):
  - Swift: le scritte fisse di SwiftUI (Text, Label, Button, Toggle, Section, Picker, Menu, Link, TextField, .help,
    .navigationTitle, .alert, ...) e i testi avvolti in L("..."). Un valore dentro una scritta fissa (`\\(n)`) diventa
    un segnaposto come lo scrive SwiftUI: %lld per i numeri interi, %@ per i testi (qui stimato dal nome: le
    schermate in inglese con -NSShowNonLocalizedStrings YES mostrano in MAIUSCOLO le chiavi sbagliate).
  - Python: i testi avvolti in t("...").
  - Stessa parola con due significati: `L("Annulla", contesto: "menu Modifica")` -> chiave "Annulla|menu Modifica".

    python3 lingue/copertura.py                    riepilogo per file
    python3 lingue/copertura.py --mancanti [FILE]  testi senza traduzione, con file e riga
    python3 lingue/copertura.py --nuove [FILE]     testi senza traduzione come JSON {chiave: ""} (da tradurre)
    python3 lingue/copertura.py --verifica         segnaposti diversi fra chiave e traduzione, traduzioni orfane
    --lingua en                                    lingua da controllare (predefinita: en)
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

QUI = Path(__file__).resolve().parent
CODE = QUI.parent

SWIFT_CHIAMATE = (r"(?<![\w.])(?:Text|Label|Button|Toggle|Section|Picker|Menu|Link|TextField|SecureField|GroupBox|"
                  r"DisclosureGroup|LabeledContent|Stepper|ProgressView|L)\(\s*|"
                  r"\.(?:help|navigationTitle|alert|confirmationDialog)\(\s*")
NUMERI = re.compile(r"(^|\W)(n|num|count|todo|total|totale|i|k|days|giorni|ore|hours|minutes|minuti|seconds|secondi)$"
                    r"|\.count$|^Int\(|\bcount\b", re.I)


def _letterale(src: str, i: int) -> tuple[str, int, bool] | None:
    """Letterale Swift che inizia a src[i] == '"' -> (chiave con segnaposti, fine, aveva valori dentro)."""
    if src.startswith('"""', i):
        return _letterale_multiriga(src, i)
    out, j, valori = [], i + 1, False
    while j < len(src):
        c = src[j]
        if c == '"':
            return "".join(out), j + 1, valori
        if c == "\n":
            return None
        if c == "\\":
            nxt = src[j + 1]
            if nxt == "(":                      # valore dentro: \( ... ) con parentesi annidate
                prof, k = 1, j + 2
                while k < len(src) and prof:
                    prof += {"(": 1, ")": -1}.get(src[k], 0)
                    k += 1
                espr = src[j + 2:k - 1].strip()
                if espr.startswith("verbatim:"):
                    espr = espr[9:].strip()
                out.append("%lld" if NUMERI.search(espr) else "%@")
                valori = True
                j = k
                continue
            out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, nxt))
            j += 2
            continue
        out.append(c)
        j += 1
    return None


def _letterale_multiriga(src: str, i: int) -> tuple[str, int, bool] | None:
    """Letterale Swift su più righe (\"\"\"): rientro della chiusura tolto, «\\» a fine riga unisce le righe."""
    a = src.find("\n", i + 3)
    b = src.find('"""', a)
    if a < 0 or b < 0:
        return None
    corpo = src[a + 1:b]
    righe = corpo.split("\n")
    rientro = len(righe[-1]) if not righe[-1].strip() else 0
    righe = [r[rientro:] for r in righe[:-1]] if rientro or not righe[-1].strip() else [r[rientro:] for r in righe]
    testo, j = "", 0
    for n, r in enumerate(righe):
        if r.endswith("\\") and not r.endswith("\\\\"):
            testo += r[:-1]
        else:
            testo += r + ("\n" if n < len(righe) - 1 else "")
    if "\\(" in testo:
        return None
    testo = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), testo)
    return testo, b + 3, False


def testi_swift(f: Path) -> list[tuple[str, int]]:
    src = f.read_text()
    trovati = []
    for m in re.finditer(SWIFT_CHIAMATE, src):
        if src.startswith("verbatim:", m.end()):
            continue
        i = m.end()
        if i >= len(src) or src[i] != '"':
            continue
        r = _letterale(src, i)
        if r and re.search(r"[A-Za-zÀ-ÿ]", r[0]):
            ctx = re.match(r'\s*,\s*contesto:\s*"([^"]+)"', src[r[1]:r[1] + 200])
            trovati.append((r[0] + ("|" + ctx.group(1) if ctx else ""), src.count("\n", 0, i) + 1))
    return trovati


PY_T = re.compile(r"""(?<![\w.])t\(\s*(?P<q>"|')(?P<s>(?:\\.|(?!(?P=q)).)*)(?P=q)""")


def testi_python(f: Path) -> list[tuple[str, int]]:
    src = f.read_text()
    out = []
    for m in PY_T.finditer(src):
        s = bytes(m.group("s"), "utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")
        out.append((s, src.count("\n", 0, m.start()) + 1))
    return out


def testi_catalogo_telecamere() -> list[str]:
    """Testi del catalogo delle marche (catalogo_telecamere.json) che l'app mostra passandoli da L()."""
    f = CODE / "catalogo_telecamere.json"
    if not f.exists():
        return []
    out = []
    for b in json.loads(f.read_text()).get("marche", []):
        out += [b[k] for k in ("sottotitolo", "motivo", "note") if b.get(k)] + list(b.get("passi") or [])
        for m in b.get("modelli") or []:
            out += [m[k] for k in ("nome", "sottotitolo", "etichetta_password", "aiuto_password") if m.get(k)]
    return out


def inventario() -> dict[str, list[tuple[str, int]]]:
    """{chiave: [(file, riga), ...]}"""
    inv: dict[str, list] = defaultdict(list)
    for f in sorted((CODE / "tray").glob("*.swift")):
        for k, r in testi_swift(f):
            inv[k].append((f.relative_to(CODE).as_posix(), r))
    for f in sorted(CODE.glob("*.py")):
        if f.name == "lingua.py":                      # solo esempi nei commenti
            continue
        for k, r in testi_python(f):
            inv[k].append((f.relative_to(CODE).as_posix(), r))
    for k in testi_catalogo_telecamere():
        inv[k].append(("catalogo_telecamere.json", 0))
    return inv


def segnaposti(s: str) -> tuple[Counter, set]:
    return Counter(re.findall(r"%(?:\d+\$)?(?:lld|ld|d|@|lf|f|\.\d+f|s)", s)), set(re.findall(r"\{(\w*)[^{}]*\}", s))


def _forma(k: str) -> str:
    """Chiave senza il tipo dei segnaposti: la stima del tipo (%lld / %@) dal nome del valore può sbagliare."""
    return re.sub(r"%(?:lld|ld|d|@|lf|f|\.\d+f)", "%_", k)


def main() -> int:
    lingua = sys.argv[sys.argv.index("--lingua") + 1] if "--lingua" in sys.argv else "en"
    cat_f = QUI / f"{lingua}.json"
    cat = json.loads(cat_f.read_text()) if cat_f.exists() else {}
    inv = inventario()
    # una chiave stimata con il tipo sbagliato conta come tradotta se c'è la stessa frase con il tipo giusto
    originale = dict(cat)
    per_forma = {_forma(k): v for k, v in cat.items() if v}
    for k in list(inv):
        if not cat.get(k) and per_forma.get(_forma(k)):
            cat[k] = per_forma[_forma(k)]
    filtro = next((a for a in sys.argv[1:] if not a.startswith("--") and a != lingua), None)

    def nel_filtro(k):
        return not filtro or any(filtro in f for f, _ in inv[k])

    if "--verifica" in sys.argv:
        problemi = 0
        for k, v in originale.items():
            if v and segnaposti(k) != segnaposti(v):
                print(f"segnaposti diversi: {k!r} -> {v!r}")
                problemi += 1
        forme = {_forma(k) for k in inv}
        orfane = [k for k in originale if k not in inv and _forma(k) not in forme]
        for k in orfane:
            print(f"non piu' nel codice: {k!r}")
        print(f"{problemi} problemi, {len(orfane)} traduzioni non piu' usate")
        return 1 if problemi else 0
    mancanti = sorted((k for k in inv if not cat.get(k) and nel_filtro(k)), key=lambda k: inv[k][0])
    if "--nuove" in sys.argv:
        print(json.dumps({k: "" for k in mancanti}, ensure_ascii=False, indent=1))
        return 0
    if "--mancanti" in sys.argv:
        for k in mancanti:
            f, r = inv[k][0]
            print(f"{f}:{r}  {k}")
        print(f"{len(mancanti)} testi senza traduzione ({lingua})")
        return 0
    per_file: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for k, posti in inv.items():
        for f in {f for f, _ in posti}:
            per_file[f][0] += 1
            per_file[f][1] += bool(cat.get(k))
    for f, (tot, ok) in sorted(per_file.items(), key=lambda x: (x[1][1] / x[1][0], x[0])):
        print(f"{ok:5d}/{tot:<5d} {100 * ok // tot:3d}%  {f}")
    tot = len(inv)
    ok = sum(1 for k in inv if cat.get(k))
    print(f"\n{ok}/{tot} testi tradotti in {lingua} ({100 * ok // max(tot, 1)}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
