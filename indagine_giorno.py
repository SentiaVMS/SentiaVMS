"""Indagine — elaborazione del giorno (docs/INDAGINE.md §9.1; tappa D di docs/INDAGINE_SVILUPPO.md).

All'ora scelta (9:30, mai prima dell'alba + 30 minuti) il servizio legge con il modello di visione della sorveglianza
(Qwen3-VL, gia' caricato) le presenze non ancora lette, in coda con precedenza: prima quelle col buio, poi le altre.
Per immagine: persona si' / no / non si capisce e i comportamenti
dell'elenco chiuso. RESPONSO PER FIGURA (definito solo qui): «non e' una persona» se letto su almeno 2 immagini e su
almeno meta' di quelle lette; «persona» se su almeno 2 e su piu' di meta'; altrimenti «non si capisce».
Un comportamento conta solo se letto su almeno 2 immagini. Righe «responso» (natura «proposto») nel registro.
Precedenza alla sorveglianza: pausa con un evento aperto (controllato prima di ogni immagine); meta' tempo con
telecamere in analisi; se il servizio si ferma riprende da dove era. Una sola volta al giorno: cio' che non si e'
potuto leggere (modello non disponibile, errore) resta senza responso e si riprova il giorno dopo. Le presenze con le
prove tolte di proposito (riga «eliminato») non si leggono. Il ricalcolo di episodi e schemi non gira piu' (25/11).
"""
import datetime as dt
import json
import logging
import re
import time
from pathlib import Path

import indagine as I

log = logging.getLogger("sentiavms")

BEHAV_PROMPT = """You are reviewing footage from a home security camera ({light}).
Image 1 is the whole frame: a red rectangle marks a detected figure. Image 2 is a zoom on it.
Describe ONLY the figure inside the red rectangle. Reply with ONE JSON object and nothing else:
{{"person": "yes" or "no" or "unclear",
 "behaviors": a list with zero or more of "climbing_fence_or_wall","trying_door_or_window","hiding_behind_object","face_covered","looking_into_window","crawling","peeking_or_watching","approaching_house","using_phone_or_camera","carrying_object",
 "note": "one short sentence in Italian describing what the figure is doing"}}
Only list a behavior if it is clearly visible."""
MAX_IMAGES = 4
_running = {"on": False}


def _state_path(cfg):
    return I.ensure_dir(I.root(cfg) / "stato") / "giorno.json"


def _state(cfg) -> dict:
    try:
        return json.loads(_state_path(cfg).read_text())
    except Exception:
        return {}


def due(cfg: dict, now: dt.datetime | None = None) -> bool:
    now = now or dt.datetime.now()
    st = _state(cfg)
    if st.get("ultima") == str(now.date()) and not st.get("da_finire"):
        return False
    h, m = I.elaboration_time(cfg)          # orario non valido nelle impostazioni -> 09:30 (avviso una volta)
    start = max(now.replace(hour=h, minute=m, second=0, microsecond=0), I.dawn(cfg, now.date()) + dt.timedelta(minutes=30))
    return now >= start


def maybe_run(cfg: dict, stop_event):
    if _running["on"] or not due(cfg):
        return
    _running["on"] = True
    import modello_condiviso
    modello_condiviso.get().need("indagine", True)     # il modello condiviso serve anche a telecamere spente
    try:
        run(cfg, stop_event)
    finally:
        modello_condiviso.get().need("indagine", False)
        _running["on"] = False


def _busy() -> tuple[bool, bool]:
    """(evento della sorveglianza aperto, telecamere in analisi)."""
    try:
        import anteprima
        return bool(anteprima._events_open), bool(anteprima._analyzing)
    except Exception:
        return False, False


class Reader:
    def __init__(self, cfg: dict):
        import events
        self.v = events.get_verifier(cfg)
        if self.v is None:
            raise RuntimeError("modello di visione non disponibile (seconda verifica spenta o non caricata)")
        self.prompts = {k: BEHAV_PROMPT.format(light=l)
                        for k, l in (("giorno", "daylight"), ("notte", "night, infrared black and white"))}
        self.model_id = self.v.m.repo

    def read(self, img, box, night: bool) -> dict:
        from PIL import ImageDraw
        full = img.copy()
        ImageDraw.Draw(full).rectangle(box, outline=(255, 0, 0), width=5)
        if full.width > 1280:
            full = full.resize((1280, int(1280 * full.height / full.width)))
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        side = max(max(box[2] - box[0], box[3] - box[1]) * 2.0, 200)
        crop = img.crop((max(0, cx - side / 2), max(0, cy - side / 2), min(img.width, cx + side / 2), min(img.height, cy + side / 2)))
        crop = crop.resize((512, max(1, int(512 * crop.height / max(1, crop.width)))))
        txt = self.v.ask([full, crop], self.prompts["notte" if night else "giorno"], 160)
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            return json.loads(m.group(0)) if m else {}
        except Exception:
            return {}


def verdict(answers: list[str]) -> str:
    n = len(answers)
    yes = sum(a == "yes" for a in answers)
    no = sum(a == "no" for a in answers)
    if no >= 2 and no * 2 >= n:
        return "non e' una persona"
    if yes >= 2 and yes * 2 > n:
        return "persona"
    return "non si capisce"


def images_of(cfg: dict, pres_id: str, proofs: list[dict]):
    """(immagine PIL, riquadro) per la lettura: l'immagine intera con il riquadro e i ritagli (riquadro = tutto)."""
    from PIL import Image
    out = []
    for p in proofs:
        f = I.root(cfg) / p["file"]
        if not f.exists():
            continue
        if p.get("genere") == "immagine intera" and p.get("riquadro"):
            out.insert(0, (Image.open(f).convert("RGB"), p["riquadro"]))
        elif p.get("genere") == "ritaglio":
            im = Image.open(f).convert("RGB")
            w, h = im.size
            out.append((im, [w * 0.1, h * 0.07, w * 0.9, h * 0.93]))
    return out[:MAX_IMAGES]


def run(cfg: dict, stop_event):
    st = _state(cfg)
    st.pop("nota", None)
    st.update(inizio=dt.datetime.now().isoformat(timespec="seconds"), da_finire=True)
    I.write_private(_state_path(cfg), json.dumps(st).encode())
    rows = I.read_rows(cfg, since=(dt.datetime.now() - dt.timedelta(days=15)).astimezone())
    done = {r["presenza"] for r in rows if r["tipo"] == "responso"}
    gone = {r["presenza"] for r in rows if r["tipo"] == "eliminato" and r.get("presenza")}   # prove tolte apposta
    proofs = {}
    for r in rows:
        if r["tipo"] == "prova" and r.get("presenza"):
            proofs.setdefault(r["presenza"], []).append(r)
    pres = [r for r in rows if r["tipo"] == "presenza" and r["presenza"] not in done and r["presenza"] not in gone]
    # precedenza: prima quelle col buio, poi le altre (episodi e schemi non si ricalcolano piu' dal 25/11)
    pres.sort(key=lambda p: (0 if p.get("buio") else 1, p["inizio"]))
    log.info("indagine: elaborazione del giorno, %d presenze da leggere", len(pres))
    reader = None
    n = 0
    for p in pres:
        if stop_event.is_set():
            break
        while True:
            open_ev, analyzing = _busy()
            if not open_ev or stop_event.is_set():
                break
            stop_event.wait(5)              # la sorveglianza ha un evento aperto: precedenza
        try:
            imgs = images_of(cfg, p["presenza"], proofs.get(p["presenza"], []))
            if not imgs:
                I.log_row(cfg, "proposto", "responso", {"presenza": p["presenza"], "responso": "non si capisce",
                                                         "immagini": 0, "nota": "immagini non disponibili"})
                n += 1
                continue
        except Exception as e:
            log.warning("indagine: immagini di %s non lette: %s", p["presenza"], e)
            continue
        if reader is None:                  # solo quando c'e' almeno un'immagine da leggere
            try:
                reader = Reader(cfg)
            except Exception as e:          # modello non disponibile: si riprova domani
                log.warning("indagine: lettura del mattino non avviata: %s", e)
                st = _state(cfg)
                st["nota"] = f"modello di visione non disponibile: {e}"
                I.write_private(_state_path(cfg), json.dumps(st).encode())
                break
        try:
            spent = 0.0                     # solo il tempo delle letture, non le attese degli eventi
            answers, behav, notes = [], {}, []
            for img, box in imgs:
                while _busy()[0] and not stop_event.is_set():
                    stop_event.wait(5)      # un evento si e' aperto: i voti dal vivo prima della lettura
                if stop_event.is_set():
                    break
                t1 = time.monotonic()
                j = reader.read(img, box, bool(p.get("infrarosso") or p.get("buio")))
                spent += time.monotonic() - t1
                a = str(j.get("person", "unclear")).lower()
                answers.append("yes" if a in ("yes", "true") else "no" if a in ("no", "false") else "unclear")
                for b in j.get("behaviors") or []:
                    behav[b] = behav.get(b, 0) + 1
                if j.get("note"):
                    notes.append(str(j["note"])[:200])
            if stop_event.is_set():
                break                       # presenza lasciata a meta': nessun responso, si riprende
            co = sorted(b for b, k in behav.items() if k >= 2)
            I.log_row(cfg, "proposto", "responso", {
                "presenza": p["presenza"], "responso": verdict(answers), "immagini": len(answers),
                "letture": answers, "comportamenti": co, "comportamenti_una_immagine": sorted(b for b, k in behav.items() if k == 1),
                "descrizione": notes[0] if notes else None, "modello": reader.model_id})
            n += 1
            if _busy()[1]:
                stop_event.wait(min(30.0, spent))    # telecamere in analisi: meta' tempo
        except Exception as e:
            log.warning("indagine: lettura di %s non riuscita: %s", p["presenza"], e)   # si riprova domani
    finished = not stop_event.is_set()
    st = _state(cfg)
    # finita = una volta al giorno: le presenze non lette (errore, modello mancante) restano senza responso e si
    # rileggono domani (finestra di 15 giorni); mai un nuovo giro ogni 10 s
    st.update(fine=dt.datetime.now().isoformat(timespec="seconds"), lette=n, rimaste=max(0, len(pres) - n),
              da_finire=not finished)
    if finished:
        st["ultima"] = str(dt.date.today())
    I.write_private(_state_path(cfg), json.dumps(st).encode())
    log.info("indagine: elaborazione del giorno finita (%d lette, %d rimaste)", n, max(0, len(pres) - n))
