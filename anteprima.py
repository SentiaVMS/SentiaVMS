"""Rilevamenti in diretta per la Live view (richiesta dell'autore, 20/11).

La Live view, a pieno riquadro, puo' mostrare sopra il video i riquadri che il modello (D-FINE-X) trova sulla scena.
Il servizio li condivide SOLO mentre la Live view li chiede (ogni richiesta rinnova un "permesso" di LEASE_S secondi):
  - camera gia' sotto analisi (sorveglianza): si pubblicano i riquadri dell'analisi vera, nessun lavoro in piu';
  - camera non sotto analisi: la Live view chiede conferma all'utente e poi avvia un'analisi SOLO PER L'ANTEPRIMA
    (Worker): nessun evento, spezzone, notifica o azione; si ferma alla chiusura dell'anteprima (o se la Live view
    smette di chiedere per LEASE_S secondi). Se il modello era stato caricato solo per questo, viene scaricato.
Canale: HTTP su 127.0.0.1:PORT (solo questo Mac), tutto in memoria: nessun file scritto.
  GET  /rilevamenti?camera=NOME            -> stato dell'analisi + ultimi riquadri (rinnova il permesso)
  POST /anteprima?camera=NOME&azione=avvia|ferma
  GET  /rete                               il programma raggiunge la rete locale? (permesso di macOS)
  GET  /carico                             eventi aperti e camere in analisi (l'analisi forense si mette da parte); senza_riconoscimento
"""
import json
import logging
import os
import sys
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import attuale, t  # noqa: E402
PORT = 47811
LEASE_S = 6.0
PREVIEW_FPS = 5
log = logging.getLogger("sentiavms")

LABELS = {  # nomi delle 80 classi COCO del modello (come in id2label di D-FINE)
    "person": "persona", "bicycle": "bicicletta", "car": "auto", "motorbike": "moto", "aeroplane": "aereo",
    "bus": "autobus", "train": "treno", "truck": "camion", "boat": "barca", "traffic light": "semaforo",
    "fire hydrant": "idrante", "stop sign": "cartello di stop", "parking meter": "parchimetro", "bench": "panchina",
    "bird": "uccello", "cat": "gatto", "dog": "cane", "horse": "cavallo", "sheep": "pecora", "cow": "mucca",
    "elephant": "elefante", "bear": "orso", "zebra": "zebra", "giraffe": "giraffa", "backpack": "zaino",
    "umbrella": "ombrello", "handbag": "borsa", "tie": "cravatta", "suitcase": "valigia", "frisbee": "frisbee",
    "skis": "sci", "snowboard": "snowboard", "sports ball": "pallone", "kite": "aquilone",
    "baseball bat": "mazza", "baseball glove": "guantone", "skateboard": "skateboard", "surfboard": "tavola da surf",
    "tennis racket": "racchetta", "bottle": "bottiglia", "wine glass": "bicchiere", "cup": "tazza",
    "fork": "forchetta", "knife": "coltello", "spoon": "cucchiaio", "bowl": "ciotola", "banana": "banana",
    "apple": "mela", "sandwich": "panino", "orange": "arancia", "broccoli": "broccoli", "carrot": "carota",
    "hot dog": "hot dog", "pizza": "pizza", "donut": "ciambella", "cake": "torta", "chair": "sedia",
    "sofa": "divano", "pottedplant": "pianta in vaso", "bed": "letto", "diningtable": "tavolo", "toilet": "WC",
    "tvmonitor": "televisore", "laptop": "portatile", "mouse": "mouse", "remote": "telecomando",
    "keyboard": "tastiera", "cell phone": "telefono", "microwave": "microonde", "oven": "forno",
    "toaster": "tostapane", "sink": "lavandino", "refrigerator": "frigorifero", "book": "libro",
    "clock": "orologio", "vase": "vaso", "scissors": "forbici", "teddy bear": "peluche",
    "hair drier": "asciugacapelli", "toothbrush": "spazzolino"}

_SHOWN_LABELS: dict = {}


def _shown_labels(lg: str) -> dict:
    """Nomi delle classi COCO da mostrare nella Live view, nella lingua del programma (una tabella per lingua)."""
    if lg not in _SHOWN_LABELS:
        _SHOWN_LABELS[lg] = _label_table(lg)
    return _SHOWN_LABELS[lg]


def _label_table(lg: str) -> dict:
    return {"person": t("persona", lingua=lg), "bicycle": t("bicicletta", lingua=lg), "car": t("auto", lingua=lg),
            "motorbike": t("moto", lingua=lg), "aeroplane": t("aereo", lingua=lg), "bus": t("autobus", lingua=lg),
            "train": t("treno", lingua=lg), "truck": t("camion", lingua=lg), "boat": t("barca", lingua=lg),
            "traffic light": t("semaforo", lingua=lg), "fire hydrant": t("idrante", lingua=lg),
            "stop sign": t("cartello di stop", lingua=lg), "parking meter": t("parchimetro", lingua=lg),
            "bench": t("panchina", lingua=lg), "bird": t("uccello", lingua=lg), "cat": t("gatto", lingua=lg),
            "dog": t("cane", lingua=lg), "horse": t("cavallo", lingua=lg), "sheep": t("pecora", lingua=lg),
            "cow": t("mucca", lingua=lg), "elephant": t("elefante", lingua=lg), "bear": t("orso", lingua=lg),
            "zebra": t("zebra", lingua=lg), "giraffe": t("giraffa", lingua=lg), "backpack": t("zaino", lingua=lg),
            "umbrella": t("ombrello", lingua=lg), "handbag": t("borsa", lingua=lg), "tie": t("cravatta", lingua=lg),
            "suitcase": t("valigia", lingua=lg), "frisbee": t("frisbee", lingua=lg), "skis": t("sci", lingua=lg),
            "snowboard": t("snowboard", lingua=lg), "sports ball": t("pallone", lingua=lg),
            "kite": t("aquilone", lingua=lg), "baseball bat": t("mazza", lingua=lg),
            "baseball glove": t("guantone", lingua=lg), "skateboard": t("skateboard", lingua=lg),
            "surfboard": t("tavola da surf", lingua=lg), "tennis racket": t("racchetta", lingua=lg),
            "bottle": t("bottiglia", lingua=lg), "wine glass": t("bicchiere", lingua=lg),
            "cup": t("tazza", lingua=lg), "fork": t("forchetta", lingua=lg), "knife": t("coltello", lingua=lg),
            "spoon": t("cucchiaio", lingua=lg), "bowl": t("ciotola", lingua=lg), "banana": t("banana", lingua=lg),
            "apple": t("mela", lingua=lg), "sandwich": t("panino", lingua=lg), "orange": t("arancia", lingua=lg),
            "broccoli": t("broccoli", lingua=lg), "carrot": t("carota", lingua=lg),
            "hot dog": t("hot dog", lingua=lg), "pizza": t("pizza", lingua=lg), "donut": t("ciambella", lingua=lg),
            "cake": t("torta", lingua=lg), "chair": t("sedia", lingua=lg), "sofa": t("divano", lingua=lg),
            "pottedplant": t("pianta in vaso", lingua=lg), "bed": t("letto", lingua=lg),
            "diningtable": t("tavolo", lingua=lg), "toilet": t("WC", lingua=lg),
            "tvmonitor": t("televisore", lingua=lg), "laptop": t("portatile", lingua=lg),
            "mouse": t("mouse", lingua=lg), "remote": t("telecomando", lingua=lg),
            "keyboard": t("tastiera", lingua=lg), "cell phone": t("telefono", lingua=lg),
            "microwave": t("microonde", lingua=lg), "oven": t("forno", lingua=lg),
            "toaster": t("tostapane", lingua=lg), "sink": t("lavandino", lingua=lg),
            "refrigerator": t("frigorifero", lingua=lg), "book": t("libro", lingua=lg),
            "clock": t("orologio", lingua=lg), "vase": t("vaso", lingua=lg), "scissors": t("forbici", lingua=lg),
            "teddy bear": t("peluche", lingua=lg), "hair drier": t("asciugacapelli", lingua=lg),
            "toothbrush": t("spazzolino", lingua=lg)}


_lock = threading.Lock()
_viewers: dict[str, float] = {}    # camera -> ultima richiesta della Live view (monotonic)
_analyzing: set[str] = set()       # camere con l'analisi vera in corso (fotogrammi al modello)
_latest: dict[str, dict] = {}      # camera -> ultimi rilevamenti
_workers: dict[str, "Worker"] = {}
_stop = threading.Event()


def wants(cam: str) -> bool:
    with _lock:
        return time.monotonic() - _viewers.get(cam, -1e9) < LEASE_S


_events_open: set[str] = set()      # camere con un evento aperto (spezzone in registrazione)
_stream_seen: dict[str, float] = {}  # camera -> ultimo dato ricevuto dalla telecamera (monotonic)


_no_model: set[str] = set()          # camere il cui riconoscimento non e' partito (modello mai caricato)


def model_failed(cam: str, failed: bool):
    """events.watch_camera: il modello del riconoscimento non si e' caricato (dopo tutti i tentativi) o si'. Solo stato:
    la barra lo legge da /carico («senza_riconoscimento») per dirlo dove l'utente guarda."""
    with _lock:
        (_no_model.add if failed else _no_model.discard)(cam)


def stream_alive(cam: str):
    """Chiamata da chi legge lo stream (analisi e registrazione continua): la camera e' collegata."""
    _stream_seen[cam] = time.monotonic()


def connected(within_s: float = 10.0) -> list[str]:
    now = time.monotonic()
    return sorted(c for c, t in list(_stream_seen.items()) if now - t < within_s)


def interventions() -> list[str]:
    """Automazioni in corso (luci, sirene...): un riavvio del servizio le riporta subito allo stato finale."""
    import sys
    m = sys.modules.get("azioni_tuya")
    try:
        return m.status() if m else []
    except Exception:
        return []


def event_open(cam: str, on: bool):
    with _lock:
        (_events_open.add if on else _events_open.discard)(cam)


def local_network() -> dict:
    """Il programma raggiunge la rete locale? (assistente di installazione, passo «Permessi»: macOS chiede il permesso
    «Rete locale» la prima volta che un programma si collega a un apparecchio di casa). Si prova a collegarsi al router:
    collegato o rifiutato = la rete si raggiunge; «nessuna strada» = permesso non dato; senza router = Mac senza rete."""
    import errno
    import socket
    import subprocess
    try:
        out = subprocess.run(["/sbin/route", "-n", "get", "default"], capture_output=True, text=True, timeout=5).stdout
        gw = next((l.split(":", 1)[1].strip() for l in out.splitlines() if l.strip().startswith("gateway:")), "")
    except (OSError, subprocess.SubprocessError):
        gw = ""
    if not gw or ":" in gw:
        return {"esito": "senza_rete"}
    verdict = "incerto"
    for port in (80, 443, 53):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.5)
        try:
            s.connect((gw, port))
            verdict = "ok"
        except ConnectionRefusedError:
            verdict = "ok"                      # il router ha risposto «porta chiusa»: la rete si raggiunge
        except OSError as e:
            if e.errno in (errno.EHOSTUNREACH, errno.ENETUNREACH, errno.EPERM, errno.EACCES):
                verdict = "negato"
        finally:
            s.close()
        if verdict != "incerto":
            break
    return {"esito": verdict}


def service_load() -> dict:
    """Per l'analisi forense: lascia la precedenza alla sorveglianza (scheda grafica condivisa)."""
    with _lock:
        out = {"eventi_aperti": sorted(_events_open), "camere_in_analisi": sorted(_analyzing),
               "senza_riconoscimento": sorted(_no_model)}
    out["interventi"] = interventions()
    out["collegate"] = connected()
    main = sys.modules.get("__main__")      # recorder.py: chiusure in corso, allarme, automazioni (installa.sh aspetta)
    if callable(getattr(main, "service_busy", None)):
        try:
            out["occupato"] = main.service_busy()
        except Exception:
            out["occupato"] = [t("stato non letto")]
    return out


def analysis(cam: str, on: bool):
    with _lock:
        (_analyzing.add if on else _analyzing.discard)(cam)


def _norm(b, w, h):
    x0, y0, x1, y1 = b
    return {"x": round(max(0.0, x0) / w, 4), "y": round(max(0.0, y0) / h, 4),
            "w": round((min(w, x1) - max(0.0, x0)) / w, 4), "h": round((min(h, y1) - max(0.0, y0)) / h, 4)}


def publish(cam: str, source: str, w: int, h: int, persons, small, blurred, objects, event: bool = False, zoned=(),
            scene=()):
    """persons/small/blurred: [(punteggio, riquadro)]; objects: [(etichetta inglese, punteggio, riquadro)]."""
    names = _shown_labels(attuale())          # nomi mostrati nella lingua del programma («tipo» resta il codice)
    person = names["person"]
    items = [dict(tipo="persona", nome=person, p=round(s, 2), **_norm(b, w, h)) for s, b in persons]
    items += [dict(tipo="persona_piccola", nome=person, p=round(s, 2), **_norm(b, w, h)) for s, b in small]
    items += [dict(tipo="persona_sfocata", nome=person, p=round(s, 2), **_norm(b, w, h)) for s, b in blurred]
    items += [dict(tipo="persona_zona", nome=person, p=round(s, 2), **_norm(b, w, h)) for s, b in zoned]
    items += [dict(tipo="persona_scena", nome=person, p=round(s, 2), **_norm(b, w, h)) for s, b in scene]
    items += [dict(tipo="oggetto", nome=names.get(l, LABELS.get(l, l)), p=round(s, 2), **_norm(b, w, h))
              for l, s, b in objects]
    with _lock:
        _latest[cam] = {"fonte": source, "t": time.monotonic(), "evento": event, "oggetti": items}


def _config() -> dict:
    return json.loads(percorsi.config().read_text())


def _camera(cfg: dict, name: str) -> dict | None:
    for c in cfg.get("telecamere", cfg.get("cameras", [])):
        if (c.get("nome") or c.get("name")) == name:
            return c
    return None


class Worker(threading.Thread):
    """Analisi solo per l'anteprima: stesso modello, stessi filtri della sorveglianza, nessun evento."""

    def __init__(self, name: str, url: str, cfg: dict, cam: dict | None = None):
        super().__init__(daemon=True)
        self.cam = cam or {}
        self.name_, self.url, self.cfg = name, url, cfg
        self.state = t("caricamento del modello")
        self.stop_ev = threading.Event()
        self.proc = None

    def run(self):
        det = None
        try:
            import events
            from PIL import Image
            det = events.get_detector(self.cfg, preview=True)
            det.attach(+1)
            ev = dict(events.DEFAULTS)
            ev.update({k: v for k, v in self.cfg.get("eventi", {}).items() if not k.startswith("_")})
            rc = self.cfg.get("riconoscimento", {})
            tiles = tuple(rc.get("tasselli", [2, 2]))
            overlap = float(rc.get("sovrapposizione_tasselli", 0.15))
            tiles_every = max(1, int(rc.get("tasselli_ogni_fotogrammi", 2)))
            W, H = events.ANALYSIS_W, events.ANALYSIS_H
            min_h = float(ev["altezza_minima_persona_px"]) * H / 1616
            sf = self.cfg.get("filtro_sfocati", {})
            blur_on = bool(sf.get("attivo", True))
            blur_h = float(sf.get("altezza_minima_px", 225)) * H / 1616
            blur_min = float(sf.get("nitidezza_minima", 130))
            thr = float(ev["soglia_confidenza"])
            import zone
            zones = zone.ZoneTracker(self.cam, self.name_)
            ffmpeg = self.cfg.get("ffmpeg") or percorsi.ffmpeg()
            log.info("[%s] analisi solo per l'anteprima della Live view avviata", self.name_)
            n = 0
            while not self._done():
                if self._real():   # la sorveglianza analizza gia' questa camera: niente seconda decodifica
                    self.state = t("analisi della sorveglianza")
                    self.stop_ev.wait(1)
                    continue
                latest = {"frame": None}
                got = threading.Event()
                self.proc = subprocess.Popen(
                    [ffmpeg, "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-timeout", "10000000",
                     "-hwaccel", "videotoolbox", "-i", self.url, "-an", "-map", "0:v:0",
                     "-vf", f"fps={PREVIEW_FPS},scale={W}:{H}", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, bufsize=0)
                self.state = t("collegamento alla telecamera")

                def reader(p=self.proc):
                    size = W * H * 3
                    while True:
                        data = bytearray()
                        while len(data) < size:
                            part = p.stdout.read(size - len(data))
                            if not part:
                                got.set()
                                return
                            data += part
                        latest["frame"] = bytes(data)  # solo l'ultimo: niente ritardo che si accumula
                        got.set()
                threading.Thread(target=reader, daemon=True).start()
                while not self._done():
                    if not got.wait(2):
                        if self.proc.poll() is not None:
                            break
                        continue
                    got.clear()
                    frame, latest["frame"] = latest["frame"], None
                    if frame is None:
                        if self.proc.poll() is not None:
                            break
                        continue
                    if self._real():   # subentra l'analisi della sorveglianza: si mostrano i suoi riquadri e
                        self.state = t("analisi della sorveglianza")   # ffmpeg si ferma (riparte quando finisce)
                        break
                    self.state = "pronto"
                    img = Image.frombuffer("RGB", (W, H), frame)
                    tiles_now = tiles if n % tiles_every == 0 else (1, 1)
                    n += 1
                    raw, objs = det.persons(img, thr, tiles_now, overlap, objects=True)
                    found = [(s, b) for s, b in raw if b[3] - b[1] >= min_h]
                    small = [(s, b) for s, b in raw if b[3] - b[1] < min_h]
                    zones.update(img, time.monotonic())
                    zoned = [(s, b) for s, b in found if zones.ignored(b, W, H)]
                    found = [x for x in found if x not in zoned]
                    kept, blurred = [], []
                    for s, b in found:
                        if blur_on and b[3] - b[1] >= blur_h and events.sharpness(img, b) < blur_min:
                            blurred.append((s, b))
                        else:
                            kept.append((s, b))
                    publish(self.name_, "anteprima", W, H, kept, small, blurred, objs, zoned=zoned)
                self._kill()
                if not self._done() and not self._real():
                    self.state = t("nessun segnale, riprovo…")
                    self.stop_ev.wait(3)
        except Exception as e:
            log.exception("[%s] analisi per l'anteprima interrotta: %s", self.name_, e)
            self.state = t("errore: {dettaglio}", dettaglio=str(e)[:160])
            self.stop_ev.wait(LEASE_S)   # la Live view legge l'errore
        finally:
            self._kill()
            if det is not None:
                det.attach(-1)
            with _lock:
                if _workers.get(self.name_) is self:
                    del _workers[self.name_]
                if not any(w.name_ == self.name_ for w in _workers.values()):
                    _latest.pop(self.name_, None)
                others = bool(_workers)
            log.info("[%s] analisi solo per l'anteprima fermata", self.name_)
            if not others:
                try:
                    import events
                    events.release_preview_detector()
                except Exception as e:
                    log.warning("modello non scaricato: %s", e)

    def _done(self) -> bool:
        return self.stop_ev.is_set() or _stop.is_set() or not wants(self.name_)

    def _real(self) -> bool:
        with _lock:
            return self.name_ in _analyzing

    def _kill(self):
        p = self.proc
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()


def status(cam: str, renew: bool) -> dict:
    with _lock:
        if renew:
            _viewers[cam] = time.monotonic()
        w = _workers.get(cam)
        real = cam in _analyzing
        last = _latest.get(cam)
    out = {"camera": cam, "analisi": "attiva" if real else ("anteprima" if w else "no"),
           "modello": w.state if w and not real else None}
    if last:
        out["rilevamenti"] = {k: v for k, v in last.items() if k != "t"}
        out["rilevamenti"]["eta"] = round(time.monotonic() - last["t"], 2)
    return out


def start_preview(cam: str) -> dict:
    try:
        cfg = _config()
    except Exception as e:
        return {"errore": t("impostazioni non leggibili: {dettaglio}", dettaglio=e)}
    c = _camera(cfg, cam)
    url = (c or {}).get("url", "")
    if not c or not url.startswith("rtsp://") or "INSERISCI" in url:
        return {"errore": t("telecamera senza indirizzo completo")}
    with _lock:
        _viewers[cam] = time.monotonic()
        w = _workers.get(cam)
        if w is None or not w.is_alive():
            w = _workers[cam] = Worker(cam, url, cfg, c)
            w.start()
    return status(cam, renew=False)


def stop_preview(cam: str) -> dict:
    with _lock:
        w = _workers.pop(cam, None)
        _viewers.pop(cam, None)   # niente piu' riquadri condivisi per questa camera
    if w is not None:
        w.stop_ev.set()
    return {"camera": cam, "fermata": w is not None}


class _Handler(BaseHTTPRequestHandler):
    def _reply(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _cam(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        return u.path, (q.get("camera") or [""])[0], (q.get("azione") or [""])[0]

    def do_GET(self):
        path, cam, _ = self._cam()
        if path == "/rilevamenti" and cam:
            return self._reply(status(cam, renew=True))
        if path == "/carico":
            return self._reply(service_load())
        if path == "/rete":
            return self._reply(local_network())
        if path == "/stato" and cam:
            return self._reply(status(cam, renew=False))
        self._reply({"errore": t("richiesta non valida")}, 404)

    def do_POST(self):
        path, cam, action = self._cam()
        if path == "/anteprima" and cam and action == "avvia":
            r = start_preview(cam)
            return self._reply(r, 400 if "errore" in r else 200)
        if path == "/anteprima" and cam and action == "ferma":
            return self._reply(stop_preview(cam))
        if path == "/scena" and cam and action == "dimentica":
            # oggetto insegnato da Telegram tolto dalla finestra dell'analisi forense: va tolto dalla memoria viva
            # (il servizio riscrive .oggetti_scena.json) o dal file se la camera non e' in analisi
            qs = parse_qs(urlparse(self.path).query)
            ev = (qs.get("evento") or [""])[0]
            try:
                box = [float(v) for v in (qs.get("riquadro") or [""])[0].split(",") if v.strip()] or None
                import events
                done = events.forget_object(cam, ev or None, box if not ev else None)
                return self._reply({"camera": cam, "evento": ev, "riquadro": box, "tolto": bool(done)})
            except Exception as e:
                return self._reply({"errore": str(e)}, 400)
        self._reply({"errore": t("richiesta non valida")}, 404)

    def log_message(self, *a):
        pass


OLD_TEMP = ("sentiavms-figure", "sentiavms-memoria")   # cartelle temporanee delle schermate tolte (fotogrammi di persone)


def _temp_dirs() -> set[Path]:
    import tempfile
    out = {Path(tempfile.gettempdir())}
    try:   # cartella temporanea dell'utente anche se TMPDIR non e' impostata (launchd)
        r = subprocess.run(["/usr/bin/getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0 and r.stdout.strip():
            out.add(Path(r.stdout.strip()))
    except Exception:
        pass
    return {p.resolve() for p in out}


def trash_old_temp():
    """All'avvio del servizio: le cartelle temporanee rimaste dal vecchio flusso (fotogrammi e ritagli di persone)
    vanno nel Cestino dell'utente. Mai cancellate qui: se il Cestino non si raggiunge restano dove sono."""
    for base in _temp_dirs():
        for name in OLD_TEMP:
            d = base / name
            if not d.is_dir():
                continue
            try:
                if Path("/usr/bin/trash").exists():
                    r = subprocess.run(["/usr/bin/trash", "-s", str(d)], capture_output=True, timeout=30,
                                       stdin=subprocess.DEVNULL)
                    if r.returncode == 0 and not d.exists():
                        log.info("cartella temporanea %s spostata nel Cestino", name)
                        continue
                trash = Path.home() / ".Trash"
                dest = trash / f"{name} {time.strftime('%Y-%m-%d %H-%M-%S')}"
                k = 1
                while dest.exists():
                    k += 1
                    dest = trash / f"{name} {time.strftime('%Y-%m-%d %H-%M-%S')} {k}"
                os.rename(d, dest)
                log.info("cartella temporanea %s spostata nel Cestino", name)
            except Exception as e:
                log.warning("cartella temporanea %s non spostata nel Cestino: %s", d, e)


def start(stop_event: threading.Event | None = None):
    """Avvia il canale locale nel servizio (thread)."""
    threading.Thread(target=trash_old_temp, daemon=True, name="temporanei-vecchi").start()
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    except OSError as e:
        log.warning("rilevamenti per la Live view non disponibili (porta %d): %s", PORT, e)
        return
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if stop_event is not None:
        def closer():
            stop_event.wait()
            _stop.set()
            srv.shutdown()
        threading.Thread(target=closer, daemon=True).start()
