"""Prova dell'aspetto dei veicoli (forma + colore) con auto VERE prese dalle registrazioni recenti (sola lettura):
lo STESSO veicolo fermo visto in tre spezzoni diversi (stessa telecamera, riquadro quasi uguale: un'auto parcheggiata)
e un veicolo DIVERSO (un altro riquadro negli stessi fotogrammi). Registro e FORENSE in una cartella temporanea.
Uso: HF_HOME=models/hf .venv/bin/python prove/prova_veicoli_aspetto.py

(Prima, 21/11: due auto di colore diverso nello STESSO posto a ore diverse; quel caso non si puo' ricostruire con
certezza dalle registrazioni attuali e viene segnalato come SALTATO.)"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402
import events  # noqa: E402
import registro_eventi as R  # noqa: E402
import veicoli as V  # noqa: E402
import fixture_reali as FX  # noqa: E402

ok = True


def check(c, m):
    global ok
    print(("OK   " if c else "FAIL ") + m)
    ok &= bool(c)


real = FX.real_cfg()
W, H = events.ANALYSIS_W, events.ANALYSIS_H
det = events.PersonDetector(events.MODEL_DEFAULT, "mps")
frames = FX.vehicle_frames(real, det, W, H)
same = FX.parked_same(frames, 3)
if not same:
    FX.skip("nessun veicolo fermo visto di giorno in almeno 3 spezzoni della stessa telecamera")
    sys.exit(1)
same = [same[0], same[len(same) // 2], same[-1]]
FX.say("stesso veicolo:", [(m["frame"]["video"].name, tuple(int(v) for v in m["box"]), m["label"]) for m in same])
# veicolo diverso: un altro riquadro (che non si sovrappone) negli stessi fotogrammi, il piu' grande; se compare in
# piu' di uno, due passaggi
others = []
for m in same:
    alt = [(lab, s, b) for lab, s, b in m["frame"]["veicoli"] if not FX.touches(b, m["box"])]
    if alt:
        lab, s, b = max(alt, key=lambda o: (o[2][2] - o[2][0]) * (o[2][3] - o[2][1]))
        if not others or FX.iou(others[0]["box"], b) >= 0.5:
            others.append({"frame": m["frame"], "box": b, "label": lab, "score": s})
if not others:   # ripiego: il veicolo piu' grande di un'altra telecamera
    alt = [{"frame": f, "box": b, "label": lab, "score": s} for f in frames for lab, s, b in f["veicoli"]
           if f["cam"] != same[0]["frame"]["cam"]]
    others = sorted(alt, key=lambda o: (o["box"][2] - o["box"][0]) * (o["box"][3] - o["box"][1]))[-1:]
if not others:
    FX.skip("nessun veicolo diverso negli stessi fotogrammi ne' in altre telecamere")
    sys.exit(1)
others = others[:2]
FX.say("veicolo diverso:", [(o["frame"]["video"].name, tuple(int(v) for v in o["box"]), o["label"]) for o in others])
FX.skip("auto diversa NELLO STESSO POSTO a un'altra ora (caso del 21/11): non ricostruibile con certezza dalle "
        "registrazioni attuali; il veicolo diverso e' in un altro posto")

tmp = Path(tempfile.mkdtemp())
cfg = {"cartella_registrazioni": str(tmp)}
E = []
for tag, items in (("Cam prova", same), ("Cam prova2", others)):
    for m in items:
        f = m["frame"]
        ev = f"{tag}_{f['day']}_{f['hh']}"
        box = tuple(int(v) for v in m["box"])
        crop = np.asarray(f["img"].crop(box))[:, :, ::-1].copy()
        V.save_prints(cfg, ev, {"v1": V.Aspect.get().print_of([crop])})
        tipo, col = V.LABELS[m["label"]], V.color_name(f["img"], box)
        R.append(cfg, {"tipo": "veicolo", "evento": ev, "camera": tag, "inizio": f"{f['day']}T{f['hh'].replace('-', ':')}",
                       "durata_s": 8, "veicoli": [{"id": "v1", "tipo": tipo, "colore": col, "esito": "arrivo",
                                                   "targa": None}], "file": {}})
        E.append((ev, tipo, col))
S, O = [e[0] for e in E[:3]], [e[0] for e in E[3:]]
sims = {(a, b): V.aspect_similarity(V.load_prints(cfg, a)["v1"], V.load_prints(cfg, b)["v1"])
        for a in S + O for b in S + O if a < b}
for (a, b), x in sorted(sims.items()):
    print(f"  {a} ~ {b}: {x:.2f}" if x is not None else f"  {a} ~ {b}: regimi diversi")
check(V.suggest(cfg, S[1], "v1") == [], "senza veicoli identificati nessun suggerimento")
V.associate(cfg, S[0], "v1", targa="GR123AY", categoria="vic")
k = V.known_list(cfg)
want = V.describe({"tipo": E[0][1], "colore": E[0][2]})
want = want[:1].upper() + want[1:]
check(len(k) == 1 and k[0]["targa"] == "GR123AY" and k[0]["nome"].startswith(want), f"targa associata a mano: {k}")
sg = V.suggest(cfg, S[2], "v1")
check(sg and sg[0]["veicolo"] == k[0]["id"], f"lo stesso veicolo in un altro spezzone somiglia a quello identificato: {sg}")
check(not [x for x in V.suggest(cfg, O[0], "v1") if x.get("veicolo") == k[0]["id"]], "il veicolo diverso no")
V.associate(cfg, S[1], "v1", veicolo=k[0]["id"])
check(V.identities(cfg).get((S[1], "v1")) == k[0]["id"], "associazione a un veicolo identificato")
V.associate(cfg, S[1], "v1")
check((S[1], "v1") not in V.identities(cfg), "associazione tolta")
# veicolo identificato come vicino: fuori dai basisti; il resto raggruppato per aspetto
b = V.basisti(cfg, 30)
keys = [(g["chiave"][:2], len(g["passaggi"]), g["colore"]) for g in b["gruppi"]]
print("  gruppi:", keys)
check(not any(g["chiave"].startswith("V:") for g in b["gruppi"]), "il veicolo del vicino resta fuori dai basisti")
check(not any({p["evento"] for p in g["passaggi"]} & set(S) and {p["evento"] for p in g["passaggi"]} & set(O)
              for g in b["gruppi"]), "stesso veicolo e veicolo diverso mai nello stesso gruppo")
print("OK" if ok else "DA RIVEDERE")
sys.exit(0 if ok else 1)
