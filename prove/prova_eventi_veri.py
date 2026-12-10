"""Prova sui dati veri (nessun servizio): rigioca gli eventi PERSONA del registro (recorder.log*, ultime 24 ore) con
EventVote; VLM finto che dice sempre «person». La posizione non e' nel registro: la figura si sposta di DRIFT altezze al
secondo (0,8 = cammina). Ogni evento PERSONA vero deve restare confermato.
Uso: .venv/bin/python prove/prova_eventi_veri.py [drift]   (scritto dalla 5a revisione del 21/11)"""
import sys, time, logging, datetime as dt
from pathlib import Path
HERE = Path(__file__).resolve().parent
VER, DRIFT = str(HERE.parent), float(sys.argv[1]) if len(sys.argv) > 1 else 0.8
sys.path.insert(0, VER); sys.path.insert(1, str(HERE))
import events as E
from eventi_log import load
logging.getLogger("sentiavms").setLevel(logging.WARNING)
VC = {"fotogrammi_max": 6, "voti_persona_minimi": 2, "intervallo_secondi": 0.5}
class VLM:
    def vote(self, img, box): return "person"
never, late, tot = [], [], 0
for e in load():
    if 'verifica PERSONA voti' not in e['verdict'] or len(e['pre']) < 3: continue
    tot += 1
    v = E.EventVote(VLM(), "p", VC, []); v.fixed_cap = 0.65
    t0 = e['pre'][0][0]; t_open = e['pre'][-1][0]
    conf_t = None
    def box(t, h):
        x = 500 + DRIFT * 80 * (t - t0); return (x, 400, x + 0.4 * h, 400 + h)
    seq = e['pre'] + [e['pre'][-1]] + e['det']
    for t, b in seq:
        v.offer(t - t0, None, [(s, box(t, h)) for s, h in b]); time.sleep(0.003)
        if v.confirmed_after is not None and conf_t is None: conf_t = t
    key = dt.datetime.fromtimestamp(e['t0']).strftime('%m-%d %H:%M:%S') + ' ' + e['cam']
    if v.verdict() != "PERSONA": never.append('%s (voti %d, figure %d)' % (key, v.sent, len(getattr(v, "tracks", []))))
    elif conf_t - t_open > 2.0: late.append('%s (+%.1f s di attesa dei fotogrammi)' % (key, conf_t - t_open))
print("eventi veri: %s drift %.1f h/s: mai confermati %d su %d, voto decisivo offerto > 2 s dopo l'apertura %d" % (
    VER.rsplit('/', 1)[-1], DRIFT, len(never), tot, len(late)))
for n in never: print("   MAI  ", n)
for n in late: print("   TARDI", n)
