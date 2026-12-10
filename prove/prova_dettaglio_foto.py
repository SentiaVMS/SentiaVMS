"""Prova della foto del dettaglio su Telegram e Alexa per l'evento «estraneo» (events.watch_camera vero, modello e seconda
verifica veri, Telegram e Alexa FINTI che registrano gli invii, niente allarme/automazioni). Tutto in una cartella
temporanea (registro, memoria della scena), cancellata alla fine.

  .venv/bin/python prove/prova_dettaglio_foto.py [--non-inquadrato | --ripiego] [SPEZZONE_PERSONA.mp4]
--ripiego: il PTZ non e' leggibile durante l'evento (fotogramma attuale non disponibile): la foto del dettaglio si
ricava alla chiusura dal fotogramma migliore dello spezzone, sempre almeno 10 s dopo la foto del principale.

Con il dettaglio che inquadra (stesso spezzone): foto del principale + foto del dettaglio su Telegram e Alexa, spezzone
principale + spezzone del dettaglio su Telegram. Con --non-inquadrato (video sintetico): solo la foto e lo spezzone del
principale, nessuna foto del dettaglio, avviso «non ha inquadrato» al posto del video del dettaglio.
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
FF = percorsi.ffmpeg()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
fails = []


def check(cond, what):
    print(("OK   " if cond else "ERR  ") + what, flush=True)
    if not cond:
        fails.append(what)


missed = "--non-inquadrato" in sys.argv
args = [a for a in sys.argv[1:] if not a.startswith("--")]
import fixture_reali as FX  # noqa: E402  (spezzone scelto dalle registrazioni vere, in sola lettura)
# spezzone lungo (>= 40 s): conferma del VLM (~5-15 s) + intervallo fisso di 10 s prima della foto del dettaglio, il
# tutto con l'evento ancora aperto (lo spezzone si riproduce una volta sola)
_r = FX.real_cfg()
src = Path(args[0]) if args else (FX.persona_clip(_r, 40, 100, principal=True) or FX.persona_clip(_r, 40, 180))
if src is None:
    FX.skip("nessuno spezzone PERSONA di 40-180 s nelle registrazioni")
    sys.exit(1)
real = json.loads(percorsi.config().read_text())
SENT = []

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    det_src = td / "sintetico.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=15", "-t", "300",
                    "-c:v", "libx264", "-g", "30", "-pix_fmt", "yuv420p", str(det_src)], check=True)
    everywhere = [{"nome": "tutto", "zone": [{"nome": "giardino", "tipo": "dentro",
                                              "punti": [[0, 0], [1, 0], [1, 1], [0, 1]]}]}]
    cams = [{"nome": "Prova superiore", "ruolo": "principale", "attiva": True, "registrazione_continua": False,
             "riconoscimento_persone": True, "input_args": ["-re", "-i", str(src)], "aree": everywhere,
             # versione 2 delle impostazioni (notifiche.py): evento attivo e canali scelti sulla telecamera
             "notifiche": {"estraneo": {"attivo": True, "pausa_minuti": 0, "telegram": True, "alexa": True,
                                        "allarme": False, "automazioni": False},
                           "accecamento": {"attivo": False, "telegram": False, "alexa": False, "allarme": False,
                                           "automazioni": False}}},
            {"nome": "Prova inferiore", "ruolo": "dettaglio", "attiva": True, "registrazione_continua": False,
             "input_args": ["-re", "-i", str(det_src if missed else src)]}]
    cfg = {"cartella_registrazioni": str(td / "reg"), "eventi": dict(real.get("eventi", {})),
           "riconoscimento": dict(real.get("riconoscimento", {})), "verifica_vlm": dict(real.get("verifica_vlm", {})),
           "persone_note": {"attiva": False}, "telecamere": cams, "versione_impostazioni": 2}
    cfg["eventi"].pop("notifiche", None)       # versione 2: niente interruttori generali degli eventi
    (td / "config.json").write_text(json.dumps({k: v for k, v in cfg.items() if k != "telecamere"}))
    os.environ["SENTIAVMS_CONFIG"] = str(td / "config.json")
    cfg["_tutte_le_telecamere"] = cams
    cfg["_attive"] = [cams[0]]

    import alexa
    import events
    import recorder
    import telegram
    telegram.configured = lambda c: True
    telegram.notify_photo = lambda c, photo, caption, camera=None, skip_need=None: SENT.append(
        ("telegram", "foto", photo.name, caption, photo.read_bytes()[:2], time.monotonic()))
    telegram.notify_video = lambda c, video, caption, camera=None, skip_need=None: SENT.append(
        ("telegram", "video", video.name, caption, None, time.monotonic()))
    telegram.send_async = lambda c, method, data, files, what, *a, **k: SENT.append(
        ("telegram", what, None, (data or {}).get("text") or (data or {}).get("caption"), None, time.monotonic()))
    alexa.ready = alexa.configured = lambda c: True
    alexa.notify = lambda c, cam, when, photo, speech=None, kind="persona": SENT.append(
        ("alexa", kind, photo.name if photo else None, speech, photo.read_bytes()[:2] if photo else None,
         time.monotonic()))
    events.SCENE_PATH = td / "scena.json"
    if "--ripiego" in sys.argv:
        import dettaglio
        dettaglio.DetailFeed.latest_frame = lambda self: None

    stop = threading.Event()
    th = threading.Thread(target=events.watch_camera, args=(cams[0], cfg, "Prova superiore", td / "reg", FF, stop,
                                                             recorder.now), daemon=True)
    th.start()
    t0 = time.time()
    def closed():   # evento chiuso DEL TUTTO: la riga «esito» del registro e' l'ultima cosa scritta alla chiusura
        return list((td / "reg").glob("Prova superiore/*/*/*/EVENTS/*.mp4")) and any(
            json.loads(l).get("tipo") == "esito" for f in (td / "reg").glob("FORENSE/sorveglianza/eventi_*.jsonl")
            for l in f.read_text().splitlines() if l.strip())
    while time.time() - t0 < 300 and not closed():
        time.sleep(2)
    time.sleep(3)
    stop.set()
    th.join(60)
    events.wait_pending(30)

    print("\nINVII:")
    for s in SENT:
        print("  ", s[0], s[1], s[2], "|", s[3])
    photos_tg = [s for s in SENT if s[0] == "telegram" and s[1] == "foto"]
    photos_al = [s for s in SENT if s[0] == "alexa"]
    videos = [s for s in SENT if s[0] == "telegram" and s[1] == "video"]
    det_tg = [s for s in photos_tg if "dettaglio" in s[3]]
    det_al = [s for s in photos_al if s[1] == "estraneo_dettaglio"]
    check(any("dettaglio" not in s[3] for s in photos_tg), "Telegram: foto del principale")
    check(any(s[1] == "estraneo" for s in photos_al), "Alexa: annuncio con la foto del principale")
    check(any("dettaglio" not in s[3] for s in videos), "Telegram: spezzone del principale")
    if missed:
        check(not det_tg and not det_al, "nessuna foto del dettaglio (il PTZ non ha inquadrato)")
        check(any(s[1] == "messaggio" and "non ha inquadrato" in (s[3] or "") for s in SENT),
              "Telegram: avviso «non ha inquadrato» al posto del video del dettaglio")
    else:
        check(len(det_tg) == 1 and det_tg[0][4] == b"\xff\xd8", "Telegram: UNA foto del dettaglio (jpg)")
        check(len(det_al) == 1 and det_al[0][4] == b"\xff\xd8", "Alexa: UN annuncio con la foto del dettaglio")
        check(any("dettaglio" in s[3] for s in videos), "Telegram: spezzone del dettaglio")
        main_tg = next(s for s in photos_tg if "dettaglio" not in s[3])
        main_al = next(s for s in photos_al if s[1] == "estraneo")
        gap_tg, gap_al = det_tg[0][5] - main_tg[5], det_al[0][5] - main_al[5]
        if "--ripiego" in sys.argv:   # foto ricavata alla chiusura: quando finisce l'evento, ma mai prima di 10 s
            check(gap_tg >= 9.9 and gap_al >= 9.9,
                  f"foto del dettaglio alla chiusura, almeno 10 s dopo la foto del principale (Telegram {gap_tg:.1f} s, "
                  f"Alexa {gap_al:.1f} s)")
        else:
            check(9.9 <= gap_tg <= 14 and 9.9 <= gap_al <= 14,
                  f"foto del dettaglio dopo l'intervallo fisso di 10 s (Telegram {gap_tg:.1f} s, Alexa {gap_al:.1f} s)")
        dv = next(s for s in videos if "dettaglio" in s[3])
        check(dv[5] >= det_tg[0][5], "spezzone del dettaglio dopo la sua foto")
        order = [("D" if "dettaglio" in s[3] else "P") + s[1][0] for s in SENT if s[0] == "telegram"]
        print("   ordine su Telegram:", order)
        ev = list((td / "reg").glob("Prova superiore/*/*/*/EVENTS/DETTAGLIO/*.jpg"))
        check(len(ev) == 1 and ev[0].stem == list((td / "reg").glob(
            "Prova superiore/*/*/*/EVENTS/DETTAGLIO/*.mp4"))[0].stem, f"foto del dettaglio salvata accanto allo spezzone ({[e.name for e in ev]})")

print("\nTUTTO OK" if not fails else f"\n{len(fails)} ERRORI")
os._exit(1 if fails else 0)
