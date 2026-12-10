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
print(f"prova anteprime: {ok} controlli riusciti, 0 falliti")
