"""Figure separate negli eventi (classificazione unica, linee guida 5 e 11 dell'autore, 25/11/2026).

Per un evento della sorveglianza con piu' persone, o con animali: alcuni fotogrammi lungo lo spezzone, D-FINE (persone
e altri oggetti COCO), fotogramma con piu' persone come riferimento, ogni figura seguita negli altri fotogrammi per
riquadro; per figura: rilevazione propria nell'archivio degli elementi (`esito:<evento>:f<k>` persone,
`esito:<evento>:a<k>` animali), riquadro in frazioni e istante nello spezzone, impronte dai ritagli nativi (persone:
CLIP-ReID + OSNet come fisionomia; animali: DINOv2 + colore come i veicoli) in FORENSE/elementi/impronte.
La rilevazione dell'evento intero resta (con le sue impronte) ma esce dalle pagine: `dati.sostituita_da`.
"""
import json
import logging
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))
log = logging.getLogger("sentiavms")

ANIMALS = {"dog", "cat", "bird", "horse", "sheep", "cow"}
SAMPLES = 12
MAX_COARSE = 80        # scansione degli eventi con piu' persone: al massimo 80 fotogrammi...
MIN_STEP = 0.5         # ...e non piu' fitti di uno ogni mezzo secondo
FINE = (-1.2, -0.8, -0.4, 0.4, 0.8, 1.2)   # intorno al momento con piu' figure, per seguirle (s)
MIN_SEEN = 4           # fotogrammi in cui una figura deve comparire per contare
KEEP_COARSE = 8        # fotogrammi della scansione piu' vicini a quel momento tenuti per i ritagli
MIN_PX = 40
VERSION = 2            # 2 (30/11): campionamento fitto per gli eventi con piu' persone
MAX_ANIMAL_AREA = 0.10     # frazione dell'immagine oltre la quale un «animale» non e' credibile (26/11)
PERSON_OVER_ANIMAL = 0.15   # margine di punteggio per cui una persona sullo stesso riquadro vince sull'animale
MAX_TRIES = 3          # errori di fila su un evento prima di smettere di riprovarlo da solo


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def _track(frames: list, ref_idx: int, key: str) -> list[list]:
    """Figure del fotogramma di riferimento seguite negli altri per riquadro (greedy, IoU >= 0,2)."""
    ref = frames[ref_idx][key]
    tracks = [[(frames[ref_idx]["t"], ref_idx, b)] for b in ref]
    order = sorted(range(len(frames)), key=lambda i: abs(i - ref_idx))
    for i in order:
        if i == ref_idx:
            continue
        used = set()
        for tr in tracks:
            last = min(tr, key=lambda x: abs(x[1] - i))[2]
            best, bi = 0.2, None
            for j, b in enumerate(frames[i][key]):
                if j not in used and _iou(last, b) > best:
                    best, bi = _iou(last, b), j
            if bi is not None:
                used.add(bi)
                tr.append((frames[i]["t"], i, frames[i][key][bi]))
    return tracks


def _crop(fr, b, pad=0.0):
    H, W = fr.shape[:2]
    x0, y0, x1, y1 = b[0] * W, b[1] * H, b[2] * W, b[3] * H
    if y1 - y0 < MIN_PX:
        return None
    px, py = (x1 - x0) * pad, (y1 - y0) * pad
    c = fr[int(max(0, y0 - py)):int(min(H, y1 + py)), int(max(0, x0 - px)):int(min(W, x1 + px))]
    return c if c.size else None


def extract(cfg: dict, event: str, video: str, start_iso: str | None, path: list | None, det,
            figure_max: int | None = None) -> dict:
    """Figure dell'evento: {"t": istante di riferimento, "persone": [{riquadro, t, ritagli}], "animali": [...]}."""
    import datetime as dt
    from PIL import Image
    import events
    import volti
    v = Path(video)
    try:
        off = volti.clip_offset(v, dt.datetime.fromisoformat(start_iso)) if start_iso else 0.0
    except Exception:
        off = 0.0
    multi = (figure_max or 0) >= 2
    if path:
        rel = [p[0] for p in path]
        if multi and len(rel) > 1:
            # piu' persone (30/11): scansione fitta, le persone insieme possono esserci solo per pochi secondi
            span = rel[-1] - rel[0]
            n = int(min(MAX_COARSE, max(SAMPLES, span / MIN_STEP + 1)))
            times = [off + rel[0] + span * k / (n - 1) for k in range(n)]
        else:
            step = max(1, len(rel) // SAMPLES)
            times = [off + t for t in rel[::step][:SAMPLES]]
    else:
        times = [off + 1.0 * k for k in range(SAMPLES)]
    thr = float((cfg.get("eventi") or {}).get("soglia_confidenza", 0.5))

    def scan(ts: list, keep: bool) -> list:
        res = []
        for t, fr in volti.frames_at(v, ts):
            img = Image.fromarray(fr[:, :, ::-1]).resize((events.ANALYSIS_W, events.ANALYSIS_H))
            W, H = img.size
            ps, objs = det.persons(img, thr, objects=True)
            fx = lambda b: [b[0] / W, b[1] / H, b[2] / W, b[3] / H]  # noqa: E731
            # animali (26/11): via quelli enormi (una testa vicinissima alla telecamera presa per un «cane»: un animale
            # vero dalle telecamere in alto non copre un decimo dell'immagine) e i doppioni sullo stesso riquadro (lo
            # stesso gatto visto come «cane» e come «gatto»: resta il piu' sicuro)
            cand = sorted(((s, lab, fx(b)) for lab, s, b in objs if lab.lower() in ANIMALS and s >= thr),
                          key=lambda x: -x[0])
            pe_s = [(s, fx(b)) for s, b in ps]
            an, a_lab = [], []
            for s, lab, b in cand:
                if (b[2] - b[0]) * (b[3] - b[1]) > MAX_ANIMAL_AREA or any(_iou(b, a) > 0.6 for a in an):
                    continue
                # (30/11) persona molto piu' sicura sullo stesso riquadro: e' la persona (due persone lontane nella
                # nebbia, persona 0,83-0,86 e «cavallo» 0,51)
                if any(_iou(b, pb) >= 0.4 and ps_ >= s + PERSON_OVER_ANIMAL for ps_, pb in pe_s):
                    continue
                an.append(b); a_lab.append(lab)
            # una «persona» che coincide con un animale nello stesso fotogramma e' l'animale (D-FINE li confonde: il
            # cane faceva scattare gli eventi come persona)
            pe = [b for _, b in pe_s if all(_iou(b, a) < 0.4 for a in an)]
            res.append({"t": round(float(t), 2), "fr": fr if keep else None, "ir": events.infrared(img), "p": pe,
                        "a": an, "a_lab": a_lab})
        return res

    def best(fs: list, key: str) -> int:
        return max(range(len(fs)), key=lambda i: (len(fs[i][key]), sum((b[2] - b[0]) * (b[3] - b[1]) for b in fs[i][key])))

    # 1) scansione senza tenere i fotogrammi: il momento con piu' figure
    coarse = scan(times, keep=False)
    if not coarse:
        return {"persone": [], "animali": []}
    # 2) (30/11) fotogrammi fitti intorno a quel momento + i piu' vicini della scansione: con fotogrammi distanti ~30 s
    # le persone che camminano non si ricollegavano (vista una volta = scartata) e restava una persona sola
    refs = {key: coarse[best(coarse, key)]["t"] for key in ("p", "a") if any(f[key] for f in coarse)}
    wanted = set()
    for rt in refs.values():
        wanted |= {round(rt + d, 2) for d in (0.0,) + FINE if rt + d >= 0}
        wanted |= {f["t"] for f in sorted(coarse, key=lambda f: abs(f["t"] - rt))[:KEEP_COARSE]}
    frames = scan(sorted(wanted), keep=True) if wanted else []
    if not frames:
        return {"persone": [], "animali": []}
    out = {"ir": sum(f["ir"] for f in frames) > len(frames) / 2}
    for key, name in (("p", "persone"), ("a", "animali")):
        near = [i for i in range(len(frames)) if key in refs and abs(frames[i]["t"] - refs[key]) <= 1.5]
        ref = max(near or range(len(frames)), key=lambda i: (len(frames[i][key]),
                                                             sum((b[2] - b[0]) * (b[3] - b[1]) for b in frames[i][key])))
        figs = []
        if frames[ref][key]:
            for tr in _track(frames, ref, key):
                crops = [c for c in (_crop(frames[i]["fr"], b, 0.05) for _, i, b in tr) if c is not None]
                rb = tr[0][2]
                figs.append({"riquadro": [round(x, 4) for x in rb], "t": tr[0][0], "ritagli": crops[:8],
                             "visto": len(tr),
                             "etichetta": (frames[ref]["a_lab"][frames[ref]["a"].index(rb)] if key == "a" else None)})
            if len(frames) >= 3:      # una figura vista in pochi fotogrammi e' quasi sempre un falso rilevamento
                # (30/11) con i fotogrammi fitti intorno al momento scelto chi c'e' davvero si vede quasi sempre: 4
                # (animali piccoli, visti in 2 fotogrammi, passavano per persone)
                figs = [f for f in figs if f["visto"] >= min(MIN_SEEN, len(frames))]
            figs.sort(key=lambda f: f["riquadro"][0])
        out[name] = figs
    return out


def save_print(cfg: dict, key: str, arrs: dict) -> str:
    import numpy as np
    import elementi
    d = elementi.db_path(cfg).parent / "impronte"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    f = d / (key.replace(":", "_").replace("/", "_") + ".npz")
    tmp = f.with_name("." + f.name + ".tmp")
    with open(tmp, "wb") as fh:
        np.savez_compressed(fh, **arrs)
    os.chmod(tmp, 0o600)
    tmp.replace(f)
    return str(f)


def compute(cfg: dict, r, det) -> dict:
    """Parte lenta (modelli), FUORI dalla transazione: figure e impronte gia' calcolate."""
    import fisionomia
    import veicoli
    res = extract(cfg, r["evento"], r["video"], r["inizio"], json.loads(r["percorso"] or "null"), det,
                  figure_max=json.loads(r["dati"] or "{}").get("figure_max"))
    persons, animals = res.get("persone", []), res.get("animali", [])
    if len(persons) > 1 or animals:
        models = fisionomia.Models.get() if persons else None
        for f in persons:
            f["impronta"] = models.embed(f["ritagli"]) if f["ritagli"] else None
        for f in animals:
            f["impronta"] = veicoli.Aspect.get().print_of(f["ritagli"]) if f["ritagli"] else None
    return res


def process_event(cfg: dict, c, r, det=None, res: dict | None = None) -> dict:
    """Una rilevazione «evento intero» della sorveglianza -> figure separate (se piu' persone o animali)."""
    import numpy as np
    import elementi as E
    d = json.loads(r["dati"] or "{}")
    res = res if res is not None else compute(cfg, r, det)
    persons, animals = res.get("persone", []), res.get("animali", [])
    if E.node(c, E.root_of(c, r["id"]))["gruppo"] == "oggetti":
        animals = []          # evento classificato «oggetto»: l'«animale» trovato e' l'oggetto stesso (26/11)
    d["figure_estratte"] = {"versione": VERSION, "persone": len(persons), "animali": len(animals)}
    created = []
    split = len(persons) > 1          # una sola persona: resta la rilevazione dell'evento (impronta tarata), niente doppioni
    if split or animals:
        others = [f["riquadro"] for f in persons]
        for k, f in enumerate(persons if split else []):
            key = f"esito:{r['evento']}:f{k}"
            alone = all(_iou(f["riquadro"], o) < 0.1 for o in others if o is not f["riquadro"])
            rid, new = E.add_detection(c, "sorveglianza", key, "persona", {
                "evento": r["evento"], "camera": r["camera"], "inizio": r["inizio"], "fine": r["fine"], "foto": r["foto"],
                "video": r["video"], "riquadro": f["riquadro"], "buio": r["buio"], "infrarosso": res.get("ir"),
                "da_classificare": True,
                "dati": {"riquadro_frazioni": True, "t": f["t"], "figura": k + 1, "figure_evento": len(persons),
                         "figure_max": 1 if alone else len(persons), "specie_rilevatore": "persona",
                         "verdetto": d.get("verdetto")}}, "sistema")
            if new and f.get("impronta") is not None:
                a, b = f["impronta"]
                fpath = save_print(cfg, key, {"clip": a.astype(np.float16), "osnet": b.astype(np.float16),
                                              "prop": np.full(3, np.nan, np.float32), "statura": np.array([np.nan]),
                                              "ir": np.array([bool(res.get("ir"))])})
                c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)",
                          (rid, "corpo", fpath, None, "infrarosso" if res.get("ir") else "colori"))
            created.append(rid)
        for k, f in enumerate(animals):
            key = f"esito:{r['evento']}:a{k}"
            rid, new = E.add_detection(c, "sorveglianza", key, "animale", {
                "evento": r["evento"], "camera": r["camera"], "inizio": r["inizio"], "fine": r["fine"], "foto": r["foto"],
                "video": r["video"], "riquadro": f["riquadro"], "buio": r["buio"], "infrarosso": res.get("ir"),
                "da_classificare": True,
                "dati": {"riquadro_frazioni": True, "t": f["t"], "animale": f.get("etichetta"),
                         "specie_rilevatore": "animale"}}, "sistema")
            if new and f.get("impronta"):
                pr = f["impronta"]
                if pr:
                    fpath = save_print(cfg, key, {"forma": pr["forma"], "colore": pr["colore"], "ir": np.array([pr["ir"]])})
                    c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)", (rid, "aspetto", fpath, None, None))
            created.append(rid)
        root = E.node(c, E.root_of(c, r["id"]))
        n_p = len(persons) if split else 0
        # l'evento intero esce (sostituito dalle figure) se le persone sono state separate, o se l'evento era
        # classificato «animali» e c'e' un solo animale (stesso soggetto: la figura ne prende il posto)
        animal_event = root["gruppo"] == "animali" and len(animals) == 1 and not split
        # un evento gia' classificato come persona (familiari, vicini, sconosciuti) in cui la separazione non trova
        # persone resta com'e': gli animali trovati si aggiungono come figure a se' (26/11)
        unlabelled = not root["gruppo"]
        if created and (split or animal_event or (not persons and unlabelled)):
            d["sostituita_da"] = created
            c.execute("UPDATE rilevazioni SET da_classificare=0 WHERE id=?", (r["id"],))
        if created and root["gruppo"]:
            if True:
                same = created[n_p] if animal_event else None
                if same:
                    tgt = root["id"]
                    if root["tipo"] != "associazione":
                        tgt = E.associate(c, [tgt], chi="sistema")
                    E.associate(c, [same, tgt], chi="sistema")
                    c.execute("UPDATE rilevazioni SET da_classificare=0 WHERE id=?", (same,))
                    d["figura_ereditata"] = same
    c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (E._j(d), r["id"]))
    return {"evento": r["evento"], "persone": len(persons), "animali": len(animals), "rilevazioni": created}


def pending(c, days: int = 30, evento: str | None = None, multi: bool = False) -> list:
    """Eventi interi (persona) della sorveglianza non ancora esaminati, con spezzone."""
    import datetime as dt
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    out = []
    for r in c.execute("""SELECT * FROM rilevazioni WHERE fonte='sorveglianza' AND evento IS NOT NULL AND video IS NOT NULL
                          AND chiave NOT LIKE 'esito:%:%' AND (inizio IS NULL OR inizio >= ?) ORDER BY inizio DESC""", (since,)):
        d = json.loads(r["dati"] or "{}")
        if evento and r["evento"] != evento:
            continue
        if multi and (d.get("figure_max") or 0) < 2:
            continue
        if d.get("scartata_in_blocco"):
            continue                  # arretrato scartato in blocco (2/12): non si separa piu'
        fe = d.get("figure_estratte") or {}
        if fe.get("errore"):
            # errore passeggero (GPU occupata, archivio occupato...): si riprova fino a MAX_TRIES giri; dall'app sempre
            if not evento and _tries(fe) >= MAX_TRIES:
                continue
        elif fe.get("versione") == VERSION:
            continue
        elif fe.get("versione"):
            # versione vecchia: si rifanno solo le separazioni sbagliate di eventi ancora da classificare (quelli gia'
            # classificati restano come l'utente li ha decisi)
            import elementi as E
            if not (redo(d) and r["da_classificare"] and not E.node(c, E.root_of(c, r["id"]))["gruppo"]):
                continue
        # gia' separate nella sessione (eventi del 21-24/11 con le persone indicate a mano): non si rifa'
        if c.execute("SELECT 1 FROM rilevazioni WHERE chiave LIKE ? AND chiave NOT LIKE ? AND chiave NOT LIKE ?",
                     (f"esito:{r['evento']}:%", f"esito:{r['evento']}:f%", f"esito:{r['evento']}:a%")).fetchone():
            continue
        if d.get("verdetto") == "PERSONA" and Path(r["video"]).exists():
            out.append(r)
    return out


def run(cfg: dict, det=None, limit: int | None = None, stop=None, evento: str | None = None, multi: bool = False) -> dict:
    """Esamina gli eventi in attesa (una transazione per evento)."""
    import elementi as E
    c = E.connect(cfg)
    if det is None:
        import events
        det = events.get_detector(cfg)
    rep = {"eventi": 0, "persone": 0, "animali": 0, "rilevazioni": 0, "errori": 0}
    for r in pending(c, evento=evento, multi=multi)[:limit]:
        if stop is not None and stop.is_set():
            break
        try:
            res = compute(cfg, r, det)            # modelli fuori dalla transazione (l'app puo' scrivere intanto)
            c.execute("BEGIN IMMEDIATE")
            x = process_event(cfg, c, r, res=res)
            c.execute("COMMIT")
            rep["eventi"] += 1
            rep["persone"] += x["persone"] if x["rilevazioni"] else 0
            rep["animali"] += x["animali"]
            rep["rilevazioni"] += len(x["rilevazioni"])
            if x["rilevazioni"]:        # contesto della scena salvato subito (chi c'era insieme, dove, quando)
                c.execute("BEGIN IMMEDIATE")
                E.attach_scenes(c)
                c.execute("COMMIT")
        except Exception as e:
            try:
                c.execute("ROLLBACK")
            except Exception:
                pass
            rep["errori"] += 1
            log.warning("figure dell'evento %s: %s", r["evento"], e)
            try:                      # segnato con i tentativi: dopo MAX_TRIES non si riprova piu' da solo
                cur = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (r["id"],)).fetchone()
                d = json.loads((cur["dati"] if cur else r["dati"]) or "{}")
                n = _tries(d.get("figure_estratte") or {}) + 1
                fe = {"errore": str(e)[:200], "tentativi": n}
                if n >= MAX_TRIES:
                    fe["versione"] = VERSION
                d["figure_estratte"] = fe
                c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (E._j(d), r["id"]))
            except Exception:
                pass
    return rep


def redo(d: dict) -> bool:
    """Evento esaminato con la versione 1 che aveva piu' figure ma ne ha separata meno di due (fotogrammi troppo
    distanti): da rifare. Gli altri eventi della versione 1 restano come sono (30/11)."""
    fe = d.get("figure_estratte") or {}
    return (fe.get("versione") or 0) < 2 and (d.get("figure_max") or 0) >= 2 and (fe.get("persone") or 0) < 2


def _tries(fe: dict) -> int:
    """Tentativi falliti finora (segno di prima senza il numero: uno)."""
    if not fe.get("errore"):
        return 0
    return int(fe.get("tentativi") or 1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    cfg = json.loads(percorsi.config().read_text())
    n = int(sys.argv[sys.argv.index("--limite") + 1]) if "--limite" in sys.argv else None
    ev = sys.argv[sys.argv.index("--evento") + 1] if "--evento" in sys.argv else None
    print(json.dumps(run(cfg, limit=n, evento=ev, multi="--solo-piu-persone" in sys.argv), ensure_ascii=False))
