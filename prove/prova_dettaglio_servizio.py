"""Prova del percorso completo dell'obiettivo di dettaglio dentro events.watch_camera (modello vero, niente VLM, niente
notifiche): obiettivo principale = uno spezzone PERSONA vero riprodotto in tempo reale, obiettivo di dettaglio = video
sintetico. Controlla: evento aperto, spezzone di dettaglio in EVENTS/DETTAGLIO con lo stesso nome, riga «esito» del
registro con file.dettaglio e sha256, recorder che non avvia un'analisi propria per il dettaglio.
Tutto in una cartella temporanea (registro, memoria della scena). Usa la GPU per ~1 minuto.

  .venv/bin/python prove/prova_dettaglio_servizio.py [--inquadrato] [SPEZZONE_PERSONA.mp4]
  --inquadrato: il dettaglio riproduce lo stesso spezzone (persona inquadrata); senza: video sintetico (NON inquadrata)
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


framed = "--inquadrato" in sys.argv
args = [a for a in sys.argv[1:] if not a.startswith("--")]
import fixture_reali as FX  # noqa: E402  (spezzone scelto dalle registrazioni vere, in sola lettura)
src = Path(args[0]) if args else (FX.persona_clip(FX.real_cfg(), principal=True) or FX.persona_clip(FX.real_cfg()))
if src is None:
    FX.skip("nessuno spezzone PERSONA di 20-90 s nelle registrazioni")
    sys.exit(1)
print("spezzone principale:", src.name)
real = json.loads(percorsi.config().read_text())

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    det_src = td / "dettaglio.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=15", "-t", "300",
                    "-c:v", "libx264", "-g", "30", "-pix_fmt", "yuv420p", str(det_src)], check=True)
    cams = [{"nome": "Prova superiore", "ruolo": "principale", "attiva": True, "registrazione_continua": False,
             "riconoscimento_persone": True, "input_args": ["-re", "-i", str(src)]},
            {"nome": "Prova inferiore", "ruolo": "dettaglio", "attiva": True, "registrazione_continua": False,
             "riconoscimento_persone": True, "input_args": ["-re", "-i", str(src if framed else det_src)]}]
    cfg = {"cartella_registrazioni": str(td / "reg"), "eventi": dict(real.get("eventi", {})),
           "riconoscimento": dict(real.get("riconoscimento", {})), "verifica_vlm": {"attiva": False},
           "telecamere": cams}
    cfg["eventi"]["notifiche"] = {"accecamento": {"attivo": False}, "estraneo": {"attivo": False}}
    (td / "config.json").write_text(json.dumps(cfg))
    os.environ["SENTIAVMS_CONFIG"] = str(td / "config.json")

    import recorder
    recorder.CONFIG_PATH = td / "config.json"
    loaded = recorder.load_config()
    import dettaglio
    det = [c for c in loaded["_attive"] if dettaglio.is_detail(loaded, c)]
    check([c["nome"] for c in det] == ["Prova inferiore"], "recorder: il dettaglio non ha un'analisi propria")

    import events
    events.SCENE_PATH = td / "scena.json"
    stop = threading.Event()
    th = threading.Thread(target=events.watch_camera, args=(loaded["_attive"][0], loaded, "Prova superiore",
                                                             td / "reg", FF, stop, recorder.now), daemon=True)
    th.start()
    ev_dir = None
    t0 = time.time()
    # fino al primo evento chiuso DEL TUTTO: la riga «esito» del registro e' l'ultima cosa scritta alla chiusura.
    # (Fermarsi appena compare l'mp4 principale non basta: il controllo dell'inquadratura del dettaglio viene dopo e,
    # come all'arresto del servizio, si salta se stop_event e' gia' acceso.)
    while time.time() - t0 < 240:
        mp4 = [p for p in (td / "reg").glob("Prova superiore/*/*/*/EVENTS/*.mp4")]
        done = any(json.loads(l).get("tipo") == "esito" for f in (td / "reg").glob("FORENSE/sorveglianza/eventi_*.jsonl")
                   for l in f.read_text().splitlines() if l.strip())
        if mp4 and done:
            ev_dir = mp4[0].parent
            break
        time.sleep(2)
    check(ev_dir is not None, "evento aperto e chiuso dal modello vero")
    stop.set()
    th.join(60)
    events.wait_pending(30)
    if ev_dir:
        main = sorted(ev_dir.glob("*.mp4"))[0]
        d = ev_dir / "DETTAGLIO" / (main.name if framed else main.stem + "_NON_INQUADRATO.mp4")
        check(d.exists(), f"spezzone di dettaglio: DETTAGLIO/{d.name} ({sorted(x.name for x in (ev_dir / 'DETTAGLIO').glob('*'))})")
        r = subprocess.run([percorsi.ffprobe(), "-v", "error", "-show_entries", "format=duration",
                            "-of", "csv=p=0", str(d)], capture_output=True, text=True)
        r2 = subprocess.run([percorsi.ffprobe(), "-v", "error", "-show_entries", "format=duration",
                             "-of", "csv=p=0", str(main)], capture_output=True, text=True)
        dd, dm = float(r.stdout.strip() or 0), float(r2.stdout.strip() or 0)
        check(dd > 0 and abs(dd - dm) < 6, f"durate simili: principale {dm:.1f} s, dettaglio {dd:.1f} s")
        rows = []
        for f in (td / "reg" / "FORENSE" / "sorveglianza").glob("eventi_*.jsonl"):
            rows += [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
        es = [r for r in rows if r.get("tipo") == "esito"]
        dr = es[0].get("dettaglio") if es else None
        check(bool(dr) and dr.get("inquadrato") is framed and dr.get("fotogrammi", 0) >= 4 and "area_dal_principale" in dr,
              f"registro: dettaglio {'inquadrato' if framed else 'NON inquadrato'} ({dr})")
        check(bool(es) and (es[0].get("file") or {}).get("dettaglio", "").endswith(d.name)
              and len((es[0]["file"].get("dettaglio_sha256") or "")) == 64, "registro: file.dettaglio con sha256")
    left = list((td / "reg").glob("**/*.ts"))
    check(not left, f"nessun .ts rimasto ({len(left)})")

print("\nTUTTO OK" if not fails else f"\n{len(fails)} ERRORI")
os._exit(1 if fails else 0)
