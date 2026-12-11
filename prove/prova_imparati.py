"""Prova offline di «Imparati» (26/11): oggetti e animali classificati perdono le prove SOLO dopo che il sistema li sa
riconoscere (animali: impronta d'aspetto nella galleria; oggetti: memoria della scena), miniature, animali conosciuti
scartati anche nell'indagine, «Dimentica» / «Non è un animale». Cartella temporanea: config costruito qui (mai
config.json), archivio e registro finti, Cestino simulato, modello dell'aspetto finto (impronta dal colore medio: due
ritagli dello stesso colore si somigliano, colori diversi no; si puo' far fallire).
Uso: .venv/bin/python prove/prova_imparati.py"""
import datetime as dt
import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

tmp = Path(tempfile.mkdtemp(prefix="prova_imparati_"))
cfg = {"cartella_registrazioni": str(tmp / "REC"), "localita": "prova", "latitudine": 45.00, "longitudine": 9.00}
cfg_file = tmp / "config.json"
cfg_file.write_text(json.dumps(cfg))
os.environ["SENTIAVMS_CONFIG"] = str(cfg_file)

import elementi  # noqa: E402
elementi._prints_possible = False      # dati senza impronte: come senza i modelli dell'aspetto
import indagine as I  # noqa: E402
import indagine_accerta as A  # noqa: E402
A.ANIMAL_PROPOSE = False     # qui si prova lo scarto; la proposta «Animale» alla fine
import veicoli  # noqa: E402

ok = True


def check(c, m):
    global ok
    print(("OK   " if c else "FAIL ") + m)
    ok &= bool(c)


iroot = I.root(cfg)
assert str(iroot).startswith(str(tmp)), "la prova deve lavorare solo nella cartella temporanea"
TRASH = tmp / "Cestino"
TRASH.mkdir()


def fake_move(path: Path, trash: bool):
    if not path.exists():
        return False
    dst = TRASH / path.name
    k = 1
    while dst.exists():
        dst = TRASH / f"{path.stem} {k}{path.suffix}"
        k += 1
    shutil.move(str(path), str(dst))
    return True


A._move = fake_move


# --- modello dell'aspetto finto
class FakeAspect:
    fail = False
    calls = 0

    def print_of(self, crops):
        FakeAspect.calls += 1
        if FakeAspect.fail:
            raise RuntimeError("modello non caricato (simulato)")
        m = np.mean([c.reshape(-1, 3).mean(0) for c in crops], axis=0)     # BGR medio
        v = np.concatenate([m, [40.0]]).astype(np.float32)
        v /= np.linalg.norm(v)
        col = np.zeros(52, dtype=np.float32)
        col[int(m.argmax()) * 4] = 1.0
        return {"forma": v, "colore": col, "ir": False}


veicoli.Aspect.get = classmethod(lambda cls: FakeAspect())

COLORS = {"marrone": (140, 80, 30), "blu": (20, 40, 200), "verde": (30, 180, 40), "ciano": (0, 200, 180)}    # RGB


def presence(pid, cam, t0, clip, color=None, ferma=False, box=None, crops=True):
    """Presenza con ritagli e immagine intera VERE (jpg leggibili); color=None: nessuna immagine."""
    d = I.ensure_dir(iroot / "prove" / f"{t0:%Y-%m-%d}" / cam / pid)
    box = box or [400, 200, 520, 380]
    if color:
        for k in ((1, 2) if crops else ()):
            f = d / f"ritaglio_{k}.jpg"
            Image.new("RGB", (60, 90), COLORS[color]).save(f, quality=90)
            I.log_row(cfg, "registrato", "prova", {"prova": f"{pid}/{f.name}", "originale": False, "camera": cam,
                                                   "presenza": pid, "genere": "ritaglio", "file": str(f.relative_to(iroot)),
                                                   "impronta": I.sha_file(f)})
        im = Image.new("RGB", (1280, 720), (90, 90, 90))
        dr = ImageDraw.Draw(im)
        dr.rectangle(box, fill=COLORS[color])
        dr.rectangle(box, outline=(255, 200, 0), width=3)
        f = d / "intera.jpg"
        im.save(f, quality=90)
        I.log_row(cfg, "registrato", "prova", {"prova": f"{pid}/intera.jpg", "originale": False, "camera": cam,
                                               "presenza": pid, "genere": "immagine intera", "file": str(f.relative_to(iroot)),
                                               "impronta": I.sha_file(f), "riquadro": box, "secondo": 1.0})
    t1 = t0 + dt.timedelta(seconds=12)
    I.log_row(cfg, "registrato", "presenza", {
        "presenza": pid, "camera": cam, "inizio": t0.astimezone().isoformat(timespec="milliseconds"),
        "fine": t1.astimezone().isoformat(timespec="milliseconds"), "durata_s": 12, "punteggio_max": 0.5,
        "percorso": [], "ferma": ferma, "immagine": [1280, 720], "spezzone": clip, "spezzone_secondo": 2})


def clip_file(cid, cam, t0, presenze):
    d = I.ensure_dir(iroot / "prove" / f"{t0:%Y-%m-%d}" / cam)
    f = d / f"{cid}.mp4"
    f.write_bytes(os.urandom(4000))
    I.log_row(cfg, "registrato", "prova", {"prova": cid, "genere": "spezzone", "originale": True, "camera": cam,
                                           "file": str(f.relative_to(iroot)), "impronta": I.sha_file(f),
                                           "inizio": t0.astimezone().isoformat(), "presenze": presenze})
    return f


CAM = "Cam A"
t = dt.datetime.now().replace(microsecond=0) - dt.timedelta(hours=3)
PA, PO, PN, PD, PX, PP, PB, PW = "PRES-a", "PRES-o", "PRES-n", "PRES-d", "PRES-x", "PRES-p", "PRES-b", "PRES-w"
presence(PA, CAM, t, "S-A", "marrone")                              # classificata «animali»
presence(PO, CAM, t + dt.timedelta(minutes=1), "S-O", "verde", ferma=True)   # classificata «oggetti»
presence(PN, CAM, t + dt.timedelta(minutes=2), "S-N")               # «animali» senza immagini
presence(PD, CAM, t + dt.timedelta(minutes=3), "S-D", "marrone")    # nuova, uguale all'animale
presence(PX, CAM, t + dt.timedelta(minutes=4), "S-X", "blu")        # nuova, diversa
presence(PP, CAM, t + dt.timedelta(minutes=5), "S-P", "marrone")    # classificata persona (vicini), stesso colore
presence(PB, CAM, t + dt.timedelta(minutes=6), "S-B", "blu")        # piu' tardi: secondo animale, blu
presence(PW, CAM, t + dt.timedelta(minutes=7), "S-W", "verde")      # alla fine: animale classificato per errore
PS, PM = "PRES-s", "PRES-m"
presence(PS, CAM, t + dt.timedelta(minutes=8), "S-S", "ciano")     # alla fine: animale, giro completo del servizio
presence(PM, CAM, t + dt.timedelta(minutes=9), "S-M", "ciano", box=[600, 300, 604, 303], crops=False)  # riquadro minuscolo
clips = {p: clip_file(c, CAM, t, [p]) for p, c in ((PA, "S-A"), (PO, "S-O"), (PN, "S-N"), (PD, "S-D"), (PX, "S-X"),
                                                    (PP, "S-P"), (PB, "S-B"), (PS, "S-S"), (PM, "S-M"))}
elementi.migrate(cfg)
c = elementi.connect(cfg)


def rid(pid):
    return c.execute("SELECT id FROM rilevazioni WHERE chiave=?", (f"presenza:{pid}",)).fetchone()["id"]


def row(pid):
    return c.execute("SELECT * FROM rilevazioni WHERE chiave=?", (f"presenza:{pid}",)).fetchone()


def dati(pid):
    return json.loads(row(pid)["dati"] or "{}")


def files_of(pid):
    return list((iroot / "prove" / f"{t:%Y-%m-%d}" / CAM / pid).glob("*")) if (iroot / "prove" / f"{t:%Y-%m-%d}" / CAM / pid).exists() else []


check(row(PA)["foto"] and json.loads(row(PA)["ritagli"] or "[]"), "presenza con foto e ritagli nell'archivio")
# classificazioni dell'utente come dalla pagina «Da classificare»
elementi.classify(cfg, [{"id": rid(PA), "gruppo": "animali"}, {"id": rid(PO), "gruppo": "oggetti"},
                        {"id": rid(PP), "gruppo": "vicini"}])
# 10/12: una rilevazione senza immagini non puo' piu' diventare un'identita' dalla classificazione
try:
    elementi.classify(cfg, [{"id": rid(PN), "gruppo": "animali"}])
    check(False, "animale senza immagini: la classificazione doveva essere rifiutata")
except ValueError:
    check(True, "animale senza immagini: classificazione rifiutata")
# gli archivi di prima possono ancora averne: lo stato si ricrea a mano, per provare che resta gestito
_c = elementi.connect(cfg)
elementi.set_label(_c, rid(PN), "animali")
_c.execute("UPDATE rilevazioni SET da_classificare=0 WHERE id=?", (rid(PN),))
_c.commit()
check(dati(PO).get("da_insegnare"), "oggetto classificato: da insegnare")


def run():
    keep = {}
    res = A.assess_all(cfg, limit=40, keep=keep)
    rep = A.apply(cfg, res, rows=keep.get("rows"), checked=keep.get("checked")) if res else {}
    return {pid: (st, why) for _, pid, st, why in res}, rep


# 1) modello che fallisce: niente impronta, niente «mancante», prove e spezzone dell'animale restano
FakeAspect.fail = True
n = elementi.attach_animal_prints(cfg)
check(n == 0 and not dati(PA).get("impronta_aspetto_mancante"), "errore del modello: nessuna impronta e NON segnata mancante")
check(dati(PN).get("impronta_aspetto_mancante") is True, "animale senza immagini: impronta segnata mancante")
res, _ = run()
check(PA not in res and len(files_of(PA)) == 3 and clips[PA].exists(), "animale senza impronta: prove e spezzone restano")
check(PO not in res and len(files_of(PO)) == 3 and clips[PO].exists(), "oggetto non ancora insegnato: prove e spezzone restano")
check(res.get(PN, ("",))[0] == "non_persona", "animale senza immagini (mancante): accertato non persona")
check(res.get(PP, ("",))[0] == "persona" and len(files_of(PP)) == 3, "persona classificata: prove intatte")
check(res.get(PD, ("",))[0] == "dubbia" and res.get(PX, ("",))[0] == "dubbia", "con il filtro spento le nuove restano dubbie")

# 2) modello che funziona: impronta + miniatura, poi le prove si tolgono
FakeAspect.fail = False
n = elementi.attach_animal_prints(cfg)
imp = c.execute("SELECT file FROM impronte WHERE rilevazione=? AND tipo='aspetto'", (rid(PA),)).fetchone()
# (11/12: anche l'oggetto classificato riceve la sua impronta d'aspetto: regola unica)
impo = c.execute("SELECT file FROM impronte WHERE rilevazione=? AND tipo='aspetto'", (rid(PO),)).fetchone()
check(n == 2 and imp and Path(imp["file"]).exists(), "impronta d'aspetto dell'animale calcolata dai ritagli e registrata")
check(impo and Path(impo["file"]).exists(), "anche l'oggetto classificato ha la sua impronta d'aspetto")
th = dati(PA).get("miniatura")
check(th and Path(th).exists(), "miniatura dell'animale registrata in dati.miniatura")
if th:
    im = Image.open(th)
    check(max(im.size) <= elementi.THUMB_SIDE and im.format == "JPEG", f"miniatura piccola: {im.size}")
    check(stat.S_IMODE(os.stat(th).st_mode) == 0o600 and stat.S_IMODE(os.stat(Path(th).parent).st_mode) == 0o700,
          "miniatura 600 in una cartella 700")
check(elementi.animal_secured(c, rid(PA)), "animale ora riconoscibile (impronta nella galleria)")
gal = elementi.animal_gallery(cfg)
check([g["id"] for g in gal] == [rid(PA)], "galleria: solo l'animale classificato dall'utente")
res, rep = run()
check(res.get(PA) == ("non_persona", "classificata «animali»") and not files_of(PA) and not clips[PA].exists(),
      "dopo l'impronta: prove e spezzone dell'animale tolti")
check(dati(PA).get("prove_eliminate") and Path(th).exists(), "la miniatura resta dopo la cancellazione delle prove")
check(len(files_of(PO)) == 3 and clips[PO].exists(), "l'oggetto aspetta ancora l'insegnamento")

# 3) oggetto: la memoria della scena lo impara (insegnamento finto), miniatura, poi le prove si tolgono
taught = []
elementi.teach_pending(cfg, lambda cam, ev: (taught.append(ev) or True, "imparato (prova)"))
check(taught == [PO] and (dati(PO).get("insegnato") or {}).get("ok"), "oggetto insegnato dalla prova")
tho = dati(PO).get("miniatura")
check(tho and Path(tho).exists(), "miniatura dell'oggetto creata all'insegnamento")
res, _ = run()
check(res.get(PO, ("",))[0] == "non_persona" and not files_of(PO) and not clips[PO].exists(),
      "oggetto insegnato: prove e spezzone tolti")

# 4) animali conosciuti nell'indagine (filtro acceso per la prova)
A.ANIMAL_DISCARD = True
res, _ = run()
check(res.get(PD, ("",))[0] == "non_persona" and res[PD][1].startswith(A.ANIMAL_REASON) and not files_of(PD)
      and not clips[PD].exists(), f"presenza simile all'animale -> non persona, prove tolte ({res.get(PD)})")
check(res.get(PX) is None or res[PX][0] == "dubbia", "presenza diversa: resta dubbia")
check(len(files_of(PX)) == 3 and row(PX)["da_classificare"] == 1, "la dubbia resta in «Da classificare» con le prove")
check(len(files_of(PP)) == 3 and dati(PP)["accertamento"]["stato"] == "persona", "persona dello stesso colore: intatta")
check(rid(PD) not in [g["id"] for g in elementi.animal_gallery(cfg)], "la presenza scartata NON entra nella galleria")
check(dati(PX)["accertamento"].get("animali_controllati"), "dubbia segnata come confrontata con la galleria")
calls = FakeAspect.calls
res, _ = run()
check(FakeAspect.calls == calls and PX not in res, "galleria uguale: la dubbia non si riconfronta")
# budget per giro
A.ANIMAL_PRINTS_PER_RUN, old_budget = 0, A.ANIMAL_PRINTS_PER_RUN
elementi.classify(cfg, [{"id": rid(PB), "gruppo": "animali"}])     # secondo animale (blu): la galleria cambia
elementi.attach_animal_prints(cfg)
elementi._gallery_cache.clear()
res, _ = run()
check(PX not in res and len(files_of(PX)) == 3, "senza impronte disponibili nel giro: la dubbia aspetta il giro dopo")
A.ANIMAL_PRINTS_PER_RUN = old_budget
res, _ = run()
check(res.get(PX, ("",))[0] == "non_persona" and not files_of(PX), f"galleria cambiata: la dubbia simile al nuovo animale scartata ({res.get(PX)})")
A.ANIMAL_DISCARD = False

# 4b) proposta «Animale» (scelta dell'autore): la somiglianza scritta nella presenza diventa la proposta da confermare
gp = elementi._group_props({"animale_simile": 0.81})
check(len(gp) == 1 and gp[0]["radice"] == "gruppo:animali" and gp[0]["p"] == 0.81 and not gp[0]["automatica"],
      f"proposta «Animale» dalla somiglianza ({gp})")

# 5) scheda «Imparati»
L = elementi.learned(cfg)
ani = {x["id"]: x for x in L["animali"]}
ra = elementi.root_of(c, rid(PA))
check(ra in ani and ani[ra]["stato"] == "filtrato" and ani[ra]["miniatura"] == th and ani[ra]["impronte"] == 1
      and ani[ra]["visto"] == 1 and ani[ra]["telecamere"] == [CAM], f"--imparati: animale filtrato con miniatura ({ani.get(ra)})")
rn = elementi.root_of(c, rid(PN))
# 10/12: un'identita' senza piu' nessuna immagine non si mostra (non si potrebbe riconoscere)
check((rn in ani) == elementi.has_image(elementi.connect(cfg), rn), "«Imparati» mostra un animale solo se ne resta un'immagine")
check(any(x["id"] == elementi.root_of(c, rid(PO)) and x["miniatura"] == tho for x in L["oggetti"]), "--imparati: oggetto con miniatura")
json.dumps(L)

# 6) migrazione delle miniature: solo file nuovi
m0 = elementi.migrate_thumbnails(cfg)
check(m0["create"] == 0, f"migrazione senza --applica: solo conteggi ({m0})")

# 7) «Non è un animale…» (con immagini) e «Dimentica» (senza)
check(len(files_of(PW)) == 3, "dubbia di un altro colore: prove intatte")
elementi.classify(cfg, [{"id": rid(PW), "gruppo": "animali"}])
elementi.attach_animal_prints(cfg)
elementi._gallery_cache.clear()
check(rid(PW) in [g["id"] for g in elementi.animal_gallery(cfg)], "animale classificato per errore nella galleria")
rw = elementi.root_of(c, rid(PW))
check(any(x["id"] == rw and x["con_immagini"] == 1 for x in elementi.learned(cfg)["animali"]), "--imparati: immagini ancora presenti")
c.execute("BEGIN IMMEDIATE")
elementi.wrong_learned(c, rw)
c.execute("COMMIT")
check(elementi.node(c, rw)["gruppo"] is None and row(PW)["da_classificare"] == 1, "«Non è un animale»: torna da classificare")
check(rid(PW) not in [g["id"] for g in elementi.animal_gallery(cfg)], "fuori dalla galleria")
check(len(files_of(PW)) == 3, "le sue prove restano (di nuovo da classificare)")
c.execute("BEGIN IMMEDIATE")
try:
    elementi.wrong_learned(c, ra)
    check(False, "«Non è un animale» senza immagini rifiutato")
except ValueError:
    check(True, "«Non è un animale» senza immagini rifiutato (si usa «Dimentica»)")
out = elementi.forget_animal(c, ra)
c.execute("COMMIT")
check(out["eliminate"] == 1 and c.execute("SELECT 1 FROM rilevazioni WHERE chiave=?", (f"presenza:{PA}",)).fetchone() is None,
      "«Dimentica»: rilevazione senza immagini eliminata")
check(ra not in [g["radice"] for g in elementi.animal_gallery(cfg)], "«Dimentica»: fuori dalla galleria")
elementi.migrate(cfg)
check(c.execute("SELECT 1 FROM rilevazioni WHERE chiave=?", (f"presenza:{PA}",)).fetchone() is None, "la migrazione non la ricrea")

# 8) giro completo del servizio (elementi.sync): impronte PRIMA dell'accertamento dell'indagine
elementi.classify(cfg, [{"id": rid(PS), "gruppo": "animali"}, {"id": rid(PM), "gruppo": "animali"}])
teach = lambda cam, ev: (True, "imparato (prova)")          # noqa: E731
forget = lambda cam, event=None, box=None: True             # noqa: E731
FakeAspect.fail = True
elementi.sync(cfg, teach=teach, forget=forget, figures=False, full=True)
check(len(files_of(PS)) == 3 and clips[PS].exists() and not dati(PS).get("impronta_aspetto_mancante"),
      "giro del servizio con il modello che fallisce: prove e spezzone dell'animale restano")
dm = dati(PM)
check(dm.get("impronta_aspetto_mancante") and dm.get("miniatura") and Path(dm["miniatura"]).exists(),
      "riquadro inutilizzabile: impronta mancante MA miniatura salvata (immagine intera)")
check(not files_of(PM) and not clips[PM].exists(), "... e le sue prove tolte nello stesso giro")
FakeAspect.fail = False
elementi.sync(cfg, teach=teach, forget=forget, figures=False, full=True)
ds = dati(PS)
check(c.execute("SELECT 1 FROM impronte WHERE rilevazione=? AND tipo='aspetto'", (rid(PS),)).fetchone()
      and ds.get("miniatura") and Path(ds["miniatura"]).exists() and not files_of(PS) and not clips[PS].exists(),
      "giro del servizio: impronta, miniatura e prove tolte nello stesso giro")
elementi.migrate(cfg)
check(dati(PS).get("miniatura") == ds["miniatura"], "dati.miniatura resta dopo la migrazione")
check(I.verify_chain(cfg)["integra"], "catena del registro dell'indagine integra")

shutil.rmtree(tmp, ignore_errors=True)
print("TUTTO OK" if ok else "CI SONO ERRORI")
sys.exit(0 if ok else 1)
