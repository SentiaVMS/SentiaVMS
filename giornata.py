"""Resoconto di una giornata (26/11, richiesta dell'autore: la schermata «Analisi giornaliera» deve dare contezza ed evidenza).

Calcolato AL MOMENTO dall'archivio degli elementi, dal registro degli eventi e dalla copertura dell'indagine (non una
fotografia del mattino). Giornata = dall'alba all'alba (sessione.dawn, posizione di casa da presenza.home). Ogni voce
porta la sua prova: rilevazione con foto, riquadro, filmato e istante. Legge soltanto (tranne --scostamento e --rifai;
scrive solo i numeri delle identita' senza nome mai mostrate, elementi.ensure_numbers).

  giornata.py --giornata [AAAA-MM-GG]        resoconto (JSON); senza giornata l'ultima conclusa (ieri)
  giornata.py --scostamento ID normale|attenzione   risposta a un comportamento diverso dal solito
  giornata.py --rifai [AAAA-MM-GG]           rifa' l'analisi giornaliera (profili, aggregazioni) e il resoconto
"""
import datetime as dt
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))
from lingua import t  # noqa: E402

LONG_STAY_S = 60                              # sosta lunga di una persona non di casa
RETURN_GAP_MIN = 10                           # due passaggi della stessa figura a piu' di 10 minuti
SHORT_STOP_MIN = 20                           # veicolo non noto che arriva e riparte entro 20 minuti
STOP_IOU = 0.4                                # stesso posto di sosta (regola dei basisti in veicoli.py)
MIN_DAYS, MIN_PASSAGES = 3, 8                 # abitudini: servono almeno 3 giorni e 8 passaggi
CMP_MIN_DAYS, CMP_MIN_QUOTA = 3, 0.5          # confronto: giorni prima con le telecamere accese almeno meta' giornata
PEOPLE_MAX = 60                               # persone non di casa mostrate (il totale a parte)


def _ts(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s[:19])
    except ValueError:
        return None


def period(cfg: dict, day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    import sessione
    a = sessione.dawn(cfg, day)
    b = sessione.dawn(cfg, day + dt.timedelta(days=1))
    return a.replace(tzinfo=None), b.replace(tzinfo=None)


def current_day(cfg: dict) -> dt.date:
    import sessione
    return sessione.giornata_of(cfg, dt.datetime.now())


def _night_window(cfg: dict) -> list[str]:
    """Notte fonda delle impostazioni dell'indagine come [«HH:MM», «HH:MM»], per il testo del resoconto. Stessa lettura
    di indagine.notte_fonda (usata per i segnali): i primi due orari validi, altrimenti 00:30-05:30 (decisione 18), cosi'
    un valore sbagliato non blocca il resoconto."""
    import indagine as I
    return [f"{m // 60:02d}:{m % 60:02d}" for m in I.notte_fonda_minutes(cfg)]


def _rows(c, a: dt.datetime, b: dt.datetime) -> list:
    days = {a.date().isoformat(), b.date().isoformat()}
    out = []
    for r in c.execute(f"SELECT * FROM rilevazioni WHERE substr(inizio,1,10) IN ({','.join('?' * len(days))})", list(days)):
        tm = _ts(r["inizio"])
        if tm and a <= tm < b:
            out.append(r)
    return out


def _who(E, c, r) -> dict:
    root = E.node(c, E.root_of(c, r["id"]))
    n = E.node(c, r["id"])
    return {"radice": root["id"], "gruppo": root["gruppo"], "specie": root["specie"] if root["gruppo"] else n["specie"],
            "nome": E.display_name(root) if E.is_identity(root) and root["gruppo"] else None}


def _group_label(g: str | None) -> str:
    """Gruppo al singolare, da mostrare (nella lingua del programma)."""
    return {"familiari": t("Familiare"), "vicini": t("Vicino"), "sconosciuti": t("Sconosciuto"),
            "animali": t("Animale"), "oggetti": t("Oggetto"), "disturbi": t("Disturbo")}.get(g or "", t("Da classificare"))


def _item(E, c, r, who: dict, extra: dict | None = None) -> dict:
    v = E._det_view(c, r)
    d = json.loads(r["dati"] or "{}")
    t0, t1 = _ts(r["inizio"]), _ts(r["fine"])
    label = who["nome"] or _group_label(who["gruppo"])
    # figura separata da un evento con piu' persone: la foto e' dell'evento, il riquadro e' al secondo t dello spezzone
    sep = v["figura_separata"] if "figura_separata" in v else bool(
        r["fonte"] == "sorveglianza" and (r["chiave"] or "").count(":") == 2 and d.get("t") is not None
        and not d.get("riquadro_foto"))
    return {"id": r["id"], "camera": r["camera"], "inizio": r["inizio"], "durata_s": round((t1 - t0).total_seconds())
            if t0 and t1 else None, "foto": v["foto"], "riquadro": v["riquadro"], "video": v["video"], "secondo": v["secondo"],
            "numero": v.get("numero"), "figura_separata": sep,
            "chi": label, "gruppo": who["gruppo"], "radice": who["radice"], "buio": bool(r["buio"]),
            # per i collegamenti dell'app: «Apri in Eventi» (nome dell'evento) e la pagina giusta (persone / veicoli)
            "evento": r["evento"], "specie": who.get("specie") or v.get("specie"), **(extra or {})}


def _event_roots(E, c, ev: str, cache: dict) -> set | None:
    """Radici delle righe che contano di un evento della sorveglianza (evento intero o le sue figure separate), cercate
    in tutto l'archivio (anche a cavallo dell'alba); None se l'evento non e' piu' nell'archivio."""
    if ev not in cache:
        rows = c.execute("SELECT id, dati FROM rilevazioni WHERE evento=? AND fonte='sorveglianza' "
                         "AND substr(chiave,1,6)='esito:'", (ev,)).fetchall()
        cache[ev] = {E.root_of(c, x["id"]) for x in rows if not json.loads(x["dati"] or "{}").get("sostituita_da")} \
            if rows else None
    return cache[ev]


def _duplicate(E, c, r, d: dict, radice: str, gruppo: str | None, cache: dict) -> bool:
    """Presenza dell'indagine da non contare: DOPPIONE di un evento della sorveglianza ancora nell'archivio (coincide con
    la sua persona confermata, stesso punto negli stessi istanti: dati.doppione_di o il motivo dell'accertamento di
    indagine_accerta); si conta l'evento, la cui classificazione vale per entrambe. Solo la prova spaziale: l'aggancio per
    tempo (presenze dell'evento, collegata_a_evento) prende anche oggetti della scena. Classificata dall'utente conta la
    sua classificazione, salvo quando una riga dell'evento e' gia' nella stessa identita' (la stessa persona due volte).
    Evento tolto dall'archivio: la presenza resta (non si perde)."""
    if r["fonte"] != "indagine":
        return False
    import indagine_accerta as A
    why = str((d.get("accertamento") or {}).get("motivo") or "")
    ev = d.get("doppione_di") or (why[len(A.COINCIDE):] if why.startswith(A.COINCIDE) else None)
    if not ev:
        return False
    roots = _event_roots(E, c, ev, cache)
    return roots is not None and (not gruppo or radice in roots)


def _categorize(E, c, rows) -> list[tuple]:
    """(riga, chi, categoria) per le rilevazioni da contare: persone, veicoli, animali, dubbie; niente eventi sostituiti
    dalle figure, oggetti della scena, doppioni, non persone gia' accertate. «Dubbia» solo se e' in «Da classificare»."""
    out = []
    dups: dict = {}
    for r in rows:
        d = json.loads(r["dati"] or "{}")
        if d.get("sostituita_da") or r["fonte"] == "scena":
            continue
        who = _who(E, c, r)
        if _duplicate(E, c, r, d, who["radice"], who["gruppo"], dups):
            continue                      # doppione: conta l'evento
        sp = who["specie"]
        if who["gruppo"] in ("oggetti", "disturbi") or sp == "oggetto":
            continue
        if r["fonte"] == "indagine":
            acc = (d.get("accertamento") or {}).get("stato")
            if acc != "persona" and who["gruppo"] not in ("familiari", "vicini", "sconosciuti", "animali"):
                # non persona accertata (prove tolte) o fuori da «Da classificare»: non si conta
                if acc != "non_persona" and r["da_classificare"]:
                    out.append((r, who, "dubbia"))
                continue
        # evento della sorveglianza non classificato e NON confermato come persona: forse non e' una persona
        if r["fonte"] == "sorveglianza" and not who["gruppo"] and sp == "persona" and d.get("verdetto") != "PERSONA" \
                and r["chiave"].count(":") == 1:
            if r["da_classificare"]:
                out.append((r, who, "dubbia"))
            continue
        cat = "veicolo" if sp == "veicolo" else ("animale" if sp == "animale" or who["gruppo"] == "animali" else "persona")
        out.append((r, who, cat))
    return out


def _known_person(who) -> bool:
    return who["gruppo"] in ("familiari", "vicini")


def _coverage_rows(cfg: dict, a: dt.datetime, b: dt.datetime) -> list[dict]:
    """Righe «copertura» e «buco» del registro dell'indagine, solo dei mesi fra a e b (il registro cresce ogni giorno)."""
    import indagine as I
    months, m = [], dt.date(a.year, a.month, 1)
    while m <= b.date():
        months.append(f"{m:%Y-%m}")
        m = (m + dt.timedelta(days=32)).replace(day=1)
    return I.read_rows(cfg, tipi=("copertura", "buco"), months=months)


def coverage(cfg: dict, a: dt.datetime, b: dt.datetime, rows: list[dict] | None = None) -> list[dict]:
    """Per telecamera: minuti in cui il sistema ha davvero guardato (righe «copertura» dell'indagine, un quarto d'ora per
    riga) e interruzioni (righe «buco»). `rows`: righe gia' lette (_coverage_rows) per piu' giornate."""
    if rows is None:
        rows = _coverage_rows(cfg, a, b)
    secs, quarters, gaps = Counter(), defaultdict(set), defaultdict(list)
    cams = set()
    for r in rows:
        if r.get("tipo") == "copertura":
            cams.add(r.get("camera"))
            q = _ts(r.get("quarto"))
            if q and a <= q < b:
                secs[r["camera"]] += float(r.get("secondi_analizzati") or 0)
                quarters[r["camera"]].add(r["quarto"])
        elif r.get("tipo") == "buco":
            tm = _ts(r.get("ora"))
            if tm and a <= tm < b:
                g = {"ora": r.get("ora")[:16], "motivo": r.get("motivo")}
                if not gaps[r.get("camera")] or gaps[r.get("camera")][-1] != g:      # la stessa interruzione una volta
                    gaps[r.get("camera")].append(g)
    end = min(b, dt.datetime.now())
    total = max(0.0, (end - a).total_seconds())
    out = []
    for cam in sorted(c for c in cams if c):
        out.append({"camera": cam, "minuti_visti": round(secs[cam] / 60), "minuti_totali": round(total / 60),
                    "quota": round(min(1.0, secs[cam] / total), 3) if total else 0.0,
                    "quarti": sorted(q[11:16] for q in quarters[cam]), "interruzioni": gaps[cam][:20]})
    return out


def counts(cfg: dict, day: dt.date, upto_s: float | None = None) -> dict:
    """Conteggi della giornata; con `upto_s` solo le prime ore (stessa fascia di una giornata in corso).
    persone_non_di_casa = sconosciuti + persone_da_classificare (queste ultime potrebbero essere di casa)."""
    import elementi as E
    c = E.connect(cfg)
    a, b = period(cfg, day)
    if upto_s is not None:
        b = min(b, a + dt.timedelta(seconds=upto_s))
    n = Counter()
    for r, who, cat in _categorize(E, c, _rows(c, a, b)):
        if cat == "persona":
            n["persone"] += 1
            n["persone_non_di_casa"] += not _known_person(who)
            n["sconosciuti"] += who["gruppo"] == "sconosciuti"
            n["persone_da_classificare"] += not who["gruppo"]
        elif cat == "veicolo":
            n["veicoli"] += 1
        elif cat == "animale":
            n["animali"] += 1
    return {k: n[k] for k in ("persone", "persone_non_di_casa", "sconosciuti", "persone_da_classificare", "veicoli",
                              "animali")}


def _marks(c, nid: str, key: str) -> set:
    a = c.execute("SELECT valore FROM attributi WHERE id=? AND chiave=?", (nid, key)).fetchone()
    return set(json.loads(a[0])) if a else set()


def _normal_marks(E, c, rid: str) -> set:
    return _marks(c, rid, "scostamenti_normali")


def _habits(cfg: dict, E, c, rid: str, before: str, dawns: dict, dups: dict | None = None) -> dict:
    """Abitudini dell'identita' dai soli passaggi PRIMA della giornata giudicata: la giornata stessa e quelle dopo non
    contano (un comportamento nuovo ripetuto nella giornata non si nasconde da solo). Giorni = giornate dall'alba.
    Una presenza dell'indagine doppione di un evento della stessa identita' non conta come passaggio in piu'."""
    hours, cams, days = Counter(), Counter(), set()
    n = dark = 0
    dups = {} if dups is None else dups
    for x in E.leaves(c, rid):
        r = c.execute("SELECT fonte, inizio, camera, buio, dati FROM rilevazioni WHERE id=?", (x,)).fetchone()
        tm = _ts(r["inizio"]) if r else None
        if tm is None or r["inizio"][:19] >= before:
            continue
        d = json.loads(r["dati"] or "{}")
        # rid ha un gruppo (deviations): si salta solo il doppione di un evento che e' gia' in questa identita'
        if d.get("sostituita_da") or _duplicate(E, c, r, d, rid, "classificata", dups):
            continue
        if tm.date() not in dawns:
            dawns[tm.date()] = period(cfg, tm.date())[0]
        n += 1
        hours[tm.hour] += 1
        days.add(tm.date() if tm >= dawns[tm.date()] else tm.date() - dt.timedelta(days=1))
        cams[r["camera"]] += 1
        dark += bool(r["buio"])
    return {"passaggi": n, "giorni": len(days), "ore": hours, "telecamere": cams, "col_buio": dark}


def deviations(cfg: dict, E, c, items: list[tuple], a: dt.datetime) -> list[dict]:
    """Comportamenti diversi dal solito, con il termine di confronto e quanto il sistema ne e' sicuro. Le abitudini si
    calcolano sui passaggi PRIMA della giornata (giornata e giorni dopo esclusi); servono almeno MIN_DAYS giorni e
    MIN_PASSAGES passaggi."""
    before = a.isoformat(timespec="seconds")
    profs, out, dawns, dups = {}, [], {}, {}
    for r, who, cat in items:
        if cat not in ("persona", "veicolo", "animale") or not who["gruppo"] or who["gruppo"] in ("oggetti", "disturbi"):
            continue
        rid = who["radice"]
        if rid not in profs:
            profs[rid] = _habits(cfg, E, c, rid, before, dawns, dups)
        p = profs[rid]
        tot = p["passaggi"]
        if p["giorni"] < MIN_DAYS or tot < MIN_PASSAGES:
            continue
        marks = _normal_marks(E, c, rid)
        tm = _ts(r["inizio"])
        h = tm.hour
        hours = p["ore"]
        usual = sorted(k for k, v in hours.items() if v / tot >= 0.1)
        top = sorted(hours.items(), key=lambda kv: -kv[1])[:3]
        motives = []
        if hours.get(h, 0) == 0 and usual and f"ora:{h}" not in marks:
            motives.append({"chiave": f"ora:{h}", "testo": t("ora insolita ({h}:00)", h=h),
                            "di_solito": t("di solito alle {ore}", ore=", ".join(t("{k}:00 ({v} volte)", k=k, v=v)
                                                                                 for k, v in top if v))})
        cams = p["telecamere"]
        if cams.get(r["camera"], 0) == 0 and f"telecamera:{r['camera']}" not in marks:
            motives.append({"chiave": f"telecamera:{r['camera']}", "testo": t("mai vista prima su {camera}", camera=r["camera"]),
                            "di_solito": t("di solito su {telecamere}",
                                           telecamere=", ".join(f"{k} ({v})" for k, v in cams.items() if v))})
        dark = p["col_buio"]
        if r["buio"] and dark / tot < 0.1 and "buio" not in marks:
            motives.append({"chiave": "buio", "testo": t("col buio"),
                            "di_solito": t("di solito di giorno ({dark} su {tot} col buio)", dark=dark, tot=tot)})
        if motives:
            # risposta «da tenere d'occhio» gia' data per questo passaggio: resta segnalato, con la risposta
            att = _marks(c, r["id"], "scostamenti_attenzione")
            for m in motives:
                if m["chiave"] in att:
                    m["risposta"] = "attenzione"
            sure = "bassa" if p["giorni"] < 5 or tot < 15 else ("media" if p["giorni"] < 10 else "alta")
            extra = {"motivi": motives, "affidabilita": sure,
                     "base": t("{tot} passaggi in {giorni} giorni prima di questa giornata", tot=tot, giorni=p["giorni"])}
            if any(m.get("risposta") for m in motives):
                extra["risposta"] = "attenzione"
            out.append(_item(E, c, r, who, extra))
    return out


def _box(r) -> list[float] | None:
    try:
        b = json.loads(r["riquadro"] or "null")
        return [float(v) for v in b] if b and len(b) == 4 else None
    except Exception:
        return None


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def _entries(E, c, cfg: dict, rows) -> list[dict]:
    """Ingressi nella proprieta' della giornata (dall'alba all'alba) di sconosciuti o figure non classificate, con le
    regole di elementi.entries_unknown. Le aree si calcolano qui in memoria quando la rilevazione non le ha ancora (le
    scrive solo l'analisi del mattino) o le ha di una versione vecchia: niente scritture nell'archivio."""
    ac = E.areas_cfg(cfg)
    if not ac:
        return []
    vers = {cam: hashlib.sha1(json.dumps(p).encode()).hexdigest()[:10] for cam, p in ac.items()}
    dups: dict = {}
    out = []
    for r in rows:
        polys = ac.get(r["camera"])
        if not polys:
            continue
        dd = json.loads(r["dati"] or "{}")
        if dd.get("sostituita_da"):
            continue
        if r["fonte"] == "indagine" and (dd.get("accertamento") or {}).get("stato") != "persona":
            continue                      # presenza dell'indagine non accertata come persona: non si usa
        root = E.node(c, E.root_of(c, r["id"]))
        if _duplicate(E, c, r, dd, root["id"], root["gruppo"], dups):
            continue                      # doppione: conta l'evento
        if not (root["specie"] in ("persona", "veicolo") and (root["gruppo"] == "sconosciuti"
                                                              or (root["gruppo"] is None and r["da_classificare"]))):
            continue
        ar = dd.get("aree") or {}
        if ar.get("versione") != vers[r["camera"]]:
            ar = E.area_track(polys, E._feet(r, dd))
        if ar.get("ingresso") or ar.get("comparsa_dentro"):
            out.append({"rilevazione": r["id"], "camera": r["camera"], "inizio": r["inizio"], "gruppo": root["gruppo"],
                        "nome": root["nome"], "come": t("da fuori a dentro") if ar.get("ingresso") else t("comparsa gia' dentro")})
    return sorted(out, key=lambda x: x["inizio"] or "")


def _alarm_text(kind: str) -> str:
    """Come e' stata accecata la telecamera (mostrato dopo «Telecamera …»)."""
    return {"abbagliamento": t("abbagliata da una luce"), "oscuramento": t("oscurata o coperta"),
            "sfocatura": t("sfocata")}.get(kind, kind or t("accecata"))


def alarms(cfg: dict, E, c, a: dt.datetime, b: dt.datetime) -> list[dict]:
    """Accecamenti ed estranei della giornata dal registro degli eventi, solo se l'evento era abilitato («attivo» nella
    riga: con l'evento spento in «Eventi e spezzoni» non entra nell'analisi)."""
    import registro_eventi as R
    rec = E.rec_root(cfg) if hasattr(E, "rec_root") else Path(cfg.get("cartella_registrazioni") or "")
    out, ends = [], {}
    rows = R.read(cfg, (a - dt.timedelta(days=1)).date(), b.date(), kinds=("accecamento", "estraneo"))
    for r in rows:
        if r.get("tipo") == "accecamento" and r.get("fase") == "fine":
            ends[r.get("id")] = r
    for r in rows:
        if not r.get("attivo"):
            continue
        if r.get("tipo") == "accecamento" and r.get("fase") == "inizio":
            tm = _ts(r.get("inizio"))
            if not tm or not (a <= tm < b):
                continue
            f = ends.get(r.get("id")) or {}
            foto = str(rec / r["foto"]) if r.get("foto") else None
            out.append({"tipo": "accecamento", "id": f"acc:{r.get('id')}", "camera": r.get("camera"),
                        "inizio": r.get("inizio"), "fine": f.get("fine"), "durata_s": f.get("durata_s"),
                        "descrizione": _alarm_text(r.get("tipo_accecamento") or ""),
                        "foto": foto, "riquadro": None, "video": None, "secondo": None, "numero": None,
                        "figura_separata": False, "chi": t("Telecamera accecata"), "gruppo": None,
                        "radice": f"acc:{r.get('camera')}", "buio": False,
                        "evento": Path(r["foto"]).stem if r.get("foto") else None,     # = nome in Eventi e registrazioni
                        "canali": [k for k, v in (r.get("canali") or {}).items() if v]})
        elif r.get("tipo") == "estraneo":
            tm = _ts(r.get("quando") or r.get("inizio"))
            if not tm or not (a <= tm < b):
                continue
            row = c.execute("SELECT * FROM rilevazioni WHERE evento=? AND fonte='sorveglianza' ORDER BY chiave LIMIT 1",
                            (r.get("evento"),)).fetchone() if r.get("evento") else None
            base = {"foto": None, "riquadro": None, "video": None, "secondo": None, "numero": None, "figura_separata": False,
                    "durata_s": None, "radice": f"est:{r.get('evento')}", "gruppo": None, "buio": False, "id": f"est:{r.get('evento')}"}
            if row is not None:
                who = {"nome": None, "gruppo": None, "radice": E.root_of(c, row["id"])}
                n = E.node(c, who["radice"])
                who.update(nome=n["nome"], gruppo=n["gruppo"])
                base = _item(E, c, row, who)
            rc = r.get("riconoscimento") or {}
            out.append({**base, "tipo": "estraneo", "evento": r.get("evento"), "camera": r.get("camera"),
                        "inizio": tm.isoformat(timespec="seconds"),
                        "chi": t("Estraneo nella proprieta'"), "descrizione": rc.get("esito") or t("non riconosciuto"),
                        "area": r.get("area"), "canali": [k for k, v in (r.get("canali") or {}).items() if v]})
    return sorted(out, key=lambda x: x["inizio"])


def report(cfg: dict, day: dt.date | None = None) -> dict:
    import elementi as E
    c = E.connect(cfg)
    E.ensure_numbers(c)          # «Vicino senza nome 3» nei nomi mostrati (display_name)
    today = current_day(cfg)
    day = day or today
    a, b = period(cfg, day)
    rows = _rows(c, a, b)
    items = _categorize(E, c, rows)
    rep: dict = {"giornata": day.isoformat(), "dal": a.isoformat(timespec="minutes"), "al": b.isoformat(timespec="minutes"),
                 "in_corso": day == today, "creato": dt.datetime.now().isoformat(timespec="seconds"),
                 "giornate": [(today - dt.timedelta(days=k)).isoformat() for k in range(14)]}
    # --- quanto il sistema ha visto (righe del registro lette una volta, anche per i 7 giorni del confronto)
    cov_rows = _coverage_rows(cfg, a - dt.timedelta(days=8), b)
    rep["copertura"] = coverage(cfg, a, b, cov_rows)
    # --- riassunto per telecamera e linea del tempo
    per = defaultdict(Counter)
    line = []
    for r, who, cat in items:
        k = cat if cat != "persona" else ("persona nota" if _known_person(who) else
                                          ("sconosciuto" if who["gruppo"] == "sconosciuti" else "persona da classificare"))
        per[r["camera"]][k] += 1
        line.append({"t": r["inizio"][11:16], "camera": r["camera"], "tipo": k, "chi": who["nome"]})
    rep["riassunto"] = [{"camera": cam, **dict(cn)} for cam, cn in sorted(per.items())]
    rep["linea"] = sorted(line, key=lambda x: x["t"])
    # --- persone non di casa: prima gli sconosciuti, poi in ordine di tempo; il totale a parte
    unk = sorted((x for x in items if x[2] == "persona" and x[1]["gruppo"] in ("sconosciuti", None)),
                 key=lambda x: (x[1]["gruppo"] != "sconosciuti", x[0]["inizio"] or ""))
    rep["sconosciuti"] = [_item(E, c, r, who) for r, who, _ in unk[:PEOPLE_MAX]]
    rep["sconosciuti_totale"] = len(unk)
    rep["dubbie"] = sum(1 for _, _, cat in items if cat == "dubbia")
    # --- indagine sugli appostamenti: segnali sulle persone non di casa (solo cio' che e' accertato o classificato);
    # notte fonda con la regola dell'indagine (impostazione, anche a cavallo della mezzanotte)
    import indagine as I
    night = _night_window(cfg)
    sig = []
    stays = {}                       # un segnale di durata per evento (le figure separate hanno la durata dell'evento)
    by_subject = defaultdict(list)
    for r, who, cat in items:
        if cat != "persona" or who["gruppo"] == "familiari":
            continue
        t0 = _ts(r["inizio"])
        it = _item(E, c, r, who)
        if I.notte_fonda(cfg, t0):
            sig.append({**it, "segnale": t("notte fonda"), "peso": 2 if who["gruppo"] == "sconosciuti" else 1})
        if who["gruppo"] != "vicini" and (it["durata_s"] or 0) >= LONG_STAY_S:
            fig = (r["chiave"] or "").count(":") > 1
            s = {**it, "segnale": t("evento di {s} s con piu' persone", s=it["durata_s"]) if fig
                 else t("si trattiene {s} s", s=it["durata_s"]),
                 "peso": 1}
            k = r["evento"] or r["id"]
            if k not in stays or (who["gruppo"] == "sconosciuti" and stays[k]["gruppo"] != "sconosciuti"):
                stays[k] = s
        if who["gruppo"] != "vicini" and who["nome"]:
            by_subject[who["radice"]].append((t0, it))
    sig += stays.values()
    for rid, xs in by_subject.items():
        xs.sort(key=lambda x: x[0])
        apart = [xs[0]] + [x for p, x in zip(xs, xs[1:]) if (x[0] - p[0]).total_seconds() >= RETURN_GAP_MIN * 60]
        if len(apart) >= 2:
            sig.append({**apart[-1][1], "segnale": t("torna {n} volte nella giornata", n=len(apart)), "peso": 2})
        cams = {x[1]["camera"] for x in xs}
        if len(cams) > 1:
            sig.append({**xs[-1][1], "segnale": t("visto su piu' telecamere (gira attorno?)"), "peso": 1})
    # veicoli non noti che arrivano e ripartono presto (lo stesso veicolo: stessa identita' o stesso posto), o di notte
    vs = sorted(((r, who) for r, who, cat in items if cat == "veicolo"), key=lambda x: x[0]["inizio"])
    for i, (r, who) in enumerate(vs):
        d = json.loads(r["dati"] or "{}")
        if who["gruppo"] in ("familiari", "vicini"):
            continue
        t0 = _ts(r["inizio"])
        it = _item(E, c, r, who, {"esito": d.get("esito"), "targa": d.get("targa")})
        if I.notte_fonda(cfg, t0):
            sig.append({**it, "segnale": t("veicolo non noto di notte"), "peso": 2 if who["gruppo"] == "sconosciuti" else 1})
        if d.get("esito") == "arrivo":
            stop = _box(r)
            nxt = next(((r2, w2) for r2, w2 in vs[i + 1:] if r2["camera"] == r["camera"]
                        and json.loads(r2["dati"] or "{}").get("esito") == "partenza"
                        and (w2["radice"] == who["radice"]
                             or (stop and _iou(stop, _box(r2) or [0, 0, 0, 0]) >= STOP_IOU))), None)
            if nxt and (_ts(nxt[0]["inizio"]) - t0).total_seconds() <= SHORT_STOP_MIN * 60:
                sig.append({**it, "segnale": t("veicolo non noto: arriva e riparte in {m} min",
                                               m=round((_ts(nxt[0]["inizio"]) - t0).total_seconds() / 60)),
                            "peso": 2 if who["gruppo"] == "sconosciuti" else 1})
    # --- eventi che notificano (26/11, l'autore): accecamenti della telecamera ed estranei nella proprieta', se ABILITATI
    rep["allarmi"] = alarms(cfg, E, c, a, b)
    for x in rep["allarmi"]:
        if x["tipo"] == "accecamento":
            sig.append({**x, "segnale": t("telecamera {descrizione} per {s} s (possibile sabotaggio)",
                                          descrizione=x["descrizione"], s=x["durata_s"] or "?"),
                        "peso": 2, "forte": True})
        else:
            sig.append({**x, "segnale": t("estraneo nella proprieta' (di notte)") if I.notte_fonda(cfg, _ts(x["inizio"]))
                        else t("estraneo nella proprieta'"),
                        "peso": 2, "forte": True})
    sig.sort(key=lambda x: x["inizio"])
    weight = Counter()
    for s in sig:
        weight[s["radice"]] += s["peso"]
    # «Attenzione» solo per sconosciuti classificati o veicoli non noti; le persone non ancora classificate (potrebbero
    # essere di casa) portano al piu' a «Da guardare»
    strong = [s for s in sig if s.get("forte") or (s["peso"] >= 2 and s["gruppo"] == "sconosciuti")]
    lvl = 0 if not sig else (2 if strong or any(v >= 3 for k, v in weight.items()
                                                    if any(s["radice"] == k and s["gruppo"] == "sconosciuti" for s in sig)) else 1)
    unc = sum(1 for s in sig if not s["gruppo"])
    seen = max((c_["quota"] for c_ in rep["copertura"]), default=0.0)
    text = [t("Niente da segnalare"), t("Da guardare"), t("Attenzione")][lvl]
    if seen < 0.05 and not sig:
        lvl, text = -1, t("Telecamere spente: niente da valutare")
    elif seen < 0.9:
        text = t("{livello} (le telecamere hanno guardato solo il {pct}%)", livello=text, pct=round(seen * 100))
    rep["indagine"] = {"livello": lvl, "testo": text, "segnali": sig,
                       "non_classificati": unc, "notte_fonda": night,
                       "nota": t("Solo presenze accertate come persona e passaggi classificati; le presenze dubbie sono in «Da classificare».")}
    # --- veicoli
    rep["veicoli"] = [_item(E, c, r, who, {"esito": json.loads(r["dati"] or "{}").get("esito"),
                                            "targa": json.loads(r["dati"] or "{}").get("targa"),
                                            "tipo": json.loads(r["dati"] or "{}").get("tipo")}) for r, who in vs]
    # --- cosa ha fatto il sistema da solo (registro della sorveglianza)
    import registro_eventi as R
    act = Counter()
    silenced, discarded = [], Counter()
    for r in R.read(cfg, a.date(), b.date(), kinds=("esito", "scartato")):
        tm = _ts(r.get("inizio"))
        if not tm or not (a <= tm < b):
            continue
        if r.get("tipo") == "scartato":
            discarded[r.get("motivo") or "?"] += 1
            continue
        u = r.get("uscite") or {}
        for k in ("foto", "alexa", "allarme", "automazioni", "luci"):
            act[k] += bool(u.get(k))
        pn = r.get("persona_nota") or {}
        if pn.get("silenziato"):
            silenced.append({"evento": r.get("evento"), "camera": r.get("camera"), "inizio": r.get("inizio"),
                             "nome": pn.get("nome"), "probabilita": pn.get("probabilita")})
        act["eventi"] += 1
        act["persona"] += r.get("verdetto") == "PERSONA"
    rep["azioni"] = {"eventi": act["eventi"], "persona": act["persona"], "foto_telegram": act["foto"], "alexa": act["alexa"],
                     "allarme": act["allarme"], "automazioni": act["automazioni"], "luci": act["luci"],
                     "persone_note_non_notificate": silenced, "scartati": dict(discarded)}
    # --- comportamenti diversi dal solito
    rep["scostamenti"] = deviations(cfg, E, c, items, a)
    # --- ingressi nella proprieta' (aree in config: elenco di inquadrature, conta quella usata dall'analisi)
    with_areas = set(E.areas_cfg(cfg))
    seen = {c["camera"] for c in rep["copertura"]}          # esterne che il sistema ha davvero guardato
    ext = [(i, cam.get("nome")) for i, cam in enumerate(cfg.get("telecamere") or [])
           if cam.get("posizione") == "esterna" and cam.get("nome") in seen]
    rep["ingressi"] = {"attivo": bool(with_areas), "senza_aree": [{"indice": i, "camera": n} for i, n in ext if n not in with_areas],
                       "voci": _entries(E, c, cfg, rows)}
    # --- riunite dal sistema (associazioni automatiche con immagini della giornata)
    ids = {r["id"] for r in rows}
    merged, done = [], set()
    for n in c.execute("SELECT * FROM nodi WHERE tipo='associazione' AND (origine='automatico' OR automatico=1)").fetchall():
        root = E.node(c, E.root_of(c, n["id"]))
        if root["id"] in done:
            continue                    # un'identita' una volta sola (anche con piu' raggruppamenti automatici dentro)
        lv = E.leaves(c, root["id"])
        today_lv = [x for x in lv if x in ids]
        if not today_lv:
            continue
        done.add(root["id"])
        imgs = []
        for x in (today_lv + [x for x in lv if x not in ids])[:6]:     # prima le immagini della giornata
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (x,)).fetchone()
            if r:
                imgs.append(_item(E, c, r, _who(E, c, r)))
        merged.append({"id": root["id"], "chi": E.display_name(root) if E.is_identity(root) and root["gruppo"] else t("Da classificare"),
                       "gruppo": root["gruppo"], "immagini": imgs, "totale": len(lv), "della_giornata": len(today_lv)})
    rep["riunite"] = merged
    # --- confronto con i 7 giorni prima: solo quelli con le telecamere accese almeno meta' giornata (stessa fascia se
    # la giornata e' in corso); con meno di CMP_MIN_DAYS giorni validi niente «di solito»
    upto = (dt.datetime.now() - a).total_seconds() if day == today else None   # giornata in corso: stessa fascia
    prev = []
    for k in range(1, 8):
        dk = day - dt.timedelta(days=k)
        ak, bk = period(cfg, dk)
        if upto is not None:
            bk = min(bk, ak + dt.timedelta(seconds=upto))
        cv = coverage(cfg, ak, bk, cov_rows)
        if cv and sum(x["quota"] for x in cv) / len(cv) >= CMP_MIN_QUOTA:
            prev.append(counts(cfg, dk, upto))
    me = counts(cfg, day)
    avg = {k: round(sum(p[k] for p in prev) / len(prev), 1) for k in me} if len(prev) >= CMP_MIN_DAYS else {}
    rep["confronto"] = {"oggi": me, "media_7_giorni": avg, "giorni": len(prev), "giorni_confronto": len(prev),
                        "stessa_fascia": upto is not None}
    # --- dettagli tecnici
    f = E.db_path(cfg).parent / "rapporti" / f"{day.isoformat()}.json"
    nightly = json.loads(f.read_text()) if f.exists() else {}
    rep["tecnico"] = {"analisi_notturna": nightly.get("ora"), "profili": nightly.get("profili"),
                      "da_classificare": E.todo_count(cfg)}
    # --- assegnazione automatica: quanto e' affidabile e cosa manca per estenderla (autonomia.py, 30/11)
    try:
        import autonomia
        rep["automatica"] = autonomia.report(cfg)
    except Exception as e:
        rep["automatica"] = {"errore": str(e)}
    return rep


def answer(cfg: dict, rid: str, value: str, key: str | None = None) -> dict:
    """Risposta a un comportamento diverso dal solito: «normale» = per quell'identita' quel motivo non si segnala piu';
    «attenzione» = resta segnalato, con la risposta (attributo del passaggio, il resoconto non la richiede piu')."""
    import elementi as E
    c = E.connect(cfg)
    root = E.root_of(c, rid)
    c.execute("BEGIN IMMEDIATE")
    try:
        if value == "normale" and key:
            marks = _normal_marks(E, c, root) | {key}
            c.execute("INSERT OR REPLACE INTO attributi VALUES (?,?,?)", (root, "scostamenti_normali", json.dumps(sorted(marks))))
        elif value == "attenzione" and key:
            marks = _marks(c, rid, "scostamenti_attenzione") | {key}
            c.execute("INSERT OR REPLACE INTO attributi VALUES (?,?,?)", (rid, "scostamenti_attenzione", json.dumps(sorted(marks))))
        E.audit(c, "utente", "detto", "scostamento", rid, None, {"risposta": value, "motivo": key})
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    return {"ok": True}


def main(argv: list[str]) -> int:
    cfg = json.loads(percorsi.config().read_text())
    cmd = argv[0] if argv else "--giornata"
    day_arg = argv[1] if len(argv) > 1 and argv[1] else None          # l'app passa "" per la giornata predefinita
    if cmd == "--giornata":
        # senza giornata: l'ultima CONCLUSA (ieri, dall'alba all'alba; 26/11, l'autore). «Oggi (in corso)» resta nell'elenco
        out = report(cfg, dt.date.fromisoformat(day_arg) if day_arg else current_day(cfg) - dt.timedelta(days=1))
    elif cmd == "--scostamento":
        out = answer(cfg, argv[1], argv[2], argv[3] if len(argv) > 3 else None)
    elif cmd == "--rifai":
        import inspect
        import elementi as E
        day = dt.date.fromisoformat(day_arg) if day_arg else current_day(cfg) - dt.timedelta(days=1)
        # senza la sincronizzazione completa (la fa gia' il servizio ogni 2 minuti), se elementi lo permette
        kw = {"sync_first": False} if "sync_first" in inspect.signature(E.daily).parameters else {}
        E.daily(cfg, day, **kw)
        out = report(cfg, day)
    else:
        print(__doc__)
        return 1
    print(json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
