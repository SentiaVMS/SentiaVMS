"""Prova dell'instradamento degli eventi che notificano (events.Notifier / events.Estraneo, 26/11) con canali FINTI:
Telegram, Alexa, centrale, automazioni e luci sostituiti da registratori (monkeypatch), nessuna rete, registro degli eventi
in una cartella temporanea. Nessun servizio, nessun modello.

Impostazioni versione 2 (2/12): evento, pausa e canali si scelgono SOLO sulla telecamera (camera["notifiche"]).
Casi: estraneo dentro l'area e non familiare -> tutti i canali scelti; familiare riconosciuto 0,95 -> niente; incerto ->
parte; vicino riconosciuto -> parte; fuori dall'area o senza aree -> niente; evento spento sulla telecamera -> niente
(riga con attivo false); pausa della telecamera; canali per camera; vecchie voci della camera ignorate; config non
convertito -> niente parte; conversione (migrate_config: tutto spento, voci vecchie tolte, idempotente); piedi entrati
dopo la conferma; conferma ereditata alla chiusura; figura nuova dopo un familiare; oggetto fermo; arresto del servizio;
accecamento (foto, riga inizio/fine, rientro su Telegram); testi veri di allarme e automazioni con l'evento.
Uso: .venv/bin/python prove/prova_notifiche.py"""
import json
import logging
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
logging.basicConfig(level=logging.WARNING, format="%(message)s")
logging.getLogger("sentiavms").setLevel(logging.ERROR)

import alarm  # noqa: E402
import alexa  # noqa: E402
import azioni_tuya  # noqa: E402
import events as E  # noqa: E402
import notifiche  # noqa: E402
import presenza  # noqa: E402
import registro_eventi  # noqa: E402
import telegram  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="prova_notifiche_"))
CALLS: list = []
fails: list = []


def check(label, ok, extra=""):
    print(("  OK   " if ok else "  NO   ") + label + (f"  {extra}" if extra else ""))
    if not ok:
        fails.append(label)


# --------------------------------------------------------------------------- canali finti (MAI rete)
telegram.configured = lambda cfg: isinstance(cfg.get("notifiche_telegram"), dict)    # versione 2: nessun interruttore
telegram.notify_photo = lambda cfg, p, cap, camera=None, skip_need=None: CALLS.append(("tg_foto", camera, cap, Path(p).exists()))
telegram.notify_video = lambda cfg, p, cap, camera=None, skip_need=None: CALLS.append(("tg_video", camera, cap))
telegram.send_async = lambda cfg, method, fields, files=None, what="", need="comandi", camera=None, skip_need=None: \
    CALLS.append(("tg_msg", camera, fields.get("text")))
telegram.send_text = lambda cfg, text, need="comandi": CALLS.append(("tg_testo", need, text))
telegram._send_all = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("rete vietata nella prova"))
telegram.resolve = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("rete vietata nella prova"))
ASKED: list = []


def fake_ask(cfg, text, buttons, handler, ttl=900, photo=None, need=None, **k):
    ASKED.append(text)
    tok = f"t{len(ASKED)}"
    if any(b[1] == "ignora" for b in buttons):
        threading.Timer(0.05, lambda: handler("ignora", "@prova")).start()
    return tok


telegram.ask = fake_ask
telegram.delivered = lambda tok: True
telegram.hold = lambda tok: None
telegram.close_ask = lambda tok, text: CALLS.append(("tg_chiusa", None, text))
alexa.ready = lambda cfg: True
alexa.live = lambda cfg: cfg
alexa._send_account = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("rete vietata nella prova"))
alexa.notify = lambda cfg, cam, when, photo, speech=None, kind="persona": CALLS.append(("alexa", cam, speech, kind))


class FakeAlarm:
    def ready(self):
        return True

    def person(self, cam, when, what=None):
        CALLS.append(("allarme", cam, what))


class FakeActions:
    def ready(self):
        return True

    def person(self, cam, when, what=None):
        CALLS.append(("automazioni", cam, what))

    def seen(self):
        CALLS.append(("automazioni_seen", None, None))


class FakePresence:
    def person(self, cam, when, what=None):
        CALLS.append(("luci", cam, what))


alarm.get = lambda cfg: FakeAlarm()
azioni_tuya.get = lambda cfg: FakeActions()
presenza.get = lambda: FakePresence()


def kinds(calls=None):
    return sorted({c[0] for c in (CALLS if calls is None else calls)})


# --------------------------------------------------------------------------- oggetti finti dell'evento
class Clip:
    def __init__(self, name="Cam prova_2026-11-26_21-14-05"):
        d = TMP / "Cam prova" / "2026" / "11" / "26" / "EVENTS"
        d.mkdir(parents=True, exist_ok=True)
        self.base = d / name
        self.base.with_suffix(".jpg").write_bytes(b"\xff\xd8finta\xff\xd9")
        self.photo_updates = 0

    def use_confirmed_frame(self, vote, final=False):
        self.photo_updates += 1

    def fixed_object(self, cap):
        return False


class Vote:
    def __init__(self, confirmed=True):
        self.confirmed_after = 2.0 if confirmed else None
        self.late_fail = None


AREA = {"aree": [{"nome": "vista 1", "riferimenti": [], "zone": [
    {"nome": "cortile", "tipo": "dentro", "punti": [[0.5, 0.5], [1.0, 0.5], [1.0, 1.0], [0.5, 1.0]]},
    {"nome": "strada", "tipo": "fuori", "punti": [[0.0, 0.5], [0.5, 0.5], [0.5, 1.0], [0.0, 1.0]]}]}]}
ALL = {ch: True for ch in notifiche.CHANNELS}
NONE = {ch: False for ch in notifiche.CHANNELS}
IN_BOX = (1400.0, 500.0, 1500.0, 900.0)       # piedi (0,76; 0,83): nel cortile
OUT_BOX = (300.0, 500.0, 400.0, 900.0)        # piedi (0,18; 0,83): sulla strada (area «fuori»)


def config(version=2):
    """Config generale (versione 2): nessun interruttore degli eventi o dei canali, solo l'accesso ai servizi."""
    cfg = {"cartella_registrazioni": str(TMP), "notifiche_telegram": {}}
    if version is not None:
        cfg["versione_impostazioni"] = version
    return cfg


def camera(name="Cam prova", channels=None, areas=True, pause=2.0, active=True, acc_active=True, **old):
    """channels = {evento: {canale: bool}}; attivo e pausa dell'evento sono sulla telecamera (versione 2)."""
    cam = {"nome": name, **old}
    if channels is not None:
        cam["notifiche"] = {
            "estraneo": {"attivo": active, "pausa_minuti": pause, **channels.get("estraneo", NONE)},
            "accecamento": {"attivo": acc_active, "pausa_minuti": 10, **channels.get("accecamento", NONE)}}
    if areas:
        cam.update(json.loads(json.dumps(AREA)))
    return cam


def scenario(cfg, cam, box=IN_BOX, known=False, esito="non familiare", vote=None, stop=False, close=False,
             verdict="PERSONA", still=False, clip=None):
    """Un evento della camera fino alla decisione; restituisce (scattato, chiamate, clip)."""
    CALLS.clear()
    ev = threading.Event()
    if stop:
        ev.set()
    n = E.Notifier(cfg, cam, cam["nome"], TMP, ev)
    est = E.Estraneo(cfg, cam, cam["nome"], n, still=lambda c: still)
    clip = clip or Clip()
    vote = vote if vote is not None else Vote()
    est.feet(clip, [(0.9, box)])
    clip.known_done = vote.confirmed_after is not None
    clip.known = known
    clip.known_info = {"tipo": "categoria", "codice": "fam" if known else "vic", "probabilita": 0.95, "sostegno": 3,
                       "esito_estraneo": esito}
    fired = est.check(clip, vote, at_close=close, verdict=verdict)
    return fired, list(CALLS), clip


def rows(kind):
    return registro_eventi.read(config(), kinds=(kind,))


# --------------------------------------------------------------------------- 1) decisione del familiare
print("1) riconoscimento: chi esclude")
check("familiare 0,95 con 3 passaggi simili -> escluso", E.judge_familiar({"probabilita": 0.95, "sostegno": 3}, "fam", 0.9, 2, None) == (True, "familiare"))
check("«Sono io» (io) 0,95 -> escluso", E.judge_familiar({"probabilita": 0.95, "sostegno": 3}, "io", 0.9, 2, None)[0])
check("familiare 0,70 -> incerto, parte", E.judge_familiar({"probabilita": 0.70, "sostegno": 3}, "fam", 0.9, 2, None) == (False, "incerto"))
check("familiare 0,95 con 1 passaggio simile -> incerto", E.judge_familiar({"probabilita": 0.95, "sostegno": 1}, "fam", 0.9, 2, None) == (False, "incerto"))
check("familiare 0,95 col buio -> incerto", E.judge_familiar({"probabilita": 0.95, "sostegno": 3}, "fam", 0.9, 2, "col buio") == (False, "incerto"))
check("vicino 0,95 -> non familiare, parte", E.judge_familiar({"probabilita": 0.95, "sostegno": 3}, "vic", 0.9, 2, None) == (False, "non familiare"))
check("nessun confronto -> incerto", E.judge_familiar(None, None, 0.9, 2, None) == (False, "incerto"))
check("gruppo della categoria letto dal risultato", E.familiar_chi({}, {"tipo": "categoria", "codice": "fam"}) == "fam")

# --------------------------------------------------------------------------- 2) estraneo
print("2) estraneo")
fired, calls, clip = scenario(config(), camera(pause=0, channels={"estraneo": ALL, "accecamento": NONE}))
check("dentro l'area, non familiare: tutti i canali scelti", fired and kinds(calls) == ["alexa", "allarme", "automazioni", "luci", "tg_foto"], kinds(calls))
cap = next((c[2] for c in calls if c[0] == "tg_foto"), "")
check("didascalia Telegram dell'estraneo", cap.startswith("⚠️ Estraneo nella proprietà · Cam prova · 21:14"), cap)
check("allarme con il testo dell'evento", any(c[0] == "allarme" and "Estraneo" in (c[2] or "") for c in calls))
check("foto aggiornata con la vista migliore prima dell'invio", clip.photo_updates >= 1)
check("frase Alexa dell'estraneo", any(c[0] == "alexa" and c[3] == "estraneo" and "estraneo" in c[2] for c in calls))
r = rows("estraneo")[-1]
check("riga «estraneo» completa", r["evento"] == clip.base.name and r["area"] == "cortile" and r["piedi"] == [0.7552, 0.8333]
      and r["riconoscimento"]["esito"] == "non familiare" and r["canali"]["telegram"] and r["conferma"] == "propria"
      and r["attivo"] and not r["pausa"], json.dumps(r, ensure_ascii=False)[:300])
mp4 = clip.base.with_suffix(".mp4")
mp4.write_bytes(b"x")
CALLS.clear()
sent_video = E.Notifier(config(), camera(), "Cam prova").estraneo_video(clip, mp4, 30)
check("spezzone alla chiusura per l'estraneo", sent_video and CALLS and CALLS[-1][0] == "tg_video"
      and CALLS[-1][2].startswith("⚠️ Estraneo nella proprietà · Cam prova · 21:14 – spezzone di 30 s"), CALLS[-1:])

fired, calls, _ = scenario(config(), camera(pause=0, channels={"estraneo": ALL, "accecamento": NONE}), known=True,
                           esito="familiare")
check("familiare riconosciuto 0,95: niente su nessun canale", not fired and not calls, kinds(calls))
fired, calls, _ = scenario(config(), camera(pause=0, channels={"estraneo": ALL, "accecamento": NONE}), esito="incerto")
check("incerto: parte", fired and "tg_foto" in kinds(calls))
fired, calls, _ = scenario(config(), camera(pause=0, channels={"estraneo": ALL, "accecamento": NONE}), box=OUT_BOX)
check("fuori dall'area (anche se in un'area «fuori»): niente", not fired and not calls)
fired, calls, _ = scenario(config(), camera(pause=0, channels={"estraneo": ALL, "accecamento": NONE}, areas=False))
check("senza aree disegnate: niente", not fired and not calls)
n_before = len(rows("estraneo"))
fired, calls, _ = scenario(config(), camera(pause=0, active=False, channels={"estraneo": ALL, "accecamento": NONE}))
check("evento spento sulla telecamera (canali scelti): niente inviato", not any(c[0] != "automazioni_seen" for c in calls), kinds(calls))
r = rows("estraneo")[-1]
check("... ma riga nel registro con attivo false", len(rows("estraneo")) == n_before + 1 and r["attivo"] is False)
fired, calls, _ = scenario(config(), camera(pause=0, channels={"estraneo": ALL, "accecamento": NONE}), still=True)
check("oggetto fermo (filtro oggetto fisso): niente", not fired and not calls)
fired, calls, _ = scenario(config(), camera(pause=0, channels={"estraneo": ALL, "accecamento": NONE}), stop=True)
check("servizio in arresto: foto e annuncio si', allarme e automazioni no", kinds(calls) == ["alexa", "tg_foto"], kinds(calls))

# pausa
E._NOTIFY_LAST.clear()
cfgp, camp = config(), camera(pause=2, channels={"estraneo": ALL, "accecamento": NONE})
f1, c1, _ = scenario(cfgp, camp)
f2, c2, _ = scenario(cfgp, camp)
r = rows("estraneo")[-1]
check("pausa: il secondo estraneo entro 2 minuti non invia", "tg_foto" in kinds(c1) and kinds(c2) == ["automazioni_seen"], kinds(c2))
check("pausa: riga con pausa true e canali vuoti", r["pausa"] is True and not any(r["canali"].values()) and r["pausa_restante_s"] > 100)
f3, c3, _ = scenario(cfgp, camera(name="Cam altra", pause=2, channels={"estraneo": ALL, "accecamento": NONE}))
check("pausa per camera: un'altra camera invia", "tg_foto" in kinds(c3))
E._NOTIFY_LAST[("Cam prova", "estraneo")] -= 121
f4, c4, _ = scenario(cfgp, camp)
check("dopo la pausa: invia di nuovo", "tg_foto" in kinds(c4))

# canali per camera e ripiego
E._NOTIFY_LAST.clear()
fired, calls, _ = scenario(config(), camera(pause=0, channels={"estraneo": {**NONE, "telegram": True}, "accecamento": NONE}))
check("solo Telegram scelto: solo la foto", kinds(calls) == ["tg_foto"], kinds(calls))
fired, calls, _ = scenario(config(), camera(pause=0, channels={"estraneo": {**NONE, "allarme": True, "alexa": True},
                                                             "accecamento": NONE}))
check("allarme e Alexa scelti: niente Telegram", kinds(calls) == ["alexa", "allarme"], kinds(calls))
old = camera(notifica_telegram=True, notifica_alexa=True, allarme_intrusione=True, azioni_tuya=True)
fired, calls, _ = scenario(config(), old)
check("vecchie voci della camera (notifica_telegram, allarme_intrusione...) ignorate: niente", not calls, kinds(calls))
check("vecchie voci: nessun canale scelto per nessun evento",
      notifiche.cam_channels(old, config()) == {ev: NONE for ev in notifiche.EVENTS})
cam_off = camera(pause=0, active=False, acc_active=False, channels={"estraneo": ALL, "accecamento": ALL})
check("evento spento: i canali scelti non contano (cam_channels, wants)",
      notifiche.cam_channels(cam_off, config()) == {ev: NONE for ev in notifiche.EVENTS}
      and not notifiche.wants(config(), cam_off, "estraneo", "telegram"))
cam_on = camera(pause=0, channels={"estraneo": {**NONE, "alexa": True}, "accecamento": NONE})
check("evento attivo: solo i canali scelti (wants)", notifiche.wants(config(), cam_on, "estraneo", "alexa")
      and not notifiche.wants(config(), cam_on, "estraneo", "telegram")
      and not notifiche.wants(config(), cam_on, "accecamento", "alexa"))
check("evento attivo senza canali: si riconosce, non invia", notifiche.enabled(config(), "estraneo",
      camera(pause=0, channels={"estraneo": NONE, "accecamento": NONE})))
check("accecamento: rilevamento = evento attivo sulla telecamera (protection)",
      notifiche.protection(camera(channels={"accecamento": NONE}), config())["accecamento"]["attivo"]
      and not notifiche.protection(camera(acc_active=False, channels={"accecamento": NONE}), config())["accecamento"]["attivo"]
      and not notifiche.protection({"nome": "x", "protezione": {"accecamento": {"attivo": True}}}, config())["accecamento"]["attivo"])
check("pausa letta dalla telecamera", notifiche.event_settings(config(), "estraneo", camera(pause=7, channels={}))["pausa_minuti"] == 7)

# config non convertito (versione_impostazioni assente o 1): NESSUN evento parte, anche con tutto acceso sulla camera
print("2b) config non convertito")
for ver, what in ((None, "senza versione"), (1, "versione 1")):
    E._NOTIFY_LAST.clear()
    cfg_old = config(version=ver)
    cam_all = camera(pause=0, channels={"estraneo": ALL, "accecamento": ALL})
    check(f"{what}: converted falso, eventi spenti", not notifiche.converted(cfg_old)
          and not notifiche.enabled(cfg_old, "estraneo", cam_all) and not notifiche.enabled(cfg_old, "accecamento", cam_all)
          and not notifiche.protection(cam_all, cfg_old)["accecamento"]["attivo"])
    fired, calls, _ = scenario(cfg_old, cam_all)
    r = rows("estraneo")[-1]
    check(f"{what}: estraneo dentro l'area, tutti i canali scelti -> niente inviato, riga attivo false",
          not any(c[0] != "automazioni_seen" for c in calls) and r["attivo"] is False and not any(r["canali"].values()),
          kinds(calls))
check("versione non numerica: non convertito", not notifiche.converted({"versione_impostazioni": "due"}))
check("versione 2: convertito", notifiche.converted({"versione_impostazioni": 2}))

# conversione alla versione 2 (installazione): partenza pulita, tutto spento
print("2c) conversione (migrate_config)")
v1 = {"eventi": {"secondi_prima_rilevamento": 5, "notifiche": {"estraneo": {"attivo": True, "pausa_minuti": 4},
                                                              "accecamento": {"attivo": True, "pausa_minuti": 15}}},
      "notifiche_telegram": {"attiva": True, "bot_token": "x"}, "notifiche_alexa": {"attiva": True, "account": []},
      "allarme_tuya": {"attivo": True, "ip": "1.2.3.4"}, "azioni_tuya": {"attivo": True, "azioni": []},
      "simulazione_presenza": {"attiva": True, "avvisi_telegram": True},
      "programmazioni": [{"id": "p1", "nome": "Notte", "telecamere": ["Cam A"], "servizi": {"telegram": True}}],
      "telecamere": [
          {"nome": "Cam A", "attiva": True, "notifica_telegram": True, "notifica_alexa": True, "allarme_intrusione": True,
           "azioni_tuya": True, "riconoscimento_persone": True, "riconoscimento_veicoli": True,
           "notifiche": {"estraneo": {"telegram": True, "alexa": True}},
           "protezione": {"accecamento": {"attivo": True, "sensibilita": 0.7}, "hlc": {"attivo": True, "intensita": 0.4}}},
          {"nome": "Cam B", "attiva": False}, "non una camera"]}
changed = notifiche.migrate_config(v1)
ca, cb = v1["telecamere"][0], v1["telecamere"][1]
check("conversione: cambiato e versione 2", changed and v1["versione_impostazioni"] == 2 and notifiche.converted(v1))
check("conversione: eventi e canali spenti su tutte le telecamere (anche se prima accesi)",
      all(c["notifiche"][ev] == {"attivo": False, "pausa_minuti": c["notifiche"][ev]["pausa_minuti"], **NONE}
          for c in (ca, cb) for ev in notifiche.EVENTS), json.dumps(ca["notifiche"]))
check("conversione: pause riprese dalla vecchia pagina degli eventi",
      ca["notifiche"]["estraneo"]["pausa_minuti"] == 4 and cb["notifiche"]["accecamento"]["pausa_minuti"] == 15)
check("conversione: vecchie voci della camera tolte", not any(k in ca for k in (
    "notifica_telegram", "notifica_alexa", "allarme_intrusione", "azioni_tuya", "riconoscimento_persone",
    "riconoscimento_veicoli")))
check("conversione: protezione senza «attivo» dell'accecamento, sensibilita' e HLC tenute",
      ca["protezione"] == {"accecamento": {"sensibilita": 0.7}, "hlc": {"attivo": True, "intensita": 0.4}})
check("conversione: interruttori generali tolti", "notifiche" not in v1["eventi"] and v1["eventi"]["secondi_prima_rilevamento"] == 5
      and "attiva" not in v1["notifiche_telegram"] and v1["notifiche_telegram"]["bot_token"] == "x"
      and "attiva" not in v1["notifiche_alexa"] and "attivo" not in v1["allarme_tuya"]
      and "attivo" not in v1["azioni_tuya"] and "avvisi_telegram" not in v1["simulazione_presenza"]
      and v1["simulazione_presenza"]["attiva"] is True)
check("conversione: programmazioni senza «servizi»", "servizi" not in v1["programmazioni"][0]
      and v1["programmazioni"][0]["telecamere"] == ["Cam A"])
check("conversione: elementi non camera lasciati com'erano", v1["telecamere"][2] == "non una camera")
check("conversione: dopo, nessun evento attivo", not any(notifiche.enabled(v1, ev, c) for c in (ca, cb)
                                                          for ev in notifiche.EVENTS))
snap = json.dumps(v1, sort_keys=True)
check("conversione idempotente: la seconda volta non cambia niente",
      notifiche.migrate_config(v1) is False and json.dumps(v1, sort_keys=True) == snap)
v2 = {"versione_impostazioni": 2, "telecamere": [{"nome": "Cam C", "notifiche": {"estraneo": {"attivo": True, "telegram": True}}}]}
snap = json.dumps(v2, sort_keys=True)
check("config gia' in versione 2: lasciato com'e' (scelte dell'utente intatte)",
      notifiche.migrate_config(v2) is False and json.dumps(v2, sort_keys=True) == snap)
# --migra sul file: copia .bak, 600, idempotente
import os  # noqa: E402
import subprocess  # noqa: E402
fcfg = TMP / "config_migra.json"
fcfg.write_text(json.dumps({"eventi": {"notifiche": {"estraneo": {"attivo": True}}},
                            "telecamere": [{"nome": "Cam A", "notifica_telegram": True}]}, indent=2))
out1 = subprocess.run([sys.executable, str(HERE.parent / "notifiche.py"), "--migra", str(fcfg)], capture_output=True, text=True)
out2 = subprocess.run([sys.executable, str(HERE.parent / "notifiche.py"), "--migra", str(fcfg)], capture_output=True, text=True)
newf = json.loads(fcfg.read_text())
check("--migra: convertito, copia .bak col vecchio, file 600",
      json.loads(out1.stdout).get("convertito") is True and newf["versione_impostazioni"] == 2
      and "notifica_telegram" not in newf["telecamere"][0]
      and "notifiche" in json.loads((TMP / "config_migra.json.bak").read_text())["eventi"]
      and (os.stat(fcfg).st_mode & 0o777) == 0o600, (out1.stdout + out1.stderr).strip())
check("--migra la seconda volta: niente da convertire", json.loads(out2.stdout).get("convertito") is False, out2.stdout.strip())

# tempi della decisione
print("3) tempi della decisione")
cfg0, cam0 = config(), camera(pause=0, channels={"estraneo": ALL, "accecamento": NONE})
CALLS.clear()
n = E.Notifier(cfg0, cam0, "Cam prova", TMP)
est = E.Estraneo(cfg0, cam0, "Cam prova", n)
clip, vote = Clip("Cam prova_2026-11-26_22-00-00"), Vote()
est.feet(clip, [(0.9, OUT_BOX)])
clip.known_done, clip.known = True, False
check("confermato ma piedi ancora fuori: non scatta", not est.check(clip, vote) and not CALLS)
est.feet(clip, [(0.9, OUT_BOX), (0.8, IN_BOX)])
check("piedi entrati DOPO la conferma: scatta (in un thread)", est.check(clip, vote, background=True))
clip.est_thread.join(5)
check("... e invia", "tg_foto" in kinds())
check("una sola volta per evento", not est.check(clip, vote) and not est.check(clip, vote, at_close=True, verdict="PERSONA"))
CALLS.clear()
clip, vote = Clip("Cam prova_2026-11-26_22-01-00"), Vote(confirmed=False)
est.feet(clip, [(0.9, IN_BOX)])
check("dentro ma non confermata (evento aperto): non scatta", not est.check(clip, vote))
check("conferma ereditata alla chiusura: scatta", est.check(clip, vote, at_close=True, verdict="PERSONA") and "tg_foto" in kinds())
check("... riga con conferma ereditata", rows("estraneo")[-1]["conferma"] == "ereditata")
CALLS.clear()
clip, vote = Clip("Cam prova_2026-11-26_22-02-00"), Vote(confirmed=False)
est.feet(clip, [(0.9, IN_BOX)])
check("NON_CONFERMATO alla chiusura: niente", not est.check(clip, vote, at_close=True, verdict="NON_CONFERMATO") and not CALLS)
CALLS.clear()
clip, vote = Clip("Cam prova_2026-11-26_22-03-00"), Vote()
est.feet(clip, [(0.9, IN_BOX)])
clip.known_done, clip.known = True, True
clip.known_info = {"esito_estraneo": "familiare", "probabilita": 0.97}
check("familiare: non scatta durante l'evento", not est.check(clip, vote))
vote.late_fail = "figura dopo la conferma non riconosciuta (40%)"
check("figura nuova non riconosciuta dopo il familiare: scatta", est.check(clip, vote) and "tg_foto" in kinds())
check("... riga incerta con il motivo", rows("estraneo")[-1]["riconoscimento"].get("dopo_la_conferma", "").startswith("figura"))

# --------------------------------------------------------------------------- 4) accecamento
print("4) accecamento")
from PIL import Image  # noqa: E402
E._NOTIFY_LAST.clear()
cfga = config()
cama = camera(channels={"estraneo": NONE, "accecamento": {**NONE, "telegram": True, "allarme": True, "automazioni": True}})
n = E.Notifier(cfga, cama, "Cam prova", TMP)
CALLS.clear()
import datetime as dt  # noqa: E402
wall = dt.datetime(2026, 11, 26, 21, 30, 5)
r0 = {"fase": "inizio", "tipo": "abbagliamento", "t": 100.0, "t0": 97.0, "persistenza_s": 3.0, "misure": {"saturi": 0.4},
      "riferimento": {"saturi": 0.01}, "regime": "infrarosso", "sensibilita": 0.5}
row = n.accecamento(r0, Image.new("RGB", (64, 36), (255, 255, 255)), wall)
check("accecamento: Telegram, allarme, automazioni (niente luci)", kinds() == ["allarme", "automazioni", "tg_foto"], kinds())
cap = next((c[2] for c in CALLS if c[0] == "tg_foto"), "")
check("didascalia dell'accecamento", cap == "⚠️ Telecamera accecata o oscurata · Cam prova · 21:30\n"
      "Abbagliamento (luce diretta nell'obiettivo). Guarda le altre telecamere o la Live view sul Mac.", cap)
check("foto del climax in ACCECAMENTO del giorno", row["foto"] == "Cam prova/2026/11/26/ACCECAMENTO/Cam prova_2026-11-26_21-30-02_abbagliamento.jpg"
      and (TMP / row["foto"]).exists() and row["foto_sha256"], row["foto"])
check("riga «accecamento» inizio", row["tipo"] == "accecamento" and row["fase"] == "inizio" and row["inizio"] == "2026-11-26T21:30:02"
      and row["tipo_accecamento"] == "abbagliamento" and row["canali"]["telegram"])
CALLS.clear()
fine = n.accecamento_fine(row, {"fase": "fine", "durata_s": 42.0, "motivo": "immagine tornata normale"}, wall)
check("tornata normale: messaggio di rientro su Telegram", kinds() == ["tg_msg"] and "tornata normale" in CALLS[0][2], CALLS[:1])
check("riga «accecamento» fine con lo stesso id", fine["fase"] == "fine" and fine["id"] == row["id"] and fine["rientro_telegram"])
CALLS.clear()
row2 = n.accecamento(r0, None, wall)
check("secondo accecamento entro 10 minuti: in pausa", not CALLS and row2["pausa"])
CALLS.clear()
n.accecamento_fine(row2, {"durata_s": 5}, wall)
check("fine di un accecamento in pausa: nessun messaggio", not CALLS)
E._NOTIFY_LAST.clear()
CALLS.clear()
cama_off = camera(acc_active=False, channels={"estraneo": NONE, "accecamento": {**NONE, "telegram": True, "allarme": True, "automazioni": True}})
n2 = E.Notifier(config(), cama_off, "Cam prova", TMP)
row3 = n2.accecamento(r0, None, wall)
check("accecamento spento sulla telecamera: niente, riga attivo false", not CALLS and row3["attivo"] is False)
E._NOTIFY_LAST.clear()
n3 = E.Notifier(config(version=None), cama, "Cam prova", TMP)
row4 = n3.accecamento(r0, None, wall)
check("accecamento con config non convertito: niente, riga attivo false", not CALLS and row4["attivo"] is False)
check("catena del registro valida", not registro_eventi.verify(config()), registro_eventi.verify(config())[:2])

# --------------------------------------------------------------------------- 5) testi veri di allarme e automazioni
print("5) testi di allarme e automazioni (moduli veri, dispositivi finti)")
import importlib  # noqa: E402
importlib.reload(alarm)
importlib.reload(azioni_tuya)
telegram.ask = fake_ask
ASKED.clear()
acfg = {"cartella_registrazioni": str(TMP), "versione_impostazioni": 2, "notifiche_telegram": {}, "allarme_tuya": {
    "modalita_prova": True, "conferma_da_telegram": True, "device_id": "finto", "ip": "0.0.0.0",
    "local_key": "finta"}}
a = alarm.Alarm(acfg)
a.mode = lambda: (_ for _ in ()).throw(RuntimeError("centrale vietata nella prova"))
a.sos = lambda why: (_ for _ in ()).throw(RuntimeError("SOS vietato nella prova"))
a.person("Cam prova", "21:14:05", what="Estraneo nella proprietà (Cam prova)")
t0 = time.time()
while (a.busy or not ASKED) and time.time() - t0 < 5:
    time.sleep(0.05)
check("domanda d'allarme con l'evento", ASKED and ASKED[0].removeprefix("[PROVA] ").startswith("Estraneo nella proprietà (Cam prova) alle 21:14:05"), ASKED[:1])
check("«Ignora»: niente SOS (e la centrale non e' stata toccata)", not a.busy)
ASKED.clear()
a2 = alarm.Alarm(acfg)
a2.person("Cam prova", "21:14:05")
t0 = time.time()
while (a2.busy or not ASKED) and time.time() - t0 < 5:
    time.sleep(0.05)
check("senza evento: il testo di ripiego «Evento su» (prima «Persona su»)", ASKED and ASKED[0].removeprefix("[PROVA] ").startswith("Evento su Cam prova alle"))
ASKED.clear()
azioni_tuya.Action.send = lambda self, value, timer_s=None: True
azioni_tuya.Action.refresh_timer = lambda self, *a, **k: None
tcfg = {"cartella_registrazioni": str(TMP), "versione_impostazioni": 2, "notifiche_telegram": {}, "azioni_tuya": {"annulla_da_telegram": True, "azioni": [
    {"attiva": True, "dispositivo": "Luce finta", "device_id": "x", "ip": "0.0.0.0", "local_key": "k", "dp": 1,
     "stato": True, "stato_finale": False, "durata_secondi": 60}]}}
acts = azioni_tuya.Actions(tcfg)
acts.person("Cam prova", "21:30:05", what="Cam prova accecata (oscuramento)")
t0 = time.time()
while not ASKED and time.time() - t0 < 5:
    time.sleep(0.05)
check("automazioni con l'evento nel messaggio", ASKED and ASKED[0].startswith("Cam prova accecata (oscuramento) alle 21:30:05"), ASKED[:1])
acts.shutdown()
print(f"\n(registro di prova in {TMP})")
print(f"RISULTATO: {'tutto OK' if not fails else str(len(fails)) + ' prove NON passate: ' + '; '.join(fails)}")
sys.exit(1 if fails else 0)
