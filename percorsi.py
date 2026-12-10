"""Percorsi del programma, in un solo posto (2/12, piano docs/APP_NATIVA.md).

Due disposizioni:
  - sviluppo (CODE): codice, dati (config.json, stati, registro) e collegamenti .venv / models nella stessa cartella,
    come sempre;
  - app installata (SentiaVMS.app/Contents/Resources/codice): codice dentro l'app (sola lettura), dati in
    ~/Library/Application Support/SentiaVMS, registro in ~/Library/Logs/SentiaVMS, ffmpeg dentro l'app; modelli dentro
    l'app (installa.sh) o, col pacchetto pubblico, in <dati>/modelli (scaricati dall'utente: scarica_modelli.py).

Variabili per le prove e le copie (lette a ogni chiamata, non all'import):
  SENTIAVMS_DATI     cartella dei dati (config.json compreso, se SENTIAVMS_CONFIG non c'e')
  SENTIAVMS_CONFIG   file delle impostazioni (come sempre)
  SENTIAVMS_MODELLI  cartella dei modelli
"""
import os
import shutil
from pathlib import Path

CODICE = Path(__file__).resolve().parent
IN_APP = CODICE.name == "codice" and CODICE.parent.name == "Resources"
_RISORSE = CODICE.parent if IN_APP else None


def dati() -> Path:
    """Cartella dei dati dell'app (config.json, stati, abbinamenti Telegram, memoria della scena)."""
    d = os.environ.get("SENTIAVMS_DATI")
    if d:
        return Path(d)
    return Path.home() / "Library/Application Support/SentiaVMS" if IN_APP else CODICE


def dato(nome: str) -> Path:
    return dati() / nome


def avvertenze_mancanti() -> bool:
    """App installata senza l'accettazione delle avvertenze legali nella versione attuale del testo (stessa impronta di
    tray/Disclaimer.swift: SHA-256 di DISCLAIMER.md + NUL + DISCLAIMER.it.md + NUL). Allora la sorveglianza non parte.
    Copie di prova e sviluppo (fuori dall'app) non sono bloccate."""
    if not IN_APP:
        return False
    import hashlib
    import json
    data = b""
    for f in ("DISCLAIMER.md", "DISCLAIMER.it.md"):
        try:
            data += (_RISORSE / f).read_bytes() + b"\0"
        except OSError:
            pass
    impronta = hashlib.sha256(data).hexdigest() if data else "senza-file"
    try:
        return json.loads(dato(".avvertenze.json").read_text()).get("impronta") != impronta
    except Exception:
        return True


def config() -> Path:
    c = os.environ.get("SENTIAVMS_CONFIG")
    return Path(c) if c else dato("config.json")


def modelli() -> Path:
    m = os.environ.get("SENTIAVMS_MODELLI")
    if m:
        return Path(m)
    if not IN_APP:
        return CODICE / "models"
    # installazione dai sorgenti (installa.sh): modelli dentro l'app; pacchetto pubblico (9/12): scaricati dall'utente
    # nella cartella dei dati, cosi' dentro l'app non si scrive mai (firma integra)
    dentro = _RISORSE / "modelli"
    return dentro if dentro.is_dir() else dati() / "modelli"


def manuale() -> Path:
    """Manuale utente a sezioni (indice.json, immagini e disegni): dentro l'app in Resources/manuale."""
    return _RISORSE / "manuale" if IN_APP else CODICE / "manuale"


def registro() -> Path:
    """Cartella del registro del programma (recorder.log e launchd.*.log)."""
    d = os.environ.get("SENTIAVMS_LOG")          # prove e copie (come installa.sh)
    if d:
        return Path(d)
    return Path.home() / "Library/Logs/SentiaVMS" if IN_APP else dati()


def registrazioni_predefinite() -> Path:
    """Cartella delle registrazioni se il config non la dice: nell'app la cartella Filmati (macOS non chiede permessi per
    scriverci, a differenza di Scrivania e Documenti); in sviluppo la cartella sopra quella del codice."""
    return Path.home() / "Movies/SentiaVMS" if IN_APP else CODICE.parent


def registrazioni(cfg: dict) -> Path:
    """Cartella delle registrazioni scelta (config «cartella_registrazioni»)."""
    d = cfg.get("cartella_registrazioni") or cfg.get("output_dir") or str(registrazioni_predefinite())
    return Path(os.path.expanduser(str(d)))


def analisi(cfg: dict) -> Path:
    """Archivio dell'analisi (FORENSE): «cartella_analisi» se scelta a parte (2/12, l'autore), altrimenti dentro la cartella
    delle registrazioni come sempre."""
    d = cfg.get("cartella_analisi")
    return Path(os.path.expanduser(str(d))) if d else registrazioni(cfg) / "FORENSE"


def risolvi(p, cfg: dict) -> Path:
    """Percorso completo salvato prima di uno spostamento di cartelle (registro in catena: non si riscrive mai): se non
    esiste piu', lo si cerca nelle cartelle nuove elencate in «radici_precedenti» (sposta_cartelle.py)."""
    q = Path(p)
    for _ in range(10):                      # spostamenti in fila: si seguono uno dopo l'altro
        if q.exists():
            return q
        moved = False
        for r in reversed(cfg.get("radici_precedenti") or []):
            da = str(r.get("da") or "").rstrip("/")
            if da and str(q).startswith(da + "/") and r.get("a"):
                q, moved = Path(str(r["a"]).rstrip("/")) / str(q)[len(da) + 1:], True
                break
        if not moved:
            break
    return q


def _programma(nome: str) -> str:
    if IN_APP:
        p = _RISORSE / "ambiente" / "ffmpeg" / "bin" / nome
        if p.exists():
            return str(p)
    return shutil.which(nome) or f"/opt/homebrew/bin/{nome}"


def ffmpeg() -> str:
    return _programma("ffmpeg")


def ffprobe() -> str:
    return _programma("ffprobe")
