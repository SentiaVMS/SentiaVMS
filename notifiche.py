"""Eventi che possono inviare notifiche (26/11, l'autore): SOLO «accecamento» della telecamera ed «estraneo nella
proprieta'». Tutti gli altri eventi (persone confermate, veicoli, presenze dell'indagine...) continuano a essere
raccolti per l'analisi forense ma non inviano piu' niente.

Configurazione (versione 2 delle impostazioni, 2/12, docs/APP_NATIVA.md: si decide TUTTO sulla telecamera):
  camera["notifiche"] = {"estraneo":    {"attivo": bool, "pausa_minuti": N, "telegram": bool, "alexa": bool,
                                         "allarme": bool, "automazioni": bool},
                         "accecamento": {...stesse voci...}}
      -> scheda della telecamera: si attiva il riconoscimento dell'evento, poi dove inviarlo e quali azioni partono.
         Un evento attivo senza canali si riconosce (registro, analisi) senza inviare niente.
  camera["protezione"] = {"accecamento": {"sensibilita": 0..1}, "hlc": {"attivo": bool, "intensita": 0..1}}
  Le pagine di Telegram, Alexa, allarme e automazioni configurano solo l'accesso (bot, account, centrale, dispositivi):
  nessun interruttore generale.
Sicurezza: con un config non ancora convertito (versione_impostazioni < 2) NESSUN evento parte (migrate_config lo
converte con tutto spento, scelta dell'autore del 2/12).
"""

EVENTS = ("accecamento", "estraneo")
CHANNELS = ("telegram", "alexa", "allarme", "automazioni")
TITLES = {"accecamento": "Telecamera accecata o oscurata", "estraneo": "Estraneo nella proprietà"}
CHANNEL_TITLES = {"telegram": "Telegram", "alexa": "Alexa", "allarme": "Allarme", "automazioni": "Automazioni"}
DEFAULT_PAUSE = {"accecamento": 10, "estraneo": 2}          # minuti fra due notifiche dello stesso evento e camera
VERSION = 2                                                  # config["versione_impostazioni"]


def converted(cfg: dict | None) -> bool:
    try:
        return int((cfg or {}).get("versione_impostazioni", 1)) >= VERSION
    except (TypeError, ValueError):
        return False


def _ev_block(cam: dict, event: str) -> dict:
    n = cam.get("notifiche")
    e = n.get(event) if isinstance(n, dict) else None
    return e if isinstance(e, dict) else {}


def event_settings(cfg: dict, event: str, cam: dict) -> dict:
    """Impostazioni dell'evento SU QUESTA telecamera: {attivo, pausa_minuti}. Config non convertito: spento."""
    e = _ev_block(cam, event)
    return {"attivo": converted(cfg) and bool(e.get("attivo", False)),
            "pausa_minuti": float(e.get("pausa_minuti", DEFAULT_PAUSE.get(event, 5)))}


def enabled(cfg: dict, event: str, cam: dict) -> bool:
    return event in EVENTS and event_settings(cfg, event, cam)["attivo"]


def cam_channels(cam: dict, cfg: dict) -> dict:
    """{evento: {canale: bool}} della camera: solo per gli eventi attivi (e con config convertito)."""
    return {ev: {ch: enabled(cfg, ev, cam) and bool(_ev_block(cam, ev).get(ch, False)) for ch in CHANNELS}
            for ev in EVENTS}


def wants(cfg: dict, cam: dict, event: str, channel: str) -> bool:
    """L'evento su questa camera va inviato su questo canale (evento attivo sulla camera E canale scelto)."""
    return cam_channels(cam, cfg).get(event, {}).get(channel, False)


def protection(cam: dict, cfg: dict) -> dict:
    """Rilevamento dell'accecamento = evento «accecamento» attivo sulla camera; sensibilita' e HLC dalla protezione."""
    p = cam.get("protezione") or {}
    a, h = p.get("accecamento") or {}, p.get("hlc") or {}
    return {"accecamento": {"attivo": enabled(cfg, "accecamento", cam), "sensibilita": float(a.get("sensibilita", 0.5))},
            "hlc": {"attivo": bool(h.get("attivo", False)), "intensita": float(h.get("intensita", 0.5))}}


def set_cam_channel(cam: dict, event: str, channel: str, value: bool) -> None:
    """Scrive una scelta nel blocco «notifiche» della camera."""
    n = cam.setdefault("notifiche", {})
    n.setdefault(event, {"attivo": False, "pausa_minuti": DEFAULT_PAUSE[event], **{ch: False for ch in CHANNELS}})
    n[event][channel] = bool(value)


# voci tolte con la versione 2 (si decide sulla telecamera; riconoscimento sempre acceso sulle telecamere attive)
_OLD_CAM_KEYS = ("notifica_telegram", "notifica_alexa", "allarme_intrusione", "azioni_tuya", "riconoscimento_persone",
                 "riconoscimento_veicoli")


def migrate_config(cfg: dict) -> bool:
    """Converte il config alla versione 2, SUL POSTO. Partenza pulita (l'autore, 2/12): su tutte le telecamere eventi,
    invii, allarme e automazioni spenti, qualunque cosa ci fosse prima; pause riprese dalla pagina degli eventi.
    Tolti gli interruttori generali e le voci doppie. True se ha cambiato qualcosa."""
    if converted(cfg):
        return False
    old_ev = ((cfg.get("eventi") or {}).get("notifiche") or {}) if isinstance(cfg.get("eventi"), dict) else {}
    for c in cfg.get("telecamere") or cfg.get("cameras") or []:
        if not isinstance(c, dict):
            continue
        c["notifiche"] = {ev: {"attivo": False, "pausa_minuti": (old_ev.get(ev) or {}).get("pausa_minuti",
                                                                                       DEFAULT_PAUSE[ev]),
                               **{ch: False for ch in CHANNELS}} for ev in EVENTS}
        for k in _OLD_CAM_KEYS:
            c.pop(k, None)
        acc = ((c.get("protezione") or {}).get("accecamento")) if isinstance(c.get("protezione"), dict) else None
        if isinstance(acc, dict):
            acc.pop("attivo", None)
    if isinstance(cfg.get("eventi"), dict):
        cfg["eventi"].pop("notifiche", None)
    for sec, key in (("notifiche_telegram", "attiva"), ("notifiche_alexa", "attiva"), ("allarme_tuya", "attivo"),
                     ("azioni_tuya", "attivo"), ("simulazione_presenza", "avvisi_telegram")):
        if isinstance(cfg.get(sec), dict):
            cfg[sec].pop(key, None)
    for p in cfg.get("programmazioni") or []:
        if isinstance(p, dict):
            p.pop("servizi", None)
    cfg["versione_impostazioni"] = VERSION
    return True



# ====================================================================== prontezza degli avvisi (26/11, revisione UX)
# «Questa telecamera ti avvisera' davvero? Cosa manca?»: UNA sola logica, uguale nell'app (tray/AlertReadiness.swift,
# SentiaVMS --prontezza) e nel bot. Solo lettura del config, niente rete, niente import pesanti: le condizioni dei
# canali sono RICOPIATE dalle funzioni del servizio (indicate accanto a ognuna) perche' alarm e azioni_tuya importano
# tinytuya; prove/prova_prontezza.py controlla che diano lo stesso risultato delle funzioni vere.
# I valori si leggono con _obj a ogni passaggio (mai event_settings/cam_channels/protection, che con un config scritto a
# mano sollevano eccezioni: la riga del bot sparirebbe); che il servizio li possa leggere lo dice `valore_non_valido`.
# Non si considerano le programmazioni in corso ne' lo stato del programma (acceso, spento, in errore): li aggiunge chi
# mostra il risultato. Limite: se un destinatario Telegram ha gia' aperto il bot (telegram_chat.json) non si controlla.

ISSUE_CODES = ("da_completare", "telecamera_spenta", "riconoscimento_spento", "valore_non_valido", "estraneo_spento",
               "accecamento_spento", "verifica_spenta", "senza_aree_dentro", "rilevamento_spento", "solo_su_evento",
               "telegram_spento", "telegram_nessuno_vede", "alexa_spenta", "allarme_spento", "allarme_senza_conferma",
               "allarme_in_prova", "automazioni_spente")
ISSUE_TEXT = {
    "da_completare": "l'indirizzo della telecamera è da completare",
    "telecamera_spenta": "la telecamera è spenta",
    "riconoscimento_spento": "il riconoscimento delle persone è spento",
    "valore_non_valido": "un valore delle notifiche o della protezione non è valido: l'analisi non può partire",
    "estraneo_spento": "l'avviso «Estraneo nella proprietà» è spento in «Eventi e spezzoni»",       # (versione 1)
    "accecamento_spento": "l'avviso «Telecamera accecata o oscurata» è spento in «Eventi e spezzoni»",  # (versione 1)
    "verifica_spenta": "la seconda verifica (persona o animale) è spenta",
    "senza_aree_dentro": "manca un'area «dentro» (scheda della telecamera › Aree della proprietà)",
    "rilevamento_spento": "il rilevamento dell'accecamento è spento",
    "solo_su_evento": "l'analisi parte solo sugli eventi della telecamera: l'accecamento non si può controllare",
    "telegram_spento": "Telegram non è configurato (codice del bot e almeno un destinatario)",
    "telegram_nessuno_vede": "nessun destinatario Telegram vede questa telecamera",
    "alexa_spenta": "nessun account Alexa con un Echo collegato",
    "allarme_spento": "la centrale d'allarme non è configurata",
    "allarme_senza_conferma": "l'allarme chiede conferma su Telegram, ma nessuno può riceverla",
    "allarme_in_prova": "l'allarme è in modalità prova: la sirena non suona",
    "automazioni_spente": "nessuna automazione è pronta",
}
EVENT_SHORT = {"estraneo": "Estraneo", "accecamento": "Accecamento"}
LEVELS = ("non_scelto", "fermo", "parziale", "pronto")
import re  # noqa: E402
_LENS_RE = re.compile(r" (obiettivo \d+|superiore|inferiore)$")    # = dettaglio.LENS


def _tt(chiave: str, *valori) -> str:
    """Testo mostrato nella lingua in uso (lingua.t) con la STESSA chiave dell'app (tray/AlertReadiness.swift, forma Swift
    %@ / %lld): una sola traduzione per le due uscite. I valori riempiono i segnaposti in ordine, in un solo passaggio
    (un nome di telecamera con «%@» dentro non sposta niente). Import pigro: modulo leggero, e con python -I la cartella
    dello script non e' nel percorso."""
    import os
    import sys
    base = os.path.dirname(os.path.abspath(__file__))
    if base not in sys.path:
        sys.path.insert(0, base)
    from lingua import t
    pezzi = re.split(r"%lld|%@", t(chiave))
    if len(pezzi) != len(valori) + 1:            # traduzione con segnaposti diversi: l'italiano
        pezzi = re.split(r"%lld|%@", chiave)
    out = [pezzi[0]]
    for v, p in zip(valori, pezzi[1:]):
        out += [str(v), p]
    return "".join(out)


def _opt(d: dict, *keys, default=None):
    """= recorder.opt: primo valore presente fra i nomi (nuovi, poi vecchi)."""
    for k in keys:
        if k in d:
            return d[k]
    return default


def _obj(v) -> dict:
    return v if isinstance(v, dict) else {}


def _lst(v) -> list:
    return v if isinstance(v, list) else []


def _cam_name(cam: dict) -> str:
    return str(cam.get("nome") or cam.get("name") or "")      # = dettaglio._name


def _service_name(cam: dict) -> str:
    """= recorder.cam_name (safe_name): il nome con cui il servizio manda le foto (telegram.sees lo confronta)."""
    return re.sub(r"[^\w\- ]+", "_", str(_opt(cam, "nome", "name", default="camera"))).strip() or "camera"


def _cams(cfg: dict) -> list:
    """= recorder.load_config (opt: conta la PRESENZA della voce, «telecamere»: [] non ripiega su «cameras»)."""
    return [c for c in _lst(_opt(cfg, "telecamere", "cameras", default=[])) if isinstance(c, dict)]


def telegram_ok(cfg: dict) -> bool:
    """= telegram.configured: token compilato, almeno un utente valido (nessun interruttore: versione 2)."""
    s = _obj(cfg.get("notifiche_telegram"))
    tok = str(s.get("bot_token", "")).strip()
    return bool(tok) and "INSERISCI" not in tok and bool(_tg_entries(cfg))


def _tg_entries(cfg: dict) -> list:
    """= telegram.user_entries (solo nome, permesso allarme, telecamere): voce di testo = tutto; oggetto: permessi
    assenti = no, telecamere «tutte» solo se scritto (o con i comandi senza elenco), altrimenti l'elenco."""
    out = []
    for u in _lst(_obj(cfg.get("notifiche_telegram")).get("utenti", [])):
        full = isinstance(u, str)
        e = {"utente": u} if full else (u if isinstance(u, dict) else None)
        if not e:
            continue
        name = str(e.get("utente", "")).strip()
        if not name or "INSERISCI" in name:
            continue
        cmd = True if full else bool(e.get("comandi", False))
        t = e.get("telecamere")
        if full or t == "tutte" or t == ["tutte"] or (t is None and cmd):
            t = "tutte"
        else:
            t = [str(x) for x in t] if isinstance(t, list) else []
        out.append({"utente": name, "allarme": True if full else bool(e.get("allarme", False)), "telecamere": t})
    return out


def _sees(entry: dict, camera: str) -> bool:
    """= telegram.sees: nome esatto o della camera fisica (senza l'obiettivo), mai per prefisso."""
    t = entry["telecamere"]
    return t == "tutte" or camera in t or _LENS_RE.sub("", camera) in t


def _filled(v) -> bool:
    return bool(str(v or "").strip()) and "INSERISCI" not in str(v)      # = alexa._filled


def alexa_ok(cfg: dict) -> bool:
    """= alexa.configured: un account con codice ed Echo (nessun interruttore: versione 2)."""
    s = _obj(cfg.get("notifiche_alexa"))

    def acc_ready(acc):
        devs = [d.get("id") if isinstance(d, dict) else d for d in _lst(acc.get("dispositivi", []))]
        return _filled(acc.get("token")) and any(_filled(v) for v in devs)
    return any(acc_ready(a) for a in _lst(s.get("account", [])) if isinstance(a, dict))


def alarm_ok(cfg: dict) -> bool:
    """= alarm.Alarm(cfg).ready(): dati della centrale compilati (nessun interruttore: versione 2)."""
    a = _obj(cfg.get("allarme_tuya"))
    return all(a.get(k) and "INSERISCI" not in str(a.get(k))
                                         for k in ("device_id", "ip", "local_key"))


def _shelly_ok(cfg: dict) -> bool:
    s = _obj(cfg.get("shelly"))                                 # = shelly.configured
    return all(s.get(k) and "INSERISCI" not in str(s.get(k)) for k in ("auth_key", "server_uri"))


def _action_ok(a: dict, cfg: dict) -> bool:
    """= azioni_tuya.Action.valid(a, cfg) is None."""
    if not a.get("attiva", True):
        return False
    forbidden = "sparo" in str(a.get("dispositivo", "")).lower()     # = tuya_dispositivi.vietato
    if a.get("fonte") == "shelly":
        return bool(a.get("device_id")) and a.get("canale") is not None and _shelly_ok(cfg) and not forbidden \
            and isinstance(a.get("stato"), bool) and isinstance(a.get("stato_finale"), bool)
    if any(not a.get(k) or "INSERISCI" in str(a.get(k)) for k in ("device_id", "ip", "local_key", "dp")):
        return False
    return not forbidden and a.get("stato") is not None and a.get("stato_finale") is not None


def actions_ok(cfg: dict) -> bool:
    """= azioni_tuya.Actions(cfg).ready(). Con «estraneo» il canale accende anche le luci della simulazione di presenza
    (events.Notifier._route -> presenza.person), ma solo col buio e in una sera programmata: non si puo' sapere dal
    config, quindi il canale conta come «parte» SOLO con automazioni pronte (deciso sul codice, 26/11)."""
    s = _obj(cfg.get("azioni_tuya"))
    return any(_action_ok(a, cfg) for a in _lst(s.get("azioni", [])) if isinstance(a, dict))


# canali: codice del problema o None (parte). Prima la condizione del servizio, poi cio' che la rende inutile.
def _telegram_issue(cfg: dict, cam: dict) -> str | None:
    """Notifier._route -> notify_photo/send_async(camera=nome): arriva solo a chi vede la telecamera (telegram.resolve)."""
    if not telegram_ok(cfg):
        return "telegram_spento"
    name = _service_name(cam)
    return None if any(_sees(e, name) for e in _tg_entries(cfg)) else "telegram_nessuno_vede"


def _alexa_issue(cfg: dict, cam: dict) -> str | None:
    return None if alexa_ok(cfg) else "alexa_spenta"


def _alarm_issue(cfg: dict, cam: dict) -> str | None:
    """alarm.Alarm._run: con conferma_da_telegram e Telegram configurato l'SOS parte solo dopo «Suona allarme», domanda
    mandata a chi ha il permesso allarme (need="allarme", nessun filtro di telecamera); con Telegram non configurato la
    conferma e' ignorata e vale il conto alla rovescia (l'SOS parte); in modalita' prova (predefinita) alarm.sos non
    manda mai l'SOS. Quando l'SOS non puo' partire il canale non conta fra quelli che partono."""
    if not alarm_ok(cfg):
        return "allarme_spento"
    a = _obj(cfg.get("allarme_tuya"))
    if a.get("conferma_da_telegram") and telegram_ok(cfg) and not any(e["allarme"] for e in _tg_entries(cfg)):
        return "allarme_senza_conferma"
    if a.get("modalita_prova", True):
        return "allarme_in_prova"
    return None


def _actions_issue(cfg: dict, cam: dict) -> str | None:
    return None if actions_ok(cfg) else "automazioni_spente"


_CHANNEL_ISSUE = {"telegram": _telegram_issue, "alexa": _alexa_issue, "allarme": _alarm_issue,
                  "automazioni": _actions_issue}


def detail_principal(cfg: dict, cam: dict) -> str | None:
    """= dettaglio.is_detail (stessa regola sul nome): nome del primo obiettivo «principale» se questo e' di dettaglio."""
    if str(cam.get("ruolo") or "") != "dettaglio":
        return None
    n = _cam_name(cam)
    if not _LENS_RE.search(n):
        return None
    key = _LENS_RE.sub("", n)
    for c in _lst(cfg.get("telecamere") or cfg.get("cameras")):     # = dettaglio._siblings (con «or»)
        if not isinstance(c, dict):
            continue
        cn = _cam_name(c)
        if c is not cam and cn != n and _LENS_RE.search(cn) and _LENS_RE.sub("", cn) == key \
                and str(c.get("ruolo") or "") == "principale":
            return cn
    return None


def _incomplete(cam: dict) -> bool:
    """INSERISCI nell'indirizzo (recorder.load_config) o nessun url: recorder.run avvia l'analisi (events.watch_camera)
    solo con un url RTSP locale; input_args o device_id del cloud registrano ma non analizzano, quindi niente avvisi."""
    if any("INSERISCI" in str(cam.get(k, "")) for k in ("url", "device_id")):
        return True
    return not cam.get("url")


def _get_ok(v) -> bool:
    return not v or isinstance(v, dict)          # (v or {}).get(...) non solleva


def _float_ok(v) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def _service_reads_ok(cfg: dict, cam: dict) -> bool:
    """events.watch_camera chiama all'avvio notifiche.enabled (tutti e due gli eventi), cam_channels e protection senza
    protezione: un valore che li fa sollevare (pausa_minuti/sensibilita/intensita non numerici, blocchi che non sono
    oggetti) ferma l'analisi della telecamera, quindi tutti e due gli avvisi."""
    for e in EVENTS:
        v = _obj(_obj(cam.get("notifiche")).get(e))     # = _ev_block: un blocco che non e' un oggetto vale spento
        if "pausa_minuti" in v and not _float_ok(v["pausa_minuti"]):
            return False
    p = cam.get("protezione")
    if not _get_ok(p):
        return False
    for k, f in (("accecamento", "sensibilita"), ("hlc", "intensita")):
        v = (p or {}).get(k)
        if not _get_ok(v) or (f in (v or {}) and not _float_ok(v[f])):
            return False
    return True


def _chosen(cfg: dict, cam: dict, ev: str) -> list:
    """= cam_channels, senza eccezioni: canali scelti di un evento ATTIVO sulla camera (config convertito)."""
    e = _obj(_obj(cam.get("notifiche")).get(ev))
    if not converted(cfg) or not bool(e.get("attivo", False)):
        return []
    return [c for c in CHANNELS if bool(e.get(c, False))]


def _has_inside(cam: dict) -> bool:
    """= events.inside_areas: SOLO la prima inquadratura delle aree, zona «dentro» con almeno 3 punti."""
    for v in _lst(cam.get("aree"))[:1]:
        for z in _lst(_obj(v).get("zone")):
            if isinstance(z, dict) and z.get("tipo") == "dentro" and len(_lst(z.get("punti"))) >= 3:
                return True
    return False


def _only_on_event(cam: dict) -> bool:
    """events.watch_camera: il controllo dell'accecamento gira solo con `src is None`, cioe' NON con «solo su evento» E
    almeno un evento scelto (senza eventi l'analisi resta continua e il controllo funziona). Verificato sul codice 26/11.
    Come il servizio (`for e in aa.get("eventi", [])`): una stringa conta per i suoi caratteri, un oggetto per le chiavi."""
    aa = _obj(cam.get("avvio_analisi"))
    ev = aa.get("eventi", [])
    items = ev if isinstance(ev, (list, str, dict)) else []
    return bool(aa.get("solo_su_evento")) and any(str(e).strip() for e in items)


def _join(items: list) -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return _tt("%@ e %@", ", ".join(items[:-1]), items[-1])


def _camera_text(name_principal: str | None, events: dict) -> tuple[str, str]:
    """(livello, frase) della telecamera dagli eventi: il peggiore fra quelli con canali scelti, ma «parziale» se un
    evento avvisa comunque (livello, frase e riepilogo devono dire la stessa cosa)."""
    if name_principal is not None:
        return "non_scelto", _tt("Obiettivo di dettaglio: gli avvisi sono quelli di %@", name_principal)
    chosen = [(ev, r) for ev, r in events.items() if r["livello"] != "non_scelto"]
    if not chosen:
        return "non_scelto", _tt("Nessun avviso scelto")
    level = min((r["livello"] for _, r in chosen), key=LEVELS.index)
    works = [_tt("%@ su %@", _tt(EVENT_SHORT[ev]), _join([_tt(CHANNEL_TITLES[c]) for c in r["canali"]]))
             for ev, r in chosen if r["canali"]]
    if level == "fermo" and works:
        level = "parziale"
    if any("telecamera_spenta" in r["manca"] for _, r in chosen):
        return level, _tt("Spenta: non avvisa")          # spenta di proposito: l'elenco completo resta in «manca»
    issues = []
    for _, r in chosen:
        for c in r["manca"]:
            if _tt(ISSUE_TEXT[c]) not in issues:
                issues.append(_tt(ISSUE_TEXT[c]))
    if level == "pronto":
        return level, _tt("Pronta: %@", "; ".join(works))
    if not works:
        return level, _tt("Non avvisa: %@", "; ".join(issues))
    return level, _tt("Avvisa in parte (%@): %@", "; ".join(works), "; ".join(issues))


def readiness(cfg: dict, cam: dict) -> dict:
    """Prontezza degli avvisi di UNA telecamera: {telecamera, dettaglio, principale, livello, testo, eventi: {evento:
    {livello, scelti, canali, manca}}}. livello: non_scelto (nessun canale spuntato: neutro), fermo (l'evento non puo'
    scattare o nessun canale scelto puo' partire), parziale, pronto. canali = i canali che partiranno davvero: vuoto se
    l'evento non puo' scattare. manca = codici di ISSUE_TEXT, prima l'evento poi i canali."""
    name = _cam_name(cam)
    principal = detail_principal(cfg, cam)
    out = {"telecamera": name, "dettaglio": principal is not None, "principale": principal, "eventi": {}}
    if principal is None:
        base = []
        if _incomplete(cam):
            base.append("da_completare")
        if not _opt(cam, "attiva", "enabled", default=True):
            base.append("telecamera_spenta")
        if not _service_reads_ok(cfg, cam):
            base.append("valore_non_valido")
        for ev in ("estraneo", "accecamento"):
            chosen = _chosen(cfg, cam, ev)
            if not chosen:
                out["eventi"][ev] = {"livello": "non_scelto", "scelti": [], "canali": [], "manca": []}
                continue
            block = list(base)
            if ev == "estraneo":
                if not bool(_obj(cfg.get("verifica_vlm")).get("attiva", False)):
                    block.append("verifica_spenta")
                if not _has_inside(cam):
                    block.append("senza_aree_dentro")
            else:
                if _only_on_event(cam):
                    block.append("solo_su_evento")
            down = [(c, _CHANNEL_ISSUE[c](cfg, cam)) for c in chosen]
            ok = [c for c, why in down if why is None]
            down = [why for _, why in down if why is not None]
            level = "fermo" if block or not ok else ("parziale" if down else "pronto")
            out["eventi"][ev] = {"livello": level, "scelti": chosen, "canali": [] if block else ok,
                                 "manca": block + down}
    out["livello"], out["testo"] = _camera_text(principal, out["eventi"])
    return out


def readiness_all(cfg: dict) -> list:
    """Tutte le telecamere del config, anche spente, nell'ordine del file."""
    return [readiness(cfg, c) for c in _cams(cfg)]


def _n_cams(n: int) -> str:
    return _tt("1 telecamera") if n == 1 else _tt("%lld telecamere", n)


def _shown_name(cfg: dict, name: str) -> str:
    """Nome della telecamera fisica per gli obiettivi con un fratello (una sola voce nelle Impostazioni, nella barra e nel
    bot: «EZVIZ 1 superiore» -> «EZVIZ 1»)."""
    if not _LENS_RE.search(name):
        return name
    key = _LENS_RE.sub("", name)
    for c in _cams(cfg):
        cn = _cam_name(c)
        if cn != name and _LENS_RE.search(cn) and _LENS_RE.sub("", cn) == key:
            return key
    return name


def readiness_summary(cfg: dict, rows: list | None = None) -> dict:
    """La casa e' avvisata? Contano solo le telecamere ACCESE (non gli obiettivi di dettaglio). livello: pronto (tutte
    quelle con avvisi scelti sono pronte), parziale, fermo (nessuna puo' avvisare), nessuno (nessuna accesa ha avvisi)."""
    rows = readiness_all(cfg) if rows is None else rows
    cams = _cams(cfg)
    on = [r for r, c in zip(rows, cams) if not r["dettaglio"] and _opt(c, "attiva", "enabled", default=True)]
    chosen = [r for r in on if r["livello"] != "non_scelto"]
    ready = [r for r in chosen if r["livello"] == "pronto"]
    problems = []
    for r in chosen:
        n = _shown_name(cfg, r["telecamera"])
        if r["livello"] != "pronto" and n not in problems:
            problems.append(n)
    sends = [r for r in chosen if any(e["canali"] for e in r["eventi"].values())]
    if not cams:
        level, text = "nessuno", _tt("Nessuna telecamera configurata")
    elif not on:
        level, text = "nessuno", _tt("Tutte le telecamere sono spente: nessun avviso")
    elif not chosen:
        level, text = "nessuno", _tt("Nessuna telecamera accesa ha avvisi scelti")
    elif not problems:
        level, text = "pronto", _tt("Avvisi pronti su %@", _n_cams(len(ready)))
    elif not sends:
        level, text = "fermo", _tt("Nessun avviso può partire: da sistemare %@", _join(problems))
    else:
        level = "parziale"
        text = (_tt("Avvisi pronti su %@; da sistemare %@", _n_cams(len(ready)), _join(problems)) if ready
                else _tt("Avvisi solo in parte: da sistemare %@", _join(problems)))
    return {"livello": level, "testo": text, "telecamere_pronte": len(ready), "telecamere_con_problemi": problems}


def _main(argv: list) -> int:
    import json
    import os
    import sys
    from pathlib import Path
    if "--migra" in argv:
        return _migrate_file(argv)
    if "--prontezza" not in argv:
        print("uso: notifiche.py --prontezza [percorso_config] | --migra [percorso_config]", file=sys.stderr)
        return 2
    i = argv.index("--prontezza")
    if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
        path = Path(argv[i + 1])
    else:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # l'app lancia gli script con python -I
        import percorsi
        path = percorsi.config()
    try:
        cfg = json.loads(path.read_text())
    except Exception as e:
        print(f"impostazioni non leggibili: {e}", file=sys.stderr)
        return 1
    rows = readiness_all(cfg)
    testi = {k: _tt(v) for k, v in ISSUE_TEXT.items()}      # come l'app: nella lingua in uso
    print(json.dumps({"telecamere": rows, "riepilogo": readiness_summary(cfg, rows), "testi": testi},
                     ensure_ascii=False, sort_keys=True))
    return 0


def _migrate_file(argv: list) -> int:
    """--migra [config]: conversione alla versione 2 (installazione, 2/12). Copia .bak, scrittura atomica, 600.
    Stesso formato delle Impostazioni (json.dumps indent=2, chiavi nell'ordine del file). Gia' convertito: niente."""
    import json
    import os
    import sys
    import tempfile
    from pathlib import Path
    i = argv.index("--migra")
    if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
        path = Path(argv[i + 1])
    else:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import percorsi
        path = percorsi.config()
    raw = path.read_text()
    cfg = json.loads(raw)
    if not migrate_config(cfg):
        print(json.dumps({"ok": True, "convertito": False}))
        return 0
    bak = path.with_name(path.name + ".bak")
    bak.write_text(raw)
    os.chmod(bak, 0o600)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".config.", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    print(json.dumps({"ok": True, "convertito": True, "copia": str(bak)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(__import__("sys").argv[1:]))
