"""Prova dell'analisi comportamentale (comportamenti.py) senza toccare i dati veri.

  .venv/bin/python prove/prova_comportamenti.py

1. abitudini: lo stesso vicino esce per 6 giornate fra 18:30 e 19:05 -> abitudine con la fascia giusta; un'uscita alle
   22:10 e' «fuori dal solito», una alle 18:45 «come al solito», un altro tipo «prima volta»;
2. fasce separate: mattina e sera diventano due abitudini;
3. giorni della settimana: con meno di 14 giornate osservate non si dice «il martedi'»;
4. episodi: evento, sua figura e presenza dell'indagine nello stesso minuto = un comportamento;
5. archiviazione: le prove scelte vengono copiate (spezzone video intero dell'evento o tratto dello spezzone lungo,
   foto, spezzone dell'obiettivo di dettaglio) e verificate, l'analisi archiviata;
6. rotazione: con l'elenco dei trattenuti non leggibile non si cancella niente;
7. spazio sotto la riserva senza giorni da cancellare: raccolta dell'indagine sospesa, poi ripresa.
"""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import comportamenti as C  # noqa: E402

ok = True


def check(cond, msg):
    global ok
    print(("OK   " if cond else "ERR  ") + msg)
    ok = ok and bool(cond)


def obs(root, tipo, day, hm, cam="Cam A"):
    d = dt.date.fromisoformat(day)
    h, m = hm
    return {"id": f"O-{root}-{day}-{h}{m}", "giornata": day, "tipo": tipo, "soggetto": f"R-{root}{day}{h}{m}",
            "specie": "persona", "camera": cam, "inizio": f"{day}T{h:02d}:{m:02d}:00", "fine": None, "durata_s": 10,
            "minuto": h * 60 + m, "settimana": d.weekday(), "lato_inizio": "dentro", "lato_fine": "fuori",
            "notte": 0, "chi": {"radice": root, "titolo": root, "specie": "persona", "gruppo": "vicini"}}


# 1. abitudine e contesto
days = [(dt.date(2026, 11, 20) + dt.timedelta(days=i)).isoformat() for i in range(6)]
hist = [obs("A-lino", "esce", g, hm) for g, hm in zip(days, [(18, 30), (18, 40), (18, 50), (19, 5), (18, 45), (18, 35)])]
hab = C.habits(hist, dt.date(2026, 11, 26))
h = hab[("A-lino", "esce")]
check(len(h) == 1 and h[0]["abitudine"], "6 uscite fra 18:30 e 19:05: una abitudine")
lo, hi = h[0]["fascia"]
check(18 * 60 + 25 <= lo <= 18 * 60 + 40 and 18 * 60 + 50 <= hi <= 19 * 60 + 5,
      f"fascia {C._fmt_min(lo)}-{C._fmt_min(hi)}")
check(C.context(obs("A-lino", "esce", "2026-11-26", (22, 10)), hab)["esito"] == "fuori_abitudine", "22:10 fuori dal solito")
check(C.context(obs("A-lino", "esce", "2026-11-26", (18, 45)), hab)["esito"] == "abitudine", "18:45 come al solito")
check(C.context(obs("A-lino", "entra", "2026-11-26", (18, 45)), hab)["esito"] == "nuovo", "altro comportamento: prima volta")
two = [obs("A-x", "passa", g, (8, 0)) for g in days[:3]] + [obs("A-x", "passa", g, (20, 0)) for g in days[:2]]
hx = C.habits(two)[("A-x", "passa")]
check(len(hx) == 2 and [x["abitudine"] for x in hx] == [True, False], "mattina abitudine, sera ancora ricorrenza")
check(C.context(obs("A-x", "passa", "2026-11-26", (20, 5)), C.habits(two))["esito"] == "fuori_abitudine",
      "alle 20:05 fuori dalla fascia del mattino")

# 3. giorni della settimana
tue = [obs("A-t", "passa", (dt.date(2026, 11, 3) + dt.timedelta(days=7 * i)).isoformat(), (9, 0)) for i in range(4)]
filler = [obs("A-f", "passa", (dt.date(2026, 11, 3) + dt.timedelta(days=i)).isoformat(), (12, 0)) for i in range(28)]
hw = C.habits(tue + filler)[("A-t", "passa")][0]
check(hw["settimana"] == [1], f"4 martedi' su 28 giornate osservate: il martedi' ({hw['settimana']})")
hw2 = C.habits(tue[:3] + filler[:10])[("A-t", "passa")][0]
check(hw2["settimana"] == [], "con 10 giornate osservate nessun giorno della settimana")

# 4. episodi
t = dt.datetime(2026, 11, 30, 10, 0)
parts = []
for i, (fonte, k) in enumerate([("sorveglianza", "esito:EV"), ("sorveglianza", "esito:EV:f0"), ("indagine", "presenza:P")]):
    parts.append({"giornata": "2026-11-30", "tipo": "passa", "soggetto": f"R-{i}", "radice": "A-r", "specie": "persona",
                  "_t0": t + dt.timedelta(seconds=5 * i), "_t1": t + dt.timedelta(seconds=40 + 5 * i),
                  "_pri": C.PRIORITY[fonte] + (":" in k[6:]), "camera": "Cam A" if i < 2 else "Cam B",
                  "inizio": "", "fine": "", "durata_s": 40, "minuto": 600, "settimana": 0, "lato_inizio": "fuori",
                  "lato_fine": "fuori", "notte": 0, "dati": {"fonte": fonte}})
m = C._merge(parts, (30, 330))
check(len(m) == 1 and m[0]["soggetto"] == "R-0" and m[0]["dati"]["telecamere"] == ["Cam A", "Cam B"]
      and len(m[0]["dati"]["soggetti"]) == 3, "evento + figura + presenza (2 telecamere) = un comportamento")

# 5. archiviazione su una cartella di prova
tmp = Path(tempfile.mkdtemp(prefix="prova_comportamenti_"))
try:
    cfg = {"cartella_registrazioni": str(tmp), "telecamere": []}
    src = tmp / "Cam A" / "2026" / "11" / "30" / "EVENTS"
    src.mkdir(parents=True)
    vid, jpg = src / "Cam A_2026-11-30_10-00-00_PERSONA.mp4", src / "Cam A_2026-11-30_10-00-00_PERSONA.jpg"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10", "-t", "20",
                    "-c:v", "libx264", "-g", "10", str(vid)], check=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x180", "-frames:v", "1",
                    str(jpg)], check=True)
    (src / "DETTAGLIO").mkdir()
    shutil.copy(vid, src / "DETTAGLIO" / "Cam A_2026-11-30_10-00-00_PERSONA_NON_INQUADRATO.mp4")
    os.environ["SENTIAVMS_CONFIG"] = str(tmp / "config.json")
    import elementi as E
    E.db_path = lambda c: tmp / "FORENSE" / "elementi" / "elementi.sqlite"     # solo per la prova
    c = C.connect(cfg)
    c.execute("INSERT INTO analisi (giornata, eseguita_il, stato) VALUES ('2026-11-30', 'x', 'da_archiviare')")
    c.execute("""INSERT INTO prove (id, giornata, sorgente, foto_sorgente, da, a, soggetti, scelta) VALUES
                 ('P-1','2026-11-30',?,?,5.0,12.0,'[]','proposta'), ('P-2','2026-11-30',?,?,NULL,NULL,'[]','proposta')""",
              (str(vid), str(jpg), str(vid), str(jpg)))
    r = C.archive(cfg, "2026-11-30", ["P-1", "P-2"])
    kept = c.execute("SELECT * FROM prove WHERE id='P-1'").fetchone()
    check(r.get("tenute") == 2 and kept["scelta"] == "tenuta" and Path(kept["file"]).exists()
          and Path(kept["foto"]).exists(), "prova scelta copiata con la foto")
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                kept["file"]], capture_output=True, text=True).stdout or 0)
    check(5 <= dur <= 9, f"copiato solo il tratto (7 s, a fotogrammi chiave: {dur:.1f} s)")
    check(C._sha(Path(kept["file"])) == kept["sha256"], "impronta della copia")
    k2 = c.execute("SELECT * FROM prove WHERE id='P-2'").fetchone()
    d2 = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                               k2["file"]], capture_output=True, text=True).stdout or 0)
    check(k2["file"].endswith(".mp4") and 19 <= d2 <= 21 and Path(k2["foto"]).exists(),
          f"evento tenuto: spezzone video intero ({d2:.1f} s) e foto")
    check(Path(k2["file"][:-4] + "_dettaglio.mp4").exists(), "copiato anche lo spezzone dell'obiettivo di dettaglio")
    check(c.execute("SELECT stato FROM analisi").fetchone()[0] == "archiviata", "analisi archiviata")

    # 6. rotazione: elenco dei trattenuti non leggibile -> niente cancellato
    import recorder
    day = tmp / "Cam A" / "2026" / "11" / "20"
    day.mkdir(parents=True)
    (day / "x.ts").write_text("x")
    real = C.trattenuti
    C.trattenuti = lambda cfg: (_ for _ in ()).throw(RuntimeError("archivio bloccato"))
    rcfg = {"cartella_registrazioni": str(tmp), "_tutte_le_telecamere": [{"nome": "Cam A", "giorni_conservazione": 1}]}
    recorder.cleanup(rcfg)
    check((day / "x.ts").exists(), "archivio non leggibile: la rotazione non cancella niente")
    C.trattenuti = real

    # 7. spazio sotto la riserva senza giorni da cancellare: si sospendono gli spezzoni dell'indagine
    import collections, indagine
    shutil.rmtree(day)
    real_du = recorder.shutil.disk_usage
    Du = collections.namedtuple("Du", "total used free")
    recorder.shutil.disk_usage = lambda p: Du(100, 100, 0)
    try:
        recorder.cleanup(rcfg, recording=True)
        check(indagine.collection_suspended(rcfg), "spazio esaurito: raccolta dell'indagine sospesa")
        recorder.shutil.disk_usage = lambda p: Du(10 ** 13, 0, 10 ** 13)
        recorder.cleanup(rcfg, recording=True)
        check(not indagine.collection_suspended(rcfg), "spazio tornato: raccolta ripresa")
    finally:
        recorder.shutil.disk_usage = real_du
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("TUTTO OK" if ok else "ERRORI")
sys.exit(0 if ok else 1)
