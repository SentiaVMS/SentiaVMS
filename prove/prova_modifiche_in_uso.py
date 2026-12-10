"""Prova della messa in uso delle sole modifiche (2/12, docs/APP_NATIVA.md), con il modello vero e senza servizio.

  .venv/bin/python prove/prova_modifiche_in_uso.py [spezzone.mp4]

Due telecamere finte riproducono a ciclo uno spezzone vero con una persona (cartella temporanea, niente Telegram,
allarme o automazioni veri). Poi:
1. classificazione delle voci cambiate (subito / telecamere / ripartenza a riposo);
2. con un evento aperto su «Prova A» si cambia un'impostazione di A: A finisce l'evento (chiusura normale, non
   «interruzione») e riparte con il valore nuovo; «Prova B» non si ferma mai (stesso thread, nessun ritiro);
3. B spenta nel file: si ferma, A non se ne accorge;
4. una voce che richiede la ripartenza del servizio aspetta che niente sia in corso (il comando e' finto).
"""
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402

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
logging.getLogger("sentiavms").addHandler(grab)
logging.getLogger("sentiavms").setLevel(logging.INFO)

import recorder  # noqa: E402

# 1. classificazione
old = {"eventi": {"soglia_confidenza": 0.5, "notifiche": {"x": 1}}, "notifiche_telegram": {"bot_token": "a", "utenti": []},
       "riconoscimento": {"modello": "m", "tasselli": 2}, "notifiche_alexa": {"attiva": True}, "log": {"ore": 24}}
new = json.loads(json.dumps(old))
new["eventi"]["notifiche"]["x"] = 2
new["notifiche_telegram"]["utenti"] = ["@a"]
new["notifiche_alexa"]["attiva"] = False
c = recorder.classify_changes(old, new)
check(c["live"] == {"eventi.notifiche", "notifiche_telegram.utenti", "notifiche_alexa"} and not c["camera"]
      and not c["process"], f"voci lette all'uso: {sorted(c['live'])}")
new["riconoscimento"]["tasselli"] = 1
new["eventi"]["soglia_confidenza"] = 0.6
c = recorder.classify_changes(old, new)
check(c["camera"] == {"riconoscimento.tasselli", "eventi.soglia_confidenza"}, f"voci delle telecamere: {sorted(c['camera'])}")
new["riconoscimento"]["modello"] = "n"
new["log"]["ore"] = 48
new["sezione_sconosciuta"] = 1
c = recorder.classify_changes(old, new)
check(c["process"] == {"riconoscimento.modello", "log", "sezione_sconosciuta"},
      f"ripartenza a riposo (anche per le voci non elencate): {sorted(c['process'])}")

# 2-4. telecamere finte
src = Path(sys.argv[1]) if len(sys.argv) > 1 else max(
    Path(os.path.expanduser(json.loads(percorsi.config().read_text()).get("cartella_registrazioni", "~/Desktop/SentiaVMS")))
    .glob("*/2026/*/*/EVENTS/*_PERSONA.mp4"), key=lambda p: p.stat().st_mtime)
print("spezzone:", src.name)
FF = percorsi.ffmpeg()

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    clip = td / "persona.mp4"
    subprocess.run(["cp", "-c", str(src), str(clip)], check=True)
    loop = ["-re", "-stream_loop", "-1", "-i", str(clip)]
    cams = [{"nome": n, "attiva": True, "registrazione_continua": False, "riconoscimento_persone": True,
             "input_args": loop} for n in ("Prova A", "Prova B")]
    real = json.loads(percorsi.config().read_text())
    cfg = {"cartella_registrazioni": str(td / "reg"), "eventi": dict(real.get("eventi", {})),
           "riconoscimento": dict(real.get("riconoscimento", {})), "verifica_vlm": {"attiva": False},
           "veicoli": {"attiva": False}, "indagine": {"attiva": False}, "persone_note": {"attiva": False},
           "telecamere": cams}
    cfg["eventi"].update({"durata_massima_secondi": 25, "secondi_dopo_fine_rilevamento": 4,
                          "notifiche": {"accecamento": {"attivo": False}, "estraneo": {"attivo": False}}})
    path = td / "config.json"
    path.write_text(json.dumps(cfg, indent=2))
    os.environ["SENTIAVMS_CONFIG"] = str(path)
    os.environ["SENTIAVMS_DATI"] = str(td)
    recorder.CONFIG_PATH = path
    import events
    import anteprima
    events.SCENE_PATH = td / "scena.json"
    launched = []
    recorder.restart_service = lambda: launched.append(["launchctl", "kickstart", "-k"])   # niente launchctl vero

    loaded = recorder.load_config()
    mgr = recorder.Cameras(loaded, json.loads(path.read_text()), None, FF)
    for c0 in loaded["_attive"]:
        for th in mgr.start(c0, first=True):
            th.start()
    a_old, b_th = mgr.runs["Prova A"]["watch"], mgr.runs["Prova B"]["watch"]

    def wait(cond, secs, step=1.0):
        t0 = time.time()
        while time.time() - t0 < secs:
            mgr.poll()
            if cond():
                return True
            time.sleep(step)
        return False

    opened = wait(lambda: "Prova A" in anteprima.service_load()["eventi_aperti"], 240)
    check(opened, "evento aperto su Prova A (modello vero)")
    t_change = time.time()
    raw = json.loads(path.read_text())
    raw["telecamere"][0]["filtro_nebbia"] = {"modalita": "spento"}
    path.write_text(json.dumps(raw, indent=2))
    mgr.poll()
    check(mgr.runs["Prova A"]["retire"].is_set() and a_old.is_alive(), "A: ritiro chiesto, evento ancora in corso")
    check(not mgr.runs["Prova B"]["retire"].is_set(), "B: nessun ritiro")
    restarted = wait(lambda: mgr.runs.get("Prova A", {}).get("watch") not in (None, a_old), 180)
    check(restarted, f"A ripartita con le impostazioni nuove ({time.time() - t_change:.0f} s dopo il cambio)")
    check(mgr.runs["Prova A"]["cam"].get("filtro_nebbia") == {"modalita": "spento"}, "A: valore nuovo in uso")
    a_lines = [l for l in grab.lines if "[Prova A]" in l]
    check(any("evento" in l and "chiuso" in l.lower() or "durata massima" in l for l in a_lines) or
          list((td / "reg").glob("Prova A/*/*/*/EVENTS/*.mp4")), "A: l'evento in corso e' stato chiuso e salvato")
    check(not any("interruzione" in l for l in a_lines), "A: evento chiuso normalmente (non «interruzione»)")
    check(mgr.runs["Prova B"]["watch"] is b_th and b_th.is_alive(), "B: stesso thread, mai fermato")

    # 2b. A spenta con un evento aperto e riaccesa prima che finisca: deve ripartire (mai persa)
    if wait(lambda: "Prova A" in anteprima.service_load()["eventi_aperti"], 240):
        a_before = mgr.runs["Prova A"]["watch"]
        raw = json.loads(path.read_text())
        raw["telecamere"][0]["attiva"] = False
        path.write_text(json.dumps(raw, indent=2))
        mgr.poll()
        retiring = mgr.runs["Prova A"]["retire"].is_set()
        time.sleep(2.1)                                   # mtime diverso
        raw["telecamere"][0]["attiva"] = True
        path.write_text(json.dumps(raw, indent=2))
        mgr.poll()
        back = wait(lambda: mgr.runs.get("Prova A", {}).get("watch") not in (None, a_before)
                    and not mgr.runs["Prova A"]["retire"].is_set(), 180)
        check(retiring and back and mgr.runs["Prova A"]["watch"].is_alive(),
              "A spenta e riaccesa mentre finiva l'evento: ripartita")
    else:
        check(False, "A spenta e riaccesa: nessun evento aperto per la prova")

    # 2c. voce generale delle telecamere cambiata: le analisi ripartono UNA ALLA VOLTA
    a_th, b_th2 = mgr.runs["Prova A"]["watch"], mgr.runs["Prova B"]["watch"]
    raw = json.loads(path.read_text())
    raw["eventi"]["soglia_confidenza"] = float(raw["eventi"].get("soglia_confidenza", 0.5)) + 0.01
    path.write_text(json.dumps(raw, indent=2))
    most = [0]

    def both_new():
        most[0] = max(most[0], sum(r["retire"].is_set() for r in mgr.runs.values()))
        return all(mgr.runs.get(n, {}).get("watch") not in (None, old) and not mgr.runs[n]["retire"].is_set()
                   for n, old in (("Prova A", a_th), ("Prova B", b_th2)))
    check(wait(both_new, 300, 0.5), "voce generale: A e B ripartite con il valore nuovo")
    check(most[0] <= 1, f"mai piu' di una telecamera ferma alla volta (massimo visto: {most[0]})")
    b_th = mgr.runs["Prova B"]["watch"]

    # 3. B spenta
    raw = json.loads(path.read_text())
    raw["telecamere"][1]["attiva"] = False
    path.write_text(json.dumps(raw, indent=2))
    stopped = wait(lambda: "Prova B" not in mgr.runs, 180)
    check(stopped and not b_th.is_alive(), "B spenta: ferma")
    a_now = mgr.runs.get("Prova A", {}).get("watch")
    check(a_now is not None and a_now.is_alive() and not mgr.runs["Prova A"]["retire"].is_set(), "A non toccata")

    # 4. ripartenza del servizio solo a riposo
    raw = json.loads(path.read_text())
    raw["log"] = {"ore_conservazione": 12}
    path.write_text(json.dumps(raw, indent=2))
    mgr.poll()
    busy = recorder.service_busy()
    check(bool(launched) == (not busy) or not busy, f"ripartenza: {'aspetta (' + ', '.join(busy) + ')' if busy else 'subito'}")
    wait(lambda: bool(launched), 120)
    check(launched and launched[-1][:3] == ["launchctl", "kickstart", "-k"], "ripartenza chiesta quando niente e' in corso")

    recorder.stop_event.set()
    for r in list(mgr.runs.values()):
        for th in (r["rec"], r["watch"]):
            if th is not None:
                th.join(60)
    events.wait_pending(30)

print("TUTTO OK" if ok else "ERRORI")
sys.exit(0 if ok else 1)
