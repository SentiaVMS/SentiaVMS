"""Indagine: si salva e si usa solo cio' che e' ACCERTATO (25/11 sera, richiesta dell'autore).

Per ogni presenza dell'indagine senza evento della sorveglianza (riga «presenza:» dell'archivio degli elementi):
  - PERSONA accertata: classificata dall'utente (o assegnata dal riconoscimento automatico) in familiari / vicini /
    sconosciuti, oppure coincide con una persona confermata dal vivo (evento PERSONA con conferma propria, stessa
    telecamera, punto d'appoggio a meno del 4% dell'immagine in almeno 2 istanti entro 1 s): in questo caso e' un
    DOPPIONE dell'evento (dati.doppione_di = evento, fuori da «Da classificare»: vale la scheda dell'evento). Non vale
    con un evento tolto dall'archivio o classificato «oggetti» / «animali» (event_set_aside): la presenza e' dubbia;
  - NON PERSONA accertata: classificata dall'utente «oggetti» / «animali», oppure presenza FERMA nel punto di un oggetto
    imparato dalla memoria della scena con la zona dell'oggetto uguale (fotogramma pulito dallo spezzone, stesso
    controllo del filtro dal vivo: una persona davanti all'oggetto cambia la zona), oppure presenza simile a un animale
    classificato dall'utente (impronta d'aspetto >= events.DISCARD_ANIMAL_SIM) -> le sue prove si cancellano.
    Classificate dall'utente (26/11, l'autore): le prove si tolgono SOLO quando il sistema le sa riconoscere da sole
    in futuro: «oggetti» dopo l'insegnamento alla memoria della scena, «animali» dopo l'impronta d'aspetto nella
    galleria (o se non c'e' nessuna immagine per calcolarla). Della figura resta una miniatura (scheda «Imparati»);
  - DUBBIA: tutto il resto -> si presenta in «Da classificare» e NON entra nell'analisi giornaliera finche' l'utente
    non la classifica (scelta dell'autore: le dubbie si tengono e si presentano, mai cancellate).
La lettura del mattino (responso del modello di visione) NON accerta niente: il 25/11 diceva «non e' una persona» su 7
presenze di familiari e «persona» su 121 oggetti classificati dall'autore.

Cancellazione delle prove di una presenza non umana: ritagli, immagine intera, registro dei rilevamenti; lo spezzone
solo quando TUTTE le sue presenze sono non umane accertate. Storico (prima del 25/11 sera) nel Cestino, poi cancellate.
Nel registro dell'indagine (catena) una riga «eliminato» per presenza con i file tolti e il motivo, scritta PRIMA di
togliere i file (26/11: un arresto a meta' non lascia prove sparite senza spiegazione; il giro dopo completa file e
archivio); la riga nell'archivio resta, senza file, con dati.accertamento e dati.prove_eliminate.
Uso: .venv/bin/python indagine_accerta.py --prova     (solo conteggi, nessun file toccato)
     .venv/bin/python indagine_accerta.py --applica [--cestino]
"""
import datetime as dt
import io
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))

log = logging.getLogger("sentiavms")

PERSON_GROUPS = ("familiari", "vicini", "sconosciuti")
NONPERSON_GROUPS = ("oggetti", "animali", "disturbi")
MATCH_DIST = 0.04           # punto d'appoggio: frazione dell'immagine
MATCH_DT = 1.0              # secondi
MATCH_MIN = 2               # istanti coincidenti
COINCIDE = "coincide con la persona confermata dell'evento "   # motivo: la presenza e' un doppione dell'evento
TRASH_BEFORE = "2026-11-25T17:00"   # prove nate prima: nel Cestino (storico), dopo: cancellate
# Animali conosciuti anche nell'indagine (26/11, l'autore): una presenza non classificata simile (forma + colore) a un
# animale classificato dall'utente e' «non persona» (stessa soglia dello scarto degli eventi, events.DISCARD_ANIMAL_SIM)
# Rigioco del 26/11 sui dati veri (galleria di 55 impronte, 54 a colori): su 33 presenze classificate PERSONA (vicini)
# una arriva a 0,765 (persona dietro una recinzione, contro un animale scuro) e altre 3 sopra 0,70; delle 48 presenze
# classificate «animali» solo 7 arrivano a 0,75 (5 a 0,80). A 0,75 si cancellerebbero le prove di una persona vera:
# SPENTO finche' l'autore non decide (soglia piu' alta, o una proposta «Animale» invece della cancellazione).
ANIMAL_DISCARD = False
# scelta dell'autore (26/11): invece dello scarto, una presenza che somiglia a un animale classificato resta in «Da
# classificare» con la proposta «Animale» (da confermare, anche piu' schede insieme)
ANIMAL_PROPOSE = True
ANIMAL_PROPOSE_SIM = 0.70
ANIMAL_PRINTS_PER_RUN = 20          # impronte calcolate al massimo per giro (modello caricato solo se serve)
ANIMAL_REASON = "animale conosciuto"


def _events_index(cfg, since: dt.datetime | None = None):
    """Eventi PERSONA con conferma propria per telecamera (dal registro degli eventi; `since`: solo i mesi da li')."""
    import glob
    import elementi
    out = {}
    first = f"eventi_{since:%Y-%m}.jsonl" if since is not None else ""
    for f in sorted(glob.glob(str(elementi.percorsi.analisi(cfg) / "sorveglianza" / "eventi_*.jsonl"))):
        if Path(f).name < first:
            continue
        for line in open(f):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("tipo") == "esito" and r.get("verdetto") == "PERSONA" and r.get("conferma") == "propria":
                out.setdefault(r["camera"], []).append(r)
    return out


def _feet_event(e):
    t0 = dt.datetime.fromisoformat(e["inizio"])
    W, H = e.get("immagine") or (1920, 1080)
    for t, b in e.get("percorso") or []:
        yield t0 + dt.timedelta(seconds=t), ((b[0] + b[2]) / 2 / W, b[3] / H)


def _feet_presence(p):
    """Punto d'appoggio in frazioni dell'IMMAGINE. Percorso nuovo (6 campi): pt[1] e' sempre nell'immagine. Nei punti
    vecchi (5 campi) con la vista riconosciuta (pt[2]) pt[1] e' nella vista di riferimento: non confrontabile, saltato."""
    t0 = dt.datetime.fromisoformat(p["inizio"][:23])
    for pt in p.get("percorso") or []:
        if len(pt) < 6 and len(pt) > 2 and pt[2] is not None:
            continue
        yield t0 + dt.timedelta(seconds=pt[0]), tuple(pt[1])


def matches_person_event(p, evs, skip=None) -> str | None:
    """Evento PERSONA (conferma propria) che coincide con la presenza: stesso punto negli stessi istanti.
    `skip(evento)` vero = evento da non considerare (tolto dall'archivio o classificato non persona)."""
    a0, a1 = p["inizio"][:19], p["fine"][:19]
    pf = list(_feet_presence(p))
    for e in evs:
        if not e.get("inizio") or e["inizio"][:19] > a1 or (e.get("fine") or e["inizio"])[:19] < a0:
            continue
        hits = 0
        for te, fe in _feet_event(e):
            if any(abs((te - tp).total_seconds()) <= MATCH_DT and
                   ((fe[0] - fp[0]) ** 2 + (fe[1] - fp[1]) ** 2) ** 0.5 <= MATCH_DIST for tp, fp in pf):
                hits += 1
                if hits >= MATCH_MIN:
                    break
        if hits >= MATCH_MIN and not (skip is not None and skip(e["evento"])):
            return e["evento"]          # evento scartato da skip: si prova il successivo
    return None


def event_set_aside(c, ev: str) -> bool:
    """Evento PERSONA che l'archivio non tiene piu' per una persona: tolto dall'archivio (es. doppione di un oggetto
    gia' classificato) oppure classificato «oggetti» / «animali» (con le figure separate: tutte). La coincidenza con lui
    non accerta piu' che la presenza sia una persona: resta dubbia, in «Da classificare» (26/11). Un evento non ancora
    arrivato nell'archivio non e' scartato."""
    import elementi
    keys = (f"esito:{ev}", f"esito:{ev}:0")
    main = c.execute("SELECT id, dati FROM rilevazioni WHERE chiave IN (?,?)", keys).fetchall()
    # figure separate (elementi_figure): «esito:EV:f<k>» persone, «esito:EV:a<k>» animali; intervallo sulla chiave
    # (indice UNIQUE): da «...:f» escluso a «...:g» escluso, da «...:a» escluso a «...:b» escluso
    figs = []
    for a, b in ((f"esito:{ev}:f", f"esito:{ev}:g"), (f"esito:{ev}:a", f"esito:{ev}:b")):
        figs += c.execute("SELECT id, dati FROM rilevazioni WHERE chiave > ? AND chiave < ?", (a, b)).fetchall()
    live = [r for r in main if not json.loads(r["dati"] or "{}").get("sostituita_da")] + figs
    if not live:
        # evento sostituito da figure poi tolte tutte, oppure tolto dall'archivio
        return bool(main) or bool(c.execute("SELECT 1 FROM eliminate WHERE chiave IN (?,?)", keys).fetchone())
    return all((elementi.node(c, elementi.root_of(c, r["id"])) or {}).get("gruppo") in NONPERSON_GROUPS for r in live)


def clean_frame(cfg, clip_file: Path, second: float, size):
    from PIL import Image
    raw = subprocess.run([percorsi.ffmpeg(), "-v", "error", "-ss", f"{max(0.0, second):.2f}", "-i", str(clip_file), "-frames:v",
                          "1", "-vf", f"scale={size[0]}:{size[1]}", "-f", "image2pipe", "-vcodec", "png", "-"],
                         capture_output=True, timeout=30).stdout
    return Image.open(io.BytesIO(raw)).convert("RGB") if raw else None


def presence_zone(cfg, pid: str) -> dict | None:
    """Zona di una presenza per insegnarla alla memoria della scena (classificata «oggetti» dall'utente): riquadro
    dell'immagine intera e aspetto dal fotogramma pulito dello spezzone, come event_zone_from_video."""
    import events
    import indagine as I
    rows = I.read_rows(cfg)
    p = next((r for r in rows if r.get("tipo") == "presenza" and r.get("presenza") == pid), None)
    whole = next((r for r in rows if r.get("tipo") == "prova" and r.get("presenza") == pid
                  and r.get("genere") == "immagine intera"), None)
    clip = next((r for r in rows if r.get("tipo") == "prova" and r.get("genere") == "spezzone"
                 and p and r.get("prova") == p.get("spezzone")), None)
    if not p or not whole or not clip:
        return None
    f = I.root(cfg) / clip["file"]
    if not f.exists():
        return None
    img = clean_frame(cfg, f, (p.get("spezzone_secondo") or 0.0) + float(whole.get("secondo") or 0.0),
                      p.get("immagine") or (1920, 1080))
    if img is None:
        return None
    box = whole["riquadro"]
    z = {"box": box, "look": events.look(img, box), "score": float(p.get("punteggio_max") or 0.5),
         "moved": not p.get("ferma"), "ir": events.infrared(img)}
    if img.size == (events.ANALYSIS_W, events.ANALYSIS_H):
        z["img"] = img      # stesse coordinate del riquadro: l'oggetto gia' insegnato poco spostato si unisce (teach)
    return z


def scene_object(cfg, scenes, p, whole, clip_file) -> list | None:
    """Presenza ferma nel punto di un oggetto della scena, con la zona dell'oggetto uguale nel fotogramma pulito."""
    import events
    if not p.get("ferma") or not whole or not whole.get("riquadro") or clip_file is None or not clip_file.exists():
        return None
    cam = p["camera"]
    if cam not in scenes:
        m = events.SceneMemory(cam)
        m.save = lambda force=False: None      # sola lettura SOLO per questa copia (mai la classe: gira nel servizio)
        scenes[cam] = m
    m = scenes[cam]
    if not m.objects:
        return None
    sec = (p.get("spezzone_secondo") or 0.0) + float(whole.get("secondo") or 0.0)
    img = clean_frame(cfg, clip_file, sec, p.get("immagine") or (1920, 1080))
    if img is None:
        return None
    b = whole["riquadro"]
    return m.explains(b, img)


def assess_all(cfg, limit: int | None = None, only_new: bool = True, keep: dict | None = None):
    """Stato di ogni presenza isolata. Restituisce [(rid, presenza, stato, motivo)].
    `keep` (facoltativo) riceve in keep["rows"] le righe del registro lette, da passare ad apply."""
    import elementi
    import indagine as I
    c = elementi.connect(cfg)
    aside: dict[str, bool] = {}
    gallery = elementi.animal_gallery(cfg) if (ANIMAL_DISCARD or ANIMAL_PROPOSE) else []
    gal_sig = elementi.gallery_sig(gallery) if gallery else None
    checked: dict[str, str] = {}          # presenza -> galleria con cui e' stata confrontata (scritta da apply)
    if keep is not None:
        keep["checked"] = checked
    similar: dict[str, float] = {}        # presenza -> somiglianza con un animale classificato (proposta «Animale»)
    if keep is not None:
        keep["simili"] = similar

    def set_aside(ev: str) -> bool:
        if ev not in aside:
            aside[ev] = event_set_aside(c, ev)
        return aside[ev]

    # prima solo l'archivio: il registro dell'indagine (che cresce ogni giorno) si legge solo se c'e' lavoro
    todo = []
    for r in c.execute("SELECT id, chiave, inizio, dati, da_classificare FROM rilevazioni WHERE fonte='indagine'").fetchall():
        d = json.loads(r["dati"] or "{}")
        acc = d.get("accertamento") or {}
        root = elementi.node(c, elementi.root_of(c, r["id"]))
        # doppione di un evento PERSONA: coincidenza gia' accertata (i punti vecchi nella vista di riferimento non si
        # riconfrontano); da riscrivere se non e' ancora segnato o se e' tornato in Da classificare. Se l'evento e'
        # stato poi tolto dall'archivio o classificato «oggetti»/«animali» la coincidenza non vale piu': dubbia
        why = str(acc.get("motivo") or "")
        is_dup = why.startswith(COINCIDE)
        dup_aside = is_dup and set_aside(why[len(COINCIDE):])
        is_dup = is_dup and not dup_aside
        dup_fix = is_dup and not (d.get("doppione_di") and not r["da_classificare"])
        if root["gruppo"] in PERSON_GROUPS:
            st = ("persona", "classificata" if not root["automatico"] else "riconosciuta in automatico")
        elif root["gruppo"] in NONPERSON_GROUPS and not root["automatico"]:
            if d.get("da_insegnare"):
                continue                 # prima la memoria della scena la impara (dalle prove), poi si tolgono
            if root["gruppo"] == "animali" and not elementi.animal_secured(c, r["id"], d):
                continue                 # prima l'impronta d'aspetto nella galleria (dalle prove), poi si tolgono
            if root["gruppo"] == "oggetti" and not (d.get("insegnato") or {}).get("ok"):
                continue                 # oggetto non imparato dalla memoria della scena (es. si era spostato): niente
                                         # filtro, quindi le prove restano (26/11, l'autore: mai tolte senza garanzia)
            st = ("non_persona", f"classificata «{root['gruppo']}»")
        elif is_dup:
            st = ("persona", why)        # coincidenza gia' accertata: si segna solo il doppione
        elif dup_aside:
            st = ("dubbia", "da classificare")   # mai cancellata: si presenta in «Da classificare»
        elif acc.get("stato") == "non_persona":
            # non persona gia' accertata: mai riesaminata (anche con --applica), perche' con le prove tolte o in corso
            # di eliminazione il controllo direbbe «dubbia» e la rimetterebbe in Da classificare senza immagini.
            # Eliminazione non finita (arresto fra la riga «eliminato», i file e l'archivio): si completa (sotto)
            st = ("non_persona", str(acc.get("motivo") or ""))
        elif gal_sig and acc.get("stato") == "dubbia" and acc.get("motivo") == "da classificare" and not root["gruppo"] \
                and r["da_classificare"] and acc.get("animali_controllati") != gal_sig \
                and not (d.get("prove_eliminate_utente") or {}).get("senza_immagini"):
            st = None                    # galleria degli animali cambiata: si riguarda se e' un animale conosciuto
        elif only_new and acc.get("stato"):
            continue                     # gia' esaminata (la classificazione dell'utente passa dai rami sopra)
        elif (d.get("prove_eliminate_utente") or {}).get("senza_immagini"):
            continue                     # immagini tolte dall'utente (indagine_pulizia): niente da riesaminare
        else:
            st = None                    # da esaminare con il registro
        if st and only_new and acc.get("stato") == st[0] and acc.get("motivo") == st[1] and not dup_fix \
                and (st[0] != "non_persona" or d.get("prove_eliminate")):
            continue                     # niente di nuovo (una non persona con le prove ancora da togliere si ripassa)
        todo.append((r["id"], r["chiave"].split(":", 1)[1], st, acc, dup_fix, r["inizio"]))
    if not todo:
        return []
    # solo i giorni che servono: le righe della presenza, delle sue prove e del suo spezzone nascono dopo il suo inizio
    since = None
    starts = [x[5] for x in todo]
    if all(starts):
        try:
            since = dt.datetime.fromisoformat(min(str(s)[:19] for s in starts)) - dt.timedelta(days=1)
        except ValueError:
            since = None
    rows = I.read_rows(cfg, since=since)
    if keep is not None:
        keep["rows"] = rows
    pres = {r["presenza"]: r for r in rows if r.get("tipo") == "presenza"}
    proofs = {}
    for r in rows:
        if r.get("tipo") == "prova":
            for pid in ([r["presenza"]] if r.get("presenza") else r.get("presenze") or []):
                proofs.setdefault(pid, []).append(r)
    clips = {r["prova"]: r for r in rows if r.get("tipo") == "prova" and r.get("genere") == "spezzone"}
    iroot = I.root(cfg)
    evs = _events_index(cfg, since) if any(x[2] is None for x in todo) else {}
    scenes = {}
    out = []
    budget = ANIMAL_PRINTS_PER_RUN
    thr = None
    for rid, pid, st, acc, dup_fix, _start in todo:
        p = pres.get(pid)
        if p is None and (st is None or st[0] == "non_persona"):
            continue                     # serve la riga della presenza (confronto, prove da togliere)
        if st is None:
            ev = matches_person_event(p, evs.get(p["camera"], []), skip=set_aside)
            if ev:
                st = ("persona", f"{COINCIDE}{ev}")
            else:
                whole = next((x for x in proofs.get(pid, []) if x.get("genere") == "immagine intera"), None)
                clip = clips.get(p.get("spezzone"))
                cf = iroot / clip["file"] if clip else None
                obj = None
                try:
                    obj = scene_object(cfg, scenes, p, whole, cf)
                except Exception as e:
                    log.warning("indagine: presenza %s: controllo dell'oggetto: %s", pid, e)
                st = ("non_persona", f"oggetto della scena in {obj}") if obj else None
                if st is None and gallery:
                    if budget <= 0:
                        continue         # impronte finite per questo giro: la presenza si esamina al giro dopo
                    budget -= 1
                    try:
                        if thr is None:
                            import events
                            thr = float(events.DISCARD_ANIMAL_SIM)
                        row = c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid,)).fetchone()
                        pr = elementi.presence_print(cfg, c, row) if row is not None else None
                        checked[pid] = gal_sig        # senza immagini utilizzabili: niente da confrontare
                        best = elementi.best_animal(pr, gallery) if pr else None
                        if best and ANIMAL_DISCARD and best[0] >= thr:
                            g = best[1]
                            st = ("non_persona", f"{ANIMAL_REASON} (somiglianza {best[0]:.2f} come "
                                                 f"{g.get('evento') or g.get('radice')})")
                        elif best and ANIMAL_PROPOSE and best[0] >= ANIMAL_PROPOSE_SIM:
                            similar[pid] = round(float(best[0]), 3)
                    except Exception as e:     # non confrontata: si riprova al giro dopo (resta com'era)
                        log.warning("indagine: presenza %s: confronto con gli animali conosciuti: %s", pid, e)
                        continue
                st = st or ("dubbia", "da classificare")
            if only_new and acc.get("stato") == st[0] and acc.get("motivo") == st[1] \
                    and (pid not in checked or acc.get("animali_controllati") == checked[pid]):
                continue                 # niente di nuovo
        out.append((rid, pid, st[0], st[1]))
        if limit and len(out) >= limit:
            break
    return out


def _move(path: Path, trash: bool):
    if not path.exists():
        return False
    if trash:
        dst = Path.home() / ".Trash" / f"{path.name}"
        k = 1
        while dst.exists():
            dst = Path.home() / ".Trash" / f"{path.stem} {k}{path.suffix}"
            k += 1
        shutil.move(str(path), str(dst))
    elif path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    return True


def apply(cfg, results, trash_history: bool = True, rows: list | None = None, checked: dict | None = None,
          similar: dict | None = None) -> dict:
    """Scrive lo stato nell'archivio; cancella le prove delle presenze non umane accertate (vedi sopra).
    `rows`: righe del registro gia' lette da assess_all (altrimenti si rileggono). `checked`: presenze confrontate con
    la galleria degli animali (assess_all, keep["checked"]), per non riconfrontarle finche' la galleria non cambia."""
    import elementi
    import indagine as I
    c = elementi.connect(cfg)
    rows = rows if rows is not None else I.read_rows(cfg)
    iroot = I.root(cfg)
    checked = checked or {}
    state = {pid: st for _, pid, st, _ in results}
    # stato gia' scritto per le altre presenze (per lo spezzone condiviso). `pending`: classificate dall'utente che il
    # sistema non sa ancora riconoscere da solo (oggetto non ancora insegnato, animale senza impronta d'aspetto): le
    # loro prove e i loro spezzoni restano finche' non e' fatto (26/11, l'autore)
    pending = set()
    for r in c.execute("SELECT id, chiave, dati FROM rilevazioni WHERE fonte='indagine'").fetchall():
        pid = r["chiave"].split(":", 1)[1]
        d = json.loads(r["dati"] or "{}")
        if pid not in state:
            state[pid] = (d.get("accertamento") or {}).get("stato")
        root = elementi.node(c, elementi.root_of(c, r["id"]))
        if root and root["gruppo"] in NONPERSON_GROUPS and not root["automatico"] and (
                d.get("da_insegnare") or (root["gruppo"] == "animali" and not elementi.animal_secured(c, r["id"], d))
                or (root["gruppo"] == "oggetti" and not (d.get("insegnato") or {}).get("ok"))
                # 30/11: oggetti e animali restano confrontabili («Visualizza…») anche senza prove: prima l'immagine
                # di riferimento (elementi.attach_thumbnails), poi si tolgono. I disturbi non servono a confrontare
                or (root["gruppo"] in ("oggetti", "animali") and not elementi.thumbnail_ready(d))):
            pending.add(pid)
    # righe «parziale» (indagine_pulizia: l'utente ha tolto solo una parte dei file): non coprono il resto
    gone = {r["presenza"] for r in rows if r.get("tipo") == "eliminato" and r.get("presenza") and not r.get("parziale")}
    gone_clips = {r["prova"]: r.get("dove") for r in rows if r.get("tipo") == "eliminato" and r.get("prova")}
    rep = {"persona": 0, "non_persona": 0, "dubbia": 0, "file_tolti": 0, "spezzoni_tolti": 0}
    for rid, pid, st, why in results:
        rep[st] += 1
        with c:
            r = c.execute("SELECT dati, da_classificare FROM rilevazioni WHERE id=?", (rid,)).fetchone()
            d = json.loads(r["dati"] or "{}")
            old = d.get("accertamento") or {}
            old_dup = d.get("doppione_di")
            old_sim = d.get("animale_simile")
            d["accertamento"] = {"stato": st, "motivo": why, "ora": elementi.now(),
                                 "scena_controllata": True}
            ac = checked.get(pid) or old.get("animali_controllati")
            if ac:
                d["accertamento"]["animali_controllati"] = ac
            # proposta «Animale» (somiglia a un animale classificato): scritta quando la presenza e' stata confrontata
            if pid in (checked or {}):
                sim = (similar or {}).get(pid)
                if sim is not None and st == "dubbia":
                    d["animale_simile"] = sim
                else:
                    d.pop("animale_simile", None)
            # coincide con la persona confermata di un evento: e' la stessa persona, la scheda e' quella dell'evento
            dup = why.startswith(COINCIDE)
            if dup:
                d["doppione_di"] = why[len(COINCIDE):]
            elif st != "persona":
                d.pop("doppione_di", None)
            root = elementi.node(c, elementi.root_of(c, rid))
            todo = 0 if (st == "non_persona" or root["gruppo"] or dup or d.get("scartata_in_blocco")) else 1
            if (d.get("chiesta_da") or d.get("rimessa_il")) and not root["gruppo"] and not d.get("scartata_in_blocco"):
                todo = 1              # l'ha chiesta l'utente («Classifica…») o l'ha tolta lui da un'identita': resta
            if d.get("non_riconoscibile"):
                todo = 0              # non si presenta mai (regola unica di elementi.presentable, 10/12)
            if old.get("stato") != st or old.get("motivo") != why or r["da_classificare"] != todo \
                    or "scena_controllata" not in old or d.get("doppione_di") != old_dup \
                    or old.get("animali_controllati") != d["accertamento"].get("animali_controllati") \
                    or old_sim != d.get("animale_simile"):
                c.execute("UPDATE rilevazioni SET dati=?, da_classificare=? WHERE id=?", (elementi._j(d), todo, rid))
        if st != "non_persona" or d.get("prove_eliminate") or pid in pending:
            # classificata dall'utente ma non ancora riconoscibile dal sistema (vedi `pending`): le prove restano
            continue
        files = [x for x in rows if x.get("tipo") == "prova" and x.get("presenza") == pid]
        trash = trash_history and (files[0].get("ora", "") < TRASH_BEFORE if files else False)
        # PRIMA la riga «eliminato» nel registro (in catena) con i file che si tolgono, POI i file, poi l'archivio:
        # un arresto a meta' non lascia mai prove sparite senza spiegazione. Riga gia' scritta (pid in gone: arresto
        # dopo la riga) -> si completano solo spostamento e archivio; riga non scritta -> non si tocca niente
        if pid not in gone:
            planned = [x["file"] for x in files if (iroot / x["file"]).exists()]
            if I.log_row(cfg, "registrato", "eliminato", {"presenza": pid, "file": planned, "motivo": why,
                                                          "dove": "Cestino" if trash else "cancellati"}) is None:
                continue                 # registro non scritto: le prove restano, si riprova al giro dopo
        n = 0
        for x in files:
            if _move(iroot / x["file"], trash):
                n += 1
        pdir = (iroot / files[0]["file"]).parent if files else None
        if pdir and pdir.name == pid and pdir.exists() and not any(pdir.iterdir()):
            pdir.rmdir()
        rep["file_tolti"] += n
        with c:
            r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
            d = json.loads(r["dati"] or "{}")
            d["prove_eliminate"] = True
            c.execute("UPDATE rilevazioni SET dati=?, foto=NULL, ritagli=NULL WHERE id=?", (elementi._j(d), rid))
    # spezzoni: tolti solo se TUTTE le loro presenze sono non umane accertate
    # (come per le prove: prima la riga «eliminato», poi il file; riga gia' scritta e file ancora li' -> si completa,
    # tranne lo storico mandato nel Cestino: se il file e' tornato al suo posto l'ha rimesso l'utente)
    for x in rows:
        if x.get("tipo") != "prova" or x.get("genere") != "spezzone" or gone_clips.get(x["prova"], "") == "Cestino":
            continue
        ps = x.get("presenze") or []
        if not (ps and all(state.get(p) == "non_persona" and p not in pending for p in ps)):
            continue
        f = iroot / x["file"]
        if not f.exists():
            continue                     # gia' tolto (o mai salvato): niente da fare
        trash = trash_history and x.get("ora", "") < TRASH_BEFORE
        if x["prova"] not in gone_clips:
            if I.log_row(cfg, "registrato", "eliminato", {"prova": x["prova"], "file": [x["file"]],
                                                          "motivo": "tutte le presenze dello spezzone non umane accertate",
                                                          "dove": "Cestino" if trash else "cancellati"}) is None:
                continue                 # registro non scritto: lo spezzone resta
        if _move(f, trash):
            rep["spezzoni_tolti"] += 1
    return rep


def run(cfg, limit: int = 40) -> dict:
    """Nel ciclo degli elementi (servizio): poche presenze per giro."""
    keep = {}
    res = assess_all(cfg, limit=limit, keep=keep)
    return apply(cfg, res, rows=keep.get("rows"), checked=keep.get("checked"), similar=keep.get("simili")) if res else {}


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # stesso config di indagine._cfg / elementi._cfg: SENTIAVMS_CONFIG (copia di prova) se c'e', altrimenti config.json
    cfg = json.loads(percorsi.config().read_text())
    keep = {}
    res = assess_all(cfg, only_new=False, keep=keep)
    from collections import Counter
    print(Counter(st for _, _, st, _ in res))
    print(Counter(why.split(" in ")[0].split(" dell'evento")[0] for _, _, _, why in res))
    if "--elenco" in sys.argv:
        json.dump(res, open(sys.argv[sys.argv.index("--elenco") + 1], "w"))
    if "--applica" in sys.argv:
        print(apply(cfg, res, trash_history=True, rows=keep.get("rows"), checked=keep.get("checked")))


if __name__ == "__main__":
    main()
