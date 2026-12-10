"""Prova dell'obiettivo di dettaglio (dettaglio.py): ruoli, memoria tampone, spezzone con i secondi prima, verdetto nel
nome, cancellazione. Tutto in una cartella temporanea, niente servizio.

  .venv/bin/python prove/prova_dettaglio.py            flusso sintetico (file generato con ffmpeg)
  .venv/bin/python prove/prova_dettaglio.py --dal-vivo flusso vero dell'obiettivo di dettaglio della prima EZVIZ in config
                                                       (sola lettura; la password non viene stampata)
"""
import datetime as dt
import json
import logging
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
import dettaglio  # noqa: E402

FF = percorsi.ffmpeg()
FP = percorsi.ffprobe()
logging.basicConfig(level=logging.INFO, format="%(message)s")
fails = []


def check(cond, what):
    print(("OK   " if cond else "ERR  ") + what)
    if not cond:
        fails.append(what)


def duration(p: Path) -> float:
    r = subprocess.run([FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def creation(p: Path) -> str:
    r = subprocess.run([FP, "-v", "error", "-show_entries", "format_tags=creation_time", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return r.stdout.strip()


# ------------------------------------------------------------------ ruoli
cfg = {"telecamere": [
    {"nome": "EZVIZ 1 superiore", "ruolo": "principale", "url": "rtsp://x/101"},
    {"nome": "EZVIZ 1 inferiore", "ruolo": "dettaglio", "url": "rtsp://x/201"},
    {"nome": "EZVIZ 2 superiore", "url": "rtsp://y/101"},
    {"nome": "EZVIZ 2 inferiore", "ruolo": "dettaglio", "url": "rtsp://y/201"},
    {"nome": "EZVIZ 3 superiore", "ruolo": "principale", "url": "rtsp://z/101"},
    {"nome": "EZVIZ 3 inferiore", "ruolo": "dettaglio", "url": "rtsp://admin:INSERISCI@z/201"},
    {"nome": "Telecamera esterna 1", "ruolo": "principale", "url": "rtsp://w/1"},
]}
T = cfg["telecamere"]
check(dettaglio.detail_for(cfg, T[0]) is T[1], "principale -> il suo dettaglio")
check(dettaglio.is_detail(cfg, T[1]), "dettaglio con un principale: niente analisi propria")
check(not dettaglio.is_detail(cfg, T[3]), "dettaglio senza principale: resta indipendente")
check(dettaglio.detail_for(cfg, T[2]) is None, "obiettivo senza ruolo: nessun dettaglio")
check(dettaglio.detail_for(cfg, T[4]) is None, "dettaglio da compilare (INSERISCI): ignorato")
check(dettaglio.detail_for(cfg, T[6]) is None, "camera a un obiettivo: nessun dettaglio")
check(dettaglio.detail_path(Path("/a/EVENTS/x_PERSONA.mp4")) == Path("/a/EVENTS/DETTAGLIO/x_PERSONA.mp4"),
      "percorso dello spezzone di dettaglio")

# ------------------------------------------------------------------ flusso
live = "--dal-vivo" in sys.argv
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    if live:
        conf = json.loads(percorsi.config().read_text())
        cam = next(c for c in conf["telecamere"] if c.get("ruolo") == "dettaglio" or
                   str(c.get("nome", "")).endswith("inferiore") and "INSERISCI" not in str(c.get("url")))
        print("flusso vero:", cam["nome"])
    else:
        src = td / "sorgente.mp4"
        subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=15", "-t", "40",
                        "-c:v", "libx264", "-g", "15", "-pix_fmt", "yuv420p", str(src)], check=True)
        cam = {"nome": "Prova inferiore", "input_args": ["-re", "-i", str(src)]}
    stop = threading.Event()
    feed = dettaglio.DetailFeed(cam, "Prova superiore", FF, keep_s=8, stop_event=stop)
    for _ in range(40):
        if feed.alive():
            break
        time.sleep(0.5)
    check(feed.alive(), "flusso del dettaglio in memoria tampone")
    time.sleep(9)                    # memoria piena: 8 s + un GOP
    ev = td / "Prova" / "2026" / "11" / "26" / "EVENTS"
    ev.mkdir(parents=True)
    base = ev / "Prova superiore_2026-11-26_12-00-00"
    t_first = time.monotonic()
    wall = dt.datetime.now()
    clip = feed.open(base, t_first - 5, t_first, wall)
    check(clip is not None, "spezzone di dettaglio avviato all'evento")
    time.sleep(6)
    feed.release(clip)               # fine dell'evento principale: smette di scrivere subito
    size = clip.ts_path.stat().st_size
    time.sleep(1.5)
    check(clip.ts_path.stat().st_size == size, "dopo la fine dell'evento non scrive piu'")
    out = clip.close(FF)
    check(out is not None and out.suffix == ".mp4" and out.exists(), "convertito in mp4 in EVENTS/DETTAGLIO")
    if out:
        d = duration(out)
        exp = (wall - clip.wall_start).total_seconds() + 6
        check((wall - clip.wall_start).total_seconds() >= 4.9 and abs(d - exp) < 1.5,
              f"durata = secondi prima ({(wall - clip.wall_start).total_seconds():.1f}, almeno 5) + 6 s: {d:.1f} s")
        ct = creation(out)
        start = clip.wall_start
        check(bool(ct) and abs((dt.datetime.fromisoformat(ct.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
                                - start).total_seconds()) < 1.5 and (wall - start).total_seconds() >= 4.5,
              f"creation_time = inizio reale ({ct}, {(wall - start).total_seconds():.1f} s prima del rilevamento)")
        clip.rename("PERSONA")
        check(clip.path.name == base.name + "_PERSONA.mp4" and clip.path.exists(), "verdetto nel nome")
        clip.delete()
        check(not clip.path.exists(), "spezzone cancellato con l'evento scartato")
    stop.set()
    feed.stop()
    feed.th.join(15)
    check(not feed.th.is_alive(), "flusso fermato all'arresto")

# ------------------------------------------------------------------ volti dallo spezzone di dettaglio (modello finto)
import numpy as np  # noqa: E402
import volti  # noqa: E402


class FakeModels:
    def faces_full(self, frame):
        self.size = frame.shape
        return [(np.zeros((5, 2), np.float32), 0.9, 30.0)]

    def align(self, frame, pts):
        return np.zeros((112, 112, 3), np.uint8)

    def quality(self, face):
        return 0.6


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    v = td / "Cam" / "EVENTS" / "DETTAGLIO" / "x.mp4"
    v.parent.mkdir(parents=True)
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=15", "-t", "8",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(v)], check=True)
    cfgv = {"cartella_registrazioni": str(td)}
    row = {"file": {"dettaglio": "Cam/EVENTS/DETTAGLIO/x.mp4"}, "figure_max": 1, "offset_spezzone_s": 5.0}
    volti.MAX_FRAMES = 4
    m, kept = FakeModels(), []
    info = volti.detail_faces(cfgv, row, m, kept)
    check(info and info["fotogrammi"] == 4 and info["volti_trovati"] == 4 and info["utilizzabili"] == 4
          and all(k["fonte"] == "dettaglio" for k in kept) and m.size[:2] == (720, 1280),
          f"volti dal dettaglio: {info}")
    kept2 = []
    info2 = volti.detail_faces(cfgv, {**row, "figure_max": 2}, m, kept2)
    check(info2["saltato"] and not kept2, "con piu' figure nell'evento i volti del dettaglio non si usano")
    check(volti.detail_faces(cfgv, {"file": {}}, m, []) is None, "evento senza dettaglio: niente")

print("\nTUTTO OK" if not fails else f"\n{len(fails)} ERRORI")
sys.exit(1 if fails else 0)
