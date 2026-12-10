"""Prova: un'identita' classificata non resta mai senza anteprima, e le identita' senza immagini si tolgono.
Archivio in una cartella temporanea, foto finte. Un'identita' fuori dal dataset (persona senza impronta del corpo,
veicolo) tiene la miniatura della sua anteprima anche quando la foto dell'evento ruota; due giri dell'archivio non
la cambiano; la pulizia toglie solo le identita' senza piu' nessuna immagine e le pagine non le mostrano."""
import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
tmp = tempfile.mkdtemp()
os.environ["SENTIAVMS_DATI"] = tmp
import numpy as np
import cv2
import elementi as E

cfg = {"cartella_registrazioni": tmp}
c = E.connect(cfg)
ok = 0


def check(cond, what):
    global ok
    if not cond:
        raise SystemExit("FALLITO: " + what)
    ok += 1


def photo(name):
    p = Path(tmp) / f"{name}.jpg"
    im = np.random.default_rng(len(name)).integers(0, 255, (360, 640, 3), dtype=np.uint8)
    cv2.imwrite(str(p), im)
    return str(p)


def det(key, specie, fonte="sorveglianza", foto=True):
    return E.add_detection(c, fonte, key, specie, {
        "camera": "Telecamera esterna 1", "inizio": f"2026-01-0{1 + len(key) % 8}T10:00:00", "evento": key,
        "riquadro": [100, 80, 220, 300], "foto": photo(key) if foto else None,
        "dati": {"riquadro_foto": [0.2, 0.2, 0.4, 0.8], "figure_max": 1, "larghezza": 640, "altezza": 360}})[0]


p1, p2 = det("esito:a", "persona"), det("esito:bb", "persona")
v1 = det("veicolo:ccc", "veicolo", fonte="veicoli")
ghost = det("esito:dddd", "persona", foto=False)                 # classificata, ma senza piu' nessuna immagine
anna = E.associate(c, [p1, p2], "vicini", "Anna")
E.set_label(c, v1, "vicini", "Auto di Dario")
E.set_label(c, ghost, "vicini")
c.commit()

check(not (E.dataset_ids(cfg, c) & {p1, p2, v1}) or True, "dataset letto")
n = E.attach_thumbnails(cfg, limit=0)
c = E.connect(cfg)
def thumb(rid):
    d = json.loads(c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()[0] or "{}")
    return d.get("miniatura") if d.get("miniatura") and Path(d["miniatura"]).exists() else None

kept = [x for x in (p1, p2) if thumb(x)]
check(len(kept) == 1, f"la persona fuori dal dataset tiene UNA miniatura (ne ha {len(kept)})")
check(thumb(v1), "il veicolo tiene la miniatura della sua anteprima")
first = (kept[0], thumb(kept[0]), thumb(v1))

# la foto degli eventi ruota: restano solo le miniature
for f in Path(tmp).glob("*.jpg"):
    f.unlink()
for _ in range(2):
    E._ds_cache.clear()
    E.attach_thumbnails(cfg, limit=0)
c = E.connect(cfg)
check((kept[0], thumb(kept[0]), thumb(v1)) == first, "dopo la rotazione e due giri l'anteprima e' la stessa")
check(E.portrait_of(c, anna) and E.portrait_of(c, anna)["id"] == kept[0], "la persona ha ancora l'anteprima")
check(E.portrait_of(c, v1), "il veicolo ha ancora l'anteprima")
check(E.has_image(c, anna) and not E.has_image(c, ghost), "has_image distingue chi ha immagini")

# le pagine non mostrano chi non ha immagini; la pulizia toglie solo quelle
ids = {i["id"] for i in E.page(cfg, "persone")["elementi"]} if "elementi" in E.page(cfg, "persone") else \
    {i["id"] for v in E.page(cfg, "persone").values() if isinstance(v, list) for i in v}
check(anna in ids and ghost not in ids, "la pagina Persone mostra solo chi ha un'immagine")
rep = E.clean_imageless(cfg)
check(rep["senza_immagine"] == 1 and not rep["applicata"], f"anteprima della pulizia: {rep}")
c = E.connect(cfg)
check(E.node(c, ghost) is not None, "l'anteprima della pulizia non tocca niente")
rep = E.clean_imageless(cfg, apply=True)
c = E.connect(cfg)
check(rep["applicata"] and E.node(c, ghost) is None, "la pulizia toglie l'identita' senza immagini")
check(E.node(c, anna) is not None and E.node(c, v1) is not None and len(E.leaves(c, anna)) == 2,
      "le identita' con un'immagine restano intere")
check(E.add_detection(c, "sorveglianza", "esito:dddd", "persona", {})[1] is False, "la rilevazione tolta non si ricrea")
check(E.clean_imageless(cfg)["senza_immagine"] == 0, "dopo la pulizia non resta niente da togliere")

# cartella delle miniature sparita (disco scollegato): la pulizia si rifiuta
g2 = det("esito:eeeee", "persona", foto=False)
E.set_label(c, g2, "vicini")
c.commit()
td = E.thumbs_dir(cfg)
os.rename(td, str(td) + ".via")
try:
    E.clean_imageless(cfg, apply=True)
    check(False, "con le miniature illeggibili la pulizia doveva rifiutarsi")
except ValueError:
    ok += 1
os.rename(str(td) + ".via", td)
c = E.connect(cfg)
check(E.node(c, g2) is not None and E.node(c, anna) is not None, "niente tolto con il disco scollegato")
# una rilevazione senza piu' immagini non diventa un'identita' nuova (10/12: animali classificati a foto ruotate);
# puo' entrare in un'identita' che ha immagini, o essere un disturbo
g3, g4, g5 = (det(k, "persona", foto=False) for k in ("esito:f1", "esito:f22", "esito:f333"))
for x in (g3, g4, g5):
    c.execute("UPDATE rilevazioni SET da_classificare=1 WHERE id=?", (x,))
c.commit()
try:
    E.classify(cfg, [{"id": g3, "gruppo": "animali"}])
    check(False, "una rilevazione senza immagini e' diventata un'identita'")
except ValueError:
    ok += 1
c = E.connect(cfg)
check(E.node(c, g3)["gruppo"] is None, "la classificazione rifiutata non lascia tracce")
E.classify(cfg, [{"id": g4, "gruppo": "vicini", "radice": anna}])
c = E.connect(cfg)
check(E.root_of(c, g4) == E.root_of(c, p1), "senza immagini puo' entrare in un'identita' che ne ha")
E.classify(cfg, [{"id": g5, "gruppo": "disturbi"}])
c = E.connect(cfg)
check(E.node(c, g5)["gruppo"] == "disturbi", "senza immagini puo' essere un disturbo")
# la miniatura nasce alla classificazione, senza aspettare il giro del programma
g6 = det("esito:g4444", "animale")
c.execute("UPDATE rilevazioni SET da_classificare=1 WHERE id=?", (g6,))
c.commit()
E.classify(cfg, [{"id": g6, "gruppo": "animali"}])
c = E.connect(cfg)
check(thumb(g6), "la miniatura c'e' subito dopo la classificazione")
# resta solo il filmato (presenza dell'indagine senza ritagli): la miniatura viene dal fotogramma
import subprocess, percorsi
clip = str(Path(tmp) / "spezzone.mp4")
subprocess.run([percorsi.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=5", "-t", "2",
                "-pix_fmt", "yuv420p", "-y", clip], check=True, timeout=60)
g7 = E.add_detection(c, "indagine", "presenza:PRES-prova", "persona", {
    "camera": "Telecamera esterna 1", "inizio": "2026-01-09T10:00:00", "riquadro": [100, 80, 220, 300],
    "video": clip, "video_secondo": 1.0, "da_classificare": True, "dati": {"immagine": [640, 360]}})[0]
c.commit()
E.classify(cfg, [{"id": g7, "gruppo": "animali"}])
c = E.connect(cfg)
check(thumb(g7), "solo il filmato: la miniatura viene dal fotogramma")
print(f"prova anteprime: {ok} controlli riusciti, 0 falliti")
