"""Indagine sugli appostamenti — nucleo comune (progetto: docs/INDAGINE.md, stato: docs/INDAGINE_SVILUPPO.md).

Usato dal servizio (raccolta, motore, avvisi) e dalla finestra «Analisi forense» (riga di comando). Contiene:
  - impostazioni (`indagine` nel config) con i valori delle decisioni dell'autore del 22/11;
  - cartelle del fascicolo: <cartella registrazioni>/FORENSE/indagine/ (700, file 600);
  - REGISTRO IN CATENA (§11.2): ogni riga della catena porta solo impronta della riga precedente, natura, tipo e
    impronta del contenuto; il contenuto sta in un file a parte, citato per impronta. Cosi' si consegna la catena
    intera con il solo contenuto che serve, e cio' che si elimina non rompe la verifica. Scrittori: servizio e finestra
    (lucchetto di file). Nessun sigillo esterno (decisione 4 dell'autore): la catena dimostra la coerenza, non la data;
  - INQUADRATURE E LUOGHI (§5.2): viste con immagini di riferimento, linea della recinzione, luoghi Dentro / Perimetro
    / Oltre con attributi; PUNTO D'APPOGGIO (centro del lato basso del riquadro) portato nella vista di riferimento;
  - giornata dall'alba all'alba, buio (tramonto + 30 min .. alba - 30 min), notte fonda, orario sul giro dell'orologio;
  - livello di dettaglio (§11.5, px per metro con una persona di ~1,7 m).

Riga di comando (finestra):
  indagine.py --stato                      stato per la testata (JSON)
  indagine.py --luoghi                     inquadrature e luoghi (JSON, senza le immagini)
  indagine.py --salva-luoghi               inquadrature e luoghi da stdin (JSON) -> nuova versione, riga nel registro
  indagine.py --verifica                   verifica integrita': catena, contenuti, prove (JSON)
  indagine.py --registro [N]               ultime N righe con il contenuto (JSON)
"""
import datetime as dt
import fcntl
import hashlib
import json
import logging
import math
import os
import sys
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))
log = logging.getLogger("sentiavms")

VERSIONE_REGOLE = 1
NATURE = ("registrato", "misurato", "proposto", "detto")

DEFAULTS = {
    "attiva": False,                     # si accende dalla finestra «Analisi forense»
    "telecamere": [],                    # nomi delle telecamere esterne incluse
    "solo_indagine": False,              # 25/11: non piu' usato (l'indagine solo con le camere accese)
    "avvisi_telegram": True,             # decisione 3
    "avvisi_anche_a_sorveglianza_ferma": False,
    "ora_elaborazione": "09:30",         # decisione 15 (mai prima di alba + 30 min)
    "notte_fonda": ["00:30", "05:30"],   # decisione 18
    "sensibilita": "consigliata",        # decisione 17: meno | consigliata | piu
    "soglia_raccolta": 0.30,             # §5.3, da tarare in Fase 0
    "presenza_secondi": 8,
    "presenza_pausa_secondi": 4,
    "presenza_punteggio": 0.40,
    "presenza_secondi_distinti": 10,
    # nebbia all'infrarosso (30/11, l'autore: troppe macchie di nebbia fra le presenze): con il filtro nebbia acceso o con
    # il contrasto della scena sotto questa soglia, una traccia diventa presenza solo se arriva a questo punteggio.
    # Tarato sul 20-30/11: 94 di 145 macchie classificate «oggetti» tolte, nessuna persona (persone all'infrarosso
    # sempre con contrasto >= 0,15). La pioggia non abbassa il contrasto: resta alla classificazione «Disturbo».
    "nebbia_contrasto_infrarosso": 0.13,
    "nebbia_punteggio_minimo": 0.60,
    "memoria_secondi": 180,              # memoria per telecamera inclusa (3 minuti)
    "episodio_pausa_secondi": 120,
    "episodio_altre_telecamere_secondi": 60,
}


def settings(cfg: dict) -> dict:
    s = dict(DEFAULTS)
    s.update({k: v for k, v in (cfg.get("indagine") or {}).items() if not k.startswith("_")})
    return s


def included(cfg: dict, cam_name: str) -> bool:
    s = settings(cfg)
    return bool(s.get("attiva")) and cam_name in (s.get("telecamere") or [])


# --------------------------------------------------------------------------- cartelle
def rec_root(cfg: dict) -> Path:
    d = cfg.get("cartella_registrazioni") or cfg.get("output_dir") or str(percorsi.registrazioni_predefinite())
    return Path(os.path.expanduser(str(d)))


def root(cfg: dict) -> Path:
    return percorsi.analisi(cfg) / "indagine"



def suspend_flag(cfg: dict) -> Path:
    """Segno della raccolta sospesa (2/12, l'autore): con lo spazio sotto la riserva e i file trattenuti da classificazioni
    e analisi, la rotazione (recorder.cleanup) sospende gli spezzoni dell'indagine finche' lo spazio non torna."""
    return root(cfg) / ".raccolta_sospesa"


def collection_suspended(cfg: dict) -> bool:
    try:
        return suspend_flag(cfg).exists()
    except Exception:
        return False


def ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def write_private(path: Path, data: bytes):
    """Scrittura atomica con permessi 600."""
    ensure_dir(path.parent)
    tmp = path.with_name("." + path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


# --------------------------------------------------------------------------- registro in catena
_reg_lock = threading.Lock()


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _month(now: dt.datetime | None = None) -> str:
    return f"{(now or dt.datetime.now()):%Y-%m}"


def chain_file(cfg: dict, month: str) -> Path:
    return root(cfg) / "registro" / f"catena_{month}.jsonl"


def content_file(cfg: dict, month: str) -> Path:
    return root(cfg) / "registro" / f"contenuti_{month}.jsonl"


def _tail(path: Path) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 65536))
            lines = [x for x in f.read().splitlines() if x.strip()]
        return sha_bytes(lines[-1]) if lines else ""
    except FileNotFoundError:
        return ""


def log_row(cfg: dict, natura: str, tipo: str, contenuto: dict) -> str | None:
    """Aggiunge una riga al registro dell'indagine (mai eccezioni verso chi chiama). Ritorna l'impronta del contenuto.
    natura: registrato | misurato | proposto | detto (§11.1)."""
    try:
        assert natura in NATURE, natura
        now = dt.datetime.now().astimezone()
        body = dict(contenuto)
        body.setdefault("ora", now.isoformat(timespec="milliseconds"))
        body["tipo"] = tipo
        body["natura"] = natura
        text = _canon(body)
        csha = sha_bytes(text.encode())
        m = _month(now)
        cf, kf = chain_file(cfg, m), content_file(cfg, m)
        ensure_dir(cf.parent)
        with _reg_lock, open(cf.with_name(".registro.lock"), "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            prev = _tail(cf)
            if not prev:        # primo mese o file nuovo: la catena continua dal mese prima
                prev_m = (now.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
                prev = _tail(chain_file(cfg, prev_m))
            line = _canon({"prec": prev, "natura": natura, "tipo": tipo, "contenuto": csha})
            for path, txt in ((kf, _canon({"impronta": csha, "contenuto": body})), (cf, line)):
                new = not path.exists()
                with open(path, "a", encoding="utf-8") as f:
                    f.write(txt + "\n")
                if new:
                    os.chmod(path, 0o600)
        return csha
    except Exception as e:
        log.warning("indagine: riga del registro non scritta (%s): %s", tipo, e)
        return None


def read_rows(cfg: dict, tipi=None, months: list[str] | None = None, since: dt.datetime | None = None) -> list[dict]:
    """Contenuti del registro in ordine (solo quelli presenti: un contenuto eliminato resta solo come impronta)."""
    d = root(cfg) / "registro"
    if months is None:
        months = sorted(p.name[10:17] for p in d.glob("contenuti_*.jsonl")) if d.exists() else []
        if since is not None:
            months = [m for m in months if m >= f"{since:%Y-%m}"]
    out = []
    for m in months:
        try:
            with open(content_file(cfg, m), encoding="utf-8") as f:
                for line in f:
                    try:
                        c = json.loads(line)["contenuto"]
                    except Exception:
                        continue
                    if tipi and c.get("tipo") not in tipi:
                        continue
                    if since is not None and c.get("ora", "") < since.astimezone().isoformat():
                        continue
                    out.append(c)
        except FileNotFoundError:
            continue
    return out


def verify_chain(cfg: dict) -> dict:
    """Catena: ogni riga cita l'impronta della precedente; ogni contenuto presente ha l'impronta citata."""
    d = root(cfg) / "registro"
    res = {"righe": 0, "rotture": [], "contenuti_mancanti": 0, "contenuti_alterati": []}
    prev = ""
    for cf in sorted(d.glob("catena_*.jsonl")) if d.exists() else []:
        m = cf.name[7:14]
        have = {}
        try:
            for line in open(content_file(cfg, m), encoding="utf-8"):
                try:
                    j = json.loads(line)
                    have[j["impronta"]] = j["contenuto"]
                except Exception:
                    continue
        except FileNotFoundError:
            pass
        for n, raw in enumerate(open(cf, "rb"), 1):
            raw = raw.rstrip(b"\n")
            if not raw.strip():
                continue
            res["righe"] += 1
            j = json.loads(raw)
            if j.get("prec") != prev:
                res["rotture"].append(f"{cf.name}:{n}")
            prev = sha_bytes(raw)
            c = have.get(j.get("contenuto"))
            if c is None:
                res["contenuti_mancanti"] += 1
            elif sha_bytes(_canon(c).encode()) != j["contenuto"]:
                res["contenuti_alterati"].append(f"{cf.name}:{n}")
    res["integra"] = not res["rotture"] and not res["contenuti_alterati"]
    return res


# --------------------------------------------------------------------------- giornata, buio, orario
def _home(cfg):
    import presenza
    return presenza.home(cfg)


def sun(cfg: dict, day: dt.date):
    import presenza
    lat, lon = _home(cfg)
    return presenza.sun_times(day, lat, lon)


def dawn(cfg: dict, day: dt.date) -> dt.datetime:
    st = sun(cfg, day)
    return st[0] if st else dt.datetime.combine(day, dt.time(7, 0))


def giornata(cfg: dict, t: dt.datetime) -> dt.date:
    """Giornata = dall'alba all'alba, con la data del giorno in cui comincia (§6.1)."""
    t = t.replace(tzinfo=None)
    return t.date() if t >= dawn(cfg, t.date()) else t.date() - dt.timedelta(days=1)


def is_dark(cfg: dict, t: dt.datetime) -> bool:
    """Col buio: fra 30 min dopo il tramonto e 30 min prima dell'alba successiva."""
    t = t.replace(tzinfo=None)
    st = sun(cfg, t.date())
    if not st:
        return not (7 <= t.hour < 18)
    rise, sunset = st
    return t < rise - dt.timedelta(minutes=30) or t > sunset + dt.timedelta(minutes=30)


def _hm(s: str) -> int:
    h, m = (int(x) for x in s.split(":"))
    return h * 60 + m


def parse_hm(s) -> int | None:
    """Minuti dalla mezzanotte da «HH:MM» (None se il valore non e' un orario valido)."""
    try:
        h, m = (int(x) for x in str(s).strip().split(":"))
    except (ValueError, TypeError):
        return None
    return h * 60 + m if 0 <= h < 24 and 0 <= m < 60 else None


_warned: set = set()


def _bad_time(key: str, value):
    """Orario non valido nelle impostazioni: si usa il predefinito, con un avviso nel registro (una volta sola)."""
    k = (key, repr(value))
    if k not in _warned:
        _warned.add(k)
        log.warning("indagine: orario non valido in «%s» (%r): uso il predefinito %s", key, value, DEFAULTS[key])


def elaboration_time(cfg: dict) -> tuple[int, int]:
    """(ora, minuti) della lettura del mattino; valore non valido -> 09:30."""
    v = settings(cfg).get("ora_elaborazione")
    m = parse_hm(v)
    if m is None:
        _bad_time("ora_elaborazione", v)
        m = parse_hm(DEFAULTS["ora_elaborazione"])
    return divmod(m, 60)


def notte_fonda_minutes(cfg: dict) -> tuple[int, int]:
    """(inizio, fine) della notte fonda in minuti: i primi due orari validi, altrimenti il predefinito 00:30-05:30."""
    v = settings(cfg).get("notte_fonda")
    vals = [x for x in (parse_hm(s) for s in v) if x is not None] if isinstance(v, (list, tuple)) else []
    if len(vals) < 2:
        _bad_time("notte_fonda", v)
        vals = [parse_hm(x) for x in DEFAULTS["notte_fonda"]]
    elif len(v) != 2:                       # non una coppia: si usano i primi due validi (avviso una volta sola)
        k = ("notte_fonda_coppia", repr(v))
        if k not in _warned:
            _warned.add(k)
            log.warning("indagine: «notte_fonda» %r non e' una coppia di orari: uso %02d:%02d-%02d:%02d",
                        v, *divmod(vals[0], 60), *divmod(vals[1], 60))
    return vals[0], vals[1]


def notte_fonda(cfg: dict, t: dt.datetime) -> bool:
    a, b = notte_fonda_minutes(cfg)
    m = t.hour * 60 + t.minute
    return a <= m < b if a <= b else (m >= a or m < b)


def clock_minutes(t: dt.datetime) -> float:
    return t.hour * 60 + t.minute + t.second / 60


def clock_distance(a: float, b: float) -> float:
    d = abs(a - b) % 1440
    return min(d, 1440 - d)


def clock_median(mins: list[float]) -> float:
    """Orario mediano sul giro dell'orologio: si taglia nel vuoto piu' lungo e si prende la mediana (§6.1)."""
    if not mins:
        return 0.0
    s = sorted(m % 1440 for m in mins)
    gaps = [((s[(i + 1) % len(s)] - s[i]) % 1440 or (1440 if len(s) == 1 else 0), i) for i in range(len(s))]
    _, cut = max(gaps)
    start = (cut + 1) % len(s)
    seq = s[start:] + [x + 1440 for x in s[:start]]
    n = len(seq)
    med = seq[n // 2] if n % 2 else (seq[n // 2 - 1] + seq[n // 2]) / 2
    return med % 1440


def detail_level(box_h_native: float) -> tuple[int, str]:
    """Livello di dettaglio (§11.5): pixel per metro con una persona di ~1,7 m."""
    ppm = box_h_native / 1.7
    if ppm >= 250:
        return 3, "si identifica"
    if ppm >= 125:
        return 2, "si riconosce chi conosci"
    if ppm >= 62:
        return 1, "si vede cosa fa"
    return 0, "si vede che c'e' qualcuno"


# --------------------------------------------------------------------------- inquadrature e luoghi
LATI = ("dentro", "perimetro", "oltre")
ATTRIBUTI = ("ingresso_casa", "accesso", "posto_auto", "ingresso_altrui", "escluso")


def places_file(cfg: dict) -> Path:
    return root(cfg) / "luoghi.json"


def load_places(cfg: dict) -> dict:
    try:
        return json.loads(places_file(cfg).read_text())
    except Exception:
        return {"versione": 0, "inquadrature": []}


def save_places(cfg: dict, data: dict, who: str = "finestra") -> dict:
    old = load_places(cfg)
    data["versione"] = int(old.get("versione", 0)) + 1
    data["salvato"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    for v in data.get("inquadrature", []):
        for p in v.get("luoghi", []):
            if p.get("lato") not in LATI:
                raise ValueError(f"luogo {p.get('nome')}: lato non valido")
    raw = json.dumps(data, ensure_ascii=False, indent=1).encode()
    write_private(places_file(cfg), raw)
    summary = [{"inquadratura": v.get("id"), "camera": v.get("camera"), "luoghi": len(v.get("luoghi", [])),
                "recinzione": bool(v.get("recinzione")), "tutta": v.get("tutta")} for v in data.get("inquadrature", [])]
    log_row(cfg, "detto", "luoghi", {"versione": data["versione"], "impronta_file": sha_bytes(raw),
                                     "inquadrature": summary, "da": who})
    return data


def view_ready(v: dict) -> bool:
    """Pronta = riferimenti + (linea della recinzione o vista tutta Oltre/Dentro) + luoghi (§4)."""
    return bool(v.get("riferimenti")) and bool(v.get("recinzione") or v.get("tutta")) and bool(v.get("luoghi"))


def _seg_dist(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    u = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - (ax + u * dx), py - (ay + u * dy))


def _side(px, py, line) -> float:
    """Segno del lato del punto rispetto alla polilinea (segmento piu' vicino)."""
    best, sgn = 1e9, 0.0
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        d = _seg_dist(px, py, ax, ay, bx, by)
        if d < best:
            best = d
            sgn = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    return sgn


def _inside(px, py, poly) -> bool:
    n, c, j = len(poly), False, len(poly) - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > py) != (yj > py) and px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi:
            c = not c
        j = i
    return c


def _centroid(poly):
    return sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)


FENCE_TOL = 0.012     # frazione dell'altezza: un punto d'appoggio cosi' vicino alla linea e' «sulla linea» -> Oltre


def locate(view: dict, fx: float, fy: float) -> dict:
    """Luogo di un punto d'appoggio (frazioni della vista di riferimento) secondo §5.2/§5.3:
    {lato, luogo (id o None per i due «resto»), nome, attributi}. Chi sta sulla linea della recinzione o oltre = Oltre."""
    places = view.get("luoghi") or []
    tutta = view.get("tutta")
    if tutta in ("oltre", "dentro"):
        side = tutta
    else:
        line = view.get("recinzione") or []
        side = None
        if len(line) >= 2:
            near = min(_seg_dist(fx, fy, *a, *b) for a, b in zip(line, line[1:]))
            inner = [p for p in places if p.get("lato") in ("dentro", "perimetro") and len(p.get("punti", [])) >= 3]
            ref = _centroid(inner[0]["punti"]) if inner else None
            if near <= FENCE_TOL:
                side = "oltre"
            elif ref is not None:
                same = (_side(fx, fy, line) > 0) == (_side(ref[0], ref[1], line) > 0)
                side = None if same else "oltre"
    hits = [p for p in places if len(p.get("punti", [])) >= 3 and _inside(fx, fy, p["punti"])]
    if side == "oltre":
        hits = [p for p in hits if p.get("lato") == "oltre"]
    elif side == "dentro":
        hits = [p for p in hits if p.get("lato") == "dentro"]
    if hits:
        p = min(hits, key=lambda q: _area(q["punti"]))      # il piu' piccolo: il piu' preciso
        return {"lato": p["lato"], "luogo": p.get("id"), "nome": p.get("nome"),
                "attributi": [a for a in ATTRIBUTI if p.get(a)]}
    if side == "oltre":
        return {"lato": "oltre", "luogo": None, "nome": "resto oltre la recinzione", "attributi": []}
    return {"lato": "dentro", "luogo": None, "nome": "resto della vista", "attributi": []}


def _area(poly) -> float:
    return abs(sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
                   for i in range(len(poly)))) / 2


def place_by_id(places: dict, pid: str) -> tuple[dict | None, dict | None]:
    for v in places.get("inquadrature", []):
        for p in v.get("luoghi", []):
            if p.get("id") == pid:
                return v, p
    return None, None


def neighbours(places: dict, pid: str) -> set[str]:
    """Luoghi che confinano (dichiarato da una parte o dall'altra)."""
    out = set()
    for v in places.get("inquadrature", []):
        for p in v.get("luoghi", []):
            if p.get("id") == pid:
                out |= set(p.get("confina") or [])
            elif pid in (p.get("confina") or []):
                out.add(p.get("id"))
    return out


# --------------------------------------------------------------------------- stato e riga di comando
def status(cfg: dict) -> dict:
    s = settings(cfg)
    places = load_places(cfg)
    views = places.get("inquadrature", [])
    st = {"attiva": bool(s["attiva"]), "telecamere": s.get("telecamere") or [],
          "inquadrature": len(views), "pronte": sum(view_ready(v) for v in views),
          "versione_luoghi": places.get("versione", 0), "sigillo_esterno": False,
          "limite_sigillo": "Nessun sigillo esterno (scelta del 22/11): la catena interna dimostra la coerenza, non la data."}
    try:
        st.update(json.loads((root(cfg) / "stato.json").read_text()))
    except Exception:
        pass
    return st


def _cfg() -> dict:
    return json.loads(percorsi.config().read_text())


def main(argv: list[str]) -> int:
    cfg = _cfg()
    cmd = argv[0] if argv else "--help"
    if cmd == "--stato":
        print(json.dumps(status(cfg), ensure_ascii=False))
    elif cmd == "--luoghi":
        d = load_places(cfg)
        for v in d.get("inquadrature", []):
            v["riferimenti"] = len(v.get("riferimenti") or [])
            v["pronta"] = view_ready({**v, "riferimenti": v["riferimenti"]})
        print(json.dumps(d, ensure_ascii=False))
    elif cmd == "--luoghi-completi":
        print(json.dumps(load_places(cfg), ensure_ascii=False))
    elif cmd == "--salva-luoghi":
        print(json.dumps({"versione": save_places(cfg, json.loads(sys.stdin.read()))["versione"]}))
    elif cmd == "--verifica":
        print(json.dumps(verify_chain(cfg), ensure_ascii=False))
    elif cmd == "--registro":
        rows = read_rows(cfg)
        print(json.dumps(rows[-int(argv[1]) if len(argv) > 1 else -200:], ensure_ascii=False))
    else:
        print(__doc__)
        return 0 if cmd == "--help" else 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
