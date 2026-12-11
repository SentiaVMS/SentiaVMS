"""Riconoscimento persone (D-FINE-X) e spezzoni degli eventi in <cam>/AAAA/MM/GG/EVENTS/.

Per ogni telecamera un solo ffmpeg legge l'RTSP e produce:
  - pipe:1  lo stream originale (video copiato, audio AAC) in MPEG-TS -> memoria tampone degli
            ultimi secondi + file dello spezzone quando c'e' un evento;
  - pipe:N  fotogrammi decodificati (hardware VideoToolbox), ridotti e a fps_analisi -> modello.
Un evento parte quando una persona e' vista in `fotogrammi_conferma` fotogrammi entro
`finestra_conferma_secondi`; lo spezzone comincia `secondi_prima_rilevamento` prima del primo
rilevamento (dal keyframe precedente) e finisce `secondi_dopo_fine_rilevamento` dopo l'ultimo.
A chiusura lo spezzone .ts viene convertito in .mp4 (senza ricomprimere) + foto .jpg del primo
rilevamento.

Notifiche (26/11, notifiche.py): solo due eventi inviano qualcosa, sui canali scelti per la camera e con la pausa per
evento e camera:
  «estraneo»    persona confermata dal VLM (propria o ereditata) con i piedi (centro in basso del riquadro) entrati in
                un'area «dentro» della camera, NON riconosciuta come familiare con affidabilita' sufficiente (incerto =
                parte); senza aree «dentro» non scatta. Foto (vista migliore), Alexa, allarme, automazioni + luci della
                simulazione di presenza, spezzone alla chiusura. Riga «estraneo» nel registro (Notifier, Estraneo).
  «accecamento» sabotaggio.BlindingDetector sui fotogrammi grezzi (solo analisi continua): abbagliamento, oscuramento,
                sfocatura; foto del climax in <cam>/AAAA/MM/GG/ACCECAMENTO/, righe «accecamento» fase inizio/fine.
Ogni altra persona confermata non invia niente: resta nel registro e nell'archivio. HLC (camera.protezione.hlc): il
fotogramma compensato va al modello, al VLM e alle foto; tutto il resto (nebbia, zone, oggetti della scena, nitidezza,
infrarosso, indagine, veicoli, accecamento) usa il fotogramma grezzo.

Analisi solo su evento della camera (telecamere[i].avvio_analisi, scelta dell'autore 19/11, approccio A):
  solo_su_evento + eventi (vedi camera_events.py). ffmpeg copia soltanto lo stream nel buffer in RAM
  (~2% di un core, nessuna decodifica); quando la camera segnala uno degli eventi scelti parte un secondo
  ffmpeg che decodifica (VideoToolbox) a partire da `secondi_buffer` prima dell'evento, gia' in memoria,
  e poi la diretta; i fotogrammi arretrati vengono analizzati a meta' frequenza finche' l'analisi non
  raggiunge la diretta. L'analisi si ferma `secondi_dopo_evento` dopo la fine dell'ultimo evento della
  camera (e a evento chiuso). Se la fonte degli eventi non risponde per 90 s si analizza in continuo
  finche' non torna (log), per non restare ciechi.
"""
import collections
import datetime as dt
import json
import logging
import math
import os
import sys
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

import alarm
import alexa
import anteprima
import azioni_tuya
import presenza
import registro_eventi
import telegram

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
import segnale  # noqa: E402
from lingua import t  # noqa: E402
os.environ.setdefault("HF_HOME", str(percorsi.modelli() / "hf"))
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

log = logging.getLogger("sentiavms")
TS = 188
VIDEO_PID = 0x100           # pid video di ffmpeg in uscita mpegts
TABLE_PIDS = (0x0000, 0x1000)  # PAT e PMT di ffmpeg

DEFAULTS = {
    "secondi_prima_rilevamento": 5,
    "secondi_dopo_fine_rilevamento": 10,
    "soglia_confidenza": 0.5,
    "fotogrammi_conferma": 3,
    "finestra_conferma_secondi": 2.0,
    "fotogrammi_al_secondo_analisi": 5,
    "altezza_minima_persona_px": 60,
    "durata_massima_secondi": 600,
    "log_rilevamenti": False,
}
MODEL_DEFAULT = "ustc-community/dfine-xlarge-obj2coco"
# fotogrammi passati all'analisi: il modello porta ogni immagine a 640x640, quindi con i tasselli 2x2
# 1920x1080 da' gia' la stessa definizione effettiva dello stream pieno 2880x1616
ANALYSIS_W, ANALYSIS_H = 1920, 1080


# --------------------------------------------------------------------------- modello
GATHER_S = 0.06  # attesa massima per riunire nello stesso passaggio i fotogrammi delle altre camere


class PersonDetector:
    """D-FINE-X condiviso fra le telecamere. La GPU e' il collo di bottiglia: i fotogrammi di tutte le
    camere vengono analizzati insieme in un solo passaggio (10 immagini costano ~14% meno di 2x5).
    Un thread raccoglie le richieste: appena ne arriva una aspetta al massimo GATHER_S le altre camere
    collegate, poi analizza tutto il gruppo."""

    def __init__(self, model_id: str, device: str):
        if (Path(os.environ["HF_HOME"]) / "hub" / ("models--" + model_id.replace("/", "--"))).exists():
            os.environ.setdefault("HF_HUB_OFFLINE", "1")  # gia' scaricato: niente rete all'avvio
        import torch
        from transformers import AutoImageProcessor, DFineForObjectDetection
        self.torch = torch
        if device == "mps" and not torch.backends.mps.is_available():
            device = "cpu"
        self.device = device
        with MODEL_LOAD_LOCK:       # un caricamento di modelli alla volta (21/11 sera: in contemporanea con ViTPose falliva)
            self.proc = AutoImageProcessor.from_pretrained(model_id)
            self.model = DFineForObjectDetection.from_pretrained(model_id).eval().to(device)
        self.person_ids = {i for i, n in self.model.config.id2label.items() if n.lower() == "person"}
        self.cv = threading.Condition()
        self.pending: list[dict] = []
        self.streams = 0  # camere con lo stream collegato (quante richieste aspettarsi per gruppo)
        self.closed = False
        threading.Thread(target=self._loop, daemon=True).start()
        log.info("modello %s caricato su %s", model_id, device)

    def attach(self, delta: int):
        with self.cv:
            self.streams = max(0, self.streams + delta)
            self.cv.notify_all()

    def persons(self, img, threshold: float, tiles=(2, 2), overlap: float = 0.15, objects: bool = False, drop=None):
        """img: PIL.Image RGB. Ritorna [(punteggio, (x0, y0, x1, y1))] nelle coordinate di img.
        Analizza l'immagine intera (persone vicine) e, se tiles != (1, 1), anche nx*ny tasselli
        sovrapposti (persone lontane, tecnica SAHI), insieme ai fotogrammi delle altre camere; poi unisce.
        objects=True (rilevamenti mostrati nella Live view): ritorna (persone, [(etichetta, punteggio, riquadro)])
        con anche gli altri oggetti riconosciuti, senza costo in piu' per la GPU."""
        req = {"crops": [(0, 0, img)] + list(tile_crops(img, tiles, overlap)), "thr": threshold,
               "done": threading.Event(), "out": None, "err": None, "objects": objects, "objs": [], "drop": drop}
        with self.cv:
            self.pending.append(req)
            self.cv.notify_all()
        req["done"].wait()
        if req["err"] is not None:
            raise req["err"]
        return (req["out"], req["objs"]) if objects else req["out"]

    def _loop(self):
        while not self.closed:
            with self.cv:
                while not self.pending and not self.closed:
                    self.cv.wait()
                if self.closed and not self.pending:
                    return
                deadline = time.monotonic() + GATHER_S
                while len(self.pending) < self.streams:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    self.cv.wait(left)
                batch, self.pending = self.pending, []
            try:
                self._analyze(batch)
            except Exception as e:
                for r in batch:
                    r["err"] = e
                try:        # es. memoria della GPU esaurita: si libera la cache prima del prossimo passaggio
                    if self.device == "mps":
                        self.torch.mps.empty_cache()
                except Exception:
                    pass
            finally:
                for r in batch:
                    r["done"].set()

    def _analyze(self, batch: list[dict]):
        crops = [c for r in batch for c in r["crops"]]
        inp = self.proc(images=[c for _, _, c in crops], return_tensors="pt").to(self.device)
        with self.torch.no_grad():
            out = self.model(**inp)
        res = self.proc.post_process_object_detection(
            out, target_sizes=[c.size[::-1] for _, _, c in crops], threshold=min(r["thr"] for r in batch))
        i = 0
        for r in batch:
            found = []
            others: dict[str, list] = {}
            for (ox, oy, _), d in zip(r["crops"], res[i:i + len(r["crops"])]):
                # conversione in blocco (22/11: scorrere i tensori elemento per elemento costava il 12% delle immagini
                # al secondo con la soglia di raccolta dell'indagine a 0,30)
                for s, l, (x0, y0, x1, y1) in zip(d["scores"].tolist(), d["labels"].tolist(), d["boxes"].tolist()):
                    if s < r["thr"]:
                        continue
                    box = (x0 + ox, y0 + oy, x1 + ox, y1 + oy)
                    if l in self.person_ids:
                        found.append((s, box))
                    elif r["objects"]:
                        others.setdefault(self.model.config.id2label[l], []).append((s, box))
            i += len(r["crops"])
            if r.get("drop"):
                # oggetti della scena tolti PRIMA di unire i doppioni: una persona accanto all'oggetto non viene
                # scartata come «doppione» del riquadro dell'oggetto; poi si tolgono i pezzi dell'oggetto (tassello
                # spostato di qualche pixel): dentro la ZONA dell'oggetto per il 70%, grandi almeno il 40% della zona
                # e con punteggio da oggetto (una persona piccola o sicura dentro la zona resta; revisioni del 21/11)
                found = drop_scene(found, r["drop"])
            r["out"] = merge_boxes(found)
            r["objs"] = [(lab, s, b) for lab, lst in others.items() for s, b in merge_boxes(lst)]

    def close(self):
        """Chiude il thread del modello (modello caricato solo per l'anteprima della Live view)."""
        with self.cv:
            self.closed = True
            self.cv.notify_all()


def tile_crops(img, tiles, overlap):
    nx, ny = tiles
    if nx * ny <= 1:
        return
    W, H = img.size
    tw, th = min(W, int(W / nx * (1 + overlap))), min(H, int(H / ny * (1 + overlap)))
    for j in range(ny):
        for i in range(nx):
            x = 0 if nx == 1 else round(i * (W - tw) / (nx - 1))
            y = 0 if ny == 1 else round(j * (H - th) / (ny - 1))
            yield x, y, img.crop((x, y, x + tw, y + th))


def iou(a, b) -> float:
    iw = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    ih = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = iw * ih
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def sharpness(img, box) -> float:
    """Nitidezza del riquadro: varianza del laplaciano sul ritaglio portato a 128 px di altezza (indipendente
    dalla dimensione). Insetti e ragnatele davanti all'obiettivo, illuminati dall'IR, sono macchie sfocate:
    misurato il 18/11 su 74 spezzoni, 14-93 per i moscerini, mai sotto 207 per le persone con riquadro grande."""
    import numpy as np
    g = img.crop(tuple(int(v) for v in box)).convert("L")
    if g.height < 2 or g.width < 2:
        return 0.0
    g = g.resize((max(8, int(128 * g.width / g.height)), 128))
    a = np.asarray(g, dtype=np.float32)
    lap = a[1:-1, 1:-1] * 4 - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:]
    return float(lap.var())


# --------------------------------------------------------------------------- oggetti della scena
# 21/11 (l'autore): lo stesso oggetto fermo (un oggetto scuro al bordo dell'inquadratura, un elemento del tetto, una foglia secca
# faceva decine di eventi al giorno; al sole o all'infrarosso supera il tetto di punteggio del filtro «oggetto
# fisso» e il VLM a volte lo conferma persona (decine di notifiche e automazioni in un'ora). Scelta dell'autore: niente
# zone da ignorare (una persona appostata li' non verrebbe vista), ma una memoria che IMPARA da sola gli oggetti fermi
# e li riconosce da POSIZIONE + ASPETTO. Due revisioni avversarie del 21/11: l'apprendimento e' blindato perche' una
# persona ferma vera, anche se torna piu' volte nello stesso punto, non diventi mai un «oggetto»:
#  - impara solo da eventi in cui il VLM ha votato almeno 3 volte e MAI «persona», senza persone confermate nel minuto
#    prima, senza nebbia, chiusi normalmente, col riquadro mai spostato e l'oggetto ANCORA LI' alla chiusura;
#  - servono 3 eventi cosi' distribuiti su almeno 2 ore, e nei controlli ogni 10 minuti fra il primo e l'ultimo la cosa
#    deve essere rimasta li' quasi sempre (un oggetto resta per ore, una persona che torna nel frattempo se ne va);
#  - l'aspetto si confronta sempre nella STESSA zona (il riquadro dell'oggetto), non sul riquadro del rilevamento, che
#    si sposta di qualche pixel fra immagine intera e tasselli; una persona davanti all'oggetto cambia quella zona;
#  - si scarta solo con stesso punto + stesso aspetto + punteggio non molto sopra quelli dell'apprendimento (salvo
#    aspetto quasi identico), PRIMA dell'unione dei doppioni (una persona accanto resta), poi si tolgono i pezzi
#    dell'oggetto rimasti (riquadri per il 70% dentro quello scartato);
#  - la luce cambia: i controlli ogni 10 minuti seguono i cambi lenti; infrarosso e colori sono due «regimi» separati
#    (lo stesso oggetto puo' essere imparato in tutti e due); si dimentica dopo 3 ore di controlli falliti nello
#    stesso regime o 48 ore senza mai riconoscerlo;
#  - la memoria non puo' mai fermare l'analisi (errori solo nel registro).
SCENE_PATH = percorsi.dato(".oggetti_scena.json")
SCENE_LEARN_EVENTS = 3            # eventi «non persona» fermi nello stesso punto con lo stesso aspetto...
SCENE_LEARN_SPAN_S = 2 * 3600     # ...distribuiti su almeno 2 ore...
SCENE_LEARN_WINDOW_S = 24 * 3600  # ...entro 24 ore...
SCENE_LEARN_CHECKS = 6            # ...con almeno 6 controlli periodici nel frattempo...
SCENE_LEARN_PRESENT = 0.8         # ...e la cosa presente in almeno l'80% di quei controlli
SCENE_LEARN_MIN_VOTES = 3         # voti del VLM espressi (tutti non «persona») per un evento che insegna
SCENE_IOU = 0.6                   # stesso punto
SCENE_SAME_LOOK = 0.70            # aspetto uguale all'oggetto
SCENE_TRACK_LOOK = 0.85           # controllo periodico: quasi uguale al controllo prima -> segue la luce che cambia
SCENE_CANDIDATE_LOOK = 0.55       # somiglianza fra gli eventi che insegnano l'oggetto (la luce cambia)
SCENE_PERSIST_LOOK = 0.70         # alla chiusura dell'evento l'oggetto e' ancora li'
SCENE_SCORE_MARGIN = 0.20         # tetto: punteggio massimo visto nell'apprendimento + margine
SCENE_MAX_LOOKS = 16              # aspetti di un candidato
SCENE_HOUR_LOOKS = 24             # aspetti di un oggetto: uno per ora del giorno (piu' quelli fissi dell'apprendimento)
SCENE_LOOK_EVERY_S = 600          # al massimo un aspetto nuovo ogni 10 min
SCENE_CHECK_EVERY_S = 600         # controllo periodico «e' ancora li'?»
SCENE_GONE_CHECKS = 18            # 18 controlli di fila (3 h) nello stesso regime senza l'oggetto -> dimenticato
SCENE_FORGET_S = 48 * 3600        # 48 ore senza mai riconoscerlo -> dimenticato (camera girata, oggetto tolto)
SCENE_PAUSE_S = 900               # pausa dell'analisi oltre 15 min (camera spenta): non conta per le 48 ore
SCENE_INSIDE = 0.7                # pezzo dell'oggetto: riquadro per il 70% dentro la zona dell'oggetto...
SCENE_PIECE_AREA = 0.4            # ...grande almeno il 40% della zona e con punteggio sotto il tetto
SCENE_EXTENT = 0.15               # il rilevamento non esce dalla zona dell'oggetto per piu' del 15% (per lato)
SCENE_STOP_S = 24 * 3600          # dove una persona confermata si e' fermata non si impara per 24 ore
TPL_W, TPL_H = 24, 48
# Scarto degli eventi «non persona» (25/11, richiesta dell'autore: oggetti fissi e animali non si salvano, ma solo quando
# il sistema e' sicuro oltre il 90%; finche' non lo e' si salvano e si presentano in «Da classificare»; dalla
# classificazione in poi si scartano). Un evento NON_CONFERMATO si scarta solo se:
#  - il VLM ha espresso almeno DISCARD_MIN_VOTES voti e MAI «persona», senza nebbia e senza un evento PERSONA collegato
#    (taratura sullo storico del 19-25/11: 191 eventi cosi' guardati uno a uno, nessuna persona riconoscibile; fra gli
#    eventi con anche un solo voto «persona» invece ci sono persone vere -> quelli non si scartano mai);
#  - E in piu' il soggetto e' gia' conosciuto: un oggetto della memoria della scena nello stesso punto con lo stesso
#    aspetto (figura mai spostata), oppure un animale classificato dall'utente con aspetto >= DISCARD_ANIMAL_SIM
#    (prove/taratura_scarto.py: a 0,75 il 3% delle persone e il 53% degli animali; insieme a «nessun voto persona»).
# Gli eventi PERSONA non si scartano mai. Dello scartato resta solo una riga di testo nel registro (tipo «scartato»).
DISCARD_MIN_VOTES = 3
DISCARD_ANIMAL_SIM = 0.75
DISCARD_OBJECT_IOU = 0.3          # stesso punto (anche col riquadro spostato di qualche pixel)...
DISCARD_OBJECT_COVER = 0.4        # ...o il riquadro piu' piccolo coperto per il 40%...
DISCARD_OBJECT_RATIO = (0.5, 2.0)  # ...con grandezza simile (rapporto fra le aree)
# misurato il 21/11 su un oggetto fermo di una telecamera: fra un evento e il successivo 0,89-1,00, dall'infrarosso ai colori
# 0,53, deriva lenta col sole (0,28 dopo 2 ore); una persona messa sopra il riquadro dell'oggetto: -0,13; lo stesso
# oggetto ritagliato 3 px piu' in la' 0,36-0,53 (per questo si confronta la zona fissa dell'oggetto).


def look(img, box):
    """Aspetto del riquadro: ritaglio in grigi 24x48, a media 0 e varianza 1 (indipendente dalla luce generale)."""
    import numpy as np
    try:
        x0, y0, x1, y1 = (int(round(float(v))) for v in box)
        if x1 - x0 < 2 or y1 - y0 < 2:
            return None
        a = np.asarray(img.crop((x0, y0, x1, y1)).convert("L").resize((TPL_W, TPL_H)), dtype=np.float32).ravel()
    except Exception:
        return None
    sd = float(a.std())
    return (a - a.mean()) / sd if sd > 1e-3 else None


def same_look(a, b) -> float:
    import numpy as np
    if a is None or b is None or len(a) != len(b):
        return -1.0
    return float(np.dot(a, b) / len(a))


def infrared(img) -> bool:
    """Immagine all'infrarosso (bianco e nero): quasi nessuna saturazione (come forense.infrared)."""
    try:
        small = img.resize((160, 90)).convert("HSV")
        sat = list(small.getdata(band=1))
        return sum(sat) / len(sat) < 14
    except Exception:
        return False


def drop_scene(found, drop):
    """Toglie i rilevamenti degli oggetti della scena (`drop(s, b)` -> (zona, tetto) oppure None) e poi i loro pezzi:
    riquadri per il 70% dentro la ZONA dell'oggetto, grandi almeno il 40% della zona e con punteggio non sopra il
    tetto. Una persona piccola o sicura dentro la zona resta."""
    kept, gone = [], []
    for s_, b in found:
        z = drop(s_, b)
        if z:
            gone.append(z)
        else:
            kept.append((s_, b))
    if not gone:
        return kept
    return [(s_, b) for s_, b in kept if not any(
        inside_frac(b, zb) >= SCENE_INSIDE and s_ <= cap
        and (b[2] - b[0]) * (b[3] - b[1]) >= SCENE_PIECE_AREA * (zb[2] - zb[0]) * (zb[3] - zb[1])
        for zb, cap in gone)]


def inside_frac(b, k) -> float:
    """Parte del riquadro b che sta dentro k."""
    iw = max(0.0, min(b[2], k[2]) - max(b[0], k[0]))
    ih = max(0.0, min(b[3], k[3]) - max(b[1], k[1]))
    return iw * ih / max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))


# memorie della scena e ultimo fotogramma per camera, riquadro e aspetto della zona degli eventi recenti: servono quando
# l'utente classifica un evento «oggetti» nell'app, per insegnare l'oggetto subito (apprendimento supervisionato)
SCENES: dict[str, "SceneMemory"] = {}
LAST_IMG: dict[str, dict] = {}
EVENT_ZONES: "collections.OrderedDict[str, dict]" = collections.OrderedDict()


CFG: dict = {}     # configurazione del servizio (per ricavare un oggetto dallo spezzone salvato)


def event_zone_from_video(event: str) -> dict | None:
    """Zona di un evento ricavata dallo SPEZZONE REGISTRATO (dopo un riavvio, o evento non piu' in memoria): riquadro e
    fotogramma del primo rilevamento dal registro degli eventi, aspetto calcolato come all'apertura (1920x1080)."""
    try:
        import volti
        from PIL import Image
        row = next((r for r in reversed(registro_eventi.read(CFG, kinds=("esito",))) if r.get("evento") == event), None)
        if not row or not (row.get("file") or {}).get("video") or not (row.get("riquadri") or {}).get("primo"):
            return None
        video = volti.rec_root(CFG) / row["file"]["video"]
        # istante esatto del primo rilevamento nello spezzone (riga del 25/11 in poi), altrimenti stimato al secondo
        off = volti.row_offset(video, row)
        got = next(volti.frames_at(video, [off]), None)
        if got is None:
            return None
        img = Image.fromarray(got[1][:, :, ::-1]).resize((ANALYSIS_W, ANALYSIS_H))
        box = row["riquadri"]["primo"]
        # img: il fotogramma, per prendere l'aspetto sulla zona di un oggetto gia' insegnato nello stesso punto
        return {"box": box, "look": look(img, box), "score": float(row.get("punteggio_max") or 0.6),
                "moved": bool(row.get("spostato")), "ir": infrared(img), "img": img}
    except Exception as e:
        log.warning("oggetto insegnato: zona dallo spezzone non ricavata (%s): %s", event, e)
        return None


def teach_object(camera: str, event: str):
    """Oggetto confermato dall'utente (evento classificato «oggetti» nell'app): la memoria della scena lo impara subito, SOLO da
    cio' che e' stato registrato nell'evento (aspetto della zona al primo rilevamento), mai da cio' che la camera vede
    adesso (21/11 sera, l'autore: alla pressione la luce era gia' cambiata e l'oggetto veniva rifiutato). Se l'evento non e'
    piu' in memoria (riavvio) si ricava dallo spezzone salvato. Solo se nell'evento la figura non si e' mai spostata.
    Restituisce (imparato, testo)."""
    if event.startswith("PRES-"):       # presenza dell'indagine classificata «oggetti» (25/11)
        import indagine_accerta
        z = indagine_accerta.presence_zone(CFG, event)
        if not z:
            return False, "Oggetto non imparato: prova della presenza non trovata."
        if z["moved"]:
            return False, "Oggetto non imparato: la figura si muoveva."
        scene = SCENES.get(camera) or SceneMemory(camera)
        return scene.teach(z["box"], z["look"], z["score"], event, z.get("ir"), z.get("img"))
    z = EVENT_ZONES.get(event)
    if z:
        clip = z.get("clip")            # evento ancora aperto: conta se si e' mosso finora
        z = {**z, "moved": clip.moved if clip is not None else z["moved"],
             "score": clip.max_score if clip is not None else z["score"]}
    else:
        z = event_zone_from_video(event)
    if not z or z.get("look") is None:
        return False, "Oggetto non imparato: spezzone dell'evento non trovato."
    if z["moved"]:
        return False, "Oggetto non imparato: nell'evento la figura si muoveva."
    scene = SCENES.get(camera) or SceneMemory(camera)   # camera non in analisi: direttamente nel file
    return scene.teach(z["box"], z["look"], z["score"], event, z.get("ir"), z.get("img"))


def _same_box(a, b) -> bool:
    return a is not None and b is not None and len(a) == len(b) == 4 and all(abs(float(x) - float(y)) < 1.0 for x, y in zip(a, b))


def _within_zone(box, z) -> bool:
    """Il riquadro non esce dalla zona dell'oggetto per piu' di SCENE_EXTENT per lato (come nel filtro is_object)."""
    w, h = z[2] - z[0], z[3] - z[1]
    return not (box[0] < z[0] - SCENE_EXTENT * w or box[2] > z[2] + SCENE_EXTENT * w
                or box[1] < z[1] - SCENE_EXTENT * h or box[3] > z[3] + SCENE_EXTENT * h)


SCENE_MERGE_JITTER = 3.0          # tremolio del riquadro di D-FINE (3 px fra immagine intera e tasselli)


def _covers_jitter(z, box) -> bool:
    """Un oggetto con zona `z` filtra tutti i rilevamenti a +-3 px da `box` che filtrerebbe un oggetto a parte su `box`
    (stesso punto e dentro la zona, come in is_object)? Solo allora l'insegnamento si unisce all'oggetto."""
    j = SCENE_MERGE_JITTER
    near = [[box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy] for dx in (-j, 0, j) for dy in (-j, 0, j)]
    near += [[box[0] - j, box[1] - j, box[2] + j, box[3] + j], [box[0] + j, box[1] + j, box[2] - j, box[3] - j]]
    return all(iou(b, z) >= SCENE_IOU and _within_zone(b, z) for b in near
               if iou(b, box) >= SCENE_IOU and _within_zone(b, box))


def taught_events(o) -> list[str]:
    """Eventi insegnati dall'utente in un oggetto della scena: lo stesso punto insegnato piu' volte resta UN oggetto
    (revisione 25/11: ogni classificazione «oggetti» creava un doppione che non si dimentica mai)."""
    evs = [str(e["evento"]) for e in o.get("da_utente_eventi") or [] if isinstance(e, dict) and e.get("evento")]
    return evs or ([str(o["da_utente"])] if o.get("da_utente") else [])


def _forget_event(o, event: str) -> str:
    """Toglie un evento insegnato da un oggetto (in memoria o nel file). "" = l'oggetto non c'entra, "via" = era il suo
    unico evento (l'oggetto si toglie), "aggiornato" = tolti l'evento, il suo aspetto e il suo punteggio."""
    if event not in taught_events(o):
        return ""
    rest = [e for e in o.get("da_utente_eventi") or [] if isinstance(e, dict) and e.get("evento") != event]
    if not rest:
        return "via"
    base, bd = o.get("base") or [], o.get("base_da")
    if isinstance(bd, list) and len(bd) == len(base):
        keep = [k for k, e in enumerate(bd) if e != event]
        if keep:
            o["base"], o["base_da"] = [base[k] for k in keep], [bd[k] for k in keep]
        else:       # il suo aspetto era l'unico (quelli degli altri eventi erano quasi uguali): resta, agli altri
            o["base_da"] = [rest[0]["evento"]] * len(base)
    o["da_utente_eventi"] = rest
    o["da_utente"] = str(rest[0]["evento"])
    o["p_max"] = round(max(float(e.get("p_max", o.get("p_max", 0.6))) for e in rest), 3)
    return "aggiornato"


def _forget_event_in(objs: list, event: str) -> tuple[list, bool]:
    keep, changed = [], False
    for o in objs:
        r = _forget_event(o, event)
        changed = changed or bool(r)
        if r != "via":
            keep.append(o)
    return keep, changed


def forget_object(camera: str, event: str | None = None, box=None):
    """Toglie un oggetto della scena: insegnato dall'utente (event: solo quell'evento, l'oggetto resta se ne ha altri) o
    qualsiasi oggetto per riquadro (box). Nella memoria viva della camera se e' in analisi, altrimenti nel file."""
    def apply(objs):
        if event:
            return _forget_event_in(objs, event)
        keep = [o for o in objs if not _same_box(o.get("box"), box)]
        return keep, len(keep) != len(objs)
    scene = SCENES.get(camera)
    if scene is not None:
        with scene.lock:
            scene.objects, changed = apply(scene.objects)
        if changed:
            scene.save(force=True)
            log.info("[%s] oggetto della scena dimenticato (%s)", camera, event or box)
        return changed
    with SceneMemory._file_lock:
        data = json.loads(SCENE_PATH.read_text()) if SCENE_PATH.exists() else {}
        cam = data.get(camera) or {}
        keep, changed = apply(cam.get("oggetti") or [])
        if changed:
            cam["oggetti"] = keep
            tmp = SCENE_PATH.with_name("." + SCENE_PATH.name + ".tmp")
            tmp.write_text(json.dumps(data))
            tmp.replace(SCENE_PATH)
            log.info("[%s] oggetto della scena dimenticato nel file (%s)", camera, event or box)
            return True
    return False


class SceneMemory:
    """Oggetti fermi imparati per telecamera, salvati in CODE/.oggetti_scena.json (sopravvivono ai riavvii)."""

    _file_lock = threading.Lock()

    def __init__(self, name: str):
        self.name = name
        self.lock = threading.RLock()   # filtro (thread del modello), controlli e chiusura degli eventi
        self.objects: list[dict] = []     # {box, base, looks, p_max, ir, learned, last_seen, t_look, gone}
        self.candidates: list[dict] = []  # {box, looks, cur, times, p_max, ir, present, absent}
        self.t_save = 0.0
        self.t_check = 0.0
        self.event_open = False
        self.absorbed = 0
        self.outside = 0
        self.stops: list[list] = []       # [box, ora]: dove una persona confermata si e' fermata (niente apprendimento)
        self._load()
        if self.objects:
            log.info("[%s] oggetti della scena ricordati: %d", name, len(self.objects))

    # ------------------------------------------------------------ file
    def _load(self):
        import numpy as np
        try:
            data = json.loads(SCENE_PATH.read_text())
            data = data.get(self.name, {}) if isinstance(data, dict) else {}
            if not isinstance(data, dict):
                return
        except Exception:
            return

        def arr(v):
            try:
                a = np.asarray(v, dtype=np.float32)
            except Exception:
                return None
            return a if a.shape == (TPL_W * TPL_H,) else None

        def regime(v):
            return v if isinstance(v, bool) else None   # None = non noto (oggetti della prima versione)

        for st in data.get("fermate", []) if isinstance(data.get("fermate"), list) else []:
            try:
                if len(st) == 2 and len(st[0]) == 4:
                    self.stops.append([[float(v) for v in st[0]], float(st[1])])
            except Exception:
                continue
        for key, out in (("oggetti", self.objects), ("candidati", self.candidates)):
            items = data.get(key)
            for o in items if isinstance(items, list) else []:
                try:
                    box = [float(v) for v in o["box"]]
                    if len(box) != 4:
                        continue
                    item = {"box": box, "p_max": float(o.get("p_max", 0.6)), "ir": regime(o.get("ir"))}
                    raw = o.get("looks", [])
                    hours = o.get("ore") if isinstance(o.get("ore"), list) and len(o.get("ore")) == len(raw) else None
                    pairs = [(a, (int(hours[k]) if hours else -1)) for k, a in enumerate(map(arr, raw)) if a is not None]
                    item["looks"] = [a for a, _ in pairs]
                    if key == "oggetti":
                        item["hours"] = [h for _, h in pairs]
                        item["recent"] = arr(o["recente"]) if o.get("recente") is not None else None
                        raw_b = o.get("base", [])
                        bd = o.get("base_da") if isinstance(o.get("base_da"), list) and len(o["base_da"]) == len(raw_b) \
                            else None   # evento che ha dato ogni aspetto (oggetti insegnati piu' volte)
                        pb = [(a, bd[k] if bd else None) for k, a in enumerate(map(arr, raw_b)) if a is not None]
                        item["base"] = [a for a, _ in pb]
                        for k in ("last_seen", "learned", "t_look"):
                            item[k] = float(o.get(k, 0))
                        item["gone"] = int(o.get("gone", 0))
                        if o.get("da_utente"):
                            item["da_utente"] = str(o["da_utente"])
                            evs = o.get("da_utente_eventi")
                            if isinstance(evs, list):
                                item["da_utente_eventi"] = [{"evento": str(e["evento"]),
                                                             "p_max": float(e.get("p_max", item["p_max"]))}
                                                            for e in evs if isinstance(e, dict) and e.get("evento")]
                            if bd is not None:
                                item["base_da"] = [e for _, e in pb]
                        if item["base"]:
                            out.append(item)
                    else:
                        if "present" not in o:
                            continue    # candidato della prima versione (regole meno severe): si riparte da zero
                        item["cur"] = arr(o.get("cur")) if o.get("cur") is not None else None
                        item["times"] = [float(t) for t in o.get("times", [])]
                        item["present"] = int(o.get("present", 0))
                        item["absent"] = int(o.get("absent", 0))
                        if item["looks"] and item["times"]:
                            out.append(item)
                except Exception:
                    continue
        now = time.time()
        saved = data.get("salvato")
        if not isinstance(saved, (int, float)):
            # file scritto prima di «salvato» (fino al 25/11): l'ultimo momento in analisi si ricava dai dati della
            # camera (oggetti imparati da soli, candidati, fermate). Mai la data del file (il primo salvataggio di una
            # camera la rinfresca per tutte) ne' gli oggetti insegnati dall'utente (anche a camera spenta)
            seen = [float(o.get(k, 0)) for o in self.objects if not o.get("da_utente")
                    for k in ("last_seen", "learned", "t_look")]
            seen += [t for c in self.candidates for t in c["times"]] + [st[1] for st in self.stops]
            saved = max(seen, default=0.0) or None
        if isinstance(saved, (int, float)) and now - saved > SCENE_PAUSE_S:
            # camera ferma (non in analisi) dall'ultimo salvataggio: le 48 ore dell'oblio contano solo il tempo in
            # analisi, a camera spenta un oggetto non puo' essere riconosciuto (revisione 25/11). Si sposta solo
            # last_seen: `learned` e' la chiave dell'oggetto nell'archivio degli elementi
            pause = now - float(saved)
            auto = [o for o in self.objects if not o.get("da_utente")]
            for o in auto:
                o["last_seen"] = max(o.get("last_seen", 0), o.get("learned", 0)) + pause
            if auto:
                log.info("[%s] memoria della scena: telecamera ferma per %.1f ore, non contate per l'oblio", self.name,
                         pause / 3600)
        self._forget(now)

    def save(self, force: bool = False):
        now = time.time()
        if not force and now - self.t_save < 60:
            return
        self.t_save = now
        try:
            def ser(a):
                return [round(float(x), 3) for x in a]
            with self.lock:
                objs = [{**{k: val for k, val in o.items() if k not in ("base", "looks", "hours", "recent")},
                         "base": [ser(a) for a in o["base"]], "looks": [ser(a) for a in o["looks"]],
                         "ore": list(o.get("hours", [-1] * len(o["looks"]))),
                         "recente": ser(o["recent"]) if o.get("recent") is not None else None}
                        for o in self.objects]
                stops = [[list(b), t] for b, t in self.stops]
                cands = [{**{k: val for k, val in c.items() if k not in ("looks", "cur")},
                          "looks": [ser(a) for a in c["looks"]],
                          "cur": ser(c["cur"]) if c.get("cur") is not None else None} for c in self.candidates]
            with SceneMemory._file_lock:
                try:
                    data = json.loads(SCENE_PATH.read_text()) if SCENE_PATH.exists() else {}
                    if not isinstance(data, dict):
                        data = {}
                except Exception:
                    data = {}
                # salvato: ora dell'ultimo salvataggio (la pausa fino alla rilettura non conta per l'oblio)
                data[self.name] = {"oggetti": objs, "candidati": cands, "fermate": stops, "salvato": now}
                tmp = SCENE_PATH.with_name("." + SCENE_PATH.name + ".tmp")
                tmp.write_text(json.dumps(data))
                tmp.replace(SCENE_PATH)
        except Exception as e:      # la memoria e' un aiuto: non deve mai fermare l'analisi
            log.warning("[%s] memoria degli oggetti della scena non salvata: %s", self.name, e)

    def person_stop(self, box):
        """Una persona confermata si e' fermata qui (evento fermo con conferma ereditata): per 24 ore niente
        apprendimento in quel punto, anche se poi torna e il VLM non la riconosce."""
        try:
            with self.lock:
                self.stops.append([[round(float(v), 1) for v in box], time.time()])
                self.stops = self.stops[-200:]
            self.save(force=True)
        except Exception as e:
            log.warning("[%s] memoria degli oggetti della scena: %s", self.name, e)

    def near_stop(self, box) -> bool:
        now = time.time()
        with self.lock:
            return any(now - t < SCENE_STOP_S and iou(box, b) >= 0.3 for b, t in self.stops)

    def _forget(self, now: float):
        self.stops = [st for st in self.stops if now - st[1] < SCENE_STOP_S]
        for c in self.candidates:
            c["times"] = [t for t in c["times"] if now - t < SCENE_LEARN_WINDOW_S]
        self.candidates = [c for c in self.candidates if c["times"]]
        for o in list(self.objects):
            if o.get("da_utente"):
                continue        # insegnato dall'utente: si toglie solo con «Dimentica» o annullando la classificazione
            if now - max(o.get("last_seen", 0), o.get("learned", 0)) > SCENE_FORGET_S:
                self.objects.remove(o)
                log.info("[%s] oggetto della scena in %s non riconosciuto da 48 ore: dimenticato", self.name,
                         [int(v) for v in o["box"]])

    # ------------------------------------------------------------ filtro
    def is_object(self, img, score: float, box, cache: dict | None = None):
        """Rilevamento che e' un oggetto della scena: stesso punto, dentro la zona dell'oggetto, stesso aspetto della
        zona, punteggio non sopra il tetto. Restituisce (zona, tetto) per togliere i pezzi, altrimenti None.
        `cache`: aspetti delle zone gia' calcolati per questo fotogramma (uno per oggetto)."""
        try:
            with self.lock:
                cand = [o for o in self.objects if iou(box, o["box"]) >= SCENE_IOU]
                if not cand:
                    return None
                cache = {} if cache is None else cache
                for o in cand:
                    cap = o["p_max"] + SCENE_SCORE_MARGIN
                    if score > cap:
                        continue        # molto piu' «persona» di quanto l'oggetto sia mai stato: non lo assorbe
                    z = o["box"]
                    w, h = z[2] - z[0], z[3] - z[1]
                    if (box[0] < z[0] - SCENE_EXTENT * w or box[2] > z[2] + SCENE_EXTENT * w
                            or box[1] < z[1] - SCENE_EXTENT * h or box[3] > z[3] + SCENE_EXTENT * h):
                        self.outside += 1
                        continue        # sporge dalla zona (es. persona dietro l'oggetto che spunta sopra)
                    k = id(o)
                    if k not in cache:
                        cache[k] = look(img, o["box"])   # la zona dell'oggetto, non il riquadro rilevato
                    lk = cache[k]
                    if lk is None:
                        continue
                    best = max((same_look(lk, v) for v in o["base"] + o["looks"]), default=-1.0)
                    if best < SCENE_SAME_LOOK:
                        continue
                    now = time.time()
                    o["last_seen"], o["gone"] = now, 0
                    # la luce cambia piano piano: un aspetto nuovo al massimo ogni 10 min, mai con un evento aperto,
                    # e solo se somiglia anche all'apprendimento (niente deriva che assorbe qualcos'altro)
                    if (best < 0.9 and not self.event_open and now - o.get("t_look", 0) >= SCENE_LOOK_EVERY_S
                            and max(same_look(lk, b) for b in o["base"]) >= SCENE_CANDIDATE_LOOK):
                        self._add_look(o, lk, now)
                    self.absorbed += 1
                    return list(z), cap
                return None
        except Exception as e:
            log.warning("[%s] filtro degli oggetti della scena: %s", self.name, e)
            return None

    def explains(self, box, img):
        """Evento fermo che e' un oggetto gia' imparato (per lo scarto alla chiusura): stesso punto (IoU >= 0,3 o
        copertura >= 40% con grandezza simile: il riquadro di D-FINE si sposta di qualche pixel), stesso regime, aspetto
        della zona dell'oggetto uguale. Restituisce il riquadro dell'oggetto o None. Grandezza simile (revisione 25/11):
        un riquadro piccolo dentro un oggetto grande (una persona accovacciata nella zona) non e' l'oggetto."""
        try:
            ir = infrared(img)
            with self.lock:
                for o in self.objects:
                    z = o["box"]
                    ix = max(0.0, min(box[2], z[2]) - max(box[0], z[0])) * max(0.0, min(box[3], z[3]) - max(box[1], z[1]))
                    a_box, a_z = (box[2] - box[0]) * (box[3] - box[1]), (z[2] - z[0]) * (z[3] - z[1])
                    small = min(a_box, a_z) or 1.0
                    ratio = a_box / (a_z or 1.0)
                    if iou(box, z) < DISCARD_OBJECT_IOU and not (
                            ix / small >= DISCARD_OBJECT_COVER and DISCARD_OBJECT_RATIO[0] <= ratio <= DISCARD_OBJECT_RATIO[1]):
                        continue
                    if o.get("ir") is not None and o["ir"] != ir:
                        continue
                    lk = look(img, z)
                    if lk is None:
                        continue
                    if max((same_look(lk, v) for v in o["base"] + o["looks"]), default=-1.0) >= SCENE_SAME_LOOK:
                        return [round(float(v), 1) for v in z]
            return None
        except Exception as e:
            log.warning("[%s] oggetti della scena (scarto): %s", self.name, e)
            return None

    @staticmethod
    def _add_look(o, lk, now):
        """Un aspetto per ora del giorno (la luce del sole si ripete ogni giorno alla stessa ora): il giorno dopo
        l'oggetto si ritrova con l'aspetto di quell'ora. `recent` = l'ultimo aspetto, da cui si segue la luce."""
        hours = o.setdefault("hours", [-1] * len(o["looks"]))
        h = time.localtime(now).tm_hour
        if h in hours:
            o["looks"][hours.index(h)] = lk
        else:
            o["looks"].append(lk)
            hours.append(h)
            if len(o["looks"]) > SCENE_HOUR_LOOKS:      # prima via quelli senza ora (prima versione), poi i piu' vecchi
                k = hours.index(-1) if -1 in hours else 0
                del o["looks"][k], hours[k]
        o["recent"] = lk
        o["t_look"] = now

    def check(self, img, now_mono: float):
        """Ogni 10 min: oggetti e candidati sono ancora li'? (anche senza rilevamenti). Segue i cambi lenti di luce;
        conta le assenze solo nello stesso regime (infrarosso/colori) in cui l'oggetto e' stato imparato."""
        if now_mono < self.t_check or not (self.objects or self.candidates):
            return
        self.t_check = now_mono + SCENE_CHECK_EVERY_S
        try:
            ir = infrared(img)
            with self.lock:
                now = time.time()
                for o in list(self.objects):
                    lk = look(img, o["box"])
                    best = max((same_look(lk, v) for v in o["base"] + o["looks"]), default=-1.0)
                    if best >= SCENE_SAME_LOOK:
                        o["gone"], o["last_seen"] = 0, now
                        # cambio lento di luce: quasi uguale all'ultimo aspetto (10 min fa) -> aspetto nuovo. Anche con un
                        # evento aperto (21/11: su una telecamera gli eventi erano continui e la luce non veniva piu'
                        # seguita): una persona davanti all'oggetto cambia la zona di colpo (-0,13), non di poco
                        last = o.get("recent")
                        if last is None:
                            last = o["looks"][-1] if o["looks"] else o["base"][-1]
                        if (now - o.get("t_look", 0) >= SCENE_LOOK_EVERY_S and same_look(lk, last) >= SCENE_TRACK_LOOK
                                and (best < 0.9 or time.localtime(now).tm_hour not in o.get("hours", []))):
                            self._add_look(o, lk, now)
                    elif o.get("ir") is not None and o["ir"] == ir and not o.get("da_utente"):
                        o["gone"] = o.get("gone", 0) + 1
                        if o["gone"] >= SCENE_GONE_CHECKS:
                            self.objects.remove(o)
                            log.info("[%s] oggetto della scena in %s non c'e' piu' (o la telecamera si e' mossa): "
                                     "dimenticato", self.name, [int(v) for v in o["box"]])
                for c in self.candidates:
                    if c.get("ir") is not None and c["ir"] != ir:
                        continue        # altro regime di luce: il controllo non dice niente
                    lk = look(img, c["box"])
                    ref = c["looks"] + ([c["cur"]] if c.get("cur") is not None else [])
                    if max((same_look(lk, v) for v in ref), default=-1.0) >= SCENE_SAME_LOOK:
                        c["present"] = c.get("present", 0) + 1
                        c["cur"] = lk
                    else:
                        c["absent"] = c.get("absent", 0) + 1
                self._forget(now)
                if self.absorbed or self.outside:
                    log.info("[%s] oggetti della scena: %d rilevamenti ignorati negli ultimi 10 min (%d non ignorati "
                             "perche' uscivano dalla zona)", self.name, self.absorbed, self.outside)
                    self.absorbed = self.outside = 0
            self.save(force=True)
        except Exception as e:
            log.warning("[%s] controllo degli oggetti della scena: %s", self.name, e)

    # ------------------------------------------------------------ apprendimento
    def teach(self, box, ref_look, p_max: float, event: str, ir=None, img=None):
        """Apprendimento supervisionato (21/11): l'utente ha classificato l'evento come oggetto sempre li'. Si impara
        subito con l'aspetto della zona REGISTRATO nell'evento: viene riconosciuto quando la zona torna com'era (per un
        oggetto che si vede solo con una luce accesa: con quella luce), con le solite protezioni del filtro (tetto di
        punteggio, zona, aspetto). Non si dimentica da solo; si toglie con «Dimentica» o annullando la classificazione.
        Lo stesso punto gia' insegnato dall'utente non crea un doppione (25/11): l'evento si aggiunge all'oggetto, con il
        suo aspetto solo se nuovo; annullare la classificazione toglie solo quell'evento. Si unisce SOLO se l'aspetto si puo' prendere sulla
        zona dell'oggetto, cioe' quella che il filtro confronta (revisione 25/11: l'aspetto sul riquadro dell'evento,
        spostato di 4-6 px, non combaciava piu' e l'oggetto continuava a scattare): riquadro uguale (`ref_look`) o
        fotogramma dell'evento (`img`: aspetto ricalcolato sulla zona dell'oggetto); e l'oggetto unito deve filtrare i
        rilevamenti a +-3 px come un oggetto a parte (`_covers_jitter`). Altrimenti oggetto a parte, come prima."""
        try:
            if ref_look is None:
                return False, "Oggetto non imparato: aspetto dell'evento non disponibile."
            now = time.time()
            box = [round(float(v), 1) for v in box]
            p_max = round(float(p_max), 3)
            ir = ir if isinstance(ir, bool) else None
            with self.lock:
                if any(event in taught_events(o) for o in self.objects):
                    return True, "Oggetto gia' imparato da questo evento."
                same, same_lk = None, None
                for o in sorted((o for o in self.objects if o.get("da_utente") and o.get("ir") == ir
                                 and iou(o["box"], box) >= SCENE_IOU and _covers_jitter(o["box"], box)),
                                key=lambda o: -iou(o["box"], box)):
                    if _same_box(o["box"], box):
                        same, same_lk = o, ref_look
                        break
                    if img is not None and same is None:
                        lk = look(img, o["box"])        # zona dell'oggetto nel fotogramma dell'evento
                        if lk is not None:
                            same, same_lk = o, lk
                if same is not None:
                    evs = same.get("da_utente_eventi") or [{"evento": same["da_utente"], "p_max": same["p_max"]}]
                    if len(same.get("base_da") or []) != len(same["base"]):
                        same["base_da"] = [same["da_utente"]] * len(same["base"])
                    if max((same_look(same_lk, v) for v in same["base"]), default=-1.0) < 0.9:
                        same["base"].append(same_lk)        # aspetto nuovo (altra luce): riconosciuto anche cosi'
                        same["base_da"].append(event)
                    same["da_utente_eventi"] = evs + [{"evento": event, "p_max": p_max}]
                    same["p_max"] = round(max(same["p_max"], p_max), 3)
                    same["last_seen"], same["gone"] = now, 0
                else:
                    self.objects.append({"box": box, "base": [ref_look], "looks": [], "hours": [], "recent": ref_look,
                                         "p_max": p_max, "ir": ir, "learned": now, "last_seen": now, "t_look": now,
                                         "gone": 0, "da_utente": event})
            self.save(force=True)
            log.warning("[%s] oggetto della scena insegnato dall'utente in %s (evento %s, dallo spezzone registrato%s): "
                        "non conta piu' come persona", self.name, [int(v) for v in box], event,
                        f"; stesso punto di un oggetto gia' insegnato, ora {len(taught_events(same))} eventi"
                        if same is not None else "")
            return True, "Imparato come oggetto fermo dallo spezzone dell'evento: non fara' piu' scattare la sorveglianza (si toglie con «Dimentica» o annullando la classificazione)."
        except Exception as e:
            log.warning("[%s] oggetto insegnato non imparato: %s", self.name, e)
            return False, f"Oggetto non imparato: {e}"

    def forget_taught(self, event: str):
        with self.lock:
            self.objects, changed = _forget_event_in(self.objects, event)
        if changed:
            self.save(force=True)
            log.info("[%s] oggetto della scena insegnato dall'utente dimenticato (evento %s)", self.name, event)

    def learn(self, box, img, p_max: float):
        """Evento che ha superato tutte le condizioni (vedi finish): un passo verso l'oggetto. `img` = fotogramma alla
        chiusura, con l'oggetto ancora li'."""
        try:
            with self.lock:
                self._learn(box, img, p_max)
            self.save(force=True)
        except Exception as e:
            log.warning("[%s] apprendimento degli oggetti della scena: %s", self.name, e)

    def _learn(self, box, img, p_max):
        now = time.time()
        self._forget(now)
        ir = infrared(img)
        for c in self.candidates:
            if iou(box, c["box"]) < SCENE_IOU or (c.get("ir") is not None and c["ir"] != ir):
                continue
            lk = look(img, c["box"])        # stessa zona del candidato
            ref = c["looks"] + ([c["cur"]] if c.get("cur") is not None else [])
            if max((same_look(lk, v) for v in ref), default=-1.0) < SCENE_CANDIDATE_LOOK:
                continue
            if now - c["times"][-1] >= 60:      # un evento per volta (non due chiusure dello stesso momento)
                c["times"].append(now)
                c["looks"] = (c["looks"] + [lk])[-SCENE_MAX_LOOKS:]
            c["cur"] = lk
            c["p_max"] = max(c["p_max"], float(p_max))
            checks = c.get("present", 0) + c.get("absent", 0)
            span = c["times"][-1] - c["times"][0]
            if (len(c["times"]) < SCENE_LEARN_EVENTS or span < SCENE_LEARN_SPAN_S or checks < SCENE_LEARN_CHECKS
                    or c.get("present", 0) < SCENE_LEARN_PRESENT * checks):
                return
            self.candidates.remove(c)
            # gia' imparato (stesso punto, stesso regime, aspetto compatibile): gli eventi convalidati ne arricchiscono
            # gli aspetti invece di creare un doppione
            known = next((o for o in self.objects if iou(o["box"], c["box"]) >= SCENE_IOU
                          and o.get("ir") in (None, c.get("ir")) and
                          max(same_look(v, b) for v in c["looks"] for b in o["base"]) >= SCENE_CANDIDATE_LOOK), None)
            if known is not None:
                for v in c["looks"][-4:]:
                    self._add_look(known, v, now)
                known["p_max"] = round(max(known["p_max"], c["p_max"]), 3)
                known["last_seen"], known["gone"] = now, 0
                return
            self.objects.append({"box": [round(float(v), 1) for v in c["box"]], "base": c["looks"][-8:],
                                 "looks": [], "hours": [], "recent": c["looks"][-1], "p_max": round(c["p_max"], 3),
                                 "ir": c.get("ir"), "learned": now,
                                 "last_seen": now, "t_look": now, "gone": 0})
            log.warning("[%s] oggetto della scena imparato in %s (%s; %d eventi «non persona» in %.1f ore, presente in "
                        "%d controlli su %d): non conta piu' come persona", self.name, [int(v) for v in c["box"]],
                        "infrarosso" if c.get("ir") else "colori", len(c["times"]), span / 3600,
                        c.get("present", 0), checks)
            return
        lk = look(img, box)
        if lk is None:
            return
        self.candidates.append({"box": [round(float(v), 1) for v in box], "looks": [lk], "cur": lk, "times": [now],
                                "p_max": float(p_max), "ir": ir, "present": 0, "absent": 0})


# --------------------------------------------------------------------------- filtro nebbia
# Nebbia illuminata dall'infrarosso = velo grigio uniforme: il contrasto locale crolla. Misurato il 20/11 (una telecamera
# esterna): nebbia 0,02-0,04; scene limpide e foschia leggera di giorno 0,08-0,17. Con la nebbia D-FINE vedeva una
# persona in un elemento fermo dell'edificio (0,53-0,75) e il VLM confermava: 4 falsi allarmi in 5 minuti.
FOG_ENTER, FOG_EXIT = 0.06, 0.075   # isteresi: si accende sotto FOG_ENTER, si spegne sopra FOG_EXIT
FOG_EVERY_S = 5.0


def fog_metric(img) -> float:
    """Contrasto locale mediano (deviazione / media in blocchi 16x16 su 480x270, senza la riga dell'orologio)."""
    import numpy as np
    a = np.asarray(img.convert("L").resize((480, 270)), dtype=np.float32)[20:]
    h, w = a.shape
    b = a[:h // 16 * 16, :w // 16 * 16].reshape(h // 16, 16, w // 16, 16).transpose(0, 2, 1, 3).reshape(-1, 256)
    return float(np.median(b.std(1) / (b.mean(1) + 1)))


class FogFilter:
    """telecamere[i].filtro_nebbia = {modalita: acceso | spento | automatico, sensibilita: 0..1}.
    Attivo: soglia di confidenza piu' alta, oggetto fisso sempre controllato e con un tetto di punteggio piu' alto
    (cio' che non si muove non conta anche se il modello e' piu' sicuro), con sensibilita' alta un voto VLM in piu'.
    Automatico: si accende da solo quando la misura (media mobile ~1 min) dice nebbia."""

    def __init__(self, cam: dict, name: str):
        fn = cam.get("filtro_nebbia") or {}
        self.name = name
        self.mode = str(fn.get("modalita", "automatico"))
        self.s = min(1.0, max(0.0, float(fn.get("sensibilita", 0.5))))
        self.level: float | None = None
        self.auto_on = False
        self.t_next = 0.0
        self.t_log = 0.0
        if self.mode != "spento":
            log.info("[%s] filtro nebbia %s, sensibilita' %.2f", name, self.mode, self.s)

    @property
    def active(self) -> bool:
        return self.mode == "acceso" or (self.mode == "automatico" and self.auto_on)

    def update(self, img, now: float):
        if self.mode == "spento" or now < self.t_next:
            return
        self.t_next = now + FOG_EVERY_S
        m = fog_metric(img)
        self.level = m if self.level is None else 0.9 * self.level + 0.1 * m
        if self.mode != "automatico":
            return
        was = self.auto_on
        if not was and self.level < FOG_ENTER:
            self.auto_on = True
        elif was and self.level > FOG_EXIT:
            self.auto_on = False
        if self.auto_on != was:
            log.info("[%s] %s (contrasto %.3f): filtro nebbia %s", self.name,
                     "nebbia rilevata" if self.auto_on else "nebbia finita", self.level,
                     "attivo" if self.auto_on else "spento")
        if now >= self.t_log:   # per tarare le soglie: una riga ogni 10 minuti
            self.t_log = now + 600
            log.info("[%s] misura nebbia: contrasto %.3f (nebbia sotto %.3f)%s", self.name, self.level, FOG_ENTER,
                     ", filtro attivo" if self.auto_on else "")

    def threshold(self, base: float) -> float:
        return max(base, 0.5 + 0.2 * self.s) if self.active else base

    def fixed_cap(self, base: float) -> float:
        return max(base, 0.65 + 0.30 * self.s) if self.active else base

    def min_votes(self, base: int) -> int:
        return base + 1 if self.active and self.s >= 0.75 else base


def merge_boxes(found, iou_max=0.5, inside_max=0.7):
    """Toglie i doppioni (stessa persona vista nell'intero e in uno o piu' tasselli, o tagliata
    al bordo di un tassello): tiene il riquadro col punteggio piu' alto."""
    keep = []
    for s, b in sorted(found, key=lambda x: -x[0]):
        area = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
        dup = False
        for _, k in keep:
            iw = max(0.0, min(b[2], k[2]) - max(b[0], k[0]))
            ih = max(0.0, min(b[3], k[3]) - max(b[1], k[1]))
            inter = iw * ih
            ka = max(1e-6, (k[2] - k[0]) * (k[3] - k[1]))
            if inter / (area + ka - inter) > iou_max or inter / min(area, ka) > inside_max:
                dup = True
                break
        if not dup:
            keep.append((s, b))
    return keep


_detector = None
_detector_lock = threading.Lock()


_detector_by_preview = False  # caricato solo per l'anteprima della Live view: si scarica quando finisce


# un solo caricamento di modelli transformers alla volta nel processo: il caricamento NON e' sicuro fra thread (inizia i
# pesi su un dispositivo «meta» globale). Il 21/11 sera D-FINE caricato insieme ai modelli del riconoscimento dell'aspetto
# (fisionomia.preload) e' fallito: «Cannot copy out of meta tensor», riconoscimento spento su una telecamera.
MODEL_LOAD_LOCK = threading.RLock()


def get_detector(cfg: dict, preview: bool = False) -> PersonDetector:
    global _detector, _detector_by_preview
    with _detector_lock:
        if _detector is None:
            rc = cfg.get("riconoscimento", {})
            _detector = PersonDetector(rc.get("modello", MODEL_DEFAULT), rc.get("dispositivo", "mps"))
            _detector_by_preview = preview
        elif not preview:
            _detector_by_preview = False  # serve anche alla sorveglianza: resta caricato
        return _detector


def release_preview_detector():
    """Scarica il modello se era stato caricato solo per l'anteprima e nessuno lo usa piu'."""
    global _detector, _detector_by_preview
    with _detector_lock:
        if _detector is None or not _detector_by_preview or _detector.streams > 0:
            return
        _detector.close()
        torch = _detector.torch
        _detector, _detector_by_preview = None, False
    try:
        import gc
        gc.collect()
        if torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:
        pass
    log.info("modello scaricato (era caricato solo per l'anteprima della Live view)")


# --------------------------------------------------------------------------- verifica VLM
VLM_DEFAULT = "mlx-community/Qwen4-35B-A3B-8bit"   # dal 4/12 il modello condiviso con la chat (prima Qwen3-VL 8B)
VLM_PROMPT = ("These two images come from an outdoor security camera at night (infrared, black and white; "
              "people close to the infrared light can look like bright white silhouettes). Image 1 is the whole "
              "scene: a red rectangle marks a detected object. Image 2 is a zoom on the red rectangle. "
              "What is inside the red rectangle? Answer with exactly one word: person, animal, or other.")


class VlmVerifier:
    """Seconda verifica: giudica un singolo rilevamento, 'person', 'animal' o 'other'.
    Usato a voti su piu' fotogrammi dello stesso evento (un fotogramma da solo sbaglia spesso
    con persone lontane o sovraesposte dall'IR). Le immagini restano in memoria.
    Dal 4/12 il modello e' quello CONDIVISO con la chat (modello_condiviso.py: Qwen4 35B-A3B, un solo server nel
    programma, 3 richieste in parallelo); prima Qwen3-VL 8B caricato qui. Confronto del 4/12 su 217 immagini
    classificate dall'autore: persone 100/100 per entrambi, oggetti/animali presi per persone 14/117 contro 27/117."""

    def __init__(self, model_id: str = VLM_DEFAULT):
        import modello_condiviso
        self.m = modello_condiviso.get()
        self.m.need("verifica", True)       # si carica anche prima che le telecamere si registrino
        t0 = time.time()
        while not self.m.wait_ready(1.0):
            if self.m.error and self.m.proc is None:
                self.m.need("verifica", False)
                raise RuntimeError(self.m.error)
            if time.time() - t0 > modello_condiviso.CARICAMENTO_MAX_S + 30:
                self.m.need("verifica", False)
                raise RuntimeError("il modello condiviso non e' pronto")
        self.m.need("verifica", False)      # da qui lo tengono acceso le telecamere registrate (need «cam:…»)
        self.lock = threading.Lock()
        log.info("seconda verifica: modello condiviso %s pronto", self.m.repo)

    def ask(self, images: list, text: str, max_tokens: int) -> str:
        """Domanda al modello condiviso (anche l'analisi del mattino dell'indagine). Errori -> eccezione."""
        if self.m.switching:
            # cambio di modello dalle Impostazioni: il voto aspetta il modello nuovo (non e' un guasto)
            t0 = time.time()
            while self.m.switching and time.time() - t0 < 120:
                time.sleep(0.5)
        if not self.m.ready:
            # riavviato dal controllo del programma: si aspetta un poco, poi il voto fallisce (conta nei voti falliti)
            if not self.m.wait_ready(20):
                raise RuntimeError("modello condiviso non pronto")
        return self.m.ask(images, text, max_tokens, timeout=40)

    def vote(self, img, box) -> str:
        from PIL import ImageDraw
        full = img.copy()
        ImageDraw.Draw(full).rectangle(box, outline=(255, 0, 0), width=5)
        full = full.resize((1280, 720))
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        side = max(max(box[2] - box[0], box[3] - box[1]) * 2.0, 200)
        crop = img.crop((max(0, cx - side / 2), max(0, cy - side / 2),
                         min(img.width, cx + side / 2), min(img.height, cy + side / 2)))
        crop = crop.resize((512, max(1, int(512 * crop.height / crop.width))))
        txt = self.ask([full, crop], VLM_PROMPT, 5).lower()
        return "person" if "person" in txt else "animal" if "animal" in txt else "other"


_verifier = None
_verifier_retry = False     # caricamento fallito: un thread riprova ogni VLM_RETRY_S (prima non si riprovava mai)
VLM_RETRY_S = 300
# senza la seconda verifica nessuna persona e' confermata: l'estraneo non scatta affatto (l'accecamento si')
# messaggi come funzioni: tradotti al momento dell'invio, nella lingua del programma
def VLM_DOWN_TEXT() -> str:  # noqa: N802
    return t("⚠️ Il riconoscimento delle persone non funziona: finché non torna NON arrivano gli avvisi di «Estraneo nella proprietà» (né foto, né Alexa, né allarme, né automazioni). L'avviso «Telecamera accecata o oscurata» resta attivo. Riprovo da solo ogni 5 minuti.")  # noqa: E501


def VLM_BACK_TEXT() -> str:  # noqa: N802
    return t("✅ Riconoscimento delle persone di nuovo attivo: gli avvisi di «Estraneo nella proprietà» tornano normali.")


# frasi di base degli annunci Alexa (= alexaPhraseDefaults in tray/AlexaUI.swift): se la frase del config e' vuota o
# e' ancora quella di base italiana, alexa.event_phrase usa la frase di base nella lingua del programma
ALEXA_BASE = {"estraneo": "Attenzione: estraneo nella proprietà, {camera}, alle {ora}",
              "accecamento": "Attenzione: telecamera {camera} accecata alle {ora}"}


def blinding_label(kind: str) -> str:
    """Tipo di accecamento a parole, nella lingua del programma (= sabotaggio.describe)."""
    import sabotaggio
    return {"abbagliamento": t("abbagliamento (luce diretta nell'obiettivo)"),
            "oscuramento": t("oscuramento (obiettivo coperto o immagine nera)"),
            "sfocatura": t("sfocatura (obiettivo spruzzato o coperto)")}.get(kind) or sabotaggio.describe(kind)
_vote_fail = {"n": 0}       # voti falliti di fila (tutte le camere): con un modello guasto ogni evento resta non confermato


def _vlm_tell(cfg: dict, text: str):
    """Avviso sulla seconda verifica: un solo messaggio, a chi ha i comandi, solo con le notifiche Telegram attive."""
    try:
        if telegram.configured(cfg):
            telegram.send_text(cfg, text, need="comandi")
    except Exception as e:
        log.warning("Telegram: avviso sulla seconda verifica non inviato: %s", e)


def _vlm_retry(cfg: dict, model_id: str):
    global _verifier, _verifier_retry
    n = 1
    while True:
        time.sleep(VLM_RETRY_S)
        n += 1
        try:
            v = VlmVerifier(model_id)
        except Exception as e:
            log.error("seconda verifica ancora non caricata (tentativo %d): %s; riprovo fra 5 minuti", n, e)
            continue
        with _detector_lock:
            _verifier, _verifier_retry = v, False
        log.warning("seconda verifica di nuovo disponibile (tentativo %d): i prossimi eventi hanno di nuovo i voti, "
                    "allarme e automazioni tornano attivi", n)
        _vlm_tell(cfg, VLM_BACK_TEXT())
        return


def get_verifier(cfg: dict):
    """Seconda verifica (modello condiviso, Qwen4). Se il caricamento fallisce (es. memoria occupata da un altro programma) si riprova
    ogni 5 minuti in sottofondo; gli eventi aperti dopo il nuovo caricamento hanno di nuovo i voti (revisione 25/11:
    prima si restava senza verifica, cioe' senza allarme e automazioni, fino al riavvio e senza avviso)."""
    global _verifier, _verifier_retry
    vc = cfg.get("verifica_vlm", {})
    if not vc.get("attiva", False):
        return None
    model_id = vc.get("modello", VLM_DEFAULT)
    with _detector_lock:
        if _verifier is not None or _verifier_retry:
            return _verifier
        try:
            _verifier = VlmVerifier(model_id)
            return _verifier
        except Exception as e:
            _verifier_retry = True
            log.exception("modello di verifica non caricato: %s", e)
            log.error("seconda verifica (persona o animale) non caricata: eventi senza voti, allarme e automazioni non "
                      "scattano finche' non torna; riprovo ogni 5 minuti")
    _vlm_tell(cfg, VLM_DOWN_TEXT())
    threading.Thread(target=_vlm_retry, args=(cfg, model_id), daemon=True, name="verifica-riprova").start()
    return None


class EventVote:
    """Voti del VLM su fotogrammi distribuiti nell'evento; verdetto PERSONA con >= voti_minimi.

    I voti sono QUELLI DI IERI (6dab886, collaudati sul campo): fotogrammi_max voti sul riquadro col punteggio piu' alto
    ogni intervallo_secondi, conferma con voti_persona_minimi «person». Il 21/11 sono stati provati e TOLTI (sei
    revisioni avversarie, rigioco degli eventi veri): voti per figura/tracce, voti dopo i primi su punti nuovi, figura
    seguita e mantenimento: con la latenza vera del VLM (~2 s a voto) perdevano persone che camminano e facevano
    confermare oggetti fermi accanto a insetti. Limite che resta come ieri: chi entra in un evento gia' aperto da tempo
    (cane, oggetto) dopo i primi voti non viene votato finche' l'evento non si chiude e se ne apre un altro."""

    def __init__(self, verifier: VlmVerifier, name: str, vc: dict, parents=()):
        self.verifier, self.name = verifier, name
        # eventi chiusi da poco (entro eredita_conferma_secondi): stesso "incidente" se uno e' PERSONA. Piu' d'uno
        # (21/11): un evento fermo altrove nel mezzo non spezza piu' l'eredita' della persona vera
        self.parents = [p for p in parents if p is not None]
        self.parent = self.parents[-1] if self.parents else None
        self.inherit_ok = True          # False: evento fermo lontano dalla persona -> niente eredita' (deciso in finish)
        self.decided = threading.Event()  # fixed / inherit_ok decisi (gli eventi successivi lo aspettano)
        self.t_start = self.t_end = None
        self.ref_box = self.last_box = None   # primo e ultimo riquadro principale dell'evento
        self._person = None
        self.final = False              # verdetto gia' atteso una volta (le catene non riaspettano 60 s ogni volta)
        # impostato alla chiusura dal filtro "oggetto fisso": annulla il voto proprio del VLM, ma non
        # l'eredita' (persona ferma subito dopo un evento confermato, es. una persona rimasta immobile)
        self.fixed = False
        self.on_confirm = None  # chiamata (dal thread del VLM) quando i voti confermano una persona
        # fotogramma piu' evidente fra quelli votati "person": (punteggio, area, img, riquadro); diventa la foto
        # dell'evento alla conferma (prima era il primo fotogramma, che poteva mostrare solo un cane)
        self.best = None
        # posizione ATTUALE della persona confermata: i fotogrammi votati sono seguiti fotogramma per fotogramma mentre
        # il VLM vota (~2 s), cosi' alla conferma si sa dove la persona e' adesso, e poi si continua a seguirla. Serve
        # all'eredita' degli eventi fermi (persona che si ferma dove e' arrivata) e alle automazioni.
        self.person_box = None
        self.max_frames = int(vc.get("fotogrammi_max", 6))
        self.min_votes = int(vc.get("voti_persona_minimi", 2))
        self.gap = float(vc.get("intervallo_secondi", 0.5))
        self.queue: collections.deque = collections.deque()
        self.sent, self.t_last = 0, -1e9
        self.pending: list[dict] = []   # fotogrammi votati: {"box": riquadro votato, "now": dove e' adesso}
        # ritagli (BGR) delle figure votate «person»: servono al riconoscimento delle persone note alla conferma
        self.person_crops: list = []
        self.watch_late = False         # acceso da known_now quando le notifiche sono state silenziate
        # dopo la conferma: ritaglio della figura principale ogni 2 s (gli ultimi 4), per ricontrollare alla chiusura
        # che chi resta nell'evento sia ancora la persona nota (revisione del 21/11: intruso nello stesso evento)
        self.late_crops: collections.deque = collections.deque()   # da valutare (thread late_check)
        # (21/11 sera) ultimi ritagli della figura principale PRIMA della conferma: i voti sono sui primi fotogrammi
        # (persona che entra, piccola o tagliata), alla conferma la persona e' di solito piu' grande e intera
        self.recent_crops: collections.deque = collections.deque(maxlen=3)
        self.t_recent = -1e9
        # (21/11 sera, l'autore: «meno frettoloso») dopo la conferma, se le notifiche potrebbero essere silenziate, si osserva
        # la figura per qualche secondo e si tengono solo i ritagli buoni (grande, intera, nitida, lontana dai bordi)
        self.observing = False
        self.obs_crops: list = []
        self.t_obs = -1e9
        # (21/11 sera, l'autore: la foto su Telegram mostrava la sagoma tagliata dei primi fotogrammi) vista piu' completa
        # della persona fra TUTTI i fotogrammi dell'evento: (chiave di qualita', punteggio, immagine, riquadro)
        self.view = None
        self.t_view = -1e9
        self.late_fail = None           # motivo per togliere il silenzio (prima figura non riconosciuta dopo la conferma)
        self.late_pending = 0
        self.late_wake = threading.Event()
        self.t_late = -1e9
        self.votes = collections.Counter()
        self.t0 = time.monotonic()
        self.confirmed_after = None
        self.wake = threading.Event()
        self.closing = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    @staticmethod
    def _nearest(boxes, ref):
        near = [b for _, b in boxes if near_box(b, ref)]
        if not near:
            return None
        return min(near, key=lambda b: abs(b[0] + b[2] - ref[0] - ref[2]) + abs(b[1] + b[3] - ref[1] - ref[3]))

    def offer(self, t, img, boxes):
        if not boxes:
            return
        try:
            if t - self.t_view >= 0.2:
                self.t_view = t
                self._update_view(img, boxes)
        except Exception:
            pass
        try:        # segue dove sono adesso le figure votate (e la persona confermata): 0,2 s fra un fotogramma e l'altro
            if self.confirmed_after is not None:
                if self.person_box is not None:
                    self.person_box = self._nearest(boxes, self.person_box) or self.person_box
                if self.watch_late and t - self.t_late >= 2.0 and self.late_fail is None:
                    self.t_late = t
                    self.late_pending += 1
                    self.late_crops.append(person_crop(img, max(boxes)[1]))
                    self.late_wake.set()
            else:
                for it in self.pending[-self.max_frames:]:
                    it["now"] = self._nearest(boxes, it["now"]) or it["now"]
        except Exception:
            pass
        try:
            if self.confirmed_after is None and t - self.t_recent >= 0.4:
                self.t_recent = t
                self.recent_crops.append(person_crop(img, max(boxes)[1]))
            if self.observing and t - self.t_obs >= 0.3:
                b = max(boxes)[1]
                q = crop_score(img, b)
                if q is not None:
                    self.t_obs = t
                    self.obs_crops.append((q, person_crop(img, b)))
        except Exception:
            pass
        if self.sent >= self.max_frames or t - self.t_last < self.gap or self.confirmed_after is not None:
            return
        self.sent += 1
        self.t_last = t
        score, box = max(boxes)
        it = {"box": box, "now": box}
        self.pending.append(it)
        self.queue.append((img, box, score, it))
        self.wake.set()

    def _update_view(self, img, boxes):
        """Vista migliore della persona: solo figure vicine a quelle votate o alla persona confermata; prima le sagome
        intere (non tagliate dai bordi), poi le piu' grandi e nitide; se nessuna e' intera, la piu' grande."""
        refs = [it["now"] for it in self.pending[-self.max_frames:]]
        if self.person_box is not None:
            refs.append(self.person_box)
        for score, b in boxes:
            if refs and not any(near_box(b, r) for r in refs):
                continue
            q = crop_score(img, b)
            key = (1, q) if q is not None else (0, (b[3] - b[1]) / 300)
            if self.view is None or key > self.view[0]:
                # tutte le persone di quel fotogramma: nella foto si riquadrano tutte (21/11 sera, due persone insieme:
                # c'era il riquadro solo sulla persona principale)
                self.view = (key, score, img, b, list(boxes))

    def _run(self):
        while True:
            self.wake.wait(1)
            self.wake.clear()
            while self.queue:
                img, box, score, it = self.queue.popleft()
                try:
                    v = self.verifier.vote(img, box)
                except Exception as e:
                    log.warning("[%s] verifica VLM fallita: %s", self.name, e)
                    _vote_fail["n"] += 1
                    if _vote_fail["n"] == 3:
                        log.error("seconda verifica: 3 voti falliti di fila, gli eventi restano non confermati (niente "
                                  "allarme ne' automazioni) finche' non torna a rispondere")
                    continue
                if _vote_fail["n"] >= 3:
                    log.warning("seconda verifica: di nuovo un voto riuscito dopo %d falliti", _vote_fail["n"])
                _vote_fail["n"] = 0
                self.votes[v] += 1
                log.info("[%s] voto VLM %d: %s", self.name, sum(self.votes.values()), v)
                if v == "person":
                    try:
                        self.person_crops.append(person_crop(img, box))
                    except Exception:
                        pass
                    area = (box[2] - box[0]) * (box[3] - box[1])
                    if self.best is None or (score, area) > self.best[:2]:
                        self.best = (score, area, img, box)
                if self.confirmed_after is None and self.votes["person"] >= self.min_votes:
                    self.person_box = it["now"]     # dove la persona votata e' adesso
                    self.confirmed_after = time.monotonic() - self.t0
                    log.info("[%s] PERSONA CONFERMATA dal VLM dopo %.1f s (voti %s)", self.name,
                             self.confirmed_after, dict(self.votes))
                    self.queue.clear()
                    if self.on_confirm:
                        try:
                            self.on_confirm()
                        except Exception as e:
                            log.warning("[%s] notifica alla conferma fallita: %s", self.name, e)
            if self.closing and not self.queue:
                return

    def late_check(self, recognize, threshold: float = 0.8):
        """Thread acceso quando le notifiche sono silenziate: ogni ritaglio preso dopo la conferma (uno ogni 2 s) e'
        confrontato SUBITO con le persone note; il primo non riconosciuto (o non valutabile) toglie il silenzio."""
        while self.late_fail is None:
            self.late_wake.wait(1)
            self.late_wake.clear()
            while self.late_crops and self.late_fail is None:
                c = self.late_crops.popleft()
                try:
                    r = recognize(c)
                except Exception as e:
                    r, err = None, e
                else:
                    err = None
                if r is None:
                    self.late_fail = f"figura dopo la conferma non valutabile{f' ({err})' if err else ''}"
                elif r["probabilita"] < threshold:
                    self.late_fail = f"figura dopo la conferma non riconosciuta ({100 * r['probabilita']:.0f}%)"
                self.late_pending -= 1
            if self.closing and not self.late_crops:
                return

    def verdict(self, timeout=60.0) -> str:
        self.closing = True
        self.wake.set()
        if not self.final:
            self.thread.join(timeout)
            self.final = True
        return "PERSONA" if self.confirmed_after is not None else "NON_CONFERMATO"

    def own_person(self) -> bool:
        self.decided.wait(90)
        return self.verdict() == "PERSONA" and not self.fixed

    def person(self) -> bool:
        """PERSONA per voto proprio o ereditata da un evento confermato nello stesso incidente."""
        if self._person is not None:
            return self._person
        res = self.own_person() or (self.inherit_ok and any(p.person() for p in self.parents))
        if self.decided.is_set() and not self.thread.is_alive():
            self._person = res      # definitivo: la catena non si ricalcola a ogni evento
        return res

    def describe(self) -> str:
        if self.verdict() == "PERSONA" and not self.fixed:
            return f"PERSONA voti {dict(self.votes)}"
        if self.person():
            return f"PERSONA ereditata dall'evento precedente (voti propri {dict(self.votes)}" + \
                (", oggetto fisso)" if self.fixed else ")")
        if self.fixed:
            return f"NON_CONFERMATO oggetto fisso (voti {dict(self.votes)})"
        return f"NON_CONFERMATO voti {dict(self.votes)}"


_centrale = {"t": -1e9, "v": None, "started": False}
_centrale_lock = threading.Lock()


def start_centrale_poll(cfg: dict):
    """UN solo lettore dello stato della centrale per tutto il servizio (persone note): ogni 20 s, mai mentre e' in
    corso una procedura d'allarme (l'SOS non deve trovare la centrale occupata)."""
    with _centrale_lock:
        if _centrale["started"]:
            return
        _centrale["started"] = True

    def run():
        failed = False
        while True:
            al = alarm.get(cfg)
            if not getattr(al, "sending", False):
                try:
                    d = al._device()
                    v = str(((d.status() or {}).get("dps") or {}).get(str(alarm.DP_MODE)) or "") or None
                except Exception:
                    v = None
                if (v is None) != failed:        # nel registro solo i cambi
                    failed = v is None
                    log.info("persone note: stato della centrale %s", "non letto" if failed else "di nuovo letto")
                _centrale.update(t=time.monotonic(), v=v)
            time.sleep(20)
    threading.Thread(target=run, daemon=True, name="centrale-persone-note").start()


MULTI_MIN_FRAMES = 3     # piu' persone solo se la seconda figura c'e' in almeno 3 fotogrammi (21/11: un falso
                         # rilevamento di un fotogramma, 0,50 alto 67 px, bloccava il silenzio)


OBS_MIN_CROPS = 6        # osservazione: ritagli raccolti (in almeno OBS_MIN_SPAN secondi) prima di decidere
OBS_MIN_SPAN = 1.5
OBS_BEST = 4             # per decidere si usano i migliori 4 (grandezza e nitidezza)


def crop_score(img, box) -> float | None:
    """Qualita' di un ritaglio per riconoscere chi e' (piu' alto = meglio): altezza e nitidezza; None se la figura e'
    tagliata da un bordo dell'immagine o troppo piccola (21/11 sera: soglie assolute troppo severe, le persone su
    queste camere sono spesso alte 50-100 px; meglio scegliere le migliori disponibili)."""
    try:
        x1, y1, x2, y2 = box
        h = y2 - y1
        if h < 40 or x1 < 4 or x2 > img.width - 4 or y2 > img.height - 4:
            return None
        return min(h, 300) / 300 + min(sharpness(img, box), 400) / 400
    except Exception:
        return None


def person_crop(img, box):
    """Ritaglio della figura (PIL RGB -> numpy BGR) con un po' di margine, come fisionomia.crops_of."""
    import numpy as np
    w, h = box[2] - box[0], box[3] - box[1]
    top = max(0, box[1] - 0.04 * h)
    c = img.crop((max(0, box[0] - 0.08 * w), top, min(img.width, box[2] + 0.08 * w), min(img.height, box[3] + 0.04 * h)))
    arr = np.ascontiguousarray(np.asarray(c.convert("RGB"))[:, :, ::-1])
    band = int(0.10 * img.height - top)          # cifre dell'orologio sovraimpresso (come fisionomia.crops_of)
    if band > 0 and arr.size:
        import fisionomia
        arr = fisionomia.clean_clock(arr, min(band, arr.shape[0]))
    return arr


def near_box(box, pb) -> bool:
    return iou(box, pb) >= 0.2 or math.hypot((box[0] + box[2] - pb[0] - pb[2]) / 2,
                                              (box[1] + box[3] - pb[1] - pb[3]) / 2) < 1.5 * max(pb[3] - pb[1], 1)


def decide_inheritance(vote, ref_box, t_first: float, inherit_s: float, name: str = ""):
    """Un evento FERMO eredita la conferma solo se sta dove la persona era stata vista per ultima (persona che si
    ferma, es. una persona rimasta immobile), non altrove. Posizioni = riquadri votati «persona» e ultimo
    riquadro degli eventi PERSONA non fermi (con conferma propria o ereditata, cioe' la persona che cammina) finiti
    al massimo 2 x eredita_conferma_secondi prima: un oggetto fermo non regge da solo una catena (21/11). Provata e
    scartata (4a revisione): la catena da evento fermo a evento fermo confrontando la zona con com'era prima, perche'
    una luce accesa dall'automazione cambia l'illuminazione e fa sembrare «occupata» ogni zona."""
    if not (vote.fixed and vote.parents):
        return
    if not any(p.person() for p in vote.parents):
        return
    anchors, stack, seen = [], list(vote.parents), set()
    while stack:
        q = stack.pop()
        if id(q) in seen:
            continue
        seen.add(id(q))
        if q.t_end is None or t_first - q.t_end > 2 * inherit_s or not q.person():
            continue
        if q.confirmed_after is not None and q.person_box is not None:
            anchors.append(q.person_box)        # dove era la persona confermata (seguita fino alla fine)
        if not q.fixed and q.last_box is not None:
            anchors.append(q.last_box)          # ultimo riquadro principale (la persona seguita si perde dopo le pause)
        stack.extend(q.parents)
    if not any(near_box(ref_box, a) for a in anchors):
        vote.inherit_ok = False
        log.info("[%s] oggetto fermo lontano da dove la persona confermata era stata vista: niente conferma "
                 "ereditata", name)


# --------------------------------------------------------------------------- memoria tampone TS
def keyframe_offsets(buf: bytes) -> list[int]:
    """Offset dei pacchetti video con random_access_indicator (inizio keyframe)."""
    offs = []
    for i in range(0, len(buf), TS):
        b1, b3 = buf[i + 1], buf[i + 3]
        if ((b1 & 0x1F) << 8 | buf[i + 2]) != VIDEO_PID or not (b1 & 0x40):
            continue
        if (b3 >> 4) & 0x2 and buf[i + 4] > 0 and buf[i + 5] & 0x40:
            offs.append(i)
    return offs


class TsBuffer:
    """Ultimi secondi di stream, divisi in segmenti che iniziano a un keyframe."""

    def __init__(self, keep_s: float):
        self.keep_s = keep_s
        self.segments: collections.deque[list] = collections.deque()  # [t_inizio, bytearray, keyframe?]
        self.tables: dict[int, bytes] = {}

    def add(self, t: float, buf: bytes):
        for i in range(0, len(buf), TS):
            pid = (buf[i + 1] & 0x1F) << 8 | buf[i + 2]
            if pid in TABLE_PIDS and buf[i + 1] & 0x40:
                self.tables[pid] = buf[i:i + TS]
        start = 0
        for off in keyframe_offsets(buf):
            if off > start:
                self._append(t, buf[start:off])
            self.segments.append([t, bytearray(), True])
            start = off
        self._append(t, buf[start:])
        # scarta un segmento quando il successivo (un keyframe) copre gia' i secondi richiesti
        while len(self.segments) > 1 and t - self.segments[1][0] >= self.keep_s:
            self.segments.popleft()

    def _append(self, t, data):
        if not data:
            return
        if not self.segments:
            self.segments.append([t, bytearray(), False])
        self.segments[-1][1] += data

    def since(self, t0: float) -> bytes:
        return self.since_t(t0)[1]

    def since_t(self, t0: float) -> tuple[float, bytes]:
        """(istante del keyframe di partenza, dati dal keyframe piu' recente con inizio <= t0 o dal piu' vecchio)."""
        keys = [s for s in self.segments if s[2]]
        if not keys:
            return time.monotonic(), b""
        start = keys[0]
        for s in keys:
            if s[0] <= t0:
                start = s
        out = bytearray(b"".join(self.tables.get(p, b"") for p in TABLE_PIDS))
        take = False
        for s in self.segments:
            take = take or s is start
            if take:
                out += s[1]
        return start[0], bytes(out)


class Decoder:
    """Decodifica a richiesta (analisi su evento): riceve i dati MPEG-TS gia' in memoria e poi la diretta, produce
    fotogrammi ANALYSIS_W x ANALYSIS_H a fps. Istante di ogni fotogramma = istante del keyframe iniziale + n/fps."""

    def __init__(self, ffmpeg: str, fps: float, head: bytes, t0: float):
        self.fps, self.t0, self.n = fps, t0, 0
        self.p = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-hwaccel", "videotoolbox",
                                   "-f", "mpegts", "-i", "pipe:0", "-map", "0:v:0",
                                   "-vf", f"fps={fps},scale={ANALYSIS_W}:{ANALYSIS_H}", "-pix_fmt", "rgb24",
                                   "-f", "rawvideo", "pipe:1"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        self.q_in: queue.Queue = queue.Queue()
        self.q_in.put(head)
        self.frames: collections.deque = collections.deque()
        self.cv = threading.Condition()
        self.dead = False
        self.stopped = False
        threading.Thread(target=self._write, daemon=True).start()
        threading.Thread(target=self._read, daemon=True).start()

    def feed(self, data: bytes):
        self.q_in.put(bytes(data))

    def _write(self):
        try:
            while (d := self.q_in.get()) is not None:
                self.p.stdin.write(d)
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            try:
                self.p.stdin.close()
            except OSError:
                pass

    def _read(self):
        size = ANALYSIS_W * ANALYSIS_H * 3
        while True:
            data = bytearray()
            while len(data) < size:
                part = self.p.stdout.read(size - len(data))
                if not part:
                    with self.cv:
                        self.dead = True
                        self.cv.notify_all()
                    return
                data += part
            t = min(self.t0 + self.n / self.fps, time.monotonic())
            self.n += 1
            with self.cv:
                # al massimo 2 s di fotogrammi decodificati in memoria (~6 MB l'uno): ffmpeg aspetta sulla pipe e
                # l'arretrato resta compresso nella coda d'ingresso (revisione 25/11: prima 300-430 MB per camera)
                while len(self.frames) >= 2 * self.fps and not self.stopped:
                    self.cv.wait(0.5)
                if self.stopped:
                    # fermato: si legge e si butta fino alla fine, se no ffmpeg resta bloccato sulla pipe piena, non
                    # sente SIGTERM e stop() aspetta 5 s (revisione 26/11)
                    continue
                self.frames.append((t, bytes(data)))
                self.cv.notify_all()

    def backlog(self) -> float:
        """Secondi di fotogrammi in attesa di analisi."""
        return len(self.frames) / self.fps

    def next(self, timeout: float):
        """(t, fotogramma) o None. Se l'analisi e' indietro di oltre 1 s salta un fotogramma su due."""
        with self.cv:
            if not self.frames and not self.dead:
                self.cv.wait(timeout)
            if len(self.frames) > self.fps:
                self.frames.popleft()
            got = self.frames.popleft() if self.frames else None
            self.cv.notify_all()        # posto libero per il lettore
            return got

    def stop(self):
        with self.cv:
            self.stopped = True
            self.cv.notify_all()
        self.q_in.put(None)
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()


# --------------------------------------------------------------------------- evento
class EventClip:
    def __init__(self, root: Path, cam: str, t_first: float, wall_first: dt.datetime, head: bytes,
                 snapshot, boxes, t_head: float | None = None, look_img=None):
        """snapshot: fotogramma della foto (con l'HLC: quello compensato); look_img: lo stesso fotogramma GREZZO per
        l'aspetto della zona (memoria della scena: si confronta con fotogrammi grezzi). Senza: lo snapshot."""
        day = wall_first.date()
        # ora reale del primo fotogramma dello spezzone (keyframe prima dei secondi "prima"): scritta nell'mp4
        # (creation_time) per l'analisi forense; il nome resta l'ora del primo rilevamento
        self.wall_start = wall_first - dt.timedelta(seconds=max(0.0, t_first - t_head)) if t_head is not None else None
        # secondi esatti dall'inizio dello spezzone al primo rilevamento (nel registro: creation_time dell'mp4 e nome
        # dell'evento sono al secondo, l'allineamento dei fotogrammi sbagliava fino a 1 s)
        self.head_offset = max(0.0, t_first - t_head) if t_head is not None else None
        self.dir = root / cam / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}" / "EVENTS"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.base = self.dir / f"{cam}_{wall_first:%Y-%m-%d_%H-%M-%S}"
        self.ts_path = self.base.with_suffix(".ts")
        self.fh = open(self.ts_path, "wb")
        self.fh.write(head)
        self.t_first = t_first
        self.t_last_seen = t_first
        self.max_score = max((s for s, _ in boxes), default=0.0)
        self.ref_box = max(boxes)[1]  # riquadro principale del primo rilevamento
        self.ref_look = look(look_img if look_img is not None else snapshot, self.ref_box)   # memoria della scena
        self.last_box = self.ref_box
        self.moved = False            # diventa True se il riquadro principale si sposta
        # percorso del riquadro principale (un punto ogni 0,5 s, al massimo 600) e figure contate nello stesso
        # fotogramma: vanno nel registro degli eventi (indagine, classificazione, scene note)
        self.path: list[tuple[float, list]] = [(0.0, [round(float(v), 1) for v in self.ref_box])]
        self.max_figures = len(boxes)
        self.multi_frames = int(len(boxes) > 1)   # fotogrammi con piu' figure (una sola per un attimo non conta)
        self._save_snapshot(snapshot, boxes)

    def track(self, boxes, iou_fixed: float, t: float | None = None):
        self.last_box = max(boxes)[1]
        self.max_figures = max(self.max_figures, len(boxes))
        if len(boxes) > 1:
            self.multi_frames = getattr(self, "multi_frames", 0) + 1
        if t is not None and len(self.path) < 600 and t - self.t_first - self.path[-1][0] >= 0.5:
            self.path.append((round(t - self.t_first, 2), [round(float(v), 1) for v in self.last_box]))
        if not self.moved and iou(self.last_box, self.ref_box) < iou_fixed:
            self.moved = True

    def fixed_object(self, max_score: float) -> bool:
        """Riquadro mai spostato e punteggio sempre basso: oggetto fermo (telo, sagoma), non una persona."""
        return not self.moved and self.max_score < max_score

    def use_confirmed_frame(self, vote: "EventVote", final: bool = False):
        """Foto dell'evento (Telegram, Alexa, archivio): la vista PIU' COMPLETA della persona fra tutti i fotogrammi
        visti finora (sagoma intera, poi piu' grande e nitida), non piu' solo i primi fotogrammi votati (persona che
        entra, spesso tagliata). Alla chiusura (final) si riscrive con la migliore di tutto l'evento."""
        if vote is None:
            return
        cand = vote.view
        if cand is None and vote.best is not None:
            score, _, img, box = vote.best
            cand = ((0, 0.0), score, img, box, [(score, box)])
        if cand is None:
            return
        key, score, img, box, others = cand
        if final and getattr(self, "photo_key", None) is not None and key <= self.photo_key:
            return
        self.photo_key = key
        rest = [(s, b) for s, b in others if iou(b, box) < 0.5]
        figs = sorted([(score, box)] + rest, key=lambda x: x[1][0])      # numerate da sinistra a destra
        # riquadri numerati della foto (frazioni): su Telegram «Piu' persone» chiede chi e' la persona 1, la 2...
        self.photo_figures = [[round(b[0] / img.width, 4), round(b[1] / img.height, 4), round(b[2] / img.width, 4),
                               round(b[3] / img.height, 4)] for _, b in figs] if len(figs) > 1 else None
        self._save_snapshot(img, figs, main=box, numbers=len(figs) > 1)
        log.info("[%s] foto dell'evento: %s (%.2f, alta %d px)%s", self.base.name,
                 "sagoma intera" if key[0] else "sagoma piu' completa vista", score, int(box[3] - box[1]),
                 " [migliore dell'evento]" if final else "")

    def _save_snapshot(self, img, boxes, main=None, numbers: bool = False):
        """Foto dell'evento con un riquadro rosso per ogni persona; la persona principale (confermata) piu' spessa. Con
        piu' persone (numbers) un numero grande su ogni riquadro, nello stesso ordine chiesto su Telegram."""
        try:
            from PIL import ImageDraw, ImageFont
            img = img.copy()
            d = ImageDraw.Draw(img)
            try:
                big = ImageFont.load_default(size=44)
            except Exception:
                big = None
            for n, (s, (x0, y0, x1, y1)) in enumerate(boxes, 1):
                thick = main is None or list(main) == [x0, y0, x1, y1]
                d.rectangle((x0, y0, x1, y1), outline=(255, 40, 40), width=4 if thick else 3)
                if numbers:
                    tx, ty = x0 + 2, max(0, y0 - 52)
                    d.rectangle((tx - 2, ty, tx + 40, ty + 50), fill=(255, 40, 40))
                    d.text((tx + 8, ty + 1), str(n), fill=(255, 255, 255), font=big)
                else:
                    d.text((x0 + 4, max(0, y0 - 14)), f"persona {s:.2f}", fill=(255, 40, 40))
            out = self.base.with_suffix(".jpg")
            tmp = out.with_name("." + out.name + ".tmp")
            img.save(tmp, format="JPEG", quality=85)
            tmp.replace(out)     # mai una foto a meta' per chi la sta leggendo (invio su Telegram in corso)
        except Exception as e:
            log.warning("foto evento non salvata: %s", e)

    def write(self, data: bytes):
        self.fh.write(data)

    def add_suffix(self, path: Path, suffix: str) -> Path:
        """Aggiunge il verdetto (_PERSONA / _NON_CONFERMATO) al nome dello spezzone e della foto."""
        out = path
        for f in (path, self.base.with_suffix(".jpg")):
            if f.exists():
                new = f.with_name(f"{f.stem}_{suffix}{f.suffix}")
                f.rename(new)
                if f == path:
                    out = new
        det = getattr(self, "detail", None)
        if det is not None:
            det.rename(suffix)
        return out

    def close(self, ffmpeg: str) -> Path:
        self.fh.close()
        det = getattr(self, "detail", None)      # spezzone dell'obiettivo di dettaglio (dettaglio.py)
        if det is not None:
            det.close(ffmpeg)
        return ts_to_mp4(ffmpeg, self.ts_path, self.base.with_suffix(".mp4"), self.wall_start)


PROBE_LONG = ["-probesize", "50M", "-analyzeduration", "20M"]
DETAIL_PHOTO_GAP_S = 10.0   # foto del PTZ (dettaglio) almeno 10 s dopo quella del grandangolo (fisso, scelta dell'autore 26/11)


def ts_to_mp4(ffmpeg: str, ts_path: Path, mp4: Path, wall_start: dt.datetime | None) -> Path:
    """MPEG-TS -> mp4 senza ricomprimere, con creation_time = ora reale del primo fotogramma. Se fallisce resta il .ts."""
    r = None
    # tag hvc1 solo per l'HEVC (esterne, serve a QuickTime); con l'H.264 delle interne ffmpeg lo rifiuta
    for tag in (["-tag:v", "hvc1"], []):
        meta = []
        if wall_start is not None:
            utc = wall_start.astimezone(dt.timezone.utc)
            meta = ["-metadata", f"creation_time={utc:%Y-%m-%dT%H:%M:%S.%f}Z"]
        # analisi piu' lunga del file: con le EZVIZ (HEVC) l'analisi predefinita a volte non trova le dimensioni del
        # video («dimensions not set», 26/11 dal vivo su un evento lungo)
        r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *PROBE_LONG, "-i", str(ts_path),
                            "-map", "0", "-c", "copy", *tag, *meta, "-movflags", "+faststart", str(mp4)],
                           capture_output=True, timeout=120)
        if r.returncode == 0 and mp4.exists() and mp4.stat().st_size > 0:
            ts_path.unlink(missing_ok=True)
            return mp4
    # traccia audio senza pacchetti (es. secondo obiettivo EZVIZ: il microfono e' sul primo): mp4 di solo video
    r2 = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *PROBE_LONG, "-i", str(ts_path), "-map", "0:v:0",
                         "-c", "copy", *(["-metadata", f"creation_time={wall_start.astimezone(dt.timezone.utc):%Y-%m-%dT%H:%M:%S.%f}Z"]
                                        if wall_start is not None else []), "-movflags", "+faststart", str(mp4)],
                        capture_output=True, timeout=120)
    if r2.returncode == 0 and mp4.exists() and mp4.stat().st_size > 0:
        log.info("spezzone convertito senza audio (traccia audio vuota): %s", mp4.name)
        ts_path.unlink(missing_ok=True)
        return mp4
    mp4.unlink(missing_ok=True)
    log.warning("conversione mp4 fallita, resta il .ts: %s", r.stderr.decode(errors="replace")[-300:] if r else "")
    return ts_path


# chiusure degli eventi in corso (thread): all'arresto il servizio le aspetta, cosi' lo spezzone diventa mp4 col verdetto
# e la riga del registro viene scritta (24/11 11:29: evento confermato perso perche' il processo usciva prima)
_PENDING: set = set()
_PENDING_LOCK = threading.Lock()


def wait_pending(timeout: float = 20.0) -> int:
    """Aspetta al massimo `timeout` secondi in tutto le chiusure degli eventi in corso. Restituisce quante non sono
    finite (0 = tutte chiuse)."""
    end = time.monotonic() + timeout
    while True:
        with _PENDING_LOCK:
            left = [t for t in _PENDING if t.is_alive()]
        if not left:
            return 0
        rem = end - time.monotonic()
        if rem <= 0:
            log.warning("arresto: %d chiusure di eventi non finite in %.0f s", len(left), timeout)
            return len(left)
        log.info("arresto: aspetto la chiusura di %d eventi", len(left))
        left[0].join(min(rem, 5.0))


# --------------------------------------------------------------------------- eventi che notificano (26/11)
# Solo due eventi inviano notifiche (notifiche.py): «estraneo» (persona confermata, non familiare, con i piedi in
# un'area «dentro» della camera) e «accecamento» (sabotaggio.py). Qui: decisione dell'estraneo, pausa per camera ed
# evento, instradamento sui canali (Telegram, Alexa, allarme, automazioni + luci della simulazione di presenza) e righe
# del registro degli eventi. Tutto a livello di modulo (non dentro watch_camera) per poterlo provare con canali finti
# (prove/prova_notifiche.py).
FAMILIAR_CHI = ("io", "fam")          # gruppo «familiari» dell'archivio (elementi.GROUP_CHI) e il vecchio «Sono io»
_NOTIFY_LAST: dict = {}               # (camera, evento) -> time.monotonic() dell'ultima notifica (sopravvive ai riavvii
_NOTIFY_LOCK = threading.Lock()       # di ffmpeg: la pausa e' per camera, non per collegamento)
_AREA_WARNED: set = set()


def inside_areas(cam: dict) -> list[tuple[str, list]]:
    """Aree «dentro» della camera [(nome, contorno in frazioni)], stessa lettura di elementi.areas_cfg (prima
    inquadratura delle `aree` disegnate nella scheda della telecamera)."""
    out = []
    for v in (cam.get("aree") or [])[:1]:
        for k, z in enumerate(v.get("zone") or [], 1):
            if z.get("tipo") == "dentro" and len(z.get("punti") or []) >= 3:
                out.append((str(z.get("nome") or f"dentro {k}"), [(float(x), float(y)) for x, y in z["punti"]]))
    return out


def feet_of(box, w: float = ANALYSIS_W, h: float = ANALYSIS_H) -> tuple[float, float]:
    """Punto dei piedi (centro in basso del riquadro) in frazioni dell'immagine."""
    return ((box[0] + box[2]) / 2 / w, box[3] / h)


def judge_familiar(res: dict | None, chi: str | None, th: float, support: int, why: str | None) -> tuple[bool, str]:
    """(escluso, esito) del riconoscimento per l'estraneo. Escluso SOLO un familiare riconosciuto con probabilita' >= th,
    sostegno >= support e nessun motivo per non fidarsi (buio, centrale, piu' figure...). Tutto il resto parte (scelta di
    l'autore: meglio un falso allarme): esito «non familiare» (riconosciuto un vicino o altri) o «incerto»."""
    if res is None:
        return False, "incerto"
    sure = res.get("probabilita", 0.0) >= th and res.get("sostegno", 0) >= support and why is None
    if chi in FAMILIAR_CHI:
        return (True, "familiare") if sure else (False, "incerto")
    return False, "non familiare" if sure else "incerto"


def familiar_chi(cfg: dict, res: dict | None) -> str | None:
    """Gruppo (chi) del passaggio piu' simile trovato da fisionomia.recognize_live: «fam»/«io» = familiari."""
    if not res:
        return None
    if res.get("tipo") == "categoria":
        return res.get("codice")
    try:
        import fisionomia
        for ev, _, lab in fisionomia.known_gallery(cfg):
            if ev == res.get("evento"):
                return lab.get("chi")
    except Exception as e:
        log.warning("estraneo: gruppo della persona riconosciuta non letto: %s", e)
    return None


def _rel(root: Path | None, p: Path | None):
    if p is None:
        return None
    try:
        return str(p.relative_to(root)) if root else str(p)
    except ValueError:
        return str(p)


class Notifier:
    """Instradamento degli eventi «estraneo» e «accecamento» di UNA telecamera sui canali scelti (notifiche.wants) con la
    pausa per evento e camera (pausa_minuti dell'evento sulla telecamera). Allarme e automazioni mantengono la loro dinamica
    (domanda su Telegram o conto alla rovescia, SOS; intervento con «Annulla e ripristina», pausa dopo l'annullamento)."""

    def __init__(self, cfg: dict, cam: dict, name: str, root: Path | None = None, stop_event=None):
        import notifiche
        self.N = notifiche
        self.cfg, self.cam, self.name, self.root, self.stop_event = cfg, cam, name, root, stop_event

    # ------------------------------------------------------------------ canali e pausa
    def ready(self, channel: str) -> bool:
        if channel == "telegram":
            return telegram.configured(self.cfg)
        if channel == "alexa":
            return alexa.ready(self.cfg)
        if channel == "allarme":
            return alarm.get(self.cfg).ready()
        if channel == "automazioni":
            return True     # automazioni e/o luci della simulazione: ognuno decide se e' pronto
        return False

    def chosen(self, event: str) -> dict:
        """{canale: scelto} della camera per l'evento (senza la voce globale «attivo»)."""
        return dict(self.N.cam_channels(self.cam, self.cfg).get(event, {}))

    def pause_left(self, event: str) -> float:
        p = self.N.event_settings(self.cfg, event, self.cam)["pausa_minuti"] * 60
        with _NOTIFY_LOCK:
            last = _NOTIFY_LAST.get((self.name, event))
        return 0.0 if last is None else max(0.0, p - (time.monotonic() - last))

    def _take_pause(self, event: str) -> float:
        """0 = si puo' inviare (e la pausa riparte da adesso), altrimenti i secondi che mancano."""
        p = self.N.event_settings(self.cfg, event, self.cam)["pausa_minuti"] * 60
        now = time.monotonic()
        with _NOTIFY_LOCK:
            last = _NOTIFY_LAST.get((self.name, event))
            if last is not None and now - last < p:
                return p - (now - last)
            _NOTIFY_LAST[(self.name, event)] = now
        return 0.0

    def stopping(self) -> bool:
        return bool(self.stop_event is not None and self.stop_event.is_set())

    def _route(self, event: str, what: str, when: str, jpg: Path | None, caption: str, speech: str,
               extend: bool = False) -> dict:
        """Invia su tutti i canali scelti; {canale: inviato}. Ogni canale per conto suo (un errore non salta gli altri)."""
        sent = {}
        chosen = self.chosen(event)
        for ch in self.N.CHANNELS:
            sent[ch] = False
            if not chosen.get(ch):
                continue
            if ch in ("allarme", "automazioni") and self.stopping():
                # arresto del servizio: un intervento o una domanda d'allarme avviati adesso resterebbero senza nessuno
                log.warning("[%s] arresto del servizio: %s non avviato per «%s»", self.name, ch, event)
                continue
            try:
                if ch == "telegram":
                    if not telegram.configured(self.cfg):
                        log.warning("[%s] %s: Telegram scelto ma bot non configurato o spento", self.name, event)
                        continue
                    if jpg is not None and jpg.exists():
                        telegram.notify_photo(self.cfg, jpg, caption, camera=self.name)
                    else:
                        telegram.send_async(self.cfg, "sendMessage", {"text": caption}, None, "messaggio", None,
                                            self.name)
                    sent[ch] = True
                elif ch == "alexa":
                    if not alexa.ready(self.cfg):
                        log.warning("[%s] %s: Alexa scelta ma Voice Monkey non configurato", self.name, event)
                        continue
                    alexa.notify(self.cfg, self.name, when, jpg, speech=speech, kind=event)
                    sent[ch] = True
                elif ch == "allarme":
                    a = alarm.get(self.cfg)
                    if not a.ready():
                        log.info("[%s] %s: allarme scelto ma centrale non attiva o non configurata", self.name, event)
                        continue
                    a.person(self.name, when, what=what)
                    sent[ch] = True
                elif ch == "automazioni":
                    acts = azioni_tuya.get(self.cfg)
                    if acts.ready():
                        acts.person(self.name, when, what=what)
                        sent[ch] = True
                    if event == "estraneo":     # luci della simulazione di presenza: legate alle automazioni
                        presenza.get().person(self.name, when, what=what)
                        sent["luci"] = True
            except Exception as e:
                log.exception("[%s] %s: invio su %s non riuscito: %s", self.name, event, ch, e)
        return sent

    # ------------------------------------------------------------------ estraneo
    def estraneo(self, clip, vote, info: dict) -> dict:
        """Evento «estraneo» deciso (vedi Estraneo.check): foto (vista migliore), annuncio, allarme, automazioni, luci;
        riga «estraneo» nel registro. Restituisce la riga scritta."""
        when = clip.base.name.rsplit("_", 1)[-1].replace("-", ":")
        active = self.N.enabled(self.cfg, "estraneo", self.cam)
        left = self._take_pause("estraneo") if active else 0.0
        sent: dict = {}
        if not active:
            log.info("[%s] ESTRANEO (%s) ma l'evento non invia notifiche (spento sulla telecamera)", self.name,
                     info.get("area"))
        elif left > 0:
            log.info("[%s] ESTRANEO (%s): in pausa ancora %.0f s, niente notifiche", self.name, info.get("area"), left)
            if self.chosen("estraneo").get("automazioni") and not self.stopping():
                try:
                    azioni_tuya.get(self.cfg).seen()     # intervento gia' in corso: il rientro si sposta come prima
                    clip.est_touch = True
                except Exception as e:
                    log.warning("[%s] automazioni durante la pausa: %s", self.name, e)
        else:
            try:
                if vote is not None:
                    clip.use_confirmed_frame(vote)      # foto = vista piu' completa della persona finora
            except Exception as e:
                log.warning("[%s] foto dell'estraneo: %s", self.name, e)
            jpg = clip.base.with_suffix(".jpg")
            caption = t("⚠️ Estraneo nella proprietà · {telecamera} · {ora} (spezzone in arrivo)", telecamera=self.name,
                        ora=when[:5])
            what = t("Estraneo nella proprietà ({telecamera})", telecamera=self.name)
            speech = alexa.event_phrase(self.cfg, "estraneo", ALEXA_BASE["estraneo"],
                                        t("Attenzione: estraneo nella proprietà, {camera}, alle {ora}"))
            sent = self._route("estraneo", what, when, jpg, caption, speech)
            clip.photo_sent = bool(sent.get("telegram"))
            clip.announced = bool(sent.get("alexa"))
            clip.alarmed = bool(sent.get("allarme"))
            clip.acted = bool(sent.get("automazioni"))
            clip.lit = bool(sent.get("luci"))
            log.warning("[%s] ESTRANEO nella proprieta' (%s, %s): inviato su %s", self.name, info.get("area"),
                        (info.get("riconoscimento") or {}).get("esito"),
                        ", ".join(k for k, v in sent.items() if v) or "nessun canale")
        clip.est_sent = sent
        clip.est_sent_at = time.monotonic()     # la foto del dettaglio parte almeno DETAIL_PHOTO_GAP_S dopo questa
        row = {"tipo": "estraneo", "camera": self.name, "evento": clip.base.name,
               "quando": info.get("quando"), "conferma": info.get("conferma"),
               "riquadro": info.get("riquadro"), "piedi": info.get("piedi"), "area": info.get("area"),
               "riconoscimento": info.get("riconoscimento"),
               "attivo": active, "pausa": bool(left > 0), "pausa_restante_s": round(left, 1) if left > 0 else None,
               "pausa_minuti": self.N.event_settings(self.cfg, "estraneo", self.cam)["pausa_minuti"],
               "canali_scelti": self.chosen("estraneo"), "canali": sent}
        try:
            registro_eventi.append(self.cfg, row)
        except Exception as e:
            log.warning("[%s] registro (estraneo): %s", self.name, e)
        return row

    def estraneo_video(self, clip, path: Path, dur: float):
        """Spezzone alla chiusura, solo se la foto dell'estraneo e' partita su Telegram."""
        if not (getattr(clip, "est_sent", None) or {}).get("telegram"):
            return False
        if path.suffix != ".mp4" or not path.exists():
            return False
        when = clip.base.name.rsplit("_", 1)[-1].replace("-", ":")
        telegram.notify_video(self.cfg, path, t("⚠️ Estraneo nella proprietà · {telecamera} · {ora} – spezzone di {secondi} s",
                                                telecamera=self.name, ora=when[:5], secondi=f"{dur:.0f}"), camera=self.name)
        log.info("[%s] Telegram: spezzone dell'estraneo in invio", self.name)
        det = getattr(clip, "detail", None)
        dpath = getattr(det, "path", None)
        th = getattr(det, "send_thread", None)
        if th is not None:
            th.join(DETAIL_PHOTO_GAP_S + 5)     # prima la foto del dettaglio, poi il suo spezzone
        if dpath is not None and dpath.suffix == ".mp4" and dpath.exists():
            if (det.framing or {}).get("inquadrato") is False:     # niente video inutile: solo l'avviso
                telegram.send_async(self.cfg, "sendMessage", {"text": t(
                    "🔍 Estraneo nella proprietà · {telecamera} · {ora} – il secondo obiettivo non ha inquadrato la persona (resta lo spezzone del primo)",  # noqa: E501
                    telecamera=self.name, ora=when[:5])}, None, "messaggio", None, self.name)
            else:
                telegram.notify_video(self.cfg, dpath, t("🔍 Estraneo nella proprietà · {telecamera} · {ora} – dettaglio (secondo obiettivo)",
                                                         telecamera=self.name, ora=when[:5]), camera=self.name)
            log.info("[%s] Telegram: dettaglio dell'estraneo in invio", self.name)
        return True

    def estraneo_detail(self, clip, jpg: Path):
        """Fotogramma dell'obiettivo di dettaglio (26/11, l'autore): sugli stessi canali dove e' partita la foto del
        principale (Telegram, Alexa), una volta per evento, e mai prima di DETAIL_PHOTO_GAP_S (10 s fissi) dopo la foto
        del principale: la prima immagine resta a schermo almeno quel tempo. Invio in un thread (la chiusura e
        l'analisi non aspettano); estraneo_video aspetta questo thread prima di mandare lo spezzone del dettaglio.
        Allarme e automazioni non ripartono."""
        det = clip.detail

        def run():
            done = getattr(clip, "est_sent", None) or {}
            wait = getattr(clip, "est_sent_at", time.monotonic()) + DETAIL_PHOTO_GAP_S - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            photo = det.photo if det.photo is not None and det.photo.exists() else jpg   # rinominata col verdetto
            if not photo.exists():
                log.warning("[%s] foto del dettaglio sparita prima dell'invio", self.name)
                return
            when = clip.base.name.rsplit("_", 1)[-1].replace("-", ":")
            sent = []
            if done.get("telegram"):
                try:
                    telegram.notify_photo(self.cfg, photo, t("🔍 Estraneo nella proprietà · {telecamera} · {ora} – dettaglio (secondo obiettivo)",
                                                             telecamera=self.name, ora=when[:5]), camera=self.name)
                    sent.append("telegram")
                except Exception as e:
                    log.warning("[%s] Telegram: foto del dettaglio non inviata: %s", self.name, e)
            if done.get("alexa"):
                try:   # tipo a parte: l'intervallo minimo dell'annuncio dell'estraneo non lo blocca
                    alexa.notify(self.cfg, self.name, when, photo, speech=t("Immagine ravvicinata da {camera}"),
                                 kind="estraneo_dettaglio")
                    sent.append("alexa")
                except Exception as e:
                    log.warning("[%s] Alexa: foto del dettaglio non inviata: %s", self.name, e)
            if sent:
                log.info("[%s] foto del dettaglio inviata su %s (%.0f s dopo la foto del principale)", self.name,
                         ", ".join(sent), time.monotonic() - getattr(clip, "est_sent_at", time.monotonic()))

        th = threading.Thread(target=run, daemon=True, name=f"dettaglio-invio-{self.name}")
        det.send_thread = th
        th.start()

    # ------------------------------------------------------------------ accecamento
    def accecamento(self, r: dict, img=None, wall: dt.datetime | None = None) -> dict:
        """Inizio di un accecamento (sabotaggio.BlindingDetector): foto del climax nella cartella del giorno
        <cam>/AAAA/MM/GG/ACCECAMENTO/, invio sui canali scelti (con la pausa), riga «accecamento» fase «inizio»."""
        import sabotaggio
        wall = wall or dt.datetime.now()
        w0 = wall - dt.timedelta(seconds=max(0.0, r.get("t", 0) - r.get("t0", r.get("t", 0))))
        acc_id = f"{self.name}_{w0:%Y-%m-%d_%H-%M-%S}_{r['tipo']}"
        jpg = None
        if img is not None and self.root is not None:
            try:
                d = self.root / self.name / f"{w0:%Y}" / f"{w0:%m}" / f"{w0:%d}" / "ACCECAMENTO"
                d.mkdir(parents=True, exist_ok=True)
                jpg = d / f"{acc_id}.jpg"
                tmp = jpg.with_name("." + jpg.name + ".tmp")
                (img if hasattr(img, "save") else __import__("PIL.Image").Image.fromarray(img)).save(
                    tmp, format="JPEG", quality=88)
                tmp.replace(jpg)
            except Exception as e:
                log.warning("[%s] foto dell'accecamento non salvata: %s", self.name, e)
                jpg = None
        active = self.N.enabled(self.cfg, "accecamento", self.cam)
        left = self._take_pause("accecamento") if active else 0.0
        sent: dict = {}
        when = f"{wall:%H:%M:%S}"
        label = sabotaggio.describe(r["tipo"])
        if not active:
            log.warning("[%s] ACCECAMENTO (%s) ma l'evento non invia notifiche", self.name, label)
        elif left > 0:
            log.warning("[%s] ACCECAMENTO (%s): in pausa ancora %.0f s, niente notifiche", self.name, label, left)
        else:
            # stesso formato dell'estraneo (nome dell'evento · telecamera · ora) + spiegazione e cosa fare
            shown = blinding_label(r["tipo"])
            caption = t("⚠️ Telecamera accecata o oscurata · {telecamera} · {ora}\n{tipo}. Guarda le altre telecamere o la Live view sul Mac.",  # noqa: E501
                        telecamera=self.name, ora=when[:5], tipo=shown[:1].upper() + shown[1:])
            what = t("Telecamera accecata o oscurata ({telecamera}: {tipo})", telecamera=self.name, tipo=shown)
            speech = alexa.event_phrase(self.cfg, "accecamento", ALEXA_BASE["accecamento"],
                                        t("Attenzione: telecamera {camera} accecata alle {ora}"))
            sent = self._route("accecamento", what, when, jpg, caption, speech)
            log.warning("[%s] ACCECAMENTO (%s): inviato su %s", self.name, label,
                        ", ".join(k for k, v in sent.items() if v) or "nessun canale")
        row = {"tipo": "accecamento", "fase": "inizio", "id": acc_id, "camera": self.name,
               "inizio": w0.isoformat(timespec="seconds"), "rilevato": wall.isoformat(timespec="seconds"),
               "persistenza_s": r.get("persistenza_s"), "tipo_accecamento": r["tipo"],
               "regime": r.get("regime"), "sensibilita": r.get("sensibilita"),
               "misure": r.get("misure"), "riferimento": r.get("riferimento"),
               "climax": (r.get("wall_climax") or wall).isoformat(timespec="seconds")
               if isinstance(r.get("wall_climax") or wall, dt.datetime) else None,
               "foto": _rel(self.root, jpg), "foto_sha256": registro_eventi.file_sha(jpg) if jpg else None,
               "attivo": active, "pausa": bool(left > 0), "pausa_restante_s": round(left, 1) if left > 0 else None,
               "pausa_minuti": self.N.event_settings(self.cfg, "accecamento", self.cam)["pausa_minuti"],
               "canali_scelti": self.chosen("accecamento"), "canali": sent}
        try:
            registro_eventi.append(self.cfg, row)
        except Exception as e:
            log.warning("[%s] registro (accecamento): %s", self.name, e)
        return row

    def accecamento_fine(self, start_row: dict, r: dict, wall: dt.datetime | None = None) -> dict:
        """Immagine tornata normale: riga «accecamento» fase «fine» con lo stesso id; su Telegram un breve messaggio di
        rientro se all'inizio la notifica era partita su Telegram."""
        wall = wall or dt.datetime.now()
        tg = bool((start_row.get("canali") or {}).get("telegram")) and telegram.configured(self.cfg)
        if tg:
            try:
                telegram.send_async(self.cfg, "sendMessage", {"text": t(
                    "✅ Telecamera di nuovo libera · {telecamera} · {ora}: immagine tornata normale dopo {secondi} s",
                    telecamera=self.name, ora=f"{wall:%H:%M}", secondi=f"{r.get('durata_s', 0):.0f}")},
                                    None, "messaggio", None, self.name)
            except Exception as e:
                log.warning("[%s] Telegram (rientro dall'accecamento): %s", self.name, e)
        log.warning("[%s] accecamento finito dopo %.0f s: %s", self.name, r.get("durata_s", 0), r.get("motivo"))
        row = {"tipo": "accecamento", "fase": "fine", "id": start_row.get("id"), "camera": self.name,
               "inizio": start_row.get("inizio"), "fine": wall.isoformat(timespec="seconds"),
               "durata_s": r.get("durata_s"), "tipo_accecamento": start_row.get("tipo_accecamento"),
               "motivo": r.get("motivo"), "misure": r.get("misure"), "rientro_telegram": tg}
        try:
            registro_eventi.append(self.cfg, row)
        except Exception as e:
            log.warning("[%s] registro (fine accecamento): %s", self.name, e)
        return row


class Estraneo:
    """Decisione dell'evento «estraneo» per gli eventi di UNA telecamera (stato sul clip: est_inside, est_done...).
    Scatta una volta per evento quando valgono TUTTE: persona confermata dal VLM (propria; ereditata solo alla chiusura),
    piedi entrati in un'area «dentro» (controllati a ogni fotogramma con persone finche' l'evento e' aperto, anche dopo
    la conferma), persona NON riconosciuta come familiare con affidabilita' sufficiente (incerto = parte), non un oggetto
    fermo (filtro oggetto fisso). Senza aree «dentro» non puo' scattare (scelta dell'autore, scritto una volta nel log)."""

    def __init__(self, cfg: dict, cam: dict, name: str, notifier: Notifier, still=None, w: float = ANALYSIS_W,
                 h: float = ANALYSIS_H):
        self.cfg, self.cam, self.name, self.notifier = cfg, cam, name, notifier
        self.still = still or (lambda clip: False)
        self.w, self.h = w, h
        self.areas = inside_areas(cam)
        self.lock = threading.Lock()
        if not self.areas and name not in _AREA_WARNED:
            _AREA_WARNED.add(name)
            log.warning("[%s] nessuna area «dentro» disegnata: l'evento «estraneo» non puo' scattare su questa camera "
                        "(Impostazioni -> telecamera -> Aree)", name)

    def feet(self, clip, boxes, wall: dt.datetime | None = None) -> bool:
        """Fotogramma con persone durante l'evento: True la prima volta che i piedi di una figura entrano in un'area."""
        if getattr(clip, "est_inside", None) is not None or not self.areas or not boxes:
            return False
        import elementi
        for s_, b in sorted(boxes, reverse=True):
            fx, fy = feet_of(b, self.w, self.h)
            for nm, poly in self.areas:
                if elementi._inside(fx, fy, poly):
                    clip.est_inside = {
                        "quando": (wall or dt.datetime.now()).isoformat(timespec="seconds"), "area": nm,
                        "piedi": [round(fx, 4), round(fy, 4)],
                        "riquadro": [round(b[0] / self.w, 4), round(b[1] / self.h, 4), round(b[2] / self.w, 4),
                                     round(b[3] / self.h, 4)], "punteggio": round(float(s_), 3)}
                    log.info("[%s] piedi nell'area «%s» (%.2f, %.2f)", self.name, nm, fx, fy)
                    return True
        return False

    def decide(self, clip, vote, at_close: bool = False, verdict: str | None = None):
        """None = non (ancora) / mai; altrimenti il dizionario info dell'estraneo (e il clip e' segnato: una volta sola)."""
        with self.lock:
            if getattr(clip, "est_done", False):
                return None
            inside = getattr(clip, "est_inside", None)
            own = vote is not None and vote.confirmed_after is not None and getattr(clip, "known_done", False)
            inherited = at_close and verdict == "PERSONA" and not own
            if inside is None or not (own or inherited):
                if at_close:
                    clip.est_done = True
                return None
            known = bool(getattr(clip, "known", False)) and not (vote is not None and vote.late_fail)
            if known or self.still(clip):
                if at_close:
                    clip.est_done = True
                    log.info("[%s] persona nell'area ma %s: nessun estraneo", self.name,
                             "familiare riconosciuto" if known else "oggetto fermo")
                return None
            clip.est_done = True
            ki = getattr(clip, "known_info", None) or {}
            rec = {k: ki.get(k) for k in ("tipo", "codice", "nome", "probabilita", "sostegno", "evento", "motivo")
                   if ki.get(k) is not None}
            rec["gruppo"] = ki.get("gruppo")
            rec["esito"] = ki.get("esito_estraneo") or ("non valutato" if not ki else "incerto")
            if vote is not None and vote.late_fail:
                rec["esito"], rec["dopo_la_conferma"] = "incerto", vote.late_fail
            elif ki.get("tolto_alla_chiusura"):     # familiare alla conferma, ma poi piu' figure o figura nuova
                rec["esito"], rec["dopo_la_conferma"] = "incerto", ki["tolto_alla_chiusura"]
            return {**inside, "conferma": "propria" if own else "ereditata", "riconoscimento": rec}

    def check(self, clip, vote, at_close: bool = False, verdict: str | None = None, background: bool = False):
        """Decide e, se scatta, invia (in un thread se background: il ciclo dell'analisi non aspetta la rete)."""
        info = self.decide(clip, vote, at_close, verdict)
        if info is None:
            return False

        def go():
            try:
                self.notifier.estraneo(clip, vote, info)
            except Exception as e:
                log.exception("[%s] estraneo: invio non riuscito: %s", self.name, e)
        if background:
            th = threading.Thread(target=go, daemon=True, name=f"estraneo-{self.name}")
            clip.est_thread = th
            th.start()
        else:
            go()
        return True


# --------------------------------------------------------------------------- telecamera
def watch_camera(cam: dict, cfg: dict, name: str, root: Path, ffmpeg: str, stop_event: threading.Event,
                 now_fn, retire: threading.Event | None = None):
    """retire (impostazioni della telecamera cambiate, 2/12): appena non c'e' un evento aperto (persone, veicoli,
    indagine) l'analisi si ferma da sola, come dopo un'interruzione dello stream (coda dello spezzone intera, allarme e
    automazioni normali). stop_event resta l'arresto del servizio."""
    retired = threading.Event()                    # alzato da questo thread quando si ritira davvero
    cam_stop = segnale.Either(stop_event, retired)  # sorgenti degli eventi della camera e simili: fermi in entrambi i casi
    ev = dict(DEFAULTS)
    ev.update({k: v for k, v in cfg.get("eventi", {}).items() if not k.startswith("_")})
    pre, post = float(ev["secondi_prima_rilevamento"]), float(ev["secondi_dopo_fine_rilevamento"])
    fps = float(ev["fotogrammi_al_secondo_analisi"])
    rc = cfg.get("riconoscimento", {})
    tiles = tuple(rc.get("tasselli", [2, 2]))
    overlap = float(rc.get("sovrapposizione_tasselli", 0.15))
    # tasselli solo un fotogramma ogni N (l'immagine intera sempre): persone vicine a fps pieni,
    # lontane a fps/N; riduce di circa un terzo il lavoro della GPU con N=2
    tiles_every = max(1, int(rc.get("tasselli_ogni_fotogrammi", 2)))
    detector = None
    for attempt in range(40):       # mai lasciare una camera senza riconoscimento per un caricamento fallito: si riprova
        try:
            detector = get_detector(cfg)
            break
        except Exception as e:
            log.exception("[%s] modello non caricato (tentativo %d), riprovo fra 15 s: %s", name, attempt + 1, e)
            if stop_event.wait(15):
                return
    if detector is None:
        log.error("[%s] modello non caricato dopo 40 tentativi: riconoscimento disattivato", name)
        anteprima.model_failed(name, True)      # solo stato per la barra (/carico «senza_riconoscimento»)
        try:   # messaggio di guasto (decisione 11 b): uno solo per tutte le telecamere, a chi ha i comandi
            import guasti
            guasti.model_failed(cfg, name)
        except Exception as e:
            log.warning("[%s] avviso del modello non caricato non inviato: %s", name, e)
        return
    anteprima.model_failed(name, False)
    if cfg.get("verifica_vlm", {}).get("attiva", False):
        import modello_condiviso
        modello_condiviso.get().need("cam:" + name, True)    # tiene acceso il modello condiviso finche' la camera gira
    verifier = get_verifier(cfg)
    vc = cfg.get("verifica_vlm", {})
    from PIL import Image

    def finish(clip, vote, reason=""):
        """Chiusura in un thread a parte: attende i voti, converte in mp4, aggiunge il verdetto."""
        anteprima.event_open(name, False)
        scene.event_open = False
        if getattr(clip, "detail", None) is not None:
            clip.detail.feed.release(clip.detail)   # il dettaglio finisce quando finisce lo spezzone principale
        img_close = state_img.get("img")
        # l'oggetto e' ancora li' alla chiusura? (dopo secondi_dopo_fine_rilevamento senza rilevamenti)
        persist = False
        try:
            if not clip.moved and not reason and img_close is not None and clip.ref_look is not None:
                persist = same_look(look(img_close, clip.ref_box), clip.ref_look) >= SCENE_PERSIST_LOOK
        except Exception:
            persist = False
        if vote:
            vote.fixed = clip.fixed_object(getattr(clip, "fixed_cap", fixed_score))
            vote.t_start, vote.t_end = clip.t_first, clip.t_last_seen
            vote.ref_box, vote.last_box = clip.ref_box, clip.last_box
        fog_event = bool(getattr(clip, "fixed_cap", None)) or fog.active
        EVENT_ZONES[clip.base.name] = {"box": clip.ref_box, "look": clip.ref_look, "score": clip.max_score,
                                       "moved": bool(clip.moved), "ir": getattr(clip, "ref_ir", None)}
        while len(EVENT_ZONES) > 300:
            EVENT_ZONES.popitem(last=False)
        clip.closing = True          # l'osservazione delle persone note smette di aspettare

        def run():
            try:
                close_event()
            except Exception as e:      # mai lasciare la chiusura a meta' senza traccia nel registro del servizio
                log.exception("[%s] chiusura dell'evento %s non riuscita: %s", name, clip.base.name, e)
            finally:
                with _PENDING_LOCK:
                    _PENDING.discard(threading.current_thread())
                # chiuso: agli eventi successivi della catena servono solo riquadri, tempi e verdetti, non le immagini
                # intere (~6 MB l'una) della vista migliore (revisione 25/11)
                dec = getattr(clip, "deciding", None)
                if vote and not vote.thread.is_alive() and (dec is None or dec.is_set()):
                    vote.view = vote.best = None

        def close_event():
            if vote:
                try:
                    decide_inheritance(vote, clip.ref_box, clip.t_first, inherit_s, name)
                except Exception as e:      # mai bloccare la chiusura dell'evento
                    log.warning("[%s] eredita' della conferma non decisa: %s", name, e)
                finally:
                    vote.decided.set()
            verdict = ("PERSONA" if vote.person() else "NON_CONFERMATO") if vote else None
            if verdict == "PERSONA" and vote.fixed:
                scene.person_stop(clip.ref_box)     # persona ferma qui (eredita'): niente apprendimento per 24 ore
            # si impara solo da eventi in cui il VLM ha votato almeno 3 volte e mai «persona», senza persone confermate
            # nel minuto prima, senza nebbia, fermi, chiusi normalmente e con l'oggetto ancora li' (revisioni del 21/11)
            try:
                if (persist and vote and verdict == "NON_CONFERMATO" and not fog_event and not fog.active
                        and vote.votes["person"] == 0 and vote.confirmed_after is None
                        and sum(vote.votes.values()) >= SCENE_LEARN_MIN_VOTES and not vote.thread.is_alive()
                        and not any(p.person() for p in vote.parents) and not scene.near_stop(clip.ref_box)):
                    scene.learn(clip.ref_box, img_close, clip.max_score)
            except Exception as e:
                log.warning("[%s] apprendimento degli oggetti della scena: %s", name, e)
            exam = examine(clip, vote, img_close, fog_event, persist) if verdict == "NON_CONFERMATO" else None
            path = clip.close(ffmpeg)
            if exam and exam.get("esito") == "scartato":
                discard(clip, vote, path, exam, reason)
                return
            det = getattr(clip, "detail", None)
            if det is not None and det.path is not None and det.path.suffix == ".mp4" and not stop_event.is_set():
                # obiettivo di dettaglio: ha inquadrato la persona? L'evento resta quello del principale (dentro/fuori
                # dalle sue aree, conferma dal suo voto): qui si censisce solo se il dettaglio e' servito
                import dettaglio
                best_frames: list = []
                det.framing = dettaglio.framing(det.path, detector, float(ev["soglia_confidenza"]), ffmpeg, name,
                                                keep=best_frames)
                det.best_frame = best_frames[0] if best_frames else None
            # tutto cio' che legge la foto <evento>.jpg va PRIMA della rinomina con il verdetto (21/11 sera: la foto
            # trattenuta e mandata alla chiusura non veniva trovata)
            dec = getattr(clip, "deciding", None)
            if dec is not None and not dec.is_set():
                dec.wait(obs_s + 5)      # decisione sulle persone note ancora in corso (osservazione)
            known_recheck(clip, vote)        # silenzio del familiare tolto se dopo la conferma e' comparso altro
            # un estraneo deciso durante l'evento (piedi entrati nell'area dopo la conferma) sta ancora inviando: la
            # foto va letta prima della rinomina col verdetto
            th_est = getattr(clip, "est_thread", None)
            if th_est is not None:
                th_est.join(15)
            if verdict == "PERSONA" and vote is not None and vote.confirmed_after is not None:
                clip.use_confirmed_frame(vote, final=True)   # foto salvata = sagoma piu' completa di tutto l'evento
            if verdict == "PERSONA" and not getattr(clip, "est_done", False) and getattr(clip, "est_inside", None) \
                    and (vote is None or vote.confirmed_after is None) and getattr(clip, "known", None) is None:
                # conferma ereditata: il riconoscimento non e' passato alla conferma, si fa ora (al massimo 2 s)
                known_now(clip, vote)
            # ultima occasione: conferma ereditata, o silenzio del familiare tolto alla chiusura (sincrono: la foto
            # parte prima della rinomina). Con il servizio in arresto allarme e automazioni non partono (Notifier).
            est.check(clip, vote, at_close=True, verdict=verdict)
            detail_photo_at_close(clip)
            if verdict:
                path = clip.add_suffix(path, verdict)
            elif getattr(clip, "detail", None) is not None:
                clip.detail.rename(None)        # senza verdetto: solo _NON_INQUADRATO, se il dettaglio ha mancato
            if getattr(clip, "est_sent", None):
                notifier.estraneo_video(clip, path, clip.t_last_seen - clip.t_first + post)
            log.info("[%s] evento chiuso (%.0f s, punteggio max %.2f%s%s): %s", name,
                     clip.t_last_seen - clip.t_first + post, clip.max_score, reason,
                     f", verifica {vote.describe()}" if vote else "", path)
            record_event(clip, vote, verdict, reason, path, img_close, fog_event, exam)
        th = threading.Thread(target=run, daemon=True, name=f"chiusura-{name}")
        with _PENDING_LOCK:
            _PENDING.add(th)   # all'arresto del servizio si aspetta (wait_pending)
        th.start()

    def detail_watch(clip):
        """Estraneo partito: si cerca la persona nel PTZ (che la sta inseguendo da solo) ogni 1,5 s finche' l'evento e'
        aperto; alla prima persona trovata la foto del dettaglio parte sugli stessi canali della foto del principale."""
        det = clip.detail
        thr = float(ev["soglia_confidenza"])
        t_end = time.monotonic() + 120
        while not getattr(clip, "closing", False) and not stop_event.is_set() and time.monotonic() < t_end:
            try:
                img = dfeed.latest_frame()
                found = detector.persons(img, thr, tiles=(2, 2)) if img is not None else []
            except Exception as e:
                log.warning("[%s] dettaglio: fotogramma non analizzato: %s", name, e)
                found = []
            with det_lock:
                if det.photo_sent:
                    return
                if found:
                    jpg = det.save_photo(img, found)
                    if jpg is not None:
                        det.photo_sent = True
                        log.info("[%s] dettaglio: persona inquadrata dal secondo obiettivo durante l'evento (%.2f)",
                                 name, max(sc for sc, _ in found))
                        notifier.estraneo_detail(clip, jpg)
                        return
            stop_event.wait(1.5)

    def detail_photo_at_close(clip):
        """Ripiego alla chiusura: estraneo inviato, nessuna foto del dettaglio durante l'evento, ma lo spezzone del
        dettaglio ha inquadrato la persona -> il suo fotogramma migliore."""
        det = getattr(clip, "detail", None)
        if det is None or not getattr(clip, "est_sent", None):
            return
        th = getattr(clip, "detail_thread", None)
        if th is not None:
            th.join(10)
        with det_lock:
            if det.photo_sent or not (det.framing or {}).get("inquadrato") or getattr(det, "best_frame", None) is None:
                return
            img, found = det.best_frame
            jpg = det.save_photo(img, found)
            if jpg is not None:
                det.photo_sent = True
                log.info("[%s] dettaglio: foto dal fotogramma migliore dello spezzone (alla chiusura)", name)
                notifier.estraneo_detail(clip, jpg)

    def examine(clip, vote, img_close, fog_event, persist=False) -> dict:
        """Evento NON_CONFERMATO: scartarlo (soggetto conosciuto, sicurezza oltre il 90%) o salvarlo e presentarlo in
        «Da classificare» con la proposta (vedi DISCARD_*). Mai eccezioni verso la chiusura."""
        exam = {"esito": "da_classificare", "proposta": None, "senza_voti_persona": False}
        try:
            fixed = not clip.moved
            votes = dict(vote.votes) if vote else {}
            gate = bool(vote and votes.get("person", 0) == 0 and sum(votes.values()) >= DISCARD_MIN_VOTES
                        and vote.confirmed_after is None and not vote.thread.is_alive() and not fog_event
                        and not fog.active and not any(p.person() for p in vote.parents))
            exam["senza_voti_persona"] = gate
            animal = votes.get("animal", 0) * 2 >= max(1, sum(votes.values()))
            exam["proposta"] = "animali" if animal else "oggetti" if fixed else None
            if animal and fixed:
                exam["alternativa"] = "oggetti"     # il VLM dice «animale» anche su qualche oggetto fermo
            # oggetto: la cosa rilevata e' ancora li', uguale, nel suo riquadro alla chiusura (`persist`): una persona
            # rimasta ferma davanti all'oggetto e poi andata via non passa
            if gate and fixed and persist and img_close is not None and not scene.near_stop(clip.ref_box):
                o = scene.explains(clip.ref_box, img_close)
                if o is not None:
                    exam.update(esito="scartato", motivo="oggetto della scena", oggetto=o)
                    return exam
            # impronta d'aspetto del soggetto (riquadro rosso della foto, come nell'archivio): serve per lo scarto
            # degli animali e, se l'utente lo classifica «animali», per riconoscerlo le volte successive
            import cv2
            import elementi
            import veicoli
            jpg = clip.base.with_suffix(".jpg")
            pr = None
            if jpg.exists():
                b = elementi.photo_box(str(jpg))
                im = cv2.imread(str(jpg)) if b else None
                if im is not None:
                    H, W = im.shape[:2]
                    x0, y0, x1, y1 = int(b[0] * W) + 4, int(b[1] * H) + 4, int(b[2] * W) - 4, int(b[3] * H) - 4
                    if x1 - x0 >= 8 and y1 - y0 >= 8:
                        pr = veicoli.Aspect.get().print_of([im[y0:y1, x0:x1]])
            if pr is None:
                return exam
            if gate:
                best = None
                for g in elementi.animal_gallery(cfg, oggetti=True):     # animali e oggetti classificati
                    sim = veicoli.aspect_similarity(pr, g["p"])
                    if sim is not None and (best is None or sim > best[0]):
                        best = (sim, g)
                if best and best[0] >= DISCARD_ANIMAL_SIM:
                    exam.update(esito="scartato", somiglianza=round(best[0], 3),
                                motivo="oggetto conosciuto" if best[1].get("gruppo") == "oggetti" else "animale conosciuto",
                                come=best[1]["evento"], identita=best[1]["radice"], nome=best[1]["nome"])
                    return exam
                if best:
                    exam["somiglianza_animale"] = round(best[0], 3)
            import numpy as np
            import elementi_figure
            exam["impronta_aspetto"] = elementi_figure.save_print(
                cfg, f"esito:{clip.base.name}:aspetto",
                {"forma": pr["forma"], "colore": pr["colore"], "ir": np.array([pr["ir"]])})
        except Exception as e:
            log.warning("[%s] esame dell'evento non persona: %s", name, e)
        return exam

    def discard(clip, vote, path, exam, reason):
        """Evento scartato: niente file (spezzone e foto cancellati), solo una riga di testo nel registro."""
        try:
            for p in {path, path.with_suffix(".jpg"), clip.base.with_suffix(".jpg"), clip.base.with_suffix(".mp4")}:
                try:
                    p.unlink()
                except FileNotFoundError:
                    pass
            if getattr(clip, "detail", None) is not None:
                clip.detail.delete()        # anche lo spezzone dell'obiettivo di dettaglio
            start = clip.base.name.rsplit("_", 2)
            wall0 = dt.datetime.strptime(f"{start[-2]}_{start[-1]}", "%Y-%m-%d_%H-%M-%S")
            dur = clip.t_last_seen - clip.t_first
            registro_eventi.append(cfg, {
                "tipo": "scartato", "evento": clip.base.name, "camera": name, "inizio": wall0.isoformat(),
                "fine": (wall0 + dt.timedelta(seconds=dur)).isoformat(timespec="seconds"), "durata_s": round(dur, 1),
                "motivo": exam.get("motivo"), "voti": dict(vote.votes) if vote else None,
                "riquadro": [round(float(v), 1) for v in clip.ref_box], "spostato": bool(clip.moved),
                "punteggio_max": round(clip.max_score, 3),
                **{k: exam[k] for k in ("oggetto", "somiglianza", "come", "identita", "nome") if k in exam}})
            log.info("[%s] evento SCARTATO (%s%s; %.0f s, punteggio max %.2f, voti %s): nessun file salvato", name,
                     exam.get("motivo"), f" {exam['somiglianza']:.2f} come {exam.get('nome') or exam.get('come')}"
                     if "somiglianza" in exam else "", dur, clip.max_score, dict(vote.votes) if vote else None)
        except Exception as e:
            log.warning("[%s] scarto dell'evento: %s", name, e)

    def record_event(clip, vote, verdict, reason, path, img_close, fog_event, exam=None):
        """Riga «esito» nel registro degli eventi (FORENSE/sorveglianza): mai eccezioni verso la chiusura."""
        try:
            start = clip.base.name.rsplit("_", 2)
            wall0 = dt.datetime.strptime(f"{start[-2]}_{start[-1]}", "%Y-%m-%d_%H-%M-%S")
            dur = clip.t_last_seen - clip.t_first
            jpg = next((p for p in (path.with_suffix(".jpg"), clip.base.with_suffix(".jpg")) if p.exists()), None)
            try:
                dark = presenza.is_dark(presenza.settings(cfg), wall0)
            except Exception:
                dark = None
            rel = lambda p: str(p.relative_to(root)) if p is not None else None  # noqa: E731
            row = {
                "tipo": "esito", "evento": clip.base.name, "camera": name,
                "inizio": wall0.isoformat(), "fine": (wall0 + dt.timedelta(seconds=dur)).isoformat(timespec="seconds"),
                "durata_s": round(dur, 1), "chiusura": reason.strip(", ") or "normale",
                "verdetto": verdict, "conferma": ("propria" if vote and vote.confirmed_after is not None
                                                 else "ereditata" if verdict == "PERSONA" else None),
                "conferma_dopo_s": round(vote.confirmed_after, 1) if vote and vote.confirmed_after is not None else None,
                "voti": dict(vote.votes) if vote else None,
                "modello_verifica": _verifier.m.choice if (vote and _verifier is not None) else None,
                "oggetto_fisso": bool(vote.fixed) if vote else clip.fixed_object(getattr(clip, "fixed_cap", fixed_score)),
                "spostato": bool(clip.moved), "punteggio_max": round(clip.max_score, 3),
                "nebbia": bool(fog_event), "buio": dark,
                "infrarosso": bool(infrared(img_close)) if img_close is not None else None,
                "figure_max": clip.max_figures, "immagine": [ANALYSIS_W, ANALYSIS_H],
                "riquadri": {"primo": [round(float(v), 1) for v in clip.ref_box],
                             "ultimo": [round(float(v), 1) for v in clip.last_box],
                             "persona": [round(float(v), 1) for v in vote.person_box]
                             if vote and vote.person_box is not None else None},
                "percorso": clip.path,
                **({"offset_spezzone_s": round(clip.head_offset, 3)}
                   if getattr(clip, "head_offset", None) is not None else {}),
                "collegati": [getattr(p, "event_id", None) for p in vote.parents] if vote else [],
                "persona_nota": getattr(clip, "known_info", None),
                "esame": {k: v for k, v in exam.items() if k != "impronta_aspetto"} if exam else None,
                "impronta_aspetto": (exam or {}).get("impronta_aspetto"),
                "uscite": {"foto": bool(getattr(clip, "photo_sent", False)), "alexa": bool(getattr(clip, "announced", False)),
                           "allarme": bool(getattr(clip, "alarmed", False)), "automazioni": bool(getattr(clip, "acted", False)),
                           "luci": bool(getattr(clip, "lit", False))},
                # evento «estraneo» (26/11): piedi nell'area «dentro» (None = mai entrati) e se e' scattato (riga
                # «estraneo» a parte con riconoscimento, pausa e canali)
                "estraneo": {"area": (getattr(clip, "est_inside", None) or {}).get("area"),
                             "piedi": (getattr(clip, "est_inside", None) or {}).get("piedi"),
                             "scattato": getattr(clip, "est_sent", None) is not None,
                             "canali": getattr(clip, "est_sent", None)},
                "file": {"video": rel(path) if path.exists() else None, "video_sha256": registro_eventi.file_sha(path),
                         "foto": rel(jpg), "foto_sha256": registro_eventi.file_sha(jpg) if jpg else None},
            }
            det = getattr(clip, "detail", None)
            dpath = getattr(det, "path", None)
            if dpath is not None and dpath.exists():   # obiettivo di dettaglio (stesso evento, altro obiettivo)
                row["file"].update({"dettaglio": rel(dpath), "dettaglio_sha256": registro_eventi.file_sha(dpath),
                                    "dettaglio_camera": det.feed.cam.get("nome")})
            if det is not None:
                # censimento del dettaglio: l'evento (conferma, dentro/fuori) e' quello del principale; qui solo se il
                # secondo obiettivo l'ha inquadrato (None = non verificato, o spezzone mancante)
                row["dettaglio"] = {"camera": det.feed.cam.get("nome"), "spezzone": dpath is not None and dpath.exists(),
                                    **(det.framing or {"inquadrato": None}),
                                    "area_dal_principale": row["estraneo"]["area"]}
            registro_eventi.append(cfg, row)
            if verdict == "PERSONA" and row["file"]["video"]:
                import volti            # riconoscimento del volto IN PROVA: solo registro, nessun effetto
                volti.enqueue(cfg, row)
                import fisionomia       # riconoscimento fisionomico IN PROVA: solo registro, nessun effetto
                fisionomia.enqueue(cfg, row)
        except Exception as e:
            log.warning("[%s] registro degli eventi: %s", name, e)

    # notifiche (26/11): solo gli eventi «estraneo» e «accecamento» inviano, sui canali scelti per la camera
    import notifiche
    import sabotaggio
    notifier = Notifier(cfg, cam, name, root, stop_event)
    est = Estraneo(cfg, cam, name, notifier, still=lambda c: still(c))
    est_ch = notifiche.cam_channels(cam, cfg)
    if not notifiche.converted(cfg):
        log.warning("[%s] impostazioni non ancora convertite alla versione 2: nessun avviso parte", name)
    for ev_name in notifiche.EVENTS:
        if notifiche.enabled(cfg, ev_name, cam):
            for ch, on in est_ch[ev_name].items():
                if on and not notifier.ready(ch):
                    log.warning("[%s] «%s» su %s scelto ma %s non e' configurato", name, ev_name, ch, ch)
    if verifier is None and not vc.get("attiva", False):
        log.warning("[%s] seconda verifica (VLM) spenta: senza persone confermate l'evento «estraneo» non scatta", name)
    prot = notifiche.protection(cam, cfg)
    hlc_on, hlc_i = prot["hlc"]["attivo"], prot["hlc"]["intensita"]
    hlc_always = ((cam.get("protezione") or {}).get("hlc") or {}).get("modo") == "sempre"
    hlc_auto = sabotaggio.HLCAuto(cfg)
    blind = None
    if prot["accecamento"]["attivo"]:
        blind = sabotaggio.BlindingDetector(name, prot["accecamento"]["sensibilita"])
        log.info("[%s] controllo dell'accecamento attivo (sensibilita' %.2f)%s", name, blind.s,
                 "" if not (cam.get("avvio_analisi") or {}).get("solo_su_evento")
                 else ": NON funziona con l'analisi «solo su evento» (nessuna decodifica continua)")
    if hlc_on:
        log.info("[%s] compensazione delle alte luci (HLC) prima dell'analisi, intensita' %.2f", name, hlc_i)
    blind_state = {"row": None}

    def on_blinding(r, wall):
        """Inizio o fine di un accecamento (thread a parte: foto, rete e registro non fermano l'analisi)."""
        try:
            if r["fase"] == "inizio":
                blind_state["row"] = notifier.accecamento(r, r.get("img"), wall)
            elif blind_state["row"] is not None:
                notifier.accecamento_fine(blind_state["row"], r, wall)
                blind_state["row"] = None
        except Exception as e:
            log.exception("[%s] accecamento: %s", name, e)

    pn = cfg.get("persone_note") or {}
    pn_on = bool(pn.get("attiva", False))
    pn_th = float(pn.get("probabilita_minima", 0.9))
    pn_support = int(pn.get("passaggi_simili_minimi", 2))
    obs_s = max(0.0, float(pn.get("secondi_osservazione", 6)))
    al_cfg = cfg.get("allarme_tuya") or {}
    al_conf = all(al_cfg.get(k) and "INSERISCI" not in str(al_cfg.get(k)) for k in ("device_id", "ip", "local_key"))
    if pn_on and al_conf and pn.get("mai_con_centrale_armata", True):
        start_centrale_poll(cfg)

    def centrale_disarmata() -> bool:
        """Vero SOLO se la centrale e' stata letta «2» (disarmata) negli ultimi 45 s. Centrale configurata (anche con
        l'allarme intrusione spento) e stato diverso, vecchio o non letto = non si silenzia. Senza centrale: vero."""
        if not al_conf or not pn.get("mai_con_centrale_armata", True):
            return True
        return _centrale["v"] == "2" and time.monotonic() - _centrale["t"] < 45

    def can_silence(clip, vote) -> bool:
        """Le notifiche di questo evento potrebbero essere silenziate (cosi' conviene osservare prima di decidere)?"""
        if not pn_on or vote is None:
            return False
        ir = bool(vote.best and infrared(vote.best[2]))
        if not pn.get("anche_col_buio", False) and (ir or presenza.is_dark(presenza.settings(cfg), dt.datetime.now())):
            return False
        return centrale_disarmata() and getattr(clip, "multi_frames", 0) < MULTI_MIN_FRAMES

    def notify_confirmed(clip, vote=None):
        """Alla conferma (dopo l'eventuale osservazione): foto aggiornata con la vista piu' completa; poi l'evento
        «estraneo» se i piedi sono gia' in un'area «dentro» e la persona non e' un familiare riconosciuto. Una persona
        confermata che non e' «estraneo» non invia niente (resta nel registro e nell'archivio)."""
        clip.known_done = True
        try:
            clip.use_confirmed_frame(vote)      # vista piu' completa finora (dopo l'osservazione, se c'e')
        except Exception as e:
            log.warning("[%s] foto alla conferma: %s", name, e)
        est.check(clip, vote)

    def confirmed(clip, vote):
        """Alla conferma del VLM. Se il silenzio e' possibile: osserva fino a secondi_osservazione raccogliendo ritagli buoni
        (decide prima se ne ha OBS_MIN_CROPS in OBS_MIN_SPAN s, o se l'evento si chiude), poi decide e notifica. Altrimenti
        (buio, centrale, piu' persone, funzione spenta) decide e notifica subito: l'allarme non aspetta per niente.
        `deciding` si accende solo DOPO le notifiche (revisione 25/11): la chiusura aspetta, cosi' non rinomina la foto
        mentre la conferma la sta ancora riscrivendo (restavano foto orfane e la foto del primo fotogramma)."""
        clip.deciding = threading.Event()
        if not can_silence(clip, vote):
            try:
                known_now(clip, vote)
                notify_confirmed(clip, vote)
            finally:
                clip.deciding.set()
            return

        def observe():
            try:
                try:
                    vote.observing = True
                    t0 = time.monotonic()
                    while time.monotonic() - t0 < obs_s and not getattr(clip, "closing", False):
                        if len(vote.obs_crops) >= OBS_MIN_CROPS and time.monotonic() - t0 >= OBS_MIN_SPAN:
                            break
                        time.sleep(0.15)
                    vote.observing = False
                    log.info("[%s] persone note: osservata la persona per %.1f s, %d ritagli buoni", name,
                             time.monotonic() - t0, len(vote.obs_crops))
                    best = [c for _, c in sorted(vote.obs_crops, key=lambda x: x[0], reverse=True)[:OBS_BEST]]
                    known_now(clip, vote, best)
                except Exception as e:      # le notifiche partono comunque
                    log.exception("[%s] persone note: osservazione non riuscita: %s", name, e)
                notify_confirmed(clip, vote)
            finally:
                vote.observing = False
                clip.deciding.set()
        threading.Thread(target=observe, daemon=True, name=f"osserva-{name}").start()

    def known_now(clip, vote, observed: list | None = None):
        """Alla conferma (o alla chiusura per la conferma ereditata): e' un FAMILIARE riconosciuto con probabilita' >=
        persone_note.probabilita_minima e passaggi_simili_minimi? Allora l'evento «estraneo» non scatta (26/11: solo i
        familiari escludono; vicini e altri no). Incerto = scatta: col buio o con l'infrarosso (salvo anche_col_buio),
        con la centrale non letta disarmata, con piu' di una figura, oltre 2 s di attesa, senza confronto, con
        persone_note spenta. anche_allarme_e_automazioni non conta piu' (un familiare non e' un estraneo su nessun
        canale). L'esito va in known_info (registro: riga «esito» persona_nota e riga «estraneo»)."""
        if vote is None or getattr(clip, "known", None) is not None:
            return
        if not pn_on:
            clip.known_info = {"silenziato": False, "esito_estraneo": "incerto", "motivo": "persone note spente"}
            return
        clip.known = False
        try:
            import fisionomia
            ir = bool(vote.best and infrared(vote.best[2]))
            why = None
            if getattr(clip, "multi_frames", 0) >= MULTI_MIN_FRAMES:
                why = "piu' di una figura"
            elif not pn.get("anche_col_buio", False) and (ir or presenza.is_dark(presenza.settings(cfg), dt.datetime.now())):
                why = "col buio"
            elif not centrale_disarmata():
                why = "centrale non disarmata"
            # il riconoscimento gira anche quando non si puo' silenziare: l'esito va nel registro (persona_nota)
            t0 = time.monotonic()
            if observed is not None and len(observed) < 2 and why is None:
                why = "persona vista poco (meno di 2 immagini buone)"
            box = {}
            crops = observed if observed and len(observed) >= 2 else list(vote.person_crops) + list(vote.recent_crops)
            th = threading.Thread(target=lambda: box.update(r=fisionomia.recognize_live(cfg, crops, ir)), daemon=True)
            th.start()
            th.join(2.0)
            res = box.get("r")
            if th.is_alive() or res is None:
                clip.known_info = {"silenziato": False, "esito_estraneo": "incerto",
                                   "motivo": why or ("riconoscimento oltre 2 s" if th.is_alive() else "nessun confronto")}
                log.info("[%s] persone note: %s%s, notifiche come sempre", name, clip.known_info["motivo"],
                         " (e riconoscimento oltre 2 s)" if why and th.is_alive() else "")
                return
            chi = familiar_chi(cfg, res)
            ok, esito = judge_familiar(res, chi, pn_th, pn_support, why)
            log.info("[%s] persone note: %s %s (%s) %.0f%% (%d passaggi simili, %d ritagli, %.1f s) -> %s%s", name,
                     res["tipo"], res["nome"], chi, 100 * res["probabilita"], res["sostegno"], res["ritagli"],
                     time.monotonic() - t0, esito, " (non e' un estraneo)" if ok else
                     (f", {why}" if why else ""))
            res["gruppo"], res["esito_estraneo"] = chi, esito
            res["silenziato"] = ok
            if why:
                res["motivo"] = why
            clip.known_info = res
            clip.known = ok
            if ok:
                vote.watch_late = True
                threading.Thread(target=vote.late_check, args=(lambda c: fisionomia.recognize_live(cfg, [c], ir),),
                                 daemon=True).start()
        except Exception as e:
            log.warning("[%s] persone note: %s", name, e)

    def known_recheck(clip, vote) -> bool:
        """Alla chiusura di un evento silenziato: se dopo la conferma e' comparsa una figura non riconosciuta (o non
        valutabile), se le figure sono state piu' di una, o se i controlli non finiscono entro 3 s, il silenzio si
        toglie (foto, annuncio, spezzone; allarme e automazioni ripassano) e lo si scrive nel registro."""
        if not getattr(clip, "known", False):
            return False
        why = None
        if getattr(clip, "multi_frames", 0) >= MULTI_MIN_FRAMES:
            why = "piu' di una figura nell'evento"
        elif vote is not None:
            t_end = time.monotonic() + 3.0
            while vote.late_pending > 0 and vote.late_fail is None and time.monotonic() < t_end:
                vote.late_wake.set()
                time.sleep(0.1)
            if vote.late_fail:
                why = vote.late_fail
            elif vote.late_pending > 0:
                why = "controllo delle figure dopo la conferma non finito in 3 s"
        if why:
            clip.known = False
            if isinstance(getattr(clip, "known_info", None), dict):
                clip.known_info.update(silenziato=False, tolto_alla_chiusura=why)
            log.info("[%s] persone note: silenzio tolto alla chiusura (%s)", name, why)
            return True
        return False

    def still(clip) -> bool:
        """Evento da trattare come oggetto fermo (filtro oggetto fisso, come ieri anche alla conferma)."""
        return clip.fixed_object(getattr(clip, "fixed_cap", fixed_score))

    inherit_s = float(vc.get("eredita_conferma_secondi", 60))
    of = cfg.get("oggetto_fisso", {})
    fixed_on = bool(of.get("attivo", True))
    fixed_score = float(of.get("punteggio_massimo", 0.65)) if fixed_on else -1.0
    fixed_iou = float(of.get("sovrapposizione_minima", 0.6))
    sf = cfg.get("filtro_sfocati", {})
    blur_on = bool(sf.get("attivo", True))
    blur_h = float(sf.get("altezza_minima_px", 225)) * ANALYSIS_H / 1616  # riferita allo stream 2880x1616
    blur_min = float(sf.get("nitidezza_minima", 130))
    fog = FogFilter(cam, name)
    CFG.update(cfg)                 # per teach_object dallo spezzone dopo un riavvio
    scene = SceneMemory(name)
    state_img = {"img": None}       # ultimo fotogramma analizzato (per «l'oggetto e' ancora li'?» alla chiusura)
    SCENES[name], LAST_IMG[name] = scene, state_img
    import zone
    zones = zone.ZoneTracker(cam, name)    # zone a contorno libero, attive solo se la vista e' riconosciuta
    try:   # telecamera girata rispetto alle aree «dentro» (decisione 16): SOLO avviso, l'Estraneo non cambia
        area_view = zone.AreaViewCheck(cam, name)
        area_view = area_view if area_view.enabled else None
    except Exception as e:
        log.warning("[%s] controllo dell'inquadratura delle aree non avviato: %s", name, e)
        area_view = None
    area_shown = str(cam.get("nome") or cam.get("name") or name)
    recent: collections.deque = collections.deque()  # eventi chiusi: (voto, ultimo rilevamento monotonic)

    # analisi solo su evento della camera (approccio A: buffer in RAM sempre, decodifica all'evento)
    aa = cam.get("avvio_analisi") or {}
    wanted = [str(e) for e in aa.get("eventi", []) if str(e).strip()]
    buffer_s = max(2.0, float(aa.get("secondi_buffer", 10)))
    hold_s = max(1.0, float(aa.get("secondi_dopo_evento", 20)))
    trig = {"until": 0.0, "holding": set()}
    trig_lock = threading.Lock()
    src = None
    if aa.get("solo_su_evento") and not wanted:
        log.warning("[%s] analisi solo su evento ma nessun evento scelto: analisi continua", name)
    elif aa.get("solo_su_evento"):
        import camera_events

        def on_cam_event(eid, active):
            now_ = time.monotonic()
            with trig_lock:
                if active is True:
                    trig["holding"].add(eid)
                elif active is False:
                    trig["holding"].discard(eid)
                trig["until"] = max(trig["until"], now_ + hold_s)
            log.info("[%s] evento della camera: %s %s", name, camera_events.label(eid),
                     {True: "(inizio)", False: "(fine)"}.get(active, ""))
        src = camera_events.CameraEvents(cam, name, wanted, on_cam_event, cam_stop)
        log.info("[%s] analisi solo su evento della camera: %s (buffer %.0f s, si ferma %.0f s dopo)", name,
                 ", ".join(camera_events.label(w) for w in wanted), buffer_s, hold_s)
    src_t0 = time.monotonic()

    # veicoli in movimento (21/11 sera): stessi rilevamenti del modello, eventi e spezzoni a parte in VEICOLI/
    vw = None
    try:
        import veicoli
        if veicoli.camera_on(cam, cfg):
            # stop_event: all'arresto del servizio la chiusura del veicolo in corso e' rapida (vedi interrupt)
            vw = veicoli.VehicleWatch(cam, cfg, name, root, ffmpeg, now_fn, ANALYSIS_W, ANALYSIS_H,
                                      stop_event=stop_event)
            log.info("[%s] riconoscimento dei veicoli attivo", name)
    except Exception as e:
        log.warning("[%s] riconoscimento dei veicoli non avviato: %s", name, e)

    # indagine sugli appostamenti (docs/INDAGINE.md): raccolta con gli stessi rilevamenti, soglia di raccolta piu' bassa
    col = None
    try:
        import indagine
        if indagine.included(cfg, name):
            import indagine_raccolta
            col = indagine_raccolta.Collector(cfg, cam, name, ffmpeg, ANALYSIS_W, ANALYSIS_H, now_fn)
            log.info("[%s] indagine attiva", name)
    except Exception as e:
        log.warning("[%s] indagine non avviata: %s", name, e)
    col_thr = float(indagine.settings(cfg)["soglia_raccolta"]) if col is not None else 1.0
    col_mem = float(indagine.settings(cfg)["memoria_secondi"]) if col is not None else 0.0

    import dettaglio      # telecamere a due obiettivi: spezzone anche dall'obiettivo di dettaglio
    det_lock = threading.Lock()   # foto del dettaglio: una sola per evento (durante l'evento o alla chiusura)
    dfeed = dettaglio.start_feed(cam, cfg, name, ffmpeg, stop_event, keep_s=pre + (buffer_s + 15 if src else 0) + 2)
    backoff = 5
    while not stop_event.is_set():
        url = cam.get("url", "")
        copy_part = ["-map", "0:v:0", "-map", "0:a:0?", "-c:v", "copy", *([] if cam.get("input_args") else
                     ["-bsf:v", "dump_extra=freq=keyframe"]), "-c:a", "aac", "-b:a", "64k",
                     "-f", "mpegts", "-mpegts_flags", "+resend_headers", "pipe:1"]
        if src is None:
            rfd, wfd = os.pipe()
            src_in = (["-hwaccel", "videotoolbox", *cam["input_args"]] if cam.get("input_args") else   # prove con file
                      ["-rtsp_transport", "tcp", "-timeout", "15000000", "-hwaccel", "videotoolbox", "-i", url])
            cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", *src_in, *copy_part,
                   "-map", "0:v:0", "-vf", f"fps={fps},scale={ANALYSIS_W}:{ANALYSIS_H}", "-pix_fmt", "rgb24",
                   "-f", "rawvideo", f"pipe:{wfd}"]
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(wfd,), bufsize=0)
            os.close(wfd)
        else:   # solo copia nel buffer: la decodifica parte all'evento (Decoder)
            cmd = [ffmpeg, "-hide_banner", "-loglevel", "error",
                   *(cam["input_args"] if cam.get("input_args") else
                     ["-rtsp_transport", "tcp", "-timeout", "15000000", "-i", url]), *copy_part]
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        if blind is not None:
            blind.reset(time.monotonic())   # riscaldamento: prima del primo fotogramma chiave immagini grigie
        log.info("[%s] riconoscimento persone avviato (D-FINE-X, %s fps%s)", name, fps,
                 ", solo su evento" if src else "")
        started = time.time()
        try:   # lettura partita: da qui la telecamera deve mandare video (guasti, decisione 11 a; solo la prima volta)
            import guasti
            guasti.expect(name, str(cam.get("nome") or cam.get("name") or name))
        except Exception as e:
            log.warning("[%s] controllo del video non avviato: %s", name, e)
        err_lines: collections.deque[str] = collections.deque(maxlen=20)   # solo le ultime righe di ffmpeg
        threading.Thread(target=lambda: err_lines.extend(
            l.decode(errors="replace").strip() for l in p.stderr), daemon=True).start()

        # solo in RAM: i secondi "prima" configurati + al massimo un intervallo fra keyframe (GOP),
        # necessario perche' lo spezzone deve iniziare da un keyframe per essere visibile
        # su evento: anche i secondi_buffer prima dell'evento e il ritardo dell'analisi che recupera l'arretrato
        buf = TsBuffer(keep_s=max(pre + (buffer_s + 15 if src else 0), col_mem))
        state = {"clip": None, "vote": None, "dec": None, "vclip": None, "iclip": None}
        lock = threading.Lock()
        latest = {"frame": None, "t": 0.0}
        new_frame = threading.Event()
        done = threading.Event()

        def read_ts():
            rest = b""
            failed = set()      # spezzoni con una scrittura fallita (nel registro una volta sola)
            try:
                while True:
                    chunk = p.stdout.read(TS * 512)
                    if not chunk:
                        break
                    if stop_event.is_set():
                        # arresto: si legge e si butta fino alla fine, se no ffmpeg resta bloccato sulla pipe piena e
                        # non sente SIGTERM (10 s di attesa nella chiusura, revisione 26/11)
                        new_frame.set()     # il ciclo dell'analisi si sveglia subito, come prima
                        continue
                    data = rest + chunk
                    if data[:1] != b"\x47":
                        j = data.find(b"\x47")
                        data = data[j:] if j >= 0 else b""
                    cut = len(data) - len(data) % TS
                    rest = data[cut:]
                    t = time.monotonic()
                    anteprima.stream_alive(name)
                    with lock:
                        buf.add(t, data[:cut])
                        # un errore di scrittura di uno spezzone (disco pieno...) non ferma la memoria tampone ne'
                        # l'analisi: prima faceva morire questo thread e ffmpeg restava bloccato sulla pipe
                        for key, what in (("clip", "evento"), ("vclip", "veicolo"), ("iclip", "indagine")):
                            f = state[key]
                            if not f:
                                continue
                            try:
                                f.write(data[:cut])
                            except Exception as e:
                                if id(f) not in failed:
                                    failed.add(id(f))
                                    log.warning("[%s] spezzone (%s) non scritto: %s", name, what, e)
                        if state["dec"]:
                            state["dec"].feed(data[:cut])
            except Exception as e:
                log.exception("[%s] lettura dello stream interrotta da un errore: %s", name, e)
            finally:
                done.set()
                new_frame.set()

        def read_frames():
            size = ANALYSIS_W * ANALYSIS_H * 3
            with os.fdopen(rfd, "rb", buffering=0) as f:
                while not stop_event.is_set():
                    data = bytearray()
                    while len(data) < size:
                        part = f.read(size - len(data))
                        if not part:
                            done.set()
                            new_frame.set()
                            return
                        data += part
                    latest["frame"], latest["t"] = bytes(data), time.monotonic()
                    new_frame.set()

        threading.Thread(target=read_ts, daemon=True).start()
        if src is None:
            threading.Thread(target=read_frames, daemon=True).start()
        if vw is not None:
            class VehicleIO:
                @staticmethod
                def start(t_from, make):
                    """Spezzone del veicolo: dal buffer in memoria e poi dallo stream, senza buchi (stesso lucchetto)."""
                    with lock:
                        t_head, head = buf.since_t(t_from)
                        state["vclip"] = c = make(head, t_head)
                    return c

                @staticmethod
                def detach():
                    with lock:
                        state["vclip"] = None
            vw.reset(VehicleIO)
        if col is not None:
            class CollectIO:
                @staticmethod
                def start(t_from, make):
                    """Spezzone dell'indagine: dalla memoria (3 min) e poi dallo stream, senza buchi."""
                    with lock:
                        t_head, head = buf.since_t(t_from)
                        state["iclip"] = c = make(head, t_head)
                    return c

                @staticmethod
                def detach():
                    with lock:
                        state["iclip"] = None
            col.reset(CollectIO)
            col.surv_event = lambda: state["clip"].base.name if state["clip"] is not None else None
        evs = {"fallback": False, "dec_t": 0.0}

        def event_frame():
            """Su evento: avvia/ferma la decodifica e restituisce il prossimo (t, fotogramma) o None."""
            now_ = time.monotonic()
            fb = now_ - src_t0 > camera_events.UNHEALTHY_AFTER_S and not src.healthy()
            if fb != evs["fallback"]:
                evs["fallback"] = fb
                if fb:
                    log.warning("[%s] eventi della camera non disponibili: analisi continua finche' non tornano", name)
                else:
                    log.info("[%s] eventi della camera di nuovo disponibili: analisi solo su evento", name)
            dec = state["dec"]
            with trig_lock:
                triggered = now_ < trig["until"] or bool(trig["holding"])
            # (niente attesa della coda: con piu' camere l'analisi e' piu' lenta dei fotogrammi in arrivo e la coda non
            # si svuota mai; dopo secondi_dopo_evento i fotogrammi rimasti non servono)
            want = fb or triggered or state["clip"] is not None or bool(hits)
            if want and dec is None:
                with lock:
                    t_start, head = buf.since_t(now_ - (0 if fb and not triggered else buffer_s))
                    state["dec"] = dec = Decoder(ffmpeg, fps, head, t_start)
                detector.attach(+1)
                anteprima.analysis(name, True)
                evs["dec_t"] = now_
                log.info("[%s] analisi avviata%s, dai %.1f s precedenti in memoria", name,
                         " (eventi non disponibili)" if fb and not triggered else " dall'evento", now_ - t_start)
            elif not want and dec is not None:
                with lock:
                    state["dec"] = None
                dec.stop()
                detector.attach(-1)
                anteprima.analysis(name, False)
                hits.clear()
                log.info("[%s] analisi in pausa dopo %.0f s (nessun evento della camera)", name, now_ - evs["dec_t"])
                return None
            if dec is None:
                stop_event.wait(0.3)
                return None
            got = dec.next(2)
            if got is None and dec.dead:
                log.warning("[%s] decodifica su evento interrotta: la riavvio", name)
                with lock:
                    state["dec"] = None
                dec.stop()
                detector.attach(-1)
                anteprima.analysis(name, False)
            return got

        hits: collections.deque[tuple[float, list, object]] = collections.deque()
        stats = {"n": 0, "ms": 0.0, "t0": time.monotonic()}
        n_frame = 0
        if src is None:
            detector.attach(+1)
            anteprima.analysis(name, True)
        min_h = float(ev["altezza_minima_persona_px"]) * ANALYSIS_H / 1616  # soglia riferita allo stream 2880x1616
        crashed = False
        try:
            while not stop_event.is_set() and not done.is_set():
                if retire is not None and retire.is_set() and state["clip"] is None and not hits \
                        and state["vclip"] is None and state["iclip"] is None:
                    retired.set()      # nessun evento aperto: ci si ferma qui (vedi la docstring)
                    log.info("[%s] impostazioni cambiate: analisi fermata senza eventi aperti", name)
                    break
                if src is not None:
                    got = event_frame()
                    if got is None:
                        continue
                    t, frame = got
                else:
                    if not new_frame.wait(2):
                        continue
                    new_frame.clear()
                    frame, t = latest["frame"], latest["t"]
                    if frame is None:
                        continue
                img = Image.frombuffer("RGB", (ANALYSIS_W, ANALYSIS_H), frame)
                # img resta il fotogramma GREZZO per tutto cio' che confronta immagini salvate o misura la scena
                # (accecamento, nebbia, zone, oggetti della scena, nitidezza, infrarosso, indagine, veicoli); img_a
                # (HLC acceso: alte luci compresse) va solo al modello, al VLM e alle foto degli eventi
                if blind is not None and src is None:
                    try:
                        br = blind.update(img, t, fog=fog.active, wall=now_fn())
                        if br is not None:
                            threading.Thread(target=on_blinding, args=(br, now_fn()), daemon=True,
                                             name=f"accecamento-{name}").start()
                    except Exception as e:
                        log.warning("[%s] controllo dell'accecamento: %s", name, e)
                img_a = img
                # HLC solo con luce scarsa e bagliori (automatico, 26/11); «modo: sempre» per averla sempre
                if hlc_on and (hlc_always or hlc_auto.update(img, time.monotonic())):
                    try:
                        img_a = sabotaggio.hlc(img, hlc_i)
                    except Exception as e:
                        log.warning("[%s] HLC non applicata: %s", name, e)
                t_inf = time.monotonic()
                tiles_now = tiles if n_frame % tiles_every == 0 else (1, 1)
                n_frame += 1
                show = anteprima.wants(name)  # Live view a pieno riquadro con i rilevamenti accesi
                fog.update(img, time.monotonic())
                zones.update(img, time.monotonic())
                if area_view is not None:
                    try:   # al massimo un confronto ogni 60 s; con nebbia o accecamento in corso non si giudica
                        import guasti
                        guasti.areas(cfg, area_shown, area_view.update(
                            img, time.monotonic(), skip=fog.active or bool(blind is not None and blind.alarm)))
                    except Exception as e:
                        log.warning("[%s] inquadratura delle aree non controllata (controllo spento): %s", name, e)
                        area_view = None      # un errore fisso non riempie il registro a ogni fotogramma
                state_img["img"] = img
                scene.check(img, time.monotonic())
                scene.event_open = state["clip"] is not None
                in_scene = []

                thr_s = fog.threshold(float(ev["soglia_confidenza"]))

                def drop(s_, b, _img=img, _out=in_scene, _cache={}, _thr=thr_s):
                    if s_ < _thr:
                        return None     # sotto la soglia della sorveglianza: solo per l'indagine, niente confronto
                    z = scene.is_object(_img, s_, b, _cache)
                    if z:
                        _out.append((s_, b))
                    return z
                want_objs = show or vw is not None
                # un solo passaggio del modello alla soglia piu' bassa che serve (raccolta dell'indagine); la
                # sorveglianza filtra poi alla sua (merge_boxes tiene i punteggi piu' alti: stesso risultato di prima)
                got_det = detector.persons(img_a, min(thr_s, col_thr), tiles_now, overlap,
                                           objects=want_objs, drop=drop if scene.objects else None)
                raw_all, objs = got_det if want_objs else (got_det, [])
                raw = [x for x in raw_all if x[0] >= thr_s]
                if col is not None:
                    try:
                        cp = []
                        for s_, b in raw_all:
                            hh = b[3] - b[1]
                            if hh < min_h:
                                continue
                            if blur_on and hh >= blur_h and sharpness(img, b) < blur_min:
                                continue
                            cp.append((s_, b))
                        if n_frame % 25 == 1 or not hasattr(col, "_fs"):   # luce e infrarosso ogni ~5 s
                            col._fs = indagine_raccolta.frame_stats(img)
                            col._ir = bool(infrared(img))
                        col.update(t, img, cp, {**col._fs, "ir": col._ir, "nebbia": fog.active})
                    except Exception as e:
                        log.exception("[%s] indagine: %s", name, e)
                if vw is not None:
                    try:
                        vw.update(t, img, objs)
                    except Exception as e:
                        log.exception("[%s] veicoli: %s", name, e)
                found = [(s, b) for s, b in raw if b[3] - b[1] >= min_h]
                zoned = [(s, b) for s, b in found if zones.ignored(b, ANALYSIS_W, ANALYSIS_H)]
                if zoned:
                    found = [x for x in found if x not in zoned]
                blurred = []
                if in_scene:
                    in_scene = merge_boxes(in_scene)
                    if ev["log_rilevamenti"]:
                        log.info("[%s] oggetto della scena ignorato: %s", name,
                                 ", ".join(f"{s_:.2f}" for s_, _ in in_scene))
                if blur_on and found:
                    kept = []
                    for s_, b in found:
                        if b[3] - b[1] >= blur_h and (sh := sharpness(img, b)) < blur_min:
                            blurred.append((s_, b))
                            if ev["log_rilevamenti"]:
                                log.info("[%s] scartato sfocato (insetto vicino all'obiettivo?): %.2f h=%.0fpx "
                                         "nitidezza %.0f", name, s_, b[3] - b[1], sh)
                        else:
                            kept.append((s_, b))
                    found = kept
                if show:
                    anteprima.publish(name, "analisi", ANALYSIS_W, ANALYSIS_H, found,
                                      [(s_, b) for s_, b in raw if b[3] - b[1] < min_h], blurred, objs,
                                      event=state["clip"] is not None, zoned=zoned, scene=in_scene)
                stats["n"] += 1
                stats["ms"] += (time.monotonic() - t_inf) * 1000
                if ev["log_rilevamenti"] and time.monotonic() - stats["t0"] >= 60:
                    with lock:
                        mem = sum(len(x[1]) for x in buf.segments)
                        span = buf.segments[-1][0] - buf.segments[0][0] if buf.segments else 0
                    log.info("[%s] analisi: %.1f fotogrammi/s, %.0f ms ciascuno, buffer RAM %.1f s / %.1f MB",
                             name, stats["n"] / (time.monotonic() - stats["t0"]), stats["ms"] / max(stats["n"], 1),
                             span, mem / 1e6)
                    stats.update(n=0, ms=0.0, t0=time.monotonic())
                if ev["log_rilevamenti"] and found:
                    log.info("[%s] persona: %s", name,
                             ", ".join(f"{s:.2f} h={b[3] - b[1]:.0f}px" for s, b in found))
                clip = state["clip"]
                if found:
                    hits.append((t, found, img_a, img))
                while hits and t - hits[0][0] > float(ev["finestra_conferma_secondi"]):
                    hits.popleft()
                if clip is None and len(hits) >= int(ev["fotogrammi_conferma"]):
                    t_first, boxes, snap, snap_raw = hits[0]
                    wall_first = now_fn() - dt.timedelta(seconds=time.monotonic() - t_first)
                    with lock:
                        t_head, head = buf.since_t(t_first - pre)
                        state["clip"] = EventClip(root, name, t_first, wall_first, head, snap, boxes, t_head,
                                                  look_img=snap_raw)
                    if dfeed is not None:
                        state["clip"].detail = dfeed.open(state["clip"].base, t_first - pre, t_first, wall_first)
                    anteprima.event_open(name, True)
                    log.info("[%s] EVENTO: persona rilevata (%.2f) -> %s%s", name,
                             max(s for s, _ in boxes), state["clip"].base.name, " (filtro nebbia attivo)" if fog.active else "")
                    clip = state["clip"]
                    clip.ref_ir = infrared(snap_raw)
                    EVENT_ZONES[clip.base.name] = {"box": clip.ref_box, "look": clip.ref_look, "score": clip.max_score,
                                                   "moved": False, "clip": clip, "ir": clip.ref_ir}
                    while len(EVENT_ZONES) > 300:
                        EVENT_ZONES.popitem(last=False)
                    if fog.active:  # con la nebbia: cio' che non si muove non conta anche con punteggio piu' alto
                        clip.fixed_cap = fog.fixed_cap(max(fixed_score, 0.65))
                    for ht, hb, _, _ in hits:
                        clip.track(hb, fixed_iou, ht)
                    if verifier is None and vc.get("attiva", False):
                        verifier = _verifier    # seconda verifica caricata piu' tardi (dopo un caricamento fallito)
                    if verifier:
                        while recent and t_first - recent[0][1] > inherit_s:
                            recent.popleft()
                        state["vote"] = EventVote(verifier, name, vc, [v for v, _ in recent if v is not None])
                        state["vote"].event_id = clip.base.name
                        state["vote"].min_votes = fog.min_votes(state["vote"].min_votes)
                        state["vote"].on_confirm = lambda c=clip, v=state["vote"]: confirmed(c, v)
                        for th, tb, ti, _ in hits:
                            state["vote"].offer(th, ti, tb)
                    # (senza seconda verifica nessuna persona e' confermata: niente «estraneo», solo registro)
                    for _, hb, _, _ in hits:     # piedi gia' nell'area nei fotogrammi che aprono l'evento
                        if est.feet(clip, hb, wall_first):
                            break
                if clip is not None:
                    if found and state["vote"]:
                        state["vote"].offer(t, img_a, found)
                    if found:
                        est.feet(clip, found, now_fn())
                    # estraneo: piedi entrati nell'area dopo la conferma, o familiare non piu' sicuro (figura nuova dopo
                    # la conferma): si decide qui, l'invio in un thread (il ciclo dell'analisi non aspetta la rete)
                    if (state["vote"] is not None and not getattr(clip, "est_done", False)
                            and getattr(clip, "est_inside", None) is not None and getattr(clip, "known_done", False)):
                        est.check(clip, state["vote"], background=True)
                    if (dfeed is not None and getattr(clip, "detail", None) is not None
                            and getattr(clip, "detail_thread", None) is None
                            and any((getattr(clip, "est_sent", None) or {}).get(k) for k in ("telegram", "alexa"))):
                        clip.detail_thread = threading.Thread(target=detail_watch, args=(clip,), daemon=True,
                                                              name=f"dettaglio-foto-{name}")
                        clip.detail_thread.start()
                    if found and (getattr(clip, "acted", False) or getattr(clip, "est_touch", False)):
                        azioni_tuya.get(cfg).seen()  # estraneo ancora in vista: il ritorno si sposta
                    if found:
                        clip.track(found, fixed_iou, t)
                        clip.t_last_seen = t
                        clip.max_score = max([clip.max_score] + [s for s, _ in found])
                    too_long = t - clip.t_first > float(ev["durata_massima_secondi"])
                    if t - clip.t_last_seen > post or too_long:
                        with lock:
                            state["clip"] = None
                        finish(clip, state["vote"], ", durata massima" if too_long else "")
                        recent.append((state["vote"], clip.t_last_seen))
                        state["vote"] = None
                        hits.clear()
        except Exception as e:
            # un errore (es. memoria della GPU esaurita nel passaggio del modello) non deve spegnere per sempre
            # l'analisi della camera: si chiude l'evento, si ferma ffmpeg e si ricollega come dopo un'interruzione
            log.exception("[%s] analisi interrotta da un errore, la riavvio: %s", name, e)
            crashed = True
        finally:
            def close_open_event():
                with lock:
                    clip, state["clip"] = state["clip"], None
                if clip is not None:
                    finish(clip, state["vote"], ", interruzione")
                    recent.append((state["vote"], clip.t_last_seen))
                    state["vote"] = None

            if col is not None:
                try:
                    col.interrupt("arresto del servizio" if stop_event.is_set() else
                                  "impostazioni cambiate" if retired.is_set() else "stream interrotto")
                except Exception as e:
                    log.warning("[%s] indagine: chiusura: %s", name, e)
            if stop_event.is_set():
                # arresto del servizio: l'evento aperto si chiude per primo, prima di veicoli, decodifica e ffmpeg, cosi'
                # la sua chiusura parte subito e il servizio la aspetta entro il tempo dell'arresto (revisione 26/11)
                try:
                    close_open_event()
                except Exception as e:      # veicoli, decodifica e ffmpeg vanno fermati comunque
                    log.exception("[%s] chiusura dell'evento all'arresto: %s", name, e)
                try:
                    scene.save(force=True)  # «salvato» aggiornato all'arresto: l'oblio conta solo il tempo in analisi
                except Exception as e:
                    log.warning("[%s] memoria della scena all'arresto: %s", name, e)
            if vw is not None:
                try:
                    vw.interrupt(stopping=stop_event.is_set())
                except Exception as e:
                    log.warning("[%s] veicoli: chiusura: %s", name, e)
            if src is None:
                detector.attach(-1)
            elif state["dec"] is not None:
                state["dec"].stop()
                state["dec"] = None
                detector.attach(-1)
            anteprima.analysis(name, False)
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()
            close_open_event()      # stream interrotto o errore: dopo ffmpeg, cosi' lo spezzone ha anche la coda
            if retired.is_set():
                try:
                    scene.save(force=True)   # come all'arresto: la telecamera riparte con le impostazioni nuove
                except Exception as e:
                    log.warning("[%s] memoria della scena al ritiro: %s", name, e)
        if stop_event.is_set() or retired.is_set():
            break
        lasted = time.time() - started
        # ffmpeg scrive l'indirizzo completo: utente e password RTSP non vanno nel registro del servizio
        last = [re.sub(r"(rtsp://)[^/@\s]+@", r"\1***@", l) for l in list(err_lines)[-3:]]
        log.warning("[%s] riconoscimento: %s dopo %.0fs. %s", name, "analisi interrotta da un errore" if crashed
                    else "stream interrotto", lasted, " | ".join(last))
        backoff = 5 if lasted > 120 else min(backoff * 2, 30)
        segnale.Either(stop_event, retire).wait(backoff)
        if retire is not None and retire.is_set():
            retired.set()       # stream gia' interrotto: nessun evento aperto, ci si ferma subito
            break
    if dfeed is not None:
        dfeed.stop()
    try:
        import modello_condiviso
        modello_condiviso.get().need("cam:" + name, False)
    except Exception as e:
        log.warning("[%s] modello condiviso: %s", name, e)
    if retired.is_set() and not stop_event.is_set():
        try:   # niente «nessun video da 5 minuti» per una telecamera fermata apposta
            import guasti
            guasti.unexpect(name)
        except Exception as e:
            log.warning("[%s] controllo del video: %s", name, e)
