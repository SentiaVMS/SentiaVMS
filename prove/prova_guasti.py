"""Prova dei messaggi di guasto (guasti.py, decisioni 11 e 16 del 26/11), dell'avviso di prova (prova_avviso.py,
decisione 15) e di telegram.py --verifica (decisione 29), con Telegram e Alexa FINTI: nessuna rete, nessun servizio,
config.json vero mai letto (config e abbinamenti delle chat in una cartella temporanea), orologio finto.

Casi: guasto -> un messaggio; guasto che continua -> nessun altro; rientro -> un messaggio; guasto breve (< 5 min) ->
niente; dopo un rientro un nuovo guasto aspetta la pausa di 30 min; Telegram non configurato -> nessun messaggio (versione 2
delle impostazioni, 2/12: nessun interruttore «Notifiche attive», configurato = sempre acceso);
a) telecamere senza video (due insieme = un messaggio); b) modello non caricato su piu' telecamere = un messaggio;
c) disco (anche recorder.cleanup che restituisce lo stato); 16) inquadratura delle aree con immagini sintetiche
(stessa vista ok, altra vista girata, bianco e nero o buio contro un riferimento a colori: non valutabile, nebbia o
accecamento: non valutabile) e messaggio dopo 5 minuti di controlli; avviso di prova; verifica senza invii.
Uso: .venv/bin/python prove/prova_guasti.py"""
import ast
import base64
import io
import json
import logging
import random
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
logging.basicConfig(level=logging.WARNING, format="%(message)s")
logging.getLogger("sentiavms").setLevel(logging.CRITICAL)

import alexa  # noqa: E402
import guasti  # noqa: E402
import prova_avviso  # noqa: E402
import recorder  # noqa: E402
import telegram  # noqa: E402
import zone  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="prova_guasti_"))
telegram.CHATS = TMP / "telegram_chat.json"
telegram.CHATS.write_text(json.dumps({"prova": "111", "altro": "222"}))
telegram.CONFIG = TMP / "config.json"
prova_avviso.CONFIG = TMP / "config.json"
alexa.CONFIG = TMP / "config.json"
fails: list = []


def check(label, ok, extra=""):
    print(("  OK   " if ok else "  NO   ") + label + (f"  {extra}" if extra else ""))
    if not ok:
        fails.append(label)


SENT: list = []
CALLS: list = []
telegram.send_text = lambda cfg, text, need="comandi": SENT.append((need, text))


def fake_call(token, method, fields=None, files=None, timeout=60):
    CALLS.append((method, dict(fields or {})))
    if method == "getMe":
        return {"ok": True, "result": {"username": "camere_bot"}}
    if method == "sendMessage":
        return {"ok": True, "result": {"message_id": len(CALLS)}}
    if method == "getUpdates":
        return {"ok": True, "result": []}
    return {"ok": False, "description": "metodo non previsto nella prova"}


telegram._call = fake_call
ANNOUNCED: list = []
alexa.announce = lambda cfg, acc, speech, image_url=None: (ANNOUNCED.append((acc.get("nome"), speech, image_url)) or (True, "ok"))
alexa._vm = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("rete vietata nella prova"))

ON = {"versione_impostazioni": 2, "notifiche_telegram": {"bot_token": "FINTO", "utenti": ["@prova"]}}
OFF = {"versione_impostazioni": 2, "notifiche_telegram": {"bot_token": "INSERISCI_CODICE", "utenti": ["@prova"]}}
# una vecchia voce «attiva»: false rimasta nel file non spegne piu' niente (nessun interruttore nella versione 2)
OLD_SWITCH_OFF = {"versione_impostazioni": 2, "notifiche_telegram": {"attiva": False, "bot_token": "FINTO",
                                                                     "utenti": ["@prova"]}}
NO_USERS = {"versione_impostazioni": 2, "notifiche_telegram": {"bot_token": "FINTO", "utenti": []}}


def reset():
    guasti._state.clear()
    guasti._expected.clear()
    SENT.clear()
    CALLS.clear()
    ANNOUNCED.clear()


# --------------------------------------------------------------------------- regole generali
print("Regole generali")
reset()
k = "prova"
r = [guasti.update(ON, k, True, "GUASTO", "RIENTRO", now=t) for t in (0, 100, 299)]
check("guasto di meno di 5 minuti: niente", r == [None, None, None] and not SENT)
check("dopo 5 minuti: un messaggio", guasti.update(ON, k, True, "GUASTO", "RIENTRO", now=301) == "guasto"
      and SENT == [("comandi", "GUASTO")], str(SENT))
for t in (350, 400, 450):
    guasti.update(ON, k, True, "GUASTO", "RIENTRO", now=t)
check("guasto che continua: nessun altro messaggio", len(SENT) == 1)
check("rientro: un messaggio", guasti.update(ON, k, False, "GUASTO", "RIENTRO", now=500) == "rientro"
      and SENT[-1] == ("comandi", "RIENTRO") and len(SENT) == 2)
guasti.update(ON, k, False, "GUASTO", "RIENTRO", now=550)
check("rientro ripetuto: niente", len(SENT) == 2)
for t in (600, 1000, 1500):
    guasti.update(ON, k, True, "GUASTO", "RIENTRO", now=t)
check("nuovo guasto entro 30 min dal precedente messaggio: aspetta", len(SENT) == 2)
guasti.update(ON, k, True, "GUASTO", "RIENTRO", now=301 + guasti.COOLDOWN_S + 1)
check("passata la pausa: un messaggio", len(SENT) == 3 and SENT[-1][1] == "GUASTO")
reset()
guasti.update(ON, k, True, "GUASTO", "RIENTRO", now=0)
guasti.update(ON, k, False, "GUASTO", "RIENTRO", now=200)
check("guasto breve rientrato prima di 5 minuti: nessun messaggio", not SENT)
reset()
for t in (0, 400, 800, 4000):
    guasti.update(OFF, k, True, "GUASTO", "RIENTRO", now=t)
guasti.update(OFF, k, False, "GUASTO", "RIENTRO", now=5000)
check("Telegram non configurato (codice del bot da completare): nessun messaggio (ne' guasto ne' rientro)", not SENT)
reset()
for t in (0, 400):
    guasti.update(NO_USERS, k, True, "GUASTO", "RIENTRO", now=t)
check("Telegram senza destinatari: nessun messaggio", not SENT)
reset()
check("vecchia voce «attiva»: false ignorata: il messaggio di guasto parte",
      guasti.update(OLD_SWITCH_OFF, k, True, "GUASTO", "RIENTRO", min_s=0, now=0) == "guasto" and len(SENT) == 1)
reset()
guasti.update(OFF, k, True, "GUASTO", "RIENTRO", now=0)
guasti.update(OFF, k, True, "GUASTO", "RIENTRO", now=400)
guasti.update(ON, k, True, "GUASTO", "RIENTRO", now=500)
check("Telegram configurato con il guasto ancora in corso: un messaggio", len(SENT) == 1)
reset()
telegram_send = telegram.send_text
telegram.send_text = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("rete giu'"))
check("errore nell'invio: nessuna eccezione a chi chiama",
      guasti.update(ON, k, True, "G", "R", min_s=0, now=0) is None)
telegram.send_text = telegram_send

# --------------------------------------------------------------------------- a) video
print("a) telecamere senza video")
reset()
guasti.expect("Cam A", "Cam A", now=0)
guasti.expect("Cam B", "Cam B", now=0)
guasti.expect("Cam C", "Cam C", now=0)
seen = {"Cam C": 0}
check("mai vista da meno di 5 minuti: niente", not guasti.check_streams(ON, seen, now=290))
for t in range(300, 700, 30):
    seen["Cam C"] = t
    guasti.check_streams(ON, seen, now=t)
check("due telecamere senza video nello stesso controllo: UN messaggio", len(SENT) == 1
      and "«Cam A» e «Cam B»" in SENT[0][1] and "non mandano video" in SENT[0][1], str(SENT))
for t in range(700, 2000, 30):
    seen["Cam C"] = t
    guasti.check_streams(ON, seen, now=t)
check("guasto che continua: nessun altro messaggio", len(SENT) == 1)
seen.update({"Cam A": 2000, "Cam C": 2000})
out = guasti.check_streams(ON, seen, now=2001)
check("rientro di una: un messaggio solo per lei", len(SENT) == 2 and "«Cam A» manda di nuovo il video" in SENT[1][1]
      and "Cam B" not in SENT[1][1], str(out))
guasti.check_streams(ON, seen, now=2030)
check("nessun messaggio in piu' al controllo dopo", len(SENT) == 2)
reset()
guasti.expect("Cam A", "Cam A", now=0)
for t in range(0, 1200, 30):
    guasti.check_streams(OFF, {}, now=t)
check("Telegram non configurato: nessun messaggio", not SENT)
reset()
guasti.expect("Cam A", "Cam A", now=1000)          # lettura partita dopo (riavvio): si conta da li'
check("si conta da quando la lettura e' partita", not guasti.check_streams(ON, {"Cam A": 0}, now=1200))

# --------------------------------------------------------------------------- b) modello
print("b) riconoscimento non caricato")
reset()
guasti.model_failed(ON, "Cam A")
guasti.model_failed(ON, "Cam B")
check("due telecamere senza modello: UN messaggio", len(SENT) == 1 and "non è partito" in SENT[0][1])
reset()
guasti.model_failed(OFF, "Cam A")
check("Telegram non configurato: nessun messaggio", not SENT)

# --------------------------------------------------------------------------- c) disco
print("c) disco sotto la riserva")
reset()
guasti.clock = lambda: CLOCK[0]
CLOCK = [0.0]
low = {"basso": True, "liberi_gb": 3.2, "riserva_gb": 20}
guasti.disk(ON, low)
check("prima pulizia con il disco basso: ancora niente (5 minuti in questo processo)", not SENT)
CLOCK[0] = 600
guasti.disk(ON, low)
check("pulizia dopo 10 minuti, ancora basso: un messaggio", len(SENT) == 1 and "3.2 GB" in SENT[0][1]
      and "20 GB" in SENT[0][1], str(SENT))
CLOCK[0] = 1200
guasti.disk(ON, low)
guasti.disk(ON, None)
check("ancora basso / non valutabile: nessun altro messaggio", len(SENT) == 1)
CLOCK[0] = 1800
guasti.disk(ON, {"basso": False, "liberi_gb": 40.0, "riserva_gb": 20})
check("tornato sopra: un messaggio", len(SENT) == 2 and "sopra la riserva" in SENT[1][1])
guasti.clock = __import__("time").monotonic
reset()
root = TMP / "registrazioni"
root.mkdir()
base = {"cartella_registrazioni": str(root), "_tutte_le_telecamere": []}
st = recorder.cleanup({**base, "spazio_libero_minimo_gb": 10 ** 9}, recording=True)
check("cleanup: riserva impossibile, nessun giorno da cancellare -> basso", bool(st and st["basso"]), str(st))
st = recorder.cleanup({**base, "spazio_libero_minimo_gb": 0}, recording=True)
check("cleanup: spazio sufficiente -> non basso", st is not None and st["basso"] is False, str(st))
check("cleanup: nessuna telecamera in funzione -> non valutabile",
      recorder.cleanup({**base, "spazio_libero_minimo_gb": 10 ** 9}, recording=False) is None)

# --------------------------------------------------------------------------- 16) inquadratura delle aree
print("16) telecamera girata")
from PIL import Image, ImageDraw, ImageEnhance  # noqa: E402


def scene(seed: int) -> Image.Image:
    rnd = random.Random(seed)
    img = Image.new("RGB", (480, 270), (90, 120, 70))
    d = ImageDraw.Draw(img)
    for _ in range(260):
        x, y = rnd.randint(0, 470), rnd.randint(30, 262)
        w, h = rnd.randint(4, 40), rnd.randint(4, 40)
        c = (rnd.randint(0, 255), rnd.randint(0, 255), rnd.randint(0, 255))
        (d.rectangle if rnd.random() < 0.5 else d.ellipse)([x, y, x + w, y + h], fill=c, outline=(0, 0, 0))
    return img


def b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.resize((960, 540)).save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


REF = scene(1)
CAM = {"nome": "Cam est A", "aree": [{"nome": "vista", "riferimenti": [b64(REF)],
                                      "zone": [{"nome": "cortile", "tipo": "dentro",
                                                "punti": [[0.1, 0.5], [0.9, 0.5], [0.9, 0.95], [0.1, 0.95]]}]}]}


def judge(chk, img, t0, skip=False):
    t = t0
    while t < t0 + 30:
        r = chk.update(img, t, skip=skip)
        if r is not None:
            return r, t
        t += 0.2
    return None, t


chk = zone.AreaViewCheck(CAM, "Cam est A")
check("riferimento a colori letto", chk.enabled and chk.refs and chk.refs[0][1] is False)
check("senza aree «dentro»: nessun controllo",
      not zone.AreaViewCheck({"aree": [{**CAM["aree"][0], "zone": [{**CAM["aree"][0]["zone"][0], "tipo": "fuori"}]}]},
                             "x").enabled)
r, t = judge(chk, REF, 0.0)
check("stessa vista: ok", r == "ok", str(r))
r, t = judge(chk, scene(2), t + chk.check_s)
check("altra vista, stessa luce: girata", r == "girata", str(r))
r, t = judge(chk, ImageEnhance.Color(REF).enhance(0.0), t + chk.check_s)
check("bianco e nero (infrarosso) contro un riferimento a colori: non valutabile", r == "non_valutabile", str(r))
r, t = judge(chk, ImageEnhance.Brightness(REF).enhance(0.3), t + chk.check_s)
check("molto piu' buio del riferimento: non valutabile", r == "non_valutabile", str(r))
r, t = judge(chk, scene(2), t + chk.check_s, skip=True)
check("nebbia o accecamento in corso: non valutabile", r == "non_valutabile", str(r))
gray_ref = {"nome": "x", "aree": [{**CAM["aree"][0], "riferimenti": [b64(ImageEnhance.Color(REF).enhance(0.0))]}]}
c2 = zone.AreaViewCheck(gray_ref, "x")
r, _ = judge(c2, ImageEnhance.Color(REF).enhance(0.0), 0.0)
check("riferimento di notte, immagine di notte: ok", r == "ok", str(r))
r, _ = judge(c2, REF, 100.0)
check("riferimento di notte, immagine di giorno: non valutabile", r == "non_valutabile", str(r))

reset()
for i in range(5):
    guasti.areas(ON, "Cam est A", "girata", now=i * 60)
check("girata da 4 minuti: niente", not SENT)
guasti.areas(ON, "Cam est A", "girata", now=300)
check("girata da 5 minuti: un messaggio", len(SENT) == 1 and "non corrispondono più" in SENT[0][1])
for i in range(6, 20):
    guasti.areas(ON, "Cam est A", "girata", now=i * 60)
guasti.areas(ON, "Cam est A", "non_valutabile", now=1260)
check("girata che continua / non valutabile: nessun altro messaggio", len(SENT) == 1)
guasti.areas(ON, "Cam est A", "ok", now=1320)
check("di nuovo in posizione: un messaggio", len(SENT) == 2 and "corrisponde di nuovo" in SENT[1][1])
reset()
for i, res in enumerate(["girata", "girata", "non_valutabile", "girata", "girata", "girata", "girata", "girata"]):
    guasti.areas(ON, "Cam est A", res, now=i * 60)
check("un controllo non valutabile azzera la durata (tramonto, nebbia)", not SENT)
reset()
for t in (0, 600, 1200):                      # analisi solo su evento: controlli molto distanti
    guasti.areas(ON, "Cam est A", "girata", now=t)
check("controlli distanti piu' di 3 minuti: durata non provata, niente", not SENT)
reset()
for i in range(10):
    guasti.areas(OFF, "Cam est A", "girata", now=i * 60)
check("Telegram non configurato: nessun messaggio", not SENT)

# --------------------------------------------------------------------------- 15) avviso di prova
print("15) avviso di prova")
src = (HERE.parent / "prova_avviso.py").read_text()
mods = {a.name.split(".")[0] for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.Import, ast.ImportFrom))
        for a in n.names} | {n.module for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) and n.module}
check("non importa allarme, automazioni, luci", not mods & {"alarm", "azioni_tuya", "presenza", "shelly", "tinytuya"},
      str(mods))
CFG15 = {"versione_impostazioni": 2, "notifiche_telegram": {"bot_token": "FINTO", "utenti": [
    "@prova", {"utente": "@altro", "telecamere": ["Cam interna"]}]},
    "notifiche_alexa": {"account": [{"nome": "Casa", "token": "T", "dispositivi": [{"id": "e1"}],
                                                       "cloudflare_r2": {"account_id": "a", "access_key_id": "b",
                                                                         "secret_access_key": "c", "bucket": "d"}}]},
    "allarme_tuya": {"device_id": "x", "local_key": "y", "ip": "1.2.3.4"},
    "telecamere": [
        {"nome": "Cam est A", "url": "rtsp://x", "attiva": True,
         "notifiche": {"estraneo": {"attivo": True, "telegram": True, "alexa": True, "allarme": True,
                                    "automazioni": True}}},
        {"nome": "Cam est B", "url": "rtsp://y", "attiva": True,
         "notifiche": {"estraneo": {"attivo": True, "telegram": False, "alexa": False, "allarme": True,
                                    "automazioni": True}}},
        {"nome": "Cam est C", "url": "rtsp://z", "attiva": True,
         "notifiche": {"estraneo": {"attivo": False, "telegram": True, "alexa": True}}}]}
(TMP / "config.json").write_text(json.dumps(CFG15))
reset()
out = prova_avviso.run("Cam est A")
msgs = [f for m, f in CALLS if m == "sendMessage"]
check("Telegram: inviato solo a chi vede la telecamera", out["righe"][0] == "Telegram: inviato a 1 persona"
      and [m["chat_id"] for m in msgs] == ["111"], str(out))
check("il messaggio inizia con «PROVA» e dice che e' una prova", msgs and msgs[0]["text"].startswith("PROVA")
      and "prova" in msgs[0]["text"][6:])
check("Alexa: annuncio solo a voce, inizia con «Prova»", out["righe"][1] == "Alexa: annuncio inviato (Casa)"
      and len(ANNOUNCED) == 1 and ANNOUNCED[0][1].startswith("Prova") and ANNOUNCED[0][2] is None, str(ANNOUNCED))
check("esito ok", out["ok"] is True)
reset()
out = prova_avviso.run("Cam est B")
check("canali non scelti: «non scelto», nessun invio", out["righe"] == ["Telegram: non scelto", "Alexa: non scelto"]
      and not CALLS and not ANNOUNCED and out["ok"] is False, str(out))
reset()
out = prova_avviso.run("Cam est C")
check("evento spento sulla telecamera: i canali spuntati non contano («non scelto»)",
      out["righe"] == ["Telegram: non scelto", "Alexa: non scelto"] and not CALLS and not ANNOUNCED and out["ok"] is False,
      str(out))
reset()
(TMP / "config.json").write_text(json.dumps({k: v for k, v in CFG15.items() if k != "versione_impostazioni"}))
out = prova_avviso.run("Cam est A")
check("config non convertito: «non scelto», nessun invio", out["righe"] == ["Telegram: non scelto", "Alexa: non scelto"]
      and not CALLS and not ANNOUNCED and out["ok"] is False, str(out))
reset()
cfg_off = json.loads(json.dumps(CFG15))
cfg_off["notifiche_telegram"]["bot_token"] = "INSERISCI_CODICE"
cfg_off["notifiche_alexa"]["account"][0]["token"] = ""
(TMP / "config.json").write_text(json.dumps(cfg_off))
out = prova_avviso.run("Cam est A")
check("canali non configurati: il motivo, nessun invio", out["righe"][0].startswith("Telegram: le notifiche Telegram sono spente")
      and out["righe"][1].startswith("Alexa: gli annunci Alexa sono spenti") and not CALLS and not ANNOUNCED, str(out))
(TMP / "config.json").write_text(json.dumps(CFG15))
out = prova_avviso.run("Cam che non esiste")
check("telecamera non trovata: esito leggibile", out["ok"] is False and "non trovata" in out["righe"][0])
import contextlib  # noqa: E402
buf = io.StringIO()
sys.argv = ["prova_avviso.py", "Cam est A"]
with contextlib.redirect_stdout(buf):
    code = prova_avviso.main()
lines = buf.getvalue().strip().splitlines()
check("main: una sola riga JSON, uscita 0", code == 0 and len(lines) == 1 and "righe" in json.loads(lines[0]))

# --------------------------------------------------------------------------- 29) verifica
print("29) telegram.py --verifica")
reset()
(TMP / "config.json").write_text(json.dumps({"notifiche_telegram": {"bot_token": "FINTO",
                                                                    "utenti": ["@prova", "@nuovo"]}}))
v = telegram._verify()
check("bot e destinatari", v["bot"] == "@camere_bot" and v["righe"] == [
    "@prova: collegato", "@nuovo: non collegato, deve aprire il bot e premere Avvia"] and v["ok"] is False
      and v["errore"] is None, str(v))
check("nessun messaggio inviato", not any(m == "sendMessage" for m, _ in CALLS), str(CALLS))
(TMP / "config.json").write_text(json.dumps({"notifiche_telegram": {"bot_token": "INSERISCI", "utenti": []}}))
v = telegram._verify()
check("senza codice del bot: errore leggibile", v["ok"] is False and v["bot"] is None and "codice del bot" in v["errore"])

# --------------------------------------------------------------------------- 30) telecamera ferma con pochi punti
print("30) zone.steady: telecamera al suo posto anche con pochi punti in comune (sole di meta' mattina)")
base = {"ok": False, "concordi": 14, "scala": 0.997, "dx": 0.001, "dy": 0.002, "zone_punti": 4}
check("identita' con 14 punti sparsi: al suo posto", zone.steady(base))
check("vista diversa (7 punti, scala 1,11): girata", not zone.steady(dict(base, concordi=7, scala=1.112, dx=0.16)))
check("spostata del 5%: girata", not zone.steady(dict(base, dx=0.05)))
check("punti in una sola parte (scritta sovraimpressa): girata", not zone.steady(dict(base, zone_punti=1)))
check("nessuna trasformazione: girata", not zone.steady({"ok": False, "abbinati": 12, "concordi": 0}))

shutil.rmtree(TMP, ignore_errors=True)
print()
print("TUTTO OK" if not fails else f"{len(fails)} PROVE FALLITE: {fails}")
sys.exit(1 if fails else 0)
