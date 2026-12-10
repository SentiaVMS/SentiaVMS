"""Protezione delle telecamere (26/11, richiesta dell'autore): rilevamento dell'ACCECAMENTO / sabotaggio e compensazione delle
alte luci (HLC) prima dell'analisi. Solo funzioni pure e una classe di stato: niente rete, niente file. Il servizio
(events.watch_camera) le usa, le notifiche passano da notifiche.py.

Configurazione per camera (notifiche.protection): camera["protezione"] = {"accecamento": {"attivo", "sensibilita" 0..1},
"hlc": {"attivo", "intensita" 0..1}}.

ACCECAMENTO (BlindingDetector)
- Misura 2 volte al secondo un'immagine ridotta 480x270 in grigi, senza la banda dell'orologio sovraimpresso in alto (10%:
  resta nitida anche con l'obiettivo coperto): luminanza media, frazione di pixel saturi (>= 250), frazione di pixel quasi
  neri (<= 16), varianza del Laplaciano (nitidezza), deviazione standard ed entropia dell'istogramma, e una mappa dei
  contorni 192x96 (gradiente di Sobel) per la STRUTTURA della scena.
- Riferimento «normale» per regime (colori / infrarosso): mediana mobile degli ultimi ~3 minuti di misure (contorni: uno
  ogni 5 s), aggiornata solo quando non c'e' ne' un allarme ne' un sospetto in corso. Senza misure da oltre 10 minuti
  (analisi ferma, stream caduto) = rifatto in ~10 s (la luce cambia); durante un allarme resta fermo apposta.
- Condizione NECESSARIA per ogni tipo: la struttura della scena e' persa (correlazione dei contorni con il riferimento
  sotto soglia). Il sole che va e viene, un faro acceso, il passaggio giorno/notte e la nebbia cambiano la luce ma non i
  contorni della scena; torcia nell'obiettivo, mano, nastro, vernice spray si'. In piu' (rispetto al riferimento):
    abbagliamento  molti pixel saturi in piu' (luce diretta di torcia/faro nell'obiettivo);
    oscuramento    molti pixel quasi neri in piu', o immagine uniforme (contrasto crollato: copertura, anche una mano
                   illuminata dall'infrarosso della camera);
    sfocatura      nitidezza crollata (spray, obiettivo coperto da qualcosa di traslucido o sfocato). Con il filtro nebbia
                   attivo serve un crollo doppio.
  Il confronto e' sempre relativo: una telecamera con l'infrarosso guasto e' quasi nera di notte e quello e' il suo normale.
- Persistenza: la condizione deve durare `persistenza` secondi di fila (1,5 + 3 x (1 - sensibilita'): 3 s con 0,5), con
  tolleranza di un campione mancato; un buco di oltre 2 s nei fotogrammi riparte da zero. Rientro («tornata normale») dopo
  5 s di fila senza condizione. Foto = il fotogramma piu' estremo (il «climax») dei secondi della persistenza.
- Regime: il passaggio colori <-> infrarosso e' ACCETTATO solo dopo 10 s di immagini con la struttura della scena intatta.
  Una torcia, una copertura o lo spray fanno sembrare l'immagine «infrarosso» (niente colore): finche' il nuovo regime non
  e' accettato le misure si confrontano con il riferimento del regime precedente, cosi' l'accecamento non si nasconde
  dietro un falso cambio giorno/notte. Il passaggio vero (struttura intatta) non scatta perche' la struttura e' necessaria.
- Avvio e ricollegamento: 5 s di riscaldamento (HEVC prima del primo fotogramma chiave = immagini grigie o impastate).
- Telecamera spostata (PTZ): contorni diversi ma luce normale -> nessuna condizione, il riferimento si aggiorna da solo.
  Allarme acceso da oltre 30 minuti -> «tornata normale» con nuovo riferimento (es. un oggetto messo davanti per sempre:
  l'avviso e' gia' partito).
- Funziona solo mentre la camera e' in analisi CONTINUA (fotogrammi decodificati in continuo). Con «solo su evento»
  (avvio_analisi.solo_su_evento) la decodifica parte solo agli eventi della camera: niente controllo dell'accecamento.

HLC (hlc): alte luci compresse sopra una soglia (curva), piu' una maschera sfumata dei pixel molto luminosi calcolata a
risoluzione ridotta che abbassa i bagliori, poi CLAHE sul canale L di LAB (clipLimit dipendente dall'intensita') per il
contrasto locale delle zone vicine. ffmpeg_hlc_filter: l'equivalente per la Live view (ffmpeg non ha CLAHE).
"""
import collections
import time

import numpy as np

CLOCK_ROWS = 0.10           # banda in alto con l'orologio sovraimpresso (come zone.CLOCK_ROWS)
MEASURE_EVERY_S = 0.5       # due misure al secondo
REF_SAMPLES = 360           # ~3 minuti di misure
EDGE_EVERY_S = 5.0
EDGE_SAMPLES = 36           # ~3 minuti di contorni
MIN_REF = 20                # ~10 s di misure prima di poter confrontare
REF_MAX_AGE_S = 600         # riferimento senza misure da oltre 10 minuti (analisi ferma): rifatto
OTHER_MAX_AGE_S = 36 * 3600  # riferimento dell'altro regime (es. la notte prima): vale solo per riconoscere un cambio
WARMUP_S = 5.0
REGIME_ACCEPT_S = 10.0
CLEAR_S = 5.0
GAP_RESET_S = 2.0
MISS_TOLERANCE_S = 0.6
MAX_ALARM_S = 1800
KINDS = ("abbagliamento", "oscuramento", "sfocatura")


def _gray_small(img):
    """(grigi 480x243 senza la banda dell'orologio, saturazione media HSV 0..255) da PIL o ndarray RGB."""
    import cv2
    a = np.asarray(img)
    if a.ndim == 2:
        a = np.stack([a] * 3, -1)
    if a.shape[1] != 480 or a.shape[0] != 270:
        a = cv2.resize(a, (480, 270), interpolation=cv2.INTER_AREA)
    a = np.ascontiguousarray(a[..., :3])
    hsv_s = cv2.cvtColor(cv2.resize(a, (160, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2HSV)[..., 1]
    g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    return g[int(270 * CLOCK_ROWS):], float(hsv_s.mean())


def measure(img) -> dict:
    """Misure di un fotogramma (vedi docstring del modulo). `edges` = contorni normalizzati 192x96."""
    import cv2
    g, sat_hsv = _gray_small(img)
    n = g.size
    hist = np.bincount(g.ravel(), minlength=256).astype(np.float64) / n
    nz = hist[hist > 0]
    lap = cv2.Laplacian(g, cv2.CV_32F)
    e = cv2.resize(cv2.GaussianBlur(g, (3, 3), 0), (192, 96), interpolation=cv2.INTER_AREA).astype(np.float32)
    gx, gy = cv2.Sobel(e, cv2.CV_32F, 1, 0), cv2.Sobel(e, cv2.CV_32F, 0, 1)
    mag = np.sqrt(gx * gx + gy * gy).ravel()
    energy = float(mag.mean())
    mag -= mag.mean()
    nrm = float(np.linalg.norm(mag))
    return {"luminanza": float(g.mean()), "saturi": float(hist[250:].sum()), "neri": float(hist[:17].sum()),
            "nitidezza": float(lap.var()), "contrasto": float(g.std()), "entropia": float(-(nz * np.log2(nz)).sum()),
            "colore": sat_hsv, "ir": sat_hsv < 14, "energia": energy,
            "edges": (mag / nrm).astype(np.float32) if nrm > 1e-6 else None}


def structure(edges, ref_edges, energy: float | None = None, ref_energy: float | None = None) -> float:
    """Correlazione fra i contorni (1 = stessa scena; immagine senza contorni = 0), ridotta se la forza dei contorni e'
    sotto la meta' di quella del riferimento (obiettivo coperto o spruzzato: restano solo rumore e ombre deboli, che da
    soli possono ancora somigliare alla scena)."""
    if edges is None or ref_edges is None:
        return 0.0
    c = float(np.dot(edges, ref_edges))
    if energy is not None and ref_energy:
        c *= min(1.0, energy / (0.5 * ref_energy))
    return c


def thresholds(s: float) -> dict:
    """Soglie dalla sensibilita' 0..1 (0,5 predefinita): piu' alta = scatta prima e con meno."""
    s = min(1.0, max(0.0, float(s)))
    k = 1.0 - s
    return {"struttura": 0.30 + 0.25 * s,            # sotto = scena persa (0,425 con 0,5)
            "saturi_in_piu": 0.08 + 0.17 * k,        # +0,165 con 0,5
            "saturi_min": 0.10,
            "neri_in_piu": 0.20 + 0.25 * k,          # +0,325
            "uniforme": 0.20 + 0.20 * s,             # contrasto sotto il 30% del riferimento
            "nitidezza": 0.10 + 0.20 * s,            # nitidezza sotto il 20% del riferimento
            "persistenza": 1.5 + 3.0 * k}            # 3 s


class _Ref:
    def __init__(self):
        self.m: collections.deque = collections.deque(maxlen=REF_SAMPLES)
        self.edges: collections.deque = collections.deque(maxlen=EDGE_SAMPLES)
        self.t_edge = -1e9
        self.t_last = -1e9
        self._med = None
        self._edge_med = None

    def add(self, m: dict, t: float):
        if t - self.t_last > REF_MAX_AGE_S and self.m:
            self.m.clear()
            self.edges.clear()
        self.t_last = t
        self.m.append({k: m[k] for k in ("luminanza", "saturi", "neri", "nitidezza", "contrasto", "entropia", "energia")})
        self._med = None
        if m["edges"] is not None and (t - self.t_edge >= EDGE_EVERY_S or len(self.edges) < 3):
            self.t_edge = t
            self.edges.append(m["edges"])
            self._edge_med = None

    def ready(self, t: float, frozen: bool = False) -> bool:
        """frozen: durante un allarme il riferimento e' fermo apposta (non invecchia)."""
        return len(self.m) >= MIN_REF and bool(self.edges) and (frozen or t - self.t_last <= REF_MAX_AGE_S)

    def med(self) -> dict:
        if self._med is None:
            self._med = {k: float(np.median([x[k] for x in self.m])) for k in self.m[0]}
        return self._med

    def edge_ref(self):
        if self._edge_med is None and self.edges:
            e = np.median(np.stack(self.edges), axis=0)
            e -= e.mean()
            nrm = float(np.linalg.norm(e))
            self._edge_med = e / nrm if nrm > 1e-6 else None
        return self._edge_med


class BlindingDetector:
    """Stato del controllo dell'accecamento di UNA telecamera. update() a ogni fotogramma analizzato (misura solo ogni
    0,5 s); restituisce None o un dizionario {"fase": "inizio" | "fine", ...}."""

    def __init__(self, name: str = "", sensitivity: float = 0.5):
        self.name = name
        self.s = min(1.0, max(0.0, float(sensitivity)))
        self.th = thresholds(self.s)
        self.refs = {False: _Ref(), True: _Ref()}
        self.regime = None              # regime accettato (False colori, True infrarosso)
        self.cand = None                # (regime candidato, da quando, misure raccolte)
        self.t_next = -1e9
        self.t_prev = None
        self.t_warm = None
        self.pend = None                # sospetto in corso: {tipo, t0, t_true, climax...}
        self.alarm = None               # allarme in corso: {tipo, t0, t_clear, ...}
        self.last = None                # ultime misure (per il registro e le prove)

    def reset(self, t: float | None = None):
        """Avvio o ricollegamento dello stream: riscaldamento, sospetto azzerato (l'allarme resta)."""
        self.t_warm = time.monotonic() if t is None else t
        self.pend = None
        self.t_prev = None
        self.cand = None

    def _ref(self):
        return self.refs[self.regime] if self.regime is not None else None

    def _check(self, m: dict, ref: _Ref, fog: bool) -> tuple[str | None, float, float]:
        """(tipo o None, punteggio del climax, struttura)."""
        th = self.th
        r = ref.med()
        st = structure(m["edges"], ref.edge_ref(), m["energia"], r["energia"])
        if st >= th["struttura"]:
            return None, 0.0, st
        if m["saturi"] >= max(th["saturi_min"], r["saturi"] + th["saturi_in_piu"]):
            return "abbagliamento", m["saturi"], st
        uniform = m["contrasto"] <= r["contrasto"] * th["uniforme"]
        # (notte gia' quasi nera, es. infrarosso rotto: basta arrivare al 97% di neri)
        dark = m["neri"] >= min(r["neri"] + th["neri_in_piu"], 0.97) and m["neri"] >= r["neri"] + 0.05
        if dark or uniform:
            return "oscuramento", max(m["neri"], 1 - m["contrasto"] / max(r["contrasto"], 1e-3)), st
        ratio = th["nitidezza"] * (0.5 if fog else 1.0)
        if m["nitidezza"] <= r["nitidezza"] * ratio:
            return "sfocatura", 1 - m["nitidezza"] / max(r["nitidezza"], 1e-3), st
        return None, 0.0, st

    def _regime(self, m: dict, t: float, ok_structure: bool):
        """Regime accettato: il primo subito; un cambio solo dopo REGIME_ACCEPT_S di immagini con la struttura intatta."""
        ir = bool(m["ir"])
        if self.regime is None:
            self.regime = ir
            return
        if ir == self.regime:
            self.cand = None
            return
        if not ok_structure:
            self.cand = None            # niente colore ma scena persa: e' un sospetto, non un cambio giorno/notte
            return
        if self.cand is None or self.cand[0] != ir:
            self.cand = (ir, t, [])
        self.cand[2].append(m)
        if t - self.cand[1] >= REGIME_ACCEPT_S:
            new = self.refs[ir]
            if not new.ready(t):        # riferimento del nuovo regime assente o vecchio: si parte dalle misure raccolte
                new.m.clear()
                new.edges.clear()
                for x in self.cand[2]:
                    new.add(x, t)
            self.regime = ir
            self.cand = None

    def update(self, img, t: float, fog: bool = False, full=None, wall=None):
        """img: fotogramma (PIL o ndarray RGB, qualsiasi misura); t: secondi monotoni del fotogramma; fog: filtro nebbia
        attivo; full: immagine da tenere per la foto (predefinita img); wall: ora reale (datetime) per il registro."""
        if t < self.t_next:
            return None
        self.t_next = t + MEASURE_EVERY_S
        if self.t_warm is None:
            self.t_warm = t
        if t - self.t_warm < WARMUP_S:
            return None
        if self.t_prev is not None and t - self.t_prev > GAP_RESET_S:
            self.pend = None            # buco nei fotogrammi: la persistenza riparte
        self.t_prev = t
        m = measure(img)
        ref = self._ref()
        kind, score, st = (None, 0.0, 1.0)
        if ref is not None and ref.ready(t, frozen=self.alarm is not None):
            kind, score, st = self._check(m, ref, fog)
            other = self.refs[not self.regime]
            if (kind is not None and bool(m["ir"]) != self.regime and len(other.m) >= MIN_REF and other.edges
                    and t - other.t_last <= OTHER_MAX_AGE_S):
                # immagine dell'altro regime (giorno/notte): normale rispetto al suo riferimento = cambio, non sospetto
                # (solo con la struttura INTATTA rispetto all'altro riferimento: una copertura nera, una torcia o lo
                # spray tolgono il colore come la notte, ma non somigliano alla scena notturna)
                k2, _, st2 = self._check(m, other, fog)
                if k2 is None and st2 >= self.th["struttura"]:
                    kind, score, st = None, 0.0, st2
        elif ref is not None and self.refs[not self.regime].ready(t) and ref.edge_ref() is None:
            # regime accettato senza riferimento (primo avvio di sera...): struttura dall'altro regime, solo per il cambio
            st = structure(m["edges"], self.refs[not self.regime].edge_ref())
        self.last = {**{k: v for k, v in m.items() if k != "edges"}, "struttura": st, "regime": self.regime}
        ok_structure = st >= self.th["struttura"]
        if self.alarm is None:
            self._regime(m, t, ok_structure)
        out = None
        if self.alarm is not None:
            a = self.alarm
            if kind is None:
                a["t_clear"] = a["t_clear"] if a["t_clear"] is not None else t
            else:
                a["t_clear"] = None
            too_long = t - a["t0"] > MAX_ALARM_S
            if (a["t_clear"] is not None and t - a["t_clear"] >= CLEAR_S) or too_long:
                out = {"fase": "fine", "tipo": a["tipo"], "durata_s": round(t - a["t0"], 1), "t": t, "wall": wall,
                       "motivo": "nuovo riferimento dopo 30 minuti" if too_long else "immagine tornata normale",
                       "misure": self._round(self.last)}
                self.alarm = None
                if too_long:
                    for r in self.refs.values():
                        r.m.clear()
                        r.edges.clear()
                    self.regime = None
            return out
        if kind is None:
            if self.pend is not None and t - self.pend["t_true"] <= MISS_TOLERANCE_S:
                return None             # un campione mancato (torcia che tremola): il sospetto continua
            self.pend = None
            ref = self._ref()           # (il regime puo' essere appena cambiato)
            if ref is not None and self.cand is None:
                ref.add(m, t)           # misura normale: aggiorna il riferimento del regime accettato
            return None
        p = self.pend
        if p is None or (p["tipo"] != kind and t - p["t_true"] > MISS_TOLERANCE_S):
            p = self.pend = {"tipo": kind, "t0": t, "t_true": t, "score": -1.0}
        p["t_true"] = t
        if score > p["score"]:
            p.update(score=score, img=full if full is not None else img, t_climax=t, wall=wall,
                     misure=self._round(self.last))
        if t - p["t0"] >= self.th["persistenza"]:
            r = ref.med()
            out = {"fase": "inizio", "tipo": p["tipo"], "t": t, "t0": p["t0"], "wall": wall,
                   "persistenza_s": round(t - p["t0"], 1), "img": p["img"], "t_climax": p["t_climax"],
                   "wall_climax": p["wall"], "misure": p["misure"],
                   "riferimento": {k: round(v, 4) for k, v in r.items()},
                   "regime": "infrarosso" if self.regime else "colori", "sensibilita": self.s}
            self.alarm = {"tipo": p["tipo"], "t0": p["t0"], "t_clear": None}
            self.pend = None
        return out

    @staticmethod
    def _round(m):
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in (m or {}).items()}


# --------------------------------------------------------------------------- HLC
_clahe = {}


def hlc(img, intensita: float = 0.5):
    """Compensazione delle alte luci: PIL o ndarray RGB uint8 in ingresso, stesso tipo in uscita. Leggera: curva con
    tabella (LUT), maschera dei bagliori a 1/4 di risoluzione, CLAHE sul solo canale L."""
    import cv2
    i = min(1.0, max(0.0, float(intensita)))
    if i <= 0:
        return img
    pil = not isinstance(img, np.ndarray)
    a = np.asarray(img)
    lab = cv2.cvtColor(np.ascontiguousarray(a[..., :3]), cv2.COLOR_RGB2LAB)
    L = lab[..., 0]
    # 1) curva: sopra la soglia la pendenza scende (alte luci compresse)
    th = 255 * (0.78 - 0.18 * i)
    x = np.arange(256, dtype=np.float32)
    lut = np.where(x <= th, x, th + (x - th) * (1 - 0.65 * i)).clip(0, 255).astype(np.uint8)
    L = cv2.LUT(L, lut)
    # 2) maschera sfumata dei pixel molto luminosi (bagliori della torcia/faro): abbassa anche l'alone intorno
    h, w = L.shape
    sm = cv2.resize(lab[..., 0], (w // 4, h // 4), interpolation=cv2.INTER_AREA)
    mask = (sm >= 235).astype(np.float32)
    if mask.any():
        mask = cv2.GaussianBlur(mask, (0, 0), sigmaX=max(2.0, w / 160))
        mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_LINEAR)
        L = (L.astype(np.float32) * (1 - 0.30 * i * np.clip(mask * 1.5, 0, 1))).astype(np.uint8)
    # 3) contrasto locale (CLAHE) sul canale L
    clip = round(1.0 + 3.0 * i, 2)
    cl = _clahe.get(clip)
    if cl is None:
        cl = _clahe[clip] = cv2.createCLAHE(clipLimit=clip, tileGridSize=(8, 8))
    lab[..., 0] = cl.apply(L)
    out = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    if pil:
        from PIL import Image
        return Image.fromarray(out)
    return out


# HLC automatico (26/11, l'autore: di giorno o con luce normale il filtro peggiorava l'immagine): si applica solo quando la
# scena e' BUIA e ha dei BAGLIORI (faro, torcia, fari, lampione). Misura su un'immagine piccola in grigi, con isteresi:
# acceso dopo HLC_ON_S secondi di condizione, spento dopo HLC_OFF_S secondi senza.
HLC_DARK_MEAN = 0.30        # luminanza media (0..1) sotto cui la scena e' buia
HLC_BRIGHT_LEVEL = 235      # pixel «bagliore»
HLC_BRIGHT_FRAC = 0.001     # almeno lo 0,1% dei pixel (un faro, una torcia anche lontani)
HLC_ON_S, HLC_OFF_S = 3.0, 15.0


def low_light_glare(img, night: bool = False) -> bool:
    """Luce scarsa con bagliori (funzione pura, ~0,5 ms su 160x90): scena buia, oppure notte (alba/tramonto di casa:
    di notte col faro acceso la media e' ~0,5 ma i bagliori sono il 4%), e almeno un po' di pixel bruciati."""
    import cv2
    a = np.asarray(img)
    g = cv2.cvtColor(np.ascontiguousarray(a[..., :3]), cv2.COLOR_RGB2GRAY) if a.ndim == 3 else a
    g = cv2.resize(g, (160, 90), interpolation=cv2.INTER_AREA)
    g = g[int(90 * 0.10):]                       # senza la banda dell'orologio in alto
    return (night or float(g.mean()) / 255.0 < HLC_DARK_MEAN) and float((g >= HLC_BRIGHT_LEVEL).mean()) >= HLC_BRIGHT_FRAC


class HLCAuto:
    """Decisione con isteresi per una camera: update(img, t) -> True se l'HLC va applicata ora."""
    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or {}
        self.on = False
        self.since = None
        self.t_check = 0.0

    def night(self) -> bool:
        """Notte a casa (alba e tramonto del giorno: presenza.home + sun_times, regola del progetto)."""
        import datetime as _dt
        try:
            import presenza
            now = _dt.datetime.now()
            st = presenza.sun_times(now.date(), *presenza.home(self.cfg))
            if st is None:
                return not (7 <= now.hour < 18)
            return now < st[0] - _dt.timedelta(minutes=20) or now > st[1] + _dt.timedelta(minutes=10)
        except Exception:
            return False

    def update(self, img, t: float) -> bool:
        if t - self.t_check < 1.0:               # una misura al secondo
            return self.on
        self.t_check = t
        want = low_light_glare(img, self.night())
        if want == self.on:
            self.since = None
        elif self.since is None:
            self.since = t
        elif t - self.since >= (HLC_ON_S if want else HLC_OFF_S):
            self.on, self.since = want, None
        return self.on


def ffmpeg_hlc_filter(intensita: float = 0.5) -> str:
    """Filtro ffmpeg per la Live view (stesso effetto di hlc senza CLAHE): curva che comprime le alte luci, gamma che
    schiarisce le ombre, unsharp a raggio largo per il contrasto locale. Da mettere in -vf prima di scale/format.
    Esempio con 0,5: curves=all='0/0 0.690/0.690 1/0.899',eq=gamma=1.12,unsharp=lx=13:ly=13:la=0.40:cx=5:cy=5:ca=0"""
    i = min(1.0, max(0.0, float(intensita)))
    if i <= 0:
        return "null"
    # 26/11: SOLO compressione delle luci forti (la spline di ffmpeg con pochi punti schiariva i toni medi)
    a, b = 0.875 - 0.06 * i, 1 - 0.2 * i
    return f"curves=all='0/0 0.25/0.25 0.5/0.5 0.75/0.75 0.875/{a:.3f} 1/{b:.3f}'"


def describe(kind: str) -> str:
    return {"abbagliamento": "abbagliamento (luce diretta nell'obiettivo)",
            "oscuramento": "oscuramento (obiettivo coperto o immagine nera)",
            "sfocatura": "sfocatura (obiettivo spruzzato o coperto)"}.get(kind, kind)


if __name__ == "__main__":
    import sys
    # sabotaggio.py --filtro-ffmpeg [intensita]  -> filtro HLC per ffmpeg (Live view), su una riga
    if len(sys.argv) >= 2 and sys.argv[1] == "--filtro-ffmpeg":
        print(ffmpeg_hlc_filter(float(sys.argv[2]) if len(sys.argv) > 2 else 0.5))
    else:
        print(__doc__)
