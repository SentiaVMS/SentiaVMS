"""Client Shelly Cloud (solo libreria standard): elenco dei dispositivi, stato, accensione/spegnimento.

Credenziali in config.json -> "shelly": {auth_key, server_uri}. Si trovano nell'app Shelly Smart Control:
Impostazioni utente -> Chiave di autorizzazione cloud ("Authorization cloud key"): chiave e indirizzo del server.
La chiave cambia se si cambia la password dell'account. Limite del cloud: una richiesta al secondo (rispettato
qui con una coda: le richieste aspettano il loro turno).

Uso:  .venv/bin/python shelly.py           aggiorna l'elenco dei dispositivi -> CODE/shelly_dispositivi.json
      .venv/bin/python shelly.py --stato   in piu' stampa lo stato attuale (solo lettura)
"""
import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
CONFIG = percorsi.config()
CATALOG = percorsi.dato("shelly_dispositivi.json")
MIN_GAP_S = 1.05
log = logging.getLogger("sentiavms")


class ShellyError(Exception):
    """Il messaggio (str) resta in italiano: va nel registro e altri moduli lo riconoscono («rifiutata», «non in
    linea»). Per mostrarlo all'utente: testo(), nella lingua in uso."""

    def __init__(self, msg: str, shown: str | None = None):
        super().__init__(msg)
        self.shown = shown           # lo stesso testo tradotto (t), deciso quando l'errore nasce

    def testo(self) -> str:
        return self.shown or str(self)


def error_text(e: Exception) -> str:
    """Errore in parole per l'utente (lingua in uso)."""
    return e.testo() if isinstance(e, ShellyError) else str(e)


def settings(cfg: dict) -> dict:
    return cfg.get("shelly") or {}


def configured(cfg: dict) -> bool:
    s = settings(cfg)
    return all(s.get(k) and "INSERISCI" not in str(s.get(k)) for k in ("auth_key", "server_uri"))


class Cloud:
    _lock = threading.Lock()
    _last = 0.0

    def __init__(self, cfg: dict):
        s = settings(cfg)
        if not configured(cfg):
            raise ShellyError("chiave Shelly Cloud non compilata (Impostazioni -> Shelly Cloud)",
                              t("chiave Shelly Cloud non compilata (Impostazioni -> Shelly Cloud)"))
        host = str(s["server_uri"]).strip().rstrip("/")
        self.base = host if host.startswith("http") else "https://" + host
        self.key = str(s["auth_key"]).strip()

    def _request(self, path: str, form: dict | None = None, body: dict | None = None) -> dict:
        with Cloud._lock:  # una richiesta al secondo per tutto il processo
            wait = Cloud._last + MIN_GAP_S - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                if body is not None:
                    url = f"{self.base}{path}?auth_key={urllib.parse.quote(self.key)}"
                    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
                else:
                    data = urllib.parse.urlencode({**(form or {}), "auth_key": self.key}).encode()
                    req = urllib.request.Request(self.base + path, data)
                try:
                    raw = urllib.request.urlopen(req, timeout=15).read()
                except urllib.error.HTTPError as e:
                    raw = e.read()
                    if e.code == 401:
                        raise ShellyError("chiave Shelly Cloud rifiutata (rigenerala nell'app)",
                                          t("chiave Shelly Cloud rifiutata (rigenerala nell'app)")) from None
                    if not raw:
                        raise ShellyError(f"errore HTTP {e.code}", t("errore HTTP {codice}", codice=e.code)) from None
                except (urllib.error.URLError, OSError) as e:
                    why = getattr(e, 'reason', e)
                    raise ShellyError(f"cloud Shelly non raggiungibile ({why})",
                                      t("cloud Shelly non raggiungibile ({motivo})", motivo=why)) from None
            finally:
                Cloud._last = time.monotonic()
        if not raw:
            return {}
        try:
            r = json.loads(raw)
        except ValueError:
            raise ShellyError("risposta non valida dal cloud Shelly", t("risposta non valida dal cloud Shelly")) from None
        if isinstance(r, dict) and r.get("error"):
            raise ShellyError(str(r.get("error")))
        if isinstance(r, dict) and r.get("isok") is False:
            errs = ", ".join(str(e) for e in (r.get("errors") or {}).values())
            raise ShellyError(errs or "richiesta rifiutata", errs or t("richiesta rifiutata"))
        return r

    # ------------------------------------------------------------ elenco e stato
    def all_status(self) -> dict:
        """id -> stato (con _dev_info), di tutti i dispositivi dell'account."""
        r = self._request("/device/all_status", {"show_info": "true", "no_shared": "false"})
        return (r.get("data") or {}).get("devices_status") or {}

    def lists(self) -> dict:
        """Nomi e stanze come nell'app (interfaccia non documentata: se manca si usa solo all_status)."""
        try:
            return self._request("/interface/device/get_all_lists").get("data") or {}
        except ShellyError as e:
            log.info("Shelly: nomi delle stanze non letti (%s)", e)
            return {}

    def set(self, dev: dict, on: bool, toggle_after: float | None = None):
        """Accende/spegne un'uscita: dev = voce del catalogo (device_id, canale, tipo). toggle_after = secondi dopo
        i quali il dispositivo da solo torna allo stato opposto (timer di sicurezza)."""
        kind = "light" if dev.get("tipo") == "luce" else "switch"
        body = {"id": dev["device_id"], "channel": int(dev.get("canale", 0)), "on": bool(on)}
        if toggle_after:
            body["toggle_after"] = int(toggle_after)
        try:
            self._request(f"/v2/devices/api/set/{kind}", body=body)
        except ShellyError as e:
            if "DEVICE_OFFLINE" in str(e):
                raise ShellyError("dispositivo non in linea", t("dispositivo non in linea")) from None
            # dispositivi vecchi non coperti dalla v2: interfaccia classica
            path = "/device/light/control" if kind == "light" else "/device/relay/control"
            self._request(path, {"id": dev["device_id"], "channel": body["channel"], "turn": "on" if on else "off"})
            if toggle_after:
                # l'interfaccia classica non ha toggle_after: se il Mac si ferma il dispositivo non torna da solo
                log.warning("Shelly: %s comandato senza timer di sicurezza (interfaccia classica, %s)",
                            dev.get("nome") or dev["device_id"], e)


def output_state(status: dict, dev: dict) -> bool | None:
    """Stato acceso/spento di un'uscita dallo stato del cloud (Gen1: relays/lights, Gen2+: switch:N/light:N)."""
    ch = int(dev.get("canale", 0))
    for key in (f"switch:{ch}", f"light:{ch}"):
        if isinstance(status.get(key), dict) and "output" in status[key]:
            return bool(status[key]["output"])
    for key in ("relays", "lights"):
        items = status.get(key)
        if isinstance(items, list) and ch < len(items) and isinstance(items[ch], dict) and "ison" in items[ch]:
            return bool(items[ch]["ison"])
    return None


def online(status: dict) -> bool:
    """In linea secondo la PIATTAFORMA (`_dev_info.online`). Non si usa `cloud.connected`: e' dentro l'ultimo stato
    mandato dal dispositivo e puo' restare fermo per ore (6/12: due luci in linea ma con «connected»
    falso da un giorno, un dispositivo spento con «connected» vero). Senza indicazione: in linea."""
    info = status.get("_dev_info")
    if isinstance(info, dict) and "online" in info:
        return bool(info["online"])
    return True


def _outputs(status: dict) -> list[tuple[int, str]]:
    """Uscite comandabili: (canale, "luce"/"presa")."""
    out = []
    for k, v in status.items():
        if isinstance(v, dict) and "output" in v and (k.startswith("switch:") or k.startswith("light:")):
            out.append((int(k.split(":")[1]), "luce" if k.startswith("light:") else "presa"))
    for key, kind in (("relays", "presa"), ("lights", "luce")):
        if isinstance(status.get(key), list):
            out += [(i, kind) for i, r in enumerate(status[key]) if isinstance(r, dict) and "ison" in r]
    return sorted(set(out))


def build(cfg: dict) -> dict:
    c = Cloud(cfg)
    statuses = c.all_status()
    lists = c.lists()
    rooms = {str(k): (v.get("name") or "").strip() for k, v in (lists.get("rooms") or {}).items() if isinstance(v, dict)}
    named = lists.get("devices") or {}
    out = []
    for dev_id, st in statuses.items():
        if not isinstance(st, dict):
            continue
        info = st.get("_dev_info") or {}
        outs = _outputs(st)
        for ch, kind in outs:
            meta = named.get(f"{dev_id}_{ch}") or named.get(dev_id) or {}
            if isinstance(named, list):
                meta = next((d for d in named if str(d.get("id")) in (dev_id, f"{dev_id}_{ch}")), {})
            nome = (meta.get("name") or info.get("name") or info.get("code") or dev_id).strip()
            if len(outs) > 1 and not meta.get("name"):
                nome += f" (uscita {ch + 1})"
            out.append({"nome": nome, "stanza": rooms.get(str(meta.get("room_id")), ""), "device_id": dev_id,
                        "canale": ch, "tipo": kind, "modello": info.get("code", ""), "gen": info.get("gen", "")})
    out.sort(key=lambda d: (d["stanza"] or "~", d["nome"].lower()))
    cat = {"aggiornato": time.strftime("%Y-%m-%d %H:%M"), "dispositivi": out}
    tmp = CATALOG.with_name("." + CATALOG.name + ".tmp")
    tmp.write_text(json.dumps(cat, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(CATALOG)
    return cat


def read_catalog() -> list[dict]:
    try:
        return json.loads(CATALOG.read_text()).get("dispositivi", [])
    except (OSError, ValueError, AttributeError):
        return []


def main():
    cfg = json.loads(CONFIG.read_text())
    try:
        cat = build(cfg)
    except ShellyError as e:
        raise SystemExit(f"Shelly Cloud: {error_text(e)}")
    devs = cat["dispositivi"]
    print(t("{n} uscite Shelly salvate in {file}", n=len(devs), file=CATALOG.name))
    st = Cloud(cfg).all_status() if "--stato" in sys.argv else {}
    kinds = {"luce": t("luce"), "presa": t("presa")}      # tipo salvato nel catalogo (italiano), mostrato tradotto
    for d in devs:
        line = f"- {d['stanza'] or t('senza stanza')}: {d['nome']} ({kinds.get(d['tipo'], d['tipo'])}, {d['modello']})"
        if st:
            s = st.get(d["device_id"]) or {}
            v = output_state(s, d)
            line += " - " + (t("non in linea") if not online(s) else {True: t("acceso"), False: t("spento"), None: "?"}[v])
        print(line)


if __name__ == "__main__":
    main()
