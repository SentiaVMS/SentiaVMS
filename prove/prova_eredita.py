"""Prova offline (nessun servizio, nessun file vero): eredita' della conferma fra eventi (persona che si ferma, oggetti fermi, catene).
Uso: .venv/bin/python prove/prova_eredita.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import events as E


class FakeVLM:
    def __init__(self, answers):
        self.answers = list(answers)

    def vote(self, img, box):
        return self.answers.pop(0) if self.answers else "animal"


VC = {"fotogrammi_max": 6, "voti_persona_minimi": 2, "intervallo_secondi": 0.0}
ok = True


def check(c, m):
    global ok
    print(('OK   ' if c else 'FAIL ') + m)
    ok &= bool(c)


def event(answers, boxes, parents, t0, t1, fixed, last=None, cap=-1):
    """Simula un evento chiuso come in watch_camera.finish + run."""
    v = E.EventVote(FakeVLM(answers), "prova", VC, parents)
    v.fixed_cap = cap           # qui si prova l'eredita': «fermo» lo decide il parametro `fixed`
    for i, b in enumerate(boxes):
        for k in range(3):                      # ogni riquadro visto in 3 fotogrammi
            v.offer(t0 + i + 0.2 * k, None, [(0.6, b)])
            __import__("time").sleep(0.01)      # il VLM finto risponde fra un fotogramma e l'altro, come dal vivo
    v.fixed = fixed
    v.t_start, v.t_end = t0, t1
    v.ref_box, v.last_box = boxes[0], last or boxes[-1]
    v.verdict()
    try:
        E.decide_inheritance(v, boxes[0], t0, 60.0, "prova")
    finally:
        v.decided.set()
    return v


P0, P1 = [100, 100, 140, 200], [400, 120, 440, 220]   # la persona cammina da P0 a P1
OBJ = [900, 50, 930, 120]                             # oggetto fermo altrove

# A: persona confermata, cammina fino a P1 (riquadri votati solo all'inizio: person_box vicino a P0)
A = event(["person", "person"], [P0, [105, 100, 145, 200], [200, 105, 240, 205], [300, 112, 340, 212], P1], [], 0, 30, False,
          last=P1)       # la persona cammina da P0 a P1: dopo la conferma offer la segue
check(A.person(), "A persona confermata")
# B: oggetto fermo altrove 20 s dopo, nessun voto persona
B = event(["animal"] * 4, [OBJ] * 4, [A], 50, 62, True)
check(not B.person(), "B (oggetto fermo lontano) NON eredita")
# C: persona ferma dove A era finita (P1), voti animal, 30 s dopo A: genitori A e B
C = event(["animal"] * 4, [[402, 121, 442, 221]] * 4, [A, B], 60, 75, True)
check(C.person(), "C ferma dove la persona era arrivata (ultimo riquadro di A): eredita anche con B nel mezzo")
# C2: ferma dove la persona era all'INIZIO di A (person_box) -> eredita (prima: unica posizione usata)
C2 = event(["animal"] * 4, [[101, 101, 141, 201]] * 4, [A], 60, 70, True)
check(not C2.person(), "C2 ferma dove la persona era PRIMA di camminare fino a P1: non eredita (conta l'ultima posizione)")
# D: oggetto fermo dove era C (fermo, ereditato), 3 minuti dopo A: nessuna posizione recente -> non eredita
D = event(["animal"] * 4, [[402, 121, 442, 221]] * 4, [C], 200, 212, True)
check(not D.person(), "D: catena di eventi fermi oltre 2 min dall'ultima persona in movimento: niente eredita'")
# E: evento in movimento dopo A entro 60 s: eredita (comportamento di prima)
E_ = event(["animal"] * 3, [[500, 100, 540, 200], [700, 100, 740, 200]], [A], 40, 55, False)
check(E_.person(), "E in movimento entro 60 s: eredita come prima")
# F: oggetto fermo vicino all'ultimo riquadro di E (persona che cammina, ereditata): eredita
F = event(["animal"] * 4, [[702, 101, 742, 201]] * 4, [E_], 70, 82, True)
check(F.person(), "F ferma dove era arrivato l'evento ereditato in movimento: eredita")
# G: nessun genitore persona -> nessun cambio
G = event(["animal"] * 4, [OBJ] * 4, [B], 80, 92, True)
check(not G.person() and G.inherit_ok, "G senza persone prima: niente eredita', nessun messaggio")
# Verdetto proprio con oggetto fisso: annullato
H = event(["person", "person"], [OBJ] * 3, [], 300, 312, True, cap=0.65)
check(not H.person() and H.votes["person"] == 2, "H oggetto fisso con 2 voti persona: NON_CONFERMATO (non insegna: voti persona)")
# --- voti del VLM: quelli di ieri (6 sul riquadro migliore, 2 «person» confermano) + posizione della persona seguita
import random
import time as _time


def run_votes(vlm, frames, settle=0.004, real_dt=None):
    """frames: (t, [(punteggio, riquadro), ...]). real_dt: secondi veri fra un fotogramma e l'altro (per un VLM lento)."""
    v = E.EventVote(vlm, "prova", VC, [])
    for t, boxes in frames:
        v.offer(t, None, boxes)
        if real_dt:
            _time.sleep(real_dt)
        else:
            for _ in range(50):
                if not v.queue:
                    break
                _time.sleep(settle)
    v.verdict()
    return v


class AllPerson:
    def vote(self, img, box):
        return "person"


# 1. persona (0,85) con il cane (0,55) accanto: si vota la persona (riquadro migliore)
adam, dog = [600, 300, 650, 410], [660, 340, 730, 410]
class ByBox:
    def __init__(self, pb):
        self.pb = pb

    def vote(self, img, box):
        return "person" if E.iou(box, self.pb) > 0.3 else "animal"
v = run_votes(ByBox(adam), [(k * 0.2, [(0.85, adam), (0.55, dog)]) for k in range(30)])
check(v.confirmed_after is not None and v.votes["animal"] == 0, f"persona con il cane accanto: confermata ({dict(v.votes)})")

# 2. sequenza vera delle 11:10 (intermittenza) e apertura con soli 3 rilevamenti
seq = [(47.065, [(0.74, [150, 0, 190, 83])]), (47.474, [(0.50, [151, 1, 191, 86])]), (47.882, [(0.72, [152, 0, 192, 85])]),
       (52.641, [(0.53, [170, 10, 196, 64])]), (53.049, [(0.57, [171, 10, 197, 63])])]
v = run_votes(AllPerson(), seq)
check(v.confirmed_after is not None, f"persona a intermittenza delle 11:10 (vera): confermata ({dict(v.votes)})")
v = run_votes(AllPerson(), [(10.0, [(0.6, P0)]), (10.4, [(0.6, P0)]), (10.8, [(0.6, P0)])])
check(v.confirmed_after is not None and v.votes["person"] == 2, f"persona vista solo 3 volte: 2 voti e conferma ({dict(v.votes)})")

# 3. VLM lento come quello vero (tempi scalati: 0,1 s a voto, fotogrammi ogni 0,01 s = 2 s / 0,2 s): la persona che
#    cammina a 0,8 altezze/s viene seguita, e alla fine person_box e' dove la persona e' arrivata (6a revisione)
class SlowPerson:
    def vote(self, img, box):
        _time.sleep(0.1)
        return "person"
fr = []
for k in range(75):                       # 15 s a 5 fotogrammi/s
    x = 100 + 16 * k                      # 0,8 altezze al secondo con h = 100
    fr.append((k * 0.2, [(0.8, [x, 300, x + 40, 400])]))
v = run_votes(SlowPerson(), fr, real_dt=0.01)
check(v.confirmed_after is not None and v.person_box is not None and v.person_box[0] >= 100 + 16 * 70,
      f"persona che cammina con VLM lento: seguita fino all'arrivo (x {v.person_box[0] if v.person_box else None})")

# 4. insetti in punti casuali, VLM che sbaglia il 10%: come ieri (e' la stessa votazione)
random.seed(3)
false_p = 0
for ev in range(200):
    class Noisy:
        def vote(self, img, box):
            return "person" if random.random() < 0.10 else "other"
    fr = []
    for k in range(100):
        bs = []
        for _ in range(random.randint(1, 3)):
            x, y = random.randint(0, 1800), random.randint(0, 950)
            hgt = random.randint(45, 140)
            bs.append((random.uniform(0.5, 0.74), [x, y, x + hgt // 2, y + hgt]))
        fr.append((k * 0.2, bs))
    v = run_votes(Noisy(), fr, settle=0.0005)
    false_p += v.confirmed_after is not None
print(f"     (insetti: falsi PERSONA {false_p} su 200)")
check(false_p <= 40, f"insetti in punti casuali (VLM sbaglia il 10%): falsi PERSONA {false_p} su 200 (stessa votazione di ieri: identico in scratchpad/insetti_cmp.py)")

# 5. verdetto atteso una volta sola (le catene non riaspettano 60 s ogni volta)
class Stuck:
    def vote(self, img, box):
        _time.sleep(0.5)
        return "other"
v = E.EventVote(Stuck(), "prova", VC, [])
v.offer(0, None, [(0.6, P0)])
t1 = _time.monotonic(); v.verdict(timeout=0.1); v.verdict(timeout=0.1); v.verdict(timeout=0.1)
check(_time.monotonic() - t1 < 0.2, "verdetto atteso una volta sola")
print('TUTTO OK' if ok else 'CI SONO ERRORI')
sys.exit(0 if ok else 1)
