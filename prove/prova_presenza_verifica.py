"""Prova (7/12): verifica degli stati veri nella simulazione di presenza. Durante l'orario le uscite scelte vengono
riportate a cio' che dice il programma (accese o spente), fuori dall'orario non si tocca niente, alla fine dell'orario
si verifica che sia tutto spento. Cloud e Telegram finti, cartella dei dati temporanea: niente viene comandato davvero.
  .venv/bin/python prove/prova_presenza_verifica.py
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


class Cloud:
    state = {}          # device_id -> acceso (stato VERO)
    shown = {}          # device_id -> stato che il cloud mostra (se diverso dal vero: in ritardo)
    offline = set()     # fuori linea per la piattaforma
    stuck = set()       # rifiutano i comandi
    sent = []
    reads = 0

    def __init__(self, cfg):
        pass

    def all_status(self):
        Cloud.reads += 1
        return {i: {"_dev_info": {"online": i not in Cloud.offline}, "relays": [{"ison": Cloud.shown.get(i, on)}]}
                for i, on in Cloud.state.items()}

    def set(self, dev, on, toggle_after=None):
        i = dev["device_id"]
        if i in Cloud.stuck or i in Cloud.offline:
            raise shelly.ShellyError("dispositivo non in linea")
        Cloud.state[i] = on
        Cloud.sent.append((i, on, bool(toggle_after)))


messages = []
presenza.shelly.Cloud = Cloud
presenza.shelly.configured = lambda cfg: True
presenza.telegram.configured = lambda cfg: True
presenza.telegram.send_text = lambda cfg, text, **k: messages.append(text)

DEVS = {f"D{i}:0": {"device_id": f"D{i}", "canale": 0, "nome": f"Luce {i}", "tipo": "presa"} for i in (1, 2, 3)}
T0 = datetime(2026, 12, 7, 17, 0, 0)
END = T0 + timedelta(hours=6)


def new():
    s = presenza.Simulator()
    s.ours, s.swept = set(), ""
    s.devices = lambda: dict(DEVS)
    s.on_until = lambda k, now: now + timedelta(minutes=30)
    s._announce = lambda now: None
    s.spans = lambda now: [(T0, END)]
    Cloud.state = {"D1": False, "D2": False, "D3": False}
    Cloud.shown, Cloud.offline, Cloud.stuck, Cloud.sent, Cloud.reads = {}, set(), set(), [], 0
    messages.clear()
    return s


def run(s, start, seconds, step=20):
    for i in range(0, seconds + 1, step):
        s._tick(start + timedelta(seconds=i))


# 1) nell'orario: una luce che dovrebbe essere spenta e' accesa (da altri) -> spenta; non era «nostra»
sim = new(); want = set(); sim.desired = lambda now: set(want)
Cloud.state["D2"] = True
sim._tick(T0 + timedelta(minutes=10))
check(Cloud.sent == [("D2", False, False)] and not Cloud.state["D2"], "nell'orario: accesa ma doveva essere spenta -> spenta")

# 2) nell'orario: una luce che dovrebbe essere accesa si e' spenta -> riaccesa col timer di sicurezza
sim = new(); want = {"D1:0"}; sim.desired = lambda now: set(want)
t = T0 + timedelta(minutes=10)
sim._tick(t)
check(Cloud.sent == [("D1", True, True)] and "D1:0" in sim.ours, "accensione del programma")
Cloud.state["D1"] = False; Cloud.sent.clear()
run(sim, t + timedelta(seconds=20), 200)
check(Cloud.sent == [("D1", True, True)] and Cloud.state["D1"], "spenta da qualcuno durante l'intervallo -> riaccesa una volta")

# 3) si controlla a intervalli, non a ogni giro
sim = new(); want = set(); sim.desired = lambda now: set(want)
run(sim, T0 + timedelta(minutes=10), 600)
check(5 <= Cloud.reads <= 6 and not Cloud.sent, f"10 minuti senza novita': {Cloud.reads} letture dello stato, nessun comando")

# 4) stato del cloud in ritardo subito dopo un comando: nessun doppio comando, nessun avviso
sim = new(); want = {"D1:0"}; sim.desired = lambda now: set(want)
Cloud.shown["D1"] = False      # il cloud mostra ancora «spenta»
t = T0 + timedelta(minutes=10)
sim._tick(t); sim._tick(t + timedelta(seconds=20)); sim._tick(t + timedelta(seconds=40))
check(len(Cloud.sent) == 1 and not messages, "stato in ritardo dopo il comando: un solo comando")

# 5) gia' accesa da qualcuno quando il programma la vuole accesa: presa in carico col timer
sim = new(); want = {"D3:0"}; sim.desired = lambda now: set(want)
Cloud.state["D3"] = True
sim._tick(T0 + timedelta(minutes=10))
check(Cloud.sent == [("D3", True, True)] and "D3:0" in sim.ours, "gia' accesa e voluta accesa: presa in carico con il timer di sicurezza")

# 6) fuori dall'orario non si tocca niente
sim = new(); want = set(); sim.desired = lambda now: set(want)
sim.swept = END.isoformat()
Cloud.state["D2"] = True
run(sim, T0 - timedelta(hours=3), 300)
run(sim, END + timedelta(hours=2), 300)
check(not Cloud.sent and Cloud.reads == 0, "fuori dall'orario: nessuna lettura, nessun comando")

# 7) fine dell'orario: tutto spento, verificato, una volta sola (anche dopo un riavvio)
sim = new(); want = set(); sim.desired = lambda now: set(want)
Cloud.state["D1"] = True; Cloud.state["D3"] = True      # rimaste accese (comando perso, accese a mano…)
run(sim, END + timedelta(seconds=5), 200)
check(sorted(Cloud.sent) == [("D1", False, False), ("D3", False, False)] and sim.swept == END.isoformat(),
      "fine dell'orario: le luci rimaste accese vengono spente e la verifica si chiude")
n = Cloud.reads
run(sim, END + timedelta(minutes=5), 300)
sim2 = presenza.Simulator(); sim2.devices = sim.devices; sim2.spans = sim.spans; sim2._announce = sim._announce
sim2.desired = lambda now: set()
run(sim2, END + timedelta(minutes=11), 100)
check(Cloud.reads == n and sim2.swept == END.isoformat(), "verifica finale fatta: non si ripete, nemmeno dopo un riavvio")

# 8) fine dell'orario con una luce che non si spegne: si insiste, un solo avviso
sim = new(); want = set(); sim.desired = lambda now: set(want)
Cloud.state["D1"] = True; Cloud.stuck = {"D1"}
run(sim, END + timedelta(seconds=5), 600)
check(len(messages) == 1 and "Luce 1" in messages[0] and sim.swept == "", "luce che non si spegne: un solo avviso, verifica ancora aperta")
Cloud.stuck = set()
run(sim, END + timedelta(seconds=625), 200)
check(not Cloud.state["D1"] and sim.swept == END.isoformat(), "quando torna a rispondere viene spenta e la verifica si chiude")

# 9) «fuori linea» breve della piattaforma: non si salta. Risulta spenta: nessun comando, nessun avviso, ma la verifica
#    finale resta aperta finche' torna in linea
sim = new(); want = set(); sim.desired = lambda now: set(want)
Cloud.offline = {"D2"}
run(sim, END + timedelta(seconds=5), 200)
check(not messages and not Cloud.sent and sim.swept == "", "fuori linea e spenta: nessun comando, verifica finale ancora aperta")
Cloud.offline = set()
run(sim, END + timedelta(seconds=225), 100)
check(not messages and not Cloud.sent and sim.swept == END.isoformat(), "tornata in linea: verifica chiusa")

# 9b) fuori linea per un minuto con la luce accesa: si riprova, spenta appena torna, nessun avviso
sim = new(); want = set(); sim.desired = lambda now: set(want)
Cloud.state["D2"] = True; Cloud.offline = {"D2"}
run(sim, END + timedelta(seconds=5), 60)
Cloud.offline = set()
run(sim, END + timedelta(seconds=85), 200)
check(not messages and not Cloud.state["D2"] and sim.swept == END.isoformat(), "fuori linea breve con la luce accesa: spenta al ritorno, nessun avviso")

# 9c) lo stesso durante l'orario: luce da riaccendere su un dispositivo dato fuori linea, ma il comando passa
sim = new(); want = {"D1:0"}; sim.desired = lambda now: set(want)
t = T0 + timedelta(minutes=10)
sim._tick(t)
Cloud.state["D1"] = False; Cloud.sent.clear()
_set = Cloud.set
Cloud.offline = {"D1"}
Cloud.set = lambda self, dev, on, toggle_after=None: (Cloud.state.__setitem__(dev["device_id"], on), Cloud.sent.append((dev["device_id"], on, bool(toggle_after))))[0]
run(sim, t + timedelta(seconds=20), 200)
Cloud.set = _set
check(Cloud.sent == [("D1", True, True)] and not messages, "stato «fuori linea» in ritardo durante l'orario: il comando parte lo stesso")

# 10) orario vero dal programma: finisce con l'ULTIMA accensione, non con la fine della finestra
sim = presenza.Simulator()
sim.s = dict(presenza.DEFAULTS, attiva=True, dispositivi=[
    {"device_id": "D1", "canale": 0, "nome": "Letto", "comportamento": "camera da letto"},
    {"device_id": "D2", "canale": 0, "nome": "Sala", "comportamento": "zona giorno"}])
day = T0.date()
p = sim.plan_for(day)
w0, w1, _ = p["finestre"][0]
last = max(b for ivs in p["intervalli"].values() for a, b in ivs)
sp = [x for x in sim.spans(datetime.combine(day, datetime.min.time()) + timedelta(hours=20)) if x[0] == w0]
check(len(sp) == 1 and sp[0][1] == max(w1, last) and last > w1, "l'orario comprende la luce «andare a letto» dopo la fine della finestra")
sim.s["attiva"] = False
check(sim.spans(T0) == [], "simulazione spenta: nessun orario, nessuna verifica")

print(f"\n{oks} controlli riusciti, {len(fails)} falliti")
sys.exit(1 if fails else 0)
