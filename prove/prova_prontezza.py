"""Prova della prontezza degli avvisi (26/11, revisione UX; impostazioni versione 2 dal 2/12: eventi e canali solo sulla
telecamera, nessun interruttore generale, config non convertito = nessun avviso): notifiche.readiness / readiness_summary (Python, bot) contro
SentiaVMS --prontezza (Swift, app). Config di prova in una cartella temporanea, costruiti da config.example.json con
valori finti (nessun segreto, nessuna rete). Per ogni caso: attese esplicite (livello e codici) + stesso JSON dai due
linguaggi + condizioni dei canali ricopiate in notifiche.py uguali alle funzioni vere del servizio (telegram.configured,
alexa.configured, alarm.Alarm.ready, azioni_tuya.Actions.ready, dettaglio.is_detail, events.inside_areas).
Il binario Swift di prova si compila da solo in una cartella temporanea (mai SentiaVMS.app) se manca o se un
tray/*.swift e' piu' recente.
Uso: .venv/bin/python prove/prova_prontezza.py   (SENTIAVMS_PROVA_SOLO_PYTHON=1: senza compilare ne' confrontare lo Swift,
per provare il lato Python mentre l'app e' in modifica)"""
import copy
import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
sys.path.insert(0, str(CODE))
logging.basicConfig(level=logging.ERROR, format="%(message)s")
logging.getLogger("sentiavms").setLevel(logging.CRITICAL)

import alarm  # noqa: E402
import recorder  # noqa: E402
import alexa  # noqa: E402
import azioni_tuya  # noqa: E402
import dettaglio  # noqa: E402
import events  # noqa: E402
import notifiche as N  # noqa: E402
import telegram  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="prova_prontezza_"))
BIN_DIR = Path(tempfile.gettempdir()) / "camere_prova_prontezza"
BIN = BIN_DIR / "SentiaVMS"
fails: list = []
CAM = "Telecamera esterna 2"
ONLY_PY = os.environ.get("SENTIAVMS_PROVA_SOLO_PYTHON") == "1"
os.environ["SENTIAVMS_LINGUA"] = "it"      # i testi attesi sono quelli italiani, qualunque sia la lingua del Mac


def check(label, ok, extra=""):
    print(("  OK   " if ok else "  ERR  ") + label + (f"  {extra}" if extra else ""))
    if not ok:
        fails.append(label)


def build_swift():
    srcs = sorted((CODE / "tray").glob("*.swift"))
    if BIN.exists() and BIN.stat().st_mtime >= max(s.stat().st_mtime for s in srcs):
        return
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    arch = subprocess.run(["uname", "-m"], capture_output=True, text=True).stdout.strip()
    print(f"compilo il binario di prova in {BIN} (qualche minuto)...")
    r = subprocess.run(["swiftc", "-O", "-target", f"{arch}-apple-macos14.0", "-o", str(BIN), *map(str, srcs)],
                       capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        print(r.stderr[-3000:])
        sys.exit("compilazione Swift non riuscita")


# ---------------------------------------------------------------------------------------------- config di partenza
OFF_EVENTS = {"estraneo": {"attivo": False, "pausa_minuti": 2, "telegram": False, "alexa": False, "allarme": False,
                           "automazioni": False},
              "accecamento": {"attivo": False, "pausa_minuti": 10, "telegram": False, "alexa": False, "allarme": False,
                              "automazioni": False}}


def _cam(nome, posizione, url, tuya=True, **kw) -> dict:
    """Telecamera della prova (dal 26/11 config.example.json e' un modello vuoto: le telecamere sono qui). Versione 2
    delle impostazioni (2/12): eventi e canali nel blocco «notifiche» della telecamera, come dopo la conversione (tutto
    spento)."""
    c = {"nome": nome, "posizione": posizione, "url": url, "attiva": False,
         "registrazione_continua": posizione == "interna", "giorni_conservazione": 1,
         "avvio_analisi": {"solo_su_evento": False, "eventi": [], "secondi_buffer": 10, "secondi_dopo_evento": 20},
         "notifiche": copy.deepcopy(OFF_EVENTS)}
    if tuya:
        c["inseguimento"] = False
        c["tuya"] = {"device_id": "INSERISCI_DEVICE_ID", "local_key": "INSERISCI_LOCAL_KEY",
                     "versione_protocollo": "3.3", "nome_app": "nome nell'app Smart Life"}
    c.update(kw)
    return c


def _cams() -> list:
    ez = "rtsp://admin:INSERISCI_CODICE_VERIFICA@INSERISCI_IP:554/Streaming/Channels/"
    onvif = {"onvif": {"porta": 80, "profilo": "", "velocita": 0.5}}
    return [
        _cam("Telecamera esterna 1", "esterna", "rtsp://10.0.0.103:554/stream1", registrazione_continua=False),
        _cam(CAM, "esterna", "rtsp://10.0.0.96:554/stream1", attiva=True),
        _cam("Interna 16 camera da letto", "interna", "rtsp://10.0.0.16:8554/profile0"),
        _cam("Interna 27 portafinestra", "interna", "rtsp://10.0.0.27:8554/profile0"),
        _cam("Interna 112", "interna", "rtsp://10.0.0.112:8554/profile0"),
        _cam("Interna 185 studio", "interna", "rtsp://10.0.0.185:8554/profile0"),
        _cam("Interna 228", "interna", "rtsp://INSERISCI_UTENTE:INSERISCI_PASSWORD@10.0.0.228:8554/profile0"),
        _cam("EZVIZ 1 superiore", "", ez + "101", tuya=False, ruolo="principale"),
        _cam("EZVIZ 1 inferiore", "", ez + "201", tuya=False, ruolo="dettaglio", **onvif),
        _cam("EZVIZ 2 superiore", "", ez + "101", tuya=False),
        _cam("EZVIZ 2 inferiore", "", ez + "201", tuya=False, **onvif),
    ]


ACTION = {"attiva": True, "dispositivo": "Luce prova", "funzione": "Interruttore", "stato": True, "stato_finale": False,
          "ritardo_secondi": 0, "durata_secondi": 60, "durata_con_telegram_secondi": 0, "resta_attiva_con_allarme": False,
          "avviso_dopo_secondi": 0, "testo_avviso": "", "device_id": "rele-finto", "ip": "10.0.0.8",
          "local_key": "chiave-finta", "versione_protocollo": "3.5", "dp": 1, "dp_timer": 7}


def events_on(est: dict | None = None, acc: dict | None = None) -> dict:
    """Blocco «notifiche» di una telecamera: eventi attivi con i canali indicati (gli altri spenti)."""
    out = copy.deepcopy(OFF_EVENTS)
    for ev, chs in (("estraneo", est), ("accecamento", acc)):
        if chs is not None:
            out[ev]["attivo"] = True
            out[ev].update(chs)
    return out


def base() -> dict:
    c = json.loads((CODE / "config.example.json").read_text())
    N.migrate_config(c)        # il modello puo' essere ancora in versione 1: si converte come all'installazione
    c["telecamere"] = _cams()
    c["notifiche_telegram"].update({"bot_token": "123:finto", "utenti": ["@prova"]})
    c["notifiche_alexa"].update({"account": [{"nome": "Casa", "token": "finto",
                                              "dispositivi": [{"id": "echo-finto", "nome": "Echo"}]}]})
    c["allarme_tuya"].update({"device_id": "dev-finto", "ip": "10.0.0.9", "local_key": "chiave-finta",
                              "modalita_prova": False})   # in prova l'SOS non parte: casi a parte
    c["azioni_tuya"]["azioni"] = [copy.deepcopy(ACTION)]
    c["verifica_vlm"]["attiva"] = True
    cam = cam_of(c)
    cam.update({"attiva": True,
                "notifiche": events_on({"telegram": True, "alexa": True, "allarme": True, "automazioni": True},
                                       {"telegram": True}),
                "protezione": {"accecamento": {"sensibilita": 0.5}, "hlc": {"attivo": False}},
                "aree": [{"nome": "vista", "zone": [{"nome": "cortile", "tipo": "dentro",
                                                     "punti": [[0, 0.5], [1, 0.5], [1, 1], [0, 1]]}]}]})
    return c


def cam_of(c, name=CAM) -> dict:
    return next(x for x in c["telecamere"] if x["nome"] == name)


def mut(f):
    def g():
        c = base()
        f(c)
        return c
    return g


def m_set(path: str, value, cam: str | None = None):
    def f(c):
        d = cam_of(c, cam) if cam else c
        keys = path.split(".")
        for k in keys[:-1]:
            d = d[int(k)] if isinstance(d, list) else d[k]
        d[keys[-1]] = value
    return f


def m_del(key: str):
    return lambda c: c.pop(key, None)


def m_many(*fs):
    def f(c):
        for x in fs:
            x(c)
    return f


def legacy(c):
    """Vecchie voci della versione 1 sulla telecamera, senza blocco «notifiche»: ignorate."""
    cam = cam_of(c)
    del cam["notifiche"]
    cam.update({"notifica_telegram": True, "notifica_alexa": True, "allarme_intrusione": True, "azioni_tuya": True,
                "riconoscimento_persone": True})


def old_switches_off(c):
    """Interruttori generali della versione 1 rimasti nel file, tutti spenti: non contano piu'."""
    c["notifiche_telegram"]["attiva"] = False
    c["notifiche_alexa"]["attiva"] = False
    c["allarme_tuya"]["attivo"] = False
    c["azioni_tuya"]["attivo"] = False
    c.setdefault("eventi", {})["notifiche"] = {"estraneo": {"attivo": False}, "accecamento": {"attivo": False}}
    x = cam_of(c)
    x["riconoscimento_persone"] = False
    x["protezione"]["accecamento"]["attivo"] = False


def detail(c):
    for nm, role in (("EZVIZ 1 superiore", "principale"), ("EZVIZ 1 inferiore", "dettaglio")):
        x = cam_of(c, nm)
        x.update({"url": x["url"].replace("INSERISCI_CODICE_VERIFICA", "codice").replace("INSERISCI_IP", "10.0.0.7"),
                  "attiva": True, "ruolo": role, "notifiche": events_on({"telegram": True}, {"telegram": True})})


def detail_other_brand(c):
    # nome da obiettivo ma indirizzo non EZVIZ: il servizio decide dal NOME (dettaglio._siblings)
    c["telecamere"].append({"nome": "Portone superiore", "url": "rtsp://10.0.0.5:554/stream1", "attiva": True,
                            "ruolo": "principale", "notifiche": events_on({"telegram": True}, {"telegram": True})})
    c["telecamere"].append({"nome": "Portone inferiore", "url": "rtsp://10.0.0.5:554/stream2", "attiva": True,
                            "ruolo": "dettaglio", "notifiche": events_on({"telegram": True}, {"telegram": True})})


def other_cam_problem(name, **kw):
    """Un'altra telecamera accesa con l'estraneo su Telegram ma senza aree «dentro»: non avvisa."""
    def f(c):
        x = cam_of(c, name)
        x.update({"attiva": True, "notifiche": events_on({"telegram": True}), **kw})
    return f


def only_telegram(c):
    cam_of(c)["notifiche"] = events_on({"telegram": True}, {"telegram": True})


def shelly_action(configured: bool):
    def f(c):
        c["azioni_tuya"]["azioni"] = [{"fonte": "shelly", "dispositivo": "Luce garage", "device_id": "sh-finto",
                                       "canale": 0, "stato": True, "stato_finale": False}]
        if configured:
            c["shelly"] = {"auth_key": "chiave-finta", "server_uri": "shelly-finto.example"}
    return f


def no_url(**kw):
    def f(c):
        x = cam_of(c)
        del x["url"]
        x.update(kw)
    return f


def tg_users(*users):
    return m_set("notifiche_telegram.utenti", list(users))


def dup_attiva(c):
    # chiave ripetuta: «attiva» false e poi true nella stessa telecamera (json.loads tiene l'ultima)
    x = cam_of(c)
    del x["attiva"]
    x["__DUP_ATTIVA__"] = 0


def ezviz_on(c):
    for nm in ("EZVIZ 1 superiore", "EZVIZ 1 inferiore"):
        x = cam_of(c, nm)
        x.update({"url": x["url"].replace("INSERISCI_CODICE_VERIFICA", "codice").replace("INSERISCI_IP", "10.0.0.7"),
                  "attiva": True, "notifiche": events_on({"telegram": True}, {"telegram": True})})


def row(name=CAM, ev=None, key="livello"):
    """Controllo in piu' su una riga della telecamera (o di un suo evento)."""
    def g(rows, summ):
        r = rows[name] if ev is None else rows[name]["eventi"][ev]
        return r[key]
    return g


def summary_text(rows, summ):
    return summ["testo"]


P, Z, F, NS = "pronto", "parziale", "fermo", "non_scelto"
V = "valore_non_valido"
TG_OFF = m_set("notifiche_telegram.bot_token", "INSERISCI_TOKEN_BOT")     # Telegram non configurato
# (nome, config, attese su CAM: {evento: (livello, codici)}, attese sul riepilogo: (livello, pronte, problemi) o None,
#  controllo in piu' facoltativo)
CASES = [
    ("tutto pronto", base, {"estraneo": (P, []), "accecamento": (P, [])}, (P, 1, [])),
    ("telecamera spenta", mut(m_set("attiva", False, CAM)),
     {"estraneo": (F, ["telecamera_spenta"]), "accecamento": (F, ["telecamera_spenta"])}, ("nessuno", 0, [])),
    # versione 2: niente interruttori generali; con config non convertito nessun evento parte
    ("config non convertito (senza versione)", mut(m_del("versione_impostazioni")),
     {"estraneo": (NS, []), "accecamento": (NS, [])}, ("nessuno", 0, []),
     [("frase", row(key="testo"), "Nessun avviso scelto")]),
    ("config in versione 1", mut(m_set("versione_impostazioni", 1)),
     {"estraneo": (NS, []), "accecamento": (NS, [])}, ("nessuno", 0, [])),
    ("vecchi interruttori generali spenti: ignorati", mut(old_switches_off),
     {"estraneo": (P, []), "accecamento": (P, [])}, (P, 1, [])),
    ("estraneo spento sulla telecamera (canali spuntati)", mut(m_set("notifiche.estraneo.attivo", False, CAM)),
     {"estraneo": (NS, []), "accecamento": (P, [])}, (P, 1, []),
     [("frase solo accecamento", row(key="testo"), "Pronta: Accecamento su Telegram")]),
    ("accecamento spento sulla telecamera", mut(m_set("notifiche.accecamento.attivo", False, CAM)),
     {"estraneo": (P, []), "accecamento": (NS, [])}, (P, 1, []),
     [("frase solo estraneo", row(key="testo"), "Pronta: Estraneo su Telegram, Alexa, Allarme e Automazioni")]),
    ("entrambi spenti sulla telecamera", mut(m_many(m_set("notifiche.estraneo.attivo", False, CAM),
                                                    m_set("notifiche.accecamento.attivo", False, CAM))),
     {"estraneo": (NS, []), "accecamento": (NS, [])}, ("nessuno", 0, [])),
    ("evento attivo senza la voce attivo (predefinito: spento)",
     mut(lambda c: cam_of(c)["notifiche"]["estraneo"].pop("attivo")), {"estraneo": (NS, [])}, None),
    ("verifica spenta", mut(m_set("verifica_vlm.attiva", False)),
     {"estraneo": (F, ["verifica_spenta"]), "accecamento": (P, [])}, (Z, 0, [CAM]),
     [("frase avvisa in parte", row(key="testo"), "Avvisa in parte (Accecamento su Telegram): la seconda verifica "
       "(persona o animale) è spenta"),
      ("frase riepilogo senza telecamere pronte", summary_text, f"Avvisi solo in parte: da sistemare {CAM}")]),
    ("senza aree", mut(m_set("aree", [], CAM)), {"estraneo": (F, ["senza_aree_dentro"]), "accecamento": (P, [])}, None),
    ("area fuori soltanto", mut(m_set("aree", [{"zone": [{"tipo": "fuori", "punti": [[0, 0], [1, 0], [1, 1]]}]}], CAM)),
     {"estraneo": (F, ["senza_aree_dentro"])}, None),
    ("area dentro con 2 punti", mut(m_set("aree", [{"zone": [{"tipo": "dentro", "punti": [[0, 0], [1, 1]]}]}], CAM)),
     {"estraneo": (F, ["senza_aree_dentro"])}, None),
    ("area dentro solo nella seconda inquadratura",
     mut(m_set("aree", [{"zone": []}, {"zone": [{"tipo": "dentro", "punti": [[0, 0], [1, 0], [1, 1]]}]}], CAM)),
     {"estraneo": (F, ["senza_aree_dentro"])}, None),
    ("senza blocco protezione (rilevamento = evento attivo)", mut(lambda c: cam_of(c).pop("protezione")),
     {"estraneo": (P, []), "accecamento": (P, [])}, (P, 1, [])),
    ("solo su evento con eventi", mut(m_set("avvio_analisi", {"solo_su_evento": True, "eventi": ["onvif:movimento"]}, CAM)),
     {"estraneo": (P, []), "accecamento": (F, ["solo_su_evento"])}, None),
    ("solo su evento senza eventi (analisi continua)", mut(m_set("avvio_analisi", {"solo_su_evento": True, "eventi": [" "]}, CAM)),
     {"accecamento": (P, [])}, None),
    ("Telegram non configurato (token INSERISCI)", mut(TG_OFF),
     {"estraneo": (Z, ["telegram_spento"]), "accecamento": (F, ["telegram_spento"])}, (Z, 0, [CAM])),
    ("token vuoto", mut(m_set("notifiche_telegram.bot_token", "")),
     {"estraneo": (Z, ["telegram_spento"]), "accecamento": (F, ["telegram_spento"])}, None),
    ("nessun utente Telegram", mut(m_set("notifiche_telegram.utenti", ["@INSERISCI_UTENTE", {"comandi": True}])),
     {"estraneo": (Z, ["telegram_spento"])}, None),
    ("utente Telegram come oggetto senza telecamere", mut(tg_users({"utente": "@vicino", "telecamere": []})),
     {"estraneo": (Z, ["telegram_nessuno_vede"]), "accecamento": (F, ["telegram_nessuno_vede"])}, None,
     [("frase nessuno vede", row(key="testo"), "Avvisa in parte (Estraneo su Alexa, Allarme e Automazioni): nessun "
       "destinatario Telegram vede questa telecamera")]),
    ("utente Telegram senza elenco ne' comandi", mut(tg_users({"utente": "@vicino"})),
     {"estraneo": (Z, ["telegram_nessuno_vede"])}, None),
    ("utente Telegram con i comandi senza elenco", mut(tg_users({"utente": "@casa", "comandi": True})),
     {"estraneo": (P, []), "accecamento": (P, [])}, None),
    ("utente Telegram con i comandi e telecamere null", mut(tg_users({"utente": "@casa", "comandi": True,
                                                                     "telecamere": None})),
     {"estraneo": (P, []), "accecamento": (P, [])}, None),
    ("utente Telegram con «tutte»", mut(tg_users({"utente": "@v", "telecamere": "tutte"})), {"estraneo": (P, [])}, None),
    ("utente Telegram con [«tutte»]", mut(tg_users({"utente": "@v", "telecamere": ["tutte"]})), {"estraneo": (P, [])}, None),
    ("utente Telegram che vede questa telecamera", mut(tg_users({"utente": "@v", "telecamere": [CAM]})),
     {"estraneo": (P, []), "accecamento": (P, [])}, None),
    ("utente Telegram che vede un'altra telecamera", mut(tg_users({"utente": "@v", "telecamere": ["Telecamera esterna 1"]})),
     {"estraneo": (Z, ["telegram_nessuno_vede"])}, None),
    ("utente Telegram per nome della camera fisica EZVIZ",
     mut(m_many(ezviz_on, tg_users({"utente": "@v", "telecamere": ["EZVIZ 1"]}))),
     {"estraneo": (Z, ["telegram_nessuno_vede"])}, None,
     [("EZVIZ 1 superiore: Telegram parte (nome della camera fisica)", row("EZVIZ 1 superiore", "accecamento", "canali"),
       ["telegram"])]),
    ("utente Telegram con prefisso (mai per prefisso)", mut(tg_users({"utente": "@v", "telecamere": ["Cam est"]})),
     {"estraneo": (Z, ["telegram_nessuno_vede"])}, None),
    ("nome con apostrofo (il servizio usa il nome ripulito)",
     mut(m_many(m_set("nome", "Cam l'ingresso", CAM), tg_users({"utente": "@v", "telecamere": ["Cam l_ingresso"]}))),
     {}, None, [("telegram come recorder.cam_name", row("Cam l'ingresso", "accecamento", "canali"), ["telegram"])]),
    ("solo Telegram e Telegram non configurato", mut(m_many(only_telegram, TG_OFF)),
     {"estraneo": (F, ["telegram_spento"]), "accecamento": (F, ["telegram_spento"])}, (F, 0, [CAM])),
    ("Alexa senza account", mut(m_set("notifiche_alexa.account", [])),
     {"estraneo": (Z, ["alexa_spenta"]), "accecamento": (P, [])}, None),
    ("Alexa senza Echo", mut(m_set("notifiche_alexa.account", [{"token": "finto", "dispositivi": [{"nome": "x"}]}])),
     {"estraneo": (Z, ["alexa_spenta"])}, None),
    ("allarme con dati INSERISCI", mut(m_set("allarme_tuya.local_key", "INSERISCI_LOCAL_KEY")),
     {"estraneo": (Z, ["allarme_spento"])}, None),
    ("allarme in modalita' prova", mut(m_set("allarme_tuya.modalita_prova", True)),
     {"estraneo": (Z, ["allarme_in_prova"]), "accecamento": (P, [])}, (Z, 0, [CAM]),
     [("allarme non fra i canali", row(ev="estraneo", key="canali"), ["telegram", "alexa", "automazioni"])]),
    ("allarme senza la voce modalita_prova (predefinita: in prova)",
     mut(lambda c: c["allarme_tuya"].pop("modalita_prova")), {"estraneo": (Z, ["allarme_in_prova"])}, None),
    ("solo allarme e in prova", mut(m_many(m_set("allarme_tuya.modalita_prova", True), m_set(
        "notifiche", events_on({"allarme": True}), CAM))), {"estraneo": (F, ["allarme_in_prova"])}, (F, 0, [CAM])),
    # alarm._run: senza Telegram configurato la conferma e' ignorata e vale il conto alla rovescia (l'SOS parte)
    ("allarme con conferma e Telegram non configurato (conto alla rovescia)",
     mut(m_many(m_set("allarme_tuya.conferma_da_telegram", True), m_set("notifiche_telegram.bot_token", ""))),
     {"estraneo": (Z, ["telegram_spento"])}, None,
     [("l'allarme parte", row(ev="estraneo", key="canali"), ["alexa", "allarme", "automazioni"])]),
    ("allarme con conferma e nessuno col permesso allarme",
     mut(m_many(m_set("allarme_tuya.conferma_da_telegram", True), tg_users({"utente": "@v", "telecamere": "tutte"}))),
     {"estraneo": (Z, ["allarme_senza_conferma"]), "accecamento": (P, [])}, None),
    ("allarme con conferma e utente col permesso allarme",
     mut(m_many(m_set("allarme_tuya.conferma_da_telegram", True),
                tg_users({"utente": "@v", "telecamere": "tutte", "allarme": True}))), {"estraneo": (P, [])}, None),
    ("automazioni senza azioni", mut(m_set("azioni_tuya.azioni", [])), {"estraneo": (Z, ["automazioni_spente"])}, None),
    ("automazione disattivata", mut(m_set("azioni_tuya.azioni.0.attiva", False)),
     {"estraneo": (Z, ["automazioni_spente"])}, None),
    ("automazione vietata (sparo)", mut(m_set("azioni_tuya.azioni.0.dispositivo", "Sparo di prova")),
     {"estraneo": (Z, ["automazioni_spente"])}, None),
    ("automazione con dp 0", mut(m_set("azioni_tuya.azioni.0.dp", 0)), {"estraneo": (Z, ["automazioni_spente"])}, None),
    ("automazione senza stato finale", mut(m_set("azioni_tuya.azioni.0.stato_finale", None)),
     {"estraneo": (Z, ["automazioni_spente"])}, None),
    ("automazione Shelly collegato", mut(shelly_action(True)), {"estraneo": (P, [])}, None),
    ("automazione Shelly non collegato", mut(shelly_action(False)), {"estraneo": (Z, ["automazioni_spente"])}, None),
    ("piu' canali fermi in ordine", mut(m_many(TG_OFF, m_set("azioni_tuya.azioni", []),
                                             m_set("notifiche_alexa.account", []))),
     {"estraneo": (Z, ["telegram_spento", "alexa_spenta", "automazioni_spente"])}, None),
    ("tutti i canali fermi", mut(m_many(TG_OFF, m_set("azioni_tuya.azioni", []), m_set("notifiche_alexa.account", []),
                                        m_set("allarme_tuya.local_key", "INSERISCI_LOCAL_KEY"))),
     {"estraneo": (F, ["telegram_spento", "alexa_spenta", "allarme_spento", "automazioni_spente"])}, (F, 0, [CAM])),
    ("impedimenti in ordine", mut(m_many(m_set("attiva", False, CAM), m_set("verifica_vlm.attiva", False),
                                         m_set("aree", [], CAM), TG_OFF,
                                         m_set("url", "rtsp://INSERISCI_IP:554/stream1", CAM))),
     {"estraneo": (F, ["da_completare", "telecamera_spenta", "verifica_spenta", "senza_aree_dentro", "telegram_spento"])},
     ("nessuno", 0, []),
     [("canali vuoti se l'evento non puo' scattare", row(ev="estraneo", key="canali"), []),
      ("telecamera spenta: frase breve", row(key="testo"), "Spenta: non avvisa")]),
    ("da completare", mut(m_set("url", "rtsp://INSERISCI_IP:554/stream1", CAM)),
     {"estraneo": (F, ["da_completare"]), "accecamento": (F, ["da_completare"])}, (F, 0, [CAM])),
    ("senza indirizzo ne' cloud", mut(m_set("url", "", CAM)), {"estraneo": (F, ["da_completare"])}, None),
    ("senza url, con device_id e cloud Tuya (registra ma non analizza)",
     mut(m_many(no_url(device_id="dev-finto"), m_set("tuya", {"client_id": "id-finto", "secret": "segreto-finto"}))),
     {"estraneo": (F, ["da_completare"]), "accecamento": (F, ["da_completare"])}, (F, 0, [CAM])),
    ("senza url, solo input_args", mut(no_url(input_args=["-re", "-i", "prova.mkv"])),
     {"estraneo": (F, ["da_completare"]), "accecamento": (F, ["da_completare"])}, None),
    ("vecchie voci della telecamera senza blocco notifiche: ignorate", mut(legacy),
     {"estraneo": (NS, []), "accecamento": (NS, [])}, ("nessuno", 0, [])),
    ("telecamera spenta: frase breve", mut(m_set("attiva", False, CAM)), {}, None,
     [("frase", row(key="testo"), "Spenta: non avvisa"), ("livello", row(), F)]),
    ("chiave ripetuta (vale l'ultima)", mut(dup_attiva), {"estraneo": (P, []), "accecamento": (P, [])}, (P, 1, [])),
    ("eventi «solo su evento» scritti come testo", mut(m_set("avvio_analisi", {"solo_su_evento": True, "eventi": "tuya:115"},
                                                            CAM)), {"accecamento": (F, ["solo_su_evento"])}, None),
    ("eventi «solo su evento» come testo vuoto", mut(m_set("avvio_analisi", {"solo_su_evento": True, "eventi": "  "}, CAM)),
     {"accecamento": (P, [])}, None),
    ("pausa_minuti null", mut(m_set("notifiche.estraneo.pausa_minuti", None, CAM)),
     {"estraneo": (F, [V]), "accecamento": (F, [V])}, (F, 0, [CAM])),
    ("pausa_minuti vuota", mut(m_set("notifiche.accecamento.pausa_minuti", "", CAM)),
     {"estraneo": (F, [V]), "accecamento": (F, [V])}, None),
    ("pausa_minuti «0x10»", mut(m_set("notifiche.accecamento.pausa_minuti", "0x10", CAM)), {"estraneo": (F, [V])}, None),
    ("pausa_minuti «_1»", mut(m_set("notifiche.accecamento.pausa_minuti", "_1", CAM)), {"estraneo": (F, [V])}, None),
    ("pausa_minuti come testo numerico", mut(m_many(m_set("notifiche.estraneo.pausa_minuti", " 2.5 ", CAM),
                                                    m_set("notifiche.accecamento.pausa_minuti", "1_0", CAM))),
     {"estraneo": (P, []), "accecamento": (P, [])}, None),
    ("pausa_minuti «inf» e true", mut(m_many(m_set("notifiche.estraneo.pausa_minuti", "-Infinity", CAM),
                                             m_set("notifiche.accecamento.pausa_minuti", True, CAM))),
     {"estraneo": (P, [])}, None),
    ("pausa_minuti non valida su un evento spento (si legge lo stesso)",
     mut(m_many(m_set("notifiche.accecamento.attivo", False, CAM), m_set("notifiche.accecamento.pausa_minuti", "x", CAM))),
     {"estraneo": (F, [V]), "accecamento": (NS, [])}, None),
    ("sensibilita null", mut(m_set("protezione.accecamento.sensibilita", None, CAM)),
     {"estraneo": (F, [V]), "accecamento": (F, [V])}, None),
    ("intensita HLC «alta»", mut(m_set("protezione.hlc.intensita", "alta", CAM)), {"estraneo": (F, [V])}, None),
    ("protezione come lista", mut(m_set("protezione", [1], CAM)),
     {"estraneo": (F, [V]), "accecamento": (F, [V])}, None),
    ("notifiche.estraneo come lista (vale spento)", mut(m_set("notifiche.estraneo", ["telegram"], CAM)),
     {"estraneo": (NS, []), "accecamento": (P, [])}, (P, 1, [])),
    ("notifiche come testo", mut(m_set("notifiche", "si", CAM)),
     {"estraneo": (NS, []), "accecamento": (NS, [])}, ("nessuno", 0, [])),
    ("nessuna telecamera", mut(m_set("telecamere", [])), {}, ("nessuno", 0, []),
     [("frase", summary_text, "Nessuna telecamera configurata")]),
    ("telecamere vuote e vecchie «cameras»", mut(lambda c: c.update({"telecamere": [], "cameras": [cam_of(c)]})), {},
     ("nessuno", 0, []), [("frase", summary_text, "Nessuna telecamera configurata")]),
    ("nessun canale scelto", mut(m_set("notifiche", {"estraneo": {}, "accecamento": None}, CAM)),
     {"estraneo": (NS, []), "accecamento": (NS, [])}, ("nessuno", 0, [])),
    ("evento attivo senza canali + altro pronto",
     mut(m_set("notifiche", events_on({"telegram": True}, {}), CAM)),
     {"estraneo": (P, []), "accecamento": (NS, [])}, (P, 1, [])),
    ("obiettivo di dettaglio", mut(detail), {}, (Z, 1, ["EZVIZ 1"])),
    ("due obiettivi con problemi: un nome solo", mut(ezviz_on), {}, (Z, 1, ["EZVIZ 1"])),
    ("dettaglio con nome da obiettivo e indirizzo non EZVIZ", mut(detail_other_brand), {}, None),
    ("due telecamere con problemi", mut(other_cam_problem("Telecamera esterna 1")), {"estraneo": (P, [])},
     (Z, 1, ["Telecamera esterna 1"])),
    ("tre telecamere con problemi", mut(m_many(other_cam_problem("Telecamera esterna 1"),
                                               other_cam_problem("Interna 112"),
                                               m_set("url", "rtsp://INSERISCI_IP:554/stream1", CAM))),
     {"estraneo": (F, ["da_completare"])}, (F, 0, ["Telecamera esterna 1", CAM, "Interna 112"])),
    ("tutte spente", mut(m_set("attiva", False, CAM)), {}, ("nessuno", 0, [])),
]

def run_py(path: Path) -> dict:
    r = subprocess.run([sys.executable, "-I", str(CODE / "notifiche.py"), "--prontezza", str(path)],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    return json.loads(r.stdout)


def run_swift(path: Path) -> dict:
    r = subprocess.run([str(BIN), "--prontezza", str(path), "-AppleLanguages", "(it)"], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr or r.stdout)
    return json.loads(r.stdout)


def same_as_service(cfg: dict, label: str):
    """Condizioni ricopiate in notifiche.py == funzioni vere del servizio."""
    real = {"telegram": telegram.configured(cfg), "alexa": alexa.configured(cfg), "allarme": alarm.Alarm(cfg).ready(),
            "automazioni": azioni_tuya.Actions(cfg).ready()}
    mine = {"telegram": N.telegram_ok(cfg), "alexa": N.alexa_ok(cfg), "allarme": N.alarm_ok(cfg),
            "automazioni": N.actions_ok(cfg)}
    check(f"{label}: canali come il servizio", real == mine, "" if real == mine else f"servizio {real} / prontezza {mine}")
    bad = []
    for c in N._cams(cfg):
        if dettaglio.is_detail(cfg, c) != (N.detail_principal(cfg, c) is not None):
            bad.append(f"dettaglio {c.get('nome')}")
        if bool(events.inside_areas(c)) != N._has_inside(c):
            bad.append(f"aree {c.get('nome')}")
    check(f"{label}: dettaglio e aree come il servizio", not bad, ", ".join(bad))
    # destinatari: chi vede la telecamera e chi ha il permesso allarme, come telegram.user_entries/sees + cam_name
    real_e, mine_e = telegram.user_entries(cfg), N._tg_entries(cfg)
    bad = []
    if [e["allarme"] for e in real_e] != [e["allarme"] for e in mine_e]:
        bad.append("permesso allarme")
    for c in N._cams(cfg):
        if recorder.cam_name(c) != N._service_name(c):
            bad.append(f"nome {c.get('nome')}")
        if [telegram.sees(e, recorder.cam_name(c)) for e in real_e] != [N._sees(e, N._service_name(c)) for e in mine_e]:
            bad.append(f"vede {c.get('nome')}")
        # valori che il servizio non riesce a leggere all'avvio dell'analisi (events.watch_camera)
        try:
            for ev in N.EVENTS:
                N.enabled(cfg, ev, c)
            N.cam_channels(c, cfg)
            N.protection(c, cfg)
            reads = True
        except Exception:
            reads = False
        if reads != N._service_reads_ok(cfg, c):
            bad.append(f"valori {c.get('nome')}: servizio {reads}")
        if not isinstance(c.get("notifiche"), dict) or reads:
            if not reads:
                continue
            if {ev: [ch for ch, on in N.cam_channels(c, cfg)[ev].items() if on] for ev in N.EVENTS} != \
                    {ev: N._chosen(cfg, c, ev) for ev in N.EVENTS}:
                bad.append(f"canali scelti {c.get('nome')}")
    check(f"{label}: destinatari, nomi, valori e canali scelti come il servizio", not bad, ", ".join(bad))


def main():
    if ONLY_PY:
        print("(SENTIAVMS_PROVA_SOLO_PYTHON=1: confronto con lo Swift saltato)")
    else:
        build_swift()
    for k, case in enumerate(CASES):
        name, make, expect, summ = case[:4]
        extra = case[4] if len(case) > 4 else []
        text = json.dumps(make(), ensure_ascii=False, indent=2).replace('"__DUP_ATTIVA__": 0',
                                                                         '"attiva": false, "attiva": true')
        cfg = json.loads(text)
        path = TMP / f"config_{k:02d}.json"
        path.write_text(text)
        py = run_py(path)
        sw = None if ONLY_PY else run_swift(path)
        print(f"-- {name}")
        rows = {r["telecamera"]: r for r in py["telecamere"]}
        for ev, (lv, codes) in expect.items():
            got = rows[CAM]["eventi"].get(ev, {})
            ok = got.get("livello") == lv and got.get("manca") == codes
            check(f"{name}: {ev} {lv} {codes}", ok, "" if ok else f"avuto {got.get('livello')} {got.get('manca')}")
        if summ is not None:
            s = py["riepilogo"]
            got = (s["livello"], s["telecamere_pronte"], s["telecamere_con_problemi"])
            check(f"{name}: riepilogo {summ}", got == summ, "" if got == summ else f"avuto {got} «{s['testo']}»")
        if name == "obiettivo di dettaglio":
            d = rows["EZVIZ 1 inferiore"]
            check("dettaglio: niente eventi propri, principale indicato",
                  d["dettaglio"] is True and d["principale"] == "EZVIZ 1 superiore" and d["eventi"] == {})
            check("dettaglio: il principale ha i suoi eventi", rows["EZVIZ 1 superiore"]["dettaglio"] is False
                  and rows["EZVIZ 1 superiore"]["principale"] is None and rows["EZVIZ 1 superiore"]["eventi"])
        if name.startswith("dettaglio con nome"):
            check("dettaglio deciso dal nome", rows["Portone inferiore"]["principale"] == "Portone superiore")
        for label, get, want in extra:
            got = get(rows, py["riepilogo"])
            check(f"{name}: {label}", got == want, "" if got == want else f"avuto {got!r}")
        if name == "tutto pronto":
            check("frase della telecamera pronta", rows[CAM]["testo"] ==
                  "Pronta: Estraneo su Telegram, Alexa, Allarme e Automazioni; Accecamento su Telegram", rows[CAM]["testo"])
            check("frase del riepilogo", py["riepilogo"]["testo"] == "Avvisi pronti su 1 telecamera", py["riepilogo"]["testo"])
        if name == "due telecamere con problemi":
            check("frase riepilogo con una pronta", py["riepilogo"]["testo"] ==
                  "Avvisi pronti su 1 telecamera; da sistemare Telecamera esterna 1", py["riepilogo"]["testo"])
        if name == "tre telecamere con problemi":
            check("frase con tre nomi", py["riepilogo"]["testo"] ==
                  "Nessun avviso può partire: da sistemare Telecamera esterna 1, Telecamera esterna 2 e Interna 112",
                  py["riepilogo"]["testo"])
        if not ONLY_PY:
            check(f"{name}: Swift == Python", py == sw, "" if py == sw else _diff(py, sw))
        same_as_service(cfg, name)
    # tabella dei testi e codici
    check("testi: stessi codici dell'elenco", list(N.ISSUE_TEXT) == list(N.ISSUE_CODES))
    print("\n" + ("TUTTO OK" if not fails else f"{len(fails)} ERRORI"))
    sys.exit(1 if fails else 0)


def _diff(a, b) -> str:
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            if k == "telecamere":
                for x, y in zip(a[k], b[k]):
                    if x != y:
                        return f"telecamera {x.get('telecamera')}: py {json.dumps(x, ensure_ascii=False)} / swift " \
                               f"{json.dumps(y, ensure_ascii=False)}"
            return f"{k}: py {json.dumps(a.get(k), ensure_ascii=False)} / swift {json.dumps(b.get(k), ensure_ascii=False)}"
    return ""


if __name__ == "__main__":
    main()
