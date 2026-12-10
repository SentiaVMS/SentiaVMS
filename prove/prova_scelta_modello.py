"""Prova della scelta del modello (10/12) con il modello LEGGERO vero (circa 10 GB di memoria), in una cartella isolata:
porta a parte, dati temporanei, nessuna telecamera. Il programma vero non viene toccato.
  - impostazione generale.modello: assente = grande, «piccolo» = leggero, valore sbagliato = grande;
  - il modello leggero si carica dallo stesso server, vota con lo STESSO prompt, tre richieste insieme;
  - cambio a caldo: l'impostazione cambia a programma acceso -> il server riparte con l'altra scelta, i voti aspettano
    e non falliscono (per non caricare 60 GB la «seconda scelta» della prova e' lo stesso modello con un'altra memoria);
  - scelta di un modello non installato -> errore detto, nessun blocco.
  SENTIAVMS_MODELLI=<cartella con il modello leggero> .venv/bin/python prove/prova_scelta_modello.py
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="prova-scelta-"))
os.environ["SENTIAVMS_DATI"] = str(TMP)
os.environ["SENTIAVMS_LOG"] = str(TMP)
os.environ["SENTIAVMS_CONFIG"] = str(TMP / "config.json")
os.environ["SENTIAVMS_PORTA_MODELLO"] = "47833"
PICCOLO = "mlx-community/Qwen3-VL-8B-Instruct-8bit"
elenco = json.loads((CODE / "modelli.json").read_text())
g = next(x for x in elenco["gruppi"] if x.get("scelta") == "piccolo")
elenco["gruppi"].append(dict(g, id="prova_altra", scelta="altra", contesto=32768))
elenco["gruppi"].append(dict(g, id="prova_manca", scelta="manca", modello="prova/modello-che-non-esiste"))
(TMP / "modelli.json").write_text(json.dumps(elenco))
os.environ["SENTIAVMS_MODELLI_ELENCO"] = str(TMP / "modelli.json")
sys.path.insert(0, str(CODE))
import logging  # noqa: E402
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
import modello_condiviso as M  # noqa: E402
import events  # noqa: E402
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


def write_cfg(choice):
    cfg = {"telecamere": []}
    if choice is not None:
        cfg["generale"] = {"modello": choice}
    p = TMP / "config.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg))
    os.replace(tmp, p)


def scene(person: bool):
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
        d.rectangle((900, 560, 1040, 700), fill=(150, 110, 60))
    return img, (880, 360, 1050, 760)


def rss_gb(pid):
    out = subprocess.run(["footprint", str(pid)], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if "phys_footprint:" in line:
            v, u = line.split("phys_footprint:")[1].split()[:2]
            return float(v) * {"GB": 1, "MB": 1 / 1024, "KB": 1 / 1048576}.get(u, 1)
    return float(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout or 0) / 1048576


def main():
    write_cfg(None)
    check(M.choice() == "grande", "senza la voce vale il modello completo")
    write_cfg("boh")
    check(M.choice() == "grande", "valore non valido: modello completo")
    write_cfg("piccolo")
    check(M.chosen()["modello"] == PICCOLO, "«piccolo» = modello leggero")
    if M.model_path(PICCOLO) is None:
        print("modello leggero non trovato in", M.percorsi.modelli())
        return 2
    stop = threading.Event()
    m = M.start(stop)
    try:
        m.need("cam:prova", True)
        t0 = time.time()
        check(m.wait_ready(300), f"modello leggero caricato in {time.time() - t0:.0f} s")
        check(M.status().get("scelta") == "piccolo" and M.status().get("modello") == PICCOLO, "stato: scelta e modello giusti")
        v = events.VlmVerifier()
        t0 = time.time()
        r1, r2 = v.vote(*scene(True)), v.vote(*scene(False))
        dt = (time.time() - t0) / 2
        check(r1 == "person" and r2 != "person", f"voti con lo stesso prompt: figura -> {r1}, scatola -> {r2} ({dt:.1f} s a voto)")
        with ThreadPoolExecutor(3) as ex:
            t0 = time.time()
            rs = list(ex.map(lambda p: v.vote(*scene(p)), [True, False, True]))
        check(rs == ["person", rs[1], "person"] and rs[1] != "person", f"tre voti insieme: {rs} in {time.time() - t0:.1f} s")
        print(f"memoria del server: {rss_gb(m.proc.pid):.1f} GB", flush=True)
        # cambio a caldo
        pid = m.proc.pid
        write_cfg("altra")
        t0 = time.time()
        res = {}
        th = threading.Thread(target=lambda: res.update(r=v.vote(*scene(True))))
        while m.choice != "altra" and time.time() - t0 < 20:
            time.sleep(0.2)
        check(m.choice == "altra" and (m.switching or m.proc is None or m.proc.pid != pid),
              f"cambio di scelta: il programma se ne accorge in {time.time() - t0:.0f} s")
        th.start()
        th.join(200)
        check(res.get("r") == "person", f"voto chiesto durante il cambio: aspetta e riesce ({res.get('r')}, {time.time() - t0:.0f} s dal cambio)")
        check(m.ready and m.proc.pid != pid and M.status().get("scelta") == "altra" and M.status().get("contesto") == 32768,
              "server ripartito con la nuova scelta")
        # modello non installato
        write_cfg("manca")
        time.sleep(14)
        check(not m.ready and m.error and "non è installato" in m.error, f"modello non installato: errore detto ({m.error})")
        check(not m.switching, "nessun blocco: i voti falliscono subito, non aspettano")
        write_cfg("piccolo")
        t0 = time.time()
        time.sleep(7)
        check(m.wait_ready(300) and M.status().get("scelta") == "piccolo", f"tornando al modello leggero riparte ({time.time() - t0:.0f} s)")
        m.need("cam:prova", False)
        time.sleep(8)
        check(m.proc is None, "nessuno lo usa: scaricato")
    finally:
        stop.set()
        time.sleep(3)
        M._kill_now()
    print(f"\n{oks} controlli riusciti, {len(fails)} falliti")
    for f in fails:
        print("  fallito:", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
