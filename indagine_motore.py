"""Indagine — motore (docs/INDAGINE.md §6-§9; tappa C di docs/INDAGINE_SVILUPPO.md).

Tutto si ricalcola dai dati registrati (presenze, viste, copertura, buchi, veicoli, sorveglianza, dichiarazioni dell'autore):
  - EPISODI: presenze della stessa telecamera con pause <= 120 s; di altre telecamere se si sovrappongono o distano
    <= 60 s («unite per vicinanza di tempo»). Ogni presenza e' una FIGURA (Fase 1);
  - SEGNALI di figura SO (sosta), IN (ingresso con origine), GI (giro in una presenza); di finestra PR (passaggi
    ripetuti, sempre «da confermare»), GT (giro fra telecamere, proposto); di contesto BU, AT, AD, AC; AL; sosta di un
    veicolo; tracce ferme senza segnali principali finche' il modello di visione non dice «persona»;
  - CLASSIFICAZIONI (dette dall'autore, solo aggiunte): chi e' 1/2/3/4/5/0/P, cosa fa N/T/S; stati degli episodi;
  - SCHEMI R1-R8 con la sensibilita', giornate diverse (8 h), stesso orario (± 90 min sul giro dell'orologio), livelli
    con le aggravanti, M (giornate coperte), stati con la storia (Primi segni, Attivo, Non piu' soddisfatto, Risolto,
    Chiuso per inattivita', Decaduto; un Attivo non regredisce con lo scorrere della finestra);
  - CODA «Oggi» con la tabella di §9.2; AVVISI (barra dei menu e Telegram di sola notifica, decisione 3).
Uscite in FORENSE/indagine/stato/: episodi.json, schemi.json, coda.json, avvisi.json; lo stato degli schemi e i loro
passaggi anche nel registro dell'indagine. Un solo ricalcolo alla volta (lucchetto di file: servizio e finestra).

Riga di comando (finestra «Analisi forense»):
  indagine_motore.py --ricalcola                  ricalcolo completo (JSON riassuntivo)
  indagine_motore.py --oggi                       coda di «Oggi» (JSON)
  indagine_motore.py --episodi [GIORNI]           episodi con segnali e stato (JSON)
  indagine_motore.py --schemi                     schemi (JSON)
  indagine_motore.py --dichiara                   una dichiarazione dell'autore da stdin (JSON {tipo, ...}) e ricalcolo
  indagine_motore.py --copertura [GIORNI]         copertura per telecamera e giornata (JSON)
"""
import datetime as dt
import fcntl
import json
import logging
import os
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import indagine as I  # noqa: E402

log = logging.getLogger("sentiavms")

# --------------------------------------------------------------------------- soglie (§8.4) e finestre (§8.3)
SENS = {
    "meno": {"SO": 90, "PR": 4, "R126": (3, 4), "R345": (2, 3), "R78": 2},
    "consigliata": {"SO": 60, "PR": 3, "R126": (2, 3), "R345": (None, 2), "R78": 2},
    "piu": {"SO": 40, "PR": 3, "R126": (None, 2), "R345": (None, 2), "R78": 2},
}
WINDOW = {"R1": 30, "R2": 14, "R3": 60, "R4": 30, "R5": 30, "R6": 14, "R7": 30, "R8": 14}
NAMES = {"R1": "Qualcuno si ferma nello stesso punto", "R2": "Qualcuno ripassa più volte",
         "R3": "La stessa persona ritorna", "R4": "Presenze con l'allarme inserito o in tua assenza",
         "R5": "Giri intorno alla casa", "R6": "La casa riceve attenzione da più punti",
         "R7": "Episodi che hai giudicato sospetti", "R8": "Le telecamere vengono accecate"}
LEVELS = ["basso", "medio", "alto"]
PR_WINDOW_S, PR_PAUSE_S = 1800, 60
GI_WINDOW_S = 900
SAME_CLOCK_MIN = 90
NEW_DAY_H = 8
QUEUE_DAYS = 14
INACTIVE_DAYS = 60
CAR_LEN_FRAC = 0.12          # «circa una lunghezza d'auto» in frazioni della vista (da tarare)
CHI = {"1": "Di casa", "2": "Conosciuto o ruolo", "3": "Sconosciuto", "4": "Non si riconosce",
       "5": "Non si capisce se è una persona", "0": "Non è una persona", "P": "Passante"}
COSA = {"N": "Normale", "T": "Da tenere d'occhio", "S": "Sospetto"}
STRONG_CO = {"climbing_fence_or_wall", "trying_door_or_window", "hiding_behind_object", "face_covered",
             "looking_into_window", "crawling"}


def sens(cfg: dict) -> dict:
    return SENS.get(I.settings(cfg).get("sensibilita"), SENS["consigliata"])


def _t(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s).replace(tzinfo=None)


# --------------------------------------------------------------------------- dati
class Data:
    """Tutto cio' che serve al ricalcolo, letto una volta."""

    def __init__(self, cfg: dict, days: int = 75):
        self.cfg = cfg
        self.now = dt.datetime.now()
        since = (self.now - dt.timedelta(days=days)).astimezone()
        rows = I.read_rows(cfg, since=since)
        self.places = I.load_places(cfg)
        self.views = {v.get("id"): v for v in self.places.get("inquadrature", [])}
        self.presences = [r for r in rows if r["tipo"] == "presenza"]
        self.view_rows = [r for r in rows if r["tipo"] == "vista"]
        self.coverage = [r for r in rows if r["tipo"] == "copertura"]
        self.gaps = [r for r in rows if r["tipo"] in ("buco", "ripresa", "riavvio")]
        self.decl = [r for r in rows if r["natura"] == "detto"]
        self.vlm = {r["presenza"]: r for r in rows if r["tipo"] == "responso"}
        self.centrale = sorted([r for r in rows if r["tipo"] == "centrale"], key=lambda r: r["ora"])
        self.prove_eliminate = {r.get("prova") for r in rows if r["tipo"] == "eliminazione"}
        root = I.root(cfg)
        self.proofs = defaultdict(list)          # presenza -> [(genere, percorso assoluto)]
        self.clips = {}                          # spezzone -> percorso assoluto
        for r in rows:
            if r["tipo"] != "prova" or not r.get("file"):
                continue
            f = root / r["file"]
            if r.get("genere") == "spezzone":
                self.clips[r["prova"]] = str(f) if f.exists() else None
            elif r.get("presenza"):
                self.proofs[r["presenza"]].append((r.get("genere"), str(f) if f.exists() else None))
        try:
            import registro_eventi as R
            start = (self.now - dt.timedelta(days=days)).date()
            ev = R.read(cfg, start, None, kinds=("esito", "allarme_risposta", "veicolo"))
        except Exception:
            ev = []
        self.surv = {r["evento"]: r for r in ev if r.get("tipo") == "esito"}
        self.alarm_live = [r for r in ev if r.get("tipo") == "allarme_risposta"]
        self.vehicles = [r for r in ev if r.get("tipo") == "veicolo"]


# --------------------------------------------------------------------------- luoghi di una presenza
def _view_at(data: Data, camera: str, when: dt.datetime):
    """Vista riconosciuta su quella telecamera a quell'ora (dalle righe «vista»), per mappare i riquadri dei veicoli."""
    best = None
    for r in data.view_rows:
        if r.get("camera") == camera and _t(r["ora"]) <= when:
            best = r
    if best and best.get("stato") in ("riconosciuta",) and best.get("trasformazione"):
        return data.views.get(best.get("inquadratura")), best["trasformazione"]
    return None, None


def presence_places(data: Data, p: dict) -> list[tuple]:
    """[(secondo relativo, lato, luogo, nome, attributi)] dai punti del percorso con la vista riconosciuta."""
    out = []
    for pt in p.get("percorso") or []:
        # percorso nuovo (6 campi): [1] nell'immagine, [5] nella vista di riferimento; vecchio: [1] nella vista
        t, view_id = pt[0], pt[2]
        foot = pt[5] if len(pt) > 5 else pt[1]
        v = data.views.get(view_id) if view_id else None
        if v is None or foot is None or not I.view_ready(v):
            continue
        loc = I.locate(v, foot[0], foot[1])
        out.append((t, loc["lato"], loc["luogo"] or f"{view_id}:{loc['nome']}", loc["nome"], tuple(loc["attributi"])))
    return out


def _secs_by_place(pl) -> dict:
    d = defaultdict(set)
    for t, lato, luogo, nome, attr in pl:
        d[luogo].add(int(t))
    return d


# --------------------------------------------------------------------------- contesto
def armed_total(data: Data, when: dt.datetime) -> bool:
    st = None
    for r in data.centrale:
        if _t(r["ora"]) <= when:
            st = r.get("stato")
    return st == "1"


def absences(data: Data) -> list[tuple]:
    out = []
    for r in data.decl:
        if r["tipo"] == "assenza" and not r.get("annullata"):
            out.append((_t(r["dal"]), _t(r["al"]), bool(r.get("messa_in_scena"))))
    return out


def in_absence(data: Data, when: dt.datetime, staged: bool) -> bool:
    return any(a <= when <= b and (s == staged or not s) for a, b, s in absences(data))


# --------------------------------------------------------------------------- dichiarazioni dell'autore
def classifications(data: Data) -> dict:
    """figura -> ultima classificazione valida (le conferme di gruppo annullate non contano)."""
    annulled = {r.get("conferma") for r in data.decl if r["tipo"] == "annulla_conferma"}
    out = {}
    for r in data.decl:
        if r["tipo"] != "classificazione" or (r.get("conferma") and r["conferma"] in annulled):
            continue
        out[r["figura"]] = r
    return out


def staged_set(data: Data) -> set:
    s = set()
    for r in data.decl:
        if r["tipo"] == "messa_in_scena":
            s |= set(r.get("figure") or []) | set(r.get("episodi") or [])
    return s


def same_person_links(data: Data):
    """Collegamenti «È la stessa persona di…» (e risposte alle schede dei passaggi ripetuti)."""
    yes, no = [], set()
    for r in data.decl:
        if r["tipo"] == "stessa_persona":
            a, b = r["figure"][0], r["figure"][1]
            if r.get("si"):
                yes.append((a, b))
            else:
                no.add(frozenset((a, b)))
        elif r["tipo"] == "persone_diverse":
            no.add(frozenset(r.get("figure") or []))
    return yes, no


def subjects(data: Data, cls: dict) -> dict:
    """figura -> soggetto S-n (insiemi nati dai collegamenti detti dall'autore), o persona conosciuta P-..."""
    yes, _ = same_person_links(data)
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    order = []
    for a, b in yes:
        for x in (a, b):
            if x not in parent:
                order.append(x)
        parent[find(a)] = find(b)
    roots, out = {}, {}
    for x in order:
        r = find(x)
        if r not in roots:
            roots[r] = f"S-{len(roots) + 1}"
        out[x] = roots[r]
    for f, c in cls.items():
        if c.get("persona"):
            out[f] = c["persona"]
    return out


def watch_points(data: Data) -> list[dict]:
    out = []
    for r in data.decl:
        if r["tipo"] == "classificazione" and r.get("cosa") == "T" and r.get("luogo"):
            t0 = _t(r["quando"]) if r.get("quando") else _t(r["ora"])
            until = _t(r["ora"]) + dt.timedelta(days=14)
            out.append({"luogo": r["luogo"], "orario": I.clock_minutes(t0), "fino": until, "dal": _t(r["ora"]),
                        "figura": r["figura"]})
    for r in data.decl:
        if r["tipo"] == "punto_rinnova":
            for w in out:
                if w["figura"] == r.get("figura"):
                    w["fino"] = _t(r["ora"]) + dt.timedelta(days=14)
        elif r["tipo"] == "punto_togli":
            out = [w for w in out if w["figura"] != r.get("figura")]
    return [w for w in out if w["fino"] >= data.now]


def notes(data: Data) -> list[dict]:
    return [r for r in data.decl if r["tipo"] == "annotazione"]


# --------------------------------------------------------------------------- episodi e segnali
def build(data: Data) -> dict:
    cfg = data.cfg
    s = sens(cfg)
    cls = classifications(data)
    staged = staged_set(data)
    subj = subjects(data, cls)
    places = data.places
    pres = sorted(data.presences, key=lambda p: p["inizio"])
    # --- figure
    figs = {}
    for p in pres:
        f = dict(p)
        f["id"] = p["presenza"]
        f["t0"], f["t1"] = _t(p["inizio"]), _t(p["fine"])
        f["pl"] = presence_places(data, p)
        f["has_places"] = bool(f["pl"])
        f["giornata"] = str(I.giornata(cfg, f["t0"]))
        f["buio"] = I.is_dark(cfg, f["t0"])
        f["AT"] = armed_total(data, f["t0"])
        f["staged"] = f["id"] in staged
        f["AD"] = in_absence(data, f["t0"], f["staged"])
        f["notte_fonda"] = I.notte_fonda(cfg, f["t0"])
        v = data.vlm.get(f["id"]) or {}
        f["responso"] = v.get("responso")                      # persona | non e' una persona | non si capisce
        f["co"] = v.get("comportamenti") or []
        f["co_forte"] = [c for c in f["co"] if c in STRONG_CO]
        c = cls.get(f["id"])
        f["cls"] = c
        f["soggetto"] = subj.get(f["id"])
        f["static_person"] = (not p.get("ferma")) or f["responso"] == "persona" or (c or {}).get("potrebbe_persona")
        figs[f["id"]] = f
    # --- segnali di figura
    for f in figs.values():
        f["sig"] = {}
        if not f["has_places"] or not f["static_person"]:
            continue
        pl = f["pl"]
        first = pl[0]
        starts_home = "ingresso_casa" in first[4]
        secs = _secs_by_place(pl)
        lato_of = {x[2]: x[1] for x in pl}
        attr_of = {x[2]: x[4] for x in pl}
        # SO: permanenza nello stesso luogo al Perimetro od Oltre (o in confinanti anch'essi Perimetro/Oltre)
        best_so = None
        for luogo, ss in secs.items():
            if lato_of[luogo] not in ("perimetro", "oltre"):
                continue
            cluster = {luogo} | {n for n in I.neighbours(places, luogo) if lato_of.get(n) in ("perimetro", "oltre")}
            tot = len(set().union(*(secs.get(c, set()) for c in cluster)))
            if best_so is None or tot > best_so[1]:
                best_so = (luogo, tot)
        if best_so and best_so[1] >= s["SO"]:
            day_home = starts_home and not f["buio"] and not f["AT"] and not f["AD"]
            if day_home:
                f["sosta_da_casa"] = best_so[1]
            else:
                f["sig"]["SO"] = {"luogo": best_so[0], "secondi": best_so[1], "durata": f["durata_s"]}
        # IN: un punto Dentro e percorso che non comincia all'ingresso di casa
        if any(x[1] == "dentro" for x in pl) and not starts_home:
            k = next(i for i, x in enumerate(pl) if x[1] == "dentro")
            before = pl[:k]
            via = next((x[3] for x in before if "accesso" in x[4]), None)
            if before:
                origin = "arrivo visto"
                if not via and any(x[1] == "oltre" for x in before):
                    origin = "oltre la recinzione, fuori da un accesso"
            else:
                origin = "senza arrivo visibile"
            if origin == "senza arrivo visibile" and near_vehicle(data, f):
                origin = "arrivo con un veicolo"
            f["sig"]["IN"] = {"origine": origin, "accesso": via, "luogo": pl[k][2]}
        # GI: >= 3 luoghi Perimetro/Oltre non confinanti entro 15 minuti
        po = [(x[0], x[2]) for x in pl if x[1] in ("perimetro", "oltre")]
        all_oltre = all(x[1] == "oltre" for x in pl)
        altrui = "ingresso_altrui" in pl[0][4] or "ingresso_altrui" in pl[-1][4]
        if po and not starts_home and not (all_oltre and altrui):
            seq = []
            for t, l in po:
                if not seq or seq[-1][1] != l:
                    seq.append((t, l))
            for i in range(len(seq)):
                chosen = []
                for t, l in seq[i:]:
                    if t - seq[i][0] > GI_WINDOW_S:
                        break
                    if all(l != c and l not in I.neighbours(places, c) for c in chosen):
                        chosen.append(l)
                if len(chosen) >= 3:
                    f["sig"]["GI"] = {"luoghi": chosen}
                    break
        f["starts_home"] = starts_home
        f["all_oltre"] = all_oltre
        f["altrui"] = altrui
        f["touches_perimetro"] = any(x[1] == "perimetro" for x in pl)
        f["reaches_home"] = any("ingresso_casa" in x[4] for x in pl)
        f["exits_access"] = any("accesso" in x[4] for x in pl) and pl[-1][1] == "oltre"
        f["first_access"] = next((x[2] for x in pl if "accesso" in x[4]), None)
    # --- veicoli: soste (§8.1)
    vstops = vehicle_stops(data)
    for v in vstops:
        v["cls"] = cls.get(v["id"])
    # --- episodi
    eps = []
    pause = float(I.settings(cfg)["episodio_pausa_secondi"])
    other = float(I.settings(cfg)["episodio_altre_telecamere_secondi"])
    cur = None
    for f in sorted(figs.values(), key=lambda x: x["t0"]):
        if cur is not None:
            same = any(g["camera"] == f["camera"] and (f["t0"] - g["t1"]).total_seconds() <= pause for g in cur["figs"])
            near = any(g["camera"] != f["camera"] and (f["t0"] - g["t1"]).total_seconds() <= other for g in cur["figs"])
            if same or near:
                cur["figs"].append(f)
                cur["t1"] = max(cur["t1"], f["t1"])
                continue
        cur = {"figs": [f], "t0": f["t0"], "t1": f["t1"]}
        eps.append(cur)
    for vs in vstops:      # sosta di un veicolo: nell'episodio che la tocca, o un episodio a se'
        host = next((e for e in eps if e["t0"] - dt.timedelta(seconds=pause) <= vs["t0"] <= e["t1"] + dt.timedelta(seconds=pause)), None)
        if host is None:
            host = {"figs": [], "t0": vs["t0"], "t1": vs["t1"]}
            eps.append(host)
        host.setdefault("veicoli", []).append(vs)
        host["t0"], host["t1"] = min(host["t0"], vs["t0"]), max(host["t1"], vs["t1"])
    eps.sort(key=lambda e: e["t0"])
    for e in eps:
        first = min(e["figs"], key=lambda x: x["t0"]) if e["figs"] else None
        e["id"] = "EP-" + (first["id"][5:] if first else e["veicoli"][0]["id"])
        e["giornata"] = str(I.giornata(cfg, e["t0"]))
        e["buio"] = I.is_dark(cfg, e["t0"])
        e["AT"] = any(f["AT"] for f in e["figs"]) or armed_total(data, e["t0"])
        e["staged"] = bool(e["figs"]) and all(f["staged"] for f in e["figs"]) or e["id"] in staged
        e["AD"] = in_absence(data, e["t0"], e["staged"])
        e["notte_fonda"] = I.notte_fonda(cfg, e["t0"])
        e["cameras"] = sorted({f["camera"] for f in e["figs"]} | {v["camera"] for v in e.get("veicoli", [])})
        e["AL"] = alarm_live(data, e)
        for f in e["figs"]:
            f["episodio"] = e["id"]
    # --- segnali di finestra: PR e GT
    figs_list = sorted(figs.values(), key=lambda x: x["t0"])
    explained = {fid for fid, f in figs.items() if figure_explained(f)}
    _, no_links = same_person_links(data)
    prs = repeated_passages(data, figs_list, explained, s["PR"], no_links)
    gts = camera_rounds(data, figs_list, explained)
    for pr in prs:
        for fid in pr["figure"]:
            figs[fid]["sig"].setdefault("PR", pr)
    for gt in gts:
        for fid in gt["figure"]:
            figs[fid]["sig"].setdefault("GT", gt)
    # --- accecamenti
    acs = blindings(data)
    return {"figs": figs, "eps": eps, "prs": prs, "gts": gts, "acs": acs, "vstops": vstops, "cls": cls}


def near_vehicle(data: Data, f: dict) -> bool:
    """La figura compare vicino a un veicolo arrivato nei 2 minuti precedenti (sulla stessa telecamera)."""
    for r in data.vehicles:
        if r.get("camera") != f["camera"]:
            continue
        try:
            t = _t(r["inizio"])
        except Exception:
            continue
        if 0 <= (f["t0"] - t).total_seconds() <= 120 + float(r.get("durata_s") or 0):
            if any(v.get("esito") in ("arrivo", "manovra") for v in r.get("veicoli", [])):
                return True
    return False


def vehicle_stops(data: Data) -> list[dict]:
    """Sosta di un veicolo: arrivato in movimento, fermo >= 3 min e ripartito entro 3 ore dallo stesso posto, al
    Perimetro od Oltre, fuori dai posti auto e dagli ingressi altrui (luogo dalla vista riconosciuta all'arrivo)."""
    out = []
    arrivals = []
    for r in data.vehicles:
        for v in r.get("veicoli", []):
            if v.get("esito") == "arrivo" and v.get("riquadro_sosta"):
                arrivals.append((r, v))
    for r, v in arrivals:
        t_arr = _t(r["inizio"])
        dep = None
        for r2 in data.vehicles:
            if r2.get("camera") != r.get("camera"):
                continue
            t2 = _t(r2["inizio"])
            if not (180 <= (t2 - t_arr).total_seconds() <= 3 * 3600):
                continue
            for v2 in r2.get("veicoli", []):
                if v2.get("esito") == "partenza" and v2.get("riquadro_partenza") and \
                        _iou(v["riquadro_sosta"], v2["riquadro_partenza"]) >= 0.4:
                    dep = (r2, t2)
                    break
            if dep:
                break
        if not dep:
            continue
        view, M = _view_at(data, r["camera"], t_arr)
        if view is None:
            continue
        W, H = (r.get("immagine") or [1920, 1080])[:2]
        box = v["riquadro_sosta"]
        fx, fy = _to_ref(M, (box[0] + box[2]) / 2 / W, box[3] / H)
        loc = I.locate(view, fx, fy)
        if loc["lato"] not in ("perimetro", "oltre") or {"posto_auto", "ingresso_altrui"} & set(loc["attributi"]):
            continue
        out.append({"id": f"VS-{r['evento'][-19:]}-{v['id']}", "camera": r["camera"], "t0": t_arr, "t1": dep[1],
                    "durata_s": round((dep[1] - t_arr).total_seconds()), "luogo": loc["luogo"] or loc["nome"],
                    "lato": loc["lato"], "veicolo": {k: v.get(k) for k in ("tipo", "colore", "targa")},
                    "eventi": [r["evento"], dep[0]["evento"]], "buio": I.is_dark(data.cfg, t_arr)})
    return out


def _to_ref(M, fx, fy):
    """Frazioni dell'immagine -> frazioni della vista di riferimento (inversa della trasformazione salvata)."""
    import numpy as np
    import zone
    Minv = np.linalg.inv(np.array(M, dtype=float))
    px, py = fx * zone.WORK_W, fy * zone.WORK_H
    w = Minv[2, 0] * px + Minv[2, 1] * py + Minv[2, 2]
    return ((Minv[0, 0] * px + Minv[0, 1] * py + Minv[0, 2]) / w / zone.WORK_W,
            (Minv[1, 0] * px + Minv[1, 1] * py + Minv[1, 2]) / w / zone.WORK_H)


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def alarm_live(data: Data, e: dict) -> list[dict]:
    out = []
    for r in data.alarm_live:
        try:
            t = _t(r["t"])
        except Exception:
            continue
        if r.get("camera") in e["cameras"] and e["t0"] - dt.timedelta(minutes=2) <= t <= e["t1"] + dt.timedelta(minutes=15):
            out.append(r)
    return out


def figure_explained(f: dict) -> bool:
    c = f.get("cls")
    if not c:
        return False
    if c.get("chi") == "0":
        return True
    return c.get("chi") in ("1", "2") and c.get("cosa") == "N"


def repeated_passages(data: Data, figs, explained, n_min, no_links) -> list[dict]:
    """PR: >= n presenze non spiegate (pause >= 60 s) nello stesso luogo al Perimetro od Oltre entro 30 minuti."""
    by_place = defaultdict(list)
    for f in figs:
        if f["id"] in explained or not f.get("has_places") or not f["static_person"]:
            continue
        if f.get("starts_home") or f.get("reaches_home") and f["pl"][-1][4] and "ingresso_casa" in f["pl"][-1][4]:
            continue
        if f.get("all_oltre") and f.get("altrui"):
            continue
        for luogo in {x[2] for x in f["pl"] if x[1] in ("perimetro", "oltre")}:
            by_place[luogo].append(f)
    out = []
    for luogo, lst in by_place.items():
        lst.sort(key=lambda f: f["t0"])
        i = 0
        while i < len(lst):
            group = [lst[i]]
            for f in lst[i + 1:]:
                if (f["t0"] - lst[i]["t0"]).total_seconds() > PR_WINDOW_S:
                    break
                if (f["t0"] - group[-1]["t1"]).total_seconds() >= PR_PAUSE_S:
                    group.append(f)
            ids = frozenset(g["id"] for g in group)
            if len(group) >= n_min and ids not in no_links:
                out.append({"luogo": luogo, "figure": [g["id"] for g in group], "da_confermare": True,
                            "minuti": round((group[-1]["t0"] - group[0]["t0"]).total_seconds() / 60)})
                i += len(group)
            else:
                i += 1
    return out


def camera_rounds(data: Data, figs, explained) -> list[dict]:
    """GT proposto: uscita da un luogo «collegato a» e comparsa nel luogo corrispondente entro il tempo dichiarato,
    senza altre figure nei luoghi coinvolti nell'intervallo; confermato quando l'autore dice «stessa persona»."""
    links = []
    for v in data.places.get("inquadrature", []):
        for p in v.get("luoghi", []):
            for c in p.get("collegato") or []:
                links.append((p.get("id"), c.get("luogo"), float(c.get("min_s", 0)), float(c.get("max_s", 120))))
    if not links:
        return []
    yes, no = same_person_links(data)
    yes = {frozenset(x) for x in yes}
    out = []
    for a in figs:
        if a["id"] in explained or not a.get("pl") or a.get("starts_home"):
            continue
        last = a["pl"][-1][2]
        for l1, l2, mn, mx in links:
            if last != l1:
                continue
            for b in figs:
                if b is a or b["camera"] == a["camera"] or b["id"] in explained or not b.get("pl"):
                    continue
                gap = (b["t0"] - a["t1"]).total_seconds()
                if not (mn <= gap <= mx) or b["pl"][0][2] != l2 or "ingresso_casa" in b["pl"][-1][4]:
                    continue
                involved = {l1, l2} | I.neighbours(data.places, l1) | I.neighbours(data.places, l2)
                others = [f for f in figs if f is not a and f is not b and f["t1"] >= a["t1"] and f["t0"] <= b["t0"]
                          and any(x[2] in involved for x in f.get("pl", [])) and not f.get("ferma")]
                if others:
                    continue
                pair = frozenset((a["id"], b["id"]))
                if pair in no:
                    continue
                out.append({"figure": [a["id"], b["id"]], "luoghi": [l1, l2], "secondi": round(gap),
                            "confermato": pair in yes})
    return out


def blindings(data: Data) -> list[dict]:
    """AC: buco cominciato all'improvviso senza spiegazione (stream perso mentre le altre telecamere vedono; vista spostata
    senza comando). Non e' AC un riavvio del servizio o un buco di tutte le telecamere nello stesso minuto (rete)."""
    out = []
    restarts = [_t(r["ora"]) for r in data.gaps if r["tipo"] == "riavvio" or r.get("motivo") == "arresto del servizio"]
    stream_gaps = [r for r in data.gaps if r["tipo"] == "buco" and r.get("motivo") == "stream interrotto"]
    for r in stream_gaps:
        t = _t(r["ora"])
        if any(abs((t - x).total_seconds()) <= 120 for x in restarts):
            continue
        others = [g for g in stream_gaps if g is not r and g["camera"] != r["camera"] and abs((_t(g["ora"]) - t).total_seconds()) <= 60]
        if others:
            continue           # tutte giu' insieme: rete o corrente
        out.append({"camera": r["camera"], "t": t, "motivo": "immagine persa", "buio": I.is_dark(data.cfg, t)})
    for r in data.view_rows:
        if r.get("evidenza_movimento") and r.get("stato") == "vista non riconosciuta":
            t = _t(r["ora"])
            out.append({"camera": r["camera"], "t": t, "motivo": "vista spostata senza un comando", "buio": I.is_dark(data.cfg, t)})
    return out


# --------------------------------------------------------------------------- stato degli episodi
def episode_state(e: dict, now: dt.datetime) -> str:
    fs = e["figs"]
    vs = e.get("veicoli", [])
    cl = [f.get("cls") for f in fs] + [v.get("cls") for v in vs]
    if not cl or any(c is None for c in cl):
        return "Da esaminare"
    if all(c.get("chi") == "0" for c in cl):
        return "Non è una persona"
    if any(c.get("cosa") in ("T", "S") or c.get("chi") == "5" for c in cl):
        return "Da chiarire"
    if all((c.get("chi") in ("1", "2") and c.get("cosa") == "N") or c.get("chi") == "0" for c in cl):
        return "Spiegato"
    return "Transito visto"


def main_signals(e: dict) -> set:
    s = set()
    for f in e["figs"]:
        if not figure_explained(f):
            s |= {k for k in f["sig"] if k in ("SO", "IN", "GI", "GT", "PR")}
    if any(not v.get("cls") or v["cls"].get("chi") not in ("1", "2", "0") for v in e.get("veicoli", [])):
        s.add("SV")
    return s


# --------------------------------------------------------------------------- regole e schemi
def count_days(items: list[tuple]) -> list:
    """Giornate diverse in ordine di tempo: nuova giornata se diversa dall'ultima contata e almeno 8 ore dopo."""
    out = []
    for t, g, ref in sorted(items, key=lambda x: x[0]):
        if not out or (g != out[-1][1] and (t - out[-1][0]).total_seconds() >= NEW_DAY_H * 3600):
            out.append((t, g, [ref]))
        else:
            out[-1][2].append(ref)
    return out


def _place_key(places, luogo):
    """Chiave di gruppo per luogo: il luogo e i confinanti (il piu' piccolo identificativo)."""
    return min({luogo} | I.neighbours(places, luogo))


def schemas(data: Data, b: dict) -> list[dict]:
    cfg = data.cfg
    s = sens(cfg)
    now = data.now
    out = []
    eps = b["eps"]

    def win(rule):
        return now - dt.timedelta(days=WINDOW[rule])

    def unexpl(e):
        return [f for f in e["figs"] if not figure_explained(f)]

    def add(rule, key, items, start_level, extra=None):
        days = count_days(items)
        out.append({"regola": rule, "chiave": f"{rule}:{key}", "giornate": len(days),
                    "episodi": sorted({r for d in days for r in d[2]}), "inizio_livello": start_level,
                    "orari": [I.clock_minutes(t) for t, _, _ in items], **(extra or {})})

    for staged in (False, True):
        sel = [e for e in eps if e["staged"] == staged]
        pref = "VERIFICA:" if staged else ""
        # R1: SO (o sosta di un veicolo) nello stesso luogo o confinante
        groups = defaultdict(list)
        for e in sel:
            if e["t0"] < win("R1"):
                continue
            for f in unexpl(e):
                so = f["sig"].get("SO")
                if so:
                    groups[_place_key(data.places, so["luogo"])].append((e["t0"], e["giornata"], e["id"]))
            for v in e.get("veicoli", []):
                if not v.get("cls") or v["cls"].get("chi") not in ("1", "2", "0"):
                    groups[_place_key(data.places, v["luogo"])].append((e["t0"], e["giornata"], e["id"]))
        for k, items in groups.items():
            add("R1", pref + k, items, 0, {"luogo": k})
        # R2: PR nello stesso luogo
        groups = defaultdict(list)
        for e in sel:
            if e["t0"] < win("R2"):
                continue
            for f in unexpl(e):
                pr = f["sig"].get("PR")
                if pr:
                    groups[_place_key(data.places, pr["luogo"])].append((e["t0"], e["giornata"], e["id"]))
        for k, items in groups.items():
            add("R2", pref + k, items, 0, {"luogo": k})
        # R3: stessa persona confermata con almeno un segnale principale
        groups = defaultdict(list)
        for e in sel:
            if e["t0"] < win("R3"):
                continue
            for f in e["figs"]:
                if f.get("soggetto") and not figure_explained(f) and set(f["sig"]) & {"SO", "IN", "GI", "GT", "PR"}:
                    groups[f["soggetto"]].append((e["t0"], e["giornata"], e["id"]))
        for k, items in groups.items():
            add("R3", pref + k, items, 0, {"soggetto": k})
        # R4: SO/IN/GI/GT con AT o AD (stesso luogo o stesso orario)
        r4 = []
        for e in sel:
            if e["t0"] < win("R4") or not (e["AT"] or e["AD"]):
                continue
            if any(set(f["sig"]) & {"SO", "IN", "GI", "GT"} for f in unexpl(e)):
                r4.append((e["t0"], e["giornata"], e["id"]))
        if r4:
            add("R4", pref + "casa", r4, 1)
        # R5: GI o GT confermato (GT solo proposto: al massimo Primi segni)
        r5, r5_prop = [], []
        for e in sel:
            if e["t0"] < win("R5"):
                continue
            for f in unexpl(e):
                if "GI" in f["sig"] or (f["sig"].get("GT") or {}).get("confermato"):
                    r5.append((e["t0"], e["giornata"], e["id"]))
                elif "GT" in f["sig"]:
                    r5_prop.append((e["t0"], e["giornata"], e["id"]))
        if r5 or r5_prop:
            add("R5", pref + "giri", r5 + r5_prop, 0, {"solo_proposti": not r5})
        # R6: segnale principale col buio o con AT/AD, in >= 2 luoghi diversi non confinanti
        r6, r6_places = [], set()
        for e in sel:
            if e["t0"] < win("R6") or not (e["buio"] or e["AT"] or e["AD"]):
                continue
            ms = main_signals(e) | ({"S"} if any((f.get("cls") or {}).get("cosa") == "S" for f in e["figs"]) else set())
            if not ms:
                continue
            r6.append((e["t0"], e["giornata"], e["id"]))
            for f in e["figs"]:
                for x in f.get("pl", []):
                    if x[1] in ("perimetro", "oltre"):
                        r6_places.add(_place_key(data.places, x[2]))
            for v in e.get("veicoli", []):
                r6_places.add(_place_key(data.places, v["luogo"]))
        distinct = [p for p in r6_places]
        if r6 and len(distinct) >= 2 and _non_neigh(data.places, distinct):
            add("R6", pref + "casa", r6, 0, {"luoghi": sorted(distinct)})
        # R7: giudicati sospetti (2 giornate «S», o «S» + «T»), stesso luogo o stesso orario
        r7 = []
        for e in sel:
            if e["t0"] < win("R7"):
                continue
            cs = [(f.get("cls") or {}).get("cosa") for f in e["figs"]]
            if "S" in cs or "T" in cs:
                r7.append((e["t0"], e["giornata"], e["id"], "S" in cs))
        if sum(1 for x in r7 if x[3]) >= 1 and len(r7) >= 2:
            add("R7", pref + "giudizi", [(a, g, i) for a, g, i, _ in r7], 1)
        # R8: AC in 2 giornate allo stesso orario, o preceduti da una presenza sospetta per R8
        if not staged:
            acs = [a for a in b["acs"] if a["t"] >= win("R8")]
            if acs:
                items = [(a["t"], str(I.giornata(cfg, a["t"])), f"AC:{a['camera']}:{a['t']:%Y%m%d%H%M}") for a in acs]
                add("R8", "accecamenti", items, 1)
    # soglie e stato «soddisfatto»
    for sc in out:
        rule = sc["regola"]
        if rule in ("R1", "R2", "R6"):
            primi, attivo = s["R126"]
        elif rule in ("R3", "R4", "R5"):
            primi, attivo = s["R345"]
        else:
            primi, attivo = None, s["R78"]
        if rule == "R8":
            meds = I.clock_median(sc["orari"])
            same = [m for m in sc["orari"] if I.clock_distance(m, meds) <= SAME_CLOCK_MIN]
            if len(same) < 2:
                sc["giornate"] = min(sc["giornate"], 1)
        sc["soglie"] = {"primi_segni": primi, "attivo": attivo}
        sc["soddisfatto"] = sc["giornate"] >= attivo
        sc["primi"] = primi is not None and sc["giornate"] >= primi and not sc["soddisfatto"]
        if rule == "R5" and sc.get("solo_proposti"):
            sc["primi"] = sc["giornate"] >= 1 and (primi is None or sc["giornate"] >= (primi or 1))
            sc["soddisfatto"] = False
    return out


def _non_neigh(places, keys) -> bool:
    for i, a in enumerate(keys):
        for c in keys[i + 1:]:
            if c not in I.neighbours(places, a) and a != c:
                return True
    return False


def level(data: Data, b: dict, sc: dict) -> tuple[str, str]:
    """Livello con la frase che lo spiega (§8.5)."""
    eps = {e["id"]: e for e in b["eps"]}
    es = [eps[x] for x in sc["episodi"] if x in eps]
    rule = sc["regola"]
    lvl = sc["inizio_livello"]
    why = []
    dark_days = len({e["giornata"] for e in es if e["buio"]})
    mins = [I.clock_minutes(e["t0"]) for e in es]
    med = I.clock_median(mins) if mins else 0
    same_clock = len({e["giornata"] for e in es if I.clock_distance(I.clock_minutes(e["t0"]), med) <= SAME_CLOCK_MIN})
    home_empty = any(e["AT"] or e["AD"] for e in es)
    entered = any("IN" in f["sig"] for e in es for f in e["figs"])
    suspicious = any((f.get("cls") or {}).get("cosa") == "S" for e in es for f in e["figs"])
    co = any(f.get("co") for e in es for f in e["figs"])
    first_day = any(not e["buio"] and any({"SO", "IN"} & set(f["sig"]) for f in e["figs"]) for e in es) and dark_days >= 1
    notes_near = bool(notes(data))
    if rule == "R6":
        lvl = 0
        mid = sc["giornate"] >= 4 or same_clock >= 3 or first_day or home_empty
        if mid:
            lvl = 1
            why.append("si ripete" if sc["giornate"] >= 4 else "stesso orario" if same_clock >= 3 else
                       "prima di giorno, poi col buio" if first_day else "con l'allarme inserito o in tua assenza")
            if entered or sum(1 for e in es if e["AT"] or e["AD"]) >= 2 or sc["giornate"] >= 5 or \
                    any(f.get("soggetto") for e in es for f in e["figs"]):
                lvl = 2
                why.append("ed è entrato in giardino" if entered else "e insiste")
    elif rule == "R4":
        lvl = 1
        why.append("con l'allarme inserito o in tua assenza")
        if entered or sc["giornate"] >= 3:
            lvl = 2
            why.append("ed è entrato" if entered else "in 3 giornate")
    else:
        steps = []
        if rule == "R8":
            same_clock = 0          # lo stesso orario fa gia' parte della condizione di R8
        if rule == "R7":
            suspicious = False      # il «Sospetto» fa gia' parte della condizione di R7
        if dark_days >= 2 or same_clock >= 3:
            steps.append("si ripete col buio" if dark_days >= 2 else "sempre allo stesso orario")
        if home_empty and rule not in ("R4",):
            steps.append("con l'allarme inserito o in tua assenza")
        if entered:
            steps.append("è entrato in giardino")
        if sc["giornate"] >= (sc["soglie"]["attivo"] + 2) or suspicious or (rule != "R3" and
                                                                             any(f.get("soggetto") for e in es for f in e["figs"])):
            steps.append("insiste")
        if first_day:
            steps.append("prima di giorno, poi col buio")
        lvl = min(2, lvl + len(steps))
        why += steps
    if notes_near and lvl < 2:
        if lvl + 1 < 2 or why:
            lvl += 1
            why.append("contesto dichiarato da te")
    if co and lvl == 0:
        lvl = 1
        why.append("comportamento letto dal modello")
    text = LEVELS[lvl].capitalize() + (": " + ", ".join(why) if why else ": alla soglia di apertura")
    return LEVELS[lvl], text


# --------------------------------------------------------------------------- copertura e M
def coverage_days(data: Data, cameras: set, period: str, median_min: float | None) -> set:
    """Giornate coperte: almeno meta' dei quarti d'ora del periodo di riferimento coperti (vista riconosciuta o
    presunta per almeno meta' del quarto)."""
    by_day = defaultdict(lambda: [0, 0])
    seen = set()
    for r in data.coverage:
        if cameras and r["camera"] not in cameras:
            continue
        q = _t(r["quarto"])
        key = (r["camera"], q)
        if key in seen:
            continue
        seen.add(key)
        if period == "buio" and not r.get("buio"):
            continue
        if period == "orario" and median_min is not None and \
                I.clock_distance(I.clock_minutes(q), median_min) > SAME_CLOCK_MIN:
            continue
        st = r.get("stati") or {}
        ok = (st.get("riconosciuta", 0) + st.get("vista presunta", 0)) >= 450
        g = str(I.giornata(data.cfg, q))
        by_day[g][0] += 1
        by_day[g][1] += int(ok)
    return {g for g, (n, k) in by_day.items() if n and k * 2 >= n}


def m_for(data: Data, b: dict, sc: dict) -> dict:
    eps = {e["id"]: e for e in b["eps"]}
    es = [eps[x] for x in sc["episodi"] if x in eps]
    cams = {c for e in es for c in e["cameras"]}
    dark = sum(e["buio"] for e in es) * 2 > len(es)
    mins = [I.clock_minutes(e["t0"]) for e in es]
    spread = (max(mins) - min(mins)) if mins else 0
    period = "buio" if dark else ("tutte" if spread > 360 else "orario")
    days = coverage_days(data, cams, period, I.clock_median(mins) if mins else None)
    win_start = I.giornata(data.cfg, data.now - dt.timedelta(days=WINDOW[sc["regola"]]))
    days = {d for d in days if d >= str(win_start)}
    counted = {e["giornata"] for e in es}
    M = len(days | counted)
    win_days = WINDOW[sc["regola"]]
    return {"M": M, "periodo": {"buio": "ore di buio", "orario": "orario mediano ± 90 minuti", "tutte": "tutte le ore"}[period],
            "copertura_scarsa": M * 2 < win_days, "storiche_senza_copertura": len(counted - days)}


# --------------------------------------------------------------------------- coda di «Oggi» (§9.2)
def queue_row(data: Data, b: dict, e: dict, active_eps: set, primi_eps: set, watch: list) -> tuple[int, str]:
    figs = e["figs"]
    sig = main_signals(e)
    non_person = bool(figs) and all(f.get("responso") == "non e' una persona" for f in figs)
    forte = any(f.get("co_forte") for f in figs)
    if e["AL"] or forte or e["id"] in active_eps or e["id"] in primi_eps:
        return 1, "Importanti"
    if figs and all(f.get("ferma") and not f["static_person"] for f in figs):
        return 2, "È un oggetto fermo?"
    in_watch = any(any(x[2] == w["luogo"] for x in f.get("pl", [])) and
                   I.clock_distance(I.clock_minutes(e["t0"]), w["orario"]) <= SAME_CLOCK_MIN for f in figs for w in watch)
    if in_watch:
        return 3, "Importanti"
    if sig and non_person:
        return 7, "Non persone"
    if any((f["sig"].get("IN") or {}).get("origine") == "senza arrivo visibile" and (e["buio"] or e["AT"] or e["AD"])
           for f in figs):
        return 3, "Importanti"
    # rientri e uscite
    if figs and len(figs) <= 3 and not (sig & {"GT", "PR"}) and not forte and not e["AT"] and not e["AD"] \
            and not e["notte_fonda"]:
        rientro = all(("IN" in f["sig"] and f["sig"]["IN"].get("accesso") and f.get("reaches_home")) or
                      (not f["sig"] and f.get("starts_home")) for f in figs) and any("IN" in f["sig"] for f in figs)
        uscita = all(f.get("starts_home") and f.get("exits_access") for f in figs)
        if rientro:
            return 5, "Rientri col buio" if e["buio"] else "Rientri"
        if uscita:
            return 5, "Uscite col buio" if e["buio"] else "Uscite"
    if sig - {"SV"} or e["AT"] and sig:
        return 6, "Importanti"
    if "SV" in sig and (e["notte_fonda"] or e["AT"] or e["AD"]):
        return 6, "Importanti"
    if any(not f.get("has_places") for f in figs):
        return 8, "Singole"
    if non_person:
        return 7, "Non persone"
    if figs and not e["AT"] and not e["AD"] and all(f.get("starts_home") and not f.get("exits_access") and "GI" not in f["sig"]
                                                     for f in figs):
        return 7, "Movimenti da casa"
    if figs and not e["AT"] and not e["AD"] and not e["notte_fonda"] and \
            all(f.get("all_oltre") and f.get("altrui") and not f.get("touches_perimetro") for f in figs):
        return 7, "Movimenti nella corte"
    if not e["buio"] and not sig:
        return 7, "A casa vuota: passaggi di giorno senza soste" if (e["AT"] or e["AD"]) else "Passaggi di giorno"
    return 8, "Singole"


# --------------------------------------------------------------------------- ricalcolo completo
_calc_lock = threading.Lock()


def state_dir(cfg: dict) -> Path:
    return I.ensure_dir(I.root(cfg) / "stato")


def recompute(cfg: dict, reason: str = "ricalcolo") -> dict:
    with _calc_lock, open(state_dir(cfg) / ".ricalcolo.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        data = Data(cfg)
        b = build(data)
        scs = schemas(data, b)
        hist = _load(cfg, "schemi.json", {})
        now = data.now
        changes = []
        active_eps, primi_eps = set(), set()
        cur_keys = set()
        for sc in scs:
            key = sc["chiave"]
            cur_keys.add(key)
            prev = hist.get(key)
            lvl, why = level(data, b, sc) if (sc["soddisfatto"] or sc["primi"]) else (None, None)
            if sc["regola"] in ("R7", "R8") and sc["soddisfatto"] and lvl == "basso":
                lvl, why = "medio", "Medio: " + why.split(": ", 1)[-1]
            state = prev["stato"] if prev else None
            new = state
            if sc["soddisfatto"]:
                new = "Attivo"
            elif sc["primi"] and state not in ("Attivo",):
                new = "Primi segni"
            elif state == "Attivo":
                # non regredisce con lo scorrere della finestra: solo se gli episodi sono spiegati
                still = [x for x in (prev.get("episodi") or []) if x in {e["id"] for e in b["eps"]
                                                                       if episode_state(e, now) not in ("Spiegato", "Non è una persona")}]
                if not still:
                    new = "Risolto"
                elif _last_ep_age(b, prev) > INACTIVE_DAYS:
                    new = "Chiuso per inattività"
            elif state == "Primi segni" and not sc["primi"]:
                new = "Decaduto"
            ent = dict(prev or {})
            ent.update({k: sc[k] for k in ("regola", "chiave", "giornate", "soglie") if k in sc})
            ent["nome"] = NAMES[sc["regola"]]
            ent["messa_in_scena"] = key.split(":", 1)[1].startswith("VERIFICA:")
            if new in ("Attivo", "Primi segni"):
                ent["episodi"] = sorted(set(ent.get("episodi") or []) | set(sc["episodi"]))
                ent["livello"], ent["frase"] = lvl, why
                ent.update(m_for(data, b, sc))
                for k in ("luogo", "soggetto", "luoghi"):
                    if k in sc:
                        ent[k] = sc[k]
            ent["stato"] = new
            if new != state or ent.get("livello") != (prev or {}).get("livello"):
                ent.setdefault("storia", []).append({"ora": now.isoformat(timespec="seconds"), "stato": new,
                                                     "livello": ent.get("livello"), "causa": reason})
                ent.setdefault("nato", now.isoformat(timespec="seconds"))
                changes.append(ent)
                I.log_row(cfg, "misurato", "schema", {"chiave": key, "regola": sc["regola"], "stato": new,
                                                      "livello": ent.get("livello"), "frase": ent.get("frase"),
                                                      "giornate": sc["giornate"], "M": ent.get("M"),
                                                      "episodi": ent.get("episodi"), "causa": reason,
                                                      "versione_regole": I.VERSIONE_REGOLE,
                                                      "sensibilita": I.settings(cfg)["sensibilita"]})
            hist[key] = ent
            if new == "Attivo":
                active_eps |= set(ent.get("episodi") or [])
            elif new == "Primi segni":
                primi_eps |= set(ent.get("episodi") or [])
        for key, ent in hist.items():     # schemi che non compaiono piu' (finestra passata, spiegati)
            if key in cur_keys:
                continue
            st = ent.get("stato")
            new = st
            if st == "Primi segni":
                new = "Decaduto"
            elif st == "Attivo":
                still = [x for x in (ent.get("episodi") or []) if x in {e["id"] for e in b["eps"]
                                                                      if episode_state(e, now) not in ("Spiegato", "Non è una persona")}]
                new = "Risolto" if not still else ("Chiuso per inattività" if _last_ep_age(b, ent) > INACTIVE_DAYS else "Attivo")
                if new == "Attivo":
                    active_eps |= set(ent.get("episodi") or [])
            if new != st:
                ent["stato"] = new
                ent.setdefault("storia", []).append({"ora": now.isoformat(timespec="seconds"), "stato": new, "causa": reason})
                changes.append(ent)
                I.log_row(cfg, "misurato", "schema", {"chiave": key, "stato": new, "causa": reason})
        _save(cfg, "schemi.json", hist)
        # episodi e coda
        watch = watch_points(data)
        eps_out, queue = [], []
        for e in b["eps"]:
            st = episode_state(e, now)
            row, pile = queue_row(data, b, e, active_eps, primi_eps, watch)
            age_days = (I.giornata(cfg, now) - dt.date.fromisoformat(e["giornata"])).days
            if st == "Da esaminare" and age_days > QUEUE_DAYS:
                st = "Arretrati importanti" if row in (1, 3, 6) else "Non esaminato"
            ent = episode_json(b, e, st, row, pile)
            ent["dal_vivo"] = live_important(e, watch)
            eps_out.append(ent)
            if st in ("Da esaminare", "Arretrati importanti"):
                queue.append(ent)
        for e in eps_out:
            for f in e["figure"]:
                pr = data.proofs.get(f["id"], [])
                f["intera"] = next((x for g, x in pr if g == "immagine intera"), None)
                f["ritagli"] = [x for g, x in pr if g == "ritaglio" and x]
                f["spezzone_file"] = data.clips.get(f.get("spezzone"))
        _save(cfg, "episodi.json", eps_out)
        order = {"Importanti": 0, "È un oggetto fermo?": 2}
        queue.sort(key=lambda x: (0 if x["riga"] in (1, 3, 6) else 1 if x["riga"] in (2, 4, 5, 7) else 2,
                                  0 if x["buio"] else 1, x["inizio"]))
        _save(cfg, "coda.json", {"aggiornata": now.isoformat(timespec="seconds"), "episodi": queue,
                                 "pr_da_confermare": [p for p in b["prs"]],
                                 "gt_proposti": [g for g in b["gts"] if not g["confermato"]]})
        alerts(cfg, data, b, changes, eps_out)
        return {"episodi": len(eps_out), "in_coda": len(queue), "schemi": {k: v.get("stato") for k, v in hist.items()},
                "cambiati": [c["chiave"] for c in changes]}


def live_important(e: dict, watch: list) -> bool:
    """Condizioni degli Importanti misurabili dal vivo (§8.7): IN che non e' un rientro (ogni origine), SO, GI, sosta di
    un veicolo, punto da tenere d'occhio. PR e GT no (da confermare). Le esenzioni delle regole arriveranno con le
    regole di normalita'; mai per una presenza tutta Oltre fra ingressi altrui."""
    for f in e["figs"]:
        if figure_explained(f) or (f.get("all_oltre") and f.get("altrui") and not (e["AT"] or e["AD"] or e["notte_fonda"])):
            continue
        sig = f["sig"]
        if "SO" in sig or "GI" in sig:
            return True
        if "IN" in sig and not (sig["IN"].get("accesso") and f.get("reaches_home") and not e["notte_fonda"]
                                and not e["AT"] and not e["AD"]):
            return True
        if any(any(x[2] == w["luogo"] for x in f.get("pl", [])) and
               I.clock_distance(I.clock_minutes(e["t0"]), w["orario"]) <= SAME_CLOCK_MIN for w in watch):
            return True
    return any(not v.get("cls") and (e["notte_fonda"] or e["AT"] or e["AD"]) for v in e.get("veicoli", []))


def _last_ep_age(b: dict, ent: dict) -> float:
    eps = {e["id"]: e for e in b["eps"]}
    ts = [eps[x]["t0"] for x in ent.get("episodi") or [] if x in eps]
    return (dt.datetime.now() - max(ts)).days if ts else 999


def episode_json(b: dict, e: dict, state: str, row: int, pile: str) -> dict:
    return {"id": e["id"], "inizio": e["t0"].isoformat(timespec="seconds"), "fine": e["t1"].isoformat(timespec="seconds"),
            "giornata": e["giornata"], "telecamere": e["cameras"], "buio": e["buio"], "AT": e["AT"], "AD": e["AD"],
            "notte_fonda": e["notte_fonda"], "messa_in_scena": e["staged"], "stato": state, "riga": row, "pila": pile,
            "allarme_dal_vivo": [{k: a.get(k) for k in ("utente", "pulsante", "t", "prova")} for a in e["AL"]],
            "figure": [{"id": f["id"], "camera": f["camera"], "inizio": f["inizio"], "durata_s": f.get("durata_s"),
                        "secondi_visibile": f.get("secondi_visibile"), "ferma": f.get("ferma"),
                        "segnali": f["sig"], "luoghi": sorted({x[3] for x in f.get("pl", [])}),
                        "lati": sorted({x[1] for x in f.get("pl", [])}), "luoghi_da_disegnare": not f.get("has_places"),
                        "responso": f.get("responso"), "comportamenti": f.get("co"),
                        "dettaglio": f.get("dettaglio_testo"), "classificazione": f.get("cls"),
                        "soggetto": f.get("soggetto"), "spezzone": f.get("spezzone"),
                        "spezzone_secondo": f.get("spezzone_secondo"), "evento_sorveglianza": f.get("evento_sorveglianza"),
                        "sosta_da_casa": f.get("sosta_da_casa")} for f in e["figs"]],
            "veicoli": [{k: (v[k].isoformat(timespec="seconds") if isinstance(v[k], dt.datetime) else v[k])
                         for k in v if k != "cls"} | {"classificazione": v.get("cls")} for v in e.get("veicoli", [])]}


def _load(cfg, name, default):
    try:
        return json.loads((state_dir(cfg) / name).read_text())
    except Exception:
        return default


def _save(cfg, name, obj):
    I.write_private(state_dir(cfg) / name, json.dumps(obj, ensure_ascii=False, default=str).encode())


# --------------------------------------------------------------------------- avvisi (§8.7)
def alerts(cfg: dict, data: Data, b: dict, changes: list, eps_out: list):
    s = I.settings(cfg)
    st = _load(cfg, "avvisi.json", {"avvisi": [], "inviati": {}})
    sent = st.setdefault("inviati", {})
    new = []
    for ent in changes:
        if ent.get("stato") == "Attivo" and ent.get("livello") in ("medio", "alto"):
            pre = "[VERIFICA] " if ent.get("messa_in_scena") else ""
            new.append({"chiave": "schema:" + ent["chiave"] + ":" + ent["livello"],
                        "testo": f"{pre}{ent['nome']}: {ent.get('frase')} ({ent.get('giornate')} giornate su {ent.get('M', '?')} coperte)",
                        "luogo": ent.get("luogo")})
    recent = data.now - dt.timedelta(hours=6)
    for e in eps_out:
        t0 = _t(e["inizio"])
        if t0 < recent or e["stato"] != "Da esaminare" or e["messa_in_scena"] and False:
            continue
        if not (e["buio"] or e["AT"] or e["AD"] or e["notte_fonda"]):
            continue
        if not e.get("dal_vivo"):
            continue
        if any(f.get("evento_sorveglianza") and (data.surv.get(f["evento_sorveglianza"]) or {}).get("verdetto") == "PERSONA"
               for f in e["figure"]):
            continue
        if all(f.get("responso") == "non e' una persona" for f in e["figure"]) and e["figure"]:
            continue
        place = next((l for f in e["figure"] for l in f["luoghi"]), "?")
        what = ", ".join(sorted({_sig_text(k, v) for f in e["figure"] for k, v in f["segnali"].items()})) or "presenza"
        new.append({"chiave": f"episodio:{place}:{t0:%Y%m%d%H}", "testo":
                    f"L'indagine ha visto {what} ({place}) alle {t0:%H:%M} che la sorveglianza non ha segnalato",
                    "luogo": place, "episodio": e["id"], "solo": any(f.get("camera") for f in e["figure"])})
    for a in b["acs"]:
        if a["buio"] and a["t"] >= recent:
            new.append({"chiave": f"accecamento:{a['camera']}:{a['t']:%Y%m%d%H}",
                        "testo": f"{a['camera']} non si vede più dalle {a['t']:%H:%M} ({a['motivo']}), senza un riavvio né un guasto della rete"})
    for n in new:
        if n["chiave"] in sent:
            continue
        sent[n["chiave"]] = data.now.isoformat(timespec="seconds")
        n["ora"] = data.now.isoformat(timespec="seconds")
        st["avvisi"].append(n)
        I.log_row(cfg, "misurato", "avviso", {k: n[k] for k in n if k != "solo"})
        if False and s.get("avvisi_telegram"):   # 25/11: niente avvisi dell'indagine su Telegram (la sua pagina e'
            # stata tolta; il rapporto dell'analisi giornaliera degli elementi li sostituisce). Restano nel registro.
            try:
                import telegram
                if telegram.configured(cfg):
                    telegram.send_text(cfg, "Indagine: " + n["testo"], need="comandi")
            except Exception as e:
                log.warning("indagine: avviso Telegram non inviato: %s", e)
    st["avvisi"] = st["avvisi"][-30:]
    if len(sent) > 2000:
        st["inviati"] = dict(list(sent.items())[-1000:])
    _save(cfg, "avvisi.json", st)


def _sig_text(k, v) -> str:
    return {"SO": f"una sosta di {int((v or {}).get('secondi', 0) // 60) or 1} min", "IN": "un ingresso",
            "GI": "un giro", "PR": "passaggi ripetuti", "GT": "un giro fra telecamere"}.get(k, k)


# --------------------------------------------------------------------------- servizio
_pending = {"t": None}


def on_presence(cfg: dict, row: dict):
    """Alla fine di una presenza: ricalcolo poco dopo la fine dell'episodio (120 s di vuoto)."""
    _pending["t"] = time.monotonic() + float(I.settings(cfg)["episodio_pausa_secondi"]) + 5
    _pending["cfg"] = cfg


def service_loop(cfg: dict, stop_event):
    last_full = 0.0
    last_central = None
    while not stop_event.is_set():
        try:
            # stato della centrale (AT): riga a ogni cambio
            try:
                import events
                al = cfg.get("allarme_tuya") or {}
                if all(al.get(k) and "INSERISCI" not in str(al.get(k)) for k in ("device_id", "ip", "local_key")):
                    events.start_centrale_poll(cfg)
                    v = events._centrale.get("v")
                    if v is not None and v != last_central:
                        last_central = v
                        I.log_row(cfg, "registrato", "centrale", {"stato": v, "letta": dt.datetime.now().astimezone().isoformat(timespec="seconds")})
            except Exception:
                pass
            now = time.monotonic()
            due = _pending.get("t") is not None and now >= _pending["t"]
            # 25/11 (classificazione unica): un'analisi sola, quella giornaliera degli elementi. Il ricalcolo di
            # episodi/schemi dell'indagine non gira piu' (la raccolta delle presenze e la lettura del mattino restano).
            if False and (due or now - last_full > 300):
                _pending["t"] = None
                r = recompute(cfg, "fine di un episodio" if due else "controllo periodico")
                last_full = now
                write_status(cfg, r)
            daily_if_due(cfg, stop_event)
        except Exception as e:
            log.exception("indagine: ricalcolo non riuscito: %s", e)
        stop_event.wait(10)


def write_status(cfg: dict, r: dict):
    st = _load(cfg, "../stato.json", {}) if False else {}
    try:
        st = json.loads((I.root(cfg) / "stato.json").read_text())
    except Exception:
        st = {}
    st.update({"ultimo_ricalcolo": dt.datetime.now().isoformat(timespec="seconds"), "in_coda": r.get("in_coda"),
               "episodi": r.get("episodi"),
               "schemi_attivi": sum(1 for v in r.get("schemi", {}).values() if v == "Attivo"),
               "primi_segni": sum(1 for v in r.get("schemi", {}).values() if v == "Primi segni")})
    I.write_private(I.root(cfg) / "stato.json", json.dumps(st, ensure_ascii=False).encode())


def daily_if_due(cfg: dict, stop_event):
    """Elaborazione del giorno (§9.1) all'ora scelta, mai prima dell'alba + 30 minuti; riprende se interrotta."""
    try:
        import indagine_giorno
    except Exception:
        return
    indagine_giorno.maybe_run(cfg, stop_event)


# --------------------------------------------------------------------------- dichiarazioni dalla finestra
DECL_TYPES = {"classificazione", "annulla_conferma", "stessa_persona", "persone_diverse", "assenza", "messa_in_scena",
              "annotazione", "punto_rinnova", "punto_togli", "regola", "visita", "oggetto_fermo"}


def declare(cfg: dict, d: dict) -> dict:
    tipo = d.pop("tipo", None)
    if tipo not in DECL_TYPES:
        raise ValueError(f"dichiarazione sconosciuta: {tipo}")
    if tipo == "classificazione":       # una o piu' righe (una per figura): ognuna deve avere «chi e'» valido
        for r in (d.get("righe") or [d]):
            m = {**d, **r}
            if str(m.get("chi")) not in CHI:
                raise ValueError("chi e' non valido")
            if m.get("cosa") and m["cosa"] not in COSA:
                raise ValueError("cosa fa non valido")
    rows = d.pop("righe", None)
    group = d.get("conferma")
    if tipo == "classificazione":     # «Da tenere d'occhio»: luogo e orario della figura per il punto (§8.3)
        eps = _load(cfg, "episodi.json", [])
        for r in (rows or [d]):
            if (r.get("cosa") or d.get("cosa")) != "T" or r.get("luogo"):
                continue
            f = next((f for e in eps for f in e["figure"] if f["id"] == (r.get("figura") or d.get("figura"))), None)
            if f:
                data = Data(cfg, 5)
                p = next((x for x in data.presences if x["presenza"] == f["id"]), None)
                pl = presence_places(data, p) if p else []
                pick = next((x for x in pl if x[1] in ("perimetro", "oltre")), pl[0] if pl else None)
                if pick:
                    r["luogo"], r["quando"] = pick[2], f["inizio"]
    if rows:            # conferma di gruppo: una dichiarazione per figura con lo stesso identificativo
        for r in rows:
            I.log_row(cfg, "detto", tipo, {**d, **r})
    else:
        I.log_row(cfg, "detto", tipo, d)
    r = recompute(cfg, f"dichiarazione: {tipo}")
    write_status(cfg, r)
    return {"ok": True, "conferma": group, **r}


def main(argv: list[str]) -> int:
    cfg = I._cfg()
    cmd = argv[0] if argv else "--help"
    if cmd == "--ricalcola":
        r = recompute(cfg, "dalla finestra")
        write_status(cfg, r)
        print(json.dumps(r, ensure_ascii=False))
    elif cmd == "--oggi":
        print(json.dumps(_load(cfg, "coda.json", {"episodi": []}), ensure_ascii=False))
    elif cmd == "--episodi":
        days = int(argv[1]) if len(argv) > 1 else 30
        lim = str(dt.date.today() - dt.timedelta(days=days))
        print(json.dumps([e for e in _load(cfg, "episodi.json", []) if e["giornata"] >= lim], ensure_ascii=False))
    elif cmd == "--schemi":
        print(json.dumps(_load(cfg, "schemi.json", {}), ensure_ascii=False))
    elif cmd == "--avvisi":
        print(json.dumps(_load(cfg, "avvisi.json", {"avvisi": []}), ensure_ascii=False))
    elif cmd == "--dichiara":
        print(json.dumps(declare(cfg, json.loads(sys.stdin.read())), ensure_ascii=False))
    elif cmd == "--copertura":
        data = Data(cfg, int(argv[1]) if len(argv) > 1 else 30)
        out = defaultdict(lambda: defaultdict(float))
        for r in data.coverage:
            g = str(I.giornata(cfg, _t(r["quarto"])))
            st = r.get("stati") or {}
            out[r["camera"]][g] += (st.get("riconosciuta", 0) + st.get("vista presunta", 0)) / 86400
        print(json.dumps({c: {g: round(v, 3) for g, v in d.items()} for c, d in out.items()}, ensure_ascii=False))
    else:
        print(__doc__)
        return 0 if cmd == "--help" else 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
