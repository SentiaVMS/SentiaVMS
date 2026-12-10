"""Prova (9/12): download dei modelli dell'assistente di installazione. Sito finto in locale, file di pochi kB,
cartelle temporanee: non scarica niente da fuori, non carica modelli (niente GPU, niente memoria).
  .venv/bin/python prove/prova_scarica_modelli.py
"""
import hashlib
import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
T = Path(tempfile.mkdtemp(prefix="prova-modelli-"))
SITO, MODELLI, INCLUSI = T / "sito", T / "modelli", T / "inclusi"
for d in (SITO, INCLUSI):
    d.mkdir()

fails, oks = [], 0


def check(c, what):
    global oks
    oks += bool(c)
    if not c:
        fails.append(what)
    print("OK  " if c else "NO  ", what)


def sha(b):
    return hashlib.sha256(b).hexdigest()


GRANDE = os.urandom(300_000)
PICCOLO = b"config" * 50
DENTRO = os.urandom(40_000)
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("antelope/dentro.onnx", DENTRO)
    z.writestr("antelope/altro.onnx", b"x" * 100)
ZIP = buf.getvalue()
INCL = b"codice del modello\n"
(SITO / "grande.bin").write_bytes(GRANDE)
(SITO / "piccolo.json").write_bytes(PICCOLO)
(SITO / "archivio.zip").write_bytes(ZIP)
(SITO / "sbagliato.bin").write_bytes(b"un altro file" * 10)
(INCLUSI / "volto").mkdir()
(INCLUSI / "volto/codice.py").write_bytes(INCL)

stato_sito = {"range": 0, "blocco": False, "auth": []}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        stato_sito["auth"].append(self.headers.get("Authorization"))
        name = self.path.lstrip("/").split("?")[0]
        if name == "drive" and stato_sito["blocco"]:
            body = b"<html>Troppe persone hanno scaricato questo file</html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        data = (SITO / ("grande.bin" if name == "drive" else name)).read_bytes()
        start = 0
        r = self.headers.get("Range")
        if r:
            start = int(r.split("=")[1].split("-")[0])
            stato_sito["range"] += 1
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        self.wfile.write(data[start:])


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
U = f"http://127.0.0.1:{srv.server_port}/"
visti_hf = []


class HF(http.server.BaseHTTPRequestHandler):       # finto Hugging Face: riceve il codice e rimanda all'altro sito
    def log_message(self, *a):
        pass

    def do_GET(self):
        visti_hf.append(self.headers.get("Authorization"))
        self.send_response(302)
        self.send_header("Location", U + "piccolo.json")
        self.end_headers()


hf = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HF)
threading.Thread(target=hf.serve_forever, daemon=True).start()
REV = "hf/hub/models--a--b/snapshots/abc"
elenco = {"versione": 1, "gruppi": [
    {"id": "base", "titolo": "Base", "descrizione": "", "obbligatorio": True, "elementi": [],
     "riferimenti": {"hf/hub/models--a--b/refs/main": "abc"},
     "file": [{"percorso": REV + "/model.safetensors", "byte": len(GRANDE), "sha256": sha(GRANDE), "fonte": U + "grande.bin"},
              {"percorso": REV + "/config.json", "byte": len(PICCOLO), "sha256": sha(PICCOLO), "fonte": U + "piccolo.json"}]},
    {"id": "volto", "titolo": "Volto", "descrizione": "", "obbligatorio": False, "elementi": [], "avviso": "solo ricerca",
     "file": [{"percorso": "volto/dentro.onnx", "byte": len(DENTRO), "sha256": sha(DENTRO), "fonte": U + "archivio.zip",
               "archivio": {"sha256": sha(ZIP), "byte": len(ZIP), "estrai": "dentro.onnx"}},
              {"percorso": "volto/codice.py", "byte": len(INCL), "sha256": sha(INCL), "incluso": True}]},
    {"id": "aspetto", "titolo": "Aspetto", "descrizione": "", "obbligatorio": False, "elementi": [],
     "file": [{"percorso": "fisionomia/pesi.pth", "byte": len(GRANDE), "sha256": sha(GRANDE), "fonte": U + "drive",
               "pagina": "https://esempio/pagina"}]},
    {"id": "rinvio", "titolo": "Rinvio", "descrizione": "", "obbligatorio": False, "elementi": [],
     "file": [{"percorso": "rinvio/c.json", "byte": len(PICCOLO), "sha256": sha(PICCOLO), "fonte": f"http://127.0.0.1:{hf.server_port}/x"}]},
    {"id": "rotto", "titolo": "Rotto", "descrizione": "", "obbligatorio": False, "elementi": [],
     "file": [{"percorso": "rotto/x.bin", "byte": 130, "sha256": sha(b"atteso"), "fonte": U + "sbagliato.bin"}]},
]}
(T / "elenco.json").write_text(json.dumps(elenco))
ENV = {**os.environ, "SENTIAVMS_MODELLI": str(MODELLI), "SENTIAVMS_MODELLI_ELENCO": str(T / "elenco.json"),
       "SENTIAVMS_MODELLI_INCLUSI": str(INCLUSI), "HF_TOKEN": "segreto-di-prova"}


def run(*args, env=ENV):
    r = subprocess.run([sys.executable, "-I", str(CODE / "scarica_modelli.py"), *args], capture_output=True, text=True, env=env)
    return r.returncode, [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]


code, out = run("--stato")
s = out[0]
check(code == 0 and not s["pronto"] and [g["installato"] for g in s["gruppi"]] == [False] * 5, "all'inizio niente è installato")
check(s["gruppi"][0]["da_scaricare"] == len(GRANDE) + len(PICCOLO) and s["gruppi"][1]["da_scaricare"] == len(DENTRO),
      "da scaricare: i file inclusi nel pacchetto non contano")

# ripresa: metà del file grande è già lì
p = MODELLI / REV / "model.safetensors.parte"
p.parent.mkdir(parents=True)
p.write_bytes(GRANDE[:120_000])
code, out = run("--scarica", "base")
check(code == 0 and out[-1] == {"evento": "fine", "ok": True, "errori": 0, "pronto": True}, "gruppo obbligatorio scaricato: pronto")
check(stato_sito["range"] == 1 and (MODELLI / REV / "model.safetensors").read_bytes() == GRANDE and not p.exists(),
      "download ripreso da dove era arrivato, file identico")
check((MODELLI / "hf/hub/models--a--b/refs/main").read_text() == "abc", "riferimento della revisione scritto")
check([e["file"] for e in out if e["evento"] == "file"] == ["config.json", "model.safetensors"], "prima i file piccoli")
check(all(a is None for a in stato_sito["auth"]), "il codice di Hugging Face non va ad altri siti")

# il codice di accesso arriva a Hugging Face ma non al sito a cui rimanda
stato_sito["auth"].clear()
code, out = run("--scarica", "rinvio", env={**ENV, "SENTIAVMS_PROVA_SITO_HF": f"127.0.0.1:{hf.server_port}"})
check(code == 0 and visti_hf == ["Bearer segreto-di-prova"] and stato_sito["auth"] == [None]
      and (MODELLI / "rinvio/c.json").read_bytes() == PICCOLO, "rinvio a un altro sito: il codice di accesso non lo segue")

# archivio + file incluso
code, out = run("--scarica", "volto")
check(code == 0 and (MODELLI / "volto/dentro.onnx").read_bytes() == DENTRO and not (MODELLI / "volto/altro.onnx").exists(),
      "dall'archivio si estrae solo il file che serve")
check(not (MODELLI / ".scaricati").exists(), "archivio cancellato dopo l'estrazione")
check((MODELLI / "volto/codice.py").read_bytes() == INCL, "file incluso copiato dal pacchetto")

# il sito risponde con una pagina (Google Drive con il limite): errore con la pagina da aprire, poi file a mano
stato_sito["blocco"] = True
code, out = run("--scarica", "aspetto")
err = [e for e in out if e["evento"] == "errore"]
check(code == 1 and err and err[0]["codice"] == "pagina" and err[0]["pagina"] == "https://esempio/pagina"
      and err[0]["percorso"] == "fisionomia/pesi.pth", "pagina al posto del file: errore con la pagina e il file da portare")
check(not (MODELLI / "fisionomia/pesi.pth").exists(), "la pagina non viene salvata come modello")
code, out = run("--importa", "fisionomia/pesi.pth", str(SITO / "sbagliato.bin"))
check(code == 1 and not out[0]["ok"], "file a mano sbagliato: rifiutato")
code, out = run("--importa", "fisionomia/pesi.pth", str(SITO / "grande.bin"))
check(code == 0 and (MODELLI / "fisionomia/pesi.pth").read_bytes() == GRANDE, "file a mano giusto: accettato")
stato_sito["blocco"] = False

# impronta diversa: mai messo al suo posto
code, out = run("--scarica", "rotto")
check(code == 1 and not (MODELLI / "rotto/x.bin").exists() and not out[-1]["ok"], "impronta diversa: il file non viene tenuto")

# già fatto: niente da scaricare
n = len(stato_sito["auth"])
code, out = run("--scarica", "base,volto,aspetto")
check(code == 0 and out[0]["totale"] == 0 and len(stato_sito["auth"]) == n, "tutto presente: nessuna richiesta al sito")

# modelli gia' presenti in un'altra cartella (versione di prima): spostati, non riscaricati
M2 = T / "modelli2"
vecchia = T / "vecchia"
(vecchia / REV).mkdir(parents=True)
(vecchia / "blobs").mkdir()
(vecchia / "blobs/aa").write_bytes(GRANDE)
os.symlink(vecchia / "blobs/aa", vecchia / REV / "model.safetensors")        # come nella cache di Hugging Face
(vecchia / REV / "config.json").write_bytes(b"un'altra versione" + PICCOLO[17:])   # stessa dimensione, contenuto diverso
n = len(stato_sito["auth"])
code, out = run("--adotta", str(vecchia), env={**ENV, "SENTIAVMS_MODELLI": str(M2)})
fine = out[-1]
check(code == 0 and fine["adottati"] == 1 and fine["diversi"] == [REV + "/config.json"] and not fine["pronto"]
      and (M2 / REV / "model.safetensors").read_bytes() == GRANDE and not (vecchia / "blobs/aa").exists()
      and len(stato_sito["auth"]) == n, "modelli uguali gia' sul Mac: spostati senza download, quello diverso resta fuori")
code, out = run("--scarica", "base", env={**ENV, "SENTIAVMS_MODELLI": str(M2)})
check(code == 0 and out[0]["totale"] == len(PICCOLO) and out[-1]["pronto"], "dopo: si scarica solo cio' che manca davvero")

# aggiornamento dei modelli: l'elenco chiede un'altra revisione -> avviso di sostituzione, la vecchia si toglie alla fine
nuovo = json.loads(json.dumps(elenco))
gb = nuovo["gruppi"][0]
gb["riferimenti"] = {"hf/hub/models--a--b/refs/main": "def"}
for f in gb["file"]:
    f["percorso"] = f["percorso"].replace("/snapshots/abc/", "/snapshots/def/")
(T / "elenco2.json").write_text(json.dumps(nuovo))
E2 = {**ENV, "SENTIAVMS_MODELLI": str(M2), "SENTIAVMS_MODELLI_ELENCO": str(T / "elenco2.json")}
code, out = run("--stato", env=E2)
g0 = out[0]["gruppi"][0]
check(not g0["installato"] and g0["sostituisce"] and not out[0]["gruppi"][1]["sostituisce"], "revisione nuova nell'elenco: «sostituisce» quella di prima")
code, out = run("--scarica", "base", env=E2)
check(code == 0 and (M2 / "hf/hub/models--a--b/snapshots/def/model.safetensors").exists()
      and not (M2 / "hf/hub/models--a--b/snapshots/abc").exists()
      and (M2 / "hf/hub/models--a--b/refs/main").read_text() == "def", "dopo l'aggiornamento la revisione di prima è tolta")

# file rovinato dopo: lo trova la verifica
(MODELLI / "volto/dentro.onnx").write_bytes(b"y" * len(DENTRO))
code, out = run("--verifica")
check(code == 1 and out[0]["guasti"] == ["volto/dentro.onnx"], "verifica: trova il file rovinato")

# Mac con poca memoria
code, out = run("--stato", env={**ENV, "SENTIAVMS_MEMORIA_MINIMA_GB": "100000"})
check(not out[0]["memoria_ok"], "memoria sotto il minimo: segnalata")

# percorsi: app senza modelli dentro -> cartella dei dati
app = T / "SentiaVMS.app/Contents/Resources/codice"
app.mkdir(parents=True)
(app / "percorsi.py").write_text((CODE / "percorsi.py").read_text())
r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import percorsi; print(percorsi.modelli())",
                    str(app)], capture_output=True, text=True, env={**os.environ, "SENTIAVMS_DATI": str(T / "dati"), "SENTIAVMS_MODELLI": ""})
check(r.stdout.strip() == str(T / "dati/modelli"), "pacchetto senza modelli dentro: cartella dei dati")
(app.parent / "modelli").mkdir()
r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import percorsi; print(percorsi.modelli())",
                    str(app)], capture_output=True, text=True, env={**os.environ, "SENTIAVMS_DATI": str(T / "dati"), "SENTIAVMS_MODELLI": ""})
check(r.stdout.strip() == str((app.parent / "modelli").resolve()), "installazione dai sorgenti: modelli dentro l'app come prima")

import shutil  # noqa: E402
shutil.rmtree(T)
print(f"\n{oks} controlli riusciti, {len(fails)} falliti")
sys.exit(1 if fails else 0)
