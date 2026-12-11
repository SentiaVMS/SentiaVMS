"""Accorpamento delle identita' di persone nelle sezioni (30/11, richiesta dell'autore: «il riaccorpamento lo fa lui in
automatico e poi mi propone quelli su cui ha dei dubbi»).

Il problema: ogni passaggio classificato solo con il gruppo («Vicini» senza nome) e' un'identita' a se' («Vicino senza
nome N»): il 30/11 erano 85 nella sezione Persone, 74 viste una volta sola. Qui:
  - MAI: figure della stessa scena (persone diverse per costruzione, anche passando per le identita'), gruppi diversi,
    due nomi diversi, coppie che l'autore ha separato o giudicato «Sono diverse» (tabella `diverse`).
  - AUTOMATICO, solo con regole gia' misurate (niente soglie nuove):
      verso un'identita' CON nome: la regola delle persone (SOGLIE persona_nome: stesso giorno, p >= 0,95, almeno 2
      passaggi suoi a sostegno, una figura, la seconda identita' non a meno di 0,02);
      fra identita' SENZA nome: la regola di elementi.aggregate (p >= 0,98, reciprocamente le piu' simili, stesso
      giorno, una figura).
    Le immagini unite cosi' restano «da verificare» nella sezione (dati.assegnata = "sistema", elementi.verify_auto).
  - DUBBIO: tutto il resto sopra FLOOR, anche fra giorni diversi: proposte raggruppate per identita' di destinazione,
    l'autore sceglie «Unisci» / «Sono diverse». Ogni risposta e' registrata (tabella `accorpamenti`): e' l'unica verita'
    per gli accorpamenti fra giorni e senza nome.
"""
import json
import logging
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))
from lingua import t  # noqa: E402
log = logging.getLogger("sentiavms")

PERSON_GROUPS = ("familiari", "vicini", "sconosciuti")
FLOOR = 0.6                 # sotto: nessuna proposta (troppo diversi per valere un clic)
MAX_CARDS = 40              # proposte mostrate (le piu' probabili prima)

SCHEMA = """
CREATE TABLE IF NOT EXISTS diverse (n INTEGER PRIMARY KEY AUTOINCREMENT, foglie_a TEXT, foglie_b TEXT, ora TEXT);
CREATE TABLE IF NOT EXISTS accorpamenti (
  n INTEGER PRIMARY KEY AUTOINCREMENT, ora TEXT, chi TEXT, esito TEXT, a TEXT, b TEXT, p REAL, stesso_giorno INTEGER,
  camere TEXT);
"""


def _ensure(c):
    c.executescript(SCHEMA)


def _events(E, c, root: str) -> set:
    out = set()
    for leaf in E.leaves(c, root):
        r = c.execute("SELECT evento FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
        if r and r["evento"]:
            out.add(r["evento"])
    return out


def _plates(E, c, root: str) -> set:
    """Targhe dell'identita' (scritta a mano o lette nei suoi passaggi)."""
    out = set()
    pl = E.attrs(c, root).get("targa")
    if pl:
        out.add(pl)
    for leaf in E.leaves(c, root):
        r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
        pl = json.loads(r["dati"] or "{}").get("targa") if r else None
        if pl:
            out.add(pl)
    return out


def kept_different(E, c, ra: str, rb: str) -> bool:
    la, lb = set(E.leaves(c, ra)), set(E.leaves(c, rb))
    for r in c.execute("SELECT foglie_a, foglie_b FROM diverse"):
        a, b = set(json.loads(r[0])), set(json.loads(r[1]))
        if (la & a and lb & b) or (la & b and lb & a):
            return True
    return False


def never(E, c, ra: str, rb: str, splits=None) -> str | None:
    """Motivo per cui due identita' non si possono unire (None = si possono)."""
    na, nb = E.node(c, ra), E.node(c, rb)
    if not na or not nb or ra == rb:
        return "stessa o inesistente"
    if na["gruppo"] != nb["gruppo"]:
        return "gruppi diversi"
    if na["nome"] and nb["nome"] and na["nome"].lower() != nb["nome"].lower():
        return "due nomi diversi"
    if _events(E, c, ra) & _events(E, c, rb):
        return "figure della stessa scena"
    pa, pb = _plates(E, c, ra), _plates(E, c, rb)
    if pa and pb and not any(E._plate_close(x, y) for x in pa for y in pb):
        return "targhe diverse"
    if kept_different(E, c, ra, rb):
        return "separate da te"
    splits = splits if splits is not None else E._user_splits(c)
    if any(E._kept_apart(splits, leaf, ra, rb) for leaf in E.leaves(c, ra)) \
            or any(E._kept_apart(splits, leaf, rb, ra) for leaf in E.leaves(c, rb)):
        return "separate da te"
    return None


def _why_text(why: str) -> str:
    """Motivo di never() a parole (never() resta in italiano: si confronta)."""
    return {"stessa o inesistente": t("stessa o inesistente"), "gruppi diversi": t("gruppi diversi"),
            "due nomi diversi": t("due nomi diversi"), "figure della stessa scena": t("figure della stessa scena"),
            "targhe diverse": t("targhe diverse"), "separate da te": t("separate da te")}.get(why, why)


def _scores(E, items: list[dict]):
    """Matrice delle probabilita' fra passaggi (stesso giorno o no), come elementi._prob ma vettoriale."""
    import numpy as np
    import fisionomia as F
    mc = np.stack([i["mc"] for i in items])
    mo = np.stack([i["mo"] for i in items])
    s = (np.round(mc @ mc.T, 3) + np.round(mo @ mo.T, 3)) / 2
    day = np.array([i["day"] for i in items])
    same = day[:, None] == day[None, :]
    z = F.A0 + F.A_APP * s - np.where(same, 0.0, F.CROSS_DAY_PENALTY)
    return 1 / (1 + np.exp(-z)), same


def proposals(cfg: dict, c=None) -> dict:
    """Accorpamenti possibili nella sezione Persone: automatici (regole misurate) e dubbi (da decidere)."""
    import elementi as E
    c = c or E.connect(cfg)
    _ensure(c)
    items = [i for i in E._person_items(cfg, c) if i["gruppo"] in PERSON_GROUPS]
    if len(items) < 2:
        return {"automatici": [], "dubbi": []}
    P, SAME = _scores(E, items)
    idx: dict[str, list[int]] = {}
    for k, i in enumerate(items):
        idx.setdefault(i["root"], []).append(k)
    roots = {r: E.node(c, r) for r in idx}
    splits = E._user_splits(c)
    th_name, sup_name = E.SOGLIE["persona_nome"]
    th_un = E.SOGLIE["persona_gruppo"][0]
    best_un: dict[str, tuple[float, str]] = {}
    cand: dict[str, list[dict]] = {}
    for ra, ka in idx.items():
        na = roots[ra]
        if na["nome"]:
            continue                      # si accorpano i frammenti senza nome (verso chiunque)
        for rb, kb in idx.items():
            if rb == ra or roots[rb]["gruppo"] != na["gruppo"]:
                continue
            sub = P[ka][:, kb]
            p = float(sub.max())
            if p < FLOOR:
                continue
            same_sub = SAME[ka][:, kb]
            p_day = float((sub * same_sub).max()) if same_sub.any() else 0.0
            # sostegno: passaggi FIDATI con una figura della destinazione, stesso giorno, p >= 0,8
            sup = 0
            for jj, j in enumerate(kb):
                if items[j]["fidata"] and items[j]["una"] and same_sub[:, jj].any() and float(sub[:, jj].max()) >= 0.8:
                    sup += 1
            una = all(items[k]["una"] for k in ka) and all(items[j]["una"] for j in kb)
            cand.setdefault(ra, []).append({"a": ra, "b": rb, "p": round(p, 4), "p_giorno": round(p_day, 4),
                                            "sostegno": sup, "una": una})
            if not roots[rb]["nome"] and una:
                if p_day > best_un.get(ra, (0.0, ""))[0]:
                    best_un[ra] = (p_day, rb)
    auto, doubt = [], []
    for ra, cs in cand.items():
        cs.sort(key=lambda x: -x["p"])
        cs = [x for x in cs if never(E, c, x["a"], x["b"], splits) is None]
        if not cs:
            continue
        top = cs[0]
        second = cs[1]["p_giorno"] if len(cs) > 1 else 0.0
        nb = roots[top["b"]]
        is_auto = False
        if nb["nome"]:
            is_auto = (top["una"] and top["p_giorno"] >= th_name and top["sostegno"] >= sup_name
                       and second < top["p_giorno"] - 0.02)
        else:
            mutual = best_un.get(top["b"], (0.0, ""))[1] == ra and best_un.get(ra, (0.0, ""))[1] == top["b"]
            is_auto = top["una"] and mutual and top["p_giorno"] >= th_un
        (auto if is_auto else doubt).append(top)
    out_cards, n = _cards(E, c, doubt)
    return {"automatici": auto, "dubbi": out_cards, "dubbi_totale": n}


def _cards(E, c, doubt: list[dict]) -> tuple[list[dict], int]:
    """Coppie dubbie -> una scheda per destinazione (la coppia una volta sola; destinazione = quella con il nome o con
    piu' passaggi); prima le destinazioni con un nome, poi le piu' probabili."""
    roots: dict[str, dict] = {}

    def nd(r):
        if r not in roots:
            roots[r] = E.node(c, r)
        return roots[r]

    def size(r):
        return (bool(nd(r)["nome"]), len(E.leaves(c, r)), r)
    seen, uniq = set(), []
    shown: dict[str, bool] = {}

    def visible(r):       # con almeno un'immagine: una proposta senza immagini non si puo' giudicare (10/12)
        if r not in shown:
            shown[r] = E.has_image(c, r)
        return shown[r]
    for x in sorted(doubt, key=lambda x: -x["p"]):
        key = frozenset((x["a"], x["b"]))
        if key in seen:
            continue
        seen.add(key)
        if not (visible(x["a"]) and visible(x["b"])):
            continue
        if size(x["a"]) > size(x["b"]):
            x = {**x, "a": x["b"], "b": x["a"]}
        uniq.append(x)
    cards: dict[str, dict] = {}
    for x in uniq:
        nb = nd(x["b"])
        cd = cards.setdefault(x["b"], {"destinazione": x["b"], "nome": nb["nome"], "gruppo": nb["gruppo"],
                                       "specie": nb["specie"], "ritratto": E.portrait_of(c, x["b"]),
                                       "passaggi": len(E.leaves(c, x["b"])), "frammenti": []})
        na = nd(x["a"])
        same = None if x.get("p_giorno") is None else x["p_giorno"] >= x["p"] - 1e-9
        cd["frammenti"].append({"radice": x["a"], "p": x["p"], "stesso_giorno": same,
                                "passaggi": len(E.leaves(c, x["a"])), "ritratto": E.portrait_of(c, x["a"]),
                                "nome": na["nome"], "gruppo": na["gruppo"], "motivo": x.get("motivo")})
    out = sorted(cards.values(), key=lambda d: (d["nome"] is None, -max(f["p"] for f in d["frammenti"])))
    return out[:MAX_CARDS], len(uniq)


# veicoli e animali: forma + colore (veicoli.aspect_similarity). Sopra la soglia unisce gia' il sistema
# (elementi.aggregate_vehicles / aggregate_animals); qui la fascia dei dubbi, sotto quella soglia
# animali: dalla taratura del 25/11 animali diversi arrivano a 0,58 -> sotto 0,62 niente proposta (rumore)
ASPECT_DOUBT = {"veicolo": (0.60, "VEHICLE_SAME"), "animale": (0.62, "ANIMAL_SAME")}


def _proposals_aspect(cfg, c, specie: str) -> dict:
    import elementi as E
    import veicoli
    lo, hi_name = ASPECT_DOUBT[specie]
    hi = getattr(E, hi_name)
    # solo la sezione giusta: gli animali del gruppo «animali», i veicoli dei gruppi dei veicoli (niente disturbi,
    # oggetti o «non e' un veicolo»)
    ok_groups = ("animali",) if specie == "animale" else PERSON_GROUPS
    items = [i for i in E._aspect_items(cfg, c, specie) if i["gruppo"] in ok_groups]
    idx: dict[str, list[dict]] = {}
    for i in items:
        idx.setdefault(i["root"], []).append(i)
    splits = E._user_splits(c)
    doubt = []
    rs = sorted(idx)
    for k, ra in enumerate(rs):
        for rb in rs[k + 1:]:
            best = 0.0
            for x in idx[ra]:
                for y in idx[rb]:
                    s_ = veicoli.aspect_similarity(x["p"], y["p"])
                    if s_ is not None and s_ > best:
                        best = s_
            if best < lo:
                continue
            if never(E, c, ra, rb, splits) is not None:
                continue
            doubt.append({"a": ra, "b": rb, "p": round(best, 4), "p_giorno": None,
                          "motivo": t("forma e colore simili (sopra la soglia, non unite per un'altra regola)")
                          if best >= hi else t("forma e colore simili")})
    cards, n = _cards(E, c, doubt)
    return {"automatici": [], "dubbi": cards, "dubbi_totale": n}


def _proposals_objects(cfg, c) -> dict:
    """Oggetti: stessa telecamera, riquadri sovrapposti e aspetto della zona simili ma sotto le soglie con cui il
    sistema li unisce da solo (elementi.OBJ_SAME_IOU / OBJ_SAME_LOOK)."""
    import numpy as np
    from PIL import Image
    import elementi as E
    roots = [r["id"] for r in c.execute("SELECT id FROM nodi WHERE padre IS NULL AND gruppo='oggetti' AND nota IS NULL")]
    items = []
    for rt in roots:
        for leaf in E.leaves(c, rt):
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
            if not r or not r["foto"] or not Path(r["foto"]).exists():
                continue
            d = json.loads(r["dati"] or "{}")
            b = d.get("riquadro_foto") or E._frac(r["riquadro"], d)
            if not b or b[2] - b[0] <= 0 or b[3] - b[1] <= 0:
                continue
            try:
                im = Image.open(r["foto"]).convert("L")
                W, H = im.size
                x0, y0 = int(b[0] * W), int(b[1] * H)
                a = np.asarray(im.crop((x0, y0, max(x0 + 2, int(b[2] * W)), max(y0 + 2, int(b[3] * H)))).resize((24, 48)),
                               dtype=np.float32).ravel()
            except Exception:
                continue
            sd = float(a.std())
            if sd >= 1e-3:
                items.append({"root": rt, "cam": r["camera"], "box": b, "look": (a - a.mean()) / sd})
    splits = E._user_splits(c)
    best: dict[tuple, tuple] = {}
    for i, x in enumerate(items):
        for y in items[i + 1:]:
            if x["root"] == y["root"] or x["cam"] != y["cam"]:
                continue
            ov = E._iou(x["box"], y["box"])
            if ov < 0.4:
                continue
            look = float(np.dot(x["look"], y["look"]) / len(x["look"]))
            if look < 0.5:
                continue
            key = tuple(sorted((x["root"], y["root"])))
            sc = min(ov / E.OBJ_SAME_IOU, look / E.OBJ_SAME_LOOK)
            if sc > best.get(key, (0.0,))[0]:
                best[key] = (sc, ov, look)
    doubt = []
    for (ra, rb), (sc, ov, look) in best.items():
        if never(E, c, ra, rb, splits) is not None:
            continue
        doubt.append({"a": ra, "b": rb, "p": round(min(sc, 1.0), 4), "p_giorno": None,
                      "motivo": t("stesso punto ({ov}% sovrapposti), aspetto simile ({look}%)",
                                  ov=f"{ov * 100:.0f}", look=f"{look * 100:.0f}")})
    cards, n = _cards(E, c, doubt)
    return {"automatici": [], "dubbi": cards, "dubbi_totale": n}


def proposals_for(cfg: dict, kind: str) -> dict:
    """Proposte della sezione: persone / veicoli / animali / oggetti."""
    import elementi as E
    c = E.connect(cfg)
    _ensure(c)
    if kind == "persone":
        return proposals(cfg, c)
    if kind == "veicoli":
        return _proposals_aspect(cfg, c, "veicolo")
    if kind == "animali":
        return _proposals_aspect(cfg, c, "animale")
    if kind == "oggetti":
        return _proposals_objects(cfg, c)
    if kind == "imparati":                     # scheda unica di animali e oggetti (11/12)
        a, o = _proposals_aspect(cfg, c, "animale"), _proposals_objects(cfg, c)
        return {"automatici": [], "dubbi": a["dubbi"] + o["dubbi"],
                "dubbi_totale": a.get("dubbi_totale", len(a["dubbi"])) + o.get("dubbi_totale", len(o["dubbi"]))}
    raise ValueError(t("sezione sconosciuta: {sezione}", sezione=kind))


def _log(c, chi, esito, a, b, p=None, same=None):
    import elementi as E
    c.execute("INSERT INTO accorpamenti(ora, chi, esito, a, b, p, stesso_giorno, camere) VALUES (?,?,?,?,?,?,?,?)",
              (E.now(), chi, esito, a, b, p, None if same is None else int(same), None))


def apply_auto(cfg: dict) -> int:
    """Accorpamenti automatici (regole misurate): le immagini unite restano da verificare nella sezione."""
    import elementi as E
    c = E.connect(cfg)
    res = proposals(cfg, c)
    n = 0
    if not res["automatici"]:
        return 0
    c.execute("BEGIN IMMEDIATE")
    try:
        for x in res["automatici"]:
            ra, rb = E.root_of(c, x["a"]), E.root_of(c, x["b"])
            if never(E, c, ra, rb) is not None:
                continue
            moved = E.leaves(c, ra)
            E.associate(c, [ra, rb], chi="sistema", automatico=True, anche_classificate=True)
            for leaf in moved:
                r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
                d = json.loads(r["dati"] or "{}")
                d["assegnata"] = "sistema"
                d["accorpata"] = {"verso": rb, "p": x["p_giorno"], "ora": E.now()}
                c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (E._j(d), leaf))
            _log(c, "sistema", "automatico", ra, rb, x["p_giorno"], True)
            n += 1
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    if n:
        log.info("elementi: %d accorpamenti automatici di persone (da verificare nella sezione)", n)
    return n


def merge(cfg: dict, a: str, b: str, p=None) -> dict:
    """«Unisci» dell'autore: a entra in b (una sola identita'); annullabile dalle modifiche."""
    import elementi as E
    c = E.connect(cfg)
    _ensure(c)
    c.execute("BEGIN IMMEDIATE")
    try:
        ra, rb = E.root_of(c, a), E.root_of(c, b)
        why = never(E, c, ra, rb)
        if why and why != "separate da te":
            raise ValueError(t("non si possono unire: {motivo}", motivo=_why_text(why)))
        first = c.execute("SELECT COALESCE(MAX(n), 0) FROM audit").fetchone()[0]
        root = E.associate(c, [rb, ra])
        _log(c, "utente", "unisci", ra, rb, p)
        ns = [r[0] for r in c.execute("SELECT n FROM audit WHERE n>? ORDER BY n", (first,))]
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    return {"radice": root, "audit": ns}


def mark_different(cfg: dict, a: str, b: str, p=None) -> dict:
    """«Sono diverse»: la coppia non viene piu' proposta ne' unita dal sistema."""
    import elementi as E
    c = E.connect(cfg)
    _ensure(c)
    c.execute("BEGIN IMMEDIATE")
    try:
        ra, rb = E.root_of(c, a), E.root_of(c, b)
        c.execute("INSERT INTO diverse(foglie_a, foglie_b, ora) VALUES (?,?,?)",
                  (json.dumps(E.leaves(c, ra)), json.dumps(E.leaves(c, rb)), E.now()))
        _log(c, "utente", "diverse", ra, rb, p)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    return {"ok": True}


if __name__ == "__main__":
    import os
    cfg = json.loads(percorsi.config().read_text())
    argv = sys.argv[1:]
    try:
        if not argv or argv[0] == "--proposte":
            out = proposals_for(cfg, argv[1] if len(argv) > 1 else "persone")
        elif argv[0] == "--unisci":
            out = merge(cfg, argv[1], argv[2], float(argv[3]) if len(argv) > 3 else None)
        elif argv[0] == "--diverse":
            out = mark_different(cfg, argv[1], argv[2], float(argv[3]) if len(argv) > 3 else None)
        elif argv[0] == "--automatici":
            out = {"accorpati": apply_auto(cfg)}
        else:
            out = {"errore": t("comando sconosciuto")}
    except Exception as e:
        out = {"errore": str(e)}
    print(json.dumps(out, ensure_ascii=False, default=str))
