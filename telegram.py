"""Notifiche Telegram (Bot API, solo libreria standard).

config.json -> "notifiche_telegram": {bot_token, utenti: ["@nome", ...], ...}; per camera il canale «telegram»
degli eventi «estraneo» e «accecamento» in camera["notifiche"] (notifiche.py; ripiego: la vecchia voce
"notifica_telegram"). Dal 26/11 solo_persone_confermate e intervallo_minimo_foto_secondi non contano piu': inviano solo
quei due eventi, con la pausa per evento e camera (pausa_minuti dell'evento sulla telecamera).

Un bot puo' scrivere a una persona solo dopo che questa ha aperto il bot e premuto Avvia, e solo tramite il
suo numero di chat. Il nome utente scritto nelle Impostazioni viene quindi abbinato alla chat leggendo i
messaggi ricevuti dal bot (getUpdates); l'abbinamento resta in CODE/telegram_chat.json. In "utenti" si puo'
scrivere anche direttamente un numero di chat.

«Notifiche attive» spento (26/11, decisione 12 dell'autore): spegne le notifiche (foto, spezzoni, domande d'allarme e delle
automazioni, messaggi di servizio, messaggi agli altri destinatari), NON il menu del bot. Il lettore delle risposte parte
anche con l'interruttore spento se c'e' il codice del bot e almeno un utente con i comandi (bot_ready): chi scrive al bot
riceve il menu e le sue risposte (solo nella sua chat); le domande con pulsanti che non sono del menu non partono
(ask senza menu=True) e quindi nessun pulsante dell'allarme o delle automazioni diventa premibile.

Uso da terminale:
  .venv/bin/python telegram.py --prova      abbina gli utenti e manda un messaggio di prova (usato dalle Impostazioni)
  .venv/bin/python telegram.py --verifica   bot e destinatari collegati, SENZA inviare messaggi (una riga JSON)
"""
import json
import logging
import mimetypes
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
CONFIG = percorsi.config()
CHATS = percorsi.dato("telegram_chat.json")   # nome utente (minuscolo, senza @) -> chat_id
_lock = threading.Lock()
_poller_running = False
_asks: dict[str, dict] = {}            # token -> {handler, messages: [(chat, message_id)], scade}
_seen_cq: dict[str, float] = {}         # callback_query gia' elaborate (riconsegnate dopo un riavvio): id -> ora
_text_handler = None                   # messaggio scritto al bot da un utente configurato (menu comandi)
API = "https://api.telegram.org/bot{token}/{method}"
MAX_VIDEO = 49 * 1024 * 1024   # limite dei bot: 50 MB per file
ASK_SEND_S = 25                # domanda con pulsanti: nuovi tentativi di invio al massimo per 25 s
log = logging.getLogger("sentiavms")


def settings(cfg: dict) -> dict:
    return cfg.get("notifiche_telegram") or {}


PERMS = ("allarme", "automazioni", "comandi", "classifica", "sessione")


def user_entries(cfg: dict) -> list[dict]:
    """Utenti con i permessi (21/11, classificazione collaborativa con i vicini). Una voce di solo testo («@nome», come
    prima) ha tutti i permessi e vede tutte le telecamere. Una voce oggetto: {utente, nome, allarme, automazioni, comandi,
    classifica, sessione, telecamere: «tutte» o [nomi], persona}: i permessi assenti valgono «no» (tranne classifica: si').
    «sessione» (promemoria su Telegram degli eventi da classificare) vale solo se scritto, anche per le voci di testo."""
    out = []
    for u in settings(cfg).get("utenti", []):
        full = isinstance(u, str)
        e = {"utente": u} if full else (dict(u) if isinstance(u, dict) else None)
        if not e:
            continue
        name = str(e.get("utente", "")).strip()
        if not name or "INSERISCI" in name:
            continue
        e["utente"] = name
        for k in ("allarme", "automazioni", "comandi"):
            e[k] = True if full else bool(e.get(k, False))
        e["classifica"] = True if full else bool(e.get("classifica", True))
        # promemoria della sessione forense: compito assegnato da chi configura gli utenti, mai implicito (21/11,
        # l'autore): nemmeno le voci di solo testo lo ricevono senza la spunta
        e["sessione"] = False if full else bool(e.get("sessione", False))
        # telecamere: «tutte» solo se scritto esplicitamente (o per chi ha i comandi senza elenco); un vicino senza
        # elenco non vede nulla (revisione del 21/11: mai foto delle interne per sbaglio)
        tl = e.get("telecamere")
        if full or tl == "tutte" or tl == ["tutte"] or (tl is None and e["comandi"]):
            e["telecamere"] = "tutte"
        else:
            e["telecamere"] = [str(x) for x in tl] if isinstance(tl, list) else []
        out.append(e)
    return out


_LENS = re.compile(r" (obiettivo \d+|superiore|inferiore)$")     # come sorveglianza.LENS (obiettivi delle EZVIZ)


def sees(entry: dict, camera: str | None) -> bool:
    """L'utente vede gli eventi di questa telecamera? Nome esatto della camera o della camera fisica (EZVIZ a 2
    obiettivi: «EZVIZ 1 superiore» -> «EZVIZ 1»); mai per prefisso («Telecamera 1» non e' «Telecamera 12»)."""
    tl = entry.get("telecamere", "tutte")
    if camera is None or tl == "tutte":
        return True
    return camera in tl or _LENS.sub("", camera) in tl


def users(cfg: dict) -> list[str]:
    return [e["utente"] for e in user_entries(cfg)]


def configured(cfg: dict) -> bool:
    """Notifiche Telegram attive: interruttore, codice del bot, almeno un destinatario."""
    s = settings(cfg)
    tok = str(s.get("bot_token", "")).strip()
    return bool(tok) and "INSERISCI" not in tok and bool(users(cfg))     # nessun interruttore (versione 2, 2/12)


def notifications_on(cfg: dict) -> bool:
    """Telegram configurato = canale sempre acceso (2/12): nessun interruttore «Notifiche attive»."""
    return True


def bot_ready(cfg: dict) -> bool:
    """Menu del bot utilizzabile anche con le notifiche spente (decisione 12): codice del bot e almeno un utente con i
    comandi."""
    tok = str(settings(cfg).get("bot_token", "")).strip()
    return bool(tok) and "INSERISCI" not in tok and any(e.get("comandi") for e in user_entries(cfg))


def _key(u: str) -> str:
    return u.strip().lstrip("@").lower()


def _learn(known: dict, item: dict):
    m = item.get("message") or item.get("my_chat_member") or {}
    chat, frm = m.get("chat") or {}, m.get("from") or {}
    name = chat.get("username") or frm.get("username")
    if name and chat.get("id") is not None and chat.get("type", "private") == "private":
        known[_key(name)] = str(chat["id"])


def resolve(cfg: dict, need: str | None = None, camera: str | None = None) -> tuple[list[str], list[str]]:
    """(chat da usare, utenti non ancora abbinati: devono aprire il bot e premere Avvia). need = permesso richiesto
    (allarme / automazioni / comandi / classifica / sessione), camera = solo chi vede quella telecamera."""
    with _lock:
        try:
            known = json.loads(CHATS.read_text())
        except Exception:
            known = {}
        wanted = [e["utente"] for e in user_entries(cfg) if (need is None or e.get(need)) and sees(e, camera)]
        missing = [u for u in wanted if not u.lstrip("-").isdigit() and _key(u) not in known]
        if missing and not _poller_running:
            # se il servizio sta gia' leggendo i messaggi (409), gli abbinamenti li scrive lui nel file
            try:   # rete assente o bot non configurato: si va avanti con gli abbinamenti noti (un allarme non si blocca)
                upd = _call(settings(cfg)["bot_token"], "getUpdates", {"timeout": 0})
                for item in upd.get("result", []):
                    _learn(known, item)
                CHATS.write_text(json.dumps(known, indent=2))
                CHATS.chmod(0o600)
            except Exception as e:
                log.warning("Telegram: abbinamenti dei destinatari non aggiornati: %s", e)
        chats, still = [], []
        for u in wanted:
            if u.lstrip("-").isdigit():
                chats.append(u)
            elif _key(u) in known:
                chats.append(known[_key(u)])
            else:
                still.append(u)
        return chats, still


def resolve_one(cfg: dict, user: str) -> str | None:
    """Chat di un utente (nome o numero), se abbinato."""
    if user.lstrip("-").isdigit():
        return user
    try:
        return json.loads(CHATS.read_text()).get(_key(user))
    except Exception:
        return None


def chat_entry(cfg: dict, chat: str) -> dict | None:
    """Utente (con i permessi) a cui corrisponde una chat."""
    try:
        known = json.loads(CHATS.read_text())
    except Exception:
        known = {}
    for e in user_entries(cfg):
        u = e["utente"]
        if (u.lstrip("-").isdigit() and u == str(chat)) or known.get(_key(u)) == str(chat):
            return e
    return None


def _call(token: str, method: str, fields: dict | None = None, files: dict | None = None, timeout=60) -> dict:
    url = API.format(token=token.strip(), method=method)
    if files:
        boundary = uuid.uuid4().hex
        body = bytearray()
        for k, v in (fields or {}).items():
            v = v if isinstance(v, str) else json.dumps(v)     # es. reply_markup (dizionario) nel multipart
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k, (fname, data) in files.items():
            ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{fname}\"\r\n"
                     f"Content-Type: {ctype}\r\n\r\n").encode()
            body += data + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(url, data=bytes(body), headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        req = urllib.request.Request(url, data=json.dumps(fields or {}).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except Exception:
            return {"ok": False, "description": f"HTTP {e.code}"}


def _send_all(cfg: dict, method: str, fields: dict, files: dict | None = None, what: str = "",
              need: str | None = "comandi", camera: str | None = None, skip_need: str | None = None):
    """need: permesso richiesto (predefinito «comandi»: i messaggi di servizio non vanno ai vicini che collaborano);
    None con camera = notifiche degli eventi a chi vede quella telecamera; skip_need = esclusi quelli che hanno quel
    permesso (es. la foto senza pulsanti a chi non vota, mentre chi vota la riceve con i pulsanti)."""
    s = settings(cfg)
    chats, missing = resolve(cfg, need, camera)
    if skip_need:
        drop = set(resolve(cfg, skip_need, camera)[0])
        chats = [c for c in chats if c not in drop]
    for u in missing:
        log.warning("Telegram: %s non ha ancora aperto il bot e premuto Avvia: non riceve le notifiche", u)
    field = next(iter(files)) if files else None
    file_id = None   # foto/video gia' caricati col primo invio: agli altri destinatari si manda solo il riferimento
    for chat in chats:
        use_id = file_id
        for attempt in range(3):
            try:
                if use_id:
                    r = _call(s["bot_token"], method, {**fields, "chat_id": chat, field: use_id})
                else:
                    r = _call(s["bot_token"], method, {**fields, "chat_id": chat}, files)
                if r.get("ok"):
                    log.info("Telegram: %s consegnato", what)
                    if field and not file_id:
                        file_id = _file_id(r.get("result") or {}, field)
                    break
                log.warning("Telegram %s a %s non inviato: %s", what, chat, r.get("description"))
                if use_id and r.get("error_code") == 400:
                    use_id = None   # riferimento non accettato: al prossimo tentativo si ricarica il file
                    continue        # (401/403/404 = chat o token: errore definitivo qui sotto, niente ricarica)
                if r.get("error_code") in (400, 401, 403, 404):
                    break  # errore definitivo (token o chat sbagliati): inutile riprovare
            except Exception as e:
                log.warning("Telegram %s a %s: %s (tentativo %d)", what, chat, e, attempt + 1)
            time.sleep(3 * (attempt + 1))


def _file_id(res: dict, field: str) -> str | None:
    """Riferimento del file appena caricato (foto: la misura piu' grande), per non ricaricarlo a ogni chat."""
    v = res.get(field)
    if isinstance(v, list) and v:
        v = v[-1]
    if isinstance(v, dict) and v.get("file_id"):
        return str(v["file_id"])
    return None   # es. video diventato documento: si ricarica il file come prima


_sending = 0                       # invii di send_async in corso (foto, spezzoni, messaggi): per wait_sends
_sending_cv = threading.Condition()   # lucchetto proprio: _lock resta occupato da resolve() anche durante la rete


def _sending_done():
    global _sending
    with _sending_cv:
        _sending = max(0, _sending - 1)
        _sending_cv.notify_all()


def _send_tracked(*args):
    try:
        _send_all(*args)
    except Exception as e:   # es. abbinamento delle chat non riuscito in resolve()
        log.warning("Telegram: invio non riuscito: %s", e)
    finally:
        _sending_done()


def send_async(cfg: dict, method: str, fields: dict, files: dict | None = None, what: str = "",
               need: str | None = "comandi", camera: str | None = None, skip_need: str | None = None):
    """Invio in un thread a parte: la rete non deve mai rallentare il riconoscimento."""
    global _sending
    with _sending_cv:
        _sending += 1            # prima di avviare il thread: wait_sends chiamata subito dopo lo vede gia'
    try:
        threading.Thread(target=_send_tracked, args=(cfg, method, fields, files, what, need, camera, skip_need),
                         daemon=True).start()
    except Exception:
        _sending_done()
        raise


def wait_sends(max_s: float = 5.0) -> int:
    """Arresto del servizio: aspetta al massimo max_s secondi che finiscano gli invii di send_async in corso (foto e
    spezzoni delle chiusure all'arresto: i thread daemon morirebbero a meta' con il processo). Restituisce quanti
    invii non sono finiti; non solleva mai eccezioni."""
    try:
        end = time.monotonic() + max(0.0, float(max_s))
        with _sending_cv:
            while _sending > 0:
                left = end - time.monotonic()
                if left <= 0:
                    break
                _sending_cv.wait(left)
            left_n = _sending
        if left_n:
            log.warning("Telegram: %d invii non finiti all'arresto", left_n)
        return left_n
    except Exception as e:
        log.warning("Telegram: attesa degli invii non riuscita: %s", e)
        return 0


def notify_photo(cfg: dict, photo: Path, caption: str, camera: str | None = None, skip_need: str | None = None):
    # letto subito: il file viene poi rinominato col verdetto; va a chi vede la telecamera
    send_async(cfg, "sendPhoto", {"caption": caption}, {"photo": (photo.name, photo.read_bytes())}, "foto", None, camera,
               skip_need)


def notify_video(cfg: dict, video: Path, caption: str, camera: str | None = None, skip_need: str | None = None):
    if video.stat().st_size > MAX_VIDEO:
        send_async(cfg, "sendMessage", {"text": caption + "\n" + t("(spezzone troppo grande per Telegram: lo trovi sul Mac in «Eventi e registrazioni»)")}, None,
                   "messaggio", None, camera, skip_need)
    else:
        send_async(cfg, "sendVideo", {"caption": caption, "supports_streaming": "true"},
                   {"video": (video.name, video.read_bytes())}, "video", None, camera, skip_need)


# --------------------------------------------------------------------------- pulsanti e risposte
def ask(cfg: dict, text: str, buttons: list, handler, ttl: float = 900, photo: Path | None = None,
        only: list[str] | None = None, need: str = "comandi", hints: dict | None = None, menu: bool = False) -> str:
    """Messaggio con pulsanti a tutti i destinatari. handler(azione, utente) viene chiamato alla prima
    pressione di un pulsante (azione = secondo elemento della coppia). buttons = [(etichetta, azione), ...] su una
    riga, oppure [[...], [...]] su piu' righe. hints = {prefisso dell'azione (prima di «:»): testo} mostrato sul
    telefono al tocco al posto di «Ricevuto» (es. pulsanti che sono solo titoli). Restituisce il token della domanda.
    menu=True: menu del bot (comandi_bot), mandato anche con «Notifiche attive» spento. Le altre domande (allarme,
    automazioni) con l'interruttore spento non partono e non restano in ascolto: nessun pulsante premibile."""
    token = uuid.uuid4().hex[:10]
    s = settings(cfg)
    rows = buttons if buttons and isinstance(buttons[0], list) else [buttons]
    markup = {"inline_keyboard": [[{"text": label, "callback_data": f"{token}:{action}"} for label, action in row]
                                  for row in rows]}
    entry = {"handler": handler, "messages": [], "scade": time.time() + ttl, "cfg": cfg, "fatto": False, "need": need,
             "text": text, "hints": hints or {}}   # testo originale: resta nel messaggio quando la domanda scade o il servizio si riavvia
    _asks[token] = entry
    chats, _ = resolve(cfg, need)
    if only is not None:
        chats = [c for c in chats if c in only]
    log.info("Telegram: domanda con pulsanti a %d chat (%s)", len(chats), ", ".join("…" + c[-4:] for c in chats))

    def send():
        # un errore di rete su una chat non deve far perdere la domanda (allarme!) ne' alle altre chat: un giro su
        # tutte, poi al massimo 2 nuovi tentativi per quelle fallite, entro ASK_SEND_S (le automazioni dopo 30 s
        # tornano alla durata senza Telegram)
        t0 = time.monotonic()
        pending, why = list(chats), {}
        for attempt in range(3):
            failed, wait = [], 0.0
            for chat in pending:
                if entry["fatto"]:
                    return                          # domanda gia' chiusa: niente messaggi nuovi con pulsanti
                limit = 10.0 if attempt == 0 else max(3.0, min(10.0, ASK_SEND_S - (time.monotonic() - t0)))
                try:
                    r = _call(s["bot_token"], "sendMessage", {"chat_id": chat, "text": text, "reply_markup": markup},
                              timeout=limit)
                except Exception as e:
                    r = {"ok": False, "description": str(e)}
                if r.get("ok"):
                    entry["messages"].append((chat, r["result"]["message_id"]))
                    continue
                why[chat] = r.get("description")
                if r.get("error_code") in (400, 401, 403, 404):
                    log.warning("Telegram: domanda non inviata a %s: %s", chat, why[chat])
                    continue                        # errore definitivo: inutile riprovare
                failed.append(chat)
                retry = (r.get("parameters") or {}).get("retry_after")
                wait = max(wait, float(retry) if retry else 2.0 * (attempt + 1))
            pending = failed
            left = ASK_SEND_S - (time.monotonic() - t0)
            if not pending or attempt == 2 or entry["fatto"] or wait >= left:
                break
            log.info("Telegram: domanda non ancora inviata a %s, nuovo tentativo fra %.0f s",
                     ", ".join(pending), wait)
            time.sleep(wait)
        for chat in pending:
            log.warning("Telegram: domanda non inviata a %s: %s", chat, why.get(chat))
        log.info("Telegram: domanda consegnata a %d chat su %d", len(entry["messages"]), len(chats))
    threading.Thread(target=send, daemon=True).start()
    return token


def _markup(token: str, buttons: list) -> dict:
    rows = buttons if buttons and isinstance(buttons[0], list) else [buttons]
    return {"inline_keyboard": [[{"text": label, "callback_data": f"{token}:{action}"} for label, action in row]
                                for row in rows]}


def update_ask(token: str, text: str, buttons: list, ttl: float = 600):
    """Cambia testo e pulsanti di una domanda ancora aperta (menu a piu' schermate) e ne allunga la scadenza."""
    entry = _asks.get(token)
    if not entry:
        return
    entry["scade"] = time.time() + ttl
    entry["text"] = text
    tok = settings(entry["cfg"]).get("bot_token", "")
    for chat, mid in list(entry["messages"]):
        try:   # mai eccezioni: un errore di rete su un messaggio non ferma chi chiama
            r = _call(tok, "editMessageText", {"chat_id": chat, "message_id": mid, "text": text,
                                               "reply_markup": _markup(token, buttons)})
        except Exception as e:
            r = {"ok": False, "description": str(e)}
        if not r.get("ok") and "not modified" not in str(r.get("description", "")):
            log.warning("Telegram: menu non aggiornato per la chat %s: %s", chat, r.get("description"))


def ask_media(cfg: dict, path: Path, caption: str, buttons: list, handler, ttl: float, kind: str = "photo",
              on_expire=None, info: dict | None = None, silent: bool = False, on_sent=None,
              need: str = "classifica", camera: str | None = None) -> str:
    """Foto o video con pulsanti a tutti i destinatari (classificazione degli eventi, 21/11). handler(azione, utente,
    chat, message_id, callback_id, token) riceve TUTTI i dettagli e risponde da se' al pulsante (answer_button).
    on_expire(token) viene chiamato alla scadenza al posto della chiusura generica (aggiorna i messaggi e chiama
    finish_ask). Il file e' letto subito (poi viene rinominato)."""
    token = uuid.uuid4().hex[:10]
    s = settings(cfg)
    data = path.read_bytes()
    method, field = ("sendVideo", "video") if kind == "video" else ("sendPhoto", "photo")
    entry = {"handler": handler, "messages": [], "scade": time.time() + ttl, "cfg": cfg, "fatto": False,
             "full": True, "media": True, "on_expire": on_expire, "info": info or {}, "lock": threading.Lock(),
             "on_sent": on_sent, "need": need, "camera": camera}
    _asks[token] = entry
    chats, _ = resolve(cfg, need, camera)
    markup = _markup(token, buttons)

    def send():
        file_id = None
        for chat in chats:
            fields = {"chat_id": chat, "caption": caption, "reply_markup": markup}
            if silent:
                fields["disable_notification"] = "true"
            if kind == "video":
                fields["supports_streaming"] = "true"
            for attempt in range(3):
                try:
                    if file_id:
                        r = _call(s["bot_token"], method, {**fields, field: file_id})
                    else:
                        r = _call(s["bot_token"], method, fields, {field: (path.name, data)})
                except Exception as e:
                    r = {"ok": False, "description": str(e)}
                if r.get("ok"):
                    res = r["result"]
                    entry["messages"].append((chat, res["message_id"]))
                    try:
                        file_id = file_id or (res["photo"][-1]["file_id"] if kind != "video" else res["video"]["file_id"])
                    except Exception:
                        pass
                    break
                retry = ((r.get("parameters") or {}).get("retry_after"))
                log.warning("Telegram: %s con pulsanti non inviato a %s: %s", field, chat, r.get("description"))
                if r.get("error_code") in (400, 401, 403, 404):
                    break
                time.sleep(float(retry) if retry else 3 * (attempt + 1))
        cb = entry.get("on_sent")
        if cb:
            try:
                cb(token, list(entry["messages"]))
            except Exception as e:
                log.warning("Telegram: dopo l'invio: %s", e)
    threading.Thread(target=send, daemon=True).start()
    return token


def register(token: str, cfg: dict, messages: list, handler, scade: float, on_expire=None, info: dict | None = None):
    """Rimette in ascolto una domanda con pulsanti ricostruita dal registro (dopo un riavvio del servizio)."""
    _asks[token] = {"handler": handler, "messages": [tuple(m) for m in messages], "scade": scade, "cfg": cfg,
                    "fatto": False, "full": True, "media": True, "on_expire": on_expire, "info": info or {},
                    "lock": threading.Lock(), "need": "classifica"}


def entry(token: str) -> dict | None:
    return _asks.get(token)


def edit_ask(token: str, caption: str, buttons: list | None = None, only: list | None = None,
             others_caption: str | None = None):
    """Cambia didascalia (o testo) e pulsanti di una domanda aperta. only = messaggi [(chat, id)] che ricevono i
    pulsanti; agli altri va others_caption senza pulsanti. Mai eccezioni."""
    e = _asks.get(token)
    if not e:
        return
    tok = settings(e["cfg"]).get("bot_token", "")
    for chat, mid in list(e["messages"]):
        mine = only is None or (chat, mid) in [tuple(x) for x in only]
        if not mine and others_caption is None:
            continue                            # voto collaborativo: si aggiorna solo il messaggio di chi vota
        text = caption if mine else others_caption
        fields = {"chat_id": chat, "message_id": mid,
                  "reply_markup": _markup(token, buttons) if (buttons and mine) else {"inline_keyboard": []}}
        if e.get("media"):
            fields["caption"] = text
            method = "editMessageCaption"
        else:
            fields["text"] = text
            method = "editMessageText"
        for attempt in range(3):
            try:
                r = _call(tok, method, fields)
            except Exception as ex:
                r = {"ok": False, "description": str(ex)}
            if r.get("ok") or "not modified" in str(r.get("description", "")):
                break
            retry = (r.get("parameters") or {}).get("retry_after")
            if r.get("error_code") == 429 and retry:
                time.sleep(min(float(retry), 30))   # limite di Telegram: si aspetta e si riprova
                continue
            log.warning("Telegram: messaggio non aggiornato per la chat %s: %s", chat, r.get("description"))
            break


def finish_ask(token: str):
    """Toglie la domanda dall'elenco di quelle in ascolto (i messaggi restano come sono)."""
    e = _asks.pop(token, None)
    if e:
        e["fatto"] = True


def hold(token: str | None):
    """Esito gia' deciso, chiusura su Telegram piu' tardi (es. dopo l'SOS): da ora le pressioni ricevono «gia'
    chiusa» e la scadenza non la chiude piu' (la chiude close_ask). Senza rete."""
    e = _asks.get(token or "")
    if e:
        e["fatto"] = True
        e["scade"] = float("inf")


def answer_button(cfg: dict, callback_id: str, text: str = ""):
    try:
        _call(settings(cfg).get("bot_token", ""), "answerCallbackQuery",
              {"callback_query_id": callback_id, "text": text[:190]}, timeout=15)
    except Exception:
        pass


def send_others(cfg: dict, text: str, except_chat: str | None, need: str = "comandi"):
    """Messaggio nuovo a tutti i destinatari tranne uno (chi ha fatto il cambio lo vede gia' nel suo menu). Con
    «Notifiche attive» spento non parte (e' una notifica agli altri: chi ha fatto il cambio lo vede nel suo menu)."""
    chats, _ = resolve(cfg, need)
    tok = settings(cfg)["bot_token"]
    for chat in chats:
        if chat != except_chat:
            try:
                r = _call(tok, "sendMessage", {"chat_id": chat, "text": text})
            except Exception as e:
                r = {"ok": False, "description": str(e)}
            if not r.get("ok"):
                log.warning("Telegram: messaggio non inviato alla chat %s: %s", chat, r.get("description"))


def delivered(token: str | None) -> bool:
    """La domanda e' arrivata ad almeno un destinatario (pulsanti utilizzabili)."""
    e = _asks.get(token or "")
    return bool(e and e["messages"])


def close_ask(token: str, text: str):
    """Chiude la domanda: toglie i pulsanti e aggiorna il testo su tutti i telefoni. Se e' stata chiusa da un
    pulsante e l'avevano ricevuta piu' persone, agli altri arriva anche un messaggio nuovo con l'esito (la modifica
    di un messaggio non fa suonare il telefono). Scelta dell'autore 19/11: notifiche a tutti, pulsanti alla prima risposta
    tolti a tutti con l'esito."""
    entry = _asks.pop(token, None)
    if not entry:
        return
    entry["fatto"] = True
    tok = settings(entry["cfg"]).get("bot_token", "")
    # mai eccezioni: chi chiama (es. l'allarme) va avanti anche se un messaggio non si aggiorna
    for chat, mid in list(entry["messages"]):
        try:
            r = _call(tok, "editMessageText", {"chat_id": chat, "message_id": mid, "text": text})
        except Exception as e:
            r = {"ok": False, "description": str(e)}
        if not r.get("ok") and "not modified" not in str(r.get("description", "")):
            log.warning("Telegram: pulsanti non tolti per la chat %s: %s", chat, r.get("description"))
    presser = entry.get("premuto_da_chat")
    if presser:
        for chat, _ in list(entry["messages"]):
            if chat != presser:
                try:
                    r = _call(tok, "sendMessage", {"chat_id": chat, "text": text})
                except Exception as e:
                    r = {"ok": False, "description": str(e)}
                if not r.get("ok"):
                    log.warning("Telegram: esito non inviato alla chat %s: %s", chat, r.get("description"))


def close_all(note: str | None = None, max_s: float = 5.0):
    """Arresto del servizio: le domande con pulsanti ancora aperte (allarme, avvisi delle automazioni, menu del bot)
    vivono solo in memoria e dopo il riavvio non valgono piu'. Si tolgono i pulsanti lasciando il testo originale con
    la nota in fondo; si aspetta al massimo max_s secondi (l'arresto non deve bloccarsi per la rete)."""
    note = (note or t("Servizio fermato o riavviato alle {ora}: questa domanda non vale più (per l'allarme usa l'app della centrale).",
                      ora=time.strftime('%H:%M'))).strip()
    todo = []
    for tok_, e in list(_asks.items()):
        if e.get("full"):
            continue                             # classificazione: la chiude classifica.close_open all'avvio
        if _asks.pop(tok_, None) is None:
            continue
        e["fatto"] = True
        if e["messages"]:
            todo.append(e)
    if not todo:
        return
    deadline = time.monotonic() + max_s

    def run():
        for e in todo:
            tok = settings(e["cfg"]).get("bot_token", "")
            text = f"{e['text']}\n\n{note}" if e.get("text") else note
            for chat, mid in list(e["messages"]):
                left = deadline - time.monotonic()
                if left <= 0.2:
                    return
                try:
                    r = _call(tok, "editMessageText", {"chat_id": chat, "message_id": mid, "text": text},
                              timeout=max(0.5, left))
                except Exception as ex:
                    r = {"ok": False, "description": str(ex)}
                if not r.get("ok") and "not modified" not in str(r.get("description", "")):
                    log.warning("Telegram: pulsanti non tolti per la chat %s all'arresto: %s", chat, r.get("description"))
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(max_s)
    log.info("Telegram: %d domande con pulsanti chiuse per il riavvio del servizio", len(todo))


def send_text(cfg: dict, text: str, need: str = "comandi"):
    """Messaggio di servizio: solo a chi ha il permesso (predefinito «comandi»)."""
    send_async(cfg, "sendMessage", {"text": text}, None, "messaggio", need)


def send_to(cfg: dict, chat: str, text: str):
    try:
        _call(settings(cfg)["bot_token"], "sendMessage", {"chat_id": chat, "text": text})
    except Exception as e:
        log.warning("Telegram: messaggio non inviato alla chat %s: %s", chat, e)


def on_text(handler):
    """handler(chat) viene chiamato quando un utente configurato scrive un messaggio al bot."""
    global _text_handler
    _text_handler = handler


def start_poller(cfg: dict):
    """Legge di continuo le risposte al bot (pulsanti) e impara gli abbinamenti nome utente -> chat."""
    global _poller_running
    if _poller_running or not (configured(cfg) or bot_ready(cfg)):
        return                       # con le notifiche spente basta il menu del bot (decisione 12)
    _poller_running = True

    def run():
        tok = settings(cfg)["bot_token"].strip()
        offset = None
        while True:
            try:
                fields = {"timeout": 25, "allowed_updates": ["message", "callback_query"]}
                if offset is not None:
                    fields["offset"] = offset
                r = _call(tok, "getUpdates", fields, timeout=40)
                if not r.get("ok"):
                    time.sleep(5)
                    continue
                for item in r.get("result", []):
                    offset = item["update_id"] + 1
                    if item.get("message"):
                        with _lock:
                            try:
                                known = json.loads(CHATS.read_text())
                            except Exception:
                                known = {}
                            _learn(known, item)
                            CHATS.write_text(json.dumps(known, indent=2))
                            CHATS.chmod(0o600)
                        chat = str((item["message"].get("chat") or {}).get("id", ""))
                        if _text_handler and item["message"].get("text"):
                            if chat in resolve(cfg, "comandi")[0]:
                                threading.Thread(target=_text_handler, args=(chat,), daemon=True).start()
                            elif chat in resolve(cfg, None)[0]:
                                # vicino che collabora: niente menu (comandi della casa), solo una spiegazione
                                threading.Thread(target=send_to, args=(cfg, chat, t(
                                    "Ricevi le foto degli eventi delle telecamere che ti sono state condivise. Grazie!")),
                                    daemon=True).start()
                            else:
                                log.warning("Telegram: messaggio da una chat non autorizzata (%s): ignorato", chat)
                    cq = item.get("callback_query")
                    if cq:
                        _on_button(tok, cfg, cq)
                for tok_, e in list(_asks.items()):  # domande scadute
                    if time.time() > e["scade"]:
                        if e.get("on_expire"):
                            e["scade"] = float("inf")      # on_expire aggiorna i messaggi e poi chiama finish_ask
                            threading.Thread(target=e["on_expire"], args=(tok_,), daemon=True).start()
                        else:
                            # testo originale (camera, ora) + esito: la cronologia resta leggibile
                            close_ask(tok_, f"{e['text']}\n\n" + t("(scaduta: nessuna risposta in tempo)") if e.get("text")
                                      else t("(scaduto) nessuna risposta in tempo"))
            except Exception as e:
                log.warning("Telegram: lettura risposte: %s", e)
                time.sleep(5)
    threading.Thread(target=run, daemon=True).start()


def _on_button(tok: str, cfg: dict, cq: dict):
    data = cq.get("data", "")
    token, _, action = data.partition(":")
    chat = str(((cq.get("message") or {}).get("chat") or {}).get("id", ""))
    user = cq.get("from", {}).get("username") or cq.get("from", {}).get("first_name") or chat
    entry = _asks.get(token)
    allowed, _ = resolve(cfg, (entry or {}).get("need"), (entry or {}).get("camera"))
    if chat not in allowed:
        answer_button(cfg, cq["id"], t("Non autorizzato"))
        log.warning("Telegram: pulsante premuto da una chat non autorizzata (%s)", chat)
        return
    now = time.time()
    if cq.get("id") in _seen_cq:
        return                                  # gia' elaborata (riconsegna dopo un riavvio)
    _seen_cq[cq.get("id")] = now
    if len(_seen_cq) > 2000:
        for k in sorted(_seen_cq, key=_seen_cq.get)[:1000]:
            _seen_cq.pop(k, None)
    if not entry or entry["fatto"]:
        answer_button(cfg, cq["id"], t("Richiesta già chiusa o scaduta"))
        return
    if entry.get("full"):
        # classificazione: il gestore riceve chat e messaggio e risponde da se' al pulsante (piu' passi)
        mid = (cq.get("message") or {}).get("message_id")
        who = "@" + user if not str(user).lstrip("-").isdigit() else user
        log.info("Telegram: pulsante '%s' premuto da %s", action, who)
        threading.Thread(target=entry["handler"], args=(action, who, chat, mid, cq["id"], token), daemon=True).start()
        return
    log.info("Telegram: pulsante '%s' premuto da %s", action, user)
    entry.setdefault("premuto_da_chat", chat)   # per mandare l'esito agli altri destinatari (prima del gestore)
    # prima il gestore, poi la risposta a Telegram (che non solleva): un errore di rete nella risposta non deve far
    # perdere la pressione (es. «Suona allarme»), che Telegram non riconsegna
    threading.Thread(target=entry["handler"], args=(action, "@" + user if not str(user).lstrip("-").isdigit() else user),
                     daemon=True).start()
    answer_button(cfg, cq["id"], (entry.get("hints") or {}).get(action.partition(":")[0]) or t("Ricevuto"))


# --------------------------------------------------------------------------- uso da terminale
def _test() -> int:
    """Messaggio di prova; stampa un esito leggibile (lo mostra la finestra Impostazioni)."""
    cfg = json.loads(CONFIG.read_text())
    s = settings(cfg)
    tok = str(s.get("bot_token", "")).strip()
    if not tok or "INSERISCI" in tok:
        print(t("Manca il codice del bot: crealo con @BotFather e incollalo in «Codice del bot»."))
        return 1
    me = _call(tok, "getMe")
    if not me.get("ok"):
        print(t("Codice del bot non valido:"), me.get("description"))
        return 1
    bot = "@" + me["result"].get("username", "?")
    if not users(cfg):
        print(t("Bot {bot} ok. Manca almeno una persona in «Chi riceve le notifiche» (es. @mario).", bot=bot))
        return 1
    chats, missing = resolve(cfg)
    lines = [f"Bot {bot}"]
    sent = set()
    # una riga per persona (il nome, non il numero della chat): chi l'ha ricevuto si capisce subito
    for u in users(cfg):
        if u in missing:
            lines.append(t("{u}: non collegato. Deve aprire {bot} in Telegram e premere Avvia, poi riprova.", u=u, bot=bot))
            continue
        chat = resolve_one(cfg, u)
        if not chat or chat in sent:
            continue
        sent.add(chat)
        r = _call(tok, "sendMessage", {"chat_id": chat, "text": t("SentiaVMS: messaggio di prova. Le notifiche arriveranno qui.")})
        lines.append(f"{u}: " + (t("messaggio inviato") if r.get("ok") else t("errore:") + " " + str(r.get("description"))))
    for chat in chats:
        if chat not in sent:        # abbinata ma non trovata per nome (non dovrebbe succedere): numero della chat
            sent.add(chat)
            r = _call(tok, "sendMessage", {"chat_id": chat, "text": t("SentiaVMS: messaggio di prova. Le notifiche arriveranno qui.")})
            lines.append(f"chat {chat}: " + (t("messaggio inviato") if r.get("ok") else t("errore:") + " " + str(r.get("description"))))
    print("\n".join(lines))
    return 0 if chats and not missing else 1


def _verify() -> dict:
    """«Verifica» delle Impostazioni (decisione 29): getMe e destinatari collegati, SENZA inviare messaggi. Gli
    abbinamenti nuovi si leggono dai messaggi ricevuti dal bot (come --prova). Mai eccezioni."""
    out = {"ok": False, "bot": None, "righe": [], "errore": None}
    try:
        cfg = json.loads(CONFIG.read_text())
        tok = str(settings(cfg).get("bot_token", "")).strip()
        if not tok or "INSERISCI" in tok:
            out["errore"] = t("Manca il codice del bot: crealo con @BotFather e incollalo in «Codice del bot».")
            return out
        me = _call(tok, "getMe", timeout=20)
        if not me.get("ok"):
            out["errore"] = t("Codice del bot non valido: {motivo}", motivo=str(me.get("description") or t("nessuna risposta")))
            return out
        out["bot"] = "@" + str((me.get("result") or {}).get("username") or "?")
        names = users(cfg)
        if not names:
            out["errore"] = t("Manca almeno una persona in «Chi riceve le notifiche» (es. @mario).")
            return out
        _, missing = resolve(cfg)
        for u in names:
            out["righe"].append(t("{u}: non collegato, deve aprire il bot e premere Avvia", u=u) if u in missing
                                else t("{u}: collegato", u=u))
        out["ok"] = not missing
    except Exception as e:
        out["errore"] = t("Verifica non riuscita: {e}", e=e)
    return out


if __name__ == "__main__":
    if "--verifica" in sys.argv:
        logging.disable(logging.CRITICAL)        # una sola riga JSON sull'uscita
        print(json.dumps(_verify(), ensure_ascii=False))
        sys.exit(0)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if "--prova" in sys.argv:
        sys.exit(_test())
    print(__doc__)
