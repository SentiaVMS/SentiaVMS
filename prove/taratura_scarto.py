"""Taratura dello scarto degli animali (25/11): quanto l'aspetto (DINOv2 + colore, veicoli.Aspect) separa gli animali
dalle persone. Animali = eventi NON_CONFERMATO senza voti «persona» riconosciuti a vista da Claude (elenco in argomento,
JSON di nomi di eventi); persone = eventi PERSONA con una figura classificati dall'utente come familiari/vicini/sconosciuti.
Ritaglio = riquadro rosso della foto dell'evento (stesso ritaglio che usa il servizio). Solo lettura.
Uso: .venv/bin/python prove/taratura_scarto.py animali.json"""
import json, sys, glob, sqlite3, collections
from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import elementi, veicoli, cv2

def crop(foto):
    b = elementi.photo_box(foto)
    if not b:
        return None
    im = cv2.imread(foto); H, W = im.shape[:2]
    x0, y0, x1, y1 = int(b[0]*W)+4, int(b[1]*H)+4, int(b[2]*W)-4, int(b[3]*H)-4
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return im[y0:y1, x0:x1]

def main():
    animals = set(json.load(open(sys.argv[1])))
    rows = {}
    for f in sorted(glob.glob(str(BASE.parent / "FORENSE/sorveglianza/eventi_*.jsonl"))):
        for l in open(f):
            r = json.loads(l)
            if r.get("tipo") == "esito":
                rows[r["evento"]] = r
    db = sqlite3.connect(f"file:{BASE.parent}/FORENSE/elementi/elementi.sqlite?mode=ro", uri=True)
    N = {r[0]: r for r in db.execute("select id,padre,gruppo,automatico from nodi")}
    def root(n):
        while N[n][1]: n = N[n][1]
        return n
    humans = {}
    for rid, ev, ch, foto in db.execute("select id,evento,chiave,foto from rilevazioni where fonte='sorveglianza'"):
        if ch.count(":") > 1: continue
        rt = root(rid)
        if N[rt][2] in ("familiari", "vicini", "sconosciuti") and not N[rt][3] and (rows.get(ev) or {}).get("figure_max") == 1:
            humans[ev] = foto
    A = veicoli.Aspect.get()
    def pr(foto):
        c = crop(foto) if foto and Path(foto).exists() else None
        return A.print_of([c]) if c is not None else None
    ap = {}
    for ev in animals:
        foto = (rows[ev].get("file") or {}).get("foto") or ""
        foto = str(BASE.parent / foto) if foto and not foto.startswith("/") else foto
        for cand in (foto, foto.replace(".jpg", "_NON_CONFERMATO.jpg")):
            if cand and Path(cand).exists():
                p = pr(cand); 
                if p: ap[ev] = p
                break
    hp = {ev: p for ev, foto in humans.items() if (p := pr(foto))}
    print(f"animali con impronta {len(ap)}/{len(animals)}, persone {len(hp)}/{len(humans)}")
    hmax = []
    for ev, p in hp.items():
        s = [veicoli.aspect_similarity(p, q) for q in ap.values()]
        s = [x for x in s if x is not None]
        hmax.append((max(s) if s else 0, ev))
    amax = []
    for ev, p in ap.items():
        s = [veicoli.aspect_similarity(p, q) for e2, q in ap.items() if e2 != ev]
        s = [x for x in s if x is not None]
        amax.append((max(s) if s else 0, ev))
    hmax.sort(reverse=True); amax.sort(reverse=True)
    print("persone: somiglianza massima con un animale, le 8 piu' alte:", [(round(a, 3), e) for a, e in hmax[:8]])
    for t in (0.6, 0.65, 0.7, 0.75, 0.8, 0.85):
        print(f"soglia {t}: persone sopra {sum(a >= t for a, _ in hmax)}/{len(hmax)}, animali riconosciuti "
              f"{sum(a >= t for a, _ in amax)}/{len(amax)}")

main()
