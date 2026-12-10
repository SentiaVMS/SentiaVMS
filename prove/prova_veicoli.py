"""Prova offline del riconoscimento dei veicoli (veicoli.py) rigiocando spezzoni veri a 5 fps con il modello vero.
Niente servizio, niente Telegram, niente registro: le righe «veicolo» vengono stampate. Uso:
  HF_HOME=models/hf .venv/bin/python prove/prova_veicoli.py "<telecamera>_2026-11-21_16-39-45" ...
"""
import datetime as dt
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import events  # noqa: E402
import registro_eventi  # noqa: E402
import veicoli  # noqa: E402
import volti  # noqa: E402

ROWS = []
registro_eventi.append = lambda cfg, row, reg=None: ROWS.append(row) or True


def frames(video: Path, fps=5):
    W, H = events.ANALYSIS_W, events.ANALYSIS_H
    p = subprocess.Popen([volti.ffmpeg_bin(), "-v", "error", "-i", str(video), "-vf", f"fps={fps},scale={W}:{H}",
                          "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    from PIL import Image
    k = 0
    while True:
        b = p.stdout.read(W * H * 3)
        if len(b) < W * H * 3:
            break
        yield k / fps, Image.frombuffer("RGB", (W, H), b)
        k += 1


def main():
    cfg = json.loads(veicoli.percorsi.config().read_text())
    root = volti.rec_root(cfg)
    tmp = Path(tempfile.mkdtemp(prefix="veicoli_"))
    det = events.PersonDetector(events.MODEL_DEFAULT, "mps")
    for ev in sys.argv[1:]:
        if ev.endswith(".mp4"):                     # spezzone dato per percorso (es. una cartella VEICOLI)
            video = Path(ev)
            ev = video.stem
            cam, day, hh = ev.rsplit("_", 2)
        else:
            cam, day, hh = ev.rsplit("_", 2)
            d = root / cam / day[:4] / day[5:7] / day[8:10] / "EVENTS"
            video = next(d.glob(ev + "*.mp4"))
        cur = {"video": video}

        class IO:
            @staticmethod
            def start(t_from, make):
                c = make(b"", max(0.0, t_from))
                c.close = lambda ffmpeg, c=c: (c.fh.close(), c.ts_path.unlink(missing_ok=True), cur["video"])[2]
                return c

            @staticmethod
            def detach():
                pass
        base = dt.datetime.strptime(day + " " + hh, "%Y-%m-%d %H-%M-%S")
        clock = {"t": 0.0}
        cam_cfg = {"nome": cam, "riconoscimento_veicoli": True, "notifica_telegram": False}
        import time as _t
        vw = veicoli.VehicleWatch(cam_cfg, cfg, cam, tmp, volti.ffmpeg_bin(),
                                  lambda: base + dt.timedelta(seconds=clock["t"]) + dt.timedelta(seconds=_t.monotonic() - clock["m"]),
                                  events.ANALYSIS_W, events.ANALYSIS_H)
        vw.reset(IO)
        n = 0
        for t, img in frames(video):
            clock["t"], clock["m"] = t, _t.monotonic()
            _, objs = det.persons(img, 0.4, (2, 2) if n % 2 == 0 else (1, 1), 0.15, objects=True)
            n += 1
            # tempo dell'analisi = tempo del video (monotonic finto)
            vw.update(t, img, objs)
        clock["t"] += 30
        for k in range(60):                     # coda: il veicolo resta fermo / sparito
            vw.update(t + 0.2 * (k + 1), img, [])
        vw.interrupt()
        _t.sleep(8)
        print(f"{ev}: {n} fotogrammi", flush=True)
    import time
    time.sleep(10)
    print("EVENTI:", len(ROWS))
    for r in ROWS:
        print(json.dumps({k: r[k] for k in ("evento", "durata_s", "chiusura", "silenziato")}, ensure_ascii=False),
              [(v["tipo"], v["colore"], v["esito"], v.get("targa"), v["durata_s"]) for v in r["veicoli"]])
    print("cartella:", tmp)


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    for n in ("open_image_models", "fast_plate_ocr", "httpx", "PIL"):
        logging.getLogger(n).setLevel(logging.WARNING)
    main()
