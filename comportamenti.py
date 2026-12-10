"""Analisi comportamentale (2/12, progetto e decisioni dell'autore in docs/COMPORTAMENTI.md).

Database storicizzato dei comportamenti di persone e veicoli (FORENSE/comportamenti/comportamenti.sqlite): a ogni
giornata analizzata (dall'alba all'alba) si salvano le osservazioni (arriva / se ne va / entra / esce dalla proprieta',
passa, si ferma; veicoli arriva / riparte / passa) legate alla RILEVAZIONE dell'archivio degli elementi, mai
all'identita': chi e' si legge al momento (elementi.root_of), cosi' unioni e correzioni valgono per tutto lo storico.
Le abitudini (fascia oraria, giorni della settimana, permanenza) si ricalcolano dalle osservazioni a ogni lettura.

L'analisi di una giornata parte da sola quando: la giornata e' finita, l'analisi del mattino dell'archivio e' stata
fatta (elementi.daily, dopo la lettura del mattino), le figure della giornata sono separate, e non resta da
classificare nessun EVENTO con persone o veicoli della giornata. Recupera in ordine le giornate mancanti fino a ieri.

File trattenuti (trattenuti()): foto e spezzoni non si cancellano per eta' finche' servono a una classificazione in
sospeso, a una giornata non ancora analizzata o a un'analisi non ancora archiviata. Archiviando un'analisi si copiano
le prove scelte dall'utente in FORENSE/comportamenti/prove (permanenti) e il resto torna alla rotazione.

  comportamenti.py --stato                    stato (ultima giornata, attese, da archiviare) per l'app (JSON)
  comportamenti.py --analisi GIORNATA         comportamenti di una giornata con il contesto e le prove proposte
  comportamenti.py --quadro                   abitudini e ricorrenze su tutto lo storico
  comportamenti.py --archivia GIORNATA        archivia (stdin: {"tieni": [P-...]})
  comportamenti.py --togli-prova P-...        toglie una prova tenuta
  comportamenti.py --trattenuti               file trattenuti con il motivo
  comportamenti.py --motivi                   stdin [percorsi] -> {percorso: [motivi]} (badge)
  comportamenti.py --conta-trattenuti         stdin [file o cartelle] -> file trattenuti dentro (avviso)
  comportamenti.py --esegui                   analizza le giornate pronte (come il servizio)
  comportamenti.py --rifai GIORNATA           ri-estrae una giornata
  comportamenti.py --storico                  costruisce lo storico dalle classificazioni passate (una volta)
"""
import datetime as dt
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))
from lingua import t  # noqa: E402

log = logging.getLogger("sentiavms")

PERSON_GROUPS = ("familiari", "vicini", "sconosciuti")
NOT_SUBJECT = ("animali", "oggetti", "disturbi")
STOP_S = 60                   # ferma in vista almeno 60 s = «si ferma»
STOP_SPREAD = 0.08            # ...muovendosi meno dell'8% dell'immagine
HABIT_MIN, HABIT_DAYS = 3, 3  # abitudine: almeno 3 volte in almeno 3 giornate
BAND_MIN = 15                 # fascia oraria minima (minuti) e tolleranza per «nell'abitudine»
WEEKDAY_MIN, WEEKDAY_DAYS = 2, 14   # giorni della settimana: almeno 2 volte, almeno 14 giornate osservate
STALE_DAYS = 14               # abitudine «interrotta» se manca da 14 giorni
GAP_MIN = 45                  # fasce orarie separate da piu' di 45 minuti senza osservazioni
PAIR_MAX_H = 24               # permanenza: uscita entro 24 ore dall'entrata
MERGE_GAP_S = 300             # stessa identita' entro 5 minuti (anche su piu' telecamere) = stesso episodio
RERUN_DAYS = 30               # giornate gia' analizzate ricontrollate per le correzioni tardive
KEEP_MARGIN_S = 3.0           # prova tenuta: il tratto del comportamento piu' 3 s prima e dopo
NIGHT = (30, 330)             # notte fonda predefinita 00:30-05:30 (indagine.notte_fonda_minutes se c'e')
def _weekday(w: int) -> str:
    """Nome del giorno della settimana (0 = lunedi'), nella lingua del programma."""
    return [t("lunedì"), t("martedì"), t("mercoledì"), t("giovedì"), t("venerdì"), t("sabato"), t("domenica")][w]


def _type_title(tipo: str) -> str:
    """Comportamento a parole (il codice resta nei dati)."""
    return {"entra": t("entra nella proprietà"), "esce": t("esce dalla proprietà"), "passa": t("passa"),
            "si_ferma": t("si ferma"), "arriva": t("arriva"), "riparte": t("riparte"),
            "passa_veicolo": t("passa")}.get(tipo, tipo)

SCHEMA = """
CREATE TABLE IF NOT EXISTS osservazioni (
  id TEXT PRIMARY KEY, giornata TEXT NOT NULL, tipo TEXT NOT NULL, soggetto TEXT NOT NULL, specie TEXT NOT NULL,
  camera TEXT, inizio TEXT NOT NULL, fine TEXT, durata_s REAL, minuto INTEGER, settimana INTEGER,
  lato_inizio TEXT, lato_fine TEXT, notte INTEGER DEFAULT 0, dati TEXT);
CREATE INDEX IF NOT EXISTS oss_giornata ON osservazioni(giornata);
CREATE INDEX IF NOT EXISTS oss_soggetto ON osservazioni(soggetto);
CREATE TABLE IF NOT EXISTS prove (
  id TEXT PRIMARY KEY, giornata TEXT NOT NULL, sorgente TEXT NOT NULL, foto_sorgente TEXT, da REAL, a REAL,
  soggetti TEXT, scelta TEXT NOT NULL DEFAULT 'proposta', file TEXT, foto TEXT, sha256 TEXT, byte INTEGER,
  creato TEXT, UNIQUE(giornata, sorgente, da));
CREATE TABLE IF NOT EXISTS analisi (
  giornata TEXT PRIMARY KEY, eseguita_il TEXT NOT NULL, stato TEXT NOT NULL, archiviata_il TEXT, firma TEXT,
  riepilogo TEXT);
CREATE TABLE IF NOT EXISTS stato (chiave TEXT PRIMARY KEY, valore TEXT);
"""

_lock = threading.Lock()


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def root_dir(cfg: dict) -> Path:
    import elementi
    return elementi.db_path(cfg).parent.parent / "comportamenti"


def connect(cfg: dict) -> sqlite3.Connection:
    d = root_dir(cfg)
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    f = d / "comportamenti.sqlite"
    c = sqlite3.connect(str(f), timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return c


def get_state(c, key: str, default=None):
    r = c.execute("SELECT valore FROM stato WHERE chiave=?", (key,)).fetchone()
    return json.loads(r[0]) if r else default


def set_state(c, key: str, value) -> None:
    c.execute("INSERT OR REPLACE INTO stato VALUES (?,?)", (key, json.dumps(value)))


def _ts(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s[:19])
    except ValueError:
        return None


def period(cfg: dict, day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    import sessione
    return (sessione.dawn(cfg, day).replace(tzinfo=None),
            sessione.dawn(cfg, day + dt.timedelta(days=1)).replace(tzinfo=None))


def giornata_of(cfg: dict, when: dt.datetime) -> dt.date:
    import sessione
    return sessione.giornata_of(cfg, when)


def _night(cfg) -> tuple[int, int]:
    try:
        import indagine
        a, b = indagine.notte_fonda_minutes(cfg)[:2]
        return a, b
    except Exception:
        return NIGHT


def _in_night(minute: int, night: tuple[int, int]) -> bool:
    a, b = night
    return a <= minute < b if a <= b else (minute >= a or minute < b)


# --------------------------------------------------------------------------- chi e' (al momento della lettura)
class Who:
    """Identita' e gruppo ATTUALI delle rilevazioni (una lettura dell'archivio degli elementi)."""

    def __init__(self, cfg):
        import elementi as E
        self.E = E
        self.c = E.connect(cfg)
        self.numbers = E.ensure_numbers(self.c, assign=False)
        self._root: dict[str, str] = {}

    def root(self, rid: str) -> str | None:
        if rid not in self._root:
            try:
                self._root[rid] = self.E.root_of(self.c, rid) if self.E.node(self.c, rid) else None
            except Exception:
                self._root[rid] = None
        return self._root[rid]

    def info(self, rid: str) -> dict | None:
        """{radice, gruppo, nome, specie, titolo} se la rilevazione e' (ancora) una persona o un veicolo."""
        root = self.root(rid)
        n = self.E.node(self.c, root) if root else None
        if not n or n["gruppo"] in NOT_SUBJECT:
            return None
        sp = n["specie"]
        if sp not in ("persona", "veicolo"):
            return None
        unrec = False
        if not n["gruppo"] and sp == "persona":
            rr = self.c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
            unrec = bool(rr and '"non_riconoscibile"' in (rr["dati"] or ""))
        return {"radice": root, "gruppo": n["gruppo"], "nome": n["nome"], "specie": sp,
                "titolo": self.E.display_name(n, self.numbers.get(root)) if n["gruppo"] else
                (t("Persona non riconoscibile") if unrec else
                 t("Persona non classificata") if sp == "persona" else t("Veicolo non classificato")),
                "identita": bool(n["gruppo"]) and self.E.is_identity(n)}


def _dropped(d: dict) -> bool:
    """Figura senza impronta rimasta FUORI dalla proprieta' (10/12, l'autore): non si puo' correlare a niente, non
    conta e non trattiene i file. DENTRO la proprieta' (o dove non si sa) invece resta nella giornata come «persona non
    riconoscibile» fino all'archiviazione: puo' servire come prova."""
    return bool(d.get("non_riconoscibile") and d.get("fuori_proprieta"))


def _unrecognised_inside(d: dict) -> bool:
    return bool(d.get("non_riconoscibile") and not d.get("fuori_proprieta")
                and (d.get("verdetto") == "PERSONA" or (d.get("accertamento") or {}).get("stato") == "persona"))


# --------------------------------------------------------------------------- estrazione
def _side_seq(polys, pts) -> list[str]:
    """Lato (dentro / fuori) di ogni punto dei piedi: fuori = fuori da ogni zona «dentro» (decisione dell'autore, 2/12:
    la proprieta' e' cio' che e' disegnato «dentro», tutto il resto e' fuori)."""
    import elementi as E
    out = []
    for x, y in pts:
        t = next((tp for tp, poly in polys if E._inside(x, y, poly)), None)
        out.append("dentro" if t == "dentro" else "fuori")
    return out


def _spread(pts) -> float:
    if len(pts) < 2:
        return 0.0
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return max(max(xs) - min(xs), max(ys) - min(ys))


def _subject_rows(cfg, ec, a: dt.datetime, b: dt.datetime) -> list:
    """Rilevazioni della giornata che possono essere persone o veicoli: eventi e figure della sorveglianza, eventi
    veicolo, presenze dell'indagine non doppioni di un evento. Niente eventi interi sostituiti dalle loro figure."""
    rows = []
    for r in ec.execute("""SELECT * FROM rilevazioni WHERE fonte IN ('sorveglianza','veicoli','indagine')
                           AND substr(inizio,1,19) >= ? AND substr(inizio,1,19) < ?""",
                        (a.isoformat(timespec="seconds"), b.isoformat(timespec="seconds"))):
        d = json.loads(r["dati"] or "{}")
        if d.get("sostituita_da") or d.get("doppione_di") or d.get("scartata_in_blocco") or _dropped(d):
            continue
        if r["fonte"] == "indagine":
            acc = (d.get("accertamento") or {}).get("stato")
            if acc == "non_persona":
                continue
        rows.append((r, d))
    return rows


def extract(cfg, day: dt.date) -> list[dict]:
    """Osservazioni della giornata (una per rilevazione di una persona o di un veicolo)."""
    import elementi as E
    a, b = period(cfg, day)
    who = Who(cfg)
    ec = who.c
    areas = E.areas_cfg(cfg)
    night = _night(cfg)
    out = []
    for r, d in _subject_rows(cfg, ec, a, b):
        info = who.info(r["id"])
        if not info:
            continue                    # non (piu') una persona o un veicolo, o non ancora classificata come tale
        if not info["gruppo"] and not _unrecognised_inside(d) \
                and not (r["fonte"] == "indagine" and (d.get("accertamento") or {}).get("stato") == "persona"):
            continue                    # solo classificate dall'utente o presenze accertate «persona» (mai le dubbie)
        t0, t1 = _ts(r["inizio"]), _ts(r["fine"]) or _ts(r["inizio"])
        if not t0:
            continue
        dur = max(0.0, (t1 - t0).total_seconds()) if t1 else 0.0
        polys = areas.get(r["camera"])
        pts = E._feet(r, d)
        sides = _side_seq(polys, pts) if polys and pts else []
        li, lf = (sides[0], sides[-1]) if sides else ("ignoto", "ignoto")
        figure = r["fonte"] == "sorveglianza" and (r["chiave"] or "").count(":") > 1
        if info["specie"] == "veicolo":
            es = d.get("esito")
            tipo = {"arrivo": "arriva", "partenza": "riparte", "passaggio": "passa_veicolo"}.get(es)
            if not tipo:
                continue                # manovra: nessun comportamento
        else:
            if not figure and li == "fuori" and "dentro" in sides and lf == "dentro":
                tipo = "entra"
            elif not figure and li == "dentro" and lf == "fuori":
                tipo = "esce"
            elif dur >= STOP_S and _spread(pts) <= STOP_SPREAD:
                tipo = "si_ferma"
            else:
                tipo = "passa"
        minute = t0.hour * 60 + t0.minute
        out.append({"giornata": day.isoformat(), "tipo": tipo, "soggetto": r["id"], "radice": info["radice"],
                    "specie": info["specie"], "_t0": t0, "_t1": t1 or t0, "_pri": PRIORITY.get(r["fonte"], 9) + figure,
                    "camera": r["camera"], "inizio": t0.isoformat(timespec="seconds"),
                    "fine": t1.isoformat(timespec="seconds") if t1 else None, "durata_s": round(dur, 1),
                    "minuto": minute, "settimana": t0.weekday(), "lato_inizio": li, "lato_fine": lf,
                    "notte": int(_in_night(minute, night)),
                    "dati": {"fonte": r["fonte"], "evento": r["evento"], "figura": figure,
                             "dentro": "dentro" in sides, "aree": bool(polys)},
                    "_r": r, "_d": d})
    return _merge(out, night)


PRIORITY = {"sorveglianza": 0, "veicoli": 0, "indagine": 2}   # quale rilevazione rappresenta l'episodio


def _merge(obs: list[dict], night) -> list[dict]:
    """Un solo comportamento per episodio: le rilevazioni della stessa identita' (anche su telecamere diverse) che si
    sovrappongono o distano meno di MERGE_GAP_S (evento e sua figura, presenza dell'indagine, chi resta a lungo nel
    campo visivo e compare in piu' eventi) diventano un'osservazione: dal primo lato all'ultimo, durata in vista dall'inizio
    alla fine, «si ferma» se una delle parti lo era. I veicoli restano uno per evento (arriva / riparte)."""
    out, groups = [], defaultdict(list)
    for o in obs:
        if o["specie"] == "veicolo":
            out.append(o)
        else:
            groups[o["radice"]].append(o)
    for xs in groups.values():
        xs.sort(key=lambda o: o["_t0"])
        cur = []
        for o in xs:
            if cur and (o["_t0"] - max(x["_t1"] for x in cur)).total_seconds() > MERGE_GAP_S:
                out.append(_episode(cur, night))
                cur = []
            cur.append(o)
        if cur:
            out.append(_episode(cur, night))
    return out


def _episode(xs: list[dict], night) -> dict:
    if len(xs) == 1:
        xs[0]["dati"]["soggetti"] = [xs[0]["soggetto"]]
        return xs[0]
    main = min(xs, key=lambda o: (o["_pri"], o["_t0"]))
    t0, t1 = min(o["_t0"] for o in xs), max(o["_t1"] for o in xs)
    sides = [o for o in xs if o["lato_inizio"] != "ignoto"]
    li = sides[0]["lato_inizio"] if sides else "ignoto"
    lf = max(sides, key=lambda o: o["_t1"])["lato_fine"] if sides else "ignoto"
    types = {o["tipo"] for o in xs}
    if li == "fuori" and lf == "dentro":
        tipo = "entra"
    elif li == "dentro" and lf == "fuori":
        tipo = "esce"
    elif "si_ferma" in types or ((t1 - t0).total_seconds() >= STOP_S and types <= {"passa", "si_ferma"}
                                 and len(xs) >= 3):
        tipo = "si_ferma"
    else:
        tipo = "passa"
    minute = t0.hour * 60 + t0.minute
    o = dict(main)
    o.update(tipo=tipo, inizio=t0.isoformat(timespec="seconds"), fine=t1.isoformat(timespec="seconds"),
             durata_s=round((t1 - t0).total_seconds(), 1), minuto=minute, settimana=t0.weekday(), lato_inizio=li,
             lato_fine=lf, notte=int(_in_night(minute, night)), _t0=t0, _t1=t1)
    o["dati"] = dict(main["dati"], soggetti=[x["soggetto"] for x in sorted(xs, key=lambda x: x["_t0"])],
                     parti=len(xs), dentro=any(x["dati"].get("dentro") for x in xs),
                     telecamere=sorted({x["camera"] for x in xs}))
    o["_parts"] = xs
    return o


def _proof_of(cfg, r, d) -> dict | None:
    """Prova proposta per una rilevazione: lo spezzone (evento, veicolo, o spezzone dell'indagine con il tratto) e la
    foto, se sono ancora sul disco."""
    import elementi as E
    video, photo, da, a = r["video"], r["foto"], None, None
    if r["fonte"] == "indagine" and d.get("spezzone"):
        ev = _ts(r["inizio"])
        f = Path(r["foto"] or "").parent.parent / f"{d['spezzone']}.mp4" if r["foto"] else None
        if f and f.exists():
            video = str(f)
            s0 = r["video_secondo"] or 0.0
            dur = ((_ts(r["fine"]) or ev) - ev).total_seconds() if ev else 0.0
            da, a = max(0.0, s0 - KEEP_MARGIN_S), s0 + dur + KEEP_MARGIN_S
    if not (video and Path(video).exists()):
        video = None
    if not (photo and Path(photo).exists()):
        photo = None
    if not video and not photo:
        return None
    return {"sorgente": video or photo, "foto_sorgente": photo, "da": da, "a": a}


def _signature(rows: list[dict]) -> str:
    h = hashlib.sha1()
    for o in sorted(rows, key=lambda o: o["soggetto"]):
        h.update(f"{o['soggetto']}|{o['tipo']}|{','.join(o['dati'].get('soggetti') or [])}|".encode())
    return h.hexdigest()[:16]


def _day_signature(cfg, day: dt.date) -> str:
    return _signature(extract(cfg, day))


def analyze_day(cfg, day: dt.date, c=None, rerun: bool = False) -> dict:
    """Estrae e salva le osservazioni della giornata e le prove proposte; le scelte gia' fatte restano."""
    c = c or connect(cfg)
    obs = extract(cfg, day)
    g = day.isoformat()
    old = c.execute("SELECT * FROM analisi WHERE giornata=?", (g,)).fetchone()
    archived = bool(old and old["stato"] == "archiviata")
    c.execute("BEGIN IMMEDIATE")
    try:
        c.execute("DELETE FROM osservazioni WHERE giornata=?", (g,))
        for i, o in enumerate(sorted(obs, key=lambda o: (o["inizio"], o["soggetto"]))):
            oid = "O-" + hashlib.sha1(f"{g}|{o['soggetto']}|{o['tipo']}".encode()).hexdigest()[:12]
            c.execute("INSERT OR REPLACE INTO osservazioni VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (oid, g, o["tipo"], o["soggetto"], o["specie"], o["camera"], o["inizio"], o["fine"],
                       o["durata_s"], o["minuto"], o["settimana"], o["lato_inizio"], o["lato_fine"], o["notte"],
                       json.dumps(o["dati"], ensure_ascii=False)))
        if not archived:
            # prove proposte: una per file (piu' figure della stessa scena = una prova); le «tenute» restano
            props: dict[tuple, dict] = {}
            for o in obs:
                for part in o.get("_parts") or [o]:
                    p = _proof_of(cfg, part["_r"], part["_d"])
                    if not p:
                        continue
                    k = (p["sorgente"], p["da"])
                    props.setdefault(k, {**p, "soggetti": []})["soggetti"].append(part["soggetto"])
            keep = {(r["sorgente"], r["da"]) for r in c.execute(
                "SELECT sorgente, da FROM prove WHERE giornata=? AND scelta='tenuta'", (g,))}
            c.execute("DELETE FROM prove WHERE giornata=? AND scelta='proposta'", (g,))
            for k, p in props.items():
                if k in keep:
                    continue
                pid = "P-" + hashlib.sha1(f"{g}|{p['sorgente']}|{p['da']}".encode()).hexdigest()[:12]
                c.execute("""INSERT OR REPLACE INTO prove (id, giornata, sorgente, foto_sorgente, da, a, soggetti,
                             scelta, creato) VALUES (?,?,?,?,?,?,?,?,?)""",
                          (pid, g, p["sorgente"], p["foto_sorgente"], p["da"], p["a"], json.dumps(p["soggetti"]),
                           "proposta", now()))
        sig = _signature(obs)
        c.execute("""INSERT INTO analisi (giornata, eseguita_il, stato, firma, riepilogo) VALUES (?,?,?,?,?)
                     ON CONFLICT(giornata) DO UPDATE SET firma=excluded.firma, riepilogo=excluded.riepilogo,
                     eseguita_il=CASE WHEN ? THEN analisi.eseguita_il ELSE excluded.eseguita_il END""",
                  (g, now(), "archiviata" if archived else "da_archiviare", sig,
                   json.dumps({"osservazioni": len(obs), "per_tipo": Counter(o["tipo"] for o in obs)}), int(rerun)))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    log.info("comportamenti: giornata %s %s (%d osservazioni)", g, "rifatta" if rerun else "analizzata", len(obs))
    return {"giornata": g, "osservazioni": len(obs)}


# --------------------------------------------------------------------------- quando parte
def _start_day(c) -> dt.date | None:
    v = get_state(c, "prima_giornata")
    return dt.date.fromisoformat(v) if v else None


def blocking(cfg, day: dt.date) -> list[dict]:
    """Eventi con persone o veicoli della giornata ancora da classificare (con i file sul disco): bloccano l'analisi.
    Non bloccano: presenze dell'indagine, animali, oggetti, disturbi, immagini da verificare, immagini senza file."""
    import elementi as E
    a, b = period(cfg, day)
    ec = E.connect(cfg)
    out = []
    for r in ec.execute("""SELECT * FROM rilevazioni WHERE da_classificare=1 AND fonte IN ('sorveglianza','veicoli')
                           AND substr(inizio,1,19) >= ? AND substr(inizio,1,19) < ?""",
                        (a.isoformat(timespec="seconds"), b.isoformat(timespec="seconds"))):
        d = json.loads(r["dati"] or "{}")
        if d.get("sostituita_da") or d.get("scartata_in_blocco"):
            continue
        n = E.node(ec, E.root_of(ec, r["id"]))
        if n and n["gruppo"]:
            continue
        sp = n["specie"] if n else None
        if E.presentable(ec, r, d) == "no":
            continue                    # non arrivera' mai in «Da classificare»: non blocca (regola unica, 10/12)
        if not any(f and Path(f).exists() for f in (r["foto"], r["video"])):
            continue                    # file cancellati: non si puo' classificare, non blocca
        out.append({"id": r["id"], "evento": r["evento"], "camera": r["camera"], "inizio": r["inizio"],
                    "specie": sp or "persona", "foto": r["foto"]})
    return out


def _archive_done(cfg, day: dt.date) -> bool:
    """Analisi del mattino dell'archivio fatta per la giornata (elementi.daily gira il giorno dopo, dopo la lettura del
    mattino) e figure della giornata separate."""
    import elementi as E
    try:
        st = json.loads((E.db_path(cfg).parent / "stato_giornaliera.json").read_text())
        if (st.get("ultima") or "") < (day + dt.timedelta(days=1)).isoformat():
            return False
    except Exception:
        return False
    try:
        # separazione delle figure ancora da fare per la giornata: si aspetta al massimo un giorno e mezzo dalla fine
        # della giornata (gira solo col riconoscimento acceso: con le telecamere spente non deve bloccare per sempre)
        import elementi_figure
        a, b = period(cfg, day)
        if dt.datetime.now() - b < dt.timedelta(hours=36):
            ec = E.connect(cfg)
            for r in elementi_figure.pending(ec, days=40):
                t = _ts(r["inizio"])
                if t and a <= t < b:
                    return False
    except Exception as e:
        log.warning("comportamenti: separazione delle figure non controllata: %s", e)
    return True


def status(cfg) -> dict:
    """Stato per l'app: giornate analizzate, in attesa (con cosa manca), da archiviare."""
    c = connect(cfg)
    first = _start_day(c)
    today = giornata_of(cfg, dt.datetime.now())
    done = {r["giornata"]: dict(r) for r in c.execute("SELECT * FROM analisi")}
    waiting = []
    if first:
        d = first
        while d < today:
            if d.isoformat() not in done:
                blk = blocking(cfg, d)
                waiting.append({"giornata": d.isoformat(), "classificazioni": blk,
                                "motivo": "classificazioni" if blk else
                                ("archivio" if not _archive_done(cfg, d) else "pronta")})
            d += dt.timedelta(days=1)
    to_archive = [{"giornata": g, "eseguita_il": v["eseguita_il"],
                   **json.loads(v["riepilogo"] or "{}")}
                  for g, v in sorted(done.items(), reverse=True) if v["stato"] == "da_archiviare"]
    last = max((g for g in done), default=None)
    return {"prima_giornata": first.isoformat() if first else None, "ultima_analizzata": last,
            "in_attesa": waiting, "da_archiviare": to_archive,
            "archiviate": sum(1 for v in done.values() if v["stato"] == "archiviata")}


def run_if_due(cfg) -> list[dict]:
    """Analizza in ordine le giornate pronte (dalla prima dopo l'installazione a ieri); si ferma alla prima che
    aspetta classificazioni. Ri-estrae le giornate gia' analizzate degli ultimi RERUN_DAYS se le classificazioni sono
    cambiate (correzioni tardive)."""
    if not _lock.acquire(blocking=False):
        return []
    try:
        c = connect(cfg)
        first = _start_day(c)
        if not first:
            return []
        today = giornata_of(cfg, dt.datetime.now())
        done = {r["giornata"]: r["firma"] for r in c.execute("SELECT giornata, firma FROM analisi")}
        out = []
        d = first
        while d < today:
            g = d.isoformat()
            if g not in done:
                if not _archive_done(cfg, d) or blocking(cfg, d):
                    break
                out.append(analyze_day(cfg, d, c))
            elif (today - d).days <= RERUN_DAYS and _day_signature(cfg, d) != done[g]:
                out.append(analyze_day(cfg, d, c, rerun=True))
            d += dt.timedelta(days=1)
        return out
    finally:
        _lock.release()


# --------------------------------------------------------------------------- abitudini e contesto
def _history(c, who: Who, before: str | None = None) -> list[dict]:
    """Osservazioni con l'identita' attuale (solo persone e veicoli), opzionalmente prima di una giornata."""
    q = "SELECT * FROM osservazioni" + (" WHERE giornata < ?" if before else "") + " ORDER BY inizio"
    out = []
    for r in c.execute(q, (before,) if before else ()):
        info = who.info(r["soggetto"])
        if not info:
            continue
        o = dict(r)
        o["chi"] = info
        out.append(o)
    return out


def _key(o) -> tuple:
    return (o["chi"]["radice"], o["tipo"])


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    if not xs:
        return 0.0
    k = (len(xs) - 1) * q
    i = int(k)
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (k - i)


def _fmt_min(m: float) -> str:
    m = int(round(m)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _stays(hist: list[dict]) -> dict[str, list[dict]]:
    """Permanenze per identita': dall'entrata (persona «entra» / veicolo «arriva») all'uscita successiva (persona
    «esce» / veicolo «riparte») entro PAIR_MAX_H ore."""
    by: dict[str, list] = defaultdict(list)
    for o in hist:
        by[o["chi"]["radice"]].append(o)
    out: dict[str, list] = {}
    for root, xs in by.items():
        xs.sort(key=lambda o: o["inizio"])
        res, open_ = [], None
        for o in xs:
            if o["tipo"] in ("entra", "arriva"):
                open_ = o
            elif o["tipo"] in ("esce", "riparte") and open_:
                t0, t1 = _ts(open_["inizio"]), _ts(o["fine"] or o["inizio"])
                if t0 and t1 and timedelta_ok(t0, t1):
                    res.append({"da": open_, "a": o, "minuti": (t1 - t0).total_seconds() / 60})
                open_ = None
        if res:
            out[root] = res
    return out


def timedelta_ok(t0, t1) -> bool:
    return dt.timedelta(0) <= t1 - t0 <= dt.timedelta(hours=PAIR_MAX_H)


def _clusters(xs: list[dict]) -> list[list[dict]]:
    """Gruppi di osservazioni per ora del giorno: si separa dove fra due orari consecutivi ci sono piu' di GAP_MIN
    minuti (es. «la mattina» e «la sera» diventano due abitudini)."""
    xs = sorted(xs, key=lambda o: o["minuto"])
    out, cur = [], []
    for o in xs:
        if cur and o["minuto"] - cur[-1]["minuto"] > GAP_MIN:
            out.append(cur)
            cur = []
        cur.append(o)
    if cur:
        out.append(cur)
    return out


def _weekdays(days: list[str], covered: dict[int, set]) -> list[int]:
    """Giorni della settimana ricorrenti, contati SOLO sui giorni con dati (telecamere accese): un giorno vale se
    l'identita' c'e' in almeno meta' delle sue giornate osservate (e almeno 2), e altri due giorni della settimana con
    almeno 2 giornate osservate la vedono al massimo una volta su cinque. Altrimenti nessuna indicazione."""
    seen: dict[int, set] = defaultdict(set)
    for g in days:
        seen[dt.date.fromisoformat(g).weekday()].add(g)
    yes = [w for w in range(7) if len(seen[w]) >= WEEKDAY_MIN and len(covered.get(w, ())) >= 2
           and len(seen[w]) / len(covered[w]) >= 0.5]
    no = [w for w in range(7) if w not in yes and len(covered.get(w, ())) >= 2
          and len(seen[w]) / len(covered[w]) <= 0.2]
    if sum(len(v) for v in covered.values()) < WEEKDAY_DAYS:
        return []                    # troppo pochi giorni osservati per dire «il martedi'»
    return sorted(yes) if yes and len(no) >= 2 else []


def habits(hist: list[dict], ref: dt.date | None = None) -> dict[tuple, list[dict]]:
    """(radice, tipo) -> abitudini o ricorrenze, una per fascia oraria: volte, giornate (su quelle osservate), fascia
    (10°-90° percentile, almeno BAND_MIN minuti), giorni della settimana ricorrenti, prima / ultima, stato."""
    by: dict[tuple, list] = defaultdict(list)
    covered: dict[int, set] = defaultdict(set)
    for o in hist:
        by[_key(o)].append(o)
        covered[dt.date.fromisoformat(o["giornata"]).weekday()].add(o["giornata"])   # giorno della giornata
    n_cov = len({g for v in covered.values() for g in v})
    out: dict[tuple, list] = {}
    ref = ref or dt.date.today()
    for k, allx in by.items():
        res = []
        for xs in _clusters(allx):
            days = sorted({o["giornata"] for o in xs})
            mins = [o["minuto"] for o in xs]
            lo, hi = _pct(mins, 0.1), _pct(mins, 0.9)
            if hi - lo < BAND_MIN:
                mid = (lo + hi) / 2
                lo, hi = mid - BAND_MIN / 2, mid + BAND_MIN / 2
            habit = len(xs) >= HABIT_MIN and len(days) >= HABIT_DAYS
            last = days[-1]
            res.append({"radice": k[0], "tipo": k[1], "chi": xs[-1]["chi"], "volte": len(xs), "giornate": days,
                        "osservate": n_cov, "fascia": [lo, hi], "settimana": _weekdays(days, covered),
                        "prima": days[0], "ultima": last, "abitudine": habit,
                        "interrotta": habit and (ref - dt.date.fromisoformat(last)).days > STALE_DAYS,
                        "notte": sum(o["notte"] for o in xs),
                        "telecamere": Counter(o["camera"] for o in xs).most_common()})
        out[k] = res
    return out


def _habit_text(h: dict) -> str:
    per_day = h["volte"] / max(1, len(h["giornate"]))
    da, a = _fmt_min(h["fascia"][0]), _fmt_min(h["fascia"][1])
    if h["settimana"]:
        gg = ", ".join(_weekday(w) for w in h["settimana"])
        base = t("più volte al giorno tra {da} e {a} il {giorni}", da=da, a=a, giorni=gg) if per_day >= 2.5 \
            else t("di solito tra {da} e {a} il {giorni}", da=da, a=a, giorni=gg)
    else:
        base = t("più volte al giorno tra {da} e {a}", da=da, a=a) if per_day >= 2.5 \
            else t("di solito tra {da} e {a}", da=da, a=a)
    ng = len(h["giornate"])
    days = t("{n} giornata", n=ng) if ng == 1 else t("{n} giornate", n=ng)
    times = t("{n} volta", n=h["volte"]) if h["volte"] == 1 else t("{n} volte", n=h["volte"])
    return t("{abitudine} ({giornate} su {osservate} osservate, {volte})", abitudine=base, giornate=days,
             osservate=h["osservate"], volte=times)


def context(o: dict, hab: dict[tuple, list]) -> dict:
    """Contesto di un'osservazione rispetto allo storico PRECEDENTE: nell'abitudine / fuori abitudine / gia' visto /
    nuovo."""
    hs = hab.get(_key(o)) or []
    if not hs:
        return {"esito": "nuovo", "testo": t("Prima volta")}
    real = [h for h in hs if h["abitudine"]]
    wd = dt.date.fromisoformat(o["giornata"]).weekday()         # giorno della giornata (dall'alba all'alba)
    for h in real:
        lo, hi = h["fascia"]
        if lo - BAND_MIN <= o["minuto"] <= hi + BAND_MIN and (not h["settimana"] or wd in h["settimana"]):
            return {"esito": "abitudine", "testo": t("Come al solito: {abitudine}", abitudine=_habit_text(h))}
    if real:
        near = min(real, key=lambda h: min(abs(o["minuto"] - h["fascia"][0]), abs(o["minuto"] - h["fascia"][1])))
        lo, hi = near["fascia"]
        why = t("di {giorno}", giorno=_weekday(wd)) if lo - BAND_MIN <= o["minuto"] <= hi + BAND_MIN else t("a un'ora diversa")
        return {"esito": "fuori_abitudine",
                "testo": t("Fuori dal solito ({perche}): {abitudine}", perche=why, abitudine=_habit_text(near))}
    days = sorted({g for h in hs for g in h["giornate"]})
    n = sum(h["volte"] for h in hs)
    gs = [dt.date.fromisoformat(x).strftime("%-d/%-m") for x in days[-5:]]
    return {"esito": "gia_visto", "testo": t("Già visto {n} volte: {giorni}", n=n, giorni=", ".join(gs))}


# --------------------------------------------------------------------------- viste per l'app
def _obs_view(o: dict, ctx: dict, stays: dict) -> dict:
    v = {k: o[k] for k in ("id", "giornata", "tipo", "soggetto", "specie", "camera", "inizio", "fine", "durata_s",
                           "lato_inizio", "lato_fine", "notte")}
    v["titolo_tipo"] = _type_title(o["tipo"])
    d = json.loads(o["dati"] or "{}") if isinstance(o.get("dati"), str) else (o.get("dati") or {})
    v["soggetti"] = d.get("soggetti") or [o["soggetto"]]
    v["parti"] = d.get("parti") or 1
    v["telecamere"] = d.get("telecamere") or [o["camera"]]
    v["chi"] = o["chi"]
    v["contesto"] = ctx
    for s in stays.get(o["chi"]["radice"], []):
        if s["da"]["id"] == o["id"] or s["a"]["id"] == o["id"]:
            v["permanenza_min"] = round(s["minuti"])
    return v


def kept_proofs(c, who: Who) -> dict[str, list[dict]]:
    """Prove tenute per identita' (radice attuale dei loro soggetti)."""
    out: dict[str, list] = defaultdict(list)
    for p in c.execute("SELECT * FROM prove WHERE scelta='tenuta' AND file IS NOT NULL ORDER BY giornata"):
        if not Path(p["file"]).exists():
            continue
        roots = {who.root(s) for s in json.loads(p["soggetti"] or "[]")} - {None}
        for r in roots:
            out[r].append({"id": p["id"], "giornata": p["giornata"], "file": p["file"], "foto": p["foto"]})
    return out


def day_view(cfg, day: str) -> dict:
    """Comportamenti di una giornata analizzata, con il contesto sullo storico precedente e le prove proposte."""
    c = connect(cfg)
    who = Who(cfg)
    a = c.execute("SELECT * FROM analisi WHERE giornata=?", (day,)).fetchone()
    if not a:
        return {"giornata": day, "trovata": False}
    before = _history(c, who, before=day)
    hab = habits(before, dt.date.fromisoformat(day))
    allh = _history(c, who)
    stays = _stays(allh)
    obs = [o for o in allh if o["giornata"] == day]
    views = [_obs_view(o, context(o, hab), stays) for o in obs]
    order = {"fuori_abitudine": 0, "nuovo": 1, "gia_visto": 2, "abitudine": 3}
    views.sort(key=lambda v: (order[v["contesto"]["esito"]], v["inizio"]))
    kept = kept_proofs(c, who)
    proofs = []
    for p in c.execute("SELECT * FROM prove WHERE giornata=? ORDER BY sorgente, da", (day,)):
        subj = json.loads(p["soggetti"] or "[]")
        avail = p["scelta"] == "tenuta" or Path(p["sorgente"]).exists()
        proofs.append({"id": p["id"], "sorgente": p["sorgente"], "foto": p["foto_sorgente"] if p["scelta"] != "tenuta"
                       else p["foto"], "da": p["da"], "a": p["a"], "soggetti": subj, "scelta": p["scelta"],
                       "file": p["file"], "disponibile": avail,
                       "osservazioni": [v["id"] for v in views if set(v["soggetti"]) & set(subj)]})
    for v in views:
        v["prove_tenute"] = kept.get(v["chi"]["radice"], [])[-5:]
    return {"giornata": day, "trovata": True, "stato": a["stato"], "eseguita_il": a["eseguita_il"],
            "archiviata_il": a["archiviata_il"], "osservazioni": views, "prove": proofs}


def overview(cfg) -> dict:
    """Quadro: per ogni identita' le abitudini e le ricorrenze su tutto lo storico, la permanenza tipica, le prove
    tenute."""
    c = connect(cfg)
    who = Who(cfg)
    hist = _history(c, who)
    hab = habits(hist)
    stays = _stays(hist)
    kept = kept_proofs(c, who)
    by: dict[str, dict] = {}
    for (root, tipo), h in ((k, h) for k, hs in hab.items() for h in hs):
        e = by.setdefault(root, {"radice": root, "chi": h["chi"], "abitudini": [], "ricorrenze": [], "volte": 0,
                                 "ultima": h["ultima"]})
        e["volte"] += h["volte"]
        e["ultima"] = max(e["ultima"], h["ultima"])
        row = {"tipo": tipo, "titolo_tipo": _type_title(tipo), "volte": h["volte"],
               "giornate": h["giornate"], "fascia": [_fmt_min(h["fascia"][0]), _fmt_min(h["fascia"][1])],
               "settimana": [_weekday(w) for w in h["settimana"]], "prima": h["prima"], "ultima": h["ultima"],
               "interrotta": h["interrotta"], "notte": h["notte"], "testo": _habit_text(h),
               "telecamere": [x[0] for x in h["telecamere"]]}
        (e["abitudini"] if h["abitudine"] else e["ricorrenze"]).append(row)
    for root, ss in stays.items():
        if root in by and len(ss) >= 1:
            mins = [s["minuti"] for s in ss]
            by[root]["permanenza"] = {"volte": len(mins), "mediana_min": round(_pct(mins, 0.5)),
                                      "da_min": round(_pct(mins, 0.1)), "a_min": round(_pct(mins, 0.9))}
    for root, e in by.items():
        e["prove"] = kept.get(root, [])
    items = sorted(by.values(), key=lambda e: (e["chi"]["specie"] != "persona", e["chi"]["gruppo"] or "z",
                                               -len(e["abitudini"]), -e["volte"]))
    return {"identita": items, "osservazioni": len(hist)}


def profile_habits(cfg, root: str) -> list[dict]:
    """Abitudini di un'identita' (riquadro «Profilo» della scheda di persone e veicoli)."""
    for e in overview(cfg)["identita"]:
        if e["radice"] == root:
            return e["abitudini"] + [dict(r, ricorrenza=True) for r in e["ricorrenze"]]
    return []


def find_identity(cfg, what: str) -> dict:
    """Identita' da un id (A-/R-) o da un nome (anche parziale, senza maiuscole). {radice} o {candidati} o {errore}."""
    who = Who(cfg)
    w = (what or "").strip()
    if re.match(r"^[AR]-[0-9a-f]+$", w):
        info = who.info(w)
        return {"radice": info["radice"], "chi": info} if info else \
            {"errore": t("{id}: non e' una persona o un veicolo", id=w)}
    rows = who.c.execute("SELECT id FROM nodi WHERE padre IS NULL AND nome IS NOT NULL AND lower(nome) LIKE ?",
                         (f"%{w.lower()}%",)).fetchall()
    found = [who.info(r["id"]) for r in rows]
    found = [f for f in found if f]
    exact = [f for f in found if (f["nome"] or "").lower() == w.lower()]
    if len(exact) == 1 or len(found) == 1:
        f = (exact or found)[0]
        return {"radice": f["radice"], "chi": f}
    if not found:
        return {"errore": t("nessuna persona o veicolo con il nome «{nome}»", nome=w)}
    return {"candidati": [{"id": f["radice"], "titolo": f["titolo"], "gruppo": f["gruppo"]} for f in found]}


def identity_view(cfg, what: str, dal: str | None = None, al: str | None = None) -> dict:
    """Tutti gli episodi di una persona o di un veicolo con il contesto (come al solito / fuori dal solito / gia' visto /
    nuovo), calcolato come nell'analisi di ogni giornata (storico PRECEDENTE). Riepiloghi pronti per i grafici; elenco
    completo solo degli episodi non abituali (quelli abituali sono contati)."""
    f = find_identity(cfg, what)
    if "radice" not in f:
        return f
    root = f["radice"]
    c = connect(cfg)
    who = Who(cfg)
    allh = _history(c, who)
    mine = [o for o in allh if o["chi"]["radice"] == root and (not dal or o["giornata"] >= dal)
            and (not al or o["giornata"] <= al)]
    stays = _stays(allh)
    hab_by_day: dict[str, dict] = {}
    views = []
    for o in mine:
        g = o["giornata"]
        if g not in hab_by_day:
            hab_by_day[g] = habits([x for x in allh if x["giornata"] < g], dt.date.fromisoformat(g))
        ctx = context(o, hab_by_day[g])
        v = _obs_view(o, ctx, stays)
        views.append({"id": v["id"], "giornata": g, "tipo": v["titolo_tipo"], "inizio": v["inizio"][:19],
                      "fine": (v["fine"] or "")[:19], "durata_s": v["durata_s"], "telecamere": v["telecamere"],
                      "notte": v["notte"], "permanenza_min": v.get("permanenza_min"),
                      "esito": ctx["esito"], "perche": ctx["testo"]})
    esiti = Counter(v["esito"] for v in views)
    per_day: dict[str, Counter] = defaultdict(Counter)
    per_hour: dict[int, Counter] = defaultdict(Counter)
    for v in views:
        per_day[v["giornata"]][v["esito"]] += 1
        per_hour[int(v["inizio"][11:13])][v["esito"]] += 1
    keys = ["abitudine", "fuori_abitudine", "gia_visto", "nuovo"]
    unusual = [v for v in views if v["esito"] != "abitudine"]
    out = {"chi": f["chi"], "periodo": [views[0]["giornata"], views[-1]["giornata"]] if views else None,
           "episodi": len(views), "per_esito": {k: esiti.get(k, 0) for k in keys},
           "spiegazione_esiti": {"abitudine": "come al solito (dentro un'abitudine gia' vista prima di quel giorno)",
                                 "fuori_abitudine": "fuori dal solito: ha abitudini, ma questo episodio non ci rientra "
                                                    "(ora o giorno diversi)",
                                 "gia_visto": "visto altre volte, senza un'abitudine ancora formata",
                                 "nuovo": "prima volta per questo tipo di comportamento"},
           "per_giornata": [{"giornata": g, **{k: per_day[g].get(k, 0) for k in keys}} for g in sorted(per_day)],
           "per_ora": [{"ora": h, **{k: per_hour[h].get(k, 0) for k in keys}} for h in sorted(per_hour)],
           "abitudini": profile_habits(cfg, root),
           "episodi_non_abituali": unusual[-60:]}
    if len(unusual) > 60:
        out["nota"] = f"mostrati gli ultimi 60 episodi non abituali su {len(unusual)}: restringi con dal/al"
    return out


def group_view(cfg, gruppo: str, dal: str | None = None, al: str | None = None, specie: str | None = None) -> dict:
    """Abitudini di un GRUPPO in un periodo con una chiamata (5/12, assistente: «le abitudini dei vicini nell'ultima
    settimana» prima voleva una chiamata per identita'): una riga per identita' con episodi, esiti, conteggi per ora e
    abitudini. Contesto di ogni episodio come nell'analisi di ogni giornata (storico precedente)."""
    c = connect(cfg)
    who = Who(cfg)
    allh = _history(c, who)
    mine = [o for o in allh if o["chi"].get("gruppo") == gruppo and (not dal or o["giornata"] >= dal)
            and (not al or o["giornata"] <= al) and (not specie or o["chi"].get("specie") == specie)]
    hab_by_day: dict[str, dict] = {}
    per: dict[str, dict] = {}
    keys = ["abitudine", "fuori_abitudine", "gia_visto", "nuovo"]
    for o in mine:
        g = o["giornata"]
        if g not in hab_by_day:
            hab_by_day[g] = habits([x for x in allh if x["giornata"] < g], dt.date.fromisoformat(g))
        ctx = context(o, hab_by_day[g])
        r = o["chi"]["radice"]
        e = per.setdefault(r, {"radice": r, "chi": o["chi"].get("titolo"), "identita": o["chi"].get("identita"),
                               "episodi": 0, "per_esito": Counter(), "per_ora": Counter(), "giornate": set()})
        e["episodi"] += 1
        e["per_esito"][ctx["esito"]] += 1
        e["per_ora"][int(str(o.get("inizio") or "")[11:13] or 0)] += 1
        e["giornate"].add(g)
    rows = sorted(per.values(), key=lambda e: -e["episodi"])
    out = []
    for e in rows[:40]:
        out.append({"radice": e["radice"], "chi": e["chi"], "episodi": e["episodi"], "giornate": len(e["giornate"]),
                    "per_esito": {k: e["per_esito"].get(k, 0) for k in keys},
                    "per_ora": {str(h): n for h, n in sorted(e["per_ora"].items())},
                    "abitudini": [{k: h.get(k) for k in ("tipo", "fascia", "volte", "testo", "interrotta")}
                                  for h in (profile_habits(cfg, e["radice"]) or [])] if e["identita"] else None})
    res = {"gruppo": gruppo, "periodo": [dal, al], "identita": len(rows), "righe": out}
    if len(rows) > 40:
        res["nota"] = f"mostrate le 40 identita' con piu' episodi su {len(rows)}"
    return res


# --------------------------------------------------------------------------- file trattenuti
def day_open(cfg, inizio: str | None) -> bool:
    """La giornata dell'istante e' dalla prima giornata dell'analisi in poi e non e' ancora archiviata."""
    t = _ts(inizio)
    if not t:
        return False
    c = connect(cfg)
    first = _start_day(c)
    g = giornata_of(cfg, t)
    if not first or g < first:
        return False
    r = c.execute("SELECT stato FROM analisi WHERE giornata=?", (g.isoformat(),)).fetchone()
    return not r or r["stato"] != "archiviata"


def mark_synced(cfg) -> None:
    """Ultimo giro riuscito dell'archivio (la rotazione non cancella giornate che l'archivio non ha ancora visto)."""
    set_state(connect(cfg), "ultimo_sync", now())


def last_synced(cfg) -> dt.datetime | None:
    try:
        return _ts(get_state(connect(cfg), "ultimo_sync"))
    except Exception:
        return None


def _stem(p: str) -> str:
    """Nome di base di un file di evento senza estensione ne' esito (foto, spezzone e dettaglio hanno lo stesso)."""
    s = Path(p).stem
    changed = True
    while changed:                     # dettaglio: «…_PERSONA_NON_INQUADRATO»
        changed = False
        for suf in ("_NON_INQUADRATO", "_NON_CONFERMATO", "_PERSONA"):
            if s.endswith(suf):
                s, changed = s[: -len(suf)], True
    return s


def trattenuti(cfg) -> dict:
    """File che la rotazione NON deve cancellare, con il motivo. {"file": {percorso: [motivi]}, "nomi": {nome di
    base: [motivi]}, "cartelle": {cartella di una presenza: [motivi]}}. Solleva un'eccezione se l'archivio non si
    legge: chi ruota NON deve cancellare niente in quel caso."""
    import elementi as E
    ec = E.connect(cfg)
    c = connect(cfg)
    files: dict[str, list] = defaultdict(list)
    stems: dict[str, list] = defaultdict(list)
    dirs: dict[str, list] = defaultdict(list)

    def hold(r, d, why):
        for f in (r["foto"], r["video"]):
            if f:
                files[f].append(why)
                if r["fonte"] in ("sorveglianza", "veicoli"):
                    stems[_stem(f)].append(why)
        for f in json.loads(r["ritagli"] or "null") or []:
            files[f].append(why)
        if r["fonte"] == "indagine" and r["foto"]:
            pdir = Path(r["foto"]).parent
            dirs[str(pdir)].append(why)
            if d.get("spezzone"):
                files[str(pdir.parent / f"{d['spezzone']}.mp4")].append(why)
    # 1. classificazioni in sospeso (anche le immagini messe dal sistema da verificare)
    for r in ec.execute("SELECT * FROM rilevazioni WHERE da_classificare=1"):
        d = json.loads(r["dati"] or "{}")
        if d.get("scartata_in_blocco"):
            continue
        n = E.node(ec, E.root_of(ec, r["id"]))
        if n and n["gruppo"]:
            continue
        if E.presentable(ec, r, d) == "no":
            continue                    # non si presentera' mai: non trattiene i file per la classificazione
        hold(r, d, {"motivo": "classificazione", "rilevazione": r["id"], "evento": r["evento"],
                    "fonte": r["fonte"]})
    # 10/12 (l'autore): cio' che il sistema assegna da solo a un'identita' NON aspetta l'utente: l'assegnazione e'
    # automatica proprio perche' molto sicura, quindi non trattiene i file e non mette etichette in Eventi. Chi vuole
    # controllare trova quelle immagini nella pagina dell'identita' (resta la miniatura: elementi.attach_thumbnails)
    # 2. giornate non ancora analizzate: persone e veicoli (anche gia' classificati)
    first = _start_day(c)
    done = {r["giornata"] for r in c.execute("SELECT giornata FROM analisi")}
    if first:
        a0 = period(cfg, first)[0]
        who = Who(cfg)
        for r in ec.execute("""SELECT * FROM rilevazioni WHERE fonte IN ('sorveglianza','veicoli','indagine')
                               AND substr(inizio,1,19) >= ?""", (a0.isoformat(timespec="seconds"),)):
            t = _ts(r["inizio"])
            if not t:
                continue
            g = giornata_of(cfg, t).isoformat()
            if g in done:
                continue
            d = json.loads(r["dati"] or "{}")
            if d.get("scartata_in_blocco") or _dropped(d) \
                    or (d.get("accertamento") or {}).get("stato") == "non_persona":
                continue
            root = who.root(r["id"])
            n = E.node(ec, root) if root else None
            if n and n["gruppo"] in NOT_SUBJECT:
                continue
            if r["fonte"] == "indagine" and not (n and n["gruppo"]) \
                    and (d.get("accertamento") or {}).get("stato") not in ("persona", None):
                continue                # presenza dubbia: la trattiene solo la classificazione in sospeso
            hold(r, d, {"motivo": "giornata", "giornata": g, "evento": r["evento"]})
    # 3. analisi non ancora archiviate: le prove proposte
    for p in c.execute("""SELECT p.* FROM prove p JOIN analisi a ON a.giornata=p.giornata
                          WHERE a.stato='da_archiviare' AND p.scelta='proposta'"""):
        why = {"motivo": "analisi", "giornata": p["giornata"]}
        for f in (p["sorgente"], p["foto_sorgente"]):
            if f:
                files[f].append(why)
                stems[_stem(f)].append(why)
                if "/indagine/prove/" in f:
                    pass
    return {"file": dict(files), "nomi": dict(stems), "cartelle": dict(dirs)}


def is_held(path: Path, held: dict) -> bool:
    p = str(path)
    if p in held["file"] or _stem(p) in held["nomi"]:
        return True
    return any(p == k or p.startswith(k + "/") for k in held["cartelle"])


def held_reasons(path: str, held: dict) -> list:
    out = list(held["file"].get(path, [])) + list(held["nomi"].get(_stem(path), []))
    for k, v in held["cartelle"].items():
        if path == k or path.startswith(k + "/"):
            out += v
    seen, res = set(), []
    for x in out:
        k = json.dumps(x, sort_keys=True)
        if k not in seen:
            seen.add(k)
            res.append(x)
    return res


# --------------------------------------------------------------------------- archiviazione
def _sha(f: Path) -> str:
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _copy_clip(src: Path, dst: Path, da: float | None, a: float | None) -> None:
    """Copia lo spezzone (tutto, o il tratto [da, a] senza ricomprimere)."""
    tmp = dst.with_name("." + dst.name + ".part")
    if da is None and a is None:
        shutil.copy2(src, tmp)
    else:
        cmd = [percorsi.ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{da or 0:.2f}", "-i",
               str(src)]
        if a is not None:
            cmd += ["-t", f"{max(0.5, a - (da or 0)):.2f}"]
        cmd += ["-c", "copy", "-movflags", "+faststart", "-f", "mp4", str(tmp)]
        subprocess.run(cmd, check=True, timeout=300)
    os.chmod(tmp, 0o600)
    tmp.replace(dst)


def archive(cfg, day: str, keep: list[str]) -> dict:
    """Archivia l'analisi della giornata: copia le prove scelte (tratto + foto) nella cartella permanente, le verifica,
    poi segna l'analisi archiviata: gli altri file non sono piu' trattenuti e li toglie la rotazione."""
    c = connect(cfg)
    a = c.execute("SELECT * FROM analisi WHERE giornata=?", (day,)).fetchone()
    if not a:
        raise ValueError(t("analisi non trovata"))
    if a["stato"] == "archiviata":
        raise ValueError(t("analisi gia' archiviata"))
    dest = root_dir(cfg) / "prove" / day
    kept, failed, size = 0, [], 0
    for pid in keep:
        p = c.execute("SELECT * FROM prove WHERE id=? AND giornata=?", (pid, day)).fetchone()
        if not p:
            failed.append(pid)
            continue
        src = Path(p["sorgente"])
        if not src.exists():
            failed.append(pid)
            continue
        dest.mkdir(parents=True, exist_ok=True)
        for x in (dest.parent, dest):
            try:
                os.chmod(x, 0o700)
            except OSError:
                pass
        base = f"{pid}_{_stem(str(src))}"
        try:
            out_v = None
            if src.suffix.lower() in (".mp4", ".ts", ".mov"):
                out_v = dest / f"{base}.mp4"
                _copy_clip(src, out_v, p["da"], p["a"])
            out_f = None
            fsrc = Path(p["foto_sorgente"]) if p["foto_sorgente"] else (src if out_v is None else None)
            if fsrc and fsrc.exists():
                out_f = dest / f"{base}{fsrc.suffix.lower() or '.jpg'}"
                tmp = out_f.with_name("." + out_f.name + ".part")
                shutil.copy2(fsrc, tmp)
                os.chmod(tmp, 0o600)
                tmp.replace(out_f)
            # spezzone dell'obiettivo di dettaglio (telecamere a due obiettivi): stesso nome, in EVENTS/DETTAGLIO
            out_d = None
            ddir = src.parent / "DETTAGLIO"
            if out_v is not None and p["da"] is None and ddir.is_dir():
                det = next((x for x in sorted(ddir.glob(_stem(str(src)) + "*.mp4")) if _stem(str(x)) == _stem(str(src))), None)
                if det is not None:
                    out_d = dest / f"{base}_dettaglio.mp4"
                    _copy_clip(det, out_d, None, None)
            main = out_v or out_f
            if not main or main.stat().st_size == 0:
                raise RuntimeError("copia vuota")
            b = sum(x.stat().st_size for x in (out_v, out_f, out_d) if x)
            c.execute("UPDATE prove SET scelta='tenuta', file=?, foto=?, sha256=?, byte=? WHERE id=?",
                      (str(main), str(out_f) if out_f else None, _sha(main), b, pid))
            kept += 1
            size += b
        except Exception as e:
            log.warning("comportamenti: prova %s non copiata: %s", pid, e)
            failed.append(pid)
    if failed:
        return {"errore": t("{n} prove non copiate: l'analisi resta da archiviare", n=len(failed)), "non_copiate": failed,
                "tenute": kept}
    c.execute("DELETE FROM prove WHERE giornata=? AND scelta='proposta'", (day,))
    c.execute("UPDATE analisi SET stato='archiviata', archiviata_il=? WHERE giornata=?", (now(), day))
    return {"giornata": day, "tenute": kept, "byte": size}


def remove_proof(cfg, pid: str) -> dict:
    """Toglie una prova tenuta (file e riga); le osservazioni restano."""
    c = connect(cfg)
    p = c.execute("SELECT * FROM prove WHERE id=? AND scelta='tenuta'", (pid,)).fetchone()
    if not p:
        raise ValueError(t("prova non trovata"))
    files = [p["file"], p["foto"]]
    if p["file"]:
        files.append(str(Path(p["file"]).with_name(Path(p["file"]).stem + "_dettaglio.mp4")))
    for f in files:
        if f and f.startswith(str(root_dir(cfg) / "prove")):
            Path(f).unlink(missing_ok=True)
    c.execute("DELETE FROM prove WHERE id=?", (pid,))
    return {"tolta": pid}


def proof_size(cfg) -> dict:
    c = connect(cfg)
    r = c.execute("SELECT COUNT(*), COALESCE(SUM(byte),0) FROM prove WHERE scelta='tenuta'").fetchone()
    return {"prove": r[0], "byte": r[1]}


# --------------------------------------------------------------------------- storico e avvio
def build_history(cfg, upto: dt.date | None = None) -> dict:
    """Storico dalle classificazioni gia' fatte (una volta, all'installazione): tutte le giornate fino a `upto`
    (esclusa) analizzate e subito archiviate (i loro file non ci sono piu' o seguono la rotazione). `prima_giornata`
    = upto: da li' l'analisi parte da sola."""
    import elementi as E
    c = connect(cfg)
    upto = upto or giornata_of(cfg, dt.datetime.now())
    ec = E.connect(cfg)
    r = ec.execute("SELECT MIN(substr(inizio,1,10)) FROM rilevazioni WHERE fonte IN ('sorveglianza','veicoli','indagine')").fetchone()
    start = dt.date.fromisoformat(r[0]) if r and r[0] else upto
    n, d = 0, start
    while d < upto:
        res = analyze_day(cfg, d, c)
        c.execute("DELETE FROM prove WHERE giornata=? AND scelta='proposta'", (d.isoformat(),))
        c.execute("UPDATE analisi SET stato='archiviata', archiviata_il=? WHERE giornata=?", (now(), d.isoformat()))
        n += res["osservazioni"]
        d += dt.timedelta(days=1)
    set_state(c, "prima_giornata", upto.isoformat())
    return {"da": start.isoformat(), "a": upto.isoformat(), "osservazioni": n}


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg_path = percorsi.config()
    cfg = json.loads(cfg_path.read_text())
    cmd = argv[0] if argv else "--help"
    try:
        if cmd == "--stato":
            out = status(cfg)
        elif cmd == "--analisi":
            out = day_view(cfg, argv[1])
        elif cmd == "--quadro":
            out = overview(cfg)
        elif cmd == "--episodi":
            rest = argv[1:]
            dal = rest[rest.index("--dal") + 1] if "--dal" in rest else None
            al = rest[rest.index("--al") + 1] if "--al" in rest else None
            out = identity_view(cfg, rest[0], dal, al)
        elif cmd == "--gruppo":
            rest = argv[1:]
            dal = rest[rest.index("--dal") + 1] if "--dal" in rest else None
            al = rest[rest.index("--al") + 1] if "--al" in rest else None
            sp = rest[rest.index("--specie") + 1] if "--specie" in rest else None
            out = group_view(cfg, rest[0], dal, al, sp)
        elif cmd == "--profilo":
            out = {"abitudini": profile_habits(cfg, argv[1])}
        elif cmd == "--archivia":
            inp = json.loads(sys.stdin.read() or "{}") if not sys.stdin.isatty() else {}
            out = archive(cfg, argv[1], inp.get("tieni") or [])
        elif cmd == "--togli-prova":
            out = remove_proof(cfg, argv[1])
        elif cmd == "--trattenuti":
            h = trattenuti(cfg)
            out = {"file": h["file"], "nomi": h["nomi"], "cartelle": h["cartelle"]}
        elif cmd == "--motivi":
            # stdin: elenco di percorsi -> {percorso: [motivi]} (badge di «Eventi e registrazioni», cestino a mano)
            inp = json.loads(sys.stdin.read() or "[]")
            paths = inp.get("percorsi", []) if isinstance(inp, dict) else inp
            h = trattenuti(cfg)
            out = {p: held_reasons(p, h) for p in paths if held_reasons(p, h)}
        elif cmd == "--conta-trattenuti":
            # stdin: file o cartelle da cestinare -> quanti file trattenuti contengono (avviso prima del Cestino)
            inp = json.loads(sys.stdin.read() or "[]")
            paths = inp.get("percorsi", []) if isinstance(inp, dict) else inp
            h = trattenuti(cfg)
            n, why = 0, Counter()
            for p0 in paths:
                q = Path(p0)
                fs = [q] if q.is_file() else [Path(t) / f for t, _, ff in os.walk(q) for f in ff] if q.is_dir() else []
                for f in fs:
                    rs = held_reasons(str(f), h)
                    if rs:
                        n += 1
                        why.update({x["motivo"] for x in rs})
            out = {"file": n, "motivi": dict(why)}
        elif cmd == "--esegui":
            out = {"analizzate": run_if_due(cfg)}
        elif cmd == "--rifai":
            out = analyze_day(cfg, dt.date.fromisoformat(argv[1]), rerun=True)
        elif cmd == "--storico":
            out = build_history(cfg, dt.date.fromisoformat(argv[1]) if len(argv) > 1 else None)
        else:
            print(__doc__)
            return 0 if cmd == "--help" else 2
    except Exception as e:
        out = {"errore": str(e)}
    print(json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
