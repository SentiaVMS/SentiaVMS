"""Archivio unico degli elementi rilevati (progetto: docs/CLASSIFICAZIONE.md, linee guida dell'autore del 25/11/2026).

Ogni RILEVAZIONE (una figura, un veicolo, un animale, un candidato oggetto in un evento) ha un ID univoco R-…, che non
dipende da gruppo e nome. Le ASSOCIAZIONI (A-…) raccolgono rilevazioni o altre associazioni: la RADICE dell'albero e'
l'identita', con gruppo (familiari | vicini | sconosciuti | animali | oggetti), nome facoltativo, impronte e profilo.
  - due radici associate -> un nuovo nodo A-… padre di entrambe;
  - una rilevazione unita a un'associazione ne diventa figlia;
  - il sistema non unisce mai da solo due radici con gruppo o nome dati dall'utente: lo propone;
  - ogni modifica va nella tabella di audit (chi, cosa, quando, prima/dopo) ed e' annullabile.
Archivio: <cartella registrazioni>/FORENSE/elementi/elementi.sqlite (WAL: scrivono servizio e app).

Riga di comando:
  elementi.py --migra                 crea/aggiorna l'archivio dai dati esistenti (idempotente)
  elementi.py --stato                 numeri dell'archivio (JSON)
  elementi.py --assegna [--applica]   assegnazione automatica delle persone non classificate (senza --applica: prova)
  elementi.py --aggrega [--applica]   aggrega fra loro le non classificate quasi identiche (stesso giorno, una figura)
  elementi.py --proposte ID           identita' piu' simili a una rilevazione (JSON)
  elementi.py --nodo ID               un nodo con figli, rilevazioni e audit (JSON)
  elementi.py --gruppo ID GRUPPO [NOME]   imposta gruppo (e nome) di una radice
  elementi.py --nome ID NOME          imposta il nome
  elementi.py --associa ID ID [...]   associa (stdin facoltativo: {"gruppo", "nome"})
  elementi.py --stacca ID [ID ...]    stacca i nodi dal padre (tutti o nessuno): {"audit": [n, ...]}
  elementi.py --correggi ID           figura classificata per errore: torna da classificare
  elementi.py --dimentica ID          oggetto da non ignorare piu' (la memoria della scena lo dimentica al giro dopo)
  elementi.py --imparati              oggetti e animali che il sistema riconosce e scarta (scheda «Imparati», JSON)
  elementi.py --dimentica-animale ID  animale tolto dalla galleria (senza immagini: eliminate; le altre da classificare)
  elementi.py --non-imparato ID       «Non e' un oggetto / animale»: le immagini tornano da classificare
  elementi.py --pulisci-senza-immagine [--applica] [--tieni-con-nome]  toglie le identita' senza piu' nessuna immagine
  elementi.py --miniature [--applica] miniature mancanti di oggetti e animali (senza --applica: solo conteggi)
  elementi.py --da-classificare [GIORNI] / --da-fare [GIORNI]   schede e numero da classificare (predefinito 30)
  elementi.py --elimina-vuota ID      elimina un'identita' rimasta senza passaggi (con nome o targa)
  elementi.py --annulla N [N...]      annulla le operazioni di audit N (nell'ordine dato) (associazioni automatiche, gruppi, nomi)
"""
import datetime as dt
import hashlib
import json
import logging
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))
from lingua import t  # noqa: E402
log = logging.getLogger("sentiavms")

GRUPPI = ("familiari", "vicini", "sconosciuti", "animali", "oggetti", "disturbi")
# «disturbi» (30/11, l'autore): falsi positivi di nebbia, pioggia, insetti... di forme sempre diverse. Si scartano e basta:
# niente nome ne' identita', mai insegnati alla memoria della scena, mai negli insiemi di immagini degli oggetti o
# degli animali (rallenterebbero l'analisi senza servire a riconoscere niente)
NOISE = "disturbi"
SPECIE = ("persona", "veicolo", "animale", "oggetto")
# soglie tarate il 25/11 (docs/CLASSIFICAZIONE_TARATURA.md): automatica = assegnata senza chiedere; proposta = chiesta
# persona_nome 0,95 dal 30/11 (scelta dell'autore dopo la rimisura: 95 passaggi con nome, 0,95 -> 44 assegnati e 1 errore,
# 0,98 -> 26 e 0 errori); persona_gruppo resta 0,98 (taratura 25/11: a 0,95 un gruppo sbagliato)
SOGLIE = {"persona_nome": (0.95, 2), "persona_gruppo": (0.98, 2), "proposta": 0.5, "solo_una_figura": True,
          "giorni_diversi_automatica": False, "veicolo_aspetto_proposta": 0.72}
GRUPPO_SPECIE = {"animali": "animale", "oggetti": "oggetto"}     # il gruppo decide la specie per animali e oggetti
# Oggetto imparato -> riesame delle presenze dubbie ferme nello stesso punto (quelle spiegate diventano «non persona» e
# indagine_accerta ne CANCELLA le prove): spento finche' l'autore non decide (revisione 26/11: cancellazione automatica nuova)
RECHECK_ON_TEACH = True
TODO_DAYS = 30        # «Da classificare»: stessa finestra per la pagina, il numero nella barra e il promemoria

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodi (
  id TEXT PRIMARY KEY, tipo TEXT NOT NULL, specie TEXT NOT NULL, padre TEXT, gruppo TEXT, nome TEXT,
  origine TEXT, automatico INTEGER DEFAULT 0, creato TEXT, aggiornato TEXT, nota TEXT);
CREATE INDEX IF NOT EXISTS nodi_padre ON nodi(padre);
CREATE TABLE IF NOT EXISTS rilevazioni (
  id TEXT PRIMARY KEY, fonte TEXT, chiave TEXT UNIQUE, evento TEXT, camera TEXT, inizio TEXT, fine TEXT,
  riquadro TEXT, percorso TEXT, foto TEXT, ritagli TEXT, video TEXT, video_secondo REAL, buio INTEGER,
  infrarosso INTEGER, punteggio REAL, presenze TEXT, responso TEXT, comportamenti TEXT, da_classificare INTEGER,
  dati TEXT);
CREATE INDEX IF NOT EXISTS ril_evento ON rilevazioni(evento);
CREATE INDEX IF NOT EXISTS ril_inizio ON rilevazioni(inizio);
CREATE TABLE IF NOT EXISTS impronte (
  rilevazione TEXT, tipo TEXT, file TEXT, chiave TEXT, regime TEXT, PRIMARY KEY (rilevazione, tipo));
CREATE TABLE IF NOT EXISTS profili (id TEXT PRIMARY KEY, dati TEXT, aggiornato TEXT);
CREATE TABLE IF NOT EXISTS attributi (id TEXT, chiave TEXT, valore TEXT, PRIMARY KEY (id, chiave));
CREATE TABLE IF NOT EXISTS eliminate (chiave TEXT PRIMARY KEY, id TEXT, ora TEXT);
CREATE TABLE IF NOT EXISTS auto_provate (id TEXT PRIMARY KEY, ora TEXT);
CREATE TABLE IF NOT EXISTS numeri (id TEXT, parola TEXT, numero INTEGER, da TEXT, PRIMARY KEY (id, parola),
  UNIQUE (parola, numero));
CREATE TABLE IF NOT EXISTS audit (
  n INTEGER PRIMARY KEY AUTOINCREMENT, ora TEXT, chi TEXT, natura TEXT, azione TEXT, nodo TEXT, prima TEXT,
  dopo TEXT, annullata INTEGER DEFAULT 0);
"""

_local = threading.local()


def rec_root(cfg: dict) -> Path:
    d = cfg.get("cartella_registrazioni") or cfg.get("output_dir") or str(percorsi.registrazioni_predefinite())
    return Path(os.path.expanduser(str(d)))


def db_path(cfg: dict) -> Path:
    return percorsi.analisi(cfg) / "elementi" / "elementi.sqlite"


def connect(cfg: dict) -> sqlite3.Connection:
    global _CFG
    _CFG = cfg                       # per le impronte dei veicoli (_aspect_print)
    p = db_path(cfg)
    key = str(p)
    c = getattr(_local, "conns", {}).get(key)
    if c is not None:
        return c
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p.parent, 0o700)
    except OSError:
        pass
    new = not p.exists()
    c = sqlite3.connect(str(p), timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=30000")
    have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"nodi", "rilevazioni", "impronte", "profili", "audit", "attributi", "eliminate", "numeri",
            "auto_provate"} <= have:
        c.executescript(SCHEMA)       # solo se manca qualcosa: richiede la scrittura (non blocca le sole letture)
    try:
        # tabella `numeri` nata da una versione intermedia (26/11, senza la colonna `da`): se e' vuota si rifa' con lo
        # schema giusto (chiavi comprese), altrimenti si aggiunge la colonna; senza, i numeri non venivano mai assegnati
        cols = {r[1] for r in c.execute("PRAGMA table_info(numeri)")}
        if cols and "da" not in cols:
            if c.execute("SELECT count(*) FROM numeri").fetchone()[0] == 0:
                c.execute("DROP TABLE numeri")
                c.executescript(SCHEMA)
            else:
                c.execute("ALTER TABLE numeri ADD COLUMN da TEXT")
    except sqlite3.Error as e:
        log.warning("elementi: tabella dei numeri non aggiornata: %s", e)
    if new:
        os.chmod(p, 0o600)
    _local.__dict__.setdefault("conns", {})[key] = c
    return c


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _j(x):
    return None if x is None else json.dumps(x, ensure_ascii=False)


def audit(c, chi: str, natura: str, azione: str, nodo: str | None, prima=None, dopo=None) -> int:
    # «via» (5/12): da dove arriva una modifica dell'utente: «assistente» (chat dell'app) o «mcp» (app esterne);
    # vuoto = l'app. «chi» resta «utente»: le classificazioni dell'assistente contano come quelle dell'autore.
    via = os.environ.get("SENTIAVMS_VIA") or None
    if via and _audit_has_via(c):
        cur = c.execute("INSERT INTO audit(ora, chi, natura, azione, nodo, prima, dopo, via) VALUES (?,?,?,?,?,?,?,?)",
                        (now(), chi, natura, azione, nodo, _j(prima), _j(dopo), via))
    else:
        cur = c.execute("INSERT INTO audit(ora, chi, natura, azione, nodo, prima, dopo) VALUES (?,?,?,?,?,?,?)",
                        (now(), chi, natura, azione, nodo, _j(prima), _j(dopo)))
    return cur.lastrowid


def _audit_has_via(c) -> bool:
    """Colonna «via» del registro delle modifiche, aggiunta alla prima scrittura che la usa."""
    if getattr(_local, "audit_via", None) is None:
        cols = {r[1] for r in c.execute("PRAGMA table_info(audit)")}
        if "via" not in cols:
            try:
                c.execute("ALTER TABLE audit ADD COLUMN via TEXT")
                cols.add("via")
            except sqlite3.Error as e:
                log.warning("elementi: colonna «via» non aggiunta: %s", e)
        _local.audit_via = "via" in cols
    return _local.audit_via


# --------------------------------------------------------------------------- nodi
def node(c, nid: str) -> dict | None:
    r = c.execute("SELECT * FROM nodi WHERE id=?", (nid,)).fetchone()
    return dict(r) if r else None


def root_of(c, nid: str) -> str:
    seen = set()
    while True:
        r = c.execute("SELECT padre FROM nodi WHERE id=?", (nid,)).fetchone()
        if r is None or r["padre"] is None or nid in seen:
            return nid
        seen.add(nid)
        nid = r["padre"]


def children(c, nid: str) -> list[dict]:
    return [dict(r) for r in c.execute("SELECT * FROM nodi WHERE padre=? ORDER BY creato", (nid,))]


def leaves(c, nid: str) -> list[str]:
    """Rilevazioni sotto un nodo (lui compreso se e' una rilevazione)."""
    out, stack = [], [nid]
    while stack:
        x = stack.pop()
        n = node(c, x)
        if n is None:
            continue
        if n["tipo"] == "rilevazione":
            out.append(x)
        stack += [r["id"] for r in c.execute("SELECT id FROM nodi WHERE padre=?", (x,))]
    return out


def user_labelled(n: dict) -> bool:
    return bool(n and (n.get("gruppo") or n.get("nome")) and not n.get("automatico"))


def new_id(prefix: str, seed: str) -> str:
    return f"{prefix}-{hashlib.sha1(seed.encode()).hexdigest()[:10]}"


def add_detection(c, fonte: str, chiave: str, specie: str, d: dict, chi="sistema") -> tuple[str, bool]:
    """Crea (se non c'e') la rilevazione con chiave stabile. Ritorna (id, creata)."""
    r = c.execute("SELECT id FROM rilevazioni WHERE chiave=?", (chiave,)).fetchone()
    if r:
        return r["id"], False
    gone = c.execute("SELECT id FROM eliminate WHERE chiave=?", (chiave,)).fetchone()
    if gone:              # eliminata (senza immagine o doppione di un oggetto): non si ricrea dai registri
        return gone["id"], False
    rid = new_id("R", chiave)
    t = now()
    c.execute("INSERT INTO nodi(id, tipo, specie, origine, creato, aggiornato) VALUES (?,?,?,?,?,?)",
              (rid, "rilevazione", specie, fonte, t, t))
    c.execute("""INSERT INTO rilevazioni(id, fonte, chiave, evento, camera, inizio, fine, riquadro, percorso, foto, ritagli,
                 video, video_secondo, buio, infrarosso, punteggio, presenze, responso, comportamenti, da_classificare, dati)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (rid, fonte, chiave, d.get("evento"), d.get("camera"), d.get("inizio"), d.get("fine"), _j(d.get("riquadro")),
               _j(d.get("percorso")), d.get("foto"), _j(d.get("ritagli")), d.get("video"), d.get("video_secondo"),
               None if d.get("buio") is None else int(bool(d.get("buio"))),
               None if d.get("infrarosso") is None else int(bool(d.get("infrarosso"))), d.get("punteggio"),
               _j(d.get("presenze")), d.get("responso"), _j(d.get("comportamenti")),
               int(bool(d.get("da_classificare"))), _j(d.get("dati"))))
    audit(c, chi, "registrato", "rilevazione", rid, None, {"fonte": fonte, "chiave": chiave, "specie": specie})
    return rid, True


GROUP_SINGULAR = {"familiari": "Familiare", "vicini": "Vicino", "sconosciuti": "Sconosciuto", "animali": "Animale",
                  "oggetti": "Oggetto", "disturbi": "Disturbo"}


def is_identity(n) -> bool:
    """Identita' precisa (una persona, un veicolo...): radice con un nome o associazione di piu' rilevazioni, anche
    senza nome (26/11, l'autore: i vicini senza nome restano persone distinte, ognuna col suo ID, nel gruppo «vicini»)."""
    return bool(n and (n["nome"] or n["tipo"] == "associazione"))


VEHICLE_SINGULAR = {"familiari": "Veicolo di casa", "vicini": "Veicolo di un vicino", "sconosciuti": "Veicolo sconosciuto",
                    "animali": "Animale", "oggetti": "Oggetto", "disturbi": "Disturbo"}


def _number_word(n) -> str | None:
    """Parola del numero di un'identita' senza nome («Vicino», «Veicolo di casa»...); None se ha un nome o niente gruppo."""
    if n["nome"] or not n["gruppo"]:
        return None
    sp = n["specie"] if "specie" in n.keys() else None
    return (VEHICLE_SINGULAR if sp == "veicolo" else GROUP_SINGULAR).get(n["gruppo"])


# numeri delle identita' senza nome (26/11, l'autore: «Vicino senza nome 3» al posto del codice A-…): tabella `numeri`
# (id, parola, numero), una riga per identita' e parola; le righe non si cancellano mai (nemmeno quando l'identita' e'
# tolta), cosi' un numero non torna a un'altra identita'. Non e' un nome dato dall'utente: mai nei campi «nome».
_NUMBERS: dict[str, int] = {}


def _subtree(c, nid: str) -> list[str]:
    out, stack = [], [nid]
    while stack:
        x = stack.pop()
        for r in c.execute("SELECT id FROM nodi WHERE padre=?", (x,)):
            out.append(r[0])
            stack.append(r[0])
    return out


def ensure_numbers(c, assign: bool = True) -> dict[str, int]:
    """Numero stabile per ogni radice con un gruppo e senza nome (anche una rilevazione sola), per parola: dato una
    volta e salvato. Un'associazione nuova prende il numero piu' basso fra i nodi sotto di lei con la stessa parola
    (quello passa a lei: unendo «Vicino senza nome 3» con un'immagine sola resta «3»; se l'associazione e' annullata o
    si svuota, il numero torna a chi l'aveva prima, colonna `da`); un'identita' che cambia gruppo
    ne prende uno nuovo e, tornando al gruppo di prima, ritrova il suo. `assign` False: sola lettura. Restituisce
    {id: numero} delle radici di adesso; un errore (archivio occupato) lascia i numeri gia' salvati."""
    global _NUMBERS

    def scan():
        rows = c.execute("SELECT id, parola, numero, da FROM numeri").fetchall()
        have = {(r[0], r[1]): r[2] for r in rows}
        out, todo = {}, []
        for n in c.execute("SELECT id, tipo, specie, gruppo, nome FROM nodi WHERE padre IS NULL AND nome IS NULL "
                           "AND gruppo IS NOT NULL ORDER BY creato, id").fetchall():
            w = _number_word(n)
            if not w:
                continue
            k = have.get((n["id"], w))
            if k:
                out[n["id"]] = k
            else:
                todo.append((n, w))
        return rows, have, out, todo

    try:
        rows, have, out, todo = scan()
    except sqlite3.Error:
        return _NUMBERS
    if todo and assign:
        own = not c.in_transaction
        try:
            if own:
                c.execute("BEGIN IMMEDIATE")
                rows, have, out, todo = scan()    # rilette dentro la transazione: niente doppioni fra processi
            top: dict[str, int] = {}
            for (_, w), k in have.items():
                top[w] = max(top.get(w, 0), k)
            # numero passato a un'associazione poi tolta (annullata o svuotata): torna a chi l'aveva prima
            # (`da` = catena di chi lo aveva, il piu' recente per primo)
            back = {}
            for r in rows:
                if r[3] and node(c, r[0]) is None:
                    chain = r[3].split(",")
                    back[(chain[0], r[1])] = (r[0], ",".join(chain[1:]) or None)
            for n, w in todo:
                k = None
                if (n["id"], w) in back:
                    holder, rest = back.pop((n["id"], w))
                    k = have.pop((holder, w))
                    c.execute("UPDATE numeri SET id=?, da=? WHERE id=? AND parola=?", (n["id"], rest, holder, w))
                elif n["tipo"] == "associazione":
                    sub = [x for x in _subtree(c, n["id"]) if (x, w) in have]
                    if sub:
                        src = min(sub, key=lambda x: have[(x, w)])
                        k = have.pop((src, w))
                        prev = c.execute("SELECT da FROM numeri WHERE id=? AND parola=?", (src, w)).fetchone()[0]
                        c.execute("UPDATE numeri SET id=?, da=? WHERE id=? AND parola=?",
                                  (n["id"], src + ("," + prev if prev else ""), src, w))
                if k is None:
                    k = top.get(w, 0) + 1
                    top[w] = k
                    c.execute("INSERT INTO numeri(id, parola, numero) VALUES (?,?,?)", (n["id"], w, k))
                have[(n["id"], w)] = k
                out[n["id"]] = k
            if own:
                c.execute("COMMIT")
        except sqlite3.Error as e:
            if own and c.in_transaction:
                c.execute("ROLLBACK")
            log.warning("elementi: numeri delle identita' senza nome: %s", e)
            try:
                rows, have, out, _ = scan()
            except sqlite3.Error:
                return _NUMBERS
    _NUMBERS = out
    return out


def _numbers_safe(c) -> None:
    """ensure_numbers nei giri del servizio: un errore qui non ferma mai il giro (i nomi mostrati restano senza numero)."""
    try:
        ensure_numbers(c)
    except Exception as e:
        log.warning("elementi: numeri delle identita' senza nome: %s", e)


def _shown_unnamed(w: str, k, vehicle: bool, lg: str | None = None) -> str:
    """Nome mostrato di un'identita' senza nome, nella lingua del programma (la parola salvata in `numeri` resta
    quella italiana di _number_word: qui si traduce solo il testo da mostrare). Frasi intere per gruppo. `lg`: lingua
    voluta (None = quella del programma; "it" per i testi che finiscono salvati)."""
    if vehicle:
        if k:
            return {"Veicolo di casa": t("Veicolo di casa n. {k}", lingua=lg, k=k),
                    "Veicolo di un vicino": t("Veicolo di un vicino n. {k}", lingua=lg, k=k),
                    "Veicolo sconosciuto": t("Veicolo sconosciuto n. {k}", lingua=lg, k=k)}.get(w, f"{w} n. {k}")
        return {"Veicolo di casa": t("Veicolo di casa", lingua=lg), "Veicolo di un vicino": t("Veicolo di un vicino", lingua=lg),
                "Veicolo sconosciuto": t("Veicolo sconosciuto", lingua=lg)}.get(w, w)
    if k:
        return {"Familiare": t("Familiare senza nome {k}", lingua=lg, k=k), "Vicino": t("Vicino senza nome {k}", lingua=lg, k=k),
                "Sconosciuto": t("Sconosciuto senza nome {k}", lingua=lg, k=k), "Animale": t("Animale senza nome {k}", lingua=lg, k=k),
                "Oggetto": t("Oggetto senza nome {k}", lingua=lg, k=k),
                "Disturbo": t("Disturbo senza nome {k}", lingua=lg, k=k)}.get(w, f"{w} senza nome {k}")
    return {"Familiare": t("Familiare senza nome", lingua=lg), "Vicino": t("Vicino senza nome", lingua=lg),
            "Sconosciuto": t("Sconosciuto senza nome", lingua=lg), "Animale": t("Animale senza nome", lingua=lg),
            "Oggetto": t("Oggetto senza nome", lingua=lg), "Disturbo": t("Disturbo senza nome", lingua=lg)}.get(w, f"{w} senza nome")


def _group_word(g: str | None, default: str) -> str:
    """Gruppo al singolare da mostrare (nella lingua del programma)."""
    return {"familiari": t("Familiare"), "vicini": t("Vicino"), "sconosciuti": t("Sconosciuto"),
            "animali": t("Animale"), "oggetti": t("Oggetto"), "disturbi": t("Disturbo")}.get(g or "", default)


def display_name(n, number: int | None = None, lingua: str | None = None) -> str:
    """Nome mostrato (stesse parole dell'app, elementName): il nome, altrimenti il gruppo al singolare con il numero
    stabile («Vicino senza nome 3», veicoli «Veicolo di un vicino n. 2»). Il codice A-…/R-… solo nel dettaglio.
    Solo da mostrare: mai da salvare come nome ne' da usare come chiave. Numero da ensure_numbers."""
    if n["nome"]:
        return n["nome"]
    w = _number_word(n)
    if not w:
        return t("Non classificato", lingua=lingua)
    k = number if number is not None else _NUMBERS.get(n["id"])
    sp = n["specie"] if "specie" in n.keys() else None
    # veicoli: «Veicolo di un vicino senza nome» direbbe che il vicino non ha nome
    return _shown_unnamed(w, k, sp == "veicolo" and n["gruppo"] in ("familiari", "vicini", "sconosciuti"), lingua)


def set_label(c, nid: str, gruppo=..., nome=..., chi="utente", automatico=False, specie=None) -> int:
    """Gruppo e/o nome della RADICE del nodo (gruppo e nome vivono sulla radice). `specie`: quella da tenere quando il
    gruppo non la decide (es. «Dimentica» di un oggetto)."""
    rid = root_of(c, nid)
    n = node(c, rid)
    before = {"gruppo": n["gruppo"], "nome": n["nome"], "specie": n["specie"], "automatico": n["automatico"]}
    g = n["gruppo"] if gruppo is ... else gruppo
    nm = n["nome"] if nome is ... else (nome or None)
    if g is not None and g not in GRUPPI:
        raise ValueError(t("gruppo non valido: {g}", g=g))
    specie = GRUPPO_SPECIE.get(g) or specie or \
        (n["specie"] if n["specie"] in ("persona", "veicolo") else _base_species(c, rid))
    c.execute("UPDATE nodi SET gruppo=?, nome=?, specie=?, automatico=?, aggiornato=? WHERE id=?",
              (g, nm, specie, int(automatico), now(), rid))
    for leaf in leaves(c, rid):
        c.execute("UPDATE rilevazioni SET da_classificare=0 WHERE id=?", (leaf,))
    return audit(c, chi, "detto" if chi == "utente" else "proposto", "etichetta", rid, before,
                 {"gruppo": g, "nome": nm, "specie": specie, "automatico": int(automatico)})


def _base_species(c, nid: str) -> str:
    """Specie dal rilevatore (la piu' frequente fra le rilevazioni), quando il gruppo non la decide."""
    from collections import Counter
    sp = Counter()
    for leaf in leaves(c, nid):
        r = c.execute("SELECT r.dati, n.specie FROM rilevazioni r JOIN nodi n ON n.id=r.id WHERE r.id=?", (leaf,)).fetchone()
        d = json.loads(r["dati"] or "{}")
        sp[d.get("specie_rilevatore") or r["specie"]] += 1
    s = sp.most_common(1)[0][0] if sp else "persona"
    return s if s in ("persona", "veicolo") else "persona"


def associate(c, ids: list[str], gruppo=None, nome=None, chi="utente", automatico=False,
              anche_classificate=False) -> str:
    """Associa i nodi indicati (le loro radici). Ritorna l'id della radice risultante."""
    roots = []
    for i in ids:
        r = root_of(c, i)
        if r not in roots:
            roots.append(r)
    if len(roots) < 2:
        return roots[0]
    nodes = [node(c, r) for r in roots]
    # due identita' classificate dall'utente non si uniscono da sole (26/11), tranne l'accorpamento automatico con le
    # regole misurate chiesto dall'autore il 30/11 (accorpa.apply_auto: le immagini restano «da verificare»)
    if automatico and not anche_classificate and sum(user_labelled(n) for n in nodes) >= 2:
        raise ValueError(t("due identita' classificate dall'utente: si propone, non si unisce da sole"))
    # una sola associazione fra le radici e le altre sono rilevazioni: le rilevazioni ne diventano figlie
    assoc = [n for n in nodes if n["tipo"] == "associazione"]
    ts = now()
    if len(assoc) == 1:
        target = assoc[0]["id"]
        for n in nodes:
            if n["id"] != target:
                c.execute("UPDATE nodi SET padre=?, aggiornato=? WHERE id=?", (target, ts, n["id"]))
    else:
        target = new_id("A", "+".join(sorted(roots)) + ts)
        specie = next((n["specie"] for n in nodes if user_labelled(n)), nodes[0]["specie"])
        c.execute("INSERT INTO nodi(id, tipo, specie, origine, automatico, creato, aggiornato) VALUES (?,?,?,?,?,?,?)",
                  (target, "associazione", specie, "automatico" if automatico else "utente", int(automatico), ts, ts))
        for n in nodes:
            c.execute("UPDATE nodi SET padre=?, aggiornato=? WHERE id=?", (target, ts, n["id"]))
    # gruppo e nome: quelli dati, altrimenti quelli dell'unica radice che li aveva
    tnode = node(c, target) if len(assoc) == 1 else None
    lab = (tnode if tnode and (tnode["gruppo"] or tnode["nome"]) else None) \
        or next((n for n in nodes if user_labelled(n)), None) or next((n for n in nodes if n["gruppo"]), None)
    g = gruppo if gruppo is not None else (lab["gruppo"] if lab else None)
    # nome: quello dato, altrimenti quello dell'etichetta scelta; se quella non ne ha, l'unico nome presente fra le
    # radici unite (26/11: unendo una figura «familiari» senza nome con una persona con nome, il nome si perdeva)
    names = {n["nome"] for n in nodes if n["nome"]}
    nm = nome if nome is not None else (lab["nome"] if lab and lab["nome"] else
                                        (next(iter(names)) if len(names) == 1 else None))
    auto_lab = bool(lab["automatico"]) if lab and gruppo is None and nome is None else (automatico and not (lab and user_labelled(lab)))
    c.execute("UPDATE nodi SET gruppo=?, nome=?, automatico=? WHERE id=?", (g, nm, int(auto_lab), target))
    for n in nodes:
        if n["id"] != target:
            c.execute("UPDATE nodi SET gruppo=NULL, nome=NULL WHERE id=?", (n["id"],))
    if g:
        for leaf in leaves(c, target):
            c.execute("UPDATE rilevazioni SET da_classificare=0 WHERE id=?", (leaf,))
    audit(c, chi, "detto" if chi == "utente" else "proposto", "associa", target,
          {"radici": [{k: n[k] for k in ("id", "gruppo", "nome", "padre")} for n in nodes]},
          {"radice": target, "gruppo": g, "nome": nm, "automatico": int(automatico)})
    return target


def _requeue(c, nid: str):
    """Una radice rimasta senza gruppo torna nella pagina Da classificare."""
    r = root_of(c, nid)
    if not node(c, r)["gruppo"]:
        for leaf in leaves(c, r):
            c.execute("UPDATE rilevazioni SET da_classificare=1 WHERE id=?", (leaf,))
            # tolta adesso da un'identita' (10/12): si rivede in «Da classificare» anche se l'evento e' vecchio e
            # ne resta solo la miniatura (to_classify)
            _set_dati(c, leaf, rimessa_il=now())


def set_attr(c, nid: str, key: str, value: str | None, chi="utente") -> int:
    """Attributo dell'identita' (radice), es. «targa» scritta a mano per un veicolo."""
    rid = root_of(c, nid)
    old = c.execute("SELECT valore FROM attributi WHERE id=? AND chiave=?", (rid, key)).fetchone()
    if value:
        c.execute("INSERT OR REPLACE INTO attributi VALUES (?,?,?)", (rid, key, value))
    else:
        c.execute("DELETE FROM attributi WHERE id=? AND chiave=?", (rid, key))
    return audit(c, chi, "detto", "attributo", rid, {key: old[0] if old else None}, {key: value})


def attrs(c, nid: str) -> dict:
    """Attributi della radice e, se mancano, dei nodi sotto (un'associazione eredita quelli dei figli)."""
    out = {}
    stack = [root_of(c, nid)]
    while stack:
        x = stack.pop(0)
        for r in c.execute("SELECT chiave, valore FROM attributi WHERE id=?", (x,)):
            out.setdefault(r[0], r[1])
        stack += [r[0] for r in c.execute("SELECT id FROM nodi WHERE padre=?", (x,))]
    return out


def known_vehicles(cfg) -> list[dict]:
    """Veicoli identificati nell'archivio (per il silenzio dei veicoli noti, veicoli.known_list): radici di veicoli con
    gruppo e una targa (scritta a mano o letta in un loro passaggio)."""
    from collections import Counter
    c = connect(cfg)
    cat = {"familiari": "nos", "vicini": "vic", "sconosciuti": "sco"}
    out = []
    for n in c.execute("SELECT * FROM nodi WHERE padre IS NULL AND specie='veicolo' AND gruppo IN ('familiari','vicini','sconosciuti')").fetchall():
        t = attrs(c, n["id"]).get("targa")
        if not t:
            pl = Counter()
            for leaf in leaves(c, n["id"]):
                d = json.loads(c.execute("SELECT dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone()[0] or "{}")
                if d.get("targa"):
                    pl[d["targa"]] += 1
            t = pl.most_common(1)[0][0] if pl else None
        if t:
            out.append({"id": n["id"], "nome": n["nome"] or t, "targa": t, "categoria": cat[n["gruppo"]],
                        "da": "archivio elementi"})
    return out


def detach(c, nid: str, chi="utente") -> int:
    n = node(c, nid)
    if not n or not n["padre"]:
        raise ValueError(t("il nodo non ha un padre"))
    parent = n["padre"]
    c.execute("UPDATE nodi SET padre=NULL, aggiornato=? WHERE id=?", (now(), nid))
    a = audit(c, chi, "detto" if chi == "utente" else "proposto", "stacca", nid, {"padre": parent}, {"padre": None})
    # (l'ingresso nel dataset di un veicolo, `in_dataset`, NON si cancella: staccata e' gia' fuori dal dataset perche'
    # non e' piu' fra le immagini dell'identita'; se l'utente annulla o la rimette, torna dentro con la luce di allora)
    _requeue(c, nid)
    # un'associazione rimasta con un solo figlio resta (puo' riceverne altri), vuota si toglie; un'identita' con un
    # nome o attributi (es. la targa scritta a mano) resta senza passaggi: si elimina solo a mano (--elimina-vuota)
    pn = node(c, parent)
    if pn and not children(c, parent) and not pn["nome"] \
            and not c.execute("SELECT 1 FROM attributi WHERE id=? AND chiave NOT LIKE 'doppioni_%'", (parent,)).fetchone():
        c.execute("DELETE FROM nodi WHERE id=?", (parent,))
        c.execute("DELETE FROM attributi WHERE id=?", (parent,))
        c.execute("DELETE FROM profili WHERE id=?", (parent,))
        audit(c, chi, "registrato", "associazione vuota tolta", parent, {k: pn[k] for k in ("gruppo", "nome", "nota")})
    return a


def delete_empty(c, nid: str, chi="utente") -> int:
    """Elimina un'identita' VUOTA (nessuna rilevazione, nessun figlio): resta nel registro delle modifiche e la
    migrazione non la ricrea dal vecchio persone.json (26/11, l'autore: vicini senza passaggi eliminati)."""
    n = node(c, nid)
    if not n or n["padre"] or n["tipo"] != "associazione" or children(c, nid):
        raise ValueError(t("si eliminano solo identita' vuote"))
    c.execute("DELETE FROM nodi WHERE id=?", (nid,))
    c.execute("DELETE FROM profili WHERE id=?", (nid,))
    c.execute("DELETE FROM attributi WHERE id=?", (nid,))
    return audit(c, chi, "detto", "identita' vuota eliminata", nid, {k: n[k] for k in ("gruppo", "nome", "nota")}, None)


def delete_detection(c, rid: str, chi="utente", motivo: str | None = None, in_association: bool = False) -> int:
    """Elimina una rilevazione rimasta SENZA immagine (presenze dell'indagine con le prove gia' tolte: 26/11, l'autore).
    La chiave resta in `eliminate`: la migrazione non la ricrea. Solo radici senza figli e senza foto sul disco."""
    n = node(c, rid)
    r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    if not n or not r or children(c, rid) or (not in_association and (n["padre"] or (r["foto"] and Path(r["foto"]).exists()))):
        raise ValueError(t("si eliminano solo rilevazioni sole e senza immagine"))
    c.execute("INSERT OR REPLACE INTO eliminate VALUES (?,?,?)", (r["chiave"], rid, now()))
    for tab, k in (("rilevazioni", "id"), ("nodi", "id"), ("impronte", "rilevazione"), ("profili", "id"), ("attributi", "id")):
        c.execute(f"DELETE FROM {tab} WHERE {k}=?", (rid,))
    return audit(c, chi, "detto" if chi == "utente" else "registrato", "rilevazione eliminata", rid,
                 {"chiave": r["chiave"], "fonte": r["fonte"], "gruppo": n["gruppo"], "camera": r["camera"],
                  "inizio": r["inizio"], "padre": n["padre"], "motivo": motivo}, None)


def has_image(c, nid: str) -> bool:
    """L'identita' ha ancora almeno un'immagine da mostrare (una miniatura, o un file da cui farla)? Gli eventi
    sostituiti dalle loro figure non contano. Chi propone un'identita' all'utente (pagine, «Somiglia a», proposte di
    accorpamento) passa da qui: senza immagine l'utente non puo' giudicare (10/12, l'autore)."""
    for leaf in leaves(c, nid):
        r = c.execute("SELECT foto, video, ritagli, dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
        if not r:
            continue
        d = json.loads(r["dati"] or "{}")
        if d.get("sostituita_da") or d.get("non_riconoscibile") or d.get("elimina_dopo"):
            continue      # (elimina_dopo: elemento eliminato dall'utente, in attesa che la memoria della scena lo dimentichi)
        # un file da cui la miniatura non si e' potuta fare (illeggibile, senza la figura) non e' un'immagine
        if (d.get("miniatura") and Path(d["miniatura"]).exists()) or (_has_source(r) and not d.get("miniatura_mancante")):
            return True
    return False


def _need_image(cfg, c, rid: str):
    """Rifiuta (ValueError) se l'identita' di `rid`, appena classificata, non ha un'immagine: prima prova a fare
    SUBITO la miniatura di `rid` (cosi' c'e' gia' quando la rotazione o la pulizia delle prove tolgono i file, e a
    programma spento il giro che le fa non c'e'). 10/12 (l'autore): animali e un oggetto classificati a file gia'
    ruotati, o con le prove tolte prima della miniatura, erano identita' con l'anteprima vuota. Va chiamata dentro la
    transazione della classificazione: il rifiuto annulla tutto."""
    root = node(c, root_of(c, rid))
    if not root or root["gruppo"] in (None, NOISE):
        return
    r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    if r and root["gruppo"] in PERSON_GROUPS and node(c, rid)["specie"] == "persona" and prints_possible() \
            and (json.loads(r["dati"] or "{}").get("impronta_corpo_mancante") or not has_body_print(c, rid)):
        raise ValueError(t("questa figura si vede troppo poco per riconoscerla: non si puo' classificare come persona"))
    if r and cfg is not None:
        try:
            ensure_thumbnail(cfg, c, r)
        except Exception as e:
            log.warning("elementi: miniatura di %s alla classificazione: %s", rid, e)
    if leaves(c, root["id"]) and not has_image(c, root["id"]):
        raise ValueError(t("non resta nessuna immagine di questa rilevazione: non puo' diventare un'identita' "
                           "(si puo' solo unire a una che ha gia' immagini, o segnare come disturbo)"))


def _shown_roots(c) -> list:
    """Le identita' che le pagine mostrano: radici classificate (non «disturbi») o raggruppate dal sistema."""
    return c.execute("""SELECT * FROM nodi WHERE padre IS NULL AND COALESCE(gruppo, '') != ?
                        AND (gruppo IS NOT NULL OR tipo='associazione')""", (NOISE,)).fetchall()


def clean_imageless(cfg, apply: bool = False, keep_named: bool = False, chi="utente") -> dict:
    """Toglie dall'archivio le identita' di cui non resta NESSUNA immagine (10/12, l'autore: ripartire puliti dopo le
    anteprime perse; senza immagine non si riconoscono e finivano lo stesso nelle proposte di accorpamento). Via le
    loro rilevazioni (le chiavi restano in `eliminate`: non si ricreano dai registri), le impronte e l'identita'.
    Restano: le identita' con almeno un'immagine (anche se alcune loro rilevazioni non l'hanno piu'), i «disturbi»,
    le rilevazioni mai classificate, gli oggetti della memoria della scena. Un oggetto insegnato alla memoria della
    scena viene prima fatto dimenticare (`da_dimenticare` + `elimina_dopo`: lo toglie forget_pending nel programma).
    MAI chiamata dal giro del programma: con il disco delle registrazioni scollegato ogni immagine sembra sparita;
    per questo si rifiuta anche se la cartella delle miniature non c'e' o se nessuna identita' ha un'immagine.
    `apply` falso: solo l'elenco."""
    c = connect(cfg)
    thumbs = Path(percorsi.analisi(cfg)) / "elementi" / "miniature"
    gone, kept = [], 0
    for n in _shown_roots(c):
        if not leaves(c, n["id"]) and not n["nome"]:
            continue
        if has_image(c, n["id"]):
            kept += 1
        elif not (keep_named and n["nome"]):
            gone.append(n)
    rep = {"applicata": False, "con_immagine": kept, "senza_immagine": len(gone), "per_tipo": {}, "con_nome": [],
           "rilevazioni": 0, "oggetti_da_dimenticare": 0}
    for n in gone:
        k = f"{n['specie'] or '-'} / {n['gruppo'] or 'senza gruppo'}"
        rep["per_tipo"][k] = rep["per_tipo"].get(k, 0) + 1
        rep["rilevazioni"] += len(leaves(c, n["id"]))
        if n["nome"]:
            rep["con_nome"].append({"id": n["id"], "nome": n["nome"], "gruppo": n["gruppo"], "specie": n["specie"],
                                    "passaggi": len(leaves(c, n["id"]))})
    if not apply or not gone:
        return rep
    if not thumbs.is_dir() or not kept:
        raise ValueError(t("le immagini dell'archivio non si leggono (disco non collegato?): non elimino niente"))
    c.execute("BEGIN IMMEDIATE")
    try:
        for n in gone:
            wait = False
            for leaf in leaves(c, n["id"]):
                r = c.execute("SELECT fonte, dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
                if not r or children(c, leaf):
                    continue
                d = json.loads(r["dati"] or "{}")
                taught = (d.get("insegnato") or {}).get("ok") and not d.get("dimenticato")
                if r["fonte"] == "scena" or taught:
                    # ancora usato dal filtro: prima lo dimentica la memoria della scena, poi si toglie
                    d.update(da_dimenticare=True, elimina_dopo=True)
                    c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), leaf))
                    rep["oggetti_da_dimenticare"] += 1
                    wait = True
                    continue
                delete_detection(c, leaf, chi=chi, motivo="identita' senza immagini", in_association=True)
            if not wait:
                _drop_empty_nodes(c, n["id"], chi)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    _gallery_cache.clear()
    _ds_cache.clear()
    rep["applicata"] = True
    return rep


def delete_identity(cfg, nid: str, chi="utente") -> dict:
    """«Elimina» della scheda di un elemento (11/12, l'autore: ogni scheda, persona, animale, oggetto o veicolo, si puo'
    eliminare con tutte le immagini del suo dataset). Via l'identita', le sue rilevazioni (le chiavi restano in
    `eliminate`: non si ricreano dai registri), le impronte e le anteprime. Un oggetto che la memoria della scena
    conosce viene prima fatto dimenticare (da_dimenticare + elimina_dopo: lo toglie forget_pending nel programma;
    intanto non si mostra piu'), altrimenti continuerebbe a nascondere i rilevamenti in quel punto.
    NON si toccano foto e filmati degli eventi (seguono la rotazione e le regole di «Da archiviare») ne' le prove
    gia' archiviate. NON si annulla."""
    c = connect(cfg)
    rid = root_of(c, nid)
    n = node(c, rid)
    if not n:
        raise ValueError(t("elemento inesistente"))
    thumbs, gone, wait = [], 0, 0
    c.execute("BEGIN IMMEDIATE")
    try:
        for leaf in leaves(c, rid):
            r = c.execute("SELECT fonte, dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
            if not r or children(c, leaf):
                continue
            d = json.loads(r["dati"] or "{}")
            taught = (d.get("insegnato") or {}).get("ok") and not d.get("dimenticato")
            if r["fonte"] == "scena" or taught:
                d.update(da_dimenticare=True, elimina_dopo=True)
                c.execute("UPDATE rilevazioni SET dati=?, da_classificare=0 WHERE id=?", (_j(d), leaf))
                wait += 1
                continue
            if d.get("miniatura"):
                thumbs.append(d["miniatura"])
            delete_detection(c, leaf, chi=chi, motivo="elemento eliminato dall'utente", in_association=True)
            gone += 1
        a = audit(c, chi, "detto", "elemento eliminato", rid,
                  {k: n[k] for k in ("gruppo", "nome", "specie")}, {"rilevazioni": gone, "da_dimenticare": wait})
        if not wait:
            _drop_empty_nodes(c, rid, chi)
        c.execute("COMMIT")
    except Exception:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    for f in thumbs:               # dopo il COMMIT: le anteprime (le foto e i filmati degli eventi non si toccano)
        try:
            Path(f).unlink(missing_ok=True)
        except OSError:
            pass
    _gallery_cache.clear()
    _ds_cache.clear()
    return {"radice": rid, "eliminate": gone, "da_dimenticare": wait, "audit": a}


def _drop_empty_nodes(c, rid: str, chi="utente") -> int | None:
    """Via le associazioni rimaste senza figli sotto `rid` (dalle foglie alla radice)."""
    stack, order, a = [rid], [], None
    while stack:
        x = stack.pop()
        if node(c, x) is None:
            continue
        order.append(x)
        stack += [ch["id"] for ch in children(c, x)]
    for x in reversed(order):
        nx = node(c, x)
        if nx and nx["tipo"] == "associazione" and not children(c, x):
            for tab in ("nodi", "profili", "attributi"):
                c.execute(f"DELETE FROM {tab} WHERE id=?", (x,))
            a = audit(c, chi, "detto", "identita' vuota eliminata", x, {k: nx[k] for k in ("gruppo", "nome", "nota")}, None)
    return a


_regime_cache: dict = {}


def _photo_regime(path: str, img=None) -> bool | None:
    """Foto all'infrarosso (quasi senza colore) o a colori (in memoria per foto e data di modifica; `img`: la foto gia'
    aperta, per non decodificarla due volte)."""
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return None
    if key in _regime_cache:
        return _regime_cache[key]
    try:
        from PIL import Image
        im = (img if img is not None else Image.open(path)).convert("HSV").resize((96, 54))
        sat = sum(px[1] for px in im.getdata()) / (96 * 54)
        out = sat < 14
    except Exception:
        return None
    if len(_regime_cache) > 5000:
        _regime_cache.clear()
    _regime_cache[key] = out
    return out


def attach_scene_photos(cfg, c) -> int:
    """Oggetti della memoria della scena senza immagine: la foto piu' recente di un evento della stessa telecamera e
    nello stesso regime (infrarosso / colori) col riquadro dell'oggetto (l'oggetto e' fermo, si vede in ogni foto)."""
    rows = [r for r in c.execute("SELECT id, camera, foto, riquadro, dati FROM rilevazioni WHERE fonte='scena'").fetchall()
            if not (r["foto"] and Path(r["foto"]).exists()) or json.loads(r["dati"] or "{}").get("foto_scelta") != 4]
    if not rows:
        return 0
    import numpy as np
    from PIL import Image
    root = rec_root(cfg)
    photos: dict[str, list] = {}
    imgs: dict[str, object] = {}
    n = 0
    try:
        scene = json.loads((percorsi.dato(".oggetti_scena.json")).read_text())
    except Exception:
        scene = {}

    def look(path, box):         # come events.look: ritaglio in grigi 24x48 a media 0 e varianza 1
        if path not in imgs:
            try:
                imgs[path] = Image.open(path).convert("L").resize((1920, 1080))
            except Exception:
                imgs[path] = None
        im = imgs[path]
        if im is None:
            return None
        x0, y0, x1, y1 = (int(round(float(v))) for v in box)
        if x1 - x0 < 2 or y1 - y0 < 2:
            return None
        a = np.asarray(im.crop((x0, y0, x1, y1)).resize((24, 48)), dtype=np.float32).ravel()
        sd = float(a.std())
        return (a - a.mean()) / sd if sd > 1e-3 else None
    for r in rows:
        cam = r["camera"]
        if cam not in photos:
            fs = sorted((root / cam).glob("*/*/*/EVENTS/*.jpg"), key=lambda f: f.name, reverse=True)[:150]
            boxes = {}
            for x in c.execute("SELECT foto, dati FROM rilevazioni WHERE camera=? AND fonte='sorveglianza'", (cam,)):
                rb = json.loads(x["dati"] or "{}").get("riquadro_foto")
                if rb:
                    boxes.setdefault(x["foto"], []).append(rb)
            photos[cam] = [(str(f), _photo_regime(str(f)), boxes.get(str(f), [])) for f in fs]
        d = json.loads(r["dati"] or "{}")
        ir = (d.get("memoria_scena") or {}).get("ir")
        ob = _frac(r["riquadro"], d)
        m = 0.15                    # nessuna persona (riquadro rosso) sopra o accanto all'oggetto

        def free(bx):
            return not ob or all(b[2] < ob[0] - m * (ob[2] - ob[0]) - 0.01 or b[0] > ob[2] + m * (ob[2] - ob[0]) + 0.01
                                 or b[3] < ob[1] - 0.02 or b[1] > ob[3] + 0.02 for b in bx)
        # la foto in cui la zona somiglia di piu' a come l'oggetto e' stato imparato (luce, illuminazione accesa o spenta)
        lt = (d.get("memoria_scena") or {}).get("learned")
        mo = next((o for o in ((scene.get(cam) or {}).get("oggetti") or []) if o.get("learned") == lt), None)
        looks = [np.asarray(x, dtype=np.float32) for x in ((mo or {}).get("base") or []) + ((mo or {}).get("looks") or []) if x]
        box = (mo or {}).get("box") or (d.get("memoria_scena") or {}).get("box")
        best, pick = -2.0, None
        if looks and box:
            for f, reg, bx in photos[cam]:
                if not free(bx):
                    continue
                a = look(f, box)
                if a is None:
                    continue
                sc = max(float(np.dot(a, b) / len(a)) for b in looks if len(b) == len(a))
                if sc > best:
                    best, pick = sc, f
        pick = pick or next((f for f, reg, bx in photos[cam] if (ir is None or reg == ir) and free(bx)), None) or \
            next((f for f, reg, bx in photos[cam] if ir is None or reg == ir), None) or \
            next((f for f, _, _ in photos[cam]), None)
        if pick:
            d["foto_scelta"] = 4
            d["foto_somiglianza"] = round(best, 3) if best > -2 else None
            c.execute("UPDATE rilevazioni SET foto=?, dati=? WHERE id=?", (pick, _j(d), r["id"]))
            n += 1
    return n


def undo(c, n: int, chi="utente") -> str:
    a = c.execute("SELECT * FROM audit WHERE n=?", (n,)).fetchone()
    if not a or a["annullata"]:
        raise ValueError(t("operazione inesistente o gia' annullata"))
    prima = json.loads(a["prima"] or "null")
    if a["azione"] == "verifica":
        r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (a["nodo"],)).fetchone()
        if r:
            d = json.loads(r["dati"] or "{}")
            d.pop("verificata", None)
            d.pop("automatica_rifiutata", None)
            if prima.get("assegnata"):
                d["assegnata"] = prima["assegnata"]
            c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), a["nodo"]))
    elif a["azione"] == "etichetta":
        dopo = json.loads(a["dopo"] or "null") or {}
        if dopo.get("gruppo") == "oggetti" and prima.get("gruppo") != "oggetti":
            _mark_forget(c, a["nodo"])          # annullata la classificazione «oggetti»: la memoria della scena dimentica
        c.execute("UPDATE nodi SET gruppo=?, nome=?, specie=?, automatico=? WHERE id=?",
                  (prima["gruppo"], prima["nome"], prima["specie"], prima.get("automatico", 0), a["nodo"]))
    elif a["azione"] == "associa":
        for r in prima["radici"]:
            c.execute("UPDATE nodi SET padre=?, gruppo=?, nome=? WHERE id=?", (r["padre"], r["gruppo"], r["nome"], r["id"]))
        # si toglie solo l'associazione nata da questa operazione: un'identita' che c'era gia' (es. con un nome,
        # rimasta vuota) resta
        if a["nodo"] not in {r["id"] for r in prima["radici"]} and not children(c, a["nodo"]):
            c.execute("DELETE FROM nodi WHERE id=?", (a["nodo"],))
    elif a["azione"] == "stacca":
        if not node(c, prima["padre"]) or not node(c, a["nodo"]):
            raise ValueError(t("l'identità da cui era stata staccata non esiste più: usa «Associa…»"))
        c.execute("UPDATE nodi SET padre=? WHERE id=?", (prima["padre"], a["nodo"]))
        for leaf in leaves(c, a["nodo"]):          # tornata nell'identita': non piu' da classificare
            c.execute("UPDATE rilevazioni SET da_classificare=0 WHERE id=?", (leaf,))
            dl = json.loads(c.execute("SELECT dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone()[0] or "{}")
            if dl.get("in_dataset_prima") and not dl.get("in_dataset"):     # e di nuovo nel dataset dov'era
                _set_dati(c, leaf, in_dataset=dl["in_dataset_prima"], in_dataset_prima=None, fuori_dataset=None)
    elif a["azione"] == "dataset":
        # uscita da un dataset pieno per far posto: rientra (se l'immagine c'e' ancora: il giro la toglie solo dopo
        # DATASET_GRACE_S)
        r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (a["nodo"],)).fetchone()
        if not r or json.loads(r["dati"] or "{}").get("doppione") or not has_image(c, a["nodo"]):
            raise ValueError(t("l'immagine uscita per far posto non c'e' piu': non si puo' rimettere"))
        _set_dati(c, a["nodo"], in_dataset=prima.get("in_dataset") or {"ir": False, "luce": None, "dal": now()},
                  fuori_dataset=None)
        _ds_cache.clear()
    elif a["azione"] == "attributo":
        k, v = next(iter(prima.items()))
        set_attr(c, a["nodo"], k, v, chi=chi)
    else:
        raise ValueError(t("operazione non annullabile: {azione}", azione=a["azione"]))
    c.execute("UPDATE audit SET annullata=1 WHERE n=?", (n,))
    for x in ([r["id"] for r in prima["radici"]] if a["azione"] == "associa" else [a["nodo"]]):
        if node(c, x):
            _requeue(c, x)
    audit(c, chi, "detto", "annulla", a["nodo"], {"operazione": n}, None)
    return a["nodo"]


def node_view(c, nid: str) -> dict:
    n = node(c, nid)
    if not n:
        return {}
    out = dict(n)
    out["radice"] = root_of(c, nid)
    out["figli"] = [x["id"] for x in children(c, nid)]
    out["rilevazioni"] = []
    for leaf in leaves(c, nid):
        r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
        if r:
            d = dict(r)
            for k in ("riquadro", "percorso", "ritagli", "presenze", "comportamenti", "dati"):
                d[k] = json.loads(d[k]) if d[k] else None
            d["percorso"] = None
            out["rilevazioni"].append(d)
    out["audit"] = [dict(a) for a in c.execute("SELECT * FROM audit WHERE nodo=? ORDER BY n DESC LIMIT 50", (nid,))]
    return out


def stats(c) -> dict:
    q = lambda s, *a: c.execute(s, a).fetchone()[0]  # noqa: E731
    by = {}
    for r in c.execute("""SELECT n.specie, n.gruppo, COUNT(*) k FROM nodi n WHERE n.padre IS NULL GROUP BY 1, 2"""):
        by.setdefault(r["specie"], {})[r["gruppo"] or "da classificare"] = r["k"]
    return {"rilevazioni": q("SELECT COUNT(*) FROM rilevazioni"), "associazioni": q("SELECT COUNT(*) FROM nodi WHERE tipo='associazione'"),
            "radici": q("SELECT COUNT(*) FROM nodi WHERE padre IS NULL"),
            "da_classificare": q("SELECT COUNT(*) FROM rilevazioni WHERE da_classificare=1"), "radici_per_specie": by}



# --------------------------------------------------------------------------- riconoscimento e assegnazione (fase 2)
_npz_cache: dict = {}


def _load_npz(path: str) -> dict | None:
    """Impronta da file (con cache per data di modifica): chiavi come nel file, «ir» e «statura» come scalari."""
    import numpy as np
    try:
        m = os.path.getmtime(path)
    except OSError:
        return None
    hit = _npz_cache.get(path)
    if hit and hit[0] == m:
        return hit[1]
    try:
        with np.load(path) as z:
            out = {}
            for k in z.files:
                v = z[k]
                if k == "ir":
                    out[k] = bool(v[0])
                elif k == "statura":
                    out[k] = float(v[0])
                elif v.dtype.kind == "f":
                    out[k] = v.astype(np.float32)
                else:
                    out[k] = v
    except Exception:
        return None
    _npz_cache[path] = (m, out)
    return out


_mean_cache: dict = {}


def _means(path: str, p: dict):
    """Vettori medi normalizzati dell'impronta (come fisionomia.similarity), calcolati una volta per file."""
    import fisionomia
    key = (path, _npz_cache.get(path, (None,))[0])
    hit = _mean_cache.get(key)
    if hit is None:
        hit = (fisionomia._mean(p["clip"]), fisionomia._mean(p["osnet"]))
        if len(_mean_cache) > 20000:
            _mean_cache.clear()
        _mean_cache[key] = hit
    return hit


def _prob(a: dict, b: dict, same_day: bool) -> float:
    """fisionomia.probability(fisionomia.similarity(...)) con i vettori medi gia' calcolati: stessi valori (stesso
    arrotondamento a 3 decimali dell'aspetto, l'unica parte che conta per la probabilita'), senza rifare le medie."""
    import fisionomia
    s = {"clip": round(float(a["mc"] @ b["mc"]), 3), "osnet": round(float(a["mo"] @ b["mo"]), 3)}
    try:
        return fisionomia.probability(s, same_day)
    except KeyError:
        return fisionomia.probability(fisionomia.similarity(a["p"], b["p"]), same_day)


PERSON_MAX = 40          # tetto unico: 40 immagini per dataset (persone comprese, in tutto: non per regime di luce)


def person_dataset(items: list) -> set:
    """Immagini nel dataset di una persona: quelle segnate `in_dataset` (regola unica, _settle_persons). `items`:
    voci di _person_items della stessa identita'."""
    return {i["id"] for i in items if i.get("membro")}


def _persons_settled(c) -> bool:
    return bool(c.execute("SELECT 1 FROM attributi WHERE id='_sistema' AND chiave='dataset_unico_persone'").fetchone())


def _settle_persons(cfg, c) -> int:
    """REGOLA UNICA anche per le persone (11/12, l'autore: «unica per tutti»): stesso procedimento di veicoli, animali e
    oggetti (object_dataset), con la somiglianza del corpo (_prob) al posto dell'aspetto:
     - messa dall'utente: entra sempre, finche' il dataset non e' pieno; messa dal sistema: solo se serve (ne ha
       ancora poche, o porta un aspetto nuovo: probabilita' < NOVELTY con tutte quelle dello stesso regime di luce);
     - a dataset pieno (PERSON_MAX in tutto) entra solo se e' meno ridondante della piu' ridondante gia' dentro, che
       esce; la ridondanza si misura nello stesso regime (l'unica di un regime non esce mai); un'immagine del
       sistema non fa mai uscire una messa dall'utente;
     - chi esce o non entra viene segnato (`fuori_dataset`): il passaggio resta, l'anteprima si toglie dopo l'attesa.
    PRIMA VOLTA: cio' che c'e' gia' resta. Dentro tutte le impronte che la regola di prima teneva attive (anche di
    passaggi senza piu' immagine: il riconoscimento e il silenzio delle persone note non cambiano da un giorno
    all'altro) e ogni immagine ancora visibile, anche oltre il tetto."""
    import fisionomia as F
    by_root: dict = {}
    for it in _person_items(cfg, c):
        if it["gruppo"] and it["fidata"]:
            for k_ in ("membro", "fuori", "auto"):
                it.setdefault(k_, False)
            by_root.setdefault(it["root"], []).append(it)
    n = 0
    if not _persons_settled(c):
        # anche gli eventi che la galleria del silenzio usava fin qui (scelti per evento, non per immagine: provato
        # su una copia dell'archivio dell'autore, senza questo 31 eventi su 183 ne sarebbero usciti il primo giorno)
        try:
            F._known["t"] = 0
            old_ev = {x[0] for x in F.known_gallery(cfg, max_age=0)}
            F._known["t"] = 0
        except Exception as e:
            # senza sapere quali eventi la galleria usava non si passa alla regola nuova (ne uscirebbero per
            # sempre): si riprova al giro dopo, intanto vale la regola di prima
            log.warning("elementi: galleria delle persone note non letta, passaggio alla regola unica rimandato: %s", e)
            return 0
        for root, xs in by_root.items():
            old = _person_dataset_v1(xs)
            for it in xs:
                if not it["membro"] and not it["fuori"] and (it["id"] in old or it.get("evento") in old_ev
                                                             or has_image(c, it["id"])):
                    _set_dati(c, it["id"], in_dataset={"ir": it["ir"], "luce": None, "dal": now(), "da_prima": True})
                    it["membro"] = True
                    n += 1
                elif not it["membro"] and not it["fuori"]:
                    _set_dati(c, it["id"], fuori_dataset={"quando": now(), "motivo": "da prima", "persona": True})
                    it["fuori"] = True
                    n += 1
        c.execute("INSERT OR REPLACE INTO attributi VALUES ('_sistema','dataset_unico_persone',?)", (now(),))
    for root, xs in by_root.items():
        todo = sorted((i for i in xs if not i["membro"] and not i["fuori"]), key=lambda i: (i["inizio"] or "", i["id"]))
        if not todo:
            continue
        kept = [i for i in xs if i["membro"]]

        def sim(a, b) -> float:
            return _prob(a, b, a["day"] == b["day"]) if a["ir"] == b["ir"] else 0.0

        for it in todo:
            user = not it["auto"]
            best = max((sim(it, k) for k in kept), default=-1.0)
            novel = user or len(kept) < F.MIN_ACTIVE or best < F.NOVELTY
            entered = False
            if novel and len(kept) < PERSON_MAX:
                entered = True
            elif novel:
                def red(k):
                    return max((sim(k, o) for o in kept if o is not k), default=0.0)
                cand = [k for k in kept if user or k["auto"]]
                worst = max(cand, key=red) if cand else None
                if worst is not None and max(best, 0.0) < red(worst):
                    kept.remove(worst)
                    _last_audit.append(audit(c, "sistema", "registrato", "dataset", worst["id"],
                                             {"in_dataset": members_of(c, worst["id"])}, {"motivo": "uscita"}))
                    _set_dati(c, worst["id"], in_dataset=None, fuori_dataset={"quando": now(), "motivo": "uscita", "persona": True})
                    worst["membro"] = False
                    entered = True
                elif user:
                    _last_rejected.add(it["id"])
            if entered:
                kept.append(it)
                it["membro"] = True
                _set_dati(c, it["id"], in_dataset={"ir": it["ir"], "luce": None, "dal": now()})
            else:
                _set_dati(c, it["id"], fuori_dataset={"quando": now(), "persona": True,
                                                      "motivo": "rifiutata" if it["id"] in _last_rejected else "non serve"})
            n += 1
    if n:
        _ds_cache.clear()
    return n


def _person_dataset_v1(items: list) -> set:
    """(regola di PRIMA dell'11/12, usata solo per il passaggio alla regola unica e finche' non e' avvenuto)
    Immagini di una persona che entrano nel suo dataset (1/12, l'autore): come fisionomia.curate, per regime di luce e
    in ordine di tempo; un passaggio entra se la persona ne ha ancora poche (MIN_ACTIVE) o se porta un aspetto nuovo
    (probabilita' < NOVELTY con tutte quelle gia' dentro: vestiti, luce, posa, telecamera), al massimo PER_DAY al giorno
    e MAX_ACTIVE per regime (oltre, esce la piu' vecchia). `items`: voci di _person_items della stessa identita'."""
    import fisionomia as F
    keep = set()
    for ir in (False, True):
        act, per_day = [], {}
        for it in sorted((i for i in items if i["ir"] == ir), key=lambda i: (i["inizio"] or "", i["id"])):
            best = max((_prob(it, a, a["day"] == it["day"]) for a in act), default=0.0)
            if (len(act) < F.MIN_ACTIVE or best < F.NOVELTY) and per_day.get(it["day"], 0) < F.PER_DAY:
                if len(act) >= F.MAX_ACTIVE:
                    act.pop(0)
                act.append(it)
                per_day[it["day"]] = per_day.get(it["day"], 0) + 1
        keep |= {a["id"] for a in act}
    return keep


_ds_cache: dict = {}


def dataset_ids(cfg, c) -> set:
    """Rilevazioni di persone e veicoli che stanno nel dataset della loro identita' (person_dataset / object_dataset).
    Ricalcolato solo quando cambiano impronte o classificazioni (audit)."""
    sig = (c.execute("SELECT COUNT(*), MAX(rowid) FROM impronte").fetchone()[:],
           c.execute("SELECT MAX(n) FROM audit").fetchone()[0])
    if _ds_cache.get("sig") == sig:
        return _ds_cache["ids"]
    ids = set()
    by_root: dict = {}
    for it in _person_items(cfg, c):
        if it["gruppo"] and it["fidata"]:          # classificate da te o messe dal sistema in un'identita' classificata
            by_root.setdefault(it["root"], []).append(it)
    settled = _persons_settled(c)
    for xs in by_root.values():
        if not settled:
            ids |= _person_dataset_v1(xs)
            continue
        # regola unica: tiene l'anteprima chi e' nel dataset, chi non e' ancora stato valutato e chi e' appena
        # stato segnato fuori (per il tempo in cui «Annulla» puo' farlo rientrare)
        for i in xs:
            age = _out_for({"fuori_dataset": i.get("fuori")}) if i.get("fuori") else None
            if i.get("membro") or (not i.get("fuori")) or (age is not None and age < DATASET_GRACE_S):
                ids.add(i["id"])
    # immagini scelte come anteprima: la loro miniatura resta anche fuori dal dataset
    ids |= {v for (v,) in c.execute("SELECT valore FROM attributi WHERE chiave='ritratto'")}
    for (rid,) in c.execute("SELECT id FROM nodi WHERE padre IS NULL AND specie='veicolo' AND gruppo IS NOT NULL"):
        try:
            lv = set(leaves(c, rid))
            if len(lv) > 1:
                od = object_dataset(c, rid)
                # (11/12) le immagini che NON si possono valutare (foto gia' ruotata: niente luce della zona) non
                # sono doppioni: restano con la loro miniatura. Prima, unendo due veicoli dopo la rotazione, nessuna
                # era valutabile, il dataset usciva vuoto e le miniature venivano cancellate tutte tranne l'anteprima
                ids |= set(od["immagini"]) | (lv - set(od["valutate"]))
            else:
                ids |= lv
        except Exception as e:
            log.warning("elementi: dataset del veicolo %s: %s", rid, e)
    _ds_cache.update(sig=sig, ids=ids)
    return ids


def _has_source(r) -> bool:
    """La rilevazione ha ancora un file (foto, filmato, ritagli) da cui fare la miniatura?"""
    return any(f and Path(f).exists() for f in [r["foto"], r["video"]] + (json.loads(r["ritagli"] or "null") or []))


def portrait_anchors(cfg, c, ds: set) -> set:
    """Un'immagine per OGNI persona e veicolo classificati, anche fuori dal dataset (10/12, l'autore: anteprime sparite
    in Analisi forense › Persone). La miniatura si teneva solo per le immagini del dataset: un'identita' senza nessuna
    immagine nel dataset (senza impronta del corpo, figura di una scena con piu' persone, presenza dell'indagine,
    veicolo con una sola forma utile…) restava senza anteprima appena la foto dell'evento ruotava. Per ogni identita'
    che non ha nel dataset un'immagine con la miniatura o ancora rifacibile si tiene quella che fa da anteprima: la
    scelta dell'utente e' gia' nel dataset; qui la migliore del sistema, prima quelle che hanno gia' la miniatura
    (cosi' resta sempre la stessa). Una sola per identita': il resto segue la regola del dataset."""
    out = set()
    for n in c.execute("""SELECT id FROM nodi WHERE padre IS NULL AND specie IN ('persona', 'veicolo')
                          AND gruppo IS NOT NULL AND gruppo NOT IN ('oggetti', 'animali', ?)""", (NOISE,)):
        best = None
        covered = False
        for leaf in leaves(c, n["id"]):
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
            if not r:
                continue
            d = json.loads(r["dati"] or "{}")
            if d.get("sostituita_da"):
                continue
            th = bool(d.get("miniatura")) and Path(d["miniatura"]).exists()
            src = _has_source(r)
            if not (th or (src and not d.get("miniatura_mancante"))):
                continue
            if leaf in ds:
                covered = True
                break
            v = _portrait_view(c, r)
            k = (th, v[0] if v else (), r["inizio"] or "")
            if best is None or k > best[0]:
                best = (k, leaf)
        if not covered and best:
            out.add(best[1])
    return out


def _person_items(cfg, c) -> list[dict]:
    """Rilevazioni di persone con impronta del corpo: radice, giorno, regime, una figura."""
    out = []
    for r in c.execute("""SELECT i.rilevazione, i.file, r.evento, r.inizio, r.infrarosso, r.dati, r.camera FROM impronte i
                          JOIN rilevazioni r ON r.id=i.rilevazione WHERE i.tipo='corpo'"""):
        root = node(c, root_of(c, r["rilevazione"]))
        if root["gruppo"] in ("oggetti", "animali", NOISE):
            continue
        dd = json.loads(r["dati"] or "{}")
        if dd.get("sostituita_da"):
            continue                          # evento intero sostituito dalle sue figure: non conta due volte
        p = _load_npz(r["file"])
        if p and ("clip" not in p or "osnet" not in p):
            p = None
        if p:
            d = json.loads(r["dati"] or "{}")
            mc, mo = _means(r["file"], p)
            out.append({"id": r["rilevazione"], "root": root["id"], "gruppo": root["gruppo"], "nome": root["nome"],
                        "day": (r["inizio"] or "")[:10], "ir": bool(r["infrarosso"]), "p": p, "mc": mc, "mo": mo,
                        "camera": r["camera"], "inizio": r["inizio"], "evento": r["evento"],
                        "file": r["file"],
                        # regola unica dei dataset (_settle_persons): dentro / segnata fuori / messa dal sistema
                        "membro": isinstance(d.get("in_dataset"), dict), "fuori": d.get("fuori_dataset"),
                        "auto": d.get("assegnata") == "sistema",
                        # una figura dichiarata; le figure separate (altro ritaglio, non tarate) solo proposte
                        "una": d.get("figure_max") == 1 and not d.get("figura"),
                        # 10/12 (l'autore): UNA regola per persone, veicoli, animali e oggetti. Cio' che il sistema
                        # ha messo da solo in un'identita' classificata vale come cio' che ha classificato l'utente
                        # (lo ha fatto perche' molto sicuro): entra nel dataset e nel riconoscimento. L'utente, se
                        # vuole, la toglie («E' un altro…»): staccata, non conta piu'
                        "fidata": bool(root["gruppo"]),
                        # classificata proprio dall'utente: serve solo alla MISURA dell'automatica (autonomia.py),
                        # che non deve giudicare il sistema con le sue stesse assegnazioni
                        "da_utente": bool(root["gruppo"]) and not root["automatico"] and d.get("assegnata") != "sistema"
                                     and not node(c, r["rilevazione"])["automatico"]})
    return out


def candidates(cfg, c, rid: str, items: list | None = None, top: int = 3) -> list[dict]:
    """Identita' (radici classificate) piu' simili alla rilevazione: probabilita' del passaggio piu' simile, sostegno
    (passaggi della stessa identita' con p >= 0,8), stesso giorno, automatica secondo SOGLIE."""
    import fisionomia
    items = items if items is not None else _person_items(cfg, c)
    me = next((i for i in items if i["id"] == rid), None)
    if me is None:
        return []
    myroot = root_of(c, rid)
    by: dict[str, dict] = {}
    for o in items:
        if o["id"] == rid or o["root"] == myroot or not o["gruppo"] or o["ir"] != me["ir"]:
            continue
        if me.get("evento") and o.get("evento") == me["evento"]:
            continue              # figure della stessa scena: persone diverse per costruzione (30/11)
        same = o["day"] == me["day"]
        pr = _prob(me, o, same)
        b = by.setdefault(o["root"], {"radice": o["root"], "gruppo": o["gruppo"], "nome": o["nome"], "p": 0.0,
                                      "sostegno": 0, "p_auto": 0.0, "sostegno_giorno": 0, "_auto": []})
        if pr >= 0.8:
            b["sostegno"] += 1
        b["p"] = max(b["p"], round(pr, 4))
        # automatica (taratura del 25/11): stesso giorno, solo passaggi con una figura classificati dall'utente
        if same and o["una"] and o["fidata"]:
            b["_auto"].append(pr)
            b["p_auto"] = round(top_mean(b["_auto"]), 4)      # (11/12) media delle 3 piu' simili, non la sola migliore
            b["sostegno_giorno"] += pr >= 0.8
    # mai un'identita' di cui non resta nessuna immagine: l'utente non potrebbe giudicare la proposta (10/12)
    out = [b for b in sorted((b for b in by.values() if b["p"] >= SOGLIE["proposta"]), key=lambda b: -b["p"])
           if has_image(c, b["radice"])][:top]
    for b in by.values():
        b.pop("_auto", None)
    for b in out:
        # soglia del nome (0,95) solo per le identita' CON un nome (misurata su quelle); le identita' senza nome e il solo
        # gruppo restano a 0,98 (30/11)
        th, sup = SOGLIE["persona_nome"] if b["nome"] else SOGLIE["persona_gruppo"]
        # (30/11: tolta la condizione «p_auto >= p»: p e p_auto sono della STESSA identita', quindi un passaggio un po'
        # piu' simile di un altro giorno non e' un motivo per non decidere; la misura 0,95 -> 1 errore su 44 e' senza)
        b["automatica"] = bool(b["p_auto"] >= th and b["sostegno_giorno"] >= sup
                               and (me["una"] or not SOGLIE["solo_una_figura"]))
    # automatica solo se la seconda identita' non e' quasi alla pari
    if len(out) > 1 and out[0]["automatica"] and out[1]["p"] >= out[0]["p"] - 0.02:
        out[0]["automatica"] = False
    for b in out[1:]:
        b["automatica"] = False
    # catena (11/12): scheda nettamente staccata da tutte le altre, anche fra giorni diversi e per le figure di scena
    ch = person_chain(me, [o for o in items if o["root"] != myroot])
    if out and ch and ch["automatica"] and ch["radice"] == out[0]["radice"]:
        out[0]["automatica"] = True
        out[0]["catena"] = round(ch["z"], 2)
    return out


def _group_props(d: dict) -> list[dict]:
    """Proposta di solo gruppo: «Animale» per gli eventi «non persona» in movimento con voti «animale», «Oggetto
    fermo» per le figure mai spostate (25/11)."""
    ex = d.get("esame") or {}
    out = []
    for prop in (ex.get("proposta"), ex.get("alternativa")):
        if prop == "animali":
            out.append({"radice": "gruppo:animali", "gruppo": "animali", "nome": "Animale", "p": 0.9, "sostegno": 0,
                        "automatica": False})
        elif prop == "oggetti":
            out.append({"radice": "gruppo:oggetti", "gruppo": "oggetti", "nome": "Oggetto fermo", "p": 0.9,
                        "sostegno": 0, "automatica": False})
    if d.get("animale_simile") and not any(x["radice"] == "gruppo:animali" for x in out):
        # presenza dell'indagine che somiglia a un animale classificato (26/11, l'autore): proposta da confermare
        out.append({"radice": "gruppo:animali", "gruppo": "animali", "nome": "Animale", "p": float(d["animale_simile"]),
                    "sostegno": 0, "automatica": False})
    if not ex and d.get("oggetto_fisso") and not d.get("spostato"):
        out.append({"radice": "gruppo:oggetti", "gruppo": "oggetti", "nome": "Oggetto fermo", "p": 0.9, "sostegno": 0,
                    "automatica": False})
    return out


def _user_splits(c) -> tuple[set, list]:
    """Correzioni dell'utente che il sistema non rifa' da solo (26/11): immagini staccate a mano da un'identita'
    (coppie rilevazione, radice attuale dell'identita' di allora) e gruppi di radici di un'associazione annullata
    dall'utente (radici attuali: due o piu')."""
    det = set()
    by_par: dict[str, set] = {}
    for a in c.execute("SELECT nodo, prima FROM audit WHERE azione='stacca' AND chi='utente' AND annullata=0").fetchall():
        try:
            par = (json.loads(a["prima"] or "{}") or {}).get("padre")
        except Exception:
            par = None
        if par:
            det.add((a["nodo"], root_of(c, par)))
            by_par.setdefault(par, set()).add(a["nodo"])
    ops = set()
    for a in c.execute("SELECT prima FROM audit WHERE azione='annulla' AND chi='utente'").fetchall():
        try:
            ops.add(int((json.loads(a["prima"] or "{}") or {}).get("operazione")))
        except Exception:
            pass
    undone = []
    for a in c.execute("SELECT n, prima FROM audit WHERE azione='associa' AND annullata=1").fetchall():
        if a["n"] not in ops:
            continue
        try:
            ids = [x["id"] for x in (json.loads(a["prima"] or "{}") or {}).get("radici") or []]
        except Exception:
            ids = []
        g = {root_of(c, x) for x in ids}
        if len(g) > 1:
            undone.append(g)
    # tutte le immagini staccate a mano da un'associazione, che e' stata tolta perche' vuota: restano separate anche
    # fra loro (le coppie con l'associazione non bastano piu', non esiste piu')
    for par, nodes in by_par.items():
        if len(nodes) < 2 or node(c, par) is not None:
            continue
        g = {root_of(c, x) for x in nodes if node(c, x) is not None}
        if len(g) > 1:
            undone.append(g)
    return det, undone


def _kept_apart(splits, a: str, ra: str, rb: str) -> bool:
    """La rilevazione `a` (radice `ra`) non va unita in automatico alla radice `rb`: l'utente l'aveva staccata da li',
    o aveva annullato un'associazione fra le due."""
    det, undone = splits
    return (a, rb) in det or (ra, rb) in det or any(ra in g and rb in g for g in undone)


def _apart_groups(splits, members_a: set, members_b: set) -> bool:
    """Due gruppi di radici (accorpamenti) che l'utente ha separato annullando un'associazione."""
    return any(g & members_a and g & members_b for g in splits[1])


# UN SOLO TENTATIVO AUTOMATICO (11/12, l'autore). Il sistema classifica da solo in due casi soltanto: quando la
# rilevazione arriva da un evento (il primo giro in cui si puo' confrontare: c'e' la sua impronta) e quando l'utente
# preme «Classifica in automatico» in «Da classificare». Mai a ripetizione: cio' che e' rimasto da classificare e'
# rimasto li' perche' il sistema non c'e' riuscito, e cio' che e' gia' classificato non si riunisce da solo.
# `auto_provate` = rilevazioni per cui il tentativo e' gia' stato fatto. Le proposte («Somiglia a») si aggiornano sempre.
def _auto_ready(c):
    """Alla prima volta con questa regola tutto cio' che c'e' gia' conta come provato (niente ondata di unioni)."""
    if c.execute("SELECT 1 FROM attributi WHERE id='_sistema' AND chiave='un_tentativo'").fetchone():
        return
    own = not c.in_transaction
    if own:
        c.execute("BEGIN IMMEDIATE")
    c.execute("INSERT OR IGNORE INTO auto_provate SELECT id, ? FROM rilevazioni", (now(),))
    c.execute("INSERT OR REPLACE INTO attributi VALUES ('_sistema','un_tentativo',?)", (now(),))
    if own:
        c.execute("COMMIT")


def auto_tried(c, rid: str) -> bool:
    return c.execute("SELECT 1 FROM auto_provate WHERE id=?", (rid,)).fetchone() is not None


def mark_tried(c, rid: str):
    c.execute("INSERT OR IGNORE INTO auto_provate VALUES (?,?)", (rid, now()))


def assign(cfg, c, rid: str, items=None, apply=True, splits=None) -> dict | None:
    """Assegnazione automatica di una rilevazione non classificata (persona): con nome -> diventa figlia
    dell'identita'; solo gruppo -> gruppo sulla rilevazione (annullabile). Senza soglia: proposta salvata."""
    if node(c, root_of(c, rid))["gruppo"]:
        return None
    cs = candidates(cfg, c, rid, items)
    splits = splits if splits is not None else _user_splits(c)
    myroot = root_of(c, rid)
    for b in cs:             # correzione dell'utente: resta una proposta
        if b.get("automatica") and _kept_apart(splits, rid, myroot, b["radice"]):
            b["automatica"] = False
    r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    d = json.loads(r["dati"] or "{}")
    props = [{k: b[k] for k in ("radice", "gruppo", "nome", "p", "sostegno", "automatica")} for b in cs]
    props = _group_props(d) + props
    changed = props != d.get("proposte")
    if apply and changed:     # scritto solo se cambia (il silenzio rilegge l'archivio quando cambia)
        d["proposte"] = props
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), rid))
    d["proposte"] = props
    tried = auto_tried(c, rid)
    if not tried:
        changed = True            # il tentativo e' questo (la rilevazione ha l'impronta: e' fra gli elementi)
        if apply:
            mark_tried(c, rid)
    if not cs or not cs[0]["automatica"] or d.get("automatica_rifiutata") or tried:
        # (30/11) un'assegnazione automatica giudicata sbagliata dall'utente non si rifa' da sola: resta proposta
        return {"rilevazione": rid, "esito": "proposta" if cs else "nessuna", "proposte": d["proposte"],
                "cambiate": changed}
    b = cs[0]
    if apply:
        d["assegnata"] = "sistema"
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), rid))
        if is_identity(node(c, b["radice"])):
            tgt = b["radice"]
            if node(c, tgt)["tipo"] != "associazione":
                tgt = associate(c, [tgt], chi="sistema")
            associate(c, [rid, tgt], chi="sistema", automatico=True)
        else:
            set_label(c, rid, b["gruppo"], chi="sistema", automatico=True)
    return {"rilevazione": rid, "esito": "automatica", "a": b, "cambiate": True}


# --------------------------------------------------------------------------- animali e veicoli: aspetto e targa
ASPECT_PROPOSAL = {"animale": 0.6, "veicolo": 0.72}
# CONFRONTO CON UN DATASET (11/12, regola unica per persone, veicoli e animali; cambiano solo le misure): il campione
# si confronta con TUTTE le immagini confrontabili dell'elemento (stesso regime colori/infrarosso) e il punteggio e'
# la MEDIA DELLE TOP_K PIU' SIMILI. Misurato l'11/12 su 496 passaggi di persone: persona giusta prima 427 volte, contro
# 422 col solo massimo (fragile: basta un'immagine sbagliata) e 303 con la media di tutto il dataset (penalizza i
# dataset ricchi: un passaggio di notte contro un dataset quasi tutto di giorno). Si assegna da soli solo se il
# migliore supera la soglia E stacca il secondo di AUTO_MARGIN (Guenther et al. 2017: la sola soglia non basta).
TOP_K = 3
AUTO_MARGIN = {"veicolo": 0.05, "animale": 0.05}
ANIMAL_AUTO_ON = True       # (11/12, decisione dell'autore) gli animali si assegnano da soli a 0,75
# Oggetti riconosciuti per aspetto come gli animali (11/12, l'autore: regola unica). Misurato lo stesso giorno su una
# copia del suo archivio (361 immagini di oggetti con impronta): stesso oggetto mediana 0,85 (78% >= 0,75), oggetti
# diversi 0,9% >= 0,75 (molti sono lo stesso oggetto classificato due volte), oggetto contro animale 0,1%, persona
# contro oggetto mai sopra 0,67 (solo 5 persone con impronta d'aspetto: campione piccolo)
OBJECT_AUTO_ON = True
ANIMAL_AUTO = 0.75        # come la soglia con cui gli animali classificati fanno scartare un evento (ANIMAL_SAME)


# CATENA DI CONTROLLI (11/12, passo 1 del piano sul riconoscimento; tetto scelto dall'autore: 1 errore su 100).
# Misurata sul banco (verita' = sole classificazioni dell'utente, ogni immagine contro cio' che era classificato prima
# di lei, e ogni scheda tolta a turno per simulare gli sconosciuti). Il punteggio della scheda migliore si confronta
# con le COHORT_N immagini piu' simili delle ALTRE schede: z = quante deviazioni sopra. Un punteggio alto in assoluto
# ma non staccato dalle altre schede non basta. Con meno di COHORT_MIN immagini di altre schede non si calcola.
#   persone: regola di prima (27 giuste su 508, 0 errori) + catena z >= 6 su tutti i giorni e anche per le figure di
#            scena = 74 giuste, 0 errori, 0 sconosciuti assegnati su 528 (a z >= 5: 121, ma il primo errore e' a 4,95)
#   animali: 0,75 + margine 0,08 + z >= 2 = 26 giuste, 0 errori, 0 su 196 (prima 36 giuste, 2 + 1 errori, 17 su 196)
#   oggetti: vedi OBJECT_CHAIN; veicoli: troppo pochi per misurare, regola di prima
COHORT_N, COHORT_MIN, COHORT_STD_MIN = 20, 5, 0.02
PERSON_CHAIN = {"punteggio": 0.55, "z": 6.0}
ANIMAL_CHAIN = {"margine": 0.08, "z": 2.0}
# oggetti (misurati dopo aver riunito le schede doppie: 300 immagini, 67 schede): prima 161 giuste, 1 + 5 errori, 20 su
# 300 a scheda tolta; con margine 0,12 e z >= 2: 141 giuste, 1 + 3 errori, 5 su 300
OBJECT_CHAIN = {"margine": 0.12, "z": 2.0}


def cohort_z(best: float, altri) -> float | None:
    """Distacco del punteggio migliore dalle immagini piu' simili delle altre schede (None: troppo poche)."""
    xs = sorted((float(x) for x in altri if x is not None), reverse=True)[:COHORT_N]
    if len(xs) < COHORT_MIN:
        return None
    m = sum(xs) / len(xs)
    sd = (sum((x - m) ** 2 for x in xs) / len(xs)) ** 0.5
    return (best - m) / max(sd, COHORT_STD_MIN)


def person_chain(me: dict, gal: list, fid: str = "fidata") -> dict | None:
    """Scheda piu' simile a `me` per la catena delle persone: media delle TOP_K somiglianze grezze (i due modelli,
    tutti i giorni, stesso regime di luce, mai la stessa scena) e distacco dalle altre schede."""
    by: dict[str, list] = {}
    for o in gal:
        if o["id"] == me["id"] or not o["gruppo"] or not o[fid] or o["ir"] != me["ir"]:
            continue
        if me.get("evento") and o.get("evento") == me["evento"]:
            continue
        by.setdefault(o["root"], []).append(
            (round(float(me["mc"] @ o["mc"]), 3) + round(float(me["mo"] @ o["mo"]), 3)) / 2)
    if not by:
        return None
    best = max(by, key=lambda k: top_mean(by[k]))
    s1 = top_mean(by[best])
    z = cohort_z(s1, [x for k, v in by.items() if k != best for x in v])
    return {"radice": best, "punteggio": s1, "z": z,
            "automatica": bool(z is not None and z >= PERSON_CHAIN["z"] and s1 >= PERSON_CHAIN["punteggio"])}


def top_mean(xs) -> float:
    """Media delle TOP_K somiglianze piu' alte (di quelle che ci sono, se sono meno)."""
    xs = sorted((float(x) for x in xs if x is not None), reverse=True)[:TOP_K]
    return sum(xs) / len(xs) if xs else 0.0


def _plate_close(a: str | None, b: str | None) -> bool:
    """Stessa regola dei veicoli noti: targhe di almeno 5 caratteri, al massimo un carattere diverso."""
    import veicoli
    pa, pb = veicoli.norm_plate(a), veicoli.norm_plate(b)
    return len(pa) >= 5 and len(pb) >= 5 and veicoli.plate_distance(pa, pb) <= 1


_gallery_cache: dict = {}


def animal_gallery(cfg, oggetti: bool = False) -> list[dict]:
    """Impronte d'aspetto degli animali CLASSIFICATI DALL'UTENTE (radice nel gruppo «animali», non assegnata dal
    sistema): con queste il servizio scarta gli eventi «non persona» dello stesso animale (25/11, scarto degli eventi).
    Rilette quando cambia l'archivio (al massimo ogni 60 s)."""
    try:
        m = max(os.path.getmtime(p) for p in (db_path(cfg), Path(str(db_path(cfg)) + "-wal")) if p.exists())
    except (OSError, ValueError):
        return []
    # `oggetti` (11/12, l'autore: «come gli animali»): anche gli oggetti classificati, riconosciuti per aspetto, fanno
    # scartare l'evento «non persona» (cosi' un oggetto che si muove non apre piu' eventi). Solo per lo scarto degli
    # eventi nel programma: le presenze dell'indagine restano come prima (solo animali)
    groups = ("animali", "oggetti") if oggetti else ("animali",)
    ck = "go" if oggetti else "g"
    hit = _gallery_cache.get(ck)
    if hit and (hit[0] == m or time.time() - hit[2] < 60):
        return hit[1]
    out = []
    try:
        c = connect(cfg)
        for r in c.execute("""SELECT i.rilevazione, i.file, r.dati, r.evento FROM impronte i
                              JOIN rilevazioni r ON r.id=i.rilevazione WHERE i.tipo='aspetto'""").fetchall():
            root = node(c, root_of(c, r["rilevazione"]))
            d = json.loads(r["dati"] or "{}")
            if root["gruppo"] not in groups:      # anche quelli messi dal sistema (10/12: una regola per tutti)
                continue
            p = _load_npz(r["file"])
            if p and "forma" in p:
                out.append({"id": r["rilevazione"], "radice": root["id"], "nome": root["nome"], "evento": r["evento"],
                            "p": p, "gruppo": root["gruppo"]})
    except Exception as e:
        log.warning("elementi: galleria degli animali non letta: %s", e)
        return hit[1] if hit else []
    _gallery_cache[ck] = (m, out, time.time())
    return out


def _aspect_items(cfg, c, specie: str) -> list[dict]:
    """Rilevazioni di animali (impronta «aspetto») o veicoli (impronte dei veicoli per evento)."""
    import veicoli
    out = []
    kind = "aspetto" if specie == "animale" else "veicolo"
    for r in c.execute("""SELECT i.rilevazione, i.file, i.chiave AS vid, r.evento, r.inizio, r.dati FROM impronte i
                          JOIN rilevazioni r ON r.id=i.rilevazione WHERE i.tipo=?""", (kind,)):
        root = node(c, root_of(c, r["rilevazione"]))
        if kind == "aspetto":
            p = _load_npz(r["file"])
        else:
            p = veicoli.load_prints(cfg, r["evento"]).get(r["vid"])
        if not p or "forma" not in p:
            continue
        d = json.loads(r["dati"] or "{}")
        out.append({"id": r["rilevazione"], "root": root["id"], "gruppo": root["gruppo"], "nome": root["nome"],
                    "p": p, "targa": d.get("targa"), "day": (r["inizio"] or "")[:10],
                    "fidata": bool(root["gruppo"])})       # come le persone: vale anche cio' che ha messo il sistema
    return out


def aspect_candidates(cfg, c, rid: str, items: list, specie: str, top: int = 3) -> list[dict]:
    """Proposte per aspetto (forma + colore, mai automatiche) e, per i veicoli, per targa (automatica se l'identita'
    con la stessa targa e' stata classificata dall'utente)."""
    import veicoli
    me = next((i for i in items if i["id"] == rid), None)
    if me is None:
        return []
    myroot = root_of(c, rid)
    by: dict[str, dict] = {}
    for o in items:
        if o["id"] == rid or o["root"] == myroot or not o["gruppo"] or o["gruppo"] == NOISE:
            continue                       # (un disturbo non ha identita': non si propone ne' si unisce, 30/11)
        raw = veicoli.aspect_similarity(me["p"], o["p"])
        s = raw or 0.0
        # stessa targa vale solo con la macchina simile (26/11): confrontabili e diverse -> la targa non basta
        plate = specie == "veicolo" and _plate_close(me.get("targa"), o.get("targa")) \
            and (raw is None or raw >= veicoli.PLATE_SAME_LOOK)
        b = by.setdefault(o["root"], {"radice": o["root"], "gruppo": o["gruppo"], "nome": o["nome"], "p": 0.0,
                                      "sostegno": 0, "automatica": False, "targa": False, "conflitto": False,
                                      "_s": [], "_fidata": False, "_tutte": []})
        if raw is not None:
            b["_s"].append(raw)
            b["_tutte"].append(raw)
        b["_fidata"] = b["_fidata"] or bool(o["fidata"])
        if specie == "veicolo" and me.get("targa") and o.get("targa") and not plate:
            b["conflitto"] = True          # targhe lette e diverse: mai lo stesso veicolo
        b["sostegno"] += s >= ASPECT_PROPOSAL[specie]
        if plate:
            b["targa"] = True
            b["automatica"] = b["automatica"] or o["fidata"]
    limit = VEHICLE_SAME if specie == "veicolo" else ANIMAL_AUTO
    for b in by.values():
        b["media"] = round(top_mean(b.pop("_s")), 4)      # punteggio = media delle piu' simili di TUTTO il dataset
        b["p"] = 1.0 if b["targa"] else b["media"]
        # ANIMALI: assegnati da soli a 0,75 (ANIMAL_AUTO_ON; decisione dell'autore dell'11/12, sapendo che una
        # persona piccola era arrivata a 0,765 contro un animale: se capita, la toglie lui dall'elemento)
        if b.pop("_fidata") and b["media"] >= limit and (
                specie == "veicolo" or (ANIMAL_AUTO_ON and b["gruppo"] == "animali")
                or (OBJECT_AUTO_ON and b["gruppo"] == "oggetti")):
            b["automatica"] = True         # senza targa decide la somiglianza con l'insieme delle sue immagini
        if b["conflitto"]:
            b["automatica"] = False
    out = sorted((b for b in by.values() if b["p"] >= ASPECT_PROPOSAL[specie] and not (b["conflitto"] and not b["targa"])),
                 key=lambda b: -b["p"])[:top]
    if len(out) > 1 and out[0]["automatica"] and out[1]["targa"] and out[1]["radice"] != out[0]["radice"]:
        out[0]["automatica"] = False          # stessa targa su due identita' diverse: si chiede
    if len(out) > 1 and out[0]["automatica"] and not out[0]["targa"] \
            and out[1]["media"] > out[0]["media"] - AUTO_MARGIN[specie]:
        out[0]["automatica"] = False          # la seconda identita' e' quasi alla pari: si chiede (11/12)
    if out and out[0]["automatica"] and out[0]["gruppo"] in ("animali", "oggetti") and specie == "animale":
        ch = ANIMAL_CHAIN if out[0]["gruppo"] == "animali" else OBJECT_CHAIN
        # catena per ANIMALI e OGGETTI (11/12): margine piu' largo sulla seconda scheda e distacco dalle altre schede;
        # con troppo poche immagini di altre schede nello stesso regime di luce per calcolarlo si chiede (di
        # notte i due animali di casa si confondevano proprio cosi')
        z = cohort_z(out[0]["media"], [x for b in by.values() if b["radice"] != out[0]["radice"] for x in b["_tutte"]])
        if len(out) > 1 and out[1]["media"] > out[0]["media"] - ch["margine"]:
            out[0]["automatica"] = False
        elif z is None or z < ch["z"]:
            out[0]["automatica"] = False
    for b in by.values():
        b.pop("_tutte", None)
    for b in out[1:]:
        b["automatica"] = False
    return out


def assign_aspect_pending(cfg, apply=False) -> dict:
    c = connect(cfg)
    res = {"automatiche": 0, "proposte": 0}
    if apply:
        _auto_ready(c)
        c.execute("BEGIN IMMEDIATE")
    try:
        splits = _user_splits(c)
        for specie in ("animale", "veicolo"):
            items = _aspect_items(cfg, c, specie)
            for i in items:
                if node(c, i["root"])["gruppo"]:
                    continue
                cs = aspect_candidates(cfg, c, i["id"], items, specie)
                for b in cs:         # correzione dell'utente: resta una proposta
                    if b.get("automatica") and _kept_apart(splits, i["id"], i["root"], b["radice"]):
                        b["automatica"] = False
                r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (i["id"],)).fetchone()
                d = json.loads(r["dati"] or "{}")
                props = [{k: b[k] for k in ("radice", "gruppo", "nome", "p", "sostegno", "automatica")} for b in cs]
                if d.get("esame") or d.get("animale_simile"):
                    props = _group_props(d) + props
                if apply and props != d.get("proposte"):
                    d["proposte"] = props
                    c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), i["id"]))
                res["proposte"] += bool(cs)
                tried = auto_tried(c, i["id"])
                if apply and not tried:
                    mark_tried(c, i["id"])
                if cs and cs[0]["automatica"] and not tried:
                    res["automatiche"] += 1
                    if apply:
                        d["assegnata"] = "sistema"
                        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), i["id"]))
                        tgt = cs[0]["radice"]
                        if node(c, tgt)["tipo"] != "associazione":
                            tgt = associate(c, [tgt], chi="sistema")
                        associate(c, [i["id"], tgt], chi="sistema", automatico=True)
                        i["root"] = root_of(c, i["id"])
        if apply:
            c.execute("COMMIT")
    except Exception:
        if apply:
            c.execute("ROLLBACK")
        raise
    return res


_assign_sig = None


def auto_cycle(cfg) -> dict:
    """«Classifica in automatico» di «Da classificare» (11/12): un nuovo tentativo, chiesto dall'utente, per tutto
    cio' che e' ancora da classificare. Stesse regole e soglie del tentativo fatto all'evento."""
    global _assign_sig
    c = connect(cfg)
    # prima di tutto: cio' che c'era gia' conta come provato. Senza, premendo il pulsante prima del primo giro del
    # programma il sistema avrebbe riprovato TUTTO l'archivio non classificato (anche cio' che l'utente ha scartato),
    # non solo le schede di «Da classificare» (visto nella prova a secco dell'11/12)
    _auto_ready(c)
    c.execute("BEGIN IMMEDIATE")
    n = c.execute("DELETE FROM auto_provate WHERE id IN (SELECT id FROM rilevazioni WHERE da_classificare=1)").rowcount
    c.execute("COMMIT")
    _assign_sig = None
    a = assign_pending(cfg, apply=True)
    b = assign_aspect_pending(cfg, apply=True)
    return {"esaminate": n, "classificate": len(a["automatiche"]) + b["automatiche"],
            "persone": len(a["automatiche"]), "altri": b["automatiche"]}


def assign_pending(cfg, apply=False) -> dict:
    """Proposte e assegnazioni automatiche delle persone non classificate degli ultimi TODO_DAYS giorni (le piu'
    vecchie non si vedono nell'app). Con la galleria uguale al giro prima non si ricalcola niente (firma in memoria);
    i confronti si fanno fuori dalla transazione, che si apre solo per scrivere."""
    global _assign_sig
    c = connect(cfg)
    if apply:
        _auto_ready(c)
    items = _person_items(cfg, c)
    since = (dt.date.today() - dt.timedelta(days=TODO_DAYS)).isoformat()
    pend = [i["id"] for i in items if not node(c, i["root"])["gruppo"] and (not i["day"] or i["day"] >= since)]
    res = {"esaminate": len(pend), "automatiche": [], "proposte": 0, "nessuna": 0}
    if apply:
        try:          # decisioni ombra fra giorni diversi (autonomia.py): solo registrate, mai applicate
            import autonomia
            res["ombra"] = autonomia.record_shadow(cfg, c, items, pend)
        except Exception as e:
            log.warning("elementi: decisioni ombra non registrate: %s", e)
    splits = _user_splits(c)
    sig = None
    if apply:
        roots = {i["root"] for i in items if i["gruppo"]}
        sig = (since, tuple(sorted((i["id"], i["root"], i["gruppo"], i["nome"], i["ir"], i["day"], i["una"], i["fidata"],
                                    _npz_cache.get(i["file"], (None,))[0]) for i in items)),
               tuple(sorted((r, is_identity(node(c, r))) for r in roots)),
               tuple(sorted(splits[0])), tuple(sorted(tuple(sorted(g)) for g in splits[1])))
        if sig == _assign_sig:
            return res
    # 1. confronti FUORI dalla transazione (l'app puo' scrivere intanto): solo letture
    first = {}
    for rid in pend:
        r = assign(cfg, c, rid, items, False, splits=splits)
        if r is not None:
            first[rid] = r
    final = dict(first)
    # 2. transazione solo per le rilevazioni da scrivere (assegnazione automatica o proposte cambiate), rifatte nello
    # stesso ordine: assign ricontrolla che la radice sia ancora senza gruppo e ogni assegnazione entra nella galleria
    # delle successive come prima. Le proposte che cambiano solo per un'assegnazione di questo giro si aggiornano al
    # giro dopo (dopo un'assegnazione la firma si azzera)
    todo = [rid for rid in pend if rid in first and first[rid].get("cambiate")]
    if apply and todo:
        c.execute("BEGIN IMMEDIATE")
        try:
            for rid in todo:
                r = assign(cfg, c, rid, items, True, splits=splits)
                if r is None:              # classificata nel frattempo dall'utente
                    final.pop(rid, None)
                    continue
                final[rid] = r
                if r["esito"] == "automatica":     # la galleria cambia: la rilevazione assegnata conta per le prossime
                    for i in items:
                        if i["id"] == rid:
                            rt = node(c, root_of(c, rid))
                            i.update(root=rt["id"], gruppo=rt["gruppo"], nome=rt["nome"])
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    for rid in pend:
        r = final.get(rid)
        if r is None:
            continue
        if r["esito"] == "automatica":
            res["automatiche"].append({"rilevazione": rid, "gruppo": r["a"]["gruppo"], "nome": r["a"]["nome"],
                                       "p": r["a"]["p"], "sostegno": r["a"]["sostegno_giorno"]})
        else:
            res["proposte" if r["esito"] == "proposta" else "nessuna"] += 1
    if apply:
        _assign_sig = None if res["automatiche"] else sig    # dopo un'assegnazione la galleria cambia: si ricalcola
    return res


def aggregate(cfg, apply=False) -> dict:
    """Aggregazione automatica delle rilevazioni NON classificate fra loro (stesso giorno, una figura, p >= soglia
    per nome, reciprocamente le piu' simili): nasce un'associazione automatica senza gruppo, annullabile."""
    import fisionomia
    c = connect(cfg)
    items = [i for i in _person_items(cfg, c) if not i["gruppo"] and i["una"]]
    th = SOGLIE["persona_nome"][0]
    best = {}
    for a in items:
        sc = [(_prob(a, b, True), b["id"]) for b in items
              if b["id"] != a["id"] and b["day"] == a["day"] and b["ir"] == a["ir"] and b["root"] != a["root"]]
        if sc:
            best[a["id"]] = max(sc)
    pairs = [(a, b, p) for a, (p, b) in best.items() if p >= th and best.get(b, (0, None))[1] == a and a < b]
    # correzioni dell'utente (stacca, associazione annullata): restano separate
    splits = _user_splits(c)
    pairs = [(a, b, p) for a, b, p in pairs
             if not (_kept_apart(splits, a, root_of(c, a), root_of(c, b)) or _kept_apart(splits, b, root_of(c, b), root_of(c, a)))]
    if apply:
        c.execute("BEGIN IMMEDIATE")
        try:
            for a, b, p in pairs:
                ra, rb = root_of(c, a), root_of(c, b)
                if ra == rb or sum(user_labelled(node(c, x)) for x in (ra, rb)) >= 2:
                    continue                # associate le rifiuterebbe (due identita' con nome dell'utente)
                associate(c, [a, b], chi="sistema", automatico=True)
                for x in (a, b):            # restano «del sistema» anche se poi l'utente classifica l'altra
                    r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (x,)).fetchone()
                    d = json.loads(r["dati"] or "{}")
                    d["assegnata"] = "sistema"
                    c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), x))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    return {"coppie": [{"a": a, "b": b, "p": round(p, 4)} for a, b, p in pairs]}


OBJ_SAME_IOU, OBJ_SAME_LOOK = 0.6, 0.7       # come la memoria della scena: stesso punto, stesso aspetto
# dataset di un oggetto (26/11, l'autore: come per persone, animali e veicoli, si ferma quando basta): un'immagine entra se
# porta una situazione nuova (regime infrarosso/colori, luce della zona: buio / ombra / luce) o un aspetto nuovo
# (somiglianza < OBJ_NOVELTY con tutte quelle gia' tenute nello stesso regime); al massimo OBJ_MAX; «completo» quando le
# ultime OBJ_RECENT non hanno portato niente di nuovo
OBJ_NOVELTY, OBJ_MAX, OBJ_MIN, OBJ_RECENT = 0.9, 40, 3, 5      # (11/12) tetto unico: 40 immagini per dataset
_LIGHT = ((0, 55, "buio"), (55, 120, "ombra"), (120, 256, "luce"))


_zone_cache: dict = {}


def _zone_features(r) -> dict | None:
    """Regime, luce e aspetto della zona dell'oggetto nella foto della rilevazione (in memoria per foto, data di
    modifica e riquadro: la foto si decodifica una volta sola)."""
    import numpy as np
    from PIL import Image
    if not r or not r["foto"]:
        return None
    try:
        m = os.path.getmtime(r["foto"])
    except OSError:
        return None
    d = json.loads(r["dati"] or "{}")
    b = d.get("riquadro_foto") or _frac(r["riquadro"], d)
    if not b or b[2] - b[0] <= 0 or b[3] - b[1] <= 0:
        return None
    key = (r["foto"], m, tuple(b))
    if key in _zone_cache:
        hit = _zone_cache[key]
        return dict(hit) if hit else None
    try:
        im = Image.open(r["foto"])
        im.load()
        W, H = im.size
        x0, y0 = int(b[0] * W), int(b[1] * H)
        z = im.crop((x0, y0, max(x0 + 2, int(b[2] * W)), max(y0 + 2, int(b[3] * H))))
        a = np.asarray(z.convert("L").resize((24, 48)), dtype=np.float32).ravel()
        ir = _photo_regime(r["foto"], im)
    except Exception:
        return None
    sd = float(a.std())
    out = None
    if sd >= 1e-3:
        mean = float(a.mean())
        light = next(nm for lo, hi, nm in _LIGHT if lo <= mean < hi)
        out = {"ir": bool(ir), "luce": light, "look": (a - mean) / sd}
    if len(_zone_cache) > 5000:
        _zone_cache.clear()
    _zone_cache[key] = out
    return dict(out) if out else None


ANIMAL_SAME = 0.75          # accorpamento automatico di due animali (come lo scarto: animale noto se >= 0,75)
ANIMAL_NOVELTY = 0.85       # aspetto (forma + colore) gia' visto: un'immagine piu' simile di cosi' e' un doppione


def _aspect_print(c, rid: str):
    """Impronta d'aspetto (forma + colore) di una rilevazione: animali (impronta «aspetto») o veicoli (impronte
    dell'evento, per veicolo)."""
    im = c.execute("SELECT tipo, file, chiave FROM impronte WHERE rilevazione=? AND tipo IN ('aspetto','veicolo')",
                   (rid,)).fetchone()
    if not im:
        return None
    if im["tipo"] == "aspetto":
        return _load_npz(im["file"])
    try:
        import veicoli
        ev = c.execute("SELECT evento FROM rilevazioni WHERE id=?", (rid,)).fetchone()
        return veicoli.load_prints(_CFG or {}, ev["evento"]).get(im["chiave"]) if ev else None
    except Exception:
        return None


_CFG: dict | None = None


def object_dataset(c, rid: str) -> dict:
    """Immagini di un oggetto (o di un animale) che servono a riconoscerlo, in ordine di tempo (deterministico), e stato
    del dataset. Animali (26/11): situazione di luce dalla zona come gli oggetti, aspetto dall'impronta forma + colore."""
    import numpy as np
    import veicoli
    nr = node(c, rid)
    animal = nr["gruppo"] == "animali" or nr["specie"] == "veicolo"     # aspetto dall'impronta forma + colore
    rows = [c.execute("SELECT * FROM rilevazioni WHERE id=?", (x,)).fetchone() for x in leaves(c, rid)]
    rows = sorted((r for r in rows if r), key=lambda r: (r["inizio"] or "", r["id"]))
    kept, history, seen, valued = [], [], set(), []
    if animal:
        import veicoli
    # VEICOLI (11/12, l'autore): chi e' entrato nel dataset ci resta. L'appartenenza si decide una volta, all'ingresso,
    # e si scrive nella rilevazione con la situazione di luce di allora (`in_dataset`, settle_vehicle_datasets): non
    # si ricalcola piu', perche' i dati da cui dipende cambiano (la foto ruota e la luce della zona non si legge
    # piu') e un'immagine tenuta ieri usciva oggi, perdendo l'anteprima. La toglie solo l'utente, staccandola
    # REGOLA UNICA (11/12, l'autore), uguale per veicoli, animali e oggetti (per le persone: _settle_persons, stesso
    # procedimento con la somiglianza del corpo):
    #  - un'immagine messa dall'UTENTE entra sempre, finche' il dataset non e' pieno;
    #  - una messa dal SISTEMA entra solo se serve: fra le prime OBJ_MIN, o in una luce non ancora coperta, o con un
    #    aspetto diverso da tutte quelle tenute (non e' un quasi-doppione);
    #  - a dataset pieno (OBJ_MAX) entra solo se e' MENO RIDONDANTE della piu' ridondante gia' dentro (ridondanza =
    #    somiglianza con la sua piu' vicina), che esce: si perde una quasi-gemella, mai la varieta' (Uludag, Ross,
    #    Jain 2004: far uscire «la meno simile al resto» tiene le tipiche e butta le condizioni rare). Un'immagine del
    #    sistema non fa mai uscire una messa dall'utente;
    #  - chi esce o non entra resta come passaggio dell'elemento, senza immagine (uscite / rifiutate).
    veh = nr["specie"] == "veicolo"
    members, out_ids, rejected = {}, [], []

    def sim(a, b) -> float:
        if animal:
            if not a.get("print") or not b.get("print"):
                return 0.0
            return veicoli.aspect_similarity(a["print"], b["print"]) or 0.0
        # OGGETTI (11/12, regola unica: immagine e impronta per tutti): con l'impronta d'aspetto di entrambe si
        # confronta quella (vale anche per un oggetto che si sposta: l'aspetto della zona non dice niente);
        # altrimenti l'aspetto della zona, come prima
        if a.get("print") and b.get("print"):
            s_ = veicoli.aspect_similarity(a["print"], b["print"])
            if s_ is not None:
                return s_
        if a.get("look") is None or b.get("look") is None or a["ir"] != b["ir"]:
            return 0.0
        return float(np.dot(a["look"], b["look"]) / len(a["look"]))

    for r in rows:
        d0 = json.loads(r["dati"] or "{}")
        m = d0.get("in_dataset")
        if isinstance(m, dict):
            members[r["id"]] = m
            k = {"ir": bool(m.get("ir")), "luce": m.get("luce"), "id": r["id"], "auto": d0.get("assegnata") == "sistema"}
            if animal:
                k["print"] = _aspect_print(c, r["id"])
            else:
                k["look"] = (_zone_features(r) or {}).get("look")
                k["print"] = _aspect_print(c, r["id"])
            kept.append(k)
            seen.add((k["ir"], k["luce"]))
    for r in rows:
        if r["id"] in members:
            valued.append(r["id"])
            history.append(((r["inizio"] or "", r["id"]), True))
            continue
        d0 = json.loads(r["dati"] or "{}")
        if d0.get("sostituita_da"):
            continue                           # evento intero sostituito dalle sue figure: non si valuta ne' si butta
        if d0.get("fuori_dataset") or d0.get("doppione"):
            # uscita per far posto, o gia' scartata perche' non serviva: non rientra da sola (niente avanti e indietro)
            valued.append(r["id"])
            history.append(((r["inizio"] or "", r["id"]), False))
            continue
        f = _zone_features(r)
        if f is None and not animal and d0.get("miniatura") and Path(d0["miniatura"]).exists():
            # OGGETTO con le prove gia' tolte: resta la sua miniatura. E' un'immagine dell'elemento a tutti gli
            # effetti (prima la scheda diceva «Immagini per riconoscerlo (0)» per ogni oggetto vecchio)
            f = {"ir": bool(r["infrarosso"]), "luce": None, "look": None}
        if f is None and animal:
            # (11/12) veicolo con la foto gia' ruotata: si riconosce dall'IMPRONTA, che resta. Prima non veniva
            # valutato e la scheda diceva «Immagini per riconoscerlo (0)» anche con tre impronte buone. Della luce
            # della zona non si sa piu' niente: conta solo il regime (colori / infrarosso) scritto nell'impronta
            pr = _aspect_print(c, r["id"])
            if pr and "forma" in pr:
                try:
                    ir = bool(np.asarray(pr.get("ir", False)).any())
                except Exception:
                    ir = bool(r["infrarosso"])
                f = {"ir": ir, "luce": None}
        if f is None:
            continue
        if animal:
            f["print"] = _aspect_print(c, r["id"])
            if not f["print"] or "forma" not in f["print"]:
                continue                       # senza impronta non si valuta (e non si butta)
        valued.append(r["id"])
        sit = (f["ir"], f["luce"])
        user = d0.get("assegnata") != "sistema"
        if not animal and "print" not in f:
            f["print"] = _aspect_print(c, r["id"])
        best = max((sim(f, k) for k in kept), default=-1.0)
        limit = ANIMAL_NOVELTY if animal else OBJ_NOVELTY
        # luce sconosciuta (foto gia' ruotata): non e' una situazione nuova, altrimenti un doppione mai scartato
        # entrerebbe nel dataset proprio quando non si puo' piu' guardare
        novel = user or len(kept) < OBJ_MIN or (sit not in seen and f["luce"] is not None) or best < limit
        entered = False
        if novel and len(kept) < OBJ_MAX:
            entered = True
        elif novel:
            def red(k):
                return max((sim(k, o) for o in kept if o is not k), default=0.0)
            cand = [k for k in kept if user or k.get("auto")]
            worst = max(cand, key=red) if cand else None
            if worst is not None and max(best, 0.0) < red(worst):
                kept.remove(worst)
                out_ids.append(worst["id"])
                entered = True
            elif user:
                rejected.append(r["id"])       # messa dall'utente in un dataset pieno, ma non lo migliora
        if entered:
            kept.append({**f, "id": r["id"], "auto": not user})
            seen.add(sit)
        history.append(((r["inizio"] or "", r["id"]), entered))
    # doppioni gia' buttati (non servivano): contano per dire «completo». Il contatore salvato vale fino al segno
    # (ultima immagine valutata alla potatura): si continua solo con le immagini arrivate dopo
    a = c.execute("SELECT valore FROM attributi WHERE id=? AND chiave='doppioni_di_fila'", (rid,)).fetchone()
    trailing = int(a[0]) if a else 0
    s = c.execute("SELECT valore FROM attributi WHERE id=? AND chiave='doppioni_segno'", (rid,)).fetchone()
    try:
        mark = tuple(json.loads(s[0])) if s else None
    except Exception:
        mark = None
    if a and mark is None and history:
        mark = history[-1][0]          # contatore di prima del segno: vale per le immagini gia' presenti
    for key, x in history:
        if mark is not None and key <= mark:
            continue
        trailing = 0 if x else trailing + 1
    done = len(kept) >= OBJ_MAX or (len(kept) >= OBJ_MIN and trailing >= OBJ_RECENT)
    tot = c.execute("SELECT valore FROM attributi WHERE id=? AND chiave='doppioni_buttati'", (rid,)).fetchone()
    return {"immagini": [k["id"] for k in kept], "valutate": valued, "attive": len(kept), "totale": len(rows),
            "doppioni_buttati": int(tot[0]) if tot else 0, "doppioni_di_fila": trailing,
            "segno": list(history[-1][0]) if history else (list(mark) if mark else None),
            "situazioni": sorted({("infrarosso" if k["ir"] else "colori") + (" · " + k["luce"] if k["luce"] else "")
                                  for k in kept}),
            "nuove": [{"id": k["id"], "ir": bool(k["ir"]), "luce": k["luce"]} for k in kept
                      if k["id"] not in members],
            "uscite": out_ids, "rifiutate": rejected,
            "stato": "completo" if done else "in crescita"}
_obj_sig = None


def _settle_vehicles(c) -> int:
    """Scrive nelle rilevazioni l'ingresso nel dataset del loro veicolo (`in_dataset` {ir, luce}): da qui in poi
    l'immagine resta nel dataset finche' l'utente non la stacca. Va chiamata dentro una transazione o un giro che
    scrive. Un veicolo con una sola immagine: quell'immagine e' il suo dataset."""
    import numpy as np
    n = 0
    roots = [r[0] for r in c.execute("SELECT id FROM nodi WHERE padre IS NULL AND gruppo IS NOT NULL AND gruppo != ? "
                                     "AND (specie='veicolo' OR gruppo IN ('animali','oggetti'))", (NOISE,)).fetchall()]
    if not c.execute("SELECT 1 FROM attributi WHERE id='_sistema' AND chiave='dataset_unico'").fetchone():
        # PRIMA VOLTA con la regola unica: cio' che c'e' gia' resta. Ogni immagine ancora visibile di un elemento
        # classificato e' nel suo dataset, anche oltre il tetto (nessuno scarto a ritroso: da qui in poi le nuove
        # entrano solo se servono). Provato su una copia dell'archivio dell'autore: senza, 6 immagini di oggetti
        # sarebbero state eliminate al primo giro
        for rid in roots:
            for leaf in leaves(c, rid):
                r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
                d = json.loads(r["dati"] or "{}") if r else {}
                if not r or isinstance(d.get("in_dataset"), dict) or d.get("doppione") or d.get("sostituita_da") \
                        or not has_image(c, leaf):
                    continue
                f = _zone_features(r) or {}
                _set_dati(c, leaf, in_dataset={"ir": bool(f.get("ir", r["infrarosso"])), "luce": f.get("luce"),
                                               "dal": now(), "da_prima": True})
                n += 1
        c.execute("INSERT OR REPLACE INTO attributi VALUES ('_sistema','dataset_unico',?)", (now(),))
    for rid in roots:
        lv = leaves(c, rid)
        if len(lv) == 1:
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (lv[0],)).fetchone()
            d = json.loads(r["dati"] or "{}") if r else {}
            if not r or isinstance(d.get("in_dataset"), dict) or d.get("doppione") or d.get("sostituita_da"):
                continue
            f = _zone_features(r)
            if f is None:
                pr = _aspect_print(c, r["id"])
                try:
                    ir = bool(np.asarray((pr or {}).get("ir", False)).any()) if pr else bool(r["infrarosso"])
                except Exception:
                    ir = bool(r["infrarosso"])
                f = {"ir": ir, "luce": None}
            new = [{"id": r["id"], "ir": bool(f["ir"]), "luce": f["luce"]}]
        else:
            # niente da decidere se ogni immagine e' gia' dentro o gia' scartata come doppione (il giro passa spesso)
            if not c.execute(f"""SELECT 1 FROM rilevazioni WHERE id IN ({','.join('?' * len(lv))})
                                 AND dati NOT LIKE '%"in_dataset": {{%' AND dati NOT LIKE '%"doppione": true%'
                                 AND dati NOT LIKE '%"fuori_dataset"%'""",
                             lv).fetchone():
                continue
            try:
                od = object_dataset(c, rid)
                new = od["nuove"]
            except Exception as e:
                log.warning("elementi: dataset di %s: %s", rid, e)
                continue
            # SEGNARE ADESSO, TOGLIERE DOPO (11/12): chi esce o non entra viene solo segnato (`fuori_dataset`); foto e
            # anteprima si tolgono al giro, passato DATASET_GRACE_S (prune_objects). Cosi' «Annulla» fa rientrare
            # l'immagine uscita per far posto (riga «dataset» nel registro delle modifiche)
            _last_rejected.update(od["rifiutate"])
            for x in od["uscite"]:             # uscita per far posto a una meno ridondante
                _last_audit.append(audit(c, "sistema", "registrato", "dataset", x, {"in_dataset": members_of(c, x)},
                                         {"motivo": "uscita"}))
                _set_dati(c, x, in_dataset=None, fuori_dataset={"quando": now(), "motivo": "uscita"})
                n += 1
            inside = set(od["immagini"])
            for x in od["valutate"]:           # non entrata: rifiutata (messa a mano, dataset pieno) o non serve
                if x in inside or x in od["uscite"]:
                    continue
                dx = json.loads(c.execute("SELECT dati FROM rilevazioni WHERE id=?", (x,)).fetchone()[0] or "{}")
                if dx.get("fuori_dataset") or dx.get("doppione") or dx.get("in_dataset"):
                    continue
                _set_dati(c, x, fuori_dataset={"quando": now(),
                                               "motivo": "rifiutata" if x in od["rifiutate"] else "non serve"})
                n += 1
        for x in new:
            _set_dati(c, x["id"], in_dataset={"ir": x["ir"], "luce": x["luce"], "dal": now()})
            n += 1
    if n:
        _ds_cache.clear()
    return n


DATASET_GRACE_S = 600      # un'immagine segnata fuori dal dataset perde foto e anteprima solo dopo questo tempo


def members_of(c, rid: str):
    r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    return json.loads(r[0] or "{}").get("in_dataset") if r else None


def _out_for(d: dict) -> float | None:
    """Da quanti secondi la rilevazione e' segnata fuori dal dataset (None: non lo e')."""
    m = d.get("fuori_dataset")
    if not isinstance(m, dict):
        return None
    try:
        return (dt.datetime.now().astimezone() - dt.datetime.fromisoformat(m["quando"])).total_seconds()
    except Exception:
        return 1e9


_settle_sig = None
_last_audit: list = []           # righe «dataset» dell'ultimo assestamento (uscite: annullabili)
_last_rejected: set = set()      # immagini messe dall'utente in un dataset pieno e non entrate (ultimo assestamento)


def settle_vehicle_datasets(cfg, force: bool = False, prune: bool = True) -> int:
    """Nel giro, prima delle miniature: ingressi e uscite dei dataset di veicoli, animali e oggetti, poi le immagini
    che non servono (non entrate, uscite) perdono foto e anteprima: resta il passaggio. Niente da fare se dall'ultima
    volta non e' cambiato niente."""
    global _settle_sig
    c = connect(cfg)
    _last_rejected.clear()
    _last_audit.clear()
    sig = (c.execute("SELECT COUNT(*), MAX(rowid) FROM rilevazioni").fetchone()[:],
           c.execute("SELECT COUNT(*), MAX(rowid) FROM impronte").fetchone()[:],
           c.execute("SELECT MAX(n) FROM audit").fetchone()[0])
    if not force and sig == _settle_sig:
        return 0
    c.execute("BEGIN IMMEDIATE")
    try:
        n = _settle_vehicles(c)
        try:
            n += _settle_persons(cfg, c)
        except Exception as e:
            log.warning("elementi: dataset delle persone non assestati: %s", e)
        pruned = [prune_objects(cfg, c, gruppo=g) for g in ("veicoli", "animali", "oggetti")] if prune else []
        # (le persone segnate fuori non passano dalla potatura: perdono solo l'anteprima, in attach_thumbnails)
        waiting = c.execute("""SELECT 1 FROM rilevazioni WHERE dati LIKE '%"fuori_dataset"%'
                               AND dati NOT LIKE '%"doppione": true%' AND dati NOT LIKE '%"persona": true%'
                               LIMIT 1""").fetchone()
        c.execute("COMMIT")
    except Exception:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    for pr in pruned:
        drop_pruned_files(c, pr)
    # c'e' ancora qualcosa segnato da togliere dopo l'attesa: il giro deve ripassare anche senza novita'
    _settle_sig = sig if not n and not waiting and not any(pr["immagini"] for pr in pruned) else None
    return n


def _trash(path: Path) -> bool:
    import shutil
    if not path.exists():
        return False
    dst = Path.home() / ".Trash" / path.name
    k = 1
    while dst.exists():
        dst = Path.home() / ".Trash" / f"{path.stem} {k}{path.suffix}"
        k += 1
    shutil.move(str(path), str(dst))
    return True


def drop_pruned_files(c, rep: dict, trash: bool = True) -> int:
    """File dei doppioni tolti da prune_objects (`rep["file_da_togliere"]`): si tolgono solo DOPO il COMMIT (se la
    transazione fallisce le righe tornano nell'archivio e i loro file devono esserci ancora) e solo se nessuna
    rilevazione li usa piu' (ricontrollato sull'archivio salvato). `trash`: nel Cestino (si possono recuperare); se lo
    spostamento non riesce il file resta dov'e' (lo toglie la rotazione dei giorni). Restituisce i file tolti."""
    n = 0
    for f in rep.pop("file_da_togliere", None) or []:
        try:
            if c.execute("SELECT 1 FROM rilevazioni WHERE foto=? OR video=?", (f, f)).fetchone():
                continue                         # ancora usato da un'altra rilevazione
            p = Path(f)
            n += _trash(p) if trash else (p.unlink() is None if p.exists() else False)
        except Exception as e:
            log.warning("elementi: doppione %s non tolto: %s", f, e)
    rep["file"] = rep.get("file", 0) + n
    return n


def _behaviour_open(cfg, inizio: str | None) -> bool:
    """La giornata dell'istante non e' ancora archiviata nell'analisi comportamentale (comportamenti.day_open): i file
    dei veicoli restano. In dubbio (errore) si tengono."""
    try:
        import comportamenti
        return comportamenti.day_open(cfg, inizio)
    except Exception:
        return True


def prune_objects(cfg, c, trash: bool = False, gruppo: str = "oggetti", datasets: dict | None = None) -> dict:
    """Doppioni degli oggetti (26/11, l'autore): le immagini che non entrano nel dataset (stessa situazione e stesso aspetto
    di quelle tenute) non servono a riconoscerlo: si tolgono dall'archivio. Va chiamata dentro una transazione e NON
    tocca i file: i loro file (foto e spezzone dell'evento, solo se non servono ad altre rilevazioni) sono in
    `rep["file_da_togliere"]`, da togliere con drop_pruned_files dopo il COMMIT (`trash`: non piu' usato qui, resta
    per compatibilita'). `datasets`: radice -> (foglie, object_dataset) calcolati prima della transazione (_datasets)."""
    rep = {"immagini": 0, "file": 0, "file_da_togliere": []}
    q = ("SELECT id FROM nodi WHERE padre IS NULL AND specie='veicolo' AND tipo='associazione'", ()) if gruppo == "veicoli" \
        else ("SELECT id FROM nodi WHERE padre IS NULL AND gruppo=? AND tipo='associazione'", (gruppo,))
    for (rid,) in c.execute(*q).fetchall():
        pre = (datasets or {}).get(rid)
        # calcolato prima della transazione: vale solo se le immagini dell'identita' sono ancora quelle
        ds = pre[1] if pre and pre[0] == tuple(sorted(leaves(c, rid))) else object_dataset(c, rid)
        keep = set(ds["immagini"])
        drop = [x for x in ds["valutate"] if x not in keep]      # solo quelle valutate (con immagine e impronta)
        if not keep:
            continue
        files, gone = [], 0
        for x in drop:
            r = c.execute("SELECT foto, video, fonte, dati, inizio FROM rilevazioni WHERE id=?", (x,)).fetchone()
            if r is None or children(c, x):
                continue
            dx = json.loads(r["dati"] or "{}")
            if dx.get("doppione"):
                continue      # gia' scartata: niente da rifare
            age = _out_for(dx)
            if age is None or age < DATASET_GRACE_S:
                continue      # non ancora segnata fuori (lo fa l'assestamento), o segnata da poco: «Annulla» vale ancora
            if gruppo == "veicoli" and _behaviour_open(cfg, r["inizio"]):
                continue      # giornata non ancora archiviata nell'analisi comportamentale: i file servono come prova
            # oggetto della memoria della scena: filtra ancora, resta nell'archivio (visibile, si puo' dimenticare);
            # oggetto appena classificato: prima la memoria della scena lo impara
            if r["fonte"] == "scena" or json.loads(r["dati"] or "{}").get("da_insegnare"):
                continue
            # messa qui dal sistema e non ancora verificata (30/11, l'autore: il veicolo di una persona chiedeva di verificare
            # immagini gia' tolte): resta con le sue immagini finche' l'utente non la conferma
            files += [f for f in (r["foto"], r["video"]) if f]
            if gruppo in ("veicoli", "animali"):
                # veicoli e animali (26/11, l'autore): il PASSAGGIO resta (ora, telecamera, esito, targa: resoconto,
                # indagine, profili), si buttano solo foto e spezzone; senza foto non si rivaluta piu'
                d = json.loads(r["dati"] or "{}")
                d["doppione"] = True
                c.execute("UPDATE rilevazioni SET foto=NULL, video=NULL, dati=? WHERE id=?", (_j(d), x))
            else:
                delete_detection(c, x, chi="sistema", motivo=f"doppione ({gruppo})", in_association=True)
            rep["immagini"] += 1
            gone += 1
        for f in sorted(set(files)):
            if c.execute("SELECT 1 FROM rilevazioni WHERE foto=? OR video=?", (f, f)).fetchone():
                continue                         # ancora usato da un'altra rilevazione
            if f not in rep["file_da_togliere"]:
                rep["file_da_togliere"].append(f)     # tolto dopo il COMMIT (drop_pruned_files)
        # contatori per «completo»: doppioni di fila fino all'ultima immagine valutata (segno), scritti solo se cambiano
        cur = {k: v for k, v in c.execute("SELECT chiave, valore FROM attributi WHERE id=? AND chiave IN "
                                          "('doppioni_di_fila','doppioni_buttati','doppioni_segno')", (rid,))}
        new = {"doppioni_di_fila": str(ds["doppioni_di_fila"]), "doppioni_buttati": str(ds["doppioni_buttati"] + gone)}
        if ds.get("segno"):
            new["doppioni_segno"] = _j(ds["segno"])
        for k, v in new.items():
            if cur.get(k) != v:
                c.execute("INSERT OR REPLACE INTO attributi VALUES (?,?,?)", (rid, k, v))
    return rep


_ani_sig = None


def _datasets(c, gruppo: str) -> dict:
    """Dataset delle identita' che prune_objects esaminera', calcolati FUORI dalla transazione (decodifica delle foto:
    l'archivio non resta bloccato in scrittura); prune_objects li usa solo se le immagini sono ancora quelle."""
    q = ("SELECT id FROM nodi WHERE padre IS NULL AND specie='veicolo' AND tipo='associazione'", ()) if gruppo == "veicoli" \
        else ("SELECT id FROM nodi WHERE padre IS NULL AND gruppo=? AND tipo='associazione'", (gruppo,))
    out = {}
    for (rid,) in c.execute(*q).fetchall():
        try:
            out[rid] = (tuple(sorted(leaves(c, rid))), object_dataset(c, rid))
        except Exception:
            pass
    return out


def aggregate_animals(cfg, apply=False, force=False) -> dict:
    """Accorpamento automatico degli ANIMALI classificati (26/11, l'autore): due identita' del gruppo «animali» diventano una
    sola se almeno due loro immagini si somigliano (forma + colore) >= ANIMAL_SAME; mai due con nomi diversi, mai cio'
    che l'utente ha staccato. Poi i doppioni si buttano come per gli oggetti."""
    global _ani_sig
    import veicoli
    c = connect(cfg)
    roots = [r["id"] for r in c.execute("SELECT id FROM nodi WHERE padre IS NULL AND gruppo='animali' AND nota IS NULL")]
    sig = (len(roots), hash(tuple(sorted(roots))))
    if not force and sig == _ani_sig:
        return {"gruppi": []}
    detached = {r[0] for r in c.execute("SELECT nodo FROM audit WHERE azione='stacca' AND chi='utente' AND annullata=0")}
    items = []
    for rt in roots:
        for leaf in leaves(c, rt):
            if leaf in detached:
                continue
            im = c.execute("SELECT file FROM impronte WHERE rilevazione=? AND tipo='aspetto'", (leaf,)).fetchone()
            pr = _load_npz(im[0]) if im else None
            if pr and "forma" in pr:
                items.append({"root": rt, "p": pr})
    name = {rt: node(c, rt)["nome"] for rt in roots}
    par = {rt: rt for rt in roots}
    splits = _user_splits(c)

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    def members(r):
        return {x for x in par if find(x) == r}
    for k, x in enumerate(items):
        for y in items[k + 1:]:
            a, b = find(x["root"]), find(y["root"])
            if a == b or (name.get(a) and name.get(b) and name[a].lower() != name[b].lower()):
                continue
            if (veicoli.aspect_similarity(x["p"], y["p"]) or 0.0) >= ANIMAL_SAME \
                    and not _apart_groups(splits, members(a), members(b)):
                par[a] = b
                if not name.get(b):
                    name[b] = name.get(a)
    comps: dict[str, list] = {}
    for rt in roots:
        comps.setdefault(find(rt), []).append(rt)
    groups = [sorted(v) for v in comps.values() if len(v) > 1]
    if apply:
        pre = None if groups else _datasets(c, "animali")
        c.execute("BEGIN IMMEDIATE")
        try:
            for g in groups:
                target = associate(c, g, gruppo="animali", chi="sistema")
                c.execute("UPDATE nodi SET origine='automatico' WHERE id=? AND tipo='associazione'", (target,))
            pr = prune_objects(cfg, c, gruppo="animali", datasets=pre)
            c.execute("COMMIT")
        except Exception:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        drop_pruned_files(c, pr)            # dopo il COMMIT, nel Cestino
        if pr["immagini"]:
            log.info("elementi: %d doppioni di animali tolti (%d file nel Cestino)", pr["immagini"], pr["file"])
        _ani_sig = None if groups else sig
    return {"gruppi": groups}


VEHICLE_SAME = 0.78    # (11/12, scelta dell'autore; prima 0,85) forma + colore. ATTENZIONE: sui veicoli del 22-24/11 auto diverse arrivavano a 0,831


_veh_sig = None


def aggregate_vehicles(cfg, apply=False, force=False) -> dict:
    """Veicoli (26/11, l'autore): targa E somiglianza della macchina. Stessa targa letta (<= 1 carattere diverso) E macchina simile = stesso
    veicolo; targhe lette e diverse = mai; senza targa, due immagini con forma + colore >= VEHICLE_SAME (stesso regime
    colori/infrarosso, stesso tipo). Mai due nomi diversi, mai gruppi diversi, mai cio' che l'utente ha staccato. Poi i
    doppioni come per oggetti e animali. Con i veicoli invariati dal giro prima non si rifa' niente (firma)."""
    global _veh_sig
    import veicoli
    c = connect(cfg)
    roots = [r["id"] for r in c.execute("SELECT id FROM nodi WHERE padre IS NULL AND specie='veicolo' AND gruppo IS NOT NULL")]
    detached = {r[0] for r in c.execute("SELECT nodo FROM audit WHERE azione='stacca' AND chi='utente' AND annullata=0")}
    splits = _user_splits(c)
    allv = [r["id"] for r in c.execute("""SELECT id FROM nodi WHERE padre IS NULL AND specie='veicolo'
                                          AND (gruppo IS NOT NULL OR tipo='associazione')""")]
    sig = (tuple(sorted((rt, node(c, rt)["gruppo"], node(c, rt)["nome"], attrs(c, rt).get("targa"),
                         tuple(sorted(leaves(c, rt)))) for rt in allv)),
           c.execute("SELECT COUNT(*) FROM impronte WHERE tipo='veicolo'").fetchone()[0],
           frozenset(detached), tuple(sorted(tuple(sorted(g)) for g in splits[1])))
    if apply and not force and sig == _veh_sig:
        return {"gruppi": []}
    plate: dict[str, str] = {}
    for rt in roots:
        t = attrs(c, rt).get("targa")
        if not t:
            for leaf in leaves(c, rt):
                if leaf in detached:
                    continue
                d = json.loads((c.execute("SELECT dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone() or ["{}"])[0] or "{}")
                if d.get("targa"):
                    t = d["targa"]
                    break
        if t:
            plate[rt] = t
    name = {rt: node(c, rt)["nome"] for rt in roots}
    group = {rt: node(c, rt)["gruppo"] for rt in roots}
    prints = []
    for rt in roots:
        for leaf in leaves(c, rt):
            if leaf in detached:
                continue
            pr = _aspect_print(c, leaf)
            d = json.loads((c.execute("SELECT dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone() or ["{}"])[0] or "{}")
            if pr and "forma" in pr:
                prints.append({"root": rt, "p": pr, "tipo": d.get("tipo")})
    par = {rt: rt for rt in roots}
    plates = {rt: {plate[rt]} if rt in plate else set() for rt in roots}

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    def can(ra, rb):
        if group.get(ra) != group.get(rb):
            return False
        if name.get(ra) and name.get(rb) and name[ra].lower() != name[rb].lower():
            return False
        pa, pb = plates[ra], plates[rb]
        return not (pa and pb and not any(_plate_close(x, y) for x in pa for y in pb))     # targhe diverse: mai

    def join(ra, rb):
        if _apart_groups(splits, {x for x in par if find(x) == ra}, {x for x in par if find(x) == rb}):
            return                               # l'utente aveva annullato l'associazione: restano separati
        par[ra] = rb
        name[rb] = name.get(rb) or name.get(ra)
        plates[rb] |= plates[ra]
    ks = list(plate)
    def alike(ra, rb):                           # stessa targa: solo se anche la macchina e' simile (26/11)
        pa = [x for x in prints if find(x["root"]) == ra]
        pb = [x for x in prints if find(x["root"]) == rb]
        if any(x["tipo"] and y["tipo"] and x["tipo"] != y["tipo"] for x in pa for y in pb):
            return False
        sims = [s for s in (veicoli.aspect_similarity(x["p"], y["p"]) for x in pa for y in pb) if s is not None]
        return not sims or max(sims) >= veicoli.PLATE_SAME_LOOK
    for i, a in enumerate(ks):                   # 1. stessa targa e macchina simile
        for b in ks[i + 1:]:
            ra, rb = find(a), find(b)
            if ra != rb and _plate_close(plate[a], plate[b]) and can(ra, rb) and alike(ra, rb):
                join(ra, rb)
    for i, x in enumerate(prints):               # 2. somiglianza della macchina
        for y in prints[i + 1:]:
            ra, rb = find(x["root"]), find(y["root"])
            if ra == rb or (x["tipo"] and y["tipo"] and x["tipo"] != y["tipo"]) or not can(ra, rb):
                continue
            if (veicoli.aspect_similarity(x["p"], y["p"]) or 0.0) >= VEHICLE_SAME:
                join(ra, rb)
    comps: dict[str, list] = {}
    for rt in par:
        comps.setdefault(find(rt), []).append(rt)
    groups = [sorted(v) for v in comps.values() if len(v) > 1]
    if apply:
        pre = None if groups else _datasets(c, "veicoli")
        c.execute("BEGIN IMMEDIATE")
        try:
            for g in groups:
                target = associate(c, g, gruppo=group.get(g[0]), chi="sistema")
                c.execute("UPDATE nodi SET origine='automatico' WHERE id=? AND tipo='associazione'", (target,))
            if _settle_vehicles(c):
                pre = None                    # ingressi appena scritti: i doppioni si contano sullo stato nuovo
            pr = prune_objects(cfg, c, gruppo="veicoli", datasets=pre)
            c.execute("COMMIT")
        except Exception:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        drop_pruned_files(c, pr)            # dopo il COMMIT, nel Cestino
        if pr["immagini"]:
            log.info("elementi: %d doppioni di veicoli tolti (%d file nel Cestino)", pr["immagini"], pr["file"])
        _veh_sig = None if (groups or pr["immagini"]) else sig    # dopo un cambio si ricontrolla al giro dopo
    return {"gruppi": groups}


def aggregate_objects(cfg, apply=False, force=False) -> dict:
    """Accorpamento automatico degli OGGETTI (26/11, l'autore): identita' del gruppo «oggetti» sulla stessa telecamera, nello
    stesso punto (riquadri sovrapposti >= 0,6) e con lo stesso aspetto della zona (>= 0,7, ritaglio in grigi 24x48
    come la memoria della scena) diventano una sola associazione. Ogni immagine tiene il suo ID; annullabile.
    Non riunisce cio' che l'utente ha staccato a mano."""
    global _obj_sig
    import numpy as np
    from PIL import Image
    c = connect(cfg)
    roots = [r["id"] for r in c.execute("SELECT id FROM nodi WHERE padre IS NULL AND gruppo='oggetti' AND nota IS NULL")]
    sig = (len(roots), hash(tuple(sorted(roots))))
    if not force and sig == _obj_sig:
        return {"gruppi": []}
    detached = {r[0] for r in c.execute("SELECT nodo FROM audit WHERE azione='stacca' AND chi='utente' AND annullata=0")}
    items = []
    for rt in roots:
        for leaf in leaves(c, rt):
            if leaf in detached:
                continue
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
            if not r or not r["foto"] or not Path(r["foto"]).exists():
                continue
            d = json.loads(r["dati"] or "{}")
            b = d.get("riquadro_foto") or _frac(r["riquadro"], d)
            if not b or b[2] - b[0] <= 0 or b[3] - b[1] <= 0:
                continue
            try:
                im = Image.open(r["foto"]).convert("L")
                W, H = im.size
                x0, y0 = int(b[0] * W), int(b[1] * H)
                a = np.asarray(im.crop((x0, y0, max(x0 + 2, int(b[2] * W)), max(y0 + 2, int(b[3] * H)))).resize((24, 48)),
                               dtype=np.float32).ravel()
            except Exception:
                continue
            sd = float(a.std())
            if sd < 1e-3:
                continue
            items.append({"id": leaf, "root": rt, "cam": r["camera"], "box": b, "look": (a - a.mean()) / sd})

    def iou(x, y):
        ix = max(0.0, min(x[2], y[2]) - max(x[0], y[0]))
        iy = max(0.0, min(x[3], y[3]) - max(x[1], y[1]))
        i = ix * iy
        u = (x[2] - x[0]) * (x[3] - x[1]) + (y[2] - y[0]) * (y[3] - y[1]) - i
        return i / u if u > 0 else 0.0
    par = {i["root"]: i["root"] for i in items}
    splits = _user_splits(c)

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for k, x in enumerate(items):
        for y in items[k + 1:]:
            if x["cam"] == y["cam"] and find(x["root"]) != find(y["root"]) and iou(x["box"], y["box"]) >= OBJ_SAME_IOU \
                    and float(np.dot(x["look"], y["look"]) / len(x["look"])) >= OBJ_SAME_LOOK:
                ra, rb = find(x["root"]), find(y["root"])
                if _apart_groups(splits, {z for z in par if find(z) == ra}, {z for z in par if find(z) == rb}):
                    continue                    # l'utente aveva annullato l'associazione: restano separati
                par[ra] = rb
    comps: dict[str, list] = {}
    for rt in par:
        comps.setdefault(find(rt), []).append(rt)
    groups = [sorted(v) for v in comps.values() if len(v) > 1]
    if apply and groups:
        c.execute("BEGIN IMMEDIATE")
        try:
            for g in groups:
                target = associate(c, g, gruppo="oggetti", chi="sistema")
                c.execute("UPDATE nodi SET origine='automatico' WHERE id=? AND tipo='associazione'", (target,))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    if apply:                                   # i doppioni non si tengono (come farebbe il sistema da solo)
        pre = None if groups else _datasets(c, "oggetti")
        c.execute("BEGIN IMMEDIATE")
        try:
            pr = prune_objects(cfg, c, datasets=pre)
            c.execute("COMMIT")
        except Exception:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        drop_pruned_files(c, pr)            # dopo il COMMIT, nel Cestino
        if pr["immagini"]:
            log.info("elementi: %d doppioni di oggetti tolti (%d file nel Cestino)", pr["immagini"], pr["file"])
    if apply:
        _obj_sig = None if groups else sig      # dopo un accorpamento si ricontrolla al giro dopo
    return {"gruppi": groups}


# --------------------------------------------------------------------------- pagine dell'app (fase 3)
def _frac(box, dati: dict):
    """Riquadro in frazioni dell'immagine (None se sconosciuto)."""
    if not box:
        return None
    if isinstance(box, str):
        try:
            box = json.loads(box)
        except Exception:
            return None
    if dati.get("riquadro_frazioni") or max(box) <= 1.0:
        return [round(float(v), 4) for v in box]
    w, h = (dati.get("immagine") or [1920, 1080])[:2]
    return [round(max(0.0, min(1.0, v / (w if i % 2 == 0 else h))), 4) for i, v in enumerate(box)]


def _shown_prop(x: dict, d: dict) -> dict:
    """Proposta per l'app: «stimata» = proposta di solo gruppo senza una misura (il 0,9 di _group_props e' fisso, non
    una probabilita'): l'app non mostra la percentuale. Misura vera solo «Animale» da animale_simile (26/11)."""
    if not str(x.get("radice", "")).startswith("gruppo:"):
        return x
    measured = (x.get("radice") == "gruppo:animali" and d.get("animale_simile") is not None
                and abs(float(x.get("p") or 0) - float(d["animale_simile"])) < 1e-9)
    # nome della proposta nella lingua del programma (nell'archivio resta quello italiano di _group_props)
    shown = {"gruppo:animali": t("Animale"), "gruppo:oggetti": t("Oggetto fermo")}.get(x.get("radice"), x.get("nome"))
    return {**x, "nome": shown, "stimata": not measured}


def _det_view(c, r) -> dict:
    d = json.loads(r["dati"] or "{}")
    n = node(c, r["id"])
    root = node(c, root_of(c, r["id"]))
    # figura separata da una scena (esito:EV:K / :fK / :aK) senza riquadro della foto: il riquadro e' quello del
    # fotogramma all'istante t dello spezzone, NON della foto dell'evento (si ritaglia dal filmato)
    scene_fig = r["fonte"] == "sorveglianza" and (r["chiave"] or "").count(":") > 1
    on_photo = bool(d.get("riquadro_foto")) or not scene_fig
    fe = d.get("figure_estratte") or {}
    # prove gia' tolte (oggetti e animali imparati): resta la miniatura, che e' gia' il ritaglio della figura (30/11,
    # l'autore: nel confronto «Visualizza…» le immagini di un animale imparato erano riquadri vuoti)
    thumb = None
    if not (r["foto"] and Path(r["foto"]).exists()) and d.get("miniatura") and Path(d["miniatura"]).exists():
        thumb = d["miniatura"]
    box = d["riquadro_foto"] if d.get("riquadro_foto") else \
        (None if r["fonte"] == "sorveglianza" and "riquadro_foto" in d and not d.get("riquadro_frazioni")
         else _frac(r["riquadro"], d))
    return {"id": r["id"], "specie": n["specie"], "fonte": r["fonte"], "evento": r["evento"], "camera": r["camera"],
            "riquadro_su_foto": on_photo or thumb is not None,
            "figura_separata": thumb is None and not on_photo and d.get("t") is not None,
            "inizio": r["inizio"], "fine": r["fine"], "foto": thumb or r["foto"], "video": r["video"],
            "solo_miniatura": thumb is not None,
            "senza_immagine": not thumb and not (r["foto"] and Path(r["foto"]).exists())
                              and not (r["video"] and Path(r["video"]).exists()),
            "secondo": d.get("t") if d.get("t") is not None else r["video_secondo"],
            "riquadro": None if thumb else box, "radice": root["id"], "gruppo": root["gruppo"], "nome": root["nome"],
            "automatico": bool(root["automatico"]) or bool(n["automatico"]) or d.get("assegnata") == "sistema",
            # assegnazione automatica non ancora verificata dall'utente (verify_auto)
            "da_verificare": (d.get("assegnata") == "sistema"
                              or bool(root["gruppo"] and root["automatico"] and root["id"] == r["id"]))
                             and (thumb is not None or bool(r["foto"] and Path(r["foto"]).exists())
                                  or bool(r["video"] and Path(r["video"]).exists())),
            "verificata": (d.get("verificata") or {}).get("esito"),
            "proposte": [_shown_prop(x, d) for x in d.get("proposte") or []],
            "tipo_veicolo": d.get("tipo"), "targa": d.get("targa"), "colore": d.get("colore"), "animale": d.get("animale"),
            "verdetto": d.get("verdetto"), "figure": d.get("figure_max"), "responso": r["responso"],
            "descrizione": d.get("descrizione"), "buio": bool(r["buio"]) if r["buio"] is not None else None,
            "numero": d.get("figura"),
            # evento intero con piu' persone non ancora separate (la separazione gira col riconoscimento acceso); dopo un
            # errore si puo' riprovare dall'app
            "da_separare": bool(r["fonte"] == "sorveglianza" and r["chiave"].count(":") == 1 and (d.get("figure_max") or 0) > 1
                                and (not fe.get("versione") or fe.get("errore") or _figure_redo(d))
                                and d.get("verdetto") == "PERSONA" and r["video"] and Path(r["video"]).exists())}


def _figure_redo(d: dict) -> bool:
    """Separazione vecchia con piu' figure ma meno di due persone separate (elementi_figure.redo): da rifare."""
    import elementi_figure
    return elementi_figure.redo(d)


_prints_possible = None


def _not_person_candidate(r, d: dict) -> bool:
    """Rilevata come figura umana ma probabilmente altro: presenza dubbia dell'indagine, o evento non confermato con
    la proposta «Oggetto fermo» / «Animale». Si classifica come prima (insegna al sistema a non segnalarla piu')."""
    if _sure_person(r, d):
        return False
    # (anche l'evento non confermato che l'utente ha chiesto di classificare: di solito per dirlo oggetto o disturbo)
    return bool((r["fonte"] == "indagine" and (d.get("accertamento") or {}).get("stato") == "dubbia")
                or _group_props(d) or d.get("chiesta_da"))


def prints_possible() -> bool:
    global _prints_possible
    if _prints_possible is None:
        try:
            import fisionomia
            _prints_possible = bool(fisionomia.available())
        except Exception:
            _prints_possible = False
    return _prints_possible


def has_body_print(c, rid: str) -> bool:
    return c.execute("SELECT 1 FROM impronte WHERE rilevazione=? AND tipo='corpo'", (rid,)).fetchone() is not None


def presentable(c, r, d: dict | None = None) -> str:
    """UNA regola per «Da classificare» (10-11/12, l'autore), usata da pagina, conteggi, «Classifica…», file trattenuti
    e blocco dell'analisi: «si» = si presenta; «attesa» = una persona di cui l'impronta non e' ancora stata calcolata
    (arriva al giro dopo); «no» = non si presenta.
    - una PERSONA solo con un'impronta del corpo valida, senza eccezioni (neanche chiesta o rimessa li' dall'utente:
      classificata, non si potrebbe comunque riconoscere dopo);
    - veicoli, animali, oggetti fermi e presenze dubbie come prima: classificarli e' cio' che insegna al sistema a
      non segnalarli piu' (anche un oggetto o un animale puo' avere un'«impronta»: non basta a distinguerli).
    Senza i modelli dell'aspetto (ora obbligatori; qui solo per prudenza) la regola dell'impronta non vale."""
    d = json.loads(r["dati"] or "{}") if d is None else d
    if d.get("sostituita_da") or d.get("scartata_in_blocco") or d.get("non_riconoscibile"):
        return "no"
    n = node(c, r["id"])
    if not n or node(c, root_of(c, r["id"]))["gruppo"]:
        return "no"
    if n["specie"] != "persona" or _not_person_candidate(r, d) or not prints_possible():
        return "si"
    if d.get("impronta_corpo_mancante"):
        return "no"
    return "si" if has_body_print(c, r["id"]) else "attesa"


def to_classify(cfg, days: int | None = None) -> dict:
    """Eventi con rilevazioni da classificare (una scheda per evento; le presenze dell'indagine senza evento della
    sorveglianza sono schede a se'). Ultimi `days` giorni (TODO_DAYS); a parte i conteggi delle piu' vecchie
    (`piu_vecchie`) e di quelle con foto e filmato non piu' sul disco (`senza_file`: non si possono giudicare)."""
    c = connect(cfg)
    since = (dt.date.today() - dt.timedelta(days=days or TODO_DAYS)).isoformat()
    rows = c.execute("""SELECT r.* FROM rilevazioni r JOIN nodi n ON n.id=r.id
                        WHERE r.da_classificare=1 AND (r.inizio IS NULL OR r.inizio >= ?
                                                       OR r.dati LIKE '%"rimessa_il"%') ORDER BY r.inizio DESC""",
                     (since,)).fetchall()       # (anche quelle vecchie che l'utente ha appena tolto da un'identita')
    older = 0
    for r in c.execute("""SELECT * FROM rilevazioni WHERE da_classificare=1 AND inizio < ?
                          AND dati NOT LIKE '%"rimessa_il"%'""", (since,)).fetchall():
        older += presentable(c, r) == "si"
    cards: dict[str, dict] = {}
    nofiles = attesa = 0
    for r in rows:
        dr = json.loads(r["dati"] or "{}")
        st = presentable(c, r, dr)    # solo persone con l'impronta e veicoli (regola unica)
        if st != "si":
            attesa += st == "attesa"
            continue
        th = dr.get("miniatura")
        th = th if th and Path(th).exists() else None
        if not any(f and Path(f).exists() for f in (r["foto"], r["video"])) and not th:
            nofiles += 1              # cestinati o ruotati: l'archivio non cambia, la scheda non si mostra
            continue
        key = r["evento"] or r["id"]
        # foto e filmato ruotati ma resta la miniatura (un'immagine tolta da un'identita' dopo la rotazione): la
        # scheda si mostra con quella
        foto = r["foto"] if r["foto"] and Path(r["foto"]).exists() else th
        cd = cards.setdefault(key, {"scheda": key, "evento": r["evento"], "camera": r["camera"], "inizio": r["inizio"],
                                    "foto": foto, "video": r["video"] if r["video"] and Path(r["video"]).exists() else None,
                                    "rilevazioni": []})
        cd["rilevazioni"].append(_det_view(c, r))
    # nella scheda anche le figure gia' classificate dello stesso evento (per contesto, numerate insieme)
    for cd in cards.values():
        if cd["evento"]:
            have = {x["id"] for x in cd["rilevazioni"]}
            for r in c.execute("SELECT * FROM rilevazioni WHERE evento=?", (cd["evento"],)):
                if json.loads(r["dati"] or "{}").get("sostituita_da"):
                    continue
                if r["id"] not in have:
                    v = _det_view(c, r)
                    v["gia_classificata"] = True
                    cd["rilevazioni"].append(v)
        cd["rilevazioni"].sort(key=lambda v: (v["riquadro"] or [9])[0])
    out = sorted(cards.values(), key=lambda x: x["inizio"] or "", reverse=True)
    return {"schede": out, "totale": sum(1 for cd in out for v in cd["rilevazioni"] if not v.get("gia_classificata")),
            "giorni": days or TODO_DAYS, "piu_vecchie": older, "senza_file": nofiles, "in_attesa_di_impronta": attesa}


def event_target(cfg, ev: str) -> dict:
    """Dove aprire un evento nell'Analisi forense (app: «Classifica…» da Eventi e registrazioni, sola lettura): la sua
    scheda di «Da classificare» se ha ancora figure da classificare, altrimenti l'identita' della figura principale
    (prima le persone). `trovato` falso = evento non (ancora) nell'archivio."""
    c = connect(cfg)
    rows = [r for r in c.execute("SELECT * FROM rilevazioni WHERE evento=? ORDER BY chiave", (ev,)).fetchall()
            if not json.loads(r["dati"] or "{}").get("sostituita_da") and node(c, r["id"])]
    if not rows:
        return {"trovato": False, "evento": ev}
    roots = [(r, node(c, root_of(c, r["id"]))) for r in rows]
    states = [presentable(c, r) for r, root in roots if r["da_classificare"]]
    if "si" in states:
        return {"trovato": True, "evento": ev, "scheda": ev}
    if "attesa" in states:
        return {"trovato": True, "evento": ev, "scheda": None, "motivo": "attesa"}
    if not any(root["gruppo"] for _, root in roots) and \
            any(json.loads(r["dati"] or "{}").get("impronta_corpo_mancante") for r, _ in roots):
        return {"trovato": True, "evento": ev, "scheda": None, "motivo": "non_riconoscibile"}
    if not any(root["gruppo"] for _, root in roots) and \
            any(json.loads(r["dati"] or "{}").get("scartata_in_blocco") for r, _ in roots):
        return {"trovato": True, "evento": ev, "scheda": None, "motivo": "scartato"}
    if not any(root["gruppo"] for _, root in roots):
        # nell'archivio ma mai chiesto (non sembrava una persona, oggetto fermo gia' noto): niente scheda ne' identita'
        return {"trovato": True, "evento": ev, "scheda": None, "motivo": "non_chiesto"}
    r, root = next(((r, root) for r, root in roots if root["gruppo"] and node(c, r["id"])["specie"] == "persona"),
                   next(((r, root) for r, root in roots if root["gruppo"]), roots[0]))
    return {"trovato": True, "evento": ev, "scheda": None, "radice": root["id"], "gruppo": root["gruppo"],
            "specie": root["specie"] or node(c, r["id"])["specie"]}


def ask_event(cfg, ev: str, chi="utente") -> dict:
    """«Classifica…» su un evento che il SISTEMA non aveva chiesto di classificare (non gli sembrava una persona, o un
    oggetto fermo gia' noto): l'utente puo' classificarlo lo stesso, quindi le sue rilevazioni entrano in «Da
    classificare» (10/12, l'autore: scartato dal sistema = ancora classificabile; scartato dall'utente = scartato e
    basta, `scartata_in_blocco` non si riapre). Ritorna la scheda da aprire."""
    c = connect(cfg)
    c.execute("BEGIN IMMEDIATE")
    try:
        n = 0
        for r in c.execute("SELECT * FROM rilevazioni WHERE evento=?", (ev,)).fetchall():
            d = json.loads(r["dati"] or "{}")
            if d.get("sostituita_da") or d.get("scartata_in_blocco") or not node(c, r["id"]) \
                    or node(c, root_of(c, r["id"]))["gruppo"] or r["da_classificare"] or not _has_source(r):
                continue
            if node(c, r["id"])["specie"] == "persona" and d.get("impronta_corpo_mancante") \
                    and not _not_person_candidate(r, d):
                continue              # una figura senza impronta non si classifica
            d["chiesta_da"] = chi
            c.execute("UPDATE rilevazioni SET da_classificare=1, dati=? WHERE id=?", (_j(d), r["id"]))
            audit(c, chi, "detto", "da classificare", r["id"], {"da_classificare": 0}, {"da_classificare": 1})
            n += 1
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    return {"evento": ev, "chieste": n, "scheda": ev if n else None}


def todo_count(cfg, days: int | None = None) -> int:
    """Rilevazioni da classificare: stessa finestra della pagina (TODO_DAYS) per barra, finestra e promemoria."""
    return to_classify(cfg, days or TODO_DAYS)["totale"]


def names(cfg, specie: str | None = None) -> list[dict]:
    c = connect(cfg)
    q = "SELECT id, specie, gruppo, nome FROM nodi WHERE padre IS NULL AND nome IS NOT NULL AND (nota IS NULL OR nota != 'archiviata')"
    out = [dict(r) for r in c.execute(q + (" AND specie=?" if specie else "") + " ORDER BY nome", (specie,) if specie else ())]
    return out


def _classify_item(c, it: dict, chi="utente") -> str:
    """Una classificazione {id, gruppo, nome?, radice?} dentro una transazione gia' aperta (classify, verify_auto)."""
    rid, g, nm = it["id"], it.get("gruppo"), (it.get("nome") or "").strip() or None
    if g and g not in GRUPPI:
        raise ValueError(t("gruppo non valido: {g}", g=g))
    tgt = it.get("radice")
    if tgt and tgt.startswith("gruppo:"):     # proposta di solo gruppo (es. «Oggetto fermo»)
        tgt = None
    if g == NOISE:
        tgt, nm = None, None                  # un disturbo non e' un'identita': niente nome, niente unione
    # specie in cui cercare il nome: dal gruppo scelto (30/11: una figura presa dal rilevatore per un animale e
    # messa fra i vicini cercava il nome fra gli animali e creava un'identita' nuova invece di unirsi al vicino)
    base = node(c, rid)["specie"]
    sp = GRUPPO_SPECIE.get(g) or ("veicolo" if base == "veicolo" else
                                  "persona" if g in ("familiari", "vicini", "sconosciuti") else base)
    by_name = False
    if not tgt and nm:
        by_name = True
        hit = c.execute("""SELECT id FROM nodi WHERE padre IS NULL AND lower(nome)=lower(?) AND specie=? AND id!=?
                           ORDER BY tipo='associazione' DESC LIMIT 1""", (nm, sp, root_of(c, rid))).fetchone()
        tgt = hit["id"] if hit else None
    if tgt:
        tn = node(c, root_of(c, tgt))
        if tn["tipo"] != "associazione":
            associate(c, [tn["id"]], chi=chi)
        root = associate(c, [rid, tn["id"]], chi=chi)
        if by_name and tn["gruppo"]:
            g = tn["gruppo"]          # il nome indica un'identita' esistente: resta nel suo gruppo
        keep = tn["nome"] if tn["nome"] and (not nm or nm.lower() == tn["nome"].lower()) else nm
        if (g and g != tn["gruppo"]) or keep != tn["nome"]:
            set_label(c, root, g or tn["gruppo"], keep, chi=chi)
    else:
        set_label(c, rid, g, nm, chi=chi)
    r = c.execute("SELECT fonte, dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    dd = json.loads(r["dati"] or "{}")
    dd.pop("assegnata", None)
    # classificata di nuovo (staccata o spostata): nel dataset dove arriva si valuta da capo, come ogni immagine
    # messa dall'utente. L'appartenenza di prima resta da parte: annullando lo stacco torna dov'era
    if isinstance(dd.get("in_dataset"), dict):
        dd["in_dataset_prima"] = dd.pop("in_dataset")
    dd.pop("fuori_dataset", None)
    if g == "oggetti" and r["fonte"] in ("sorveglianza", "indagine"):
        dd["da_insegnare"] = True
    c.execute("UPDATE rilevazioni SET da_classificare=0, dati=? WHERE id=?", (_j(dd), rid))
    return rid


def classify(cfg, items: list[dict], chi="utente") -> dict:
    """Classificazioni della pagina Da classificare: [{id, gruppo, nome?, radice?}]. Con un nome gia' usato (stessa
    specie) o con una proposta scelta (radice) la rilevazione entra in quell'identita'."""
    c = connect(cfg)
    c.execute("BEGIN IMMEDIATE")
    done = []
    try:
        # modifiche di questa chiamata (per «Annulla» nell'app: --annulla con questi numeri, dal piu' recente)
        first = c.execute("SELECT COALESCE(MAX(n), 0) FROM audit").fetchone()[0]
        for it in items:
            rid = _classify_item(c, it, chi)
            _need_image(cfg, c, rid)      # mai un'identita' senza immagine; la miniatura nasce qui
            done.append(rid)
        ns = [r[0] for r in c.execute("SELECT n FROM audit WHERE n>? AND azione IN ('associa','etichetta') ORDER BY n",
                                      (first,))]
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    out = discarded_now(cfg, done)
    return {"classificate": done, "audit": ns + out["audit"], "scartate": out["scartate"]}


def move_images(cfg, dest: str, ids: list, chi="utente") -> dict:
    """Sposta una o piu' immagini in un altro elemento (11/12: trascinate sull'elenco). Come staccarle e riclassificarle
    li': ognuna esce dalla sua identita' ed entra in quella di destinazione, come classificazione dell'utente. Tutte o
    nessuna; annullabile con i numeri restituiti."""
    c = connect(cfg)
    c.execute("BEGIN IMMEDIATE")
    try:
        first = c.execute("SELECT COALESCE(MAX(n), 0) FROM audit").fetchone()[0]
        droot = root_of(c, dest)
        dn = node(c, droot)
        if not dn or not dn["gruppo"]:
            raise ValueError(t("la destinazione non e' un elemento classificato"))
        done = []
        for rid in ids:
            if not c.execute("SELECT 1 FROM rilevazioni WHERE id=?", (rid,)).fetchone():
                raise ValueError(t("si spostano solo immagini"))
            if root_of(c, rid) == root_of(c, dest):
                continue
            if node(c, rid)["padre"]:
                detach(c, rid, chi)
            droot = root_of(c, dest)              # (la destinazione puo' essere diventata un'associazione)
            _set_dati(c, rid, assegnata=None, automatica_rifiutata=None)
            _classify_item(c, {"id": rid, "gruppo": dn["gruppo"], "radice": droot}, chi)
            _need_image(cfg, c, rid)
            done.append(rid)
        ns = [r[0] for r in c.execute("SELECT n FROM audit WHERE n>? ORDER BY n", (first,))]
        c.execute("COMMIT")
    except Exception:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    out = discarded_now(cfg, done)
    return {"spostate": done, "radice": root_of(c, dest), "audit": ns + out["audit"], "scartate": out["scartate"]}


def discarded_now(cfg, ids: list) -> dict:
    """Dopo un'assegnazione fatta dall'utente: i dataset si assestano SUBITO, ma niente viene tolto dal disco (lo fa
    il giro, dopo DATASET_GRACE_S). `scartate`: le immagini finite in un dataset PIENO che non lo migliorano e quindi
    non entrate (l'app lo dice); `audit`: le uscite di chi ha fatto posto, da annullare insieme alla classificazione."""
    try:
        settle_vehicle_datasets(cfg, force=True, prune=False)
        return {"scartate": [x for x in ids if x in _last_rejected], "audit": list(_last_audit)}
    except Exception as e:
        log.warning("elementi: dataset non assestati dopo la classificazione: %s", e)
        return {"scartate": [], "audit": []}


def _portrait_view(c, r) -> tuple | None:
    """(chiave di scelta, {foto, riquadro}) di una rilevazione come anteprima, o None se non ha piu' un'immagine.
    Foto dell'evento ancora sul disco: con il riquadro della figura; altrimenti la miniatura (gia' il ritaglio)."""
    d = json.loads(r["dati"] or "{}")
    if d.get("sostituita_da"):
        return None
    th = d.get("miniatura") if d.get("miniatura") and Path(d["miniatura"]).exists() else None
    if not (r["foto"] and Path(r["foto"]).exists()):
        return ((bool(th), False, False, False, False, 0.0, r["inizio"] or ""), {"foto": th, "riquadro": None}) if th else None
    scene_fig = r["fonte"] == "sorveglianza" and (r["chiave"] or "").count(":") > 1 and not d.get("riquadro_foto")
    box = d.get("riquadro_foto") or (None if ("riquadro_foto" in d or scene_fig) else _frac(r["riquadro"], d))
    inner = bool(box) and box[0] > 0.005 and box[2] < 0.995
    area = (box[2] - box[0]) * (box[3] - box[1]) if box else 0.0
    # prima le immagini con la miniatura (restano: l'anteprima non cambia quando la foto ruota)
    k = (bool(th), True, bool(d.get("riquadro_foto")) and d.get("figure_max") == 1, bool(box), inner, round(area, 4),
         r["inizio"] or "")
    return k, {"foto": r["foto"], "riquadro": box}


def portrait_of(c, nid: str) -> dict | None:
    """Anteprima dell'identita' (1/12, l'autore): l'immagine scelta dall'utente (attributo «ritratto» della radice) se e'
    ancora dell'identita' e ha un'immagine; altrimenti quella che il sistema giudica migliore: prima quelle con la
    miniatura (non cambiano quando la foto dell'evento ruota), poi foto con una figura sola e riquadro che non tocca il
    bordo, piu' grande, piu' recente. Le figure separate senza riquadro della foto danno la foto intera; gli eventi
    sostituiti dalle figure non contano. {foto, riquadro, id, scelta}."""
    rid = root_of(c, nid)
    mine = leaves(c, nid)
    ch = c.execute("SELECT valore FROM attributi WHERE id=? AND chiave='ritratto'", (rid,)).fetchone()
    if ch and ch[0] in mine:
        r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (ch[0],)).fetchone()
        v = _portrait_view(c, r) if r else None
        if v:
            return {**v[1], "id": ch[0], "scelta": True}
    best = None
    for leaf in mine:
        r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
        v = _portrait_view(c, r) if r else None
        if v and (best is None or v[0] > best[0]):
            best = (v[0], {**v[1], "id": leaf, "scelta": False})
    return best[1] if best else None


def set_portrait(c, nid: str, rid_img: str, chi="utente") -> int:
    """Sceglie l'immagine `rid_img` come anteprima dell'identita' di `nid` (annullabile dalle modifiche)."""
    root = root_of(c, nid)
    if rid_img not in leaves(c, root):
        raise ValueError(t("l'immagine non e' di questa identita'"))
    r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid_img,)).fetchone()
    if not r or not _portrait_view(c, r):
        raise ValueError(t("l'immagine non e' piu' disponibile"))
    return set_attr(c, root, "ritratto", rid_img, chi=chi)


SPECIE_PAGINA = {"persone": ("persona", None), "veicoli": ("veicolo", None), "animali": (None, "animali"),
                 "oggetti": (None, "oggetti"),
                 # (11/12) scheda «Elementi che non generano eventi»: animali e oggetti insieme, il gruppo e' un filtro
                 "imparati": (None, ("animali", "oggetti"))}


def page(cfg, which: str) -> dict:
    """Identita' di una pagina (Persone / Veicoli / Animali / Oggetti): radici classificate o aggregate dal sistema."""
    c = connect(cfg)
    sp, g = SPECIE_PAGINA[which]
    if isinstance(g, tuple):
        rows = c.execute(f"SELECT * FROM nodi WHERE padre IS NULL AND gruppo IN ({','.join('?' * len(g))})", g).fetchall()
    elif g:
        rows = c.execute("SELECT * FROM nodi WHERE padre IS NULL AND gruppo=?", (g,)).fetchall()
    else:
        rows = c.execute("""SELECT * FROM nodi WHERE padre IS NULL AND specie=?
                            AND ((gruppo IS NOT NULL AND gruppo NOT IN ('animali','oggetti','disturbi'))
                                 OR (tipo='associazione' AND COALESCE(gruppo, '') != 'disturbi'))""",
                         (sp,)).fetchall()
    out = []
    for n in rows:
        lv = leaves(c, n["id"])
        if lv:              # come nel dettaglio: l'evento sostituito dalle sue figure non conta come passaggio
            lv = [x[0] for x in c.execute(f"SELECT id, dati FROM rilevazioni WHERE id IN ({','.join('?' * len(lv))})", lv)
                  if not json.loads(x[1] or "{}").get("sostituita_da")]
        if lv and not has_image(c, n["id"]):
            continue        # senza piu' nessuna immagine non si riconosce: non si mostra (--pulisci-senza-immagine)
        if lv and not n["gruppo"] and not c.execute(
                f"SELECT 1 FROM rilevazioni WHERE da_classificare=1 AND id IN ({','.join('?' * len(lv))})", lv).fetchone():
            continue        # raggruppate dal sistema ma senza piu' niente da decidere (es. scartate in blocco): non e' un'identita'
        if not lv and not n["nome"]:
            # niente da mostrare: evento intero sostituito dalle sue figure (classificate a parte) o associazione vuota
            continue
        times = [r[0] for r in c.execute(f"SELECT inizio FROM rilevazioni WHERE id IN ({','.join('?' * len(lv))}) AND inizio IS NOT NULL",
                                          lv)] if lv else []
        cams = sorted({r[0] for r in c.execute(f"SELECT camera FROM rilevazioni WHERE id IN ({','.join('?' * len(lv))})", lv)}) if lv else []
        to_check = sum(1 for x in lv if is_auto(c, x)) if lv else 0
        out.append({"id": n["id"], "tipo": n["tipo"], "specie": n["specie"], "gruppo": n["gruppo"], "nome": n["nome"],
                    "da_verificare": to_check,
                    "automatico": bool(n["automatico"]), "archiviata": n["nota"] == "archiviata", "passaggi": len(lv),
                    "figli": c.execute("SELECT COUNT(*) FROM nodi WHERE padre=?", (n["id"],)).fetchone()[0],
                    "primo": min(times) if times else None, "ultimo": max(times) if times else None, "telecamere": cams,
                    "ritratto": portrait_of(c, n["id"])})
    # per gruppo; prima quelle con un nome (in ordine alfabetico), poi le senza nome dalla piu' recente
    out.sort(key=lambda x: x["ultimo"] or "", reverse=True)
    out.sort(key=lambda x: (x["gruppo"] is None, GRUPPI.index(x["gruppo"]) if x["gruppo"] in GRUPPI else 9,
                            x["nome"] is None, (x["nome"] or "").lower()))
    return {"pagina": which, "identita": out}


def detail(cfg, nid: str) -> dict:
    c = connect(cfg)
    rid = root_of(c, nid)
    n = node(c, rid)

    def tree(x):
        nn = node(c, x)
        return {"id": x, "tipo": nn["tipo"], "nome": nn["nome"], "gruppo": nn["gruppo"], "automatico": bool(nn["automatico"]),
                "origine": nn["origine"], "figli": [tree(ch["id"]) for ch in children(c, x)]}
    dets = []
    rows = []
    for leaf in leaves(c, rid):
        r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
        if r and not json.loads(r["dati"] or "{}").get("sostituita_da"):
            rows.append(r)
            v = _det_view(c, r)
            v["padre"] = node(c, leaf)["padre"]
            v["insieme"] = [x["nome"] or _group_word(x["gruppo"], t("da classificare")).lower()
                            for x in scene_of(c, r["evento"]) if x["rilevazione"] != r["id"]] \
                if r["chiave"] and r["chiave"].count(":") > 1 else []
            dets.append(v)
    dets.sort(key=lambda v: v["inizio"] or "", reverse=True)
    # modifiche fatte da te o dal sistema (non la migrazione), anche le immagini staccate da questa identita'
    sub = [rid] + [x["id"] for x in c.execute("SELECT id FROM nodi WHERE padre=?", (rid,))]
    aud = [dict(a) for a in c.execute(f"""SELECT * FROM audit WHERE annullata=0 AND chi != 'migrazione'
                                          AND azione IN ('associa','etichetta','stacca','attributo')
                                          AND (nodo IN ({','.join('?' * (len(dets) + 1))})
                                               OR (azione='stacca' AND prima IN ({','.join('?' * len(sub))})))
                                          ORDER BY n DESC LIMIT 30""",
                                       [rid] + [d["id"] for d in dets] + [json.dumps({"padre": x}) for x in sub])]
    prof = c.execute("SELECT dati FROM profili WHERE id=?", (rid,)).fetchone()
    prof = json.loads(prof[0]) if prof else None
    if prof is not None:
        # il profilo e' dell'analisi giornaliera; cio' che sa la memoria della scena si legge adesso (un oggetto
        # insegnato o dimenticato oggi), e le voci degli oggetti non valgono per un'identita' che non lo e' piu'
        if n["specie"] == "oggetto" or n["gruppo"] == "oggetti":
            prof.update(scene_info(rows))
        else:
            for k in SCENE_KEYS:
                prof.pop(k, None)
    ds = None
    if n["specie"] == "persona" and n["gruppo"] not in ("oggetti", "animali", NOISE):
        keep = dataset_ids(cfg, c)
        for v in dets:
            v["nel_dataset"] = v["id"] in keep
        dets.sort(key=lambda v: not v["nel_dataset"])
    if (n["gruppo"] in ("oggetti", "animali") or n["specie"] == "veicolo") and len(dets) > 1:
        ds = object_dataset(c, rid)
        keep = set(ds["immagini"])
        for v in dets:
            v["nel_dataset"] = v["id"] in keep
        dets.sort(key=lambda v: not v["nel_dataset"])
    # dalla piu' sicura alla meno sicura (10/12): prima quelle usate per riconoscere, dentro ogni parte per
    # somiglianza con le altre immagini dell'identita'; quelle non confrontabili in fondo, le piu' recenti prima
    if n["gruppo"] and n["gruppo"] != NOISE and len(dets) > 1:
        try:
            ms = match_scores(cfg, c, rid)
        except Exception:
            ms = {}
        for v in dets:
            m = ms.get(v["id"])
            v["somiglianza"] = m["s"] if m else None
            v["poco_simile"] = bool(m and m["poco"])
        dets.sort(key=lambda v: v["inizio"] or "", reverse=True)
        dets.sort(key=lambda v: (not v.get("nel_dataset", True), v["somiglianza"] is None, -(v["somiglianza"] or 0.0)))
    return {"id": rid, "tipo": n["tipo"], "specie": n["specie"], "gruppo": n["gruppo"], "nome": n["nome"],
            "attributi": attrs(c, rid),
            "automatico": bool(n["automatico"]) or n["origine"] == "automatico", "albero": tree(rid), "rilevazioni": dets,
            "audit": aud, "profilo": prof, "dataset": ds, "ritratto": portrait_of(c, rid)}


MATCH_LOW = {"persona": 0.5, "aspetto": 0.55, "zona": 0.5}     # sotto: «somiglia poco alle altre»


def match_scores(cfg, c, rid: str) -> dict:
    """Quanto ogni immagine dell'identita' `rid` somiglia alle ALTRE sue immagini (10/12, l'autore: nella pagina
    dell'identita' le immagini vanno dalla piu' sicura alla meno sicura, cosi' quelle da togliere si trovano in
    fondo). Media delle 3 somiglianze piu' alte con le altre immagini (i vestiti e la luce cambiano: conta somigliare
    ad alcune, non a tutte). {id: {"s": 0..1, "poco": bool}}; chi non ha un'impronta o e' sola non compare."""
    n = node(c, rid)
    mine = set(leaves(c, rid))
    pairs: dict[str, list] = {}

    def add(a, b, s):
        if s is not None:
            pairs.setdefault(a, []).append(float(s))
            pairs.setdefault(b, []).append(float(s))
    if n["gruppo"] == "oggetti" or (n["specie"] == "oggetto" and n["gruppo"] != "animali"):
        import numpy as np
        kind = "zona"
        fs = []
        for x in mine:
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (x,)).fetchone()
            f = _zone_features(r) if r and not json.loads(r["dati"] or "{}").get("sostituita_da") else None
            if f is not None:
                fs.append((x, f))
        for i, (a, fa) in enumerate(fs):
            for b, fb in fs[i + 1:]:
                if fa["ir"] == fb["ir"]:
                    add(a, b, max(0.0, float(np.dot(fa["look"], fb["look"]) / len(fa["look"]))))
    elif n["gruppo"] == "animali" or n["specie"] == "veicolo":
        import veicoli
        kind = "aspetto"
        ps = [(x, p) for x in mine for p in [_aspect_print(c, x)] if p and "forma" in p]
        for i, (a, pa) in enumerate(ps):
            for b, pb in ps[i + 1:]:
                add(a, b, veicoli.aspect_similarity(pa, pb))
    else:
        kind = "persona"
        its = [o for o in _person_items(cfg, c) if o["id"] in mine]
        for i, a in enumerate(its):
            for b in its[i + 1:]:
                if a["ir"] == b["ir"]:
                    add(a["id"], b["id"], _prob(a, b, a["day"] == b["day"]))
    out = {}
    for x, ss in pairs.items():
        s = sum(sorted(ss, reverse=True)[:3]) / min(3, len(ss))
        out[x] = {"s": round(s, 3), "poco": s < MATCH_LOW[kind]}
    return out


def _shown_root(c, rid: str) -> bool:
    """Radice che compare nelle pagine (classificata o associazione): le rilevazioni sole non classificate restano in
    «Da classificare» con le loro proposte, non fra le «simili»."""
    n = node(c, rid)
    return bool(n and (n["gruppo"] or n["tipo"] == "associazione"))


def similar_roots(cfg, nid: str, top: int = 8) -> list[dict]:
    """Identita' simili a un'altra (persone: media delle migliori probabilita' fra i passaggi), per «Associa a…»."""
    import fisionomia
    c = connect(cfg)
    rid = root_of(c, nid)
    sp = node(c, rid)["specie"]
    if sp in ("animale", "veicolo"):
        import veicoli
        items = _aspect_items(cfg, c, sp)
        mine = [i for i in items if i["root"] == rid]
        best: dict[str, float] = {}
        for o in items:
            if o["root"] == rid or not _shown_root(c, o["root"]):
                continue
            for m in mine:
                s = veicoli.aspect_similarity(m["p"], o["p"]) or 0.0
                if sp == "veicolo" and _plate_close(m.get("targa"), o.get("targa")):
                    s = 1.0
                best[o["root"]] = max(best.get(o["root"], 0.0), s)
        out = [{"id": r, "nome": node(c, r)["nome"], "gruppo": node(c, r)["gruppo"], "p": round(p, 3)} for r, p in best.items()]
        return sorted(out, key=lambda x: -x["p"])[:top]
    items = _person_items(cfg, c)
    mine = [i for i in items if i["root"] == rid]
    by: dict[str, list] = {}
    for o in items:
        if o["root"] == rid or not _shown_root(c, o["root"]):
            continue
        ps = [_prob(m, o, m["day"] == o["day"]) for m in mine if m["ir"] == o["ir"]]
        if ps:
            by.setdefault(o["root"], []).append(max(ps))
    out = []
    for r, ps in by.items():
        nn = node(c, r)
        ps.sort(reverse=True)
        out.append({"id": r, "nome": nn["nome"], "gruppo": nn["gruppo"], "p": round(sum(ps[:3]) / min(3, len(ps)), 3)})
    return sorted(out, key=lambda x: -x["p"])[:top]


def frame(cfg, rid: str) -> str | None:
    """Fotogramma dello spezzone all'istante della rilevazione (eventi con piu' figure), in $TMPDIR/sentiavms-elementi."""
    import subprocess
    c = connect(cfg)
    v = _det_view(c, c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid,)).fetchone())
    if not v["video"] or v["secondo"] is None:
        return v["foto"]
    d = _tmp_dir()
    out = d / f"{hashlib.sha1((v['video'] + str(v['secondo'])).encode()).hexdigest()[:16]}.jpg"
    if not out.exists():
        subprocess.run([percorsi.ffmpeg(), "-v", "error", "-ss", str(v["secondo"]), "-i", v["video"], "-frames:v", "1",
                        "-vf", "scale=1920:-2", "-y", str(out)], timeout=30)
    # senza fotogramma niente foto dell'evento al suo posto: i riquadri di quell'istante finirebbero nel punto sbagliato
    return str(out) if out.exists() else None


def _tmp_dir() -> Path:
    """Cartella dei fotogrammi e ritagli (si rifanno a richiesta): tolti quelli di oltre un giorno."""
    import tempfile
    d = Path(tempfile.gettempdir()) / "sentiavms-elementi"
    d.mkdir(exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    lim = time.time() - 86400
    for f in d.glob("*.jpg"):
        try:
            if f.stat().st_mtime < lim:
                f.unlink()
        except OSError:
            pass
    return d


def scene_of(c, evento: str | None) -> list[dict]:
    """Contesto di una scena con piu' figure (26/11, l'autore): tutte le figure separate dello stesso evento, ognuna con
    numero, posizione (riquadro in frazioni), istante nello spezzone e identita'. Vuota se l'evento ha una figura."""
    if not evento:
        return []
    out = []
    for r in c.execute("SELECT * FROM rilevazioni WHERE evento=? AND (chiave LIKE ? OR chiave LIKE ?) ORDER BY chiave",
                       (evento, f"esito:{evento}:f%", f"esito:{evento}:a%")):
        d = json.loads(r["dati"] or "{}")
        if d.get("sostituita_da"):
            continue
        root = node(c, root_of(c, r["id"]))
        out.append({"rilevazione": r["id"], "specie": node(c, r["id"])["specie"], "numero": d.get("figura"),
                    "riquadro": _frac(r["riquadro"], d), "t": d.get("t"), "radice": root["id"], "gruppo": root["gruppo"],
                    "nome": display_name(root) if is_identity(root) else None})
    if len(out) < 2:
        return []
    pn = [x for x in out if x["specie"] == "persona"]
    k = max([x["numero"] or 0 for x in pn] + [0])
    for x in sorted((x for x in out if not x["numero"]), key=lambda x: (x["riquadro"] or [0])[0]):
        k += 1
        x["numero"] = k
    return sorted(out, key=lambda x: x["numero"])


def attach_scenes(c) -> int:
    """Contesto salvato su ogni figura e sull'evento intero (chi c'era insieme, dove, quando): una volta per scena."""
    n = 0
    evs = [r[0] for r in c.execute("""SELECT DISTINCT evento FROM rilevazioni WHERE fonte='sorveglianza'
                                       AND (chiave LIKE 'esito:%:f%' OR chiave LIKE 'esito:%:a%')""")]
    for ev in evs:
        sc = scene_of(c, ev)
        if not sc:
            continue
        snap = [{k: x[k] for k in ("rilevazione", "specie", "numero", "riquadro", "t")} for x in sc]
        for r in c.execute("SELECT id, dati FROM rilevazioni WHERE evento=?", (ev,)).fetchall():
            d = json.loads(r["dati"] or "{}")
            if d.get("scena") != snap:
                d["scena"] = snap
                c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), r["id"]))
                n += 1
    return n


def crop(cfg, rid: str) -> str | None:
    """Ritaglio della figura dal fotogramma NATIVO dello spezzone all'istante della figura (scene con piu' persone:
    si classifica guardando la singola persona), in $TMPDIR/sentiavms-elementi."""
    import subprocess
    c = connect(cfg)
    v = _det_view(c, c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid,)).fetchone())
    b = v["riquadro"]
    if not b or not v["video"] or v["secondo"] is None:
        return None
    w, h = b[2] - b[0], b[3] - b[1]
    m = max(w * 16 / 9, h) * 0.25          # margine: un po' di contesto attorno alla persona
    x0, y0 = max(0.0, b[0] - m * 9 / 16), max(0.0, b[1] - m)
    x1, y1 = min(1.0, b[2] + m * 9 / 16), min(1.0, b[3] + m)
    d = _tmp_dir()
    out = d / f"r_{hashlib.sha1((v['video'] + str(v['secondo']) + str(b)).encode()).hexdigest()[:16]}.jpg"
    if not out.exists():
        vf = f"crop=iw*{x1 - x0:.4f}:ih*{y1 - y0:.4f}:iw*{x0:.4f}:ih*{y0:.4f},scale='max(iw,480)':-2:flags=lanczos"
        subprocess.run([percorsi.ffmpeg(), "-v", "error", "-ss", str(v["secondo"]), "-i", v["video"],
                        "-frames:v", "1", "-vf", vf, "-q:v", "2", "-y", str(out)], timeout=30)
    return str(out) if out.exists() else None


# --------------------------------------------------------------------------- per l'assistente (5/12)
def _font(size: int):
    from PIL import ImageFont
    for f in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _video_info(video: str) -> tuple[float | None, int | None]:
    """(durata in s, altezza in pixel) del filmato."""
    import subprocess
    try:
        out = subprocess.run([percorsi.ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=height:format=duration", "-of", "json", video], capture_output=True, text=True,
                             timeout=20).stdout
        j = json.loads(out or "{}")
        dur = float((j.get("format") or {}).get("duration") or 0) or None
        h = int(((j.get("streams") or [{}])[0]).get("height") or 0) or None
        return dur, h
    except Exception:
        return None, None


def sequence(cfg, rid: str, n: int = 8, step: float | None = None, margin: float = 1.5) -> dict:
    """La figura di una rilevazione INGRANDITA nel tempo: n istanti del filmato intorno all'istante della figura,
    ritagliati sulla sua zona alla risoluzione nativa e messi in una sola immagine numerata (per decidere su una
    macchia piccola senza n fotogrammi interi rimpiccioliti). Zona = riquadro allargato di `margin` volte il suo lato
    per parte (la figura puo' muoversi)."""
    import subprocess
    from PIL import Image, ImageDraw
    c = connect(cfg)
    r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    if r is None:
        raise ValueError(f"rilevazione {rid} inesistente")
    v = _det_view(c, r)
    if not v["video"] or not Path(v["video"]).exists():
        raise ValueError("il filmato di questa rilevazione non c'e' piu' (resta solo l'immagine: usa archivio_immagine)")
    b = v["riquadro"]
    t0 = v["secondo"]
    if not b or t0 is None:
        raise ValueError("questa rilevazione non ha la posizione della figura nel filmato: usa archivio_immagine")
    dur, h_nat = _video_info(v["video"])
    n = max(2, min(int(n or 8), 16))
    step = float(step) if step else (0.5 if (dur or 0) < 20 else 1.0)
    times = [t0 + (i - (n - 1) / 2) * step for i in range(n)]
    lo, hi = 0.0, max(0.0, (dur or t0 + n * step) - 0.1)
    if times[0] < lo:
        times = [t - times[0] for t in times]
    if times[-1] > hi:
        times = [t - (times[-1] - hi) for t in times]
    times = [round(min(max(t, lo), hi), 2) for t in times]
    w, h = b[2] - b[0], b[3] - b[1]
    mx, my = max(w * margin, 0.04), max(h * margin, 0.06)
    x0, y0, x1, y1 = max(0.0, b[0] - mx), max(0.0, b[1] - my), min(1.0, b[2] + mx), min(1.0, b[3] + my)
    d = _tmp_dir()
    tiles = []
    for i, t in enumerate(times):
        f = d / f"s_{hashlib.sha1((v['video'] + f'{t:.2f}' + str((x0, y0, x1, y1))).encode()).hexdigest()[:16]}.png"
        if not f.exists():
            vf = f"crop=iw*{x1 - x0:.4f}:ih*{y1 - y0:.4f}:iw*{x0:.4f}:ih*{y0:.4f}"
            subprocess.run([percorsi.ffmpeg(), "-v", "error", "-ss", f"{t:.2f}", "-i", v["video"], "-frames:v", "1",
                            "-vf", vf, "-y", str(f)], timeout=30)
        if f.exists():
            tiles.append((i + 1, t, Image.open(f).convert("RGB")))
    if not tiles:
        raise ValueError("fotogrammi non estratti dal filmato")
    side = 360                                   # lato di un tassello: ingrandimento lanczos dei pixel nativi
    cols = min(4, len(tiles))
    rows = (len(tiles) + cols - 1) // cols
    ar = tiles[0][2].width / max(1, tiles[0][2].height)
    tw, th = (side, int(side / ar)) if ar >= 1 else (int(side * ar), side)
    sheet = Image.new("RGB", (cols * (tw + 6) + 6, rows * (th + 6) + 6), (25, 25, 25))
    dr = ImageDraw.Draw(sheet)
    fnt = _font(22)
    # riquadro originale dentro il tassello (dove era la figura all'istante della rilevazione)
    bx = ((b[0] - x0) / (x1 - x0), (b[1] - y0) / (y1 - y0), (b[2] - x0) / (x1 - x0), (b[3] - y0) / (y1 - y0))
    near = min(range(len(tiles)), key=lambda k: abs(tiles[k][1] - t0))
    for k, (num, t, im) in enumerate(tiles):
        cx, cy = 6 + (k % cols) * (tw + 6), 6 + (k // cols) * (th + 6)
        sheet.paste(im.resize((tw, th), Image.LANCZOS), (cx, cy))
        if k == near:
            dr.rectangle((cx + bx[0] * tw, cy + bx[1] * th, cx + bx[2] * tw, cy + bx[3] * th), outline=(255, 60, 60), width=2)
        dr.rectangle((cx, cy, cx + 112, cy + 30), fill=(0, 0, 0))
        dr.text((cx + 6, cy + 3), f"{num}  {t:.1f}s", fill=(255, 255, 255), font=fnt)
    out = d / f"seq_{hashlib.sha1((rid + str(times)).encode()).hexdigest()[:16]}.jpg"
    sheet.save(out, quality=88)
    px = int(round(h * h_nat)) if h_nat else None
    note = None
    if px is not None and px < 40:
        note = f"figura alta circa {px} px nel filmato originale: troppo piccola per decidere con sicurezza"
    return {"immagine": str(out), "istanti_s": times, "istante_rilevazione_s": t0, "altezza_figura_px": px,
            "riquadro_rosso": "nel tassello dell'istante della rilevazione", "nota": note}


def best_image(c, rid: str) -> tuple[str | None, list | None, str]:
    """Immagine migliore di una rilevazione per un mosaico: (file, riquadro in frazioni o None, tipo)."""
    r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    if r is None:
        return None, None, "inesistente"
    v = _det_view(c, r)
    if v["solo_miniatura"]:
        return v["foto"], None, "miniatura"
    if v["foto"] and Path(v["foto"]).exists() and v["riquadro_su_foto"] and v["riquadro"]:
        return v["foto"], v["riquadro"], "foto"
    if v["video"] and Path(v["video"]).exists() and v["riquadro"] and v["secondo"] is not None:
        return "video:" + v["video"] + f"@{v['secondo']}", v["riquadro"], "filmato"
    d = json.loads(r["dati"] or "{}")
    if d.get("miniatura") and Path(d["miniatura"]).exists():
        return d["miniatura"], None, "miniatura"
    if v["foto"] and Path(v["foto"]).exists():
        return v["foto"], None, "foto intera"
    return None, None, "senza immagine"


def _crop_image(src: str, box, side: int = 300):
    """Ritaglio della figura (con contesto) da una foto o da un fotogramma del filmato."""
    import subprocess
    from PIL import Image
    if src.startswith("video:"):
        path, t = src[6:].rsplit("@", 1)
        f = _tmp_dir() / f"m_{hashlib.sha1(src.encode()).hexdigest()[:16]}.png"
        if not f.exists():
            subprocess.run([percorsi.ffmpeg(), "-v", "error", "-ss", t, "-i", path, "-frames:v", "1", "-y", str(f)],
                           timeout=30)
        if not f.exists():
            return None
        im = Image.open(f).convert("RGB")
    else:
        im = Image.open(src).convert("RGB")
    if box:
        w, h = box[2] - box[0], box[3] - box[1]
        m = max(w, h) * 0.35
        x0, y0 = max(0.0, box[0] - m), max(0.0, box[1] - m)
        x1, y1 = min(1.0, box[2] + m), min(1.0, box[3] + m)
        im = im.crop((int(x0 * im.width), int(y0 * im.height), int(x1 * im.width), int(y1 * im.height)))
    sc = min(side / max(1, im.width), side / max(1, im.height))     # anche ingrandite: le miniature sono piccole
    return im.resize((max(1, int(im.width * sc)), max(1, int(im.height * sc))), Image.LANCZOS)


def mosaic(cfg, ids: list | None = None, identity: str | None = None, sample: int = 12,
           compare: list | None = None) -> dict:
    """Piu' immagini numerate in una sola: rilevazioni scelte (`ids`), un campione di un'identita' distribuito nel
    tempo e fra le telecamere (`identity`), o due identita' affiancate su due righe (`compare`). Legenda numero -> id."""
    from PIL import Image, ImageDraw
    c = connect(cfg)
    ensure_numbers(c, assign=False)
    ds = dataset_ids(cfg, c)
    rows_ids: list[tuple[str, list[str]]] = []

    def pick(root: str, k: int) -> list[str]:
        items = []
        for leaf in leaves(c, root):
            r = c.execute("SELECT id, inizio, camera FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
            if r is None:
                continue
            f, _, kind = best_image(c, leaf)
            if f:
                items.append((r["inizio"] or "", r["camera"] or "", leaf, leaf in ds))
        items.sort()
        if len(items) <= k:
            return [x[2] for x in items]
        # distribuiti nel tempo; prima quelle del dataset a parita'
        out = []
        for i in range(k):
            seg = items[int(i * len(items) / k):int((i + 1) * len(items) / k)] or items[-1:]
            seg.sort(key=lambda x: (not x[3],))
            out.append(seg[0][2])
        return out

    def base(x: str) -> str:
        # A-... = quel nodo (anche un pezzo di un'identita' piu' grande); R-... = l'identita' a cui appartiene
        return x if str(x).startswith("A-") and node(c, x) else root_of(c, x)
    if compare:
        k = max(2, min(int(sample or 8), 8))
        for root in compare[:2]:
            rows_ids.append((root, pick(base(root), k)))
    elif identity:
        rows_ids.append((identity, pick(base(identity), max(2, min(int(sample or 12), 16)))))
    else:
        rows_ids.append(("", [str(x) for x in (ids or [])][:16]))
    legend, tiles = [], []
    num = 0
    for row, rids in rows_ids:
        line = []
        for rid in rids:
            f, box, kind = best_image(c, rid)
            im = _crop_image(f, box) if f else None
            num += 1
            r = c.execute("SELECT inizio, camera FROM rilevazioni WHERE id=?", (rid,)).fetchone()
            root = node(c, root_of(c, rid)) if node(c, rid) else None
            legend.append({"n": num, "id": rid, "riga": row or None, "data": (r["inizio"] or "")[:16] if r else None,
                           "telecamera": r["camera"] if r else None, "immagine": kind if im else "senza immagine",
                           "nel_dataset": rid in ds,
                           "identita": (display_name(root) if root and (root["gruppo"] or root["nome"]) else None)})
            line.append((num, im))
        tiles.append(line)
    if not any(im for line in tiles for _, im in line):
        raise ValueError("nessuna immagine disponibile per queste rilevazioni")
    side = 300
    cols = 8 if compare else min(4, max(len(l) for l in tiles))
    grid = []
    for line in tiles:
        for i in range(0, len(line), cols):
            grid.append(line[i:i + cols])
    sheet = Image.new("RGB", (cols * (side + 6) + 6, len(grid) * (side + 6) + 6), (25, 25, 25))
    dr = ImageDraw.Draw(sheet)
    fnt = _font(26)
    for ri, line in enumerate(grid):
        for ci, (n_, im) in enumerate(line):
            x, y = 6 + ci * (side + 6), 6 + ri * (side + 6)
            if im is not None:
                sheet.paste(im, (x + (side - im.width) // 2, y + (side - im.height) // 2))
            else:
                dr.text((x + 40, y + side // 2), "senza immagine", fill=(160, 160, 160), font=_font(20))
            dr.rectangle((x, y, x + 46, y + 34), fill=(200, 30, 30))
            dr.text((x + 7, y + 3), str(n_), fill=(255, 255, 255), font=fnt)
    out = _tmp_dir() / f"mos_{hashlib.sha1(json.dumps(legend).encode()).hexdigest()[:16]}.jpg"
    sheet.save(out, quality=86)
    res = {"immagine": str(out), "legenda": legend}
    if compare:
        res["righe"] = [{"riga": i + 1, "identita": display_name(node(c, root_of(c, r))) if node(c, r) else r}
                        for i, (r, _) in enumerate(rows_ids)]
    return res


def changes(cfg, last: int = 20, since: str | None = None, identity: str | None = None) -> dict:
    """Ultime modifiche dell'archivio in parole (per annullarle anche in un'altra chat): numero, ora, cosa, prima e
    dopo, se annullata, se annullabile, da dove («assistente», «mcp», app)."""
    c = connect(cfg)
    ensure_numbers(c, assign=False)
    has_via = "via" in {r[1] for r in c.execute("PRAGMA table_info(audit)")}
    q, args = "SELECT * FROM audit", []
    cond = []
    if since:
        cond.append("ora >= ?")
        args.append(since)
    if identity:
        ids = {identity, root_of(c, identity)} | set(leaves(c, root_of(c, identity)))
        cond.append(f"nodo IN ({','.join('?' * len(ids))})")
        args += sorted(ids)
    if cond:
        q += " WHERE " + " AND ".join(cond)
    q += " ORDER BY n DESC LIMIT ?"
    args.append(max(1, min(int(last or 20), 200)))
    out = []
    for a in c.execute(q, args).fetchall():
        nd = node(c, a["nodo"]) if a["nodo"] else None
        prima, dopo = json.loads(a["prima"] or "null"), json.loads(a["dopo"] or "null")

        def short(x):
            if isinstance(x, dict) and "radici" in x:
                return {"unite": [r["id"] for r in x["radici"]]}
            if isinstance(x, dict):
                return {k: v for k, v in x.items() if k in ("gruppo", "nome", "padre", "esito", "radice", "operazione")
                        or k not in ("specie", "automatico")}
            return x
        out.append({"n": a["n"], "ora": a["ora"][:19], "azione": a["azione"], "nodo": a["nodo"],
                    "cosa": display_name(nd) if nd else None, "prima": short(prima), "dopo": short(dopo),
                    "annullata": bool(a["annullata"]),
                    "annullabile": not a["annullata"] and a["azione"] in ("verifica", "etichetta", "associa", "stacca",
                                                                         "attributo"),
                    "via": (a["via"] if has_via else None) or ("app" if a["chi"] == "utente" else a["chi"])})
    return {"modifiche": out}


# --------------------------------------------------------------------------- servizio (fase 4)
GROUP_CHI = {"familiari": "fam", "vicini": "vic", "sconosciuti": "sco", "animali": "ani", "oggetti": "cosa", "disturbi": "cosa"}


def store_labels(cfg) -> dict[str, dict]:
    """Etichette degli eventi della sorveglianza nel formato di fisionomia.labels (per il silenzio delle persone note
    e i suggerimenti): fidata solo se gruppo/nome li ha dati l'utente (o la migrazione) e la rilevazione non e' stata
    assegnata dal sistema; piu' figure -> multipla (fuori dalla galleria)."""
    c = connect(cfg)
    out: dict[str, dict] = {}
    settled = _persons_settled(c)
    # eventi con almeno un'immagine nel dataset (l'evento stesso o la figura che lo ha sostituito)
    inside = {e for (e,) in c.execute("""SELECT DISTINCT evento FROM rilevazioni WHERE evento IS NOT NULL
                                         AND dati LIKE '%"in_dataset": {%'""")} if settled else set()
    for r in c.execute("""SELECT id, evento, chiave, dati FROM rilevazioni WHERE fonte='sorveglianza' AND evento IS NOT NULL
                          AND chiave NOT LIKE 'esito:%:f%' AND chiave NOT LIKE 'esito:%:a%'"""):
        root = node(c, root_of(c, r["id"]))
        if not root["gruppo"]:
            # non classificato (o staccato): toglie l'etichetta vecchia di Telegram / sessione
            if r["evento"] not in out:
                out[r["evento"]] = {"chi": None, "persona": None, "cosa": None, "da": "archivio", "fidata": False,
                                    "multipla": False}
            continue
        d = json.loads(r["dati"] or "{}")
        old = d.get("etichetta") or {}
        multi = r["chiave"].count(":") > 1 or bool(d.get("sostituita_da") and (d.get("figure_estratte") or {}).get("persone", 0) > 1)
        auto = bool(root["automatico"]) or d.get("assegnata") == "sistema" or bool(node(c, r["id"])["automatico"])
        lab = {"chi": GROUP_CHI[root["gruppo"]], "persona": root["id"] if is_identity(root) else None,
               # 10/12 (l'autore): regola unica, anche per il silenzio delle persone note: cio' che il sistema ha
               # messo in un'identita' classificata vale come cio' che ha classificato l'utente
               "cosa": old.get("cosa"), "sospetto": bool(old.get("sospetto")), "da": "archivio", "fidata": True,
               "automatica": auto,
               "multipla": multi or bool((out.get(r["evento"]) or {}).get("chi"))}
        if settled:        # regola unica: la galleria del silenzio usa le stesse immagini del dataset della persona
            lab["nel_dataset"] = r["evento"] in inside
        out[r["evento"]] = lab
    # eventi tolti dall'archivio (doppioni, scarti): l'etichetta vecchia di Telegram / sessione non torna valida
    for (k,) in c.execute("SELECT chiave FROM eliminate WHERE chiave LIKE 'esito:%'").fetchall():
        ev = k[len("esito:"):]
        if ":" not in ev:
            out.setdefault(ev, {"chi": None, "persona": None, "cosa": None, "da": "archivio", "fidata": False,
                                "multipla": False})
    return out


def root_names(cfg) -> dict[str, str]:
    """Nome delle identita'; quelle senza nome (associazioni) con il gruppo e il numero: «Vicino senza nome 3»."""
    c = connect(cfg)
    ensure_numbers(c, assign=False)          # nel servizio: sola lettura (i numeri li da' l'app o il giro dell'archivio)
    # in italiano: i nomi finiscono nei registri (fisionomia -> riga «esito» persona_nota.nome)
    return {r["id"]: display_name(r, lingua="it") for r in c.execute(
        "SELECT id, tipo, specie, gruppo, nome FROM nodi WHERE padre IS NULL AND (nome IS NOT NULL OR tipo='associazione')")}


def attach_prints(cfg, c) -> int:
    """Impronte create dopo la rilevazione (fisionomia, veicoli) collegate quando compaiono sul disco."""
    import fisionomia
    n = 0
    for r in c.execute("""SELECT r.id, r.evento, r.infrarosso FROM rilevazioni r WHERE r.fonte='sorveglianza'
                          AND r.evento IS NOT NULL AND r.chiave NOT LIKE '%:%:%'
                          AND NOT EXISTS (SELECT 1 FROM impronte i WHERE i.rilevazione=r.id AND i.tipo='corpo')""").fetchall():
        f = fisionomia.prints_dir(cfg, r["evento"]) / f"{r['evento']}.npz"
        if f.exists():
            c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)",
                      (r["id"], "corpo", str(f), None, "infrarosso" if r["infrarosso"] else "colori"))
            n += 1
    return n


def photo_box(path: str):
    """Riquadro disegnato in rosso sulla foto dell'evento (la foto e' la vista migliore, presa in un istante diverso
    dai riquadri del registro): il contorno rosso piu' grande, in frazioni."""
    import cv2
    import numpy as np
    im = cv2.imread(path)
    if im is None:
        return None
    b, g, r = cv2.split(im.astype(np.int16))
    m = ((r > 170) & (g < 70) & (b < 70)).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(m, 8)
    best = None
    W0 = im.shape[1]
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if a >= 0.7 * w * h and 0.008 * W0 < w < 0.05 * W0:
            return None           # etichette numerate piene: foto con piu' persone, si mostra intera
        if w > 8 and h > 8 and a < 0.5 * w * h and (best is None or w * h > best[2] * best[3]):
            best = (x, y, w, h)
    if not best:
        return None
    H, W = im.shape[:2]
    x, y, w, h = best
    return [round(x / W, 4), round(y / H, 4), round((x + w) / W, 4), round((y + h) / H, 4)]


def attach_photo_boxes(cfg, c) -> int:
    """Riquadro della foto per le rilevazioni della sorveglianza e dei veicoli con una sola figura (una volta)."""
    n = 0
    for r in c.execute("""SELECT id, foto, dati, chiave FROM rilevazioni WHERE fonte='sorveglianza'
                          AND foto IS NOT NULL""").fetchall():     # veicoli: riquadro arancione, vale quello del registro
        d = json.loads(r["dati"] or "{}")
        if "riquadro_foto" in d or (r["chiave"].startswith("esito:") and r["chiave"].count(":") > 1):
            continue
        try:
            d["riquadro_foto"] = photo_box(r["foto"])
        except Exception:
            d["riquadro_foto"] = None
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), r["id"]))
        n += 1
    # veicoli (26/11): il riquadro arancione della foto e' il veicolo davvero visto; il riquadro del registro (sosta o
    # partenza) puo' essere finito su un veicolo parcheggiato se l'inseguimento ha cambiato veicolo. Solo con un
    # riquadro nella foto (con piu' veicoli non si sa quale sia: resta quello del registro)
    for r in c.execute("SELECT id, foto, dati FROM rilevazioni WHERE fonte='veicoli' AND foto IS NOT NULL").fetchall():
        d = json.loads(r["dati"] or "{}")
        if "riquadro_foto" in d:
            continue
        try:
            bs = photo_boxes(r["foto"], "arancione")
            d["riquadro_foto"] = bs[0] if len(bs) == 1 else None
        except Exception:
            d["riquadro_foto"] = None
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), r["id"]))
        n += 1
    return n


def photo_boxes(path: str, colore: str = "arancione") -> list:
    """Contorni disegnati sulla foto (veicoli: arancione 255,170,0), in frazioni, dal piu' grande."""
    import cv2
    import numpy as np
    im = cv2.imread(path)
    if im is None:
        return []
    b, g, r = cv2.split(im.astype(np.int16))
    m = ((r > 200) & (g > 120) & (g < 215) & (b < 90)).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(m, 8)
    H, W = im.shape[:2]
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if w > 20 and h > 20 and a < 0.5 * w * h:
            out.append((w * h, [round(x / W, 4), round(y / H, 4), round((x + w) / W, 4), round((y + h) / H, 4)]))
    return [bx for _, bx in sorted(out, reverse=True)]


_sync_sig = None          # firma degli ingressi all'inizio dell'ultimo giro completo
_sync_idle = False        # l'ultimo giro completo non ha trovato niente da fare
_sync_full = 0.0          # quando (monotonic) e' stato fatto l'ultimo giro completo
SYNC_FULL_EVERY = 1800    # comunque un giro completo ogni 30 minuti


def _inputs_sig(cfg, c) -> tuple:
    """Firma di cio' che il giro legge (26/11, efficienza): registri e file delle fonti (data di modifica e grandezza),
    cartelle delle impronte, configurazione, archivio (scritture degli altri processi e modifiche registrate)."""
    import glob
    fz = percorsi.analisi(cfg)
    paths = []
    for pat in ("sorveglianza/eventi_*.jsonl", "sessione/classificazioni_*.jsonl", "indagine/registro/*.jsonl",
                "persone.json", "veicoli.json", "fisionomia/*", "veicoli_impronte/*", "volti/*", "elementi/impronte"):
        paths += glob.glob(str(fz / pat))
    paths.append(str(percorsi.dato(".oggetti_scena.json")))
    files = []
    for f in sorted(paths):
        try:
            st = os.stat(f)
            files.append((f, st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    db = (c.execute("PRAGMA data_version").fetchone()[0], c.execute("SELECT max(n) FROM audit").fetchone()[0],
          c.execute("SELECT COUNT(*) FROM rilevazioni").fetchone()[0])
    conf = hashlib.sha1(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()
    return tuple(files), db, conf, dt.date.today().isoformat()


def sync(cfg, teach=None, forget=None, figures: bool = False, full: bool = False) -> dict:
    """Ciclo del servizio: nuove rilevazioni dai registri (eventi, veicoli, presenze), impronte comparse, oggetti
    classificati dall'utente insegnati alla memoria della scena (prima degli accorpamenti: un oggetto appena classificato
    non va buttato come doppione prima di essere insegnato), assegnazione automatica / proposte. Se dal giro prima non e'
    cambiato niente e quel giro non aveva trovato lavoro, solo insegnamenti e oblii (al massimo per 30 minuti)."""
    global _sync_sig, _sync_idle, _sync_full
    c = connect(cfg)
    if c.in_transaction:          # transazione rimasta aperta da un errore: l'archivio non resta bloccato
        c.execute("ROLLBACK")
    sig = _inputs_sig(cfg, c)
    if not full and sig == _sync_sig and _sync_idle and time.monotonic() - _sync_full < SYNC_FULL_EVERY:
        rep = {}
        if forget is not None:
            rep["oggetti_dimenticati"] = forget_pending(cfg, forget)
        if teach is not None:
            rep["oggetti_insegnati"] = teach_pending(cfg, teach)
        if any(rep.values()):
            _sync_idle = False
        return rep
    work = False
    _sync_idle = False            # se il giro si interrompe con un errore, il prossimo e' di nuovo completo
    rep = migrate(cfg)
    c.execute("BEGIN IMMEDIATE")
    try:
        rep["impronte_collegate"] = attach_prints(cfg, c)
        rep["riquadri_foto"] = attach_photo_boxes(cfg, c)
        rep["scene"] = attach_scenes(c)
        rep["foto_oggetti_scena"] = attach_scene_photos(cfg, c)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    if forget is not None:
        rep["oggetti_dimenticati"] = forget_pending(cfg, forget)
    if teach is not None:
        rep["oggetti_insegnati"] = teach_pending(cfg, teach)
    # (11/12, l'autore) niente piu' riunioni automatiche di cio' che e' gia' classificato (aggregate_objects / animals /
    # vehicles, accorpa.apply_auto): restano come comandi a mano e come proposte «Possibili stessi…»
    _auto_ready(c)
    _numbers_safe(c)                    # numeri delle identita' senza nome nuove (solo per mostrarle)
    cams_on = any(cam.get("attiva") and cam.get("url") for cam in cfg.get("telecamere") or [])   # = in analisi
    if figures and cams_on:             # figure separate (solo col riconoscimento acceso: modello gia' caricato)
        try:
            import elementi_figure
            f = elementi_figure.run(cfg, limit=5)   # pochi per giro: la GPU serve prima all'analisi dal vivo
            rep["figure"] = f["rilevazioni"]
            work = work or bool(f.get("eventi") or f.get("errori"))     # arretrato: si continua al giro dopo
        except Exception as e:
            work = True
            log.warning("elementi: figure separate non estratte: %s", e)
    try:      # prima l'impronta degli animali classificati (26/11): solo dopo l'indagine ne toglie le prove
        rep["impronte_animali"] = attach_animal_prints(cfg)
    except Exception as e:
        work = True
        log.warning("elementi: impronte degli animali non calcolate: %s", e)
    try:      # impronta del corpo di presenze e figure rimaste senza; le impossibili escono da «Da classificare»
        rep["impronte_persone"] = attach_body_prints(cfg)
    except Exception as e:
        log.warning("elementi: impronte delle persone non calcolate: %s", e)
    try:      # indagine: si usa solo l'accertato (persona / non persona; le dubbie in Da classificare)
        import indagine_accerta
        acc = indagine_accerta.run(cfg, limit=40)
        work = work or bool(acc)
        if acc and (acc.get("non_persona") or acc.get("file_tolti")):
            rep["indagine_accertamento"] = acc
    except Exception as e:
        work = True
        log.warning("elementi: accertamento delle presenze dell'indagine: %s", e)
    try:      # miniature di ogni immagine classificata, prima che foto e spezzoni ruotino
        settle_vehicle_datasets(cfg)          # prima delle miniature: chi e' nel dataset di un veicolo la tiene
        rep["miniature"] = attach_thumbnails(cfg)
    except Exception as e:
        log.warning("elementi: miniature non create: %s", e)
    a = assign_pending(cfg, apply=True)
    rep["assegnate"] = len(a["automatiche"])
    b = assign_aspect_pending(cfg, apply=True)
    rep["assegnate_aspetto_targa"] = b["automatiche"]
    work = work or any(v for k, v in rep.items() if k != "stato")
    _sync_sig, _sync_full, _sync_idle = sig, time.monotonic(), not work
    return rep


# --------------------------------------------------------------------------- animali e oggetti imparati (26/11)
# Scelta dell'autore (26/11): per una figura classificata «oggetti» o «animali» le prove (immagini, spezzoni) si possono
# togliere, MA prima il sistema deve poterla riconoscere e scartare in futuro: oggetti -> memoria della scena
# (teach_pending), animali -> impronta d'aspetto nella galleria (attach_animal_prints). Di ognuno resta una miniatura
# piccola in FORENSE/elementi/miniature/<rilevazione>.jpg (dati.miniatura) per la scheda «Imparati».
# Miniatura = immagine di riferimento che resta quando le prove di oggetti e animali imparati si tolgono: serve anche al
# confronto «Visualizza…» (e' la stessa identita'?), non solo all'elenco di «Imparati». 30/11: 160 px / 70 erano troppo
# pochi per giudicare; le miniature piu' vecchie (THUMB_V 1) si rifanno finche' le prove ci sono ancora
THUMB_SIDE = 480              # lato massimo della miniatura (px; mai ingrandita oltre il ritaglio nativo)
THUMB_QUALITY = 85
THUMB_V = 2
PRINT_INSET = 4               # px tolti dal riquadro disegnato sulla foto (contorno rosso/giallo), come nel servizio


def thumbs_dir(cfg) -> Path:
    return db_path(cfg).parent / "miniature"


def _box_px(box_frac, W: int, H: int, inset: int = 0):
    """Riquadro in frazioni -> pixel interi dell'immagine (None se troppo piccolo)."""
    if not box_frac or len(box_frac) != 4:
        return None
    x0, y0 = int(box_frac[0] * W) + inset, int(box_frac[1] * H) + inset
    x1, y1 = int(box_frac[2] * W) - inset, int(box_frac[3] * H) - inset
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    return (x0, y0, x1, y1) if x1 - x0 >= 8 and y1 - y0 >= 8 else None


def figure_views(cfg, c, r) -> dict:
    """Immagini con cui riconoscere una rilevazione, dalla fonte giusta per il suo tipo:
      - presenze dell'indagine: i ritagli salvati (gia' la sola figura) e l'immagine intera col riquadro in pixel;
      - eventi della sorveglianza: la foto col riquadro rosso (riquadro_foto, o letto dalla foto come nel servizio);
      - figure separate da una scena senza riquadro sulla foto: il fotogramma dello spezzone all'istante della figura
        (il riquadro e' di quell'istante, mai della foto dell'evento);
      - oggetti della memoria della scena: la foto presa in prestito col riquadro dell'oggetto.
    Restituisce {"ritagli": [BGR], "foto": (BGR, riquadro px senza bordo, riquadro px pieno) | None, "file": bool}
    (file = c'e' almeno un'immagine sul disco)."""
    import cv2
    d = json.loads(r["dati"] or "{}")
    out = {"ritagli": [], "foto": None, "file": False}
    if r["fonte"] == "indagine":
        for f in json.loads(r["ritagli"] or "null") or []:
            if f and Path(f).exists():
                out["file"] = True
                im = cv2.imread(f)
                if im is not None and im.shape[0] >= 8 and im.shape[1] >= 8:
                    out["ritagli"].append(im)
    path, box = r["foto"], None
    scene_fig = r["fonte"] == "sorveglianza" and (r["chiave"] or "").count(":") > 1
    if r["fonte"] == "sorveglianza" and not scene_fig:
        box = d.get("riquadro_foto") if "riquadro_foto" in d else (photo_box(path) if path and Path(path).exists() else None)
    elif scene_fig and not d.get("riquadro_foto"):
        if r["video"] and Path(r["video"]).exists():
            out["file"] = True
            path = frame(cfg, r["id"])            # fotogramma all'istante t (cartella temporanea)
        else:
            path = None
        box = _frac(r["riquadro"], d)
    elif scene_fig:
        box = d["riquadro_foto"]
    else:                                         # indagine, scena, veicoli
        box = d.get("riquadro_foto") or _frac(r["riquadro"], d)
    out["immagine"] = None
    if not out["ritagli"] and not (path and Path(path).exists()) and r["video"] and Path(r["video"]).exists():
        # resta solo il filmato (presenza dell'indagine senza ritagli, foto dell'evento gia' tolta): il fotogramma
        # all'istante della rilevazione, col suo riquadro. 10/12: prima queste restavano senza miniatura
        out["file"] = True
        try:
            path = frame(cfg, r["id"])
        except Exception as e:
            log.warning("elementi: fotogramma di %s per la miniatura: %s", r["id"], e)
            path = None
        box = _frac(r["riquadro"], d)
    if path and Path(path).exists():
        out["file"] = True
        im = cv2.imread(path)
        out["immagine"] = im
        if im is not None:
            H, W = im.shape[:2]
            inner, full = _box_px(box, W, H, PRINT_INSET), _box_px(box, W, H)
            if full:
                out["foto"] = (im, inner or full, full)
    return out


def print_crops(views: dict) -> list:
    """Ritagli per l'impronta d'aspetto: quelli salvati (fino a 8, come print_of) o il riquadro della foto."""
    if views["ritagli"]:
        return views["ritagli"][:8]
    if views["foto"]:
        im, (x0, y0, x1, y1), _ = views["foto"]
        return [im[y0:y1, x0:x1]]
    return []


def save_thumbnail(cfg, rid: str, views: dict) -> str | None:
    """Miniatura (lato <= THUMB_SIDE, JPEG qualita' THUMB_QUALITY) attorno alla figura, con un po' di contesto;
    cartella 700, file 600, scritta in modo atomico. None se non c'e' un'immagine."""
    import cv2
    if views["foto"]:
        im, _, (x0, y0, x1, y1) = views["foto"]
        H, W = im.shape[:2]
        m = int(max(x1 - x0, y1 - y0) * 0.35) + 6
        sub = im[max(0, y0 - m):min(H, y1 + m), max(0, x0 - m):min(W, x1 + m)]
    elif views["ritagli"]:
        sub = max(views["ritagli"], key=lambda a: a.shape[0] * a.shape[1])
    elif views.get("immagine") is not None:
        sub = views["immagine"]             # nessun riquadro (es. foto con piu' figure): l'immagine intera
    else:
        return None
    h, w = sub.shape[:2]
    k = min(1.0, THUMB_SIDE / max(h, w))
    if k < 1.0:
        sub = cv2.resize(sub, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", sub, [int(cv2.IMWRITE_JPEG_QUALITY), THUMB_QUALITY])
    if not ok:
        return None
    d = thumbs_dir(cfg)
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    f = d / f"{rid}.jpg"
    tmp = d / f".{rid}.jpg.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(buf.tobytes())
    os.chmod(tmp, 0o600)
    tmp.replace(f)
    return str(f)


def thumbnail_ready(d: dict) -> bool:
    """Immagine di riferimento pronta per togliere le prove: miniatura della versione attuale, o nessuna possibile."""
    return bool(d.get("miniatura_mancante")) or (bool(d.get("miniatura")) and (d.get("miniatura_v") or 1) >= THUMB_V
                                                  and Path(d["miniatura"]).exists())


def _set_dati(c, rid: str, **kv) -> bool:
    """Scrive solo le chiavi indicate in dati, sui dati RILETTI in una transazione breve (servizio e app scrivono)."""
    own = not c.in_transaction
    if own:
        c.execute("BEGIN IMMEDIATE")
    try:
        r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
        if r is None:
            if own:
                c.execute("COMMIT")
            return False
        d = json.loads(r["dati"] or "{}")
        for k, v in kv.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), rid))
        if own:
            c.execute("COMMIT")
        return True
    except Exception:
        if own and c.in_transaction:
            c.execute("ROLLBACK")
        raise


def ensure_thumbnail(cfg, c, r, views: dict | None = None) -> str | None:
    """Miniatura della rilevazione se non c'e' ancora (o il file e' sparito): creata e registrata in dati.miniatura."""
    d = json.loads(r["dati"] or "{}")
    old = d.get("miniatura")
    if old and Path(old).exists() and (d.get("miniatura_v") or 1) >= THUMB_V:
        return old
    views = views if views is not None else figure_views(cfg, c, r)
    if old and Path(old).exists() and not views["file"]:
        _set_dati(c, r["id"], miniatura_v=THUMB_V)    # prove gia' tolte: non si puo' rifare, resta quella
        return old
    f = save_thumbnail(cfg, r["id"], views)
    if f:
        _set_dati(c, r["id"], miniatura=f, miniatura_v=THUMB_V, miniatura_mancante=None)
    elif old and Path(old).exists():
        _set_dati(c, r["id"], miniatura_v=THUMB_V)   # non si puo' rifare: vale quella che c'e' (niente attese infinite)
        return old
    elif not views["file"] or views.get("immagine") is None and not views["ritagli"]:
        _set_dati(c, r["id"], miniatura_mancante=True)      # immagine sparita o illeggibile: non si riprova a ogni giro
    return f


def _user_animal(c, rid: str, d: dict) -> bool:
    """Rilevazione nel gruppo «animali» o «oggetti», classificata dall'utente o messa li' dal sistema (10/12: stessa
    regola). 11/12 (l'autore: regola unica, immagine e impronta per tutti): anche ogni oggetto classificato ha la sua
    impronta d'aspetto, cosi' si riconosce anche quando non sta fermo in un punto."""
    root = node(c, root_of(c, rid))
    return bool(root) and root["gruppo"] in ("animali", "oggetti")


def animal_secured(c, rid: str, d: dict | None = None) -> bool:
    """Animale classificato pronto per togliere le prove: impronta d'aspetto nella galleria, oppure nessuna immagine
    utilizzabile per calcolarla (impronta_aspetto_mancante)."""
    if d is None:
        r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
        d = json.loads(r["dati"] or "{}") if r else {}
    if d.get("impronta_aspetto_mancante"):
        return True
    return c.execute("SELECT 1 FROM impronte WHERE rilevazione=? AND tipo='aspetto'", (rid,)).fetchone() is not None


def attach_animal_prints(cfg, limit: int = 10) -> int:
    """Impronta d'aspetto (forma + colore) per OGNI rilevazione classificata «animali» dall'utente che non ne ha una:
    eventi, figure separate, presenze dell'indagine (26/11). Entrano nella galleria con cui il servizio scarta gli
    eventi e l'indagine le presenze dello stesso animale; poi le prove si possono togliere. Senza nessuna immagine
    utilizzabile: dati.impronta_aspetto_mancante (non si riprova). Un errore del modello NON la segna: si riprova al
    giro dopo (le prove restano). Insieme all'impronta, la miniatura. Pochi per giro; il modello si carica solo se serve."""
    import numpy as np
    c = connect(cfg)
    todo = []
    for r in c.execute("""SELECT r.* FROM rilevazioni r WHERE r.fonte IN ('sorveglianza','indagine','veicoli')
                          AND NOT EXISTS (SELECT 1 FROM impronte i WHERE i.rilevazione=r.id AND i.tipo='aspetto')
                          ORDER BY r.inizio DESC""").fetchall():
        d = json.loads(r["dati"] or "{}")
        if d.get("sostituita_da") or not _user_animal(c, r["id"], d):
            continue
        # 10/12 (l'autore: non puo' esserci un'immagine senza impronta): chi era rimasto senza impronta ma ha la
        # miniatura (il ritaglio dell'animale) si riprova UNA volta da quella
        if d.get("impronta_aspetto_mancante") and (d.get("impronta_da_miniatura_provata")
                                                   or (_thumb_crop(d) is None and not _has_source(r))):
            continue
        todo.append(r)
    n = 0
    for r in todo[:limit]:
        try:
            views = figure_views(cfg, c, r)
        except Exception as e:
            log.warning("elementi: immagini dell'animale %s non lette: %s", r["id"], e)
            continue
        crops = print_crops(views)
        from_thumb = False
        if not crops:      # foto, ritagli e filmato non ci sono piu': resta la miniatura, che e' il ritaglio dell'animale
            tc = _thumb_crop(json.loads(r["dati"] or "{}"))
            if tc is not None:
                crops, from_thumb = [tc], True

        def missing():     # nessuna impronta possibile: la miniatura PRIMA (le prove si potranno togliere subito)
            try:
                th = save_thumbnail(cfg, r["id"], views)
            except Exception as e:
                log.warning("elementi: miniatura dell'animale %s: %s", r["id"], e)
                th = None
            _set_dati(c, r["id"], impronta_aspetto_mancante=True, impronta_da_miniatura_provata=True,
                      **({"miniatura": th, "miniatura_v": THUMB_V} if th else {}))
        if not crops:      # nessuna immagine utilizzabile (tolta, senza riquadro, illeggibile): non si riprova
            missing()
            continue
        try:
            import veicoli
            pr = veicoli.Aspect.get().print_of(crops)
        except Exception as e:
            log.warning("elementi: impronta dell'animale %s: %s", r["id"], e)
            continue                                # si riprova al giro dopo: le prove restano
        if not pr:
            missing()
            continue
        import elementi_figure
        f = elementi_figure.save_print(cfg, f"{r['chiave']}:aspetto",
                                       {"forma": pr["forma"], "colore": pr["colore"], "ir": np.array([pr["ir"]])})
        try:
            thumb = save_thumbnail(cfg, r["id"], views)
        except Exception as e:
            log.warning("elementi: miniatura dell'animale %s: %s", r["id"], e)
            thumb = None
        c.execute("BEGIN IMMEDIATE")
        try:
            c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)",
                      (r["id"], "aspetto", f, None, "infrarosso" if pr["ir"] else "colori"))
            if thumb:
                _set_dati(c, r["id"], miniatura=thumb, miniatura_v=THUMB_V)
            _set_dati(c, r["id"], impronta_aspetto_mancante=None, **({"impronta_da": "miniatura"} if from_thumb else {}))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        n += 1
    return n


def _thumb_crop(d: dict):
    """La miniatura come ritaglio della figura (BGR), o None se non c'e' o se e' l'immagine INTERA (rilevazione senza
    riquadro: non dice niente dell'aspetto del soggetto)."""
    import cv2
    f = d.get("miniatura")
    if not f or not Path(f).exists():
        return None
    im = cv2.imread(f)
    if im is None or min(im.shape[:2]) < 8:
        return None
    h, w = im.shape[:2]
    if max(h, w) >= THUMB_SIDE - 2 and abs(w / h - 16 / 9) < 0.06:
        return None
    return im


def printless(cfg) -> dict:
    """Immagini VISIBILI (miniatura o file) dentro identita' classificate che non hanno l'impronta con cui il sistema
    riconosce: persone (corpo), veicoli (aspetto del veicolo), animali (aspetto). Gli oggetti no: si riconoscono dal
    punto dell'inquadratura (memoria della scena), non da un'impronta. Sola lettura."""
    c = connect(cfg)
    out = {"persone": [], "veicoli": [], "animali": []}
    tot = {"persone": 0, "veicoli": 0, "animali": 0}
    for n in c.execute("SELECT id, specie, gruppo FROM nodi WHERE padre IS NULL AND gruppo IS NOT NULL").fetchall():
        if n["gruppo"] in ("oggetti", NOISE):
            continue
        kind = "animali" if n["gruppo"] == "animali" else "veicoli" if n["specie"] == "veicolo" else "persone"
        for x in leaves(c, n["id"]):
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (x,)).fetchone()
            d = json.loads(r["dati"] or "{}") if r else {}
            if not r or d.get("sostituita_da"):
                continue
            if not ((d.get("miniatura") and Path(d["miniatura"]).exists()) or _has_source(r)):
                continue
            tot[kind] += 1
            if kind == "persone":
                ok = c.execute("SELECT 1 FROM impronte WHERE rilevazione=? AND tipo='corpo'", (x,)).fetchone() is not None
            else:
                p = _aspect_print(c, x)
                ok = bool(p) and "forma" in p
            if not ok:
                out[kind].append({"id": x, "radice": n["id"], "inizio": r["inizio"], "fonte": r["fonte"],
                                  "file": _has_source(r)})
    return {"visibili": tot, "senza_impronta": {k: len(v) for k, v in out.items()}, "elenco": out}


PERSON_GROUPS = ("familiari", "vicini", "sconosciuti")


def _fisio_done(cfg, since: str) -> set:
    """Eventi che il riconoscimento dell'aspetto ha gia' elaborato (con o senza impronta), dal registro."""
    try:
        import registro_eventi as R
        return {r.get("evento") for r in R.read(cfg, since, None, kinds=("fisionomia",))}
    except Exception:
        return set()


def attach_body_prints(cfg, limit: int = 8) -> dict:
    """Impronta del corpo per le PERSONE che non l'hanno avuta alla registrazione (10/12, l'autore: l'impronta segue
    sempre l'immagine; una figura da cui non si puo' ricavare non si presenta e non si classifica).
    - presenze dell'indagine: nessuno la calcolava; ora dai loro ritagli, al primo giro dopo la registrazione;
    - eventi che il riconoscimento dell'aspetto non elabora (non confermati) o ha gia' elaborato senza riuscirci, e
      figure separate rimaste senza: un nuovo tentativo dalla foto col riquadro, dal filmato o dalla miniatura.
    Stesse regole di fisionomia.process: ritaglio alto almeno MIN_H, almeno 8 punti del corpo visibili.
    Impossibile -> dati.impronta_corpo_mancante; se la rilevazione non e' stata classificata dall'utente esce da «Da
    classificare» (dati.non_riconoscibile, niente miniatura) e non conta piu' per niente: ne' nei comportamenti ne'
    per trattenere i file, che seguono la rotazione normale.
    Le classificazioni gia' fatte dall'utente non si toccano. Pochi per giro; modelli caricati solo se serve."""
    import numpy as np
    import fisionomia
    out = {"fatte": 0, "impossibili": 0}
    if not fisionomia.available():
        return out
    c = connect(cfg)
    since = (dt.date.today() - dt.timedelta(days=15)).isoformat()
    done = None
    todo = []
    for r in c.execute("""SELECT r.* FROM rilevazioni r JOIN nodi n ON n.id=r.id
                          WHERE n.specie='persona' AND r.fonte IN ('sorveglianza','indagine')
                          AND NOT EXISTS (SELECT 1 FROM impronte i WHERE i.rilevazione=r.id AND i.tipo='corpo')
                          ORDER BY r.inizio DESC""").fetchall():
        d = json.loads(r["dati"] or "{}")
        if d.get("impronta_corpo_mancante") or d.get("sostituita_da") or d.get("scartata_in_blocco"):
            continue
        root = node(c, root_of(c, r["id"]))
        sure = _sure_person(r, d)
        if not (root["gruppo"] in PERSON_GROUPS or (root["gruppo"] is None and (r["da_classificare"] or sure))):
            continue
        if r["fonte"] == "sorveglianza" and (r["chiave"] or "").count(":") == 1 and d.get("verdetto") == "PERSONA":
            # evento confermato: l'impronta la fa il riconoscimento dell'aspetto alla chiusura; qui solo dopo che
            # ha rinunciato (riga nel registro senza impronta) o se non ci e' mai passato (piu' vecchio di un giorno)
            if done is None:
                done = _fisio_done(cfg, since)
            if r["evento"] not in done and (r["inizio"] or "") > (dt.datetime.now() - dt.timedelta(days=1)).isoformat():
                continue
        todo.append((r, d, root, sure))
    if not todo:
        return out
    m = None
    done_n = 0
    young = (dt.datetime.now() - dt.timedelta(days=3)).isoformat()
    for r, d, root, sure in todo:
        if done_n >= limit:
            break
        if r["fonte"] == "indagine" and not (d.get("accertamento") or {}).get("stato"):
            continue                  # presenza non ancora giudicata (persona / dubbia / no): si aspetta il giudizio
        # Da dove si prende l'impronta (11/12, dopo la prova col modello vero):
        # - EVENTI e FIGURE di scena: solo dal loro percorso normale (fisionomia alla chiusura, elementi_figure alla
        #   separazione), che lavora sui fotogrammi nativi. Qui non si riprova: se sono arrivati fin qui senza
        #   impronta vuol dire che quel percorso non ci e' riuscito;
        # - PRESENZE dell'indagine: dai ritagli salvati dalla raccolta. Mai dalla miniatura: un'impronta presa da li'
        #   non e' confrontabile con le altre (misurato: stessa immagine, probabilita' 0,01).
        crops = []
        if r["fonte"] == "indagine":
            files = [Path(f) for f in (json.loads(r["ritagli"] or "null") or []) if f]
            here = [f for f in files if f.exists()]
            if not here and (r["inizio"] or "") > young:
                continue              # ritagli non (ancora) leggibili: file in scrittura, disco scollegato. Si riprova
            import cv2
            for f in here:
                im = cv2.imread(str(f))
                if im is not None:
                    crops.append(im)
            if here and not crops:
                continue              # i file ci sono ma non si leggono: e' un errore, non una figura illeggibile
        done_n += 1
        crops = [x for x in crops if x.shape[0] >= fisionomia.MIN_H][:16]
        good = []
        if crops:
            try:
                m = m or fisionomia.Models.get()
                kps = m.keypoints(crops)
                good = [x for x, kp in zip(crops, kps) if int((kp[:, 2] >= 0.5).sum()) >= 8]
                emb = m.embed(good) if good else None
            except Exception as e:
                log.warning("elementi: impronta del corpo di %s: %s", r["id"], e)
                continue                               # errore del modello: si riprova al giro dopo
        if good:
            import elementi_figure
            a, b = emb
            f = elementi_figure.save_print(cfg, f"{r['chiave']}:corpo", {
                "clip": a.astype(np.float16), "osnet": b.astype(np.float16), "prop": np.full(3, np.nan, np.float32),
                "statura": np.array([np.nan]), "ir": np.array([bool(r["infrarosso"])])})
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)",
                      (r["id"], "corpo", f, None, "infrarosso" if r["infrarosso"] else "colori"))
            c.execute("COMMIT")
            out["fatte"] += 1
            continue
        c.execute("BEGIN IMMEDIATE")
        try:
            _set_dati(c, r["id"], impronta_corpo_mancante=True)
            cand = _not_person_candidate(r, d)
            if root["gruppo"]:
                # 11/12 (l'autore): dentro un'identita' non puo' esserci una persona senza impronta
                _evict_printless(c, r["id"])
                out["tolte_da_identita"] = out.get("tolte_da_identita", 0) + 1
            if not cand:
                _unrecognisable(c, r["id"], sure)
                # non conta e i file si tolgono subito: fuori dalla proprieta', oppure mai confermata come persona
                # (11/12: e' qui che finiscono ombre e riflessi presi per una figura). Confermata e dentro: resta
                if not sure or not _maybe_inside(cfg, r, d):
                    _set_dati(c, r["id"], fuori_proprieta=True)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        out["impossibili"] += 1
        if not cand:
            try:
                out["file_tolti"] = out.get("file_tolti", 0) + _drop_useless_files(c, r["id"])
            except Exception as e:
                log.warning("elementi: file di %s non tolti: %s", r["id"], e)
    return out


def _maybe_inside(cfg, r, d: dict) -> bool:
    """La figura e' stata (o potrebbe essere stata) DENTRO la proprieta': almeno un punto dei piedi in una zona
    «dentro». Senza aree disegnate o senza percorso non si sa: vale come dentro (i file si tengono)."""
    try:
        polys = areas_cfg(cfg).get(r["camera"])
        pts = _feet(r, d)
    except Exception:
        return True
    if not polys or not pts:
        return True
    return any(tp == "dentro" and _inside(x, y, poly) for x, y in pts for tp, poly in polys)


def _drop_useless_files(c, rid: str) -> int:
    """Foto, filmato (anche dell'obiettivo di dettaglio) e ritagli di una figura NON riconoscibile rimasta FUORI dalla
    proprieta' (10/12, l'autore: senza impronta non serve a niente; dentro la proprieta' i file restano fino alla
    rotazione, perche' l'evento puo' aver fatto partire un avviso). Nel Cestino, e solo i file che nessun'altra
    rilevazione usa ancora (stesso evento con altre figure, spezzone condiviso fra presenze)."""
    r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    d = json.loads(r["dati"] or "{}") if r else {}
    if not r or not (d.get("non_riconoscibile") and d.get("fuori_proprieta")):
        return 0
    mine = [f for f in [r["foto"], r["video"]] + (json.loads(r["ritagli"] or "null") or []) if f]
    used = set()
    for o in c.execute("SELECT id, foto, video, ritagli, dati FROM rilevazioni WHERE id != ? AND (evento IS ? OR foto IN (?, ?) "
                       "OR video IN (?, ?))", (rid, r["evento"], r["foto"], r["video"], r["foto"], r["video"])):
        od = json.loads(o["dati"] or "{}")
        if od.get("sostituita_da") or (od.get("non_riconoscibile") and od.get("fuori_proprieta")):
            continue
        used |= {f for f in [o["foto"], o["video"]] + (json.loads(o["ritagli"] or "null") or []) if f}
    n = 0
    for f in mine:
        if f in used:
            continue
        p = Path(f)
        n += _trash(p)
        if r["fonte"] == "sorveglianza" and (p.parent / "DETTAGLIO").is_dir():
            for q in (p.parent / "DETTAGLIO").glob(p.stem + "*"):
                n += _trash(q)
    return n


def _evict_printless(c, rid: str):
    """Toglie da un'identita' di persone un passaggio da cui l'impronta non si puo' ricavare (annullabile dalle
    modifiche): staccato dall'identita', o senza piu' gruppo se era da solo."""
    if node(c, rid)["padre"]:
        detach(c, rid, chi="sistema")
    if node(c, root_of(c, rid))["gruppo"]:
        set_label(c, rid, None, None, chi="sistema", automatico=True)


def _sure_person(r, d: dict) -> bool:
    """Di sicuro una persona: evento confermato dalla seconda verifica, o presenza accertata «persona»."""
    return d.get("verdetto") == "PERSONA" or (d.get("accertamento") or {}).get("stato") == "persona"


def _unrecognisable(c, rid: str, sure: bool):
    """Figura da cui non si puo' ricavare l'impronta, non classificata dall'utente: non si presenta (esce da «Da
    classificare»), non tiene la miniatura e non conta piu' (comportamenti, file trattenuti)."""
    r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    d = json.loads(r["dati"] or "{}")
    if d.get("miniatura"):
        Path(d["miniatura"]).unlink(missing_ok=True)
    _set_dati(c, rid, non_riconoscibile=True, miniatura=None, miniatura_v=None, miniatura_da=None)
    c.execute("UPDATE rilevazioni SET da_classificare=0 WHERE id=?", (rid,))
    audit(c, "sistema", "registrato", "non riconoscibile", rid, {"da_classificare": 1}, {"da_classificare": 0})
    # 10/12 (l'autore): senza impronta non si puo' correlare a nessun'altra registrazione: nessuna etichetta. FUORI
    # dalla proprieta' non conta piu' e i file si tolgono subito; DENTRO resta nella giornata come «persona non
    # riconoscibile» e i file si tengono fino all'archiviazione dell'analisi (comportamenti._dropped)


def presence_print(cfg, c, r):
    """Impronta d'aspetto di una presenza (o di una rilevazione qualsiasi) calcolata al momento, senza salvarla.
    None se non ci sono immagini utilizzabili."""
    crops = print_crops(figure_views(cfg, c, r))
    if not crops:
        return None
    import veicoli
    return veicoli.Aspect.get().print_of(crops)


def best_animal(pr, gallery: list) -> tuple[float, dict] | None:
    """Animale della galleria piu' simile a un'impronta (stesso regime colori/infrarosso)."""
    import veicoli
    best = None
    for g in gallery:
        s = veicoli.aspect_similarity(pr, g["p"])
        if s is not None and (best is None or s > best[0]):
            best = (s, g)
    return best


def gallery_sig(gallery: list) -> str:
    return hashlib.sha1(",".join(sorted(g["id"] for g in gallery)).encode()).hexdigest()[:12]


def _presence_twins(c) -> dict:
    """evento -> presenza dell'indagine che lo doppia (doppione_di) con ritagli ancora sul disco: da li' si rifa' la
    miniatura di un evento con una sola figura quando foto e spezzone sono stati ruotati."""
    out = {}
    for r in c.execute("SELECT * FROM rilevazioni WHERE fonte='indagine' AND dati LIKE '%doppione_di%'"):
        ev = json.loads(r["dati"] or "{}").get("doppione_di")
        if ev and ev not in out and any(f and Path(f).exists() for f in json.loads(r["ritagli"] or "null") or []):
            out[ev] = r
    return out


def attach_thumbnails(cfg, limit: int = 40) -> int:
    """Miniature mancanti di TUTTE le rilevazioni classificate (persone, veicoli, animali, oggetti, disturbi; anche
    assegnate dal sistema e oggetti della memoria della scena con la foto in prestito) che hanno ancora un'immagine.
    1/12 (l'autore: anteprime vuote in Persone e Imparati): foto e spezzoni degli eventi ruotano dopo
    giorni_conservazione (1 = oggi e ieri) e prima solo oggetti e animali avevano la miniatura; ora ogni immagine
    classificata ne ha una prima della rotazione (le piu' vecchie per prime: sono le prossime a sparire). Senza piu'
    file, un evento con una sola figura la riprende dai ritagli della presenza dell'indagine che lo doppia.
    Usata dal giro del servizio e dalla migrazione."""
    c = connect(cfg)
    n = 0
    twins = None
    ds = None
    for r in _thumb_rows(c):
        d = json.loads(r["dati"] or "{}")
        root = node(c, root_of(c, r["id"]))
        if root["gruppo"] not in ("oggetti", "animali", NOISE):
            # persone e veicoli (1/12, l'autore): la miniatura serve solo a vedere le immagini del DATASET (il modello
            # riconosce dalle impronte); quelle che non ci sono o ne escono non si tengono
            if ds is None:
                ds = set(dataset_ids(cfg, c))
                ds |= portrait_anchors(cfg, c, ds)     # ogni identita' tiene almeno la sua anteprima
            if r["id"] not in ds and not (d.get("assegnata") == "sistema" and root["gruppo"]
                                          and not d.get("fuori_dataset")):
                # (quelle messe dal sistema restano visibili finche' l'utente non le ha guardate: nessuno le
                # trattiene dalla rotazione, quindi la miniatura e' l'unico modo per controllarle dopo)
                if d.get("miniatura"):
                    Path(d["miniatura"]).unlink(missing_ok=True)
                    _set_dati(c, r["id"], miniatura=None, miniatura_v=None, miniatura_da=None)
                continue
        if (d.get("miniatura") and Path(d["miniatura"]).exists() and (d.get("miniatura_v") or 1) >= THUMB_V) \
                or d.get("sostituita_da") or d.get("miniatura_mancante"):
            continue
        if not any(f and Path(f).exists() for f in [r["foto"], r["video"]] + (json.loads(r["ritagli"] or "null") or [])):
            # niente piu' da cui rifarla (prove tolte, rotazione): vale quella che c'e', o la presenza gemella, o
            # nessuna. Segnato, cosi' non trattiene la cancellazione di uno spezzone condiviso (indagine_accerta) e non
            # si riguarda a ogni giro
            if d.get("miniatura") and Path(d["miniatura"]).exists():
                _set_dati(c, r["id"], miniatura_v=THUMB_V)
                continue
            if twins is None:
                twins = _presence_twins(c)
            # solo eventi con una sola figura (evento intero o sua unica figura separata): la presenza e' la stessa
            tw = twins.get(r["evento"]) if r["fonte"] == "sorveglianza" and d.get("figure_max") == 1 else None
            f = None
            if tw is not None:
                try:
                    f = save_thumbnail(cfg, r["id"], figure_views(cfg, c, tw))
                except Exception as e:
                    log.warning("elementi: miniatura di %s dalla presenza %s: %s", r["id"], tw["id"], e)
            if f:
                _set_dati(c, r["id"], miniatura=f, miniatura_v=THUMB_V, miniatura_da=tw["id"])
                n += 1
            else:
                _set_dati(c, r["id"], miniatura_mancante=True)
            continue
        try:
            n += bool(ensure_thumbnail(cfg, c, r))
        except Exception as e:
            log.warning("elementi: miniatura di %s: %s", r["id"], e)
        if limit and n >= limit:
            break
    return n


def _thumb_rows(c) -> list:
    """Rilevazioni sotto tutte le radici con un gruppo, quelle con un file piu' vecchie per prime."""
    out = []
    for (rid,) in c.execute("SELECT id FROM nodi WHERE padre IS NULL AND gruppo IS NOT NULL"):
        for leaf in leaves(c, rid):
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
            if r:
                out.append(r)
    out.sort(key=lambda r: r["inizio"] or "")
    return out


def _learned_rows(c) -> list:
    """Rilevazioni sotto le radici «oggetti» e «animali» date dall'utente."""
    out = []
    for (rid,) in c.execute("SELECT id FROM nodi WHERE padre IS NULL AND gruppo IN ('oggetti','animali') AND automatico=0"):
        for leaf in leaves(c, rid):
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
            if r:
                out.append(r)
    return out


def learned(cfg) -> dict:
    """Scheda «Imparati»: oggetti e animali che il sistema riconosce e scarta, per identita' (radice).
    oggetti: filtrato = la memoria della scena lo conosce (come la vecchia pagina Oggetti, scene_info);
    animali: filtrato = impronte d'aspetto nella galleria."""
    c = connect(cfg)
    try:
        scene = json.loads((percorsi.dato(".oggetti_scena.json")).read_text())
    except Exception:
        scene = {}
    out = {"oggetti": [], "animali": []}
    for n in c.execute("SELECT * FROM nodi WHERE padre IS NULL AND gruppo IN ('oggetti','animali')").fetchall():
        rows = []
        for leaf in leaves(c, n["id"]):
            r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
            if r and not json.loads(r["dati"] or "{}").get("sostituita_da"):
                rows.append(r)
        if not rows and not n["nome"]:
            continue
        if rows and not has_image(c, n["id"]) and not any(r["fonte"] == "scena" for r in rows):
            continue        # senza piu' nessuna immagine: non si mostra (--pulisci-senza-immagine)
        times = sorted(r["inizio"] for r in rows if r["inizio"])
        cams = sorted({r["camera"] for r in rows if r["camera"]})
        thumb, files = None, 0
        for r in sorted(rows, key=lambda r: r["inizio"] or "", reverse=True):
            d = json.loads(r["dati"] or "{}")
            if not thumb and d.get("miniatura") and Path(d["miniatura"]).exists():
                thumb = d["miniatura"]
            files += any(f and Path(f).exists() for f in [r["foto"], r["video"]] + (json.loads(r["ritagli"] or "null") or []))
        item = {"id": n["id"], "tipo": n["tipo"], "gruppo": n["gruppo"], "nome": n["nome"], "titolo": display_name(n),
                "automatico": bool(n["automatico"]), "telecamere": cams, "visto": len(rows),
                "primo": times[0] if times else None, "ultimo": times[-1] if times else None,
                "miniatura": thumb, "ritratto": None if thumb else portrait_of(c, n["id"]), "con_immagini": files}
        if n["gruppo"] == "oggetti":
            info = scene_info(rows, scene)
            ds = [json.loads(r["dati"] or "{}") for r in rows]
            item.update(in_memoria_scena=info["in_memoria_scena"], aspetti=info["aspetti"],
                        da_insegnare=sum(bool(d.get("da_insegnare")) for d in ds),
                        non_imparati=sum(bool(d.get("insegnato")) and not d["insegnato"].get("ok") and not d.get("dimenticato")
                                         for d in ds))
            item["stato"] = "filtrato" if info["in_memoria_scena"] else ("in attesa" if item["da_insegnare"] else "non filtrato")
            item["spiegazione"] = (
                t("La memoria della scena lo conosce: in quel punto quell'aspetto non apre eventi.") if item["stato"] == "filtrato"
                else t("Sta per essere imparato dalla memoria della scena (entro pochi minuti, col servizio acceso).")
                if item["stato"] == "in attesa"
                else t("La memoria della scena non lo conosce: impara solo cose ferme (se si è spostato nell'evento non si impara)."))
        else:
            prints = [r["id"] for r in rows if c.execute("SELECT 1 FROM impronte WHERE rilevazione=? AND tipo='aspetto'",
                                                         (r["id"],)).fetchone()]
            ds = {r["id"]: json.loads(r["dati"] or "{}") for r in rows}
            ok = not n["automatico"]
            item.update(impronte=len(prints) if ok else 0,
                        senza_impronta=sum(bool(ds[i].get("impronta_aspetto_mancante")) for i in ds if i not in prints),
                        in_attesa=sum(not ds[i].get("impronta_aspetto_mancante") for i in ds if i not in prints))
            item["stato"] = "filtrato" if item["impronte"] else ("in attesa" if item["in_attesa"] and ok else "non filtrato")
            item["spiegazione"] = (
                (t("{n} immagine nella galleria degli animali: eventi e presenze simili vengono scartati.", n=item["impronte"])
                 if item["impronte"] == 1 else
                 t("{n} immagini nella galleria degli animali: eventi e presenze simili vengono scartati.", n=item["impronte"]))
                if item["stato"] == "filtrato" else
                t("L'impronta dell'aspetto si sta calcolando (entro pochi minuti, col servizio acceso).") if item["stato"] == "in attesa"
                else t("Nessuna immagine utilizzabile per riconoscerlo: non viene scartato in automatico."))
        out[n["gruppo"]].append(item)
    for k in out:
        out[k].sort(key=lambda x: x["ultimo"] or "", reverse=True)
    return out


def forget_animal(c, nid: str, chi="utente") -> dict:
    """«Dimentica» di un animale (scheda Imparati): esce dalla galleria. Le rilevazioni senza immagine si eliminano
    (non si potrebbero piu' giudicare), le altre restano senza gruppo e tornano in «Da classificare»."""
    rid = root_of(c, nid)
    n = node(c, rid)
    if not n:
        raise ValueError(t("elemento inesistente"))
    if n["gruppo"] != "animali":
        raise ValueError(t("non e' fra gli animali"))
    gone, kept = 0, 0
    for leaf in leaves(c, rid):
        r = c.execute("SELECT foto, video, ritagli FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
        files = [f for f in [r["foto"], r["video"]] + (json.loads(r["ritagli"] or "null") or []) if f] if r else []
        if r and not any(Path(f).exists() for f in files) and not children(c, leaf):
            delete_detection(c, leaf, chi=chi, motivo="animale dimenticato (senza immagini)", in_association=True)
            gone += 1
        else:
            kept += 1
    a = None
    if node(c, rid) is not None and leaves(c, rid):
        a = set_label(c, rid, None, chi=chi, specie=GRUPPO_SPECIE["animali"] if n["tipo"] == "associazione" else None)
        _requeue(c, rid)
    else:
        # nessuna immagine rimasta: via anche le associazioni rimaste vuote (dalle foglie alla radice)
        a = _drop_empty_nodes(c, rid, chi)
    _gallery_cache.clear()
    return {"radice": rid, "eliminate": gone, "tornate": kept, "audit": a}


def wrong_learned(c, nid: str, chi="utente") -> dict:
    """«Non è un oggetto / animale…»: la classificazione era sbagliata. Oggetti: come «Dimentica» (la memoria della
    scena deve dimenticarlo, se no lo ignorerebbe ancora); animali: come «Correggi» (esce dal gruppo, le immagini
    tornano in «Da classificare»). Solo se ci sono ancora immagini da riclassificare."""
    rid = root_of(c, nid)
    n = node(c, rid)
    if not n or n["gruppo"] not in ("oggetti", "animali"):
        raise ValueError(t("non e' fra gli oggetti o gli animali"))
    if not any(any(f and Path(f).exists() for f in [r["foto"], r["video"]] + (json.loads(r["ritagli"] or "null") or []))
               for r in (c.execute("SELECT foto, video, ritagli FROM rilevazioni WHERE id=?", (x,)).fetchone()
                         for x in leaves(c, rid)) if r):
        raise ValueError(t("non ci sono piu' immagini da riclassificare: usa «Dimentica»"))
    if n["gruppo"] == "oggetti":
        return forget_identity(c, rid, chi=chi)
    a = set_label(c, rid, None, chi=chi, specie=GRUPPO_SPECIE["animali"] if n["tipo"] == "associazione" else None)
    _requeue(c, rid)
    _gallery_cache.clear()
    return {"radice": rid, "audit": a}


def migrate_thumbnails(cfg, apply: bool = False) -> dict:
    """Migrazione una tantum (26/11): miniature per tutti gli oggetti e gli animali classificati che hanno ancora
    un'immagine. Crea solo file nuovi e scrive solo dati.miniatura; non cancella niente. Senza apply: solo conteggi."""
    c = connect(cfg)
    rep = {"da_fare": 0, "gia_fatte": 0, "senza_immagine": 0, "create": 0, "errori": 0}
    for r in _learned_rows(c):
        d = json.loads(r["dati"] or "{}")
        if d.get("sostituita_da"):
            continue
        if d.get("miniatura") and Path(d["miniatura"]).exists():
            rep["gia_fatte"] += 1
            continue
        if not any(f and Path(f).exists() for f in [r["foto"], r["video"]] + (json.loads(r["ritagli"] or "null") or [])):
            rep["senza_immagine"] += 1
            continue
        rep["da_fare"] += 1
        if apply:
            try:
                rep["create"] += bool(ensure_thumbnail(cfg, c, r))
            except Exception as e:
                rep["errori"] += 1
                log.warning("elementi: miniatura di %s: %s", r["id"], e)
    return rep


def _leaf_groups(c, ids: list[str]) -> dict[str, str | None]:
    """Gruppo della radice di ogni rilevazione sotto i nodi indicati, PRIMA di un cambio dell'utente."""
    out = {}
    for i in ids:
        g = (node(c, root_of(c, i)) or {}).get("gruppo")
        for leaf in leaves(c, root_of(c, i)):
            out[leaf] = g
    return out


def _mark_teach(c, root: str, before: dict) -> int:
    """L'utente ha messo un'identita' (o immagini) negli «oggetti» dalla sua pagina (--gruppo, --associa): come in
    «Da classificare», gli eventi e le presenze che prima non erano oggetti si insegnano alla memoria della scena
    (teach_pending; teach_object li impara solo se nell'evento la figura non si e' mai spostata). Non le figure di una
    scena con piu' persone (lo spezzone insegnerebbe la zona della prima figura) ne' gli eventi sostituiti."""
    if (node(c, root) or {}).get("gruppo") != "oggetti":
        return 0
    n = 0
    for leaf in leaves(c, root):
        if before.get(leaf) == "oggetti":
            continue
        r = c.execute("SELECT fonte, evento, chiave, dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
        if not r or not ((r["fonte"] == "sorveglianza" and r["evento"] and (r["chiave"] or "").count(":") == 1)
                         or r["fonte"] == "indagine"):
            continue
        d = json.loads(r["dati"] or "{}")
        if d.get("sostituita_da"):
            continue
        # la scelta «oggetti» dell'utente vale sopra l'assegnazione del sistema (come in classify): se poi rimette
        # l'identita' fra le persone, forget_pending fa dimenticare anche queste
        was = d.pop("assegnata", None)
        if (d.get("insegnato") or {}).get("ok") and not d.get("dimenticato"):
            if was is not None:
                c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), leaf))
            continue
        d["da_insegnare"] = True
        d.pop("da_dimenticare", None)
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), leaf))
        n += 1
    return n


def is_auto(c, rid: str) -> bool:
    """Immagine messa dal sistema (assegnazione automatica), non ancora verificata dall'utente e ancora visibile (foto,
    filmato o miniatura): senza immagine non si puo' verificare (30/11: doppioni alleggeriti prima della verifica)."""
    r = c.execute("SELECT foto, video, dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    if not r:
        return False
    d = json.loads(r["dati"] or "{}")
    if not any(f and Path(f).exists() for f in (r["foto"], r["video"], d.get("miniatura"))):
        return False
    root = node(c, root_of(c, rid))
    # solo dentro un'identita' CLASSIFICATA (10/12): immagini mai classificate che il sistema ha solo raggruppato fra
    # loro non sono un'assegnazione da verificare. Scartate in blocco dall'utente restavano «da verificare» per sempre:
    # file trattenuti dalla rotazione, etichetta in Eventi e «Classifica…» che portava a una pagina vuota
    if not (root and root["gruppo"]):
        return False
    return d.get("assegnata") == "sistema" or bool(root["automatico"] and root["id"] == rid)


def verify_auto(c, rid: str, ok: bool, chi="utente", other: str | None = None, group: str | None = None) -> dict:
    """Verifica di un'assegnazione automatica (30/11, l'autore: sopra soglia il sistema classifica da solo, l'utente verifica
    dopo nelle pagine). Giusta: l'immagine diventa una classificazione dell'utente (entra nel dataset fidato).
    Sbagliata: come «Correggi» (staccata, o senza gruppo) e il sistema non la riassegna piu' da solo (resta proposta).
    Tutto annullabile."""
    if not is_auto(c, rid):
        raise ValueError(t("non e' un'assegnazione automatica da verificare"))
    r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    d = json.loads(r["dati"] or "{}")
    root = node(c, root_of(c, rid))
    ns = []
    if ok:
        prev = d.pop("assegnata", None)
        d["verificata"] = {"esito": "giusta", "ora": now(), "radice": root["id"]}
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), rid))
        ns.append(audit(c, chi, "detto", "verifica", rid, {"assegnata": prev, "verificata": None},
                        {"assegnata": None, "verificata": "giusta"}))
        if root["automatico"]:          # gruppo dato dal sistema alla sola immagine: ora lo dice l'utente
            ns.append(set_label(c, root["id"], root["gruppo"], root["nome"], chi=chi, automatico=False))
    else:
        d["verificata"] = {"esito": "sbagliata", "ora": now(), "radice": root["id"], "gruppo": root["gruppo"],
                           "nome": root["nome"]}
        d.pop("assegnata", None)
        if not node(c, rid)["padre"]:
            # gruppo dato dal sistema alla sola immagine: non c'e' uno stacco da ricordare, resta solo proposta.
            # Tolta da un'identita' invece (10/12, l'autore): lo stacco vieta gia' di rimetterla LI' da sola
            # (_kept_apart); verso le altre identita' e le rilevazioni future il sistema puo' riunirla da solo
            d["automatica_rifiutata"] = True
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), rid))
        ns.append(audit(c, chi, "detto", "verifica", rid, {"assegnata": "sistema", "verificata": None},
                        {"assegnata": None, "verificata": "sbagliata"}))
        if node(c, rid)["padre"]:
            ns.append(detach(c, rid, chi=chi))
        else:
            ns.append(set_label(c, rid, None, None, chi=chi))
            _requeue(c, rid)
        if other or group:
            # «E' un altro…» (30/11): l'immagine va dove dice l'utente, come se la classificasse in «Da classificare»:
            # in un'altra identita' (other) o in un gruppo (persona senza nome, animale, oggetto, disturbo)
            if other and root_of(c, other) == root_of(c, rid):
                raise ValueError(t("e' la stessa identita'"))
            first = c.execute("SELECT COALESCE(MAX(n), 0) FROM audit").fetchone()[0]
            g = group or node(c, root_of(c, other))["gruppo"]
            _classify_item(c, {"id": rid, "gruppo": g, **({"radice": root_of(c, other)} if other else {})}, chi)
            ns += [r[0] for r in c.execute("SELECT n FROM audit WHERE n>? AND azione IN ('associa','etichetta') ORDER BY n",
                                           (first,))]
    return {"audit": ns, "esito": "giusta" if ok else ("spostata" if other or group else "sbagliata")}


def forget_identity(c, nid: str, chi="utente") -> dict:
    """«Dimentica» (scheda Imparati, prima pagina Oggetti): la memoria della scena smettera' di ignorare questo oggetto (il servizio lo
    dimentica al giro successivo, forget_pending) e le sue immagini tornano in «Da classificare». Annullabile solo come
    classificazione (il gruppo): l'oggetto dimenticato si reinsegna classificandolo di nuovo «oggetti»."""
    rid = root_of(c, nid)
    n = node(c, rid)
    if not n:
        raise ValueError(t("elemento inesistente"))
    if n["gruppo"] != "oggetti":
        raise ValueError(t("non e' fra gli oggetti"))
    k = _mark_forget(c, rid)
    # un'associazione resta «oggetto» senza gruppo (in nessuna pagina: le immagini tornano in «Da classificare»), se no
    # diventerebbe «persona» e finirebbe fra le Persone; una rilevazione sola torna alla specie del rilevatore
    a = set_label(c, rid, None, chi=chi, specie=GRUPPO_SPECIE["oggetti"] if n["tipo"] == "associazione" else None)
    _requeue(c, rid)
    return {"radice": rid, "da_dimenticare": k, "audit": a}


def _mark_forget(c, nid: str) -> int:
    """Segna da dimenticare (forget_pending) gli oggetti della scena e le rilevazioni insegnate sotto il nodo."""
    k = 0
    for leaf in leaves(c, nid):
        r = c.execute("SELECT fonte, dati FROM rilevazioni WHERE id=?", (leaf,)).fetchone()
        if not r:
            continue
        d = json.loads(r["dati"] or "{}")
        if (r["fonte"] == "scena" or (d.get("insegnato") or {}).get("ok")) and not d.get("dimenticato"):
            d["da_dimenticare"] = True
            d.pop("da_insegnare", None)
            c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), leaf))
            k += 1
    return k


def teach_pending(cfg, teach) -> int:
    """Rilevazioni della sorveglianza classificate «oggetti» dall'utente: la memoria della scena le impara dallo
    spezzone (stesse regole di «Sempre li'»: solo se nell'evento la figura non si e' mai spostata)."""
    c = connect(cfg)
    n = 0
    sel = "SELECT id, evento, chiave, camera, riquadro, dati FROM rilevazioni WHERE id=?"
    ids = [x[0] for x in c.execute("""SELECT id FROM rilevazioni
                                       WHERE ((fonte='sorveglianza' AND evento IS NOT NULL) OR fonte='indagine')
                                       AND dati LIKE '%"da_insegnare"%'""").fetchall()]
    for rid in ids:
        # riga riletta a ogni passo: gli insegnamenti prima di questo (secondi ciascuno) lasciano all'app il tempo di
        # cambiarla
        r = c.execute(sel, (rid,)).fetchone()
        if r is None or not json.loads(r["dati"] or "{}").get("da_insegnare"):
            continue
        res = None
        if (node(c, root_of(c, rid)) or {}).get("gruppo") == "oggetti":
            # presenza dell'indagine (25/11): si impara dalla sua prova (fotogramma pulito dello spezzone). Nessuna
            # transazione aperta mentre la memoria della scena impara: l'app deve poter scrivere
            ev = r["evento"] or r["chiave"].split(":", 1)[1]
            try:
                ok, text = teach(r["camera"], ev)
            except Exception as e:
                ok, text = False, str(e)
            res = {"ok": bool(ok), "testo": text, "ora": now()}
            n += bool(ok)
            log.info("[%s] oggetto classificato nell'app: %s", r["camera"], text)
            try:          # miniatura per la scheda «Imparati», PRIMA che l'indagine ne tolga le prove (26/11)
                full = c.execute("SELECT * FROM rilevazioni WHERE id=?", (rid,)).fetchone()
                if full is not None:
                    ensure_thumbnail(cfg, c, full)
            except Exception as e:
                log.warning("[%s] miniatura dell'oggetto %s: %s", r["camera"], rid, e)
        # 26/11: si scrive sui dati RILETTI ora (non su quelli letti prima di insegnare), cambiando solo le chiavi
        # dell'insegnamento: le modifiche fatte nel frattempo dall'app restano
        c.execute("BEGIN IMMEDIATE")
        try:
            cur = c.execute(sel, (rid,)).fetchone()
            if cur is None:
                c.execute("COMMIT")
                if res and res["ok"]:
                    log.warning("[%s] oggetto imparato ma la rilevazione %s non e' piu' nell'archivio", r["camera"], rid)
                continue
            d = json.loads(cur["dati"] or "{}")
            objects_now = (node(c, root_of(c, rid)) or {}).get("gruppo") == "oggetti"
            if res is None and objects_now:
                c.execute("COMMIT")                  # classificata «oggetti» proprio ora: s'impara al giro dopo
                continue
            if res is not None:
                d["insegnato"] = res
                if res["ok"]:
                    d.pop("dimenticato", None)       # insegnato di nuovo: si potra' dimenticare di nuovo
                    if not objects_now:
                        # «Dimentica» o classificazione «oggetti» annullata MENTRE la memoria della scena imparava
                        # (_mark_forget non poteva segnarla: non era ancora insegnata): si dimentica al giro dopo
                        d["da_dimenticare"] = True
                        log.info("[%s] oggetto tolto dagli oggetti mentre veniva imparato: sara' dimenticato",
                                 r["camera"])
                    elif RECHECK_ON_TEACH:
                        k = _recheck_still_presences(c, cur)
                        if k:
                            log.info("[%s] %d presenze ferme nello stesso punto riesaminate con l'oggetto imparato",
                                     r["camera"], k)
            d.pop("da_insegnare", None)
            c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), rid))
            c.execute("COMMIT")
        except Exception:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
    return n


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def _recheck_still_presences(c, taught) -> int:
    """Oggetto appena imparato: le presenze DUBBIE dell'indagine ferme nello stesso punto della stessa telecamera
    (riquadri sovrapposti >= 0,5), ancora da classificare, tornano da esaminare (indagine_accerta le rivede con la
    memoria della scena: quelle spiegate dall'oggetto diventano «non persona», le altre restano dubbie)."""
    box = _frac(taught["riquadro"], json.loads(taught["dati"] or "{}"))
    if not box:
        return 0
    n = 0
    for r in c.execute("""SELECT id, riquadro, dati FROM rilevazioni WHERE fonte='indagine' AND camera=? AND id!=?
                          AND da_classificare=1""", (taught["camera"], taught["id"])).fetchall():
        d = json.loads(r["dati"] or "{}")
        if not d.get("ferma") or (d.get("accertamento") or {}).get("stato") != "dubbia":
            continue
        b = _frac(r["riquadro"], d)
        if not b or _iou(box, b) < 0.5 or node(c, root_of(c, r["id"]))["gruppo"]:
            continue
        d.pop("accertamento", None)
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), r["id"]))
        n += 1
    return n


def forget_pending(cfg, forget) -> int:
    """Oggetti della memoria della scena (migrati o insegnati dall'app) che l'utente ha tolto dagli «oggetti»: la
    memoria della scena li dimentica. Solo per una scelta esplicita (26/11): un gruppo diverso da «oggetti» dato
    dall'utente, oppure «Dimentica» (`da_dimenticare`). Staccare un'immagine o annullare un'associazione, che lasciano
    la radice senza gruppo, NON fanno dimenticare (l'immagine torna in «Da classificare»: lo decide la classificazione)."""
    c = connect(cfg)
    n = 0
    for r in c.execute("""SELECT id, fonte, evento, chiave, camera, dati FROM rilevazioni
                          WHERE fonte='scena' OR (fonte IN ('sorveglianza','indagine')
                          AND (dati LIKE '%"insegnato"%' OR dati LIKE '%"da_dimenticare"%'))""").fetchall():
        d = json.loads(r["dati"] or "{}")
        scene = r["fonte"] == "scena" and not d.get("dimenticato")
        taught = (d.get("insegnato") or {}).get("ok") and not d.get("dimenticato")
        if not (scene or taught):
            if d.pop("da_dimenticare", None) is not None:
                c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), r["id"]))
            continue
        root = node(c, root_of(c, r["id"]))
        if d.get("da_dimenticare"):
            if root["gruppo"] == "oggetti" and not d.get("elimina_dopo"):   # riclassificato «oggetti» nel frattempo: resta
                d.pop("da_dimenticare", None)
                c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), r["id"]))
                continue
        elif not root["gruppo"] or root["gruppo"] == "oggetti" or root["automatico"] or d.get("assegnata") == "sistema":
            continue                            # nessuna scelta esplicita dell'utente
        ev = r["evento"] or (r["chiave"].split(":", 1)[1] if r["fonte"] == "indagine" else None)
        try:
            ok = forget(r["camera"], event=ev) if taught else \
                forget(r["camera"], box=(d.get("memoria_scena") or {}).get("box"))
        except Exception as e:
            log.warning("[%s] oggetto non dimenticato: %s", r["camera"], e)
            continue
        d["dimenticato"] = now()
        d.pop("da_dimenticare", None)
        if d.get("insegnato"):
            d["insegnato"]["ok"] = False
        c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), r["id"]))
        if d.get("elimina_dopo") and not children(c, r["id"]):      # pulizia delle identita' senza immagini
            delete_detection(c, r["id"], motivo="identita' senza immagini", in_association=True)
            _drop_empty_nodes(c, root["id"])
        n += bool(ok)
        log.info("[%s] oggetto tolto dagli oggetti nell'app: memoria della scena %s", r["camera"],
                 "aggiornata" if ok else "senza quell'oggetto")
    return n


def start_sync(stop_event, config_path: Path, teach=None, forget=None, every: float = 120.0, figures: bool = True):
    """Thread del servizio (config riletto a ogni giro)."""
    def loop():
        try:                            # priorita' bassa per questo thread (come fisionomia e volti)
            import fisionomia
            fisionomia.background_thread()
        except Exception:
            pass
        wait = 20
        while not stop_event.wait(wait):
            wait = every
            try:
                cfg = json.loads(Path(config_path).read_text())
                r = sync(cfg, teach, forget, figures=figures)
                new = {k: v for k, v in r.items() if k != "stato" and v}
                if new:
                    log.info("elementi: %s", new)
                try:        # la rotazione cancella solo cio' che l'archivio ha gia' acquisito (comportamenti)
                    import comportamenti
                    comportamenti.mark_synced(cfg)
                except Exception as e:
                    log.warning("elementi: stato della sincronizzazione non scritto: %s", e)
            except Exception as e:
                log.warning("elementi: sincronizzazione non riuscita: %s", e)
            try:
                daily_if_due(json.loads(Path(config_path).read_text()))   # analisi giornaliera unica
            except Exception as e:
                log.warning("elementi: analisi giornaliera non riuscita: %s", e)
            try:            # analisi comportamentale delle giornate pronte (docs/COMPORTAMENTI.md)
                import comportamenti
                comportamenti.run_if_due(json.loads(Path(config_path).read_text()))
            except Exception as e:
                log.warning("elementi: analisi comportamentale non riuscita: %s", e)
    threading.Thread(target=loop, daemon=True, name="elementi").start()


# --------------------------------------------------------------------------- analisi giornaliera e profili (fase 5)
def _hour(t):
    try:
        return int(t[11:13])
    except Exception:
        return None


# --------------------------------------------------------------------------- aree dentro / fuori (fase 6)
def areas_cfg(cfg) -> dict[str, list]:
    """camera -> [(tipo, contorno in frazioni)] dalle aree disegnate nella pagina della telecamera (prima inquadratura:
    coordinate del riferimento)."""
    out = {}
    for cam in cfg.get("telecamere") or cfg.get("cameras") or []:
        nm = cam.get("nome") or cam.get("name")
        polys = []
        for v in (cam.get("aree") or [])[:1]:
            for z in v.get("zone") or []:
                if z.get("tipo") in ("dentro", "fuori") and len(z.get("punti") or []) >= 3:
                    polys.append((z["tipo"], [(float(x), float(y)) for x, y in z["punti"]]))
        if polys:
            out[nm] = polys
    return out


def _inside(x, y, poly) -> bool:
    ins = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi:
            ins = not ins
        j = i
    return ins


def _feet(r, d) -> list[tuple[float, float]]:
    """Punti dei piedi (centro in basso del riquadro) lungo il percorso, in frazioni."""
    W, H = (d.get("immagine") or [1920, 1080])[:2]
    pts = []
    for p in json.loads(r["percorso"] or "[]") or []:
        try:
            b = p[1]
            if len(b) == 4:
                pts.append(((b[0] + b[2]) / 2 / W, b[3] / H) if max(b) > 1.5 else ((b[0] + b[2]) / 2, b[3]))
            elif len(b) == 2:
                pts.append((float(b[0]), float(b[1])))
        except Exception:
            continue
    if not pts and r["riquadro"]:
        b = _frac(r["riquadro"], d)
        if b:
            pts.append(((b[0] + b[2]) / 2, b[3]))
    return pts


def area_track(polys, pts) -> dict:
    seq = []
    for x, y in pts:
        t = next((tp for tp, poly in polys if _inside(x, y, poly)), None)
        if t and (not seq or seq[-1] != t):
            seq.append(t)
    return {"sequenza": seq, "dentro": "dentro" in seq, "fuori": "fuori" in seq,
            "ingresso": any(a == "fuori" and b == "dentro" for a, b in zip(seq, seq[1:])),
            "uscita": any(a == "dentro" and b == "fuori" for a, b in zip(seq, seq[1:])),
            "comparsa_dentro": bool(seq) and seq[0] == "dentro"}


def attach_areas(cfg, c) -> int:
    """Aree toccate da ogni rilevazione (ricalcolate quando cambiano le aree della sua telecamera)."""
    ac = areas_cfg(cfg)
    n = 0
    for cam, polys in ac.items():
        ver = hashlib.sha1(json.dumps(polys).encode()).hexdigest()[:10]
        for r in c.execute("SELECT * FROM rilevazioni WHERE camera=?", (cam,)).fetchall():
            d = json.loads(r["dati"] or "{}")
            if (d.get("aree") or {}).get("versione") == ver:
                continue
            d["aree"] = {**area_track(polys, _feet(r, d)), "versione": ver}
            c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), r["id"]))
            n += 1
    return n


def profile(c, rid: str, before: str | None = None) -> dict:
    """Profilo dell'identita' (radice) da TUTTE le sue rilevazioni: un'associazione eredita cosi' caratteristiche e
    comportamenti dei figli. Persone/veicoli/animali: abitudini; oggetti: fisso o no, quante volte visto.
    `before` (ISO): solo le rilevazioni iniziate prima (termine di confronto di una giornata: niente giornata stessa
    ne' giorni dopo)."""
    from collections import Counter
    n = node(c, rid)
    rows = [c.execute("SELECT * FROM rilevazioni WHERE id=?", (x,)).fetchone() for x in leaves(c, rid)]
    rows = [r for r in rows if r and not json.loads(r["dati"] or "{}").get("sostituita_da")]
    if before:
        rows = [r for r in rows if r["inizio"] and r["inizio"] < before]
    hours, cams, behav, days, esiti, colors, plates = Counter(), Counter(), Counter(), set(), Counter(), Counter(), Counter()
    dark = dur_n = 0
    dur = 0.0
    fixed = moved = 0
    ar = Counter()
    for r in rows:
        d = json.loads(r["dati"] or "{}")
        a = d.get("aree") or {}
        for k in ("dentro", "fuori", "ingresso", "uscita", "comparsa_dentro"):
            ar[k] += bool(a.get(k))
        ar["con_aree"] += bool(a.get("sequenza"))
        ar["solo_fuori"] += bool(a.get("fuori") and not a.get("dentro"))
        h = _hour(r["inizio"])
        if h is not None:
            hours[h] += 1
            days.add(r["inizio"][:10])
        cams[r["camera"]] += 1
        dark += bool(r["buio"])
        for b in json.loads(r["comportamenti"] or "[]") or []:
            behav[b] += 1
        if r["inizio"] and r["fine"]:
            try:
                dur += (dt.datetime.fromisoformat(r["fine"][:19]) - dt.datetime.fromisoformat(r["inizio"][:19])).total_seconds()
                dur_n += 1
            except Exception:
                pass
        if d.get("esito"):
            esiti[d["esito"]] += 1
        if d.get("colore"):
            colors[d["colore"]] += 1
        if d.get("targa"):
            plates[d["targa"]] += 1
        fixed += bool(d.get("oggetto_fisso") or r["fonte"] == "scena" or (d.get("memoria_scena") is not None))
        moved += bool((d.get("dati_spostato")) or (d.get("verdetto") and not d.get("oggetto_fisso") and r["fonte"] == "sorveglianza"))
    tot = max(1, len(rows))
    usual = sorted(h for h, k in hours.items() if k / tot >= 0.1)
    with_ = Counter()          # scene con piu' figure: con chi e' stata vista (identita' o gruppo)
    for r in rows:
        if r["chiave"] and r["chiave"].count(":") > 1:
            for x in scene_of(c, r["evento"]):
                if x["rilevazione"] != r["id"] and x["radice"] != rid and x["gruppo"]:
                    # in italiano: il profilo si salva (tabella profili); scene_of da' il nome nella lingua del programma
                    xn = node(c, x["radice"]) if x["nome"] else None
                    with_[display_name(xn, lingua="it") if xn else GROUP_SINGULAR.get(x["gruppo"], x["gruppo"])] += 1
    p = {"specie": n["specie"], "gruppo": n["gruppo"], "nome": n["nome"], "passaggi": len(rows), "giorni": len(days),
         "primo": min((r["inizio"] for r in rows if r["inizio"]), default=None),
         "ultimo": max((r["inizio"] for r in rows if r["inizio"]), default=None),
         "telecamere": dict(cams), "ore": {str(k): v for k, v in sorted(hours.items())}, "ore_abituali": usual,
         "col_buio": round(dark / tot, 2), "durata_media_s": round(dur / dur_n, 1) if dur_n else None,
         "comportamenti": dict(behav.most_common(8)),
         "aree": dict(ar) if ar.get("con_aree") else None, "visto_con": dict(with_.most_common(8)) or None}
    if n["specie"] == "veicolo":
        p.update(esiti=dict(esiti), colori=dict(colors), targhe=dict(plates))
    if n["specie"] == "oggetto" or n["gruppo"] == "oggetti":
        p.update(fisso=fixed >= tot * 0.8, visto_fermo=fixed, visto_muoversi=tot - fixed)
        p.update(scene_info(rows))
    return p


SCENE_KEYS = ("fisso", "visto_fermo", "visto_muoversi", "in_memoria_scena", "aspetti", "ore_con_aspetto", "assenze",
              "cambia_aspetto")      # voci del profilo che valgono solo per gli oggetti


def _taught_events(o: dict) -> list[str]:
    """Eventi insegnati dall'utente in un oggetto della memoria della scena (come events.taught_events, senza importare
    events): lo stesso punto insegnato piu' volte e' UN oggetto con tutti i suoi eventi."""
    evs = [str(e["evento"]) for e in o.get("da_utente_eventi") or [] if isinstance(e, dict) and e.get("evento")]
    return evs or ([str(o["da_utente"])] if o.get("da_utente") else [])


def scene_info(rows, scene: dict | None = None) -> dict:
    """Dalla memoria della scena (letta adesso): se conosce l'oggetto, quanti aspetti diversi (luce, forma), in quante
    ore del giorno e quante volte non c'era. Abbinamento: oggetto migrato con lo stesso «learned», oppure oggetto
    insegnato dall'app da uno dei suoi eventi (presenze dell'indagine: «PRES-…» dalla chiave). Ogni oggetto conta una
    volta sola, anche se piu' immagini dell'identita' ne sono eventi insegnati."""
    if scene is None:                    # gia' letta dal chiamante (scheda Imparati: un file per tutti gli oggetti)
        try:
            scene = json.loads((percorsi.dato(".oggetti_scena.json")).read_text())
        except Exception:
            scene = {}
    found = {}
    for r in rows:
        s = scene.get(r["camera"]) if isinstance(scene, dict) else None
        if not isinstance(s, dict):
            continue
        d = json.loads(r["dati"] or "{}")
        ms = d.get("memoria_scena") or {}
        ev = r["evento"] or (r["chiave"].split(":", 1)[1] if r["fonte"] == "indagine" and r["chiave"] else None)
        for k, o in enumerate(s.get("oggetti") or []):
            if not isinstance(o, dict):
                continue
            if (ms.get("learned") and o.get("learned") == ms["learned"]) or (ev and ev in _taught_events(o)):
                found[(r["camera"], k)] = o
    looks = sum(len(o.get("looks") or []) for o in found.values())
    hours = sum(len({h for h in (o.get("ore") or []) if isinstance(h, int) and h >= 0}) for o in found.values())
    gone = sum(int(o.get("gone") or 0) for o in found.values())
    return {"in_memoria_scena": bool(found), "aspetti": looks, "ore_con_aspetto": hours, "assenze": gone,
            "cambia_aspetto": looks >= 6}


def anomalies(prof: dict, r) -> list[str]:
    """Scostamenti di una rilevazione dal profilo (solo con abbastanza storia)."""
    out = []
    # 26/11: abitudini solo con almeno 3 giorni e 8 passaggi oltre a quello giudicato (che non conta per le abitudini)
    if prof["passaggi"] - 1 < 8 or prof.get("giorni", 0) < 3 or prof.get("fisso"):
        return out
    h = _hour(r["inizio"])
    if h is not None and prof["ore_abituali"] and prof["ore"].get(str(h), 0) <= 1:
        out.append(f"ora insolita ({h}:00)")
    if r["camera"] not in prof["telecamere"] or prof["telecamere"][r["camera"]] <= 1:
        out.append(f"telecamera insolita ({r['camera']})")
    if r["buio"] and prof["col_buio"] < 0.1:
        out.append("col buio (di solito di giorno)")
    a = (json.loads(r["dati"] or "{}").get("aree") or {})
    pa = prof.get("aree") or {}
    if (a.get("ingresso") or a.get("comparsa_dentro")) and pa.get("con_aree", 0) >= 6 and \
            (pa.get("ingresso", 0) + pa.get("comparsa_dentro", 0)) <= 1:
        out.append("entrato nella proprieta' (di solito resta fuori)")
    return out


def entries_unknown(c, day: str) -> list[dict]:
    """Ingressi nella proprieta' della giornata di sconosciuti o di figure non classificate."""
    out = []
    for r in c.execute("SELECT * FROM rilevazioni WHERE substr(inizio,1,10)=?", (day,)).fetchall():
        dd = json.loads(r["dati"] or "{}")
        a = dd.get("aree") or {}
        if not (a.get("ingresso") or a.get("comparsa_dentro")):
            continue
        if r["fonte"] == "indagine" and (dd.get("accertamento") or {}).get("stato") != "persona":
            continue                      # presenza dell'indagine non accertata come persona: non si usa
        root = node(c, root_of(c, r["id"]))
        # non classificate: solo quelle che chiedono una classificazione (persona confermata, veicolo in movimento)
        if root["specie"] in ("persona", "veicolo") and (root["gruppo"] == "sconosciuti"
                                                         or (root["gruppo"] is None and r["da_classificare"])):
            out.append({"rilevazione": r["id"], "camera": r["camera"], "inizio": r["inizio"], "gruppo": root["gruppo"],
                        "nome": root["nome"], "come": "da fuori a dentro" if a.get("ingresso") else "comparsa gia' dentro"})
    return sorted(out, key=lambda x: x["inizio"] or "")


def daily(cfg, day: dt.date | None = None, sync_first: bool = True) -> dict:
    """Analisi giornaliera unica: sincronizzazione, aggregazione automatica, profili di ogni identita' (radici:
    un'associazione riunisce quelli dei figli), scostamenti della giornata, rapporto in FORENSE/elementi/rapporti.
    `sync_first` falso (ricalcolo chiesto dall'app): senza la sincronizzazione completa, che fa gia' il servizio."""
    day = day or (dt.date.today() - dt.timedelta(days=1))
    rep = {"giornata": day.isoformat(), "ora": now()}
    rep["sincronizzazione"] = {k: v for k, v in sync(cfg, full=True).items() if k != "stato"} if sync_first else {}
    rep["aggregazioni"] = 0        # (11/12) cio' che e' da classificare non si raggruppa piu' da solo
    c = connect(cfg)
    _numbers_safe(c)                # «visto_con» dei profili per nome mostrato: due vicini senza nome restano distinti
    c.execute("BEGIN IMMEDIATE")
    try:
        rep["aree_calcolate"] = attach_areas(cfg, c)
        roots = [r["id"] for r in c.execute("SELECT id FROM nodi WHERE padre IS NULL")]
        profs = {}
        for rid in roots:
            n = node(c, rid)
            if not n["gruppo"] and n["tipo"] != "associazione":
                continue                     # rilevazioni sole non classificate: niente profilo
            profs[rid] = profile(c, rid)
            c.execute("INSERT OR REPLACE INTO profili VALUES (?,?,?)", (rid, _j(profs[rid]), now()))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    rep["profili"] = len(profs)
    seg = []
    d0 = day.isoformat()
    for r in c.execute("SELECT * FROM rilevazioni WHERE substr(inizio,1,10)=?", (d0,)).fetchall():
        rid = root_of(c, r["id"])
        if rid in profs:
            a = anomalies(profs[rid], r)
            if a:
                seg.append({"rilevazione": r["id"], "identita": rid, "nome": profs[rid]["nome"],
                            "gruppo": profs[rid]["gruppo"], "camera": r["camera"], "inizio": r["inizio"], "motivi": a})
    rep["scostamenti"] = seg
    rep["ingressi_sconosciuti"] = entries_unknown(c, d0)
    rep["da_classificare"] = todo_count(cfg)
    out = db_path(cfg).parent / "rapporti"
    out.mkdir(exist_ok=True)
    f = out / f"{d0}.json"
    f.write_text(json.dumps(rep, ensure_ascii=False, indent=1))
    os.chmod(f, 0o600)
    log.info("elementi: analisi giornaliera del %s: %d profili, %d aggregazioni, %d scostamenti", d0, len(profs),
             len(rep["aggregazioni"]), len(seg))
    return rep


def daily_if_due(cfg, now_: dt.datetime | None = None) -> dict | None:
    """Dopo la lettura del mattino col modello di visione (indagine_giorno, stessa ora: mai prima dell'alba + 30 min),
    una volta al giorno."""
    st_path = db_path(cfg).parent / "stato_giornaliera.json"
    now_ = now_ or dt.datetime.now()
    try:
        st = json.loads(st_path.read_text())
    except Exception:
        st = {}
    if st.get("ultima") == now_.date().isoformat():
        return None
    try:
        import indagine
        import indagine_giorno
        # stessa lettura dell'orario della lettura del mattino (valore non valido -> 09:30, avviso nel registro)
        h, m = indagine.elaboration_time(cfg)
        start = max(now_.replace(hour=h, minute=m, second=0, microsecond=0),
                    indagine.dawn(cfg, now_.date()) + dt.timedelta(minutes=30))
    except Exception:
        indagine_giorno, start = None, now_.replace(hour=9, minute=30, second=0, microsecond=0)
    if now_ < start:
        return None                         # non e' ancora l'ora (mai prima dell'alba + 30 min)
    if indagine_giorno is not None and now_ < start + dt.timedelta(hours=3):
        try:                                # aspetta la lettura del mattino col modello di visione, al massimo 3 ore
            ist = indagine_giorno._state(cfg)
            if ist.get("ultima") != now_.date().isoformat() or ist.get("da_finire"):
                return None
        except Exception:
            pass
    rep = daily(cfg)
    st_path.write_text(json.dumps({"ultima": now_.date().isoformat()}))
    return rep



OLD_GROUP = {"famiglia": "familiari", "vicini": "vicini", "note": "sconosciuti", "sconosciuti": "sconosciuti"}
OLD_CAT = {"io": "familiari", "fam": "familiari", "vic": "vicini", "nota": "vicini",   # scelta dell'autore 25/11
           "sco": "sconosciuti",
           "dub": "sconosciuti", "ani": "animali", "cosa": "oggetti"}
OLD_CAT_NAME = {}
OLD_VCAT = {"nos": "familiari", "vic": "vicini", "vis": "sconosciuti", "cor": "sconosciuti", "spa": "sconosciuti",
            "tax": "sconosciuti", "ser": "sconosciuti", "sco": "sconosciuti", "dub": "sconosciuti", "err": "oggetti"}
OLD_VCAT_NAME = {"vis": "Visitatore", "cor": "Corriere", "spa": "Spazzatura", "tax": "Taxi", "ser": "Altro servizio"}
OLD_INV_CHI = {"0": "oggetti", "1": "familiari", "2": "sconosciuti", "3": "sconosciuti", "4": "sconosciuti",
               "P": "sconosciuti"}   # "2" = conosciuto o ruolo: «vicino» -> vicini, altrimenti il ruolo come nome
OLD_INV_NAME = {"P": "Passante"}


def _rel(cfg, p) -> str | None:
    if not p:
        return None
    f = rec_root(cfg) / p
    return str(f) if f.exists() else None


# righe del registro dell'indagine lette dalla migrazione (passo 5) e finestra dopo il primo giro completo del processo:
# piu' lunga dei 15 giorni in cui la lettura del mattino (indagine_giorno) risponde alle presenze
IND_MIGRATE_TYPES = ("presenza", "responso", "prova", "classificazione")
IND_MIGRATE_DAYS = 20
_ind_read_full: set = set()       # archivi per cui questo processo ha gia' letto tutto il registro dell'indagine


def migrate(cfg: dict) -> dict:
    """Porta nell'archivio i dati esistenti (idempotente: chiavi stabili). Non cancella e non modifica i vecchi file."""
    import registro_eventi as R
    c = connect(cfg)
    rep = {"responsi_aggiornati": 0, "persone": 0, "eventi": 0, "figure_multiple": 0, "veicoli": 0, "presenze": 0, "presenze_collegate": 0,
           "oggetti_scena": 0, "classificate": 0, "nomi_vecchie_etichette": 0}
    if c.in_transaction:          # transazione rimasta aperta da un errore: l'archivio non resta bloccato
        c.execute("ROLLBACK")
    # letture dei file PRIMA della transazione: l'archivio non resta bloccato in scrittura mentre si leggono i registri
    try:
        plist = json.loads((percorsi.analisi(cfg) / "persone.json").read_text()).get("persone", [])
    except Exception:
        plist = []
    import fisionomia
    labels = fisionomia.labels(cfg)
    esiti = R.read(cfg, kinds=("esito",))
    sess_multi = {r["evento"]: r for r in R.read(cfg, reg=R.SESSIONE, kinds=("classificato",)) if r.get("persone")}
    import veicoli
    vvotes = veicoli.votes(cfg)
    vsess = veicoli.session_decisions(cfg)
    vids = veicoli.identities(cfg, days=3650)
    try:          # solo il file vecchio (known_list contiene anche le identita' dell'archivio: niente fantasmi)
        vfile = json.loads(veicoli.known_file(cfg).read_text()).get("veicoli", [])
    except Exception:
        vfile = []
    vrows = R.read(cfg, kinds=("veicolo",))
    import indagine
    # registro dell'indagine (cresce ogni giorno): solo le righe che servono qui; dopo il primo giro completo di
    # questo processo solo quelle scritte negli ultimi IND_MIGRATE_DAYS giorni (presenze nuove, responsi del mattino)
    full_key = str(db_path(cfg))
    since = None if full_key not in _ind_read_full else \
        (dt.datetime.now() - dt.timedelta(days=IND_MIGRATE_DAYS)).astimezone()
    rows = indagine.read_rows(cfg, tipi=IND_MIGRATE_TYPES, since=since)
    try:
        scene = json.loads((percorsi.dato(".oggetti_scena.json")).read_text())
    except Exception:
        scene = {}
    c.execute("BEGIN IMMEDIATE")
    try:
        # 1. persone salvate -> associazioni con nome e gruppo
        persons = {}
        deleted = {r[0] for r in c.execute("SELECT nodo FROM audit WHERE azione=?", ("identita' vuota eliminata",))}
        # gia' portate una volta: se poi non ci sono piu' (staccate tutte, annullate) non si ricreano dal file vecchio
        migrated = {r[0] for r in c.execute("SELECT nodo FROM audit WHERE azione=?", ("persona salvata",))}
        for p in plist:
            aid = "A-" + p["id"].split("-", 1)[1]
            if aid in deleted:
                continue
            if not node(c, aid):
                if aid in migrated:
                    continue
                t = now()
                c.execute("INSERT INTO nodi(id, tipo, specie, gruppo, nome, origine, creato, aggiornato, nota) VALUES (?,?,?,?,?,?,?,?,?)",
                          (aid, "associazione", "persona", OLD_GROUP.get(p.get("gruppo"), "sconosciuti"), p.get("nome"),
                           "migrazione", p.get("creata") or t, t, "archiviata" if p.get("archiviata") else None))
                audit(c, "migrazione", "detto", "persona salvata", aid, None, {"da": p["id"], "nome": p.get("nome")})
                rep["persone"] += 1
            persons[p["id"]] = aid
        # 2. classificazioni (sessione sopra Telegram): lette prima (labels)
        # 3. eventi della sorveglianza -> rilevazioni (una per figura classificata in piu' persone)
        for e in esiti:
            ev = e["evento"]
            base = {"evento": ev, "camera": e["camera"], "inizio": e.get("inizio"), "fine": e.get("fine"),
                    "foto": _rel(cfg, (e.get("file") or {}).get("foto")), "video": _rel(cfg, (e.get("file") or {}).get("video")),
                    "buio": e.get("buio"), "infrarosso": e.get("infrarosso"), "punteggio": e.get("punteggio_max"),
                    "dati": {"verdetto": e.get("verdetto"), "conferma": e.get("conferma"), "oggetto_fisso": e.get("oggetto_fisso"),
                             "figure_max": e.get("figure_max"), "persona_nota": e.get("persona_nota"),
                             "specie_rilevatore": "persona", "immagine": e.get("immagine"),
                             **({"esame": e["esame"], "spostato": e.get("spostato")} if e.get("esame") else {})}}
            multi = sess_multi.get(ev)
            if multi:
                for k, pp in enumerate(multi["persone"]):
                    d = dict(base, riquadro=pp.get("riquadro"), da_classificare=False,
                             dati={**base["dati"], "riquadro_frazioni": True, "t": pp.get("t")})
                    rid, new = add_detection(c, "sorveglianza", f"esito:{ev}:{k}", "persona", d, "migrazione")
                    rep["figure_multiple"] += new
                    if new:
                        _store_label_info(c, rid, {"da": "sessione", "fidata": True, "cosa": multi.get("cosa"),
                                                   "chi": pp.get("chi"), "persona": pp.get("persona")})
                        _apply_old_label(c, rid, pp.get("chi"), pp.get("persona"), persons, rep)
                continue
            d = dict(base, riquadro=(e.get("riquadri") or {}).get("persona") or (e.get("riquadri") or {}).get("primo"),
                     percorso=e.get("percorso"),
                     # NON_CONFERMATO esaminato dal servizio (dal 25/11) e non scartato: il sistema non e' sicuro -> si chiede
                     da_classificare=(e.get("verdetto") == "PERSONA" and ev not in labels and not e.get("oggetto_fisso"))
                     or (e.get("verdetto") == "NON_CONFERMATO" and (e.get("esame") or {}).get("esito") == "da_classificare"
                         and ev not in labels))
            if e.get("esame"):
                d["dati"] = {**d["dati"], "proposte": _group_props(d["dati"])}
            rid, new = add_detection(c, "sorveglianza", f"esito:{ev}", "persona", d, "migrazione")
            rep["eventi"] += new
            fp = percorsi.risolvi(e["impronta_aspetto"], cfg) if new and e.get("impronta_aspetto") else None
            if fp is not None and fp.exists():   # percorso del registro in catena: dopo uno spostamento si traduce
                c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)", (rid, "aspetto", str(fp), None, None))
            if new:
                f = fisionomia.prints_dir(cfg, ev) / f"{ev}.npz"
                if f.exists():
                    c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)",
                              (rid, "corpo", str(f), None, "infrarosso" if e.get("infrarosso") else "colori"))
                vf = percorsi.analisi(cfg) / "volti" / ev.rsplit("_", 2)[-2][:7] / f"{ev}.npz"
                if vf.exists():
                    c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)", (rid, "volto", str(vf), None, None))
                lab = labels.get(ev)
                if lab:
                    _store_label_info(c, rid, lab)
                if lab and not lab.get("multipla"):
                    _apply_old_label(c, rid, lab.get("chi"), lab.get("persona"), persons, rep)
        # 3b. eventi classificati senza riga «esito» (di prima del registro): dai file di EVENTS
        done = {e["evento"] for e in esiti}
        for ev, lab in labels.items():
            if ev in done or (lab.get("da") == "archivio" and lab.get("chi") is None):
                continue          # gia' nell'archivio (o tolto): niente da portare
            cam = ev.rsplit("_", 2)[0]
            video, foto = _event_files(cfg, cam, ev)
            day, hhmm = ev.rsplit("_", 2)[-2:]
            base = {"evento": ev, "camera": cam, "inizio": f"{day}T{hhmm.replace('-', ':')}", "video": video, "foto": foto,
                    "dati": {"verdetto": "PERSONA" if video and "_PERSONA" in video else None, "senza_registro": True,
                             "specie_rilevatore": "persona"}}
            multi = sess_multi.get(ev)
            if multi:
                for k, pp in enumerate(multi["persone"]):
                    d = dict(base, riquadro=pp.get("riquadro"), dati={**base["dati"], "riquadro_frazioni": True, "t": pp.get("t")})
                    rid, new = add_detection(c, "sorveglianza", f"esito:{ev}:{k}", "persona", d, "migrazione")
                    rep["figure_multiple"] += new
                    if new:
                        _store_label_info(c, rid, {"da": "sessione", "fidata": True, "chi": pp.get("chi"), "persona": pp.get("persona")})
                        _apply_old_label(c, rid, pp.get("chi"), pp.get("persona"), persons, rep)
                continue
            rid, new = add_detection(c, "sorveglianza", f"esito:{ev}", "persona", base, "migrazione")
            rep["eventi_senza_registro"] = rep.get("eventi_senza_registro", 0) + new
            if new:
                f = fisionomia.prints_dir(cfg, ev) / f"{ev}.npz"
                if f.exists():
                    c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)", (rid, "corpo", str(f), None, None))
                _store_label_info(c, rid, lab)
                _apply_old_label(c, rid, lab.get("chi"), lab.get("persona"), persons, rep)
        # 4. veicoli
        vassoc = {}
        vmigrated = {r[0] for r in c.execute("SELECT nodo FROM audit WHERE azione=?", ("veicolo identificato",))}
        for kv in vfile:
            aid = "A-" + kv["id"].split("-", 1)[1]
            if not node(c, aid):
                if aid in vmigrated:
                    continue      # gia' portato una volta e poi tolto: non si ricrea
                t = now()
                c.execute("INSERT INTO nodi(id, tipo, specie, gruppo, nome, origine, creato, aggiornato) VALUES (?,?,?,?,?,?,?,?)",
                          (aid, "associazione", "veicolo", OLD_VCAT.get(kv.get("categoria"), "sconosciuti"),
                           kv.get("nome") or kv.get("targa"), "migrazione", t, t))
                audit(c, "migrazione", "detto", "veicolo identificato", aid, None, {"da": kv["id"]})
            vassoc[kv["id"]] = aid
        for r in vrows:
            est = vsess.get(r["evento"]) or veicoli.estimate(cfg, vvotes.get(r["evento"], {}))
            for v in r.get("veicoli", []):
                d = {"evento": r["evento"], "camera": r["camera"], "inizio": r.get("inizio"), "fine": r.get("fine"),
                     "foto": _rel(cfg, (r.get("file") or {}).get("foto")), "video": _rel(cfg, (r.get("file") or {}).get("video")),
                     "buio": r.get("buio"), "punteggio": v.get("punteggio_max"), "percorso": v.get("percorso"),
                     "riquadro": v.get("riquadro_sosta") or v.get("riquadro_partenza"), "da_classificare": not (est and len(r.get("veicoli", [])) == 1),
                     "dati": {"tipo": v.get("tipo"), "colore": v.get("colore"), "esito": v.get("esito"), "targa": v.get("targa"),
                              "specie_rilevatore": "veicolo", "immagine": r.get("immagine"),
                              **({"riquadro_foto": v["riquadro_foto"]} if "riquadro_foto" in v else {})}}
                rid, new = add_detection(c, "veicoli", f"veicolo:{r['evento']}:{v['id']}", "veicolo", d, "migrazione")
                rep["veicoli"] += new
                if new:
                    f = veicoli.prints_dir(cfg, r["evento"]) / f"{r['evento']}.npz"
                    if f.exists():
                        c.execute("INSERT OR REPLACE INTO impronte VALUES (?,?,?,?,?)", (rid, "veicolo", str(f), v["id"], None))
                    if (r["evento"], v["id"]) in vids and vids[(r["evento"], v["id"])] in vassoc:
                        associate(c, [rid, vassoc[vids[(r["evento"], v["id"])]]], chi="migrazione")
                        rep["classificate"] += 1
                    elif est and est.get("chi") in OLD_VCAT and len(r.get("veicoli", [])) == 1:
                        set_label(c, rid, OLD_VCAT[est["chi"]], OLD_VCAT_NAME.get(est["chi"]), chi="migrazione")
                        rep["classificate"] += 1
                        rep["nomi_vecchie_etichette"] += est["chi"] in OLD_VCAT_NAME
        # 5. presenze dell'indagine: collegate all'evento della sorveglianza che si sovrappone, altrimenti a se'
        resp = {r["presenza"]: r for r in rows if r["tipo"] == "responso"}
        proofs = {}
        for r in rows:
            if r["tipo"] == "prova" and r.get("presenza"):
                proofs.setdefault(r["presenza"], []).append(r)
        icls = {}
        for r in rows:
            if r["tipo"] == "classificazione" and r.get("natura") == "detto":
                icls[r["figura"]] = r
        by_cam = {}
        for e in esiti:
            by_cam.setdefault(e["camera"], []).append(e)
        iroot = indagine.root(cfg)
        for p in (r for r in rows if r["tipo"] == "presenza"):
            t0, t1 = p["inizio"][:19], p["fine"][:19]
            evs = p.get("evento_sorveglianza")
            ev = next((e for e in by_cam.get(p["camera"], []) if e["evento"] == evs), None) if evs else None
            if ev is None:
                ev = next((e for e in by_cam.get(p["camera"], []) if e.get("inizio") and e["inizio"][:19] <= t1
                           and (e.get("fine") or e["inizio"])[:19] >= t0), None)
            pr = proofs.get(p["presenza"], [])
            whole = next((x for x in pr if x.get("genere") == "immagine intera"), None)
            ritagli = [str(iroot / x["file"]) for x in pr if x.get("genere") == "ritaglio"]
            rs = resp.get(p["presenza"]) or {}
            if ev is not None:
                keys = (f"esito:{ev['evento']}", f"esito:{ev['evento']}:0")
                rid = c.execute("SELECT id, presenze, ritagli, responso FROM rilevazioni WHERE chiave=? OR chiave=? ORDER BY chiave",
                                keys).fetchone()
                if rid:
                    old = json.loads(rid["presenze"] or "[]")
                    if p["presenza"] not in old:
                        old.append(p["presenza"])
                        c.execute("UPDATE rilevazioni SET presenze=?, ritagli=?, responso=?, comportamenti=COALESCE(comportamenti, ?) WHERE id=?",
                                  (_j(old), rid["ritagli"] or _j(ritagli), rid["responso"] or rs.get("responso"),
                                   _j(rs.get("comportamenti")), rid["id"]))
                        rep["presenze_collegate"] += 1
                    continue
                if c.execute("SELECT 1 FROM eliminate WHERE chiave IN (?,?)", keys).fetchone():
                    # evento tolto dall'archivio (es. doppione di un oggetto): la presenza resta con lui, non rinasce
                    # come rilevazione a se'. Quella gia' rinata prima di questa regola NON si toglie qui (26/11): la
                    # coincidenza con un evento tolto non accerta piu' niente e indagine_accerta la segna «dubbia», in
                    # «Da classificare» (una sola regola; la classificazione dell'utente decide e toglie le prove)
                    continue
            d = {"evento": None, "camera": p["camera"], "inizio": p["inizio"], "fine": p["fine"],
                 "foto": str(iroot / whole["file"]) if whole else None, "riquadro": whole.get("riquadro") if whole else None,
                 "ritagli": ritagli, "percorso": p.get("percorso"), "buio": p.get("buio"), "infrarosso": p.get("infrarosso"),
                 "punteggio": p.get("punteggio_max"), "presenze": [p["presenza"]], "responso": rs.get("responso"),
                 "comportamenti": rs.get("comportamenti"), "video_secondo": p.get("spezzone_secondo"),
                 # 25/11: dubbia finche' non e' accertata (indagine_accerta): si presenta, il responso non accerta
                 "da_classificare": True,
                 "dati": {"spezzone": p.get("spezzone"), "ferma": p.get("ferma"), "dettaglio": p.get("dettaglio_testo"),
                          "altezza_max_px": p.get("altezza_max_px"), "descrizione": rs.get("descrizione"),
                          "riquadro_immagine": "intera", "specie_rilevatore": "persona", "immagine": p.get("immagine")}}
            if c.execute("SELECT 1 FROM eliminate WHERE chiave=?", (f"presenza:{p['presenza']}",)).fetchone():
                continue          # eliminata dall'utente (rimasta senza immagine): non si ricrea
            rid, new = add_detection(c, "indagine", f"presenza:{p['presenza']}", "persona", d, "migrazione")
            rep["presenze"] += new
            if not new and rs.get("responso"):     # responso del modello arrivato dopo (analisi del mattino)
                old = c.execute("SELECT responso, dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
                if old and old["responso"] is None:
                    od = json.loads(old["dati"] or "{}")
                    od["descrizione"] = rs.get("descrizione")
                    # il responso non accerta niente (25/11): «da classificare» lo decidono indagine_accerta e l'utente
                    c.execute("UPDATE rilevazioni SET responso=?, comportamenti=?, dati=? WHERE id=?",
                              (rs.get("responso"), _j(rs.get("comportamenti")), _j(od), rid))
                    rep["responsi_aggiornati"] += 1
            if new and p["presenza"] in icls:
                k = str(icls[p["presenza"]].get("chi"))
                ruolo = icls[p["presenza"]].get("ruolo")
                if k in OLD_INV_CHI:
                    g = "vicini" if k == "2" and ruolo == "vicino" else OLD_INV_CHI[k]
                    nm = None if g == "vicini" else (ruolo or OLD_INV_NAME.get(k))
                    set_label(c, rid, g, nm, chi="migrazione")
                    rep["classificate"] += 1
        # spezzoni dell'indagine: percorso del file
        clips = {r["prova"]: str(iroot / r["file"]) for r in rows if r["tipo"] == "prova" and r.get("genere") == "spezzone"}
        for r in c.execute("SELECT id, dati FROM rilevazioni WHERE fonte='indagine' AND video IS NULL").fetchall():
            sp = json.loads(r["dati"] or "{}").get("spezzone")
            # solo se il file c'e' ancora: lo spezzone tolto dall'utente (indagine_pulizia) non torna nella scheda
            if sp in clips and os.path.exists(clips[sp]):
                c.execute("UPDATE rilevazioni SET video=? WHERE id=?", (clips[sp], r["id"]))
        # 6. oggetti della memoria della scena -> oggetti (file letto prima: scene)
        for r in c.execute("SELECT id, chiave, camera, dati FROM rilevazioni WHERE fonte='scena'").fetchall():
            parts = r["chiave"].split(":")     # chiave vecchia con la posizione nell'elenco -> chiave stabile
            if len(parts) == 4:
                lt = (json.loads(r["dati"] or "{}").get("memoria_scena") or {}).get("learned")
                c.execute("UPDATE rilevazioni SET chiave=? WHERE id=?", (f"scena:{r['camera']}:{lt}", r["id"]))
        # oggetti della scena tolti in passato come doppioni dal sistema: filtrano ancora, quindi tornano visibili
        # nell'app (si possono vedere e dimenticare); restano tolti solo quelli eliminati dall'utente
        for t in c.execute("""SELECT e.chiave FROM eliminate e JOIN audit a ON a.n = (
                                SELECT max(n) FROM audit WHERE nodo=e.id AND azione='rilevazione eliminata')
                              WHERE e.chiave LIKE 'scena:%' AND a.chi='sistema'
                              AND a.prima LIKE '%"motivo": "doppione%'""").fetchall():
            c.execute("DELETE FROM eliminate WHERE chiave=?", (t[0],))     # solo l'ultima eliminazione conta
        for cam, s in scene.items():
            if not isinstance(s, dict):
                continue
            for k, o in enumerate(s.get("oggetti", [])):
                lt = o.get("learned")
                d = {"camera": cam, "riquadro": o.get("box"),
                     "inizio": dt.datetime.fromtimestamp(lt).astimezone().isoformat(timespec="seconds") if lt else None,
                     "da_classificare": False,
                     "dati": {"memoria_scena": {kk: o.get(kk) for kk in ("box", "p_max", "da_utente", "ir", "learned") if kk in o},
                              "specie_rilevatore": "oggetto"}}
                key = f"scena:{cam}:{o.get('learned') or json.dumps(o.get('box'))}"
                if c.execute("SELECT 1 FROM eliminate WHERE chiave=?", (key,)).fetchone():
                    continue      # doppione di un oggetto gia' riconosciuto: tolto dall'archivio (la memoria lo tiene)
                rid, new = add_detection(c, "scena", key, "oggetto", d, "migrazione")
                if new:
                    set_label(c, rid, "oggetti", None, chi="migrazione")
                    rep["oggetti_scena"] += 1
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    _ind_read_full.add(full_key)      # solo dopo un giro riuscito: se no il prossimo rilegge tutto il registro
    rep["stato"] = stats(c)
    return rep


def _store_label_info(c, rid, lab):
    """Etichetta vecchia con fiducia e comportamento (servono al silenzio delle persone note: solo fidate, non sospette)."""
    r = c.execute("SELECT dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
    d = json.loads(r["dati"] or "{}")
    d["etichetta"] = {k: lab.get(k) for k in ("chi", "persona", "cosa", "da", "fidata", "sospetto") if lab.get(k) is not None}
    c.execute("UPDATE rilevazioni SET dati=? WHERE id=?", (_j(d), rid))


def _event_files(cfg, cam, ev):
    """Spezzone e foto di un evento in EVENTS (eventi di prima del registro)."""
    day = ev.rsplit("_", 2)[-2]
    d = rec_root(cfg) / cam / day[:4] / day[5:7] / day[8:10] / "EVENTS"
    mp4 = sorted(d.glob(f"{ev}*.mp4")) if d.exists() else []
    jpg = sorted(d.glob(f"{ev}*.jpg")) if d.exists() else []
    return (str(mp4[0]) if mp4 else None), (str(jpg[0]) if jpg else None)


def _apply_old_label(c, rid, chi, persona, persons, rep):
    if persona and persona in persons:
        associate(c, [rid, persons[persona]], chi="migrazione")
        rep["classificate"] += 1
    elif chi in OLD_CAT:
        set_label(c, rid, OLD_CAT[chi], OLD_CAT_NAME.get(chi), chi="migrazione")
        rep["classificate"] += 1
        rep["nomi_vecchie_etichette"] += chi in OLD_CAT_NAME


# --------------------------------------------------------------------------- riga di comando
def _cfg() -> dict:
    return json.loads(percorsi.config().read_text())


def main(argv: list[str]) -> int:
    cfg = _cfg()
    c = connect(cfg)
    cmd = argv[0] if argv else "--help"
    out = None
    ensure_numbers(c)                 # prima di comporre i nomi mostrati (display_name); scrive solo se ne mancano
    if cmd == "--migra":
        out = migrate(cfg)
    elif cmd == "--stato":
        out = stats(c)
    elif cmd == "--assegna":
        out = assign_pending(cfg, apply="--applica" in argv)
    elif cmd == "--aggrega":
        out = aggregate(cfg, apply="--applica" in argv)
    elif cmd == "--proposte":
        out = candidates(cfg, c, argv[1])
    elif cmd == "--da-classificare":
        out = to_classify(cfg, int(argv[1]) if len(argv) > 1 else TODO_DAYS)
    elif cmd == "--evento":
        out = event_target(cfg, argv[1])
    elif cmd == "--chiedi":
        out = ask_event(cfg, argv[1])
    elif cmd == "--elimina-elemento":
        try:
            out = delete_identity(cfg, argv[1])
        except Exception as e:
            out = {"errore": str(e)}
    elif cmd == "--sposta":
        # --sposta DESTINAZIONE IMMAGINE [IMMAGINE…]
        try:
            out = move_images(cfg, argv[1], argv[2:])
        except Exception as e:
            out = {"errore": str(e)}
    elif cmd == "--classifica-automatica":
        out = auto_cycle(cfg)
    elif cmd == "--senza-impronta":
        out = printless(cfg)
    elif cmd == "--da-fare":
        out = {"da_classificare": todo_count(cfg, int(argv[1]) if len(argv) > 1 else TODO_DAYS)}
    elif cmd == "--nomi":
        out = {"nomi": names(cfg, argv[1] if len(argv) > 1 else None)}
    elif cmd == "--classifica":
        try:                          # l'app mostra il motivo vero (es. archivio occupato)
            out = classify(cfg, json.loads(sys.stdin.read() or "{}").get("assegnazioni", []))
        except Exception as e:
            out = {"errore": str(e)}
    elif cmd == "--pagina":
        out = page(cfg, argv[1])
    elif cmd == "--dettaglio":
        out = detail(cfg, argv[1])
    elif cmd == "--simili":
        out = {"simili": similar_roots(cfg, argv[1])}
    elif cmd == "--butta-doppioni-oggetti":
        c = connect(cfg)
        c.execute("BEGIN IMMEDIATE")
        try:
            out = prune_objects(cfg, c, trash=True)
            c.execute("COMMIT")
        except Exception:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        drop_pruned_files(c, out, trash=True)     # dopo il COMMIT, nel Cestino
    elif cmd == "--accorpa-veicoli":
        out = aggregate_vehicles(cfg, apply="--applica" in argv)
    elif cmd == "--accorpa-animali":
        out = aggregate_animals(cfg, apply="--applica" in argv, force=True)
    elif cmd == "--accorpa-oggetti":
        out = aggregate_objects(cfg, apply="--applica" in argv, force=True)
    elif cmd == "--imparati":
        out = learned(cfg)
    elif cmd == "--pulisci-senza-immagine":
        out = clean_imageless(cfg, apply="--applica" in argv, keep_named="--tieni-con-nome" in argv)
    elif cmd == "--miniature":
        out = migrate_thumbnails(cfg, apply="--applica" in argv)
    elif cmd == "--ritaglio":
        out = {"ritaglio": crop(cfg, argv[1])}
    elif cmd == "--fotogramma":
        out = {"immagine": frame(cfg, argv[1])}
    elif cmd == "--giornaliera":
        out = daily(cfg, dt.date.fromisoformat(argv[1]) if len(argv) > 1 else None)
    elif cmd == "--rapporto":
        d = db_path(cfg).parent / "rapporti"
        fs = sorted(d.glob("*.json")) if d.exists() else []
        f = (d / f"{argv[1]}.json") if len(argv) > 1 else (fs[-1] if fs else None)
        out = json.loads(f.read_text()) if f and f.exists() else {}
        out["giornate"] = [x.stem for x in fs][-30:]
    elif cmd == "--profilo":
        out = profile(c, root_of(c, argv[1]))
    elif cmd == "--nodo":
        out = node_view(c, argv[1])
    elif cmd == "--sequenza":
        # --sequenza ID [N] [PASSO]: la figura ingrandita in N istanti del filmato (assistente)
        out = sequence(cfg, argv[1], int(argv[2]) if len(argv) > 2 else 8, float(argv[3]) if len(argv) > 3 else None)
    elif cmd == "--mosaico":
        # JSON su stdin: {ids:[...]} | {identita: ID, campione: N} | {confronta: [A, B], campione: N}
        q = json.loads(sys.stdin.read() or "{}")
        out = mosaic(cfg, q.get("ids"), q.get("identita"), q.get("campione") or 12, q.get("confronta"))
    elif cmd == "--modifiche":
        # --modifiche [ULTIME] [DA_ORA] [IDENTITA']
        out = changes(cfg, int(argv[1]) if len(argv) > 1 and argv[1] else 20, (argv[2] or None) if len(argv) > 2 else None,
                      (argv[3] or None) if len(argv) > 3 else None)
    elif cmd in ("--gruppo", "--nome", "--associa", "--stacca", "--annulla", "--targa", "--dimentica", "--elimina-vuota",
                 "--ritratto",
                 "--correggi", "--dimentica-animale", "--non-imparato", "--verifica", "--verifica-tutte"):
        c.execute("BEGIN IMMEDIATE")
        try:
            if cmd == "--gruppo":
                before = _leaf_groups(c, [argv[1]])
                set_label(c, argv[1], argv[2], argv[3] if len(argv) > 3 else ...)
                _mark_teach(c, root_of(c, argv[1]), before)
                out = node_view(c, root_of(c, argv[1]))
            elif cmd == "--nome":
                set_label(c, argv[1], nome=argv[2])
                out = node_view(c, root_of(c, argv[1]))
            elif cmd == "--associa":
                extra = json.loads(sys.stdin.read() or "{}") if not sys.stdin.isatty() else {}
                before = _leaf_groups(c, argv[1:])
                out = {"radice": associate(c, argv[1:], extra.get("gruppo"), extra.get("nome"))}
                _mark_teach(c, out["radice"], before)
            elif cmd == "--targa":
                set_attr(c, argv[1], "targa", (argv[2] if len(argv) > 2 else "").upper().replace(" ", "") or None)
                out = {"targa": attrs(c, argv[1]).get("targa")}
            elif cmd == "--ritratto":
                # --ritratto IDENTITA' IMMAGINE: anteprima scelta dall'utente
                out = {"audit": [set_portrait(c, argv[1], argv[2])], "ritratto": portrait_of(c, argv[1])}
            elif cmd == "--stacca":
                padri = {(node(c, x) or {})["padre"] for x in argv[1:] if node(c, x)} - {None}
                out = {"audit": [detach(c, x) for x in argv[1:]]}     # piu' immagini: tutte o nessuna
                out["tolte"] = sorted(p for p in padri if not node(c, p))   # identita' rimaste vuote e tolte
            elif cmd == "--dimentica":
                out = forget_identity(c, argv[1])
            elif cmd == "--correggi":
                # figura classificata per errore (26/11, l'autore): staccata dall'identita' (se ci e' dentro) o senza
                # gruppo, torna in «Da classificare»; annullabile dalle modifiche come le altre azioni
                rid = argv[1]
                if node(c, rid)["padre"]:
                    out = {"audit": [detach(c, rid)]}
                else:
                    out = {"audit": [set_label(c, rid, None, None)]}
                    _requeue(c, rid)
            elif cmd == "--verifica":
                # --verifica ID giusta | sbagliata | altro RADICE ; piu' ID: --verifica-tutte RADICE (sotto)
                out = verify_auto(c, argv[1], argv[2] == "giusta", other=argv[3] if argv[2] == "altro" else None,
                                  group=argv[3] if argv[2] == "gruppo" else None)
            elif cmd == "--verifica-tutte":
                # «Sono tutte di …»: conferma tutte le immagini da verificare dell'identita' (una transazione)
                outs = [verify_auto(c, leaf, True) for leaf in leaves(c, root_of(c, argv[1])) if is_auto(c, leaf)]
                out = {"audit": [n for o in outs for n in o["audit"]], "confermate": len(outs)}
            elif cmd == "--dimentica-animale":
                out = forget_animal(c, argv[1])
            elif cmd == "--non-imparato":
                out = wrong_learned(c, argv[1])
            elif cmd == "--elimina-vuota":
                out = {"audit": delete_empty(c, argv[1])}
            else:
                # piu' numeri (es. una classificazione fatta di piu' modifiche): annullati nell'ordine dato, tutti o
                # nessuno; l'app li passa dal piu' recente
                nodes = [undo(c, int(x)) for x in argv[1:]]
                out = {"nodo": nodes[-1] if nodes else None}
            if cmd in ("--gruppo", "--nome", "--associa", "--correggi", "--verifica") and len(argv) > 1 \
                    and c.execute("SELECT 1 FROM rilevazioni WHERE id=?", (argv[1],)).fetchone():
                _need_image(cfg, c, argv[1])      # come nella classificazione: mai un'identita' senza immagine
            c.execute("COMMIT")
        except Exception as e:
            c.execute("ROLLBACK")
            out = {"errore": str(e)}
    else:
        print(__doc__)
        return 0 if cmd == "--help" else 2
    if isinstance(out, dict) and cmd in SHOWN_COMMANDS:
        # numeri delle identita' senza nome per l'app (elementName): «Vicino senza nome 3»; dati qui, anche a programma
        # spento, dopo il comando (un'associazione appena fatta ha gia' il suo)
        out["numeri_senza_nome"] = ensure_numbers(c)
    print(json.dumps(out, ensure_ascii=False, default=str))
    return 0


# comandi letti dall'app per mostrare identita' (gli altri restano senza la tabella dei numeri)
SHOWN_COMMANDS = {"--da-classificare", "--pagina", "--dettaglio", "--simili", "--imparati", "--evento", "--nodo",
                  "--proposte", "--gruppo", "--nome", "--associa", "--stacca", "--correggi", "--annulla"}


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
