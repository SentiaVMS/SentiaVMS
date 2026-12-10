"""Controllo dei dati personali prima di pubblicare (9/12). SentiaVMS si sviluppa su un Mac dove gira davvero: nel
repository e nel pacchetto non devono mai finire le impostazioni, i nomi delle telecamere, delle persone, dei
dispositivi, la localita', le targhe, i codici di accesso di chi sviluppa.

  python3 distribuzione/controllo.py                 controlla i file seguiti da git (lo fa da solo prima di ogni push)
  python3 distribuzione/controllo.py CARTELLA        controlla una cartella (pacchetto.sh: l'app prima della firma)
  python3 distribuzione/controllo.py --modelli-md    riscrive MODELLI.md da modelli.json

Cosa cerca: i valori presi dai file veri di questo Mac (impostazioni, dispositivi, abbinamenti Telegram, nomi di
persone e veicoli dell'archivio, targhe, localita', coordinate), le parole di `distribuzione/locale/parole.json`
(cartella mai pubblicata), codici di accesso, indirizzi di posta, percorsi di casa, indirizzi MAC e indirizzi di rete
diversi da quelli di esempio. Trova qualcosa -> uscita 1. Non legge il senso dei commenti: quello resta a chi scrive.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
LOCALE = CODE / "distribuzione" / "locale" / "parole.json"
VIETATI = re.compile(r"(^|/)(config\.json(\..*)?|telegram_chat\.json|smartlife_token\.json|.*_dispositivi\.json|eventi_camere\.json|"
                     r"liveview\.json|CLAUDE\.md|.*\.sqlite|.*\.log)$")
ESEMPI_IP = re.compile(r"^(192\.168\.1\.(50|60)|10\.0\.0\.\d+|10\.255\.255\.\d+|127\.0\.0\.1|0\.0\.0\.0|239\.255\.255\.250|192\.168\.0\.\d+)$")
MODELLI = {"Qwen", "dfine", "D-FINE"}
# Parole comuni che compaiono anche nei file veri di chi sviluppa (controllate a mano): stanno nel file locale, mai qui.
def generici() -> set:
    try:
        return set(json.loads(LOCALE.read_text()).get("generici") or [])
    except (OSError, ValueError):
        return set()


def modelli_md() -> str:
    m = json.loads((CODE / "modelli.json").read_text())
    r = ["# Modelli usati da SentiaVMS", "",
         "SentiaVMS non distribuisce questi modelli: l'assistente di installazione li scarica sul tuo Mac dalle fonti",
         "ufficiali, alla versione esatta indicata in `modelli.json` (con verifica dell'impronta di ogni file).",
         "Ogni modello resta dei suoi autori, con la sua licenza.", ""]
    for g in m["gruppi"]:
        gb = sum(f["byte"] for f in g["file"]) / 1e9
        r += [f"## {g['titolo']}" + ("" if g.get("obbligatorio") else " (facoltativo)"), "", g["descrizione"] + f" Circa {gb:.2f} GB.".replace(".", ",", 1) if False else g["descrizione"] + f" Circa {gb:.1f} GB.", ""]
        if g.get("avviso"):
            r += [f"> {g['avviso']}", ""]
        r += ["| Modello | Autori | Licenza |", "|---|---|---|"]
        r += [f"| [{e['nome']}]({e['pagina']}) | {e['autore']} | {e['licenza']} |" for e in g["elementi"]]
        r.append("")
    return "\n".join(r)



def _valori(o, out: set):
    if isinstance(o, dict):
        for v in o.values():
            _valori(v, out)
    elif isinstance(o, list):
        for v in o:
            _valori(v, out)
    elif isinstance(o, str):
        s = o.strip()
        if len(s) >= 8 and "INSERISCI" not in s and not s.startswith(("http://", "https://", "rtsp://")) and " " not in s:
            out.add(s)
        for m in re.finditer(r"://([^/@\s]+)@", s):       # utente:password negli indirizzi
            out.update(x for x in m.group(1).split(":") if len(x) >= 6)


def segreti_veri() -> set:
    """Valori presenti nei file veri di questo Mac (mai stampati): nella copia pubblica non devono comparire."""
    out: set = set()
    dati = Path.home() / "Library/Application Support/SentiaVMS"
    for d in (dati, CODE):
        for n in ("config.json", "config.json.v1", "config.json.bak", "tuya_dispositivi.json", "shelly_dispositivi.json",
                  "telegram_chat.json", "eventi_camere.json", "smartlife_token.json", ".mcp_stato.json"):
            try:
                _valori(json.loads((d / n).read_text()), out)
            except (OSError, ValueError):
                pass
    brevi: set = set()
    for d in (dati, CODE):
        for n in ("config.json", "config.json.v1"):
            try:
                cfg = json.loads((d / n).read_text())
            except (OSError, ValueError):
                continue
            for k in ("localita",):
                if cfg.get(k):
                    brevi.update(x for x in re.split(r"[ ,()]+", str(cfg[k])) if len(x) >= 4)
            for k in ("latitudine", "longitudine"):
                if cfg.get(k) is not None:
                    brevi.add(str(cfg[k]))
            for u in (cfg.get("notifiche_telegram") or {}).get("utenti") or []:
                brevi.add(str(u.get("utente") if isinstance(u, dict) else u).lstrip("@"))
            for c in cfg.get("telecamere") or []:
                brevi.add(str(c.get("nome") or ""))
            reg = cfg.get("cartella_registrazioni") or str(Path.home() / "Desktop/SentiaVMS")
            ana = Path(os.path.expanduser(cfg.get("cartella_analisi") or reg + "/FORENSE"))
            for n2 in ("persone.json", "veicoli.json"):
                try:
                    for it in json.loads((ana / n2).read_text()).values() if n2 == "persone.json" else json.loads((ana / n2).read_text()):
                        if isinstance(it, dict):
                            brevi.update(str(it.get(k) or "") for k in ("nome", "targa"))
                except (OSError, ValueError, AttributeError, TypeError):
                    pass
            try:
                import sqlite3
                db = sqlite3.connect(f"file:{ana}/elementi/elementi.sqlite?mode=ro", uri=True)
                for t in [r[0] for r in db.execute("select name from sqlite_master where type='table'")]:
                    cols = [r[1] for r in db.execute(f"pragma table_info({t})")]
                    if "nome" in cols:
                        brevi.update(str(r[0]) for r in db.execute(f"select distinct nome from {t} where nome is not null"))
            except Exception:
                pass
        for n in ("tuya_dispositivi.json", "shelly_dispositivi.json"):
            try:
                j = json.loads((d / n).read_text())
                for it in (j.get("dispositivi") if isinstance(j, dict) else j) or []:
                    brevi.update(str(it.get(k) or "") for k in ("nome", "stanza"))
            except (OSError, ValueError, AttributeError):
                pass
    out |= {x.strip() for x in brevi if len(x.strip()) >= 4}
    esempio = set()
    try:
        _valori(json.loads((CODE / "config.example.json").read_text()), esempio)
    except (OSError, ValueError):
        pass
    # nomi di modelli, voci generiche e valori del modello di esempio non sono segreti
    return {s for s in out - esempio - generici() if not any(k in s for k in MODELLI) and not re.fullmatch(r"[a-z_]+|\d{4}-\d\d-\d\d.*", s)}



def parole_locali() -> tuple[list, list]:
    try:
        j = json.loads(LOCALE.read_text())
        return list(j.get("parole") or []), list(j.get("numeri") or [])
    except (OSError, ValueError):
        return [], []


REGOLE = [
    ("codice di accesso", re.compile(r"\b(hf_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|\d{8,10}:[A-Za-z0-9_-]{35})\b")),
    ("indirizzo di posta", re.compile(r"\b[A-Za-z0-9._%+-]+@(gmail|icloud|hotmail|outlook|yahoo|libero)\.[a-z]{2,}\b")),
    ("percorso di casa", re.compile(r"/Users/(?!me/|nome/|\$|<)[A-Za-z0-9._-]+/")),
    ("indirizzo MAC", re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b")),
]
IP = re.compile(r"\b(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b")


def elenco_file(radice: Path | None) -> tuple[Path, list[str]]:
    if radice is not None:
        return radice, sorted(str(p.relative_to(radice)) for p in radice.rglob("*") if p.is_file())
    out = subprocess.run(["git", "ls-files", "-z"], cwd=CODE, capture_output=True, text=True, check=True).stdout
    return CODE, sorted(f for f in out.split("\0") if f)


def controlla(radice: Path | None = None, quieto: bool = False) -> int:
    veri = segreti_veri()
    parole, numeri = parole_locali()
    rx_parole = re.compile(r"(?<!\w)(%s)(?!\w)" % "|".join(re.escape(p) for p in sorted(parole, key=len, reverse=True))) if parole else None
    rx_numeri = re.compile(r"(?<![\d.])(%s)(?![\d])" % "|".join(re.escape(n) for n in numeri)) if numeri else None
    base, files = elenco_file(radice)
    trovati = []
    for rel in files:
        if VIETATI.search(rel) and not rel.endswith("config.example.json") and not rel.startswith("modelli_inclusi/"):
            trovati.append((rel, 0, "file che non va mai pubblicato"))
            continue
        try:
            t = (base / rel).read_text()
        except (UnicodeDecodeError, OSError):
            continue
        terzi = rel.startswith("modelli_inclusi/")       # codice dei modelli, di altri autori: solo i valori di casa
        for i, line in enumerate(t.splitlines(), 1):
            for nome, rx in ([] if terzi else REGOLE):
                if rx.search(line):
                    trovati.append((rel, i, nome))
            for m in ([] if terzi else IP.finditer(line)):
                if not ESEMPI_IP.match(m.group(0)):
                    trovati.append((rel, i, "indirizzo di rete"))
            if rx_parole and rx_parole.search(line):
                trovati.append((rel, i, "parola di casa"))
            if rx_numeri and rx_numeri.search(line):
                trovati.append((rel, i, "coordinata di casa"))
        for s in veri:
            if (s in t) if len(s) >= 12 else re.search(r"(?<![\w.])%s(?![\w.])" % re.escape(s), t):
                trovati.append((rel, 0, "valore di questo Mac"))       # il valore non si stampa mai
    for rel, i, nome in trovati[:200]:
        print(f"  {rel}:{i}  {nome}")
    if trovati or not quieto:
        print(f"controllo dei dati personali: {len(trovati)} problemi in {len(files)} file "
              f"({len(veri)} valori di questo Mac e {len(parole) + len(numeri)} parole cercati)")
    return 1 if trovati else 0


if __name__ == "__main__":
    if "--modelli-md" in sys.argv:
        (CODE / "MODELLI.md").write_text(modelli_md())
        sys.exit(0)
    arg = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.exit(controlla(Path(arg[0]) if arg else None))
