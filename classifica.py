"""Classificazione COLLABORATIVA degli eventi PERSONA da Telegram (21/11/2026, richieste dell'autore).

TOLTA il 25/11 (classificazione unica, docs/CLASSIFICAZIONE.md): le domande non partono piu' (active() e' falso) e il
questionario e' stato tolto dal codice. Restano: categorie (CATS, GROUP_CAT), ora della sessione (session_time),
chiusura delle domande rimaste aperte (close_open: il servizio non la chiama piu', le domande vecchie risultano gia'
chiuse nel registro) e la lettura dei voti vecchi (votes, estimate, answers), usata dalla migrazione nell'archivio
degli elementi e da fisionomia.labels. Sotto, la descrizione storica.

La foto (o lo spezzone) di un evento confermato persona arriva a ogni utente che vede quella telecamera e puo' votare
(telegram.user_entries: il proprietario, i familiari e le altre persone autorizzate, es. vicini). OGNUNO VOTA SUL PROPRIO
MESSAGGIO, senza bloccare gli altri:
  1. Chi e'?   Per nome… · Familiare · Vicino · Persona nota · Sconosciuto · Animale · Piu' persone · Oggetto/ombra
               · Non so  («Per nome…» = le persone salvate; «Sono io» tolto il 21/11 sera: non si sapeva chi era «io»)
  2. Quale?    (solo se nel gruppo ci sono persone gia' conosciute, nominate nella sessione dell'analisi forense)
  3. Com'e'?   Normale · Ambiguo · Sospetto        (familiari, vicini, persone note, sconosciuti)
     Oggetto:  Sempre li' (fermo) · Di passaggio
«Sono io» vale come la persona dell'utente (impostata nella sua scheda) e il suo gruppo. «Sempre li'» insegna subito
l'oggetto alla memoria della scena SOLO se lo dice chi ha il permesso «comandi» (gli altri voti contano nella stima).
Dopo il voto, sul proprio messaggio: il voto, quanti hanno votato e la stima attuale. «Correggi» cambia il proprio voto.

STIMA (scelta dell'autore: maggioranza prudente): vince la categoria piu' votata; a parita' vale il voto del proprietario
(il primo utente con i comandi), altrimenti la categoria piu' prudente (sconosciuto prima di tutto); comportamento:
basta un solo «Sospetto» per segnalarlo; la persona e' la piu' votata nella categoria vincente. Nella sessione
giornaliera dell'analisi forense la decisione finale resta dell'autore.

Tutto va nel registro degli eventi (registro_eventi.py): righe domanda / risposta (per chat) / classificato (il voto di
un utente) / oggetto / chiusa. Scadenza: sessione del giorno dopo (9:30, mai prima di alba + 30 min); dopo un riavvio
le domande e i voti in corso si riprendono dal registro. Mai eccezioni verso la sorveglianza.
Config: notifiche_telegram.classificazione {attiva (si'), comportamento (si')}.
"""
import datetime as dt
import json
import logging
import os
import sys
import time
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))

import registro_eventi  # noqa: E402
import telegram  # noqa: E402

log = logging.getLogger("sentiavms")

# categoria -> (etichetta, codice «Chi e'» dell'indagine, gruppo delle persone, chiede il comportamento)
CATS = {
    "io": ("Sono io", 1, "famiglia", False),
    "fam": ("Familiare", 1, "famiglia", True),
    "vic": ("Vicino", 2, "vicini", True),
    "nota": ("Persona nota", 2, "note", True),
    "sco": ("Sconosciuto", 3, "sconosciuti", True),     # «sconosciuti da tenere d'occhio» (21/11 sera)
    "ani": ("Animale", 0, None, False),
    "cosa": ("Oggetto / ombra", 0, None, False),
    "dub": ("Non so", 4, None, False),
}
GROUP_CAT = {"famiglia": "fam", "vicini": "vic", "note": "nota", "sconosciuti": "sco"}
PRUDENCE = ["sco", "dub", "nota", "vic", "fam", "ani", "cosa"]      # a parita' senza il proprietario: la piu' prudente
BEHAV = {"n": ("normale", "N"), "t": ("ambiguo", "T"), "s": ("sospetto", "S")}
OBJ = {"fissa": "sempre li' (oggetto fermo)", "pass": "di passaggio"}
# «Piu' persone» (21/11, richiesta dell'autore: filmati con piu' persone insieme, note e sconosciute): si toccano tutte le
# categorie che si vedono; la categoria dell'evento e' la PIU' PRUDENTE (sconosciuto prima di tutto), il comportamento uno
# solo per il gruppo; la riga «classificato» porta anche «persone»: [{chi}, ...]. Questi eventi non entrano nelle
# immagini delle persone note (aspetto di piu' persone mescolato).
MULTI_CATS = ["fam", "vic", "nota", "sco", "ani"]


def multi_chi(cats: list[str]) -> str:
    """Categoria riassuntiva di piu' persone: la piu' prudente fra le persone (l'animale conta solo se e' l'unico)."""
    people = [c for c in cats if c not in ("ani", "cosa")] or list(cats)
    return min(people, key=lambda c: PRUDENCE.index(c) if c in PRUDENCE else 99) if people else "dub"


on_object = None                    # (storico) events.py li impostava per «Sempre li'» da Telegram
undo_object = None
WRITES = 0      # voti scritti (risposta / classificato): la galleria delle persone note si rilegge quando cambia


def settings(cfg: dict) -> dict:
    return {"attiva": True, "comportamento": True, **(telegram.settings(cfg).get("classificazione") or {})}


def active(cfg: dict) -> bool:
    """Classificazione da Telegram TOLTA il 25/11 (scelta dell'autore: si classifica solo nell'app, docs/CLASSIFICAZIONE.md):
    foto e spezzoni partono senza pulsanti, anche per i veicoli."""
    return False


def close_open(cfg: dict) -> int:
    """Le domande di classificazione (persone e veicoli) ancora aperte perdono i pulsanti e nel registro si chiudono
    («classificazione dall'app»). Prima la chiamava il servizio all'avvio; dalla revisione del 26/11 non la chiama
    piu' nessuno."""
    tok_bot = telegram.settings(cfg).get("bot_token", "")
    today = dt.date.today()
    n = 0
    for ask, close in (("domanda", "chiusa"), ("v_domanda", "v_chiusa")):
        rows = registro_eventi.read(cfg, today - dt.timedelta(days=7), today, kinds=(ask, close))
        closed = {r.get("token") for r in rows if r["tipo"] == close}
        for q in rows:
            if q["tipo"] != ask or q.get("token") in closed or not q.get("messaggi"):
                continue
            ok = True
            for chat, msg in q["messaggi"]:
                try:
                    r = telegram._call(tok_bot, "editMessageReplyMarkup",
                                       {"chat_id": chat, "message_id": msg, "reply_markup": json.dumps({"inline_keyboard": []})})
                    desc = str(r.get("description") or "")
                    # gia' senza pulsanti o messaggio cancellato: va bene lo stesso
                    ok &= bool(r.get("ok")) or "not modified" in desc or "not found" in desc
                except Exception:
                    ok = False
                time.sleep(0.2)
            if not ok:
                continue                   # rete assente all'avvio: si riprova al prossimo avvio
            registro_eventi.append(cfg, {"tipo": close, "token": q["token"], "evento": q.get("evento"),
                                         "motivo": "classificazione dall'app"})
            n += 1
    if n:
        log.info("classificazione: %d domande aperte su Telegram chiuse (si classifica nell'app)", n)
    return n


persons_cache: dict = {}


def persons(cfg: dict, group: str | None = None) -> list[dict]:
    """Persone conosciute (nominate nella sessione dell'analisi forense, FORENSE/persone.json)."""
    try:
        d = registro_eventi.root(cfg).parent / "persone.json"
        items = [p for p in json.loads(d.read_text()).get("persone", []) if not p.get("archiviata")]
        persons_cache["all"] = items
        sel = [p for p in items if group is None or p.get("gruppo") == group]
        return sel[:8] if group else sel
    except Exception:
        return []


def session_time(cfg: dict, event_day: dt.date) -> dt.datetime:
    """Inizio della sessione che prende la giornata dell'evento: giorno dopo alle 9:30, mai prima di alba + 30 min."""
    day = event_day + dt.timedelta(days=1)
    t = dt.datetime.combine(day, dt.time(9, 30))
    try:
        import presenza
        st = presenza.sun_times(day, *presenza.home(cfg))
        if st:
            t = max(t, st[0] + dt.timedelta(minutes=30))
    except Exception:
        pass
    return t


def owner_chat(cfg: dict) -> str | None:
    """Chat del proprietario (il primo utente con i comandi): il suo voto decide le parita'."""
    for e in telegram.user_entries(cfg):
        if e.get("comandi"):
            ch = telegram.resolve_one(cfg, e["utente"])
            if ch:
                return str(ch)
    return None


# --------------------------------------------------------------------------- domanda (tolta)
# Il questionario di Telegram (chi e', quale persona, comportamento, piu' persone, oggetto) e' stato tolto con la
# classificazione unica (25/11): foto e spezzoni partono senza pulsanti e si classifica nell'app. Restano le funzioni
# che leggono i voti vecchi (votes, estimate, answers: migrazione nell'archivio degli elementi) e, per chi le chiama
# ancora, ask_event e asked senza effetto.
def ask_event(cfg: dict, event: str, camera: str, path: Path, caption: str, kind: str = "photo",
              hint: dict | None = None, figures: list | None = None) -> str | None:
    """Nessuna domanda (classificazione da Telegram tolta): torna sempre None, chi chiama manda la foto da se'."""
    return None


def asked(event: str) -> bool:
    return False


# --------------------------------------------------------------------------- voti e stima
def votes(cfg: dict, start: dt.date | None = None, end: dt.date | None = None) -> dict[str, dict[str, dict]]:
    """evento -> chat -> ultimo voto valido (un «correggi» / «indietro» / nuovo «chi» ritira il voto di quella chat)."""
    out: dict[str, dict[str, dict]] = {}
    for r in registro_eventi.read(cfg, start, end, kinds=("classificato", "risposta")):
        ev, chat = r.get("evento"), str(r.get("chat"))
        if r["tipo"] == "classificato":
            out.setdefault(ev, {})[chat] = r
        elif r.get("passo") in ("correggi", "indietro", "chi", "suggerito"):
            out.get(ev, {}).pop(chat, None)
    return {ev: vs for ev, vs in out.items() if vs}


def estimate(cfg: dict, vs: dict[str, dict]) -> dict | None:
    """Stima da piu' voti: maggioranza prudente (vedi in testa)."""
    if not vs:
        return None
    cats = Counter(v.get("chi") for v in vs.values() if v.get("chi"))
    if not cats:
        return None
    top = max(cats.values())
    tied = [c for c, n in cats.items() if n == top]
    chi = tied[0]
    if len(tied) > 1:
        own = owner_chat(cfg)
        ov = vs.get(str(own)) if own else None
        if ov and ov.get("chi") in tied:
            chi = ov["chi"]
        else:
            chi = min(tied, key=lambda c: PRUDENCE.index(c) if c in PRUDENCE else 99)
    same = [v for v in vs.values() if v.get("chi") == chi]
    # persona: solo con la maggioranza dei voti della categoria vincente («non so chi» conta come disaccordo)
    pers = Counter(v.get("persona") for v in same)
    top_p, n_p = (pers.most_common(1)[0] if pers else (None, 0))
    persona = top_p if top_p and n_p * 2 > len(same) else None
    behs = [v.get("cosa") for v in vs.values() if v.get("cosa")]
    sospetto = "S" in behs
    if sospetto:
        cosa = "S"
    elif behs:
        bc = Counter(behs)
        cosa = "T" if bc.get("T", 0) >= bc.get("N", 0) else "N"
    else:
        cosa = None
    when = max((v.get("t") or "" for v in vs.values()), default="")
    # piu' persone: se almeno meta' dei voti dice «piu' persone», l'evento ha piu' persone (categorie: unione dei voti)
    multi = [v for v in vs.values() if v.get("persone")]
    persone = None
    if multi and len(multi) * 2 >= len(vs):
        seen, persone = set(), []
        for v in multi:
            for p in v["persone"]:
                key = (p.get("chi"), p.get("persona"))
                if p.get("chi") and key not in seen:
                    seen.add(key)
                    persone.append({"chi": p["chi"], **({"persona": p["persona"]} if p.get("persona") else {}),
                                    **({"riquadro": p["riquadro"]} if p.get("riquadro") else {})})
        persone.sort(key=lambda p: (PRUDENCE.index(p["chi"]) if p["chi"] in PRUDENCE else 99, p.get("persona") or ""))
        chi = multi_chi([p["chi"] for p in persone])
        same = multi
        persona, n_p = None, 0
    return {"chi": chi, "persone": persone, "codice": CATS[chi][1], "persona": persona, "persona_voti": n_p if persona else 0, "cosa": cosa,
            "sospetto": sospetto, "voti_totali": len(vs), "a_favore": len(same),
            "consenso": round(len(same) / len(vs), 2), "quando": when,
            "voti": [{"utente": v.get("utente"), "chi": v.get("chi"), "persona": v.get("persona"), "cosa": v.get("cosa"),
                      "io": v.get("io", False), "persone": v.get("persone")} for v in vs.values()]}


def estimate_event(cfg: dict, event: str) -> dict | None:
    day = dt.datetime.strptime(event.rsplit("_", 2)[-2], "%Y-%m-%d").date()
    return estimate(cfg, votes(cfg, day, day + dt.timedelta(days=3)).get(event, {}))


def answers(cfg: dict, start: dt.date | None = None, end: dt.date | None = None) -> dict[str, dict]:
    """Stima per evento (per l'analisi forense e il riconoscimento): {evento: {chi, persona, cosa, sospetto, voti...}}."""
    out = {}
    for ev, vs in votes(cfg, start, end).items():
        est = estimate(cfg, vs)
        if est:
            any_v = next(iter(vs.values()))
            out[ev] = {"evento": ev, "camera": any_v.get("camera"), **est,
                       "utente": ", ".join(sorted({v.get("utente") or "?" for v in vs.values()}))}
    return out


if __name__ == "__main__":
    cfg = json.loads((percorsi.config()).read_text())
    if sys.argv[1:2] == ["--risposte"]:
        start = dt.date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else None
        end = dt.date.fromisoformat(sys.argv[3]) if len(sys.argv) > 3 else start
        print(json.dumps(answers(cfg, start, end), ensure_ascii=False))
    else:
        print(__doc__)
