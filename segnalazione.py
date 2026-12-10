"""Segnalazione di un problema: prepara il file con i dati utili all'analisi e il testo per GitHub.

    python segnalazione.py --crea        (JSON su stdin: {"descrizione": "...", "passi": "...", "allega": true})
    python segnalazione.py --invia       (stesso JSON: crea e invia; per riprovare {"file", "titolo", "corpo"})

Scrive <dati>/segnalazioni/segnalazione_AAAA-MM-GG_HH-MM-SS.zip (solo per l'utente) e stampa una riga JSON:
{"ok", "file", "titolo", "corpo", "contenuto": [voci], "errori": N}. Niente viene inviato: il file lo allega
--invia lo manda al servizio delle segnalazioni (distribuzione/segnalazioni), che lo salva in un repository
privato: nell'app non c'e' nessun codice di accesso.

Nel file: versione dell'app e del Mac, stato dei modelli, impostazioni SENZA segreti e senza nomi (telecamere,
persone, utenti, dispositivi, localita' sostituiti da segnaposto), coda dei registri ripulita allo stesso modo,
errori Python (traceback) estratti dai registri e rapporti di arresto di macOS dell'app (solo i campi ammessi,
IPS_HEADER / IPS_BODY). Solo libreria standard.

Cosa si toglie (10/12, prove/prova_segnalazione_anonima.py): password e codici (anche numerici, anche dentro gli
indirizzi), nomi di telecamere (anche nella forma dei nomi dei file degli eventi), persone, veicoli, targhe,
dispositivi, stanze, zone, localita' e coordinate, destinatari di Telegram e codici delle chat, nome utente e nome del
Mac, cartelle di casa e dei dischi, reti Wi-Fi conosciute, indirizzi IP (v4 e v6), MAC, posta, nomi .local, apparecchi
negli indirizzi. L'unico testo libero che parte com'e' e' quello scritto dall'utente (descrizione e passi).
"""
import io
import json
import os
import platform
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
import base64
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402

# servizio che riceve le segnalazioni (Cloudflare Worker in distribuzione/segnalazioni); per le prove SENTIAVMS_SEGNALAZIONI
ENDPOINT = os.environ.get("SENTIAVMS_SEGNALAZIONI") or "https://sentiavms-segnalazioni.segnalazioni.workers.dev/segnalazione"
HOME = str(Path.home())
SECRET_KEY = re.compile(r"(password|passwd|secret|token|api_key|local_key|auth_key|access_key|client_id|codice|chiave|key|device_id|account_id|gwid|chat_id|_id$|^id$|uri$|indirizzo_pubblico)", re.I)
SAFE = re.compile(r"[a-z0-9_.:+-]{1,40}")       # valori tecnici (modi, modelli, codici di funzione): restano
KEY_SAFE = re.compile(r"[A-Za-z0-9_.:+-]{1,40}")  # nomi delle voci del config: restano (gli altri sono nomi scelti dall'utente)
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
# IPv6: almeno 3 gruppi esadecimali; si decide in _ipv6 (un orario 12:34:56 non lo e')
IPV6 = re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?:%\w+)?(?![\w:])")
MAC = re.compile(r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])")
HANDLE = re.compile(r"@[A-Za-z][A-Za-z0-9_]{3,31}\b")
PLATE = re.compile(r"\b[A-Z]{2}\s?\d{3}\s?[A-Z]{2}\b")
# targa scritta dopo la parola «targa» (anche di altri paesi): «targa AB123CD», «targa letta: KL55ABC»
PLATE_WORD = re.compile(r"\b((?i:targa|targhe|plate|plates|kennzeichen)(?:\s+[a-zà-ù]+)?\s*[:=]?\s*[\"'«(]?)"
                        r"((?=[A-Z0-9 -]*\d)[A-Z0-9][A-Z0-9 -]{3,10}[A-Z0-9])")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
URL = re.compile(r"\b([a-z][a-z0-9+.-]{1,9})://([^/\s\"'<>]+)", re.I)
LOCAL_HOST = re.compile(r"(?i)\b[\w-]+\.(?:local|lan|home|internal|fritz\.box)\b")
USERS_DIR = re.compile(r"/Users/[^/\s\"']+")
VOLUMES_DIR = re.compile(r"/Volumes/[^/\n\"']+")      # il nome di un disco puo' avere spazi: fino alla «/» dopo
# chi ha premuto un pulsante di Telegram (nome o nome utente: il nome proprio non e' in nessun file dei dati)
PRESSED_BY = re.compile(r"\b((?:premuto|ignorato|annullato|annullata|confermato|terminata|attivata|disattivata|cambiata)"
                        r"'?\s+da\s+)(?!<)([^:;,()\n]+?)(?=\s*$|\s*[:;,(]|\s+con\s)", re.M)
TELEGRAM_TOKEN = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b")
# chiavi i cui valori sono nomi scelti dall'utente (o luoghi): diventano segnaposto anche se sembrano parole tecniche
NAME_KEYS = {"nome", "nome_app", "localita", "utente", "persona", "stanza", "frase", "testo_avviso", "nome_rete", "rete",
             "ssid", "name", "first_name", "last_name", "username", "title", "titolo", "room", "customName", "targa",
             "dispositivo", "telecamera"}
DROP_KEYS = {"latitudine", "longitudine", "lat", "lon", "lng"}
LOG_LINES = {"recorder.log": 3000, "launchd.err.log": 600, "launchd.out.log": 200, "assistente.log": 300,
             "modello_condiviso.log": 400}
# rapporti di arresto di macOS (.ips): si tengono solo i campi che servono a capire l'errore. Fuori: codici del Mac
# (crashReporterKey, bootSessionUUID, incident), utente (userID), esperimenti (trialInfo) e tutto cio' che non e' qui.
IPS_HEADER = {"app_name", "app_version", "build_version", "bug_type", "name", "os_version", "platform", "slice_uuid",
              "timestamp"}
IPS_BODY = {"asi", "bug_type", "captureTime", "cpuType", "exception", "faultingThread", "isCorpse", "ktriageinfo",
            "lastExceptionBacktrace", "legacyInfo", "modelCode", "osVersion", "parentProc", "procName", "procPath",
            "procRole", "responsibleProc", "termination", "threads", "translated", "uptime", "usedImages", "version",
            "vmRegionInfo"}
IPS_TEXT_DROP = re.compile(r"(?im)^.*(CrashReporter ?Key|Anonymous ?UUID|Sleep/?Wake ?UUID|Boot ?Session|Incident|"
                           r"User ?ID|Computer ?Name|Host ?Name|trialInfo|rollout|experiment|deployment).*$")


def _ipv6_like(s: str) -> bool:
    return "::" in s or s.count(":") >= 5 or (s.count(":") >= 3 and re.search(r"[A-Fa-f]", s) is not None)


def _variants(name: str) -> set[str]:
    """Le forme in cui un nome compare nei registri e nei nomi dei file (recorder.safe_name: ogni carattere che non e'
    lettera, cifra, trattino o spazio diventa «_»; spesso anche gli spazi)."""
    safe = re.sub(r"[^\w\- ]+", "_", name).strip()
    return {v for v in (name, safe, safe.replace(" ", "_"), name.replace(" ", "_")) if v}


class Cleaner:
    """Toglie segreti e nomi da impostazioni e testi, con segnaposto coerenti in tutti i file."""

    def __init__(self, cfg: dict):
        self.secrets: set[str] = set()
        self.complete = True                        # falso: un elenco di nomi non letto -> registri non allegati
        self.names: dict[str, str] = {}
        self.count: dict[str, int] = {}
        self.exact: dict[str, str] = {}             # parole da togliere senza badare a maiuscole (utente, nome del Mac)
        self.ips: dict[str, str] = {}
        self.folders: list[tuple[str, str]] = []
        for i, c in enumerate(cfg.get("telecamere") or cfg.get("cameras") or [], 1):
            n = c.get("nome") or c.get("name")
            if isinstance(n, str) and n:
                self._name(n, f"Telecamera {i}")
        for label, f in (("<analisi>", lambda: percorsi.analisi(cfg)), ("<registrazioni>", lambda: percorsi.registrazioni(cfg))):
            try:
                self.folders.append((str(f()), label))
            except Exception:
                pass
        self.coords: set[str] = set()
        for k in ("latitudine", "longitudine"):
            for blk in (cfg, cfg.get("simulazione_presenza") or {}):
                v = blk.get(k) if isinstance(blk, dict) else None
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    for dec in range(1, 7):
                        s = f"{v:.{dec}f}"
                        if len(s.split(".")[1]) >= 2:
                            self.coords.add(s)
                            self.coords.add(s.replace(".", ","))
                    self.coords.add(str(v))
        # la localita' anche a pezzi («Borgo Fantasia (XX)» -> «Borgo Fantasia», «Borgo», «Fantasia»)
        for blk in (cfg, cfg.get("simulazione_presenza") or {}):
            loc = blk.get("localita") if isinstance(blk, dict) else None
            if isinstance(loc, str) and loc.strip():
                lab = self._label("<luogo>")
                self._name(loc, lab)
                for part in [re.split(r"[(,]", loc)[0]] + re.split(r"[ ,()/-]+", loc):
                    if len(part.strip()) >= 4:
                        self._name(part.strip(), lab)
        self._walk(cfg, None)
        self._archive_names(cfg)
        self._device_names()
        self._mac_names()

    def _label(self, kind: str) -> str:
        self.count[kind] = self.count.get(kind, 0) + 1
        return f"{kind} {self.count[kind]}"

    def _name(self, n: str, label: str | None = None) -> None:
        if not isinstance(n, str) or len(n.strip()) < 2 or "INSERISCI" in n:
            return
        n = n.strip()
        lab = self.names.get(n) or label or self._label("nome")
        for v in _variants(n):
            if len(v) >= 2:
                self.names.setdefault(v, lab)

    def _walk(self, o, k):
        if isinstance(o, dict):
            for kk, v in o.items():
                if isinstance(kk, str) and not KEY_SAFE.fullmatch(kk):      # una chiave che e' un nome (telecamera, persona)
                    self._name(kk)
                self._walk(v, kk)
        elif isinstance(o, list):
            for v in o:
                self._walk(v, k)
        elif isinstance(o, (int, float)) and not isinstance(o, bool):
            # numeri segreti (codice della chat di Telegram, identificativi): tolti anche dai registri
            if isinstance(k, str) and SECRET_KEY.search(k) and len(str(o)) >= 5:
                self.secrets.add(str(o))
        elif isinstance(o, str) and o and "INSERISCI" not in o:
            if isinstance(k, str) and SECRET_KEY.search(k) and len(o) >= 4:
                self.secrets.add(o)
            for m in re.finditer(r"://([^:/@\s]+):([^@\s]+)@", o):
                if len(m.group(2)) >= 3:
                    self.secrets.add(m.group(2))
                if len(m.group(1)) >= 2:
                    self._name(m.group(1), "<utente>")
            if isinstance(k, str) and k in NAME_KEYS:
                self._name(o.lstrip("@"))
                if o.startswith("@"):
                    self._name(o)
            # testo libero (nomi di telecamere, dispositivi, persone, luoghi, frasi): segnaposto anche nei registri
            elif 2 <= len(o) <= 60 and not SAFE.fullmatch(o) and "://" not in o and "/" not in o:
                self._name(o)

    def _archive_names(self, cfg):
        """Nomi dati alle persone, agli animali e ai veicoli nell'archivio (sola lettura), e targhe."""
        ana = None
        try:
            ana = percorsi.analisi(cfg)
            db = ana / "elementi" / "elementi.sqlite"
            if db.exists():
                con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
                for (n,) in con.execute("SELECT DISTINCT nome FROM nodi WHERE nome IS NOT NULL AND nome != ''"):
                    self._name(n)
                for (t,) in con.execute("SELECT DISTINCT valore FROM attributi WHERE chiave = 'targa'"):
                    if t:
                        self._name(str(t), self._label("targa"))
                con.close()
        except Exception:
            if ana is not None and (ana / "elementi" / "elementi.sqlite").exists():
                self.complete = False               # archivio presente ma non letto: i nomi delle persone non si sanno
        # elenchi di prima dell'archivio (persone e veicoli noti), se ci sono ancora
        for n in ("persone.json", "veicoli.json"):
            try:
                self._walk(json.loads((ana / n).read_text()), None)
            except Exception:
                pass

    def _device_names(self):
        """Nomi e stanze dei dispositivi e delle persone salvati nei file accanto alle impostazioni."""
        for n in ("tuya_dispositivi.json", "shelly_dispositivi.json", "eventi_camere.json"):
            try:
                self._walk(json.loads(percorsi.dato(n).read_text()), None)
            except Exception:
                pass
        # abbinamenti di Telegram: nome utente -> codice della chat
        try:
            chats = json.loads(percorsi.dato("telegram_chat.json").read_text())
            for user, chat in (chats.items() if isinstance(chats, dict) else []):
                self._name(str(user), "<utente Telegram>")
                self._name("@" + str(user), "<utente Telegram>")
                if len(str(chat)) >= 5:
                    self.secrets.add(str(chat))
        except Exception:
            pass

    def _mac_names(self):
        """Nome del Mac, nome dell'utente e reti Wi-Fi conosciute: tolti ovunque (registri, errori, rapporti di arresto)."""
        import getpass
        import pwd
        import socket
        users = {os.environ.get("USER", ""), os.environ.get("LOGNAME", ""), Path(HOME).name}
        try:
            users.add(getpass.getuser())
            g = pwd.getpwuid(os.getuid()).pw_gecos
            users.update([g] + g.split())
        except Exception:
            pass
        for u in users:
            if u and len(u) >= 3:
                self.exact[u] = "<utente del Mac>"
        hosts = {_run(["/usr/sbin/scutil", "--get", k]) for k in ("ComputerName", "LocalHostName", "HostName")}
        try:
            hosts.add(socket.gethostname())
        except Exception:
            pass
        for h in list(hosts):
            if h and "not set" not in h:
                hosts.add(h.split(".")[0])
                hosts.add(h.replace(" ", "-"))
        generic = {"mac", "localhost", "imac", "macbook", "mac-studio", "mac-mini", "mac-pro", "macbook-pro", "macbook-air"}
        for h in hosts:
            if h and len(h) >= 3 and "not set" not in h and h.lower() not in generic:
                self.exact[h] = "<nome del Mac>"
        for dev in re.findall(r"Wi-Fi\nDevice: (\w+)", _run(["/usr/sbin/networksetup", "-listallhardwareports"])):
            for line in _run(["/usr/sbin/networksetup", "-listpreferredwirelessnetworks", dev]).splitlines()[1:]:
                if len(line.strip()) >= 3:
                    self.exact[line.strip()] = "<rete Wi-Fi>"

    def _ip(self, m) -> str:
        ip = m.group(0)
        if ip.startswith(("127.", "0.")) or ip.count(".") != 3 or not all(0 <= int(x) <= 255 for x in ip.split(".")):
            return ip
        if ip not in self.ips:
            self.ips[ip] = f"<IP {len(self.ips) + 1}>"
        return self.ips[ip]

    def _ipv6(self, m) -> str:
        s = m.group(0)
        return "<IPv6>" if _ipv6_like(s) and s not in ("::1", "::") else s

    def _url(self, m) -> str:
        """Indirizzi: utente e password sempre via; l'apparecchio di casa (IP, nome .local, nome senza dominio) diventa
        «<indirizzo>»; i servizi pubblici (Telegram, GitHub, Hugging Face...) restano, servono a capire il problema."""
        scheme, auth = m.group(1), m.group(2)
        host = auth.rsplit("@", 1)[-1]
        if host.startswith("["):
            h = host[1:host.find("]")] if "]" in host else host[1:]
        else:
            h = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        if h == "localhost" or h.startswith("127."):
            return f"{scheme}://{host}"
        if IPV4.fullmatch(h) or _ipv6_like(h) or LOCAL_HOST.fullmatch(h) or "." not in h:
            return f"{scheme}://<indirizzo>"
        return f"{scheme}://{host}"

    def text(self, s: str) -> str:
        s = URL.sub(self._url, s)
        s = PRESSED_BY.sub(lambda m: m.group(1) + "<utente Telegram>", s)
        s = TELEGRAM_TOKEN.sub("•••", s)
        for v in sorted(self.secrets, key=len, reverse=True):
            s = s.replace(v, "•••")
        for path, label in self.folders:
            s = s.replace(path, label)
        s = s.replace(HOME, "~")
        s = USERS_DIR.sub("/Users/<nome>", s)
        s = VOLUMES_DIR.sub("/Volumes/<disco>", s)
        # nomi: confini «non lettera e non cifra» (il trattino basso conta come confine: nomi dei file degli eventi)
        for v in sorted(self.names, key=len, reverse=True):
            s = re.sub(r"(?<![^\W_])" + re.escape(v) + r"(?![^\W_])", self.names[v], s)
        for v in sorted(self.exact, key=len, reverse=True):
            s = re.sub(r"(?i)(?<![^\W_])" + re.escape(v) + r"(?![^\W_])", self.exact[v], s)
        for c in sorted(self.coords, key=len, reverse=True):
            s = re.sub(r"(?<![\d.,])" + re.escape(c) + r"\d*", "<posizione>", s)
        s = LOCAL_HOST.sub("<dispositivo>.local", s)
        s = MAC.sub("<MAC>", s)
        s = IPV4.sub(self._ip, s)
        s = IPV6.sub(self._ipv6, s)
        s = EMAIL.sub("<posta>", s)
        s = HANDLE.sub("@utente", s)
        s = PLATE_WORD.sub(lambda m: m.group(1) + "<targa>", s)
        return PLATE.sub("<targa>", s)

    def config(self, o, k=None):
        if isinstance(o, dict):
            out = {}
            for kk, v in o.items():
                if kk in DROP_KEYS:
                    continue
                if isinstance(kk, str) and kk in self.names:       # voce che e' un nome noto (telecamera, persona)
                    key = self.names[kk]
                else:
                    key = kk if not isinstance(kk, str) or KEY_SAFE.fullmatch(kk) else self._label("<voce>")
                out[key] = self.config(v, kk)
            return out
        if isinstance(o, list):
            return [self.config(v, k) for v in o]
        if isinstance(o, (int, float)) and not isinstance(o, bool):
            return "•••" if isinstance(k, str) and SECRET_KEY.search(k) else o
        if isinstance(o, str):
            if isinstance(k, str) and SECRET_KEY.search(k) and o and "INSERISCI" not in o:
                return "•••"
            if len(o) > 300:                       # immagini di riferimento delle aree e altri dati lunghi
                return "<dato lungo tolto>"
            if isinstance(k, str) and k in NAME_KEYS and o and "INSERISCI" not in o:
                return self.names.get(o.strip()) or self.names.get(o.lstrip("@")) or "<nome>"
            if "://" in o or SAFE.fullmatch(o) or "INSERISCI" in o:
                return self.text(o)
            return self.names.get(o) or "<testo>"
        return o

    def crash(self, raw: str) -> str:
        """Rapporto di arresto di macOS: solo i campi ammessi (IPS_HEADER / IPS_BODY), poi ripulito come i registri."""
        head, _, body = raw.partition("\n")
        try:
            h = {k: v for k, v in json.loads(head).items() if k in IPS_HEADER}
        except Exception:
            h = None
        try:
            b = {k: v for k, v in json.loads(body).items() if k in IPS_BODY}
        except Exception:
            b = None
        if h is not None and b is not None:
            return self.text(json.dumps(h, ensure_ascii=False) + "\n" + json.dumps(b, ensure_ascii=False, indent=1))
        if raw.lstrip().startswith("{"):
            # formato JSON ma rovinato (troncato): non si sa quali campi ci sono, resta solo la testa filtrata
            return self.text(json.dumps(h or {}, ensure_ascii=False) + "\n<resto del rapporto non leggibile: tolto>")
        return self.text(IPS_TEXT_DROP.sub("", raw))      # formato vecchio, a righe


def _run(cmd: list[str], timeout=20) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ""


def _app_version() -> str:
    # percorsi.IN_APP: codice dentro SentiaVMS.app/Contents/Resources/codice
    if percorsi.IN_APP:
        plist = BASE.parent.parent / "Info.plist"
        v = _run(["/usr/bin/defaults", "read", str(plist), "CFBundleShortVersionString"])
        n = _run(["/usr/bin/defaults", "read", str(plist), "CFBundleVersion"])
        return f"{v} ({n})" if v else "sconosciuta"
    return "sviluppo (codice sorgente)"


def system_info(cfg: dict) -> dict:
    mem = _run(["/usr/sbin/sysctl", "-n", "hw.memsize"])
    info = {
        "versione_app": _app_version(),
        "macos": platform.mac_ver()[0],
        "chip": _run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]),
        "memoria_gb": round(int(mem) / 2**30) if mem.isdigit() else None,
        "python": platform.python_version(),
        "ffmpeg": (_run([percorsi.ffmpeg(), "-version"]).splitlines() or [""])[0][:80],
    }
    for k, p in (("spazio_libero_dati_gb", percorsi.dati()), ("spazio_libero_registrazioni_gb", percorsi.registrazioni(cfg))):
        try:
            st = os.statvfs(p if Path(p).exists() else Path.home())
            info[k] = round(st.f_bavail * st.f_frsize / 2**30, 1)
        except Exception:
            pass
    cams = cfg.get("telecamere") or []
    info["telecamere"] = len(cams)
    info["telecamere_accese"] = sum(1 for c in cams if c.get("attiva"))
    info["modelli_telecamere"] = sorted({str(c.get("_modello", "?")) for c in cams})
    return info


def models_state() -> str:
    try:
        out = subprocess.run([sys.executable, "-I", str(BASE / "scarica_modelli.py"), "--stato"], capture_output=True,
                             text=True, timeout=60)
        return out.stdout[-20000:] or out.stderr[-4000:]
    except Exception as e:
        return f"non letto: {e}"


def tail(p: Path, n: int) -> str:
    try:
        with open(p, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - n * 400))
            data = f.read().decode("utf-8", "replace")
        return "\n".join(data.splitlines()[-n:])
    except Exception:
        return ""


TB_START = re.compile(r"^.*Traceback \(most recent call last\):\s*$")


def tracebacks(text: str) -> list[str]:
    """Blocchi «Traceback ...» completi (fino alla riga dell'eccezione), con la riga di registro prima."""
    lines, out, i = text.splitlines(), [], 0
    while i < len(lines):
        if TB_START.match(lines[i]):
            j = i + 1
            while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
                j += 1
            block = lines[max(0, i - 1): min(len(lines), j + 1)]
            out.append("\n".join(block))
            i = j + 1
        else:
            i += 1
    return out


def crash_reports(days=14, limit=4) -> list[Path]:
    d = Path.home() / "Library/Logs/DiagnosticReports"
    if not d.exists():
        return []
    cut = time.time() - days * 86400
    found = []
    for p in d.glob("*.ips"):
        try:
            if p.stat().st_mtime < cut:
                continue
            if p.name.startswith("SentiaVMS") or (p.name.startswith("python") and "SentiaVMS" in p.read_text(errors="replace")[:4000]):
                found.append(p)
        except Exception:
            continue
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)[:limit]


def create(req: dict) -> dict:
    try:
        cfg = json.loads(percorsi.config().read_text())
        cfg_ok = isinstance(cfg, dict)
    except Exception:
        cfg, cfg_ok = {}, not percorsi.config().exists()
    if not isinstance(cfg, dict):
        cfg = {}
    cl = Cleaner(cfg)
    cl.complete = cl.complete and cfg_ok
    desc = (req.get("descrizione") or "").strip()
    steps = (req.get("passi") or "").strip()
    attach = req.get("allega", True)
    info = system_info(cfg)
    now = time.strftime("%Y-%m-%d_%H-%M-%S")
    out_dir = percorsi.dati() / "segnalazioni"
    out_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(out_dir, 0o700)
    zpath = out_dir / f"segnalazione_{now}.zip"
    contents, errors = [], []

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("descrizione.txt", f"Cosa non funziona:\n{desc}\n\nCosa stavo facendo:\n{steps}\n")
        z.writestr("sistema.json", cl.text(json.dumps(info, ensure_ascii=False, indent=2)))
        contents.append("Versione dell'app e del Mac, memoria, spazio libero")
        if attach:
            z.writestr("modelli.txt", cl.text(models_state()))
            contents.append("Stato dei modelli di riconoscimento")
            if cfg:
                z.writestr("impostazioni.json", json.dumps(cl.config(cfg), ensure_ascii=False, indent=2))
                contents.append("Impostazioni senza password, codici e nomi")
            logs = 0
            if not cl.complete:
                contents.append("Registri non allegati: impostazioni o archivio non leggibili, non si sa quali nomi togliere")
            for name, n in (LOG_LINES.items() if cl.complete else ()):
                p = percorsi.registro() / name
                t = tail(p, n)
                if name == "recorder.log" and t.count("\n") < n // 2:     # registro appena ruotato: anche l'ora prima
                    prev = sorted(percorsi.registro().glob("recorder.log.*"))
                    if prev:
                        t = tail(prev[-1], n // 2) + "\n" + t
                if t:
                    t = cl.text(t)
                    z.writestr(f"registro/{name}", t)
                    errors += [b for b in tracebacks(t)]
                    logs += 1
            if logs:
                contents.append(f"Ultime righe di {logs} registri (ripulite)")
            seen, uniq = set(), []
            for b in reversed(errors):                  # i piu' recenti, senza doppioni
                key = b.splitlines()[-1] if b.splitlines() else b
                if key not in seen:
                    seen.add(key)
                    uniq.append(b)
            errors = uniq[:15]
            if errors:
                z.writestr("errori.txt", "\n\n----\n\n".join(errors))
                contents.append(f"{len(errors)} errori del programma con la sequenza delle chiamate")
            crashes = crash_reports() if cl.complete else []
            for p in crashes:
                z.writestr(f"arresti/arresto_{crashes.index(p) + 1}.ips", cl.crash(p.read_text(errors="replace")))
            if crashes:
                contents.append(f"{len(crashes)} rapporti di chiusura improvvisa di macOS")
    zpath.write_bytes(buf.getvalue())
    os.chmod(zpath, 0o600)

    first = desc.splitlines()[0][:80] if desc else "Problema"
    body = ["### Cosa non funziona", cl.text(desc) or "_(da scrivere)_", ""]
    if steps:
        body += ["### Cosa stavo facendo", cl.text(steps), ""]
    body += ["### Sistema",
             f"- SentiaVMS {info['versione_app']} · macOS {info['macos']} · {info['chip']} · {info['memoria_gb']} GB",
             f"- Telecamere: {info['telecamere']} ({info['telecamere_accese']} accese) · modelli: {cl.text(', '.join(info['modelli_telecamere'])) or '-'}",
             ""]
    if errors:
        last = errors[0].splitlines()
        body += ["### Ultimo errore", "```", "\n".join(last[-18:])[:2500], "```", ""]
    return {"ok": True, "file": str(zpath), "titolo": cl.text(first), "corpo": "\n".join(body),
            "contenuto": contents, "errori": len(errors)}


def send(rep: dict) -> dict:
    """Manda titolo, testo e file al servizio. Esito: ok + codice, oppure errore «rete» / «troppe» / «servizio»."""
    try:
        data = Path(rep["file"]).read_bytes() if rep.get("file") else b""
    except OSError:
        data = b""
    payload = json.dumps({"titolo": rep.get("titolo") or "Problema", "corpo": rep.get("corpo") or "",
                          "file": base64.b64encode(data).decode()}).encode()
    r = urllib.request.Request(ENDPOINT, data=payload, method="POST",
                               headers={"content-type": "application/json", "user-agent": "SentiaVMS"})
    try:
        with urllib.request.urlopen(r, timeout=90) as resp:
            out = json.loads(resp.read() or b"{}")
            if out.get("ok"):
                return {"inviata": True, "codice": out.get("codice", "")}
            return {"inviata": False, "errore": "servizio"}
    except urllib.error.HTTPError as e:
        return {"inviata": False, "errore": "troppe" if e.code == 429 else "servizio"}
    except Exception:
        return {"inviata": False, "errore": "rete"}


def main():
    if "--invia" in sys.argv:
        try:
            req = json.loads(sys.stdin.read() or "{}")
        except Exception:
            req = {}
        rep = req if req.get("file") or req.get("corpo") else create(req)
        out = {**rep, **send(rep)}
        out.setdefault("ok", True)
        print(json.dumps(out, ensure_ascii=False))
        return
    if "--crea" in sys.argv:
        try:
            req = json.loads(sys.stdin.read() or "{}")
        except Exception:
            req = {}
        print(json.dumps(create(req), ensure_ascii=False))
        return
    print(__doc__)


if __name__ == "__main__":
    main()
