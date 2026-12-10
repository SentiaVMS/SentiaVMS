"""Comandi PTZ (pan/tilt) delle telecamere, in rete locale (niente cloud):
  - Tuya (porta 6668): config telecamere[i].tuya = {device_id, local_key, versione_protocollo};
  - ONVIF (es. EZVIZ con RTSP acceso): config telecamere[i].onvif = {porta (80), profilo (vuoto = il primo con
    PTZ), velocita (0..1)}; utente e password sono quelli dell'url RTSP.

Processo di servizio per la Live view dell'icona: legge comandi JSON, uno per riga, da stdin:
  {"cam": "<nome in config>", "cmd": "move", "dir": "0".."7"}   0 su, 1 su-destra, 2 destra, 3 giu'-destra,
                                                                4 giu', 5 giu'-sinistra, 6 sinistra, 7 su-sinistra
  {"cam": "<nome>", "cmd": "stop"}
e risponde una riga JSON per comando su stdout ({"ok": true} o {"ok": false, "errore": "..."}).
Dati per camera in config.json -> telecamere[i].tuya = {device_id, local_key, versione_protocollo}; l'IP e'
quello dell'url RTSP. Data point Tuya: 119 ptz_control (direzione), 116 ptz_stop.
A fine corsa la camera ignora il comando in quella direzione: non e' un errore.
Sicurezza: un movimento senza stop viene fermato da solo dopo MAX_MOVE_S secondi.

Uso da terminale per prova:  .venv/bin/python ptz.py "<nome telecamera>" 6 1.0   (direzione, secondi)
"""
import json
import re
import sys
import threading
import time
from pathlib import Path

import tinytuya

sys.path.insert(0, str(Path(__file__).resolve().parent))  # l'app lo lancia con python -I: cartella dello script fuori dal path
import onvif  # noqa: E402

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
CONFIG = percorsi.config()
DP_CONTROL, DP_STOP = 119, 116
# direzione 0..7 -> velocita' ONVIF (x = destra, y = su)
ONVIF_DIRS = {"0": (0, 1), "1": (1, 1), "2": (1, 0), "3": (1, -1), "4": (0, -1), "5": (-1, -1), "6": (-1, 0), "7": (-1, 1)}
MAX_MOVE_S = 15.0


class Ptz:
    def __init__(self):
        self.devices: dict[str, tinytuya.Device] = {}
        self.onvif: dict[str, tuple[onvif.Camera, str, float]] = {}  # camera -> (client, profilo, velocita')
        self.lock = threading.Lock()
        self.moving: dict[str, float] = {}  # camera -> istante di inizio movimento
        self.stop_retries: dict[str, int] = {}  # camera -> stop falliti di fila (il watchdog riprova fino a 5 volte)
        threading.Thread(target=self._watchdog, daemon=True).start()

    @staticmethod
    def _cam_cfg(cam: str) -> dict:
        cfg = json.loads(CONFIG.read_text())
        c = next((x for x in cfg.get("telecamere", []) if x.get("nome") == cam), None)
        if not c:
            raise ValueError(t("camera '{cam}' non trovata in config.json", cam=cam))
        return c

    def _onvif(self, cam: str):
        """(client, profilo, velocita') se la camera si comanda via ONVIF, altrimenti None."""
        if cam in self.onvif:
            return self.onvif[cam]
        c = self._cam_cfg(cam)
        o = c.get("onvif")
        if not isinstance(o, dict) or c.get("tuya"):
            return None
        if "INSERISCI" in c.get("url", ""):
            raise ValueError(t("url di '{cam}' da compilare (IP e codice di verifica)", cam=cam))
        cl = onvif.Camera.from_rtsp(c["url"], int(o.get("porta", 80)), timeout=4)
        entry = (cl, cl.ptz_profile(str(o.get("profilo", "") or "")), max(0.1, min(1.0, float(o.get("velocita", 0.5)))))
        self.onvif[cam] = entry
        return entry

    def _device(self, cam: str) -> tinytuya.Device:
        if cam in self.devices:
            return self.devices[cam]
        c = self._cam_cfg(cam)
        if not c.get("tuya"):
            raise ValueError(t("camera '{cam}' senza dati PTZ (tuya o onvif) in config.json", cam=cam))
        m = re.search(r"(\d+\.\d+\.\d+\.\d+)", c.get("url", ""))
        if not m:
            raise ValueError(t("IP della camera '{cam}' non trovato nell'url", cam=cam))
        tu = c["tuya"]
        d = tinytuya.Device(tu["device_id"], m.group(1), tu["local_key"], version=float(tu.get("versione_protocollo", "3.3")))
        d.set_socketTimeout(4)
        d.set_socketPersistent(True)
        # un solo tentativo di connessione (di serie 5, a 5 s l'uno dall'altro): riprovano _send e il watchdog, cosi'
        # una camera irraggiungibile non tiene preso il lucchetto per decine di secondi
        d.set_socketRetryLimit(1)
        self.devices[cam] = d
        return d

    def _send(self, cam: str, dp: int, value):
        with self.lock:
            d = self._device(cam)
            r = d.set_value(dp, value, nowait=True)
            if isinstance(r, dict) and r.get("Error"):
                # connessione caduta: si riprova una volta con un socket nuovo
                d.close()
                self.devices.pop(cam, None)
                r = self._device(cam).set_value(dp, value, nowait=True)
                if isinstance(r, dict) and r.get("Error"):
                    raise RuntimeError(r.get("Error"))

    def move(self, cam: str, direction: str):
        if direction not in {str(i) for i in range(8)}:
            raise ValueError(t("direzione non valida"))
        o = self._onvif(cam)
        if o:
            x, y = ONVIF_DIRS[direction]
            o[0].continuous_move(o[1], x * o[2], y * o[2])
        else:
            self._send(cam, DP_CONTROL, direction)
        self.moving[cam] = time.monotonic()
        self.stop_retries.pop(cam, None)

    def stop(self, cam: str):
        was_moving = self.moving.pop(cam, None) is not None
        try:
            o = self._onvif(cam)
            if o:
                o[0].stop(o[1])
                # Stop ripetuto dopo mezzo secondo per sicurezza (innocuo se la camera e' gia' ferma). Nella prova del
                # 24/11 la EZVIZ H9c sembrava non fermarsi: era il suo inseguimento automatico che seguiva una persona
                def again(o=o, cam=cam):
                    time.sleep(0.5)
                    if cam not in self.moving:
                        try:
                            o[0].stop(o[1])
                        except Exception:
                            pass
                threading.Thread(target=again, daemon=True).start()
            else:
                self._send(cam, DP_STOP, True)
        except Exception:
            # stop non arrivato a una camera in movimento (es. Wi-Fi della camera): il watchdog riprova dopo ~1 s, al
            # massimo 5 volte di fila; setdefault: un movimento appena chiesto non viene accorciato
            if was_moving:
                n = self.stop_retries.get(cam, 0) + 1
                self.stop_retries[cam] = n
                if n <= 5:
                    self.moving.setdefault(cam, time.monotonic() - MAX_MOVE_S + 1)
            raise
        self.stop_retries.pop(cam, None)

    def _watchdog(self):
        while True:
            time.sleep(0.5)
            for cam, t0 in list(self.moving.items()):
                if time.monotonic() - t0 > MAX_MOVE_S:
                    try:
                        self.stop(cam)
                    except Exception:
                        pass


def serve():
    ptz = Ptz()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            if req.get("cmd") == "move":
                ptz.move(req["cam"], str(req["dir"]))
            elif req.get("cmd") == "stop":
                ptz.stop(req["cam"])
            else:
                raise ValueError(t("comando sconosciuto"))
            out = {"ok": True}
        except Exception as e:
            out = {"ok": False, "errore": str(e)}
        print(json.dumps(out), flush=True)
    for cam in list(ptz.moving):  # stdin chiuso (finestra chiusa): niente camere lasciate in movimento
        try:
            ptz.stop(cam)
        except Exception:
            pass


if __name__ == "__main__":
    if len(sys.argv) == 4:
        p = Ptz()
        p.move(sys.argv[1], sys.argv[2])
        time.sleep(float(sys.argv[3]))
        p.stop(sys.argv[1])
    else:
        serve()
