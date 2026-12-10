"""Ingrandimento di un'area di una foto o di un fotogramma di un filmato, per l'assistente (5/12, richiesta dell'autore).

Due modi (li sceglie l'assistente caso per caso):
  - «fedele» (di serie): NON inventa niente. Da un filmato combina piu' fotogrammi vicini all'istante (allineati sulla
    zona con OpenCV ECC e mediati: meno rumore e compressione, con informazione vera); da una foto ingrandisce con
    lanczos e un po' di nitidezza.
  - «ia»: Real-ESRGAN x4plus (xinntao, BSD-3; pesi in <modelli>/ingrandimento/RealESRGAN_x4plus.pth, SHA-256
    4fa0d389…). Toglie sgranatura e compressione ma RICOSTRUISCE dettagli che possono non esserci: l'immagine porta la
    scritta «ricostruita dall'IA» e non va usata per riconoscere volti o leggere targhe.

Ingresso (JSON su stdin): {percorso? (foto o filmato), secondo?, id? (R-...: filmato all'istante della figura, o foto),
zona? [x0,y0,x1,y1] in frazioni dell'immagine intera (predefinita: la figura della rilevazione con margine),
modo: fedele|ia, fattore: 2..4, fotogrammi: 3..15}. Uscita: {"immagine": file, "nota": testo, ...}.
  python ingrandisci.py < richiesta.json
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402

PESI = "ingrandimento/RealESRGAN_x4plus.pth"
LATO_MAX_INGRESSO_IA = 400      # lato massimo dell'area data al modello (x4 -> 1600 px)
VIDEO = (".mp4", ".ts", ".mov", ".mkv")


def tmp_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "sentiavms-elementi"     # stessa cartella degli altri ritagli (server_mcp._safe_tmp)
    d.mkdir(exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


# --------------------------------------------------------------------------- Real-ESRGAN (RRDBNet, come basicsr)
def _rrdbnet():
    import torch
    from torch import nn
    import torch.nn.functional as F

    class RDB(nn.Module):
        def __init__(self, nf=64, gc=32):
            super().__init__()
            self.conv1 = nn.Conv2d(nf, gc, 3, 1, 1)
            self.conv2 = nn.Conv2d(nf + gc, gc, 3, 1, 1)
            self.conv3 = nn.Conv2d(nf + 2 * gc, gc, 3, 1, 1)
            self.conv4 = nn.Conv2d(nf + 3 * gc, gc, 3, 1, 1)
            self.conv5 = nn.Conv2d(nf + 4 * gc, nf, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, True)

        def forward(self, x):
            x1 = self.lrelu(self.conv1(x))
            x2 = self.lrelu(self.conv2(torch.cat((x, x1), 1)))
            x3 = self.lrelu(self.conv3(torch.cat((x, x1, x2), 1)))
            x4 = self.lrelu(self.conv4(torch.cat((x, x1, x2, x3), 1)))
            x5 = self.conv5(torch.cat((x, x1, x2, x3, x4), 1))
            return x5 * 0.2 + x

    class RRDB(nn.Module):
        def __init__(self, nf=64, gc=32):
            super().__init__()
            self.rdb1, self.rdb2, self.rdb3 = RDB(nf, gc), RDB(nf, gc), RDB(nf, gc)

        def forward(self, x):
            return self.rdb3(self.rdb2(self.rdb1(x))) * 0.2 + x

    class RRDBNet(nn.Module):
        def __init__(self, nf=64, nb=23, gc=32):
            super().__init__()
            self.conv_first = nn.Conv2d(3, nf, 3, 1, 1)
            self.body = nn.Sequential(*[RRDB(nf, gc) for _ in range(nb)])
            self.conv_body = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_up1 = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_up2 = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_hr = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_last = nn.Conv2d(nf, 3, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, True)

        def forward(self, x):
            feat = self.conv_first(x)
            feat = feat + self.conv_body(self.body(feat))
            feat = self.lrelu(self.conv_up1(F.interpolate(feat, scale_factor=2, mode="nearest")))
            feat = self.lrelu(self.conv_up2(F.interpolate(feat, scale_factor=2, mode="nearest")))
            return self.conv_last(self.lrelu(self.conv_hr(feat)))

    return RRDBNet


def ai_upscale(img):
    """Immagine PIL RGB -> x4 con Real-ESRGAN (GPU del Mac se c'e')."""
    import numpy as np
    import torch
    from PIL import Image
    w = percorsi.modelli() / PESI
    if not w.exists():
        raise RuntimeError("il modello dell'ingrandimento con IA non è installato")
    if max(img.size) > LATO_MAX_INGRESSO_IA:
        img = img.copy()
        img.thumbnail((LATO_MAX_INGRESSO_IA, LATO_MAX_INGRESSO_IA), Image.LANCZOS)
    net = _rrdbnet()()
    sd = torch.load(str(w), map_location="cpu", weights_only=True)
    sd = sd.get("params_ema") or sd.get("params") or sd
    net.load_state_dict(sd, strict=True)
    net.eval()
    dev = "mps" if torch.backends.mps.is_available() else "cpu"
    net = net.to(dev)
    x = torch.from_numpy(np.asarray(img, dtype=np.float32) / 255.0).permute(2, 0, 1)[None].to(dev)
    with torch.no_grad():
        y = net(x).clamp(0, 1)[0].permute(1, 2, 0).cpu().numpy()
    return Image.fromarray((y * 255.0 + 0.5).astype(np.uint8))


# --------------------------------------------------------------------------- fedele
def _frames(video: str, t: float, n: int, zone, fps_hint=None):
    """n fotogrammi nativi consecutivi intorno a t, ritagliati sulla zona (frazioni)."""
    import numpy as np
    from PIL import Image
    x0, y0, x1, y1 = zone
    vf = f"crop=iw*{x1 - x0:.5f}:ih*{y1 - y0:.5f}:iw*{x0:.5f}:ih*{y0:.5f}"
    span = n / float(fps_hint or 15)
    start = max(0.0, t - span / 2)
    out = subprocess.run([percorsi.ffmpeg(), "-v", "error", "-ss", f"{start:.3f}", "-i", video, "-frames:v", str(n),
                          "-vf", vf, "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=60).stdout
    frames = []
    sig = b"\x89PNG\r\n\x1a\n"
    parts = out.split(sig)
    import io
    for p in parts[1:]:
        try:
            frames.append(np.asarray(Image.open(io.BytesIO(sig + p)).convert("RGB")))
        except Exception:
            continue
    return frames


def _stack(frames):
    """Allinea i fotogrammi a quello centrale (ECC euclidea) e li media; scarta quelli che non si allineano (la figura
    si e' mossa troppo). -> (immagine numpy, usati)."""
    import cv2
    import numpy as np
    ref = frames[len(frames) // 2]
    g_ref = cv2.cvtColor(ref, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    acc, used = [ref.astype(np.float32)], 1
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5)
    for k, f in enumerate(frames):
        if k == len(frames) // 2:
            continue
        g = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
        warp = np.eye(2, 3, dtype=np.float32)
        try:
            cc, warp = cv2.findTransformECC(g_ref, g, warp, cv2.MOTION_EUCLIDEAN, crit, None, 5)
        except cv2.error:
            continue
        if cc < 0.92:
            continue
        al = cv2.warpAffine(f, warp, (ref.shape[1], ref.shape[0]), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                            borderMode=cv2.BORDER_REFLECT)
        acc.append(al.astype(np.float32))
        used += 1
    if used < 3:
        return ref, used
    # media solo dei campioni COERENTI con il fotogramma scelto, pixel per pixel: lo sfondo fermo si ripulisce, cio'
    # che si muove (la figura!) resta quello dell'istante scelto (una mediana l'avrebbe cancellato)
    r = acc[0]
    total, count = r.copy(), np.ones(r.shape[:2], np.float32)
    for al in acc[1:]:
        ok = (np.abs(al - r).max(axis=2) < 18).astype(np.float32)
        total += al * ok[..., None]
        count += ok
    return (total / count[..., None]).clip(0, 255).astype(np.uint8), used


def _faithful_resize(img, factor: float):
    import cv2
    import numpy as np
    from PIL import Image
    a = np.asarray(img)
    a = cv2.resize(a, (int(a.shape[1] * factor), int(a.shape[0] * factor)), interpolation=cv2.INTER_LANCZOS4)
    blur = cv2.GaussianBlur(a, (0, 0), 1.2)
    a = cv2.addWeighted(a, 1.4, blur, -0.4, 0)          # nitidezza leggera (non crea dettagli)
    return Image.fromarray(a)


def _stamp(img, text: str):
    from PIL import ImageDraw, ImageFont
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", max(14, img.width // 40))
    except OSError:
        f = ImageFont.load_default()
    tw = d.textlength(text, font=f)
    h = max(20, img.width // 28)
    d.rectangle((0, img.height - h - 6, tw + 16, img.height), fill=(180, 20, 20))
    d.text((8, img.height - h - 3), text, fill=(255, 255, 255), font=f)
    return img


def _source(cfg, q: dict):
    """(foto o None, filmato o None, secondo, zona) dalla richiesta."""
    zone = q.get("zona")
    if q.get("id"):
        import elementi
        c = elementi.connect(cfg)
        r = c.execute("SELECT * FROM rilevazioni WHERE id=?", (q["id"],)).fetchone()
        if r is None:
            raise ValueError(f"rilevazione {q['id']} inesistente")
        v = elementi._det_view(c, r)
        b = v.get("riquadro")
        if not zone and b:
            w, h = b[2] - b[0], b[3] - b[1]
            m = max(w, h) * 0.6
            zone = [b[0] - m, b[1] - m, b[2] + m, b[3] + m]
        if v.get("video") and Path(v["video"]).exists() and v.get("secondo") is not None and not v.get("solo_miniatura"):
            return None, v["video"], float(q["secondo"]) if q.get("secondo") is not None else float(v["secondo"]), zone
        if v.get("foto") and Path(v["foto"]).exists():
            return v["foto"], None, None, (zone if v.get("riquadro_su_foto") or not v.get("solo_miniatura") else None)
        raise ValueError("questa rilevazione non ha piu' ne' foto ne' filmato")
    p = q.get("percorso")
    if not p:
        raise ValueError("serve «percorso» (foto o filmato) o «id» (R-...)")
    if str(p).lower().endswith(VIDEO):
        return None, p, float(q.get("secondo") or 0), zone
    return p, None, None, zone


def run(cfg, q: dict) -> dict:
    from PIL import Image
    mode = q.get("modo") or "fedele"
    factor = max(1.5, min(float(q.get("fattore") or 3), 4.0))
    photo, video, sec, zone = _source(cfg, q)
    zone = zone or [0, 0, 1, 1]
    x0, y0, x1, y1 = [float(v) for v in zone]
    x0, y0, x1, y1 = max(0.0, min(x0, x1)), max(0.0, min(y0, y1)), min(1.0, max(x0, x1)), min(1.0, max(y0, y1))
    if x1 - x0 < 0.01 or y1 - y0 < 0.01:
        raise ValueError("zona troppo piccola: almeno l'1% dell'immagine per lato")
    info = {"modo": mode, "zona": [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]}
    if video:
        n = max(3, min(int(q.get("fotogrammi") or 9), 15))
        frames = _frames(video, sec, n, (x0, y0, x1, y1))
        if not frames:
            raise ValueError("fotogrammi non estratti dal filmato")
        base_arr, used = _stack(frames)
        base = Image.fromarray(base_arr)
        info.update(fonte=f"{Path(video).name} a {sec:.1f} s", fotogrammi_combinati=used, fotogrammi_letti=len(frames))
        if used < 3:
            info["nota_fotogrammi"] = "la scena cambiava troppo fra i fotogrammi: usato solo quello dell'istante"
    else:
        im = Image.open(photo).convert("RGB")
        base = im.crop((int(x0 * im.width), int(y0 * im.height), int(x1 * im.width), int(y1 * im.height)))
        info.update(fonte=Path(photo).name)
    info["area_originale_px"] = list(base.size)
    if mode == "ia":
        out = ai_upscale(base)
        out = _stamp(out, t("Ricostruita dall'IA: dettagli possibili inventati"))    # scritta sull'immagine
        info["nota"] = ("Ingrandimento con IA: toglie sgranatura e compressione ma RICOSTRUISCE dettagli che possono "
                        "non esserci. Utile per capire forma e tipo (persona, animale, oggetto); NON usarlo per "
                        "riconoscere un volto, leggere una targa o identificare qualcuno.")
    else:
        factor = max(1.0, min(factor, 1600 / max(base.size)))      # oltre ~1600 px non serve (e si rimpicciolisce)
        out = _faithful_resize(base, factor)
        info["nota"] = ("Ingrandimento fedele: nessun dettaglio inventato"
                        + (f"; {info.get('fotogrammi_combinati')} fotogrammi combinati" if video else "")
                        + (". Area piccola: oltre i pixel originali non c'e' informazione." if max(base.size) < 80 else "."))
    f = tmp_dir() / f"ingr_{hashlib.sha1(json.dumps([q, info['zona']], sort_keys=True).encode()).hexdigest()[:16]}.jpg"
    out.save(f, quality=92)
    info["immagine"] = str(f)
    info["dimensione"] = list(out.size)
    return info


if __name__ == "__main__":
    try:
        cfg = json.loads(percorsi.config().read_text())
        req = json.loads(sys.stdin.read() or "{}")
        print(json.dumps(run(cfg, req), ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"errore": str(e)}, ensure_ascii=False))
