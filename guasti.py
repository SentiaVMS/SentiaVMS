"""Messaggi Telegram di guasto (26/11, decisione 11 dell'autore; telecamera girata: decisione 16).

Un messaggio quando un guasto comincia e uno quando finisce, solo a chi ha il permesso «comandi» (come gli avvisi
sulla seconda verifica), solo con le notifiche Telegram attive. Niente Alexa, niente allarme, niente automazioni.
  a) telecamera accesa che non manda video da piu' di 5 minuti (watch_streams, un controllo ogni 30 s; le telecamere
     che superano la soglia nello stesso controllo vanno in UN solo messaggio);
  b) riconoscimento delle persone non caricato dopo tutti i tentativi (events.watch_camera, chiave unica «modello»:
     il modello e' uno per tutte le telecamere). Limite: watch_camera non riprova piu' dopo i 40 tentativi, quindi il
     messaggio di rientro non arriva in questo processo (al riavvio lo stato si azzera);
  c) disco sotto la riserva (spazio_libero_minimo_gb) anche dopo la pulizia (recorder.cleanup_loop);
  d) aree «dentro» che non corrispondono piu' all'inquadratura (zone.AreaViewCheck in events.watch_camera): solo
     avviso, l'Estraneo non cambia.
Regole contro la raffica: un guasto conta solo se dura da almeno MIN_S secondi IN QUESTO PROCESSO (lo stato e' in
memoria: al riavvio si riparte da zero e un guasto di meno di 5 minuti non si rimanda); un solo messaggio per guasto e
uno per il rientro (solo se il guasto era stato detto); fra due messaggi di guasto della stessa chiave almeno
COOLDOWN_S (una telecamera che va e viene non manda un messaggio ogni pochi minuti). L'invio e' in un thread
(telegram.send_text) e ogni errore e' catturato: chi chiama (analisi, pulizia) non si blocca mai.
"""
import logging
import sys
import threading
import time
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from lingua import t  # noqa: E402

log = logging.getLogger("sentiavms")

MIN_S = 300.0              # durata minima di un guasto prima del messaggio
COOLDOWN_S = 1800.0        # fra due messaggi di guasto della stessa chiave
VIDEO_S = 300.0            # a) telecamera senza video da piu' di 5 minuti
VIDEO_EVERY_S = 30.0       # a) controllo dei flussi

clock = time.monotonic     # sostituibile nelle prove
_lock = threading.Lock()
_state: dict[str, dict] = {}                   # chiave -> {dal, detto, ultimo, visto}
_expected: dict[str, tuple[str, float]] = {}   # a) nome del servizio -> (nome mostrato, da quando si legge)


def _tell(cfg: dict, text: str) -> bool:
    """Messaggio a chi ha i comandi; False se le notifiche Telegram sono spente (o l'invio non parte)."""
    try:
        import telegram
        if not telegram.configured(cfg):
            return False
        telegram.send_text(cfg, text, need="comandi")
        return True
    except Exception as e:
        log.warning("Telegram: messaggio di guasto non inviato: %s", e)
        return False


def _step(key: str, failed, now: float, min_s: float, max_gap_s: float | None) -> str | None:
    """Aggiorna lo stato di una chiave: "guasto" se e' ora di dirlo, "rientro" se era stato detto e non c'e' piu',
    altrimenti None. failed None = non valutabile: non e' ne' guasto ne' rientro (un guasto non ancora detto riparte
    da zero). Il guasto si segna come detto solo con _mark (dopo l'invio vero)."""
    st = _state.get(key)
    if st is not None and max_gap_s is not None and st["visto"] is not None and now - st["visto"] > max_gap_s \
            and not st["detto"]:
        st["dal"] = None                        # controlli troppo distanti: la durata non e' provata
    if st is not None:
        st["visto"] = now
    if failed is None:
        if st is not None and not st["detto"]:
            st["dal"] = None
        return None
    if failed:
        if st is None:
            st = _state[key] = {"dal": None, "detto": False, "ultimo": None, "visto": now}
        if st["dal"] is None:
            st["dal"] = now
        if not st["detto"] and now - st["dal"] >= min_s and (st["ultimo"] is None or now - st["ultimo"] >= COOLDOWN_S):
            return "guasto"
        return None
    if st is None or st["dal"] is None:
        return None
    told = st["detto"]
    st["dal"], st["detto"] = None, False
    return "rientro" if told else None


def _mark(key: str, now: float):
    st = _state[key]
    st["detto"], st["ultimo"] = True, now


def update(cfg: dict, key: str, failed, fail_text: str, back_text: str, min_s: float = MIN_S,
           max_gap_s: float | None = None, now: float | None = None) -> str | None:
    """Stato di un guasto (failed True / False / None = non valutabile). Restituisce cosa e' partito ("guasto",
    "rientro") o None. Mai eccezioni."""
    try:
        now = clock() if now is None else now
        with _lock:
            what = _step(key, failed, now, min_s, max_gap_s)
            if what == "guasto":
                if not _tell(cfg, fail_text):
                    return None             # notifiche spente: non detto (si riprova al prossimo controllo)
                _mark(key, now)
                log.warning("guasto segnalato su Telegram: %s", key)
            elif what == "rientro":
                _tell(cfg, back_text)
                log.info("rientro del guasto segnalato su Telegram: %s", key)
            return what
    except Exception as e:
        log.warning("guasti: %s non controllato: %s", key, e)
        return None


# --------------------------------------------------------------------------- a) telecamere senza video
def expect(name: str, shown: str | None = None, now: float | None = None):
    """La lettura dello stream di questa telecamera e' partita (registrazione continua o analisi): da ora deve
    mandare video. name = nome del servizio (quello di anteprima.stream_alive)."""
    with _lock:
        if name not in _expected:
            _expected[name] = (shown or name, clock() if now is None else now)


def unexpect(name: str):
    """La telecamera e' stata fermata apposta (impostazioni cambiate, 2/12): non deve piu' mandare video. Se era
    segnalata come senza video, il guasto si dimentica (niente «rientro»: non e' tornata, e' stata spenta)."""
    with _lock:
        _expected.pop(name, None)
        _state.pop("video:" + name, None)


def _names(items: list[str]) -> str:
    q = [t("«{nome}»", nome=n) for n in items]
    return q[0] if len(q) == 1 else t("{elenco} e {ultimo}", elenco=", ".join(q[:-1]), ultimo=q[-1])


def check_streams(cfg: dict, seen: dict | None = None, now: float | None = None) -> list[str]:
    """Un controllo dei flussi (seen = nome -> ultimo dato, monotonic; predefinito anteprima._stream_seen). Restituisce
    i messaggi partiti (per le prove). Mai eccezioni."""
    out = []
    try:
        now = clock() if now is None else now
        if seen is None:
            import anteprima
            seen = dict(anteprima._stream_seen)
        with _lock:
            down, back = [], []
            for name, (shown, since) in sorted(_expected.items()):
                last = max(seen.get(name, since), since)    # mai visto: si conta da quando la lettura e' partita
                what = _step("video:" + name, now - last > VIDEO_S, now, 0.0, None)
                if what == "guasto":
                    down.append((name, shown))
                elif what == "rientro":
                    back.append(shown)
            if down:
                nomi = _names([s for _, s in down])
                text = (t("⚠️ La telecamera {nomi} non manda video da più di 5 minuti. Controlla che sia accesa e in rete: il programma continua a riprovare da solo. Finché non torna il video non registra e non manda avvisi.", nomi=nomi)
                        if len(down) == 1 else
                        t("⚠️ Le telecamere {nomi} non mandano video da più di 5 minuti. Controlla che siano accese e in rete: il programma continua a riprovare da solo. Finché non torna il video non registra e non manda avvisi.", nomi=nomi))
                if _tell(cfg, text):
                    for name, _ in down:
                        _mark("video:" + name, now)
                    out.append(text)
                    log.warning("guasto segnalato su Telegram: senza video %s", ", ".join(n for n, _ in down))
            if back:
                text = (t("✅ La telecamera {nomi} manda di nuovo il video.", nomi=_names(back)) if len(back) == 1
                        else t("✅ Le telecamere {nomi} mandano di nuovo il video.", nomi=_names(back)))
                _tell(cfg, text)
                out.append(text)
    except Exception as e:
        log.warning("guasti: controllo dei flussi non riuscito: %s", e)
    return out


def watch_streams(cfg: dict, stop_event: threading.Event):
    """Nel servizio (recorder.run): controllo dei flussi ogni 30 s finche' il servizio non si ferma."""
    def run():
        while not stop_event.wait(VIDEO_EVERY_S):
            check_streams(cfg)
    threading.Thread(target=run, daemon=True, name="guasti-video").start()


# --------------------------------------------------------------------------- b) e c): testi
def model_fail_text() -> str:
    """Testo del guasto b) nella lingua in uso (al momento dell'invio)."""
    return t("⚠️ Il riconoscimento delle persone non è partito (il modello non si carica). Finché non parte NON arrivano gli avvisi «Estraneo nella proprietà» e l'avviso «Telecamera accecata o oscurata» non funziona. Esci da SentiaVMS dall'icona nella barra dei menu e riaprila; se si ripete, riavvia il Mac.")


def model_failed(cfg: dict, name: str):
    """b) events.watch_camera dopo tutti i tentativi (una sola chiave per tutte le telecamere: un messaggio)."""
    return update(cfg, "modello", True, model_fail_text(), t("✅ Riconoscimento delle persone partito."), min_s=0.0)


def disk(cfg: dict, status: dict | None):
    """c) dopo ogni pulizia (recorder.cleanup restituisce {basso, liberi_gb, riserva_gb} o None = non valutabile)."""
    if not status:
        return None
    free, res = float(status.get("liberi_gb", 0.0)), float(status.get("riserva_gb", 0.0))
    fail = t("⚠️ Disco quasi pieno: restano {liberi} GB liberi, sotto la riserva di {riserva} GB, e cancellare le registrazioni dei giorni passati non basta. Libera spazio sul Mac (Impostazioni › «Spazio su disco»): altrimenti le registrazioni nuove possono non essere salvate.",
             liberi=f"{free:.1f}", riserva=f"{res:g}")
    back = t("✅ Spazio sul disco di nuovo sopra la riserva ({liberi} GB liberi).", liberi=f"{free:.1f}")
    return update(cfg, "disco", bool(status.get("basso")), fail, back)


def areas(cfg: dict, name: str, result: str | None, now: float | None = None):
    """d) esito di zone.AreaViewCheck: "ok", "girata" o "non_valutabile" (None = nessun controllo adesso)."""
    if result is None:
        return None
    failed = {"ok": False, "girata": True}.get(result)          # non valutabile -> None
    fail = t("⚠️ Le aree di «{nome}» non corrispondono più all'inquadratura: l'avviso «Estraneo nella proprietà» non è affidabile finché la telecamera non torna in posizione.", nome=name)
    back = t("✅ L'inquadratura di «{nome}» corrisponde di nuovo alle aree: l'avviso «Estraneo nella proprietà» torna affidabile.", nome=name)
    # controlli ogni 60 s: piu' di 3 minuti fra due controlli (analisi solo su evento) = durata non provata
    return update(cfg, "aree:" + name, failed, fail, back, max_gap_s=180.0, now=now)
