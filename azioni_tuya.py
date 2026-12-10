"""Automazioni degli eventi che notificano (26/11: «estraneo nella proprieta'» e «telecamera accecata», notifiche.py):
interruttori Tuya (in rete locale) e Shelly (dal cloud Shelly) portati in uno stato, con ritorno automatico allo stato
finale. person(cam, when, what): `what` dice quale evento nei messaggi (senza: «Evento su <camera>»). Per «estraneo»
la persona ancora in vista sposta il rientro (seen); per «accecamento» un intervento con la durata normale.

config.json -> "azioni_tuya" (nome storico: vale per tutti i dispositivi): attivo, annulla_da_telegram,
pausa_dopo_annulla_minuti, azioni: [ {attiva, fonte ("tuya" predefinito | "shelly"), dispositivo, funzione, stato,
stato_finale, ritardo_secondi, durata_secondi, durata_con_telegram_secondi, avviso_dopo_secondi, testo_avviso,
resta_attiva_con_allarme, + Tuya: device_id, ip, local_key, versione_protocollo, dp, dp_timer
+ Shelly: device_id, canale, tipo ("luce"/"presa")} ]. Per camera: canale «automazioni» dell'evento in
camera["notifiche"] (ripiego: la vecchia voce "azioni_tuya": true/false).
Le azioni si scelgono nelle Impostazioni dagli elenchi tuya_dispositivi.json (tuya_dispositivi.py) e
shelly_dispositivi.json (shelly.py). Shelly: solo acceso/spento; il timer di sicurezza e' toggle_after del cloud
(il dispositivo torna da solo allo stato opposto), aggiornato al massimo ogni 60 s per il limite di 1 richiesta/s.

Comportamento:
- persona confermata (VLM, anche conferma ereditata, non oggetto fisso) su una camera con azioni_tuya:
  si apre un "intervento". Ogni azione porta il dispositivo a "stato" dopo ritardo_secondi e lo riporta
  a "stato_finale" durata_secondi dopo l'ultimo rilevamento della persona (finche' qualcuno e' in vista
  il tempo riparte; vale anche per altre camere con azioni_tuya).
- annulla_da_telegram (e notifiche Telegram attive): messaggio con "Annulla e ripristina": riporta subito
  tutto allo stato finale (le azioni non ancora partite non partono) e per pausa_dopo_annulla_minuti
  non si apre un nuovo intervento. Con Telegram vale durata_con_telegram_secondi: 0 = nessun rientro
  automatico, il dispositivo resta nello stato finche' qualcuno annulla (niente timer interno; scelta di
  l'autore 17/11). Se il messaggio non viene consegnato a nessuno entro 30 s si torna a durata_secondi.
  Senza Telegram vale durata_secondi.
- sicurezza: se l'interruttore ha un timer interno (dp_timer, es. countdown_1) e lo stato finale e'
  l'opposto, al dispositivo viene dato anche il timer (durata + 30 s): rientra da solo anche se il Mac
  o il servizio si fermano. All'arresto del servizio tutto viene riportato allo stato finale.
- resta_attiva_con_allarme (per azione): se un utente conferma l'effrazione da Telegram ("Suona allarme" o "Suona
  subito" dell'allarme intrusione), l'azione non rientra piu' da sola, qualunque durata sia impostata: resta nello
  stato finche' qualcuno preme "Annulla e ripristina" (il timer interno del dispositivo viene azzerato). Se era gia'
  rientrata per tempo scaduto viene rimessa nello stato; se l'intervento era gia' concluso ne parte uno nuovo (anche
  durante la pausa dopo un annullamento). Il pulsante "Annulla e ripristina" c'e' sempre, anche con
  annulla_da_telegram spento. Scelta dell'autore 18/11.
- avviso_dopo_secondi > 0: messaggio Telegram testo_avviso quando il dispositivo e' nello stato da quei secondi
  (es. un dispositivo che dopo l'accensione impiega 480 s a scaldarsi -> "pronto all'uso"); niente
  messaggio se e' gia' rientrato. L'azione finale resta manuale.
- i dispositivi "vietati" (nome con "sparo", vedi tuya_dispositivi.VIETATI) non vengono mai comandati.
"""
import logging
import threading
import time

import tinytuya

import shelly
import telegram
from lingua import t
from tuya_dispositivi import vietato

log = logging.getLogger("sentiavms")
TIMER_MARGIN_S = 30
DELIVERY_WAIT_S = 30  # se entro questo tempo il messaggio non arriva a nessuno, si torna alla durata
_SHUTDOWN = False     # arresto del servizio (shutdown): nessun nuovo intervento, nemmeno da una conferma tardiva


def fmt_s(s: float) -> str:
    s = int(round(s))
    return f"{s // 60} min" + (f" {s % 60} s" if s % 60 else "") if s >= 60 else f"{s} s"


def value_name(v) -> str:
    """Stato in parole per il registro (italiano)."""
    return {True: "acceso", False: "spento"}.get(v, str(v)) if isinstance(v, bool) else str(v)


def value_text(v) -> str:
    """Stato in parole per i messaggi, nella lingua in uso."""
    return (t("acceso") if v else t("spento")) if isinstance(v, bool) else str(v)


SHELLY_REFRESH_S = 60   # il timer di Shelly si allunga al massimo ogni 60 s (cloud: 1 richiesta al secondo)


class Action:
    def __init__(self, a: dict, cfg: dict | None = None):
        self.a = a
        self.cfg = cfg or {}
        self.shelly = a.get("fonte") == "shelly"
        self.name = str(a.get("dispositivo") or a.get("device_id"))
        self.dp = 0 if self.shelly else int(a["dp"])
        self.last_refresh = 0.0
        self.state, self.final = a.get("stato"), a.get("stato_finale")
        self.delay = max(0.0, float(a.get("ritardo_secondi", 0)))
        self.duration = max(1.0, float(a.get("durata_secondi", 60)))
        # con Telegram (si puo' annullare dal telefono): 0 = nessun rientro automatico
        self.duration_tg = max(0.0, float(a.get("durata_con_telegram_secondi") or 0))
        self.timer_dp = a.get("dp_timer")
        self.keep_on_alarm = bool(a.get("resta_attiva_con_allarme", False))
        # avviso Telegram quando il dispositivo e' nello stato da avviso_dopo_secondi (es. dispositivo acceso
        # e arrivato a regime: pronto all'uso); solo se e' ancora in quello stato
        self.notify_s = max(0.0, float(a.get("avviso_dopo_secondi") or 0))
        self.notify_text = str(a.get("testo_avviso") or "").strip() or t("{nome}: pronto", nome=self.name)
        self.notified = False
        self.applied = self.reverted = self.skipped = False
        self.revert_ok = None   # esito del rientro (False = il dispositivo non ha risposto)
        self.t_start = 0.0
        # un comando alla volta per dispositivo: il rinnovo del timer non deve incrociarsi con il rientro
        # (riaccenderebbe il rele' alla scadenza del timer, o subito lo Shelly)
        self.lock = threading.Lock()

    @staticmethod
    def valid(a: dict, cfg: dict | None = None) -> str | None:
        """None se l'azione si puo' eseguire, altrimenti il motivo."""
        if not a.get("attiva", True):
            return "disattivata"
        if a.get("fonte") == "shelly":
            if not a.get("device_id") or a.get("canale") is None:
                return "manca il dispositivo Shelly"
            if cfg is not None and not shelly.configured(cfg):
                return "Shelly Cloud non collegato"
            if vietato(str(a.get("dispositivo", ""))):
                return "dispositivo escluso per sicurezza"
            if not isinstance(a.get("stato"), bool) or not isinstance(a.get("stato_finale"), bool):
                return "stato o stato finale non scelto"
            return None
        for k in ("device_id", "ip", "local_key", "dp"):
            if not a.get(k) or "INSERISCI" in str(a.get(k)):
                return f"manca {k}"
        if vietato(str(a.get("dispositivo", ""))):
            return "dispositivo escluso per sicurezza"
        if a.get("stato") is None or a.get("stato_finale") is None:
            return "stato o stato finale non scelto"
        return None

    def _device(self):
        d = tinytuya.Device(self.a["device_id"], self.a["ip"], self.a["local_key"],
                            version=float(self.a.get("versione_protocollo", "3.3")))
        d.set_socketTimeout(4)
        # tinytuya di suo riprova 5 volte ogni 5 s (20-40 s per un rele' che non risponde); i 3 tentativi di send()
        # restano
        d.set_socketRetryLimit(2)
        d.set_socketRetryDelay(1)
        return d

    def _timer_ok(self) -> bool:
        if self.shelly:   # toggle_after: torna allo stato opposto, quindi solo se lo stato finale e' l'opposto
            return isinstance(self.state, bool) and self.final == (not self.state)
        return bool(self.timer_dp) and isinstance(self.state, bool) and self.final == (not self.state)

    def _send_shelly(self, value, timer_s: float | None) -> bool:
        dev = {"device_id": self.a["device_id"], "canale": self.a.get("canale", 0), "tipo": self.a.get("tipo", "presa")}
        for attempt in range(3):
            try:
                after = int(timer_s) if timer_s and self._timer_ok() and value == self.state else None
                shelly.Cloud(self.cfg).set(dev, bool(value), toggle_after=after)
                self.last_refresh = time.monotonic()
                return True
            except Exception as e:
                log.warning("azioni: %s (Shelly) non comandato (%s), tentativo %d", self.name, e, attempt + 1)
                if "rifiutata" in str(e):
                    break
            # «non in linea» puo' essere un ritardo breve della piattaforma: si riprova (6/12)
            time.sleep(3 if "non in linea" in str(e) else 1)
        return False

    def send(self, value, timer_s: float | None = None) -> bool:
        if self.shelly:
            return self._send_shelly(value, timer_s)
        for attempt in range(3):
            try:
                d = self._device()
                if timer_s is not None and self._timer_ok():
                    d.set_multiple_values({str(self.dp): value, str(self.timer_dp): int(timer_s)})
                    r = d.status()
                else:
                    r = d.set_value(self.dp, value)
                dps = (r or {}).get("dps") or {}
                if dps.get(str(self.dp)) == value:
                    return True
                if not (r or {}).get("Error") and str(self.dp) not in dps:
                    st = (d.status() or {}).get("dps") or {}
                    if st.get(str(self.dp)) == value:
                        return True
                log.warning("azioni: %s non conferma (%s), tentativo %d", self.name, (r or {}).get("Error") or dps, attempt + 1)
            except Exception as e:
                log.warning("azioni: %s irraggiungibile (%s), tentativo %d", self.name, e, attempt + 1)
            time.sleep(1)
        return False

    def refresh_timer(self, remaining: float, still=None, force: bool = False):
        """Allunga il timer interno del dispositivo (la persona e' ancora in vista). In un thread a parte: chi chiama
        (anche il ciclo di analisi della camera) non aspetta mai il dispositivo. still() = l'intervento vuole ancora
        il timer (ricontrollato sotto il blocco, subito prima del comando). force = subito anche per Shelly (il
        dispositivo non ha ancora un timer: acceso senza durata)."""
        if not (self.applied and not self.reverted and self._timer_ok()) or remaining == float("inf"):
            return
        if self.shelly:
            if not force and time.monotonic() - self.last_refresh < SHELLY_REFRESH_S:
                return
            # comando ripetuto con un timer piu' lungo: copre i prossimi aggiornamenti
            timer_s = remaining + TIMER_MARGIN_S + SHELLY_REFRESH_S
            self.last_refresh = time.monotonic()
        else:
            timer_s = remaining + TIMER_MARGIN_S
        threading.Thread(target=self._refresh_locked, args=(timer_s, still), daemon=True).start()

    def _refresh_locked(self, timer_s: float, still):
        if not self.lock.acquire(blocking=False):
            return   # un altro comando a questo dispositivo e' in corso (accensione, rientro, rinnovo): si salta
        try:
            if not self.applied or self.reverted or (still is not None and not still()):
                return   # nel frattempo rientrato o annullato: il timer non va piu' rinnovato
            if self.shelly:
                self._send_shelly(self.state, timer_s)
                return
            try:
                self._device().set_value(int(self.timer_dp), int(timer_s), nowait=True)
            except Exception as e:
                log.warning("azioni: timer di %s non aggiornato: %s", self.name, e)
        finally:
            self.lock.release()


class Incident:
    def __init__(self, owner: "Actions", cam: str, when: str, what: str | None = None):
        self.owner, self.cam, self.when = owner, cam, when
        self.what = what or t("Evento su {camera}", camera=cam)     # soggetto dei messaggi (quale evento)
        self.acts = [Action(a, owner.cfg) for a in owner.valid_actions()]
        self.t0 = time.monotonic()
        self.last_seen = self.t0
        self.timer_sent = self.t0
        # tg: c'e' il pulsante "Annulla e ripristina" su Telegram -> vale durata_con_telegram_secondi
        # (0 = resta finche' qualcuno annulla). Se il messaggio non arriva a nessuno si torna a durata_secondi.
        self.tg = False
        self.cancel = threading.Event()
        self.cancelled_by = None
        self.done = False
        self.token = None
        self.lock = threading.Lock()
        self.alarm_by = None   # utente che ha confermato l'effrazione: le azioni resta_attiva_con_allarme non rientrano

    def dur(self, act: Action) -> float | None:
        """Durata che vale ora per l'azione; None = nessun rientro automatico."""
        if self.alarm_by and act.keep_on_alarm:
            return None
        if self.tg:
            return act.duration_tg or None
        return act.duration

    def end_of(self, act: Action) -> float:
        d = self.dur(act)
        if d is None:
            return float("inf")
        return max(self.t0 + act.delay, self.last_seen) + d

    def touch(self):
        with self.lock:
            now = time.monotonic()
            self.last_seen = now
            if now - self.timer_sent < 5:   # il timer interno dei dispositivi basta aggiornarlo ogni 5 s
                return
            self.timer_sent = now
        for act in self.acts:
            if self.dur(act) is not None:
                act.refresh_timer(self.end_of(act) - now, still=lambda a=act: self._wants_timer(a))

    def _wants_timer(self, act: Action) -> bool:
        return not self.cancel.is_set() and self.dur(act) is not None

    def summary(self, final=False) -> str:
        parts = []
        for act in self.acts:
            if final and act.revert_ok is False:
                parts.append(t("{nome} NON tornato {stato} (non risponde)", nome=act.name, stato=value_text(act.final)))
                continue
            if final and act.skipped and not act.applied:
                parts.append(t("{nome} non attivato", nome=act.name))
                continue
            v = act.final if final else act.state
            extra = ""
            if not final and act.delay:
                extra = t(" (fra {secondi} s)", secondi=f"{act.delay:.0f}")
            if not final and act.notify_s:
                extra += t(", avviso fra {tempo}", tempo=fmt_s(act.delay + act.notify_s))
            parts.append(f"{act.name} {value_text(v)}" + extra)
        return ", ".join(parts)

    def run(self):
        s = self.owner.s
        log.warning("azioni: [%s] %s alle %s -> %s", self.cam, self.what, self.when, self.summary())
        delivery_deadline = None
        if s.get("annulla_da_telegram", True) and telegram.configured(self.owner.cfg):
            self.tg = True
            rets = []
            for a in self.acts:
                d = self.dur(a)
                rets.append(f"{a.name} {value_text(a.final)} " +
                            (t("solo con \"Annulla e ripristina\"") if d is None
                             else t("{tempo} dopo l'ultimo rilevamento", tempo=fmt_s(d))) +
                            (t(" (resta se confermi l'allarme)") if d is not None and a.keep_on_alarm else ""))
            ret = t("Rientro: {elenco}.", elenco="; ".join(rets)) + self._pause_note()
            self.token = telegram.ask(self.owner.cfg, t("{evento} alle {ora}: {azioni}. {rientro}", evento=self.what,
                                                        ora=self.when, azioni=self.summary(), rientro=ret),
                                      [(t("Annulla e ripristina"), "annulla")], self._on_button, ttl=30 * 86400,
                                      need="automazioni")
            delivery_deadline = time.monotonic() + DELIVERY_WAIT_S
        elif self.alarm_by:
            self._reset_button(t("Effrazione confermata da {utente} su {camera} ({ora}): {azioni}.", utente=self.alarm_by,
                                 camera=self.cam, ora=self.when, azioni=self.summary()))
        while True:
            if delivery_deadline and (telegram.delivered(self.token) or time.monotonic() > delivery_deadline):
                if self.tg and not telegram.delivered(self.token):
                    # nessuno puo' annullare: si torna ai tempi (e ai timer interni) come senza Telegram
                    self.tg = False
                    log.error("azioni: [%s] messaggio Telegram non consegnato: rientro automatico dopo la durata", self.cam)
                    for act in self.acts:
                        if self.dur(act) is not None:
                            # force: acceso senza timer (durata con Telegram 0), lo Shelly lo riceve subito
                            act.refresh_timer(self.end_of(act) - time.monotonic(),
                                              still=lambda a=act: self._wants_timer(a), force=True)
                delivery_deadline = None
            now = time.monotonic()
            pending = False
            for act in self.acts:
                if act.reverted or act.skipped:
                    continue
                if self.cancel.is_set():
                    if act.applied:
                        self._revert(act, "annullato")
                    else:
                        act.skipped = True
                    continue
                if not act.applied:
                    if now >= self.t0 + act.delay:
                        d = self.dur(act)
                        with act.lock:
                            act.applied = act.send(act.state, timer_s=None if d is None else d + TIMER_MARGIN_S)
                        if act.applied:
                            act.t_start = now
                            log.warning("azioni: [%s] %s -> %s", self.cam, act.name, value_name(act.state))
                        else:
                            act.skipped = True
                            log.error("azioni: [%s] %s NON comandato (%s)", self.cam, act.name, value_name(act.state))
                            telegram.send_text(self.owner.cfg, t("ATTENZIONE: {nome} non risponde, non è stato {stato}.", nome=act.name, stato=value_text(act.state)), need="automazioni")
                            continue
                    pending = True
                    continue
                if now >= self.end_of(act):
                    if act.notify_s and not act.notified:
                        log.info("azioni: [%s] %s rientrato prima dell'avviso (%s)", self.cam, act.name, fmt_s(act.notify_s))
                    self._revert(act, "tempo scaduto")
                else:
                    if act.notify_s and not act.notified and now >= act.t_start + act.notify_s:
                        act.notified = True
                        log.warning("azioni: [%s] avviso: %s", self.cam, act.notify_text)
                        telegram.send_text(self.owner.cfg, act.notify_text, need="automazioni")
                    pending = True
            if not pending:
                break
            self.cancel.wait(0.5)
        self.done = True
        if self.token:
            by = self.cancelled_by
            if by == "arresto del servizio":
                by = t("arresto del servizio")
            who = t("Annullato da {chi}", chi=by) if self.cancelled_by else t("Rientrato")
            pause = ""
            left = self.owner.paused_until - time.monotonic()
            if str(self.cancelled_by or "").startswith("@") and left > 0:   # annullato dal pulsante: la pausa si dice
                pause = " " + t("Automazioni in pausa fino alle {ora}.",
                                ora=time.strftime('%H:%M', time.localtime(time.time() + left)))
            # esito sotto il soggetto, come l'allarme: nella chat resta quale evento era (revisione UX 26/11)
            telegram.close_ask(self.token, t("{evento} alle {ora}.\n\n→ {esito}: {azioni}.", evento=self.what, ora=self.when,
                                             esito=who, azioni=self.summary(final=True)) + pause)
        log.info("azioni: [%s] intervento concluso%s", self.cam, f", annullato da {self.cancelled_by}" if self.cancelled_by else "")

    def _pause_note(self) -> str:
        """Testo: «Annulla e ripristina» mette anche in pausa le automazioni (prima non lo diceva nessun messaggio)."""
        try:
            m = float(self.owner.s.get("pausa_dopo_annulla_minuti", 10))
        except (TypeError, ValueError):
            return ""
        return " " + t("(Annullando, le automazioni restano in pausa {tempo}.)", tempo=fmt_s(m * 60)) if m > 0 else ""

    def _keep_text(self) -> str:
        kept = [a.name for a in self.acts if a.keep_on_alarm and not a.skipped]
        others = [a for a in self.acts if not a.keep_on_alarm and not a.reverted and not a.skipped]
        txt = (t("{nomi} resta nello stato finché non premi «Annulla e ripristina».", nomi=", ".join(kept)) if len(kept) == 1
               else t("{nomi} restano nello stato finché non premi «Annulla e ripristina».", nomi=", ".join(kept)))
        if others:
            txt += " " + t("Altre azioni: rientro come impostato ({nomi}).", nomi=", ".join(a.name for a in others))
        return txt

    def _reset_button(self, text: str):
        """Messaggio con il pulsante "Annulla e ripristina" (sostituisce quello precedente, che perde i pulsanti)."""
        old = self.token
        self.token = telegram.ask(self.owner.cfg, text + " " + self._keep_text() + self._pause_note(),
                                  [(t("Annulla e ripristina"), "annulla")], self._on_button, ttl=30 * 86400,
                                      need="automazioni")
        if old:
            telegram.close_ask(old, t("{evento} alle {ora}: aggiornato dopo la conferma dell'allarme (messaggio sotto).",
                                      evento=self.what, ora=self.when))

    def alarm_confirmed(self, user: str) -> bool:
        """Effrazione confermata da Telegram: le azioni resta_attiva_con_allarme non rientrano piu' da sole.
        False se l'intervento e' gia' concluso o annullato."""
        with self.lock:
            if self.done or self.cancel.is_set():
                return False
            first = self.alarm_by is None
            self.alarm_by = user
        if not first:
            return True
        for act in self.acts:
            if not act.keep_on_alarm or act.skipped:
                continue
            if act.reverted:
                # gia' rientrata per tempo scaduto: torna nello stato (il ciclo la rimanda)
                act.reverted = act.applied = False
                act.revert_ok = None
                log.warning("azioni: [%s] %s rientrata: di nuovo %s (allarme confermato)", self.cam, act.name, value_name(act.state))
            elif act.applied and act._timer_ok():
                with act.lock:   # dopo un eventuale rinnovo in corso, che altrimenti rimetterebbe il timer
                    if not act.reverted:
                        act.send(act.state, timer_s=0)   # niente timer interno: non deve spegnersi da solo
                    elif not self.cancel.is_set():
                        # rientrata proprio ora per tempo scaduto: torna nello stato (il ciclo la rimanda)
                        act.reverted = act.applied = False
                        act.revert_ok = None
        log.warning("azioni: [%s] allarme confermato da %s: fino all'annullamento resta: %s", self.cam, user,
                    ", ".join(a.name for a in self.acts if a.keep_on_alarm) or "nessuna azione")
        self._reset_button(t("Effrazione confermata da {utente} su {camera} ({ora}).", utente=user, camera=self.cam, ora=self.when))
        return True

    def _revert(self, act: Action, why: str):
        with act.lock:
            act.reverted = True                  # prima del comando: un rinnovo del timer che arriva dopo non parte
            ok = act.send(act.final, timer_s=0)  # azzera anche il timer interno
            act.revert_ok = ok
        if ok:
            log.warning("azioni: [%s] %s -> %s (%s)", self.cam, act.name, value_name(act.final), why)
        else:
            log.error("azioni: [%s] %s NON riportato a %s (%s)", self.cam, act.name, value_name(act.final), why)
            telegram.send_text(self.owner.cfg, t("ATTENZIONE: {nome} non risponde, non è tornato {stato}. Controlla l'app.", nome=act.name, stato=value_text(act.final)), need="automazioni")

    def _on_button(self, action, user):
        if action == "annulla":
            self.cancelled_by = "@" + str(user).lstrip("@")
            self.owner.paused_until = time.monotonic() + float(self.owner.s.get("pausa_dopo_annulla_minuti", 10)) * 60
            self.owner.pause_notified = False
            self.cancel.set()

    def stop(self):
        """Arresto del servizio: tutto torna subito allo stato finale."""
        self.cancelled_by = self.cancelled_by or "arresto del servizio"
        self.cancel.set()


class Actions:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.s = cfg.get("azioni_tuya") or {}
        self.lock = threading.Lock()
        self.incident: Incident | None = None
        self.thread: threading.Thread | None = None
        self.paused_until = 0.0
        self.pause_notified = False  # un solo avviso "in pausa" per ogni pausa
        self.recent: dict[str, float] = {}  # camera -> ultima persona confermata con azioni_tuya
        if True:   # nessun interruttore generale (2/12): ogni azione valida e' pronta, la sceglie la telecamera
            for a in self.s.get("azioni", []):
                why = Action.valid(a, cfg)
                if why and why != "disattivata":
                    log.warning("azioni: '%s' saltata: %s", a.get("dispositivo", "?"), why)

    def valid_actions(self) -> list[dict]:
        return [a for a in self.s.get("azioni", []) if Action.valid(a, self.cfg) is None]

    def ready(self) -> bool:
        return bool(self.valid_actions())

    def person(self, cam: str, when: str, what: str | None = None):
        """Evento sul canale «automazioni» (estraneo, accecamento); what = soggetto dei messaggi."""
        if not self.ready():
            return
        with self.lock:
            if _SHUTDOWN:
                log.info("azioni: [%s] servizio in arresto: nessun nuovo intervento", cam)
                return
            self.recent[cam] = time.monotonic()
            if self.incident and not self.incident.done:
                if not self.incident.cancel.is_set():
                    self.incident.touch()
                return
            left = self.paused_until - time.monotonic()
            if left > 0:
                log.info("azioni: [%s] in pausa dopo un annullamento (ancora %.0f min)", cam, left / 60)
                if not self.pause_notified and self.s.get("annulla_da_telegram") and telegram.configured(self.cfg):
                    self.pause_notified = True
                    names = ", ".join(a.get("dispositivo", "?") for a in self.valid_actions())
                    until = time.strftime("%H:%M", time.localtime(time.time() + left))
                    holder = {}
                    holder["t"] = telegram.ask(
                        self.cfg, t("{evento} alle {ora}: {nomi} NON attivati, azioni in pausa fino alle {fino} dopo l'annullamento.",
                                    evento=what or t("Evento su {camera}", camera=cam), ora=when, nomi=names, fino=until),
                        [(t("Attiva adesso"), "riprendi")], lambda a, u: self._resume(cam, when, u, holder.get("t"), what),
                        ttl=left,
                        need="automazioni")
                return
            self._start(cam, when, what=what)

    def alarm_confirmed(self, cam: str, when: str, user: str):
        """Un utente ha confermato l'effrazione da Telegram (allarme intrusione su cam)."""
        if not self.ready() or not any(a.get("resta_attiva_con_allarme") for a in self.valid_actions()):
            return
        if _SHUTDOWN:
            log.info("azioni: [%s] allarme confermato da %s con il servizio in arresto: nessun nuovo intervento",
                     cam, user)
            return
        inc = self.incident
        # fuori dal lock: alarm_confirmed comanda i dispositivi (rete) e person() non deve aspettare
        if inc and not inc.done and not inc.cancel.is_set() and inc.alarm_confirmed(user):
            return
        with self.lock:
            if self.incident is not inc and self.incident and not self.incident.done:
                return  # nel frattempo e' partito un altro intervento
            # nessun intervento in corso: solo se la camera ha le azioni Tuya (persona vista nell'ultima ora)
            if time.monotonic() - self.recent.get(cam, -1e9) > 3600:
                log.info("azioni: [%s] allarme confermato ma la camera non ha azioni Tuya in corso: niente", cam)
                return
            if self._start(cam, when, alarm_by=user):
                self.paused_until = 0.0
                log.warning("azioni: [%s] allarme confermato da %s: azioni riattivate", cam, user)

    def _start(self, cam: str, when: str, alarm_by: str | None = None, what: str | None = None) -> bool:
        """Nuovo intervento. Sempre sotto self.lock, come shutdown() quando accende _SHUTDOWN: dopo l'arresto non
        parte piu' niente (anche se il controllo di chi chiama e' passato un attimo prima)."""
        if _SHUTDOWN:
            log.warning("azioni: [%s] servizio in arresto: intervento non avviato", cam)
            return False
        self.incident = Incident(self, cam, when, what)
        self.incident.alarm_by = alarm_by
        self.thread = threading.Thread(target=self.incident.run, daemon=True)
        self.thread.start()
        return True

    def _resume(self, cam: str, when: str, user: str, token: str | None = None, what: str | None = None):
        """Pulsante "Attiva adesso" sull'avviso di pausa: fine della pausa e azioni subito (pulsante tolto a tutti)."""
        who = "@" + str(user).lstrip("@")
        with self.lock:
            self.paused_until = 0.0
            running = bool(self.incident and not self.incident.done)
            started = False
            if not running:
                started = self._start(cam, when, what=what)
                if started:
                    log.warning("azioni: [%s] pausa terminata da %s, azioni avviate", cam, who)
        if token:
            telegram.close_ask(token, t("Pausa terminata da {utente} ({camera}, {ora}): {esito}", utente=who, camera=cam, ora=when,
                                        esito=t("azioni già in corso.") if running else t("azioni avviate.") if started
                                        else t("servizio in arresto, azioni non avviate.")))

    def seen(self):
        """Persona ancora in vista (evento aperto gia' confermato): il ritorno si sposta in avanti."""
        inc = self.incident
        if inc and not inc.done and not inc.cancel.is_set():
            inc.touch()

    def shutdown(self):
        global _SHUTDOWN
        with self.lock:   # come _start: un intervento partito un attimo prima viene visto qui e fermato
            _SHUTDOWN = True
            inc, th = self.incident, self.thread
        if inc and not inc.done:
            inc.stop()
            if th:
                th.join(20)


_actions: Actions | None = None


def status() -> list[str]:
    """Intervento in corso, in parole (per l'avviso prima di cambiare le telecamere)."""
    a = _actions
    inc = a.incident if a else None
    if not inc or inc.done:
        return []
    names = ", ".join(x.name for x in inc.acts)
    return [t("automazioni in corso per {camera} ({nomi})", camera=inc.cam, nomi=names) if names
            else t("automazioni in corso per {camera}", camera=inc.cam)]


def get(cfg: dict) -> Actions:
    global _actions
    if _actions is None:
        _actions = Actions(cfg)
    return _actions


def shutdown():
    global _SHUTDOWN
    _SHUTDOWN = True   # anche senza interventi finora: get() potrebbe ancora creare Actions dopo l'arresto
    if _actions is not None:
        _actions.shutdown()
