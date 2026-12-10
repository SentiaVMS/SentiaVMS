"""Prova completa con una TARGA VERA (foto libera da Wikimedia Commons, scaricata a parte): l'auto viene incollata in una
scena vera che entra e parcheggia, si crea un video 2880x1616, il riconoscimento la segue (modello vero),
alla chiusura legge la targa dai fotogrammi nativi e, con la targa fra i veicoli noti, NON notifica.
Registro e FORENSE in una cartella temporanea, niente Telegram. Uso:
  HF_HOME=models/hf .venv/bin/python prove/prova_veicoli_targhe.py [FOTO.jpg TARGA]
Lo sfondo e' un fotogramma recente delle registrazioni vere (sola lettura). Senza FOTO e TARGA (nessuna foto con una
targa nota e' disponibile in locale): un'auto vera delle registrazioni incollata in un fotogramma della stessa
telecamera con il posto libero; si controllano arrivo e impronta dell'aspetto, la lettura della targa e il silenzio
del veicolo noto sono SALTATI.
"""
import datetime as dt
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import events  # noqa: E402
import registro_eventi as R  # noqa: E402
import veicoli as V  # noqa: E402
import volti  # noqa: E402
import fixture_reali as FX  # noqa: E402
from PIL import Image  # noqa: E402

ok = True


def check(c, m):
    global ok
    print(("OK   " if c else "FAIL ") + m)
    ok &= bool(c)


def main(photo: str | None = None, plate: str | None = None):
    real = json.loads(V.percorsi.config().read_text())
    tmp = Path(tempfile.mkdtemp(prefix="targhe_"))
    cfg = {"cartella_registrazioni": str(tmp), "veicoli": {"mai_col_buio": False, "mai_con_centrale_armata": False}}
    W, H = events.ANALYSIS_W, events.ANALYSIS_H
    det = events.PersonDetector(events.MODEL_DEFAULT, "mps")
    frames_a = FX.vehicle_frames(real, det, W, H)
    if photo:
        # sfondo: il fotogramma di giorno piu' recente con meno veicoli (l'auto incollata e' grande e lo copre)
        if not frames_a:
            FX.skip("nessun fotogramma di giorno nelle registrazioni per lo sfondo")
            return 1
        bgr = min(sorted(frames_a, key=lambda f: (f["day"], f["hh"]), reverse=True), key=lambda f: len(f["veicoli"]))
        FX.say("sfondo:", bgr["video"])
        bg = FX.frame(bgr["video"], 1.0)
        NW, NH = bg.size
        web = Image.open(photo).convert("RGB")
        _, objs = det.persons(web, 0.4, (1, 1), 0.15, objects=True)
        lab, s, box = max([o for o in objs if o[0] in V.LABELS], key=lambda o: (o[2][2] - o[2][0]) * (o[2][3] - o[2][1]))
        car = web.crop(tuple(int(v) for v in box))
        k = 1100 / car.width                     # auto larga 1100 px su 2880: scena inquadrata da vicino
        car = car.resize((int(car.width * k), int(car.height * k)))
        print("auto", lab, f"{s:.2f}", car.size)
        park = (1500, max(0, min(700, NH - car.height)))
        x0 = NW + 20
    else:
        pick = FX.car_on_free_spot(frames_a, det, W, H)
        if pick is None:
            FX.skip("nessuna auto di giorno con un fotogramma della stessa telecamera a posto libero")
            return 1
        srcr, box, bgr = pick
        bg = FX.frame(bgr["video"], 1.0)
        NW, NH = bg.size
        sx = NW / W
        nbox = tuple(int(v * sx) for v in box)
        car = FX.frame(srcr["video"], 1.0).resize((NW, NH)).crop(nbox)
        print("auto vera", nbox, car.size, f"(immagine {NW}x{NH})")
        park = nbox[:2]
        x0 = NW + 20 if NW - nbox[2] >= nbox[0] else -car.width - 20     # entra dal lato con piu' spazio
    pos = [None] * 30 + [(int(x0 - i * (x0 - park[0]) / 24), park[1]) for i in range(25)] + [park] * 60
    vid = tmp / "scena.mp4"
    ff = subprocess.Popen([volti.ffmpeg_bin(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{NW}x{NH}",
                           "-r", "5", "-i", "-", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", str(vid)],
                          stdin=subprocess.PIPE)
    frames = []
    for p_ in pos:
        im = bg.copy()
        if p_:
            im.paste(car, p_)
        ff.stdin.write(im.tobytes())
        frames.append(im.resize((W, H)))
    ff.stdin.close()
    ff.wait()
    if plate:
        V.save_known(cfg, {"nome": "Auto della prova", "targa": plate, "categoria": "vic"})
    rows = []
    R.append = lambda c, row, reg=None: rows.append(row) or True

    class IO:
        @staticmethod
        def start(t_from, make):
            c = make(b"", 0.0)
            c.close = lambda ffmpeg, c=c: (c.fh.close(), c.ts_path.unlink(missing_ok=True), vid)[2]
            return c

        @staticmethod
        def detach():
            pass
    cam = {"nome": "prova", "riconoscimento_veicoli": True, "notifica_telegram": False}
    vw = V.VehicleWatch(cam, cfg, "prova", tmp, volti.ffmpeg_bin(), lambda: dt.datetime(2026, 11, 22, 12, 0), W, H)
    vw.reset(IO)
    t = 0.0
    for i, im in enumerate(frames):
        t = i * 0.2
        _, objs = det.persons(im, 0.4, (2, 2) if i % 2 == 0 else (1, 1), 0.15, objects=True)
        vw.update(t, im, objs)
    for j in range(60):
        vw.update(t + 0.2 * (j + 1), frames[-1], [])
    vw.interrupt()
    import time
    for _ in range(120):
        if rows:
            break
        time.sleep(1)
    r = rows[0] if rows else {}
    v = (r.get("veicoli") or [{}])[0]
    print("riga:", {k_: r.get(k_) for k_ in ("silenziato", "motivo", "noto")}, {k_: v.get(k_) for k_ in ("tipo", "colore", "esito", "targa", "confidenza", "paese", "letture")})
    check(v.get("esito") == "arrivo", "auto in arrivo riconosciuta")
    if plate:
        check(v.get("targa") == V.norm_plate(plate), f"targa letta dal video: {v.get('targa')}")
        check(r.get("noto") and r.get("silenziato"), "veicolo noto: notifica non inviata")
    else:
        FX.skip(f"lettura della targa e veicolo noto senza notifica: serve una foto con una targa conosciuta "
                f"(FOTO.jpg TARGA); targa letta comunque: {v.get('targa')}")
        check(not r.get("silenziato"), "veicolo non noto: notifica non silenziata")
    check(V.load_prints(cfg, r.get("evento", "x")).get(v.get("id")), "impronta dell'aspetto salvata")
    print("OK" if ok else "DA RIVEDERE")
    return 0 if ok else 1


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for n in ("open_image_models", "fast_plate_ocr", "PIL"):
        logging.getLogger(n).setLevel(logging.WARNING)
    sys.exit(main(*sys.argv[1:3]))
