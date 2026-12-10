"""Prova offline (nessun servizio, nessun file vero): memoria degli oggetti della scena (apprendimento, filtro, luce, oblio, appostatore).
Uso: .venv/bin/python prove/prova_oggetti_scena.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import os, shutil, tempfile
import numpy as np
from PIL import Image, ImageDraw
import events as E

tmp = tempfile.mkdtemp(dir=os.environ.get('TMPDIR', '/private/tmp'))
E.SCENE_PATH = Path(tmp) / 'scena.json'

clock = {'t': 1_800_000_000.0}
E.time.time = lambda: clock['t']

rng = np.random.default_rng(1)
BG = (rng.random((720, 1280, 3)) * 60 + 80).astype(np.uint8)
OBJ = [600, 300, 640, 400]


def frame(light=1.0, color=True, person_at=None, obj=True, shift=0):
    a = BG.astype(np.float32).copy()
    if obj:
        x0, y0, x1, y1 = OBJ
        a[y0:y1, x0 + shift:x1 + shift] = 20                     # sagoma scura
        a[y0 + 10:y0 + 30, x0 + 10 + shift:x1 - 10 + shift] = 200  # «testa» chiara
    if person_at:
        x0, y0, x1, y1 = person_at
        pr = np.random.default_rng(7).random((y1 - y0, x1 - x0, 3)) * 255
        a[y0:y1, x0:x1] = pr
    a *= light
    if not color:
        a[:] = a.mean(axis=2, keepdims=True)
    else:
        a[..., 0] *= 1.3
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


ok = True


def check(cond, msg):
    global ok
    print(('OK   ' if cond else 'FAIL ') + msg)
    ok &= bool(cond)


m = E.SceneMemory('prova')
img = frame()
# --- apprendimento: 3 eventi in pochi minuti NON bastano
for k in range(3):
    m.learn(OBJ, img, 0.62)
    clock['t'] += 120
check(not m.objects, "3 eventi in 6 minuti: niente oggetto")
check(len(m.candidates) == 1 and len(m.candidates[0]['times']) == 3, "un solo candidato con 3 eventi")

# --- controlli periodici per 2,5 ore con l'oggetto presente, poi un evento
mono = 0.0
for k in range(15):
    clock['t'] += 600
    mono += 600
    m.check(img, mono)
c = m.candidates[0]
check(c['present'] == 15 and c['absent'] == 0, f"presenze nei controlli: {c['present']}/{c['present'] + c['absent']}")
m.learn([601, 302, 641, 398], img, 0.66)     # riquadro un po' spostato: stessa zona del candidato
check(len(m.objects) == 1, "dopo 2,5 ore e presente nei controlli: oggetto imparato")

# --- filtro: riquadri spostati di qualche pixel
cache = {}
for dx in (-4, -2, 0, 3, 5):
    b = [OBJ[0] + dx, OBJ[1] + 2, OBJ[2] + dx, OBJ[3] - 1]
    check(m.is_object(img, 0.70, b, cache), f"rilevamento spostato di {dx} px scartato")
check(not m.is_object(img, 0.90, OBJ, {}), "aspetto identico ma punteggio 0,90 > p_max+0,20: NON scartato (tetto sempre)")
check(not m.is_object(img, 0.70, [OBJ[0], OBJ[1] - 40, OBJ[2], OBJ[3]], {}),
      "riquadro che sporge 40 px sopra la zona (persona dietro l'oggetto): NON scartato")
half = frame(person_at=[600, 340, 640, 400])
check(not m.is_object(half, 0.90, OBJ, {}), "zona cambiata a meta' e punteggio 0,90 > p_max+0,20: NON scartato")

# --- persona davanti all'oggetto
pimg = frame(person_at=[595, 295, 645, 405])
check(not m.is_object(pimg, 0.62, [595, 295, 645, 405], {}), "persona davanti all'oggetto: NON scartata")
# --- persona accanto (riquadro diverso)
pimg2 = frame(person_at=[660, 300, 700, 400])
check(not m.is_object(pimg2, 0.80, [660, 300, 700, 400], {}), "persona accanto: NON scartata")

# --- luce che cambia piano piano: i controlli la seguono
mono2 = mono
for k, lt in enumerate(np.linspace(1.0, 0.55, 12)):
    clock['t'] += 600
    mono2 += 600
    m.check(frame(light=float(lt)), mono2)
check(m.objects and m.is_object(frame(light=0.55), 0.6, OBJ, {}), "luce calata del 45% in 2 ore: ancora riconosciuto")

# --- luce che cambia con un evento aperto ogni volta (caso visto dal vivo il 21/11): si segue lo stesso
m.event_open = True
for k, lt in enumerate(np.linspace(0.55, 0.30, 8)):
    clock['t'] += 600
    mono2 += 600
    m.check(frame(light=float(lt)), mono2)
check(m.objects and m.is_object(frame(light=0.30), 0.6, OBJ, {}), "luce che cambia con eventi sempre aperti: seguita")
m.event_open = False
check(len(m.objects[0]['looks']) <= E.SCENE_HOUR_LOOKS and len(set(m.objects[0]['hours'])) == len(m.objects[0]['hours']),
      f"un aspetto per ora del giorno ({len(m.objects[0]['looks'])} aspetti)")

# --- infrarosso: i controlli in altro regime non contano come assenze
o = m.objects[0]
g0 = o['gone']
for k in range(30):
    clock['t'] += 600
    mono2 += 600
    m.check(frame(color=False, obj=False), mono2)   # notte, oggetto non visibile come prima
check(m.objects and m.objects[0]['gone'] == g0, f"30 controlli all'infrarosso: non dimenticato (gone {m.objects[0]['gone'] if m.objects else '-'})")
# --- a colori e oggetto sparito: dimenticato dopo 18 controlli
for k in range(18):
    clock['t'] += 600
    mono2 += 600
    m.check(frame(obj=False), mono2)
check(not m.objects, "oggetto tolto: dimenticato dopo 3 ore a colori")

# --- appostatore che torna 3 volte in 3 ore: assente nei controlli -> mai imparato
m2 = E.SceneMemory('prova2')
mono3 = 0.0
pbox = [300, 300, 340, 400]
withp = frame(person_at=pbox, obj=False)
without = frame(obj=False)
for visit in range(3):
    m2.learn(pbox, withp, 0.6)
    for k in range(6):
        clock['t'] += 600
        mono3 += 600
        m2.check(withp if k == 0 else without, mono3)
m2.learn(pbox, withp, 0.6)
check(not m2.objects, f"persona che torna 4 volte in 3 ore: mai imparata (candidati {[(c['present'], c['absent'], len(c['times'])) for c in m2.candidates]})")

# --- salvataggio e rilettura
m.save(force=True)
m2.save(force=True)
m3 = E.SceneMemory('prova2')
check(len(m3.candidates) == len(m2.candidates), "candidati riletti dal file")

# --- vecchio formato (oggetti senza regime) riletto
import json
d = json.loads(E.SCENE_PATH.read_text())
d['vecchia'] = {'oggetti': [{'box': OBJ, 'base': [list(map(float, E.look(img, OBJ)))], 'looks': [], 'p_max': 0.65,
                             'learned': clock['t'], 'last_seen': clock['t'], 't_look': 0, 'gone': 0}], 'candidati': []}
E.SCENE_PATH.write_text(json.dumps(d))
m4 = E.SceneMemory('vecchia')
check(len(m4.objects) == 1 and m4.objects[0]['ir'] is None, "oggetto della prima versione letto (regime non noto)")
check(m4.is_object(img, 0.6, OBJ, {}), "oggetto della prima versione filtra")
clock['t'] += 49 * 3600
m4.check(frame(obj=False), 1e9)
check(not m4.objects, "oggetto della prima versione dimenticato dopo 48 ore senza riconoscerlo")

# --- pezzi dell'oggetto dentro la zona (drop_scene)
def fake_drop(s_, b):
    return (list(OBJ), 0.82) if E.iou(b, OBJ) >= 0.6 else None
out = E.drop_scene([(0.6, OBJ), (0.55, [604, 315, 638, 395])], fake_drop)
check(out == [], "pezzo grande e debole dell'oggetto tolto insieme all'oggetto")
out = E.drop_scene([(0.6, OBJ), (0.95, [610, 330, 630, 380])], fake_drop)
check(len(out) == 1 and out[0][0] == 0.95, "persona sicura (0,95) dentro la zona: resta")
out = E.drop_scene([(0.6, OBJ), (0.70, [612, 340, 628, 380])], fake_drop)
check(len(out) == 1, "persona piccola (16% della zona) dentro la zona: resta")
out = E.drop_scene([(0.6, OBJ), (0.80, [560, 260, 700, 460])], fake_drop)
check(len(out) == 1, "persona piu' grande intorno all'oggetto: resta")

# --- fermate delle persone: niente apprendimento li' per 24 ore
m5 = E.SceneMemory('fermate')
m5.person_stop(OBJ)
check(m5.near_stop([602, 301, 642, 399]) and not m5.near_stop([100, 100, 140, 200]), "punto dove una persona si e' fermata")
m6 = E.SceneMemory('fermate')
check(m6.near_stop(OBJ), "fermata riletta dal file dopo un riavvio")
clock['t'] += 25 * 3600
check(not m6.near_stop(OBJ), "dopo 24 ore la fermata scade")

# --- oggetto insegnato da Telegram («Oggetto / ombra: sempre li'»)
mt = E.SceneMemory('insegnato')
ref = E.look(img, OBJ)
okk, txt = mt.teach(OBJ, ref, 0.62, "ev-1", E.infrared(img))
check(okk and len(mt.objects) == 1 and mt.objects[0]["da_utente"] == "ev-1", "oggetto insegnato da Telegram: imparato subito")
check(mt.is_object(img, 0.6, OBJ, {}), "oggetto insegnato: filtrato")
mt2 = E.SceneMemory('insegnato')
check(len(mt2.objects) == 1 and mt2.objects[0].get("da_utente") == "ev-1", "oggetto insegnato riletto dal file")
mt2.forget_taught("ev-1")
check(not mt2.objects, "«Correggi»: oggetto insegnato dimenticato")
# (21/11 sera) si impara SOLO dall'evento registrato: com'e' la zona adesso non conta (luce della scena gia' cambiata alla pressione)
m2 = E.SceneMemory('insegnato2')
okk, txt = m2.teach(OBJ, ref, 0.62, "ev-2", E.infrared(img))
check(okk and "spezzone" in txt and len(m2.objects[0]["base"]) == 1, "imparato con l'aspetto registrato nell'evento")
check(m2.is_object(img, 0.6, OBJ, {}) and not m2.is_object(frame(obj=False), 0.6, OBJ, {}),
      "riconosciuto solo quando la zona ha di nuovo l'aspetto dell'evento")
for _ in range(E.SCENE_GONE_CHECKS + 2):
    m2.t_check = 0
    m2.check(frame(obj=False), 1e9)
check(len(m2.objects) == 1, "oggetto insegnato dall'utente: non dimenticato dai controlli periodici")

shutil.rmtree(tmp, ignore_errors=True)
print('TUTTO OK' if ok else 'CI SONO ERRORI')
sys.exit(0 if ok else 1)
