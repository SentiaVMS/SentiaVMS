"""Obiettivo di dettaglio e messa in uso delle modifiche (recorder.Cameras), con il modello vero e senza servizio.

  .venv/bin/python prove/prova_dettaglio_modifiche.py [spezzone_PERSONA.mp4]

Una telecamera finta a due obiettivi: «Prova superiore» (principale) riproduce a ciclo uno spezzone PERSONA vero,
«Prova inferiore» (dettaglio) un video sintetico. Cartella temporanea, niente Telegram/allarme/automazioni.
Controlla:
1. il dettaglio non ha un'analisi propria (nessun thread di analisi, nessuna cartella EVENTS sua); il principale lo
   tiene in memoria tampone;
2. cambiando una voce del DETTAGLIO nel file si ritira e riparte il PRINCIPALE (che legge il dettaglio solo all'avvio),
   con il valore nuovo; il dettaglio resta senza analisi; nessuna ripartenza del servizio;
3. dettaglio spento («attiva» falso): il principale riparte e continua a tenerlo in memoria tampone (il flusso del
   dettaglio va a prescindere dalla sua «attiva»); cambiando ancora una voce del dettaglio spento il principale
   deve ripartire di nuovo.
"""
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
import fixture_reali as FX  # noqa: E402

ok = True


def check(cond, msg):
    global ok
    print(("OK   " if cond else "ERR  ") + msg, flush=True)
    ok = ok and bool(cond)


class Grab(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, r):
        self.lines.append(r.getMessage())


grab = Grab()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
logging.getLogger("sentiavms").addHandler(grab)
logging.getLogger("sentiavms").setLevel(logging.INFO)

import recorder  # noqa: E402

src = Path(sys.argv[1]) if len(sys.argv) > 1 else FX.persona_clip(FX.real_cfg())
if src is None:
    FX.skip("nessuno spezzone PERSONA di 20-90 s nelle registrazioni")
    sys.exit(1)
FF = percorsi.ffmpeg()
P, D = "Prova superiore", "Prova inferiore"

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    clip = td / "persona.mp4"
    subprocess.run(["cp", "-c", str(src), str(clip)], check=True)
    synth = []
    for i, pattern in enumerate(("testsrc2", "smptebars", "rgbtestsrc")):
        f = td / f"dettaglio{i}.mp4"
        subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"{pattern}=size=1280x720:rate=15", "-t", "60",
                        "-c:v", "libx264", "-g", "30", "-pix_fmt", "yuv420p", str(f)], check=True)
        synth.append(["-re", "-stream_loop", "-1", "-i", str(f)])
    cams = [{"nome": P, "ruolo": "principale", "attiva": True, "registrazione_continua": False,
             "input_args": ["-re", "-stream_loop", "-1", "-i", str(clip)]},
            {"nome": D, "ruolo": "dettaglio", "attiva": True, "registrazione_continua": False, "input_args": synth[0]}]
    real = FX.real_cfg()
    cfg = {"cartella_registrazioni": str(td / "reg"), "eventi": dict(real.get("eventi", {})),
           "riconoscimento": dict(real.get("riconoscimento", {})), "verifica_vlm": {"attiva": False},
           "veicoli": {"attiva": False}, "indagine": {"attiva": False}, "persone_note": {"attiva": False},
           "versione_impostazioni": 2, "telecamere": cams}
    cfg["eventi"].pop("notifiche", None)
    cfg["eventi"].update({"durata_massima_secondi": 25, "secondi_dopo_fine_rilevamento": 4})
    path = td / "config.json"
    path.write_text(json.dumps(cfg, indent=2))
    os.environ["SENTIAVMS_CONFIG"] = str(path)
    os.environ["SENTIAVMS_DATI"] = str(td)
    recorder.CONFIG_PATH = path
    import dettaglio
    import events
    events.SCENE_PATH = td / "scena.json"
    launched = []
    recorder.restart_service = lambda: launched.append("kickstart")   # niente launchctl vero

    loaded = recorder.load_config()
    mgr = recorder.Cameras(loaded, json.loads(path.read_text()), None, FF)
    for c0 in loaded["_attive"]:
        for th in mgr.start(c0, first=True):
            th.start()

    def wait(cond, secs, step=1.0):
        t0 = time.time()
        while time.time() - t0 < secs:
            mgr.poll()
            if cond():
                return True
            time.sleep(step)
        return False

    def feeds():   # avvii della memoria tampone del dettaglio da parte del principale
        return sum(1 for l in grab.lines if l.startswith(f"[{P}] obiettivo di dettaglio in memoria tampone"))

    def write(change):
        time.sleep(1.1)          # mtime diverso dal giro prima
        raw = json.loads(path.read_text())
        change(raw)
        path.write_text(json.dumps(raw, indent=2))

    def restarted(old):
        return lambda: (mgr.runs.get(P, {}).get("watch") not in (None, old)
                        and not mgr.runs[P]["retire"].is_set() and mgr.runs[P]["watch"].is_alive())

    # 1. ruoli
    det_cam = next(c for c in loaded["_attive"] if c["nome"] == D)
    check(mgr._roles(loaded, det_cam)[1] is False, "dettaglio: nessuna analisi secondo recorder.Cameras._roles")
    check(mgr.runs[D]["watch"] is None and mgr.runs[D]["rec"] is None, "dettaglio: nessun thread (analisi o registrazione)")
    check(mgr.runs[P]["watch"] is not None, "principale: analisi avviata")
    check(wait(lambda: feeds() >= 1, 120), "principale: dettaglio in memoria tampone")

    # 2. voce del dettaglio cambiata -> ritiro e ripartenza del principale
    p_old = mgr.runs[P]["watch"]
    write(lambda raw: raw["telecamere"][1].__setitem__("input_args", synth[1]))
    mgr.poll()
    check(mgr.runs[P]["retire"].is_set(), "dettaglio cambiato: ritiro del principale chiesto")
    check(wait(restarted(p_old), 240), "principale ripartito con le impostazioni nuove")
    d_now = dettaglio.detail_for(mgr.cfg, mgr.runs[P]["cam"])
    check(d_now is not None and d_now.get("input_args") == synth[1], "il principale legge il dettaglio con il valore nuovo")
    check(wait(lambda: feeds() >= 2, 60), "principale: dettaglio di nuovo in memoria tampone")
    check(D in mgr.runs and mgr.runs[D]["watch"] is None, "dettaglio: ancora senza analisi propria")

    # 3. dettaglio spento: il principale riparte e lo tiene comunque in memoria tampone
    p_old = mgr.runs[P]["watch"]
    n_feeds = feeds()
    write(lambda raw: raw["telecamere"][1].__setitem__("attiva", False))
    check(wait(restarted(p_old), 240), "dettaglio spento: principale ripartito")
    check(wait(lambda: feeds() > n_feeds, 60), "dettaglio spento: il principale lo tiene comunque in memoria tampone")
    check(D not in mgr.runs, "dettaglio spento: nessuna voce in funzione per il dettaglio")
    p_old = mgr.runs[P]["watch"]
    write(lambda raw: raw["telecamere"][1].__setitem__("input_args", synth[2]))
    mgr.poll()
    again = wait(restarted(p_old), 90)
    check(again, "dettaglio SPENTO cambiato: il principale riparte con il valore nuovo")
    if not again:
        d_now = dettaglio.detail_for(mgr.cfg, mgr.runs[P]["cam"])
        print("     il principale tiene il dettaglio vecchio fino alla prossima ripartenza "
              f"(nel config in uso: {'nuovo' if (d_now or {}).get('input_args') == synth[2] else 'vecchio'})")

    check(not list((td / "reg").glob(f"{D}/*/*/*/EVENTS")), "nessuna cartella EVENTS del dettaglio")
    check(not launched, "nessuna ripartenza del servizio")

    recorder.stop_event.set()
    for r in list(mgr.runs.values()):
        for th in (r["rec"], r["watch"]):
            if th is not None:
                th.join(60)
    events.wait_pending(30)

print("TUTTO OK" if ok else "ERRORI")
os._exit(0 if ok else 1)
