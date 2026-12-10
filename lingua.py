"""Lingua dei messaggi del programma (multilingua): Telegram, Alexa, errori mostrati nell'app.

I testi italiani scritti nel codice sono le CHIAVI: `t("Sorveglianza pronta")` restituisce la traduzione nella
lingua scelta, presa dal catalogo `lingue/<lingua>.json` (italiano -> lingua, lo stesso dell'app). Una traduzione
mancante resta in italiano. Valori dentro il testo con i segnaposto di Python: `t("{n} telecamere accese", n=3)`.

Lingua = voce `generale.lingua` del config: "it", "en" o "sistema" (come il Mac: la prima lingua disponibile fra
quelle preferite in macOS, altrimenti l'inglese). Riletta quando il config cambia: niente riavvii.

Restano in italiano, per scelta: i testi per i modelli (prompt della seconda verifica e dell'assistente, descrizioni
degli strumenti MCP), il registro del programma e i valori salvati nei file (gruppi, nomi delle voci, esiti).

    python lingua.py            -> lingua in uso
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402

SUPPORTATE = ("it", "en")
PREDEFINITA = "en"          # lingua del Mac non disponibile
_CATALOGHI = BASE / "lingue"

_lock = threading.Lock()
_stato: dict = {"firma": None, "lingua": "it", "mac": None, "cataloghi": {}}


def _lingua_mac() -> str:
    """Prima lingua disponibile fra quelle preferite in macOS (letta una volta per processo)."""
    if _stato["mac"] is None:
        scelta = PREDEFINITA
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True,
                                 timeout=5).stdout
            for riga in out.splitlines():
                codice = riga.strip().strip('",()').split("-")[0].lower()
                if codice in SUPPORTATE:
                    scelta = codice
                    break
        except Exception:
            pass
        _stato["mac"] = scelta
    return _stato["mac"]


def da_config(cfg: dict | None) -> str:
    v = ((cfg or {}).get("generale") or {}).get("lingua") or "sistema"
    return v if v in SUPPORTATE else _lingua_mac()


def attuale() -> str:
    """Lingua in uso: SENTIAVMS_LINGUA (prove) o il config, riletto solo quando il file cambia."""
    forzata = os.environ.get("SENTIAVMS_LINGUA")
    if forzata in SUPPORTATE:
        return forzata
    f = percorsi.config()
    try:
        st = f.stat()
        firma = (st.st_mtime_ns, st.st_size)
    except OSError:
        return _stato["lingua"] if _stato["firma"] else _lingua_mac()
    with _lock:
        if firma != _stato["firma"]:
            try:
                cfg = json.loads(f.read_text())
            except Exception:
                cfg = None
            if cfg is not None:
                _stato["lingua"] = da_config(cfg)
                _stato["firma"] = firma
            elif _stato["firma"] is None:
                _stato["lingua"] = _lingua_mac()
        return _stato["lingua"]


def catalogo(lingua: str) -> dict:
    if lingua == "it":
        return {}
    c = _stato["cataloghi"].get(lingua)
    if c is None:
        try:
            c = {k: v for k, v in json.loads((_CATALOGHI / f"{lingua}.json").read_text()).items() if v}
        except Exception:
            c = {}
        _stato["cataloghi"][lingua] = c
    return c


def t(testo: str, /, lingua: str | None = None, **valori) -> str:
    """Testo nella lingua in uso (chiave = il testo italiano); `valori` riempiono i {segnaposto}."""
    lg = lingua or attuale()
    tradotto = catalogo(lg).get(testo, testo) if lg != "it" else testo
    if valori:
        try:
            return tradotto.format(**valori)
        except (KeyError, IndexError, ValueError):
            return testo.format(**valori)
    return tradotto


if __name__ == "__main__":
    print(attuale())
