"""Obiettivo di dettaglio delle telecamere a due obiettivi (26/11, richiesta dell'autore).

Nella stessa telecamera fisica (EZVIZ H9c: «… superiore» = grandangolo fisso, «… inferiore» = 6 mm PTZ) un obiettivo ha
il ruolo «principale» e l'altro «dettaglio» (campo `ruolo` della voce dell'obiettivo; senza ruolo i due obiettivi sono
indipendenti, come prima).
  - L'analisi gira SOLO sul principale (l'obiettivo di dettaglio non ha riconoscimento proprio: recorder lo salta).
  - Il flusso del dettaglio e' copiato senza ricomprimere in una memoria tampone SOLO RAM (come il principale: gli stessi
    secondi prima dell'evento + un GOP), nessuna decodifica: ~2% di un core.
  - A ogni evento del principale si salva anche lo spezzone del dettaglio, con gli stessi secondi prima e dopo, in
    EVENTS/DETTAGLIO/<stesso nome dello spezzone>.mp4 (verdetto nel nome come lo spezzone principale; scartato insieme
    all'evento). Nel registro: file.dettaglio + sha256. Su Telegram, con l'estraneo, dopo lo spezzone principale.
  - Il flusso del dettaglio segue l'analisi del principale: parte e si ferma con lei, a prescindere dall'interruttore
    «attiva» del dettaglio (la telecamera fisica si accende e spegne tutta insieme).
Il PTZ resta dov'e' (posizione di riposo scelta dall'autore, es. un passaggio obbligato): l'inseguimento e' un passo successivo.
"""
import logging
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import percorsi  # noqa: E402

log = logging.getLogger("sentiavms")
ROLES = ("principale", "dettaglio")
LENS = re.compile(r" (obiettivo \d+|superiore|inferiore)$")
DIR = "DETTAGLIO"


def role(cam: dict) -> str | None:
    r = str(cam.get("ruolo") or "")
    return r if r in ROLES else None


def base_name(name: str) -> str:
    return LENS.sub("", name)


def _name(c: dict) -> str:
    return str(c.get("nome") or c.get("name") or "")


def _siblings(cfg: dict, cam: dict) -> list[dict]:
    """Gli altri obiettivi della stessa telecamera fisica (nome senza « superiore» / « inferiore» / « obiettivo N»)."""
    n = _name(cam)
    if not LENS.search(n):
        return []
    key = base_name(n)
    cams = cfg.get("_tutte_le_telecamere") or cfg.get("telecamere") or cfg.get("cameras") or []
    return [c for c in cams if c is not cam and _name(c) != n and LENS.search(_name(c)) and base_name(_name(c)) == key]


def _ready(c: dict) -> bool:
    u = str(c.get("url") or "")
    return bool(u or c.get("input_args")) and "INSERISCI" not in u


def detail_for(cfg: dict, cam: dict) -> dict | None:
    """Per l'obiettivo principale: la voce dell'obiettivo di dettaglio (configurata), altrimenti None."""
    if role(cam) != "principale":
        return None
    for c in _siblings(cfg, cam):
        if role(c) == "dettaglio" and _ready(c):
            return c
    return None


def is_detail(cfg: dict, cam: dict) -> bool:
    """Obiettivo di dettaglio con un principale nella stessa telecamera: niente analisi propria."""
    return role(cam) == "dettaglio" and any(role(c) == "principale" for c in _siblings(cfg, cam))


def detail_path(video: Path) -> Path:
    """Spezzone di dettaglio di uno spezzone di evento (stesso nome, sottocartella DETTAGLIO)."""
    return video.parent / DIR / video.name


def mask(text: str) -> str:
    return re.sub(r"(rtsp://)[^/@\s]+@", r"\1***@", text)


class DetailClip:
    """Spezzone di dettaglio di un evento: .ts in scrittura, poi mp4 con lo stesso creation_time logico."""

    def __init__(self, feed: "DetailFeed", base: Path, head: bytes, t_head: float, t_first: float, wall_first):
        import datetime as dt
        self.feed = feed
        d = base.parent / DIR
        d.mkdir(parents=True, exist_ok=True)
        self.ts_path = d / (base.name + ".ts")
        self.fh = open(self.ts_path, "wb")
        self.fh.write(head)
        self.wall_start = wall_first - dt.timedelta(seconds=max(0.0, t_first - t_head))
        self.path: Path | None = None
        self.closed = False
        self.framing: dict | None = None      # esito di framing(): il dettaglio ha inquadrato la persona?
        self.photo: Path | None = None        # fotogramma del dettaglio con la persona (EVENTS/DETTAGLIO/<evento>.jpg)
        self.photo_sent = False               # gia' inviato su Telegram / Alexa (una volta per evento)

    def write(self, data: bytes):
        if not self.closed:
            self.fh.write(data)

    def close(self, ffmpeg: str) -> Path | None:
        """Smette di scrivere e converte in mp4 (mai eccezioni verso la chiusura dell'evento)."""
        try:
            self.feed.release(self)
            self.closed = True
            self.fh.close()
            if self.ts_path.stat().st_size < 188 * 50:     # niente dati (flusso del dettaglio caduto)
                self.ts_path.unlink(missing_ok=True)
                log.warning("[%s] spezzone di dettaglio vuoto: il flusso dell'obiettivo non arrivava", self.feed.name)
                return None
            import events
            self.path = events.ts_to_mp4(ffmpeg, self.ts_path, self.ts_path.with_suffix(".mp4"), self.wall_start)
            return self.path
        except Exception as e:
            log.warning("[%s] spezzone di dettaglio non chiuso: %s", self.feed.name, e)
            return None

    def rename(self, suffix: str | None):
        """Verdetto nel nome come lo spezzone principale (_PERSONA / _NON_CONFERMATO); se il dettaglio non ha inquadrato
        la persona anche _NON_INQUADRATO (l'evento resta quello del principale, confermato o no da lui)."""
        if self.path is not None and self.path.exists():
            parts = [self.path.stem] + ([suffix] if suffix else []) + \
                    (["NON_INQUADRATO"] if (self.framing or {}).get("inquadrato") is False else [])
            new = self.path.with_name("_".join(parts) + self.path.suffix)
            if new == self.path:
                return
            try:
                self.path.rename(new)
                self.path = new
                if self.photo is not None and self.photo.exists():     # foto del dettaglio: stesso nome
                    ph = new.with_suffix(".jpg")
                    self.photo.rename(ph)
                    self.photo = ph
            except OSError as e:
                log.warning("[%s] spezzone di dettaglio non rinominato: %s", self.feed.name, e)

    def save_photo(self, img, found) -> Path | None:
        """Foto del dettaglio con un riquadro rosso per ogni persona (scritta in modo atomico)."""
        try:
            from PIL import ImageDraw
            img = img.copy()
            d = ImageDraw.Draw(img)
            for sc, (x0, y0, x1, y1) in found:
                d.rectangle((x0, y0, x1, y1), outline=(255, 40, 40), width=4)
                d.text((x0 + 4, max(0, y0 - 14)), f"persona {sc:.2f}", fill=(255, 40, 40))
            out = (self.path or self.ts_path).with_suffix(".jpg")
            tmp = out.with_name("." + out.name + ".tmp")
            img.save(tmp, format="JPEG", quality=85)
            tmp.replace(out)
            self.photo = out
            return out
        except Exception as e:
            log.warning("[%s] foto del dettaglio non salvata: %s", self.feed.name, e)
            return None

    def delete(self):
        for p in (self.path, self.ts_path, self.photo):
            if p is not None:
                try:
                    p.unlink()
                except (FileNotFoundError, OSError):
                    pass


def framing(video: Path, detector, threshold: float, ffmpeg: str, name: str = "", frames: int = 12,
            keep: list | None = None) -> dict:
    """Il dettaglio ha inquadrato una persona? Fino a `frames` fotogrammi distribuiti sullo spezzone, stesso modello e
    stessa soglia dell'analisi. inquadrato = persona in almeno 2 fotogrammi (1 se lo spezzone ne da' meno di 4).
    Mai eccezioni: in caso di errore inquadrato = None (non verificato). L'evento resta comunque quello del principale."""
    import events
    from PIL import Image
    out = {"inquadrato": None, "fotogrammi": 0, "con_persona": 0, "punteggio_max": 0.0, "primo_s": None}
    best = None
    try:
        r = subprocess.run([percorsi.ffprobe(), "-v", "error", "-show_entries", "format=duration",
                            "-of", "csv=p=0", str(video)], capture_output=True, text=True, timeout=20)
        dur = float(r.stdout.strip() or 0)
        if dur <= 0:
            return out
        W, H = events.ANALYSIS_W, events.ANALYSIS_H
        rate = frames / dur
        p = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(video), "-map", "0:v:0",
                            "-vf", f"fps={rate:.4f},scale={W}:{H}", "-frames:v", str(frames), "-pix_fmt", "rgb24",
                            "-f", "rawvideo", "pipe:1"], capture_output=True, timeout=120)
        size = W * H * 3
        for i in range(len(p.stdout) // size):
            img = Image.frombytes("RGB", (W, H), p.stdout[i * size:(i + 1) * size])
            found = detector.persons(img, threshold, tiles=(2, 2))
            out["fotogrammi"] += 1
            if found:
                out["con_persona"] += 1
                top = max(sc for sc, _ in found)
                if best is None or top > best[0]:
                    best = (top, img, found)
                out["punteggio_max"] = round(max(out["punteggio_max"], max(sc for sc, _ in found)), 3)
                if out["primo_s"] is None:
                    out["primo_s"] = round((i + 0.5) / rate, 1)
        if out["fotogrammi"]:
            out["inquadrato"] = out["con_persona"] >= (2 if out["fotogrammi"] >= 4 else 1)
        log.info("[%s] dettaglio: persona %s (%d fotogrammi su %d, punteggio max %.2f)", name,
                 "inquadrata" if out["inquadrato"] else "NON inquadrata", out["con_persona"], out["fotogrammi"],
                 out["punteggio_max"])
    except Exception as e:
        log.warning("[%s] dettaglio: controllo dell'inquadratura non riuscito: %s", name, e)
    if keep is not None and best is not None:
        keep.append((best[1], best[2]))       # fotogramma migliore (ripiego per la foto del dettaglio)
    return out


class DetailFeed:
    """Flusso dell'obiettivo di dettaglio copiato nella memoria tampone (solo RAM), riconnessione automatica."""

    def __init__(self, cam: dict, name: str, ffmpeg: str, keep_s: float, stop_event: threading.Event):
        import events
        self.cam, self.name, self.ffmpeg, self.stop_event = cam, name, ffmpeg, stop_event
        self.buf = events.TsBuffer(keep_s=keep_s)
        self.lock = threading.Lock()
        self.clips: set = set()
        self.last_data = 0.0
        self.p = None
        self._stopped = threading.Event()
        self.th = threading.Thread(target=self._run, daemon=True, name=f"dettaglio-{name}")
        self.th.start()

    def alive(self) -> bool:
        return time.monotonic() - self.last_data < 10

    def _cmd(self) -> list:
        src = (self.cam["input_args"] if self.cam.get("input_args") else
               ["-rtsp_transport", "tcp", "-timeout", "15000000", "-i", str(self.cam.get("url") or "")])
        return [self.ffmpeg, "-hide_banner", "-loglevel", "error", *src,
                "-map", "0:v:0", "-an", "-c:v", "copy",
                *([] if self.cam.get("input_args") else ["-bsf:v", "dump_extra=freq=keyframe"]),
                
                "-f", "mpegts", "-mpegts_flags", "+resend_headers", "pipe:1"]

    def _stopping(self) -> bool:
        return self.stop_event.is_set() or self._stopped.is_set()

    def _run(self):
        import events
        backoff = 5
        while not self._stopping():
            started = time.time()
            err: list[str] = []
            try:
                self.p = p = subprocess.Popen(self._cmd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
            except Exception as e:
                log.warning("[%s] obiettivo di dettaglio: ffmpeg non avviato: %s", self.name, e)
                if self.stop_event.wait(30):
                    break
                continue
            threading.Thread(target=lambda: err.extend(l.decode(errors="replace").strip() for l in p.stderr),
                             daemon=True).start()
            log.info("[%s] obiettivo di dettaglio in memoria tampone (%s)", self.name, _name(self.cam))
            rest = b""
            try:
                while True:
                    chunk = p.stdout.read(events.TS * 512)
                    if not chunk:
                        break
                    if self._stopping():
                        continue        # si svuota la pipe fino alla fine: ffmpeg non resta bloccato
                    data = rest + chunk
                    if data[:1] != b"\x47":
                        j = data.find(b"\x47")
                        data = data[j:] if j >= 0 else b""
                    cut = len(data) - len(data) % events.TS
                    rest = data[cut:]
                    t = time.monotonic()
                    self.last_data = t
                    with self.lock:
                        self.buf.add(t, data[:cut])
                        for c in list(self.clips):
                            try:
                                c.write(data[:cut])
                            except Exception as e:
                                self.clips.discard(c)
                                log.warning("[%s] spezzone di dettaglio non scritto: %s", self.name, e)
            except Exception as e:
                log.warning("[%s] obiettivo di dettaglio: lettura interrotta: %s", self.name, e)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(10)
                    except subprocess.TimeoutExpired:
                        p.kill()
            if self._stopping():
                break
            lasted = time.time() - started
            log.warning("[%s] obiettivo di dettaglio: flusso interrotto dopo %.0f s. %s", self.name, lasted,
                        " | ".join(mask(l) for l in err[-3:]))
            backoff = 5 if lasted > 120 else min(backoff * 2, 30)
            self.stop_event.wait(backoff)

    def open(self, base: Path, t_from: float, t_first: float, wall_first) -> DetailClip | None:
        """Spezzone di dettaglio per l'evento <base>, dai secondi prima (t_from, orologio monotonic) in poi."""
        try:
            with self.lock:
                if not self.alive():
                    log.warning("[%s] evento senza spezzone di dettaglio: flusso dell'obiettivo non disponibile",
                                self.name)
                    return None
                t_head, head = self.buf.since_t(t_from)
                if not head:
                    return None
                c = DetailClip(self, base, head, t_head, t_first, wall_first)
                self.clips.add(c)
            log.info("[%s] spezzone di dettaglio avviato (%.1f s prima del rilevamento)", self.name,
                     max(0.0, t_first - t_head))
            return c
        except Exception as e:
            log.warning("[%s] spezzone di dettaglio non avviato: %s", self.name, e)
            return None

    def latest_frame(self):
        """Fotogramma piu' recente del dettaglio (PIL, ANALYSIS_W x ANALYSIS_H): si decodifica dall'ultimo fotogramma
        chiave della memoria tampone (GOP 4 s sulle EZVIZ: < 1 s con VideoToolbox). None se non disponibile."""
        import events
        from PIL import Image
        with self.lock:
            if not self.alive():
                return None
            _, data = self.buf.since_t(time.monotonic())
        if not data:
            return None
        W, H = events.ANALYSIS_W, events.ANALYSIS_H
        try:
            p = subprocess.run([self.ffmpeg, "-hide_banner", "-loglevel", "error", "-hwaccel", "videotoolbox",
                                *events.PROBE_LONG, "-f", "mpegts", "-i", "pipe:0", "-map", "0:v:0",
                                "-vf", f"scale={W}:{H}", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
                               input=data, capture_output=True, timeout=20)
        except Exception as e:
            log.warning("[%s] fotogramma del dettaglio non letto: %s", self.name, e)
            return None
        size = W * H * 3
        n = len(p.stdout) // size
        if n == 0:
            return None
        return Image.frombytes("RGB", (W, H), p.stdout[(n - 1) * size:n * size])

    def release(self, c: DetailClip):
        with self.lock:
            self.clips.discard(c)

    def stop(self):
        self._stopped.set()
        p = self.p
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass


def start_feed(cam: dict, cfg: dict, name: str, ffmpeg: str, stop_event: threading.Event,
               keep_s: float) -> DetailFeed | None:
    """Flusso di dettaglio per l'obiettivo principale cam (None se non ha un dettaglio configurato)."""
    try:
        d = detail_for(cfg, cam)
    except Exception as e:
        log.warning("[%s] obiettivo di dettaglio non letto: %s", name, e)
        return None
    if d is None:
        if role(cam) == "principale":
            log.warning("[%s] obiettivo principale senza un obiettivo di dettaglio configurato nella stessa telecamera",
                        name)
        return None
    log.info("[%s] obiettivo principale: spezzoni di dettaglio da «%s»", name, _name(d))
    return DetailFeed(d, name, ffmpeg, keep_s, stop_event)
