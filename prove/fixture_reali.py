"""Scelta dei materiali delle prove dalle registrazioni VERE (sola lettura): le registrazioni ruotano dopo
`giorni_conservazione` e le telecamere cambiano nome, quindi le prove non possono indicare file fissi. Ogni scelta e'
fatta con criteri dichiarati e stampata («materiale: ...»). Nessuna scrittura nella cartella delle registrazioni ne'
in FORENSE: i fotogrammi si leggono con ffmpeg in memoria.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402

EVENT_RE = re.compile(r"^(?P<cam>.+)_(?P<day>\d{4}-\d\d-\d\d)_(?P<hh>\d\d-\d\d-\d\d)")


def say(*a):
    print("materiale:", *a, flush=True)


def skip(why: str):
    print(f"SALTATO: {why}", flush=True)


def real_cfg() -> dict:
    return json.loads(percorsi.config().read_text())


def rec_root(cfg: dict | None = None) -> Path:
    import os
    cfg = cfg if cfg is not None else real_cfg()
    d = cfg.get("cartella_registrazioni") or cfg.get("output_dir") or str(percorsi.registrazioni_predefinite())
    return Path(os.path.expanduser(str(d)))


def parse_event(stem: str) -> tuple[str, str, str]:
    """«<camera>_<AAAA-MM-GG>_<HH-MM-SS>[_PERSONA…]» -> (camera, giorno, ora)."""
    m = EVENT_RE.match(stem)
    if not m:
        raise ValueError(f"nome di evento non riconosciuto: {stem}")
    return m["cam"], m["day"], m["hh"]


def duration(video: Path) -> float:
    r = subprocess.run([percorsi.ffprobe(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                        str(video)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def size(video: Path) -> tuple[int, int]:
    r = subprocess.run([percorsi.ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height", "-of", "csv=p=0", str(video)], capture_output=True, text=True)
    w, h = (int(x) for x in r.stdout.strip().split(",")[:2])
    return w, h


def frame(video: Path, t: float = 1.0, w: int | None = None, h: int | None = None):
    """Un fotogramma (PIL RGB) all'istante t, alla grandezza w x h (None = nativa); None se non si legge."""
    from PIL import Image
    if w is None:
        w, h = size(video)
    r = subprocess.run([percorsi.ffmpeg(), "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", f"scale={w}:{h}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True)
    if len(r.stdout) < w * h * 3:
        return None
    return Image.frombuffer("RGB", (w, h), r.stdout[:w * h * 3]).copy()


def is_ir(img) -> bool:
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(int)
    return bool(np.abs(a[..., 0] - a[..., 1]).mean() < 3 and np.abs(a[..., 1] - a[..., 2]).mean() < 3)


def principal_names(cfg: dict) -> set[str]:
    return {c.get("nome") for c in cfg.get("telecamere") or [] if c.get("ruolo") == "principale"}


def event_clips(cfg: dict, pattern: str = "*.mp4", cams: set[str] | None = None) -> list[Path]:
    """Spezzoni degli eventi (mai quelli di DETTAGLIO), dal piu' recente."""
    root = rec_root(cfg)
    out = [p for p in root.glob(f"*/20*/*/*/EVENTS/{pattern}") if p.parent.name == "EVENTS"
           and (cams is None or p.parts[len(root.parts)] in cams)]
    return sorted(out, key=lambda p: parse_event(p.stem)[1:], reverse=True)


def clear_persons(cfg: dict) -> dict[str, dict]:
    """Eventi PERSONA «netti» dal registro della sorveglianza (sola lettura): conferma propria del VLM, solo voti
    «person» (almeno 2: niente animali fra i voti), punteggio massimo >= 0,75. evento -> riga «esito»."""
    import registro_eventi
    out = {}
    for r in registro_eventi.read(cfg, kinds=("esito",)):
        v = r.get("voti") or {}
        if (r.get("verdetto") == "PERSONA" and r.get("conferma") == "propria" and v.get("person", 0) >= 2
                and sum(v.values()) == v.get("person") and float(r.get("punteggio_max") or 0) >= 0.75):
            out[r["evento"]] = r
    return out


def persona_clip(cfg: dict, min_s: float = 20, max_s: float = 90, daylight: bool | None = None,
                 principal: bool = False, need_detail: bool = False, min_event_s: float = 0) -> Path | None:
    """Lo spezzone PERSONA piu' recente con durata fra min_s e max_s, con una persona «netta» secondo il registro
    (clear_persons: lo spezzone e' rigiocato da solo, senza l'eredita' della conferma dagli eventi vicini), e di giorno
    se chiesto; di una telecamera con ruolo «principale», se chiesto; con lo spezzone dell'obiettivo di dettaglio
    accanto, se chiesto."""
    cams = principal_names(cfg) if principal else None
    clear = clear_persons(cfg)
    for p in event_clips(cfg, "*_PERSONA.mp4", cams)[:200]:
        row = clear.get("_".join(parse_event(p.stem)))
        if row is None or float(row.get("durata_s") or 0) < min_event_s:
            continue
        if need_detail and not list((p.parent / "DETTAGLIO").glob(p.stem + "*.mp4")):
            continue
        d = duration(p)
        if not (min_s <= d <= max_s):
            continue
        if daylight is not None:
            im = frame(p, min(2.0, d / 2), 480, 270)
            if im is None or is_ir(im) == daylight:
                continue
        crit = [f"{min_s:.0f}-{max_s:.0f} s", "persona netta nel registro"] + (
            [f"persona vista per >= {min_event_s:.0f} s"] if min_event_s else []) + (["di giorno"] if daylight else []) + (
            ["obiettivo principale"] if principal else []) + (["con dettaglio"] if need_detail else [])
        say(f"spezzone PERSONA piu' recente ({', '.join(crit)}): {p} ({d:.1f} s)")
        return p
    return None


# --------------------------------------------------------------------------- veicoli
def in_daylight(cfg: dict, video: Path, margin_min: int = 30) -> bool:
    """Evento fra alba + 30 min e tramonto - 30 min (luce piena: all'alba i colori cambiano molto), per il giorno
    dell'evento e la localita' di casa (presenza.home / sun_times, come il servizio)."""
    import datetime as dt
    try:
        import presenza
        cam, day, hh = parse_event(video.stem)
        when = dt.datetime.strptime(f"{day} {hh}", "%Y-%m-%d %H-%M-%S")
        rise, sset = presenza.sun_times(when.date(), *presenza.home(cfg))
        rise, sset = (x.replace(tzinfo=None) if hasattr(x, "replace") else x for x in (rise, sset))
        m = dt.timedelta(minutes=margin_min)
        return rise + m <= when <= sset - m
    except Exception:
        return True          # orari del sole non calcolabili: decide solo l'infrarosso


def vehicle_frames(cfg: dict, det, w: int, h: int, max_clips: int = 90, per_cam: int = 30,
                   daylight: bool = True) -> list[dict]:
    """Un fotogramma (t = 1 s, dal video: le foto hanno i riquadri disegnati) per spezzone recente degli eventi e dei
    veicoli, con i veicoli trovati dal modello (D-FINE, soglia 0,4, tasselli 2x2). Solo di giorno se richiesto (a
    colori e in luce piena: in_daylight)."""
    import veicoli as V
    root = rec_root(cfg)
    by_cam: dict[str, list[Path]] = {}
    for p in list(root.glob("*/20*/*/*/EVENTS/*.mp4")) + list(root.glob("*/20*/*/*/VEICOLI/*.mp4")):
        if p.parent.name not in ("EVENTS", "VEICOLI"):
            continue
        try:
            cam, day, hh = parse_event(p.stem)
        except ValueError:
            continue
        by_cam.setdefault(cam, []).append(p)
    clips = []
    for cam, lst in by_cam.items():
        lst.sort(key=lambda p: parse_event(p.stem)[1:], reverse=True)
        veic = [p for p in lst if p.parent.name == "VEICOLI"]
        clips += veic + [p for p in lst if p.parent.name != "VEICOLI"][:per_cam]
    clips = clips[:max_clips]
    out = []
    for p in clips:
        im = frame(p, 1.0, w, h)
        if im is None or (daylight and (is_ir(im) or not in_daylight(cfg, p))):
            continue
        _, objs = det.persons(im, 0.4, (2, 2), 0.15, objects=True)
        vs = [(lab, s, tuple(float(v) for v in b)) for lab, s, b in V.merge_vehicles(objs, 0.4) if lab in V.LABELS]
        cam, day, hh = parse_event(p.stem)
        out.append({"video": p, "cam": cam, "day": day, "hh": hh, "img": im, "veicoli": vs})
    say(f"{len(out)} fotogrammi {'di giorno ' if daylight else ''}letti da {len(clips)} spezzoni, "
        f"{sum(len(f['veicoli']) for f in out)} veicoli trovati")
    return out


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def touches(a, b) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def inside(b, w: int, h: int, margin: int = 6) -> bool:
    """Riquadro intero, non tagliato dai bordi dell'immagine."""
    return b[0] > margin and b[1] > margin and b[2] < w - margin and b[3] < h - margin


def parked_same(frames: list[dict], min_n: int = 3, thr: float = 0.8) -> list[dict] | None:
    """Lo STESSO veicolo fermo visto in piu' spezzoni: stessa telecamera, riquadro quasi uguale (IoU >= thr) in
    spezzoni diversi (un'auto parcheggiata). Si sceglie il gruppo con piu' spezzoni e, a parita', con l'intervallo di
    tempo piu' lungo; solo veicoli interi (non tagliati dai bordi) e, fra i gruppi, quello rilevato con piu'
    sicurezza; ritorna i membri {frame, box, label, score} in ordine di tempo, o None. L'aspetto NON si usa per
    scegliere (e' cio' che le prove misurano)."""
    groups = []
    for f in sorted(frames, key=lambda f: (f["day"], f["hh"])):
        fw, fh = f["img"].size
        for lab, s, b in f["veicoli"]:
            if not inside(b, fw, fh):
                continue
            g = next((g for g in groups if g["cam"] == f["cam"] and iou(g["box"], b) >= thr
                      and all(m["frame"] is not f for m in g["m"])), None)
            if g is None:
                groups.append({"cam": f["cam"], "box": b, "m": []})
                g = groups[-1]
            g["m"].append({"frame": f, "box": b, "label": lab, "score": s})
    groups = [g for g in groups if len(g["m"]) >= min_n]
    if not groups:
        return None

    def span(g):
        ts = [(m["frame"]["day"], m["frame"]["hh"]) for m in g["m"]]
        return min(ts), max(ts)
    best = max(groups, key=lambda g: (round(sum(m["score"] for m in g["m"]) / len(g["m"]) * 20), len(g["m"]),
                                      span(g)))
    return best["m"]


def free_background(frames: list[dict], cam: str, box, exclude=None) -> dict | None:
    """Un fotogramma della stessa telecamera in cui nessun veicolo tocca `box` (posto libero), il piu' recente."""
    for f in sorted(frames, key=lambda f: (f["day"], f["hh"]), reverse=True):
        if f["cam"] == cam and f is not exclude and not any(touches(b, box) for _, _, b in f["veicoli"]):
            return f
    return None


def car_on_free_spot(frames: list[dict], det, w: int, h: int, min_w: int = 120, margin: int = 6):
    """Un'auto (ritaglio) e un fotogramma della stessa telecamera con quel posto libero, controllati incollando l'auto
    al suo posto: il modello deve ritrovarla (>= 0,55, IoU >= 0,5). Candidati dal piu' grande. Ritorna
    (auto_rec, box, sfondo_rec) o None."""
    cands = [(f, lab, s, b) for f in frames for lab, s, b in f["veicoli"]
             if lab == "car" and s >= 0.6 and b[2] - b[0] >= min_w and b[0] > margin and b[1] > margin
             and b[2] < w - margin and b[3] < h - margin]
    cands.sort(key=lambda c: (c[3][2] - c[3][0]) * (c[3][3] - c[3][1]), reverse=True)
    tried = []
    for f, lab, s, b in cands:
        if any(c == f["cam"] and iou(t, b) >= 0.8 for c, t in tried):
            continue                       # stesso veicolo fermo gia' provato
        tried.append((f["cam"], b))
        if len(tried) > 12:
            break
        bg = free_background(frames, f["cam"], b, exclude=f)
        if bg is None:
            continue
        box = tuple(int(v) for v in b)
        im = bg["img"].copy()
        im.paste(f["img"].crop(box), box[:2])
        _, objs = det.persons(im, 0.4, (2, 2), 0.15, objects=True)
        if any(o[0] == "car" and o[1] >= 0.55 and iou(o[2], box) >= 0.5 for o in objs):
            say(f"auto {s:.2f} {box} da {f['video'].name}; sfondo con il posto libero: {bg['video'].name}")
            return f, box, bg
    return None
