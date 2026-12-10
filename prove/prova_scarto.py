"""Rigioco dello scarto degli eventi «non persona» (25/11) sullo storico, in sola lettura (memoria della scena letta,
mai salvata; nessun file toccato). Per ogni evento NON_CONFERMATO del registro: cancello «nessun voto persona» +
oggetto della scena gia' imparato (immagine = foto dell'evento) -> scartato. La galleria degli animali e' quella
dell'archivio (vuota finche' l'utente non classifica animali con impronta).
Controlli: nessun evento PERSONA scartato (per costruzione), nessun evento scartato entro 2 minuti da un evento
classificato persona (familiari/vicini/sconosciuti) sulla stessa telecamera.
Uso: .venv/bin/python prove/prova_scarto.py"""
import collections, datetime as dt, glob, io, json, os, sqlite3, subprocess, sys
from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
from PIL import Image
import events

events.SceneMemory.save = lambda self, force=False: None      # sola lettura
REC = Path(os.path.expanduser(json.loads(events.percorsi.config().read_text()).get("cartella_registrazioni") or str(events.percorsi.registrazioni_predefinite())))
rows = {}
for f in sorted(glob.glob(str(REC / "FORENSE/sorveglianza/eventi_*.jsonl"))):
    for l in open(f):
        r = json.loads(l)
        if r.get("tipo") == "esito":
            rows[r["evento"]] = r
db = sqlite3.connect(f"file:{REC}/FORENSE/elementi/elementi.sqlite?mode=ro", uri=True)
N = {r[0]: r for r in db.execute("select id,padre,gruppo,automatico from nodi")}
def root(n):
    while N[n][1]: n = N[n][1]
    return n
human = collections.defaultdict(list)
for rid, ev, cam, ini in db.execute("select id,evento,camera,inizio from rilevazioni where fonte='sorveglianza' and evento is not null"):
    if N[root(rid)][2] in ("familiari", "vicini", "sconosciuti"):
        human[cam].append(dt.datetime.fromisoformat(ini[:19]))
mem = {}
out = collections.Counter(); discarded = []
for ev, r in rows.items():
    if r["verdetto"] != "NON_CONFERMATO":
        continue
    v = r.get("voti") or {}
    gate = v.get("person", 0) == 0 and sum(v.values()) >= events.DISCARD_MIN_VOTES and not r.get("nebbia")
    fixed = not r.get("spostato")
    if not gate:
        out["salvato: voti persona o pochi voti"] += 1
        continue
    if not fixed:
        out["salvato: in movimento (animale non ancora conosciuto)"] += 1
        continue
    video = REC / ((r.get("file") or {}).get("video") or "")
    if not video.is_file():
        out["spezzone mancante"] += 1
        continue
    iw, ih = r.get("immagine") or (1920, 1080)
    # nel servizio: fotogramma pulito alla chiusura (PIL, risoluzione d'analisi) -> qui l'ultimo dello spezzone
    raw = subprocess.run(["ffmpeg", "-v", "error", "-sseof", "-1", "-i", str(video), "-frames:v", "1", "-vf",
                          f"scale={iw}:{ih}", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True).stdout
    if not raw:
        out["spezzone illeggibile"] += 1
        continue
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    cam = r["camera"]
    m = mem.setdefault(cam, events.SceneMemory(cam))
    # `persist` del servizio: la cosa rilevata e' ancora li' alla chiusura (aspetto all'apertura = foto dell'evento,
    # riquadro ristretto di 4 px per non leggere il contorno rosso disegnato)
    b = r["riquadri"]["primo"]
    foto = REC / ((r.get("file") or {}).get("foto") or "")
    inner = [b[0] + 4, b[1] + 4, b[2] - 4, b[3] - 4]
    ref = events.look(Image.open(foto).convert("RGB").resize((iw, ih)), inner) if foto.is_file() else None
    if r.get("spostato") or ref is None or events.same_look(events.look(img, inner), ref) < events.SCENE_PERSIST_LOOK:
        out["salvato: fermo, ma la cosa non e' piu' li' alla chiusura"] += 1
        continue
    o = m.explains(b, img)
    if o is None:
        out["salvato: fermo, oggetto non ancora imparato"] += 1
        continue
    t = dt.datetime.fromisoformat(r["inizio"])
    near = [h for h in human[cam] if abs((h - t).total_seconds()) <= 120]
    out["SCARTATO: oggetto della scena"] += 1
    discarded.append((ev, o, len(near)))
for k, n in out.most_common():
    print(f"{n:4d}  {k}")
bad = [d for d in discarded if d[2]]
print(f"scartati vicini (<= 2 min) a un evento classificato persona: {len(bad)}")
for d in bad[:10]:
    print("   ", d)
json.dump([d[0] for d in discarded], open("/private/tmp/claude-501/-Users-adam-Desktop-SentiaVMS-CODE/b439502e-b4ee-41aa-94c9-dbab6fe8bac4/scratchpad/scartati.json", "w"))
