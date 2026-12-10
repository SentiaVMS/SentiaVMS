"""Prova del modello condiviso (4/12) con il modello VERO (circa 60 GB di memoria: controllare prima che sia libera).
Cartella dei dati temporanea; nessun servizio, nessuna telecamera. Controlla:
  - nessun modello caricato finche' non serve; caricato per la seconda verifica, voti giusti;
  - la chat (lato assistente) lo usa con la sua richiesta; i voti segnalano alla chat di aspettare;
  - tolte sorveglianza e chat -> scaricato (memoria libera);
  - server ucciso -> il programma lo riavvia e i voti riprendono;
  - all'uscita del programma il server non resta acceso.
  .venv/bin/python prove/prova_modello_condiviso.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="prova-modello-"))
os.environ["SENTIAVMS_DATI"] = str(TMP)
os.environ["SENTIAVMS_LOG"] = str(TMP)
os.environ.setdefault("HF_HOME", "/Applications/SentiaVMS.app/Contents/Resources/modelli/hf")
sys.path.insert(0, str(CODE))
import logging  # noqa: E402
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
import modello_condiviso as M  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

fails, oks = [], 0


def check(c, what):
    global oks
    if c:
        oks += 1
        print("OK  ", what, flush=True)
    else:
        fails.append(what)
        print("NO  ", what, flush=True)


def server_pids():
    out = subprocess.run(["pgrep", "-f", "mlx_vlm.server"], capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def scene(person: bool):
    """Immagine finta: una figura umana stilizzata (o una scatola) su un prato."""
    img = Image.new("RGB", (1920, 1080), (70, 110, 60))
    d = ImageDraw.Draw(img)
    if person:
        d.ellipse((930, 380, 990, 440), fill=(230, 190, 160))
        d.rectangle((920, 440, 1000, 600), fill=(30, 60, 160))
        d.rectangle((925, 600, 955, 740), fill=(40, 40, 40))
        d.rectangle((965, 600, 995, 740), fill=(40, 40, 40))
        d.rectangle((895, 450, 920, 580), fill=(30, 60, 160))
        d.rectangle((1000, 450, 1025, 580), fill=(30, 60, 160))
    else:
        d.rectangle((900, 600, 1020, 740), fill=(150, 110, 60))
    return img, (880, 360, 1040, 760)


def main():
    if server_pids():
        print("C'e' gia' un server mlx_vlm acceso: prova non eseguita")
        return 2
    have = M.memory_available()
    need = M.memory_needed(M.model_path())
    print(f"memoria liberabile {have:.0f} GB, ne servono {need:.0f}")
    if have is not None and have < need:
        print("memoria insufficiente: prova non eseguita")
        return 2
    stop = threading.Event()
    m = M.start(stop)
    try:
        time.sleep(6)
        check(not server_pids() and not M.status().get("pronto"), "niente modello finche' non serve")
        import events
        m.need("cam:Prova", True)          # come watch_camera: la telecamera si registra prima della verifica
        t0 = time.time()
        v = events.VlmVerifier()
        print(f"seconda verifica pronta in {time.time() - t0:.0f} s")
        img, box = scene(True)
        r1 = v.vote(img, box)
        img2, box2 = scene(False)
        r2 = v.vote(img2, box2)
        check(r1 == "person" and r2 != "person", f"voti: figura -> {r1}, scatola -> {r2}")
        check(M.votes_running(), "dopo un voto la chat aspetta (segnale dei voti)")
        st = M.status()
        check(st.get("pronto") and st.get("chiave") and oct(M.percorsi.dato(M.STATO).stat().st_mode)[-3:] == "600",
              "stato per l'assistente scritto (600)")
        # lato assistente: richiesta della chat, poi sorveglianza tolta -> il modello resta per la chat
        sys.argv = ["x"]
        import assistente
        srv = assistente.ModelServer()
        srv.ensure(assistente.MODELLO)
        check(srv.alive(), "la chat usa il modello gia' caricato (subito)")
        m.need("cam:Prova", False)
        time.sleep(8)
        check(server_pids() and M.status().get("pronto"), "sorveglianza tolta, chat avviata: il modello resta")
        srv.stop()
        t0 = time.time()
        while time.time() - t0 < 40 and server_pids():
            time.sleep(1)
        check(not server_pids() and not M.status().get("pronto"), "ne' sorveglianza ne' chat: modello scaricato")
        # guasto: server ucciso mentre serve alla sorveglianza -> riavvio
        m.need("cam:Prova", True)
        t0 = time.time()
        while time.time() - t0 < 120 and not m.ready:
            time.sleep(1)
        pid = server_pids()[0]
        os.kill(pid, 9)
        t0 = time.time()
        while time.time() - t0 < 180 and not (m.ready and server_pids() and server_pids()[0] != pid):
            time.sleep(1)
        check(m.ready, f"server ucciso: riavviato e pronto in {time.time() - t0:.0f} s")
        r = v.vote(img, box)
        check(r == "person", f"voto dopo il riavvio: {r}")
    finally:
        stop.set()
        t0 = time.time()
        while time.time() - t0 < 40 and server_pids():
            time.sleep(1)
        check(not server_pids(), "programma chiuso: nessun server rimasto acceso")
        for p in server_pids():
            os.kill(p, 9)
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"\n{oks} controlli riusciti, {len(fails)} falliti")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
