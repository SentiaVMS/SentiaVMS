"""Programmazioni dell'analisi video (richiesta dell'autore del 20/11).

Una programmazione accende, in certi momenti, l'analisi di alcune telecamere. Cosa inviano e quali azioni fanno partire
lo decide sempre la telecamera (versione 2 delle impostazioni, 2/12: niente piu' «servizi» della programmazione).

config.json -> "programmazioni": [ {id, nome, attiva (abilitata), quando: {modo: "ogni_giorno" | "giorni" | "date" |
"periodi", giorni: ["lun", ...], date: ["AAAA-MM-GG", ...], periodi: [{dal, al}], fascia: "sempre" | "notte" |
"giorno" | "orari", dalle: "HH:MM", alle: "HH:MM"}, telecamere: [nomi delle telecamere fisiche]} ]

Regole
- Il config delle telecamere non viene MAI riscritto: il servizio calcola "telecamera + programmazioni in corso"
  (overlay) e lo ricalcola ogni 30 s; all'inizio e alla fine cambiano solo le telecamere toccate, senza ripartire
  (recorder.Cameras).
- Mentre e' in corso: le sue telecamere sono accese e analizzate.
- Una serata che passa la mezzanotte appartiene al giorno in cui inizia ("di notte" = dal tramonto all'alba,
  "di giorno" = dall'alba al tramonto, coordinate della localita' di casa, impostazione generale).
- "Interrompi ora" vale per l'occorrenza in corso (.programmazioni_stato.json): ripartira' la volta successiva
  (senza fine, ogni giorno tutto il giorno: fino a mezzanotte, vedi stop_until_midnight).
- Il controllo nel servizio avvisa su Telegram a ogni inizio, fine o interruzione.

Uso: .venv/bin/python programmazioni.py --stato            JSON: per ognuna attiva ora, fine, prossimo inizio
     .venv/bin/python programmazioni.py --interrompi <id>  interrompe l'occorrenza in corso
"""
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
CONFIG = percorsi.config()
STATE = percorsi.dato(".programmazioni_stato.json")
SERVICE = "local.sentiavms.servizio"
GIORNI = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
LENS = re.compile(r" (obiettivo \d+|superiore|inferiore)$")
log = logging.getLogger("sentiavms")


# --------------------------------------------------------------------------- quando
def schedules(cfg: dict) -> list[dict]:
    return [p for p in cfg.get("programmazioni", []) if isinstance(p, dict)]


def _day_ok(q: dict, d: date) -> bool:
    mode = q.get("modo", "ogni_giorno")
    if mode == "giorni":
        return GIORNI[d.weekday()] in [str(g).lower()[:3] for g in q.get("giorni", [])]
    if mode == "date":
        return d.isoformat() in [str(x) for x in q.get("date", [])]
    if mode == "periodi":
        for per in q.get("periodi", []):
            try:
                if date.fromisoformat(str(per["dal"])) <= d <= date.fromisoformat(str(per["al"])):
                    return True
            except (KeyError, ValueError):
                continue
        return False
    return True


def _hm(text: str, d: date) -> datetime:
    h, m = (int(x) for x in str(text or "00:00").split(":")[:2])
    return datetime.combine(d, datetime.min.time()).replace(hour=h % 24, minute=m % 60)


def _sun(cfg: dict, d: date):
    try:
        import presenza
        return presenza.sun_times(d, *presenza.home(cfg))
    except Exception:
        return None


def window(cfg: dict, q: dict, d: date) -> tuple[datetime, datetime] | None:
    """Finestra di attivita' che inizia nel giorno d (puo' finire il giorno dopo), o None se d non vale."""
    if not _day_ok(q, d):
        return None
    band = q.get("fascia", "sempre")
    start = datetime.combine(d, datetime.min.time())
    if band == "notte":
        s0, s1 = _sun(cfg, d), _sun(cfg, d + timedelta(days=1))
        a = s0[1] if s0 else start.replace(hour=18)
        b = s1[0] if s1 else start.replace(hour=7) + timedelta(days=1)
        return a, b
    if band == "giorno":
        s = _sun(cfg, d)
        return (s[0], s[1]) if s else (start.replace(hour=7), start.replace(hour=18))
    if band == "orari":
        a, b = _hm(q.get("dalle", "22:00"), d), _hm(q.get("alle", "06:00"), d)
        if b <= a:
            b += timedelta(days=1)
        return a, b
    return start, start + timedelta(days=1)


ENDLESS_DAYS = 400   # giorni interi di fila oltre i quali una programmazione «tutto il giorno» e' continua


def _current(cfg: dict, p: dict, now: datetime) -> tuple[datetime, datetime, bool] | None:
    """Occorrenza in corso adesso (inizio, fine, senza fine), se c'e'."""
    q = p.get("quando") or {}
    for d in (now.date() - timedelta(days=1), now.date()):
        w = window(cfg, q, d)
        if w and w[0] <= now < w[1]:
            if q.get("fascia", "sempre") == "sempre":       # giorni interi di fila: una sola occorrenza
                a, b = w
                endless = True
                for _ in range(ENDLESS_DAYS):
                    if not _day_ok(q, b.date()):
                        endless = False
                        break
                    b += timedelta(days=1)
                while _day_ok(q, (a - timedelta(days=1)).date()) and (w[0] - a).days < ENDLESS_DAYS:
                    a -= timedelta(days=1)
                return a, b, endless
            return w[0], w[1], False
    return None


def current(cfg: dict, p: dict, now: datetime) -> tuple[datetime, datetime] | None:
    """Occorrenza in corso adesso (inizio, fine), se c'e'."""
    w = _current(cfg, p, now)
    return (w[0], w[1]) if w else None


def stop_until_midnight(cfg: dict, p: dict, now: datetime | None = None) -> bool:
    """Programmazione senza fine il cui inizio si sposta ogni giorno: «Interrompi ora» vale solo fino a mezzanotte,
    poi la programmazione riparte da sola (l'interruzione e' legata all'inizio dell'occorrenza)."""
    now = now or datetime.now()
    w = _current(cfg, p, now)
    if not w or not w[2]:
        return False
    w2 = _current(cfg, p, datetime.combine(now.date() + timedelta(days=1), datetime.min.time()))
    return bool(w2) and w2[0] != w[0]


def next_start(cfg: dict, p: dict, now: datetime, days: int = 400) -> datetime | None:
    q = p.get("quando") or {}
    for i in range(days):
        w = window(cfg, q, now.date() + timedelta(days=i))
        if w and w[0] > now:
            return w[0]
    return None


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def active(cfg: dict, now: datetime | None = None) -> list[dict]:
    """Programmazioni in corso adesso (abilitate, nella loro finestra, non interrotte), con "fine"."""
    now = now or datetime.now()
    st = _state().get("interrotte", {})
    out = []
    for p in schedules(cfg):
        if not p.get("attiva", True) or not p.get("telecamere"):
            continue
        w = _current(cfg, p, now)
        if not w:
            continue
        if st.get(str(p.get("id"))) == w[0].isoformat(timespec="minutes"):
            continue                       # questa occorrenza e' stata interrotta dall'utente
        out.append({**p, "inizio": w[0], "fine": w[1], "senza_fine": w[2]})
    return out


# --------------------------------------------------------------------------- applicazione
def overlay(cfg: dict, now: datetime | None = None) -> dict:
    """Telecamere con le programmazioni in corso sovrapposte (in memoria: il file non cambia)."""
    act = active(cfg, now)
    if not act:
        return cfg
    # versione 2 (2/12): la programmazione decide solo QUANDO una telecamera e' in analisi; cosa invia lo decide la
    # telecamera (scheda › Notifiche)
    want = {str(n) for p in act for n in p.get("telecamere", [])}
    cams = []
    for c in cfg.get("telecamere", []):
        name = str(c.get("nome") or "")
        key = LENS.sub("", name) if LENS.search(name) else name
        if key in want or name in want:
            c = {**c, "attiva": True}
        cams.append(c)
    out = {**cfg, "telecamere": cams, "_programmazioni_in_corso": [p.get("nome") for p in act]}
    return out


def _ids(cfg: dict) -> set[str]:
    return {str(p.get("id")) for p in active(cfg)}


def _restart():
    subprocess.Popen(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{SERVICE}"], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def watch(stop_event: threading.Event):
    """Nel servizio: a ogni inizio o fine di una programmazione avvisa su Telegram (le telecamere le cambia
    recorder.Cameras, senza ripartire)."""
    def run():
        try:
            at_start = _ids(json.loads(CONFIG.read_text()))
        except Exception:
            at_start = set()
        while not stop_event.wait(30):
            try:
                cfg = json.loads(CONFIG.read_text())
                now_ids = _ids(cfg)
            except Exception as e:
                log.warning("programmazioni: controllo non riuscito: %s", e)
                continue
            if now_ids == at_start:
                continue
            names = {str(p.get("id")): p.get("nome", "?") for p in schedules(cfg)}
            stopped = set(_state().get("interrotte", {}))
            now = datetime.now()
            by_id = {str(p.get("id")): p for p in schedules(cfg)}
            stopped_ids = [i for i in (at_start - now_ids) & stopped if i in by_id and current(cfg, by_id[i], now)]
            interrupted = [names.get(i, i) for i in stopped_ids if not stop_until_midnight(cfg, by_id[i], now)]
            midnight = [names.get(i, i) for i in stopped_ids if stop_until_midnight(cfg, by_id[i], now)]
            ended = [names.get(i, i) for i in at_start - now_ids if i not in stopped_ids]
            msg = []
            for i in now_ids - at_start:
                msg.append(_start_text(cfg, by_id.get(i), names.get(i, "?"), now))
            if interrupted:
                msg.append(t("Interrotta la programmazione {nomi}: tornano le impostazioni normali delle telecamere fino alla prossima volta.",
                             nomi=", ".join(t("«{nome}»", nome=n) for n in interrupted)))
            if midnight:
                msg.append(t("Interrotta la programmazione {nomi}: tornano le impostazioni normali delle telecamere fino a mezzanotte (la programmazione non ha fine: poi riparte da sola).",
                             nomi=", ".join(t("«{nome}»", nome=n) for n in midnight)))
            if ended:
                msg.append(t("Finita la programmazione {nomi}: tornano le impostazioni normali delle telecamere.",
                             nomi=", ".join(t("«{nome}»", nome=n) for n in ended)))
            log.warning("programmazioni: %s", " ".join(msg))
            try:
                import telegram
                if telegram.configured(cfg):
                    telegram._send_all(cfg, "sendMessage", {"text": "\n".join(msg)}, None, "programmazione")
            except Exception as e:
                log.warning("programmazioni: avviso Telegram non inviato: %s", e)
            # le telecamere cambiano da sole: il servizio ricalcola le programmazioni ogni 30 s (recorder.Cameras)
            at_start = now_ids
    threading.Thread(target=run, daemon=True).start()


def _start_text(cfg: dict, p: dict | None, name: str, now: datetime) -> str:
    """Avviso di inizio: fino a quando, quali telecamere e quali avvisi (stessa regola di overlay: l'allarme
    vale anche senza Telegram). Un dato strano non deve bloccare il messaggio: si ripiega sul solo nome."""
    try:
        w = _current(cfg, p, now)
        cams = ", ".join(str(c) for c in p.get("telecamere") or []) or t("nessuna")
        if w:
            return t("🗓 Iniziata la programmazione «{nome}» {fino}: telecamere in analisi {telecamere} (gli avvisi sono quelli scelti su ogni telecamera).",
                     nome=name, fino=until(w[1], now, endless=bool(w[2])), telecamere=cams)
        return t("🗓 Iniziata la programmazione «{nome}»: telecamere in analisi {telecamere} (gli avvisi sono quelli scelti su ogni telecamera).",
                 nome=name, telecamere=cams)
    except Exception:
        return t("🗓 Iniziata la programmazione «{nome}».", nome=name)


def interrupt(pid: str) -> dict:
    """Interrompe l'occorrenza in corso di una programmazione (ripartira' la volta successiva)."""
    cfg = json.loads(CONFIG.read_text())
    p = next((x for x in schedules(cfg) if str(x.get("id")) == pid), None)
    if not p:
        return {"ok": False, "errore": t("programmazione non trovata")}
    w = _current(cfg, p, datetime.now())
    if not w:
        return {"ok": False, "errore": t("non è in corso")}
    st = _state()
    st.setdefault("interrotte", {})[pid] = w[0].isoformat(timespec="minutes")
    # tiene solo le interruzioni delle programmazioni esistenti
    st["interrotte"] = {k: v for k, v in st["interrotte"].items() if k in {str(x.get("id")) for x in schedules(cfg)}}
    STATE.write_text(json.dumps(st))
    os.chmod(STATE, 0o600)
    # senza fine: nessuna data (la fine calcolata e' solo il limite del calcolo)
    return {"ok": True, "fine": None if w[2] else w[1].isoformat(timespec="minutes"), "senza_fine": bool(w[2])}


def until(end: datetime, now: datetime | None = None, endless: bool = False) -> str:
    """"fino alle 06:30" / "fino a domani alle 06:30" / "fino al 24/12 alle 06:30" / "senza fine" (ogni giorno,
    tutto il giorno: nessuna fine da mostrare)."""
    if endless:
        return t("senza fine")
    now = now or datetime.now()
    if end.date() == now.date():
        return t("fino alle {ora}", ora=f"{end:%H:%M}")
    if end.date() == now.date() + timedelta(days=1):
        return t("fino a domani alle {ora}", ora=f"{end:%H:%M}")
    return t("fino al {data} alle {ora}", data=f"{end:%d/%m}", ora=f"{end:%H:%M}")


def status(cfg: dict, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now()
    act = {str(p.get("id")): p for p in active(cfg, now)}
    st = _state().get("interrotte", {})
    out = []
    for p in schedules(cfg):
        pid = str(p.get("id"))
        cur = current(cfg, p, now)
        nxt = next_start(cfg, p, now)
        out.append({"id": pid, "nome": p.get("nome", ""), "in_corso": pid in act,
                    # senza fine: nessuna data (la fine calcolata e' solo il limite del calcolo, fra 400 giorni)
                    "fine": act[pid]["fine"].isoformat(timespec="minutes")
                    if pid in act and not act[pid].get("senza_fine") else None,
                    "senza_fine": bool(pid in act and act[pid].get("senza_fine")),
                    "interrotta": bool(cur and st.get(pid) == cur[0].isoformat(timespec="minutes")),
                    "prossimo_inizio": nxt.isoformat(timespec="minutes") if nxt else None})
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.path.insert(0, str(BASE))      # con python -I la cartella dello script non e' nel path (presenza, telegram)
    if "--stato" in sys.argv:
        print(json.dumps({"programmazioni": status(json.loads(CONFIG.read_text()))}, ensure_ascii=False))
    elif "--interrompi" in sys.argv:
        # il riavvio e l'avviso su Telegram li fa il controllo nel servizio (entro 30 s): uno solo
        print(json.dumps(interrupt(sys.argv[sys.argv.index("--interrompi") + 1]), ensure_ascii=False))
    else:
        print(__doc__)
