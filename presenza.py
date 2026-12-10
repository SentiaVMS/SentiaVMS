"""Simulazione di presenza in casa con le luci e prese Shelly (cloud Shelly), dentro il servizio.

config.json -> "simulazione_presenza":
  attiva                       acceso/spento (anche dal bot Telegram: "Presenza ON/OFF", senza riavvio)
  programmazione               {modo: "ogni_giorno" | "giorni" | "periodi", giorni: ["lun", ..., "dom"],
                               periodi: [{dal: "AAAA-MM-GG", al: "AAAA-MM-GG"}]}: in quali sere la simulazione
                               (accesa) lavora davvero; la serata conta per il giorno in cui inizia
  inizio                       "tramonto" oppure "HH:MM"; minuti_dopo_tramonto (puo' essere negativo)
  fine                         "HH:MM" (anche dopo mezzanotte, es. "00:30")
  variazione_casuale_minuti    inizio e fine spostati a caso ogni sera di +/- questi minuti
  mattina, mattina_inizio/fine accensioni anche al mattino presto (solo se e' ancora buio)
  massimo_accese_insieme       stanze accese contemporaneamente (esclusi i comportamenti "tutta la sera")
  (localita' di casa: impostazione GENERALE in cima al config, localita/latitudine/longitudine, letta con home();
   serve per l'ora del tramonto e per sapere quando e' buio; 0 = non impostate: 18:00)
  luci_su_intrusione, minuti_luci_intrusione   evento «Estraneo nella proprieta'» (canale «automazioni» della
                               telecamera) con il buio e la simulazione attiva: tutte le luci scelte accese per N minuti
  avvisi_telegram              messaggio a inizio serata e per i dispositivi che non rispondono
  dispositivi: [{attivo, nome, stanza, device_id, canale, tipo, comportamento}]

Comportamenti (ognuno con orari diversi ogni sera):
  zona giorno     soggiorno/cucina: periodi lunghi (25-80 min) con pause, per tutta la serata
  passaggio       bagno/corridoio/scale: pochi minuti, piu' volte a sera
  camera da letto qualche visita breve, poi alla fine della serata si accende quando la zona giorno si spegne
  occasionale     una volta a sera (non tutte le sere) per 10-40 minuti, es. studio
  tutta la sera   accesa dall'inizio alla fine, es. luce d'ingresso o del giardino

Negli orari della simulazione le uscite scelte seguono il programma (7/12): a intervalli si legge lo stato vero e si
corregge (accesa quando dovrebbe essere spenta, o il contrario), e alla fine dell'orario si verifica che sia tutto
spento. Fuori da quegli orari non si tocca niente. Ogni accensione imposta anche il timer interno del dispositivo (toggle_after): se il Mac o il servizio si
fermano, la luce si spegne da sola 10 minuti dopo la fine prevista. Le uscite accese dalla simulazione sono annotate in CODE/.presenza_stato.json: dopo un riavvio del
servizio si riprende lo stesso programma della serata (stesso seme casuale) e si spegne cio' che va spento.
"""
import hashlib
import json
import logging
import math
import os
import random
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))  # l'app lo lancia con python -I: cartella dello script fuori dal path
import shelly  # noqa: E402
import telegram  # noqa: E402

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
import lingua  # noqa: E402
from lingua import t  # noqa: E402
CONFIG = percorsi.config()
STATE = percorsi.dato(".presenza_stato.json")
TICK_S = 20
GRACE_S = 120  # la piattaforma Shelly a volte da' per qualche momento un dispositivo fuori linea: si riprova a ogni
# giro (20 s) e solo dopo questo tempo lo si segnala come errore
VERIFY_S = 120   # durante l'orario della simulazione: ogni quanto si confronta lo stato VERO delle uscite col programma
SETTLE_S = 60    # dopo un comando lo stato letto dal cloud puo' essere ancora quello di prima: per un po' non si giudica
SWEEP_S = 1800   # dopo la fine dell'orario: per quanto si insiste a verificare che sia tutto spento
SAFETY_MARGIN_S = 600  # timer interno del dispositivo: si spegne da solo 10 min dopo la fine prevista
log = logging.getLogger("sentiavms")

COMPORTAMENTI = ("zona giorno", "passaggio", "camera da letto", "occasionale", "tutta la sera")
DEFAULTS = {
    "attiva": False, "inizio": "tramonto", "minuti_dopo_tramonto": 15, "fine": "23:30",
    "variazione_casuale_minuti": 25, "mattina": False, "mattina_inizio": "06:45", "mattina_fine": "07:45",
    "massimo_accese_insieme": 3, "latitudine": 0.0, "longitudine": 0.0, "luci_su_intrusione": True,
    "minuti_luci_intrusione": 5, "avvisi_telegram": True, "dispositivi": [], "localita": "",
}
GIORNI = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]       # valori del config (non tradurre)
_GIORNI_MOSTRATI = {"en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]}


def day_name(d: date) -> str:
    """Giorno della settimana abbreviato nella lingua in uso (nei messaggi; %a dipende dalla lingua del sistema)."""
    return _GIORNI_MOSTRATI.get(lingua.attuale(), GIORNI)[d.weekday()]


def scheduled(s: dict, day: date) -> bool:
    """La sera di questo giorno e' programmata? (oltre ad 'attiva')"""
    p = s.get("programmazione") or {}
    mode = p.get("modo", "ogni_giorno")
    if mode == "giorni":
        return GIORNI[day.weekday()] in [str(g).lower()[:3] for g in p.get("giorni", [])]
    if mode == "periodi":
        for per in p.get("periodi", []):
            try:
                if date.fromisoformat(str(per["dal"])) <= day <= date.fromisoformat(str(per["al"])):
                    return True
            except (KeyError, ValueError):
                continue
        return False
    return True


def next_scheduled(s: dict, day: date, limit: int = 400) -> date | None:
    for i in range(limit):
        d = day + timedelta(days=i)
        if scheduled(s, d):
            return d
    return None


def home(cfg: dict) -> tuple[float, float]:
    """Coordinate di casa, impostazione generale (localita, latitudine, longitudine in cima al config; scelta dell'autore
    20/11). Ripiego: il vecchio posto dentro simulazione_presenza. (0, 0) = non impostate."""
    for src in (cfg, cfg.get("simulazione_presenza") or {}):
        try:
            lat, lon = float(src.get("latitudine") or 0), float(src.get("longitudine") or 0)
        except (TypeError, ValueError):
            continue
        if lat or lon:
            return lat, lon
    return 0.0, 0.0


def settings(cfg: dict) -> dict:
    s = {**DEFAULTS, **(cfg.get("simulazione_presenza") or {})}
    s["latitudine"], s["longitudine"] = home(cfg)     # la localita' di casa e' generale
    return s


def key(d: dict) -> str:
    return f"{d.get('device_id')}:{int(d.get('canale', 0))}"


def hm(text: str, day: date) -> datetime:
    h, m = (int(x) for x in str(text).strip().split(":")[:2])
    return datetime.combine(day, datetime.min.time()) + timedelta(hours=h, minutes=m)


# ---------------------------------------------------------------- sole (algoritmo NOAA semplificato)
def sun_times(day: date, lat: float, lon: float) -> tuple[datetime, datetime] | None:
    """(alba, tramonto) in ora locale, o None se le coordinate non sono impostate."""
    if not lat and not lon:
        return None
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    la = math.radians(lat)
    cos_h = (math.cos(math.radians(90.833)) - math.sin(la) * math.sin(decl)) / (math.cos(la) * math.cos(decl))
    if abs(cos_h) > 1:
        return None
    ha = math.degrees(math.acos(cos_h))
    midnight = datetime.combine(day, datetime.min.time())
    offset = -time.altzone if time.localtime(midnight.timestamp() + 43200).tm_isdst else -time.timezone
    utc = lambda minutes: midnight + timedelta(minutes=minutes + offset / 60)  # noqa: E731
    return utc(720 - 4 * (lon + ha) - eqt), utc(720 - 4 * (lon - ha) - eqt)


def is_dark(s: dict, now: datetime) -> bool:
    st = sun_times(now.date(), float(s["latitudine"] or 0), float(s["longitudine"] or 0))
    if st is None:
        return not (7 <= now.hour < 18)
    rise, sunset = st
    return now < rise - timedelta(minutes=20) or now > sunset + timedelta(minutes=10)


# ---------------------------------------------------------------- programma della serata
def evening_window(s: dict, day: date, rnd: random.Random) -> tuple[datetime, datetime]:
    var = max(0, int(s["variazione_casuale_minuti"]))
    jitter = lambda: timedelta(minutes=rnd.randint(-var, var))  # noqa: E731
    if str(s["inizio"]).strip().lower() == "tramonto":
        st = sun_times(day, float(s["latitudine"] or 0), float(s["longitudine"] or 0))
        start = (st[1] if st else hm("18:00", day)) + timedelta(minutes=int(s["minuti_dopo_tramonto"]))
    else:
        start = hm(s["inizio"], day)
    start += jitter()
    end = hm(s["fine"], day)
    if end <= start - timedelta(hours=2):  # fine dopo mezzanotte
        end += timedelta(days=1)
    end += jitter()
    return start, max(end, start + timedelta(minutes=30))


def plan(s: dict, day: date, seed: str) -> dict:
    """Programma di un giorno: {"finestre": [(inizio, fine, nome)], "intervalli": {chiave: [(on, off)]}}."""
    rnd = random.Random(hashlib.sha256(f"{seed}|{day.isoformat()}".encode()).hexdigest())
    devs = [d for d in s["dispositivi"] if d.get("attivo", True) and d.get("device_id")]
    windows = [(*evening_window(s, day, rnd), "sera")]
    if s.get("mattina"):
        ms, me = hm(s["mattina_inizio"], day), hm(s["mattina_fine"], day)
        st = sun_times(day, float(s["latitudine"] or 0), float(s["longitudine"] or 0))
        if st:
            me = min(me, st[0] + timedelta(minutes=10))  # al mattino serve solo finche' e' buio
        if me - ms >= timedelta(minutes=15):
            windows.append((ms + timedelta(minutes=rnd.randint(0, 10)), me - timedelta(minutes=rnd.randint(0, 10)), "mattina"))
    out: dict[str, list] = {key(d): [] for d in devs}
    m = lambda a, b: timedelta(minutes=rnd.uniform(a, b))  # noqa: E731
    for w0, w1, wname in windows:
        night_at = w1  # fine della zona giorno: poi camera da letto
        candidates = []  # (on, off, chiave, comportamento) soggetti al limite di contemporaneita'
        for d in devs:
            k, kind = key(d), d.get("comportamento", "zona giorno")
            if kind == "tutta la sera":
                out[k].append((w0 + m(0, 4), w1 + m(0, 6)))
            elif kind == "zona giorno":
                t = w0 + m(0, 15)
                while t < w1 - timedelta(minutes=10):
                    off = min(t + (m(25, 80) if wname == "sera" else m(15, 45)), w1 + m(-3, 3))
                    candidates.append((t, off, k, kind))
                    t = off + m(4, 30)
            elif kind == "passaggio":
                t = w0 + m(5, 30)
                while t < w1 + timedelta(minutes=20):
                    candidates.append((t, t + m(1, 6), k, kind))
                    t += m(20, 60)
            elif kind == "camera da letto":
                if wname == "sera":
                    if rnd.random() < 0.6:
                        t = w0 + (w1 - w0) * rnd.uniform(0.2, 0.7)
                        candidates.append((t, t + m(3, 15), k, kind))
                    on = night_at + m(-2, 3)
                    out[k].append((on, on + m(10, 35)))  # andare a letto: sempre, fuori dal limite
                else:
                    t = w0 + m(0, 5)
                    out[k].append((t, t + m(5, 15)))
            elif kind == "occasionale" and rnd.random() < 0.55:
                t = w0 + (w1 - w0) * rnd.uniform(0.1, 0.8)
                candidates.append((t, t + m(10, 40), k, kind))
        limit = max(1, int(s["massimo_accese_insieme"]))
        busy: list[tuple[datetime, datetime]] = []
        for on, off, k, kind in sorted(candidates):
            overlapping = sorted(e for b, e in busy if b < off and e > on)
            if len(overlapping) >= limit:
                shift = overlapping[0] + m(0.5, 3) - on
                if kind == "zona giorno" or shift > timedelta(minutes=20):
                    continue
                on, off = on + shift, off + shift
            busy.append((on, off))
            out[k].append((on, off))
    return {"finestre": windows, "intervalli": out}


def describe(p: dict) -> str:
    parts = [t("{orari} (mattina)", orari=f"{w0:%H:%M}-{w1:%H:%M}") if n == "mattina" else f"{w0:%H:%M}-{w1:%H:%M}"
             for w0, w1, n in p["finestre"]]
    n = sum(len(v) for v in p["intervalli"].values())
    return t("{orari}, {n} accensioni", orari=', '.join(parts), n=n)


# ---------------------------------------------------------------- motore
class Simulator:
    def __init__(self):
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.mtime = 0.0
        self.cfg: dict = {}
        self.s: dict = dict(DEFAULTS)
        st = self._load_state()
        self.seed = st.get("seme") or os.urandom(8).hex()
        self.ours: set[str] = set(st.get("accese", []))
        self.override_until: datetime | None = None
        self.announced: str = st.get("annunciata", "")
        self.failed: dict[str, str] = {}   # chiave -> giorno dell'ultimo avviso di errore
        self.first_fail: dict[str, datetime] = {}   # chiave -> primo tentativo fallito della serie in corso
        self.commanded: dict[str, datetime] = {}    # chiave -> ultimo comando riuscito
        self.fixing: set[str] = set()               # uscite trovate nello stato sbagliato e non ancora corrette
        self.verified = datetime.min                # ultima verifica degli stati veri
        self.swept: str = st.get("verificata", "")  # fine dell'orario gia' verificata («tutto spento»)
        self.sweep_sent: set[str] = set()           # verifica finale: uscite senza stato leggibile gia' spente una volta
        self.plans: dict[date, dict] = {}
        self.thread: threading.Thread | None = None

    # ------------------------------------------------ stato su disco
    def _load_state(self) -> dict:
        try:
            return json.loads(STATE.read_text())
        except (OSError, ValueError):
            return {}

    def _save_state(self):
        tmp = STATE.with_name(STATE.name + ".tmp")
        tmp.write_text(json.dumps({"seme": self.seed, "accese": sorted(self.ours), "annunciata": self.announced,
                                   "verificata": self.swept}))
        os.chmod(tmp, 0o600)
        tmp.replace(STATE)

    # ------------------------------------------------ configurazione
    def _reload(self) -> bool:
        try:
            mt = CONFIG.stat().st_mtime
            if mt == self.mtime:
                return False
            self.cfg = json.loads(CONFIG.read_text())
        except (OSError, ValueError) as e:
            log.warning("presenza: config.json non letto: %s", e)
            return False
        self.mtime = mt
        self.s = settings(self.cfg)
        self.plans.clear()
        return True

    def devices(self) -> dict[str, dict]:
        return {key(d): d for d in self.s["dispositivi"] if d.get("attivo", True) and d.get("device_id")}

    def plan_for(self, day: date) -> dict:
        if day not in self.plans:
            self.plans[day] = plan(self.s, day, self.seed)
        return self.plans[day]

    def desired(self, now: datetime) -> set[str]:
        """Uscite che a quest'ora dovrebbero essere accese."""
        if not self.s["attiva"]:
            return set()
        want = set()
        for day in (now.date() - timedelta(days=1), now.date()):
            if not scheduled(self.s, day):
                continue
            for k, ivs in self.plan_for(day)["intervalli"].items():
                if any(a <= now < b for a, b in ivs):
                    want.add(k)
        if self.override_until and now < self.override_until:
            want |= set(self.devices())
        return want & set(self.devices())

    def on_until(self, k: str, now: datetime) -> datetime:
        """Fino a quando l'uscita deve restare accesa (per il timer di sicurezza del dispositivo)."""
        end = now
        for day in (now.date() - timedelta(days=1), now.date()):
            if not scheduled(self.s, day):
                continue
            for a, b in self.plan_for(day)["intervalli"].get(k, []):
                if a <= now < b:
                    end = max(end, b)
        if self.override_until and now < self.override_until:
            end = max(end, self.override_until)
        return end

    def spans(self, now: datetime) -> list[tuple[datetime, datetime]]:
        """Orari della simulazione (ieri e oggi): dall'inizio di ogni finestra alla fine dell'ULTIMA accensione
        prevista (camera da letto e passaggi finiscono dopo la fine della finestra). Dentro questi orari le uscite
        scelte devono stare come dice il programma; fuori non si tocca niente."""
        if not self.s["attiva"] or not self.devices():
            return []
        out = []
        for day in (now.date() - timedelta(days=1), now.date()):
            if not scheduled(self.s, day):
                continue
            p = self.plan_for(day)
            for w0, w1, _ in p["finestre"]:
                ends = [b for ivs in p["intervalli"].values() for a, b in ivs
                        if w0 - timedelta(minutes=5) <= a <= w1 + timedelta(minutes=30)]
                out.append((w0, max([w1] + ends)))
        return out

    # ------------------------------------------------ ciclo
    def start(self):
        self.thread = threading.Thread(target=self._loop, daemon=True, name="presenza")
        self.thread.start()

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                with self.lock:
                    self._reload()
                    self._tick(datetime.now())
            except Exception as e:  # il servizio non deve fermarsi per un errore qui
                log.exception("presenza: errore nel ciclo: %s", e)
            self.stop_event.wait(TICK_S)

    def _tick(self, now: datetime):
        devs = self.devices()
        want = self.desired(now)
        to_on = [k for k in want if k not in self.ours]
        # si spegne cio' che abbiamo acceso e non serve piu' (anche dispositivi tolti dall'elenco)
        to_off = [k for k in self.ours if k not in want]
        # verifica degli stati veri (7/12, richiesta dell'autore): durante l'orario ogni VERIFY_S; alla fine dell'orario
        # finche' tutto risulta spento (al massimo SWEEP_S)
        sp = self.spans(now)
        inside = any(a <= now < b for a, b in sp)
        ended = [b for _, b in sp if b <= now < b + timedelta(seconds=SWEEP_S)]
        override = bool(self.override_until and now < self.override_until)
        since = (now - self.verified).total_seconds()
        mode = None
        if inside:
            if since >= VERIFY_S:
                mode = "verifica"
        sweeping = bool(ended) and self.swept != max(ended).isoformat()     # verifica di fine orario ancora aperta
        if not inside and sweeping and not override and since >= SETTLE_S:
            mode = "fine"
        if not (inside or sweeping):
            self.fixing.clear()
        for k in [k for k in self.first_fail if k not in to_on and k not in to_off and k not in self.fixing]:
            del self.first_fail[k]      # non serve piu' comandarlo: la serie di tentativi falliti finisce qui
        if not (to_on or to_off or mode):
            self._announce(now)
            return
        if not shelly.configured(self.cfg):
            log.warning("presenza: chiave Shelly Cloud non compilata, simulazione ferma")
            return
        cloud = shelly.Cloud(self.cfg)
        # prima gli spegnimenti: non dipendono dalla lettura dello stato (se non riesce, si spegne comunque)
        for k in to_off:
            d = devs.get(k) or {"device_id": k.split(":")[0], "canale": int(k.split(":")[1]), "nome": k}
            if self._set(cloud, d, False, now=now):
                self.ours.discard(k)
        statuses = {}
        if to_on or mode:
            try:
                statuses = cloud.all_status()
            except shelly.ShellyError as e:
                log.warning("presenza: stato Shelly non letto: %s", e)
                if to_off:
                    self._save_state()
                return
        for k in to_on:
            d = devs[k]
            st = statuses.get(d["device_id"]) or {}
            # «fuori linea» nello stato letto non ferma il comando: l'indicazione puo' essere in ritardo, decide la
            # piattaforma quando lo riceve (se e' davvero fuori linea lo rifiuta e si riprova al prossimo giro)
            if st and not shelly.online(st):
                log.info("presenza: %s risulta fuori linea nello stato letto: provo comunque", d.get("nome", k))
            if shelly.output_state(st, d) is True and not inside:
                continue  # fuori dall'orario (luci per un estraneo): gia' accesa da qualcuno, non e' nostra
            # nell'orario della simulazione un'uscita gia' accesa si prende in carico: comando con il timer di sicurezza
            safety = (self.on_until(k, now) - now).total_seconds() + SAFETY_MARGIN_S
            if self._set(cloud, d, True, safety, now):
                self.ours.add(k)
        if mode:
            self._verify(now, cloud, statuses, devs, want, final=mode == "fine", end=max(ended) if ended else None)
        self._save_state()
        self._announce(now)

    def _verify(self, now: datetime, cloud: "shelly.Cloud", statuses: dict, devs: dict, want: set,
                final: bool, end: datetime | None):
        """Confronta lo stato vero di ogni uscita scelta con il programma e lo corregge: spegne cio' che dovrebbe
        essere spento (anche se acceso da altri), riaccende cio' che dovrebbe essere acceso. final = verifica di fine
        orario: si ripete finche' tutte le uscite raggiungibili risultano spente."""
        self.verified = now
        wrong, waiting = set(), False
        for k, d in devs.items():
            name = d.get("nome", k)
            if (now - self.commanded.get(k, datetime.min)).total_seconds() < SETTLE_S:
                waiting = True      # appena comandata: lo stato letto puo' essere ancora quello di prima
                if k in self.fixing:
                    wrong.add(k)
                continue
            st = statuses.get(d["device_id"]) or {}
            out = shelly.output_state(st, d)
            if st and not shelly.online(st):
                # «fuori linea» della piattaforma spesso dura poco (l'autore, 7/12): non e' un motivo per saltarla. Se lo
                # stato non torna si prova comunque il comando (decide la piattaforma); la verifica finale resta aperta
                # finche' il dispositivo non torna in linea e si puo' leggere davvero
                if final:
                    waiting = True
                log.info("presenza: %s risulta fuori linea nello stato letto", name)
            if k in want:
                if out is False:
                    log.warning("presenza: %s doveva essere acceso ed era spento: lo riaccendo", name)
                    safety = (self.on_until(k, now) - now).total_seconds() + SAFETY_MARGIN_S
                    if self._set(cloud, d, True, safety, now):
                        self.ours.add(k)
                    wrong.add(k)
            elif out is True or (final and out is None and k not in self.sweep_sent):
                if out is True:
                    log.warning("presenza: %s doveva essere spento ed era acceso: lo spengo", name)
                else:
                    self.sweep_sent.add(k)      # stato non leggibile: uno spegnimento per sicurezza, una volta
                if self._set(cloud, d, False, now=now):
                    self.ours.discard(k)
                wrong.add(k)
        self.fixing = wrong
        if final and end and not wrong and not waiting:
            self.swept = end.isoformat()
            self.sweep_sent.clear()
            log.info("presenza: fine dell'orario della simulazione, verificato: tutto spento")

    def _set(self, cloud: "shelly.Cloud", d: dict, on: bool, toggle_after: float | None = None,
             now: datetime | None = None) -> bool:
        try:
            cloud.set(d, on, toggle_after)
            self.first_fail.pop(key(d), None)
            self.commanded[key(d)] = now or datetime.now()
            log.info("presenza: %s %s", d.get("nome", key(d)), "acceso" if on else "spento")
            return True
        except shelly.ShellyError as e:
            self._fail(d, str(e), now or datetime.now(), shelly.error_text(e))
            return False

    def _fail(self, d: dict, why: str, now: datetime, shown: str | None = None):
        k = key(d)
        since = (now - self.first_fail.setdefault(k, now)).total_seconds()
        if since < GRACE_S:     # ritardo breve della piattaforma: nessun errore, si riprova al prossimo giro
            log.info("presenza: %s non ancora comandato (%s): riprovo", d.get("nome", k), why)
            return
        log.warning("presenza: %s non comandato da %d s: %s", d.get("nome", k), since, why)
        if self.failed.get(k) != now.date().isoformat() and self._tg():
            self.failed[k] = now.date().isoformat()
            telegram.send_text(self.cfg, t("Simulazione presenza: {nome} non risponde ({motivo}).", nome=d.get('nome', k),
                                           motivo=shown or why))

    def _tg(self) -> bool:
        return telegram.configured(self.cfg)      # messaggi informativi: sempre, se Telegram e' configurato (2/12)

    def _announce(self, now: datetime):
        """Un messaggio all'inizio di ogni serata simulata."""
        if not self.s["attiva"] or not scheduled(self.s, now.date()):
            return
        p = self.plan_for(now.date())
        w0, w1, _ = p["finestre"][0]
        tag = now.date().isoformat()
        if w0 <= now < w1 and self.announced != tag:
            self.announced = tag
            self._save_state()
            if self._tg():
                telegram.send_text(self.cfg, t("Simulazione presenza: inizia la serata ({programma}).", programma=describe(p)))

    # ------------------------------------------------ dall'esterno
    def person(self, cam: str, when: str, what: str | None = None):
        """Evento «estraneo» sul canale «automazioni» (26/11; prima: persona confermata): con il buio e la simulazione
        attiva, tutte le luci accese. what = soggetto dei messaggi (senza: «Evento su <camera>»)."""
        with self.lock:
            self._reload()
            if not (self.s["attiva"] and self.s.get("luci_su_intrusione") and self.devices()):
                return
            now = datetime.now()
            # serata in corso (anche dopo mezzanotte) o giorno programmato
            if not (scheduled(self.s, now.date()) or (now.hour < 12 and scheduled(self.s, now.date() - timedelta(days=1)))):
                return
            if not is_dark(self.s, now):
                return
            first = not (self.override_until and now < self.override_until)
            self.override_until = now + timedelta(minutes=max(1, int(self.s["minuti_luci_intrusione"])))
            log.warning("presenza: [%s] %s alle %s -> luci della simulazione accese fino alle %s",
                        cam, what or "evento", when, f"{self.override_until:%H:%M}")
            if first and self._tg():
                telegram.send_text(self.cfg, t("{evento} alle {ora}: accendo le luci della simulazione ({n}) per {minuti} min.",
                                               evento=what or t("Evento su {camera}", camera=cam), ora=when,
                                               n=len(self.devices()), minuti=self.s['minuti_luci_intrusione']))
            self._tick(now)

    def summary(self) -> str:
        with self.lock:
            self._reload()
            if not self.s["attiva"]:
                return t("spenta")
            if not self.devices():
                return t("attiva, ma nessun dispositivo scelto")
            now = datetime.now()
            today = now.date()
            p = self.plan_for(today)
            start = today if (scheduled(self.s, today) and now <= p["finestre"][0][1]) else next_scheduled(self.s, today + timedelta(days=1))
            if start is None:
                return t("attiva, ma nessuna sera programmata")
            p = self.plan_for(start)
            if start == today:
                return (t("attiva, oggi {programma}; accese ora: {n}", programma=describe(p), n=len(self.ours)) if self.ours
                        else t("attiva, oggi {programma}", programma=describe(p)))
            if start == today + timedelta(days=1):
                return t("attiva, domani {programma}", programma=describe(p))
            return t("attiva, prossima sera {giorno} {data} ({programma})", giorno=day_name(start), data=f"{start:%d/%m}",
                     programma=describe(p))

    def shutdown(self):
        """Arresto del servizio: le luci accese restano come sono (niente buio improvviso durante un riavvio).
        Al riavvio si riprende lo stesso programma; se il servizio non riparte, ogni uscita si spegne da sola
        con il proprio timer interno (toggle_after) 10 minuti dopo la fine prevista."""
        self.stop_event.set()
        with self.lock:
            self._save_state()


_sim: Simulator | None = None


def get() -> Simulator:
    global _sim
    if _sim is None:
        _sim = Simulator()
    return _sim


def start():
    get().start()


def shutdown():
    if _sim is not None:
        _sim.shutdown()


if __name__ == "__main__":  # anteprima dei programmi dei prossimi giorni, senza comandare nulla
    import sys
    cfg = json.loads(CONFIG.read_text())
    s = settings(cfg)
    seed = Simulator().seed
    if not s.get("attiva"):
        print(t("Simulazione spenta: nessuna sera verrà simulata. Ecco cosa farebbe se fosse accesa."))
    for i in range(int(sys.argv[1]) if len(sys.argv) > 1 else 3):
        day = date.today() + timedelta(days=i)
        head = f"{day_name(day)} {day:%d/%m}"     # nomi propri: %a dipende dalla lingua del sistema
        if not scheduled(s, day):                          # stessa regola del servizio («Quando»)
            print("\n" + t("{giorno}: non programmata", giorno=head))
            continue
        p = plan(s, day, seed)
        print(f"\n{head}: {describe(p)}")
        names = {key(d): d.get("nome", key(d)) for d in s["dispositivi"]}
        for k, ivs in p["intervalli"].items():
            for a, b in sorted(ivs):
                print(f"   {a:%H:%M}-{b:%H:%M}  {names.get(k, k)}")
