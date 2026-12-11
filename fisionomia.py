"""Riconoscimento fisionomico, IN PROVA (21/11/2026; richiesta dell'autore: oltre al volto, che da lontano non basta,
un'indicazione della probabilita' che una figura sia una persona gia' riconosciuta, dalle proporzioni del corpo e dai
vestiti).

Per ogni evento PERSONA chiuso, in sottofondo sul processore (la GPU resta alla sorveglianza), dopo il volto:
  1. fotogrammi alla risoluzione NATIVA dello spezzone lungo il percorso della persona (riga «esito»), al massimo 16;
     ritaglio del riquadro con un po' di margine; la banda dell'orologio in alto e' coperta;
  2. punti del corpo con ViTPose (17 punti COCO): servono a scartare i ritagli senza una persona intera e a misurare
     le proporzioni (gambe/busto, spalle/busto, fianchi/spalle) e la statura relativa (altezza in pixel divisa per
     quella attesa in quel punto dell'immagine, da un modello del pavimento imparato per camera dai percorsi);
  3. aspetto (vestiti, colori, corporatura vista) con due modelli di re-identificazione indipendenti:
     CLIP-ReID ViT-B/16 (MSMT17) e OSNet-AIN x1.0 (MSMT17+Duke+CUHK, fatto per camere mai viste);
  4. confronto con gli eventi gia' classificati (Telegram o sessione): eventi piu' simili e, per le persone
     conosciute (FORENSE/persone.json) e per le categorie (vicino, familiare...), una probabilita' indicativa.
Limiti dichiarati: l'aspetto dipende dai vestiti (affidabile nella stessa giornata, molto meno fra giorni diversi);
proporzioni e statura non dipendono dai vestiti ma sono rumorose a 100-200 pixel di altezza. L'esito di questa analisi
(alla chiusura) va solo nel registro (riga «fisionomia») e nella finestra. Le notifiche per le persone note le decide
invece `recognize_live` alla conferma (events.known_now, sezione persone_note del config). Impronte in
FORENSE/fisionomia/AAAA-MM/<evento>.npz (cartella 700, file 600, mai fuori dal Mac).

Uso: fisionomia.py --evento NOME        elabora un evento (prova; stampa il risultato senza scrivere il registro)
     fisionomia.py --simili NOME        eventi piu' simili a uno gia' elaborato
     fisionomia.py --prova-giornata AAAA-MM-GG   prova senza scrivere il registro (SENTIAVMS_FISIONOMIA_PROVA=cartella)
Nel servizio: enqueue alla chiusura di ogni evento PERSONA, backlog all'avvio (ultimi 14 giorni non elaborati).
"""
import datetime as dt
import importlib.util
import json
import logging
import os
import queue
import sys
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))

import registro_eventi as R  # noqa: E402

log = logging.getLogger("sentiavms")
MODELS = percorsi.modelli() / "fisionomia"
CLIP_W = MODELS / "clipreid_vitb16_msmt17.pth"
OSNET_W = MODELS / "osnet_ain_x1_0_ms_d_c.pth"
POSE_ID = "usyd-community/vitpose-base-simple"
MAX_FRAMES = 16          # fotogrammi lungo il percorso: tutti i ritagli utilizzabili entrano nell'impronta
TOP_CROPS = 99           # 21/11 sera: tenere solo i «migliori» (12 di 32, 8 di 16) peggiorava (conta la varieta' di pose); misurato con prove/prova_fisionomia.py
CLOCK_ROWS = 0.10        # come zone.CLOCK_ROWS: banda dell'orologio sovraimpresso in alto
MIN_H = 60               # altezza minima del ritaglio in pixel nativi
# punti COCO
NOSE, LSH, RSH, LHIP, RHIP, LKNEE, RKNEE, LANK, RANK = 0, 5, 6, 11, 12, 13, 14, 15, 16


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _safe_load(path: Path):
    """Pesi caricati SENZA eseguire codice dal file (weights_only); i numeri numpy dei vecchi salvataggi sono ammessi."""
    import numpy as np
    import torch
    allowed = [np.dtype] + [getattr(np.dtypes, n) for n in dir(np.dtypes) if n.endswith("DType")]
    try:
        allowed.append((np._core.multiarray.scalar, "numpy.core.multiarray.scalar"))
    except AttributeError:
        pass
    with torch.serialization.safe_globals(allowed):
        return torch.load(path, map_location="cpu", weights_only=True)


class Models:
    """CLIP-ReID + OSNet-AIN + ViTPose, sul processore, caricati una volta."""
    _inst = None
    _lock = threading.Lock()

    @classmethod
    def get(cls) -> "Models":
        with cls._lock:
            if cls._inst is None:
                cls._inst = cls()
            return cls._inst

    def __init__(self):
        os.environ.setdefault("HF_HOME", str(percorsi.modelli() / "hf"))
        try:        # un caricamento di modelli alla volta nel servizio (vedi events.MODEL_LOAD_LOCK)
            import events
            lock = events.MODEL_LOAD_LOCK
        except Exception:
            lock = threading.RLock()
        with lock:
            self._load_models()

    def _load_models(self):
        # CLIP-ReID: solo l'encoder dell'immagine (16x8 tasselli da 16 px su 256x128)
        cm = _load_module("clipreid_model", MODELS / "CLIP-ReID" / "model" / "clip" / "model.py")
        self.clip = cm.VisionTransformer(h_resolution=16, w_resolution=8, patch_size=16, stride_size=16, width=768,
                                         layers=12, heads=12, output_dim=512)
        sd = _safe_load(CLIP_W)
        sd = {k[len("image_encoder."):]: v for k, v in sd.items() if k.startswith("image_encoder.")}
        self.clip.load_state_dict(sd, strict=True)
        self.clip.float().eval()
        # OSNet-AIN
        om = _load_module("osnet_ain", MODELS / "osnet_ain.py")
        ck = _safe_load(OSNET_W)
        sd = {k.replace("module.", "", 1): v for k, v in ck["state_dict"].items()}
        n_cls = sd["classifier.weight"].shape[0]
        self.osnet = om.osnet_ain_x1_0(num_classes=n_cls, pretrained=False, loss="softmax")
        self.osnet.load_state_dict(sd, strict=True)
        self.osnet.eval()
        # ViTPose (punti del corpo)
        from transformers import AutoProcessor, VitPoseForPoseEstimation
        self.pose_proc = AutoProcessor.from_pretrained(POSE_ID, local_files_only=True)
        self.pose = VitPoseForPoseEstimation.from_pretrained(POSE_ID, local_files_only=True).eval()

    def _batch(self, crops, mean, std):
        import cv2
        import numpy as np
        import torch
        arr = []
        for c in crops:
            im = cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2RGB), (128, 256), interpolation=cv2.INTER_CUBIC)
            arr.append((im.astype(np.float32) / 255.0 - mean) / std)
        x = torch.from_numpy(np.stack(arr)).permute(0, 3, 1, 2).contiguous()
        return torch.cat([x, torch.flip(x, dims=[3])])          # con lo specchio: media delle due viste

    def embed(self, crops):
        """(CLIP-ReID n x 1280, OSNet n x 512), normalizzati."""
        import numpy as np
        import torch
        n = len(crops)
        with torch.inference_mode():
            x = self._batch(crops, np.array([0.5] * 3, np.float32), np.array([0.5] * 3, np.float32))
            _, x12, xp = self.clip(x)
            a = torch.cat([x12[:, 0], xp[:, 0]], dim=1)
            a = a[:n] + a[n:]
            x = self._batch(crops, np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32))
            b = self.osnet(x)
            b = b[:n] + b[n:]
        a = torch.nn.functional.normalize(a, dim=1).numpy()
        b = torch.nn.functional.normalize(b, dim=1).numpy()
        return a, b

    def keypoints(self, crops):
        """Per ritaglio: array 17 x 3 (x, y, fiducia) in pixel del ritaglio."""
        import cv2
        import numpy as np
        import torch
        from PIL import Image
        import volti
        out = []
        with torch.inference_mode():
            for c in crops:
                volti.wait_live()               # precedenza al riconoscimento dal vivo (persone note)
                im = Image.fromarray(cv2.cvtColor(c, cv2.COLOR_BGR2RGB))
                boxes = [[[0.0, 0.0, float(c.shape[1]), float(c.shape[0])]]]
                inp = self.pose_proc(im, boxes=boxes, return_tensors="pt")
                o = self.pose(**inp)
                r = self.pose_proc.post_process_pose_estimation(o, boxes=boxes)[0][0]
                kp = r["keypoints"].numpy()
                sc = r["scores"].numpy()
                out.append(np.concatenate([kp, sc[:, None]], axis=1))
        return out


# --------------------------------------------------------------------------- misure del corpo
def _mid(kp, i, j, conf):
    if kp[i, 2] >= conf and kp[j, 2] >= conf:
        return (kp[i, :2] + kp[j, :2]) / 2
    return None


def body_measures(kp, conf: float = 0.5) -> dict | None:
    """Proporzioni dai punti del corpo (solo se spalle e fianchi sono visibili). Rapporti senza unita'."""
    import numpy as np
    sh, hip = _mid(kp, LSH, RSH, conf), _mid(kp, LHIP, RHIP, conf)
    if sh is None or hip is None:
        return None
    torso = float(np.linalg.norm(sh - hip))
    if torso < 8:
        return None
    m = {"busto_px": torso,
         "spalle_busto": float(np.linalg.norm(kp[LSH, :2] - kp[RSH, :2])) / torso,
         "fianchi_spalle": float(np.linalg.norm(kp[LHIP, :2] - kp[RHIP, :2]))
         / max(1e-3, float(np.linalg.norm(kp[LSH, :2] - kp[RSH, :2])))}
    legs = []
    for h, k, a in ((LHIP, LKNEE, LANK), (RHIP, RKNEE, RANK)):
        if min(kp[h, 2], kp[k, 2], kp[a, 2]) >= conf:
            legs.append(float(np.linalg.norm(kp[h, :2] - kp[k, :2]) + np.linalg.norm(kp[k, :2] - kp[a, :2])))
    if legs:
        m["gambe_busto"] = max(legs) / torso
    # in piedi: busto quasi verticale e gambe distese (le proporzioni di chi e' chinato o seduto non valgono)
    v = (hip - sh) / torso
    m["in_piedi"] = bool(v[1] > 0.85 and m.get("gambe_busto", 0) > 1.3)
    return m


def crop_quality(crop, kp, visible: int) -> float:
    """0..~3: punti del corpo visibili, altezza (fino a 400 px nativi), corpo intero (caviglie), nitidezza."""
    import cv2
    h = crop.shape[0]
    g = cv2.cvtColor(cv2.resize(crop, (max(8, int(crop.shape[1] * 128 / max(h, 1))), 128)), cv2.COLOR_BGR2GRAY)
    sharp = float(cv2.Laplacian(g, cv2.CV_32F).var())
    whole = float(min(kp[LANK, 2], kp[RANK, 2]) >= 0.5 or max(kp[LANK, 2], kp[RANK, 2]) >= 0.7)
    return visible / 17 + min(h, 400) / 400 + 0.5 * whole + min(sharp, 600) / 600 * 0.5


# --------------------------------------------------------------------------- dati e percorsi
def rec_root(cfg: dict) -> Path:
    d = cfg.get("cartella_registrazioni") or cfg.get("output_dir") or str(percorsi.registrazioni_predefinite())
    return Path(os.path.expanduser(str(d)))


def prints_dir(cfg: dict, event: str) -> Path:
    day = event.rsplit("_", 2)[-2]
    return R.root(cfg, "fisionomia") / day[:7]


def crops_of(cfg: dict, row: dict):
    """(tempo, ritaglio BGR, riquadro nativo, dimensioni del fotogramma) lungo il percorso dell'evento."""
    import volti
    video = rec_root(cfg) / row["file"]["video"]
    path = row.get("percorso") or []
    if not video.exists() or not path:
        return
    # in sottofondo (lo chiama solo process): ffmpeg e ffprobe a priorita' bassa
    off = volti.row_offset(video, row, background=True)
    step = max(1, len(path) // MAX_FRAMES)
    pts = path[::step][:MAX_FRAMES]
    W0, H0 = row.get("immagine", [1920, 1080])
    times = [off + p[0] for p in pts]
    by_t = dict(zip(times, pts))        # un fotogramma non letto non deve spostare i riquadri dei successivi
    for t, fr in volti.frames_at(video, times, background=True):
        rel, box = by_t[t]
        H, W = fr.shape[:2]
        sx, sy = W / W0, H / H0
        x1, y1, x2, y2 = box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy
        if y2 - y1 < MIN_H:
            continue
        mx, my = 0.08 * (x2 - x1), 0.04 * (y2 - y1)
        X1, Y1 = int(max(0, x1 - mx)), int(max(0, y1 - my))
        X2, Y2 = int(min(W, x2 + mx)), int(min(H, y2 + my))
        crop = fr[Y1:Y2, X1:X2].copy()
        band = min(crop.shape[0], int(CLOCK_ROWS * H) - Y1)
        if band > 0:
            crop = clean_clock(crop, band)
        yield rel, crop, [x1, y1, x2, y2], (W, H)


def clean_clock(crop, band: int):
    """Cifre dell'orologio sovraimpresso (bianche con bordo nero) nella parte del ritaglio sotto la banda: ricostruite
    dai pixel vicini, cosi' la persona resta e le cifre non contano come «vestiti»."""
    import cv2
    import numpy as np
    top = crop[:band]
    white = (top.min(axis=2) > 215).astype(np.uint8)
    if not white.any():
        return crop
    mask = np.zeros(crop.shape[:2], np.uint8)
    mask[:band] = cv2.dilate(white, np.ones((5, 5), np.uint8), iterations=2)      # cifra + bordo nero
    return cv2.inpaint(crop, mask * 255, 5, cv2.INPAINT_TELEA)


# --------------------------------------------------------------------------- statura relativa (modello del pavimento)
def floor_model(cfg: dict, camera: str):
    """Altezza attesa di una persona in piedi in funzione della y dei piedi: h = a + b*y, imparata dai riquadri dei
    percorsi degli eventi PERSONA della camera (mediana per fasce di y, poi retta). None se i dati non bastano."""
    import numpy as np
    ys, hs = [], []
    for r in R.read(cfg, kinds=("esito",)):
        if r.get("camera") != camera or r.get("verdetto") != "PERSONA":
            continue
        W0, H0 = r.get("immagine", [1920, 1080])
        for _, b in r.get("percorso") or []:
            if b[3] < H0 * 0.98 and b[1] > H0 * CLOCK_ROWS:          # piedi e testa dentro l'immagine
                ys.append(b[3] / H0)
                hs.append((b[3] - b[1]) / H0)
    if len(ys) < 200:
        return None
    ys, hs = np.array(ys), np.array(hs)
    bins = np.quantile(ys, np.linspace(0, 1, 11))
    cy, ch = [], []
    for lo, hi in zip(bins[:-1], bins[1:]):
        sel = (ys >= lo) & (ys <= hi)
        if sel.sum() >= 15:
            cy.append(float(np.median(ys[sel])))
            ch.append(float(np.quantile(hs[sel], 0.75)))               # chi sta in piedi, non chinato
    if len(cy) < 4:
        return None
    b, a = np.polyfit(cy, ch, 1)
    return float(a), float(b)


# --------------------------------------------------------------------------- elaborazione di un evento
_floors: dict[str, tuple[float, object]] = {}


def floor_cached(cfg: dict, camera: str):
    import time
    t, fl = _floors.get(camera, (0.0, None))
    if time.time() - t > 3600:
        fl = floor_model(cfg, camera)
        _floors[camera] = (time.time(), fl)
    return fl


def process(cfg: dict, row: dict, floors: dict | None = None) -> dict | None:
    import numpy as np
    import volti
    items = list(crops_of(cfg, row))
    if not items:
        return None
    m = Models.get()                # modelli caricati solo se c'e' qualcosa da elaborare
    crops = [c for _, c, _, _ in items]
    kps = m.keypoints(crops)
    good, meas, heights = [], [], []
    fl = floors.get(row["camera"]) if floors is not None else floor_cached(cfg, row["camera"])
    for (rel, crop, box, (W, H)), kp in zip(items, kps):
        vis = int((kp[:, 2] >= 0.5).sum())
        if vis < 8:
            continue                                  # niente persona riconoscibile nel ritaglio (riquadro spostato)
        good.append((crop_quality(crop, kp, vis), crop))
        bm = body_measures(kp)
        if bm:
            meas.append(bm)
            if bm["in_piedi"] and fl and box[3] < 0.98 * H:
                exp = fl[0] + fl[1] * box[3] / H
                if exp > 0.02:
                    heights.append(((box[3] - box[1]) / H) / exp)
    res = {"tipo": "fisionomia", "evento": row["evento"], "camera": row["camera"], "in_prova": True,
           "ritagli": len(items), "utilizzabili": len(good), "infrarosso": row.get("infrarosso"),
           "proporzioni": {}, "statura_relativa": None, "simili": [], "stime": []}
    if len(good) < 1:          # (21/11 sera) basta un ritaglio con la persona intera: anche i passaggi brevi contano
        res["esito"] = "non determinato (persona poco visibile)"
        return res
    # qualita' dei ritagli (grandezza, corpo intero, nitidezza) solo come informazione nel registro: tenere solo i
    # migliori peggiorava il riconoscimento (21/11 sera, prova_fisionomia: conta la varieta' di pose lungo il passaggio)
    good.sort(key=lambda x: x[0], reverse=True)
    res["qualita_media"] = round(float(np.mean([q for q, _ in good[:TOP_CROPS]])), 3)
    good = [c for _, c in good[:TOP_CROPS]]
    volti.wait_live()               # precedenza al riconoscimento dal vivo (persone note)
    a, b = m.embed(good)
    stand = [x for x in meas if x["in_piedi"]] or meas
    prop = {}
    for k in ("gambe_busto", "spalle_busto", "fianchi_spalle"):
        v = [x[k] for x in stand if k in x]
        if len(v) >= 2:
            prop[k] = round(float(np.median(v)), 3)
    res["proporzioni"] = prop
    if len(heights) >= 2:
        res["statura_relativa"] = round(float(np.median(heights)), 3)
    d = prints_dir(cfg, row["evento"])
    d.mkdir(parents=True, exist_ok=True)
    for p in (d, d.parent):
        try:
            os.chmod(p, 0o700)
        except OSError:
            pass
    f = d / f"{row['evento']}.npz"
    np.savez(f, clip=a.astype(np.float16), osnet=b.astype(np.float16),
             prop=np.array([prop.get("gambe_busto", np.nan), prop.get("spalle_busto", np.nan),
                            prop.get("fianchi_spalle", np.nan)], np.float32),
             statura=np.array([res["statura_relativa"] if res["statura_relativa"] is not None else np.nan], np.float32),
             ir=np.array([bool(row.get("infrarosso"))]))
    os.chmod(f, 0o600)
    res.update(compare(cfg, row["evento"]))
    return res


# --------------------------------------------------------------------------- confronto
def load_print(cfg: dict, event: str):
    import numpy as np
    f = prints_dir(cfg, event) / f"{event}.npz"
    if not f.exists():
        return None
    z = np.load(f)
    return {"clip": z["clip"].astype(np.float32), "osnet": z["osnet"].astype(np.float32), "prop": z["prop"],
            "statura": float(z["statura"][0]), "ir": bool(z["ir"][0])}


def _mean(x):
    import numpy as np
    v = x.mean(0)
    return v / max(float(np.linalg.norm(v)), 1e-6)


def similarity(p: dict, q: dict) -> dict:
    """Somiglianze fra due eventi: aspetto (due modelli, media dei vettori dell'evento), proporzioni, statura."""
    import numpy as np
    s = {"clip": round(float(_mean(p["clip"]) @ _mean(q["clip"])), 3),
         "osnet": round(float(_mean(p["osnet"]) @ _mean(q["osnet"])), 3)}
    pp, qq = p["prop"], q["prop"]
    ok = ~(np.isnan(pp) | np.isnan(qq))
    if ok.any():
        s["proporzioni"] = round(float(np.mean(np.abs(pp[ok] - qq[ok]) / np.maximum(1e-3, (pp[ok] + qq[ok]) / 2))), 3)
    if not (np.isnan(p["statura"]) or np.isnan(q["statura"])):
        s["statura"] = round(abs(p["statura"] - q["statura"]), 3)
    return s


def labels(cfg: dict) -> dict[str, dict]:
    """Classificazione di ogni evento: la sessione vale sopra Telegram (stima dei voti)."""
    import classifica
    out = {}
    import telegram
    admins = {str(e["utente"]).strip().lstrip("@").lower() for e in telegram.user_entries(cfg) if e.get("comandi")}
    for ev, a in classifica.answers(cfg).items():
        # fidata: almeno un voto con la stessa categoria da chi ha i comandi (il proprietario); i voti dei soli
        # vicini contano per la stima ma non bastano a far diventare «nota» una figura (revisione del 21/11)
        trusted = any(v.get("chi") == a.get("chi") and str(v.get("utente") or "").strip().lstrip("@").lower() in admins
                      for v in a.get("voti") or [])
        out[ev] = {"chi": a.get("chi"), "persona": a.get("persona"), "cosa": a.get("cosa"), "da": "telegram",
                   "sospetto": bool(a.get("sospetto")), "fidata": trusted, "multipla": bool(a.get("persone"))}
    for r in R.read(cfg, None, None, kinds=("classificato",), reg=R.SESSIONE):
        # piu' persone (anche della stessa categoria): l'aspetto dell'evento mescola persone diverse
        out[r["evento"]] = {"chi": r.get("chi"), "persona": r.get("persona"), "cosa": r.get("cosa"), "da": "sessione",
                            "fidata": True, "multipla": bool(r.get("persone"))}
    try:                    # classificazione unica (25/11): l'archivio degli elementi vale sopra Telegram e sessione
        import elementi
        out.update(elementi.store_labels(cfg))
    except Exception as e:
        log.warning("fisionomia: etichette dell'archivio elementi non lette: %s", e)
    return out


def probability(s: dict, same_day: bool) -> float:
    """Probabilita' indicativa che due eventi siano la stessa persona, dall'aspetto (media dei due modelli). Taratura
    del 21/11 (prove/prova_fisionomia.py): 37 eventi di 6 persone della stessa giornata, con p >= 0,8 nessuna coppia di
    persone diverse (0/904; 2/1808 lasciando fuori una persona alla volta) e 76% delle coppie della stessa persona.
    Fra giorni diversi i vestiti possono cambiare: la stima e' abbassata e NON e' tarata (servono passaggi classificati
    con la persona su piu' giorni). Proporzioni e statura relativa per ora solo come informazione (troppo rumorose a
    100-200 pixel: AUC 0,77 per le proporzioni, nessuna separazione per la statura)."""
    import math
    # SOLO clip e osnet: elementi._prob passa una somiglianza con queste due chiavi (vettori medi gia' calcolati)
    z = A0 + A_APP * (s["clip"] + s["osnet"]) / 2
    if not same_day:
        z -= CROSS_DAY_PENALTY
    return 1 / (1 + math.exp(-z))


A0, A_APP, CROSS_DAY_PENALTY = -31.84, 37.62, 2.0
TOP = 5


def gallery(cfg: dict) -> list[tuple[str, dict, dict]]:
    """Eventi classificati (tranne «Non so») con le impronte: (evento, impronta, classificazione)."""
    out = []
    for ev, l in labels(cfg).items():
        if l.get("chi") in (None, "dub"):
            continue
        q = load_print(cfg, ev)
        if q:
            out.append((ev, q, l))
    return out


def _names(cfg: dict) -> tuple[dict, dict]:
    import classifica
    try:
        import sessione
        persons = {p["id"]: p.get("nome") for p in sessione.load_persons(cfg)}
    except Exception:
        persons = {}
    try:
        import elementi
        persons.update(elementi.root_names(cfg))
    except Exception:
        pass
    return {k: v[0] for k, v in classifica.CATS.items()}, persons


def compare(cfg: dict, event: str, gal: list | None = None, names: tuple | None = None) -> dict:
    """Eventi classificati piu' simili e stima per persona conosciuta e per categoria (in prova)."""
    p = load_print(cfg, event)
    if not p:
        return {}
    cats, persons = names or _names(cfg)
    day = event.rsplit("_", 2)[-2]
    sims = []
    for ev, q, l in (gal if gal is not None else gallery(cfg)):
        if ev == event or q["ir"] != p["ir"]:
            continue
        s = similarity(p, q)
        same_day = ev.rsplit("_", 2)[-2] == day
        s["probabilita"] = round(probability(s, same_day), 3)
        sims.append({"evento": ev, **s, "stessa_giornata": same_day, "chi": l.get("chi"),
                     "chi_nome": cats.get(l.get("chi"), l.get("chi")), "persona": l.get("persona"),
                     "persona_nome": persons.get(l.get("persona")), "cosa": l.get("cosa")})
    sims.sort(key=lambda x: x["probabilita"], reverse=True)
    est: dict = {}
    for x in sims:
        key = ("persona", x["persona"], x["persona_nome"] or x["persona"]) if x.get("persona") \
            else ("categoria", x["chi"], x["chi_nome"])
        est.setdefault(key, []).append(x)
    stime = []
    for (kind, code, name), xs in est.items():
        # il passaggio piu' simile di quella persona/categoria: le probabilita' di eventi diversi non si sommano
        # (sono la stessa misura ripetuta)
        top = xs[0]
        stime.append({"tipo": kind, "codice": code, "nome": name, "probabilita": top["probabilita"],
                      "evento": top["evento"], "stessa_giornata": top["stessa_giornata"], "eventi": len(xs),
                      "sopra_50": sum(1 for x in xs if x["probabilita"] >= 0.5)})
    stime.sort(key=lambda x: x["probabilita"], reverse=True)
    best = stime[0] if stime else None
    if not best:
        esito = "nessun evento classificato da confrontare"
    elif best["probabilita"] >= 0.8:
        esito = f"probabilmente {best['nome']}"
    elif best["probabilita"] >= 0.5:
        esito = f"forse {best['nome']}"
    else:
        esito = "non somiglia agli eventi classificati"
    if best and best["probabilita"] >= 0.5 and not best["stessa_giornata"]:
        esito += " (altro giorno: i vestiti possono cambiare)"
    return {"simili": sims[:TOP], "stime": stime[:4], "esito": esito}


# --------------------------------------------------------------------------- persone note (notifiche non inviate)
KNOWN_CATS = ("io", "fam", "vic", "nota")
_known = {"t": 0.0, "items": []}
_known_lock = threading.Lock()


def _registry_stamp(cfg: dict) -> tuple:
    """Cambia a ogni classificazione: voti di Telegram scritti da questo processo (classifica.WRITES) e registro della
    sessione forense (scritto da sessione.py, si guarda la data di modifica). Le righe «esito» non contano."""
    import classifica
    try:
        d = R.root(cfg, "sessione")
        m = max((f.stat().st_mtime for f in d.glob("*.jsonl")), default=0.0)
    except Exception:
        m = 0.0
    try:
        import elementi
        db = elementi.db_path(cfg)
        m = max([m] + [p.stat().st_mtime for p in (db, db.with_name(db.name + "-wal")) if p.exists()])
    except Exception:
        pass
    return (classifica.WRITES, m)


def known_gallery(cfg: dict, max_age: float = 300.0) -> list[tuple[str, dict, dict]]:
    """Eventi classificati come persona nota (Sono io, familiare, vicino, persona nota) con comportamento normale (o non
    indicato), senza voti «sospetto» e con un'etichetta fidata (sessione forense o voto del proprietario): le figure per
    cui le notifiche possono non partire. Riletta quando cambiano i registri (al massimo ogni 10 s: un «Correggi» vale
    subito) e comunque ogni 5 minuti."""
    import time
    with _known_lock:
        age = time.time() - _known["t"]
        stamp = _registry_stamp(cfg)
        if age > max_age or (stamp != _known.get("stamp") and age > 10):
            items = []
            for ev, l in labels(cfg).items():
                if (l.get("chi") not in KNOWN_CATS or l.get("cosa") not in (None, "N") or l.get("sospetto")
                        or not l.get("fidata") or l.get("multipla")):
                    continue
                q = load_print(cfg, ev)
                if q:
                    items.append((ev, q, l))
            active, stats = curate(items)
            if any("nel_dataset" in x[2] for x in items):
                # REGOLA UNICA (11/12): le immagini con cui si riconosce una persona nota sono quelle del suo dataset
                # nell'archivio (elementi._settle_persons), le stesse che l'utente vede nella sua scheda
                active = [x for x in items if x[2].get("nel_dataset")]
            _known.update(t=time.time(), items=active, all=items, stats=stats, stamp=stamp)
        return _known["items"]


# --------------------------------------------------------------------------- arricchimento senza saturazione
# (21/11 sera, richiesta dell'autore: ogni passaggio classificato di una persona nota deve arricchire il suo dataset, ma
# solo finche' serve). Tutto resta su disco come prova; le immagini ATTIVE (quelle usate per riconoscere) sono scelte
# per varieta': un passaggio entra se la persona ne ha ancora poche o se porta un aspetto nuovo (vestiti, luce,
# telecamera, posa: probabilita' < NOVELTY con tutte le attive). Al massimo PER_DAY per giorno (un pomeriggio di andirivieni
# non deve riempire tutto) e MAX_ACTIVE per persona e regime di luce: oltre, il nuovo aspetto sostituisce l'attiva
# piu' vecchia (i vestiti cambiano con le stagioni). Stato: «in crescita» finche' gli ultimi passaggi portano novita',
# «completo» quando gli ultimi RECENT sono tutti doppioni (riprende da solo se arriva un aspetto nuovo).
MIN_ACTIVE, NOVELTY, PER_DAY, MAX_ACTIVE, RECENT = 6, 0.95, 8, 40, 5


def identity(l: dict) -> str:
    return f"persona:{l['persona']}" if l.get("persona") else f"categoria:{l.get('chi')}"


def curate(items: list) -> tuple[list, dict]:
    """(immagini attive, statistiche per identita'). Ordine cronologico (nome dell'evento), deterministico."""
    groups: dict = {}
    for ev, q, l in sorted(items, key=lambda x: x[0].rsplit("_", 2)[1] + x[0].rsplit("_", 1)[1]):
        groups.setdefault((identity(l), q["ir"]), []).append((ev, q, l))
    active, stats = [], {}
    for (ident, ir), xs in groups.items():
        act, per_day, history = [], {}, []
        for ev, q, l in xs:
            day = ev.rsplit("_", 2)[1]
            best = max((probability(similarity(q, a[1]), a[0].rsplit("_", 2)[1] == day) for a in act), default=0.0)
            novel = len(act) < MIN_ACTIVE or best < NOVELTY
            if novel and per_day.get(day, 0) < PER_DAY:
                if len(act) >= MAX_ACTIVE:
                    act.pop(0)                      # la piu' vecchia lascia il posto al nuovo aspetto
                act.append((ev, q, l))
                per_day[day] = per_day.get(day, 0) + 1
            history.append(novel)                   # «completo» solo se non porta novita' (non per il limite del giorno)
        active += act
        st = stats.setdefault(ident, {"totale": 0, "attive": 0, "stato": "in crescita", "eventi_attivi": []})
        st["totale"] += len(xs)
        st["attive"] += len(act)
        st["eventi_attivi"] += [a[0] for a in act]
        last = history[-RECENT:]
        if len(act) >= MIN_ACTIVE and len(last) >= RECENT and not any(last):
            st["stato"] = "completo"
    return active, stats


def dataset_stats(cfg: dict) -> dict:
    """Statistiche dell'ultima scelta delle immagini attive (per la scheda «Persone e oggetti»)."""
    known_gallery(cfg, max_age=0)
    return _known.get("stats") or {}


def recognize_live(cfg: dict, crops: list, ir: bool, today: str | None = None) -> dict | None:
    """Alla conferma della persona (ritagli dei fotogrammi votati «person», risoluzione dell'analisi): la persona nota
    o categoria piu' simile, con la probabilita' del passaggio piu' simile e quanti passaggi classificati superano 0,8
    (sostegno). None se i modelli o la galleria mancano."""
    crops = [c for c in crops if c is not None and c.shape[0] >= MIN_H * 1080 / 1616]   # come MIN_H, all'analisi
    if not available() or not crops:
        return None
    import volti
    volti.live_begin()              # il lavoro in sottofondo aspetta finche' questo non finisce
    try:
        return _recognize(cfg, crops, ir, today)
    finally:
        volti.live_end()


def _recognize(cfg: dict, crops: list, ir: bool, today: str | None) -> dict | None:
    import numpy as np
    gal = [g for g in known_gallery(cfg) if g[1]["ir"] == ir]
    if not gal:
        return None
    a, b = Models.get().embed(crops)
    q = {"clip": a, "osnet": b, "prop": np.full(3, np.nan, np.float32), "statura": float("nan"), "ir": ir}
    today = today or dt.date.today().isoformat()
    cats, persons = _names(cfg)
    groups: dict = {}
    for ev, g, l in gal:
        pr = probability(similarity(q, g), ev.rsplit("_", 2)[-2] == today)
        key = ("persona", l["persona"], persons.get(l["persona"]) or l["persona"]) if l.get("persona") \
            else ("categoria", l["chi"], cats.get(l["chi"], l["chi"]))
        groups.setdefault(key, []).append((pr, ev))
    best = None
    for (kind, code, name), xs in groups.items():
        xs.sort(reverse=True)
        r = {"tipo": kind, "codice": code, "nome": name, "probabilita": round(xs[0][0], 3), "evento": xs[0][1],
             "sostegno": sum(1 for p, _ in xs if p >= 0.8), "ritagli": len(crops)}
        if best is None or r["probabilita"] > best["probabilita"]:
            best = r
    return best


# --------------------------------------------------------------------------- nel servizio
_q: "queue.Queue[tuple[dict, dict]]" = queue.Queue()
_started = False


def available() -> bool:
    return CLIP_W.exists() and OSNET_W.exists() and (MODELS / "CLIP-ReID").exists()


def enqueue(cfg: dict, row: dict):
    """Dal servizio, alla chiusura di un evento PERSONA: in sottofondo, uno alla volta."""
    global _started
    if not available():
        return
    if not _started:
        _started = True
        threading.Thread(target=_worker, daemon=True, name="fisionomia").start()
    _q.put((cfg, row))


def backlog(cfg: dict, days: int = 14):
    """All'avvio del servizio: eventi PERSONA degli ultimi giorni non ancora elaborati (anche quelli di prima
    dell'installazione), in coda dopo quelli nuovi. Il registro lo scrive solo il servizio (un solo scrittore)."""
    if not available():
        return

    def run():
        try:
            start = dt.date.today() - dt.timedelta(days=days)
            done = {r.get("evento") for r in R.read(cfg, start, None, kinds=("fisionomia",))}
            root = rec_root(cfg)
            # senza video (ruotato o cestinato) non c'e' niente da elaborare: altrimenti tornerebbe in coda a ogni avvio
            rows = [r for r in R.read(cfg, start, None, kinds=("esito",))
                    if r.get("verdetto") == "PERSONA" and r.get("evento") not in done and (r.get("file") or {}).get("video")
                    and (root / r["file"]["video"]).exists()]
            for r in rows:
                enqueue(cfg, r)
            if rows:
                log.info("fisionomia (in prova): %d eventi passati in coda", len(rows))
        except Exception as e:
            log.warning("fisionomia (in prova), eventi passati: %s", e)
    threading.Thread(target=run, daemon=True, name="fisionomia-arretrati").start()


def background_thread():
    """Priorita' bassa SOLO per il thread che chiama (os.nice su macOS abbassa tutto il processo del servizio, cioe'
    anche riconoscimento e registrazione: trovato nella revisione del 21/11)."""
    try:
        os.setpriority(os.PRIO_DARWIN_THREAD, 0, os.PRIO_DARWIN_BG)
    except Exception:
        pass


_keep = False      # True quando una camera e' in analisi (preload): i modelli restano per il riconoscimento dal vivo


def _release_if_idle():
    """Coda vuota e nessuna camera in analisi (arretrato elaborato a camere spente): i modelli (~2 GB) si liberano."""
    if _keep or not _q.empty():
        return
    with Models._lock:
        if Models._inst is None:
            return
        Models._inst = None
    import gc
    gc.collect()
    log.info("fisionomia (in prova): arretrato elaborato, modelli liberati (nessuna camera in analisi)")


def keep():
    """Camere in analisi: i modelli, una volta caricati, restano (servono alle conferme dal vivo e alle chiusure)."""
    global _keep
    _keep = True


def preload():
    """Carica i modelli in sottofondo (persone note attive: niente attesa alla prima conferma dopo un riavvio)."""
    global _keep
    _keep = True
    if available():
        threading.Thread(target=lambda: (background_thread(), Models.get()), daemon=True, name="fisionomia-carica").start()


def _worker():
    background_thread()
    while True:
        cfg, row = _q.get()
        try:
            res = process(cfg, row)
            if res:
                R.append(cfg, res)
                log.info("[%s] fisionomia (in prova): %d/%d ritagli utilizzabili, %s", row["camera"],
                         res["utilizzabili"], res["ritagli"], res.get("esito"))
        except Exception as e:
            log.warning("[%s] fisionomia (in prova): %s", row.get("camera"), e)
        try:
            _release_if_idle()
        except Exception as e:
            log.warning("fisionomia (in prova): rilascio dei modelli: %s", e)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = json.loads(percorsi.config().read_text())
    a = sys.argv[1:]
    if a[:1] == ["--evento"] and len(a) > 1:
        rows = [r for r in R.read(cfg, kinds=("esito",)) if r.get("evento") == a[1]]
        if not rows:
            print(json.dumps({"errore": "evento non nel registro"}))
            return
        print(json.dumps(process(cfg, rows[-1]), ensure_ascii=False))
    elif a[:1] == ["--simili"] and len(a) > 1:
        print(json.dumps(compare(cfg, a[1]), ensure_ascii=False))
    elif a[:1] == ["--prova-giornata"] and len(a) > 1:
        # prova: elabora e confronta gli eventi PERSONA di una giornata SENZA scrivere il registro (lo scrive solo il
        # servizio); le impronte vanno nella cartella indicata da SENTIAVMS_FISIONOMIA_PROVA (obbligatoria)
        tmp = os.environ.get("SENTIAVMS_FISIONOMIA_PROVA")
        if not tmp:
            print(json.dumps({"errore": "imposta SENTIAVMS_FISIONOMIA_PROVA con una cartella temporanea"}))
            return
        globals()["prints_dir"] = lambda c, ev: Path(tmp)
        day = dt.date.fromisoformat(a[1])
        for r in [r for r in R.read(cfg, day, day, kinds=("esito",)) if r.get("verdetto") == "PERSONA"]:
            res = process(cfg, r)
            if res:
                print(json.dumps({k: res.get(k) for k in ("evento", "utilizzabili", "esito", "stime")}, ensure_ascii=False),
                      flush=True)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
