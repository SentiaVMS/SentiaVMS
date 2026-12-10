"""Un solo modello di visione e linguaggio per tutto SentiaVMS (4/12, richiesta dell'autore): Qwen4 35B-A3B fa sia la seconda
verifica della sorveglianza (voti persona/animale/altro, analisi del mattino dell'indagine) sia la chat dell'assistente.

Il PROGRAMMA (recorder.py -> start) e' l'unico che lo avvia: un server mlx-vlm su 127.0.0.1 con una chiave casuale e
3 richieste in parallelo (--max-num-seqs 3: chat + voti + analisi del mattino; misurato il 4/12: un voto 1,6 s da solo,
1,7 s mentre la chat scrive). Il modello e' caricato solo se serve:
  - sorveglianza: almeno una telecamera in analisi con la seconda verifica (events -> need("cam:<nome>", True));
  - chat: l'assistente (processo dell'app) lo chiede con RICHIESTA {pid} finche' la chat e' avviata.
Nessuno dei due -> scaricato. Stato per l'assistente in STATO {porta, chiave, pronto, errore, programma} (600).

La chat cede il passo agli eventi: mentre la sorveglianza vota (VOTI, aggiornato a ogni voto) l'assistente non manda
richieste nuove (un voto che arriva mentre la chat legge un testo molto lungo passa da 1,6 a ~8 s: misurato il 4/12).
Lettura del prompt a passi di 1024 token (con 2048 il voto aspettava di piu', con 512 la chat era troppo lenta).
Il programma controlla il server: morto o bloccato -> riavvio; memoria non sufficiente -> errore detto, nuovo tentativo.

  python modello_condiviso.py --stato     stato letto dal file (prove)
"""
import json
import logging
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402

log = logging.getLogger("sentiavms")

MODELLO = "mlx-community/Qwen4-35B-A3B-8bit"
PORTA = 47813
CONTESTO = 131_072            # memoria di una richiesta (la chat la usa tutta; un voto ~2k token)
MAX_TOKEN = 12_000
PARALLELE = 3
PASSO_LETTURA = 1024
RICHIESTA = ".modello_richiesta.json"
STATO = ".modello_condiviso.json"
PID = ".modello_condiviso.pid"
VOTI = ".modello_voti"
VOTI_FRESCHI_S = 4.0          # la chat aspetta finche' l'ultimo voto e' piu' recente di cosi'
CARICAMENTO_MAX_S = 600
RIPROVA_MEMORIA_S = 60


# --------------------------------------------------------------------------- utilita' comuni
def model_path(repo: str = MODELLO) -> Path | None:
    """Cartella del modello: dentro l'app (modelli/hf), o in arrivo (scaricato, in attesa dell'installazione)."""
    import glob
    folder = "models--" + repo.replace("/", "--")
    for root in (percorsi.modelli() / "hf" / "hub",
                 Path.home() / "Library/Caches/SentiaVMS/modelli_in_arrivo/hf/hub"):
        for s in sorted(glob.glob(str(root / folder / "snapshots" / "*"))):
            if (Path(s) / "config.json").exists() and glob.glob(str(Path(s) / "*.safetensors")):
                return Path(s)
    return None


def memory_needed(path: Path) -> float:
    """GB che servono: i pesi (tutti in memoria) + la memoria delle richieste + un margine."""
    try:
        weights = sum(f.stat().st_size for f in Path(path).glob("*.safetensors"))
    except OSError:
        weights = 0
    return weights / 1e9 + 6


def memory_available() -> float | None:
    """GB liberabili subito (liberi + inattivi + riutilizzabili), da vm_stat; None se non si legge."""
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
        page = int(re.search(r"page size of (\d+)", out).group(1))
        n = {k: int(v) for k, v in re.findall(r"Pages (free|inactive|speculative|purgeable):\s+(\d+)", out)}
        return sum(n.values()) * page / 1e9
    except Exception:
        return None


def _pid_alive(pid) -> bool:
    try:
        pid = int(pid)
        if pid <= 1:
            return False
        os.kill(pid, 0)
        return True
    except (ValueError, TypeError, ProcessLookupError):
        return False
    except PermissionError:
        return True


def _write_json(name: str, data: dict):
    f = percorsi.dato(name)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=f"{name}.", suffix=".tmp")     # 600
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh)
    os.replace(tmp, f)


def _read_json(name: str) -> dict:
    try:
        d = json.loads(percorsi.dato(name).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# --------------------------------------------------------------------------- lato assistente (processo dell'app)
def request():
    """La chat e' avviata: il programma carica il modello (se non lo e' gia' per la sorveglianza)."""
    _write_json(RICHIESTA, {"pid": os.getpid()})


def release():
    """Fine della chat: il modello resta solo se serve alla sorveglianza."""
    if _read_json(RICHIESTA).get("pid") == os.getpid():
        percorsi.dato(RICHIESTA).unlink(missing_ok=True)


def requested() -> bool:
    return _read_json(RICHIESTA).get("pid") == os.getpid()


def status() -> dict:
    """Stato scritto dal programma; vuoto se il programma non c'e' (o il file e' di un programma morto)."""
    st = _read_json(STATO)
    return st if st and _pid_alive(st.get("programma")) else {}


def votes_running() -> bool:
    try:
        return time.time() - percorsi.dato(VOTI).stat().st_mtime < VOTI_FRESCHI_S
    except OSError:
        return False


# --------------------------------------------------------------------------- lato programma
class Manager:
    def __init__(self):
        self.proc = None
        self.key = None
        self.ready = False
        self.error = None
        self.needs: set[str] = set()      # «cam:<nome>»: telecamere in analisi con la seconda verifica
        self.lock = threading.Lock()
        self.ready_event = threading.Event()
        self.wake = threading.Event()
        self.next_try = 0.0
        self.last_vote_mark = 0.0
        self.bad_checks = 0
        self.repo = MODELLO
        self.path = None          # il server vuole nel campo «model» il percorso del modello caricato

    # -- chi lo usa
    def need(self, who: str, on: bool):
        with self.lock:
            (self.needs.add if on else self.needs.discard)(who)
        self.wake.set()

    def wanted(self) -> str | None:
        with self.lock:
            if self.needs:
                return "sorveglianza"
        if _pid_alive(_read_json(RICHIESTA).get("pid")):
            return "chat"
        return None

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{PORTA}{path}"

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}

    def mark_vote(self):
        """Chiamata a ogni voto: la chat non manda richieste nuove per qualche secondo."""
        now = time.time()
        if now - self.last_vote_mark > 1.0:
            self.last_vote_mark = now
            try:
                f = percorsi.dato(VOTI)
                f.touch()
            except OSError:
                pass

    # -- vita del server
    def _publish(self):
        try:
            _write_json(STATO, {"porta": PORTA, "chiave": self.key if self.ready else None, "pronto": self.ready,
                                "errore": self.error, "programma": os.getpid(), "modello": self.repo,
                                "percorso": self.path,
                                "caricamento": bool(self.proc is not None and not self.ready)})
        except OSError as e:
            log.warning("modello condiviso: stato non scritto: %s", e)

    def _kill_stale(self):
        """Server rimasto da un programma chiuso male (60 GB di memoria): fermato prima di riaccenderlo."""
        try:
            pid = int(percorsi.dato(PID).read_text())
            cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
            if "mlx_vlm.server" in cmd:
                log.warning("modello condiviso: fermo il server rimasto acceso (pid %d)", pid)
                try:
                    os.killpg(pid, signal.SIGTERM)
                except OSError:
                    os.kill(pid, signal.SIGTERM)
                for _ in range(60):
                    time.sleep(0.25)
                    if not _pid_alive(pid):
                        break
                else:
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except OSError:
                        pass
        except (OSError, ValueError):
            pass
        percorsi.dato(PID).unlink(missing_ok=True)

    def _health(self) -> dict | None:
        try:
            req = urllib.request.Request(self.url("/health"), headers=self.headers())
            with urllib.request.urlopen(req, timeout=3) as r:
                return json.loads(r.read() or b"{}")
        except Exception:
            return None

    def _start(self, why: str):
        path = model_path(self.repo)
        if path is None:
            self.error = "Il modello non è installato: si installa con l'aggiornamento dell'app."
            self.next_try = time.time() + 600
            log.error("modello condiviso %s non trovato", self.repo)
            return
        self._kill_stale()
        need, have = memory_needed(path), memory_available()
        if have is not None and have < need:
            self.error = (f"Il Mac non ha abbastanza memoria libera per caricare il modello di SentiaVMS (servono circa "
                          f"{need:.0f} GB, ora ne sono liberi circa {have:.0f}): chiudi le app che ne usano molta.")
            self.next_try = time.time() + RIPROVA_MEMORIA_S
            log.error("modello condiviso non caricato: memoria libera %.0f GB, ne servono %.0f; riprovo fra %d s",
                      have, need, RIPROVA_MEMORIA_S)
            return
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", PORTA)) == 0:
                self.error = f"la porta {PORTA} è occupata da un altro programma"
                self.next_try = time.time() + RIPROVA_MEMORIA_S
                log.error("modello condiviso: porta %d occupata", PORTA)
                return
        self.key = secrets.token_urlsafe(24)
        self.path = str(path)
        env = {**os.environ, "MLX_VLM_SERVER_API_KEY": self.key, "APC_ENABLED": "1", "APC_DISK_ENABLED": "0",
               "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONUNBUFFERED": "1",
               "MAX_KV_SIZE": str(CONTESTO), "PREFILL_STEP_SIZE": str(PASSO_LETTURA)}
        logf = open(percorsi.registro() / "modello_condiviso.log", "ab")
        log.info("modello condiviso: carico %s (per %s)", self.repo, why)
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-m", "mlx_vlm.server", "--host", "127.0.0.1", "--port", str(PORTA),
             "--model", str(path), "--max-tokens", str(MAX_TOKEN), "--max-num-seqs", str(PARALLELE),
             "--log-level", "WARNING"],
            env=env, stdin=subprocess.DEVNULL, stdout=logf, stderr=logf, start_new_session=True)
        percorsi.dato(PID).write_text(str(self.proc.pid))
        self.error, self.ready, self.bad_checks = None, False, 0
        self.ready_event.clear()
        self.started = time.time()
        self._publish()

    def _stop(self, why: str):
        p, self.proc = self.proc, None
        self.ready = False
        self.ready_event.clear()
        if p is not None and p.poll() is None:
            log.info("modello condiviso: scaricato (%s)", why)
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                p.terminate()
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    p.kill()
        percorsi.dato(PID).unlink(missing_ok=True)
        self._publish()

    def _check(self):
        """Server acceso: pronto? vivo? altrimenti riavvio."""
        if self.proc.poll() is not None:
            log.error("modello condiviso: il server si è fermato (codice %s): lo riavvio", self.proc.returncode)
            self.proc = None
            self.ready = False
            self.ready_event.clear()
            self.next_try = time.time() + 5
            return
        st = self._health()
        if not self.ready:
            if st and st.get("preload_failures"):
                log.error("modello condiviso: caricamento fallito: %s", st.get("preload_failures"))
                self.error = "Il modello non si è caricato."
                self._stop("caricamento fallito")
                self.next_try = time.time() + RIPROVA_MEMORIA_S
            elif st and st.get("model_ready"):
                self.ready = True
                self.ready_event.set()
                log.info("modello condiviso pronto in %.0f s", time.time() - self.started)
                self._publish()
            elif time.time() - self.started > CARICAMENTO_MAX_S:
                self.error = "Il modello non si è caricato in 10 minuti."
                self._stop("caricamento troppo lungo")
                self.next_try = time.time() + RIPROVA_MEMORIA_S
            return
        if st is None:
            self.bad_checks += 1
            if self.bad_checks >= 6:          # ~30 s senza risposta (non solo occupato: /health risponde anche sotto carico)
                log.error("modello condiviso: non risponde da 30 s: lo riavvio")
                self._stop("non risponde")
                self.next_try = time.time() + 2
        else:
            self.bad_checks = 0

    def loop(self, stop_event: threading.Event):
        self._kill_stale()
        self._publish()
        while not stop_event.is_set():
            try:
                why = self.wanted()
                if why and self.proc is None and time.time() >= self.next_try:
                    self._start(why)
                    self._publish()
                elif not why and self.proc is not None:
                    self._stop("non serve piu' ne' alla sorveglianza ne' alla chat")
                elif self.proc is not None:
                    self._check()
                if not why and self.error:
                    self.error = None
                    self._publish()
            except Exception as e:
                log.exception("modello condiviso: %s", e)
            self.wake.wait(1.0 if (self.proc is not None and not self.ready) else 5.0)
            self.wake.clear()
        self._stop("programma chiuso")
        percorsi.dato(STATO).unlink(missing_ok=True)

    # -- per la sorveglianza (stesso processo)
    def wait_ready(self, timeout: float) -> bool:
        return self.ready_event.wait(timeout)

    def ask(self, images: list, text: str, max_tokens: int, timeout: float = 30) -> str:
        """Una domanda con immagini (PIL), senza ragionamento, temperatura 0: il testo della risposta."""
        import base64
        import io
        if not self.ready:
            raise RuntimeError("modello condiviso non pronto")
        content = []
        for im in images:
            b = io.BytesIO()
            im.save(b, "JPEG", quality=90)
            content.append({"type": "image_url",
                            "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()}})
        content.append({"type": "text", "text": text})
        body = {"model": self.path, "max_tokens": max_tokens, "temperature": 0.0, "enable_thinking": False,
                "stream": False, "messages": [{"role": "user", "content": content}]}
        self.mark_vote()
        req = urllib.request.Request(self.url("/v1/chat/completions"), json.dumps(body).encode(), self.headers())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out = json.loads(r.read())
        finally:
            self.mark_vote()
        return (out["choices"][0]["message"].get("content") or "").strip()


_manager: Manager | None = None


def get() -> Manager:
    global _manager
    if _manager is None:
        _manager = Manager()
    return _manager


def _kill_now():
    """Uscita del programma (anche se il thread non fa in tempo): il server non deve restare con 60 GB in memoria."""
    m = _manager
    p = m.proc if m else None
    if p is not None and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(15)
        except Exception:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
    try:
        percorsi.dato(PID).unlink(missing_ok=True)
        percorsi.dato(STATO).unlink(missing_ok=True)
    except OSError:
        pass


def start(stop_event: threading.Event):
    """Nel programma: il thread che carica, controlla e scarica il modello."""
    import atexit
    atexit.register(_kill_now)
    m = get()
    threading.Thread(target=m.loop, args=(stop_event,), daemon=True, name="modello condiviso").start()
    return m


if __name__ == "__main__":
    if "--stato" in sys.argv:
        st = status()
        st.pop("chiave", None)
        print(json.dumps(st, ensure_ascii=False))
    else:
        print(__doc__)
