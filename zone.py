"""Zone da ignorare a contorno libero, legate alla vista della telecamera (richiesta dell'autore, 20/11).

Alcune telecamere si muovono (pan/tilt): una zona disegnata su coordinate fisse dell'immagine perde senso appena
la camera gira. Per questo ogni zona appartiene a una VISTA: un'immagine di riferimento dell'inquadratura su cui sono
stati disegnati i contorni. Durante l'analisi la vista attuale si confronta con i riferimenti (punti caratteristici
ORB + omografia stimata con RANSAC, OpenCV: esatta per una camera che ruota su se stessa):
  - vista riconosciuta: i contorni si spostano/ruotano/scalano con l'immagine e valgono;
  - nessuna vista riconosciuta (camera girata altrove, immagine senza dettagli, notte/giorno troppo diversi): le zone
    sono SOSPESE (meglio un falso allarme che ignorare una persona vera) e il registro lo dice.

Config, per camera:
  "zone_ignorate": [{"nome": "Vista principale",
                     "riferimenti": ["<JPEG base64>", ...],      # piu' immagini della stessa vista (es. giorno e notte)
                     "zone": [{"nome": "Siepe mossa dal vento", "punti": [[x, y], ...]}]}]   # frazioni 0..1 del riferimento
  Il vecchio formato a rettangoli {x, y, w, h} e' ancora letto come zona fissa (sempre attiva, senza vista).

Uso:
  zone.py --riconosci "<camera>" [--chiave zone_ignorate|aree]   2 s di fotogrammi (media): vista riconosciuta,
                                      spostamento, zone attive (JSON); aree: solo la prima inquadratura
  zone.py --riferimento "<camera>"    immagine di riferimento per una vista nuova (media di 3 s, JPEG base64, JSON)
  Facoltativo sull'ingresso standard (JSON, poi chiuso): {"url": "rtsp://..."} per entrambi, piu' "viste": [...]
  per --riconosci (indirizzo e inquadrature non ancora salvati nelle Impostazioni); senza, valgono quelli salvati.
  zone.py --prova <riferimento.jpg> <attuale.jpg>      confronto di due immagini (taratura)
"""
import base64
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
log = logging.getLogger("sentiavms")

WORK_W, WORK_H = 640, 360
CLOCK_ROWS = 0.10          # banda in alto con l'orologio della camera: uguale in ogni vista, falserebbe il confronto
MIN_INLIERS = 25           # punti in comune per dire «stessa vista» (taratura del 20/11)
MIN_RATIO = 0.25           # quota dei punti abbinati che concordano con la trasformazione
MAX_SCALE = 1.35           # zoom accettato fra riferimento e immagine attuale
CHECK_EVERY_S = 15.0       # controllo della vista durante l'analisi
AVG_FRAMES = 10            # media di 10 fotogrammi (~2 s a 5 img/s) prima del confronto: la nebbia che scorre davanti
                           # all'infrarosso si annulla, i dettagli fissi restano (20/11: un fotogramma 0-128 punti in
                           # comune, la media di 10 ne da' 186, di 20 ne da' 241)


# --------------------------------------------------------------------------- immagini
def _gray(arr):
    import cv2
    import numpy as np
    a = np.asarray(arr)
    if a.ndim == 3:
        a = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    return cv2.resize(a, (WORK_W, WORK_H), interpolation=cv2.INTER_AREA)


def from_pil(img):
    return _gray(img.convert("RGB"))


def from_b64(s: str):
    import cv2
    import numpy as np
    raw = base64.b64decode(s.split(",", 1)[-1])
    a = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
    return None if a is None else cv2.resize(a, (WORK_W, WORK_H), interpolation=cv2.INTER_AREA)


def _features(g):
    import cv2
    import numpy as np
    mask = np.full(g.shape, 255, np.uint8)
    mask[: int(CLOCK_ROWS * g.shape[0]), :] = 0
    # contrasto locale uniformato: di notte (infrarosso) e con la foschia i dettagli sono deboli
    g = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(g)
    orb = cv2.ORB_create(nfeatures=2000, fastThreshold=10)
    return orb.detectAndCompute(g, mask)


def match(ref, cur) -> dict | None:
    """Trasformazione dal riferimento all'immagine attuale (2x3, in pixel di lavoro) se e' la stessa vista."""
    import cv2
    import numpy as np
    kr, dr = _features(ref)
    kc, dc = _features(cur)
    if dr is None or dc is None or len(kr) < 20 or len(kc) < 20:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(dr, dc, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.78 * p[1].distance]
    if len(good) < MIN_INLIERS:
        return {"ok": False, "abbinati": len(good), "concordi": 0}
    src = np.float32([kr[m.queryIdx].pt for m in good])
    dst = np.float32([kc[m.trainIdx].pt for m in good])
    # una telecamera che ruota su se stessa (pan/tilt) cambia l'immagine con un'omografia esatta, prospettiva compresa
    M, inl = cv2.findHomography(src, dst, cv2.RANSAC, 4.0, maxIters=3000)
    if M is None:
        return {"ok": False, "abbinati": len(good), "concordi": 0}
    n = int(inl.sum())
    # controllo di buon senso: il centro dell'immagine non deve schiacciarsi o ribaltarsi
    cx, cy = WORK_W / 2, WORK_H / 2
    det = float(np.linalg.det(M[:2, :2] / (M[2, 0] * cx + M[2, 1] * cy + M[2, 2])))
    scale = abs(det) ** 0.5
    c2 = M @ np.array([cx, cy, 1.0])
    dx, dy = (c2[0] / c2[2] - cx) / WORK_W, (c2[1] / c2[2] - cy) / WORK_H
    ok = n >= MIN_INLIERS and n / len(good) >= MIN_RATIO and det > 0 and 1 / MAX_SCALE <= scale <= MAX_SCALE
    # in quante parti dell'immagine (griglia 3x3 sotto l'orologio) cadono i punti concordi: una scritta fissa
    # sovraimpressa concorda sempre, ma sta in un angolo
    pts = dst[inl.ravel().astype(bool)]
    y0 = CLOCK_ROWS * WORK_H
    cells = {(min(2, int(x * 3 / WORK_W)), min(2, int(max(0.0, y - y0) * 3 / (WORK_H - y0)))) for x, y in pts}
    return {"ok": ok, "M": M, "abbinati": len(good), "concordi": n, "scala": round(scale, 3),
            "dx": round(float(dx), 3), "dy": round(float(dy), 3), "zone_punti": len(cells)}


# Telecamera ferma nella stessa posizione (2/12, falsi «aree non corrispondono» sulle EZVIZ): col sole di meta'
# mattina le ombre cambiano e i punti concordi col riferimento scendono a 12-24 (sotto MIN_INLIERS), ma la
# trasformazione trovata resta l'identita' (spostamento 0,1-0,5% dell'immagine, scala 0,98-1,00). Una vista diversa
# da' trasformazioni a caso (scala 0,2-1,9, spostamenti del 5-40%). Quindi: pochi punti ma identita' precisa, con i
# punti sparsi sull'immagine = stessa posizione.
STEADY_MIN_INLIERS = 10
STEADY_SHIFT = 0.02        # spostamento del centro al massimo del 2% della larghezza/altezza
STEADY_SCALE = 0.05        # scala fra 0,95 e 1,05
STEADY_CELLS = 3           # punti concordi in almeno 3 delle 9 parti dell'immagine (non una scritta in un angolo)


def steady(m: dict | None) -> bool:
    """La telecamera e' nella stessa posizione del riferimento anche con pochi punti in comune (vedi sopra)."""
    if not m or m.get("scala") is None:
        return False
    return (m.get("concordi", 0) >= STEADY_MIN_INLIERS and abs(m["scala"] - 1.0) <= STEADY_SCALE
            and abs(m["dx"]) <= STEADY_SHIFT and abs(m["dy"]) <= STEADY_SHIFT
            and m.get("zone_punti", 0) >= STEADY_CELLS)


def transform(points, M) -> list[tuple[float, float]]:
    """Punti del contorno (frazioni del riferimento) nell'immagine attuale (frazioni), con l'omografia."""
    out = []
    for x, y in points:
        px, py = x * WORK_W, y * WORK_H
        w = M[2, 0] * px + M[2, 1] * py + M[2, 2]
        out.append(((M[0, 0] * px + M[0, 1] * py + M[0, 2]) / w / WORK_W, (M[1, 0] * px + M[1, 1] * py + M[1, 2]) / w / WORK_H))
    return out


# --------------------------------------------------------------------------- geometria
def inside(px: float, py: float, poly) -> bool:
    """Punto dentro il poligono (raggio orizzontale)."""
    n, c = len(poly), False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > py) != (yj > py) and px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi:
            c = not c
        j = i
    return c


def box_fraction(box, W: float, H: float, polys) -> float:
    """Quota dell'area del riquadro che cade dentro i contorni (griglia di 12x12 punti)."""
    if not polys:
        return 0.0
    x0, y0, x1, y1 = box[0] / W, box[1] / H, box[2] / W, box[3] / H
    n, hit = 12, 0
    for i in range(n):
        for j in range(n):
            px, py = x0 + (i + 0.5) * (x1 - x0) / n, y0 + (j + 0.5) * (y1 - y0) / n
            if any(inside(px, py, p) for p in polys):
                hit += 1
    return hit / (n * n)


def in_zones(box, W: float, H: float, polys, frac: float = 0.5) -> bool:
    return bool(polys) and box_fraction(box, W, H, polys) >= frac


# --------------------------------------------------------------------------- viste della camera
def parse(cam: dict, key: str = "zone_ignorate") -> tuple[list[dict], list]:
    """(viste con riferimenti decodificati e contorni, zone fisse del vecchio formato a rettangoli). key: "zone_ignorate"
    o "aree" (aree dentro/fuori: stesso formato; l'analisi giornaliera usa solo la prima inquadratura)."""
    views, fixed = [], []
    items = cam.get(key) or []
    if key == "aree":
        items = items[:1]           # come elementi.areas_cfg
    for v in items:
        if not isinstance(v, dict):
            continue
        if "zone" in v:
            polys = [[(float(x), float(y)) for x, y in z.get("punti", [])] for z in v.get("zone", [])]
            polys = [p for p in polys if len(p) >= 3]
            refs = [r for r in (from_b64(s) for s in v.get("riferimenti") or []) if r is not None]
            if polys and refs:
                views.append({"nome": v.get("nome") or "vista", "refs": refs, "polys": polys})
            elif polys:
                fixed += polys          # senza immagine di riferimento: zona fissa
        else:
            try:
                x, y, w, h = (float(v[k]) for k in ("x", "y", "w", "h"))
                fixed.append([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])
            except (KeyError, TypeError, ValueError):
                continue
    return views, fixed


def recognize(views: list[dict], cur) -> tuple[dict | None, dict | None]:
    """Vista che corrisponde meglio all'immagine attuale (gray WORK) e il suo abbinamento."""
    best, best_m = None, None
    for v in views:
        for r in v["refs"]:
            m = match(r, cur)
            if m and m["ok"] and (best_m is None or m["concordi"] > best_m["concordi"]):
                best, best_m = v, m
    return best, best_m


class ZoneTracker:
    """Zone attive della camera, aggiornate ogni CHECK_EVERY_S secondi riconoscendo la vista dai fotogrammi."""

    def __init__(self, cam: dict, name: str):
        self.name = name
        try:
            self.views, self.fixed = parse(cam)
        except Exception as e:          # OpenCV mancante o riferimento rovinato: niente zone, mai un blocco
            log.warning("[%s] zone da ignorare non lette: %s", name, e)
            self.views, self.fixed = [], []
        self.active = list(self.fixed)
        self.state = None
        self.t_next = 0.0
        self.frames: list = []          # fotogrammi ridotti per la media (solo in memoria)
        self.t_frame = 0.0
        if self.views or self.fixed:
            log.info("[%s] zone da ignorare: %d viste, %d zone fisse", name, len(self.views), len(self.fixed))

    @property
    def enabled(self) -> bool:
        return bool(self.views or self.fixed)

    def update(self, img, now: float):
        if not self.views:
            return
        # analisi rimasta ferma a meta' raccolta (es. solo su evento): i fotogrammi di prima possono essere di un'altra
        # inquadratura, non si mescolano con quelli nuovi
        if self.frames and now - self.t_frame > 2.0:
            self.frames = []
        # negli ultimi istanti prima del controllo raccoglie AVG_FRAMES fotogrammi (uno ogni 0,2 s) per la media
        if now >= self.t_next - AVG_FRAMES * 0.2 - 0.5 and now - self.t_frame >= 0.18 and len(self.frames) < AVG_FRAMES:
            self.t_frame = now
            try:
                self.frames.append(from_pil(img))
            except Exception:
                pass
        if now < self.t_next or (len(self.frames) < AVG_FRAMES and now < self.t_next + 5):
            return
        self.t_next = now + CHECK_EVERY_S
        frames, self.frames = self.frames, []
        try:
            import numpy as np
            cur = np.mean(np.stack(frames), axis=0).astype(np.uint8) if frames else from_pil(img)
            v, m = recognize(self.views, cur)
        except Exception as e:
            log.warning("[%s] vista non controllata: %s", self.name, e)
            v, m = None, None
        if v is None:
            self.active = list(self.fixed)
            state = "nessuna"
        else:
            self.active = list(self.fixed) + [transform(p, m["M"]) for p in v["polys"]]
            state = v["nome"]
        if state != self.state:
            if v is None:
                log.info("[%s] inquadratura non riconosciuta: zone da ignorare sospese", self.name)
            else:
                log.info("[%s] vista «%s» riconosciuta (%d punti in comune, spostata %+.0f%% / %+.0f%%): zone attive",
                         self.name, v["nome"], m["concordi"], m["dx"] * 100, m["dy"] * 100)
            self.state = state

    def ignored(self, box, W: float, H: float) -> bool:
        return in_zones(box, W, H, self.active)


class AreaViewCheck:
    """Telecamera girata (26/11, decisione 16 dell'autore): le aree «dentro» (chiave "aree", prima inquadratura) sono state
    disegnate su un'immagine di riferimento; ogni CHECK_S secondi si confronta la media di AVG_FRAMES fotogrammi con il
    riferimento (stesso confronto di ZoneTracker). SOLO avviso (guasti.areas): l'Estraneo non cambia.
    Esito di update(): None (nessun controllo adesso), "ok", "girata" o "non_valutabile". Per non segnalare un guasto a
    ogni tramonto (riferimento di giorno contro la notte: pochi punti in comune anche nella stessa vista) il confronto
    vale solo se l'immagine attuale e' nello stesso regime del riferimento (colori / infrarosso, dalla saturazione) e
    con luminosita' simile (LUMA_RATIO), con dettagli sufficienti, senza nebbia ne' accecamento (skip): altrimenti
    «non_valutabile». Ogni errore -> «non_valutabile», mai un blocco."""
    CHECK_S = 60.0
    LUMA_RATIO = 1.6          # luminosita' media fra 1/1,6 e 1,6 volte quella del riferimento
    IR_SAT = 14               # saturazione media sotto 14 (0..255) = infrarosso (come events.infrared)

    def __init__(self, cam: dict, name: str, check_s: float | None = None):
        self.name = name
        self.check_s = float(check_s or self.CHECK_S)
        self.refs = []            # [(grigi WORK, infrarosso, luminosita' media)]
        self.t_next = 0.0
        self.t_frame = 0.0
        self.frames: list = []
        self.regimes: list = []
        try:
            has_inside = any(z.get("tipo") == "dentro" and len(z.get("punti") or []) >= 3
                             for v in (cam.get("aree") or [])[:1] if isinstance(v, dict) for z in v.get("zone") or [])
            if has_inside:
                for v in (cam.get("aree") or [])[:1]:
                    for r in v.get("riferimenti") or []:
                        ref = self._decode(r)
                        if ref is not None:
                            self.refs.append(ref)
        except Exception as e:
            log.warning("[%s] riferimento delle aree non letto: %s", name, e)
            self.refs = []

    @property
    def enabled(self) -> bool:
        return bool(self.refs)

    @classmethod
    def _decode(cls, s: str):
        import cv2
        import numpy as np
        raw = base64.b64decode(s.split(",", 1)[-1])
        a = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if a is None:
            return None
        sat = float(cv2.cvtColor(cv2.resize(a, (160, 90)), cv2.COLOR_BGR2HSV)[:, :, 1].mean())
        g = cv2.resize(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), (WORK_W, WORK_H), interpolation=cv2.INTER_AREA)
        return g, sat < cls.IR_SAT, float(g.mean())

    @classmethod
    def _regime(cls, img) -> bool:
        small = img.resize((160, 90)).convert("HSV")
        sat = list(small.getdata(band=1))
        return sum(sat) / len(sat) < cls.IR_SAT

    def update(self, img, now: float, skip: bool = False) -> str | None:
        if not self.refs:
            return None
        if self.frames and now - self.t_frame > 2.0:
            self.frames, self.regimes = [], []
        if now >= self.t_next - AVG_FRAMES * 0.2 - 0.5 and now - self.t_frame >= 0.18 and len(self.frames) < AVG_FRAMES:
            self.t_frame = now
            try:
                self.frames.append(from_pil(img))
                self.regimes.append(self._regime(img))
            except Exception:
                pass
        if now < self.t_next or (len(self.frames) < AVG_FRAMES and now < self.t_next + 5):
            return None
        self.t_next = now + self.check_s
        frames, regimes = self.frames, self.regimes
        self.frames, self.regimes = [], []
        if skip or not frames or len(set(regimes)) != 1:
            return "non_valutabile"
        try:
            import numpy as np
            cur = np.mean(np.stack(frames), axis=0).astype(np.uint8)
            ir, luma = regimes[0], float(cur.mean())
            same = [(g, lm) for g, r_ir, lm in self.refs if r_ir == ir
                    and lm > 0 and 1 / self.LUMA_RATIO <= max(luma, 1.0) / lm <= self.LUMA_RATIO]
            if not same:
                return "non_valutabile"      # altro regime o altra luce: il confronto non direbbe niente
            judged = False
            for g, _ in same:
                m = match(g, cur)
                if m is None:
                    continue                 # pochi dettagli (buio, foschia): questo riferimento non giudica
                judged = True
                if m.get("ok") or steady(m):
                    return "ok"
            return "girata" if judged else "non_valutabile"
        except Exception as e:
            log.warning("[%s] inquadratura delle aree non controllata: %s", self.name, e)
            return "non_valutabile"


# --------------------------------------------------------------------------- comandi
def grab(url: str):
    from PIL import Image
    import io
    ff = percorsi.ffmpeg()
    r = subprocess.run([ff, "-loglevel", "error", "-rtsp_transport", "tcp", "-timeout", "10000000", "-i", url,
                        "-frames:v", "1", "-vf", "scale=1280:-2", "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
                       capture_output=True, timeout=30)
    if r.returncode or not r.stdout:
        return None
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


def reference(url: str, seconds: float = 3.0) -> str | None:
    """Immagine di riferimento per una vista: media di qualche secondo di fotogrammi (meno nebbia e rumore), JPEG in
    base64 da salvare nella vista. A colori se la scena e' a colori."""
    import cv2
    import numpy as np
    W, H = 960, 540
    r = subprocess.run([percorsi.ffmpeg(), "-loglevel", "error", "-rtsp_transport", "tcp", "-timeout", "10000000",
                        "-i", url, "-t", str(seconds), "-vf", f"fps=5,scale={W}:{H}", "-pix_fmt", "rgb24", "-f", "rawvideo",
                        "pipe:1"], capture_output=True, timeout=40)
    n = len(r.stdout) // (W * H * 3)
    if not n:
        return None
    avg = np.frombuffer(r.stdout[: n * W * H * 3], np.uint8).reshape(n, H, W, 3).astype(np.float32).mean(0).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(avg, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 80])
    return base64.b64encode(buf.tobytes()).decode() if ok else None


def stdin_input() -> dict:
    """Dati facoltativi dall'app sull'ingresso standard ({"url": ..., "viste": [...]}): l'indirizzo e le inquadrature
    ancora da salvare, senza la password sulla riga di comando. Nulla se l'ingresso e' un terminale o non arriva."""
    try:
        import select
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        fd, chunks, deadline = sys.stdin.fileno(), [], time.monotonic() + 5.0
        while True:   # mai bloccato: al massimo 0,5 s se non arriva niente, 5 s in tutto
            wait = max(0.0, deadline - time.monotonic()) if chunks else 0.5
            if not select.select([fd], [], [], wait)[0]:
                break
            c = os.read(fd, 65536)
            if not c:
                break
            chunks.append(c)
        d = json.loads(b"".join(chunks) or b"{}")
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def camera_and_url(name: str, inp: dict) -> tuple[dict | None, str, str | None]:
    """(camera salvata o None, url da usare, errore per l'utente o None). L'url dall'app vale sopra quello salvato."""
    cfg = json.loads(percorsi.config().read_text())
    cam = next((c for c in cfg.get("telecamere", []) if c.get("nome") == name), None)
    url = str(inp.get("url") or "").strip() or (cam or {}).get("url", "")
    if not url and cam is None:
        return None, "", t("telecamera non ancora salvata: premi «Salva» e riprova")
    if not url or "INSERISCI" in url:
        return cam, "", t("indirizzo della telecamera da compilare")
    return cam, url, None


def main():
    a = sys.argv
    if "--riferimento" in a:
        name = a[a.index("--riferimento") + 1]
        cam, url, err = camera_and_url(name, stdin_input())
        if err:
            print(json.dumps({"ok": False, "errore": err}, ensure_ascii=False)); return
        b = reference(url)
        print(json.dumps({"ok": bool(b), "immagine": b} if b else {"ok": False, "errore": t("la telecamera non risponde")},
                         ensure_ascii=False))
        return
    if "--prova" in a:
        import cv2
        i = a.index("--prova")
        ref, cur = (_gray(cv2.cvtColor(cv2.imread(p), cv2.COLOR_BGR2RGB)) for p in a[i + 1:i + 3])
        t0 = time.time()
        m = match(ref, cur) or {}
        m.pop("M", None)
        print(json.dumps(m | {"ms": int((time.time() - t0) * 1000)}))
        return
    if "--riconosci" in a:
        name = a[a.index("--riconosci") + 1]
        key = a[a.index("--chiave") + 1] if "--chiave" in a and a.index("--chiave") + 1 < len(a) else "zone_ignorate"
        if key not in ("zone_ignorate", "aree"):
            print(json.dumps({"ok": False, "errore": "uso: --chiave aree|zone_ignorate"})); return
        inp = stdin_input()
        cam, url, err = camera_and_url(name, inp)
        if err:
            print(json.dumps({"ok": False, "errore": err}, ensure_ascii=False)); return
        # inquadrature dall'app (anche non salvate), altrimenti quelle salvate
        views, fixed = parse({key: inp["viste"]} if isinstance(inp.get("viste"), list) else (cam or {}), key)
        b = reference(url, 2.0)       # media di 2 s, come il servizio
        if not b:
            print(json.dumps({"ok": False, "errore": t("la telecamera non risponde")}, ensure_ascii=False)); return
        v, m = recognize(views, from_b64(b))
        print(json.dumps({"ok": True, "viste": len(views), "zone_fisse": len(fixed), "vista": v["nome"] if v else None,
                          "concordi": m["concordi"] if m else 0, "dx": m["dx"] if m else None, "dy": m["dy"] if m else None,
                          "zone": [[list(map(lambda q: round(q, 4), pt)) for pt in transform(p, m["M"])] for p in v["polys"]] if v else []},
                         ensure_ascii=False))
        return
    print(__doc__)


if __name__ == "__main__":
    main()
