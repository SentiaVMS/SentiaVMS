"""Registro degli eventi della sorveglianza (21/11/2026, passo 1 del piano di sviluppo dell'indagine).

Un file per mese in <cartella registrazioni>/FORENSE/sorveglianza/eventi_AAAA-MM.jsonl: una riga JSON per fatto, solo
in aggiunta (mai riscritto), cartella 700 e file 600. Fuori da EVENTS (che ruota e deve contenere solo mp4 + jpg) e non
toccato da rotazione, «Spazio su disco» o «Elimina registrazioni» (saltano FORENSE).

Righe (campo "tipo"):
  esito     un evento chiuso: camera, tempi, verdetto, conferma propria/ereditata, voti, riquadri, percorso, figure,
            luce, nebbia, uscite partite, eventi collegati, file con impronta SHA-256
  domanda / risposta / chiusa / estesa / pulsante   classificazione da Telegram (classifica.py)
  estraneo  (26/11) evento «estraneo nella proprieta'» deciso: camera, evento (nome dell'evento della sorveglianza),
            quando (piedi entrati), conferma propria/ereditata, riquadro e piedi in frazioni, area «dentro», riconoscimento
            {esito familiare/non familiare/incerto/non valutato, tipo, codice, nome, gruppo, probabilita, sostegno, motivo},
            attivo (evento acceso in «Eventi e spezzoni»), pausa, pausa_restante_s, pausa_minuti, canali_scelti, canali
            inviati (telegram, alexa, allarme, automazioni, luci). Scritta anche in pausa o con l'evento spento.
  accecamento (26/11) fase «inizio»: id, camera, inizio, rilevato, climax, tipo_accecamento (abbagliamento /
            oscuramento / sfocatura), persistenza_s, regime, sensibilita, misure, riferimento, foto (percorso relativo
            alla cartella delle registrazioni) + foto_sha256, attivo, pausa, pausa_restante_s, pausa_minuti,
            canali_scelti, canali. Fase «fine» con lo stesso id: inizio, fine, durata_s, tipo_accecamento, motivo,
            misure, rientro_telegram.
  allarme_risposta   risposta data su Telegram alla domanda dell'allarme (alarm.py)
Ogni riga porta "prec" = SHA-256 della riga precedente dello stesso file: una catena che fa scoprire righe tolte o
cambiate (la verifica e l'ancoraggio orario arriveranno con il registro dell'indagine).

Un solo scrittore: il servizio. Gli altri (finestra, forense) leggono. Uso:
  registro_eventi.py --leggi [AAAA-MM-GG [AAAA-MM-GG]]   righe del periodo (JSON su una riga per evento)
  registro_eventi.py --verifica                          controlla la catena di ogni file
"""
import datetime as dt
import hashlib
import json
import logging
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
VERSION = 1
_lock = threading.Lock()
_last: dict[str, str] = {}     # file -> impronta dell'ultima riga scritta


def root(cfg: dict, folder: str = "sorveglianza") -> Path:
    return percorsi.analisi(cfg) / folder


# registri: (cartella, prefisso). «sorveglianza» lo scrive solo il servizio; «sessione» solo la finestra dell'analisi
# forense (sessione.py): due scrittori, due file, due catene
SORVEGLIANZA = ("sorveglianza", "eventi")
SESSIONE = ("sessione", "classificazioni")


def month_file(cfg: dict, when: dt.datetime | None = None, reg=SORVEGLIANZA) -> Path:
    when = when or dt.datetime.now()
    return root(cfg, reg[0]) / f"{reg[1]}_{when:%Y-%m}.jsonl"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tail_hash(path: Path) -> str:
    """Impronta dell'ultima riga del file (per continuare la catena dopo un riavvio)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            back = min(size, 65536)
            f.seek(size - back)
            lines = f.read().splitlines()
        for line in reversed(lines):
            if line.strip():
                return _sha(line.decode("utf-8"))
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning("registro degli eventi: ultima riga non letta: %s", e)
    return ""


def append(cfg: dict, row: dict, reg=SORVEGLIANZA) -> bool:
    """Aggiunge una riga (mai eccezioni verso chi chiama: la sorveglianza non deve fermarsi)."""
    try:
        path = month_file(cfg, reg=reg)
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(path.parent, 0o700)
                os.chmod(path.parent.parent, 0o700)
            except OSError:
                pass
            key = str(path)
            if key not in _last:
                _last[key] = _tail_hash(path)
            full = {"v": VERSION, "t": dt.datetime.now().astimezone().isoformat(timespec="milliseconds"), **row,
                    "prec": _last[key]}
            text = json.dumps(full, ensure_ascii=False, separators=(",", ":"))
            new = not path.exists()
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, (text + "\n").encode("utf-8"))
                os.fsync(fd)
            finally:
                os.close(fd)
            if new:
                os.chmod(path, 0o600)
            _last[key] = _sha(text)
        return True
    except Exception as e:
        log.warning("registro degli eventi: riga non scritta (%s): %s", row.get("tipo"), e)
        return False


def file_sha(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def read(cfg: dict, start: dt.date | None = None, end: dt.date | None = None, kinds=None, reg=SORVEGLIANZA) -> list[dict]:
    """Righe del periodo [start, end] (date di «t»), di tutti i file mensili coinvolti."""
    out = []
    d = root(cfg, reg[0])
    if not d.exists():
        return out
    for f in sorted(d.glob(f"{reg[1]}_*.jsonl")):
        try:
            month = dt.datetime.strptime(f.stem.split("_", 1)[1], "%Y-%m").date()
        except ValueError:
            continue
        if end and month > end:
            continue
        if start and (month.replace(day=28) + dt.timedelta(days=4)).replace(day=1) <= start:
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if kinds and r.get("tipo") not in kinds:
                continue
            try:
                day = dt.datetime.fromisoformat(r["t"]).date()
            except Exception:
                day = None
            if day and ((start and day < start) or (end and day > end)):
                continue
            out.append(r)
    return out


def verify(cfg: dict, reg=SORVEGLIANZA) -> list[str]:
    """Problemi trovati nella catena (lista vuota = tutto a posto)."""
    problems = []
    d = root(cfg, reg[0])
    for f in sorted(d.glob(f"{reg[1]}_*.jsonl")) if d.exists() else []:
        prev = ""
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                problems.append(f"{f.name} riga {n}: non leggibile")
                prev = _sha(line)
                continue
            if r.get("prec", "") != prev:
                problems.append(f"{f.name} riga {n}: la catena non torna (riga tolta o cambiata prima di questa)")
            prev = _sha(line)
    return problems


def main():
    cfg_path = percorsi.config()
    cfg = json.loads(cfg_path.read_text())
    args = sys.argv[1:]
    if args[:1] == ["--leggi"]:
        start = dt.date.fromisoformat(args[1]) if len(args) > 1 else None
        end = dt.date.fromisoformat(args[2]) if len(args) > 2 else start
        print(json.dumps(read(cfg, start, end), ensure_ascii=False))
    elif args[:1] == ["--verifica"]:
        p = verify(cfg) + verify(cfg, SESSIONE)
        print(json.dumps({"ok": not p, "problemi": p}, ensure_ascii=False))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
