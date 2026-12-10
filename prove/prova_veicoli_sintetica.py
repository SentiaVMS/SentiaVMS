"""Prova del riconoscimento dei veicoli con il modello vero su una scena SINTETICA: un'auto vera (ritagliata da un
fotogramma di uno spezzone recente, scelta dalle registrazioni in sola lettura) incollata su un fotogramma della stessa
telecamera con quel posto libero: entra, si ferma, poi riparte. In piu' casi limite con rilevamenti finti (riquadro che oscilla, auto coperta da
una persona). Niente servizio, niente registro, niente Telegram. Uso:
  HF_HOME=models/hf .venv/bin/python prove/prova_veicoli_sintetica.py
"""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import events  # noqa: E402
import registro_eventi  # noqa: E402
import veicoli  # noqa: E402
import volti  # noqa: E402
import fixture_reali as FX  # noqa: E402

ROWS = []
registro_eventi.append = lambda cfg, row, reg=None: ROWS.append(row) or True
veicoli.read_plates = lambda *a, **k: {}


class IO:
    @staticmethod
    def start(t_from, make):
        c = make(b"", max(0.0, t_from))
        c.close = lambda ffmpeg, c=c: (c.fh.close(), c.ts_path)[1]
        return c

    @staticmethod
    def detach():
        pass


def watch(tmp):
    cam = {"nome": "prova", "riconoscimento_veicoli": True, "notifica_telegram": False}
    # config vero con le cartelle nella cartella temporanea: alla chiusura si salvano le impronte dell'aspetto
    # (veicoli_impronte) e si leggono i veicoli noti, mai nell'archivio vero
    cfg = json.loads(veicoli.percorsi.config().read_text())
    cfg["cartella_registrazioni"] = str(tmp / "reg")
    for k in ("cartella_analisi", "radici_precedenti"):
        cfg.pop(k, None)
    clock = {"t": 0.0}
    vw = veicoli.VehicleWatch(cam, cfg, "prova", tmp, volti.ffmpeg_bin(),
                              lambda: dt.datetime(2026, 11, 21, 12, 0) + dt.timedelta(seconds=clock["t"]),
                              events.ANALYSIS_W, events.ANALYSIS_H)
    vw.reset(IO)
    return vw, clock


def finish(vw, t, img):
    for k in range(80):
        vw.update(t + 0.2 * (k + 1), img, [])
    vw.interrupt()
    import time
    time.sleep(3)


def outcomes():
    out = [[(v["tipo"], v["esito"]) for v in r["veicoli"]] for r in ROWS]
    ROWS.clear()
    return out


def fake_cases(tmp):
    from PIL import Image
    img = Image.new("RGB", (events.ANALYSIS_W, events.ANALYSIS_H))
    res = {}
    # 1) auto parcheggiata dall'inizio con riquadro che oscilla di qualche pixel: niente evento
    vw, c = watch(tmp)
    for k in range(200):
        t = k * 0.2
        j = (k % 3) * 4
        vw.update(t, img, [("car", 0.9, (1000 + j, 300, 1300 + j, 470))])
    finish(vw, t, img)
    res["parcheggiata che oscilla"] = outcomes()
    # 2) auto parcheggiata coperta da una persona (riquadro che si accorcia e sparisce per 3 s): niente evento
    vw, c = watch(tmp)
    for k in range(200):
        t = k * 0.2
        if 80 <= k < 95:
            objs = []
        elif 70 <= k < 80 or 95 <= k < 105:
            objs = [("car", 0.8, (1150, 300, 1300, 470))]
        else:
            objs = [("car", 0.9, (1000, 300, 1300, 470))]
        vw.update(t, img, objs)
    finish(vw, t, img)
    res["parcheggiata coperta da una persona"] = outcomes()
    # 3) passaggio: entra da sinistra ed esce a destra
    vw, c = watch(tmp)
    for k in range(60):
        vw.update(k * 0.2, img, [])
    for k in range(60):
        x = 0 + k * 30
        vw.update(12 + k * 0.2, img, [("car", 0.9, (x, 500, x + 300, 670))] if x < 1700 else [])
    finish(vw, 24, img)
    res["passaggio"] = outcomes()
    return res


def real_scene(tmp):
    """Auto vera (dal fotogramma di uno spezzone recente) incollata su un fotogramma della stessa telecamera con quel
    posto libero: entra dal lato con piu' spazio, si ferma 15 s al suo posto, riparte. None = materiale non trovato."""
    W, H = events.ANALYSIS_W, events.ANALYSIS_H
    det = events.PersonDetector(events.MODEL_DEFAULT, "mps")
    frames = FX.vehicle_frames(FX.real_cfg(), det, W, H)
    pick = FX.car_on_free_spot(frames, det, W, H)
    if pick is None:
        FX.skip("scena con l'auto vera: nessuna auto di giorno con un fotogramma della stessa telecamera a posto libero")
        return None
    src, box, bgr = pick
    car, bg = src["img"].crop(box), bgr["img"]
    cw, ch = car.size
    print("auto ritagliata", box)
    vw, clock = watch(tmp)
    park = box[:2]
    right = W - box[2] >= box[0]                     # entra ed esce dal lato con piu' spazio
    x0 = W - 20 if right else 20 - cw
    frames = []
    for k in range(30):
        frames.append(None)                                   # posto libero
    for k in range(25):                                      # arriva
        frames.append((int(x0 + k * (park[0] - x0) / 24), int(park[1] + 30 - k * 30 / 24)))
    frames += [park] * 75                                    # ferma 15 s
    for k in range(25):                                      # riparte dallo stesso lato
        frames.append((int(park[0] + (1 if right else -1) * k * 26), int(park[1] + k * 4)))
    frames += [None] * 20
    t = 0.0
    for i, pos in enumerate(frames):
        im = bg.copy()
        if pos:
            im.paste(car, pos)
        t = i * 0.2
        clock["t"] = t
        _, objs = det.persons(im, 0.4, (2, 2) if i % 2 == 0 else (1, 1), 0.15, objects=True)
        vw.update(t, im, objs)
    finish(vw, t, bg)
    return outcomes()


def main():
    import logging
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    tmp = Path(tempfile.mkdtemp(prefix="veicoli_"))
    ok = True
    for name, got in fake_cases(tmp).items():
        want = {"parcheggiata che oscilla": [], "parcheggiata coperta da una persona": [],
                "passaggio": [[("auto", "passaggio")]]}[name]
        print(name, got, "OK" if got == want else "SBAGLIATO")
        ok &= got == want
    got = real_scene(tmp)
    if got is not None:
        want = [[("auto", "arrivo")], [("auto", "partenza")]]
        print("scena con l'auto vera:", got, "OK" if got == want else "SBAGLIATO")
        ok &= got == want
    print("OK" if ok else "DA RIVEDERE")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
