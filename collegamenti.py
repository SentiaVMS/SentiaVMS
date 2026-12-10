"""Stato dei collegamenti per le Impostazioni (sola lettura, nessun comando ai dispositivi).

Uso:  .venv/bin/python collegamenti.py --tuya | --shelly | --centrale    -> JSON {"ok": bool, "testo": "..."}
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
sys.path.insert(0, str(BASE))  # lanciato dall'app con python -I


def tuya(cfg):
    import camera_events
    c = camera_events._cloud(cfg)
    devs = c._call("GET", "/v2.0/cloud/thing/device?page_size=20") or []
    n = f"{len(devs)}{'+' if len(devs) == 20 else ''}"
    return True, t("Collegato al cloud Tuya ({n} dispositivi del progetto).", n=n)


def shelly(cfg):
    import shelly as sh
    if not sh.configured(cfg):
        return False, t("Chiave non compilata.")
    st = sh.Cloud(cfg).all_status()
    return True, t("Collegato al cloud Shelly ({n} dispositivi).", n=len(st))


def centrale(cfg):
    import alarm
    a = alarm.Alarm(cfg)
    if not all(a.a.get(k) and "INSERISCI" not in str(a.a.get(k)) for k in ("device_id", "ip", "local_key")):
        return False, t("Dati della centrale non compilati (Avanzate).")
    m = a.mode()   # sola lettura dello stato (DP 101)
    if m is None:
        return False, t("La centrale non risponde in rete locale.")
    return True, t("Centrale raggiungibile: {stato}.", stato=t(alarm.MODES[m]) if m in alarm.MODES else m)


def main():
    cfg = json.loads(percorsi.config().read_text())
    fn = {"--tuya": tuya, "--shelly": shelly, "--centrale": centrale}.get(next((a for a in sys.argv[1:]), ""), None)
    if fn is None:
        print(__doc__)
        return
    try:
        ok, text = fn(cfg)
    except Exception as e:
        ok, text = False, t("Non raggiungibile: {errore}", errore=e)[:200]
    print(json.dumps({"ok": ok, "testo": text}, ensure_ascii=False))


if __name__ == "__main__":
    main()
