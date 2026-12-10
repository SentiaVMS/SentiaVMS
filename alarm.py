"""Allarme: da un evento che notifica (26/11: «estraneo nella proprieta'» o «telecamera accecata», notifiche.py) all'SOS
della centrale d'allarme Tuya, in rete locale.

config.json -> "allarme_tuya" (versione 2, nessun interruttore: lo sceglie la telecamera): modalita_prova, solo_se_centrale_armata, conferma_da_telegram,
ritardo_secondi, intervallo_minimo_minuti, device_id, ip, local_key, versione_protocollo.
Per camera: canale «allarme» dell'evento in camera["notifiche"] (ripiego: la vecchia voce "allarme_intrusione").
person(cam, when, what): `what` dice quale evento (es. «Estraneo nella proprieta' (nome della telecamera)»); senza, «Evento su
<camera>». La dinamica (domanda o conto alla rovescia, SOS) e' la stessa per tutti gli eventi.

Comportamento (scelte dell'autore, 17/11):
- conferma_da_telegram = true (e Telegram configurato, altrimenti e' ignorata): messaggio con "Suona allarme" / "Ignora"; l'SOS parte solo se un destinatario
  preme "Suona allarme", qualunque sia lo stato della centrale. Nessuna risposta = niente SOS.
- altrimenti: se solo_se_centrale_armata e la centrale e' disarmata -> niente (solo log). Se no, messaggio
  con conto alla rovescia di ritardo_secondi ("Suona subito" / "Annulla"); si annulla anche disarmando la
  centrale durante l'attesa; allo scadere SOS.
- modalita_prova = true: tutto uguale ma l'SOS NON viene inviato (log + Telegram "[PROVA]").
- al massimo un SOS ogni intervallo_minimo_minuti.
- "Suona allarme" / "Suona subito" premuti da un utente = effrazione confermata: le azioni Tuya con
  resta_attiva_con_allarme non rientrano piu' da sole (azioni_tuya.Actions.alarm_confirmed). Lo scadere del conto
  alla rovescia senza risposta non conta come conferma.
DP 101 mode: "1" armato, "2" disarmato, "3" armato in casa, "4" SOS. Questo modulo invia solo "4", e solo
da sos(). Non arma e non disarma mai la centrale.
"""
import logging
import threading
import time

import tinytuya

import azioni_tuya
import telegram
from lingua import t

log = logging.getLogger("sentiavms")
DP_MODE = 101
MODES = {"1": "armata", "2": "disarmata", "3": "armata in casa", "4": "in SOS"}   # valori per il registro (italiano)
ARMED = {"1", "3"}


def mode_text(m: str | None) -> str:
    """Stato della centrale nella lingua in uso (per i messaggi; MODES resta per il registro e collegamenti.py)."""
    shown = {"1": t("armata"), "2": t("disarmata"), "3": t("armata in casa"), "4": t("in SOS")}
    return shown.get(m or "", t("stato sconosciuto"))


def _prefix(prova: bool) -> str:
    return t("[PROVA] ") if prova else ""


class Alarm:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.a = cfg.get("allarme_tuya") or {}
        self.lock = threading.Lock()
        self.last_sos = 0.0
        self.busy = False      # un solo procedimento d'allarme alla volta
        self.sending = False   # SOS in invio: solo allora la centrale non va letta da altri (22/11: prima «busy» fermava
                               # la lettura per tutti i 15 minuti della domanda, e le persone note non si silenziavano)

    # ------------------------------------------------------------------ centrale
    def ready(self) -> bool:
        a = self.a
        return all(a.get(k) and "INSERISCI" not in str(a.get(k))
                                             for k in ("device_id", "ip", "local_key"))

    def _device(self) -> tinytuya.Device:
        d = tinytuya.Device(self.a["device_id"], self.a["ip"], self.a["local_key"],
                            version=float(self.a.get("versione_protocollo", "3.3")))
        d.set_socketTimeout(5)
        return d

    def mode(self) -> str | None:
        try:
            return str(((self._device().status() or {}).get("dps") or {}).get(str(DP_MODE)) or "") or None
        except Exception as e:
            log.warning("allarme: stato della centrale non letto: %s", e)
            return None

    def sos(self, why: str) -> bool:
        if self.a.get("modalita_prova", True):
            log.warning("allarme: SOS NON inviato (modalita' prova) - %s", why)
            telegram.send_text(self.cfg, t("[PROVA] Qui sarebbe partito l'SOS della centrale ({motivo}). Modalità prova attiva: nessuna sirena.", motivo=why), need="allarme")
            return True
        ok, r = False, None
        self.sending = True
        for attempt in range(3):      # fino a 3 tentativi (la centrale puo' essere occupata da un'altra connessione)
            try:
                r = self._device().set_value(DP_MODE, "4")
                ok = isinstance(r, dict) and not r.get("Error")
            except Exception as e:
                ok, r = False, e
            if ok:
                break
            log.warning("allarme: SOS tentativo %d non riuscito: %s", attempt + 1, r)
            time.sleep(1.0)
        self.sending = False
        if ok:
            log.warning("allarme: SOS INVIATO alla centrale - %s", why)
            telegram.send_text(self.cfg, t("🚨 Allarme attivato: SOS inviato alla centrale ({motivo}). Per fermarlo disarma l'antifurto dall'app della centrale.", motivo=why), need="allarme")
        else:
            log.error("allarme: SOS non riuscito (%s): %s", why, r)
            telegram.send_text(self.cfg, t("⚠️ SOS alla centrale NON riuscito ({motivo}): la centrale non risponde. Attiva l'allarme tu dall'app della centrale.", motivo=why), need="allarme")
        return ok

    # ------------------------------------------------------------------ persona confermata
    def person(self, cam: str, when: str, what: str | None = None):
        """Chiamata da un evento che notifica sul canale «allarme» (estraneo, accecamento)."""
        if not self.ready():
            return
        with self.lock:
            gap = float(self.a.get("intervallo_minimo_minuti", 10)) * 60
            if self.busy:
                log.info("allarme: [%s] procedimento gia' in corso", cam)
                return
            if time.time() - self.last_sos < gap:
                log.info("allarme: [%s] SOS gia' inviato da meno di %.0f min: non ripeto", cam, gap / 60)
                return
            self.busy = True
        threading.Thread(target=self._run, args=(cam, when, what), daemon=True).start()

    def _run(self, cam: str, when: str, what: str | None = None):
        try:
            prova = _prefix(bool(self.a.get("modalita_prova", True)))
            # matrice delle dipendenze (tray/Dependencies.swift): senza Telegram configurato la conferma da Telegram
            # non ha effetto e vale il conto alla rovescia
            tg_on = telegram.configured(self.cfg)
            if self.a.get("conferma_da_telegram") and not tg_on:
                log.info("allarme: [%s] Telegram non configurato: conferma da Telegram ignorata, conto alla rovescia", cam)
            subj = what or t("Evento su {camera}", camera=cam)
            if self.a.get("conferma_da_telegram") and tg_on:
                self._ask(cam, when, prova, subj)
            else:
                self._countdown(cam, when, prova, subj)
        finally:
            with self.lock:
                self.busy = False

    def _live(self, cam: str, when: str, user: str, button: str, prova: str):
        """Risposta data dal vivo su Telegram, come dato strutturato nel registro degli eventi (l'indagine la legge:
        segnale AL, «Gia' successo dal vivo»; prima restava solo nel registro del servizio, che dura poche ore)."""
        try:
            import registro_eventi
            registro_eventi.append(self.cfg, {"tipo": "allarme_risposta", "camera": cam, "quando": when, "utente": user,
                                              "pulsante": button, "prova": bool(prova)})
        except Exception as e:
            log.warning("allarme: risposta non registrata: %s", e)

    def _confirmed(self, cam: str, when: str, user: str):
        try:
            azioni_tuya.get(self.cfg).alarm_confirmed(cam, when, user)
        except Exception as e:
            log.error("allarme: azioni Tuya dopo la conferma non aggiornate: %s", e)

    def _fire(self, why: str):
        if self.sos(why):
            with self.lock:
                self.last_sos = time.time()

    def _confirmed_bg(self, cam: str, when: str, user: str):
        """Automazioni dopo la conferma in un thread a parte: i relè lenti non devono ritardare l'SOS."""
        threading.Thread(target=self._confirmed, args=(cam, when, user), daemon=True).start()

    @staticmethod
    def _close(token: str, text: str):
        """Chiude la domanda su Telegram DOPO l'SOS: un errore di rete qui non deve fermare niente."""
        try:
            telegram.close_ask(token, text)
        except Exception as e:
            log.warning("allarme: domanda su Telegram non chiusa: %s", e)

    def _ask(self, cam: str, when: str, prova: str, subj: str | None = None):
        subj = subj or t("Evento su {camera}", camera=cam)
        done = threading.Event()
        state = {}
        decide = threading.Lock()   # pressione e scadenza non si accavallano: vale una sola delle due

        def handler(action, user):
            with decide:
                if done.is_set():
                    return        # vale la prima pressione (le altre arrivano finche' i pulsanti non sono tolti)
                state.update(action=action, user=user)
                done.set()
        timeout = 900
        t0 = time.time()
        token = telegram.ask(self.cfg, prova + t("{evento} alle {ora}. Vuoi far suonare l'allarme?", evento=subj, ora=when),
                             [(t("Suona allarme"), "sos"), (t("Ignora"), "ignora")], handler, ttl=timeout,
                             need="allarme")
        log.info("allarme: [%s] chiesta conferma su Telegram", cam)
        # dopo 30 s: la domanda e' arrivata ad almeno un telefono? (solo nel registro: cosa fa l'allarme non cambia)
        end = t0 + 30
        while not done.is_set() and not telegram.delivered(token) and time.time() < end:
            done.wait(0.5)
        if not done.is_set() and not telegram.delivered(token):
            log.error("allarme: [%s] domanda d'allarme NON consegnata a nessuno: da Telegram non si puo' far suonare", cam)
        done.wait(max(0.0, timeout - (time.time() - t0)))
        # chiusura dell'attesa, risposta o scadenza: da qui una pressione tardiva non cambia piu' l'esito. Prima, alla
        # scadenza, la domanda restava aperta finche' il lettore di Telegram non la chiudeva (fino a ~25 s): chi premeva
        # «Suona allarme» in quel momento riceveva «Ricevuto» ma nessuno aspettava piu' (niente SOS e nessun messaggio)
        with decide:
            done.set()
            action, user = state.get("action"), state.get("user")
        telegram.hold(token)      # esito deciso: le pressioni tardive ricevono «gia' chiusa», nessuna scadenza
        if not action:
            log.info("allarme: [%s] nessuna risposta: niente SOS", cam)
            # chiusura in sottofondo: il procedimento finisce subito come prima (un nuovo allarme non aspetta la rete)
            threading.Thread(target=self._close, daemon=True, args=(
                token, prova + t("{evento} alle {ora}: nessuna risposta in tempo, niente SOS.", evento=subj, ora=when))).start()
            return
        self._live(cam, when, user, "Suona allarme" if action == "sos" else "Ignora", prova)
        if action == "sos":
            # prima l'SOS; le automazioni in parallelo; i messaggi Telegram per ultimi
            self._confirmed_bg(cam, when, user)
            self._fire(t("{camera}, confermato da {utente}", camera=cam, utente=user))
            # esito sotto il soggetto (revisione UX 26/11): nella chat e nel messaggio agli altri resta cosa era successo
            self._close(token, prova + t("{evento} alle {ora}.\n\n→ Allarme richiesto da {utente}.", evento=subj, ora=when, utente=user))
        else:
            self._close(token, prova + t("{evento} alle {ora}.\n\n→ Ignorato da {utente}: niente allarme.", evento=subj, ora=when, utente=user))
            log.info("allarme: [%s] ignorato da %s", cam, user)

    def _countdown(self, cam: str, when: str, prova: str, subj: str | None = None):
        subj = subj or t("Evento su {camera}", camera=cam)
        m0 = self.mode()
        if self.a.get("solo_se_centrale_armata", True):
            if m0 not in ARMED:
                log.info("allarme: [%s] centrale %s: nessun allarme", cam, MODES.get(m0 or "", "irraggiungibile"))
                return
        delay = max(0, int(self.a.get("ritardo_secondi", 45)))
        done = threading.Event()
        state = {}

        def handler(action, user):
            if done.is_set():
                return            # vale la prima pressione
            state.update(action=action, user=user)
            done.set()
        token = telegram.ask(self.cfg, prova + t("{evento} alle {ora}, centrale {stato}. SOS fra {secondi} s se non disarmi l'antifurto o premi «Annulla».",
                                                 evento=subj, ora=when, stato=mode_text(m0), secondi=delay),
                             [(t("Suona subito"), "sos"), (t("Annulla"), "annulla")], handler, ttl=delay + 60,
                             need="allarme")
        log.warning("allarme: [%s] SOS fra %d s (centrale %s)", cam, delay, MODES.get(m0 or "", "?"))
        deadline = time.time() + delay
        while time.time() < deadline:
            if done.wait(1):
                break
            if m0 in ARMED and self.mode() == "2":
                self._close(token, prova + t("{evento} alle {ora}.\n\n→ Annullato: centrale disarmata.", evento=subj, ora=when))
                log.info("allarme: [%s] centrale disarmata durante l'attesa: annullato", cam)
                return
        # chiusura dell'attesa: da qui una pressione tardiva non cambia piu' l'esito (e riceve «gia' chiusa»)
        done.set()
        telegram.hold(token)
        action, user = state.get("action"), state.get("user")
        if action:
            self._live(cam, when, user, "Suona subito" if action == "sos" else "Annulla", prova)
        if action == "annulla":
            self._close(token, prova + t("{evento} alle {ora}.\n\n→ Annullato da {utente}: niente allarme.", evento=subj, ora=when, utente=user))
            log.info("allarme: [%s] annullato da %s", cam, user)
            return
        who = (t("subito da {utente}", utente=user) if action == "sos"
               else t("nessun annullamento in {secondi} s", secondi=delay))
        # prima l'SOS; le automazioni in parallelo; i messaggi Telegram per ultimi
        if action == "sos":
            self._confirmed_bg(cam, when, user)
        self._fire(f"{cam}, {who}")
        self._close(token, prova + t("{evento} alle {ora}.\n\n→ SOS alla centrale ({motivo}).", evento=subj, ora=when, motivo=who))


_alarm: Alarm | None = None


def get(cfg: dict) -> Alarm:
    global _alarm
    if _alarm is None:
        _alarm = Alarm(cfg)
    return _alarm
