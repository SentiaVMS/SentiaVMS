"""Eventi di rilevamento emessi dalle telecamere stesse, per avviare l'analisi solo quando servono (scelta dell'autore
19/11, approccio A: lo stream e' sempre copiato in un buffer in RAM, la decodifica e D-FINE partono all'evento e
analizzano anche i secondi precedenti gia' in memoria).

Fonti (sola lettura, nessuna impostazione della camera viene cambiata):
- ONVIF (PullPoint): esterne Tuya/Xiongmai porta 80 senza password ("figura umana" UserAlarm/IVA/HumanShapeDetect,
  "movimento" RuleEngine/CellMotionDetector/Motion), interne Tuya con ONVIF porta 6688, EZVIZ porta 80 (admin + codice di
  verifica). Le credenziali sono quelle dell'url RTSP.
- Eventi proposti per modello (pulizia 19/11, scelta dell'autore: un solo tipo di evento, quello che funziona):
  interne Tuya (ONVIF porta 6688) -> solo "onvif:RuleEngine/CellMotionDetector/Motion" (inizio e fine, il piu' veloce:
  provato dal vivo 19/11); esterne Xiongmai (ONVIF dichiarato ma sempre vuoto) -> Tuya locale DP 115/185 (da provare).
  Smart Life (smartlife.py) funziona ma il servizio non lo usa (scelta dell'autore).
- Tuya in rete locale (porta 6668, tinytuya, connessione persistente): DP 115 movement_detect_pic (movimento; con il
  "filtro umanoide" acceso nell'app solo persone), 185 alarm_message, 141 decibel_upload (rumore). Sulle interne il
  rilevamento si accende nell'app Smart Life (DP 134 motion_switch).

Identificativi degli eventi in config (telecamere[i].avvio_analisi.eventi): "onvif:<topic senza prefissi>" (es.
"onvif:RuleEngine/CellMotionDetector/Motion") e "tuya:<dp>" (es. "tuya:115").

Uso:  .venv/bin/python camera_events.py --elenco ["nome camera"]   eventi disponibili per camera -> eventi_camere.json
      .venv/bin/python camera_events.py --ascolta ["nome camera"]  stampa gli eventi in arrivo (prova; Ctrl-C)
      .venv/bin/python camera_events.py --rilevamento "nome"         stato di rilevamento/umanoide/inseguimento (JSON)
      .venv/bin/python camera_events.py --attiva-rilevamento "nome"  accende dal cloud rilevamento e umanoide spenti
      .venv/bin/python camera_events.py --disattiva-rilevamento "nome"  li spegne (ritorno all'analisi continua)
      .venv/bin/python camera_events.py --inseguimento si|no "nome"  inseguimento acceso/spento (solo se diverso)
"""
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.parse
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))  # l'app lo lancia con python -I: la cartella dello script non e' nel path

import onvif  # noqa: E402
CATALOG = percorsi.dato("eventi_camere.json")
log = logging.getLogger("sentiavms")

TEV = 'xmlns:tev="http://www.onvif.org/ver10/events/wsdl"'
WSNT = 'xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2"'
WSA = "{http://www.w3.org/2005/08/addressing}"
ONVIF_PORTS = (80, 6688, 8000, 8899, 2020, 8080)
RESUBSCRIBE_S = 240
UNHEALTHY_AFTER_S = 90

# eventi ONVIF utili per avviare l'analisi (gli altri, es. immagine troppo scura, non si propongono)
MOTION_TOPIC = "RuleEngine/CellMotionDetector/Motion"
ONVIF_USEFUL = re.compile(r"motion|human|person|people|body|face|vehicle|intrusion|field|line|tripwire|crossing|"
                          r"loitering|object|pir|alarm|detect", re.I)
ONVIF_LABELS = [
    (re.compile(r"HumanShapeDetect|Human|Person|People|Body", re.I), "Figura umana"),
    (re.compile(r"Vehicle", re.I), "Veicolo"),
    (re.compile(r"Face", re.I), "Volto"),
    (re.compile(r"LineDetector|Tripwire|Crossing", re.I), "Attraversamento linea"),
    (re.compile(r"FieldDetector|Intrusion", re.I), "Intrusione in area"),
    (re.compile(r"CellMotionDetector|MotionAlarm|Motion", re.I), "Movimento"),
]
TUYA_EVENTS = {  # dp -> (codice nel modello Tuya, etichetta)
    "115": ("movement_detect_pic", "Movimento rilevato dalla camera"),
    "185": ("alarm_message", "Persona rilevata dalla camera"),
    "141": ("decibel_upload", "Rumore"),
    "212": ("initiative_message", "Persona o movimento rilevati dalla camera"),
}

# Funzioni di rilevamento della camera Tuya (lette e accese dal cloud, progetto in config "tuya"). Perche' la camera
# mandi gli eventi servono il rilevamento con notifica (134) e, per le persone, la figura umanoide (170).
# L'inseguimento (161) non serve agli eventi: e' una scelta per camera (config telecamere[i].inseguimento, si/no),
# applicata dalle Impostazioni e all'avvio del servizio (set_tracking).
DETECTION = [  # (codice, dp, etichetta, necessario)
    ("motion_switch", "134", "Rilevamento movimento con notifica", True),
    ("humanoid_filter", "170", "Rilevamento figura umanoide", True),
    ("motion_tracking", "161", "Inseguimento", False),
]


def topic_id(topic: str) -> str:
    """'tns1:RuleEngine/tnsxm:CellMotionDetector/Motion' -> 'RuleEngine/CellMotionDetector/Motion'."""
    return "/".join(p.split(":")[-1] for p in (topic or "").strip().split("/") if p)


def onvif_label(tid: str) -> str:
    for rx, lab in ONVIF_LABELS:
        if rx.search(tid):
            return f"{lab} (ONVIF {tid.split('/')[-1]})"
    return f"ONVIF {tid}"


def label(event_id: str) -> str:
    kind, _, rest = event_id.partition(":")
    if kind == "onvif":
        return onvif_label(rest)
    if kind == "tuya":
        return TUYA_EVENTS.get(rest, ("", f"DP {rest}"))[1] + " (Tuya locale)"
    return event_id


def cam_ip(cam: dict) -> str:
    return urllib.parse.urlsplit(cam.get("url", "")).hostname or ""


def onvif_ports(cam: dict) -> list[int]:
    out = []
    o = cam.get("onvif") if isinstance(cam.get("onvif"), dict) else {}
    cat = read_catalog().get(cam.get("nome", ""), {})
    for p in (o.get("porta"), cat.get("porta_onvif"), *ONVIF_PORTS):
        if p and int(p) not in out:
            out.append(int(p))
    return out


# --------------------------------------------------------------------------- ONVIF
class OnvifEvents:
    def __init__(self, cam: dict, timeout: float = 8):
        self.cam = cam
        self.c: onvif.Camera | None = None
        self.events_url = ""
        self.timeout = timeout

    def connect(self, ports=None):
        last = None
        for port in ports or onvif_ports(self.cam):
            try:
                c = onvif.Camera.from_rtsp(self.cam["url"], port, timeout=self.timeout)
                b = c.call(c.device_url, "<tds:GetCapabilities><tds:Category>Events</tds:Category></tds:GetCapabilities>")
                x = b.find(".//tt:Events/tt:XAddr", onvif.NS)
                if x is None or not (x.text or "").strip():
                    raise onvif.OnvifError("la camera non dichiara il servizio eventi")
                self.c = c
                self.events_url = f"http://{c.host}:{port}" + urllib.parse.urlsplit(x.text.strip()).path
                return port
            except onvif.OnvifError as e:
                last = e
        raise onvif.OnvifError(str(last) if last else "ONVIF non raggiungibile")

    def topics(self) -> list[str]:
        b = self.c.call(self.events_url, f"<tev:GetEventProperties {TEV}/>")
        ts = b.find(".//{http://docs.oasis-open.org/wsn/t-1}TopicSet")
        out = []

        def walk(el, path):
            for ch in el:
                tag = ch.tag.split("}")[-1]
                if tag == "MessageDescription":
                    continue
                p = f"{path}/{tag}" if path else tag
                if any(x.tag.endswith("MessageDescription") for x in ch):
                    out.append(p)
                walk(ch, p)
        if ts is not None:
            walk(ts, "")
        return list(dict.fromkeys(out))

    def subscribe(self) -> str:
        b = self.c.call(self.events_url, f"<tev:CreatePullPointSubscription {TEV}><tev:InitialTerminationTime>PT300S"
                                         "</tev:InitialTerminationTime></tev:CreatePullPointSubscription>")
        a = b.find(f".//{WSA}Address")
        if a is None or not (a.text or "").strip():
            raise onvif.OnvifError("iscrizione agli eventi rifiutata")
        u = urllib.parse.urlsplit(a.text.strip())
        return f"http://{self.c.host}:{self.c.port}{u.path}" + (f"?{u.query}" if u.query else "")

    def pull(self, pp: str, wait_s: int = 20) -> list[tuple[str, str, dict]]:
        """[(topic_id, operazione, {nome: valore})]"""
        # la camera puo' tenere aperta la richiesta fino a wait_s: la connessione deve aspettare di piu'
        old = self.c.timeout
        self.c.timeout = max(old, wait_s + 10)
        try:
            b = self.c.call(pp, f"<tev:PullMessages {TEV}><tev:Timeout>PT{wait_s}S</tev:Timeout>"
                                "<tev:MessageLimit>50</tev:MessageLimit></tev:PullMessages>")
        finally:
            self.c.timeout = old
        out = []
        for m in b.iter():
            if not m.tag.endswith("NotificationMessage"):
                continue
            topic = next((t.text for t in m.iter() if t.tag.endswith("}Topic")), "")
            msg = next((t for t in m.iter() if t.tag.endswith("}Message") and t.get("PropertyOperation") is not None), None)
            data = {s.get("Name"): s.get("Value") for s in m.iter() if s.tag.endswith("SimpleItem")}
            out.append((topic_id(topic), msg.get("PropertyOperation") if msg is not None else "", data))
        return out

    def unsubscribe(self, pp: str):
        try:
            self.c.call(pp, f"<wsnt:Unsubscribe {WSNT}/>")
        except Exception:
            pass


def active_value(data: dict) -> bool | None:
    """Stato dell'evento dai dati del messaggio: True/False se c'e' un valore booleano, None = impulso."""
    for k, v in data.items():
        if str(v).lower() in ("true", "false") and k not in ("VideoSourceConfigurationToken", "Source"):
            return str(v).lower() == "true"
    return None


# --------------------------------------------------------------------------- sorgente per una camera
class CameraEvents:
    """Ascolta gli eventi scelti di una camera; on_event(event_id, attivo) con attivo True/False (stato) o None
    (impulso). healthy() = almeno una fonte collegata e funzionante."""

    def __init__(self, cam: dict, name: str, wanted: list[str], on_event, stop: threading.Event):
        self.cam, self.name, self.on_event, self.stop = cam, name, on_event, stop
        self.onvif_ids = {w.split(":", 1)[1] for w in wanted if w.startswith("onvif:")}
        self.tuya_dps = {w.split(":", 1)[1] for w in wanted if w.startswith("tuya:")}
        self.ok: dict[str, float] = {}   # fonte -> ultimo contatto riuscito (monotonic)
        self.state: dict[str, bool] = {}
        if self.onvif_ids:
            threading.Thread(target=self._onvif_loop, daemon=True, name=f"ev-onvif-{name}").start()
        if self.tuya_dps:
            threading.Thread(target=self._tuya_loop, daemon=True, name=f"ev-tuya-{name}").start()

    def sources(self) -> list[str]:
        return (["onvif"] if self.onvif_ids else []) + (["tuya"] if self.tuya_dps else [])

    def healthy(self) -> bool:
        now = time.monotonic()
        return any(now - self.ok.get(s, -1e9) < UNHEALTHY_AFTER_S for s in self.sources())

    def _emit(self, eid: str, active):
        if active is not None:
            if self.state.get(eid) == active:
                return
            self.state[eid] = active
        self.on_event(eid, active)

    def _onvif_loop(self):
        backoff = 5
        while not self.stop.is_set():
            ev = OnvifEvents(self.cam)
            pp = None
            try:
                port = ev.connect()
                pp = ev.subscribe()
                t_sub = time.monotonic()
                # la fonte e' sana solo se le richieste di eventi riescono (non basta l'iscrizione)
                log.info("[%s] eventi ONVIF: iscritto (porta %d)", self.name, port)
                backoff = 5
                while not self.stop.is_set() and time.monotonic() - t_sub < RESUBSCRIBE_S:
                    t0 = time.monotonic()
                    msgs = ev.pull(pp)
                    self.ok["onvif"] = time.monotonic()
                    for tid, op, data in msgs:
                        if tid in self.onvif_ids:
                            act = active_value(data)
                            if op == "Initialized" and act is None:
                                continue
                            # le interne Tuya ripetono lo stato a ogni richiesta come "Initialized": vale anche la fine
                            # (False dopo True); _emit ignora le ripetizioni dello stesso stato
                            if op == "Initialized" and act is False and not self.state.get("onvif:" + tid):
                                self.state["onvif:" + tid] = False
                                continue
                            self._emit("onvif:" + tid, act)
                    if time.monotonic() - t0 < 0.5:   # camere che non aspettano (rispondono subito): niente giro a vuoto
                        self.stop.wait(0.5)
                ev.unsubscribe(pp)
            except Exception as e:
                log.warning("[%s] eventi ONVIF non disponibili: %s (riprovo fra %d s)", self.name, e, backoff)
                if pp:
                    ev.unsubscribe(pp)
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 60)

    def _tuya_loop(self):
        import tinytuya
        t = self.cam.get("tuya") or {}
        if not all(t.get(k) for k in ("device_id", "local_key")):
            log.error("[%s] eventi Tuya: mancano device_id/local_key in config (telecamere[i].tuya)", self.name)
            return
        backoff = 5
        while not self.stop.is_set():
            try:
                d = tinytuya.Device(t["device_id"], cam_ip(self.cam), t["local_key"],
                                    version=float(t.get("versione_protocollo", "3.3")), persist=True)
                d.set_socketTimeout(10)
                st = d.status()   # le esterne (Xiongmai) non rispondono allo stato ma mandano i DP: va bene
                if st and st.get("Error"):
                    raise RuntimeError(st.get("Error"))
                self.ok["tuya"] = time.monotonic()
                log.info("[%s] eventi Tuya locali: collegato", self.name)
                backoff = 5
                hb = time.monotonic()
                while not self.stop.is_set():
                    if time.monotonic() - hb > 8:
                        d.heartbeat(nowait=True)
                        hb = time.monotonic()
                    r = d.receive()
                    if r and r.get("Error") and "timeout" not in str(r.get("Error")).lower() and r.get("Err") != "902":
                        raise RuntimeError(r.get("Error"))
                    self.ok["tuya"] = time.monotonic()
                    for dp in ((r or {}).get("dps") or {}):
                        if str(dp) in self.tuya_dps:
                            self._emit("tuya:" + str(dp), None)
            except Exception as e:
                log.warning("[%s] eventi Tuya locali non disponibili: %s (riprovo fra %d s)", self.name, e, backoff)
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 60)


# --------------------------------------------------------------------------- elenco per le Impostazioni
def read_catalog() -> dict:
    try:
        return json.loads(CATALOG.read_text()).get("telecamere", {})
    except (OSError, ValueError, AttributeError):
        return {}


def tuya_product(cfg: dict, cam: dict) -> dict:
    """Prodotto Tuya della camera dal cloud: {modello, product_id}."""
    d = _cloud(cfg)._call("GET", f"/v2.0/cloud/thing/{cam['tuya']['device_id']}") or {}
    return {"modello": " ".join(str(d.get("product_name") or d.get("model") or "").split()),
            "product_id": d.get("product_id", "")}


def tuya_model_dps(cfg: dict, cam: dict) -> dict:
    """DP del modello Tuya della camera (dal cloud, se configurato): dp -> codice."""
    t = cfg.get("tuya", {})
    dev = (cam.get("tuya") or {}).get("device_id")
    if not dev or any("INSERISCI" in str(t.get(k, "INSERISCI")) for k in ("client_id", "secret")):
        return {}
    import recorder
    c = recorder.TuyaCloud(t.get("endpoint", "https://openapi.tuyaeu.com"), t["client_id"], t["secret"])
    c._ensure_token()
    model = json.loads(c._call("GET", f"/v2.0/cloud/thing/{dev}/model")["model"])
    return {str(p.get("abilityId")): p.get("code", "") for s in model.get("services", []) for p in s.get("properties", [])}


def _cloud(cfg: dict):
    t = cfg.get("tuya", {})
    if any("INSERISCI" in str(t.get(k, "INSERISCI")) for k in ("client_id", "secret")):
        raise RuntimeError("chiavi del cloud Tuya non compilate (Impostazioni -> Tuya Cloud)")
    import recorder
    c = recorder.TuyaCloud(t.get("endpoint", "https://openapi.tuyaeu.com"), t["client_id"], t["secret"])
    c._ensure_token()
    return c


def detection_status(cfg: dict, cam: dict, client=None) -> dict:
    """Stato delle funzioni di rilevamento dal cloud: {"funzioni": [{codice, dp, nome, necessaria, presente, attiva}],
    "da_attivare": [codici necessari presenti e spenti]} oppure {"errore": ...}. client: collegamento al cloud gia'
    aperto (piu' camere di seguito con un solo token)."""
    dev = (cam.get("tuya") or {}).get("device_id")
    if not dev:
        return {"errore": "camera senza dati Tuya (solo le camere Tuya hanno queste funzioni)"}
    try:
        if client is not None:
            client._ensure_token()   # rinnova solo se sta per scadere
        c = client or _cloud(cfg)
        model = json.loads(c._call("GET", f"/v2.0/cloud/thing/{dev}/model")["model"])
        codes = {p.get("code") for s in model.get("services", []) for p in s.get("properties", [])}
        values = {p.get("code"): p.get("value")
                  for p in (c._call("GET", f"/v2.0/cloud/thing/{dev}/shadow/properties") or {}).get("properties", [])}
    except Exception as e:
        return {"errore": f"cloud Tuya: {e}"}
    out = []
    for code, dp, nome, needed in DETECTION:
        out.append({"codice": code, "dp": dp, "nome": nome, "necessaria": needed, "presente": code in codes,
                    "attiva": values.get(code) if code in codes else None})
    return {"funzioni": out, "da_attivare": [f["codice"] for f in out if f["necessaria"] and f["presente"] and f["attiva"] is not True]}


def _issue(cfg: dict, cam: dict, values: dict, client=None) -> dict:
    """Invia dal cloud {codice: bool} (solo codici di DETECTION) e rilegge finche' la camera conferma."""
    allowed = {code for code, _, _, _ in DETECTION}
    values = {k: bool(v) for k, v in values.items() if k in allowed}
    dev = (cam.get("tuya") or {}).get("device_id")
    if not dev or not values:
        return detection_status(cfg, cam, client)
    try:
        c = client or _cloud(cfg)
        c._call("POST", f"/v2.0/cloud/thing/{dev}/shadow/properties/issue", {"properties": json.dumps(values)})
    except Exception as e:
        return {"errore": f"comando non riuscito: {e}"}
    st = {}
    for _ in range(6):   # la camera conferma al cloud dopo qualche istante
        time.sleep(1.5)
        st = detection_status(cfg, cam, c)
        cur = {f["codice"]: f["attiva"] for f in st.get("funzioni", [])}
        if st.get("errore") or all(cur.get(k) == v for k, v in values.items()):
            return st
    return st


def disable_detection(cfg: dict, cam: dict) -> dict:
    """Spegne dal cloud rilevamento movimento e figura umanoide (tornando all'analisi continua)."""
    st = detection_status(cfg, cam)
    if st.get("errore"):
        return st
    on = [f["codice"] for f in st["funzioni"] if f["necessaria"] and f["presente"] and f["attiva"]]
    return _issue(cfg, cam, {c: False for c in on}) if on else st


def enable_detection(cfg: dict, cam: dict, codes: list[str]) -> dict:
    """Accende dal cloud le funzioni necessarie indicate (rilevamento movimento, figura umanoide)."""
    needed = {code for code, _, _, n in DETECTION if n}
    return _issue(cfg, cam, {c: True for c in codes if c in needed})


def tracking_state(st: dict) -> bool | None:
    return next((f["attiva"] for f in st.get("funzioni", []) if f["codice"] == "motion_tracking" and f["presente"]), None)


def set_tracking(cfg: dict, cam: dict, on: bool, client=None) -> dict:
    """Inseguimento (DP 161) acceso/spento dal cloud, solo se diverso. Ritorna lo stato riletto."""
    st = detection_status(cfg, cam, client)
    if st.get("errore"):
        return st
    if not any(f["codice"] == "motion_tracking" and f["presente"] for f in st["funzioni"]):
        return dict(st, errore="la camera non ha l'inseguimento")
    if tracking_state(st) == on:
        return st
    log.warning("[%s] inseguimento %s dal cloud", cam.get("nome"), "acceso" if on else "spento")
    st = _issue(cfg, cam, {"motion_tracking": on}, client)
    if not st.get("errore") and tracking_state(st) != on:
        st["errore"] = "la camera non ha confermato (in linea?)"
    return st


def apply_tracking(cfg: dict):
    """All'avvio del servizio: allinea l'inseguimento delle camere Tuya a config (telecamere[i].inseguimento).
    Un solo collegamento al cloud (un token) per tutte le camere, e nessuno se non ce ne sono da allineare."""
    cams = [cam for cam in cfg.get("telecamere", [])
            if "inseguimento" in cam and (cam.get("tuya") or {}).get("device_id")]
    if not cams:
        return
    try:
        client = _cloud(cfg)
    except Exception as e:
        log.warning("inseguimento non allineato a config: cloud Tuya: %s", e)
        return
    for cam in cams:
        st = set_tracking(cfg, cam, bool(cam["inseguimento"]), client)
        if st.get("errore"):
            log.warning("[%s] inseguimento non allineato a config: %s", cam.get("nome"), st["errore"])


def tuya_settings(cam: dict) -> dict:
    """Impostazioni di rilevamento lette dalla camera (solo lettura): 134 movimento, 170 filtro umanoide."""
    t = cam.get("tuya") or {}
    try:
        import tinytuya
        d = tinytuya.Device(t["device_id"], cam_ip(cam), t["local_key"], version=float(t.get("versione_protocollo", "3.3")))
        d.set_socketTimeout(5)
        dps = (d.status() or {}).get("dps") or {}
        return {k: dps[k] for k in ("134", "170") if k in dps}
    except Exception:
        return {}


def build(cfg: dict, only: str | None = None) -> dict:
    new: dict = {}      # voci lette ora (le letture in rete restano fuori dal lucchetto)
    gone: set = set()   # camere senza indirizzo: nessun profilo (si rilegge da solo quando l'indirizzo c'e')
    for cam in cfg.get("telecamere", []):
        name = cam.get("nome", "")
        if only and name != only:
            continue
        if "INSERISCI" in cam.get("url", "") or not cam_ip(cam):
            gone.add(name)
            continue
        # profilo del modello: cosa mostrano le Impostazioni per questa camera
        entry = {"eventi": [], "letto": time.strftime("%Y-%m-%d %H:%M"), "tuya": bool(cam.get("tuya")),
                 "inseguimento": False, "rilevamento": False}
        notes = []
        onvif_ok = False
        dps: dict = {}
        if cam.get("tuya"):
            try:
                entry.update(tuya_product(cfg, cam))
                dps = tuya_model_dps(cfg, cam)
                codes = set(dps.values())
                entry["inseguimento"] = "motion_tracking" in codes
                entry["rilevamento"] = {"motion_switch", "humanoid_filter"} <= codes
            except Exception as e:
                notes.append(f"modello Tuya non letto dal cloud: {e}")
        try:
            ev = OnvifEvents(cam, timeout=4)
            entry["porta_onvif"] = ev.connect()
            topics = ev.topics()
            if any("HumanShapeDetect" in t for t in topics):
                # esterne Xiongmai: eventi ONVIF dichiarati ma sempre vuoti (prova 19/11)
                notes.append("Su questo modello gli eventi ONVIF non arrivano: si usano gli eventi della camera in rete locale.")
            elif MOTION_TOPIC in topics:
                entry["eventi"].append({"id": "onvif:" + MOTION_TOPIC, "nome": "Movimento rilevato dalla camera (ONVIF)"})
                onvif_ok = True
            else:
                for tid in topics:
                    if ONVIF_USEFUL.search(tid):
                        entry["eventi"].append({"id": "onvif:" + tid, "nome": onvif_label(tid)})
                        onvif_ok = True
        except Exception as e:
            notes.append(f"ONVIF: {e}")
        if cam.get("tuya"):
            if not onvif_ok:   # solo se ONVIF non c'e' o non funziona
                for dp, (code, lab) in TUYA_EVENTS.items():
                    if dp != "141" and (not dps or dps.get(dp) == code):
                        entry["eventi"].append({"id": "tuya:" + dp, "nome": lab})
            st = tuya_settings(cam)
            if st.get("134") is False:
                notes.append("rilevamento movimento spento sulla camera: si accende scegliendo \"Solo su evento\"")
            if "170" in st:
                entry["filtro_umanoide"] = bool(st["170"])
        entry["canale"] = ("ONVIF" if onvif_ok else "Tuya locale" if any(e["id"].startswith("tuya:") for e in entry["eventi"])
                           else "")
        if notes:
            entry["note"] = notes
        new[name] = entry
        gone.discard(name)
    # due letture insieme (due schede, due obiettivi): una alla volta rilegge il file e aggiunge solo le sue voci
    import fcntl
    with open(CATALOG.with_name(".eventi_camere.lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        cat = read_catalog()
        cat.update(new)
        for name in gone:
            cat.pop(name, None)
        tmp = CATALOG.with_name("." + CATALOG.name + ".tmp")   # nome fisso: si scrive solo col lucchetto
        try:
            tmp.write_text(json.dumps({"aggiornato": time.strftime("%Y-%m-%d %H:%M"), "telecamere": cat}, indent=2,
                                      ensure_ascii=False) + "\n")
            os.chmod(tmp, 0o600)
            tmp.replace(CATALOG)
        finally:
            tmp.unlink(missing_ok=True)
    return cat


def main():
    cfg = json.loads(percorsi.config().read_text())
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    only = args[0] if args else None
    if "--inseguimento" in sys.argv:   # --inseguimento si|no "nome"
        val = next((a for a in args if a in ("si", "no")), None)
        name = next((a for a in args if a not in ("si", "no")), None)
        cam = next((c for c in cfg.get("telecamere", []) if c.get("nome") == name), None)
        if cam is None or val is None:
            raise SystemExit(json.dumps({"errore": "uso: --inseguimento si|no \"nome camera\""}, ensure_ascii=False))
        print(json.dumps(set_tracking(cfg, cam, val == "si"), ensure_ascii=False))
        return
    if "--disattiva-rilevamento" in sys.argv:
        cam = next((c for c in cfg.get("telecamere", []) if c.get("nome") == only), None)
        if cam is None:
            raise SystemExit(json.dumps({"errore": f"camera {only!r} non trovata"}, ensure_ascii=False))
        log.warning("[%s] rilevamento spento dal cloud", only)
        print(json.dumps(disable_detection(cfg, cam), ensure_ascii=False))
        return
    if "--rilevamento" in sys.argv or "--attiva-rilevamento" in sys.argv:
        cam = next((c for c in cfg.get("telecamere", []) if c.get("nome") == only), None)
        if cam is None:
            raise SystemExit(json.dumps({"errore": f"camera {only!r} non trovata"}, ensure_ascii=False))
        st = detection_status(cfg, cam)
        if "--attiva-rilevamento" in sys.argv and st.get("da_attivare"):
            log.warning("[%s] attivazione dal cloud: %s", only, ", ".join(st["da_attivare"]))
            st = enable_detection(cfg, cam, st["da_attivare"])
        print(json.dumps(st, ensure_ascii=False))
        return
    if "--ascolta" in sys.argv:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
        stop = threading.Event()
        cat = read_catalog()
        for cam in cfg.get("telecamere", []):
            name = cam.get("nome", "")
            if (only and name != only) or (not only and not cam.get("attiva")) or name not in cat:
                continue
            wanted = (cam.get("avvio_analisi") or {}).get("eventi") or [e["id"] for e in cat[name].get("eventi", [])]
            if wanted:
                print(f"[{name}] ascolto: {', '.join(label(w) for w in wanted)}")
                CameraEvents(cam, name, wanted, lambda eid, a, n=name: print(
                    f"{time.strftime('%H:%M:%S')} [{n}] {label(eid)}: "
                    f"{'inizio' if a is True else 'fine' if a is False else 'evento'}", flush=True), stop)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            stop.set()
        return
    if only and not any(c.get("nome") == only for c in cfg.get("telecamere", [])):
        # camera appena aggiunta o rinominata: le Impostazioni non l'hanno ancora scritta nel file
        print("Telecamera non ancora salvata: premi «Salva».")   # l'app aggiunge «Riprova con «Aggiorna».»
        sys.exit(1)
    cat = build(cfg, only)
    if only and only not in cat:
        print("Indirizzo della telecamera da compilare (o non ancora salvato): completalo e premi «Salva».")
        sys.exit(1)
    for name, e in cat.items():
        if only and name != only:
            continue
        print(f"== {name}" + (f" [{e['modello']}]" if e.get("modello") else "") + f" eventi via {e.get('canale') or '-'}"
              + f", inseguimento {'si' if e.get('inseguimento') else 'no'}"
              + (f" (ONVIF porta {e['porta_onvif']})" if e.get("porta_onvif") else ""))
        for x in e.get("eventi", []):
            print(f"   {x['id']}: {x['nome']}")
        for n in e.get("note", []) + ([e["errore"]] if e.get("errore") else []):
            print(f"   nota: {n}")


if __name__ == "__main__":
    main()
