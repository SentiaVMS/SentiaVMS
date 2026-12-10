"""Prova dello spostamento delle cartelle (sposta_cartelle.py, 2/12) su un archivio finto, senza servizio.

  .venv/bin/python prove/prova_sposta_cartelle.py

1. stesso disco: registrazioni spostate rinominando solo le cartelle delle telecamere e FORENSE (mai CODE);
   config aggiornato, percorsi completi nei database tradotti, radici_precedenti scritte, percorsi.risolvi;
2. archivio dell'analisi separato su un ALTRO disco (immagine disco temporanea): copia, verifica con impronte e
   controllo dei database, config, originali cancellati solo alla fine;
3. controlli: cartella annidata, destinazione occupata, spazio;
4. errore durante la copia: cartella di prima intatta, config invariato, copia parziale tolta.
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
ok = True


def check(cond, msg):
    global ok
    print(("OK   " if cond else "ERR  ") + msg, flush=True)
    ok = ok and bool(cond)


tmp = Path(tempfile.mkdtemp(prefix="prova_sposta_")).resolve()
dati = tmp / "dati"
dati.mkdir()
os.environ["SENTIAVMS_DATI"] = str(dati)
os.environ.pop("SENTIAVMS_CONFIG", None)
import percorsi  # noqa: E402
import sposta_cartelle as S  # noqa: E402
S.wait_idle = lambda stable_s=10.0: None                 # niente servizio da aspettare nella prova
S.stop_service = lambda: False
S.start_service = lambda: None
S.MARGIN = 1024 * 1024                                    # disco di prova da 60 MB (nell'uso vero: 5 GB)

rec = tmp / "SentiaVMS"
for cam in ("Cam A", "Cam B"):
    d = rec / cam / "2026" / "12" / "02" / "EVENTS"
    d.mkdir(parents=True)
    (d / f"{cam}_ev.mp4").write_bytes(os.urandom(4096))
(rec / "CODE").mkdir()
(rec / "CODE" / "recorder.py").write_text("# sviluppo: non si sposta mai")
fz = rec / "FORENSE" / "elementi"
fz.mkdir(parents=True)
(fz / "miniature").mkdir()
(fz / "miniature" / "R-1.jpg").write_bytes(b"jpg")
db = sqlite3.connect(str(fz / "elementi.sqlite"))
db.execute("CREATE TABLE rilevazioni (id TEXT, video TEXT, dati TEXT, n INTEGER)")
db.execute("INSERT INTO rilevazioni VALUES ('R-1', ?, ?, 3)",
           (str(rec / "Cam A/2026/12/02/EVENTS/Cam A_ev.mp4"),
            json.dumps({"miniatura": str(rec / "FORENSE/elementi/miniature/R-1.jpg")})))
db.commit()
db.close()
(rec / "FORENSE" / "sorveglianza").mkdir()
(rec / "FORENSE" / "sorveglianza" / "eventi_2026-12.jsonl").write_text(
    json.dumps({"impronta_aspetto": str(rec / "FORENSE/elementi/miniature/R-1.jpg")}) + "\n")
cfg = {"cartella_registrazioni": str(rec), "telecamere": [{"nome": "Cam A"}, {"nome": "Cam B"}],
       "versione_impostazioni": 2}
(dati / "config.json").write_text(json.dumps(cfg, indent=2))

# 3. controlli
c = S.check(cfg, "registrazioni", rec / "dentro")
check(not c["ok"] and "dentro" in c["errore"], "cartella dentro quella di adesso: rifiutata")
busy = tmp / "occupata"
(busy / "Cam A").mkdir(parents=True)
(busy / "Cam A" / "x").write_text("x")
c = S.check(cfg, "registrazioni", busy)
check(not c["ok"] and "c'è già" in c["errore"], "destinazione con lo stesso nome occupata: rifiutata")

# 1. stesso disco
new_rec = tmp / "Nuove" / "SentiaVMS"
new_rec.parent.mkdir()                                   # scelta con «Scegli…»: la cartella esiste
r = S.run("registrazioni", new_rec)
cfg1 = json.loads((dati / "config.json").read_text())
check(r["ok"] and r["stesso_disco"], "stesso disco: spostamento riuscito")
check((new_rec / "Cam A/2026/12/02/EVENTS/Cam A_ev.mp4").exists() and (new_rec / "FORENSE").exists()
      and not (rec / "Cam A").exists(), "telecamere e FORENSE rinominate")
check((rec / "CODE" / "recorder.py").exists() and not (new_rec / "CODE").exists(), "CODE non toccata")
check(cfg1["cartella_registrazioni"] == str(new_rec) and cfg1["radici_precedenti"][-1]["da"] == str(rec),
      "config: cartella nuova e radice precedente")
row = sqlite3.connect(str(new_rec / "FORENSE/elementi/elementi.sqlite")).execute("SELECT video, dati FROM rilevazioni").fetchone()
check(row[0].startswith(str(new_rec) + "/") and str(new_rec) in row[1], "percorsi completi nei database tradotti")
old_line = json.loads((new_rec / "FORENSE/sorveglianza/eventi_2026-12.jsonl").read_text())["impronta_aspetto"]
check(old_line.startswith(str(rec) + "/"), "registro in catena non riscritto")
check(percorsi.risolvi(old_line, cfg1) == new_rec / "FORENSE/elementi/miniature/R-1.jpg", "percorsi.risolvi lo traduce")
check(not (dati / ".spostamento_in_corso").exists(), "segno dello spostamento tolto")

# 2. archivio su un altro disco
img = tmp / "disco.dmg"
subprocess.run(["hdiutil", "create", "-quiet", "-size", "60m", "-fs", "APFS", "-volname", "SentiaVMSPROVA", str(img)],
               check=True)
mnt = Path(subprocess.run(["hdiutil", "attach", "-nobrowse", "-plist", str(img)], capture_output=True,
                          check=True).stdout.decode().split("<string>/Volumes/")[1].split("</string>")[0])
mnt = Path("/Volumes") / mnt
try:
    dst = mnt / "Archivio"
    # 4. errore durante la copia: nessun cambio
    real_copy = S.copy

    def broken(s, d):
        real_copy(s, d)
        raise RuntimeError("disco staccato (simulato)")
    S.copy = broken
    r = S.run("analisi", dst)
    cfg2 = json.loads((dati / "config.json").read_text())
    check(not r["ok"] and r["cartella_invariata"] and "cartella_analisi" not in cfg2
          and (new_rec / "FORENSE/elementi/elementi.sqlite").exists() and not dst.exists(),
          "errore a meta': archivio di prima intatto, config invariato, copia parziale tolta")
    S.copy = real_copy
    r = S.run("analisi", dst)
    cfg3 = json.loads((dati / "config.json").read_text())
    check(r["ok"] and not r["stesso_disco"], "altro disco: spostamento riuscito")
    check(cfg3["cartella_analisi"] == str(dst) and percorsi.analisi(cfg3) == dst, "config: archivio sul disco nuovo")
    check(not (new_rec / "FORENSE").exists() and (dst / "elementi/elementi.sqlite").exists(),
          "originali cancellati solo dopo la verifica")
    row = sqlite3.connect(str(dst / "elementi/elementi.sqlite")).execute("SELECT video, dati FROM rilevazioni").fetchone()
    check(row[0].startswith(str(new_rec) + "/") and str(dst) + "/elementi/miniature" in row[1],
          "database: percorsi dell'archivio tradotti, video delle registrazioni invariati")
    check(percorsi.risolvi(old_line, cfg3) == dst / "elementi/miniature/R-1.jpg", "risolvi segue due spostamenti")
finally:
    subprocess.run(["hdiutil", "detach", "-quiet", "-force", str(mnt)], check=False)
    subprocess.run(["rm", "-rf", str(tmp)], check=False)

print("TUTTO OK" if ok else "ERRORI")
sys.exit(0 if ok else 1)
