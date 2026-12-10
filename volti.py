"""Riconoscimento del volto, IN PROVA (21/11/2026; scelte dell'autore: modelli migliori per uso domestico, prima in prova).

Per ogni evento PERSONA chiuso, in sottofondo sul processore (la GPU resta alla sorveglianza):
  1. fotogrammi alla risoluzione NATIVA dello spezzone (es. 2880x1616) lungo il percorso della persona
     (riga «esito» del registro degli eventi), al massimo 24;
  2. volto cercato con YuNet nella parte alta del riquadro (ingrandita a 320 px); 5 punti -> volto allineato 112x112;
  3. qualita': distanza fra gli occhi in pixel nativi (IED), eDifFIQA, nitidezza; si tengono i volti migliori;
  4. due impronte indipendenti: AdaFace IR-101 (WebFace12M) e ArcFace R100 (Glint360K);
  5. confronto con le persone conosciute: galleria fatta dagli eventi classificati con quella persona (dal 25/11
     l'archivio degli elementi, identita' A-…; prima Telegram o sessione), separata per colori / infrarosso.
AdaFace e ArcFace si caricano solo al primo volto utilizzabile; ffmpeg a priorita' bassa e precedenza al riconoscimento
delle persone note dal vivo (wait_live).
Esito: «noto» (entrambi i modelli sopra soglia, margine sul secondo, >= 3 volti utilizzabili), «sconosciuto» (volti
buoni, punteggi bassi), «non determinato» (tutto il resto). IN PROVA: l'esito va SOLO nel registro (riga «volto») e
nella finestra; notifiche, allarme e automazioni non cambiano. Impronte salvate in FORENSE/volti/AAAA-MM/<evento>.npz
(dati biometrici: cartella 700, file 600, mai fuori dal Mac).

Uso: volti.py --evento NOME            elabora un evento (prova; stampa il risultato)
     volti.py --misura AAAA-MM-GG      quanti volti utilizzabili negli eventi PERSONA della giornata (aspettative)
"""
import datetime as dt
import json
import logging
import os
import queue
import shutil
import subprocess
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
MODELS = percorsi.modelli() / "volto"
ARC_TEMPLATE = [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]]
MIN_IED = 20.0          # pixel nativi fra gli occhi sotto cui un volto non conta (sotto 24 solo come indizio)
GOOD_IED = 24.0
MIN_FIQA = 0.35         # eDifFIQA (0-1 circa): sotto, volto non utilizzabile
MAX_FRAMES = 24
TOP_K = 8
# soglie iniziali (coseno), da tarare in prova sui dati di casa: il registro tiene sempre i punteggi grezzi
T_ADA, T_ARC, MARGIN, MIN_FACES = 0.42, 0.38, 0.08, 3


class Models:
    _inst = None
    _lock = threading.Lock()

    @classmethod
    def get(cls):
        with cls._lock:
            if cls._inst is None:
                cls._inst = cls()
            return cls._inst

    def __init__(self):
        import cv2
        import numpy as np
        import torch
        self.cv2, self.np, self.torch = cv2, np, torch
        z = MODELS / "opencv_zoo" / "models"
        self.yunet = cv2.FaceDetectorYN.create(str(z / "face_detection_yunet" / "face_detection_yunet_2023mar.onnx"), "",
                                               (320, 320), 0.6, 0.3, 50)
        self.fiqa = cv2.dnn.readNetFromONNX(str(z / "face_image_quality_assessment_ediffiqa" / "ediffiqa_tiny_jun2024.onnx"))
        # AdaFace e ArcFace (circa 500 MB) solo al primo volto utilizzabile: con telecamere lontane spesso non ce ne sono
        self.arc = self.ada = None
        self._rec_lock = threading.Lock()
        torch.set_num_threads(4)

    def _load_rec(self):
        with self._rec_lock:
            if self.ada is not None:
                return
            self._load_rec_models()

    def _load_rec_models(self):
        self.arc = self.cv2.dnn.readNetFromONNX(str(MODELS / "insightface" / "glintr100.onnx"))
        import importlib.util       # solo il file dell'architettura (codice MIT), senza il pacchetto (omegaconf)
        spec = importlib.util.spec_from_file_location(
            "adaface_iresnet", str(MODELS / "adaface_ir101" / "models" / "iresnet" / "model.py"))
        mod = importlib.util.module_from_spec(spec)
        import types                # fvcore serve al file solo per contare le operazioni: sostituto vuoto
        if "fvcore.nn" not in sys.modules:
            fv, fvnn = types.ModuleType("fvcore"), types.ModuleType("fvcore.nn")
            fvnn.flop_count = lambda *a, **k: ({}, {})
            fv.nn = fvnn
            sys.modules.setdefault("fvcore", fv)
            sys.modules["fvcore.nn"] = fvnn
        spec.loader.exec_module(mod)
        IR_101 = mod.IR_101
        from safetensors.torch import load_file
        net = IR_101(input_size=(112, 112), output_dim=512)
        sd = {k[len("model.net."):]: v for k, v in load_file(str(MODELS / "adaface_ir101" / "model.safetensors")).items()
              if k.startswith("model.net.")}
        net.load_state_dict(sd)
        self.ada = net.eval()           # per ultimo: con ada caricata c'e' anche arc

    # ------------------------------------------------------------ volto
    def faces(self, frame, box):
        """Volti nella parte alta del riquadro della persona (coordinate native). -> [(punti5, punteggio, ied)]"""
        cv2, np = self.cv2, self.np
        H, W = frame.shape[:2]
        x0, y0, x1, y1 = box
        bw, bh = x1 - x0, y1 - y0
        side = max(bw * 1.2, bh * 0.45)
        cx, top = (x0 + x1) / 2, y0 - 0.1 * bh
        hx0, hy0 = int(max(0, cx - side / 2)), int(max(0, top))
        hx1, hy1 = int(min(W, cx + side / 2)), int(min(H, top + side))
        if hx1 - hx0 < 8 or hy1 - hy0 < 8:
            return []
        crop = frame[hy0:hy1, hx0:hx1]
        scale = 320.0 / max(crop.shape[:2])
        small = cv2.resize(crop, (max(1, int(crop.shape[1] * scale)), max(1, int(crop.shape[0] * scale))))
        self.yunet.setInputSize((small.shape[1], small.shape[0]))
        _, det = self.yunet.detect(small)
        out = []
        for d in det if det is not None else []:
            pts = np.array(d[4:14], dtype=np.float32).reshape(5, 2) / scale + np.array([hx0, hy0], dtype=np.float32)
            ied = float(np.linalg.norm(pts[0] - pts[1]))
            out.append((pts, float(d[14]), ied))
        return out

    def faces_full(self, frame):
        """Volti in tutto il fotogramma (obiettivo di dettaglio: nessun riquadro della persona). -> [(punti5, punteggio, ied)]"""
        np = self.np
        H, W = frame.shape[:2]
        scale = min(1.0, 1920.0 / max(H, W))       # volti con IED >= 20 px nativi restano >= 13 px: YuNet li trova
        small = frame if scale == 1.0 else self.cv2.resize(frame, (int(W * scale), int(H * scale)))
        self.yunet.setInputSize((small.shape[1], small.shape[0]))
        _, det = self.yunet.detect(small)
        out = []
        for d in det if det is not None else []:
            pts = np.array(d[4:14], dtype=np.float32).reshape(5, 2) / scale
            out.append((pts, float(d[14]), float(np.linalg.norm(pts[0] - pts[1]))))
        return out

    def align(self, frame, pts):
        cv2, np = self.cv2, self.np
        M, _ = cv2.estimateAffinePartial2D(pts, np.array(ARC_TEMPLATE, dtype=np.float32), method=cv2.LMEDS)
        if M is None:
            return None
        return cv2.warpAffine(frame, M, (112, 112), borderValue=0.0)

    def quality(self, face):
        cv2, np = self.cv2, self.np
        img = ((cv2.cvtColor(face, cv2.COLOR_BGR2RGB) / 255.0) - 0.5) / 0.5
        self.fiqa.setInput(np.moveaxis(img[None, ...], -1, 1).astype(np.float32))
        return float(np.ravel(self.fiqa.forward())[0])

    def embed(self, faces):
        """-> (AdaFace k x 512, ArcFace k x 512), normalizzate."""
        if self.ada is None:
            self._load_rec()
        cv2, np, torch = self.cv2, self.np, self.torch
        blob = cv2.dnn.blobFromImages(faces, 1.0 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
        self.arc.setInput(blob)
        arc = self.arc.forward().reshape(len(faces), -1)
        x = torch.from_numpy(np.ascontiguousarray(       # contigua: il modello fa .view() (errore visto il 25/11)
            np.stack([((cv2.cvtColor(f, cv2.COLOR_BGR2RGB) / 255.0) - 0.5) / 0.5 for f in faces])
            .transpose(0, 3, 1, 2).astype(np.float32)))
        with torch.no_grad():
            ada = self.ada(x).numpy()
        norm = lambda a: a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-6)  # noqa: E731
        return norm(ada), norm(arc)


# --------------------------------------------------------------------------- un evento
def rec_root(cfg: dict) -> Path:
    d = cfg.get("cartella_registrazioni") or cfg.get("output_dir") or str(percorsi.registrazioni_predefinite())
    return Path(os.path.expanduser(str(d)))


def faces_dir(cfg: dict, event: str) -> Path:
    day = event.rsplit("_", 2)[-2]
    return R.root(cfg, "volti") / day[:7]


def ffmpeg_bin() -> str:
    return percorsi.ffmpeg()


def ffprobe_bin() -> str:
    return percorsi.ffprobe()


TASKPOLICY = "/usr/sbin/taskpolicy"


def _cmd(cmd: list, background: bool) -> list:
    """Lavoro in sottofondo: ffmpeg/ffprobe a priorita' bassa (la priorita' del thread non passa ai processi figli)."""
    return [TASKPOLICY, "-b", *cmd] if background and os.path.exists(TASKPOLICY) else cmd


# --------------------------------------------------------------------------- precedenza al riconoscimento dal vivo
# (25/11) il riconoscimento delle persone note alla conferma (fisionomia.recognize_live) ha 2 s: mentre gira, il lavoro
# in sottofondo (volti, fisionomia, chiusura dei veicoli) aspetta prima di ogni passo pesante. Un contatore: due camere
# possono riconoscere insieme.
_live = 0
_live_lock = threading.Lock()


def live_begin():
    global _live
    with _live_lock:
        _live += 1


def live_end():
    global _live
    with _live_lock:
        _live = max(0, _live - 1)


def wait_live(max_s: float = 5.0):
    """Aspetta (al massimo max_s) che finisca il riconoscimento dal vivo in corso. Mai con un lucchetto in mano."""
    import time
    end = time.monotonic() + max_s
    while _live > 0 and time.monotonic() < end:
        time.sleep(0.05)


def clip_offset(video: Path, first: dt.datetime, background: bool = False) -> float:
    """Secondi dall'inizio dello spezzone al primo rilevamento (creation_time scritto da events.EventClip.close: nell'mp4
    resta al secondo, quindi l'errore arriva a 1 s)."""
    try:
        r = subprocess.run(_cmd([ffprobe_bin(), "-v", "error", "-show_entries",
                                 "format_tags=creation_time", "-of", "default=nw=1:nk=1", str(video)], background),
                           capture_output=True, text=True, timeout=20)
        ct = dt.datetime.fromisoformat(r.stdout.strip().replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
        return max(0.0, (first - ct).total_seconds())
    except Exception:
        return 5.0


def row_offset(video: Path, row: dict, background: bool = False) -> float:
    """Come clip_offset per un evento del registro: il valore esatto della riga «esito» (offset_spezzone_s, scritto dal
    servizio) se c'e', altrimenti (eventi vecchi) da creation_time."""
    v = row.get("offset_spezzone_s")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
        return float(v)
    return clip_offset(video, dt.datetime.fromisoformat(row["inizio"]), background)


def frames_at(video: Path, times: list[float], background: bool = False):
    """Fotogrammi BGR alla risoluzione nativa agli istanti (secondi dall'inizio dello spezzone). Restituisce (t, fotogramma)
    con t uguale a quello chiesto; gli istanti non letti sono saltati (abbinare per t, non per posizione)."""
    import numpy as np
    p = subprocess.run(_cmd([ffprobe_bin(), "-v", "error", "-select_streams",
                             "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(video)], background),
                       capture_output=True, text=True, timeout=20)
    w, h = (int(v) for v in p.stdout.strip().split(",")[:2])
    for t in times:
        wait_live()
        r = subprocess.run(_cmd([ffmpeg_bin(), "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(video), "-frames:v", "1",
                                 "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], background), capture_output=True, timeout=60)
        if r.returncode != 0 or not r.stdout or len(r.stdout) != w * h * 3:
            continue
        yield t, np.frombuffer(r.stdout, dtype=np.uint8).reshape(h, w, 3)


def process(cfg: dict, row: dict) -> dict | None:
    """Volti di un evento PERSONA (riga «esito»): impronte salvate e risultato (in prova)."""
    import numpy as np
    m = Models.get()
    video = rec_root(cfg) / row["file"]["video"]
    if not video.exists():
        return None
    off = row_offset(video, row, background=True)
    path = row.get("percorso") or []
    if not path:
        return None
    step = max(1, len(path) // MAX_FRAMES)
    pts = path[::step][:MAX_FRAMES]
    W0, H0 = row.get("immagine", [1920, 1080])
    kept = []
    times = [off + p[0] for p in pts]
    by_t = dict(zip(times, pts))        # un fotogramma non letto non deve spostare i riquadri dei successivi
    for t, frame in frames_at(video, times, background=True):
        rel, box = by_t[t]
        sx, sy = frame.shape[1] / W0, frame.shape[0] / H0
        nbox = [box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy]
        for lm, score, ied in m.faces(frame, nbox):
            face = m.align(frame, lm)
            if face is None:
                continue
            q = m.quality(face)
            kept.append({"t": round(rel, 2), "ied": round(ied, 1), "det": round(score, 3), "fiqa": round(q, 3), "face": face})
    det_info = detail_faces(cfg, row, m, kept)
    usable = [k for k in kept if k["ied"] >= MIN_IED and k["fiqa"] >= MIN_FIQA]
    usable.sort(key=lambda k: (k["fiqa"], k["ied"]), reverse=True)
    best = usable[:TOP_K]
    res = {"tipo": "volto", "evento": row["evento"], "camera": row["camera"], "in_prova": True,
           "volti_trovati": len(kept), "utilizzabili": len(usable),
           "ied_max": max((k["ied"] for k in kept), default=None), "fiqa_max": max((k["fiqa"] for k in kept), default=None),
           "infrarosso": row.get("infrarosso"), "esito": "non determinato", "persona": None, "punteggi": {},
           **({"dettaglio": det_info} if det_info else {})}
    if best:
        ada, arc = m.embed([k["face"] for k in best])
        d = faces_dir(cfg, row["evento"])
        d.mkdir(parents=True, exist_ok=True)
        for p in (d, d.parent):
            try:
                os.chmod(p, 0o700)
            except OSError:
                pass
        f = d / f"{row['evento']}.npz"
        np.savez(f, ada=ada.astype(np.float16), arc=arc.astype(np.float16),
                 fiqa=np.array([k["fiqa"] for k in best], dtype=np.float16),
                 ied=np.array([k["ied"] for k in best], dtype=np.float16),
                 ir=np.array([bool(row.get("infrarosso"))]))
        os.chmod(f, 0o600)
        res.update(decide(cfg, ada, arc, bool(row.get("infrarosso")), len(usable)))
    return res


def video_duration(video: Path, background: bool = False) -> float:
    r = subprocess.run(_cmd([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                             str(video)], background), capture_output=True, text=True, timeout=20)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def detail_faces(cfg: dict, row: dict, m, kept: list) -> dict | None:
    """Obiettivo di dettaglio (dettaglio.py, 26/11): volti cercati in tutto il fotogramma dello spezzone di dettaglio,
    aggiunti a kept con fonte «dettaglio». Solo con UNA figura nell'evento e UN volto nel fotogramma: senza il riquadro
    della persona non si saprebbe di chi e' il volto."""
    rel = (row.get("file") or {}).get("dettaglio")
    if not rel:
        return None
    video = rec_root(cfg) / rel
    if not video.exists():
        return None
    info = {"volti_trovati": 0, "fotogrammi": 0, "saltato": None}
    if (row.get("dettaglio") or {}).get("inquadrato") is False:
        info["saltato"] = "il dettaglio non ha inquadrato la persona"
        return info
    if int(row.get("figure_max") or 1) > 1:
        info["saltato"] = "piu' figure nell'evento"
        return info
    dur = video_duration(video, background=True)
    if dur <= 0:
        info["saltato"] = "spezzone illeggibile"
        return info
    times = [round(dur * (i + 0.5) / MAX_FRAMES, 2) for i in range(MAX_FRAMES)]
    off = (row.get("offset_spezzone_s") or 0.0)
    for t, frame in frames_at(video, times, background=True):
        info["fotogrammi"] += 1
        found = [f for f in m.faces_full(frame) if f[1] >= 0.6]
        if len(found) != 1:
            continue
        lm, score, ied = found[0]
        face = m.align(frame, lm)
        if face is None:
            continue
        info["volti_trovati"] += 1
        kept.append({"t": round(t - off, 2), "ied": round(ied, 1), "det": round(score, 3),
                     "fiqa": round(m.quality(face), 3), "face": face, "fonte": "dettaglio"})
    info["utilizzabili"] = sum(1 for k in kept if k.get("fonte") == "dettaglio" and k["ied"] >= MIN_IED
                               and k["fiqa"] >= MIN_FIQA)
    info["ied_max"] = max((k["ied"] for k in kept if k.get("fonte") == "dettaglio"), default=None)
    return info


# --------------------------------------------------------------------------- persone conosciute
def gallery(cfg: dict) -> dict[tuple[str, bool], tuple]:
    """(persona, infrarosso) -> (AdaFace n x 512, ArcFace n x 512) dagli eventi classificati con quella persona.
    Etichette come per l'aspetto (fisionomia.labels: l'archivio degli elementi sopra Telegram e la vecchia sessione),
    solo fidate, di una persona sola e con una persona indicata."""
    import numpy as np
    sys.path.insert(0, str(BASE))
    import fisionomia
    labels = {ev: l["persona"] for ev, l in fisionomia.labels(cfg).items()
              if l.get("persona") and l.get("fidata") and not l.get("multipla")
              and l.get("chi") not in ("ani", "cosa", "dub", None)}
    out: dict = {}
    for ev, pid in labels.items():
        f = faces_dir(cfg, ev) / f"{ev}.npz"
        if not f.exists():
            continue
        z = np.load(f)
        key = (pid, bool(z["ir"][0]))
        a, b = out.get(key, (np.zeros((0, 512), np.float32), np.zeros((0, 512), np.float32)))
        out[key] = (np.vstack([a, z["ada"].astype(np.float32)]), np.vstack([b, z["arc"].astype(np.float32)]))
    return out


def decide(cfg: dict, ada, arc, ir: bool, usable: int) -> dict:
    """Regola a insieme aperto (in prova): «noto» solo se entrambi i modelli sono sopra soglia per la stessa persona,
    con margine sulla seconda, con almeno MIN_FACES volti utilizzabili."""
    import numpy as np
    g = {k: v for k, v in gallery(cfg).items() if k[1] == ir}
    scores = {}
    qa, qb = ada.mean(0), arc.mean(0)
    qa, qb = qa / max(np.linalg.norm(qa), 1e-6), qb / max(np.linalg.norm(qb), 1e-6)
    for (pid, _), (ga, gb) in g.items():
        sa = float(np.sort(ga @ qa)[-3:].mean())
        sb = float(np.sort(gb @ qb)[-3:].mean())
        scores[pid] = {"ada": round(sa, 3), "arc": round(sb, 3)}
    out = {"punteggi": scores, "esito": "non determinato", "persona": None}
    if usable < MIN_FACES or not scores:
        out["esito"] = "non determinato" if usable < MIN_FACES else "sconosciuto (nessuna persona in galleria)"
        return out
    ranked = sorted(scores.items(), key=lambda kv: kv[1]["ada"] + kv[1]["arc"], reverse=True)
    pid, s = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else {"ada": -1.0, "arc": -1.0}
    if (s["ada"] >= T_ADA and s["arc"] >= T_ARC and s["ada"] - second["ada"] >= MARGIN
            and s["arc"] - second["arc"] >= MARGIN):
        out.update(esito="noto", persona=pid)
    elif s["ada"] < T_ADA - 0.1 and s["arc"] < T_ARC - 0.1:
        out["esito"] = "sconosciuto"
    return out


# --------------------------------------------------------------------------- nel servizio
_q: "queue.Queue[tuple[dict, dict]]" = queue.Queue()
_started = False


def enqueue(cfg: dict, row: dict):
    """Dal servizio, alla chiusura di un evento PERSONA: elaborazione in sottofondo, una alla volta."""
    global _started
    if not (MODELS / "insightface" / "glintr100.onnx").exists():
        return
    if not _started:
        _started = True
        threading.Thread(target=_worker, daemon=True).start()
    _q.put((cfg, row))


def _worker():
    try:        # priorita' bassa solo per questo thread (os.nice su macOS abbassava tutto il servizio)
        os.setpriority(os.PRIO_DARWIN_THREAD, 0, os.PRIO_DARWIN_BG)
    except Exception:
        pass
    while True:
        cfg, row = _q.get()
        try:
            res = process(cfg, row)
            if res:
                R.append(cfg, res)
                log.info("[%s] volto (in prova): %d trovati, %d utilizzabili, IED max %s, esito %s%s", row["camera"],
                         res["volti_trovati"], res["utilizzabili"], res["ied_max"], res["esito"],
                         f" ({res['persona']})" if res.get("persona") else "")
        except Exception as e:
            log.warning("[%s] volto (in prova): %s", row.get("camera"), e)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = json.loads(percorsi.config().read_text())
    a = sys.argv[1:]
    if a[:1] == ["--evento"] and len(a) > 1:
        rows = [r for r in R.read(cfg, kinds=("esito",)) if r.get("evento") == a[1]]
        if not rows:
            print(json.dumps({"errore": "evento non nel registro (solo eventi dal 21/11 14:08)"}))
            return
        res = process(cfg, rows[-1])
        print(json.dumps(res, ensure_ascii=False))
    elif a[:1] == ["--misura"] and len(a) > 1:
        day = dt.date.fromisoformat(a[1])
        rows = [r for r in R.read(cfg, day, day, kinds=("esito",)) if r.get("verdetto") == "PERSONA"]
        out = []
        for r in rows:
            res = process(cfg, r)
            if res:
                out.append({k: res[k] for k in ("evento", "volti_trovati", "utilizzabili", "ied_max", "fiqa_max")})
        print(json.dumps({"giorno": day.isoformat(), "eventi": len(rows), "con_volti_utilizzabili":
                          sum(1 for o in out if o["utilizzabili"]), "dettagli": out}, ensure_ascii=False))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
