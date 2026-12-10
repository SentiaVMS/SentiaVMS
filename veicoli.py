"""Veicoli: auto, moto, furgoni e targhe (21/11/2026 sera, richiesta dell'autore).

COSA FA
  Il modello delle persone (D-FINE) riconosce gia' auto, moto, autocarri e pullman nello stesso passaggio sulla GPU: qui si
  seguono i veicoli fotogramma per fotogramma. I veicoli FERMI (parcheggiati) non fanno eventi; un evento si apre quando un
  veicolo si muove (arriva, parte, passa o fa manovra) e si chiude quando nessuno si muove piu' da `secondi_quiete`.
  Spezzone e foto in <camera>/AAAA/MM/GG/VEICOLI/ (ruotano con il giorno, come EVENTS). Alla chiusura: tipo (auto,
  furgone, moto, pullman), colore, targa letta in locale (fast-alpr, modelli in models/targhe) SOLO se leggibile
  (stessa lettura in almeno 2 fotogrammi con confidenza >= `confidenza_minima_targa`). Misure del 22/11 su foto libere dal
  web: si legge con sicurezza una targa larga almeno 65-80 px nell'immagine, sotto 50 px no; con una grandangolare un'auto
  a media distanza ha la targa di ~33 px (non si legge). Riga «veicolo» nel registro degli eventi.
  Veicolo noto (targa nell'elenco FORENSE/veicoli.json, al massimo un carattere diverso): nessuna notifica se
  `noti_senza_notifica` (mai col buio con `mai_col_buio`, mai con la centrale non disarmata con
  `mai_con_centrale_armata`). Altrimenti foto su Telegram (senza pulsanti: il questionario dei veicoli e' stato tolto
  il 25/11, si classifica nell'app) e lo spezzone. I veicoli NON fanno mai partire allarme, automazioni, luci o Alexa.
  Indagine: i veicoli non riconosciuti come di casa o dei vicini entrano nell'analisi dei «basisti» (`basisti`):
  ritorni dello stesso veicolo (targa, o tipo e colore come indizio debole), soste brevi (arrivo e partenza dallo stesso
  posto), passaggi lenti, di notte, comportamenti votati sospetti, persone sconosciute negli stessi minuti.

Uso (finestra dell'analisi forense):
  veicoli.py --eventi [GIORNI]          eventi dei veicoli degli ultimi giorni (JSON)
  veicoli.py --noti                     elenco dei veicoli noti (JSON)
  veicoli.py --salva-noto               un veicolo noto da stdin (JSON: id facoltativo, nome, targa, tipo, colore, categoria)
  veicoli.py --togli-noto ID            archivia un veicolo noto
  veicoli.py --classifica EV CAT [COMPORTAMENTO]   decisione della sessione (registro della sessione)
  veicoli.py --basisti [GIORNI]         analisi dei veicoli che tornano (JSON)
  veicoli.py --suggerisci EV VID        veicoli identificati e targhe di altri passaggi che somigliano (forma e colore)
  veicoli.py --associa EV VID --veicolo ID | --targa TARGA [--categoria CAT]   associazione della sessione
  veicoli.py --togli-associazione EV VID
  veicoli.py --targhe SPEZZONE          prova della lettura delle targhe su uno spezzone (stampa le letture)
"""
import datetime as dt
import fcntl
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))

import registro_eventi  # noqa: E402

log = logging.getLogger("sentiavms")

# etichette COCO del modello -> tipo in italiano (i furgoni il modello li chiama «truck», a volte «car»)
LABELS = {"car": "auto", "truck": "furgone", "bus": "pullman", "motorcycle": "moto"}
DEFAULTS = {
    "attiva": True,
    "soglia": 0.5,                      # punteggio minimo del modello per un veicolo
    "secondi_prima": 5,                 # spezzone: secondi prima del primo movimento
    "secondi_quiete": 8,                # chiusura: nessun veicolo in movimento da tanti secondi
    "durata_massima_secondi": 180,
    "notifica_telegram": True,
    "noti_senza_notifica": True,        # veicolo noto (targa letta e nell'elenco): niente notifica
    "mai_col_buio": True,
    "mai_con_centrale_armata": True,
    "lettura_targhe": True,
    "confidenza_minima_targa": 0.90,
}
MIN_H = 20                  # px (immagine dell'analisi 1920x1080): veicoli piu' piccoli ignorati
LOST_S = 2.5                # un veicolo in movimento non visto da tanto: uscito dall'inquadratura
PARKED_KEEP_S = 900         # un veicolo fermo non visto (coperto da qualcuno) resta ricordato 15 min
STOP_S = 3.0                # fermo: riquadro quasi uguale per 3 s
MOVE_FRAMES = 3             # in movimento: spostato (stessa grandezza) in 3 fotogrammi di fila
WARMUP_S = 6.0              # all'avvio dell'analisi i veicoli gia' presenti sono «parcheggiati»
MODELS = percorsi.modelli() / "targhe"
PLATE_DET = "yolo-v9-s-608-license-plate-end2end"
PLATE_OCR = "cct-s-v2-global-model"         # 22/11: piu' affidabile dell'europeo (1,00 contro 0,80 sulle targhe nitide)

# --------------------------------------------------------------------------- questionario
# categoria -> (etichetta, gruppo, chiede il comportamento)
VCATS = {
    "nos": ("Di casa (nostro)", "noto", False),
    "vic": ("Di un vicino", "noto", True),
    "vis": ("Visitatore", "ospite", True),
    "cor": ("Corriere", "servizio", True),
    "spa": ("Spazzatura", "servizio", True),
    "tax": ("Taxi", "servizio", True),
    "ser": ("Altro servizio", "servizio", True),
    "sco": ("Sconosciuto", "ignoto", True),
    "dub": ("Non so", "ignoto", False),
    "err": ("Non e' un veicolo", None, False),
}
VPRUDENCE = ["sco", "dub", "vis", "ser", "cor", "tax", "spa", "vic", "nos", "err"]
KNOWN_CATS = ("nos", "vic")          # «conosciuti»: fuori dall'analisi dei basisti
SAVE_CATS = ("nos", "vic", "vis", "cor", "spa", "tax", "ser")   # «noti»: solo questi possono togliere la notifica
IDENT_CATS = SAVE_CATS + ("sco",)                               # identificati (anche sconosciuti da tenere d'occhio)
BEHAV = {"n": ("normale", "N"), "t": ("ambiguo", "T"), "s": ("sospetto", "S")}
OUTCOME = {"arrivo": "in arrivo", "partenza": "in partenza", "passaggio": "di passaggio", "manovra": "in manovra"}


def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **{k: v for k, v in (cfg.get("veicoli") or {}).items() if not k.startswith("_")}}


def camera_on(cam: dict, cfg: dict) -> bool:
    """Versione 2 (2/12): i veicoli si riconoscono su ogni telecamera in analisi, se la funzione generale e' accesa."""
    return bool(settings(cfg).get("attiva", True))


def forense_dir(cfg: dict) -> Path:
    return registro_eventi.root(cfg).parent


# --------------------------------------------------------------------------- veicoli noti
def known_file(cfg: dict) -> Path:
    return forense_dir(cfg) / "veicoli.json"


def known_list(cfg: dict, all_: bool = False) -> list[dict]:
    try:
        items = json.loads(known_file(cfg).read_text()).get("veicoli", [])
    except Exception:
        items = []
    try:                       # classificazione unica (25/11): veicoli identificati nell'archivio degli elementi
        import elementi
        have = {norm_plate(v.get("targa")) for v in items}
        items += [v for v in elementi.known_vehicles(cfg) if norm_plate(v["targa"]) not in have]
    except Exception as e:
        log.warning("veicoli noti dall'archivio elementi non letti: %s", e)
    return [v for v in items if all_ or not v.get("archiviato")]


def _write_known(cfg: dict, change):
    """Modifica l'elenco sotto un lucchetto di file (lo scrivono il servizio da Telegram e la finestra)."""
    f = known_file(cfg)
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f.with_name(".veicoli.lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            data = json.loads(f.read_text())
        except Exception:
            data = {"veicoli": []}
        out = change(data["veicoli"])
        tmp = f.with_name(".veicoli.json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        tmp.replace(f)
        return out


def save_known(cfg: dict, item: dict) -> dict:
    def change(lst):
        vid = item.get("id")
        cur = next((v for v in lst if v.get("id") == vid), None) if vid else None
        if cur is None:
            cur = {"id": "V-" + uuid.uuid4().hex[:8], "creato": dt.datetime.now().isoformat(timespec="seconds")}
            lst.append(cur)
        for k in ("nome", "targa", "tipo", "colore", "categoria", "nota"):
            if k in item:
                cur[k] = norm_plate(item[k]) if k == "targa" else item[k]
        cur.pop("archiviato", None)
        return dict(cur)
    return _write_known(cfg, change)


def archive_known(cfg: dict, vid: str) -> bool:
    def change(lst):
        for v in lst:
            if v.get("id") == vid:
                v["archiviato"] = True
                return True
        return False
    return _write_known(cfg, change)


def norm_plate(s) -> str:
    return "".join(ch for ch in str(s or "").upper() if ch.isalnum())


def plate_distance(a: str, b: str) -> int:
    a, b = norm_plate(a), norm_plate(b)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


PLATE_SAME_LOOK = 0.55   # con la stessa targa basta una somiglianza moderata (stessa auto: mediana 0,80, coperta 0,1-0,5)


def looks_alike(cfg: dict, known: dict, aspect: dict | None = None, tipo: str | None = None,
                colore: str | None = None) -> bool:
    """26/11, l'autore: la stessa targa vale solo se anche la macchina e' simile. Stesso tipo (auto, furgone...) quando
    entrambi noti; se il veicolo noto ha immagini nell'archivio confrontabili (stesso regime colori/infrarosso),
    almeno una simile >= PLATE_SAME_LOOK. Senza niente da confrontare non si contraddice la targa."""
    if tipo and known.get("tipo") and tipo != known["tipo"]:
        return False
    # il nome del colore non si usa: lo stimatore sbaglia (auto grigia detta «bianca»); il colore conta nella somiglianza
    if aspect is None:
        return True
    try:
        import elementi
        c = elementi.connect(cfg)
        refs = [elementi._aspect_print(c, x) for x in elementi.leaves(c, known["id"])] if elementi.node(c, known.get("id") or "") else []
    except Exception:
        refs = []
    sims = [s for s in (aspect_similarity(aspect, r) for r in refs if r and "forma" in r) if s is not None]
    return not sims or max(sims) >= PLATE_SAME_LOOK


def match_known(cfg: dict, plate: str | None, aspect: dict | None = None, tipo: str | None = None,
                colore: str | None = None) -> dict | None:
    """Veicolo noto con la stessa targa (al massimo un carattere diverso, targhe di almeno 5 caratteri) E la macchina
    simile (looks_alike)."""
    p = norm_plate(plate)
    if len(p) < 5:
        return None
    best = None
    for v in known_list(cfg):
        k = norm_plate(v.get("targa"))
        if len(k) >= 5:
            d = plate_distance(p, k)
            if d <= 1 and (best is None or d < best[0]) and looks_alike(cfg, v, aspect, tipo, colore):
                best = (d, v)
    return best[1] if best else None


# --------------------------------------------------------------------------- colore
def color_name(img, box) -> str | None:
    """Colore della carrozzeria: tinta piu' frequente al centro del riquadro (vetri e ruote si evitano in parte).
    None con l'infrarosso (immagine in bianco e nero)."""
    try:
        import numpy as np
        x0, y0, x1, y1 = (int(v) for v in box)
        w, h = x1 - x0, y1 - y0
        crop = img.crop((x0 + w * 0.15, y0 + h * 0.35, x1 - w * 0.15, y1 - h * 0.25)).convert("HSV")
        a = np.asarray(crop).reshape(-1, 3).astype(int)
        if len(a) < 30:
            return None
        rgb = np.asarray(img.crop((x0, y0, x1, y1)).convert("RGB")).reshape(-1, 3).astype(int)
        if np.abs(rgb[:, 0] - rgb[:, 1]).mean() < 3 and np.abs(rgb[:, 1] - rgb[:, 2]).mean() < 3:
            return None                                       # infrarosso
        hh, ss, vv = a[:, 0] * 360 / 255, a[:, 1], a[:, 2]
        names = []
        for h_, s_, v_ in zip(hh, ss, vv):
            if v_ < 55:
                names.append("nero")
            elif s_ < 45:
                names.append("bianco" if v_ > 185 else "grigio" if v_ > 100 else "grigio scuro")
            elif h_ < 15 or h_ >= 340:
                names.append("rosso")
            elif h_ < 40:
                names.append("arancione" if v_ > 120 else "marrone")
            elif h_ < 70:
                names.append("giallo")
            elif h_ < 165:
                names.append("verde")
            elif h_ < 255:
                names.append("blu" if s_ > 90 else "azzurro")
            else:
                names.append("viola")
        return Counter(names).most_common(1)[0][0]
    except Exception:
        return None


# --------------------------------------------------------------------------- targhe
class PlateReader:
    _inst = None
    _lock = threading.Lock()

    def __init__(self):
        import open_image_models.detection.core.hub as h1
        import fast_plate_ocr.inference.hub as h2
        h1.MODEL_CACHE_DIR = MODELS / "detector"          # modelli dentro CODE, mai in ~/.cache
        h2.MODEL_CACHE_DIR = MODELS / "ocr"
        from fast_alpr import ALPR
        # solo processore: con CoreML il rilevatore va in errore quando non trova targhe
        self.alpr = ALPR(detector_model=PLATE_DET, ocr_model=PLATE_OCR, ocr_device="cpu",
                         detector_providers=["CPUExecutionProvider"], detector_conf_thresh=0.3)
        self.lock = threading.Lock()
        self.regions: dict[str, str | None] = {}

    @classmethod
    def get(cls):
        with cls._lock:
            if cls._inst is None:
                logging.getLogger("open_image_models").setLevel(logging.WARNING)
                cls._inst = PlateReader()
            return cls._inst

    def read(self, bgr) -> list[tuple[str, float, float]]:
        """[(testo, confidenza media dei caratteri, confidenza del riquadro)]; paese in self.last_regions"""
        with self.lock:
            res = self.alpr.predict(bgr)
        out = []
        for r in res:
            if not r.ocr or not r.ocr.text:
                continue
            c = r.ocr.confidence
            conf = float(sum(c) / len(c)) if isinstance(c, (list, tuple)) and c else float(c or 0)
            text = norm_plate(r.ocr.text)
            if text:
                out.append((text, conf, float(r.detection.confidence)))
                self.regions[text] = getattr(r.ocr, "region", None)
        return out


def available() -> bool:
    try:
        import fast_alpr  # noqa: F401
        return True
    except Exception:
        return False


def native_crops(video: Path, tracks: list[dict], analysis_w: int, max_frames: int = 24) -> dict:
    """Ritagli dei veicoli sui fotogrammi NATIVI dello spezzone lungo il percorso: {id veicolo: [ritaglio BGR]}."""
    import volti
    out: dict[str, list] = {}
    for tr in tracks:
        path = tr.get("percorso") or []
        if not path:
            continue
        step = max(1, len(path) // max_frames)
        pts = path[::step][:max_frames]
        times = [p[0] for p in pts]
        by_t = dict(zip(times, pts))    # un fotogramma non letto non deve spostare i riquadri dei successivi
        for tt, frame in volti.frames_at(video, times):
            t, box = by_t[tt]
            h, w = frame.shape[:2]
            k = w / analysis_w
            x0, y0, x1, y1 = (v * k for v in box)
            mx, my = (x1 - x0) * 0.1, (y1 - y0) * 0.1
            x0, y0, x1, y1 = int(max(0, x0 - mx)), int(max(0, y0 - my)), int(min(w, x1 + mx)), int(min(h, y1 + my))
            if x1 - x0 < 40 or y1 - y0 < 30:
                continue
            out.setdefault(tr["id"], []).append(frame[y0:y1, x0:x1].copy())
    return out


def read_plates(crops: dict, min_conf: float) -> dict:
    """Targa per veicolo dai ritagli nativi: {"targa", "confidenza", "letture"} (targa None se nessuna lettura supera
    min_conf: con una telecamera lontana i caratteri letti sono casuali e non devono contare)."""
    import volti
    reader = PlateReader.get()
    out = {}
    for vid, lst in crops.items():
        reads: list[tuple[str, float]] = []
        for c in lst:
            volti.wait_live()           # precedenza al riconoscimento dal vivo (persone note); fuori dal lucchetto
            for text, conf, _ in reader.read(c):
                if 5 <= len(text) <= 9:
                    reads.append((text, conf))
        best = None
        if reads:
            agg: dict[str, list[float]] = {}
            for text, conf in reads:
                agg.setdefault(text, []).append(conf)
            text, confs = max(agg.items(), key=lambda kv: (sum(kv[1]), max(kv[1])))
            good = [c for c in confs if c >= min_conf]
            # in conflitto: un'altra targa letta con sicurezza almeno 2 volte (non un pezzo della stessa: l'auto che entra
            # tagliata dal bordo da' «AB123» invece di «AB123CD»)
            rivals = [t for t, cs in agg.items() if t != text and plate_distance(t, text) > 1 and t not in text
                      and text not in t and sum(c >= min_conf for c in cs) >= 2]
            # prova con foto vere dal web (22/11): una targa vecchia letta SBAGLIATA con 0,99 -> serve la stessa lettura
            # in almeno 2 fotogrammi; una sola lettura vale solo se quasi certa e senza letture diverse
            if not rivals and (len(good) >= 2 or (len(reads) == 1 and confs[0] >= 0.99)):
                best = (text, max(confs))
        reader = PlateReader.get()
        out[vid] = {"targa": best[0] if best else None, "confidenza": round(best[1], 3) if best else None,
                    "paese": reader.regions.get(best[0]) if best else None,
                    "letture": [[t, round(c, 2)] for t, c in reads[:12]]}
    return out


# --------------------------------------------------------------------------- aspetto (forma e colore)
# Per i veicoli senza targa leggibile (22/11, richiesta dell'autore). Forma = DINOv2-small (gia' in models/hf, per l'analisi
# forense), colore = istogramma tinta/luminosita' della carrozzeria; somiglianza = media geometrica delle due, SOLO fra
# immagini dello stesso regime (colori / infrarosso: la stessa auto di giorno e di notte fa 0,23). Taratura del 21/11
# su auto parcheggiate (4 auto, 174 riquadri, ore diverse): auto diverse mai sopra 0,65 (una grigia
# e una rossa nello stesso posto: forma 0,88, separate dal colore), stessa auto mediana 0,71 (il sole cambia i colori).
# Quindi l'aspetto SUGGERISCE e RAGGRUPPA, non riconosce: la notifica si toglie solo con la targa.
ASPECT_HINT = 0.72        # «somiglia a» su Telegram e raggruppamento nell'analisi dei veicoli che tornano
ASPECT_SHOW = 0.66        # suggerimenti nella scheda forense (la decisione e' dell'utente)


class Aspect:
    _inst = None
    _lock = threading.Lock()

    def __init__(self):
        os.environ.setdefault("HF_HOME", str(percorsi.modelli() / "hf"))
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        import torch
        from transformers import AutoImageProcessor, AutoModel
        ev = sys.modules.get("events")
        lock = getattr(ev, "MODEL_LOAD_LOCK", None) or threading.Lock()
        with lock:              # un caricamento di modelli alla volta (transformers non e' sicuro fra thread)
            self.proc = AutoImageProcessor.from_pretrained("facebook/dinov2-small")
            self.model = AutoModel.from_pretrained("facebook/dinov2-small").eval()
        self.torch = torch
        self.lock = threading.Lock()

    @classmethod
    def get(cls):
        with cls._lock:
            if cls._inst is None:
                cls._inst = Aspect()
            return cls._inst

    def print_of(self, crops_bgr: list) -> dict | None:
        """Impronta di un veicolo da piu' ritagli BGR: forma (768 valori), colore (52), infrarosso."""
        import numpy as np
        from PIL import Image
        imgs = [Image.fromarray(c[:, :, ::-1]) for c in crops_bgr if c.size]
        if not imgs:
            return None
        imgs = imgs[:8]
        with self.lock, self.torch.no_grad():
            batch = imgs + [i.transpose(Image.FLIP_LEFT_RIGHT) for i in imgs]
            o = self.model(**self.proc(images=batch, return_tensors="pt"))
            e = self.torch.cat([o.last_hidden_state[:, 0], o.last_hidden_state[:, 1:].mean(1)], 1).mean(0).numpy()
        e = e / (np.linalg.norm(e) or 1.0)
        hs = [color_hist(i) for i in imgs]
        ir = sum(is_ir(i) for i in imgs) > len(imgs) / 2
        return {"forma": e.astype(np.float32), "colore": np.mean(hs, axis=0).astype(np.float32), "ir": bool(ir)}


def is_ir(img) -> bool:
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(int)
    return bool(np.abs(a[..., 0] - a[..., 1]).mean() < 3 and np.abs(a[..., 1] - a[..., 2]).mean() < 3)


def color_hist(img):
    """Istogramma della carrozzeria: tinta x saturazione dove c'e' colore, luminosita' per i grigi (52 valori)."""
    import numpy as np
    w, h = img.size
    c = np.asarray(img.crop((w * .1, h * .2, w * .9, h * .85)).convert("HSV")).reshape(-1, 3).astype(float)
    hb = (c[:, 0] / 256 * 12).astype(int)
    sb = np.clip((c[:, 1] / 256 * 4).astype(int), 0, 3)
    vb = np.clip((c[:, 2] / 256 * 4).astype(int), 0, 3)
    idx = np.where(c[:, 1] > 50, hb * 4 + sb, 48 + vb)
    H = np.bincount(idx, minlength=52).astype(float)
    return H / max(H.sum(), 1.0)


def aspect_similarity(a: dict, b: dict) -> float | None:
    """0..1; None se le due impronte sono di regimi diversi (colori / infrarosso)."""
    import numpy as np
    if not a or not b or bool(a["ir"]) != bool(b["ir"]):
        return None
    d = max(0.0, float(np.dot(a["forma"], b["forma"])))
    c = float(np.minimum(a["colore"], b["colore"]).sum())
    return (d * c) ** 0.5


def prints_dir(cfg: dict, event: str) -> Path:
    return forense_dir(cfg) / "veicoli_impronte" / event.rsplit("_", 2)[-2][:7]


def save_prints(cfg: dict, event: str, prints: dict):
    import numpy as np
    d = prints_dir(cfg, event)
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d.parent, 0o700)
    arrs = {}
    for vid, pr in prints.items():
        arrs[f"{vid}__forma"], arrs[f"{vid}__colore"] = pr["forma"], pr["colore"]
        arrs[f"{vid}__ir"] = np.array([pr["ir"]])
    tmp = d / f".{event}.npz.tmp"
    with open(tmp, "wb") as f:
        np.savez_compressed(f, **arrs)
    os.chmod(tmp, 0o600)
    tmp.replace(d / f"{event}.npz")


_print_cache: dict[str, dict] = {}


def load_prints(cfg: dict, event: str) -> dict:
    if event in _print_cache:
        return _print_cache[event]
    import numpy as np
    out: dict[str, dict] = {}
    try:
        with np.load(prints_dir(cfg, event) / f"{event}.npz") as z:
            for k in z.files:
                vid, _, part = k.partition("__")
                out.setdefault(vid, {})[part] = bool(z[k][0]) if part == "ir" else z[k]
    except FileNotFoundError:
        return {}
    except Exception as e:
        log.warning("veicoli: impronta di %s non letta: %s", event, e)
        return {}
    out = {k: v for k, v in out.items() if {"forma", "colore", "ir"} <= v.keys()}
    if len(_print_cache) > 4000:
        _print_cache.clear()
    _print_cache[event] = out
    return out


def identities(cfg: dict, days: int = 90) -> dict[tuple[str, str], str]:
    """(evento, veicolo dell'evento) -> veicolo identificato (V-xxxx): dalla targa letta, dalle associazioni fatte
    nella scheda forense (ultima vince, «togli» la annulla) e dai voti di Telegram «per nome» / «✓ E' …»."""
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    known = {v["id"]: v for v in known_list(cfg)}
    out: dict[tuple[str, str], str] = {}
    rows = registro_eventi.read(cfg, start, end, kinds=("veicolo",))
    for r in rows:
        for v in r.get("veicoli", []):
            k = match_known(cfg, v.get("targa"), tipo=v.get("tipo"), colore=v.get("colore"))
            if k:
                out[(r["evento"], v["id"])] = k["id"]
    single = {r["evento"]: r["veicoli"][0]["id"] for r in rows if len(r.get("veicoli") or []) == 1}
    for ev, chats in votes(cfg, start, end).items():
        ids = Counter(x.get("veicolo") for x in chats.values() if x.get("veicolo") in known)
        if ids and ev in single and (ev, single[ev]) not in out:
            out[(ev, single[ev])] = ids.most_common(1)[0][0]
    for r in registro_eventi.read(cfg, start, end, kinds=("v_associato",), reg=registro_eventi.SESSIONE):
        key = (r["evento"], r.get("vid") or single.get(r["evento"], "v?"))
        if r.get("veicolo") and r["veicolo"] in known:
            out[key] = r["veicolo"]
        else:
            out.pop(key, None)
    return {k: v for k, v in out.items() if v in known}


def gallery(cfg: dict) -> dict[str, list[dict]]:
    """Veicolo identificato -> impronte dei suoi passaggi."""
    g: dict[str, list[dict]] = {}
    for (ev, vid), kid in identities(cfg).items():
        pr = load_prints(cfg, ev).get(vid)
        if pr:
            g.setdefault(kid, []).append(pr)
    return g


def suggest(cfg: dict, event: str, vid: str, k: int = 3, threshold: float = ASPECT_SHOW, pr: dict | None = None) -> list[dict]:
    """Veicoli identificati e targhe lette in altri passaggi che somigliano a questo veicolo (forma e colore)."""
    pr = pr or load_prints(cfg, event).get(vid)
    if not pr:
        return []
    known = {v["id"]: v for v in known_list(cfg)}
    out = []
    for kid, prs in gallery(cfg).items():
        sims = [x for x in (aspect_similarity(pr, q) for q in prs) if x is not None]
        if sims and max(sims) >= threshold:
            kv = known.get(kid, {})
            out.append({"tipo": "veicolo", "veicolo": kid, "nome": kv.get("nome"), "targa": kv.get("targa"),
                        "categoria": kv.get("categoria"), "somiglianza": round(max(sims), 3), "passaggi": len(prs)})
    # targhe lette in altri passaggi non ancora identificate
    ident = set(identities(cfg).keys())
    end = dt.date.today()
    seen: dict[str, dict] = {}
    for r in registro_eventi.read(cfg, end - dt.timedelta(days=90), end, kinds=("veicolo",)):
        if r["evento"] == event:
            continue
        for v in r.get("veicoli", []):
            if not v.get("targa") or (r["evento"], v["id"]) in ident:
                continue
            q = load_prints(cfg, r["evento"]).get(v["id"])
            x = aspect_similarity(pr, q) if q else None
            if x is not None and x >= threshold and x > seen.get(v["targa"], {}).get("somiglianza", 0):
                seen[v["targa"]] = {"tipo": "targa", "targa": v["targa"], "evento": r["evento"], "quando": r["inizio"],
                                    "somiglianza": round(x, 3)}
    out += list(seen.values())
    out.sort(key=lambda x: -x["somiglianza"])
    return out[:k]


def associate(cfg: dict, event: str, vid: str, veicolo: str | None = None, targa: str | None = None,
              categoria: str | None = None) -> dict:
    """Associa il veicolo di un evento a un veicolo identificato (o a una targa: se nessuno ce l'ha nasce un veicolo
    identificato nuovo, categoria dalla classificazione o «sconosciuto»). veicolo=None e targa=None: toglie."""
    if targa:
        t = norm_plate(targa)
        if len(t) < 4:
            raise ValueError("targa troppo corta")
        k = next((x for x in known_list(cfg) if norm_plate(x.get("targa")) == t), None)
        if k is None:
            row = next((r for r in registro_eventi.read(cfg, kinds=("veicolo",)) if r["evento"] == event), None)
            v = next((x for x in (row or {}).get("veicoli", []) if x["id"] == vid), {})
            d = describe(v) if v else "veicolo"
            k = save_known(cfg, {"nome": d[:1].upper() + d[1:] + " " + t, "targa": t, "tipo": v.get("tipo"),
                                 "colore": v.get("colore"), "categoria": categoria if categoria in VCATS else "sco",
                                 "nota": f"targa associata a mano ({event})"})
        veicolo = k["id"]
    registro_eventi.append(cfg, {"tipo": "v_associato", "evento": event, "vid": vid, "veicolo": veicolo,
                                 "origine": "sessione"}, reg=registro_eventi.SESSIONE)
    return {"evento": event, "vid": vid, "veicolo": veicolo}


# --------------------------------------------------------------------------- inseguimento (servizio)
def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def _center(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _shift(a, b) -> float:
    (ax, ay), (bx, by) = _center(a), _center(b)
    return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5


def merge_vehicles(objs, thr: float) -> list[tuple[str, float, tuple]]:
    """Veicoli dagli oggetti del modello: un riquadro per veicolo (auto e autocarro sullo stesso furgone -> uno)."""
    cand = sorted([(lab, s, tuple(b)) for lab, s, b in objs if lab in LABELS and s >= thr and b[3] - b[1] >= MIN_H],
                  key=lambda x: -x[1])
    def inside(b, k) -> float:      # parte di b dentro k
        ix = max(0.0, min(b[2], k[2]) - max(b[0], k[0]))
        iy = max(0.0, min(b[3], k[3]) - max(b[1], k[1]))
        a_ = (b[2] - b[0]) * (b[3] - b[1])
        return ix * iy / a_ if a_ > 0 else 0.0
    first = []
    for lab, s, b in cand:          # stesso veicolo con due etichette (auto e autocarro): vale la piu' sicura
        if all(_iou(b, k[2]) < 0.6 for k in first):
            first.append((lab, s, b))
    out = []
    # piu' grandi prima: un pezzo dello stesso veicolo (riquadro quasi tutto dentro uno piu' grande) non e' un altro veicolo
    for lab, s, b in sorted(first, key=lambda x: -(x[2][2] - x[2][0]) * (x[2][3] - x[2][1])):
        if all(inside(b, k[2]) < 0.75 for k in out):
            out.append((lab, s, b))
    return sorted(out, key=lambda x: -x[1])


class Track:
    _n = 0

    def __init__(self, label, score, box, t, parked: bool):
        Track._n += 1
        self.id = f"v{Track._n}"
        self.labels = Counter({label: score})
        self.box = box
        self.anchor = box                 # posizione dell'ultima sosta (o della comparsa)
        self.t_first = self.t_seen = t
        self.parked = parked              # c'era gia' all'avvio dell'analisi
        self.moving = False
        self.ever_moved = False
        self.move_hits = 0
        self.history: list[tuple[float, tuple]] = [(t, box)]
        self.max_score = score
        self.best = None                  # (area, img, box): vista migliore per la foto e il colore
        self.start_box = box
        self.stop_box = None
        self.in_event = False
        self.stood = parked               # era fermo prima di muoversi (partenza/manovra) o e' arrivato muovendosi
        self.path: list = []

    def label(self) -> str:
        return self.labels.most_common(1)[0][0]

    def update(self, label, score, box, t, img, w, h):
        self.labels[label] += score
        self.max_score = max(self.max_score, score)
        self.box, self.t_seen = box, t
        self.history.append((t, box))
        while self.history and t - self.history[0][0] > STOP_S + 1:
            self.history.pop(0)
        bw = box[2] - box[0]
        # spostato rispetto alla sosta e con la stessa grandezza (una persona davanti a un'auto ferma la «accorcia»:
        # il riquadro cambia grandezza, non e' un movimento)
        a_area = (self.anchor[2] - self.anchor[0]) * (self.anchor[3] - self.anchor[1])
        ratio = (bw * (box[3] - box[1])) / a_area if a_area > 0 else 1.0
        # 22/11: di notte un'auto parcheggiata al limite dell'infrarosso, vista a intermittenza con il riquadro che cambia
        # grandezza, sembrava arrivare e ripartire (10 falsi eventi): la grandezza deve restare simile SEMPRE, lo
        # spostamento essere di mezza larghezza e crescere da un fotogramma all'altro (un riquadro che oscilla no)
        sh = _shift(box, self.anchor)
        grow = sh >= getattr(self, "_last_shift", 0.0) - 0.05 * bw
        self._last_shift = sh
        prev = self.history[-2][1] if len(self.history) >= 2 else box
        pa = (prev[2] - prev[0]) * (prev[3] - prev[1])
        step_ratio = (bw * (box[3] - box[1])) / pa if pa > 0 else 1.0      # grandezza simile al fotogramma prima
        moved = (sh > max(0.5 * (self.anchor[2] - self.anchor[0]), 25) and _iou(box, self.anchor) < 0.5
                 and 0.75 <= step_ratio <= 1.33 and grow and score >= 0.55)
        if not self.moving:
            self.move_hits = self.move_hits + 1 if moved else 0
            if self.move_hits >= MOVE_FRAMES and len(self.history) >= MOVE_FRAMES + 2:
                self.moving = self.ever_moved = True
                self.start_box = self.anchor
                self.stop_box = None            # riparte: la sosta precedente non e' piu' la fine del percorso
                self.stood = self.stood or (t - self.t_first) > 2.0
        else:
            old = [b for tt, b in self.history if t - tt >= STOP_S]
            if old and _iou(old[-1], box) >= 0.85 and _shift(old[-1], box) < max(0.06 * bw, 6):
                self.moving = False
                self.anchor = self.stop_box = box
                self.move_hits = 0
        edge = box[0] <= 2 or box[1] <= 2 or box[2] >= w - 2 or box[3] >= h - 2
        area = (box[2] - box[0]) * (box[3] - box[1]) * (0.5 if edge else 1.0)
        if self.in_event and (self.best is None or area >= self.best[0]):
            self.best = (area, img, box)


class VehicleClip:
    def __init__(self, root: Path, cam: str, wall_first: dt.datetime, head: bytes, t_first: float, t_head: float):
        day = wall_first.date()
        self.wall_start = wall_first - dt.timedelta(seconds=max(0.0, t_first - t_head))
        self.wall_first = wall_first
        self.dir = root / cam / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}" / "VEICOLI"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.base = self.dir / f"{cam}_{wall_first:%Y-%m-%d_%H-%M-%S}"
        self.ts_path = self.base.with_suffix(".ts")
        self.fh = open(self.ts_path, "wb")
        self.fh.write(head)
        self.t_first = t_first
        self.t_head = t_head
        self.t_last_move = t_first
        self.tracks: dict[str, Track] = {}
        self.outcomes: dict[str, str] = {}

    def write(self, data: bytes):
        self.fh.write(data)

    def discard(self):
        try:
            self.fh.close()
        finally:
            self.ts_path.unlink(missing_ok=True)

    def close(self, ffmpeg: str) -> Path:
        self.fh.close()
        mp4 = self.base.with_suffix(".mp4")
        utc = self.wall_start.astimezone(dt.timezone.utc)
        for tag in (["-tag:v", "hvc1"], []):
            r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(self.ts_path), "-map", "0",
                                "-c", "copy", *tag, "-metadata", f"creation_time={utc:%Y-%m-%dT%H:%M:%S.%f}Z",
                                "-movflags", "+faststart", str(mp4)], capture_output=True, timeout=120)
            if r.returncode == 0 and mp4.exists() and mp4.stat().st_size > 0:
                self.ts_path.unlink(missing_ok=True)
                return mp4
        mp4.unlink(missing_ok=True)
        return self.ts_path


class VehicleWatch:
    """Veicoli di una telecamera. update() a ogni fotogramma analizzato (dal ciclo di events.watch_camera); io = oggetto
    con open(t_from) -> (t_head, head) che fa scrivere lo stream nello spezzone, e detach() che smette."""

    def __init__(self, cam: dict, cfg: dict, name: str, root: Path, ffmpeg: str, now_fn, w: int, h: int,
                 stop_event=None):
        self.cfg, self.cam, self.name, self.root, self.ffmpeg, self.now_fn = cfg, cam, name, root, ffmpeg, now_fn
        self.stop_event = stop_event      # facoltativo: acceso = servizio in arresto (chiusura rapida in interrupt)
        self.s = settings(cfg)
        self.w, self.h = w, h
        self.tracks: list[Track] = []
        self.clip: VehicleClip | None = None
        self.t_start = None
        self.io = None

    def reset(self, io):
        """Nuovo collegamento allo stream: i veicoli visti nei primi secondi sono considerati parcheggiati."""
        self.io = io
        self.t_start = None
        self.tracks = []

    def update(self, t: float, img, objs):
        if self.t_start is None:
            self.t_start = t
        dets = merge_vehicles(objs, float(self.s["soglia"]))
        free = list(range(len(dets)))
        # abbinamento: prima i veicoli in movimento (spostamento atteso), poi i fermi
        for tr in sorted(self.tracks, key=lambda x: (not x.moving, -x.t_seen)):
            best, bs = None, 0.0
            for i in free:
                lab, s, b = dets[i]
                ov = _iou(tr.box, b)
                near = _shift(tr.box, b) < 0.6 * max(tr.box[2] - tr.box[0], b[2] - b[0])
                sc = ov + (0.3 if near else 0.0)
                if (ov >= 0.2 or (near and tr.moving)) and sc > bs:
                    best, bs = i, sc
            if best is not None:
                lab, s, b = dets[best]
                tr.update(lab, s, b, t, img, self.w, self.h)
                free.remove(best)
        for i in free:
            lab, s, b = dets[i]
            self.tracks.append(Track(lab, s, b, t, parked=t - self.t_start < WARMUP_S))
        # veicoli spariti
        keep = []
        for tr in self.tracks:
            gone = t - tr.t_seen
            if tr.moving and gone > LOST_S:
                if self.clip is not None and tr.id in self.clip.tracks:
                    self.clip.outcomes[tr.id] = "partenza" if tr.stood else "passaggio"
                continue
            if not tr.moving and gone > (PARKED_KEEP_S if tr.ever_moved or tr.parked or t - tr.t_first > 10 else LOST_S):
                continue
            keep.append(tr)
        self.tracks = keep
        # apertura / aggiornamento dell'evento
        moving = [tr for tr in self.tracks if tr.moving and t - tr.t_seen < LOST_S]
        if moving and self.clip is None and self.io is not None:
            t_from = min(tr.history[0][0] for tr in moving) - float(self.s["secondi_prima"])
            wall = self.now_fn() - dt.timedelta(seconds=time.monotonic() - t)
            self.clip = self.io.start(t_from, lambda head, t_head: VehicleClip(self.root, self.name, wall, head, t, t_head))
            log.info("[%s] VEICOLO in movimento: %s -> %s", self.name,
                     ", ".join(LABELS[tr.label()] for tr in moving), self.clip.base.name)
        if self.clip is not None:
            for tr in moving:
                if tr.id not in self.clip.tracks:
                    self.clip.tracks[tr.id] = tr
                    tr.in_event = True
                    tr.path = []
                self.clip.t_last_move = t
            for tid, tr in self.clip.tracks.items():
                if tr.t_seen == t and (not tr.path or t - self.clip.t_head - tr.path[-1][0] >= 0.5) and len(tr.path) < 400:
                    tr.path.append((round(t - self.clip.t_head, 2), [round(float(v), 1) for v in tr.box]))
                    if tr.best is None:
                        edge = 1.0
                        tr.best = ((tr.box[2] - tr.box[0]) * (tr.box[3] - tr.box[1]) * edge, img, tr.box)
            quiet = t - self.clip.t_last_move > float(self.s["secondi_quiete"])
            too_long = t - self.clip.t_first > float(self.s["durata_massima_secondi"])
            if quiet or too_long:
                self._finish(", durata massima" if too_long and not quiet else "")

    def interrupt(self, stopping: bool = False):
        """Stream interrotto o servizio in arresto (stopping, stop_event acceso o STOPPING del modulo): con il servizio
        che si ferma la chiusura e' rapida e nello stesso thread (un thread a parte verrebbe ucciso all'uscita)."""
        if self.clip is not None:
            stop = stopping or STOPPING or bool(self.stop_event is not None and self.stop_event.is_set())
            self._finish(", interruzione", quick=stop)
        self.io = None

    def _finish(self, reason: str, quick: bool = False):
        clip, self.clip = self.clip, None
        if self.io is not None:
            self.io.detach()
        for tr in clip.tracks.values():
            tr.in_event = False
            if tr.id not in clip.outcomes:
                if tr.moving:
                    clip.outcomes[tr.id] = "partenza" if tr.stood else "passaggio"
                else:
                    clip.outcomes[tr.id] = "manovra" if tr.stood else "arrivo"
        # manovra di pochi centimetri (riquadro che oscilla): non e' un evento
        # e ogni esito vuole un percorso vero: almeno 0,8 larghezze fra dove si e' mosso e dove si e' fermato o e' sparito
        # (22/11: un'auto parcheggiata vista a intermittenza nel buio non deve mai diventare «arrivo» o «partenza»)
        def travelled(tr):
            end = tr.stop_box if tr.stop_box is not None else tr.box
            return _shift(tr.start_box, end) / max(1.0, tr.start_box[2] - tr.start_box[0])
        items = [(tid, tr, clip.outcomes[tid], tr.best) for tid, tr in clip.tracks.items()
                 if travelled(tr) >= (0.8 if clip.outcomes[tid] != "manovra" else 0.5)]
        for tr in clip.tracks.values():
            tr.best = None          # le immagini restano solo nel thread di chiusura
        if not items:
            clip.discard()
            log.info("[%s] veicolo: solo un piccolo spostamento, evento scartato", self.name)
            return
        if quick:
            self._close(clip, items, reason, quick=True)
            return
        th = threading.Thread(target=self._close, args=(clip, items, reason), daemon=True, name=f"veicolo-{self.name}")
        # avviato e registrato insieme sotto il lucchetto: in CLOSING solo thread gia' avviati (un join su un thread
        # non avviato solleva RuntimeError); la discard del thread prende lo stesso lucchetto, quindi viene dopo la add
        with _closing_lock:
            th.start()
            CLOSING.add(th)

    def _close(self, clip: VehicleClip, items, reason: str, quick: bool = False):
        try:
            close_event(self.cfg, self.cam, self.name, self.root, self.ffmpeg, clip, items, reason, self.w, quick=quick)
        except Exception as e:
            log.exception("[%s] veicolo: chiusura non riuscita: %s", self.name, e)
        finally:
            with _closing_lock:
                CLOSING.discard(threading.current_thread())


# chiusure in corso in sottofondo (10-20 s: fotogrammi nativi, targhe, aspetto) e arresto del servizio
STOPPING = False            # servizio in arresto: va acceso insieme a stop_event (prima che le camere si fermino)
CLOSING: set = set()        # thread delle chiusure normali in corso (li aspetta wait_closing)
_closing_lock = threading.Lock()


def wait_closing(max_s: float = 5.0) -> int:
    """All'arresto del servizio: aspetta, al massimo max_s in tutto, le chiusure dei veicoli gia' in corso. Torna quante
    sono rimaste a meta'."""
    end = time.monotonic() + max_s
    with _closing_lock:
        ths = list(CLOSING)
    ths = [th for th in ths if th.ident is not None]     # mai join su un thread non ancora avviato
    for th in ths:
        th.join(max(0.0, end - time.monotonic()))
    return sum(1 for th in ths if th.is_alive())


def _save_photo(base: Path, img, boxes):
    from PIL import ImageDraw
    img = img.copy()
    d = ImageDraw.Draw(img)
    for text, (x0, y0, x1, y1) in boxes:
        d.rectangle((x0, y0, x1, y1), outline=(255, 170, 0), width=4)
        d.text((x0 + 4, max(0, y0 - 14)), text, fill=(255, 170, 0))
    out = base.with_suffix(".jpg")
    tmp = out.with_name("." + out.name + ".tmp")
    img.save(tmp, format="JPEG", quality=85)
    tmp.replace(out)
    return out


def _centrale_ok(cfg: dict, s: dict) -> bool:
    """Come per le persone note: si silenzia solo con la centrale letta «disarmata» da meno di 45 s."""
    if not s.get("mai_con_centrale_armata", True):
        return True
    al = cfg.get("allarme_tuya") or {}
    if not all(al.get(k) and "INSERISCI" not in str(al.get(k)) for k in ("device_id", "ip", "local_key")):
        return True
    import events
    events.start_centrale_poll(cfg)
    return events._centrale.get("v") == "2" and time.monotonic() - events._centrale.get("t", -1e9) < 45


FEMININE = {"rosso": "rossa", "nero": "nera", "bianco": "bianca", "grigio": "grigia", "grigio scuro": "grigia scura",
             "giallo": "gialla", "azzurro": "azzurra"}


def describe(v: dict) -> str:
    """«auto rossa», «furgone bianco», «moto nera» (auto e moto sono femminili)."""
    s = v.get("tipo") or LABELS.get(v.get("etichetta"), "veicolo")
    c = v.get("colore")
    if c:
        s += " " + (FEMININE.get(c, c) if s in ("auto", "moto") else c)
    return s


def close_event(cfg, cam, name, root, ffmpeg, clip: VehicleClip, items, reason, analysis_w, quick: bool = False):
    """quick (servizio in arresto): solo spezzone mp4, foto, riga del registro e notifica avviata (puo' non arrivare
    se il processo esce prima: l'invio e' in un thread in sottofondo); niente fotogrammi nativi, targhe e aspetto
    (senza targa letta il veicolo non e' mai «noto»: la notifica parte come per gli sconosciuti)."""
    s = settings(cfg)
    path = clip.close(ffmpeg)
    vehicles = []
    photo_boxes = []
    best_img = None
    for tid, tr, outcome, best in items:
        img, box = (best[1], best[2]) if best else (None, tr.box)
        col = color_name(img, box) if img is not None else None
        v = {"id": tid, "etichetta": tr.label(), "tipo": LABELS.get(tr.label(), tr.label()), "colore": col,
             "esito": outcome, "punteggio_max": round(tr.max_score, 3),
             "riquadro_partenza": [round(float(x), 1) for x in tr.start_box],
             "riquadro_sosta": [round(float(x), 1) for x in tr.stop_box] if tr.stop_box and outcome in ("arrivo", "manovra") else None,
             "percorso": tr.path, "durata_s": round(tr.t_seen - min(p[0] for p in tr.path) - clip.t_head, 1) if tr.path else None}
        vehicles.append(v)
        if img is not None and (best_img is None or best[0] > best_img[0]):
            best_img = (best[0], img)
    if best_img is not None:
        img = best_img[1]
        W, H = img.size if hasattr(img, "size") and not hasattr(img, "shape") else (img.shape[1], img.shape[0])
        for (tid, tr, outcome, best), v in zip(items, vehicles):
            # solo i veicoli visti in QUESTO fotogramma (26/11: i riquadri presi da altri fotogrammi finivano su veicoli
            # parcheggiati); il loro riquadro va anche nell'archivio come «riquadro della foto»
            if best is not None and best[1] is img:
                photo_boxes.append((f"{describe(v)} {OUTCOME.get(v['esito'], '')}", best[2]))
                x0, y0, x1, y1 = best[2]
                v["riquadro_foto"] = [round(x0 / W, 4), round(y0 / H, 4), round(x1 / W, 4), round(y1 / H, 4)]
            else:
                v["riquadro_foto"] = None
        _save_photo(clip.base, img, photo_boxes)
    # ritagli a piena risoluzione lungo il percorso: targhe (solo se leggibili) e impronta dell'aspetto
    crops = {}
    if path.suffix == ".mp4" and not quick:
        try:
            crops = native_crops(path, vehicles, analysis_w)
        except Exception as e:
            log.warning("[%s] veicolo: fotogrammi non letti: %s", name, e)
    if crops and s.get("lettura_targhe", True) and available():
        try:
            plates = read_plates(crops, float(s["confidenza_minima_targa"]))
            for v in vehicles:
                v.update(plates.get(v["id"], {}))
        except Exception as e:
            log.warning("[%s] veicolo: targhe non lette: %s", name, e)
    prints = {}
    try:
        import volti
        for v in vehicles:
            lst = crops.get(v["id"]) or []
            step = max(1, len(lst) // 6)
            if lst:
                volti.wait_live()       # precedenza al riconoscimento dal vivo (persone note); fuori dal lucchetto
            pr = Aspect.get().print_of(lst[::step][:6]) if lst else None
            if pr:
                prints[v["id"]] = pr
        if prints:
            save_prints(cfg, clip.base.name, prints)
    except Exception as e:
        log.warning("[%s] veicolo: impronta dell'aspetto non calcolata: %s", name, e)
    main = max(vehicles, key=lambda v: (v.get("targa") is not None, v["esito"] != "manovra", v["punteggio_max"]),
               default=None)
    known = None
    for v in vehicles:
        k = match_known(cfg, v.get("targa"), prints.get(v["id"]), v.get("tipo"), v.get("colore"))
        if k:
            v["noto"] = {"id": k["id"], "nome": k.get("nome")}
            known = known or k
        elif v["id"] in prints:
            try:        # senza targa: solo un suggerimento dall'aspetto (mai per togliere la notifica)
                sg = [x for x in suggest(cfg, clip.base.name, v["id"], 1, ASPECT_HINT, prints[v["id"]]) if x["tipo"] == "veicolo"]
                if sg:
                    v["somiglia"] = {"id": sg[0]["veicolo"], "nome": sg[0]["nome"], "somiglianza": sg[0]["somiglianza"]}
            except Exception as e:
                log.warning("[%s] veicolo: confronto dell'aspetto: %s", name, e)
    # niente notifica solo per veicoli riconosciuti DALLA TARGA e non «sconosciuti da tenere d'occhio»
    all_known = bool(vehicles) and all(v.get("noto") and (next((x for x in known_list(cfg) if x["id"] == v["noto"]["id"]),
                                                               {}).get("categoria") in SAVE_CATS) for v in vehicles)
    wall0 = clip.wall_first
    try:
        import presenza
        dark = presenza.is_dark(presenza.settings(cfg), wall0)
    except Exception:
        dark = None
    silenced, why = False, None
    if all_known and s.get("noti_senza_notifica", True):
        if s.get("mai_col_buio", True) and (dark or any(v.get("colore") is None for v in vehicles)):
            why = "col buio si notifica comunque"
        elif not _centrale_ok(cfg, s):
            why = "centrale non disarmata: si notifica comunque"
        else:
            silenced = True
    dur = clip.t_last_move - clip.t_first
    jpg = clip.base.with_suffix(".jpg")
    rel = lambda p: str(p.relative_to(root)) if p is not None and p.exists() else None  # noqa: E731
    row = {"tipo": "veicolo", "evento": clip.base.name, "camera": name, "inizio": wall0.isoformat(timespec="seconds"),
           "fine": (wall0 + dt.timedelta(seconds=dur)).isoformat(timespec="seconds"), "durata_s": round(dur, 1),
           "chiusura": reason.strip(", ") or "normale", "veicoli": vehicles, "buio": dark,
           "noto": {"id": known["id"], "nome": known.get("nome")} if known else None,
           "silenziato": silenced, "motivo": why, "immagine": [analysis_w, int(analysis_w * 9 / 16)],
           "file": {"video": rel(path), "video_sha256": registro_eventi.file_sha(path) if path.exists() else None,
                    "foto": rel(jpg), "foto_sha256": registro_eventi.file_sha(jpg) if jpg.exists() else None}}
    if quick:
        row["chiusura_rapida"] = True       # servizio in arresto: targhe e aspetto non calcolati
    registro_eventi.append(cfg, row)
    what = ", ".join(f"{describe(v)} {OUTCOME.get(v['esito'], '')}" + (f" (targa {v['targa']})" if v.get("targa") else "")
                     for v in vehicles)
    log.info("[%s] veicolo chiuso (%.0f s%s): %s%s -> %s", name, dur, reason, what,
             f" · noto: {known.get('nome')}" if known else "", path.name)
    import telegram
    # 26/11 (l'autore): notificano solo «accecamento» ed «estraneo» (notifiche.py); i veicoli restano per l'analisi forense
    tg_on = False
    if silenced:
        log.info("[%s] veicolo noto (%s): notifica non inviata", name, known.get("nome"))
        return
    if not tg_on or not jpg.exists():
        return
    hhmm = f"{wall0:%H:%M}"
    plate_txt = ""
    if main is not None:
        plate_txt = f"\nTarga: {main['targa']}" if main.get("targa") else (
            "\nTarga non letta (servizio in riavvio)" if quick else "\nTarga non leggibile")
    cap = f"{name}: {what} alle {hhmm}{plate_txt}"
    hint = None
    if known and not silenced:
        cap += f"\nRiconosciuto dalla targa: {known_label(cfg, known)}" + (f" ({why})" if why else "")
    elif main is not None and main.get("somiglia"):
        hint = main["somiglia"]
        cap += f"\nSomiglia a: {known_label(cfg, hint)} (forma e colore, {int(round(100 * hint['somiglianza']))}%)"
    ask_event(cfg, clip.base.name, name, jpg, cap, main or {}, known or hint)
    if path.suffix == ".mp4" and path.exists():
        telegram.notify_video(cfg, path, f"{name}: veicolo {hhmm} – spezzone di {dur + float(s['secondi_quiete']):.0f} s",
                              camera=name)


# --------------------------------------------------------------------------- Telegram
# Il questionario dei veicoli su Telegram e' stato tolto con la classificazione unica (25/11, si classifica solo
# nell'app): resta la foto senza pulsanti. Voti e decisioni vecchie (votes, session_decisions, identities, estimate)
# servono ancora alla migrazione nell'archivio degli elementi.
def known_label(cfg: dict, k: dict) -> str:
    """Nome del veicolo noto da mostrare a tutti (le foto arrivano anche ai vicini): quelli di casa non per nome."""
    full = next((v for v in known_list(cfg, all_=True) if v.get("id") == k.get("id")), k)
    if full.get("categoria") == "nos":
        return "un veicolo di casa"
    return (full.get("nome") or "il veicolo") + (" (sconosciuto gia' visto)" if full.get("categoria") == "sco" else "")


def ask_event(cfg: dict, event: str, camera: str, photo: Path, caption: str, main: dict, known: dict | None):
    """Foto del veicolo su Telegram (senza pulsanti) a chi vede la telecamera. Torna sempre None."""
    import telegram
    try:
        telegram.notify_photo(cfg, photo, caption, camera=camera)
    except Exception as ex:
        log.warning("[%s] veicolo: foto non inviata: %s", camera, ex)
    return None


# --------------------------------------------------------------------------- voti, stima, sessione
def votes(cfg: dict, start=None, end=None) -> dict[str, dict[str, dict]]:
    """evento -> chat -> ultimo voto (un «correggi» ritira il voto di quella chat)."""
    out: dict[str, dict[str, dict]] = {}
    for r in registro_eventi.read(cfg, start, end, kinds=("v_voto", "v_risposta")):
        ch = str(r.get("chat"))
        if r["tipo"] == "v_risposta":
            if r.get("passo") in ("correggi", "indietro", "chi", "nome", "suggerito"):
                out.get(r["evento"], {}).pop(ch, None)
            continue
        out.setdefault(r["evento"], {})[ch] = r
    return out


def estimate(cfg: dict, vs: dict) -> dict | None:
    if not vs:
        return None
    import classifica
    cnt = Counter(v.get("chi") for v in vs.values() if v.get("chi"))
    if not cnt:
        return None
    top = max(cnt.values())
    tied = [c for c, n in cnt.items() if n == top]
    chi = tied[0]
    if len(tied) > 1:
        own = classifica.owner_chat(cfg)
        ov = vs.get(own) if own else None
        chi = ov["chi"] if ov and ov.get("chi") in tied else min(tied, key=lambda c: VPRUDENCE.index(c))
    behav = [v.get("cosa") for v in vs.values() if v.get("cosa")]
    cosa = "S" if "S" in behav else ("T" if "T" in behav else ("N" if behav else None))
    veh = Counter(v.get("veicolo") for v in vs.values() if v.get("chi") == chi and v.get("veicolo"))
    return {"chi": chi, "cosa": cosa, "veicolo": veh.most_common(1)[0][0] if veh else None,
            "voti_totali": len(vs), "a_favore": cnt[chi]}


def session_decisions(cfg: dict, start=None, end=None) -> dict[str, dict]:
    out = {}
    for r in registro_eventi.read(cfg, start, end, kinds=("v_classificato",), reg=registro_eventi.SESSIONE):
        out[r["evento"]] = r
    return out


def classify_session(cfg: dict, event: str, chi: str, cosa: str | None, veicolo: str | None = None) -> dict:
    if chi not in VCATS:
        raise ValueError("categoria non valida")
    row = {"tipo": "v_classificato", "evento": event, "chi": chi, "cosa": cosa or None, "veicolo": veicolo or None,
           "origine": "sessione"}
    registro_eventi.append(cfg, row, reg=registro_eventi.SESSIONE)
    return row


def events_list(cfg: dict, days: int = 14) -> list[dict]:
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    rows = registro_eventi.read(cfg, start, end, kinds=("veicolo",))
    vs = votes(cfg, start, end)
    dec = session_decisions(cfg, start, end)
    root = Path(os.path.expanduser(str(cfg.get("cartella_registrazioni") or percorsi.registrazioni_predefinite())))
    ident = identities(cfg)
    kn = {v["id"]: v for v in known_list(cfg)}
    out = []
    for r in rows:
        e = dict(r)
        est = estimate(cfg, vs.get(r["evento"], {}))
        e["telegram"] = est
        e["sessione"] = dec.get(r["evento"])
        fin = dec.get(r["evento"]) or est
        e["classe"] = {"chi": fin.get("chi"), "cosa": fin.get("cosa"), "veicolo": fin.get("veicolo"),
                       "da": "sessione" if dec.get(r["evento"]) else "telegram"} if fin else None
        for k in ("video", "foto"):
            p = (r.get("file") or {}).get(k)
            e[k + "_path"] = str(root / p) if p and (root / p).exists() else None
        for v in e.get("veicoli", []):
            v.pop("percorso", None)
            v["descrizione"] = describe(v)
            kid = ident.get((r["evento"], v["id"]))
            if kid:
                v["associato"] = {"id": kid, "nome": kn.get(kid, {}).get("nome"), "targa": kn.get(kid, {}).get("targa"),
                                  "categoria": kn.get(kid, {}).get("categoria")}
        out.append(e)
    return out


# --------------------------------------------------------------------------- basisti
def basisti(cfg: dict, days: int = 30) -> dict:
    """Veicoli non di casa e non dei vicini che tornano, si fermano poco o passano piano. Identita': la targa (forte) o
    tipo + colore (indizio debole, molti veicoli si somigliano). Livello 0-3 con i motivi."""
    evs = events_list(cfg, days)
    known_ids = {v["id"]: v for v in known_list(cfg, all_=True)}
    persons = []
    try:
        end = dt.date.today()
        for r in registro_eventi.read(cfg, end - dt.timedelta(days=days), end, kinds=("esito",)):
            if r.get("verdetto") == "PERSONA":
                persons.append(r)
        import classifica
        pans = classifica.answers(cfg, end - dt.timedelta(days=days), end)
    except Exception:
        pans = {}
    groups: dict[str, dict] = {}
    loose = []          # senza targa ne' associazione: raggruppati per aspetto (forma e colore)
    for e in evs:
        cls = e.get("classe") or {}
        if cls.get("chi") in KNOWN_CATS or cls.get("chi") == "err":
            continue
        for v in e.get("veicoli", []):
            # identificato (targa, associazione) o noto al momento dell'evento: di casa e vicini restano fuori
            kid = (v.get("associato") or {}).get("id") or (v.get("noto") or {}).get("id")
            k = known_ids.get(kid) or match_known(cfg, v.get("targa"), tipo=v.get("tipo"), colore=v.get("colore")) or {}
            if k.get("categoria") in KNOWN_CATS and not k.get("archiviato"):
                continue
            if k.get("id"):
                key, strong = "V:" + k["id"], True
            elif v.get("targa"):
                key, strong = "T:" + v["targa"], True
            else:
                loose.append((e, v, cls))
                continue
            g = groups.setdefault(key, {"chiave": key, "targa": k.get("targa") or v.get("targa"), "tipo": v.get("tipo"),
                                        "colore": v.get("colore"), "forte": strong, "passaggi": [],
                                        "nome": k.get("nome")})
            g["passaggi"].append({"evento": e["evento"], "camera": e["camera"], "inizio": e["inizio"],
                                  "esito": v.get("esito"), "durata_s": v.get("durata_s"), "buio": e.get("buio"),
                                  "classe": cls or None, "foto_path": e.get("foto_path"),
                                  "sosta": v.get("riquadro_sosta"), "partenza": v.get("riquadro_partenza")})
    # gruppi per aspetto: stesso tipo e somiglianza >= ASPECT_HINT (a catena); indizio debole
    pr = [load_prints(cfg, e["evento"]).get(v["id"]) for e, v, _ in loose]
    parent = list(range(len(loose)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(loose)):
        for j in range(i + 1, len(loose)):
            if pr[i] and pr[j] and loose[i][1].get("tipo") == loose[j][1].get("tipo"):
                x = aspect_similarity(pr[i], pr[j])
                if x is not None and x >= ASPECT_HINT:
                    parent[find(i)] = find(j)
    for i, (e, v, cls) in enumerate(loose):
        key = f"A:{find(i)}"
        g = groups.setdefault(key, {"chiave": key, "targa": None, "tipo": v.get("tipo"), "colore": v.get("colore"),
                                    "forte": False, "passaggi": [], "nome": None})
        g["passaggi"].append({"evento": e["evento"], "camera": e["camera"], "inizio": e["inizio"],
                              "esito": v.get("esito"), "durata_s": v.get("durata_s"), "buio": e.get("buio"),
                              "classe": cls or None, "foto_path": e.get("foto_path"),
                              "sosta": v.get("riquadro_sosta"), "partenza": v.get("riquadro_partenza")})
    out = []
    for g in groups.values():
        ps = sorted(g["passaggi"], key=lambda p: p["inizio"])
        reasons, score = [], 0
        dayset = {p["inizio"][:10] for p in ps}
        if g["forte"] and len(ps) >= 2:
            score += 2 if len(dayset) >= 2 else 1
            reasons.append(f"stessa targa vista {len(ps)} volte in {len(dayset)} giorni")
        elif not g["forte"] and len(dayset) >= 2:
            score += 1
            reasons.append(f"{describe(g)} dall'aspetto simile (forma e colore) visto in {len(dayset)} giorni: indizio debole")
        # sosta breve: arrivo e poi partenza dallo stesso posto entro 20 minuti
        for a in ps:
            if a["esito"] != "arrivo" or not a.get("sosta"):
                continue
            ta = dt.datetime.fromisoformat(a["inizio"])
            for b in ps:
                tb = dt.datetime.fromisoformat(b["inizio"])
                if b["esito"] == "partenza" and b["camera"] == a["camera"] and 0 < (tb - ta).total_seconds() <= 1200 \
                        and _iou(a["sosta"], b.get("partenza") or [0, 0, 0, 0]) >= 0.4:
                    score += 1
                    reasons.append(f"sosta breve di {int((tb - ta).total_seconds() // 60) or 1} min il {ta:%d/%m alle %H:%M}")
                    break
        slow = [p for p in ps if p["esito"] == "passaggio" and (p.get("durata_s") or 0) >= 20]
        if slow:
            score += 1
            reasons.append(f"{len(slow)} passaggi lenti (>= 20 s)")
        night = [p for p in ps if p.get("buio")]
        if night and (len(ps) >= 2 or score):
            score += 1
            reasons.append(f"{len(night)} volte col buio")
        sus = [p for p in ps if (p.get("classe") or {}).get("cosa") in ("S", "T")]
        if sus:
            score += 2 if any((p["classe"] or {}).get("cosa") == "S" for p in sus) else 1
            reasons.append("comportamento votato sospetto/ambiguo")
        # persone sconosciute nei minuti vicini
        near = 0
        for p in ps:
            tp = dt.datetime.fromisoformat(p["inizio"])
            for r in persons:
                try:
                    tr = dt.datetime.fromisoformat(r["inizio"])
                except Exception:
                    continue
                if abs((tr - tp).total_seconds()) <= 180:
                    a = (pans.get(r["evento"]) or {})
                    if a.get("chi") in (None, "sco", "dub"):
                        near += 1
                        break
        if near:
            score += 1
            reasons.append(f"{near} volte con una persona non riconosciuta nei 3 minuti vicini")
        level = 0 if score <= 0 else 1 if score <= 2 else 2 if score <= 4 else 3
        g.update(passaggi=ps, livello=level, punteggio=score, motivi=reasons, giorni=len(dayset))
        out.append(g)
    out.sort(key=lambda g: (-g["livello"], -g["punteggio"], -len(g["passaggi"])))
    return {"giorni": days, "gruppi": out, "eventi": len(evs)}


# --------------------------------------------------------------------------- riga di comando
def _cfg() -> dict:
    p = str(percorsi.config())
    return json.loads(Path(p).read_text())


def main(argv: list[str]) -> int:
    cfg = _cfg()
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "--eventi":
        print(json.dumps(events_list(cfg, int(argv[1]) if len(argv) > 1 else 14), ensure_ascii=False))
    elif cmd == "--noti":
        print(json.dumps(known_list(cfg), ensure_ascii=False))
    elif cmd == "--salva-noto":
        print(json.dumps(save_known(cfg, json.loads(sys.stdin.read())), ensure_ascii=False))
    elif cmd == "--togli-noto":
        print(json.dumps({"ok": archive_known(cfg, argv[1])}))
    elif cmd == "--classifica":
        print(json.dumps(classify_session(cfg, argv[1], argv[2], argv[3] if len(argv) > 3 else None,
                                          argv[4] if len(argv) > 4 else None), ensure_ascii=False))
    elif cmd == "--suggerisci":
        print(json.dumps(suggest(cfg, argv[1], argv[2]), ensure_ascii=False))
    elif cmd == "--associa":
        a = dict(zip(argv[3::2], argv[4::2]))
        print(json.dumps(associate(cfg, argv[1], argv[2], veicolo=a.get("--veicolo"), targa=a.get("--targa"),
                                   categoria=a.get("--categoria")), ensure_ascii=False))
    elif cmd == "--togli-associazione":
        print(json.dumps(associate(cfg, argv[1], argv[2]), ensure_ascii=False))
    elif cmd == "--basisti":
        print(json.dumps(basisti(cfg, int(argv[1]) if len(argv) > 1 else 30), ensure_ascii=False))
    elif cmd == "--targhe":
        import cv2
        import volti
        reader = PlateReader.get()
        for t, fr in volti.frames_at(Path(argv[1]), [k * 1.0 for k in range(int(argv[2]) if len(argv) > 2 else 20)]):
            r = reader.read(fr)
            if r:
                print(f"t={t:.0f}s", r)
        del cv2
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(main(sys.argv[1:]))
