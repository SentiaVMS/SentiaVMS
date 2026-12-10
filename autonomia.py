"""Misura dell'assegnazione automatica (30/11, richiesta dell'autore: «il sistema deve assegnare gli eventi in autonomia dopo
aver accumulato i dataset necessari»; analisi funzionale con Fable).

Tre cose, nessuna delle quali assegna niente:
  1. DECISIONI OMBRA (`record_shadow`, a ogni giro del servizio dentro elementi.assign_pending): per ogni persona ancora
     da classificare (una figura) il sistema registra cosa deciderebbe FRA GIORNI DIVERSI, con la galleria dei soli
     giorni precedenti, sulla stessa telecamera e sulle altre. Le regole sono congelate (SHADOW_*): la prima decisione
     di una scheda non cambia piu', e quando l'autore la classifica si vede se era giusta. Unico modo di misurare senza
     adattare le soglie ai dati con cui le si giudica.
  2. ERRORI DAL VIVO dell'automatica di oggi (stesso giorno): assegnazioni del sistema poi corrette dall'autore (staccate,
     annullate, finite in un'altra identita'). «Non corretta» NON vuol dire «giusta»: si dice quante nessuno ha guardato.
  3. RAPPORTO (`report`): righe semplici per l'analisi giornaliera, criteri per persona per proporre lo sblocco
     dell'automatica fra giorni (decisione che resta dell'autore), insieme aperto (nome dato a chi non e' in galleria)
     contato a parte, limiti superiori al 95%.
Fonte della verita': solo le classificazioni dell'autore (rilevazioni «fidate»).
"""
import datetime as dt
import json
import logging
import math
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))
from lingua import t  # noqa: E402
log = logging.getLogger("sentiavms")

# regole ombra CONGELATE il 30/11 (cambiarle = nuova versione: le vecchie decisioni restano con la loro)
SHADOW_VERSION = 1
SHADOW_MARGIN = 0.08        # vantaggio della prima identita' sulla seconda (somiglianza grezza clip+osnet)
SHADOW_TOPK = 3             # punteggio di un'identita' = media dei suoi K passaggi piu' simili
MODES = ("stessa_telecamera", "altre_telecamere")

# criteri per PROPORRE all'autore lo sblocco fra giorni (analisi funzionale del 30/11)
UNLOCK_PERSON = {"giorni": 10, "passaggi": 30, "decisioni": 30}
UNLOCK_GLOBAL = ((0, 149), (1, 236))      # 0 errori su >= 149 decisioni (<= 2%), oppure 1 su >= 236
OPEN_MIN = 100                             # non in galleria valutati senza nessun nome sbagliato

CONTROL_DAYS = 30           # assegnazioni automatiche degli ultimi giorni considerate

SCHEMA = """
CREATE TABLE IF NOT EXISTS ombra (
  rilevazione TEXT, modo TEXT, versione INTEGER, radice TEXT, punteggio REAL, margine REAL, seconda TEXT,
  camera TEXT, infrarosso INTEGER, giorno TEXT, ora TEXT, PRIMARY KEY (rilevazione, modo, versione));
"""


def _ensure(c):
    c.executescript(SCHEMA)


def upper_bound(n: int, k: int, conf: float = 0.95) -> float | None:
    """Limite superiore (unilaterale, Clopper-Pearson) del tasso di errore con k errori su n decisioni."""
    if n <= 0:
        return None
    if k >= n:
        return 1.0
    if k == 0:
        return 1.0 - (1.0 - conf) ** (1.0 / n)
    alpha = 1.0 - conf

    def cdf(p):          # P(X <= k) con X ~ Bin(n, p)
        return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))
    lo, hi = k / n, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if cdf(mid) > alpha:
            lo = mid
        else:
            hi = mid
    return hi


def _sim(a, b) -> float:
    return (float(a["mc"] @ b["mc"]) + float(a["mo"] @ b["mo"])) / 2


def _decide(me: dict, gallery: list[dict]) -> dict | None:
    """Decisione ombra: None se non decidibile (meno di due identita' in galleria)."""
    by: dict[str, list[float]] = {}
    for o in gallery:
        by.setdefault(o["root"], []).append(_sim(me, o))
    if len(by) < 2:
        return None
    sc = {k: sum(sorted(v, reverse=True)[:SHADOW_TOPK]) / min(SHADOW_TOPK, len(v)) for k, v in by.items()}
    rk = sorted(sc.items(), key=lambda kv: -kv[1])
    (k1, s1), (k2, s2) = rk[0], rk[1]
    margin = s1 - s2
    return {"radice": k1 if margin >= SHADOW_MARGIN else None, "punteggio": round(s1, 4), "margine": round(margin, 4),
            "seconda": k2}


def record_shadow(cfg: dict, c, items: list[dict], pending: list[str]) -> int:
    """Decisioni ombra delle schede da classificare non ancora registrate (una figura). Ritorna quante nuove."""
    import elementi as E
    _ensure(c)
    pend = set(pending)
    done = {(r[0], r[1]) for r in c.execute("SELECT rilevazione, modo FROM ombra WHERE versione=?", (SHADOW_VERSION,))}
    gal = [o for o in items if o.get("da_utente", o["fidata"]) and o["una"] and o["gruppo"]
           and E.is_identity(E.node(c, o["root"]))]
    rows = []
    for me in items:
        if me["id"] not in pend or not me["una"] or not me.get("day"):
            continue
        for mode in MODES:
            if (me["id"], mode) in done:
                continue
            g = [o for o in gal if o["ir"] == me["ir"] and o["day"] < me["day"]
                 and ((o.get("camera") == me.get("camera")) == (mode == "stessa_telecamera"))]
            d = _decide(me, g)
            if d is None:
                continue
            rows.append((me["id"], mode, SHADOW_VERSION, d["radice"], d["punteggio"], d["margine"], d["seconda"],
                         me.get("camera"), int(bool(me["ir"])), me["day"], E.now()))
    if rows:
        c.execute("BEGIN IMMEDIATE")
        try:
            c.executemany("INSERT OR IGNORE INTO ombra VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    return len(rows)


def _auto_people(E, c, days: int = CONTROL_DAYS) -> list[tuple[str, str]]:
    """(rilevazione, identita') delle assegnazioni automatiche di persone degli ultimi giorni, non annullate."""
    since = (dt.datetime.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")
    out = []
    for a in c.execute("""SELECT * FROM audit WHERE chi='sistema' AND azione='associa' AND annullata=0 AND ora>=?""",
                       (since,)).fetchall():
        dopo = json.loads(a["dopo"] or "{}")
        if dopo.get("gruppo") not in ("familiari", "vicini", "sconosciuti"):
            continue
        target = dopo.get("radice") or a["nodo"]
        for x in json.loads(a["prima"] or "{}").get("radici", []):
            leaf = str(x.get("id", ""))
            ln = E.node(c, leaf) if leaf.startswith("R-") and not x.get("gruppo") else None
            if ln and ln["specie"] == "persona":
                out.append((leaf, target))
    return out


def _truth(E, c, rid: str) -> dict | None:
    """Etichetta dell'autore della rilevazione (None se non classificata da lui)."""
    r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    if not r:
        return None
    d = json.loads(r["dati"] or "{}")
    root = E.node(c, E.root_of(c, rid))
    if not root or not root["gruppo"] or root["automatico"] or d.get("assegnata") == "sistema" \
            or E.node(c, rid)["automatico"]:
        return None
    return {"radice": root["id"], "identita": E.is_identity(root), "nome": root["nome"], "gruppo": root["gruppo"]}


def _shadow_eval(E, c, cams_now: set) -> dict:
    out = {}
    for mode in MODES:
        dec = err = open_n = open_err = undecided = 0
        per: dict[str, dict] = {}
        errors = []
        for r in c.execute("SELECT * FROM ombra WHERE modo=? AND versione=?", (mode, SHADOW_VERSION)).fetchall():
            if cams_now and r["camera"] not in cams_now:
                continue                      # telecamere non piu' configurate: solo storico
            t = _truth(E, c, r["rilevazione"])
            if t is None:
                continue
            # insieme aperto: la persona non era in galleria (nessuna identita') -> ogni nome dato e' sbagliato
            if not t["identita"]:
                open_n += 1
                if r["radice"]:
                    open_err += 1
                    errors.append({"rilevazione": r["rilevazione"], "dato": r["radice"], "vero": t["gruppo"],
                                   "aperto": True})
                continue
            if not r["radice"]:
                undecided += 1
                continue
            dec += 1
            ok = E.root_of(c, r["radice"]) == t["radice"]
            err += not ok
            p = per.setdefault(t["radice"], {"decisioni": 0, "errori": 0})
            p["decisioni"] += 1
            p["errori"] += not ok
            if not ok:
                errors.append({"rilevazione": r["rilevazione"], "dato": r["radice"], "vero": t["radice"]})
        out[mode] = {"decise": dec, "errori": err, "non_decise": undecided, "limite": upper_bound(dec, err),
                     "aperto": open_n, "aperto_errori": open_err, "per_persona": per, "elenco_errori": errors[:20]}
    return out


def _live(E, c, days: int = 30) -> dict:
    """Assegnazioni automatiche (stesso giorno) degli ultimi giorni e quante l'autore ne ha corrette."""
    since = (dt.datetime.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")
    tot = corr = 0
    per: dict[str, dict] = {}
    for a in c.execute("""SELECT * FROM audit WHERE chi='sistema' AND azione='associa' AND ora>=?""", (since,)).fetchall():
        dopo = json.loads(a["dopo"] or "{}")
        prima = json.loads(a["prima"] or "{}")
        target = dopo.get("radice") or a["nodo"]
        if dopo.get("gruppo") not in ("familiari", "vicini", "sconosciuti"):
            continue                  # oggetti, animali, veicoli riuniti dal sistema: non e' l'automatica delle persone
        leaves = [x["id"] for x in prima.get("radici", []) if str(x.get("id", "")).startswith("R-")
                  and not x.get("gruppo")]
        for leaf in leaves:
            ln = E.node(c, leaf)
            if not ln or ln["specie"] != "persona":
                continue
            tot += 1
            now_root = E.root_of(c, leaf)
            # corretta: assegnazione annullata, o la scheda ora sta in un'altra identita' (staccata, spostata)
            moved = bool(a["annullata"]) or not E.node(c, target) or now_root != E.root_of(c, target)
            corr += bool(moved)
            p = per.setdefault(target, {"assegnate": 0, "corrette": 0})
            p["assegnate"] += 1
            p["corrette"] += bool(moved)
    return {"assegnate": tot, "corrette": corr, "giorni": days, "per_identita": per}


def _verified(c) -> dict:
    """Verifiche dell'utente sulle assegnazioni automatiche (elementi.verify_auto): giuste, sbagliate, ancora da fare."""
    import elementi as E
    out = {"giuste": 0, "sbagliate": 0, "da_verificare": 0}
    for r in c.execute("""SELECT id, dati FROM rilevazioni WHERE dati LIKE '%"verificata"%' OR dati LIKE '%"assegnata"%'"""):
        d = json.loads(r["dati"] or "{}")
        e = (d.get("verificata") or {}).get("esito")
        if e == "giusta":
            out["giuste"] += 1
        elif e == "sbagliata":
            out["sbagliate"] += 1
        elif d.get("assegnata") == "sistema" and E.node(c, r["id"]) and E.is_auto(c, r["id"]):
            out["da_verificare"] += 1
    n = out["giuste"] + out["sbagliate"]
    out["limite"] = upper_bound(n, out["sbagliate"])
    return out


def report(cfg: dict) -> dict:
    """Misura dell'automatica per l'analisi giornaliera (sola lettura, tranne la tabella ombra se manca)."""
    import elementi as E
    c = E.connect(cfg)
    _ensure(c)
    cams_now = {(cam.get("nome") or cam.get("name")) for cam in (cfg.get("telecamere") or cfg.get("cameras") or [])}
    items = E._person_items(cfg, c)
    gal = [o for o in items if o.get("da_utente", o["fidata"]) and o["una"] and o["gruppo"]]
    shadow = _shadow_eval(E, c, cams_now)
    live = _live(E, c)
    ver = _verified(c)
    same = shadow["stessa_telecamera"]
    # persone con un nome: quanto materiale c'e' sulle telecamere attuali e cosa manca per proporre lo sblocco
    people = []
    roots = {o["root"] for o in gal}
    for rid in roots:
        n = E.node(c, rid)
        if not n["nome"]:
            continue
        mine = [o for o in gal if o["root"] == rid and (not cams_now or o.get("camera") in cams_now)]
        days = len({o["day"] for o in mine})
        sp = same["per_persona"].get(rid, {"decisioni": 0, "errori": 0})
        need = []
        if days < UNLOCK_PERSON["giorni"]:
            need.append(t("{n} giorni in piu'", n=UNLOCK_PERSON["giorni"] - days))
        if len(mine) < UNLOCK_PERSON["passaggi"]:
            need.append(t("{n} passaggi classificati in piu'", n=UNLOCK_PERSON["passaggi"] - len(mine)))
        if sp["errori"]:
            need.append(t("{n} decisioni di prova sbagliate: si riparte da zero", n=sp["errori"]))
        elif sp["decisioni"] < UNLOCK_PERSON["decisioni"]:
            need.append(t("{n} decisioni di prova giuste in piu'", n=UNLOCK_PERSON["decisioni"] - sp["decisioni"]))
        people.append({"radice": rid, "nome": n["nome"], "gruppo": n["gruppo"], "passaggi": len(mine), "giorni": days,
                       "decisioni": sp["decisioni"], "errori": sp["errori"], "pronta": not need, "manca": need})
    people.sort(key=lambda p: (not p["pronta"], -p["passaggi"]))
    glob_ok = any(same["errori"] <= k and same["decise"] >= n for k, n in UNLOCK_GLOBAL)
    open_ok = same["aperto"] >= OPEN_MIN and same["aperto_errori"] == 0
    ready = [p for p in people if p["pronta"]] if glob_ok and open_ok else []
    lines = []
    pct = lambda x: f"{x * 100:.0f}%" if x is not None else "-"  # noqa: E731
    if live["assegnate"]:
        lines.append(t("Persone: negli ultimi {giorni} giorni il sistema ne ha assegnate da solo {assegnate} (stesso giorno); ne hai tolte o spostate {corrette}.",
                       giorni=live["giorni"], assegnate=live["assegnate"],
                       corrette=live["corrette"]))
    else:
        lines.append(t("Persone: negli ultimi {giorni} giorni il sistema non ne ha assegnate da solo.", giorni=live["giorni"]))
    nv = ver["giuste"] + ver["sbagliate"]
    if nv or ver["da_verificare"]:
        ok_, ko, todo, lim = ver["giuste"], ver["sbagliate"], ver["da_verificare"], pct(ver["limite"])
        if nv and todo:
            line = t("Assegnazioni automatiche verificate da te: {nv}, {giuste} giuste e {sbagliate} sbagliate (errore al massimo {pct}); {n} ancora da verificare nelle pagine Persone e Veicoli (filtro «Da verificare»).",
                     nv=nv, giuste=ok_, sbagliate=ko, pct=lim, n=todo)
        elif nv:
            line = t("Assegnazioni automatiche verificate da te: {nv}, {giuste} giuste e {sbagliate} sbagliate (errore al massimo {pct}).",
                     nv=nv, giuste=ok_, sbagliate=ko, pct=lim)
        else:
            line = t("Assegnazioni automatiche verificate da te: {nv}, {giuste} giuste e {sbagliate} sbagliate; {n} ancora da verificare nelle pagine Persone e Veicoli (filtro «Da verificare»).",
                     nv=nv, giuste=ok_, sbagliate=ko, n=todo)
        lines.append(line)
    if same["decise"]:
        lines.append(t("Fra giorni diversi (solo prova, niente assegnato), stessa telecamera: {decise} decisioni confrontabili con le tue, {errori} sbagliate (errore al massimo {pct}).",
                       decise=same["decise"], errori=same["errori"], pct=pct(same["limite"])))
    else:
        lines.append(t("Fra giorni diversi (solo prova, niente assegnato), stessa telecamera: {decise} decisioni confrontabili con le tue, {errori} sbagliate.",
                       decise=same["decise"], errori=same["errori"]))
    if same["aperto"]:
        lines.append(t("Persone non in galleria: {aperto} valutate, a {errori} avrebbe dato un nome sbagliato.",
                       aperto=same["aperto"], errori=same["aperto_errori"]))
    if ready:
        lines.append(t("Pronte per proporti l'automatica fra giorni: {nomi}.", nomi=", ".join(p["nome"] for p in ready)))
    else:
        miss = []
        need_g = min(n for k, n in UNLOCK_GLOBAL if k == 0)
        if not glob_ok:
            miss.append(t("almeno {n} decisioni di prova senza errori (ora {decise}, {errori} errori)",
                          n=need_g, decise=same["decise"], errori=same["errori"]))
        if not open_ok:
            miss.append(t("almeno {n} persone non in galleria senza nomi sbagliati (ora {aperto})",
                          n=OPEN_MIN, aperto=same["aperto"]))
        lines.append(t("Automatica fra giorni: non ancora proponibile. Servono {cosa}.",
                       cosa="; ".join(miss or [t("persone pronte")])))
    return {"righe": lines, "dal_vivo": live, "ombra": shadow, "persone": people, "verifiche": ver,
            "criteri": {"persona": UNLOCK_PERSON, "globale": [list(x) for x in UNLOCK_GLOBAL], "aperto": OPEN_MIN,
                        "margine": SHADOW_MARGIN, "versione": SHADOW_VERSION},
            "telecamere_attuali": sorted(x for x in cams_now if x)}


if __name__ == "__main__":
    import os
    cfg = json.loads(percorsi.config().read_text())
    print(json.dumps(report(cfg), ensure_ascii=False, indent=1, default=str))
