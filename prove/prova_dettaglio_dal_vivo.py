"""Prova DAL VIVO dell'obiettivo di dettaglio: events.watch_camera sul principale vero (con il riconoscimento e la seconda
verifica del config), spezzoni di dettaglio dal secondo obiettivo vero. Isolata dal servizio: config.json non cambia,
nessuna notifica / allarme / automazione (le loro sezioni non sono passate), registro e spezzoni in una cartella a parte.

  .venv/bin/python prove/prova_dettaglio_dal_vivo.py CARTELLA [SECONDI] [NOME_PRINCIPALE] [--estraneo]

--estraneo: tutta l'inquadratura del principale e' un'area «dentro» e l'evento «estraneo» invia su Telegram e Alexa
FINTI: le foto che partirebbero (principale e dettaglio) sono copiate in CARTELLA/INVII, niente rete.

Default: 300 s, il primo obiettivo con ruolo «principale» del config. Alla fine stampa gli eventi del registro.
Le password non vengono mai stampate ne' scritte su disco.
"""
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

fake = "--estraneo" in sys.argv
sys.argv = [a for a in sys.argv if a != "--estraneo"]
out = Path(sys.argv[1]).expanduser()
secs = float(sys.argv[2]) if len(sys.argv) > 2 else 300
real = json.loads(percorsi.config().read_text())
cams = real["telecamere"]
main = next(c for c in cams if (c.get("nome") == sys.argv[3] if len(sys.argv) > 3 else c.get("ruolo") == "principale"))
main = {**main, "attiva": True, "riconoscimento_persone": True, "riconoscimento_veicoli": False, "registrazione_continua": False}
others = [c for c in cams if c is not main and c.get("nome") != main["nome"]]
cfg = {"cartella_registrazioni": str(out), "eventi": dict(real.get("eventi", {})),
       "riconoscimento": dict(real.get("riconoscimento", {})), "verifica_vlm": dict(real.get("verifica_vlm", {})),
       "persone_note": {"attiva": False}, "oggetto_fisso": dict(real.get("oggetto_fisso", {})),
       "filtro_sfocati": dict(real.get("filtro_sfocati", {}))}
cfg["eventi"]["notifiche"] = {"accecamento": {"attivo": False}, "estraneo": {"attivo": fake, "pausa_minuti": 0}}
if fake:
    main = {**main, "aree": [{"nome": "tutto", "zone": [{"nome": "prova", "tipo": "dentro",
                                                         "punti": [[0, 0], [1, 0], [1, 1], [0, 1]]}]}],
            "notifiche": {"estraneo": {"telegram": True, "alexa": True, "allarme": False, "automazioni": False}}}
out.mkdir(parents=True, exist_ok=True)
(out / "config_prova.json").write_text(json.dumps(cfg))          # senza telecamere: niente indirizzi su disco
os.environ["SENTIAVMS_CONFIG"] = str(out / "config_prova.json")
cfg["telecamere"] = [main] + others
cfg["_tutte_le_telecamere"] = cfg["telecamere"]
cfg["_attive"] = [main]

import events  # noqa: E402
import recorder  # noqa: E402
if fake:
    import shutil
    import alexa  # noqa: E402
    import telegram  # noqa: E402
    sent_dir = out / "INVII"
    sent_dir.mkdir(exist_ok=True)
    n = [0]

    def keep(kind, f, text):
        n[0] += 1
        if f is not None and Path(f).exists():
            shutil.copy(f, sent_dir / f"{n[0]:02d}_{kind}{Path(f).suffix}")
        print(f"*** INVIO {n[0]:02d} {kind}: {text}", flush=True)
    telegram.configured = lambda c: True
    telegram.notify_photo = lambda c, photo, caption, camera=None, skip_need=None: keep("telegram_foto", photo, caption)
    telegram.notify_video = lambda c, video, caption, camera=None, skip_need=None: keep("telegram_video", video, caption)
    telegram.send_async = lambda c, method, data, files, what, *a, **k: keep("telegram_" + what, None,
                                                                            (data or {}).get("text"))
    alexa.ready = alexa.configured = lambda c: True
    alexa.notify = lambda c, cam, when, photo, speech=None, kind="persona": keep("alexa_" + kind, photo, speech)
events.SCENE_PATH = out / "scena.json"
stop = threading.Event()
th = threading.Thread(target=events.watch_camera, args=(main, cfg, main["nome"], out, percorsi.ffmpeg(), stop,
                                                         recorder.now), daemon=True)
th.start()
print(f"\n>>> PROVA DAL VIVO su «{main['nome']}» per {secs:.0f} s: passa davanti alla telecamera <<<\n", flush=True)
t0 = time.time()
while time.time() - t0 < secs and th.is_alive():
    time.sleep(1)
stop.set()
th.join(60)
events.wait_pending(60)
rows = []
for f in (out / "FORENSE" / "sorveglianza").glob("eventi_*.jsonl"):
    rows += [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
for r in rows:
    if r.get("tipo") == "esito":
        print(json.dumps({k: r.get(k) for k in ("evento", "durata_s", "verdetto", "conferma", "voti", "dettaglio")},
                         ensure_ascii=False))
        print("   file:", (r.get("file") or {}).get("video"), "|", (r.get("file") or {}).get("dettaglio"))
print("eventi:", sum(1 for r in rows if r.get("tipo") == "esito"), flush=True)
os._exit(0)
