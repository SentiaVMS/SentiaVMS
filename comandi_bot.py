"""Comandi dal bot Telegram: scrivendo un messaggio qualsiasi al bot, gli utenti configurati ricevono (solo chi
scrive) il menu con lo stato delle telecamere e i pulsanti per accenderne o spegnerne l'analisi: tutte, solo le
esterne, solo le interne (etichetta `posizione`) oppure una per una ("Scegli le telecamere…", con spunte e "Applica").
Dal 2/12 (decisione dell'autore, docs/APP_NATIVA.md) il bot fa SOLO questo, piu' «Presenza: accendi/spegni» e «Interrompi
la programmazione»: tutto il resto (avvisi, canali, Alexa, allarme, automazioni) si configura solo nell'app.
Scelte dell'autore del 20/11: si cambia solo "attiva" delle telecamere (sorveglianza.apply), conferma a ogni spegnimento,
l'esito arriva anche agli altri destinatari, poi "Sorveglianza pronta" quando le telecamere mandano il video. Il
servizio mette in uso da solo le sole modifiche (recorder.Cameras): niente riavvii. Telegram configurato = canale
sempre acceso (niente «Notifiche attive»).
"""
import fcntl
import json
import logging
import os
import sys
import re
import subprocess
import threading
import time
from pathlib import Path

import notifiche
import presenza
import programmazioni
import sorveglianza
import telegram

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
CONFIG = percorsi.config()
MARK = percorsi.dato(".riavvio_da_telegram")
SERVICE = "local.sentiavms.servizio"
log = logging.getLogger("sentiavms")
_lock = threading.Lock()


def _presence(cfg: dict) -> bool:
    """Simulazione di presenza comandabile dal bot: sezione presente con almeno un dispositivo."""
    s = cfg.get("simulazione_presenza")
    return isinstance(s, dict) and bool(s.get("dispositivi"))



def menu_text(cfg: dict) -> str:
    lines = sorveglianza.status_lines(cfg)
    extra = []
    if _presence(cfg):
        on = bool(cfg["simulazione_presenza"].get("attiva"))
        extra.append(f"{'🟢' if on else '⚪️'} " + t("Simulazione presenza: {stato}", stato=presenza.get().summary()))
    for p in programmazioni.active(cfg):
        extra.append(t("🗓 Programmazione «{nome}» in corso {fino}", nome=p.get('nome', ''),
                       fino=programmazioni.until(p['fine'], endless=bool(p.get('senza_fine')))))
    nl = notification_lines(cfg)
    if nl:
        lines += [""] + nl
    if extra:
        lines += [""] + extra
    if not sorveglianza.physical(cfg):
        return t("Non c'è ancora niente da comandare da qui. Aggiungi una telecamera dalle Impostazioni sul Mac.")
    return "\n".join(lines) + "\n\n" + t("Cosa vuoi fare?")


def menu_buttons(cfg: dict) -> list:
    """Solo i pulsanti che cambierebbero qualcosa (al massimo due per riga)."""
    ps = [p for p in sorveglianza.physical(cfg) if p["pronta"]]
    rows = []

    def pair(group: str, key: str, start: str, stop: str):
        g = [p for p in ps if key == "all" or p["posizione"] == group]
        if not g or (key != "all" and len(g) == len(ps)):
            return       # gruppo assente o uguale a "tutte"
        row = []
        if any(not p["accesa"] for p in g):
            row.append((start, f"on:{key}"))
        if any(p["accesa"] for p in g):
            row.append((stop, f"off:{key}"))
        if row:
            rows.append(row)
    pair("", "all", t("▶️ Avvia tutte"), t("⏹ Ferma tutte"))
    pair("esterna", "est", t("▶️ Avvia esterne"), t("⏹ Ferma esterne"))
    pair("interna", "int", t("▶️ Avvia interne"), t("⏹ Ferma interne"))
    if len(ps) >= 2:
        rows.append([(t("Scegli le telecamere…"), "sel")])
    side = []
    if _presence(cfg):
        on = bool(cfg["simulazione_presenza"].get("attiva"))
        side.append((t("Presenza: spegni") if on else t("Presenza: accendi"), "presenza_off" if on else "presenza_on"))
    if side:
        rows.append(side)
    for p in programmazioni.active(cfg):
        rows.append([(t("⏹ Interrompi «{nome}»", nome=p.get('nome', ''))[:60], f"stopprog:{p.get('id')}"[:40])])
    rows.append([(t("Chiudi"), "x")])
    return rows


_menus: dict[str, dict] = {}   # token del menu -> {chat, schermata, scelta, nomi, in_attesa}


def show_menu(chat: str):
    """Risposta a un messaggio scritto al bot: menu con stato e pulsanti, solo a chi ha scritto."""
    cfg = json.loads(CONFIG.read_text())  # sempre la configurazione attuale su disco
    if not sorveglianza.physical(cfg) and not _presence(cfg):
        telegram.send_to(cfg, chat, menu_text(cfg))     # risposta solo a chi ha scritto (prima: a tutti)
        return
    # un menu nuovo chiude il precedente della stessa persona
    for tok_, m in list(_menus.items()):
        if m["chat"] == chat:
            telegram.close_ask(tok_, t("Menu chiuso: ne hai aperto uno nuovo."))
            _menus.pop(tok_, None)
    holder = {}
    holder["t"] = telegram.ask(cfg, menu_text(cfg), menu_buttons(cfg),
                               lambda action, user: _on_choice(action, user, holder.get("t", "")), ttl=600, only=[chat],
                               menu=True, hints={"nh": t("È solo il titolo: scegli qui sotto dove inviare l'avviso.")})
    _menus[holder["t"]] = {"chat": chat, "schermata": "menu", "scelta": set(), "nomi": [], "in_attesa": None,
                           "lock": threading.Lock()}


def _choose_screen(m: dict, cfg: dict) -> tuple[str, list]:
    now = {p["nome"]: p["accesa"] for p in sorveglianza.physical(cfg) if p["pronta"]}
    n = sum(1 for k in m["nomi"] if (k in m["scelta"]) != now.get(k, False))
    count = t("Nessun cambio per ora.") if n == 0 else t("1 cambio da applicare.") if n == 1 else t("{n} cambi da applicare.", n=n)
    text = t("Scegli le telecamere\n\nTocca una telecamera per accenderla o spegnerla, poi «Applica».") + "\n" + count
    rows = [[(("✅ " if k in m["scelta"] else "◻️ ") + k, f"t:{i}")] for i, k in enumerate(m["nomi"])]
    rows.append([(t("Applica") if n else t("Applica (nessun cambio)"), "ok"), (t("Indietro"), "back")])
    return text, rows


def _confirm_screen(cfg: dict, change: dict) -> tuple[str, list]:
    """Conferma a ogni spegnimento: dice quali telecamere si spengono; piu' forte se non ne resta accesa nessuna.
    Nessun avviso «in corso» (2/12): una telecamera spenta finisce da sola l'evento che sta registrando."""
    off = sorveglianza.turning_off(cfg, change)
    note = ""
    prog = sorveglianza.programmed(cfg)
    kept = [k for k in off if k in prog]
    if kept:     # spenta nel file, ma una programmazione in corso la tiene accesa
        note += "\n\n🗓 " + t("{elenco}: per spegnerla interrompi la programmazione.", elenco="; ".join(
            t("{nome} resta accesa per la programmazione «{programmazione}» {fino}", nome=k,
              programmazione=prog[k].get('nome', ''), fino=sorveglianza._until(prog[k])) for k in kept))
    if not off:
        return (t("Cambiare adesso le telecamere?") + note), [[(t("Sì, cambia"), "yes"), (t("Annulla"), "no")]]
    if sorveglianza.would_leave_none(cfg, change) and not kept:
        return (t("Fermare tutta la sorveglianza?\n\nSi spengono: {nomi}.\nNon resterà accesa nessuna telecamera: niente notifiche, allarme né automazioni finché non la riavvii da qui o dal Mac.",
                  nomi=", ".join(off)) + note), \
            [[(t("Sì, ferma tutto"), "yes"), (t("Annulla"), "no")]]
    one = len(off) == 1
    claim = "" if kept else "\n" + (t("Non registrerà e non farà scattare notifiche, allarme o automazioni finché non la riaccendi.")
                                     if one else t("Non registreranno e non faranno scattare notifiche, allarme o automazioni finché non le riaccendi."))
    return ((t("Spegnere questa telecamera?") if one else t("Spegnere queste telecamere?")) + "\n\n" + ", ".join(off) + "."
            + claim + note), [[(t("Sì, spegni"), "yes"), (t("Annulla"), "no")]]


def _apply(token: str, change: dict, user: str, chat: str):
    res = sorveglianza.apply(change, user, restart_now=False)
    _menus.pop(token, None)
    if not res["cambiato"]:
        telegram.close_ask(token, t("Era già così: nessun cambio. Scrivi un messaggio per riaprire il menu."))
        return
    text = sorveglianza.outcome(res, user)

    def tell():
        telegram.close_ask(token, text)     # chiude il menu di chi ha scritto
        telegram.send_others(json.loads(CONFIG.read_text()), text, chat)   # e lo dice agli altri destinatari
    threading.Thread(target=tell, daemon=True).start()
    sorveglianza.restart()   # servizio in funzione: niente (mette in uso da solo le modifiche); spento: lo accende


def _edit_config(change) -> tuple[bool, dict]:
    """Lettura, modifica e scrittura di config.json sotto lo stesso lock di sorveglianza.apply (bot, barra e
    Impostazioni in fila). change(cfg) -> True se ha cambiato qualcosa."""
    with _lock, open(sorveglianza.LOCK, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        raw = CONFIG.read_text()
        cfg = json.loads(raw)
        changed = bool(change(cfg))
        if changed:
            sorveglianza._write(cfg, raw)
    return changed, cfg


def _on_presence(on: bool, user: str, token: str):
    def change(cfg):
        s = cfg.get("simulazione_presenza") or {}
        if bool(s.get("attiva")) == on:
            return False
        s["attiva"] = on
        return True
    changed, cfg = _edit_config(change)
    if changed:
        log.warning("bot: simulazione presenza %s da %s", "attivata" if on else "disattivata", user)
    state = presenza.get().summary()
    if changed:
        text = (t("Simulazione presenza attivata da {utente}: {stato}.", utente=user, stato=state) if on else
                t("Simulazione presenza disattivata da {utente}: {stato}.", utente=user, stato=state) + " "
                + t("Le luci accese dalla simulazione si spengono entro 20 secondi."))
    else:
        text = (t("Simulazione presenza già attiva: {stato}.", stato=state) if on
                else t("Simulazione presenza già spenta: {stato}.", stato=state))
    chat = (_menus.get(token) or {}).get("chat") or telegram._asks.get(token, {}).get("premuto_da_chat")
    telegram.close_ask(token, text)
    if changed:
        telegram.send_others(cfg, text, chat)



def _on_choice(action: str, user: str, token: str):
    if action in ("presenza_on", "presenza_off"):
        _menus.pop(token, None)
        _on_presence(action == "presenza_on", user, token)
        return
    if action.startswith("stopprog:"):
        _menus.pop(token, None)
        pid = action.split(":", 1)[1]
        cfg = json.loads(CONFIG.read_text())
        # senza fine con inizio che si sposta ogni giorno: l'interruzione vale fino a mezzanotte (come l'avviso del servizio)
        endless = any(str(p.get("id")) == pid and programmazioni.stop_until_midnight(cfg, p)
                      for p in programmazioni.active(cfg))
        r = programmazioni.interrupt(pid)
        name = next((p.get("nome", "") for p in programmazioni.schedules(cfg) if str(p.get("id")) == pid), "")
        if r.get("ok"):
            text = (t("Programmazione «{nome}» interrotta da {utente}: tornano le impostazioni normali delle telecamere fino a mezzanotte (la programmazione non ha fine: poi riparte da sola).", nome=name, utente=user)
                    if endless else
                    t("Programmazione «{nome}» interrotta da {utente}: tornano le impostazioni normali delle telecamere fino alla prossima volta.", nome=name, utente=user))
        else:
            text = t("Programmazione «{nome}»: {errore}.", nome=name, errore=r.get('errore') or t('non interrotta'))
        telegram.close_ask(token, text)
        return
    m = _menus.get(token)
    if m is None:
        telegram.close_ask(token, t("Menu scaduto: scrivi un messaggio per riaprirlo."))
        return
    with m["lock"]:
        cfg = json.loads(CONFIG.read_text())
        if action == "x":
            _menus.pop(token, None)
            telegram.close_ask(token, t("Menu chiuso. Scrivi un messaggio qualsiasi per riaprirlo."))
        elif action.startswith(("on:", "off:")):
            change = sorveglianza.targets(cfg, action)
            if sorveglianza.turning_off(cfg, change):   # conferma a ogni spegnimento (l'autore, 20/11)
                m["in_attesa"], m["schermata"] = change, "conferma"
                telegram.update_ask(token, *_confirm_screen(cfg, change))
            else:
                _apply(token, change, user, m["chat"])
        elif action == "sel":
            ps = [p for p in sorveglianza.physical(cfg) if p["pronta"]]
            m["nomi"] = [p["nome"] for p in ps]          # elenco fotografato: nei pulsanti solo la posizione
            m["scelta"] = {p["nome"] for p in ps if p["accesa"]}
            m["schermata"] = "scelta"
            telegram.update_ask(token, *_choose_screen(m, cfg))
        elif action.startswith("t:") and m["schermata"] == "scelta":
            k = m["nomi"][int(action[2:])] if action[2:].isdigit() and int(action[2:]) < len(m["nomi"]) else None
            if k:
                m["scelta"] ^= {k}
            telegram.update_ask(token, *_choose_screen(m, cfg))
        elif action == "ok" and m["schermata"] == "scelta":
            change = {k: k in m["scelta"] for k in m["nomi"]}
            if sorveglianza.turning_off(cfg, change):
                m["in_attesa"], m["schermata"] = change, "conferma"
                telegram.update_ask(token, *_confirm_screen(cfg, change))
            else:
                _apply(token, change, user, m["chat"])
        elif action == "yes" and m["in_attesa"] is not None:
            _apply(token, m["in_attesa"], user, m["chat"])
        elif action in ("back", "no"):
            m["schermata"], m["in_attesa"] = "menu", None
            telegram.update_ask(token, menu_text(cfg), menu_buttons(cfg))


# --------------------------------------------------------------------------- notifiche (26/11, richiesta dell'autore)
# «🔔 Notifiche» dal menu: per una telecamera fisica (gli obiettivi insieme) o per un gruppo (Tutte / Esterne / Interne)
# si sceglie per ogni evento (notifiche.EVENTS) su quali canali (notifiche.CHANNELS) inviarlo. In un gruppo una casella
# scelta solo su alcune camere e' «◐» e resta com'e' finche' non la si tocca. Un evento disattivato nelle impostazioni
# («Eventi e spezzoni») si puo' attivare da qui. Si scrive solo il blocco «notifiche» delle camere (notifiche.
# set_cam_channel, solo le caselle cambiate) ed eventi.notifiche.<evento>.attivo, sotto il lucchetto della sorveglianza;
# poi il servizio riparte (legge le impostazioni delle camere all'avvio), come per l'accensione delle telecamere.
EV_SHORT = dict(notifiche.TITLES)     # stessi nomi degli eventi dell'app (glossario: un solo nome per ogni cosa)


def _nt_cams(cfg: dict, names) -> list[dict]:
    """Obiettivi (voci del config) delle telecamere fisiche indicate."""
    want = {m for p in sorveglianza.physical(cfg) if p["nome"] in names for m in p["membri"]}
    return [c for c in cfg.get("telecamere", []) if c.get("nome") in want]


def _nt_cells(cfg: dict, names) -> dict:
    """{(evento, canale): True | False | None (diverso fra le camere)} per le telecamere fisiche indicate."""
    chans = [notifiche.cam_channels(c, cfg) for c in _nt_cams(cfg, names)]
    out = {}
    for ev in notifiche.EVENTS:
        for ch in notifiche.CHANNELS:
            vals = {bool(x[ev][ch]) for x in chans}
            out[(ev, ch)] = vals.pop() if len(vals) == 1 else None
    return out


def _nt_describe(cfg: dict, cells: dict) -> str:
    """«Telecamera accecata o oscurata → nessuna · Estraneo nella proprietà → Telegram, Alexa»."""
    parts = []
    for ev in notifiche.EVENTS:
        on = [notifiche.CHANNEL_TITLES[ch] for ch in notifiche.CHANNELS if cells.get((ev, ch)) is True]
        on += [t("{canale} (in parte)", canale=notifiche.CHANNEL_TITLES[ch]) for ch in notifiche.CHANNELS
               if cells.get((ev, ch)) is None]
        name = EV_SHORT.get(ev, ev)
        parts.append(f"{name} → " + (", ".join(on) if on else t("nessuna")))
    return " · ".join(parts)


# prontezza degli avvisi (revisione UX 26/11): le caselle dicono cosa si e' scelto, notifiche.readiness se l'avviso
# arrivera' davvero (aree «dentro», rilevamento dell'accecamento, canali spenti in generale...). Solo lettura del config.
_READY_ICON = {"pronto": "✅ ", "parziale": "⚠️ ", "fermo": "⚠️ ", "nessuno": "⚪️ "}


def _ready_summary(cfg: dict) -> str:
    """«✅ Avvisi pronti su 2 telecamere»: con le programmazioni in corso (sono loro a decidere i canali adesso)."""
    try:
        r = notifiche.readiness_summary(programmazioni.overlay(cfg))
        return _READY_ICON.get(r["livello"], "") + r["testo"]
    except Exception as e:      # il menu non deve mai sparire per un config scritto a mano
        log.warning("bot: prontezza degli avvisi non calcolata: %s", e)
        return ""


def _ready_line(cfg: dict, p: dict) -> str | None:
    """Riga breve «⚠️ …» sotto una telecamera fisica ACCESA che non avvisera' (o solo in parte); None se e' a posto. Il
    perche' sta nella schermata «🔔 Notifiche» della telecamera (il menu resta corto). Le telecamere tenute accese da
    una programmazione si saltano: i loro canali li decide la programmazione."""
    if not p["accesa"] or p["nome"] in sorveglianza.programmed(cfg):
        return None
    try:
        levels = {notifiche.readiness(cfg, c)["livello"] for c in _nt_cams(cfg, [p["nome"]])}
    except Exception as e:
        log.warning("bot: prontezza di %s non calcolata: %s", p["nome"], e)
        return None
    if "fermo" in levels and "pronto" not in levels and "parziale" not in levels:
        return "   " + t("⚠️ Non avvisa: il perché nelle Impostazioni sul Mac")
    if levels & {"fermo", "parziale"}:
        return "   " + t("⚠️ Avvisa solo in parte: il perché nelle Impostazioni sul Mac")
    return None


def notification_lines(cfg: dict) -> list[str]:
    """Riassunto per il menu: la prontezza in testa, poi una riga per telecamera fisica pronta (con l'avviso sotto se
    l'evento non puo' scattare o un canale non partira')."""
    ps = [p for p in sorveglianza.physical(cfg) if p["pronta"]]
    if not ps:
        return []
    head = _ready_summary(cfg)
    out = [t("🔔 Notifiche: {riepilogo}", riepilogo=head) if head else t("🔔 Notifiche")]
    for p in ps:
        out.append(f"• {p['nome']}: {_nt_describe(cfg, _nt_cells(cfg, [p['nome']]))}")
        w = _ready_line(cfg, p)
        if w:
            out.append(w)
    return out



def after_start(cfg: dict, analysing: list[str]):
    """Al primo avvio dopo un cambio delle telecamere (bot o barra): "Sorveglianza pronta" a tutti.
    Il segno si toglie solo dopo il tentativo di invio: un processo fermato prima lo lascia al successivo."""
    try:
        stamp = MARK.stat().st_mtime_ns     # un cambio nuovo riscrive il segno: quello non si tocca
    except OSError:
        return
    on = [p for p in sorveglianza.physical(cfg) if p["accesa"] and p["pronta"]]
    phys = [p for p in on if p["efficace"]]          # le altre non mandano video: non si aspettano
    idle = [p["nome"] for p in on if not p["efficace"]]
    if not on or not telegram.notifications_on(cfg):
        _drop_mark(stamp)       # notifiche spente: «Sorveglianza pronta» e' un messaggio di servizio, non parte
        return

    # obiettivi che mandano davvero il video: accesi, pronti, che registrano o riconoscono (gli altri non si aspettano),
    # col nome usato dal servizio (recorder.safe_name, lo stesso di /carico «collegate»)
    working = {_service_name(str(c.get("nome") or "")) for c in cfg.get("telecamere", [])
               if c.get("attiva") and sorveglianza.ready(c)
               and (c.get("registrazione_continua", True) or c.get("url") or c.get("input_args"))}
    expect = {p["nome"]: [m for m in map(_service_name, p["membri"]) if m in working] or
              [_service_name(m) for m in p["membri"]] for p in phys}

    def wait_and_tell():
        # aspetta che le telecamere mandino davvero il video (al massimo 45 s), poi dice chi e' collegata e chi no
        import anteprima
        deadline = time.monotonic() + 45
        while True:
            up = set(anteprima.connected())
            missing = [p["nome"] for p in phys if not all(m in up for m in expect[p["nome"]])]
            if not missing or time.monotonic() > deadline:
                break
            time.sleep(2)
        ok = [p["nome"] for p in phys if p["nome"] not in missing]
        text = t("Sorveglianza pronta. Telecamere collegate: {nomi}.", nomi=", ".join(ok) if ok else t("nessuna"))
        if missing:
            text += "\n" + t("⚠️ Non rispondono: {nomi}. Controlla che siano accese e in rete: il programma continua a riprovare da solo.",
                             nomi=", ".join(missing))
        if idle:
            text += "\n" + t("🟡 Accese ma non registrano e non riconoscono le persone: {nomi} (si cambia nelle Impostazioni sul Mac).",
                             nomi=", ".join(idle))
        try:   # invio sincrono (questo e' gia' un thread a parte): il segno si toglie solo dopo il tentativo vero
            telegram._send_all(cfg, "sendMessage", {"text": text}, None, "messaggio", "comandi")
        except Exception as e:
            log.warning("bot: «Sorveglianza pronta» non inviato: %s", e)
        finally:
            _drop_mark(stamp)
    threading.Thread(target=wait_and_tell, daemon=True).start()


def _service_name(name: str) -> str:
    """Nome con cui il servizio indica una telecamera (uguale a recorder.safe_name)."""
    return re.sub(r"[^\w\- ]+", "_", name).strip() or "camera"


def _drop_mark(stamp: int):
    """Toglie il segno di «Sorveglianza pronta» solo se e' ancora quello letto (non uno scritto dopo)."""
    try:
        if MARK.stat().st_mtime_ns == stamp:
            MARK.unlink()
    except OSError:
        pass
