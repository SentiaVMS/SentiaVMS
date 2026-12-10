"""Prova del rilevamento dell'accecamento e dell'HLC (sabotaggio.py), senza servizio e senza rete.

1) immagini sintetiche: scena con contorni, sole che va e viene, cambio colori -> infrarosso, poi torcia, copertura,
   mano illuminata dall'IR, spray (sfocatura);
2) fotogrammi VERI presi dagli spezzoni degli eventi (giorno, notte all'infrarosso, nebbia del 20/11 sera, passaggio
   giorno -> notte simulato unendo spezzoni della stessa camera): nessuno scatto; poi gli stessi con abbagliamento,
   oscuramento e sfocatura simulati: scatto entro pochi secondi;
3) tempi: misura (480x270) e hlc a 1920x1080.
Uso: .venv/bin/python prove/prova_sabotaggio.py [sensibilita]"""
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cv2  # noqa: E402
import sabotaggio as S  # noqa: E402

SENS = float(sys.argv[1]) if len(sys.argv) > 1 else 0.5
REC = Path.home() / "Desktop" / "SentiaVMS"
FPS = 2.0
fails = []
STRUCT: list = []          # struttura misurata sulle sequenze normali (margine dalla soglia)


def frames(clip: Path, fps=FPS, w=480, h=270, limit=80) -> list[np.ndarray]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(clip), "-vf",
                        f"fps={fps},scale={w}:{h}", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
                       capture_output=True, timeout=120)
    a = np.frombuffer(r.stdout, np.uint8)
    n = len(a) // (w * h * 3)
    return [a[i * w * h * 3:(i + 1) * w * h * 3].reshape(h, w, 3) for i in range(min(n, limit))]


def clips(cam: str, day: str, hours: tuple[int, int]) -> list[Path]:
    d = REC / cam / "2026" / "11" / day / "EVENTS"
    out = []
    for p in sorted(d.glob("*.mp4")) if d.exists() else []:
        try:
            hh = int(p.stem.split("_")[2][:2])
        except Exception:
            continue
        if hours[0] <= hh < hours[1]:
            out.append(p)
    return out


def run(seq, det=None, t0=0.0, fog=False):
    """Fornisce la sequenza (immagini a 2 al secondo); restituisce (eventi, ultimo t, detector). Un elemento float della
    sequenza = salto in avanti di quei secondi (tempo vero fra uno spezzone e l'altro)."""
    det = det or S.BlindingDetector("prova", SENS)
    evs, t = [], t0
    for im in seq:
        if isinstance(im, float):
            t += im
            continue
        r = det.update(im, t, fog=fog)
        if det.last and det.alarm is None and det.pend is None:
            STRUCT.append(det.last["struttura"])
        if r:
            r = dict(r)
            r.pop("img", None)
            r["t_rel"] = t
            evs.append(r)
        t += 1 / FPS
    return evs, t, det


def check(label, ok, extra=""):
    print(("  OK   " if ok else "  NO   ") + label + (f"  {extra}" if extra else ""))
    if not ok:
        fails.append(label)


# --------------------------------------------------------------------------- attacchi simulati
def glare(im, k=1.0):
    h, w = im.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = w * 0.55, h * 0.55
    d = np.sqrt(((xx - cx) / w) ** 2 + ((yy - cy) / h) ** 2)
    blob = np.clip(1.3 - d * 2.2, 0, 1)[..., None] * 255 * 1.6 * k
    base = im.astype(np.float32) * 0.35           # esposizione automatica che scende
    return np.clip(base + blob, 0, 255).astype(np.uint8)


def cover(im):
    return np.clip(im.astype(np.float32) * 0.03 + np.random.normal(0, 2, im.shape), 0, 255).astype(np.uint8)


def hand_ir(im):
    g = cv2.GaussianBlur(np.full(im.shape[:2], 170, np.uint8), (0, 0), 3)
    g = np.clip(g + np.random.normal(0, 3, g.shape), 0, 255).astype(np.uint8)
    return np.stack([g] * 3, -1)


def spray(im):
    b = cv2.GaussianBlur(im, (0, 0), 14)
    return np.clip(b.astype(np.float32) * 0.8 + 30, 0, 255).astype(np.uint8)


def with_clock(im, txt="2026-11-26 21:14:05"):
    """Orologio sovraimpresso (resta anche sull'obiettivo coperto: deve essere ignorato)."""
    im = im.copy()
    cv2.putText(im, txt, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    return im


# --------------------------------------------------------------------------- 1) sintetiche
def synthetic_scene(seed=1, ir=False, gain=1.0):
    rng = np.random.default_rng(seed)
    im = np.zeros((270, 480, 3), np.float32)
    im[:] = (90, 110, 80)
    for _ in range(25):
        x, y = rng.integers(0, 480), rng.integers(30, 270)
        cv2.rectangle(im, (int(x), int(y)), (int(x + rng.integers(10, 90)), int(y + rng.integers(10, 60))),
                      tuple(float(v) for v in rng.integers(20, 230, 3)), -1)
    im = cv2.GaussianBlur(im, (3, 3), 0)
    if ir:
        g = im.mean(2, keepdims=True)
        im = np.repeat(g, 3, 2)
    return np.clip(im * gain + rng.normal(0, 3, im.shape), 0, 255).astype(np.uint8)


print(f"sensibilita' {SENS}: soglie {S.thresholds(SENS)}")
print("1) immagini sintetiche")
base = [with_clock(synthetic_scene(1)) for _ in range(1)]
normal = [with_clock(np.clip(synthetic_scene(1).astype(np.float32) * (1 + 0.02 * np.sin(i / 5)), 0, 255)
                     .astype(np.uint8)) for i in range(120)]
evs, t, det = run(normal)
check("sintetica normale 60 s: nessuno scatto", not evs, str(evs[:1]))
sun = [with_clock(np.clip(synthetic_scene(1).astype(np.float32) * (0.6 if (i // 6) % 2 else 1.2), 0, 255)
                  .astype(np.uint8)) for i in range(60)]
evs, t, det = run(sun, det, t)
check("sole che va e viene (luce +-40% ogni 3 s): nessuno scatto", not evs, str(evs[:1]))
irs = [with_clock(synthetic_scene(1, ir=True, gain=0.7)) for _ in range(60)]
evs, t, det = run(irs, det, t)
check("cambio colori -> infrarosso: nessuno scatto", not evs, str(evs[:1]))
check("cambio colori -> infrarosso: regime accettato", det.regime is True)
for name, fn, kind in (("torcia", glare, "abbagliamento"), ("copertura nera", cover, "oscuramento"),
                       ("mano illuminata dall'IR", hand_ir, "oscuramento"), ("spray", spray, "sfocatura")):
    d2 = S.BlindingDetector("prova", SENS)
    _, t2, d2 = run(normal, d2)
    evs, t3, d2 = run([with_clock(fn(synthetic_scene(1))) for _ in range(20)], d2, t2)
    first = evs[0] if evs else None
    check(f"sintetica {name}: scatta come {kind}", bool(first) and first["fase"] == "inizio" and first["tipo"] == kind,
          f"dopo {first['t_rel'] - t2:.1f} s" if first else "nessuno scatto")
    evs, _, d2 = run(normal[:30], d2, t3)
    check(f"sintetica {name}: tornata normale", any(e["fase"] == "fine" for e in evs))
# faro acceso nella scena (meta' della scena piu' luminosa, il faro stesso saturo in un angolo) e telecamera girata (PTZ:
# 1 s di immagine mossa, poi un'altra inquadratura)
def faro(im):
    o = im.astype(np.float32)
    o[:, 240:] = o[:, 240:] * 1.8 + 20
    cv2.circle(o, (440, 60), 18, (255, 255, 255), -1)
    return np.clip(o, 0, 255).astype(np.uint8)


d2 = S.BlindingDetector("prova", SENS)
_, t2, d2 = run(normal, d2)
evs, t2, d2 = run([with_clock(faro(synthetic_scene(1))) for _ in range(60)], d2, t2)
check("faro acceso nella scena: nessuno scatto", not evs, str(evs[:1]))
mov = [with_clock(cv2.blur(synthetic_scene(1), (25, 1))) for _ in range(2)] + \
      [with_clock(synthetic_scene(7)) for _ in range(240)]
evs, t2, d2 = run(mov, d2, t2)
check("telecamera girata (PTZ) su un'altra inquadratura: nessuno scatto", not evs, str(evs[:1]))
evs, _, d2 = run([with_clock(cover(synthetic_scene(7))) for _ in range(20)], d2, t2)
check("dopo il PTZ, copertura: scatta (riferimento aggiornato)", bool(evs) and evs[0]["tipo"] == "oscuramento",
      str(evs[:1]))

# accecamento con falso cambio di regime (la torcia rende l'immagine «bianco e nero»)
d2 = S.BlindingDetector("prova", SENS)
_, t2, d2 = run(normal, d2)
evs, _, d2 = run([with_clock(np.repeat(glare(synthetic_scene(1)).mean(2, keepdims=True), 3, 2).astype(np.uint8))
                  for _ in range(20)], d2, t2)
check("torcia che toglie il colore (falso passaggio all'infrarosso): scatta", bool(evs) and evs[0]["tipo"] == "abbagliamento",
      f"dopo {evs[0]['t_rel'] - t2:.1f} s" if evs else "nessuno scatto")

# --------------------------------------------------------------------------- 2) fotogrammi veri
print("2) fotogrammi veri degli spezzoni")
sets = {
    "giorno Telecamera esterna 1 24/11": clips("Telecamera esterna 1", "24", (10, 14))[:8],
    "giorno Telecamera esterna 2 21/11": clips("Telecamera esterna 2", "21", (9, 12))[:8],
    "notte IR Telecamera esterna 2 21/11": clips("Telecamera esterna 2", "21", (19, 24))[:8],
    "notte Telecamera esterna 1 24/11 (IR rotti)": clips("Telecamera esterna 1", "24", (18, 24))[:8],
    "nebbia Telecamera esterna 2 20/11": clips("Telecamera esterna 2", "20", (22, 23))[:10],
    "alba Telecamera esterna 1 24/11": clips("Telecamera esterna 1", "24", (6, 8))[:6],
    "tramonto Telecamera esterna 1 24/11": clips("Telecamera esterna 1", "24", (16, 19))[:8],
}
cache: dict = {}


def _start(p: Path):
    import datetime as dt
    d, h = p.stem.split("_")[1:3]
    return dt.datetime.strptime(f"{d}_{h}", "%Y-%m-%d_%H-%M-%S").timestamp()


def seq_of(paths, limit=40, gaps=True):
    """Fotogrammi degli spezzoni uniti; fra uno e l'altro il tempo vero passato (salto), come nell'analisi continua."""
    out, end = [], None
    for p in paths:
        if p not in cache:
            cache[p] = frames(p, limit=limit)
        if gaps and end is not None and _start(p) > end:
            out.append(float(_start(p) - end))
        out += cache[p]
        end = _start(p) + len(cache[p]) / FPS
    return out


real_ok = {}
for label, paths in sets.items():
    if not paths:
        print(f"  --   {label}: nessuno spezzone")
        continue
    seq = seq_of(paths)
    STRUCT.clear()
    evs, t, det = run(seq, fog="nebbia" in label, t0=0.0 if isinstance(seq[0], float) else _start(paths[0]))
    if STRUCT:
        print(f"       struttura sulle immagini normali: min {min(STRUCT):.2f}, 1° percentile "
              f"{np.percentile(STRUCT, 1):.2f}, mediana {np.median(STRUCT):.2f} (soglia {S.thresholds(SENS)['struttura']:.3f})")
    st = [det.last["struttura"]] if det.last else []
    nimg = sum(1 for x in seq if not isinstance(x, float))
    check(f"{label} ({nimg} immagini, {nimg / FPS:.0f} s): nessuno scatto", not evs,
          "; ".join(f"{e['fase']} {e['tipo']} a {e['t_rel']:.0f} s {e.get('misure', {}).get('struttura')}" for e in evs[:3]))
    real_ok[label] = (seq, det, t)
    if evs:
        print("       (spezzone delle %s)" % __import__("datetime").datetime.fromtimestamp(evs[0]["t_rel"]).strftime("%H:%M:%S"))

# giorno -> notte e notte -> giorno di colpo (spezzoni della stessa camera uniti)
for cam, day, a, b in (("Telecamera esterna 2", "21", (9, 12), (19, 24)), ("Telecamera esterna 1", "24", (10, 14), (18, 24))):
    pa, pb = clips(cam, day, a)[:4], clips(cam, day, b)[:4]
    if pa and pb:
        sa, sb = seq_of(pa, gaps=False), seq_of(pb, gaps=False)
        # la notte prima (riferimento notturno di 12 ore fa), poi il giorno, poi di colpo la notte e di nuovo il giorno
        _, t, det = run(sb)
        evs, t, det = run(sa + sb + sa, det, t + 12 * 3600)
        check(f"{cam}: giorno -> notte -> giorno di colpo (con la notte prima): nessuno scatto", not evs,
              "; ".join(f"{e['fase']} {e['tipo']} a {e['t_rel'] - t:.0f} s" for e in evs[:3]))
        evs, t, det = run(sa + sb + sa)
        print(f"  info {cam}: giorno -> notte di colpo SENZA riferimento notturno: "
              + ("; ".join(f"{e['fase']} {e['tipo']}" for e in evs[:2]) or "nessuno scatto"))

# attacchi SENZA colore (come nella realta': nero, grigio, bianco) di giorno, con il riferimento della notte prima in
# memoria: non devono passare per un cambio giorno -> notte
def gray(im):
    return np.repeat(im.mean(2, keepdims=True), 3, 2).astype(np.uint8)


for cam, day, a, b in (("Telecamera esterna 2", "21", (9, 12), (19, 24)), ("Telecamera esterna 1", "24", (10, 14), (18, 24))):
    pa, pb = clips(cam, day, a)[:4], clips(cam, day, b)[:4]
    if not (pa and pb):
        continue
    sa, sb = seq_of(pa, gaps=False), seq_of(pb, gaps=False)
    for name, fn, kind in (("copertura nera", lambda f: gray(cover(f)), "oscuramento"),
                           ("mano illuminata dall'IR", hand_ir, "oscuramento"),
                           ("spray grigio", lambda f: gray(spray(f)), "sfocatura"),
                           ("torcia bianca", lambda f: gray(glare(f)), "abbagliamento")):
        det = S.BlindingDetector("prova", SENS)
        _, t, det = run(sb, det)
        _, t, det = run(sa[:120], det, t + 12 * 3600)
        evs, t3, det = run([fn(f) for f in sa[120:150] or sa[-30:]], det, t)
        got = [e for e in evs if e["fase"] == "inizio"]
        check(f"{cam} di giorno con la notte in memoria + {name} (senza colore): scatta", bool(got),
              f"{got[0]['tipo']} dopo {got[0]['t_rel'] - t:.1f} s" if got else f"nessuno scatto {det.last}")
    # stessa cosa di notte con il giorno in memoria
    for name, fn in (("copertura nera", lambda f: gray(cover(f))), ("torcia bianca", lambda f: gray(glare(f)))):
        det = S.BlindingDetector("prova", SENS)
        _, t, det = run(sa, det)
        _, t, det = run(sb[:120], det, t + 6 * 3600)
        evs, _, det = run([fn(f) for f in sb[120:150] or sb[-30:]], det, t)
        got = [e for e in evs if e["fase"] == "inizio"]
        check(f"{cam} di notte con il giorno in memoria + {name}: scatta", bool(got),
              f"{got[0]['tipo']} dopo {got[0]['t_rel'] - t:.1f} s" if got else f"nessuno scatto {det.last}")

# attacchi simulati sopra i fotogrammi veri
delays = []
for label, (seq, _, _) in real_ok.items():
    seq = [x for x in seq if not isinstance(x, float)]
    for name, fn, kind in (("torcia", glare, "abbagliamento"), ("copertura", cover, "oscuramento"),
                           ("spray", spray, "sfocatura")):
        det = S.BlindingDetector("prova", SENS)
        _, t2, det = run(seq[:120], det, fog="nebbia" in label)
        att = [fn(f) for f in seq[120:150] or seq[-30:]]
        evs, t3, det = run(att, det, t2, fog="nebbia" in label)
        got = [e for e in evs if e["fase"] == "inizio"]
        if got:
            delays.append(got[0]["t_rel"] - t2)
        check(f"{label} + {name}: scatta", bool(got),
              (f"{got[0]['tipo']} dopo {got[0]['t_rel'] - t2:.1f} s" + ("" if got[0]["tipo"] == kind else " (tipo diverso)"))
              if got else f"nessuno scatto (ultime misure {det.last})")
if delays:
    print(f"  ritardo dello scatto: min {min(delays):.1f} s, mediana {np.median(delays):.1f} s, max {max(delays):.1f} s")

# --------------------------------------------------------------------------- 3) tempi
print("3) tempi")
src = next(iter(cache), None)
big = frames(src, w=1920, h=1080, limit=3)[0] if src else cv2.resize(synthetic_scene(1), (1920, 1080))
from PIL import Image  # noqa: E402
pil = Image.fromarray(big)
for _ in range(3):
    S.measure(pil)
n = 30
t0 = time.perf_counter()
for _ in range(n):
    S.measure(pil)
print(f"  misura (da PIL 1920x1080, ridotta a 480x270): {1000 * (time.perf_counter() - t0) / n:.1f} ms")
for i in (0.3, 0.5, 1.0):
    S.hlc(pil, i)
    t0 = time.perf_counter()
    for _ in range(n):
        S.hlc(pil, i)
    print(f"  hlc intensita' {i} a 1920x1080 (PIL -> PIL): {1000 * (time.perf_counter() - t0) / n:.1f} ms")
gl = Image.fromarray(glare(big))
S.hlc(gl, 0.5)
t0 = time.perf_counter()
for _ in range(n):
    S.hlc(gl, 0.5)
print(f"  hlc 0,5 a 1920x1080 su una torcia (maschera dei bagliori attiva): {1000 * (time.perf_counter() - t0) / n:.1f} ms")
out = np.asarray(S.hlc(gl, 0.5))
check("hlc: stessa misura e tipo", out.shape == big.shape and out.dtype == np.uint8)
check("hlc: meno pixel saturi su una torcia", (out >= 250).mean() < (glare(big) >= 250).mean(),
      f"{(glare(big) >= 250).mean():.3f} -> {(out >= 250).mean():.3f}")
f = S.ffmpeg_hlc_filter(0.5)
r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:d=1",
                    "-vf", f, "-frames:v", "1", "-f", "null", "-"], capture_output=True)
check("filtro ffmpeg accettato da ffmpeg", r.returncode == 0, f + " " + r.stderr.decode()[-200:])
print(f"  filtro ffmpeg (0,5): {f}")

print(f"\nRISULTATO: {'tutto OK' if not fails else str(len(fails)) + ' prove NON passate'}")
sys.exit(1 if fails else 0)
