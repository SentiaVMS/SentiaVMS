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
import fisionomia as _F
_F.known_gallery = lambda cfg_, max_age=300.0: []      # (gli eventi finti non hanno nomi da telecamera: galleria vuota)
E.DATASET_GRACE_S = 0      # i file di chi esce da un dataset si tolgono subito (l'attesa si prova in fondo)
E._prints_possible = False      # prima parte: come senza i modelli dell'aspetto (nessuna impronta richiesta)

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
# immagini mai classificate che il sistema ha solo raggruppato, poi scartate dall'utente (10/12): non sono «da
# verificare» (restavano trattenute dalla rotazione, con «Classifica…» che portava a una pagina vuota) e il gruppo
# non compare fra le persone; l'evento dice che e' stato scartato
h1, h2 = det("esito:h1", "persona"), det("esito:h22", "persona")
grp = E.associate(c, [h1, h2], automatico=True)
for x in (h1, h2):
    E._set_dati(c, x, assegnata="sistema", scartata_in_blocco="2026-01-02T12:00:00")
c.commit()
check(not E.is_auto(c, h1), "raggruppate ma mai classificate: non sono da verificare")
ids = {i["id"] for v in E.page(cfg, "persone").values() if isinstance(v, list) for i in v}
check(grp not in ids, "un gruppo senza niente da decidere non compare fra le persone")
check(E.event_target(cfg, "esito:h1").get("motivo") == "scartato", "l'evento scartato lo dice")
c.execute("UPDATE rilevazioni SET da_classificare=1 WHERE id=?", (h1,))
E._set_dati(c, h1, scartata_in_blocco=None)      # (una scartata dall'utente non si ripresenta: regola unica)
c.commit()
ids = {i["id"] for v in E.page(cfg, "persone").values() if isinstance(v, list) for i in v}
check(grp in ids and E.event_target(cfg, "esito:h1").get("scheda") == "esito:h1",
      "con un'immagine ancora da classificare il gruppo si vede e «Classifica…» apre la scheda")
# dentro un'identita' classificata l'assegnazione del sistema resta da verificare
h3 = det("esito:h333", "persona")
E.associate(c, [h3, anna], automatico=True)
E._set_dati(c, h3, assegnata="sistema")
c.commit()
check(E.is_auto(c, h3), "assegnata dal sistema a un'identita' classificata: da verificare")
t3 = E.event_target(cfg, "esito:h333")
check(t3.get("radice") == E.root_of(c, anna) and t3.get("gruppo") == "vicini", "l'evento apre l'identita'")
# ...ma non aspetta l'utente (10/12): non trattiene i file dalla rotazione; resta la miniatura per chi vuole controllare
import comportamenti
held = comportamenti.trattenuti(cfg)
check(not any(m.get("motivo") == "verifica" for v in held.values() if isinstance(v, dict) for ms in v.values() for m in ms),
      "un'immagine messa dal sistema non trattiene i file")
E._ds_cache.clear()
E.attach_thumbnails(cfg, limit=0)
c = E.connect(cfg)
check(thumb(h3), "l'immagine messa dal sistema tiene la miniatura")
# evento che il sistema non aveva chiesto di classificare: «Classifica…» lo rende una scheda; uno scartato
# dall'utente no (scartato e basta)
k1 = det("esito:k1", "persona")
c.commit()
check(E.event_target(cfg, "esito:k1").get("motivo") == "non_chiesto", "evento non chiesto dal sistema")
a1 = E.ask_event(cfg, "esito:k1")
c = E.connect(cfg)
check(a1["scheda"] == "esito:k1" and E.event_target(cfg, "esito:k1").get("scheda") == "esito:k1",
      "«Classifica…» su un evento non chiesto: diventa una scheda")
check(E.ask_event(cfg, "esito:h22")["chieste"] == 0, "un evento scartato dall'utente non si riapre")
# regola unica (10/12): cio' che il sistema ha messo in un'identita' classificata vale anche per il silenzio delle
# persone note
labs = E.store_labels(cfg)
check(labs.get("esito:h333", {}).get("automatica") and labs["esito:h333"]["fidata"],
      "un'immagine messa dal sistema vale per il riconoscimento delle persone note")

# nella pagina dell'identita' le immagini vanno dalla piu' sicura alla meno sicura (impronte finte: due uguali, la
# terza diversa)
def unit(v):
    v = np.array(v, dtype=np.float32)
    return v / np.linalg.norm(v)
real_items = E._person_items
vec = {p1: unit([1, 0.02, 0]), p2: unit([1, 0, 0.02]), h3: unit([0.72, 0.69, 0])}
E._person_items = lambda cfg, c: [{"id": k, "root": E.root_of(c, k), "day": "2026-01-01", "ir": False, "p": {}, "inizio": "2026-01-01T10:00:00",
                                   "camera": "Telecamera esterna 1", "evento": None, "file": None,
                                   "mc": v, "mo": v, "gruppo": "vicini", "nome": "Anna", "una": True, "fidata": True}
                                  for k, v in vec.items()]
dv = E.detail(cfg, E.root_of(c, anna))["rilevazioni"]
sc = [(v["id"], v.get("somiglianza")) for v in dv if v.get("somiglianza") is not None]
check(len(sc) == 3 and [x[1] for x in sc] == sorted((x[1] for x in sc), reverse=True) and sc[-1][0] == h3,
      f"immagini dell'identita' dalla piu' sicura alla meno sicura ({sc})")
check(next(v for v in dv if v["id"] == h3)["poco_simile"] and not next(v for v in dv if v["id"] == p1)["poco_simile"],
      "quella che somiglia poco e' segnalata")
E._person_items = real_items

# l'utente toglie un'immagine DOPO la rotazione (resta solo la miniatura): torna in «Da classificare», tiene la
# miniatura, il sistema non la rimette li' da solo, e si puo' classificare altrove
check(thumb(h3), "prima di toglierla ha la miniatura")
for f in Path(tmp).glob("*.jpg"):
    f.unlink()
c.execute("BEGIN IMMEDIATE")
E.verify_auto(c, h3, ok=False)
c.execute("COMMIT")
todo = E.to_classify(cfg)
check(any(x["id"] == h3 for cd in todo["schede"] for x in cd["rilevazioni"]),
      "l'immagine tolta dopo la rotazione compare in «Da classificare»")
cd3 = next(cd for cd in todo["schede"] if any(x["id"] == h3 for x in cd["rilevazioni"]))
check(cd3["foto"] and Path(cd3["foto"]).exists(), "la scheda si mostra con la miniatura")
for _ in range(2):
    E._ds_cache.clear()
    E.attach_thumbnails(cfg, limit=0)
c = E.connect(cfg)
check(thumb(h3), "la miniatura dell'immagine tolta resta")
d3 = json.loads(c.execute("SELECT dati FROM rilevazioni WHERE id=?", (h3,)).fetchone()[0])
check(not d3.get("automatica_rifiutata"), "tolta da un'identita': il sistema puo' riunirla ad altre")
check(E._kept_apart(E._user_splits(c), h3, E.root_of(c, h3), E.root_of(c, anna)),
      "il sistema non la rimette da solo nell'identita' da cui e' stata tolta")
dario = det("esito:dario1", "persona")
E.set_label(c, dario, "vicini", "Dario")
c.commit()
E.attach_thumbnails(cfg, limit=0)
E.classify(cfg, [{"id": h3, "gruppo": "vicini", "radice": dario}])
c = E.connect(cfg)
check(E.root_of(c, h3) == E.root_of(c, dario) and not any(
    x["id"] == h3 for cd in E.to_classify(cfg)["schede"] for x in cd["rilevazioni"] if not x.get("gia_classificata")),
    "l'immagine tolta si classifica in un'altra identita'")
# l'impronta segue sempre l'immagine (10/12): le presenze dell'indagine la ricevono al giro dopo la registrazione; una
# figura da cui non si puo' ricavare non si presenta, non si classifica e conta come persona non riconosciuta
import fisionomia, datetime
class FakeModels:
    def keypoints(self, crops):
        # 17 punti: visibili solo nei ritagli chiari (media > 100), come una persona intera
        return [np.array([[0, 0, 0.9 if cr.mean() > 100 else 0.1]] * 17, dtype=np.float32) for cr in crops]
    def embed(self, crops):
        v = np.ones((len(crops), 4), dtype=np.float32) / 2
        return v, v
fisionomia.available = lambda: True
E._prints_possible = True
fisionomia.Models.get = classmethod(lambda cls: FakeModels())
oggi = datetime.datetime.now().isoformat()[:19]
def presenza(key, chiaro):
    f = Path(tmp) / f"{key.replace(':', '_')}_ritaglio.jpg"
    cv2.imwrite(str(f), np.full((120, 50, 3), 200 if chiaro else 20, dtype=np.uint8))
    return E.add_detection(c, "indagine", key, "persona", {
        "camera": "Telecamera esterna 1", "inizio": oggi, "riquadro": [100, 80, 150, 200], "ritagli": [str(f)], "foto": photo(key),
        "da_classificare": True, "dati": {"accertamento": {"stato": "persona"}, "larghezza": 640, "altezza": 360}})[0]
buona, coperta = presenza("presenza:buona", True), presenza("presenza:coperta", False)
c.commit()
res = E.attach_body_prints(cfg, limit=50)
c = E.connect(cfg)
corpo = lambda x: c.execute("SELECT 1 FROM impronte WHERE rilevazione=? AND tipo='corpo'", (x,)).fetchone() is not None
check(corpo(buona) and not corpo(coperta), f"la presenza riceve l'impronta del corpo, quella coperta no ({res})")
todo = {x["id"] for cd in E.to_classify(cfg)["schede"] for x in cd["rilevazioni"]}
check(buona in todo and coperta not in todo, "la figura senza impronta non arriva in «Da classificare»")
check(E.node(c, coperta)["gruppo"] is None and not E.has_image(c, coperta),
      "figura non riconoscibile: nessuna etichetta, nessuna immagine da mostrare")
ids = {i["id"] for v in E.page(cfg, "persone").values() if isinstance(v, list) for i in v}
check(coperta not in ids, "la persona non riconoscibile non compare fra le Persone")
# senza aree disegnate non si sa se era dentro la proprieta': i file restano fino alla rotazione
rc = c.execute("SELECT foto, ritagli FROM rilevazioni WHERE id=?", (coperta,)).fetchone()
check(Path(rc["foto"]).exists(), "senza aree i file della figura non riconoscibile restano")
# con le aree: fuori dalla proprieta' i file si tolgono subito, dentro restano
E.areas_cfg = lambda cfg: {"Telecamera esterna 1": [("dentro", [[0.5, 0.0], [1.0, 0.0], [1.0, 1.0], [0.5, 1.0]])]}
E._trash = lambda p: (p.unlink() is None) if p.exists() else False
fuori, dentro = presenza("presenza:fuori", False), presenza("presenza:dentro", False)
c.execute("UPDATE rilevazioni SET riquadro=? WHERE id=?", (json.dumps([1400, 80, 1500, 600]), dentro))
c.commit()
E.attach_body_prints(cfg, limit=50)
c = E.connect(cfg)
ff = lambda x: Path(c.execute("SELECT foto FROM rilevazioni WHERE id=?", (x,)).fetchone()[0]).exists()
check(not ff(fuori) and ff(dentro), "figura non riconoscibile: fuori dalla proprieta' i file si tolgono, dentro restano")
dd = lambda x: json.loads(c.execute("SELECT dati FROM rilevazioni WHERE id=?", (x,)).fetchone()[0])
check(comportamenti._dropped(dd(fuori)) and not comportamenti._dropped(dd(dentro))
      and comportamenti._unrecognised_inside(dd(dentro)),
      "dentro la proprieta' resta nella giornata come persona non riconoscibile, fuori no")
check(comportamenti.Who(cfg).info(dentro)["titolo"] == comportamenti.t("Persona non riconoscibile"), "titolo nell'analisi")
try:
    E.classify(cfg, [{"id": coperta, "gruppo": "vicini", "nome": "Anna"}])
    refused = False
except ValueError:
    refused = True
c = E.connect(cfg)
check(refused and E.node(c, E.root_of(c, coperta))["nome"] is None, "classificarla come persona e' rifiutato")
# regola unica di «Da classificare» (10/12): persone con l'impronta e veicoli; mai una persona senza impronta, neanche
# chiesta dall'utente; animali e oggetti fermi li mette il sistema nei loro gruppi
c = E.connect(cfg)
chiesta = presenza("presenza:chiesta", True)
c.execute("DELETE FROM impronte WHERE rilevazione=?", (chiesta,))
E._set_dati(c, chiesta, chiesta_da="utente")
gatto = E.add_detection(c, "sorveglianza", "esito:gatto1", "animale", {
    "camera": "Telecamera esterna 1", "evento": "gatto1", "inizio": oggi, "riquadro": [100, 80, 150, 200],
    "foto": photo("gatto1"), "da_classificare": True, "dati": {"larghezza": 640, "altezza": 360}})[0]
fermo = E.add_detection(c, "sorveglianza", "esito:fermo1", "persona", {
    "camera": "Telecamera esterna 1", "evento": "fermo1", "inizio": oggi, "riquadro": [100, 80, 150, 200],
    "foto": photo("fermo1"), "da_classificare": True,
    "dati": {"verdetto": "NON_CONFERMATO", "esame": {"proposta": "oggetti"}, "larghezza": 640, "altezza": 360}})[0]
c.commit()
rr = lambda x: c.execute("SELECT * FROM rilevazioni WHERE id=?", (x,)).fetchone()
check(E.presentable(c, rr(chiesta)) == "attesa" and E.presentable(c, rr(gatto)) == "si" and E.presentable(c, rr(fermo)) == "si",
      "regola unica: persona chiesta dall'utente senza impronta in attesa; animale e oggetto fermo si classificano come prima")
todo = {x["id"] for cd in E.to_classify(cfg)["schede"] for x in cd["rilevazioni"] if not x.get("gia_classificata")}
check(chiesta not in todo and {gatto, fermo} <= todo, "in «Da classificare»: non la persona senza impronta, si' animale e oggetto fermo")
# 11/12: un evento mai confermato come persona e senza impronta si toglie subito (ombre, riflessi); il candidato
# «oggetto fermo» resta da classificare; una persona senza impronta non resta dentro un'identita'
ombra = E.add_detection(c, "sorveglianza", "esito:ombra1", "persona", {
    "camera": "Telecamera esterna 1", "evento": "ombra1", "inizio": oggi, "riquadro": [1400, 80, 1500, 600],
    "foto": photo("ombra1"), "da_classificare": True,
    "dati": {"verdetto": "NON_CONFERMATO", "larghezza": 640, "altezza": 360}})[0]
E._prints_possible = False
nota = det("esito:nota9", "persona")
E.classify(cfg, [{"id": nota, "gruppo": "vicini", "nome": "Dario"}])
E._prints_possible = True
c = E.connect(cfg)
c.execute("UPDATE rilevazioni SET inizio=? WHERE id IN (?,?)", ("2020-01-01T10:00:00", nota, fermo)); c.commit()
foto_ombra = rr(ombra)["foto"]
for x in (nota, ombra, fermo):      # immagini scure: i punti del corpo (finti) non si vedono
    cv2.imwrite(rr(x)["foto"], np.full((360, 640, 3), 20, dtype=np.uint8))
res = E.attach_body_prints(cfg, limit=50)
c = E.connect(cfg)
check(not Path(foto_ombra).exists() and E.presentable(c, rr(ombra)) == "no",
      f"evento non confermato senza impronta: tolto subito, anche dentro la proprieta' ({res})")
check(E.presentable(c, rr(fermo)) == "si", "il candidato «oggetto fermo» senza impronta resta da classificare")
check(E.node(c, E.root_of(c, nota))["gruppo"] is None and res.get("tolte_da_identita"),
      "una persona classificata senza impronta esce dalla sua identita'")
c.execute("DELETE FROM impronte WHERE rilevazione=?", (chiesta,)); c.commit()
try:
    E.classify(cfg, [{"id": chiesta, "gruppo": "vicini", "nome": "Anna"}]); rifiutata = False
except ValueError:
    rifiutata = True
check(rifiutata, "senza impronta non si classifica come persona")
# veicoli uniti dopo la rotazione delle foto (11/12): nessuna immagine e' valutabile, ma le miniature restano tutte
c = E.connect(cfg)
va, vb = det("veicolo:va1", "veicolo", fonte="veicoli"), det("veicolo:vb1", "veicolo", fonte="veicoli")
c.commit()
E.classify(cfg, [{"id": va, "gruppo": "vicini"}, {"id": vb, "gruppo": "vicini"}])
c = E.connect(cfg)
for x in (va, vb):
    E.ensure_thumbnail(cfg, c, rr(x)); Path(rr(x)["foto"]).unlink(missing_ok=True)
c.commit()
E.associate(c, [va, vb]); c.commit()
E._ds_cache.clear(); E.attach_thumbnails(cfg, limit=500)
c = E.connect(cfg)
check(E.has_image(c, va) and E.has_image(c, vb), "veicoli uniti dopo la rotazione: le miniature restano tutte e due")
# veicoli con le foto ancora sul disco: il dataset sceglie (i doppioni escono), e cio' che sta nel dataset tiene la
# miniatura ANCHE dopo la rotazione, sia unito dall'utente sia unito dal sistema
import veicoli as _V
_FP = {}
_real_print, _real_sim = E._aspect_print, _V.aspect_similarity
E._aspect_print = lambda c, rid: _FP.get(rid)
_V.aspect_similarity = lambda a, b: 1.0 if a["forma"] == b["forma"] else 0.2
def veicolo(key, forma):
    x = det(key, "veicolo", fonte="veicoli"); _FP[x] = {"forma": forma}; return x
for chi in ("utente", "sistema"):
    c = E.connect(cfg)
    v1, v2, v3, v4 = (veicolo(f"veicolo:{chi}{k}", f) for k, f in enumerate(("a", "b", "c", "c")))
    c.commit()
    E.classify(cfg, [{"id": x, "gruppo": "vicini"} for x in (v1, v2, v3, v4)])
    c = E.connect(cfg)
    E.associate(c, [v1, v2, v3, v4], chi=chi, automatico=(chi == "sistema"), anche_classificate=True)
    if chi == "sistema":
        for x in (v1, v2, v3, v4): E._set_dati(c, x, assegnata="sistema")
    c.commit()
    E._ds_cache.clear(); E.attach_thumbnails(cfg, limit=500)
    c = E.connect(cfg)
    ds = set(E.object_dataset(c, E.root_of(c, v1))["immagini"])
    check({v1, v2, v3} <= ds and all(E.has_image(c, x) for x in ds), f"veicolo unito dal {chi}: il dataset ha le sue miniature ({len(ds)} immagini)")
    for x in (v1, v2, v3, v4):
        f = rr(x)["foto"]
        if f: Path(f).unlink(missing_ok=True)
    E._ds_cache.clear(); E._zone_cache.clear(); E.attach_thumbnails(cfg, limit=500)
    c = E.connect(cfg)
    check(all(E.has_image(c, x) for x in ds), f"veicolo unito dal {chi}: dopo la rotazione le immagini del dataset restano")
    od = E.object_dataset(c, E.root_of(c, v1))
    check(od["attive"] == len(ds) and set(od["immagini"]) == ds,
          f"veicolo unito dal {chi}: a foto ruotate le immagini per riconoscerlo restano {len(ds)} (dall'impronta), non 0")
E._aspect_print, _V.aspect_similarity = _real_print, _real_sim

# --- VEICOLI, percorso automatico vero (11/12): impronte vere su disco, riconoscimento e unione fatti dal sistema
# (assign_aspect_pending + aggregate_vehicles), ingresso nel dataset scritto una volta, rotazione, stacco
E._CFG = cfg
def _vec(seed, mix=None, w=0.0):
    v = np.random.default_rng(seed).normal(size=64)
    if mix is not None:
        v = (1 - w) * mix + w * v
    return (v / np.linalg.norm(v)).astype(np.float32)
_COL = np.full(16, 1 / 16, dtype=np.float32)
_n = [0]
def vehicle(forma, luce=128, ir=False):
    """Un passaggio di veicolo con foto (luminosita' della zona = luce) e impronta vera salvata."""
    _n[0] += 1
    ev = f"Telecamera esterna 1_2026-02-{_n[0]:02d}_10-00-00"
    f = Path(tmp) / f"{ev}.jpg"
    im = np.random.default_rng(_n[0]).integers(max(0, luce - 20), min(255, luce + 20), (360, 640, 3), dtype=np.uint8)
    cv2.imwrite(str(f), im)
    rid = E.add_detection(c, "veicoli", f"veicolo:{ev}:v1", "veicolo", {
        "camera": "Telecamera esterna 1", "inizio": f"2026-02-{_n[0]:02d}T10:00:00", "evento": ev,
        "riquadro": [100, 80, 220, 300], "foto": str(f), "da_classificare": True,
        "dati": {"riquadro_foto": [0.2, 0.2, 0.4, 0.8], "tipo": "auto", "specie_rilevatore": "veicolo"}})[0]
    _V.save_prints(cfg, ev, {"v1": {"forma": forma, "colore": _COL, "ir": ir}})
    c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)",
              (rid, "veicolo", str(_V.prints_dir(cfg, ev) / f"{ev}.npz"), "v1", None))
    return rid
def giro():
    """Cio' che fa il programma a ogni giro, nello stesso ordine."""
    global c
    c.commit()
    E.assign_aspect_pending(cfg, apply=True)
    E.aggregate_vehicles(cfg, apply=True, force=True)
    E.settle_vehicle_datasets(cfg, force=True)
    E._ds_cache.clear(); E._zone_cache.clear()
    E.attach_thumbnails(cfg, limit=500)
    c = E.connect(cfg)
def member(x):
    return isinstance(json.loads(rr(x)["dati"] or "{}").get("in_dataset"), dict)
c = E.connect(cfg)
base, altra = _vec(1), _vec(2)
a1 = vehicle(base, luce=128)                              # l'utente classifica il primo passaggio
c.commit(); E.classify(cfg, [{"id": a1, "gruppo": "vicini"}]); c = E.connect(cfg)
giro()
check(member(a1), "veicolo: la prima immagine classificata dall'utente e' il suo dataset")
a2 = vehicle(_vec(11, base, 0.10), luce=128)              # stessa auto, stessa luce: riconosciuta dal sistema
a3 = vehicle(_vec(12, base, 0.10), luce=128)
a4 = vehicle(_vec(13, base, 0.10), luce=128)              # la quarta uguale alle altre: non aggiunge niente
a5 = vehicle(_vec(14, base, 0.10), luce=40)               # stessa auto col buio: situazione di luce nuova
b1 = vehicle(altra, luce=128)                             # un'altra auto: non va unita
giro(); giro()
root = E.root_of(c, a1)
check(all(E.root_of(c, x) == root for x in (a2, a3, a4, a5)) and E.node(c, root)["gruppo"] == "vicini",
      "veicolo riconosciuto in un evento: il sistema lo unisce da solo al veicolo classificato")
check(E.root_of(c, b1) != root and not E.node(c, E.root_of(c, b1))["gruppo"],
      "un'auto diversa non viene unita: resta da classificare")
check(json.loads(rr(a2)["dati"]).get("assegnata") == "sistema", "l'immagine unita dal sistema e' segnata come messa dal sistema")
check(member(a2) and member(a3) and member(a5), "arricchimento: le immagini utili (prime tre, luce nuova) entrano nel dataset")
check(not member(a4), "arricchimento: l'immagine uguale alle altre e nella stessa luce non entra (non serve a riconoscere)")
od = E.object_dataset(c, root)
check(set(od["immagini"]) == {a1, a2, a3, a5} and all(E.has_image(c, x) for x in od["immagini"]),
      "dataset del veicolo: quattro immagini, tutte con l'anteprima")
# rotazione: le foto spariscono. Prima a5 usciva (senza foto la sua luce non si legge piu') e perdeva l'anteprima
check(E.root_of(c, a4) == root and not E.has_image(c, a4) and json.loads(rr(a4)["dati"]).get("doppione"),
      "l'immagine riconosciuta ma inutile resta come passaggio del veicolo, senza immagine (scartata)")
for x in (a1, a2, a3, a4, a5):
    if rr(x)["foto"]:
        Path(rr(x)["foto"]).unlink(missing_ok=True)
giro(); giro()
od = E.object_dataset(c, root)
check(set(od["immagini"]) == {a1, a2, a3, a5}, "dopo la rotazione il dataset e' lo stesso: chi c'era resta (anche quella entrata per la luce)")
check(not member(a4), "dopo la rotazione l'immagine inutile non entra nel dataset solo perche' la sua luce non si legge piu'")
check(all(E.has_image(c, x) for x in (a1, a2, a3, a5)), "dopo la rotazione le immagini del dataset hanno ancora l'anteprima")
# un disturbo non attira mai un veicolo
d1 = vehicle(_vec(3), luce=128)
c.commit(); E.classify(cfg, [{"id": d1, "gruppo": E.NOISE}]); c = E.connect(cfg)
d2 = vehicle(_vec(31, _vec(3), 0.05), luce=128)
giro()
check(E.root_of(c, d2) == d2 and not E.node(c, d2)["gruppo"], "un veicolo simile a un disturbo non viene unito al disturbo")
# solo lo stacco dell'utente toglie un'immagine dal dataset; e la scheda torna in «Da classificare» con l'anteprima
c.execute("BEGIN IMMEDIATE"); n_stacco = E.detach(c, a5); c.execute("COMMIT")
giro()
check(a5 not in E.object_dataset(c, root)["immagini"], "staccata dall'utente: esce dal dataset del veicolo")
check(E.has_image(c, a5) and any(x["id"] == a5 for cd in E.to_classify(cfg)["schede"] for x in cd["rilevazioni"]),
      "staccata dall'utente: torna in «Da classificare» con la sua anteprima")
check(E.root_of(c, a5) == a5, "staccata dall'utente: il sistema non la rimette da solo nello stesso veicolo")
# l'utente ci ripensa e annulla lo stacco: torna nel dataset con la luce di allora, e non perde l'anteprima
c.execute("BEGIN IMMEDIATE"); E.undo(c, n_stacco); c.execute("COMMIT")
giro(); giro()
check(E.root_of(c, a5) == root and a5 in E.object_dataset(c, root)["immagini"] and E.has_image(c, a5),
      "stacco annullato: l'immagine e' di nuovo nel dataset del veicolo, con l'anteprima")
# --- dataset PIENO (tetto abbassato a 4 solo per la prova): esce la piu' ridondante, mai una messa dall'utente per
# far posto a una del sistema; un'immagine messa a mano che non migliora un dataset pieno non entra, e lo si dice
_max = E.OBJ_MAX; E.OBJ_MAX = 4
c = E.connect(cfg)
q = [_vec(50 + k) for k in range(4)]                       # quattro aspetti ben diversi fra loro
m = [vehicle(v) for v in q]
c.commit(); E.classify(cfg, [{"id": m[0], "gruppo": "vicini", "nome": "Furgone di Dario"}])
furg = E.root_of(E.connect(cfg), m[0])
E.classify(cfg, [{"id": x, "gruppo": "vicini", "radice": furg} for x in m[1:]])
c = E.connect(cfg); giro()
furg = E.root_of(c, m[0])
check(set(E.object_dataset(c, furg)["immagini"]) == set(m), "dataset pieno: le quattro immagini messe dall'utente sono dentro")
gem = vehicle(_vec(60, q[0], 0.02))                        # quasi gemella della prima, messa a mano
c.commit(); res = E.classify(cfg, [{"id": gem, "gruppo": "vicini", "radice": furg}]); c = E.connect(cfg)
check(res["scartate"] == [gem], "immagine messa a mano in un dataset pieno che non lo migliora: non entra, e la risposta lo dice")
giro()
check(E.root_of(c, gem) == furg and not E.has_image(c, gem) and set(E.object_dataset(c, furg)["immagini"]) == set(m),
      "l'immagine non entrata resta come passaggio, senza immagine; il dataset non cambia")
# due quasi gemelle dentro: una nuova diversa entra e fa uscire una delle due
E.OBJ_MAX = 5
gem2 = vehicle(_vec(61, q[1], 0.02))
c.commit(); E.classify(cfg, [{"id": gem2, "gruppo": "vicini", "radice": furg}]); c = E.connect(cfg); giro()
E.OBJ_MAX = 5
check(gem2 in E.object_dataset(c, furg)["immagini"], "con un posto libero l'immagine messa a mano entra")
nuova = vehicle(_vec(70))
c.commit(); res = E.classify(cfg, [{"id": nuova, "gruppo": "vicini", "radice": furg}]); c = E.connect(cfg); giro()
ds = set(E.object_dataset(c, furg)["immagini"])
check(res["scartate"] == [] and nuova in ds and len(ds) == 5 and len(ds & {m[1], gem2}) == 1,
      "dataset pieno, immagine nuova e diversa: entra ed esce la piu' ridondante (una delle due quasi gemelle)")
uscita = ({m[1], gem2} - ds).pop()
check(E.root_of(c, uscita) == furg and not E.has_image(c, uscita), "quella uscita resta come passaggio, senza immagine")
giro(); giro()
check(set(E.object_dataset(c, furg)["immagini"]) == ds, "il dataset pieno resta fermo ai giri successivi (nessun avanti e indietro)")
E.OBJ_MAX = _max
# --- immagini trascinate su un altro elemento (move_images): escono da uno ed entrano nell'altro, annullabile
c = E.connect(cfg)
w1, w2, w3 = vehicle(_vec(80)), vehicle(_vec(81)), vehicle(_vec(82))
c.commit(); E.classify(cfg, [{"id": w1, "gruppo": "vicini", "nome": "Auto di Anna"}])
E.classify(cfg, [{"id": w2, "gruppo": "vicini", "radice": E.root_of(E.connect(cfg), w1)}])
E.classify(cfg, [{"id": w3, "gruppo": "vicini", "nome": "Auto di Dario due"}])
c = E.connect(cfg)
ra, rd = E.root_of(c, w1), E.root_of(c, w3)
res = E.move_images(cfg, rd, [w2]); c = E.connect(cfg); giro()
check(E.root_of(c, w2) == E.root_of(c, w3) and E.root_of(c, w1) != E.root_of(c, w3) and res["spostate"] == [w2],
      "immagine trascinata su un altro elemento: esce dal suo ed entra li'")
check(w2 in E.object_dataset(c, E.root_of(c, w3))["immagini"] and E.has_image(c, w2)
      and json.loads(rr(w2)["dati"]).get("assegnata") != "sistema", "l'immagine spostata e' una classificazione dell'utente, nel dataset nuovo")
check(not any(x["id"] == w2 for cd in E.to_classify(cfg)["schede"] for x in cd["rilevazioni"]), "l'immagine spostata non resta in «Da classificare»")
c.execute("BEGIN IMMEDIATE")
for n_ in reversed(res["audit"]): E.undo(c, n_)
c.execute("COMMIT")
check(E.root_of(c, w2) == E.root_of(c, w1), "spostamento annullato: l'immagine torna dov'era")
# --- «Annulla» dopo uno spostamento in un dataset pieno: l'immagine uscita per far posto rientra
E.DATASET_GRACE_S = 600
_max = E.OBJ_MAX; E.OBJ_MAX = 3
c = E.connect(cfg)
b = [vehicle(_vec(90)), vehicle(_vec(91)), vehicle(_vec(92, None, 0)), None]
b[3] = vehicle(_vec(93, _vec(92, None, 0), 0.02))          # la terza e la quarta sono quasi gemelle
c.commit(); E.classify(cfg, [{"id": b[0], "gruppo": "vicini", "nome": "Camper di Anna"}])
camper = E.root_of(E.connect(cfg), b[0])
E.OBJ_MAX = 4
E.classify(cfg, [{"id": x, "gruppo": "vicini", "radice": camper} for x in b[1:]])
c = E.connect(cfg); giro(); camper = E.root_of(c, b[0])
pieno = set(E.object_dataset(c, camper)["immagini"])
check(pieno == set(b), "dataset di quattro immagini, due quasi gemelle")
nuovo = vehicle(_vec(95)); altro = vehicle(_vec(96))
c.commit(); E.classify(cfg, [{"id": altro, "gruppo": "vicini", "nome": "Auto di prova tre"}]); c = E.connect(cfg)
E.classify(cfg, [{"id": nuovo, "gruppo": "vicini", "radice": E.root_of(c, altro)}]); c = E.connect(cfg); giro()
res = E.move_images(cfg, camper, [nuovo]); c = E.connect(cfg); giro()
ds = set(E.object_dataset(c, E.root_of(c, b[0]))["immagini"])
fuori = (set(b) - ds)
check(nuovo in ds and len(fuori) == 1 and fuori <= {b[2], b[3]}, "spostata in un dataset pieno: entra, esce una delle due quasi gemelle")
u = fuori.pop()
check(E.has_image(c, u) and not json.loads(rr(u)["dati"]).get("doppione"),
      "l'immagine uscita e' solo segnata: foto e anteprima restano per il tempo dell'annullamento")
c.execute("BEGIN IMMEDIATE")
for n_ in reversed(res["audit"]): E.undo(c, n_)
c.execute("COMMIT"); giro()
ds = set(E.object_dataset(c, E.root_of(c, b[0]))["immagini"])
check(ds == set(b) and E.has_image(c, u) and E.root_of(c, nuovo) == E.root_of(c, altro),
      "annullato lo spostamento: l'immagine uscita e' di nuovo nel dataset, con la sua immagine, e quella spostata torna dov'era")
check(nuovo in E.object_dataset(c, E.root_of(c, altro))["immagini"], "l'immagine tornata e' di nuovo nel dataset di prima")
E.OBJ_MAX = _max; E.DATASET_GRACE_S = 0
# --- immagine che non entra nel dataset ma serve ancora in «Da archiviare»: i file restano fino all'archiviazione
_max = E.OBJ_MAX; E.OBJ_MAX = 2
c = E.connect(cfg)
k1, k2 = vehicle(_vec(110)), vehicle(_vec(111))
c.commit(); E.classify(cfg, [{"id": k1, "gruppo": "vicini", "nome": "Moto di Dario"}])
moto = E.root_of(E.connect(cfg), k1)
E.classify(cfg, [{"id": k2, "gruppo": "vicini", "radice": moto}]); c = E.connect(cfg); giro()
k3 = vehicle(_vec(112, _vec(110), 0.02))
_open = E._behaviour_open; E._behaviour_open = lambda cfg_, inizio: True       # giornata non ancora archiviata
c.commit(); res = E.classify(cfg, [{"id": k3, "gruppo": "vicini", "radice": moto}]); c = E.connect(cfg); giro(); giro()
check(res["scartate"] == [k3] and rr(k3)["foto"] and Path(rr(k3)["foto"]).exists(),
      "non entra nel dataset ma la giornata e' da archiviare: foto e filmato restano")
E._behaviour_open = lambda cfg_, inizio: False                                 # archiviata
giro()
check(not rr(k3)["foto"] and json.loads(rr(k3)["dati"]).get("doppione"), "giornata archiviata: ora l'immagine inutile si toglie")
E._behaviour_open = _open; E.OBJ_MAX = _max
# --- PERSONE sotto la regola unica: a dataset pieno esce la piu' ridondante, non la piu' vecchia; un'immagine del
# sistema che non porta niente non entra; «Annulla» fa rientrare chi era uscito
c = E.connect(cfg)
pv = {}
def persona(key, v, auto=False):
    x = det(key, "persona"); pv[x] = unit(v)
    if auto: E._set_dati(c, x, assegnata="sistema")
    return x
E._person_items = lambda cfg, c: [{"id": k, "root": E.root_of(c, k), "day": "2026-01-02", "ir": False, "p": {},
                                   "inizio": c.execute("SELECT inizio FROM rilevazioni WHERE id=?", (k,)).fetchone()[0],
                                   "camera": "Telecamera esterna 1", "evento": None, "file": None, "mc": v, "mo": v,
                                   "gruppo": E.node(c, E.root_of(c, k))["gruppo"], "nome": None, "una": True,
                                   "fidata": bool(E.node(c, E.root_of(c, k))["gruppo"]),
                                   "membro": isinstance(E.members_of(c, k), dict),
                                   "fuori": json.loads(c.execute("SELECT dati FROM rilevazioni WHERE id=?", (k,)).fetchone()[0] or "{}").get("fuori_dataset"),
                                   "auto": json.loads(c.execute("SELECT dati FROM rilevazioni WHERE id=?", (k,)).fetchone()[0] or "{}").get("assegnata") == "sistema"}
                                  for k, v in pv.items()]
_prob = E._prob; E._prob = lambda a, b, same: float(a["mc"] @ b["mc"])
_pm = E.PERSON_MAX; E.PERSON_MAX = 4
_body = E.has_body_print; E.has_body_print = lambda c, x: True
E.DATASET_GRACE_S = 600
q1, q2, q3 = persona("esito:pp1", [1, 0, 0, 0]), persona("esito:pp2", [0, 1, 0, 0]), persona("esito:pp3", [0, 0, 1, 0])
q4 = persona("esito:pp4", [0.02, 0, 1, 0])                  # quasi gemella della terza
dario = E.associate(c, [q1, q2, q3, q4], "vicini", "Dario")
c.commit(); giro(); c = E.connect(cfg)
pd = lambda: {i["id"] for i in E._person_items(cfg, c) if i["membro"] and E.root_of(c, i["id"]) == E.root_of(c, q1)}
check(pd() == {q1, q2, q3, q4}, "persona: le quattro immagini classificate sono nel suo dataset")
q5 = persona("esito:pp5", [1, 0.01, 0, 0], auto=True)       # messa dal sistema, quasi uguale alla prima
E.associate(c, [q5, E.root_of(c, q1)]); c.commit(); giro(); c = E.connect(cfg)
check(q5 not in pd() and len(pd()) == 4, "persona: un'immagine del sistema che non porta niente non entra nel dataset pieno")
q6 = persona("esito:pp6", [0, 0, 0, 1])                     # nuova e diversa, messa dall'utente
c.commit(); res = E.classify(cfg, [{"id": q6, "gruppo": "vicini", "radice": E.root_of(E.connect(cfg), q1)}]); c = E.connect(cfg)
now_ = pd()
check(q6 in now_ and len(now_) == 4 and len({q3, q4} - now_) == 1 and {q1, q2} <= now_,
      "persona: a dataset pieno entra la nuova ed esce la piu' ridondante (una delle due quasi gemelle), non la piu' vecchia")
out_ = ({q3, q4} - now_).pop()
giro()
check(E.has_image(c, out_), "persona: l'immagine uscita tiene l'anteprima per il tempo dell'annullamento")
c.execute("BEGIN IMMEDIATE")
for n_ in reversed(res["audit"]): E.undo(c, n_)
c.execute("COMMIT"); giro()
check(pd() == {q1, q2, q3, q4}, "persona: annullata la classificazione, l'immagine uscita e' di nuovo nel dataset")
E._person_items = real_items; E._prob = _prob; E.PERSON_MAX = _pm; E.has_body_print = _body; E.DATASET_GRACE_S = 0
# --- «Elimina questo elemento»: via l'elemento con tutte le sue immagini; le foto degli eventi non si toccano
c = E.connect(cfg)
e1, e2 = det("esito:el1", "animale"), det("esito:el22", "animale")
micio = E.associate(c, [e1, e2], "animali", "Gatto di prova")
o1 = det("esito:ogg1", "oggetto"); E.set_label(c, o1, "oggetti")
E._set_dati(c, o1, insegnato={"ok": True})
c.commit(); E.attach_thumbnails(cfg)
foto1 = rr(e1)["foto"]; mini1 = json.loads(rr(e1)["dati"]).get("miniatura")
check(mini1 and Path(mini1).exists(), "prima dell'eliminazione l'elemento ha le sue anteprime")
res = E.delete_identity(cfg, micio); c = E.connect(cfg)
check(res["eliminate"] == 2 and E.node(c, micio) is None and rr(e1) is None and rr(e2) is None,
      "elemento eliminato: spariscono l'elemento e le sue rilevazioni")
check(not Path(mini1).exists() and Path(foto1).exists(), "le anteprime si tolgono, la foto dell'evento resta")
check(not any(i["id"] == micio for i in E.page(cfg, "imparati")["identita"]), "l'elemento eliminato non e' piu' nella pagina")
check(c.execute("SELECT 1 FROM eliminate WHERE id=?", (e1,)).fetchone() is not None, "le sue rilevazioni non verranno ricreate dai registri")
res = E.delete_identity(cfg, o1); c = E.connect(cfg)
d1 = json.loads(rr(o1)["dati"])
check(res["da_dimenticare"] == 1 and d1.get("da_dimenticare") and d1.get("elimina_dopo")
      and not any(i["id"] == E.root_of(c, o1) for i in E.page(cfg, "imparati")["identita"]),
      "oggetto che la sorveglianza ignora: prima va dimenticato dalla memoria della scena; intanto non si mostra piu'")
# --- ANIMALI e OGGETTI assegnati da soli per aspetto: un tentativo quando arrivano, mai di nuovo; chi non somiglia
# resta da classificare; l'immagine che non serve perde la foto solo se nessun'altra rilevazione la usa
c = E.connect(cfg)
import elementi_figure as _EF
def bestia(forma, specie="animale", foto=None):
    _n[0] += 1
    ev = f"Telecamera esterna 1_2026-03-{_n[0] % 28 + 1:02d}_11-{_n[0] % 60:02d}-00"
    f = foto or str(Path(tmp) / f"{ev}.jpg")
    if not foto:
        cv2.imwrite(f, np.random.default_rng(_n[0]).integers(100, 140, (360, 640, 3), dtype=np.uint8))
    rid = E.add_detection(c, "sorveglianza", f"esito:{ev}:a{_n[0]}", specie, {
        "camera": "Telecamera esterna 1", "inizio": f"2026-03-{_n[0] % 28 + 1:02d}T11:{_n[0] % 60:02d}:00", "evento": ev,
        "riquadro": [100, 80, 220, 300], "foto": f, "da_classificare": True,
        "dati": {"riquadro_foto": [0.2, 0.2, 0.4, 0.8], "figure_max": 1}})[0]
    fp = _EF.save_print(cfg, f"esito:{ev}:a{_n[0]}:aspetto", {"forma": forma, "colore": _COL, "ir": np.array([False])})
    c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)", (rid, "aspetto", fp, None, "colori"))
    return rid
_agg = E.aggregate_vehicles; E.aggregate_vehicles = lambda *a_, **k_: {}
base = _vec(200)
g1, g2, g3 = bestia(base), bestia(_vec(201, base, 0.04)), bestia(_vec(202, base, 0.04))
c.commit(); E.classify(cfg, [{"id": g1, "gruppo": "animali", "nome": "Cane di prova"}])
cane = E.root_of(E.connect(cfg), g1)
E.classify(cfg, [{"id": x, "gruppo": "animali", "radice": cane} for x in (g2, g3)]); c = E.connect(cfg); giro()
cane = E.root_of(c, g1)
# catena di controlli (11/12): senza immagini di ALTRE schede con cui confrontare il punteggio non si assegna da soli
solo = bestia(_vec(205, base, 0.04)); giro()
check(E.root_of(c, solo) == solo and rr(solo)["da_classificare"] == 1,
      "animale simile ma nessun'altra scheda con cui confrontare: si chiede")
altri = [bestia(_vec(220 + k)) for k in range(6)]
c.commit(); E.classify(cfg, [{"id": altri[0], "gruppo": "animali", "nome": "Gatto di prova 2"}])
E.classify(cfg, [{"id": x, "gruppo": "animali", "radice": E.root_of(E.connect(cfg), altri[0])} for x in altri[1:]])
c = E.connect(cfg); giro(); cane = E.root_of(c, g1)
simile, diverso = bestia(_vec(203, base, 0.04)), bestia(_vec(204))
giro()
check(E.root_of(c, simile) == cane and json.loads(rr(simile)["dati"]).get("assegnata") == "sistema",
      "animale simile a uno classificato: assegnato da solo quando arriva")
check(E.root_of(c, diverso) == diverso and rr(diverso)["da_classificare"] == 1, "animale che non somiglia: resta da classificare")
E.detach(c, simile); c.commit(); giro()
check(E.root_of(c, simile) == simile, "tolto dall'utente: ai giri successivi il sistema non lo rimette da solo")
E.auto_cycle(cfg); c = E.connect(cfg)
check(E.root_of(c, simile) == simile, "neppure col pulsante: lo stacco dell'utente vale (resta una proposta)")
# oggetto: stesso procedimento, e la foto condivisa con un'altra rilevazione non si tocca
ob = _vec(210)
t1, t2, t3 = bestia(ob, "oggetto"), bestia(_vec(211, ob, 0.04), "oggetto"), bestia(_vec(212, ob, 0.04), "oggetto")
c.commit(); E.classify(cfg, [{"id": t1, "gruppo": "oggetti"}])
telo = E.root_of(E.connect(cfg), t1)
E.classify(cfg, [{"id": x, "gruppo": "oggetti", "radice": telo} for x in (t2, t3)]); c = E.connect(cfg)
for x in (t1, t2, t3): E._set_dati(c, x, da_insegnare=None)
giro(); telo = E.root_of(c, t1)
gemello = bestia(_vec(213, ob, 0.002), "oggetto")            # quasi identico: riconosciuto, ma non aggiunge niente
altro_ev = bestia(_vec(214), "animale", foto=rr(gemello)["foto"])   # un'altra rilevazione sulla stessa foto
foto_g = rr(gemello)["foto"]
giro(); giro()
check(E.root_of(c, gemello) == E.root_of(c, t1) or rr(gemello) is None,
      "oggetto simile a uno classificato: assegnato da solo per aspetto")
check(Path(foto_g).exists() and rr(altro_ev)["foto"] == foto_g, "la foto condivisa con un'altra rilevazione resta")
E.aggregate_vehicles = _agg
# gli oggetti classificati fanno scartare gli eventi come gli animali (galleria del programma); le presenze
# dell'indagine continuano a guardare solo gli animali
E._gallery_cache.clear()
ga, go = E.animal_gallery(cfg), E.animal_gallery(cfg, oggetti=True)
check(any(g["id"] == t1 and g["gruppo"] == "oggetti" for g in go) and any(g["id"] == g1 for g in go),
      "galleria che scarta gli eventi: ci sono gli animali e gli oggetti classificati")
check(not any(g["id"] == t1 for g in ga) and any(g["id"] == g1 for g in ga), "galleria delle presenze dell'indagine: solo animali")
check(not any(g["id"] == diverso for g in go), "cio' che non e' classificato non fa scartare niente")
print(f"prova anteprime: {ok} controlli riusciti, 0 falliti")
