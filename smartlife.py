"""Canale Smart Life: gli aggiornamenti dei dispositivi che il cloud Tuya manda all'app (MQTT, in tempo reale), con
l'SDK ufficiale tuya-device-sharing-sdk (MIT, lo stesso di Home Assistant). Nessun progetto sviluppatore, nessuna quota
del servizio messaggi. Provato il 19/11, NON usato dal servizio (scelta dell'autore: gli eventi delle camere arrivano da
ONVIF o da Tuya in rete locale, camera_events.py). Resta per prove con --ascolta.

config.json -> "smart_life": {codice_utente}. Accesso una volta sola: QR code da inquadrare con l'app Smart Life.
Credenziali di accesso in CODE/smartlife_token.json (chmod 600, fuori da git), rinnovate da sole.

Uso:  .venv/bin/python smartlife.py --accesso            QR code (smartlife_qr.png) e attesa dell'accesso dall'app;
                                                         righe "QR <percorso>", poi "OK" o "ERRORE <motivo>"
      .venv/bin/python smartlife.py --stato              JSON: accesso fatto, cloud raggiungibile, camere trovate
      .venv/bin/python smartlife.py --scollega           annulla l'accesso (cancella le credenziali)
      .venv/bin/python smartlife.py --ascolta ["nome"]   stampa i messaggi in arrivo (tutti o di una camera)
Dalle Impostazioni: sezione "Smart Life" (pulsanti Collega con QR code / Verifica / Scollega).
"""
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))  # lanciato anche con python -I
from lingua import t  # noqa: E402
CONFIG = percorsi.config()
TOKEN = percorsi.dato("smartlife_token.json")
QR = percorsi.dato("smartlife_qr.png")
# registrazione pubblica dell'integrazione Tuya di Home Assistant (l'unica prevista dall'SDK per l'accesso con QR)
CLIENT_ID = "HA_3y9q4ak7g4ephrvke"
SCHEMA = "haauthorize"
log = logging.getLogger("sentiavms")


def user_code(cfg: dict) -> str:
    c = str((cfg.get("smart_life") or {}).get("codice_utente", "")).strip()
    if not c or "INSERISCI" in c:
        raise SystemExit(t("Codice utente Smart Life non compilato: config.json -> smart_life.codice_utente (app Smart Life -> Io -> ingranaggio -> Codice utente)."))
    return c


def _save_token(data: dict):
    tmp = TOKEN.with_name("." + TOKEN.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(TOKEN)


def login(cfg: dict, wait_s: float = 180) -> bool:
    import qrcode
    from tuya_sharing import LoginControl
    code = user_code(cfg)
    lc = LoginControl()
    try:
        r = lc.qr_code(CLIENT_ID, SCHEMA, code)
    except Exception as e:
        print("ERRORE " + t("cloud Smart Life non raggiungibile ({dettaglio})", dettaglio=e), flush=True)
        return False
    if not r.get("success"):
        print("ERRORE " + t("QR code non ottenuto: {motivo}", motivo=r.get("msg") or r.get("code") or r), flush=True)
        return False
    token = r["result"]["qrcode"]
    qrcode.make(f"tuyaSmart--qrLogin?token={token}").save(QR)
    os.chmod(QR, 0o600)
    print(f"QR {QR}", flush=True)
    end = time.time() + wait_s
    while time.time() < end:
        time.sleep(2)
        ok, info = lc.login_result(token, CLIENT_ID, code)
        if ok:
            _save_token({"user_code": code, "terminal_id": info.get("terminal_id"), "endpoint": info.get("endpoint"),
                         "token_info": {k: info.get(k) for k in ("t", "uid", "expire_time", "access_token", "refresh_token")}})
            QR.unlink(missing_ok=True)
            print("OK", flush=True)
            return True
    QR.unlink(missing_ok=True)
    print("ERRORE " + t("accesso non completato entro 3 minuti: riprova"), flush=True)
    return False


def status(cfg: dict) -> dict:
    """Stato del collegamento (per le Impostazioni)."""
    out = {"accesso": TOKEN.exists(), "collegato": False}
    try:
        out["codice_utente"] = bool(user_code(cfg))
    except SystemExit:
        out["codice_utente"] = False
    if not out["accesso"]:
        return out
    try:
        m = manager()
        m.update_device_cache()
        ids = {c["tuya"]["device_id"]: c["nome"] for c in cfg.get("telecamere", []) if c.get("tuya")}
        out.update(collegato=True, dispositivi=len(m.device_map),
                   camere=[n for i, n in ids.items() if i in m.device_map])
    except Exception as e:
        out["errore"] = str(e)[:200]
    return out


def logout():
    try:
        m = manager()
        if m is not None:
            m.user_repository.unload(m.terminal_id)
    except Exception:
        pass
    TOKEN.unlink(missing_ok=True)


class _TokenListener:
    def __init__(self, data: dict):
        self.data = data

    def update_token(self, token_info: dict):
        self.data["token_info"] = token_info
        _save_token(self.data)


def manager():
    """Manager dell'SDK collegato con le credenziali salvate (None se manca l'accesso)."""
    from tuya_sharing import Manager, SharingTokenListener
    try:
        data = json.loads(TOKEN.read_text())
    except (OSError, ValueError):
        return None

    class L(SharingTokenListener):
        def update_token(self, token_info):
            _TokenListener(data).update_token(token_info)
    return Manager(CLIENT_ID, data["user_code"], data["terminal_id"], data["endpoint"], data["token_info"], L())


def describe(value) -> str:
    import base64
    s = str(value)
    try:
        d = json.loads(base64.b64decode(s + "=" * ((4 - len(s) % 4) % 4)))
        return "JSON " + json.dumps({k: d[k] for k in d if k in ("v", "cmd", "type", "with")})
    except Exception:
        return s[:60]


def listen(cfg: dict, only: str | None):
    m = manager()
    if m is None:
        raise SystemExit("Accesso Smart Life non fatto: lancia prima --accesso.")
    m.update_device_cache()
    ids = {c["tuya"]["device_id"]: c["nome"] for c in cfg.get("telecamere", []) if c.get("tuya")}
    names = {d.id: d.name for d in m.device_map.values()}
    print(f"{len(names)} dispositivi nel cloud; camere in config trovate: "
          f"{', '.join(n for i, n in ids.items() if i in names) or 'nessuna'}", flush=True)
    want = {i for i, n in ids.items() if not only or n == only}
    for d in m.device_map.values():   # l'SDK si iscrive solo ai dispositivi "configurati" (Home Assistant fa lo stesso)
        if d.id in ids:
            d.set_up = True

    def on_msg(msg: dict):
        data = msg.get("data") or {}
        dev = data.get("devId") or (data.get("bizData") or {}).get("devId") or ""
        if only and dev not in want:
            return
        who = ids.get(dev) or names.get(dev) or dev[-6:]
        st = data.get("status") or []
        items = ", ".join(f"{s.get('code') or s.get('dpId')}={describe(s.get('value'))}" for s in st) or \
            (data.get("bizCode") or str(data)[:120])
        print(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 10) % 10} [{who}] protocollo {msg.get('protocol')}: {items}",
              flush=True)
    m.refresh_mq()
    m.mq.add_message_listener(on_msg)
    print(time.strftime("%H:%M:%S"), "in ascolto (Ctrl-C per uscire)", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        m.mq.stop()


def main():
    logging.basicConfig(level=logging.WARNING)
    cfg = json.loads(CONFIG.read_text())
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--accesso" in sys.argv:
        try:
            login(cfg)
        except SystemExit as e:
            print(f"ERRORE {e}", flush=True)
    elif "--stato" in sys.argv:
        print(json.dumps(status(cfg), ensure_ascii=False))
    elif "--scollega" in sys.argv:
        logout()
        print(json.dumps(status(cfg), ensure_ascii=False))
    elif "--ascolta" in sys.argv:
        listen(cfg, args[0] if args else None)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
