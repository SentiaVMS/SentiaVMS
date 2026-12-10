"""Segnalazione di un problema: prepara il file con i dati utili all'analisi e il testo per GitHub.

    python segnalazione.py --crea        (JSON su stdin: {"descrizione": "...", "passi": "...", "allega": true})
    python segnalazione.py --invia       (stesso JSON: crea e invia; per riprovare {"file", "titolo", "corpo"})

Scrive <dati>/segnalazioni/segnalazione_AAAA-MM-GG_HH-MM-SS.zip (solo per l'utente) e stampa una riga JSON:
{"ok", "file", "titolo", "corpo", "contenuto": [voci], "errori": N}. Niente viene inviato: il file lo allega
--invia lo manda al servizio delle segnalazioni (distribuzione/segnalazioni), che lo salva in un repository
privato: nell'app non c'e' nessun codice di accesso.

Nel file: versione dell'app e del Mac, stato dei modelli, impostazioni SENZA segreti e senza nomi (telecamere,
persone, utenti, dispositivi, localita' sostituiti da segnaposto), coda dei registri ripulita allo stesso modo,
errori Python (traceback) estratti dai registri e rapporti di arresto di macOS dell'app. Solo libreria standard.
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
URL_PW = re.compile(r"(://[^:/@\s\"']+:)[^@\s\"']+@")
SAFE = re.compile(r"[a-z0-9_.:+-]{1,40}")       # valori tecnici (modi, modelli, codici di funzione): restano
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
HANDLE = re.compile(r"@[A-Za-z][A-Za-z0-9_]{3,31}\b")
PLATE = re.compile(r"\b[A-Z]{2}\s?\d{3}\s?[A-Z]{2}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# chiavi i cui valori sono nomi scelti dall'utente (o luoghi): diventano segnaposto
NAME_KEYS = {"nome", "nome_app", "localita", "utente", "persona", "stanza", "frase", "testo_avviso", "nome_rete"}
DROP_KEYS = {"latitudine", "longitudine"}
LOG_LINES = {"recorder.log": 3000, "launchd.err.log": 600, "launchd.out.log": 200, "assistente.log": 300,
             "modello_condiviso.log": 400}


class Cleaner:
    """Toglie segreti e nomi da impostazioni e testi, con segnaposto coerenti in tutti i file."""

    def __init__(self, cfg: dict):
        self.secrets: set[str] = set()
        self.names: dict[str, str] = {}
        self.count: dict[str, int] = {}
        for i, c in enumerate(cfg.get("telecamere") or cfg.get("cameras") or [], 1):
            n = c.get("nome") or c.get("name")
            if isinstance(n, str) and n:
                self.names.setdefault(n, f"Telecamera {i}")
        self.ips: dict[str, str] = {}
        self.folders: list[tuple[str, str]] = []
        for label, f in (("<analisi>", lambda: percorsi.analisi(cfg)), ("<registrazioni>", lambda: percorsi.registrazioni(cfg))):
            try:
                self.folders.append((str(f()), label))
            except Exception:
                pass
        self._walk(cfg, None)
        self._archive_names(cfg)
        self._device_names()

    def _label(self, kind: str) -> str:
        self.count[kind] = self.count.get(kind, 0) + 1
        return f"{kind} {self.count[kind]}"

    def _walk(self, o, k):
        if isinstance(o, dict):
            for kk, v in o.items():
                self._walk(v, kk)
        elif isinstance(o, list):
            for v in o:
                self._walk(v, k)
        elif isinstance(o, str) and o and "INSERISCI" not in o:
            if isinstance(k, str) and SECRET_KEY.search(k) and len(o) >= 4:
                self.secrets.add(o)
            for m in re.finditer(r"://[^:/@\s]+:([^@\s]+)@", o):
                if len(m.group(1)) >= 3:
                    self.secrets.add(m.group(1))
            # testo libero (nomi di telecamere, dispositivi, persone, luoghi, frasi): segnaposto anche nei registri
            if 2 <= len(o) <= 60 and not SAFE.fullmatch(o) and "://" not in o and "/" not in o and o not in self.names:
                self.names[o] = self._label("nome")

    def _archive_names(self, cfg):
        """Nomi dati alle persone, agli animali e ai veicoli nell'archivio (sola lettura), e targhe."""
        try:
            db = percorsi.analisi(cfg) / "elementi" / "elementi.sqlite"
            if not db.exists():
                return
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
            for (n,) in con.execute("SELECT DISTINCT nome FROM nodi WHERE nome IS NOT NULL AND nome != ''"):
                if len(n) >= 2 and n not in self.names:
                    self.names[n] = self._label("nome")
            for (t,) in con.execute("SELECT DISTINCT valore FROM attributi WHERE chiave = 'targa'"):
                if t and t not in self.names:
                    self.names[t] = self._label("targa")
            con.close()
        except Exception:
            pass

    def _device_names(self):
        """Nomi e stanze dei dispositivi e delle persone salvati nei file accanto alle impostazioni."""
        for n in ("tuya_dispositivi.json", "shelly_dispositivi.json", "telegram_chat.json", "eventi_camere.json"):
            try:
                self._walk(json.loads(percorsi.dato(n).read_text()), None)
            except Exception:
                pass

    def _ip(self, m) -> str:
        ip = m.group(0)
        if ip.startswith(("127.", "0.")) or ip.count(".") != 3:
            return ip
        if ip not in self.ips:
            self.ips[ip] = f"<IP {len(self.ips) + 1}>"
        return self.ips[ip]

    def text(self, s: str) -> str:
        s = URL_PW.sub(r"\1•••@", s)
        for v in sorted(self.secrets, key=len, reverse=True):
            s = s.replace(v, "•••")
        for v in sorted(self.names, key=len, reverse=True):
            if len(v) >= 3:
                s = re.sub(r"(?<![\w])" + re.escape(v) + r"(?![\w])", self.names[v], s)
        for path, label in self.folders:
            s = s.replace(path, label)
        s = s.replace(HOME, "~")
        s = IPV4.sub(self._ip, s)
        s = EMAIL.sub("<posta>", s)
        s = HANDLE.sub("@utente", s)
        return PLATE.sub("<targa>", s)

    def config(self, o, k=None):
        if isinstance(o, dict):
            return {kk: self.config(v, kk) for kk, v in o.items() if kk not in DROP_KEYS}
        if isinstance(o, list):
            return [self.config(v, k) for v in o]
        if isinstance(o, str):
            if isinstance(k, str) and SECRET_KEY.search(k) and o and "INSERISCI" not in o:
                return "•••"
            if len(o) > 300:                       # immagini di riferimento delle aree e altri dati lunghi
                return "<dato lungo tolto>"
            if "://" in o or SAFE.fullmatch(o) or "INSERISCI" in o:
                return self.text(o)
            return self.names.get(o) or "<testo>"
        return o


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
    info["modelli_telecamere"] = sorted({c.get("_modello", "?") for c in cams})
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
    except Exception:
        cfg = {}
    cl = Cleaner(cfg)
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
        z.writestr("sistema.json", json.dumps(info, ensure_ascii=False, indent=2))
        contents.append("Versione dell'app e del Mac, memoria, spazio libero")
        if attach:
            z.writestr("modelli.txt", cl.text(models_state()))
            contents.append("Stato dei modelli di riconoscimento")
            if cfg:
                z.writestr("impostazioni.json", json.dumps(cl.config(cfg), ensure_ascii=False, indent=2))
                contents.append("Impostazioni senza password, codici e nomi")
            logs = 0
            for name, n in LOG_LINES.items():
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
            crashes = crash_reports()
            for p in crashes:
                z.writestr(f"arresti/{p.name.replace(HOME, '~')}", cl.text(p.read_text(errors="replace")))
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
             f"- Telecamere: {info['telecamere']} ({info['telecamere_accese']} accese) · modelli: {', '.join(info['modelli_telecamere']) or '-'}",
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
