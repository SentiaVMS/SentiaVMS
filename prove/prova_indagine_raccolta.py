"""Prova della raccolta dell'indagine (indagine_raccolta.Collector) rigiocando uno spezzone vero a 5 fps con il modello
vero: presenze, prove con impronta, spezzone solo video, registro dei rilevamenti. Cartella temporanea.
Uso: HF_HOME=models/hf .venv/bin/python prove/prova_indagine_raccolta.py ["<camera>_<AAAA-MM-GG>_<HH-MM-SS>"]
Senza evento: lo spezzone PERSONA di giorno piu' recente fra le registrazioni vere (sola lettura; i fotogrammi sono
passati con "ir": False, quindi serve uno spezzone a colori).
"""
import datetime as dt
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import events  # noqa: E402
import indagine as I  # noqa: E402
import indagine_raccolta as C  # noqa: E402
import volti  # noqa: E402
import fixture_reali as FX  # noqa: E402

ok = True


def check(c, m):
    global ok
    print(("OK   " if c else "FAIL ") + m)
    ok &= bool(c)


def main(ev=None):
    real = json.loads(I.percorsi.config().read_text())
    if ev:
        cam, day, hh = FX.parse_event(ev)
        video = next((volti.rec_root(real) / cam / day[:4] / day[5:7] / day[8:10] / "EVENTS").glob(ev + "*.mp4"))
    else:
        # la raccolta tiene una presenza solo dopo alcuni secondi di persona in vista: evento lungo almeno 12 s
        video = FX.persona_clip(real, 15, 90, daylight=True, min_event_s=12)
        if video is None:
            FX.skip("nessuno spezzone PERSONA di giorno (15-90 s) nelle registrazioni")
            return 1
        cam, day, hh = FX.parse_event(video.stem)
    print("spezzone:", video)
    tmp = Path(tempfile.mkdtemp())
    cfg = {**{k: real[k] for k in ("latitudine", "longitudine") if k in real}, "cartella_registrazioni": str(tmp),
           "indagine": {"attiva": True, "telecamere": [cam]}}
    ts = subprocess.run([volti.ffmpeg_bin(), "-v", "error", "-i", str(video), "-map", "0", "-c", "copy", "-f", "mpegts", "-"],
                        capture_output=True).stdout
    W, H = events.ANALYSIS_W, events.ANALYSIS_H
    base = dt.datetime.strptime(f"{day} {hh}", "%Y-%m-%d %H-%M-%S")
    clock = {"v": 0.0, "m": time.monotonic()}

    class IO:
        @staticmethod
        def start(t_from, make):
            return make(ts, time.monotonic() - 1.0)

        @staticmethod
        def detach():
            pass
    col = C.Collector(cfg, {"nome": cam}, cam, volti.ffmpeg_bin(), W, H,
                      lambda: base + dt.timedelta(seconds=clock["v"]) + dt.timedelta(seconds=time.monotonic() - clock["m"]))
    col.reset(IO)
    det = events.PersonDetector(events.MODEL_DEFAULT, "mps")
    p = subprocess.Popen([volti.ffmpeg_bin(), "-v", "error", "-i", str(video), "-vf", f"fps=5,scale={W}:{H}",
                          "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    from PIL import Image
    k = 0
    while True:
        b = p.stdout.read(W * H * 3)
        if len(b) < W * H * 3:
            break
        img = Image.frombuffer("RGB", (W, H), b)
        clock["v"], clock["m"] = k / 5, time.monotonic()
        found = det.persons(img, 0.30, (2, 2) if k % 2 == 0 else (1, 1), 0.15)
        found = [(s, bb) for s, bb in found if bb[3] - bb[1] >= 60 * H / 1616]
        col.update(time.monotonic(), img, found, {**C.frame_stats(img), "ir": False, "nebbia": False})
        k += 1
    col.interrupt("arresto del servizio")
    time.sleep(8)
    rows = I.read_rows(cfg)
    pres = [r for r in rows if r["tipo"] == "presenza"]
    prove = [r for r in rows if r["tipo"] == "prova"]
    clip = [r for r in prove if r.get("genere") == "spezzone"]
    print(f"{k} fotogrammi, {len(pres)} presenze, {len(prove)} prove")
    for r in pres:
        print("  ", r["presenza"], r["durata_s"], "s", r["punteggio_max"], "ferma" if r["ferma"] else "in movimento",
              r["dettaglio_testo"])
    check(len(pres) >= 1, "almeno una presenza raccolta")
    check(clip and (I.root(cfg) / clip[0]["file"]).exists(), "spezzone scritto")
    if clip:
        f = I.root(cfg) / clip[0]["file"]
        st = subprocess.run([volti.ffmpeg_bin().replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries", "stream=codec_type",
                             "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout.split()
        check(st == ["video"], f"spezzone solo video, niente audio: {st}")
        check(I.sha_file(f) == clip[0]["impronta"], "impronta dello spezzone alla nascita")
    check(all(I.sha_file(I.root(cfg) / r["file"]) == r["impronta"] for r in prove), "impronte di tutte le prove")
    check(I.verify_chain(cfg)["integra"], "registro dell'indagine integro")
    print("OK" if ok else "DA RIVEDERE")
    return 0 if ok else 1


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
