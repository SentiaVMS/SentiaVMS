"""Prova di percorsi.py nelle due disposizioni (2/12, docs/APP_NATIVA.md), senza toccare niente di vero.

  .venv/bin/python prove/prova_percorsi.py

1. sviluppo (CODE): dati, config, registro accanto al codice, modelli in models/, registrazioni nella cartella sopra;
2. app installata: copia di percorsi.py in un finto SentiaVMS.app/Contents/Resources/codice -> dati in Application
   Support, registro in Logs, modelli e ffmpeg dentro l'app;
3. le variabili SENTIAVMS_DATI / SENTIAVMS_CONFIG / SENTIAVMS_MODELLI valgono a ogni chiamata (anche dopo l'import).
"""
import importlib.util
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
HOME = Path.home()
ok = True


def check(cond, msg):
    global ok
    print(("OK   " if cond else "ERR  ") + msg)
    ok = ok and bool(cond)


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


for k in ("SENTIAVMS_DATI", "SENTIAVMS_CONFIG", "SENTIAVMS_MODELLI"):
    os.environ.pop(k, None)

# 1. sviluppo
P = load(BASE / "percorsi.py", "percorsi_sviluppo")
check(not P.IN_APP, "sviluppo: non e' l'app")
check(P.dati() == BASE and P.config() == BASE / "config.json", "sviluppo: dati e config accanto al codice")
check(P.registro() == BASE, "sviluppo: registro accanto al codice")
check(P.modelli() == BASE / "models", "sviluppo: modelli in models/")
check(P.registrazioni_predefinite() == BASE.parent, "sviluppo: registrazioni nella cartella sopra CODE")

# 2. app installata (finta)
tmp = Path(tempfile.mkdtemp(prefix="prova_percorsi_")).resolve()   # /var -> /private/var, come __file__
try:
    res = tmp / "SentiaVMS.app" / "Contents" / "Resources"
    (res / "codice").mkdir(parents=True)
    shutil.copy(BASE / "percorsi.py", res / "codice" / "percorsi.py")
    fb = res / "ambiente" / "ffmpeg" / "bin"
    fb.mkdir(parents=True)
    for n in ("ffmpeg", "ffprobe"):
        (fb / n).write_text("#!/bin/sh\n")
        (fb / n).chmod(0o755)
    A = load(res / "codice" / "percorsi.py", "percorsi_app")
    check(A.IN_APP, "app: riconosciuta da Resources/codice")
    check(A.dati() == HOME / "Library/Application Support/SentiaVMS", "app: dati in Application Support")
    check(A.config() == HOME / "Library/Application Support/SentiaVMS/config.json", "app: config in Application Support")
    check(A.registro() == HOME / "Library/Logs/SentiaVMS", "app: registro in ~/Library/Logs/SentiaVMS")
    check(A.modelli() == res / "modelli", "app: modelli dentro l'app")
    check(A.ffmpeg() == str(fb / "ffmpeg") and A.ffprobe() == str(fb / "ffprobe"), "app: ffmpeg e ffprobe dell'app")
    check(A.registrazioni_predefinite() == HOME / "Desktop/SentiaVMS", "app: registrazioni predefinite ~/Desktop/SentiaVMS")

    # 3. variabili lette a ogni chiamata
    os.environ["SENTIAVMS_DATI"] = str(tmp / "dati")
    check(A.dati() == tmp / "dati" and A.config() == tmp / "dati" / "config.json", "SENTIAVMS_DATI dopo l'import")
    os.environ["SENTIAVMS_CONFIG"] = str(tmp / "altro.json")
    check(A.config() == tmp / "altro.json", "SENTIAVMS_CONFIG vince su SENTIAVMS_DATI per il config")
    os.environ["SENTIAVMS_MODELLI"] = str(tmp / "m")
    check(A.modelli() == tmp / "m", "SENTIAVMS_MODELLI")
    check(P.registro() == tmp / "dati", "sviluppo: il registro segue SENTIAVMS_DATI (prove su copie)")
finally:
    for k in ("SENTIAVMS_DATI", "SENTIAVMS_CONFIG", "SENTIAVMS_MODELLI"):
        os.environ.pop(k, None)
    shutil.rmtree(tmp, ignore_errors=True)

print("TUTTO OK" if ok else "ERRORI")
sys.exit(0 if ok else 1)
