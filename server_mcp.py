"""Server MCP di SentiaVMS (3/12, richiesta dell'autore): l'app pilotabile e interrogabile da un assistente AI.

Gira dentro il programma (come il canale locale della Live view, anteprima.py): c'e' finche' l'app e' accesa. Si
accende e si regola da Impostazioni › Sistema › «Server MCP» (config `server_mcp`); il programma se ne accorge da solo
(voce «in uso subito»: nessuna ripartenza) e apre, chiude o sposta l'ascolto.

Protocollo: MCP su HTTP «streamable» (JSON-RPC 2.0, POST /mcp, risposte application/json), scritto con la sola libreria
standard (niente pacchetti nuovi dentro l'app firmata). Per i client che parlano solo stdio (Claude Desktop) c'e'
mcp_ponte.py, che gira con il Python dell'app e inoltra qui.

Sicurezza (il server e' raggiungibile da qualsiasi assistente a cui lo si collega, anche se manipolato da un testo che
legge):
  - spento finche' non lo accende l'utente; ascolto solo su 127.0.0.1 salvo scelta «rete di casa»;
  - codice di accesso obbligatorio (Authorization: Bearer), Origin del browser controllato;
  - tre livelli: «lettura» (solo domande), «comandi» (quello che fanno la barra, il bot e l'Analisi forense),
    «completo» (anche le impostazioni);
  - NESSUN comando diretto alla centrale d'allarme o ai dispositivi delle automazioni (regole dell'autore: mai 1/3/4 alla
    centrale, mai i comandi vietati dei dispositivi); cambiare allarme e automazioni nelle impostazioni richiede in piu'
    `consenti_allarme_e_automazioni`;
  - segreti (token, chiavi, password negli indirizzi) MAI restituiti; il server MCP non puo' cambiare se stesso;
  - una riga nel registro del programma per ogni chiamata, le ultime anche in <dati>/.mcp_stato.json per l'app.

Gli strumenti che toccano l'archivio usano gli stessi script dell'app (python -I, sotto processo con limite di tempo):
stesse regole, stesse transazioni, niente moduli pesanti caricati nei thread del server.

  python server_mcp.py --strumenti      elenco degli strumenti per livello (pagina delle Impostazioni)
"""
import base64
import datetime as dt
import fcntl
import hmac
import json
import logging
import os
import re
import secrets as _secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402

NOME = "SentiaVMS"
VERSIONE = "1.0"
PORTA = 47812
PROTOCOLLI = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
LIVELLI = {"lettura": 0, "comandi": 1, "completo": 2}
MAX_TESTO = 70_000           # caratteri di un risultato (~20k token: sotto il limite dei client; oltre si accorcia)
MAX_CORPO = 4 * 1024 * 1024
LATO_IMMAGINE = 1280
CHIAMATE_INSIEME = 4
log = logging.getLogger("sentiavms")


# --------------------------------------------------------------------------- impostazioni
def settings(cfg: dict) -> dict:
    s = cfg.get("server_mcp") if isinstance(cfg.get("server_mcp"), dict) else {}
    try:
        port = int(s.get("porta") or PORTA)
    except (TypeError, ValueError):
        port = PORTA
    lvl = str(s.get("permessi") or "lettura")
    return {"attivo": bool(s.get("attivo")), "porta": port if 1024 <= port <= 65535 else PORTA,
            "rete": str(s.get("accesso") or "locale") == "rete",
            "permessi": lvl if lvl in LIVELLI else "lettura",
            "token": str(s.get("token") or ""),
            "allarme": bool(s.get("consenti_allarme_e_automazioni"))}


def load_cfg() -> dict:
    return json.loads(percorsi.config().read_text())


def _cams(cfg: dict) -> list[dict]:
    return [c for c in (cfg.get("telecamere") or cfg.get("cameras") or []) if isinstance(c, dict)]


def _name(c: dict) -> str:
    return str(c.get("nome") or c.get("name") or "")


def _cam(cfg: dict, name: str) -> dict:
    for c in _cams(cfg):
        if _name(c) == name:
            return c
    raise ToolError(f"telecamera «{name}» non trovata. Telecamere: {', '.join(_name(c) for c in _cams(cfg))}")


# --------------------------------------------------------------------------- segreti
SECRET_KEYS = {"secret", "local_key", "client_id", "bot_token", "auth_key", "codice_utente", "token",
               "access_key_id", "secret_access_key", "password", "codice_verifica", "api_key"}
_SECRET_RE = re.compile(r"(password|passwd|secret|token|api_key|local_key|auth_key)", re.I)
_URL_PW = re.compile(r"(://[^:/@\s\"']+:)[^@\s\"']+@")


def _is_secret_key(k) -> bool:
    return isinstance(k, str) and (k in SECRET_KEYS or bool(_SECRET_RE.search(k)))


def secret_values(cfg) -> set[str]:
    """Valori segreti del config (e password negli indirizzi), da togliere da qualsiasi testo restituito."""
    out = set()

    def walk(o, k=None):
        if isinstance(o, dict):
            for kk, v in o.items():
                walk(v, kk)
        elif isinstance(o, list):
            for v in o:
                walk(v, k)
        elif isinstance(o, str):
            if _is_secret_key(k) and len(o) >= 6 and "INSERISCI" not in o:
                out.add(o)
            for m in re.finditer(r"://[^:/@\s]+:([^@\s]+)@", o):
                if len(m.group(1)) >= 4:
                    out.add(m.group(1))
    walk(cfg)
    return out


def mask(obj, secrets: set[str]):
    if isinstance(obj, dict):
        return {k: ("•••" if _is_secret_key(k) and isinstance(v, str) and v and "INSERISCI" not in v else mask(v, secrets))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(v, secrets) for v in obj]
    if isinstance(obj, str):
        s = _URL_PW.sub(r"\1•••@", obj)
        for v in secrets:
            if v in s:
                s = s.replace(v, "•••")
        return s
    return obj


# --------------------------------------------------------------------------- strumenti: infrastruttura
class ToolError(Exception):
    pass


class Image:
    def __init__(self, data: bytes, note: str = ""):
        self.data, self.note = data, note


TOOLS: dict[str, dict] = {}


def tool(name: str, level: str, desc: str, props: dict | None = None, required=(), *, ro=True, destructive=False,
         idempotent=True, slow=False):
    def deco(fn):
        TOOLS[name] = {"fn": fn, "level": level, "slow": slow, "spec": {
            "name": name, "description": desc,
            "inputSchema": {"type": "object", "properties": props or {}, "required": list(required)},
            "annotations": {"readOnlyHint": ro, "destructiveHint": destructive, "idempotentHint": idempotent,
                            "openWorldHint": False}}}
        return fn
    return deco


_procs: set = set()
_procs_lock = threading.Lock()


_ctx = threading.local()


def for_assistant() -> bool:
    """Vero dentro una richiesta arrivata dal canale della chat dell'app."""
    return bool(getattr(_ctx, "assistente", False))


def run_script(script: str, args: list, stdin=None, timeout: float = 120, parse: bool = True):
    """Uno script dell'app come lo lancia l'app (python -I, JSON sull'ingresso standard), con limite di tempo."""
    cmd = [sys.executable, "-I", str(BASE / script), *[str(a) for a in args]]
    # da dove arriva una modifica dell'archivio (elementi.audit «via»): la chat dell'app o un'app esterna
    env = {**os.environ, "SENTIAVMS_VIA": "assistente" if for_assistant() else "mcp"}
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=str(BASE),
                         start_new_session=True, env=env)
    with _procs_lock:
        _procs.add(p)
    try:
        out, err = p.communicate(None if stdin is None else (stdin if isinstance(stdin, str) else json.dumps(stdin)),
                                 timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise ToolError(f"{script}: nessuna risposta in {int(timeout)} s")
    finally:
        with _procs_lock:
            _procs.discard(p)
    if not parse:
        if p.returncode:
            raise ToolError(f"{script}: {(err or out).strip()[-600:] or f'uscito con codice {p.returncode}'}")
        return {"ok": True, "uscita": out.strip()[-2000:]}
    line = next((ln for ln in reversed(out.splitlines()) if ln.startswith(("{", "["))), None)
    if line is None:
        raise ToolError(f"{script}: risposta non valida. {(err or out).strip()[-600:]}")
    try:
        res = json.loads(line)
    except ValueError:
        raise ToolError(f"{script}: risposta non leggibile")
    if isinstance(res, dict) and res.get("errore") and len(res) <= 2:
        raise ToolError(str(res["errore"]))
    return res


def _roots(cfg: dict) -> list[Path]:
    out = [percorsi.registrazioni(cfg), percorsi.analisi(cfg)]
    out += [Path(tempfile.gettempdir()) / "sentiavms-elementi"]
    return [p.resolve() for p in out]


def _safe_tmp(p) -> Path:
    """Immagine preparata da uno script dell'archivio: solo dalla sua cartella temporanea."""
    import tempfile
    if not p:
        raise ToolError("immagine non preparata")
    f = Path(p).resolve()
    base = (Path(tempfile.gettempdir()) / "sentiavms-elementi").resolve()
    if base not in f.parents or not f.exists():
        raise ToolError("immagine non disponibile")
    return f


def _safe_path(cfg: dict, p: str) -> Path:
    """File dentro le cartelle delle registrazioni e dell'analisi (o i ritagli temporanei dell'archivio): mai altrove."""
    q = Path(os.path.expanduser(p))
    if not q.is_absolute():
        q = percorsi.registrazioni(cfg) / q
    q = percorsi.risolvi(q, cfg).resolve()
    if not any(q == r or r in q.parents for r in _roots(cfg)):
        raise ToolError("percorso fuori dalle cartelle delle registrazioni e dell'analisi")
    if not q.is_file():
        raise ToolError(f"file non trovato: {p}")
    return q


def jpeg(input_args: list[str], side: int = LATO_IMMAGINE, timeout: float = 25) -> bytes:
    """Un'immagine JPEG (lato lungo <= side) da ffmpeg: file, video o flusso."""
    side = max(160, min(int(side or LATO_IMMAGINE), 2880))
    vf = f"scale='if(gt(iw,ih),min({side},iw),-2)':'if(gt(iw,ih),-2,min({side},ih))'"
    cmd = [percorsi.ffmpeg(), "-hide_banner", "-loglevel", "error", *input_args, "-frames:v", "1", "-vf", vf,
           "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "4", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ToolError(f"nessuna immagine in {int(timeout)} s")
    if r.returncode or not r.stdout:
        raise ToolError("immagine non ottenuta: " + (r.stderr.decode(errors="replace").strip()[-400:] or "errore"))
    return r.stdout


def _stream_args(cam: dict) -> list[str]:
    if cam.get("input_args"):
        return [str(a) for a in cam["input_args"]]
    url = str(cam.get("url") or "")
    if not url.startswith("rtsp://") or "INSERISCI" in url:
        raise ToolError("telecamera senza indirizzo completo")
    return ["-rtsp_transport", "tcp", "-i", url]


def _day(s, default=None) -> dt.date | None:
    if not s:
        return default
    try:
        return dt.date.fromisoformat(str(s))
    except ValueError:
        raise ToolError(f"data non valida (AAAA-MM-GG): {s}")


def edit_config(change):
    """Lettura, modifica e scrittura del config sotto lo stesso lock di bot, barra e sorveglianza (stesso formato,
    copia in config.json.bak, chmod 600). change(cfg) -> risultato; None/False = niente da scrivere."""
    import sorveglianza
    if percorsi.dato(".spostamento_in_corso").exists():
        raise ToolError("spostamento delle cartelle in corso: riprova quando e' finito")
    with open(sorveglianza.LOCK, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        raw = percorsi.config().read_text()
        cfg = json.loads(raw)
        res = change(cfg)
        if res:
            sorveglianza._write(cfg, raw)
    return res


# --------------------------------------------------------------------------- strumenti: lettura
@tool("stato_generale", "lettura",
      "Stato del programma adesso: telecamere fisiche (accese, in analisi, video ricevuto), eventi aperti, avvisi "
      "pronti o cosa manca, programmazioni, simulazione di presenza, spazio su disco, alba e tramonto. Punto di "
      "partenza per qualsiasi domanda.")
def t_stato(a, cfg):
    out = {"ora": dt.datetime.now().isoformat(timespec="seconds"), "programma": "acceso"}
    try:
        import sorveglianza
        out["telecamere"] = [{k: p[k] for k in ("nome", "posizione", "accesa", "pronta", "efficace", "membri")}
                             for p in sorveglianza.physical(cfg)]
    except Exception as e:
        out["telecamere"] = f"non lette: {e}"
    an = sys.modules.get("anteprima")
    if an is not None:
        try:
            out["carico"] = an.service_load()
        except Exception as e:
            out["carico"] = f"non letto: {e}"
    try:
        import notifiche
        out["avvisi"] = notifiche.readiness_summary(cfg)
    except Exception as e:
        out["avvisi"] = f"non letti: {e}"
    try:
        import programmazioni
        out["programmazioni"] = programmazioni.status(cfg)
    except Exception as e:
        out["programmazioni"] = f"non lette: {e}"
    s = cfg.get("simulazione_presenza") or {}
    out["simulazione_presenza"] = {"attiva": bool(s.get("attiva"))}
    pm = sys.modules.get("presenza")
    if pm is not None and s.get("attiva"):
        try:
            out["simulazione_presenza"]["stato"] = pm.get().summary()
        except Exception:
            pass
    try:
        reg = percorsi.registrazioni(cfg)
        du = shutil.disk_usage(reg if reg.exists() else Path.home())
        out["disco"] = {"cartella_registrazioni": str(reg), "liberi_gb": round(du.free / 1e9, 1),
                        "totale_gb": round(du.total / 1e9, 1),
                        "riserva_gb": cfg.get("spazio_libero_minimo_gb")}
    except Exception:
        pass
    try:
        import presenza
        sun = presenza.sun_times(dt.date.today(), *presenza.home(cfg))
        if sun:
            out["alba"], out["tramonto"] = sun[0].strftime("%H:%M"), sun[1].strftime("%H:%M")
    except Exception:
        pass
    try:
        out["carico_processore"] = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        pass
    out["permessi_mcp"] = "completo" if for_assistant() else settings(cfg)["permessi"]
    return out


@tool("telecamere", "lettura",
      "Tutte le telecamere del config (anche spente e gli obiettivi): posizione, accesa, ruolo dell'obiettivo, "
      "indirizzo (senza password), notifiche per evento e canale, prontezza degli avvisi con cosa manca, video "
      "ricevuto e analisi in corso.")
def t_telecamere(a, cfg):
    import notifiche
    an = sys.modules.get("anteprima")
    alive = set(an.connected()) if an else set()
    analyzing = set(an.service_load().get("camere_in_analisi", [])) if an else set()
    out = []
    for c in _cams(cfg):
        n = _name(c)
        r = {"nome": n, "posizione": c.get("posizione"), "attiva": bool(c.get("attiva")), "modello": c.get("_modello"),
             "ruolo": c.get("ruolo"), "indirizzo": c.get("url"), "registrazione_continua": c.get("registrazione_continua"),
             "giorni_conservazione": c.get("giorni_conservazione"), "video_ricevuto": n in alive,
             "in_analisi": n in analyzing}
        try:
            r["notifiche"] = notifiche.cam_channels(c, cfg)
            r["prontezza"] = notifiche.readiness(cfg, c)
        except Exception as e:
            r["prontezza"] = f"non letta: {e}"
        out.append(r)
    return out


@tool("leggi_impostazioni", "lettura",
      "Impostazioni (config) intere o una parte. percorso = elenco di chiavi; negli elenchi si usa il nome (per le "
      "telecamere) o il numero, es. [\"telecamere\", \"EZVIZ 1 superiore\", \"notifiche\"]. I segreti sono "
      "sostituiti da •••.",
      {"percorso": {"type": "array", "items": {"type": "string"}, "description": "chiavi dalla radice; vuoto = tutto"}})
def t_leggi_impostazioni(a, cfg):
    segs = a.get("percorso") or []
    node = cfg
    for s in segs:
        node = _child(node, s)
    return _short_blobs(node)


def _short_blobs(o):
    """Le immagini di riferimento delle aree (JPEG in base64, centinaia di migliaia di caratteri) non si mostrano."""
    if isinstance(o, dict):
        return {k: _short_blobs(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_short_blobs(v) for v in o]
    if isinstance(o, str) and len(o) > 4000:
        return f"<dati di {len(o)} caratteri (es. immagine di riferimento), non mostrati>"
    return o


def _child(node, seg):
    if isinstance(node, dict):
        if seg not in node:
            raise ToolError(f"voce «{seg}» non trovata (voci: {', '.join(k for k in node if not k.startswith('_'))})")
        return node[seg]
    if isinstance(node, list):
        for i, v in enumerate(node):
            if isinstance(v, dict) and (str(v.get("nome") or v.get("name") or v.get("id") or "") == str(seg)):
                return v
        if str(seg).lstrip("-").isdigit() and -len(node) <= int(seg) < len(node):
            return node[int(seg)]
        raise ToolError(f"elemento «{seg}» non trovato nell'elenco")
    raise ToolError(f"«{seg}»: non e' una sezione")


@tool("prontezza_avvisi", "lettura",
      "Per ogni telecamera e per i due eventi che avvisano (estraneo nella proprieta', telecamera accecata) quali "
      "canali partirebbero davvero e cosa manca. Stessa logica della pagina «Cosa ti avvisa».")
def t_prontezza(a, cfg):
    import notifiche
    rows = notifiche.readiness_all(cfg)
    return {"riepilogo": notifiche.readiness_summary(cfg, rows), "telecamere": rows}


def _when(s, default=None):
    """AAAA-MM-GG o AAAA-MM-GGTHH:MM -> (data, datetime o None)."""
    if not s:
        return default, None
    s = str(s).strip()
    try:
        if "T" in s or " " in s:
            t = dt.datetime.fromisoformat(s.replace(" ", "T"))
            return t.date(), t
        return dt.date.fromisoformat(s), None
    except ValueError:
        raise ToolError(f"data non valida (AAAA-MM-GG o AAAA-MM-GGTHH:MM): {s}")


def _who(cfg, events: set) -> dict:
    """evento -> chi era secondo l'archivio (nome o gruppo dell'identita'), dalle rilevazioni classificate."""
    import sqlite3 as _sq
    out: dict[str, list] = {}
    if not events:
        return out
    try:
        db = percorsi.analisi(cfg) / "elementi" / "elementi.sqlite"
        con = _sq.connect(f"file:{db}?mode=ro", uri=True)
        con.row_factory = _sq.Row
        q = f"SELECT id, evento FROM rilevazioni WHERE evento IN ({','.join('?' * len(events))})"
        for r in con.execute(q, sorted(events)).fetchall():
            nid, seen = r["id"], set()
            while True:
                row = con.execute("SELECT id, padre, gruppo, nome FROM nodi WHERE id=?", (nid,)).fetchone()
                if row is None or row["padre"] is None or nid in seen:
                    break
                seen.add(nid)
                nid = row["padre"]
            if row is not None and (row["gruppo"] or row["nome"]):
                lab = row["nome"] or {"familiari": "familiare", "vicini": "vicino", "sconosciuti": "sconosciuto",
                                      "animali": "animale", "oggetti": "oggetto", "disturbi": "disturbo"}.get(row["gruppo"], row["gruppo"])
                if lab not in out.setdefault(r["evento"], []):
                    out[r["evento"]].append(lab)
        con.close()
    except Exception as e:
        log.warning("MCP: chi era (registro): %s", e)
    return out


@tool("registro_eventi", "lettura",
      "Righe del registro della sorveglianza (in catena, scritto dal programma) in un periodo: esito di ogni evento "
      "(verdetto PERSONA / NON_CONFERMATO, voti, file), estraneo, accecamento, scartato, veicolo, volto, fisionomia, "
      "risposte all'allarme. Periodo con «dal»/«al» (giorni o anche orari AAAA-MM-GGTHH:MM) oppure «periodo» "
      "«stanotte» (dal tramonto di ieri all'alba di oggi) / «oggi». «forma» «cronologia» = una riga breve per evento "
      "con ora, telecamera, verdetto, chi era (dall'archivio, se classificato) e avvisi partiti: per «cosa e' "
      "successo stanotte». I percorsi dei file sono relativi alla cartella delle registrazioni. Dal piu' recente.",
      {"dal": {"type": "string", "description": "AAAA-MM-GG o AAAA-MM-GGTHH:MM (predefinito: oggi)"},
       "al": {"type": "string", "description": "AAAA-MM-GG o AAAA-MM-GGTHH:MM (predefinito: uguale a dal)"},
       "periodo": {"type": "string", "enum": ["stanotte", "oggi"]},
       "forma": {"type": "string", "enum": ["righe", "cronologia"], "description": "predefinito righe"},
       "telecamera": {"type": "string"},
       "tipi": {"type": "array", "items": {"type": "string"},
                "description": "predefinito: esito, estraneo, accecamento, scartato, veicolo"},
       "verdetto": {"type": "string", "description": "es. PERSONA"},
       "limite": {"type": "integer", "description": "righe (predefinito 50, massimo 1000)"},
       "completo": {"type": "boolean", "description": "anche percorsi, riquadri e impronte (righe lunghe)"}})
def t_registro(a, cfg):
    import registro_eventi
    t_from = t_to = None
    if a.get("periodo") == "stanotte":
        import presenza
        today = dt.date.today()
        home = presenza.home(cfg)
        sun_y, sun_t = presenza.sun_times(today - dt.timedelta(days=1), *home), presenza.sun_times(today, *home)
        t_from = sun_y[1] if sun_y else dt.datetime.combine(today - dt.timedelta(days=1), dt.time(18, 0))
        t_to = sun_t[0] if sun_t else dt.datetime.combine(today, dt.time(7, 0))
        start, end = t_from.date(), t_to.date()
    elif a.get("periodo") == "oggi":
        start = end = dt.date.today()
    else:
        start, t_from = _when(a.get("dal"), dt.date.today())
        end, t_to = _when(a.get("al"), start)
    kinds = set(a.get("tipi") or ["esito", "estraneo", "accecamento", "scartato", "veicolo"])
    rows = registro_eventi.read(cfg, start, end, kinds)

    def at(r):
        try:
            return dt.datetime.fromisoformat(str(r.get("inizio") or r.get("t"))).replace(tzinfo=None)
        except ValueError:
            return None
    if t_from or t_to:
        tf = t_from.replace(tzinfo=None) if t_from else None
        tt = t_to.replace(tzinfo=None) if t_to else None
        rows = [r for r in rows if at(r) and (tf is None or at(r) >= tf) and (tt is None or at(r) <= tt)]
    if a.get("telecamera"):
        rows = [r for r in rows if r.get("camera") == a["telecamera"] or str(r.get("camera", "")).startswith(a["telecamera"] + " ")]
    if a.get("verdetto"):
        rows = [r for r in rows if r.get("verdetto") == a["verdetto"]]
    rows.sort(key=lambda r: r.get("t", ""), reverse=True)
    lim = max(1, min(int(a.get("limite") or 50), 1000))
    period = {"dal": (t_from.isoformat(timespec="minutes") if t_from else str(start)),
              "al": (t_to.isoformat(timespec="minutes") if t_to else str(end))}
    if a.get("forma") == "cronologia":
        who = _who(cfg, {r["evento"] for r in rows[:lim] if r.get("evento")})
        lines = []
        for r in rows[:lim]:
            u = r.get("uscite") or {}
            sent = [k for k in ("foto", "alexa", "allarme", "automazioni", "luci") if u.get(k)]
            line = {"ora": str(r.get("inizio") or r.get("t"))[:19], "tipo": r.get("tipo"), "camera": r.get("camera")}
            for k in ("verdetto", "durata_s"):
                if r.get(k) is not None:
                    line[k] = r[k]
            if r.get("buio"):
                line["buio"] = True
            if who.get(r.get("evento")):
                line["chi"] = who[r["evento"]]
            if sent:
                line["avvisi"] = sent
            if (r.get("estraneo") or {}).get("scattato"):
                line["estraneo"] = True
            if r.get("evento"):
                line["evento"] = r["evento"]
            lines.append(line)
        return {"periodo": period, "totale": len(rows), "mostrate": len(lines), "cronologia": lines}
    heavy = set() if a.get("completo") else {"percorso", "riquadri", "prec", "impronta_aspetto", "v"}
    return {"periodo": period, "totale": len(rows), "mostrate": min(lim, len(rows)),
            "righe": [{k: v for k, v in r.items() if k not in heavy} for r in rows[:lim]]}


@tool("registrazioni", "lettura",
      "File salvati per giorno: spezzoni e foto degli eventi (EVENTS, DETTAGLIO), veicoli, accecamenti, registrazione "
      "continua, clip e screenshot. Percorsi relativi alla cartella delle registrazioni.",
      {"giorno": {"type": "string", "description": "AAAA-MM-GG (predefinito: oggi)"},
       "telecamera": {"type": "string"}, "limite": {"type": "integer", "description": "predefinito 300"}})
def t_registrazioni(a, cfg):
    day = _day(a.get("giorno"), dt.date.today())
    root = percorsi.registrazioni(cfg)
    names = [a["telecamera"]] if a.get("telecamera") else sorted(
        d.name for d in root.iterdir() if d.is_dir() and d.name not in ("FORENSE",) and not d.name.startswith(".")) \
        if root.exists() else []
    out, lim = [], max(1, min(int(a.get("limite") or 300), 3000))
    for n in names:
        base = root / n
        dirs = [base / f"{day:%Y/%m/%d}"]
        files = [f for d in dirs if d.exists() for f in d.rglob("*") if f.is_file() and not f.name.startswith(".")]
        tag = f"{day:%Y-%m-%d}"
        for extra in ("CLIP", "SCREENSHOT"):
            if (base / extra).exists():
                files += [f for f in (base / extra).iterdir() if f.is_file() and tag in f.name]
        for f in sorted(files):
            st = f.stat()
            out.append({"file": str(f.relative_to(root)), "mb": round(st.st_size / 1e6, 2),
                        "modificato": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")})
    return {"cartella": str(root), "giorno": str(day), "totale": len(out), "file": out[:lim]}


@tool("immagine", "lettura",
      "Mostra un'immagine salvata (foto di un evento, screenshot, ritaglio dell'archivio). percorso assoluto o "
      "relativo alla cartella delle registrazioni.",
      {"percorso": {"type": "string"}, "lato_max": {"type": "integer", "description": "pixel (predefinito 1280)"}},
      ["percorso"])
def t_immagine(a, cfg):
    p = _safe_path(cfg, a["percorso"])
    return Image(jpeg(["-i", str(p)], a.get("lato_max") or LATO_IMMAGINE), str(p.name))


_MANUALE: dict = {}


def _manuale() -> list[dict]:
    # manuale nella lingua dell'app (manuale/<lingua>/indice.json), altrimenti l'italiano; le immagini hanno percorsi
    # relativi alla cartella del manuale in tutte le lingue
    from lingua import attuale
    f = percorsi.manuale() / attuale() / "indice.json"
    if attuale() == "it" or not f.is_file():
        f = percorsi.manuale() / "indice.json"
    if not f.is_file():
        raise ToolError("manuale non disponibile in questa installazione")
    m = (str(f), f.stat().st_mtime)
    if _MANUALE.get("m") != m:
        _MANUALE.update(m=m, sezioni=json.loads(f.read_text())["sezioni"])
    return _MANUALE["sezioni"]


def _norm(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


_VUOTE = set("come cosa dove quando per con una uno del della delle dei degli che non nel nella sul sulla alla "
             "alle gli le lo la il di da in si mi ti ci fa fare faccio posso devo serve sono "
             "the and for with how what where when does can you your are this that from into".split())


@tool("manuale", "lettura",
      "Il manuale utente di SentiaVMS, a sezioni, con qualche disegno: per le domande su come si usa l'app (come "
      "si fa…, dove si trova…, cosa vuol dire…). «cerca» = parole della domanda -> sezioni piu' pertinenti con un "
      "estratto; «sezione» = id di una sezione -> testo completo ed elenco delle immagini; «sezione» + «immagine» "
      "(numero dall'elenco) -> l'immagine, da mostrare all'utente con il blocco immagine. Senza argomenti: l'indice.",
      {"cerca": {"type": "string"}, "sezione": {"type": "string"},
       "immagine": {"type": "integer", "description": "numero dell'immagine nella sezione (da 1)"}})
def t_manuale(a, cfg):
    sezioni = _manuale()
    if a.get("sezione"):
        s = next((x for x in sezioni if x["id"] == a["sezione"]), None)
        if s is None:
            raise ToolError("sezione inesistente: cerca prima con «cerca» o guarda l'indice")
        if a.get("immagine"):
            n = int(a["immagine"])
            if not 1 <= n <= len(s["immagini"]):
                raise ToolError(f"la sezione ha {len(s['immagini'])} immagini")
            im = s["immagini"][n - 1]
            p = (percorsi.manuale() / im["file"]).resolve()
            if percorsi.manuale().resolve() not in p.parents or not p.is_file():
                raise ToolError("immagine del manuale non trovata")
            return Image(jpeg(["-i", str(p)], LATO_IMMAGINE), im["didascalia"])
        return {"id": s["id"], "capitolo": s["capitolo"], "titolo": s["titolo"], "testo": s["testo"],
                "immagini": [{"n": i, "didascalia": x["didascalia"]} for i, x in enumerate(s["immagini"], 1)]}
    if a.get("cerca"):
        parole = [w for w in re.findall(r"\w+", _norm(a["cerca"])) if len(w) >= 3 and w not in _VUOTE]
        if not parole:
            raise ToolError("scrivi qualche parola da cercare")
        frase = _norm(a["cerca"]).strip()
        punti = []
        for s in sezioni:
            tit, txt = _norm(s["capitolo"] + " " + s["titolo"]), _norm(s["testo"])
            v = sum(4 * tit.count(w[:-1] if len(w) > 4 else w) + txt.count(w[:-1] if len(w) > 4 else w) for w in parole)
            v += 10 if len(frase) > 6 and frase in txt else 0
            v += 2 * sum(1 for w in parole if (w[:-1] if len(w) > 4 else w) in txt)      # parole diverse trovate
            if v:
                punti.append((v, s))
        punti.sort(key=lambda x: -x[0])
        out = []
        for _, s in punti[:5]:
            t = s["testo"]
            k = min((i for w in parole if (i := _norm(t).find(w[:-1] if len(w) > 4 else w)) >= 0), default=0)
            ini = max(0, k - 120)
            out.append({"id": s["id"], "capitolo": s["capitolo"], "titolo": s["titolo"],
                        "estratto": ("…" if ini else "") + t[ini:ini + 360].replace("\n", " ") + "…",
                        "immagini": len(s["immagini"])})
        return {"risultati": out} if out else {"risultati": [], "nota": "niente nel manuale con queste parole"}
    capitoli: dict[str, list] = {}
    for s in sezioni:
        capitoli.setdefault(s["capitolo"], []).append({"id": s["id"], "titolo": s["titolo"]})
    return {"capitoli": [{"capitolo": c, "sezioni": v} for c, v in capitoli.items()]}


@tool("fotogramma_video", "lettura",
      "Un fotogramma INTERO di uno spezzone salvato (mp4/ts) a un dato secondo. «percorso» del filmato, oppure «id» "
      "di una rilevazione (R-...: il suo filmato, all'istante della figura se «secondo» manca). Per una figura piccola "
      "o dubbia usa invece archivio_sequenza (ingrandita, piu' istanti in una sola immagine).",
      {"percorso": {"type": "string"}, "id": {"type": "string"},
       "secondo": {"type": "number", "description": "dall'inizio (predefinito 0, o l'istante della rilevazione)"},
       "lato_max": {"type": "integer"}})
def t_fotogramma(a, cfg):
    sec = a.get("secondo")
    if a.get("id"):
        rid = str(a["id"])
        if not rid.startswith("R-"):
            raise ToolError("«id» deve essere una rilevazione R-... (per un'identita' A-... usa archivio_mosaico)")
        card = run_script("elementi.py", ["--fotogramma", rid], timeout=90)
        import sqlite3 as _sq
        db = percorsi.analisi(cfg) / "elementi" / "elementi.sqlite"
        con = _sq.connect(f"file:{db}?mode=ro", uri=True)
        row = con.execute("SELECT video, video_secondo, dati FROM rilevazioni WHERE id=?", (rid,)).fetchone()
        con.close()
        if row is None:
            raise ToolError(f"rilevazione {rid} inesistente")
        video, vs, dati = row
        if not video or not Path(video).exists():
            if card.get("immagine"):
                return Image(jpeg(["-i", str(_safe_path(cfg, card["immagine"]))]), f"{rid}: il filmato non c'e' piu', ecco la foto")
            raise ToolError("il filmato di questa rilevazione non c'e' piu': prova archivio_immagine")
        if sec is None:
            try:
                t = json.loads(dati or "{}").get("t")
            except ValueError:
                t = None
            sec = t if t is not None else (vs or 0)
        p = _safe_path(cfg, video)
    else:
        if not a.get("percorso"):
            raise ToolError("serve «percorso» (un filmato .mp4/.ts) o «id» (R-...)")
        raw = str(a["percorso"])
        if re.match(r"^(R|A|PRES|S)-", raw):
            raise ToolError("questo e' un codice, non un percorso: per una rilevazione passa «id»")
        if raw.lower().endswith((".jpg", ".jpeg", ".png")):
            raise ToolError("e' una foto, non un filmato: usa lo strumento «immagine»")
        try:
            p = _safe_path(cfg, raw)
        except ToolError as e:
            raise ToolError(f"{e}. Percorsi dei filmati: dallo strumento «registrazioni» o con «id» della rilevazione")
    s_ = max(0.0, float(sec or 0))
    return Image(jpeg(["-ss", f"{s_:.2f}", "-i", str(p)], a.get("lato_max") or LATO_IMMAGINE), f"{p.name} a {s_:.1f} s")


@tool("istantanea", "lettura",
      "Immagine attuale di una telecamera (dal flusso principale, in rete locale). Funziona anche a telecamera spenta "
      "se ha l'indirizzo.",
      {"telecamera": {"type": "string"}, "lato_max": {"type": "integer"}}, ["telecamera"], slow=True)
def t_istantanea(a, cfg):
    c = _cam(cfg, a["telecamera"])
    return Image(jpeg(_stream_args(c), a.get("lato_max") or LATO_IMMAGINE, timeout=25),
                 f"{a['telecamera']} alle {dt.datetime.now():%H:%M:%S}")


@tool("rilevamenti_in_diretta", "lettura",
      "Ultimi riquadri trovati dal modello su una telecamera in analisi (persone che contano, troppo piccole o sfocate, "
      "altri oggetti), in frazioni dell'immagine.",
      {"telecamera": {"type": "string"}}, ["telecamera"])
def t_rilevamenti(a, cfg):
    an = sys.modules.get("anteprima")
    if an is None:
        raise ToolError("canale della Live view non attivo")
    return an.status(a["telecamera"], renew=False)


@tool("registro_programma", "lettura",
      "Ultime righe del registro del programma (recorder.log): errori, eventi, cambi di impostazioni.",
      {"righe": {"type": "integer", "description": "predefinito 200, massimo 3000"},
       "cerca": {"type": "string", "description": "solo le righe che contengono questo testo"}})
def t_log(a, cfg):
    f = percorsi.registro() / "recorder.log"
    if not f.exists():
        raise ToolError("registro non trovato")
    n = max(1, min(int(a.get("righe") or 200), 3000))
    with open(f, "rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - 4_000_000))
        lines = fh.read().decode("utf-8", errors="replace").splitlines()
    q = (a.get("cerca") or "").lower()
    if q:
        lines = [ln for ln in lines if q in ln.lower()]
    return "\n".join(lines[-n:])


@tool("verifica_registri", "lettura",
      "Controlla la catena di impronte dei registri della sorveglianza e delle classificazioni (manomissioni).",
      slow=True)
def t_verifica(a, cfg):
    return run_script("registro_eventi.py", ["--verifica"], timeout=300)


@tool("archivio_stato", "lettura", "Conteggi dell'archivio degli elementi (rilevazioni, identita', gruppi, da classificare).")
def t_arch_stato(a, cfg):
    return run_script("elementi.py", ["--stato"])


def _rel(cfg, p):
    """Percorso relativo alla cartella delle registrazioni (piu' corto; `immagine`/`fotogramma_video` lo accettano)."""
    if not p:
        return None
    try:
        return str(Path(p).relative_to(percorsi.registrazioni(cfg)))
    except Exception:
        return p


def _det_brief(cfg, r: dict) -> dict:
    """Una rilevazione in poche righe (al posto della vista completa dell'app)."""
    out = {"id": r["id"], "specie": r.get("specie")}
    if r.get("numero"):
        out["figura_n"] = r["numero"]
    for k in ("verdetto", "animale", "tipo_veicolo", "targa"):
        if r.get(k):
            out[k] = r[k]
    if r.get("buio"):
        out["buio"] = True
    if r.get("gruppo") or r.get("nome"):
        out["gia_classificata"] = {"gruppo": r.get("gruppo"), "nome": r.get("nome"), "radice": r.get("radice")}
    props = [{k: x.get(k) for k in ("radice", "nome", "gruppo", "p", "sostegno") if x.get(k) is not None}
             for x in (r.get("proposte") or [])[:3]]
    out["proposte"] = props
    out["immagine"] = ("nessuna" if r.get("senza_immagine") else "miniatura" if r.get("solo_miniatura") else
                       "foto+filmato" if r.get("video") and r.get("foto") else "filmato" if r.get("video") else "foto")
    if r.get("da_separare"):
        out["da_separare"] = True
    return out


@tool("archivio_da_classificare", "lettura",
      "Schede «Da classificare» dell'Analisi forense, COMPATTE e a pagine: per ogni scheda telecamera, ora e le "
      "rilevazioni (id R-...) con le proposte del sistema GIA' DENTRO (nome/gruppo/probabilita': non serve chiamare "
      "archivio_proposte) e che immagini esistono. Per vederle: archivio_mosaico con piu' id insieme.",
      {"pagina": {"type": "integer", "description": "predefinito 1"},
       "per_pagina": {"type": "integer", "description": "schede per pagina (predefinito 10, massimo 30)"},
       "telecamera": {"type": "string"}, "tipo": {"type": "string", "enum": ["eventi", "presenze"],
                                                  "description": "eventi della sorveglianza o presenze dell'indagine"},
       "scheda": {"type": "string", "description": "una sola scheda (id) con tutti i dettagli"},
       "giorni": {"type": "integer", "description": "ultimi N giorni (predefinito 30)"}})
def t_arch_todo(a, cfg):
    res = run_script("elementi.py", ["--da-classificare", int(a.get("giorni") or 30)])
    cards = res.get("schede") or []
    if a.get("scheda"):
        card = next((x for x in cards if x.get("scheda") == a["scheda"]), None)
        if card is None:
            raise ToolError("scheda non trovata fra quelle da classificare")
        card = dict(card)
        card["rilevazioni"] = [{k: v for k, v in r.items() if v not in (None, False, [], "")}
                               for r in card.get("rilevazioni") or []]
        for k in ("foto", "video"):
            card[k] = _rel(cfg, card.get(k))
        for r in card["rilevazioni"]:
            for k in ("foto", "video"):
                if k in r:
                    r[k] = _rel(cfg, r[k])
        return card
    if a.get("telecamera"):
        cards = [x for x in cards if x.get("camera") == a["telecamera"] or str(x.get("camera", "")).startswith(a["telecamera"])]
    if a.get("tipo"):
        ev = a["tipo"] == "eventi"
        cards = [x for x in cards if bool(x.get("evento")) == ev]
    per = max(1, min(int(a.get("per_pagina") or 10), 30))
    pages = max(1, (len(cards) + per - 1) // per)
    pg = max(1, min(int(a.get("pagina") or 1), pages))
    out = []
    for x in cards[(pg - 1) * per: pg * per]:
        rils = x.get("rilevazioni") or []
        out.append({"scheda": x.get("scheda"), "tipo": "evento" if x.get("evento") else "presenza",
                    "camera": x.get("camera"), "inizio": (x.get("inizio") or "")[:19],
                    "rilevazioni": [_det_brief(cfg, r) for r in rils]})
    return {"totale_schede": len(cards), "pagina": pg, "pagine": pages, "schede": out,
            **({"pagina_successiva": pg + 1} if pg < pages else {}),
            **({"senza_file": res["senza_file"]} if res.get("senza_file") else {})}


@tool("archivio_pagina", "lettura",
      "Identita' di una sezione dell'archivio (persone, veicoli, animali, oggetti), compatte: id, nome mostrato, "
      "gruppo, passaggi, primo/ultimo, telecamere, id del ritratto. Filtri: «cerca» (nome), «gruppo»; ordine e limite.",
      {"sezione": {"type": "string", "enum": ["persone", "veicoli", "animali", "oggetti"]},
       "cerca": {"type": "string", "description": "parte del nome (es. «romano»)"},
       "gruppo": {"type": "string", "enum": ["familiari", "vicini", "sconosciuti", "animali", "oggetti", "disturbi"]},
       "ordina": {"type": "string", "enum": ["recenti", "passaggi", "nome"], "description": "predefinito recenti"},
       "limite": {"type": "integer", "description": "predefinito 40"}}, ["sezione"])
def t_arch_page(a, cfg):
    res = run_script("elementi.py", ["--pagina", a["sezione"]])
    nums = res.get("numeri_senza_nome") or {}
    items = []
    for x in res.get("identita") or []:
        name = x.get("nome")
        if not name and x.get("gruppo") and nums.get(x["id"]):
            name = f"{({'familiari': 'Familiare', 'vicini': 'Vicino', 'sconosciuti': 'Sconosciuto', 'animali': 'Animale', 'oggetti': 'Oggetto', 'disturbi': 'Disturbo'}).get(x['gruppo'], 'Senza nome')} senza nome {nums[x['id']]}"
        items.append({"id": x.get("id"), "nome": name or "Non classificato", "gruppo": x.get("gruppo"),
                      "passaggi": x.get("passaggi"), "primo": (x.get("primo") or "")[:16], "ultimo": (x.get("ultimo") or "")[:16],
                      "telecamere": x.get("telecamere"), "ritratto": (x.get("ritratto") or {}).get("id"),
                      **({"da_verificare": x["da_verificare"]} if x.get("da_verificare") else {}),
                      **({"archiviata": True} if x.get("archiviata") else {})})
    if a.get("cerca"):
        q = a["cerca"].lower()
        items = [x for x in items if q in (x["nome"] or "").lower() or q in (x["id"] or "").lower()]
    if a.get("gruppo"):
        items = [x for x in items if x["gruppo"] == a["gruppo"]]
    order = a.get("ordina") or "recenti"
    if order == "passaggi":
        items.sort(key=lambda x: -(x["passaggi"] or 0))
    elif order == "nome":
        items.sort(key=lambda x: (x["nome"] or "").lower())
    else:
        items.sort(key=lambda x: x["ultimo"] or "", reverse=True)
    lim = max(1, min(int(a.get("limite") or 40), 200))
    return {"sezione": a["sezione"], "totale": len(items), "mostrate": min(lim, len(items)), "identita": items[:lim]}


@tool("archivio_identita", "lettura",
      "Un'identita' (A-...) o una rilevazione (R-...), compatta: nome, gruppo, attributi, profilo, dataset, ritratto, "
      "immagini da verificare e le rilevazioni piu' recenti (id, data, telecamera, nel_dataset, immagine). Per vedere "
      "com'e' davvero l'identita' usa archivio_mosaico con «identita». «rilevazioni_pagina» per le altre; «albero» "
      "per la struttura delle unioni (grande).",
      {"id": {"type": "string"}, "rilevazioni_pagina": {"type": "integer", "description": "20 per pagina (predefinito 1)"},
       "albero": {"type": "boolean"}}, ["id"])
def t_arch_detail(a, cfg):
    res = run_script("elementi.py", ["--dettaglio", a["id"]])
    rils = res.get("rilevazioni") or []
    rils.sort(key=lambda r: r.get("inizio") or "", reverse=True)
    pg = max(1, int(a.get("rilevazioni_pagina") or 1))
    page = rils[(pg - 1) * 20: pg * 20]
    out = {k: res.get(k) for k in ("id", "tipo", "specie", "gruppo", "nome", "automatico") if k in res}
    if res.get("attributi"):
        out["attributi"] = {k: v for k, v in res["attributi"].items() if not k.startswith("doppioni")}
    if res.get("profilo"):
        out["profilo"] = res["profilo"]
    ds = res.get("dataset") or {}
    if ds:
        out["dataset"] = {k: ds.get(k) for k in ("attive", "totale", "stato", "situazioni") if k in ds}
    if res.get("ritratto"):
        out["ritratto"] = (res["ritratto"] or {}).get("id")
    out["passaggi"] = len(rils)
    da_ver = [r["id"] for r in rils if r.get("da_verificare")]
    if da_ver:
        out["da_verificare"] = da_ver[:30]
    out["telecamere"] = sorted({r.get("camera") for r in rils if r.get("camera")})
    out["rilevazioni"] = [{"id": r.get("id"), "data": (r.get("inizio") or "")[:16], "camera": r.get("camera"),
                           "nel_dataset": bool(r.get("nel_dataset")),
                           "immagine": ("nessuna" if r.get("senza_immagine") else "miniatura" if r.get("solo_miniatura")
                                        else "si'"),
                           **({"animale": r["animale"]} if r.get("animale") else {}),
                           **({"targa": r["targa"]} if r.get("targa") else {}),
                           **({"insieme_a": r["insieme"]} if r.get("insieme") else {})} for r in page]
    out["rilevazioni_pagina"] = {"pagina": pg, "pagine": max(1, (len(rils) + 19) // 20)}
    if a.get("albero"):
        out["albero"] = res.get("albero")
    return out


@tool("archivio_proposte", "lettura", "Proposte di classificazione per una rilevazione (chi potrebbe essere, con probabilita').",
      {"id": {"type": "string"}}, ["id"])
def t_arch_prop(a, cfg):
    return run_script("elementi.py", ["--proposte", a["id"]])


@tool("archivio_imparati", "lettura", "Animali e oggetti classificati, che il sistema riconosce e non segnala (scheda «Elementi che non generano eventi»).")
def t_arch_learned(a, cfg):
    return run_script("elementi.py", ["--imparati"])


@tool("archivio_immagine", "lettura",
      "Immagine di una rilevazione: ritaglio della figura dal fotogramma originale, o il fotogramma intero.",
      {"id": {"type": "string"}, "tipo": {"type": "string", "enum": ["ritaglio", "fotogramma"]}}, ["id"], slow=True)
def t_arch_img(a, cfg):
    kind = a.get("tipo") or "ritaglio"
    r = run_script("elementi.py", ["--ritaglio" if kind == "ritaglio" else "--fotogramma", a["id"]], timeout=90)
    p = r.get("ritaglio") or r.get("immagine")
    if not p and kind == "ritaglio":        # senza riquadro da ritagliare: il fotogramma (o la foto) intero
        kind = "fotogramma intero: ritaglio non disponibile"
        p = run_script("elementi.py", ["--fotogramma", a["id"]], timeout=90).get("immagine")
    if not p:      # foto e filmato ruotati via: la miniatura che l'archivio tiene (se c'e')
        try:
            r = run_script("elementi.py", ["--mosaico"], stdin={"ids": [a["id"]]}, timeout=90)
            return Image(jpeg(["-i", str(_safe_tmp(r.get("immagine")))]), f"{a['id']} (miniatura: foto e filmato non ci sono piu')")
        except ToolError:
            raise ToolError("nessuna immagine per questa rilevazione: foto, filmato e miniatura non ci sono piu'")
    return Image(jpeg(["-i", str(_safe_path(cfg, p))]), f"{a['id']} ({kind})")


@tool("archivio_sequenza", "lettura",
      "La figura di una rilevazione INGRANDITA nel tempo: un'unica immagine con 6-12 istanti del filmato, ritagliati "
      "sulla zona della figura alla risoluzione originale e numerati con il secondo (riquadro rosso nell'istante della "
      "rilevazione). Per decidere cos'e' una figura piccola o dubbia: UNA chiamata al posto di tanti fotogrammi interi. "
      "Dice anche quanti pixel e' alta la figura (sotto ~40 non si puo' decidere con sicurezza).",
      {"id": {"type": "string", "description": "rilevazione R-..."},
       "istanti": {"type": "integer", "description": "quanti (predefinito 8, massimo 16)"},
       "intervallo_s": {"type": "number", "description": "secondi fra un istante e l'altro (predefinito 0,5-1)"}},
      ["id"], slow=True)
def t_arch_seq(a, cfg):
    args = ["--sequenza", a["id"], int(a.get("istanti") or 8)]
    if a.get("intervallo_s"):
        args.append(float(a["intervallo_s"]))
    r = run_script("elementi.py", args, timeout=120)
    img = _safe_tmp(r.get("immagine"))
    note = f"{a['id']}: istanti {r.get('istanti_s')} s (rilevazione a {r.get('istante_rilevazione_s')} s)"
    if r.get("altezza_figura_px"):
        note += f"; figura alta circa {r['altezza_figura_px']} px nell'originale"
    if r.get("nota"):
        note += f". ATTENZIONE: {r['nota']}"
    return Image(jpeg(["-i", str(img)]), note)


@tool("archivio_mosaico", "lettura",
      "Piu' immagini numerate in UNA sola (ritagli delle figure, o le miniature quando le foto non ci sono piu'), con "
      "la legenda numero -> id, data, telecamera. Tre modi: «ids» (fino a 16 rilevazioni, es. le schede da "
      "classificare), «identita» (un campione di un'identita' A-... distribuito nel tempo: guardalo PRIMA di unire o "
      "dare un nome), «confronta» [A, B] (due identita' su due righe).",
      {"ids": {"type": "array", "items": {"type": "string"}},
       "identita": {"type": "string"},
       "confronta": {"type": "array", "items": {"type": "string"}},
       "campione": {"type": "integer", "description": "immagini per identita' (predefinito 12, confronta 8)"}},
      slow=True)
def t_arch_mosaic(a, cfg):
    q = {k: a[k] for k in ("ids", "identita", "confronta", "campione") if a.get(k)}
    if not (q.get("ids") or q.get("identita") or q.get("confronta")):
        raise ToolError("serve «ids», «identita» o «confronta»")
    r = run_script("elementi.py", ["--mosaico"], stdin=q, timeout=180)
    img = _safe_tmp(r.get("immagine"))
    leg = "; ".join(f"{x['n']}={x['id']} {x.get('data') or ''} {x.get('telecamera') or ''}"
                    + (f" [{x['identita']}]" if x.get("identita") and not q.get("identita") else "")
                    + (" (dataset)" if x.get("nel_dataset") else "") + (f" ({x['immagine']})" if x.get("immagine") != "foto" else "")
                    for x in r.get("legenda") or [])
    rows = r.get("righe")
    if rows:
        leg = " | ".join(f"riga {x['riga']} = {x['identita']}" for x in rows) + ". " + leg
    return Image(jpeg(["-i", str(img)]), "Mosaico: " + leg)


@tool("ingrandisci", "lettura",
      "Ingrandisce un'AREA di una foto o di un fotogramma di un filmato e ne migliora la qualita'. Fonte: «percorso» "
      "di una foto, oppure «percorso» di un filmato + «secondo», oppure «id» di una rilevazione (R-...: il suo filmato "
      "all'istante della figura; zona predefinita = la figura con margine). «zona» [x0, y0, x1, y1] in frazioni "
      "dell'immagine intera (0 = sinistra/alto, 1 = destra/basso). «modo»: «fedele» (predefinito: NON inventa "
      "niente; da un filmato combina piu' fotogrammi vicini allineati, meno rumore e compressione con informazione "
      "vera) oppure «ia» (Real-ESRGAN: piu' nitido e pulito, ma RICOSTRUISCE dettagli che possono non esserci e puo' "
      "cancellarne altri: usalo per capire forma e tipo, MAI per riconoscere un volto, leggere una targa o "
      "identificare qualcuno; l'immagine porta la scritta). Scegli tu il modo in base al caso; se usi «ia» dillo "
      "all'utente.",
      {"percorso": {"type": "string", "description": "foto (.jpg/.png) o filmato (.mp4/.ts)"},
       "secondo": {"type": "number", "description": "solo filmati: istante (predefinito 0, o quello della rilevazione)"},
       "id": {"type": "string", "description": "rilevazione R-... (al posto del percorso)"},
       "zona": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
                "description": "[x0, y0, x1, y1] in frazioni 0-1 dell'immagine intera"},
       "modo": {"type": "string", "enum": ["fedele", "ia"]},
       "fattore": {"type": "number", "description": "solo «fedele»: 1,5-4 (predefinito 3); «ia» ingrandisce x4"},
       "fotogrammi": {"type": "integer", "description": "solo filmati: quanti combinarne (3-15, predefinito 9)"}},
      slow=True)
def t_ingrandisci(a, cfg):
    q = {k: a[k] for k in ("secondo", "id", "zona", "modo", "fattore", "fotogrammi") if a.get(k) is not None}
    if a.get("percorso"):
        raw = str(a["percorso"])
        if re.match(r"^(R|A|PRES|S)-", raw):
            raise ToolError("questo e' un codice, non un percorso: per una rilevazione passa «id»")
        q["percorso"] = str(_safe_path(cfg, raw))
    elif not a.get("id"):
        raise ToolError("serve «percorso» (foto o filmato) o «id» (R-...)")
    z = q.get("zona")
    if z is not None and (len(z) != 4 or not all(isinstance(v, (int, float)) and -0.01 <= v <= 1.01 for v in z)):
        raise ToolError("«zona» = [x0, y0, x1, y1] con valori fra 0 e 1 (frazioni dell'immagine intera)")
    r = run_script("ingrandisci.py", [], stdin=q, timeout=120)
    img = _safe_tmp(r.get("immagine"))
    note = (f"{r.get('fonte')}: zona {r.get('zona')}, area originale {r.get('area_originale_px')} px -> "
            f"{r.get('dimensione')} px. {r.get('nota')}")
    return Image(jpeg(["-i", str(img)]), note)


@tool("archivio_modifiche", "lettura",
      "Ultime modifiche fatte all'archivio (anche in chat passate), in parole: numero (per «annulla» di "
      "archivio_modifica), ora, cosa, prima e dopo, se annullata/annullabile, da dove («assistente», «app», «mcp»).",
      {"ultime": {"type": "integer", "description": "predefinito 20"},
       "da": {"type": "string", "description": "dall'ora AAAA-MM-GGTHH:MM (facoltativo)"},
       "identita": {"type": "string", "description": "solo le modifiche di questa identita' (facoltativo)"}})
def t_arch_changes(a, cfg):
    return run_script("elementi.py", ["--modifiche", int(a.get("ultime") or 20), a.get("da") or "", a.get("identita") or ""])


@tool("accorpamenti_proposti", "lettura",
      "Possibili stesse identita' da unire (dubbi del sistema) in una sezione: destinazione, frammenti con "
      "probabilita', passaggi, id del ritratto e se ha ancora un'immagine. Prima di unire guarda archivio_mosaico "
      "«confronta» [destinazione, frammento].",
      {"sezione": {"type": "string", "enum": ["persone", "veicoli", "animali", "oggetti"]}}, ["sezione"])
def t_accorpa_prop(a, cfg):
    res = run_script("accorpa.py", ["--proposte", a["sezione"]])

    def portrait(x):
        r = x.pop("ritratto", None) or {}
        x["ritratto"] = r.get("id")
        x["con_immagine"] = bool(r.get("foto") and Path(r["foto"]).exists())
        return x
    for d in (res.get("dubbi") or []) + (res.get("automatici") or []):
        if isinstance(d, dict):
            portrait(d)
            for f in d.get("frammenti") or []:
                portrait(f)
    return res


@tool("comportamenti", "lettura",
      "Analisi comportamentale: stato, quadro generale delle abitudini, analisi di una giornata (osservazioni e prove "
      "proposte), abitudini di un'identita'. Per tutto cio' che riguarda UNA persona o UN veicolo (abitudini, episodi "
      "fuori dal solito, grafici per giorno o per ora) usa «episodi»: in una sola chiamata da' gli episodi con "
      "l'esito gia' calcolato (come al solito / fuori dal solito / gia' visto / nuovo, con il perche'), i conteggi per "
      "giornata e per ora pronti per i grafici e le abitudini. Per un GRUPPO in un periodo (es. i vicini nell'ultima "
      "settimana) usa «gruppo»: una riga per identita' con episodi, esiti, conteggi per ora e abitudini. Non serve "
      "ricostruirli con interroga_database.",
      {"azione": {"type": "string", "enum": ["episodi", "gruppo", "stato", "quadro", "analisi", "profilo"]},
       "argomento": {"type": "string", "description": "nome o id (A-...) della persona o del veicolo per «episodi»; "
                                                      "gruppo (familiari, vicini, sconosciuti) per «gruppo»; "
                                                      "giornata AAAA-MM-GG per «analisi»; id A-... per «profilo»"},
       "dal": {"type": "string", "description": "«episodi» e «gruppo»: dalla giornata AAAA-MM-GG (facoltativo)"},
       "al": {"type": "string", "description": "«episodi» e «gruppo»: fino alla giornata AAAA-MM-GG (facoltativo)"},
       "specie": {"type": "string", "enum": ["persona", "veicolo"], "description": "solo «gruppo» (facoltativo)"}},
      ["azione"])
def t_comportamenti(a, cfg):
    act = a["azione"]
    args = {"stato": ["--stato"], "quadro": ["--quadro"]}.get(act)
    if args is None:
        if not a.get("argomento"):
            raise ToolError("serve «argomento»")
        if act in ("episodi", "gruppo"):
            args = ["--" + act, a["argomento"]]
            if act == "gruppo" and a.get("specie"):
                args += ["--specie", a["specie"]]
            for k in ("dal", "al"):
                if a.get(k):
                    if not re.match(r"^\d{4}-\d{2}-\d{2}$", a[k]):
                        raise ToolError(f"«{k}» deve essere una giornata AAAA-MM-GG")
                    args += [f"--{k}", a[k]]
        else:
            args = ["--analisi" if act == "analisi" else "--profilo", a["argomento"]]
    return run_script("comportamenti.py", args, timeout=180)


@tool("resoconto_giornata", "lettura",
      "Resoconto di una giornata (dall'alba all'alba): copertura delle telecamere, persone non di casa, veicoli, "
      "ingressi, scostamenti dalle abitudini, cosa ha fatto il sistema.",
      {"giornata": {"type": "string", "description": "AAAA-MM-GG (predefinito: l'ultima conclusa)"}}, slow=True)
def t_giornata(a, cfg):
    return run_script("giornata.py", ["--giornata", a.get("giornata") or ""], timeout=240)


@tool("veicoli", "lettura",
      "Veicoli: eventi recenti (arrivi, partenze, targhe), veicoli noti, analisi dei veicoli che tornano (basisti).",
      {"azione": {"type": "string", "enum": ["eventi", "noti", "basisti"]},
       "giorni": {"type": "integer", "description": "predefinito 14 (eventi) / 30 (basisti)"}}, ["azione"])
def t_veicoli(a, cfg):
    args = ["--" + a["azione"]]
    if a["azione"] != "noti" and a.get("giorni"):
        args.append(int(a["giorni"]))
    return run_script("veicoli.py", args, timeout=180)


@tool("programmazioni", "lettura", "Programmazioni dell'analisi: in corso, fine, interrotte, prossimo inizio.")
def t_programmazioni(a, cfg):
    import programmazioni
    return {"programmazioni": programmazioni.status(cfg),
            "definizioni": cfg.get("programmazioni") or []}


DATABASES = {"elementi": ("elementi", "elementi.sqlite"), "comportamenti": ("comportamenti", "comportamenti.sqlite")}


@tool("interroga_database", "lettura",
      "Interrogazione SQL in SOLA LETTURA sugli archivi, per CONTEGGI e STATISTICHE che gli altri strumenti non danno: "
      "«elementi» (rilevazioni, nodi/identita', attributi, audit) e «comportamenti» (osservazioni, prove, analisi). Per "
      "schede da classificare, identita', proposte e immagini usa gli strumenti archivio_*. Senza sql restituisce lo "
      "schema con il numero di righe di ogni tabella.",
      {"database": {"type": "string", "enum": list(DATABASES)},
       "sql": {"type": "string", "description": "una sola istruzione SELECT / WITH"},
       "limite": {"type": "integer", "description": "righe (predefinito 200, massimo 5000)"}}, ["database"])
def t_sql(a, cfg):
    sub, fn = DATABASES[a["database"]]
    f = percorsi.analisi(cfg) / sub / fn
    if not f.exists():
        raise ToolError("archivio non ancora creato")
    c = sqlite3.connect(f"file:{f}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    deadline = time.monotonic() + 20
    c.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    try:
        sql = (a.get("sql") or "").strip().rstrip(";")
        if not sql:
            tabs = c.execute("SELECT name, sql FROM sqlite_master WHERE type IN ('table','view') "
                             "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
            return {"tabelle": [{"nome": t["name"], "schema": t["sql"],
                                 "righe": c.execute(f'SELECT COUNT(*) FROM "{t["name"]}"').fetchone()[0]}
                                for t in tabs]}
        if not re.match(r"(?is)^\s*(select|with)\b", sql) or ";" in sql:
            raise ToolError("solo una istruzione SELECT o WITH")
        lim = max(1, min(int(a.get("limite") or 200), 5000))
        cur = c.execute(sql)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(lim + 1)
        return {"colonne": cols, "righe": [list(r) for r in rows[:lim]], "troncato": len(rows) > lim}
    except sqlite3.OperationalError as e:
        raise ToolError(f"SQL: {e}")
    finally:
        c.close()


@tool("cerca_telecamere", "lettura",
      "Cerca le telecamere nella rete di casa (Tuya, EZVIZ, altre ONVIF) in sola lettura; dice quali sono gia' "
      "aggiunte. Circa 30 secondi.",
      {"marca": {"type": "string", "enum": ["tutte", "tuya", "ezviz"]}}, slow=True)
def t_cerca(a, cfg):
    return run_script("cerca_telecamere.py", ["--marca", a.get("marca") or "tutte"], timeout=120)


# --------------------------------------------------------------------------- strumenti: comandi
@tool("sorveglianza_imposta", "comandi",
      "Accende o spegne telecamere fisiche (gli obiettivi insieme), come il bot e la barra; l'esito va su Telegram. "
      "O telecamere = {nome: true/false}, o gruppo + accendi.",
      {"telecamere": {"type": "object", "additionalProperties": {"type": "boolean"}},
       "gruppo": {"type": "string", "enum": ["tutte", "esterne", "interne"]},
       "accendi": {"type": "boolean"}}, ro=False)
def t_sorv(a, cfg):
    import sorveglianza
    change = {str(k): bool(v) for k, v in (a.get("telecamere") or {}).items()}
    if not change and a.get("gruppo"):
        if "accendi" not in a:
            raise ToolError("con «gruppo» serve «accendi»")
        g = {"tutte": "all", "esterne": "est", "interne": "int"}[a["gruppo"]]
        change = sorveglianza.targets(cfg, f"{'on' if a['accendi'] else 'off'}:{g}")
    if not change:
        raise ToolError("niente da cambiare: indica «telecamere» o «gruppo» e «accendi»")
    known = {p["nome"] for p in sorveglianza.physical(cfg)}
    bad = [k for k in change if k not in known]
    if bad:
        raise ToolError(f"telecamere sconosciute: {', '.join(bad)} (fisiche: {', '.join(sorted(known))})")
    return run_script("sorveglianza.py", ["--imposta", json.dumps(change), "--da", "da un assistente (MCP)"], timeout=90)


@tool("presenza_imposta", "comandi",
      "Accende o spegne la simulazione di presenza (luci Shelly, segue la sua programmazione), come il bot.",
      {"attiva": {"type": "boolean"}}, ["attiva"], ro=False)
def t_presenza(a, cfg):
    on = bool(a["attiva"])

    def change(c):
        s = c.get("simulazione_presenza")
        if not isinstance(s, dict):
            raise ToolError("simulazione di presenza non configurata")
        if bool(s.get("attiva")) == on:
            return False
        s["attiva"] = on
        return True
    changed = edit_config(change)
    text = f"Simulazione presenza {'attivata' if on else 'disattivata'} da un assistente (MCP)."
    if changed:
        log.warning("MCP: %s", text)
        _telegram(text)
    return {"cambiato": bool(changed), "attiva": on}


def _telegram(text: str):
    try:
        import telegram
        cfg = load_cfg()
        if telegram.configured(cfg):
            telegram.send_text(cfg, text)
    except Exception as e:
        log.warning("MCP: messaggio Telegram non inviato: %s", e)


@tool("programmazione_interrompi", "comandi",
      "Interrompe l'occorrenza in corso di una programmazione (riprende la volta dopo), come il bot.",
      {"id": {"type": "string"}}, ["id"], ro=False)
def t_prog_stop(a, cfg):
    import programmazioni
    r = programmazioni.interrupt(str(a["id"]))
    if not r.get("ok"):
        raise ToolError(r.get("errore") or "non interrotta")
    return r


PTZ_DIR = {"su": "0", "su-destra": "1", "destra": "2", "giu-destra": "3", "giu": "4", "giu-sinistra": "5",
           "sinistra": "6", "su-sinistra": "7"}


@tool("ptz_muovi", "comandi",
      "Muove una telecamera motorizzata in una direzione per qualche secondo e la ferma (come la croce della Live view). "
      "Attenzione: cambia l'inquadratura (aree dentro/fuori e zone si riferiscono a quella fissa).",
      {"telecamera": {"type": "string"}, "direzione": {"type": "string", "enum": list(PTZ_DIR)},
       "secondi": {"type": "number", "description": "0,2-5 (predefinito 0,5)"}}, ["telecamera", "direzione"],
      ro=False, idempotent=False)
def t_ptz(a, cfg):
    _cam(cfg, a["telecamera"])
    s = max(0.2, min(float(a.get("secondi") or 0.5), 5.0))
    run_script("ptz.py", [a["telecamera"], PTZ_DIR[a["direzione"]], f"{s:.2f}"], timeout=s + 40, parse=False)
    return {"ok": True, "telecamera": a["telecamera"], "direzione": a["direzione"], "secondi": s}


def _capture(cfg: dict, name: str, clip: bool, secs: float = 10) -> Path:
    c = _cam(cfg, name)
    d = percorsi.registrazioni(cfg) / name / ("CLIP" if clip else "SCREENSHOT")
    d.mkdir(parents=True, exist_ok=True)
    final = d / f"{name}_{dt.datetime.now():%Y-%m-%d_%H-%M-%S}.{'mp4' if clip else 'jpg'}"
    part = d / f".{final.name}.part"
    src = _stream_args(c)
    attempts = ([["-map", "0:v:0", "-map", "0:a:0?", "-t", f"{secs:.0f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "64k",
                  "-tag:v", "hvc1", "-f", "mp4"],
                 ["-map", "0:v:0", "-map", "0:a:0?", "-t", f"{secs:.0f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "64k",
                  "-f", "mp4"]] if clip else [["-frames:v", "1", "-q:v", "2", "-f", "image2"]])
    err = ""
    for extra in attempts:
        r = subprocess.run([percorsi.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", *src, *extra, str(part)],
                           capture_output=True, text=True, timeout=secs + 40, stdin=subprocess.DEVNULL)
        if r.returncode == 0 and part.exists() and part.stat().st_size > 0:
            os.replace(part, final)
            return final
        err = r.stderr.strip()[-300:]
        part.unlink(missing_ok=True)
    raise ToolError(f"non salvato: {err or 'errore di ffmpeg'}")


@tool("salva_screenshot", "comandi",
      "Salva uno screenshot a piena risoluzione nella cartella SCREENSHOT della telecamera (come la Live view).",
      {"telecamera": {"type": "string"}}, ["telecamera"], ro=False, idempotent=False, slow=True)
def t_shot(a, cfg):
    f = _capture(cfg, a["telecamera"], False)
    return {"file": str(f.relative_to(percorsi.registrazioni(cfg)))}


@tool("salva_clip", "comandi",
      "Salva una clip (3-60 s, risoluzione piena, senza ricomprimere) nella cartella CLIP della telecamera.",
      {"telecamera": {"type": "string"}, "secondi": {"type": "number", "description": "predefinito 10"}},
      ["telecamera"], ro=False, idempotent=False, slow=True)
def t_clip(a, cfg):
    s = max(3.0, min(float(a.get("secondi") or 10), 60.0))
    f = _capture(cfg, a["telecamera"], True, s)
    return {"file": str(f.relative_to(percorsi.registrazioni(cfg))), "secondi": s}


def _write_result(res, since: str) -> dict:
    """Esito BREVE di una modifica dell'archivio (5/12: prima tornava l'identita' intera, ~15.000 caratteri a ogni
    rinomina): cosa e' cambiato, l'identita' in una riga e i numeri per annullarlo (anche da un'altra chat)."""
    out = {"fatto": True}
    if isinstance(res, dict):
        if "rilevazioni" in res and "id" in res:                   # vista completa di un'identita' (--nome/--gruppo)
            out["identita"] = {"id": res.get("id"), "nome": res.get("nome"), "gruppo": res.get("gruppo"),
                               "passaggi": len(res.get("rilevazioni") or [])}
        else:
            small = {k: v for k, v in res.items() if k not in ("numeri_senza_nome",)}
            if len(_dumps(small)) <= 1500:
                out.update(small)
    try:
        ch = run_script("elementi.py", ["--modifiche", 50, since, ""]).get("modifiche") or []
        mine = [x for x in ch if x.get("via") in ("assistente", "mcp")]
        out["modifiche"] = [{k: x.get(k) for k in ("n", "azione", "cosa", "prima", "dopo", "annullabile")} for x in mine]
        out["per_annullare"] = "archivio_modifica «annulla» con i numeri n (dal piu' recente)" if mine else None
    except ToolError:
        pass
    return out


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


@tool("archivio_classifica", "comandi",
      "Classifica rilevazioni di «Da classificare» come farebbe l'utente nell'Analisi forense (contano come "
      "classificazioni dell'utente: entrano negli insiemi che il sistema usa per riconoscere). assegnazioni = "
      "[{id: R-..., gruppo: familiari|vicini|sconosciuti|animali|oggetti|disturbi, nome?: testo, radice?: A-... "
      "proposta scelta}]. Familiari: chi e' riconosciuto come familiare NON fa scattare l'estraneo ne' l'allarme, "
      "quindi solo se l'utente lo ha detto o e' certo. Annullabile con archivio_modifica «annulla» e i numeri «audit» restituiti.",
      {"assegnazioni": {"type": "array", "items": {"type": "object", "properties": {
          "id": {"type": "string"}, "gruppo": {"type": "string", "enum": ["familiari", "vicini", "sconosciuti", "animali", "oggetti",
                                                                       "disturbi"]},
          "nome": {"type": "string"}, "radice": {"type": "string"}}, "required": ["id"]}}},
      ["assegnazioni"], ro=False, idempotent=False)
def t_classifica(a, cfg):
    items = a["assegnazioni"] or []
    since = _now_iso()
    return _write_result(run_script("elementi.py", ["--classifica"], stdin={"assegnazioni": a["assegnazioni"]},
                                    timeout=180), since)


ARCH_CMDS = {"gruppo": "ID GRUPPO [NOME] = mette l'identita' (o la rilevazione) in un gruppo",
             "nome": "ID NOME = da' un nome all'identita' (anche a una rilevazione sola)",
             "associa": "ID ID ... = unisce in una sola identita' (gruppo/nome facoltativi; guarda prima un mosaico)",
             "stacca": "ID ... = toglie rilevazioni da un'identita' (tornano da classificare)",
             "annulla": "N ... = annulla le modifiche con quei numeri (vedi archivio_modifiche), dal piu' recente",
             "targa": "ID TARGA = targa di un veicolo", "ritratto": "IDENTITA' IMMAGINE = immagine di anteprima",
             "verifica": "ID giusta|sbagliata|altro RADICE|gruppo GRUPPO = conferma o corregge un'assegnazione del sistema",
             "verifica-tutte": "IDENTITA' = conferma tutte le assegnazioni del sistema di quell'identita'",
             "correggi": "ID = riapre una rilevazione gia' classificata", "dimentica": "IDENTITA' = il sistema dimentica "
             "un oggetto imparato", "dimentica-animale": "ID = il sistema dimentica un animale imparato",
             "non-imparato": "ID = segna che il sistema non deve imparare da quella rilevazione"}


@tool("archivio_modifica", "comandi",
      "Altre azioni dell'Analisi forense sull'archivio, con gli stessi argomenti dell'app (tutte annullabili con "
      "«annulla» e i numeri audit): " + "; ".join(f"{k} {v}" for k, v in ARCH_CMDS.items()) + ".",
      {"comando": {"type": "string", "enum": list(ARCH_CMDS)},
       "argomenti": {"type": "array", "items": {"type": "string"}},
       "gruppo": {"type": "string", "description": "solo per associa"}, "nome": {"type": "string", "description": "solo per associa"}},
      ["comando", "argomenti"], ro=False, destructive=True, idempotent=False)
def t_arch_mod(a, cfg):
    args = [str(x) for x in a.get("argomenti") or []]
    if not args:
        raise ToolError("servono gli argomenti: " + ARCH_CMDS[a["comando"]])
    cmd = a["comando"]
    stdin = {"gruppo": a.get("gruppo"), "nome": a.get("nome")} if cmd == "associa" else None
    since = _now_iso()
    return _write_result(run_script("elementi.py", ["--" + cmd, *args], stdin=stdin, timeout=180), since)


@tool("accorpa", "comandi",
      "Risponde a una proposta di accorpamento: «unisci» due identita' o segna che «diverse» (non piu' proposte).",
      {"azione": {"type": "string", "enum": ["unisci", "diverse"]}, "a": {"type": "string"}, "b": {"type": "string"}},
      ["azione", "a", "b"], ro=False, idempotent=False)
def t_accorpa(a, cfg):
    since = _now_iso()
    return _write_result(run_script("accorpa.py", ["--" + a["azione"], a["a"], a["b"]], timeout=120), since)


@tool("comportamenti_archivia", "comandi",
      "Archivia l'analisi comportamentale di una giornata tenendo le prove scelte (copiate fra le prove tenute); le "
      "altre proposte potranno ruotare.",
      {"giornata": {"type": "string"}, "tieni": {"type": "array", "items": {"type": "string"},
                                                 "description": "id delle prove da tenere"}},
      ["giornata"], ro=False, idempotent=False)
def t_comp_arch(a, cfg):
    return run_script("comportamenti.py", ["--archivia", a["giornata"]], stdin={"tieni": a.get("tieni") or []},
                      timeout=600)


@tool("comportamenti_togli_prova", "comandi", "Toglie una prova tenuta (copia dell'archivio dei comportamenti).",
      {"id": {"type": "string"}}, ["id"], ro=False, destructive=True)
def t_comp_rm(a, cfg):
    return run_script("comportamenti.py", ["--togli-prova", a["id"]])


@tool("giornata_scostamento", "comandi",
      "Risponde a uno scostamento dalle abitudini del resoconto: «normale» (non segnalarlo piu') o «attenzione».",
      {"id": {"type": "string"}, "risposta": {"type": "string", "enum": ["normale", "attenzione"]},
       "chiave": {"type": "string"}}, ["id", "risposta"], ro=False)
def t_scost(a, cfg):
    args = ["--scostamento", a["id"], a["risposta"]] + ([a["chiave"]] if a.get("chiave") else [])
    return run_script("giornata.py", args)


@tool("veicoli_modifica", "comandi",
      "Azioni sui veicoli dell'archivio: associa EVENTO VEICOLO --veicolo ID|--targa T [--categoria C]; "
      "togli-associazione EVENTO VEICOLO; classifica EVENTO VEICOLO CATEGORIA [COSA]; togli-noto ID; salva-noto "
      "(dati = scheda del veicolo noto).",
      {"azione": {"type": "string", "enum": ["associa", "togli-associazione", "classifica", "togli-noto", "salva-noto"]},
       "argomenti": {"type": "array", "items": {"type": "string"}}, "dati": {"type": "object"}},
      ["azione"], ro=False, idempotent=False)
def t_veic_mod(a, cfg):
    stdin = a.get("dati") if a["azione"] == "salva-noto" else None
    if a["azione"] == "salva-noto" and not stdin:
        raise ToolError("serve «dati»")
    return run_script("veicoli.py", ["--" + a["azione"], *[str(x) for x in a.get("argomenti") or []]],
                      stdin=stdin, timeout=120)


@tool("telegram_invia", "comandi",
      "Invia un messaggio di testo su Telegram agli utenti che hanno il permesso «comandi» (es. un resoconto).",
      {"testo": {"type": "string"}}, ["testo"], ro=False, idempotent=False)
def t_tg(a, cfg):
    import telegram
    if not telegram.configured(cfg):
        raise ToolError("Telegram non configurato")
    text = str(a["testo"]).strip()[:3900]
    if not text:
        raise ToolError("testo vuoto")
    telegram.send_text(cfg, "🤖 " + text)
    return {"inviato": True, "caratteri": len(text)}


# --------------------------------------------------------------------------- strumenti: impostazioni
PROTECTED_ROOT = {"server_mcp": "il server MCP non puo' cambiare se stesso (solo dall'app)",
                  "cartella_registrazioni": "le cartelle si cambiano dall'app (sposta i dati)",
                  "cartella_analisi": "le cartelle si cambiano dall'app (sposta i dati)",
                  "output_dir": "le cartelle si cambiano dall'app (sposta i dati)",
                  "radici_precedenti": "voce interna degli spostamenti",
                  "versione_impostazioni": "voce interna"}


def _alarm_view(cfg: dict):
    """Tutto cio' che decide allarme e automazioni: deve restare uguale senza il permesso apposito."""
    try:
        import notifiche
        cams = {_name(c): {e: {k: v for k, v in ch.items() if k in ("allarme", "automazioni")}
                           for e, ch in notifiche.cam_channels(c, cfg).items()} for c in _cams(cfg)}
    except Exception:
        cams = None
    raw_cams = {_name(c): {k: c.get(k) for k in ("allarme_intrusione", "azioni_tuya", "notifiche")} for c in _cams(cfg)}
    progs = [{k: v for k, v in (p.get("servizi") or {}).items() if k in ("allarme", "automazioni")}
             for p in cfg.get("programmazioni") or [] if isinstance(p, dict)]
    return json.dumps({"allarme": cfg.get("allarme_tuya"), "azioni": cfg.get("azioni_tuya"), "cams": cams,
                       "raw": {n: {"allarme_intrusione": v["allarme_intrusione"], "azioni_tuya": v["azioni_tuya"],
                                   "notifiche": {e: {k: (b or {}).get(k) for k in ("allarme", "automazioni")}
                                                 for e, b in (v["notifiche"] or {}).items() if isinstance(b, dict)}
                                   if isinstance(v["notifiche"], dict) else None} for n, v in raw_cams.items()},
                       "progs": progs, "utenti": (cfg.get("notifiche_telegram") or {}).get("utenti")},
                      sort_keys=True, default=str)


SENSITIVE_ANYWHERE = {"ffmpeg", "input_args", "server_uri", "endpoint", "indirizzo_pubblico", "tuya", "onvif"}


def _sensitive_view(cfg: dict) -> str:
    """Collegamenti a servizi esterni e comandi eseguiti: mai cambiati via MCP (una chiave si potrebbe dirottare verso
    un altro indirizzo, ffmpeg eseguirebbe argomenti scelti dal client)."""
    found = []

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in SENSITIVE_ANYWHERE:
                    found.append(("/".join(path + [k]), v))
                else:
                    walk(v, path + [k])
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, path + [str(v.get("nome") or v.get("id") or i) if isinstance(v, dict) else str(i)])
    walk(cfg, [])
    return json.dumps({"trovati": sorted(found, key=lambda x: x[0]), "shelly": cfg.get("shelly"),
                       "smart_life": cfg.get("smart_life"),
                       "alexa": (cfg.get("notifiche_alexa") or {}).get("account"),
                       "bot": (cfg.get("notifiche_telegram") or {}).get("bot_token")}, sort_keys=True, default=str)


def _template_has(segs: list[str]) -> bool:
    """La voce esiste nel modello delle impostazioni (config.example.json)? Negli elenchi vale qualsiasi elemento."""
    try:
        nodes = [json.loads((BASE / "config.example.json").read_text())]
    except (OSError, ValueError):
        return True                      # senza modello non si giudica
    for i, s in enumerate(segs):
        nxt = []
        for n in nodes:
            if isinstance(n, dict) and s in n:
                nxt.append(n[s])
            elif isinstance(n, list):
                nxt.extend(e for e in n if isinstance(e, (dict, list)))   # il segmento indica un elemento dell'elenco
        if not nxt:
            return False
        nodes = nxt
    return True


def _kind(v):
    return "si/no" if isinstance(v, bool) else "numero" if isinstance(v, (int, float)) else \
        "testo" if isinstance(v, str) else "elenco" if isinstance(v, list) else "sezione" if isinstance(v, dict) else None


def _check_new_value(cfg: dict, segs: list[str], parent: dict, value):
    """«imposta» non inventa voci e non cambia il tipo di un valore (10/12: un modello aveva scritto una voce che non
    esiste, con «30 GB» al posto di un numero, e aveva detto «fatto»). Una voce nuova e' ammessa solo se il programma
    la conosce: c'e' nel modello delle impostazioni o in un altro elemento dello stesso elenco (un'altra telecamera)."""
    last = segs[-1]
    if last in parent:
        old, new = _kind(parent[last]), _kind(value)
        if old and new and old != new and not last.startswith("_"):
            raise ToolError(f"«{'/'.join(segs)}» e' un valore di tipo {old}: "
                            f"non si puo' mettere un {new}; niente e' stato cambiato")
        return
    siblings = False
    if len(segs) >= 3:
        holder = cfg
        try:
            for s in segs[:-2]:
                holder = _child(holder, s)
        except ToolError:
            holder = None
        siblings = isinstance(holder, list) and any(isinstance(e, dict) and last in e for e in holder)
    if siblings or _template_has(segs):
        return
    here = ", ".join(sorted(k for k in parent if not k.startswith("_"))[:40])
    raise ToolError(f"la voce «{last}» non esiste in «{'/'.join(segs[:-1]) or 'impostazioni'}»: niente e' stato cambiato. "
                    f"Voci presenti: {here}. Leggi le impostazioni e usa il nome esatto; le voci generali (spazio libero, "
                    "giorni di conservazione, cartelle, localita') stanno in cima, non dentro «generale».")


@tool("modifica_impostazioni", "completo",
      "Cambia le impostazioni come «Salva» nell'app: il programma mette in uso da solo solo le voci cambiate "
      "(telecamere comprese, senza riavvii). modifiche = [{percorso: [chiavi], azione: imposta|togli|aggiungi, "
      "valore}]: «aggiungi» accoda a un elenco (es. una telecamera nuova). Tutte o nessuna; copia di prima in "
      "config.json.bak. Non si possono cambiare: il server MCP, le cartelle; allarme, automazioni e destinatari "
      "Telegram solo se l'utente lo ha permesso.",
      {"modifiche": {"type": "array", "items": {"type": "object", "properties": {
          "percorso": {"type": "array", "items": {"type": "string"}},
          "azione": {"type": "string", "enum": ["imposta", "togli", "aggiungi"]},
          "valore": {}}, "required": ["percorso"]}}},
      ["modifiche"], ro=False, destructive=True, idempotent=False)
def t_config(a, cfg):
    mods = a.get("modifiche") or []
    if not mods:
        raise ToolError("nessuna modifica")
    if percorsi.dato(".modifiche_non_salvate").exists():
        raise ToolError("le Impostazioni dell'app hanno modifiche non salvate: salvale o annullale prima")
    allow_alarm = settings(cfg)["allarme"] or for_assistant()
    done = []

    def change(c):
        before = _alarm_view(c)
        before_ext = _sensitive_view(c)
        for m in mods:
            segs = [str(s) for s in m.get("percorso") or []]
            if not segs:
                raise ToolError("percorso vuoto")
            if segs[0] in PROTECTED_ROOT:
                raise ToolError(f"«{segs[0]}»: {PROTECTED_ROOT[segs[0]]}")
            if segs[:2] == ["generale", "modello"] or segs == ["generale"]:
                raise ToolError("il modello di SentiaVMS si sceglie dall'app (Impostazioni › Generale)")
            act = m.get("azione") or "imposta"
            parent = c
            for s in segs[:-1]:
                parent = _child(parent, s)
            last = segs[-1]
            if act == "aggiungi":
                target = _child(parent, last)
                if not isinstance(target, list):
                    raise ToolError(f"«{last}» non e' un elenco")
                target.append(m.get("valore"))
            elif isinstance(parent, list):
                idx = parent.index(_child(parent, last))
                if act == "togli":
                    parent.pop(idx)
                else:
                    parent[idx] = m.get("valore")
            elif isinstance(parent, dict):
                if act == "togli":
                    if last not in parent:
                        raise ToolError(f"voce «{last}» non trovata")
                    parent.pop(last)
                else:
                    if "valore" not in m:
                        raise ToolError(f"«{'/'.join(segs)}»: manca «valore»")
                    _check_new_value(c, segs, parent, m["valore"])
                    parent[last] = m["valore"]
            else:
                raise ToolError(f"«{'/'.join(segs[:-1])}» non e' una sezione")
            done.append({"percorso": segs, "azione": act})
        if not allow_alarm and _alarm_view(c) != before:
            raise ToolError("la modifica cambierebbe allarme, automazioni o destinatari Telegram: non permesso "
                            "(Impostazioni › Server MCP › «Può cambiare allarme e automazioni»)")
        if _sensitive_view(c) != before_ext:
            raise ToolError("la modifica toccherebbe collegamenti a servizi esterni (Tuya, Shelly, Alexa, bot "
                            "Telegram, ONVIF) o comandi del programma (ffmpeg, input_args): si cambiano solo dall'app")
        json.dumps(c)
        return True
    edit_config(change)
    log.warning("MCP: impostazioni cambiate: %s", "; ".join("/".join(d["percorso"]) + f" ({d['azione']})" for d in done))
    return {"salvate": done, "nota": "il programma le mette in uso da solo entro qualche secondo"}


# --------------------------------------------------------------------------- protocollo
INSTRUCTIONS = """SentiaVMS: sorveglianza delle telecamere di casa su questo Mac, tutto in rete locale.
- Parti da «stato_generale» e «telecamere». Gli eventi che avvisano sono due: «estraneo nella proprieta'» (persona
  confermata in un'area «dentro» e non riconosciuta come di casa) e «telecamera accecata o oscurata».
- Ogni evento: riga «esito» nel registro (registro_eventi) con foto e spezzone; guardali con «immagine» e
  «fotogramma_video». Le giornate dell'analisi vanno dall'alba all'alba.
- Archivio degli elementi: rilevazioni R-... (figure, veicoli, animali, oggetti) unite in identita' A-...; gruppi
  familiari, vicini, sconosciuti, animali, oggetti, disturbi. Per schede, identita' e immagini usa SEMPRE gli
  strumenti archivio_* (compatti, con le proposte gia' dentro); «interroga_database» (sola lettura) solo per
  conteggi e statistiche, mai per elencare schede o identita'.
- Immagini: piu' rilevazioni insieme con «archivio_mosaico»; una figura piccola o dubbia con «archivio_sequenza»
  (ingrandita, piu' istanti in una sola immagine); «fotogramma_video» solo per il fotogramma intero.
- Le modifiche dell'archivio restituiscono i numeri per annullarle; «archivio_modifiche» le elenca anche dopo.
- Le azioni hanno gli stessi effetti di quelle dell'app (le classificazioni contano come quelle dell'utente).
- Non esistono comandi alla centrale d'allarme o ai dispositivi delle automazioni: non cercare di aggirarlo.
- Lingua dell'utente: italiano."""

_session_state = {"cfg": None, "server": None, "bind": None, "errore": None, "ultime": []}
_state_lock = threading.Lock()
_sem = threading.BoundedSemaphore(CHIAMATE_INSIEME)


def tools_for(level: str) -> list[dict]:
    n = LIVELLI.get(level, 0)
    return [t["spec"] for t in TOOLS.values() if LIVELLI[t["level"]] <= n]


def _dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False, default=str)


def _lists(o, path=()):
    """Elenchi del risultato (fino a due livelli): candidati da accorciare."""
    if isinstance(o, list):
        yield path, o
    elif isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, list):
                yield path + (k,), v
            elif isinstance(v, dict):
                for k2, v2 in v.items():
                    if isinstance(v2, list):
                        yield path + (k, k2), v2


def _with(o, path, lst, note):
    if not path:
        return {"elementi": lst, "_troncato": note}
    o = dict(o)
    cur = o
    for k in path[:-1]:
        cur[k] = dict(cur[k])
        cur = cur[k]
    cur[path[-1]] = lst
    o["_troncato"] = note
    return o


def fit(obj, limit: int = MAX_TESTO) -> str:
    """JSON entro `limit` caratteri: se serve si accorcia l'elenco piu' lungo (JSON sempre valido, con la nota di
    quanti elementi sono mostrati); come ultima risorsa si taglia il testo."""
    text = _dumps(obj)
    if len(text) <= limit:
        return text
    cands = sorted(_lists(obj), key=lambda x: -len(_dumps(x[1])))
    if cands:
        path, lst = cands[0]

        def build(n):
            return _with(obj, path, lst[:n], {"campo": "/".join(path) or "elementi", "mostrati": n, "totale": len(lst),
                                              "consiglio": "restringi con i filtri dello strumento (periodo, telecamera, pagina, limite)"})
        lo, hi, best = 0, len(lst), 0
        while lo <= hi:
            mid = (lo + hi) // 2
            if len(_dumps(build(mid))) <= limit:
                best, lo = mid, mid + 1
            else:
                hi = mid - 1
        t = _dumps(build(best))
        if len(t) <= limit:
            return t
    return text[:limit] + f"\n… risultato troncato ({len(text)} caratteri): restringi con i filtri."


def _content(res, secrets: set[str]) -> list[dict]:
    if isinstance(res, Image):
        out = [{"type": "image", "data": base64.b64encode(res.data).decode(), "mimeType": "image/jpeg"}]
        if res.note:
            out.append({"type": "text", "text": mask(res.note, secrets)})
        return out
    if isinstance(res, str):
        text = mask(res, secrets)
        if len(text) > MAX_TESTO:
            text = "… (inizio tagliato)\n" + text[-MAX_TESTO:]
    else:
        text = fit(mask(res, secrets))
    return [{"type": "text", "text": text}]


def call_tool(name: str, args: dict, level: str) -> dict:
    t = TOOLS.get(name)
    if t is None:
        raise _RpcError(-32602, f"strumento sconosciuto: {name}")
    if LIVELLI[t["level"]] > LIVELLI.get(level, 0):
        return {"content": [{"type": "text", "text": f"«{name}» richiede il permesso «{t['level']}»: nell'app il server "
                             f"MCP e' impostato su «{level}» (Impostazioni › Server MCP)."}], "isError": True}
    missing = [k for k in t["spec"]["inputSchema"]["required"] if k not in (args or {})]
    if missing:
        raise _RpcError(-32602, f"mancano: {', '.join(missing)}")
    t0 = time.monotonic()
    ok = True
    cfg = load_cfg()
    secrets = secret_values(cfg)
    with _sem:
        try:
            res = {"content": _content(t["fn"](args or {}, cfg), secrets), "isError": False}
        except ToolError as e:
            ok = False
            res = {"content": [{"type": "text", "text": mask(str(e), secrets)}], "isError": True}
        except Exception as e:
            ok = False
            log.exception("MCP: errore in %s", name)
            res = {"content": [{"type": "text", "text": mask(f"errore interno: {e}", secrets)}], "isError": True}
    ms = int((time.monotonic() - t0) * 1000)
    log.info("MCP: %s (%s) %s in %d ms%s", name, ", ".join(sorted(args or {})) or "senza argomenti",
             "riuscito" if ok else "non riuscito", ms, "" if t["level"] == "lettura" else " [azione]")
    _remember({"t": dt.datetime.now().isoformat(timespec="seconds"), "strumento": name, "esito": "ok" if ok else "errore",
               "ms": ms})
    return res


class _RpcError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def handle_rpc(msg, level: str):
    """Un messaggio JSON-RPC -> risposta (None per le notifiche)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "richiesta non valida"}}
    mid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if "id" not in msg:
        return None          # notifiche (initialized, cancelled...): niente risposta
    try:
        if method == "initialize":
            v = params.get("protocolVersion")
            result = {"protocolVersion": v if v in PROTOCOLLI else PROTOCOLLI[0],
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": NOME, "title": "SentiaVMS", "version": VERSIONE},
                      "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": tools_for(level)}
        elif method == "tools/call":
            result = call_tool(str(params.get("name") or ""), params.get("arguments") or {}, level)
        elif method in ("resources/list", "prompts/list", "resources/templates/list"):
            result = {method.split("/")[0]: []} if method != "resources/templates/list" else {"resourceTemplates": []}
        else:
            raise _RpcError(-32601, f"metodo non disponibile: {method}")
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    except _RpcError as e:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": e.code, "message": str(e)}}


_LOOPBACK = {"localhost", "127.0.0.1", "::1", "[::1]"}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code: int, obj=None, headers: dict | None = None):
        body = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        if obj is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _guard(self) -> dict | None:
        st = _session_state["cfg"] or {}
        if urlparse(self.path).path.rstrip("/") not in ("/mcp", ""):
            self._send(404, {"errore": "indirizzo: /mcp"})
            return None
        origin = self.headers.get("Origin")
        if origin:
            host = (urlparse(origin).hostname or "").lower()
            own = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            if host not in _LOOPBACK and not (st.get("rete") and host == own):
                self._send(403, {"errore": "origine non permessa"})
                return None
        auth = self.headers.get("Authorization") or ""
        tok = st.get("token") or ""
        given = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not tok or not hmac.compare_digest(given.encode(), tok.encode()):
            self._send(401, {"errore": "codice di accesso mancante o sbagliato (Impostazioni › Server MCP)"},
                       {"WWW-Authenticate": 'Bearer realm="SentiaVMS"'})
            return None
        return st

    def do_POST(self):
        st = self._guard()
        if st is None:
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_CORPO:
            return self._send(413, {"errore": "richiesta troppo grande"})
        try:
            msg = json.loads(self.rfile.read(n) or b"null")
        except ValueError:
            return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON non valido"}})
        level = st["permessi"]
        if isinstance(msg, list):
            out = [r for r in (handle_rpc(m, level) for m in msg) if r is not None]
        else:
            out = handle_rpc(msg, level)
        headers = {}
        if isinstance(msg, dict) and msg.get("method") == "initialize":
            headers["Mcp-Session-Id"] = uuid.uuid4().hex
        if out is None or out == []:
            return self._send(202, None, headers)
        self._send(200, out, headers)

    def do_GET(self):
        if self._guard() is not None:
            self._send(405, {"errore": "flusso SSE non disponibile: usa POST"}, {"Allow": "POST, DELETE"})

    def do_DELETE(self):
        if self._guard() is not None:
            self._send(200, {})

    def log_message(self, *a):
        pass


# --------------------------------------------------------------------------- vita del server
def _remember(entry: dict):
    with _state_lock:
        _session_state["ultime"] = ([entry] + _session_state["ultime"])[:30]
    _write_state()


def _write_state():
    with _state_lock:
        st = _session_state["cfg"] or {}
        data = {"attivo": bool(st.get("attivo")), "in_ascolto": _session_state["server"] is not None,
                "indirizzo": (f"http://{'127.0.0.1' if not st.get('rete') else '0.0.0.0'}:{st.get('porta')}/mcp"
                              if _session_state["server"] is not None else None),
                "permessi": st.get("permessi"), "errore": _session_state["errore"],
                "ultime": _session_state["ultime"], "aggiornato": dt.datetime.now().isoformat(timespec="seconds"),
                "pid": os.getpid()}
    f = percorsi.dato(".mcp_stato.json")
    try:
        fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".mcp_stato.", suffix=".tmp")
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, f)
    except OSError:
        pass


def _stop_server():
    srv = _session_state["server"]
    if srv is not None:
        _session_state["server"] = None
        _session_state["bind"] = None
        threading.Thread(target=lambda: (srv.shutdown(), srv.server_close()), daemon=True).start()


def _apply(cfg: dict | None):
    s = settings(cfg or {})
    want = (("0.0.0.0" if s["rete"] else "127.0.0.1"), s["porta"]) if s["attivo"] and s["token"] else None
    with _state_lock:
        _session_state["cfg"] = s
    if _session_state["bind"] != want:
        if _session_state["server"] is not None:
            _stop_server()
            log.info("server MCP chiuso")
        _session_state["errore"] = None
        if want:
            try:
                srv = ThreadingHTTPServer(want, _Handler)
                srv.daemon_threads = True
                threading.Thread(target=srv.serve_forever, daemon=True, name="server MCP").start()
                _session_state["server"], _session_state["bind"] = srv, want
                log.info("server MCP in ascolto su http://%s:%d/mcp (permessi: %s)", want[0], want[1], s["permessi"])
            except OSError as e:
                _session_state["errore"] = f"porta {want[1]} non disponibile: {e.strerror or e}"
                _session_state["bind"] = None
                log.warning("server MCP non avviato: %s", _session_state["errore"])
        elif s["attivo"] and not s["token"]:
            _session_state["errore"] = "manca il codice di accesso: rigeneralo nelle Impostazioni"
    _write_state()


# --------------------------------------------------------------------------- canale riservato all'assistente
# L'assistente della chat (assistente.py, processo figlio dell'app) usa gli strumenti anche con il server MCP spento
# (l'autore, 4/12): finche' la chat e' avviata il programma apre un ascolto SOLO per lui, separato dal server pubblico:
# sempre su 127.0.0.1 (anche con «rete di casa»), porta scelta dal sistema, codice casuale nuovo a ogni apertura (mai il
# codice delle Impostazioni, che usa anche mcp_ponte.py), nessuna richiesta da un browser. Permessi: SEMPRE tutti
# («completo», anche modifiche ad allarme/automazioni/destinatari: l'autore, 4/12), a prescindere da quelli delle
# Impostazioni, che valgono solo per le app esterne; restano i divieti fissi (nessuno strumento per la centrale
# d'allarme o i dispositivi delle automazioni, server_mcp e cartelle non modificabili). L'assistente lo chiede con RICHIESTA_ASSISTENTE {pid}; il programma risponde in CANALE_ASSISTENTE
# {porta, codice, pid} (600) e lo chiude quando la richiesta sparisce o il processo dell'assistente non c'e' piu'.
RICHIESTA_ASSISTENTE = ".mcp_assistente_richiesta.json"
CANALE_ASSISTENTE = ".mcp_assistente.json"
_private = {"server": None, "token": None, "pid": None}


def _pid_alive(pid) -> bool:
    try:
        pid = int(pid)
        if pid <= 1:
            return False
        os.kill(pid, 0)
        return True
    except (ValueError, TypeError, ProcessLookupError):
        return False
    except PermissionError:
        return True


def _assistant_request() -> int | None:
    try:
        pid = int(json.loads(percorsi.dato(RICHIESTA_ASSISTENTE).read_text()).get("pid"))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return pid if _pid_alive(pid) else None


class _PrivateHandler(_Handler):
    def _guard(self) -> dict | None:
        if urlparse(self.path).path.rstrip("/") not in ("/mcp", ""):
            self._send(404, {"errore": "indirizzo: /mcp"})
            return None
        if self.headers.get("Origin"):
            self._send(403, {"errore": "origine non permessa"})
            return None
        auth = self.headers.get("Authorization") or ""
        given = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        tok = _private["token"] or ""
        if not tok or not hmac.compare_digest(given.encode(), tok.encode()):
            self._send(401, {"errore": "codice di accesso mancante o sbagliato"})
            return None
        st = _session_state["cfg"]
        if st is None:
            st = settings(load_cfg())
        return {**st, "permessi": "completo", "allarme": True}

    def do_POST(self):
        _ctx.assistente = True
        try:
            super().do_POST()
        finally:
            _ctx.assistente = False


def _close_private(why: str = ""):
    srv = _private["server"]
    _private.update(server=None, token=None, pid=None)
    percorsi.dato(CANALE_ASSISTENTE).unlink(missing_ok=True)
    if srv is not None:
        threading.Thread(target=lambda: (srv.shutdown(), srv.server_close()), daemon=True).start()
        log.info("canale dell'assistente chiuso%s", f" ({why})" if why else "")


def _apply_private():
    pid = _assistant_request()
    if pid is None:
        if _private["server"] is not None:
            _close_private("chat terminata")
        else:
            percorsi.dato(CANALE_ASSISTENTE).unlink(missing_ok=True)
        return
    if _private["server"] is not None and _private["pid"] == pid and percorsi.dato(CANALE_ASSISTENTE).exists():
        return
    if _private["server"] is not None:
        _close_private("nuova chat")
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _PrivateHandler)
    except OSError as e:
        log.warning("canale dell'assistente non aperto: %s", e)
        return
    srv.daemon_threads = True
    tok = _secrets.token_urlsafe(32)
    _private.update(server=srv, token=tok, pid=pid)
    threading.Thread(target=srv.serve_forever, daemon=True, name="server MCP (assistente)").start()
    f = percorsi.dato(CANALE_ASSISTENTE)
    try:
        fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".mcp_assistente.", suffix=".tmp")   # 600
        with os.fdopen(fd, "w") as fh:
            json.dump({"porta": srv.server_address[1], "codice": tok, "pid": pid, "programma": os.getpid()}, fh)
        os.replace(tmp, f)
    except OSError as e:
        log.warning("canale dell'assistente non scritto: %s", e)
        _close_private()
        return
    log.info("canale dell'assistente aperto (solo per la chat dell'app, su questo Mac)")


def start(stop_event: threading.Event):
    """Nel programma: segue la sezione server_mcp del config (ogni 2 s) e apre/chiude/sposta l'ascolto."""
    def loop():
        last, tick = None, 0
        while not stop_event.is_set():
            tick += 1
            try:
                st = percorsi.config().stat()
                key = (st.st_mtime_ns, st.st_size)
                s = _session_state["cfg"] or {}
                if key == last and s.get("attivo") and s.get("token") and _session_state["server"] is None \
                        and tick % 5 == 0:
                    last = None          # porta occupata (es. subito dopo un aggiornamento): si riprova ogni 10 s
                if key != last:
                    last = key
                    try:
                        cfg = load_cfg()
                    except Exception:
                        cfg = None       # file a meta' scrittura: si riprova al giro dopo
                        last = None
                    if cfg is not None:
                        _apply(cfg)
            except Exception as e:
                log.warning("server MCP: impostazioni non lette: %s", e)
            try:
                _apply_private()
            except Exception as e:
                log.warning("canale dell'assistente: %s", e)
            stop_event.wait(2.0)
        _stop_server()
        _close_private("programma chiuso")
        with _procs_lock:
            for p in list(_procs):
                try:
                    p.kill()
                except Exception:
                    pass
        _write_state()
    threading.Thread(target=loop, daemon=True, name="server MCP (impostazioni)").start()


if __name__ == "__main__":
    if "--strumenti" in sys.argv:
        print(json.dumps({lv: [{"nome": t["spec"]["name"], "descrizione": t["spec"]["description"],
                                "livello": t["level"]} for t in TOOLS.values() if t["level"] == lv]
                          for lv in LIVELLI}, ensure_ascii=False))
    else:
        print(__doc__)
