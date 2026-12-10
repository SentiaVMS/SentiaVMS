"""Giornata dall'alba all'alba e promemoria delle rilevazioni da classificare (21/11/2026; ridotto il 25/11).

Prima era la sessione giornaliera dell'analisi forense (classificazione degli eventi PERSONA nella finestra, registro
proprio FORENSE/sessione/classificazioni_AAAA-MM.jsonl, persone conosciute in FORENSE/persone.json). Con la
classificazione unica (25/11, docs/CLASSIFICAZIONE.md) si classifica nell'archivio degli elementi (elementi.py) e i
comandi della finestra vecchia sono stati tolti. Restano:
  - la giornata dall'alba all'alba (decisione 16 del piano dell'indagine), con alba e tramonto del giorno calcolati
    dalla localita' di casa (presenza.home): dawn, giornata_of (giornata.py);
  - le persone del registro vecchio (load_persons: nomi per fisionomia e per la migrazione);
  - il promemoria su Telegram delle rilevazioni da classificare (start_reminder, thread del servizio).
I registri vecchi della sessione restano sul disco e li legge la migrazione (registro_eventi.SESSIONE).
"""
import datetime as dt
import json
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))

import classifica  # noqa: E402
import presenza  # noqa: E402
import registro_eventi as R  # noqa: E402

CONFIG = percorsi.config()


def dawn(cfg: dict, day: dt.date) -> dt.datetime:
    try:
        st = presenza.sun_times(day, *presenza.home(cfg))
        if st:
            return st[0]
    except Exception:
        pass
    return dt.datetime.combine(day, dt.time(7, 0))


def giornata_of(cfg: dict, when: dt.datetime) -> dt.date:
    """Giornata (dall'alba all'alba) di un istante."""
    return when.date() if when >= dawn(cfg, when.date()) else when.date() - dt.timedelta(days=1)


# --------------------------------------------------------------------------- persone (registro vecchio)
def persons_file(cfg: dict) -> Path:
    return R.root(cfg).parent / "persone.json"


def load_persons(cfg: dict) -> list[dict]:
    try:
        return json.loads(persons_file(cfg).read_text()).get("persone", [])
    except Exception:
        return []


# --------------------------------------------------------------------------- promemoria (Telegram)
REMIND_STATE = percorsi.dato(".promemoria_sessione.json")
REMIND_DAYS = None        # None = elementi.TODO_DAYS (30 giorni): stessa finestra della pagina e della barra


def remind_once(cfg: dict, now: dt.datetime | None = None, send=None) -> str | None:
    """Una volta al giorno, all'ora della sessione (giorno dopo alle 9:30, mai prima di alba + 30 min), a chi ha il
    permesso «sessione». Torna il testo inviato o None."""
    import telegram
    now = now or dt.datetime.now()
    day = giornata_of(cfg, now) - dt.timedelta(days=1)
    if now < classifica.session_time(cfg, day) or not telegram.configured(cfg):
        return None
    try:
        last = json.loads(REMIND_STATE.read_text()).get("giornata")
    except Exception:
        last = None
    if last == day.isoformat():
        return None
    if not any(e.get("sessione") for e in telegram.user_entries(cfg)):
        return None                       # nessuno designato: si riprova al prossimo controllo (config riletto)
    import elementi                      # classificazione unica (25/11): il conto viene dall'archivio degli elementi
    n = elementi.todo_count(cfg, REMIND_DAYS)
    t = {"da_classificare": n}
    text = (f"📋 {'1 rilevazione' if n == 1 else f'{n} rilevazioni'} da classificare.\n"
            "Sul Mac: icona SentiaVMS nella barra dei menu → «Analisi forense…» → «Da classificare».") if n else None
    if text:
        (send or (lambda c, x: telegram.send_text(c, x, need="sessione")))(cfg, text)
    tmp = REMIND_STATE.with_name("." + REMIND_STATE.name + ".tmp")
    tmp.write_text(json.dumps({"giornata": day.isoformat(), "inviato": now.isoformat(timespec="seconds"),
                               "da_classificare": t["da_classificare"]}))
    tmp.replace(REMIND_STATE)
    return text


def start_reminder(stop_event, config_path: Path | None = None):
    """Thread del servizio: controlla ogni 5 minuti (config riletto ogni volta: niente riavvio per i permessi)."""
    import logging
    import threading
    log = logging.getLogger("recorder")

    def loop():
        wait = 60                          # primo controllo un minuto dopo l'avvio, poi ogni 5 minuti
        while not stop_event.wait(wait):
            wait = 300
            try:
                cfg = json.loads((config_path or CONFIG).read_text())
                text = remind_once(cfg)
                if text:
                    log.info("promemoria della sessione inviato su Telegram: %s", text.splitlines()[0])
            except Exception as e:
                log.warning("promemoria della sessione: %s", e)
    threading.Thread(target=loop, daemon=True, name="promemoria-sessione").start()


if __name__ == "__main__":
    print(__doc__)
