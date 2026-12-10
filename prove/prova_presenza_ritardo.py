"""Prova (6/12): ritardo breve della piattaforma Shelly nella simulazione di presenza. Cloud e Telegram finti, cartella
dei dati temporanea: niente viene comandato davvero.
  .venv/bin/python prove/prova_presenza_ritardo.py
"""
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

os.environ["SENTIAVMS_DATI"] = tempfile.mkdtemp(prefix="prova-presenza-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import presenza  # noqa: E402
import shelly  # noqa: E402

fails, oks = [], 0


def check(c, what):
    global oks
    oks += bool(c)
    if not c:
        fails.append(what)
    print("OK  " if c else "NO  ", what)


# --- l'indicatore «in linea» e' quello della piattaforma, non quello dentro lo stato del dispositivo
check(shelly.online({"cloud": {"connected": False}, "_dev_info": {"online": True}}), "in linea per la piattaforma, «connected» vecchio falso -> in linea")
check(not shelly.online({"cloud": {"connected": True}, "_dev_info": {"online": False}}), "fuori linea per la piattaforma -> fuori linea")
check(shelly.online({}), "senza indicazione -> in linea")


class Cloud:
    offline_calls = 0      # quante volte il comando viene rifiutato prima di riuscire
    status_online = True
    sent = []

    def __init__(self, cfg):
        pass

    def all_status(self):
        return {"D1": {"_dev_info": {"online": Cloud.status_online}, "relays": [{"ison": False}]}}

    def set(self, dev, on, toggle_after=None):
        if Cloud.offline_calls > 0:
            Cloud.offline_calls -= 1
            raise shelly.ShellyError("dispositivo non in linea")
        Cloud.sent.append((dev["device_id"], on))


messages = []
presenza.shelly.Cloud = Cloud
presenza.shelly.configured = lambda cfg: True
presenza.telegram.configured = lambda cfg: True
presenza.telegram.send_text = lambda cfg, text, **k: messages.append(text)

sim = presenza.Simulator()
sim.ours = set()
dev = {"device_id": "D1", "canale": 0, "nome": "Lampada", "tipo": "presa"}
K = presenza.key(dev)
sim.devices = lambda: {K: dev}
sim.on_until = lambda k, now: now + timedelta(minutes=30)
sim._announce = lambda now: None
want = {K}
sim.desired = lambda now: set(want)
t = datetime(2026, 12, 6, 21, 0, 0)

# 1) stato «fuori linea» in ritardo, ma il comando passa: acceso subito, nessun avviso
Cloud.status_online = False
sim._tick(t)
check(K in sim.ours and Cloud.sent == [("D1", True)] and not messages, "stato in ritardo: il comando parte lo stesso, nessun avviso")

# 2) comando rifiutato per tre giri (60 s), poi riesce: nessun avviso
sim.ours.clear(); Cloud.sent.clear(); Cloud.offline_calls = 3
for i in range(4):
    sim._tick(t + timedelta(seconds=20 * i))
check(K in sim.ours and not messages and not sim.first_fail, "ritardo di un minuto: acceso al quarto giro, nessun avviso")

# 3) davvero fuori linea: avviso solo dopo il tempo di tolleranza, una volta sola
sim.ours.clear(); Cloud.sent.clear(); Cloud.offline_calls = 10 ** 6
for i in range(6):
    sim._tick(t + timedelta(seconds=20 * i))
check(not messages, "fuori linea da 100 s: ancora nessun avviso")
for i in range(6, 12):
    sim._tick(t + timedelta(seconds=20 * i))
check(len(messages) == 1 and "Lampada" in messages[0], "fuori linea oltre 2 min: un solo avviso")

# 4) non serve piu': la serie finisce; la sera dopo si riparte dalla tolleranza
want.clear()
sim._tick(t + timedelta(minutes=10))
check(not sim.first_fail, "dispositivo non piu' richiesto: serie di tentativi azzerata")

print(f"\n{oks} controlli riusciti, {len(fails)} falliti")
sys.exit(1 if fails else 0)
