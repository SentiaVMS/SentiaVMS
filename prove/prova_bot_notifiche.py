"""Prova del menu del bot (comandi_bot.py) con le impostazioni versione 2 (2/12, docs/APP_NATIVA.md): il bot comanda
SOLO le telecamere (Avvia/Ferma tutte/esterne/interne, «Scegli le telecamere…»), la simulazione di presenza e
l'interruzione delle programmazioni. «🔔 Notifiche» e «Alexa ON/OFF» sono stati tolti: avvisi, canali, Alexa, allarme e
automazioni si configurano solo nell'app. Conferma solo quando si spengono telecamere; nessun avviso «in corso».
Telegram finto e config temporaneo: niente rete, niente servizio; telegram.ask/update_ask/close_ask/send_others/
send_text/send_to, sorveglianza.restart e la simulazione di presenza sono sostituiti; config.json vero mai letto.
In fondo (11-12): Telegram configurato = sempre acceso (una vecchia «attiva»: false rimasta nel file non spegne
niente), con le funzioni VERE di telegram.py e la rete finta; programmazioni che accendono solo le telecamere.
    .venv/bin/python prove/prova_bot_notifiche.py
(nome storico del file: prima provava il menu «🔔 Notifiche»)
"""
import copy
import json
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import comandi_bot  # noqa: E402
import notifiche  # noqa: E402
import presenza  # noqa: E402
import programmazioni  # noqa: E402
import sorveglianza  # noqa: E402
import telegram  # noqa: E402

REAL = {n: getattr(telegram, n) for n in ("ask", "update_ask", "close_ask", "send_others", "send_text", "send_to",
                                          "_call", "_send_all", "start_poller")}

TMP = Path(tempfile.mkdtemp(prefix="prova_bot_notifiche_"))
CFG = TMP / "config.json"
for mod in (comandi_bot, sorveglianza, programmazioni, presenza):
    mod.CONFIG = CFG
sorveglianza.LOCK = TMP / ".sorveglianza.lock"
sorveglianza.MARK = comandi_bot.MARK = TMP / ".riavvio_da_telegram"
programmazioni.STATE = TMP / ".programmazioni_stato.json"
presenza.STATE = TMP / ".presenza_stato.json"

RESTARTS = []
sorveglianza.restart = lambda: RESTARTS.append(1)
comandi_bot.restart = lambda: RESTARTS.append(1)


class FakeSim:
    def summary(self):
        s = json.loads(CFG.read_text()).get("simulazione_presenza") or {}
        return "attiva" if s.get("attiva") else "spenta"


presenza.get = lambda: FakeSim()


class FakeTG:
    def __init__(self):
        self.screens, self.closed, self.others, self.handlers = {}, {}, [], {}
        self.n = 0
        self.menu_flags, self.direct = [], []

    def ask(self, cfg, text, buttons, handler, ttl=900, photo=None, only=None, need="comandi", hints=None, menu=False):
        self.menu_flags.append(menu)
        self.n += 1
        t = f"tok{self.n}"
        self.screens[t] = (text, buttons)
        self.handlers[t] = handler
        return t

    def update_ask(self, token, text, buttons, ttl=600):
        self.screens[token] = (text, buttons)

    def close_ask(self, token, text):
        self.closed[token] = text

    def send_others(self, cfg, text, except_chat, need="comandi"):
        self.others.append((text, except_chat))

    def send_text(self, cfg, text, need="comandi"):
        self.others.append((text, None))

    def send_to(self, cfg, chat, text):
        self.direct.append((chat, text))


TG = FakeTG()
for name in ("ask", "update_ask", "close_ask", "send_others", "send_text", "send_to"):
    setattr(telegram, name, getattr(TG, name))


def ev(attivo, **ch):
    return {"attivo": attivo, "pausa_minuti": 2, **{c: bool(ch.get(c, False)) for c in notifiche.CHANNELS}}


BASE_CFG = {
    "versione_impostazioni": 2,
    "eventi": {"secondi_prima_rilevamento": 5},
    "notifiche_telegram": {"bot_token": "FINTO", "utenti": ["@prova"]},
    # un account Alexa pronto: prima il menu aveva «Alexa ON/OFF», ora non deve comparire
    "notifiche_alexa": {"account": [{"nome": "Casa", "token": "T", "dispositivi": [{"id": "e1"}]}]},
    "allarme_tuya": {"device_id": "x", "ip": "1.2.3.4", "local_key": "y"},
    "simulazione_presenza": {"attiva": False, "dispositivi": [{"device_id": "s1", "nome": "Luce"}]},
    "telecamere": [
        {"nome": "Cam est A", "posizione": "esterna", "url": "rtsp://10.0.0.1/s", "attiva": True,
         "notifiche": {"estraneo": ev(True, telegram=True, alexa=True, allarme=True), "accecamento": ev(False, telegram=True)}},
        {"nome": "Cam est B", "posizione": "esterna", "url": "rtsp://10.0.0.2/s", "attiva": False,
         "notifiche": {"estraneo": ev(True, telegram=True, automazioni=True), "accecamento": ev(False)}},
        {"nome": "EZVIZ 1 superiore", "posizione": "interna", "url": "rtsp://10.0.0.3/101", "attiva": True},
        {"nome": "EZVIZ 1 inferiore", "posizione": "interna", "url": "rtsp://10.0.0.3/201", "attiva": True},
        {"nome": "Cam da fare", "posizione": "interna", "url": "rtsp://INSERISCI/x", "attiva": False},
    ],
}

FAILS = []


def check(cond, what):
    print(("OK   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def reset(cfg=None):
    CFG.write_text(json.dumps(cfg or BASE_CFG, indent=2, ensure_ascii=False) + "\n")
    os.chmod(CFG, 0o600)
    for f in (TMP / "config.json.bak", sorveglianza.MARK, programmazioni.STATE):
        f.unlink(missing_ok=True)
    RESTARTS.clear()
    TG.others.clear()
    comandi_bot._menus.clear()


def load():
    return json.loads(CFG.read_text())


def without_attiva(cfg):
    """Config senza gli «attiva» delle telecamere: per controllare che il bot non tocchi altro."""
    c = copy.deepcopy(cfg)
    for cam in c["telecamere"]:
        cam.pop("attiva", None)
    return c


def cam(cfg, name):
    return next(c for c in cfg["telecamere"] if c["nome"] == name)


def open_menu():
    comandi_bot.show_menu("chat1")
    return f"tok{TG.n}"


def press(token, label_part):
    text, rows = TG.screens[token]
    for row in rows:
        for label, action in row:
            if label_part in label:
                TG.handlers[token](action, "@prova")
                return action
    raise AssertionError(f"pulsante «{label_part}» non trovato in: {[l for r in rows for l, _ in r]}")


def labels(token):
    return [l for r in TG.screens[token][1] for l, _ in r]


def wait_closed(token, s=2.0):
    """L'esito parte in un thread (close_ask poi send_others): si aspetta che lo siano entrambi."""
    import time
    end = time.monotonic() + s
    n = len(TG.others)
    while (token not in TG.closed or len(TG.others) == n) and time.monotonic() < end:
        time.sleep(0.02)


# ------------------------------------------------------------------ 1. menu: solo telecamere, presenza, programmazioni
reset()
t = open_menu()
text = TG.screens[t][0]
print(text, "\n", labels(t), "\n")
lab = labels(t)
check(not any("Notifiche" in l or "🔔" in l for l in lab), "nessun pulsante «🔔 Notifiche» nel menu")
check(not any("Alexa" in l for l in lab), "nessun pulsante Alexa (anche con un account Alexa pronto)")
check(lab == ["▶️ Avvia tutte", "⏹ Ferma tutte", "▶️ Avvia esterne", "⏹ Ferma esterne", "⏹ Ferma interne",
              "Scegli le telecamere…", "Presenza: accendi", "Chiudi"], f"pulsanti del menu: {lab}")
check(TG.menu_flags and all(TG.menu_flags), "il menu del bot e' mandato come menu (menu=True)")
check("Esterne" in text and "🟢 Cam est A" in text and "⚪️ Cam est B" in text and "🟢 EZVIZ 1" in text,
      "stato delle telecamere per posizione (EZVIZ = una sola voce)")
check("Cam da fare" in text.split("Da completare nelle Impostazioni:")[-1] and "Cam da fare:" not in text,
      "camera da completare solo fra quelle da completare")
# versione 2: la centrale configurata conta come allarme (non c'e' piu' allarme_tuya.attivo)
check("🚨 Allarme: in prova" in text and "Cam est A · allarme (prova)" in text,
      "allarme configurato: «in prova» e telecamera con l'allarme segnata")
# riassunto degli avvisi in sola lettura: dalle scelte della telecamera (versione 2)
check("• Cam est A: Telecamera accecata o oscurata → nessuna · Estraneo nella proprietà → Telegram, Alexa, Allarme"
      in text, "riassunto di Cam est A: l'accecamento spento non conta i suoi canali")
check("• EZVIZ 1: Telecamera accecata o oscurata → nessuna · Estraneo nella proprietà → nessuna" in text,
      "EZVIZ senza blocco «notifiche»: nessun canale")
check("⚠️ Non avvisa" in text.split("• Cam est A:")[1].split("• Cam est B:")[0],
      "avviso sotto la telecamera accesa che non avvisa (senza aree «dentro»)")
check("⚠️" not in text.split("• Cam est B:")[1].split("\n")[1], "niente avviso sotto la telecamera spenta")
check(all(len(f"{t}:{a}") <= 64 for r in comandi_bot.menu_buttons(load()) for _, a in r), "callback_data <= 64 byte")

# config non convertito: il riassunto non conta nessun canale (nessun evento parte)
old = copy.deepcopy(BASE_CFG)
old.pop("versione_impostazioni")
reset(old)
t = open_menu()
check("• Cam est A: Telecamera accecata o oscurata → nessuna · Estraneo nella proprietà → nessuna" in TG.screens[t][0],
      "config non convertito: nessun canale nel riassunto")

# ------------------------------------------------------------------ 2. accendere: niente conferma
reset()
t = open_menu()
press(t, "▶️ Avvia esterne")
wait_closed(t)
after = load()
check(cam(after, "Cam est B")["attiva"] is True and cam(after, "Cam est A")["attiva"] is True, "esterne accese")
check(without_attiva(after) == without_attiva(BASE_CFG), "nient'altro cambiato nel config (blocchi notifiche compresi)")
check((TMP / "config.json.bak").exists() and oct(CFG.stat().st_mode & 0o777) == "0o600", "copia .bak e chmod 600")
check(RESTARTS == [1], "sorveglianza.restart chiamato (servizio in funzione: niente; spento: lo accende)")
check(t in TG.closed and "Sorveglianza cambiata da @prova" in TG.closed[t] and "Accese: Cam est B" in TG.closed[t],
      "esito nel menu di chi ha scritto, senza schermata di conferma")
check(TG.others and TG.others[0][1] == "chat1", "esito agli altri (send_others senza chi ha scritto)")
check(sorveglianza.MARK.exists(), "segno per «Sorveglianza pronta»")
print(TG.closed[t], "\n")

# ------------------------------------------------------------------ 3. spegnere: conferma, «Annulla» torna al menu
reset()
t = open_menu()
before = CFG.read_bytes()
press(t, "⏹ Ferma esterne")
scr = TG.screens[t][0]
check("Spegnere questa telecamera?" in scr and "Cam est A" in scr, "conferma allo spegnimento")
check(not any("in corso" in l.lower() for l in labels(t)) and "In corso adesso" not in scr,
      "nessun avviso «in corso» prima di applicare")
press(t, "Annulla")
check(comandi_bot._menus[t]["schermata"] == "menu" and CFG.read_bytes() == before and not RESTARTS,
      "«Annulla»: torna al menu, file identico")
press(t, "⏹ Ferma esterne")
press(t, "Sì, spegni")
wait_closed(t)
after = load()
check(cam(after, "Cam est A")["attiva"] is False and cam(after, "EZVIZ 1 superiore")["attiva"] is True,
      "Cam est A spenta, interne intatte")
check(without_attiva(after) == without_attiva(BASE_CFG), "resto del config invariato")
check(RESTARTS == [1] and "Spente: Cam est A" in TG.closed.get(t, ""), "esito dello spegnimento")

# Ferma tutte: conferma piu' forte
reset()
t = open_menu()
press(t, "⏹ Ferma tutte")
check("Fermare tutta la sorveglianza?" in TG.screens[t][0], "«Ferma tutte»: conferma che non resta niente acceso")
press(t, "Sì, ferma tutto")
wait_closed(t)
check(not any(c.get("attiva") for c in load()["telecamere"]), "tutte spente")
check(not sorveglianza.MARK.exists() and "nessuna telecamera è accesa" in TG.closed.get(t, ""),
      "nessuna accesa: niente «Sorveglianza pronta», esito chiaro")

# ------------------------------------------------------------------ 4. «Scegli le telecamere…»
reset()
t = open_menu()
press(t, "Scegli le telecamere")
check("Scegli le telecamere" in TG.screens[t][0] and labels(t)[:3] == ["✅ Cam est A", "◻️ Cam est B", "✅ EZVIZ 1"],
      "scelta con spunte (EZVIZ = una voce, da completare esclusa)")
press(t, "Cam est B")
check("1 cambio da applicare" in TG.screens[t][0], "conteggio dei cambi")
press(t, "Cam est B")
check("Nessun cambio per ora." in TG.screens[t][0] and "Applica (nessun cambio)" in labels(t),
      "avanti e indietro: nessun cambio")
press(t, "Cam est B")
press(t, "Applica")
wait_closed(t)
check(cam(load(), "Cam est B")["attiva"] is True and RESTARTS == [1], "accensione dalla scelta senza conferma")
reset()
t = open_menu()
press(t, "Scegli le telecamere")
press(t, "EZVIZ 1")
press(t, "Applica")
check("Spegnere questa telecamera?" in TG.screens[t][0], "spegnimento dalla scelta: conferma")
press(t, "Sì, spegni")
wait_closed(t)
after = load()
check(cam(after, "EZVIZ 1 superiore")["attiva"] is False and cam(after, "EZVIZ 1 inferiore")["attiva"] is False,
      "EZVIZ: spenti entrambi gli obiettivi")
reset()
t = open_menu()
press(t, "Scegli le telecamere")
press(t, "Indietro")
check(comandi_bot._menus[t]["schermata"] == "menu" and "Scegli le telecamere…" in labels(t), "«Indietro» al menu")
press(t, "Chiudi")
check("Menu chiuso" in TG.closed.get(t, "") and t not in comandi_bot._menus, "«Chiudi»")

# ------------------------------------------------------------------ 5. presenza
reset()
t = open_menu()
press(t, "Presenza: accendi")
after = load()
check(after["simulazione_presenza"]["attiva"] is True and
      {k: v for k, v in after.items() if k != "simulazione_presenza"} ==
      {k: v for k, v in BASE_CFG.items() if k != "simulazione_presenza"}, "presenza accesa, resto invariato")
check("Simulazione presenza attivata da @prova" in TG.closed.get(t, "") and TG.others, "esito a chi ha scritto e agli altri")
t = open_menu()
check("Presenza: spegni" in labels(t), "poi il pulsante dice «spegni»")

# ------------------------------------------------------------------ 6. programmazione in corso: interrompi
P = {"id": "p1", "nome": "Notte", "attiva": True, "quando": {"modo": "ogni_giorno", "fascia": "sempre"},
     "telecamere": ["Cam est B"]}
reset({**BASE_CFG, "programmazioni": [P]})
t = open_menu()
check("⏹ Interrompi «Notte»" in labels(t), "pulsante «Interrompi» della programmazione in corso")
check("🗓 Programmazione «Notte» in corso" in TG.screens[t][0], "programmazione in corso nel testo")
press(t, "⏹ Interrompi «Notte»")
check("Programmazione «Notte» interrotta da @prova" in TG.closed.get(t, "") and not programmazioni.active(load()),
      "interrotta (stato in un file temporaneo)")

# ------------------------------------------------------------------ 7. menu senza niente da comandare
reset({**BASE_CFG, "telecamere": [], "simulazione_presenza": {}})
TG.direct.clear()
n_others = len(TG.others)
comandi_bot.show_menu("chat1")
check(TG.direct and TG.direct[-1][0] == "chat1" and len(TG.others) == n_others,
      "menu vuoto: risposta solo a chi ha scritto")

# ------------------------------------------------------------------ 11. Telegram configurato = sempre acceso
import threading  # noqa: E402
import time  # noqa: E402

for name, fn in REAL.items():
    setattr(telegram, name, fn)
NET = []


def fake_call(token, method, fields=None, files=None, timeout=60):
    NET.append((method, dict(fields or {})))
    if method in ("sendMessage", "editMessageText"):
        return {"ok": True, "result": {"message_id": len(NET)}}
    return {"ok": True, "result": []}


telegram._call = fake_call
telegram.CHATS = TMP / "telegram_chat.json"
telegram.CHATS.write_text(json.dumps({"prova": "111", "altro": "222"}))
# vecchia voce «attiva»: false rimasta nel file (config scritto a mano): non spegne piu' niente
TG_OLD_OFF = {"notifiche_telegram": {"attiva": False, "bot_token": "FINTO", "utenti": ["@prova", "@altro"]}}
TG_ON = {"notifiche_telegram": {"bot_token": "FINTO", "utenti": ["@prova", "@altro"]}}


def wait_net(n, s=2.0):
    end = time.monotonic() + s
    while len(NET) < n and time.monotonic() < end:
        time.sleep(0.02)


check(telegram.configured(TG_OLD_OFF) and telegram.configured(TG_ON) and telegram.notifications_on(TG_OLD_OFF),
      "vecchia «attiva»: false ignorata: Telegram configurato e acceso")
check(not telegram.configured({"notifiche_telegram": {"bot_token": "INSERISCI", "utenti": ["@prova"]}})
      and not telegram.configured({"notifiche_telegram": {"bot_token": "FINTO", "utenti": []}}),
      "non configurato: senza codice del bot o senza destinatari")
check(not telegram.bot_ready({"notifiche_telegram": {"bot_token": "FINTO",
                                                     "utenti": [{"utente": "@vicino", "telecamere": ["Cam est A"]}]}}),
      "senza un utente con i comandi il menu del bot non e' pronto")
check(not telegram.bot_ready({"notifiche_telegram": {"bot_token": "INSERISCI", "utenti": ["@prova"]}}),
      "senza codice del bot il bot non parte")
STARTED = []


class _NoThread:
    def __init__(self, target=None, **kw):
        self.target = target

    def start(self):
        STARTED.append(self.target)


real_thread = threading.Thread
for cfg_, expect, what in ((TG_OLD_OFF, True, "vecchia «attiva»: false: il lettore del bot parte"),
                           (TG_ON, True, "Telegram configurato: il lettore del bot parte"),
                           ({"notifiche_telegram": {"bot_token": "FINTO",
                                                    "utenti": [{"utente": "@solo_allarme", "allarme": True}]}},
                            True, "utenti senza comandi: parte (servono le risposte ai pulsanti dell'allarme)"),
                           ({"notifiche_telegram": {"bot_token": "INSERISCI", "utenti": ["@prova"]}},
                            False, "senza codice del bot: non parte")):
    STARTED.clear()
    telegram._poller_running = False
    threading.Thread = _NoThread
    try:
        telegram.start_poller(cfg_)
    finally:
        threading.Thread = real_thread
    check(bool(STARTED) == expect, what)
telegram._poller_running = False

NET.clear()
tok = telegram.ask(TG_OLD_OFF, "allarme?", [("Suona subito", "sos"), ("Annulla", "annulla")], lambda a, u: None,
                   need="allarme")
wait_net(2)
check(len([1 for m, _ in NET if m == "sendMessage"]) == 2 and tok in telegram._asks,
      "vecchia «attiva»: false: la domanda dell'allarme arriva a tutti")
telegram.finish_ask(tok)
NET.clear()
tok = telegram.ask(TG_ON, "menu", [("A", "a")], lambda a, u: None, only=["111"], menu=True)
wait_net(1)
check([f.get("chat_id") for m, f in NET if m == "sendMessage"] == ["111"] and tok in telegram._asks,
      "il menu arriva solo a chi ha scritto")
telegram.finish_ask(tok)
NET.clear()
telegram.send_others(TG_OLD_OFF, "esito", "111")
check([f.get("chat_id") for m, f in NET if m == "sendMessage"] == ["222"], "esito agli altri destinatari")

# «Sorveglianza pronta» dopo un cambio dal bot: messaggio di servizio, parte anche con la vecchia «attiva»: false
import anteprima  # noqa: E402
SENT_ALL = []
telegram._send_all = lambda *a, **k: SENT_ALL.append(a)
real_connected = anteprima.connected
anteprima.connected = lambda: ["Cam est A", "EZVIZ 1 superiore", "EZVIZ 1 inferiore"]
try:
    reset()
    cfg_old = load()
    cfg_old["notifiche_telegram"]["attiva"] = False
    comandi_bot.MARK.write_text("x")
    comandi_bot.after_start(cfg_old, ["Cam est A"])
    end = time.monotonic() + 3
    while comandi_bot.MARK.exists() and time.monotonic() < end:
        time.sleep(0.02)
    msg = SENT_ALL[0][2]["text"] if SENT_ALL else ""
    check(not comandi_bot.MARK.exists() and msg.startswith("Sorveglianza pronta. Telecamere collegate: Cam est A, EZVIZ 1"),
          f"«Sorveglianza pronta» inviato, segno tolto ({msg!r})")
finally:
    anteprima.connected = real_connected
    telegram._send_all = REAL["_send_all"]

# ------------------------------------------------------------------ 12. programmazioni: solo il quando
P2 = {**P, "servizi": {"notifica_telegram": True, "notifica_alexa": True, "allarme_intrusione": True,
                       "azioni_tuya": True}}         # vecchia voce: ignorata
cfg13 = {**copy.deepcopy(BASE_CFG), "programmazioni": [P2]}
real_state = programmazioni._state
programmazioni._state = lambda: {}          # mai il file di stato vero
try:
    over = programmazioni.overlay(cfg13)
    b = cam(over, "Cam est B")
    check(b["attiva"] is True and cam(cfg13, "Cam est B")["attiva"] is False, "la programmazione accende la telecamera")
    check(b["notifiche"] == cam(cfg13, "Cam est B")["notifiche"] and "allarme_intrusione" not in b
          and "notifica_telegram" not in b, "blocco «notifiche» della telecamera invariato, vecchi «servizi» ignorati")
    check(notifiche.wants(over, b, "estraneo", "telegram") and notifiche.wants(over, b, "estraneo", "automazioni")
          and not notifiche.wants(over, b, "estraneo", "allarme") and not notifiche.wants(over, b, "estraneo", "alexa"),
          "gli avvisi sono quelli scelti sulla telecamera")
    check(cam(over, "Cam est A") == cam(cfg13, "Cam est A"), "le altre telecamere non cambiano")
    import datetime as _dt  # noqa: E402
    txt = programmazioni._start_text(cfg13, P2, "Notte", _dt.datetime.now())
    check("telecamere in analisi Cam est B" in txt and "scelti su ogni telecamera" in txt,
          "avviso di inizio: quali telecamere, avvisi decisi dalla telecamera")
finally:
    programmazioni._state = real_state

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print()
print("TUTTO OK" if not FAILS else f"{len(FAILS)} PROVE FALLITE: {FAILS}")
sys.exit(1 if FAILS else 0)
