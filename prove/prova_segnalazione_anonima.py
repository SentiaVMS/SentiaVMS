"""Prova (10/12): la segnalazione di un problema non porta fuori dal Mac nessun dato dell'utente.

Costruisce in cartelle temporanee impostazioni, dispositivi, abbinamenti di Telegram, archivio, registri e un
rapporto di arresto di macOS FINTI (nomi di fantasia), con dentro ogni tipo di dato personale; poi fa preparare la
segnalazione a segnalazione.py --crea (niente viene inviato) e controlla che nel file, nel titolo e nel testo non ce ne
sia traccia. Inserisce anche, letti al momento, il nome utente e il nome di questo Mac (mai stampati).
L'unico testo libero ammesso e' la descrizione scritta dall'utente.

  .venv/bin/python prove/prova_segnalazione_anonima.py
"""
import io
import shutil
import json
import os
import pwd
import socket
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
T = Path(tempfile.mkdtemp(prefix="prova-segnalazione-"))
FINTO = "dario_prova"                                   # utente del Mac finto (cartella di casa della prova)
CASA = T / "Users" / FINTO
DATI, LOG, REG = T / "dati", T / "registro", CASA / "Movies" / "SentiaVMS"
for d in (DATI, LOG, REG / "FORENSE" / "elementi", CASA / "Library/Logs/DiagnosticReports", CASA / "modelli"):
    d.mkdir(parents=True, exist_ok=True)

fails, oks = [], 0


def check(c, what):
    global oks
    oks += bool(c)
    if not c:
        fails.append(what)
    print("OK  " if c else "NO  ", what)


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


# ---------------------------------------------------------------- dati finti (composti qui: nel file non ci sono)
MAC = ":".join(["02", "1a", "2b", "3c", "4d", "5e"])                 # indirizzo MAC di fantasia (locale, non reale)
MAC_TRATTINI = "-".join(["02", "AA", "BB", "CC", "DD", "0F"])
TOKEN = "7" * 9 + ":" + "AAH" + "x" * 32                            # forma di un codice di bot di Telegram
PERCORSO_CASA = "/" + "Users" + "/" + FINTO + "/Library/Application Support/SentiaVMS"
VOLUME = "/" + "Volumes" + "/Disco di Dario"
UTENTE_VERO = pwd.getpwuid(os.getuid()).pw_name
NOMI_MAC = {h for h in (run(["/usr/sbin/scutil", "--get", "ComputerName"]), run(["/usr/sbin/scutil", "--get", "LocalHostName"]),
                        socket.gethostname().split(".")[0]) if h and len(h) >= 3 and h.lower() not in ("mac", "localhost")}
RETI_VERE = []
for dev in __import__("re").findall(r"Wi-Fi\nDevice: (\w+)", run(["/usr/sbin/networksetup", "-listallhardwareports"])):
    RETI_VERE += [x.strip() for x in run(["/usr/sbin/networksetup", "-listpreferredwirelessnetworks", dev]).splitlines()[1:]
                  if len(x.strip()) >= 3]

# tipo di dato -> valori che non devono uscire
PIANTATI = {
    "nome di telecamera": ["Telecamera del Melograno Est", "cortile"],
    "nome di file di un evento": ["Telecamera del Melograno Est_2026-12-10_10-11-12_PERSONA.mp4",
                                  "cortile_2026-12-10_09-08-07_PERSONA.mp4"],
    "nome di persona (archivio)": ["Ornella", "teodoro"],
    "identita' riconosciuta": ["Ornella"],
    "nome di veicolo (archivio)": ["Furgone di Bruno"],
    "targa": ["ZX987QW", "B-XY 1234", "KL55ABC"],
    "dispositivo": ["Lampione del viale", "faretto"],
    "ambiente (stanza)": ["Portico", "taverna"],
    "zona disegnata": ["aiuola"],
    "luogo": ["Borgo Fantasia", "44.123456", "10.654321", "44.12", "10.65"],
    "utente del Mac": [FINTO, UTENTE_VERO],
    "percorso della cartella di casa": [PERCORSO_CASA, VOLUME, "di Dario"],
    "nome del computer": sorted(NOMI_MAC) + ["Studio-di-Dario"],
    "indirizzo IP": ["192.168.1.50", "10.0.0.7", "192.0.2.44", "fe80::1c2b:3d4e:5f60:7a8b"],
    "indirizzo MAC": [MAC, MAC_TRATTINI],
    "nome di rete": ["Rete-Casa-Fantasia"] + RETI_VERE,
    "destinatario Telegram": ["anna_fantasia", "dario_fantasia", "555666777", "Gianmarco", "Ludovica"],
    "password e codici": ["SegretoRtsp99", TOKEN, "a1b2c3d4e5f6g7h8", "PassFinta!2026", "chiaveshellylunga0123456789",
                          "admin"],
    "codici del rapporto di arresto": ["0F1E2D3C-4B5A-6978-8796-A5B4C3D2E1F0", "11112222-3333-4444-5555-666677778888",
                                        "99998888-7777-6666-5555-444433332222"],
    "posta": ["dario@example.org"],
}

cfg = {
    "localita": "Borgo Fantasia (XX)", "latitudine": 44.123456, "longitudine": 10.654321,
    "cartella_registrazioni": str(REG),
    "nome_rete": "Rete-Casa-Fantasia",
    "notifiche_telegram": {"bot_token": TOKEN, "utenti": ["@anna_fantasia", {"utente": "@dario_fantasia", "comandi": True}]},
    "shelly": {"auth_key": "chiaveshellylunga0123456789", "server_uri": "shelly-99-eu.example.org"},
    "allarme_tuya": {"device_id": "bf0123456789abcdef", "local_key": "a1b2c3d4e5f6g7h8", "ip": "192.0.2.44"},
    "server_mcp": {"token": "codice-mcp-di-prova-0123"},
    "account": {"email": "dario@example.org", "password": "PassFinta!2026"},
    "pausa_per_telecamera": {"cortile": 5},           # voce del file che e' il nome di una telecamera
    "telecamere": [
        {"nome": "Telecamera del Melograno Est", "attiva": True, "_modello": "Tuya / Smart Life",
         "url": "rtsp://admin:SegretoRtsp99@192.168.1.50:554/stream1",
         "aree": [{"nome": "aiuola", "tipo": "dentro", "punti": [[0.1, 0.2], [0.3, 0.4], [0.5, 0.1]]}]},
        {"nome": "cortile", "attiva": False, "url": "rtsp://10.0.0.7:8554/profile0"},
    ],
}
(DATI / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
(DATI / "telegram_chat.json").write_text(json.dumps({"anna_fantasia": 555666777, "dario_fantasia": 444333222}))
(DATI / "tuya_dispositivi.json").write_text(json.dumps({"dispositivi": [
    {"nome": "Lampione del viale", "stanza": "Portico", "device_id": "bf00aa11bb22cc33dd", "mac": MAC}]}))
(DATI / "shelly_dispositivi.json").write_text(json.dumps([{"nome": "faretto", "stanza": "taverna", "device_id": "e4b0aa11"}]))

db = sqlite3.connect(REG / "FORENSE" / "elementi" / "elementi.sqlite")
db.execute("CREATE TABLE nodi (id TEXT, nome TEXT)")
db.execute("CREATE TABLE attributi (id TEXT, chiave TEXT, valore TEXT, PRIMARY KEY (id, chiave))")
db.executemany("INSERT INTO nodi VALUES (?, ?)", [("A-1", "Ornella"), ("A-2", "teodoro"), ("A-3", "Furgone di Bruno")])
db.executemany("INSERT INTO attributi VALUES (?, ?, ?)", [("A-3", "targa", "ZX987QW"), ("A-4", "targa", "B-XY 1234")])
db.commit()
db.close()

reti = " ".join(f"connesso alla rete «{r}»" for r in ["Rete-Casa-Fantasia"] + RETI_VERE)
righe = [
    "2026-12-10 10:11:12 INFO Telecamera del Melograno Est: evento aperto",
    f"2026-12-10 10:11:30 INFO evento salvato in {REG}/Telecamera del Melograno Est/2026/12/10/EVENTS/"
    "Telecamera del Melograno Est_2026-12-10_10-11-12_PERSONA.mp4",
    "2026-12-10 09:08:20 INFO cortile: spezzone cortile_2026-12-10_09-08-07_PERSONA.mp4 scritto",
    "2026-12-10 10:11:40 INFO estraneo: riconosciuto come Ornella (0.97), con teodoro",
    "2026-12-10 10:12:00 INFO veicolo chiuso: Furgone di Bruno arriva (targa KL55ABC), targa letta: KL55ABC (anche ZX987QW e B-XY 1234)",
    "2026-12-10 10:12:05 INFO automazioni: Lampione del viale (Portico) acceso, faretto in taverna spento",
    "2026-12-10 10:12:06 INFO area aiuola: dentro",
    "2026-12-10 06:58:00 INFO alba a Borgo Fantasia (44.12/10.65), coordinate 44.123456, 10.654321",
    f"2026-12-10 10:12:10 INFO cartella dei dati {PERCORSO_CASA}, copia su {VOLUME}/SentiaVMS, utente {FINTO}",
    f"2026-12-10 10:12:11 INFO utente del Mac {UTENTE_VERO}",
    "2026-12-10 10:12:12 INFO nome del Mac: " + ", ".join(sorted(NOMI_MAC)) + " (Studio-di-Dario.local)",
    f"2026-12-10 10:12:13 INFO telecamere a 192.168.1.50 e 10.0.0.7, centrale 192.0.2.44, fe80::1c2b:3d4e:5f60:7a8b%en0",
    f"2026-12-10 10:12:14 INFO dispositivo {MAC} / {MAC_TRATTINI}",
    f"2026-12-10 10:12:15 INFO {reti}",
    "2026-12-10 10:12:16 INFO Telegram: messaggio a @anna_fantasia e a dario_fantasia (chat 555666777)",
    "2026-12-10 10:12:16 INFO Telegram: pulsante 'ignora' premuto da Gianmarco",
    "2026-12-10 10:12:16 INFO allarme: [cortile] ignorato da Ludovica",
    "2026-12-10 10:12:16 WARNING azioni: [cortile] allarme confermato da Gianmarco con il servizio in arresto: nessuno",
    f"2026-12-10 10:12:17 ERROR collegamento rtsp://admin:SegretoRtsp99@192.168.1.50:554/stream1 non riuscito",
    f"2026-12-10 10:12:18 ERROR richiesta https://api.telegram.org/bot{TOKEN}/sendPhoto fallita",
    "2026-12-10 10:12:19 INFO tuya: local_key a1b2c3d4e5f6g7h8, password PassFinta!2026, posta dario@example.org",
    "2026-12-10 10:12:20 ERROR errore nel giro dell'archivio",
    "Traceback (most recent call last):",
    f'  File "{PERCORSO_CASA}/codice/elementi.py", line 10, in giro',
    "    nome = trova('Ornella')",
    "KeyError: 'Ornella'",
    "2026-12-10 10:12:21 INFO fine",
]
(LOG / "recorder.log").write_text("\n".join(righe) + "\n")
(LOG / "launchd.err.log").write_text(f"avvio da {PERCORSO_CASA} sul Mac {', '.join(sorted(NOMI_MAC))}\n")

testa = {"app_name": "SentiaVMS", "app_version": "2.4.3", "bug_type": "309", "name": "SentiaVMS", "os_version": "macOS 27.2",
         "incident_id": "0F1E2D3C-4B5A-6978-8796-A5B4C3D2E1F0", "timestamp": "2026-12-10 10:12:22.00 +0100"}
corpo = {"crashReporterKey": "11112222-3333-4444-5555-666677778888", "bootSessionUUID": "11112222-3333-4444-5555-666677778888",
         "incident": "0F1E2D3C-4B5A-6978-8796-A5B4C3D2E1F0", "userID": 501, "procName": "SentiaVMS",
         "procPath": "/Applications/SentiaVMS.app/Contents/MacOS/SentiaVMS",
         "exception": {"type": "EXC_CRASH", "signal": "SIGABRT"},
         "asi": {"SentiaVMS": [f"errore aprendo {PERCORSO_CASA}/config.json per {UTENTE_VERO} su {', '.join(sorted(NOMI_MAC))}"]},
         "usedImages": [{"path": f"{PERCORSO_CASA}/libprova.dylib", "name": "libprova.dylib"}],
         "trialInfo": {"rollouts": [{"rolloutId": "0F1E2D3C-4B5A-6978-8796-A5B4C3D2E1F0"}]},
         "threads": [{"frames": [{"symbol": "main", "imageIndex": 0}]}]}
ips = CASA / "Library/Logs/DiagnosticReports" / f"SentiaVMS-2026-12-10-101222-{FINTO}.ips"
ips.write_text(json.dumps(testa) + "\n" + json.dumps(corpo, indent=1))
# rapporto troncato a meta' (JSON non leggibile): i codici del Mac non devono passare lo stesso
troncato = CASA / "Library/Logs/DiagnosticReports" / f"SentiaVMS-2026-12-09-080000-{FINTO}.ips"
troncato.write_text(json.dumps(testa) + "\n" + json.dumps({**corpo, "crashReporterKey": "99998888-7777-6666-5555-444433332222"},
                                                           indent=1)[:400])

# i valori ci sono davvero negli ingressi (altrimenti la prova passerebbe a vuoto)
ingressi = "\n".join(p.read_text(errors="replace") for p in [DATI / "config.json", DATI / "telegram_chat.json",
                     DATI / "tuya_dispositivi.json", DATI / "shelly_dispositivi.json", LOG / "recorder.log", ips,
                     troncato])
ingressi += " ".join(["Ornella", "teodoro", "Furgone di Bruno", "ZX987QW", "B-XY 1234"])      # nell'archivio
for tipo, valori in PIANTATI.items():
    for v in valori:
        check(v.lower() in ingressi.lower() or v in ips.name, f"ingresso: {tipo} presente nei dati finti")

# ---------------------------------------------------------------- segnalazione
DESCRIZIONE = "La Live view resta nera dopo l'aggiornamento"
env = {**os.environ, "HOME": str(CASA), "USER": FINTO, "LOGNAME": FINTO, "SENTIAVMS_DATI": str(DATI),
       "SENTIAVMS_CONFIG": str(DATI / "config.json"), "SENTIAVMS_LOG": str(LOG), "SENTIAVMS_MODELLI": str(CASA / "modelli"),
       "SENTIAVMS_SEGNALAZIONI": "http://127.0.0.1:9/non-usato"}
r = subprocess.run([sys.executable, "-I", str(CODE / "segnalazione.py"), "--crea"], input=json.dumps(
    {"descrizione": DESCRIZIONE, "passi": "Ho aperto la Live view", "allega": True}), capture_output=True, text=True,
    env=env, timeout=180)
check(r.returncode == 0, "segnalazione.py --crea finisce senza errori")
out = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
zpath = Path(out.get("file", "/nessuno"))
check(zpath.exists(), "file della segnalazione creato")
voci = {}
if zpath.exists():
    with zipfile.ZipFile(io.BytesIO(zpath.read_bytes())) as z:
        voci = {n: z.read(n).decode("utf-8", "replace") for n in z.namelist()}
for v in ("descrizione.txt", "sistema.json", "impostazioni.json", "registro/recorder.log", "errori.txt"):
    check(v in voci and len(voci[v]) > 20, f"uscita non vuota: {v}")
check(sum(n.startswith("arresti/") for n in voci) == 2, "uscita: due rapporti di arresto (anche quello troncato, ridotto)")
check(not any(n.endswith(".jpg") or n.endswith(".mp4") or n.endswith(".png") for n in voci), "uscita: nessuna immagine o filmato")
check(DESCRIZIONE in voci.get("descrizione.txt", ""), "la descrizione dell'utente c'e' com'e' stata scritta")
check("KeyError" in voci.get("errori.txt", ""), "l'errore del programma c'e' (con la sequenza delle chiamate)")

# tutto cio' che esce, nomi delle voci compresi; la descrizione dell'utente e' l'unico testo libero (qui senza dati)
uscita = "\n".join(list(voci) + list(voci.values()) + [out.get("titolo", ""), out.get("corpo", ""),
                   json.dumps(out.get("contenuto", []), ensure_ascii=False)])
bassa = uscita.lower()
for tipo, valori in PIANTATI.items():
    trovati = [v for v in valori if (v.lower() in bassa if tipo in ("utente del Mac", "nome del computer", "nome di rete")
                                      else v in uscita)]
    check(not trovati, f"uscita: nessun {tipo}" + (f" ({len(trovati)} trovati)" if trovati else ""))
check(str(CASA) not in uscita and str(T) not in uscita, "uscita: nessun percorso delle cartelle della prova")

# archivio presente ma non leggibile: non si sa quali nomi togliere -> registri e rapporti di arresto NON allegati
db_file = REG / "FORENSE" / "elementi" / "elementi.sqlite"
db_file.write_bytes(b"non e' un archivio" * 10)
r2 = subprocess.run([sys.executable, "-I", str(CODE / "segnalazione.py"), "--crea"], input=json.dumps(
    {"descrizione": DESCRIZIONE, "passi": "", "allega": True}), capture_output=True, text=True, env=env, timeout=180)
out2 = json.loads(r2.stdout.strip().splitlines()[-1]) if r2.stdout.strip() else {}
nomi2 = zipfile.ZipFile(out2["file"]).namelist() if out2.get("file") else []
check(r2.returncode == 0 and nomi2 and not any(n.startswith(("registro/", "arresti/")) or n == "errori.txt" for n in nomi2),
      "archivio non leggibile: registri e rapporti di arresto non allegati")
check(any("non allegati" in c for c in out2.get("contenuto", [])), "archivio non leggibile: lo dice nell'elenco del contenuto")

print(f"\n{oks} controlli riusciti, {len(fails)} falliti")
if fails:
    print("FALLITI:\n  " + "\n  ".join(fails))
    print(f"(file da guardare: {zpath})")
else:
    shutil.rmtree(T, ignore_errors=True)        # contiene il nome utente e il nome di questo Mac
sys.exit(1 if fails else 0)
