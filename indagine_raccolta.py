"""Indagine — raccolta nel servizio (docs/INDAGINE.md §5, §6.2, §6.3; tappa B di docs/INDAGINE_SVILUPPO.md).

Per ogni telecamera inclusa, dentro events.watch_camera, con gli STESSI rilevamenti del modello (nessun calcolo in piu'
sulla scheda grafica; il modello e' chiamato alla soglia di raccolta, 0,30, e la sorveglianza filtra poi alla sua):
  - tracce delle figure (riquadri a soglia di raccolta, gia' senza sfocati e sotto l'altezza minima), unite fra
    fotogrammi per sovrapposizione / vicinanza, pause fino a 4 s;
  - una traccia diventa PRESENZA (§5.3) se visibile >= 8 s, con punteggio massimo >= 0,40 o in >= 10 secondi distinti,
    e con il punto d'appoggio fuori dalle aree escluse in >= 2 secondi distinti. Le altre tracce restano in memoria e
    non lasciano file;
  - PROVE ALLA NASCITA (§5.5): spezzone solo video (audio mai scritto) per telecamera e periodo continuo, dalla memoria
    di 3 minuti da 5 s prima della prima presenza (max 600 s, poi uno nuovo collegato); per presenza 3-5 ritagli,
    l'immagine intera con il riquadro e il registro dei rilevamenti per fotogramma; impronta SHA-256 di ogni file nel
    registro dell'indagine (natura «registrato»); misure della presenza (natura «misurato»): tempi, percorso del punto
    d'appoggio (punto [t, appoggio in frazioni dell'IMMAGINE, vista, punteggio, altezza, appoggio nella vista di
    riferimento o None]; nei punti vecchi a 5 campi [1] era nella vista di riferimento quando riconosciuta), secondi
    distinti, punteggi, traccia ferma, buio, infrarosso, nebbia, livello di dettaglio, evento della sorveglianza
    collegato;
  - VISTA (§6.3): ogni 15 s la media di 2 s si confronta con i riferimenti delle inquadrature della telecamera
    (zone.match); riga «vista» a ogni cambio; vista presunta al massimo 2 ore senza evidenze di movimento;
  - COPERTURA (§6.2): una riga per telecamera e quarto d'ora (secondi analizzati, immagini al secondo, secondi con vista
    riconosciuta / presunta / non riconosciuta, luminanza, contrasto, buio, nebbia, solo indagine); righe «buco» e
    «ripresa» quando lo stream cade o riprende (l'accecamento lo decide il motore).
Mai eccezioni verso la sorveglianza: ogni errore finisce nel registro del servizio.
"""
import datetime as dt
import json
import logging
import math
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

import indagine as I

log = logging.getLogger("sentiavms")

VIEW_CHECK_S = 15.0
VIEW_PRESUMED_MAX_S = 7200.0
CLIP_MAX_S = 600.0
CLIP_TAIL_S = 15.0           # lo spezzone si chiude 15 s dopo l'ultima traccia
NATIVE_H = 1616              # altezza dello stream principale delle esterne (livello di dettaglio)


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


class Track:
    _n = 0

    def __init__(self, t, wall, box, score):
        Track._n += 1
        self.n = Track._n
        self.t0 = self.t_last = t
        self.wall0 = wall
        self.dets: list[tuple] = []          # (t, box, score, foot_img, view_id|None, foot_ref|None)
        self.secs: set[int] = set()
        self.place_secs: set[int] = set()    # secondi con il punto d'appoggio fuori dalle aree escluse
        self.max_score = 0.0
        self.presence = False
        self.pid = None
        self.crops: list[tuple] = []         # (qualita', t, ritaglio PIL)
        self.best = None                     # (qualita', t, immagine PIL, riquadro)
        self.box = box

    def add(self, t, wall, box, score, foot, view, img, excluded: bool, foot_ref=None):
        self.box, self.t_last = box, t
        self.max_score = max(self.max_score, score)
        sec = int(wall.timestamp())
        self.secs.add(sec)
        if not excluded:
            self.place_secs.add(sec)
        self.dets.append((round(t - self.t0, 2), [round(float(v), 1) for v in box], round(score, 3), foot, view, foot_ref))
        h = box[3] - box[1]
        q = score * h
        if self.best is None or q > self.best[0]:
            self.best = (q, t, img, box)
        # ritagli: uno ogni ~2 s, si tengono i 5 migliori ben distribuiti
        if not self.crops or t - self.crops[-1][1] >= 2.0:
            pad = 0.15
            w = box[2] - box[0]
            c = img.crop((max(0, box[0] - w * pad), max(0, box[1] - h * pad * 0.5),
                          min(img.width, box[2] + w * pad), min(img.height, box[3] + h * pad * 0.5)))
            self.crops.append((q, t, c))
            if len(self.crops) > 12:
                self.crops.pop(min(range(1, len(self.crops) - 1), key=lambda i: self.crops[i][0]))

    def qualifies(self, s: dict) -> bool:
        dur = self.t_last - self.t0
        evid = self.max_score >= float(s["presenza_punteggio"]) or len(self.secs) >= int(s["presenza_secondi_distinti"])
        return dur >= float(s["presenza_secondi"]) and evid and len(self.place_secs) >= 2

    def fog_held(self, s: dict) -> bool:
        """Con la nebbia all'infrarosso (30/11) serve un punteggio piu' alto: le macchie di nebbia arrivano a ~0,5."""
        return self.max_score < float(s["nebbia_punteggio_minimo"])

    def static(self, W: float) -> bool:
        """Traccia ferma (§5.4): centro entro il 2% della larghezza e altezza quasi costante per tutta la durata."""
        if len(self.dets) < 3:
            return False
        cx = [(d[1][0] + d[1][2]) / 2 for d in self.dets]
        cy = [(d[1][1] + d[1][3]) / 2 for d in self.dets]
        hs = [d[1][3] - d[1][1] for d in self.dets]
        return (max(cx) - min(cx) <= 0.02 * W and max(cy) - min(cy) <= 0.02 * W
                and max(hs) <= 1.25 * max(1.0, min(hs)))


class EvidenceClip:
    """Spezzone dell'indagine: solo video, copiato senza ricompressione."""

    def __init__(self, cfg, cam: str, wall_start: dt.datetime, head: bytes, prev: str | None):
        self.cfg, self.cam = cfg, cam
        self.id = f"S-{wall_start:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
        self.dir = I.ensure_dir(I.root(cfg) / "prove" / f"{wall_start:%Y-%m-%d}" / cam)
        self.ts = self.dir / f".{self.id}.ts"
        self.fh = open(self.ts, "wb")
        self.fh.write(head)
        self.wall_start = wall_start
        self.prev = prev
        self.presenze: list[str] = []

    def write(self, data: bytes):
        self.fh.write(data)

    def close(self, ffmpeg: str):
        self.fh.close()
        out = self.dir / f"{self.id}.mp4"
        utc = self.wall_start.astimezone(dt.timezone.utc)
        r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(self.ts), "-map", "0:v:0",
                            "-an", "-c:v", "copy", "-tag:v", "hvc1", "-metadata", f"creation_time={utc:%Y-%m-%dT%H:%M:%S.%f}Z",
                            "-movflags", "+faststart", str(out)], capture_output=True, timeout=180)
        if r.returncode != 0 or not out.exists():
            r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(self.ts), "-map", "0:v:0",
                                "-an", "-c:v", "copy", "-metadata", f"creation_time={utc:%Y-%m-%dT%H:%M:%S.%f}Z",
                                "-movflags", "+faststart", str(out)], capture_output=True, timeout=180)
        if r.returncode == 0 and out.exists() and out.stat().st_size > 0:
            self.ts.unlink(missing_ok=True)
            os.chmod(out, 0o600)
            path = out
        else:
            path = self.ts.with_name(self.id + ".ts")
            self.ts.replace(path)
            os.chmod(path, 0o600)
        I.log_row(self.cfg, "registrato", "prova", {
            "prova": self.id, "genere": "spezzone", "originale": True, "camera": self.cam,
            "file": str(path.relative_to(I.root(self.cfg))), "impronta": I.sha_file(path),
            "inizio": self.wall_start.isoformat(timespec="milliseconds"), "precedente": self.prev,
            "presenze": self.presenze, "nota": "video copiato senza ricompressione; audio non conservato"})
        return path


class Collector:
    def __init__(self, cfg: dict, cam: dict, name: str, ffmpeg: str, W: int, H: int, now_fn):
        self.cfg, self.cam, self.name, self.ffmpeg, self.W, self.H, self.now_fn = cfg, cam, name, ffmpeg, W, H, now_fn
        self.s = I.settings(cfg)
        self.solo = False                # «solo indagine» tolta il 25/11 (chiave tenuta nelle righe)
        self.tracks: list[Track] = []
        self.clip: EvidenceClip | None = None
        self.clip_t0 = 0.0
        self.last_track_t = 0.0
        self.io = None
        self._gap_open = False           # «buco» scritto, «ripresa» non ancora (arriva col primo fotogramma)
        self.surv_event = lambda: None
        # viste
        self._places_mtime = None
        self.views: list[dict] = []
        self.view = None                 # vista riconosciuta (dict) o None
        self.Minv = None
        self.view_state = "luoghi da disegnare"
        self.t_view_ok = None
        self.last_inliers = 0
        self.t_view_next = 0.0
        self.frames: list = []
        self.t_frame = 0.0
        self.last_ir = None
        # nebbia all'infrarosso per le presenze (30/11): contrasto medio dell'ultimo minuto circa
        self.con_avg = None
        self._con_src = None
        self.fog = False
        self.fog_held = 0                # tracce non diventate presenze per la nebbia (log ogni 10 min)
        self.t_fog_log = time.monotonic()
        # copertura
        self.q_key = None
        self.q = None
        self._load_views(force=True)

    # ------------------------------------------------------------------ viste e luoghi
    def _load_views(self, force=False):
        try:
            p = I.places_file(self.cfg)
            m = p.stat().st_mtime if p.exists() else None
            if not force and m == self._places_mtime:
                return
            self._places_mtime = m
            import zone
            out = []
            for v in I.load_places(self.cfg).get("inquadrature", []):
                if v.get("camera") != self.name:
                    continue
                refs = [r for r in (zone.from_b64(x) for x in v.get("riferimenti") or []) if r is not None]
                out.append({**v, "_refs": refs})
            self.views = out
            if not out:
                self.view, self.Minv, self.view_state = None, None, "luoghi da disegnare"
        except Exception as e:
            log.warning("[%s] indagine: inquadrature non lette: %s", self.name, e)

    def _check_view(self, img, now: float, ir: bool):
        if not self.views:
            return
        if self.frames and now - self.t_frame > 2.0:
            self.frames = []             # pausa dell'analisi: niente media con fotogrammi vecchi
        if now >= self.t_view_next - 2.5 and now - self.t_frame >= 0.18 and len(self.frames) < 10:
            self.t_frame = now
            try:
                import zone
                self.frames.append(zone.from_pil(img))
            except Exception:
                pass
        if now < self.t_view_next or (len(self.frames) < 10 and now < self.t_view_next + 5):
            return
        self.t_view_next = now + VIEW_CHECK_S
        self._load_views()
        frames, self.frames = self.frames, []
        try:
            import numpy as np
            import zone
            cur = np.mean(np.stack(frames), axis=0).astype(np.uint8) if frames else zone.from_pil(img)
            best, bm = None, None
            for v in self.views:
                for r in v["_refs"]:
                    m = zone.match(r, cur)
                    if m and m["ok"] and (bm is None or m["concordi"] > bm["concordi"]):
                        best, bm = v, m
        except Exception as e:
            log.warning("[%s] indagine: vista non controllata: %s", self.name, e)
            return
        prev_state, prev_view = self.view_state, (self.view or {}).get("id")
        if best is not None:
            import numpy as np
            self.view, self.Minv, self.t_view_ok = best, np.linalg.inv(bm["M"]), now
            self.view_state = "riconosciuta" if I.view_ready(best) else "luoghi da disegnare"
            moved_evidence = prev_view is not None and prev_view != best.get("id")
            self.last_inliers = bm["concordi"]
        else:
            # evidenza di movimento: crollo dei punti in comune (da 100 o piu') senza cambio giorno/infrarosso
            evidence = self.last_inliers >= 100 and self.last_ir == ir
            if evidence or self.t_view_ok is None or now - self.t_view_ok > VIEW_PRESUMED_MAX_S:
                self.view, self.Minv, self.view_state = None, None, "vista non riconosciuta"
            else:
                self.view_state = "vista presunta"
            moved_evidence = evidence
            self.last_inliers = 0
        self.last_ir = ir
        new_view = (self.view or {}).get("id")
        if self.view_state != prev_state or new_view != prev_view:
            I.log_row(self.cfg, "misurato", "vista", {
                "camera": self.name, "stato": self.view_state, "inquadratura": new_view,
                "trasformazione": [[round(float(x), 6) for x in row] for row in bm["M"]] if best is not None else None,
                "punti_in_comune": bm["concordi"] if best is not None else 0, "evidenza_movimento": bool(moved_evidence)})
            log.info("[%s] indagine: %s%s", self.name, self.view_state,
                     f" («{(self.view or {}).get('nome')}»)" if self.view else "")

    def foot(self, box):
        """Punto d'appoggio: centro del lato basso, in frazioni della vista di riferimento (None se non riconosciuta)."""
        fx, fy = (box[0] + box[2]) / 2 / self.W, box[3] / self.H
        if self.Minv is None:
            return None, (round(fx, 4), round(fy, 4))
        import zone
        M = self.Minv
        px, py = fx * zone.WORK_W, fy * zone.WORK_H
        w = M[2, 0] * px + M[2, 1] * py + M[2, 2]
        rx = (M[0, 0] * px + M[0, 1] * py + M[0, 2]) / w / zone.WORK_W
        ry = (M[1, 0] * px + M[1, 1] * py + M[1, 2]) / w / zone.WORK_H
        return (round(rx, 4), round(ry, 4)), (round(fx, 4), round(fy, 4))

    def _excluded(self, ref) -> bool:
        if ref is None or self.view is None:
            return False                # vista non riconosciuta: le esclusioni si applicano a ritroso
        loc = I.locate(self.view, *ref)
        return "escluso" in loc["attributi"]

    # ------------------------------------------------------------------ collegamento allo stream
    def reset(self, io):
        """Nuovo collegamento allo stream (dopo un buco): le tracce ripartono. La «ripresa» si scrive al primo
        fotogramma (update), non al tentativo di collegamento."""
        self.io = io
        self.tracks = []

    def interrupt(self, reason: str):
        """Lo stream e' caduto o il servizio si ferma: chiude tracce e spezzone, segna il buco (uno solo per
        interruzione: i tentativi falliti senza fotogrammi non ne aggiungono altri)."""
        for tr in list(self.tracks):
            self._end_track(tr)
        self.tracks = []
        self._close_clip()
        self._flush_quarter()
        if not self._gap_open:
            I.log_row(self.cfg, "registrato", "buco", {"camera": self.name, "motivo": reason})
            self._gap_open = True
        self._gap_t = time.monotonic()
        self.io = None

    # ------------------------------------------------------------------ ogni fotogramma
    def update(self, t: float, img, persons, extra: dict):
        """persons: [(punteggio, riquadro)] alla soglia di raccolta (senza sfocati e sotto l'altezza minima).
        extra: {"ir", "nebbia", "luminanza", "contrasto"}."""
        if self._gap_open:               # primo fotogramma dopo un buco
            self._gap_open = False
            I.log_row(self.cfg, "registrato", "ripresa", {"camera": self.name})
        wall = self.now_fn() - dt.timedelta(seconds=time.monotonic() - t)
        self._check_view(img, time.monotonic(), bool(extra.get("ir")))
        self._quarter(wall, extra)
        self._fog_state(extra)
        # abbinamento alle tracce
        free = list(range(len(persons)))
        for tr in sorted(self.tracks, key=lambda x: -x.t_last):
            best, bs = None, 0.0
            for i in free:
                s, b = persons[i]
                ov = _iou(tr.box, b)
                bw = max(tr.box[2] - tr.box[0], b[2] - b[0])
                near = math.hypot((tr.box[0] + tr.box[2] - b[0] - b[2]) / 2, (tr.box[3] - b[3])) < 0.8 * bw
                sc = ov + (0.3 if near else 0.0)
                if (ov >= 0.15 or near) and sc > bs:
                    best, bs = i, sc
            if best is not None:
                s, b = persons[best]
                ref, img_f = self.foot(b)
                tr.add(t, wall, b, s, img_f, (self.view or {}).get("id") if ref else None, img, self._excluded(ref), ref)
                free.remove(best)
        for i in free:
            s, b = persons[i]
            tr = Track(t, wall, b, s)
            ref, img_f = self.foot(b)
            tr.add(t, wall, b, s, img_f, (self.view or {}).get("id") if ref else None, img, self._excluded(ref), ref)
            self.tracks.append(tr)
        # presenze, fine delle tracce
        pause = float(self.s["presenza_pausa_secondi"])
        for tr in list(self.tracks):
            if not tr.presence and tr.qualifies(self.s):
                if self.fog and tr.fog_held(self.s):
                    tr.held_by_fog = True        # puo' ancora diventarlo se il punteggio sale
                else:
                    tr.nebbia = self.fog
                    self._become_presence(tr, wall)
            if t - tr.t_last > pause:
                self.tracks.remove(tr)
                if not tr.presence and getattr(tr, "held_by_fog", False):
                    self.fog_held += 1
                self._end_track(tr)
        if time.monotonic() - self.t_fog_log >= 600:
            if self.fog_held:
                log.info("[%s] indagine: %d tracce non diventate presenze per la nebbia (contrasto %.3f)", self.name,
                         self.fog_held, self.con_avg or 0.0)
            self.fog_held, self.t_fog_log = 0, time.monotonic()
        if self.tracks:
            self.last_track_t = t
        # spezzone
        if self.clip is not None:
            if t - self.clip_t0 > CLIP_MAX_S:
                prev = self.clip.id
                self._close_clip()
                if any(tr.presence for tr in self.tracks):
                    self._open_clip(t - 1.0, wall, prev)
                    if self.clip is not None:    # le presenze ancora in corso continuano in questo spezzone
                        self.clip.presenze.extend(tr.pid for tr in self.tracks if tr.presence)
            elif not self.tracks and t - self.last_track_t > CLIP_TAIL_S:
                self._close_clip()

    def _fog_state(self, extra: dict):
        """Nebbia all'infrarosso per le presenze: filtro nebbia acceso, o contrasto medio sotto la soglia (30/11)."""
        c = extra.get("contrasto")
        now = time.monotonic()
        if c is not None:                                # media mobile di circa un minuto
            if self.con_avg is None:
                self.con_avg = float(c)
            else:
                a = min(1.0, max(0.0, now - (self._con_src or now)) / 60.0)
                self.con_avg += (float(c) - self.con_avg) * a
            self._con_src = now
        low = self.con_avg is not None and self.con_avg < float(self.s["nebbia_contrasto_infrarosso"])
        self.fog = bool(extra.get("ir")) and (bool(extra.get("nebbia")) or low)

    # ------------------------------------------------------------------ presenze
    def _open_clip(self, t_from: float, wall_ref: dt.datetime, prev=None):
        if self.io is None:
            return
        if I.collection_suspended(self.cfg):       # spazio sotto la riserva: niente spezzoni nuovi (recorder.cleanup)
            return
        try:
            def make(head, t_head):
                w0 = self.now_fn() - dt.timedelta(seconds=time.monotonic() - t_head)   # ora del primo fotogramma
                return EvidenceClip(self.cfg, self.name, w0, head, prev)
            self.clip = self.io.start(t_from, make)
            self.clip_t0 = time.monotonic()
        except Exception as e:
            log.warning("[%s] indagine: spezzone non aperto: %s", self.name, e)
            self.clip = None

    def _close_clip(self):
        clip, self.clip = self.clip, None
        if clip is None:
            return
        if self.io is not None:
            self.io.detach()
        # non daemon: all'arresto del servizio l'interprete aspetta la chiusura dello spezzone (remux e riga «prova»)
        threading.Thread(target=self._finish_clip, args=(clip,), daemon=False, name=f"indagine-spezzone-{self.name}").start()

    def _finish_clip(self, clip):
        try:
            clip.close(self.ffmpeg)
        except Exception as e:
            log.warning("[%s] indagine: spezzone non chiuso: %s", self.name, e)

    def _become_presence(self, tr: Track, wall: dt.datetime):
        tr.presence = True
        tr.pid = f"PRES-{tr.wall0:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:5]}"
        if self.clip is None:
            self._open_clip(tr.t0 - 5.0, wall)
        if self.clip is not None:
            self.clip.presenze.append(tr.pid)
            tr.clip_id, tr.clip_wall = self.clip.id, self.clip.wall_start
        tr.surv = self.surv_event()

    def _end_track(self, tr: Track):
        if not tr.presence:
            return                       # resta solo in memoria: nessun file (requisito dell'autore)
        # non daemon: all'arresto del servizio l'interprete aspetta che la presenza sia salvata
        threading.Thread(target=self._save_presence, args=(tr,), daemon=False, name=f"indagine-presenza-{self.name}").start()

    def _save_presence(self, tr: Track):
        try:
            day = f"{tr.wall0:%Y-%m-%d}"
            d = I.ensure_dir(I.root(self.cfg) / "prove" / day / self.name / tr.pid)
            proofs = []
            crops = sorted(tr.crops, key=lambda c: -c[0])[:5]
            for k, (q, tt, c) in enumerate(sorted(crops, key=lambda c: c[1]), 1):
                p = d / f"ritaglio_{k}.jpg"
                import io as _io
                b = _io.BytesIO()
                c.convert("RGB").save(b, format="JPEG", quality=88)
                I.write_private(p, b.getvalue())
                proofs.append({"genere": "ritaglio", "file": str(p.relative_to(I.root(self.cfg))),
                               "impronta": I.sha_bytes(b.getvalue()), "secondo": round(tt - tr.t0, 2)})
            if tr.best is not None:
                from PIL import ImageDraw
                import io as _io
                _, tt, img, box = tr.best
                im = img.copy()
                ImageDraw.Draw(im).rectangle(tuple(box), outline=(255, 200, 0), width=3)
                b = _io.BytesIO()
                im.save(b, format="JPEG", quality=85)
                p = d / "intera.jpg"
                I.write_private(p, b.getvalue())
                proofs.append({"genere": "immagine intera", "file": str(p.relative_to(I.root(self.cfg))),
                               "impronta": I.sha_bytes(b.getvalue()), "secondo": round(tt - tr.t0, 2),
                               "riquadro": [round(float(v), 1) for v in box]})
            det_lines = "\n".join(json.dumps({"t": x[0], "riquadro": x[1], "punteggio": x[2], "appoggio": x[3],
                                              "vista": x[4], "appoggio_vista": x[5]}) for x in tr.dets).encode()
            p = d / "rilevamenti.jsonl"
            I.write_private(p, det_lines)
            proofs.append({"genere": "registro dei rilevamenti", "file": str(p.relative_to(I.root(self.cfg))),
                           "impronta": I.sha_bytes(det_lines)})
            for pr in proofs:
                I.log_row(self.cfg, "registrato", "prova", {"prova": f"{tr.pid}/{Path(pr['file']).name}", "originale": False,
                                                            "camera": self.name, "presenza": tr.pid, **pr})
            # percorso: un punto ogni 0,5 s (il registro completo e' nel file dei rilevamenti)
            path, last = [], -1.0
            for x in tr.dets:
                if x[0] - last >= 0.5:
                    path.append([x[0], x[3], x[4], x[2], round(x[1][3] - x[1][1], 1), x[5]])
                    last = x[0]
            hmax = max(x[1][3] - x[1][1] for x in tr.dets)
            lvl, lvl_txt = I.detail_level(hmax * NATIVE_H / self.H)
            wall_end = tr.wall0 + dt.timedelta(seconds=tr.t_last - tr.t0)
            visible = len(tr.secs)
            img_ir = None
            try:
                import events
                img_ir = bool(events.infrared(tr.best[2])) if tr.best else None
            except Exception:
                pass
            row = {
                "presenza": tr.pid, "camera": self.name, "inizio": tr.wall0.isoformat(timespec="milliseconds"),
                "fine": wall_end.isoformat(timespec="milliseconds"), "durata_s": round(tr.t_last - tr.t0, 1),
                "secondi_visibile": visible, "punteggio_max": round(tr.max_score, 3),
                "percorso": path, "ferma": tr.static(self.W), "immagine": [self.W, self.H],
                "buio": I.is_dark(self.cfg, tr.wall0), "infrarosso": img_ir,
                "dettaglio": lvl, "dettaglio_testo": lvl_txt, "altezza_max_px": round(hmax, 1),
                "spezzone": getattr(tr, "clip_id", None),
                "spezzone_secondo": round((tr.wall0 - tr.clip_wall).total_seconds(), 2) if getattr(tr, "clip_wall", None) else None,
                "solo_indagine": self.solo, "evento_sorveglianza": getattr(tr, "surv", None),
                "soglia_raccolta": float(self.s["soglia_raccolta"]),
                "nebbia_infrarosso": bool(getattr(tr, "nebbia", False)),
                "contrasto_medio": round(self.con_avg, 4) if self.con_avg is not None else None,
                "regole": {"versione": I.VERSIONE_REGOLE, "presenza_secondi": self.s["presenza_secondi"],
                           "presenza_punteggio": self.s["presenza_punteggio"]},
            }
            I.log_row(self.cfg, "misurato", "presenza", row)
            log.info("[%s] indagine: presenza %s (%.0f s, %s, max %.2f)", self.name, tr.pid, row["durata_s"],
                     "ferma" if row["ferma"] else "in movimento", tr.max_score)
            try:
                import indagine_motore
                indagine_motore.on_presence(self.cfg, row)
            except Exception as e:
                log.warning("[%s] indagine: ricalcolo dopo la presenza: %s", self.name, e)
        except Exception as e:
            log.exception("[%s] indagine: presenza non salvata: %s", self.name, e)

    # ------------------------------------------------------------------ copertura per quarto d'ora
    def _quarter(self, wall: dt.datetime, extra: dict):
        key = wall.replace(minute=wall.minute // 15 * 15, second=0, microsecond=0)
        if self.q_key is not None and key != self.q_key:
            self._flush_quarter()
        if self.q_key is None or key != self.q_key:
            self.q_key = key
            self.q = {"frames": 0, "t_first": wall, "t_last": wall, "stati": {}, "lum": 0.0, "con": 0.0, "nebbia": 0,
                      "ir": 0}
        q = self.q
        q["frames"] += 1
        dt_s = (wall - q["t_last"]).total_seconds()
        if 0 < dt_s < 5:
            q["stati"][self.view_state] = q["stati"].get(self.view_state, 0.0) + dt_s
        q["t_last"] = wall
        q["lum"] += float(extra.get("luminanza") or 0)
        q["con"] += float(extra.get("contrasto") or 0)
        q["nebbia"] += int(bool(extra.get("nebbia")))
        q["ir"] += int(bool(extra.get("ir")))

    def _flush_quarter(self):
        q, key = self.q, self.q_key
        self.q, self.q_key = None, None
        if not q or not q["frames"]:
            return
        span = max(1e-3, (q["t_last"] - q["t_first"]).total_seconds())
        n = q["frames"]
        I.log_row(self.cfg, "misurato", "copertura", {
            "camera": self.name, "quarto": key.isoformat(timespec="minutes"), "secondi_analizzati": round(span, 1),
            "immagini_al_secondo": round(n / span, 2), "stati": {k: round(v, 1) for k, v in q["stati"].items()},
            "luminanza": round(q["lum"] / n, 1), "contrasto": round(q["con"] / n, 4), "nebbia": q["nebbia"] / n > 0.5,
            "infrarosso": q["ir"] / n > 0.5, "buio": I.is_dark(self.cfg, key), "solo_indagine": self.solo})


def frame_stats(img) -> dict:
    """Luminanza media e contrasto locale (per la copertura), su un'immagine ridotta: pochi ms."""
    try:
        import numpy as np
        a = np.asarray(img.convert("L").resize((160, 90)), dtype=np.float32)
        blocks = a.reshape(9, 10, 16, 10).swapaxes(1, 2).reshape(9, 16, 100)
        m = blocks.mean(axis=2)
        c = float(np.median(blocks.std(axis=2) / np.maximum(m, 1.0)))
        return {"luminanza": float(a.mean()), "contrasto": c}
    except Exception:
        return {}
