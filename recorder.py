#!/usr/bin/env python3
"""Registratore continuo delle telecamere Tuya (stream dal cloud Tuya) su disco locale.

Struttura:  <cartella_registrazioni>/<telecamera>/<AAAA>/<MM>/<GG>/<telecamera>_<AAAA-MM-GG>.ts
            e accanto la cartella EVENTS/ per gli spezzoni con persone riconosciute;
- un unico file per telecamera e per giorno, in MPEG-TS: si puo' aprire (VLC/IINA)
  anche mentre e' in scrittura, fino al punto registrato;
- a mezzanotte il file del giorno viene chiuso e la connessione riavviata (pochi secondi
  di pausa): i tempi interni di ogni file corrispondono all'ora del giorno;
- dopo una disconnessione la registrazione riprende accodandosi allo stesso file;
- rotazione per telecamera (giorni_conservazione, 1 = oggi e ieri): i giorni precedenti
  vengono cancellati, cartella EVENTS compresa; gira anche con tutte le telecamere spente; le cartelle di
  telecamere non piu' configurate (rinominate o tolte) non si cancellano per eta';
- se lo spazio libero scende sotto min_free_gb vengono cancellati i giorni piu' vecchi, solo con telecamere in
  funzione e solo se cancellarli basta a tornare al minimo (altrimenti solo un avviso nel registro).
"""
import collections
import datetime as dt
import hashlib
import hmac
import json
import logging
import logging.handlers
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
CONFIG_PATH = percorsi.config()
LOG_PATH = percorsi.registro() / "recorder.log"
TS = 188
CACHED_PIDS = (0x0000, 0x1000)  # PAT e PMT di ffmpeg
CLOCK_OFFSET = float(os.environ.get("SENTIAVMS_TEST_CLOCK_OFFSET", "0"))  # solo per test

log = logging.getLogger("sentiavms")
stop_event = threading.Event()


def now() -> dt.datetime:
    return dt.datetime.now() + dt.timedelta(seconds=CLOCK_OFFSET)


def opt(d: dict, *keys, default=None):
    """Primo valore presente fra i nomi indicati (nomi italiani nuovi, poi quelli vecchi)."""
    for k in keys:
        if k in d:
            return d[k]
    return default


def output_root(cfg: dict) -> Path:
    return Path(os.path.expanduser(opt(cfg, "cartella_registrazioni", "output_dir", default="~/Movies/SentiaVMS")))


def cam_name(cam: dict) -> str:
    return safe_name(opt(cam, "nome", "name", default="camera"))


def safe_name(name: str) -> str:
    return re.sub(r"[^\w\- ]+", "_", name).strip() or "camera"


def mask_url(text: str) -> str:
    """Toglie utente e password dagli indirizzi rtsp:// (righe di ffmpeg scritte nel registro)."""
    return re.sub(r"(rtsp://)[^/@\s]+@", r"\1***@", text)


# --------------------------------------------------------------------------- Tuya
class TuyaCloud:
    def __init__(self, endpoint: str, client_id: str, secret: str):
        self.endpoint = endpoint.strip().rstrip("/")
        self.client_id = client_id.strip()   # un a capo incollato con la chiave rompe le intestazioni HTTP
        self.secret = secret.strip().encode()
        self.token = ""
        self.token_exp = 0.0
        self.lock = threading.Lock()

    def _call(self, method: str, path: str, body: dict | None = None, use_token: bool = True) -> dict:
        data = json.dumps(body).encode() if body is not None else b""
        t = str(int(time.time() * 1000))
        nonce = uuid.uuid4().hex
        token = self.token if use_token else ""
        string_to_sign = "\n".join([method, hashlib.sha256(data).hexdigest(), "", path])
        sign = hmac.new(self.secret, (self.client_id + token + t + nonce + string_to_sign).encode(),
                        hashlib.sha256).hexdigest().upper()
        headers = {"client_id": self.client_id, "sign": sign, "t": t, "nonce": nonce,
                   "sign_method": "HMAC-SHA256", "Content-Type": "application/json"}
        if token:
            headers["access_token"] = token
        req = urllib.request.Request(self.endpoint + path, data=data if body is not None else None,
                                     headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=20) as r:
            res = json.loads(r.read())
        if not res.get("success"):
            raise RuntimeError(f"Tuya {path}: codice {res.get('code')} - {res.get('msg')}")
        return res["result"]

    def _ensure_token(self):
        with self.lock:
            if self.token and time.time() < self.token_exp - 120:
                return
            self.token = ""
            r = self._call("GET", "/v1.0/token?grant_type=1", use_token=False)
            self.token = r["access_token"]
            self.token_exp = time.time() + int(r.get("expire_time", 7200))

    def stream_url(self, device_id: str) -> str:
        for attempt in (1, 2):
            self._ensure_token()
            try:
                r = self._call("POST", f"/v1.0/devices/{device_id}/stream/actions/allocate", {"type": "rtsp"})
                return r["url"]
            except RuntimeError as e:
                if attempt == 1 and ("1010" in str(e) or "token" in str(e).lower()):
                    with self.lock:
                        self.token = ""
                    continue
                raise
        raise RuntimeError("stream non disponibile")


# --------------------------------------------------------------------------- scrittura giornaliera
class DailyWriter:
    """Riceve pacchetti MPEG-TS e li scrive nel file del giorno corretto."""

    def __init__(self, root: Path, cam: str):
        self.root, self.cam = root, cam
        self.fh = None
        self.day: dt.date | None = None
        self.cache: dict[int, bytes] = {}

    def path_for(self, day: dt.date) -> Path:
        return (self.root / self.cam / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}"
                / f"{self.cam}_{day:%Y-%m-%d}.ts")

    def _open(self, day: dt.date):
        self.close()
        p = self.path_for(day)
        p.parent.mkdir(parents=True, exist_ok=True)
        (p.parent / "EVENTS").mkdir(exist_ok=True)  # spezzoni con persone riconosciute
        self.fh = open(p, "ab")
        self.day = day
        for pid in CACHED_PIDS:  # tabelle PAT/PMT in testa: il file e' leggibile da subito
            if pid in self.cache:
                self.fh.write(self.cache[pid])
        log.info("[%s] scrivo su %s", self.cam, p)

    def write_packets(self, buf: bytes) -> bool:
        """Scrive i pacchetti. Ritorna True quando il giorno e' cambiato: il chiamante deve
        riavviare ffmpeg, cosi' il nuovo file ha tempi = ora del nuovo giorno (sempre crescenti)."""
        today = now().date()
        if self.fh is None:
            self._open(today)
        for i in range(0, len(buf), TS):
            pid = ((buf[i + 1] & 0x1F) << 8) | buf[i + 2]
            if pid in CACHED_PIDS and buf[i + 1] & 0x40:
                self.cache[pid] = buf[i:i + TS]
        self.fh.write(buf)
        self.fh.flush()
        if today != self.day:
            self.close()
            return True
        return False

    def close(self):
        if self.fh:
            self.fh.close()
            self.fh = None


# --------------------------------------------------------------------------- registrazione
def extra_bsf(input_args: list[str]) -> list[str]:
    """Flussi RTSP: parametri del video (VPS/SPS/PPS) ripetuti a ogni fotogramma chiave. L'HEVC delle EZVIZ li manda solo
    nell'SDP: senza, gli spezzoni copiati non si aprono («dimensions not set»). Non per le prove da file mp4 (formato
    dei parametri diverso: il filtro fallisce)."""
    return ["-bsf:v", "dump_extra=freq=keyframe"] if any(str(a).startswith("rtsp://") for a in input_args) else []


def ffmpeg_cmd(ffmpeg: str, input_args: list[str]) -> list[str]:
    n = now()
    offset = (n - n.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
    return [ffmpeg, "-hide_banner", "-loglevel", "error", *input_args,
            "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "copy", *extra_bsf(input_args), "-c:a", "aac", "-b:a", "64k",
            "-output_ts_offset", f"{offset:.3f}",  # tempo del file = ora del giorno
            "-f", "mpegts", "-mpegts_flags", "+resend_headers", "pipe:1"]


def record_camera(cam: dict, cfg: dict, cloud: TuyaCloud | None, retire: threading.Event | None = None):
    """retire: impostazioni della telecamera cambiate (2/12): la registrazione continua si ferma subito (nessun evento
    da finire: il file del giorno resta e la versione nuova accoda allo stesso file)."""
    name = cam_name(cam)
    import segnale
    halt = segnale.Either(stop_event, retire)
    _expect_video(name, cam)
    root = output_root(cfg)
    writer = DailyWriter(root, name)
    ffmpeg = cfg.get("ffmpeg") or percorsi.ffmpeg()
    backoff = 5
    while not halt.is_set():
        try:
            if cam.get("input_args"):
                input_args = cam["input_args"]
            elif cam.get("url"):
                input_args = ["-rtsp_transport", "tcp", "-timeout", "15000000", "-i", cam["url"]]
            else:
                url = cloud.stream_url(cam["device_id"])
                input_args = ["-rtsp_transport", "tcp", "-timeout", "15000000", "-i", url]
        except Exception as e:
            log.warning("[%s] stream non ottenuto: %s (riprovo tra %ss)", name, e, backoff)
            halt.wait(backoff)
            backoff = min(backoff * 2, 30)
            continue

        log.info("[%s] connesso, avvio registrazione", name)
        started = time.time()
        p = subprocess.Popen(ffmpeg_cmd(ffmpeg, input_args), stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, bufsize=0)
        err_lines: collections.deque[str] = collections.deque(maxlen=20)   # solo le ultime righe di ffmpeg
        threading.Thread(target=lambda: err_lines.extend(
            l.decode(errors="replace").strip() for l in p.stderr), daemon=True).start()
        rest = b""
        rollover = False
        try:
            while not halt.is_set():
                chunk = p.stdout.read(TS * 512)
                if not chunk:
                    break
                data = rest + chunk
                cut = len(data) - len(data) % TS
                # riallineamento se il flusso non inizia con il sync byte
                if data[:1] != b"\x47":
                    j = data.find(b"\x47")
                    data = data[j:] if j >= 0 else b""
                    cut = len(data) - len(data) % TS
                rest = data[cut:]
                if "anteprima" in sys.modules:
                    sys.modules["anteprima"].stream_alive(name)
                if writer.write_packets(data[:cut]):
                    rollover = True
                    break
        except OSError as e:   # disco pieno, cartella non scrivibile...: si riprova come per uno stream interrotto
            log.error("[%s] scrittura non riuscita: %s", name, e)
            err_lines.append(str(e))
            try:
                writer.close()
            except OSError:
                writer.fh = None
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()
        if halt.is_set():
            break
        if rollover:
            log.info("[%s] mezzanotte: chiudo il file del giorno e riparto sul nuovo", name)
            backoff = 5
            continue
        writer.close()
        lasted = time.time() - started
        log.warning("[%s] stream interrotto dopo %.0fs. %s", name, lasted,
                    " | ".join(mask_url(x) for x in list(err_lines)[-3:]))
        backoff = 5 if lasted > 120 else min(backoff * 2, 30)
        halt.wait(backoff)
    writer.close()


# --------------------------------------------------------------------------- pulizia
def day_dirs(root: Path):
    for d in root.glob("*/[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]"):
        try:
            yield dt.date(int(d.parent.parent.name), int(d.parent.name), int(d.name)), d
        except ValueError:
            pass


def _remove_unheld(d: Path, held: dict) -> int:
    """Cancella i file della cartella che non sono trattenuti (comportamenti.trattenuti) e le cartelle rimaste vuote.
    Restituisce quanti file trattenuti sono rimasti."""
    import comportamenti
    kept = 0
    for top, dirs, files in os.walk(d, topdown=False):
        for f in files:
            fp = Path(top) / f
            if comportamenti.is_held(fp, held):
                kept += 1
                continue
            try:
                fp.unlink()
            except OSError:
                pass
        for x in dirs:
            try:
                (Path(top) / x).rmdir()
            except OSError:
                pass
    try:
        d.rmdir()
    except OSError:
        pass
    return kept


def remove_day(d: Path, held: dict | None = None) -> bool:
    """Cancella la cartella di un giorno (e mese/anno se restano vuoti), tranne i file trattenuti (classificazioni in
    sospeso, giornate non analizzate, analisi da archiviare: 2/12, docs/COMPORTAMENTI.md). False se non e' andata via
    del tutto (permessi, file bloccati, file trattenuti)."""
    if held is None:
        shutil.rmtree(d, ignore_errors=True)
    else:
        kept = _remove_unheld(d, held)
        if kept:
            _say_every(f"trattenuti {d}", 86400, logging.INFO,
                       "%s: %d file trattenuti (classificazioni o analisi in sospeso)", d, kept)
            return False
    if d.exists():
        _say_every(f"non cancellato {d}", 3600, logging.ERROR,
                   "cartella non cancellata del tutto (permessi o file in uso?): %s", d)
        return False
    for parent in (d.parent, d.parent.parent):  # mese e anno se rimasti vuoti
        try:
            parent.rmdir()
        except OSError:
            break
    log.info("cancellato %s", d)
    return True


_orphans_told: dict[str, dt.date] = {}   # cartella di una camera non piu' configurata -> giorno dell'avviso
_told: dict[str, float] = {}             # avviso della pulizia -> ultima volta (time.monotonic())
RECORDING = threading.Event()   # questo processo ha avviato telecamere (anche accese da una programmazione)
RUN_READY = threading.Event()   # run() ha deciso se avviare telecamere: la prima pulizia lo aspetta


def _say_every(key: str, every_s: float, level: int, msg: str, *args):
    """Avviso ripetuto al massimo ogni every_s secondi (la pulizia gira ogni 10 minuti: niente registro riempito)."""
    t = time.monotonic()
    if key in _told and t - _told[key] < every_s:
        return
    _told[key] = t
    log.log(level, msg, *args)


def _keep_days(value) -> int | None:
    """Giorni di conservazione validi (numero intero >= 0), altrimenti None."""
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n >= 0 and not isinstance(value, bool) else None


def _tree_size(d: Path, held: dict | None = None) -> int:
    """Byte che si libererebbero cancellando la cartella (senza i file trattenuti)."""
    import comportamenti
    total = 0
    for top, _dirs, files in os.walk(d):
        for f in files:
            if held is not None and comportamenti.is_held(Path(top) / f, held):
                continue
            try:
                total += os.lstat(os.path.join(top, f)).st_size
            except OSError:
                pass
    return total


def _held(cfg: dict) -> dict | None:
    """File trattenuti (comportamenti.trattenuti) e ultimo giro dell'archivio; None se non leggibili: allora la
    pulizia NON cancella niente (la rotazione e' definitiva)."""
    try:
        import comportamenti
        h = comportamenti.trattenuti(cfg)
        h["_sync"] = comportamenti.last_synced(cfg)
        return h
    except Exception as e:
        log.warning("pulizia: file trattenuti non letti: %s", e)
        return None


def _synced_after(synced, day: dt.date) -> bool:
    """L'archivio ha acquisito il giorno (un giro riuscito dopo la fine del giorno successivo, che contiene la fine
    della giornata dall'alba all'alba): prima non si cancella niente di quel giorno."""
    return synced is not None and synced >= dt.datetime.combine(day + dt.timedelta(days=2), dt.time(0, 0))


def _rotate_investigation(cfg: dict, keep_by_cam: dict, default_keep, today: dt.date, held: dict, synced) -> None:
    """Prove dell'indagine (FORENSE/indagine/prove/AAAA-MM-GG/<camera>): stessa conservazione della telecamera e
    stessi file trattenuti (2/12, l'autore: nessuna prova resta oltre le scelte dell'utente)."""
    try:
        import indagine
        base = indagine.root(cfg) / "prove"
    except Exception:
        return
    if not base.exists():
        return
    for dd in sorted(base.iterdir()):
        try:
            day = dt.date.fromisoformat(dd.name)
        except ValueError:
            continue
        if not _synced_after(synced, day):
            continue
        for cd in sorted(dd.iterdir()) if dd.is_dir() else []:
            keep = keep_by_cam.get(cd.name, default_keep)
            if keep is None or (today - day).days <= keep:
                continue
            _remove_unheld(cd, held)
        try:
            dd.rmdir()
        except OSError:
            pass


def _analysis_low(cfg: dict, root: Path, min_free: float) -> bool:
    """Archivio dell'analisi su un ALTRO disco (cartella_analisi, 2/12) con lo spazio sotto la riserva: le prove
    dell'indagine stanno li', quindi la raccolta si sospende anche se il disco delle registrazioni sta bene."""
    try:
        a = percorsi.analisi(cfg)
        if not a.exists() or a.stat().st_dev == root.stat().st_dev:
            return False
        free = shutil.disk_usage(a).free
        if free < min_free:
            _say_every("spazio archivio", 3600, logging.ERROR, "spazio del disco dell'archivio dell'analisi sotto la "
                       "riserva (%.1f GB liberi): raccolta dell'indagine sospesa", free / 1024 ** 3)
            return True
    except OSError:
        return False
    return False


def _suspend_collection(cfg: dict, on: bool) -> None:
    """Spazio sotto la riserva anche dopo la pulizia: si sospendono gli spezzoni dell'indagine (i file trattenuti non si
    cancellano mai da soli; la registrazione continua e' spenta per scelta). Riprende sopra la riserva + 5 GB."""
    try:
        import indagine
        f = indagine.suspend_flag(cfg)
        if on and not f.exists():
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(now().isoformat())
            log.error("spazio sotto la riserva: sospesi gli spezzoni dell'indagine finche' non si libera spazio "
                      "(classifica o archivia le analisi per liberare i file trattenuti)")
        elif not on and f.exists():
            f.unlink()
            log.info("spazio tornato: spezzoni dell'indagine di nuovo attivi")
    except Exception as e:
        log.warning("pulizia: segno della raccolta sospesa: %s", e)


def cleanup(cfg: dict, recording: bool = True) -> dict | None:
    """Rotazione per eta' (giorni_conservazione per telecamera) e guardia dello spazio libero. recording=False (nessuna
    telecamera avviata da questo processo): la guardia avvisa soltanto, le registrazioni non crescono.
    Restituisce lo stato dello spazio dopo la pulizia per i messaggi di guasto (guasti.disk): {basso, liberi_gb,
    riserva_gb}; None = non valutabile (cartella assente, nessuna telecamera in funzione)."""
    root = output_root(cfg)
    today = now().date()
    raw_default = opt(cfg, "giorni_conservazione_predefiniti", "keep_days", default=1)
    default_keep = _keep_days(raw_default)
    if default_keep is None:
        _say_every("predefiniti", 86400, logging.WARNING,
                   "giorni_conservazione_predefiniti non valido (%r): rotazione per eta' sospesa per le telecamere "
                   "senza un valore proprio", raw_default)
    # rotazione per telecamera (anche quelle disattivate: le loro vecchie registrazioni ruotano comunque)
    keep_by_cam: dict[str, int | None] = {}
    for c in cfg.get("_tutte_le_telecamere", []):
        if not isinstance(c, dict):
            continue
        name = cam_name(c)
        raw = opt(c, "giorni_conservazione", "keep_days", default=None)
        keep = default_keep if raw is None else _keep_days(raw)
        if keep is None and raw is not None:
            # valore sbagliato in una camera: per quella camera niente cancellazioni per eta' (come le cartelle
            # orfane), le altre ruotano normalmente
            _say_every(f"giorni {name}", 86400, logging.WARNING,
                       "[%s] giorni_conservazione non valido (%r): rotazione per eta' sospesa per questa telecamera",
                       name, raw)
        keep_by_cam[name] = keep
    held = _held(cfg)
    if held is None:
        _say_every("trattenuti", 3600, logging.WARNING,
                   "pulizia: elenco dei file trattenuti non leggibile: non si cancella niente in questo giro")
    synced = held.get("_sync") if held is not None else None
    for day, d in sorted(day_dirs(root)) if held is not None else []:
        cam = d.parent.parent.parent.name
        if cam not in keep_by_cam:
            # camera rinominata o tolta (scelta dell'autore, 25/11): mai cancellata per eta', solo se manca spazio
            if _orphans_told.get(cam) != today:
                _orphans_told[cam] = today
                log.warning("cartella di una telecamera non piu' configurata: %s (non si cancella per eta', "
                            "solo se manca spazio sul disco)", cam)
            continue
        keep = keep_by_cam[cam]
        if keep is not None and (today - day).days > keep and _synced_after(synced, day):
            remove_day(d, held)
    if held is not None:
        _rotate_investigation(cfg, keep_by_cam, default_keep, today, held, synced)
    raw_min = opt(cfg, "spazio_libero_minimo_gb", "min_free_gb", default=20)
    try:
        min_gb = float(raw_min)
        if not min_gb >= 0:          # anche NaN
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        _say_every("minimo", 86400, logging.WARNING,
                   "spazio_libero_minimo_gb non valido (%r): si usa il valore predefinito di 20 GB", raw_min)
        min_gb = 20.0
    min_free = min_gb * 1024 ** 3
    if not root.exists():
        return None
    gb = 1024 ** 3

    def status(low: bool) -> dict:
        try:
            f = shutil.disk_usage(root).free
        except OSError:
            f = free
        return {"basso": low and f < min_free, "liberi_gb": f / gb, "riserva_gb": min_gb}
    free = shutil.disk_usage(root).free
    ana_low = _analysis_low(cfg, root, min_free)
    if free >= min_free:
        if ana_low:
            _suspend_collection(cfg, True)
        elif free >= min_free + 5 * 1024 ** 3:
            _suspend_collection(cfg, False)
        return status(False)
    if not recording:
        _say_every("spazio spente", 3600, logging.WARNING,
                   "spazio libero sotto %s GB (%.1f GB liberi) con nessuna telecamera in funzione: le registrazioni "
                   "non crescono, non si cancella niente (lo spazio e' occupato da altro)", raw_min, free / gb)
        return None
    old = sorted(x for x in day_dirs(root) if x[0] < today and _synced_after(synced, x[0])) if held is not None else []
    if not old:
        _say_every("spazio nessuno", 3600, logging.ERROR,
                   "spazio disco sotto %s GB e nessun giorno passato da cancellare", raw_min)
        _suspend_collection(cfg, True)      # lo spazio e' preso da file trattenuti (anche prove dell'indagine)
        return status(True)
    reclaim = sum(_tree_size(d, held) for _, d in old)
    if free + reclaim < min_free:
        _suspend_collection(cfg, True)
        # anche cancellando tutti i giorni passati (eventi compresi) non si tornerebbe al minimo: lo spazio manca per
        # altro, si avvisa soltanto e le registrazioni restano
        _say_every("spazio non basta", 3600, logging.ERROR,
                   "spazio libero sotto %s GB (%.1f GB liberi): cancellare tutti i giorni passati delle registrazioni "
                   "(%.1f GB) non basterebbe, non si cancella niente; libera spazio sul disco", raw_min, free / gb,
                   reclaim / gb)
        return status(True)
    for _day, d in old:              # dal giorno piu' vecchio; ogni cartella si prova una volta sola
        if shutil.disk_usage(root).free >= min_free:
            break
        log.warning("spazio disco basso: cancello il giorno piu' vecchio (tranne i file trattenuti)")
        remove_day(d, held)
    else:
        if shutil.disk_usage(root).free < min_free:
            _say_every("spazio resta", 3600, logging.ERROR,
                       "spazio disco ancora sotto %s GB dopo la pulizia dei giorni passati", raw_min)
    _suspend_collection(cfg, shutil.disk_usage(root).free < min_free or ana_low)
    return status(True)       # basso solo se, dopo le cancellazioni, lo spazio e' ancora sotto la riserva


def cleanup_loop():
    """Rotazione e spazio libero ogni 10 minuti, anche con tutte le telecamere spente: il config si rilegge a ogni
    giro (tutte le telecamere, accese o no); se non e' leggibile o non ha telecamere il giro si salta. La guardia dello
    spazio cancella solo se questo processo ha telecamere in funzione (RECORDING, deciso da run(): anche quelle accese da
    una programmazione, che nel file risultano spente)."""
    RUN_READY.wait(60)               # prima pulizia dopo la scelta delle telecamere da avviare
    while not stop_event.is_set():
        try:
            cfg = json.loads(CONFIG_PATH.read_text())
        except Exception as e:
            cfg = None
            log.warning("pulizia saltata: config.json non leggibile: %s", e)
        try:
            cams = opt(cfg, "telecamere", "cameras", default=[]) if isinstance(cfg, dict) else []
            if isinstance(cams, list) and cams:
                cfg["_tutte_le_telecamere"] = cams
                st = cleanup(cfg, recording=RECORDING.is_set())
                try:   # messaggio di guasto (decisione 11 c): uno quando la pulizia non basta, uno al rientro
                    import guasti
                    guasti.disk(cfg, st)
                except Exception as e:
                    log.warning("avviso dello spazio su disco non controllato: %s", e)
        except Exception as e:
            log.exception("pulizia fallita: %s", e)
        stop_event.wait(600)


# --------------------------------------------------------------------------- main
def load_config(quiet: bool = False) -> dict | None:
    try:
        cfg = json.loads(CONFIG_PATH.read_text())
    except Exception as e:
        if not quiet:
            log.error("config.json non leggibile: %s", e)
        return None
    try:   # programmazioni in corso: telecamere e servizi sovrapposti in memoria (il file non cambia)
        import programmazioni
        cfg = programmazioni.overlay(cfg)
        if cfg.get("_programmazioni_in_corso") and not quiet:
            log.info("programmazioni in corso: %s", ", ".join(cfg["_programmazioni_in_corso"]))
    except Exception as e:
        log.warning("programmazioni non applicate: %s", e)
    all_cams = opt(cfg, "telecamere", "cameras", default=[])
    t = cfg.get("tuya", {})
    cloud_ok = not any("INSERISCI" in str(t.get(k, "INSERISCI")) for k in ("client_id", "secret"))
    cams = []
    # 25/11 (l'autore): l'indagine usa solo cio' che le telecamere acquisiscono mentre sono accese: nessuna camera
    # spenta resta in analisi per l'indagine (tolta la modalita' «solo indagine»).
    for c in all_cams:
        if not opt(c, "attiva", "enabled", default=True):
            continue
        if any("INSERISCI" in str(c.get(k, "")) for k in ("url", "device_id")):
            if not quiet:
                log.warning("[%s] attiva ma con dati da completare (INSERISCI...): saltata", cam_name(c))
            continue
        if not (c.get("url") or c.get("input_args")) and not cloud_ok:
            if not quiet:
                log.warning("[%s] richiede il cloud Tuya ma le chiavi non sono compilate: saltata", cam_name(c))
            continue
        cams.append(c)
    if not cams:
        return None
    cfg["_tutte_le_telecamere"] = all_cams
    cfg["_attive"] = cams
    return cfg


def indagine_on(cfg: dict) -> bool:
    try:
        import indagine
        return bool(indagine.settings(cfg).get("attiva"))
    except Exception:
        return False


def indagine_loop(cfg: dict, stop_event):
    """Indagine: riavvio registrato, elaborazione del giorno e ricalcolo periodico (indagine_motore)."""
    try:
        import indagine
        import indagine_motore
        indagine.log_row(cfg, "registrato", "riavvio", {"telecamere": indagine.settings(cfg).get("telecamere")})
        indagine_motore.service_loop(cfg, stop_event)
    except Exception as e:
        log.exception("indagine: ciclo fermato: %s", e)


def log_hours() -> int:
    """Ore di log da conservare (config.json: "log": {"ore_conservazione": N}), letto prima del resto."""
    try:
        return max(1, int(json.loads(CONFIG_PATH.read_text()).get("log", {}).get("ore_conservazione", 24)))
    except Exception:
        return 24


def setup_logging() -> int:
    """recorder.log ruota ogni ora (recorder.log.AAAA-MM-GG_HH); si tengono le ultime N ore."""
    hours = log_hours()
    handler = logging.handlers.TimedRotatingFileHandler(LOG_PATH, when="H", interval=1, backupCount=hours)
    handlers: list[logging.Handler] = [handler]
    if sys.stdout.isatty():  # da launchd stdout va in launchd.out.log: inutile duplicare il log
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    return hours


def launchd_logs_loop(hours: int):
    """launchd.out.log / launchd.err.log (output grezzo di launchd, aperti in append): svuotati quando
    l'ultima scrittura e' piu' vecchia delle ore di conservazione, o se superano 5 MB."""
    while not stop_event.is_set():
        for f in percorsi.registro().glob("launchd.*.log"):
            try:
                st = f.stat()
                if st.st_size and (time.time() - st.st_mtime > hours * 3600 or st.st_size > 5_000_000):
                    os.truncate(f, 0)
                    log.info("svuotato %s", f.name)
            except OSError as e:
                log.warning("pulizia %s non riuscita: %s", f.name, e)
        stop_event.wait(3600)


SERVICE = "local.sentiavms.servizio"
SHUTDOWN_S = 22.0   # tempo massimo di tutto l'arresto dal segnale (plist di installa.sh: ExitTimeOut 30)
_stop_at: list[float] = []                 # istante del segnale di arresto (time.monotonic())
_threads: list[threading.Thread] = []      # thread delle telecamere avviati da run()


def _shutdown_budget() -> float:
    """Secondi per l'arresto: SHUTDOWN_S, o meno se launchd concede meno prima di SIGKILL. Il valore vero e' quello del
    servizio caricato (launchctl print: «exit timeout»), non quello del file; senza ExitTimeOut launchd ne concede 5."""
    if os.environ.get("XPC_SERVICE_NAME") != SERVICE:     # avviato a mano o da una prova: nessun limite di launchd
        return SHUTDOWN_S
    try:
        out = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{SERVICE}"], capture_output=True,
                             text=True, timeout=5).stdout
        m = re.search(r"^\s*exit timeout = (\d+)", out, re.M)
    except Exception:
        m = None
    if not m:
        return SHUTDOWN_S
    limit = int(m.group(1))
    if limit and limit < SHUTDOWN_S + 3:
        log.warning("launchd concede solo %d s per l'arresto (servizio installato senza ExitTimeOut 30): arresto "
                    "ridotto, chiusure degli eventi in corso a rischio; rieseguire installa.sh", limit)
    return max(1.0, min(SHUTDOWN_S, limit - 1.0)) if limit else SHUTDOWN_S


_budget = [SHUTDOWN_S]      # letto all'avvio da main() (_shutdown_budget)


def _on_signal(*_):
    """SIGTERM/SIGINT: chi chiude gli eventi dei veicoli lo sa prima delle telecamere (se il modulo lo prevede)."""
    if not _stop_at:
        _stop_at.append(time.monotonic())
    vm = sys.modules.get("veicoli")
    try:
        st = getattr(vm, "STOPPING", None) if vm is not None else None
        if isinstance(st, threading.Event):
            st.set()
        elif st is not None:
            vm.STOPPING = True
    except Exception:
        pass
    stop_event.set()


def _wait_closing(deadline: float):
    """All'arresto: chiusure ancora in corso (spezzoni delle persone, eventi dei veicoli) e invii su Telegram di foto e
    spezzoni gia' partiti, attesi entro il tempo (deadline, time.monotonic())."""
    fn = getattr(sys.modules.get("events"), "wait_pending", None)
    if fn:
        try:
            fn(max(0.1, deadline - time.monotonic()))
        except Exception as e:
            log.warning("chiusura degli eventi in corso non attesa: %s", e)
    wait_vehicles = getattr(sys.modules.get("veicoli"), "wait_closing", None)   # al massimo 5 s
    left = min(5.0, deadline - time.monotonic())
    if wait_vehicles and left > 0.1:
        try:
            n = wait_vehicles(left)
            if n:
                log.warning("arresto: %d chiusure di eventi dei veicoli non finite", n)
        except Exception as e:
            log.warning("chiusura degli eventi dei veicoli non attesa: %s", e)
    # foto e spezzoni delle chiusure appena fatte: l'uscita del processo non deve troncarli (se telegram lo prevede)
    wait_sends = getattr(sys.modules.get("telegram"), "wait_sends", None)
    left = deadline - time.monotonic()
    if wait_sends and left > 0.1:
        try:
            wait_sends(left)
        except Exception as e:
            log.warning("invii su Telegram in corso non attesi: %s", e)


def _run_bounded(fn, what: str, wait_s: float) -> threading.Thread:
    """fn in un thread (daemon) atteso al massimo wait_s: un relè o un lock lenti non bloccano il resto dell'arresto."""
    def body():
        try:
            fn()
        except Exception as e:
            log.warning("arresto: %s non riuscito: %s", what, e)
    th = threading.Thread(target=body, daemon=True, name=f"arresto {what}")
    th.start()
    th.join(max(0.0, wait_s))
    return th


def _close_asks(telegram, max_s: float):
    """Domande con pulsanti rimaste aperte sui telefoni (idempotente: le domande chiuse escono dall'elenco)."""
    close_all = getattr(telegram, "close_all", None)
    if not close_all or max_s < 0.3:
        return
    try:
        # anche per «Spegni il programma» o lo spegnimento del Mac: non si dice che riparte
        close_all(f"Servizio fermato o riavviato alle {dt.datetime.now():%H:%M}: questa domanda non vale più "
                  "(per l'allarme usa l'app della centrale).", max_s=max_s)
    except Exception as e:
        log.warning("domande su Telegram non chiuse: %s", e)


def _shutdown(telegram, presenza):
    """Arresto in ordine, tutto entro il tempo concesso dal segnale (launchd poi manda SIGKILL): 1) automazioni allo stato
    finale (luci, prese...); 2) telecamere e chiusure degli eventi in corso (spezzoni, veicoli, invii); 3) pulsanti
    tolti dalle domande su Telegram; 4) stato della simulazione di presenza. Ogni passo ha un tetto e gli ultimi due
    hanno il loro tempo riservato: uno lento non toglie il tempo ai successivi. I pulsanti si tolgono dopo le chiusure,
    come prima: fino ad allora un «Annulla» del conto alla rovescia dell'allarme vale ancora."""
    stop_event.set()
    start = _stop_at[0] if _stop_at else time.monotonic()
    budget = _budget[0]
    end = start + budget
    keep_presence = min(2.0, budget * 0.15)          # riservato alla simulazione di presenza
    keep_asks = min(4.0, budget * 0.25)              # riservato ai pulsanti su Telegram
    cams_until = end - keep_presence - keep_asks

    def left(until: float) -> float:
        return max(0.0, until - time.monotonic())

    actions = None
    if "azioni_tuya" in sys.modules:   # interruttori accesi da un intervento: tornano allo stato finale
        # di solito 0,4 s; se un relè non risponde si va avanti (il thread continua) e lo si riaspetta dopo
        actions = _run_bounded(sys.modules["azioni_tuya"].shutdown, "automazioni", min(4.0, left(cams_until) / 2))
    for th in _threads:
        if th.ident is not None:       # mai join su un thread non avviato (errore a meta' di run)
            th.join(left(cams_until))
    _wait_closing(cams_until)
    if actions is not None and actions.is_alive():
        actions.join(left(cams_until))
        if actions.is_alive():
            log.warning("arresto: automazioni non riportate allo stato finale in tempo")
    _close_asks(telegram, min(4.0, left(end) - keep_presence))
    if presenza is not None:
        th = _run_bounded(presenza.shutdown, "simulazione di presenza", min(2.0, left(end)))
        if th.is_alive():
            log.warning("arresto: stato della simulazione di presenza non salvato in tempo")
    log.info("arresto completato (%.1f s)", time.monotonic() - start)


def _teach_object(camera: str, event: str):
    """Oggetto classificato nell'app (elementi.teach_pending): events.teach_object trova il registro e lo spezzone con
    events.CFG, che riempie solo watch_camera. Senza telecamere in analisi CFG e' vuoto e i percorsi ricadrebbero sulla
    cartella predefinita: allora si mette il config del file, riletto a ogni oggetto (cartella delle registrazioni
    cambiata senza riavvio)."""
    import events
    if "_attive" not in events.CFG:          # "_attive" = config del servizio messo da watch_camera
        fresh = json.loads(CONFIG_PATH.read_text())
        events.CFG.clear()
        events.CFG.update(fresh)
    return events.teach_object(camera, event)


def _expect_video(name: str, cam: dict):
    """Messaggi di guasto (decisione 11 a): da ora questa telecamera deve mandare video. Mai eccezioni."""
    try:
        import guasti
        guasti.expect(name, str(opt(cam, "nome", "name", default=name)))
    except Exception as e:
        log.warning("[%s] controllo del video non avviato: %s", name, e)


def _start_bot(telegram, raw_cfg: dict | None):
    """Lettura delle risposte al bot (idempotente: parte una volta sola)."""
    if raw_cfg is None:
        return
    try:
        telegram.start_poller(raw_cfg)
    except Exception as e:
        log.warning("bot Telegram non avviato: %s", e)


def main():
    hours = setup_logging()
    threading.Thread(target=launchd_logs_loop, args=(hours,), daemon=True).start()
    import signal
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    _budget[0] = _shutdown_budget()
    # avvertenze legali non accettate (app installata): niente sorveglianza ne' bot finche' l'utente non le accetta
    # nell'app, qualunque strada abbia avviato il programma; controllo ogni 5 s, l'arresto resta immediato
    if percorsi.avvertenze_mancanti():
        log.warning("avvertenze legali non accettate: la sorveglianza aspetta l'accettazione nell'app")
        while percorsi.avvertenze_mancanti():
            if stop_event.wait(5):
                return
        log.info("avvertenze legali accettate: la sorveglianza parte")

    # (30/11) numpy importato qui, nel thread principale, prima di qualsiasi altro thread: importato in contemporanea da
    # piu' thread (archivio, aspetto, indagine, telecamere) restava a meta' («maximum recursion depth exceeded») e da
    # li' torch non si caricava piu' in tutto il processo: sorveglianza senza riconoscimento fino al riavvio
    import numpy  # noqa: F401
    # bot Telegram sempre in ascolto, anche senza telecamere attive: dal menu si possono riattivare
    sys.path.insert(0, str(BASE))  # con python -I la cartella dello script non e' nel path
    import comandi_bot
    import presenza
    import telegram
    telegram.on_text(comandi_bot.show_menu)   # prima di tutto il resto: un errore piu' sotto non spegne il bot
    try:
        raw_cfg = json.loads(CONFIG_PATH.read_text())
    except Exception as e:
        raw_cfg = None
        log.warning("config.json non leggibile all'avvio (il bot parte appena lo e'): %s", e)
    _start_bot(telegram, raw_cfg)
    if raw_cfg is not None:
        try:
            import fisionomia
            fisionomia.backlog(raw_cfg)  # riconoscimento fisionomico IN PROVA: eventi passati non ancora elaborati
        except Exception as e:
            log.warning("arretrato del riconoscimento dell'aspetto non avviato: %s", e)
    # rotazione e spazio libero: anche con tutte le telecamere spente
    threading.Thread(target=cleanup_loop, daemon=True, name="pulizia").start()

    presenza.start()  # simulazione di presenza (Shelly): gira anche senza telecamere attive
    try:
        import sessione
        sessione.start_reminder(stop_event, CONFIG_PATH)  # promemoria: rilevazioni da classificare nell'app
    except Exception as e:
        log.warning("promemoria delle rilevazioni da classificare non avviato: %s", e)
    try:
        import elementi      # archivio unico degli elementi: nuove rilevazioni, impronte, assegnazione automatica
        elementi.start_sync(stop_event, CONFIG_PATH, teach=_teach_object,
                            forget=lambda cam, event=None, box=None: __import__("events").forget_object(cam, event, box))
    except Exception as e:
        log.warning("archivio degli elementi non avviato: %s", e)
    import anteprima
    anteprima.start(stop_event)  # rilevamenti in diretta per la Live view, solo quando li chiede
    try:
        import modello_condiviso
        modello_condiviso.start(stop_event)   # un solo Qwen4 per seconda verifica e chat: caricato solo se serve
    except Exception as e:
        log.warning("modello condiviso non avviato: %s", e)
    try:
        import server_mcp
        server_mcp.start(stop_event)  # server MCP per gli assistenti AI: solo se acceso nelle Impostazioni
    except Exception as e:
        log.warning("server MCP non avviato: %s", e)
    import programmazioni
    programmazioni.watch(stop_event)  # inizio/fine delle programmazioni: avviso su Telegram e ripartenza

    def tracking():
        # inseguimento delle camere Tuya allineato a config (telecamere[i].inseguimento), solo se diverso
        try:
            import camera_events
            camera_events.apply_tracking(json.loads(percorsi.config().read_text()))
        except Exception as e:
            log.warning("inseguimento non allineato: %s", e)
    threading.Thread(target=tracking, daemon=True).start()
    try:
        run(raw_cfg)
    finally:
        _shutdown(telegram, presenza)   # anche senza telecamere avviate o dopo un errore di run()


# --------------------------------------------------------------------------- messa in uso delle sole modifiche
# (2/12, docs/APP_NATIVA.md) Il servizio non riparte piu' a ogni cambio delle impostazioni: si accorge da solo che il
# file e' cambiato (e ogni 30 s ricalcola le programmazioni), confronta con la versione in uso e mette in uso SOLO le
# differenze. Classificazione dal censimento del 2/12 (una voce non elencata = ripartenza del servizio a riposo):
#   LIVE    lette al momento dell'uso (o rilette dal file dai moduli): basta aggiornare il config condiviso;
#   CAMERA  copiate da ogni analisi all'avvio: ripartono le analisi, ognuna a fine evento, le altre non si fermano;
#   PROCESS modelli, codice del bot, registro, cartella delle registrazioni...: il servizio riparte quando niente e'
#           in corso (nessun evento aperto ne' in chiusura, nessuna procedura d'allarme, nessuna automazione).
_LIVE, _CAMERA, _PROCESS = "live", "camera", "process"
ROOT_KINDS = {
    "notifiche_alexa": _LIVE, "simulazione_presenza": _LIVE, "shelly": _LIVE, "localita": _LIVE, "latitudine": _LIVE,
    "longitudine": _LIVE, "giorni_conservazione_predefiniti": _LIVE, "spazio_libero_minimo_gb": _LIVE,
    "programmazioni": _LIVE, "smart_life": _LIVE, "allarme_tuya": _LIVE, "azioni_tuya": _LIVE,
    "generale": _LIVE,      # voci dell'app (generale › app: background, apertura all'accesso): il servizio non le usa
    "radici_precedenti": _LIVE, "versione_impostazioni": _LIVE,
    "assistente": _LIVE,    # chat dell'app (assistente.py): il programma non la usa
    "server_mcp": _LIVE,    # server_mcp.py segue da solo la sua sezione (apre, chiude, sposta l'ascolto)
    "oggetto_fisso": _CAMERA, "filtro_sfocati": _CAMERA, "persone_note": _CAMERA, "veicoli": _CAMERA,
}
SUB_KINDS = {      # sezioni con voci di tipo diverso: {voce: tipo, "*": tipo delle altre}
    "riconoscimento": {"modello": _PROCESS, "dispositivo": _PROCESS, "*": _CAMERA},
    "verifica_vlm": {"modello": _PROCESS, "*": _CAMERA},
    "notifiche_telegram": {"bot_token": _PROCESS, "*": _LIVE},
    "indagine": {"attiva": _PROCESS, "*": _CAMERA},
    "eventi": {"notifiche": _LIVE, "*": _CAMERA},
}
CAM_LIVE_KEYS = {"giorni_conservazione", "keep_days", "posizione", "inseguimento"}   # lette dal file o dall'app
_SKIP_ROOT = {"telecamere", "cameras", "_attive", "_tutte_le_telecamere", "_programmazioni_in_corso"}


def classify_changes(old: dict, new: dict) -> dict[str, set]:
    """Voci generali cambiate fra due config: {"live"|"camera"|"process": {sezione o sezione.voce}}."""
    out = {_LIVE: set(), _CAMERA: set(), _PROCESS: set()}
    for k in (set(old) | set(new)) - _SKIP_ROOT:
        if k.startswith("_") or old.get(k) == new.get(k):
            continue
        if k in SUB_KINDS and isinstance(old.get(k, {}), dict) and isinstance(new.get(k, {}), dict):
            o, n = old.get(k) or {}, new.get(k) or {}
            for sub in set(o) | set(n):
                if not sub.startswith("_") and o.get(sub) != n.get(sub):
                    out[SUB_KINDS[k].get(sub, SUB_KINDS[k]["*"])].add(f"{k}.{sub}")
        else:
            out[ROOT_KINDS.get(k, _PROCESS)].add(k)
    return out


def _cam_key(cam: dict) -> str:
    """Impronta della telecamera per il confronto: senza note (_...) ne' voci lette dal file o dall'app."""
    return json.dumps({k: v for k, v in cam.items() if not k.startswith("_") and k not in CAM_LIVE_KEYS},
                      sort_keys=True, default=str)


def service_busy() -> list[str]:
    """Cosa e' in corso adesso nel servizio (per la ripartenza a riposo): vuoto = a riposo."""
    out = []
    try:
        if "anteprima" in sys.modules:
            out += [f"evento su {n}" for n in sys.modules["anteprima"].service_load().get("eventi_aperti", [])]
    except Exception:
        out.append("stato degli eventi non letto")
    ev = sys.modules.get("events")
    if ev is not None and any(th.is_alive() for th in list(getattr(ev, "_PENDING", ()))):
        out.append("chiusura di un evento")
    vm = sys.modules.get("veicoli")
    if vm is not None and any(th.is_alive() for th in list(getattr(vm, "CLOSING", ()))):
        out.append("chiusura di un evento dei veicoli")
    am = sys.modules.get("alarm")
    if am is not None and getattr(am, "_alarm", None) is not None and am._alarm.busy:
        out.append("procedura d'allarme")
    tm = sys.modules.get("azioni_tuya")
    if tm is not None:
        try:
            out += tm.status()
        except Exception:
            out.append("stato delle automazioni non letto")
    return out


class Cameras:
    """Thread delle telecamere in funzione e messa in uso delle modifiche (dal thread principale: import di torch)."""
    CHECK_S = 2.0          # controllo del file
    RECOMPUTE_S = 30.0     # ricalcolo anche senza cambi del file (programmazioni che iniziano o finiscono)

    def __init__(self, cfg: dict, raw_cfg: dict | None, cloud, ffmpeg: str):
        self.cfg, self.raw, self.cloud, self.ffmpeg = cfg, raw_cfg, cloud, ffmpeg
        self.applied = json.loads(json.dumps(cfg, default=str))   # versione in uso (copia per il confronto)
        self.runs: dict[str, dict] = {}       # nome -> {cam, key, rec, watch, retire}
        self.restart: set[str] = set()        # telecamere da far ripartire appena ritirate
        self.rolling: list[str] = []          # voci generali cambiate: analisi da far ripartire UNA ALLA VOLTA
        self.process_pending: set[str] = set()
        self.reset_pending: set[str] = set()  # allarme / automazioni da ricreare appena a riposo
        self.announce = False                 # «Sorveglianza pronta» dopo un cambio da bot o barra
        try:
            self.mtime = CONFIG_PATH.stat().st_mtime_ns
        except OSError:
            self.mtime = 0
        self.t_recompute = time.monotonic()

    # ---------------------------------------------------------------- avvio e ritiro di una telecamera
    def _roles(self, cfg: dict, c: dict) -> tuple[bool, bool]:
        """(registrazione continua, analisi) per questa telecamera, con le regole di sempre."""
        rec = bool(opt(c, "registrazione_continua", default=True))
        det = True     # versione 2 (2/12): ogni telecamera accesa e' in analisi (tranne l'obiettivo di dettaglio)
        if det:
            try:
                import dettaglio
                if dettaglio.is_detail(cfg, c):
                    det = False          # l'obiettivo di dettaglio non ha analisi propria (lo segue il principale)
            except Exception as e:
                log.warning("obiettivi di dettaglio non letti: %s", e)
        if det and not c.get("url") and not c.get("input_args"):
            log.warning("[%s] riconoscimento persone: serve un url RTSP locale", cam_name(c))
            det = False
        return rec, det

    def start(self, c: dict, first: bool = False) -> list[threading.Thread]:
        name = cam_name(c)
        rec, det = self._roles(self.cfg, c)
        retire = threading.Event()
        run = {"cam": c, "key": _cam_key(c), "rec": None, "watch": None, "retire": retire}
        if rec:
            run["rec"] = threading.Thread(target=record_camera, args=(c, self.cfg, self.cloud, retire), daemon=True,
                                          name=f"registrazione-{name}")
        elif not det:
            log.info("[%s] registrazione continua disattivata e riconoscimento spento: non registra nulla", name)
        else:
            log.info("[%s] registrazione continua disattivata", name)
        if det:
            try:
                import torch  # noqa: F401  (nel thread principale: vedi numpy in testa a main)
            except Exception as e:
                log.warning("torch non importato (riprova la telecamera): %s", e)
            import events  # torch/transformers: caricati solo se serve (qui nel thread principale)
            run["watch"] = threading.Thread(target=events.watch_camera,
                                            args=(c, self.cfg, name, output_root(self.cfg), self.ffmpeg, stop_event,
                                                  now, retire), daemon=True, name=f"analisi-{name}")
        self.runs[name] = run
        out = [th for th in (run["rec"], run["watch"]) if th is not None]
        _threads.extend(out)
        if not first:
            for th in out:
                th.start()
            log.info("[%s] telecamera avviata con le impostazioni nuove", name)
        if out:
            RECORDING.set()
        return out

    def _alive(self, name: str) -> bool:
        run = self.runs.get(name)
        if run and any(th is not None and th.is_alive() for th in (run["rec"], run["watch"])):
            return True
        ev = sys.modules.get("events")      # chiusura dell'ultimo evento di questa telecamera ancora in corso
        return ev is not None and any(th.is_alive() and th.name == f"chiusura-{name}"
                                      for th in list(getattr(ev, "_PENDING", ())))

    def retire(self, name: str, again: bool, why: str):
        run = self.runs.get(name)
        if run is None:
            return
        if not run["retire"].is_set():
            log.info("[%s] %s: si ferma appena finito l'evento in corso%s", name, why,
                     " e riparte con le impostazioni nuove" if again else "")
            run["retire"].set()
        if again:
            self.restart.add(name)
        else:
            self.restart.discard(name)

    # ---------------------------------------------------------------- confronto
    def poll(self):
        """Dal ciclo del thread principale: cambi del file o ricalcolo periodico, poi le ripartenze in sospeso."""
        now_m = time.monotonic()
        try:
            mtime = CONFIG_PATH.stat().st_mtime_ns
        except OSError:
            mtime = self.mtime
        if mtime != self.mtime or now_m - self.t_recompute >= self.RECOMPUTE_S:
            changed_file = mtime != self.mtime
            self.mtime, self.t_recompute = mtime, now_m
            try:
                raw = json.loads(CONFIG_PATH.read_text())
            except Exception:
                raw = None                 # file a meta' o rovinato: si riprova al prossimo giro
            if raw is not None:
                new = load_config(quiet=True)
                if new is None:            # nessuna telecamera accesa: si fermano tutte, il servizio resta (bot)
                    new = dict(raw)
                    new["_attive"], new["_tutte_le_telecamere"] = [], opt(raw, "telecamere", "cameras", default=[])
                self.apply(raw, new, changed_file)
        self._tick()

    def apply(self, raw: dict, new: dict, changed_file: bool):
        ch = classify_changes(self.applied, new)
        old_cams = {cam_name(c): c for c in self.applied.get("_attive", [])}
        new_cams = {cam_name(c): c for c in new.get("_attive", [])}
        cam_changed = {n for n in old_cams.keys() & new_cams.keys() if _cam_key(old_cams[n]) != _cam_key(new_cams[n])}
        # obiettivi NON in analisi (dettaglio spento, ecc.) cambiati: il principale li tiene in memoria tampone anche
        # spenti (dettaglio.detail_for non guarda «attiva»), quindi contano come cambio della telecamera fisica
        old_all = {cam_name(c): c for c in self.applied.get("_tutte_le_telecamere", []) if isinstance(c, dict)}
        new_all = {cam_name(c): c for c in new.get("_tutte_le_telecamere", []) if isinstance(c, dict)}
        idle_changed = {n for n in (old_all.keys() | new_all.keys()) - old_cams.keys() - new_cams.keys()
                        if n not in old_all or n not in new_all or _cam_key(old_all[n]) != _cam_key(new_all[n])}
        cam_changed |= {n for n in idle_changed if re.search(r" (obiettivo \d+|superiore|inferiore)$", n)}
        if not (any(ch.values()) or cam_changed or old_cams.keys() != new_cams.keys()):
            if changed_file and self.raw is not None:
                self.raw.clear()
                self.raw.update(raw)       # note o voci lette dal file: il bot vede comunque il file nuovo
            return
        log.info("impostazioni cambiate: %s", "; ".join(
            f"{k}: {', '.join(sorted(v))}" for k, v in (("in uso subito", ch[_LIVE]), ("telecamere", ch[_CAMERA]),
                                                       ("ripartenza a riposo", ch[_PROCESS])) if v)
                 or "telecamere")
        # config condiviso aggiornato sul posto: chi lo legge al momento dell'uso vede subito i valori nuovi
        self.cfg.clear()
        self.cfg.update(new)
        if self.raw is not None:
            self.raw.clear()
            self.raw.update(raw)
        ev = sys.modules.get("events")
        if ev is not None and getattr(ev, "CFG", None):
            ev.CFG.clear()
            ev.CFG.update(new)
        self.applied = json.loads(json.dumps(new, default=str))
        for sec, mod in (("allarme_tuya", "alarm"), ("azioni_tuya", "azioni_tuya")):
            if sec in ch[_LIVE] and sys.modules.get(mod) is not None:
                self.reset_pending.add(mod)          # si ricrea con le voci nuove appena non e' in uso
        self.process_pending |= ch[_PROCESS]
        try:
            import dettaglio
            detail = {n for n, c in new_all.items() if dettaglio.is_detail(new, c)}   # anche gli obiettivi spenti
        except Exception:
            detail = set()
        base = lambda n: re.sub(r" (obiettivo \d+|superiore|inferiore)$", "", n)   # noqa: E731
        touched = set(cam_changed)
        for n in list(cam_changed | (old_cams.keys() ^ new_cams.keys())):
            if n in detail or old_cams.get(n) is not None and n not in new_cams:   # dettaglio: lo segue il principale
                touched |= {m for m in self.runs if base(m) == base(n) and m != n}
        if ch[_CAMERA]:      # una alla volta, ognuna a fine evento (mai tutte insieme): vedi _tick
            self.rolling += [n for n, r in self.runs.items()
                             if r["watch"] is not None and n not in touched and n not in self.rolling]
        for n in list(self.runs):
            if n not in new_cams:
                self.retire(n, False, "telecamera spenta")
            elif n in touched:
                self.retire(n, True, "impostazioni cambiate")
        for n, c in new_cams.items():
            if n not in self.runs:
                self.restart.add(n)
        if changed_file and (old_cams.keys() != new_cams.keys()):
            self.announce = True

    def _tick(self):
        cams = {cam_name(c): c for c in self.cfg.get("_attive", [])}
        # riallineamento con le telecamere volute: una telecamera spenta e subito riaccesa mentre finiva l'evento, o
        # accesa da una programmazione in quel momento, riparte appena ferma (mai persa)
        for n in cams:
            r = self.runs.get(n)
            if r is None or r["retire"].is_set():
                self.restart.add(n)
        # voci generali cambiate: la prossima analisi si ritira solo quando nessun'altra si sta ritirando
        while self.rolling and self.rolling[0] not in self.runs:
            self.rolling.pop(0)
        if self.rolling and not any(r["retire"].is_set() for r in self.runs.values()):
            self.retire(self.rolling.pop(0), True, "impostazioni generali cambiate")
        # telecamere ritirate e ferme davvero (chiusura dell'evento compresa): ripartono con le impostazioni attuali
        for n in list(self.restart):
            if self._alive(n):
                continue
            self.restart.discard(n)
            self.runs.pop(n, None)
            if n in cams and not stop_event.is_set():
                self.start(cams[n])
        for n in [n for n, r in self.runs.items() if r["retire"].is_set() and not self._alive(n)]:
            self.runs.pop(n, None)        # spenta: niente ripartenza
            log.info("[%s] telecamera fermata", n)
        if self.reset_pending and not service_busy():
            for mod in list(self.reset_pending):
                m = sys.modules.get(mod)
                if m is not None:
                    setattr(m, "_alarm" if mod == "alarm" else "_actions", None)
                self.reset_pending.discard(mod)
                log.info("%s: impostazioni nuove in uso", "allarme" if mod == "alarm" else "automazioni")
        if self.announce and not self.restart and not self.rolling:
            self.announce = False
            try:
                import comandi_bot
                comandi_bot.after_start(self.cfg, sorted(self.runs))
            except Exception as e:
                log.warning("«Sorveglianza pronta» non inviato: %s", e)
        if self.process_pending and not self.restart and not self.rolling and not service_busy():
            log.warning("impostazioni che richiedono la ripartenza del servizio (%s): riparto adesso, niente in corso",
                        ", ".join(sorted(self.process_pending)))
            self.process_pending.clear()
            restart_service()


def restart_service():
    """Ripartenza ordinata del servizio (launchd lo rilancia: KeepAlive)."""
    subprocess.Popen(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/local.sentiavms.servizio"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def run(raw_cfg):
    import comandi_bot
    import telegram
    cfg = load_config()
    if cfg is None and raw_cfg is not None:
        comandi_bot.after_start(raw_cfg, [])
    if cfg is None:
        RUN_READY.set()                  # nessuna telecamera in funzione: la guardia dello spazio avvisa soltanto
        log.info("nessuna telecamera attiva (o config.json da completare): in attesa, %s",
                 "il bot Telegram resta in ascolto" if getattr(telegram, "_poller_running", False)
                 else "bot Telegram spento (manca il codice del bot o un utente con i comandi)")
    while cfg is None:
        if stop_event.wait(60):          # arresto (anche il riavvio dopo un'accensione): niente avvio a meta'
            break
        if raw_cfg is None:              # config illeggibile all'avvio: il bot parte appena si legge
            try:
                raw_cfg = json.loads(CONFIG_PATH.read_text())
            except Exception:
                raw_cfg = None
            _start_bot(telegram, raw_cfg)
        cfg = load_config()
    if cfg is None or stop_event.is_set():
        # il processo che si chiude non avvia le telecamere ne' consuma il segno di «Sorveglianza pronta»
        RUN_READY.set()
        return
    t = cfg.get("tuya", {})
    cloud = TuyaCloud(t.get("endpoint", "https://openapi.tuyaeu.com"), t.get("client_id", ""), t.get("secret", "")) \
        if t.get("client_id") and "INSERISCI" not in t.get("client_id", "") else None
    output_root(cfg).mkdir(parents=True, exist_ok=True)
    ffmpeg = cfg.get("ffmpeg") or percorsi.ffmpeg()
    cams = Cameras(cfg, raw_cfg, cloud, ffmpeg)
    _start_bot(telegram, cfg)   # risposte ai pulsanti Telegram (gia' avviato all'inizio se configurato)
    if any(cams._roles(cfg, c)[1] for c in cfg["_attive"]):
        try:
            import fisionomia
            fisionomia.keep()   # con camere in analisi i modelli dell'aspetto non si liberano dopo l'arretrato
        except Exception:
            pass
        if (cfg.get("persone_note") or {}).get("attiva"):
            try:   # modelli dell'aspetto pronti per la prima conferma: solo con telecamere in analisi
                import fisionomia
                fisionomia.preload()
            except Exception as e:
                log.warning("modelli del riconoscimento dell'aspetto non precaricati: %s", e)
        try:      # torch nel thread principale prima dei thread delle telecamere (vedi numpy in testa a main)
            import torch  # noqa: F401
        except Exception as e:
            log.warning("torch non importato all'avvio (riprova ogni telecamera): %s", e)
    threads = []
    for c in cfg["_attive"]:
        threads += cams.start(c, first=True)
    RUN_READY.set()
    for th in threads:
        th.start()
    log.info("registrazione continua avviata per: %s",
             ", ".join(n for n, r in cams.runs.items() if r["rec"] is not None) or "nessuna telecamera")
    comandi_bot.after_start(cfg, sorted(cams.runs))
    try:   # telecamere accese senza video da piu' di 5 minuti: un messaggio al guasto, uno al rientro (decisione 11 a)
        import guasti
        guasti.watch_streams(cfg, stop_event)
    except Exception as e:
        log.warning("controllo del video delle telecamere non avviato: %s", e)
    if any(indagine_on(cfg) for _ in [0]):
        threading.Thread(target=indagine_loop, args=(cfg, stop_event), daemon=True, name="indagine").start()
    while not stop_event.is_set():   # messa in uso delle modifiche delle impostazioni (vedi Cameras)
        try:
            cams.poll()
        except Exception as e:
            log.exception("impostazioni nuove non messe in uso: %s", e)
        stop_event.wait(Cameras.CHECK_S)


if __name__ == "__main__":
    main()
