"""Dati di FANTASIA per le schermate del manuale: telecamere, persone, veicoli, località, dispositivi ed eventi sono
tutti inventati; niente viene letto dalle impostazioni o dalle registrazioni vere.

    python dati_di_prova.py      ->  /tmp/SentiaVMS (oppure MANUALE_LAVORO):
                                     dati/ (impostazioni), Registrazioni/ (eventi con foto e filmato, archivio),
                                     live/<telecamera>.h264 (filmati per rtsp_finto.py)
Serve Pillow e un ffmpeg con libx264. Lo usa cattura.sh.
"""
import json
import os
import math
import random
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

QUI = Path(__file__).resolve().parent
CODE = QUI.parent.parent
LAVORO = Path(os.environ.get("MANUALE_LAVORO") or "/tmp/SentiaVMS")      # percorso neutro: compare nelle schermate
DATI, LIVE = LAVORO / "dati", LAVORO / "live"
REG = LAVORO / ("Recordings" if os.environ.get("MANUALE_LINGUA", "it") == "en" else "Registrazioni")
FF = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"      # serve libx264 (ffmpeg di Homebrew)
PORTA_RTSP = 48554
random.seed(7)
W, H = 1920, 1080

LINGUA = os.environ.get("MANUALE_LINGUA", "it")
# nomi di fantasia nella lingua delle schermate (i valori interni del config, come «esterna», restano quelli del file)
NOMI_EN = {"Ingresso": "Entrance", "Cortile": "Courtyard", "Vialetto": "Driveway", "Soggiorno": "Lounge",
           "Borgo Esempio": "Exampleton", "Casa": "Home", "Echo Show cucina": "Kitchen Echo Show",
           "Faro del cortile": "Courtyard floodlight", "Luci del portico": "Porch lights", "Esterno": "Outdoor",
           "Lampada": "Lamp", "Lampada da tavolo": "Table lamp", "Applique dell'atrio": "Hall wall light",
           "Abat-jour": "Bedside lamp", "Sala": "Dining room", "Atrio": "Hall", "Camera": "Bedroom",
           "Di notte": "At night", "Vista principale": "Main view", "Proprietà": "Property", "Centrale": "Alarm panel",
           "Accensione": "Power", "Anna": "Anna", "Dario": "Dario", "Marta": "Marta"}


def N(testo: str) -> str:
    """Nome di fantasia nella lingua delle schermate."""
    return NOMI_EN.get(testo, testo) if LINGUA == "en" else testo


CAMERE = [(N("Ingresso"), "esterna"), (N("Cortile"), "esterna"), (N("Vialetto"), "esterna"), (N("Soggiorno"), "interna")]
INGRESSO, CORTILE, VIALETTO, SOGGIORNO = (c for c, _ in CAMERE)


# ------------------------------------------------------------------------------------------------ scene disegnate
def scena(nome: str, notte: bool = False) -> Image.Image:
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    top, bot = ((40, 52, 70), (70, 86, 104)) if notte else ((150, 185, 215), (205, 220, 232))
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    g = (46, 58, 52) if notte else (96, 128, 84)
    d.polygon([(0, 620), (W, 560), (W, H), (0, H)], fill=g)
    if nome == INGRESSO:
        d.rectangle((1180, 180, 1920, 760), fill=(120, 110, 100) if not notte else (60, 58, 56))     # muro di casa
        d.rectangle((1400, 360, 1560, 760), fill=(70, 52, 40))                                          # porta
        d.rectangle((0, 560, 1180, 640), fill=(150, 150, 150) if not notte else (70, 70, 72))           # vialetto
        for x in range(60, 1100, 90):
            d.rectangle((x, 470, x + 16, 640), fill=(60, 60, 64))                                         # recinzione
        d.rectangle((40, 480, 1120, 496), fill=(60, 60, 64))
    elif nome == CORTILE:
        for cx, cy, r in ((300, 520, 160), (1600, 500, 190), (900, 560, 110)):
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(54, 92, 58) if not notte else (30, 46, 36))
        d.rectangle((1080, 430, 1240, 640), fill=(140, 110, 80))                                       # casetta
        d.polygon([(1060, 430), (1160, 360), (1260, 430)], fill=(110, 70, 50))
    elif nome == VIALETTO:
        d.polygon([(700, H), (1250, H), (1060, 560), (920, 560)], fill=(140, 140, 140) if not notte else (66, 66, 70))
        d.rectangle((0, 300, 620, 700), fill=(130, 120, 110) if not notte else (62, 60, 58))
        d.rectangle((140, 430, 520, 700), fill=(90, 90, 96))                                            # garage
    else:
        d.rectangle((0, 0, W, H), fill=(184, 172, 156))
        d.rectangle((0, 760, W, H), fill=(120, 90, 66))
        d.rectangle((200, 520, 860, 780), fill=(90, 110, 140))                                         # divano
        d.rectangle((1300, 250, 1700, 700), fill=(230, 236, 240))                                      # finestra
    im = im.filter(ImageFilter.GaussianBlur(1.2))
    # grana e scritta dell'ora, come una telecamera
    noise = Image.effect_noise((W, H), 18).convert("RGB")
    im = Image.blend(im, noise, 0.05)
    return im


def persona(d: ImageDraw.ImageDraw, x: int, y: int, h: int, col=(40, 44, 52)):
    """Sagoma stilizzata in piedi: (x, y) = piedi al centro."""
    w = h * 0.34
    d.ellipse((x - h * .08, y - h, x + h * .08, y - h * .84), fill=col)
    d.polygon([(x - w / 2, y - h * .8), (x + w / 2, y - h * .8), (x + w * .38, y - h * .4), (x - w * .38, y - h * .4)], fill=col)
    d.polygon([(x - w * .32, y - h * .42), (x - w * .05, y - h * .42), (x - w * .1, y), (x - w * .34, y)], fill=col)
    d.polygon([(x + w * .05, y - h * .42), (x + w * .32, y - h * .42), (x + w * .34, y), (x + w * .1, y)], fill=col)
    return (int(x - w / 2 - 8), int(y - h - 8), int(x + w / 2 + 8), int(y + 6))


def ora(im: Image.Image, quando: datetime, cam: str):
    d = ImageDraw.Draw(im)
    d.text((40, 30), quando.strftime("%d-%m-%Y  %H:%M:%S"), fill=(255, 255, 255))
    d.text((W - 260, 30), cam, fill=(255, 255, 255))


def evento(cam: str, quando: datetime, notte: bool, esito: str = "PERSONA", secondi: int = 8):
    base = scena(cam, notte)
    giorno = REG / cam / quando.strftime("%Y/%m/%d") / "EVENTS"
    giorno.mkdir(parents=True, exist_ok=True)
    nome = f"{cam}_{quando.strftime('%Y-%m-%d_%H-%M-%S')}_{esito}"
    tmp = LAVORO / ".fotogrammi"
    shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir()
    fps, n = 15, secondi * 15
    x0, x1 = (200, 1300) if cam != VIALETTO else (960, 1000)
    y0, y1 = (720, 740) if cam != VIALETTO else (620, 1000)
    best = None
    for i in range(n):
        t = i / (n - 1)
        im = base.copy(); d = ImageDraw.Draw(im)
        x = x0 + (x1 - x0) * t + math.sin(t * 20) * 4
        y = y0 + (y1 - y0) * t
        h = 330 if cam != VIALETTO else 200 + 300 * t
        box = persona(d, int(x), int(y), int(h), (32, 34, 40) if not notte else (205, 210, 216))
        ora(im, quando + timedelta(seconds=i / fps), cam)
        im.save(tmp / f"{i:04d}.jpg", quality=88)
        if i == n // 2:
            best = (im.copy(), box)
    subprocess.run([FF, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(tmp / "%04d.jpg"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(giorno / f"{nome}.mp4")], check=True)
    im, box = best
    ImageDraw.Draw(im).rectangle(box, outline=(255, 40, 40), width=6)
    im.save(giorno / f"{nome}.jpg", quality=90)
    shutil.rmtree(tmp)


def riferimento(cam: str) -> str:
    import base64, io
    b = io.BytesIO(); scena(cam).resize((960, 540)).save(b, "JPEG", quality=80)
    return base64.b64encode(b.getvalue()).decode()


# ------------------------------------------------------------------------------------------------ impostazioni
def impostazioni():
    cfg = json.loads((CODE / "config.example.json").read_text())
    cfg["cartella_registrazioni"] = str(REG)
    if LINGUA != "it":
        cfg.setdefault("generale", {})["lingua"] = LINGUA
    cfg["localita"], cfg["latitudine"], cfg["longitudine"] = N("Borgo Esempio"), 45.0, 9.0
    tg = cfg.setdefault("notifiche_telegram", {})
    tg.update({"bot_token": "000000000:ESEMPIO-NON-VALIDO-ESEMPIO-NON-VALIDO1",
               "utenti": ["@giulia_esempio", {"utente": "@marco_esempio", "classifica": True, "telecamere": [INGRESSO, VIALETTO]}]})
    cfg.setdefault("eventi", {})["notifiche"] = {"estraneo": {"attivo": True, "pausa_minuti": 2}, "accecamento": {"attivo": True, "pausa_minuti": 10}}
    cfg.setdefault("notifiche_alexa", {})["account"] = [{"nome": N("Casa"), "token": "esempio",
                                                         "dispositivi": [{"id": "echo-1", "nome": N("Echo Show cucina")}]}]
    cfg["shelly"] = {"auth_key": "chiave-esempio", "server_uri": "shelly-esempio.example"}
    def azione(nome, stanza, did, tipo, durata):          # come la crea la pagina Automazioni scegliendo uno Shelly
        nome, stanza = N(nome), N(stanza)
        return {"attiva": True, "dispositivo": f"{nome} ({stanza})", "funzione": N("Accensione"), "stato": True,
                "stato_finale": False, "ritardo_secondi": 0, "durata_secondi": durata, "durata_con_telegram_secondi": 0,
                "avviso_dopo_secondi": 0, "testo_avviso": "", "resta_attiva_con_allarme": False, "device_id": did,
                "fonte": "shelly", "canale": 0, "tipo": tipo}
    cfg.setdefault("azioni_tuya", {})["azioni"] = [azione("Faro del cortile", "Esterno", "demo-faro", "presa", 120),
                                                   azione("Luci del portico", "Esterno", "demo-portico", "luce", 300)]
    cfg.setdefault("allarme_tuya", {}).update({"device_id": "demo-centrale", "ip": "10.0.0.9", "local_key": "esempio",
                                               "modalita_prova": False, "conferma_da_telegram": True, "nome_app": N("Centrale")})
    cams = []
    aree = {INGRESSO: [[0.02, 0.62], [0.60, 0.55], [0.62, 0.98], [0.02, 0.98]],
            CORTILE: [[0.05, 0.58], [0.95, 0.52], [0.98, 0.98], [0.03, 0.98]],
            VIALETTO: [[0.35, 0.55], [0.68, 0.55], [0.75, 0.98], [0.30, 0.98]]}
    for i, (nome, pos) in enumerate(CAMERE):
        c = {"nome": nome, "posizione": pos, "url": f"rtsp://127.0.0.1:{PORTA_RTSP}/{nome.lower()}",
             "_modello": ["tapo.ip", "hikvision.ip", "reolink.ip", "tuya.interna"][i], "attiva": pos == "esterna",
             "registrazione_continua": False, "giorni_conservazione": 7,
             "notifiche": {"estraneo": {"attivo": pos == "esterna", "pausa_minuti": 2, "telegram": True, "alexa": nome == INGRESSO,
                                        "allarme": nome == INGRESSO, "automazioni": nome != SOGGIORNO},
                           "accecamento": {"attivo": pos == "esterna", "pausa_minuti": 10, "telegram": True, "alexa": False,
                                           "allarme": False, "automazioni": False}}}
        if nome in aree:
            c["aree"] = [{"nome": N("Vista principale"), "riferimenti": [riferimento(nome)],
                          "zone": [{"nome": N("Proprietà"), "tipo": "dentro", "punti": aree[nome]}]}]
        cams.append(c)
    cfg["telecamere"] = cams
    sp = cfg.setdefault("simulazione_presenza", {})
    sp.update({"attiva": True, "dispositivi": [
        {"attivo": True, "nome": N("Lampada"), "stanza": N("Soggiorno"), "comportamento": "zona giorno", "device_id": "demo1", "canale": 0, "tipo": "luce"},
        {"attivo": True, "nome": N("Lampada da tavolo"), "stanza": N("Sala"), "comportamento": "zona giorno", "device_id": "demo2", "canale": 0, "tipo": "luce"},
        {"attivo": True, "nome": N("Applique dell'atrio"), "stanza": N("Atrio"), "comportamento": "passaggio", "device_id": "demo3", "canale": 0, "tipo": "luce"},
        {"attivo": True, "nome": N("Abat-jour"), "stanza": N("Camera"), "comportamento": "camera da letto", "device_id": "demo4", "canale": 0, "tipo": "luce"}]})
    cfg["programmazioni"] = [{"id": "demo-notte", "nome": N("Di notte"), "attiva": True,
                              "quando": {"tipo": "ogni_giorno", "fascia": "notte"}, "telecamere": [INGRESSO, CORTILE, VIALETTO],
                              "servizi": {"telegram": True, "alexa": True, "allarme": False, "automazioni": True}}]
    DATI.mkdir(parents=True, exist_ok=True)
    p = DATI / "config.json"; p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"); p.chmod(0o600)
    (DATI / ".installazione.json").write_text('{"passi": 1}')
    (DATI / "telegram_chat.json").write_text(json.dumps({"giulia_esempio": 111, "marco_esempio": 222}))
    # elenco dei dispositivi Shelly «letto dal cloud» (inventato): automazioni e simulazione di presenza lo usano
    shelly = [("Faro del cortile", "Esterno", "demo-faro", "presa"), ("Luci del portico", "Esterno", "demo-portico", "luce"),
              ("Lampada", "Soggiorno", "demo1", "luce"), ("Lampada da tavolo", "Sala", "demo2", "luce"),
              ("Applique dell'atrio", "Atrio", "demo3", "luce"), ("Abat-jour", "Camera", "demo4", "luce")]
    (DATI / "shelly_dispositivi.json").write_text(json.dumps({"aggiornato": "2026-12-09 08:00", "dispositivi": [
        {"nome": N(n), "stanza": N(st), "device_id": i, "canale": 0, "tipo": t, "modello": "esempio", "gen": 2}
        for n, st, i, t in shelly]}, indent=2, ensure_ascii=False))



# ------------------------------------------------------------------------------------------------ registro e archivio
def registro(cam: str, quando: datetime, esito: str, secondi: int):
    """Riga «esito» come quella della sorveglianza, perché l'archivio dell'analisi forense la legga."""
    import sys
    sys.path.insert(0, str(CODE))
    import registro_eventi
    cfg = json.loads((DATI / "config.json").read_text())
    nome = f"{cam}_{quando.strftime('%Y-%m-%d_%H-%M-%S')}_{esito}"
    base = Path(cam) / quando.strftime("%Y/%m/%d") / "EVENTS" / nome
    box = [420.0, 300.0, 560.0, 640.0]
    registro_eventi.append(cfg, {
        "tipo": "esito", "evento": nome, "camera": cam, "inizio": quando.isoformat(),
        "fine": (quando + timedelta(seconds=secondi)).isoformat(timespec="seconds"), "durata_s": float(secondi),
        "chiusura": "normale", "verdetto": esito, "conferma": "propria" if esito == "PERSONA" else None,
        "conferma_dopo_s": 1.6, "voti": {"person": 3} if esito == "PERSONA" else {"animal": 3},
        "oggetto_fisso": False, "spostato": True, "punteggio_max": 0.91, "nebbia": False, "buio": quando.hour >= 18,
        "infrarosso": quando.hour >= 18, "figure_max": 1, "immagine": [1280, 720],
        "riquadri": {"primo": box, "ultimo": box, "persona": box}, "percorso": [[0.0, box]], "collegati": [],
        "persona_nota": None, "esame": None, "impronta_aspetto": None,
        "uscite": {"foto": True, "alexa": False, "allarme": False, "automazioni": False, "luci": False},
        "estraneo": {"area": None, "piedi": None, "scattato": False, "canali": None},
        "file": {"video": str(base) + ".mp4", "video_sha256": None, "foto": str(base) + ".jpg", "foto_sha256": None}})


def live(cam: str):
    """Filmato in ciclo per la telecamera finta: la scena con una persona che passa, 12 s, H.264 senza fotogrammi B."""
    LIVE.mkdir(parents=True, exist_ok=True)
    tmp = LAVORO / ".live"
    shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir()
    base, fps, n = scena(cam), 15, 180
    quando = datetime(2026, 12, 9, 10, 30)
    for i in range(n):
        im = base.copy(); d = ImageDraw.Draw(im)
        t = i / (n - 1)
        if cam != SOGGIORNO and 0.2 < t < 0.8:
            tt = (t - 0.2) / 0.6
            persona(d, int(300 + 1100 * tt), 730, 320)
        ora(im, quando + timedelta(seconds=i / fps), cam)
        im.resize((1280, 720)).save(tmp / f"{i:04d}.jpg", quality=85)
    subprocess.run([FF, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(tmp / "%04d.jpg"), "-an",
                    "-c:v", "libx264", "-bf", "0", "-g", "30", "-pix_fmt", "yuv420p", "-x264-params", "slices=1",
                    "-bsf:v", "h264_mp4toannexb", "-f", "h264", str(LIVE / f"{cam.lower()}.h264")], check=True)
    shutil.rmtree(tmp)


def conversazione():
    """Una conversazione conclusa con l'assistente, da mostrare nella sua pagina."""
    d = DATI / "assistente" / "conversazioni"
    d.mkdir(parents=True, exist_ok=True)
    if LINGUA == "en":
        domanda = "Who walked past the entrance last night?"
        risposta = ("Last night the **Entrance** camera recorded someone at **19:22**: a person came in through the gate "
                    "and stopped at the front door for about 40 seconds.\n\n"
                    "| Time | Camera | Who | Outcome |\n|---|---|---|---|\n"
                    "| 19:22 | Entrance | Courier | Person passing by, no alert |\n\n"
                    "No alert was sent: the person stayed outside the property's “inside” area.")
        sintesi = "3 events"
    else:
        domanda = "Chi è passato ieri sera davanti all'ingresso?"
        risposta = ("Ieri sera la telecamera **Ingresso** ha registrato un passaggio alle **19:22**: una persona è "
                    "arrivata dal cancello e si è fermata davanti alla porta per circa 40 secondi.\n\n"
                    "| Ora | Telecamera | Chi | Esito |\n|---|---|---|---|\n"
                    "| 19:22 | Ingresso | Corriere | Persona di passaggio, nessun avviso |\n\n"
                    "Non è partito nessun avviso: la persona è rimasta fuori dall'area «dentro» della proprietà.")
        sintesi = "3 eventi"
    voci = [
        {"ruolo": "utente", "testo": domanda, "ora": "2026-12-09T08:02:11"},
        {"ruolo": "assistente", "pensiero": "", "immagini": [], "ora": "2026-12-09T08:02:40",
         "strumenti": [{"nome": "registro_eventi", "argomenti": {"periodo": "ieri"}, "stato": "ok", "secondi": 0.4,
                        "immagini": [], "sintesi": sintesi}],
         "testo": risposta},
    ]
    conv = {"id": "esempio", "titolo": domanda, "creata": "2026-12-09T08:02:11",
            "aggiornata": "2026-12-09T08:02:40", "voci": voci, "chiusa": True}
    (d / "esempio.json").write_text(json.dumps(conv, ensure_ascii=False, indent=1))


def archivio():
    """L'archivio dell'analisi forense legge le righe del registro; alcune classificazioni con nomi di fantasia."""
    os.environ["SENTIAVMS_CONFIG"] = str(DATI / "config.json")
    os.environ["SENTIAVMS_DATI"] = str(DATI)
    import sys
    sys.path.insert(0, str(CODE))
    import elementi
    cfg = json.loads((DATI / "config.json").read_text())
    # qui nessun modello gira: la regola «una persona solo con la sua impronta» non si applica mentre si preparano i dati
    elementi._prints_possible = False
    elementi.attach_body_prints = lambda *a, **k: {"fatte": 0, "impossibili": 0}
    elementi.sync(cfg, full=True)
    c = elementi.connect(cfg)
    # una persona si presenta e si classifica solo con la sua impronta: qui e' finta (nessun modello gira)
    for (rid,) in c.execute("SELECT id FROM rilevazioni").fetchall():
        c.execute("INSERT OR IGNORE INTO impronte VALUES (?,?,?,?,?)", (rid, "corpo", "", None, "colori"))
    c.commit()
    elementi.sync(cfg, full=True)
    c = elementi.connect(cfg)
    rows = c.execute("SELECT id, evento FROM rilevazioni WHERE da_classificare = 1 ORDER BY inizio").fetchall()
    nomi = [("familiari", N("Anna")), ("familiari", N("Dario")), ("vicini", N("Marta"))]
    scelte = [{"id": r[0], "gruppo": g, "nome": n} for r, (g, n) in zip(rows[:3], nomi)]
    if scelte:
        esito = elementi.classify(cfg, scelte)
        if isinstance(esito, dict) and esito.get("errore"):
            print("classificazioni di fantasia non riuscite:", esito["errore"])


if __name__ == "__main__":
    for vecchia in (DATI, LAVORO / "Registrazioni", LAVORO / "Recordings"):
        shutil.rmtree(vecchia, ignore_errors=True)
    impostazioni()
    oggi = datetime(2026, 12, 9)
    eventi = [(INGRESSO, 8, 14, False), (VIALETTO, 12, 41, False), (CORTILE, 17, 5, False),
              (INGRESSO, 19, 22, True), (CORTILE, 22, 47, True), (VIALETTO, 23, 58, True)]
    for cam, h, m, notte in eventi:
        q = oggi.replace(hour=h, minute=m, second=random.randint(0, 59))
        evento(cam, q, notte)
        registro(cam, q, "PERSONA", 8)
    q = oggi.replace(hour=15, minute=30, second=12)
    evento(CORTILE, q, False, "NON_CONFERMATO", 5)
    registro(CORTILE, q, "NON_CONFERMATO", 5)
    for cam, _ in CAMERE:
        live(cam)
    conversazione()
    archivio()
    (DATI / ".lingua_di_prova").write_text(LINGUA)
    print("fatto:", LAVORO)
