"""Prove offline dell'indagine (docs/INDAGINE.md), in una cartella temporanea. Uso: .venv/bin/python prove/prova_indagine.py"""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import indagine as I  # noqa: E402

ok = True


def check(c, m):
    global ok
    print(("OK   " if c else "FAIL ") + m)
    ok &= bool(c)


tmp = Path(tempfile.mkdtemp())
cfg = {"cartella_registrazioni": str(tmp), "localita": "prova", "latitudine": 45.00, "longitudine": 9.00}

# --- registro in catena
for i in range(5):
    I.log_row(cfg, "misurato", "prova", {"n": i})
v = I.verify_chain(cfg)
check(v["integra"] and v["righe"] == 5, f"catena integra con 5 righe: {v}")
kf = I.content_file(cfg, I._month())
lines = kf.read_text().splitlines()
j = json.loads(lines[2]); j["contenuto"]["n"] = 99; lines[2] = json.dumps(j)
kf.write_text("\n".join(lines) + "\n")
v = I.verify_chain(cfg)
check(not v["integra"] and v["contenuti_alterati"], "contenuto alterato a mano scoperto")
lines.pop(2); kf.write_text("\n".join(lines) + "\n")
v = I.verify_chain(cfg)
check(v["integra"] and v["contenuti_mancanti"] == 1, "contenuto eliminato: catena ancora integra, 1 mancante")
cf = I.chain_file(cfg, I._month())
cl = cf.read_text().splitlines(); del cl[1]; cf.write_text("\n".join(cl) + "\n")
check(not I.verify_chain(cfg)["integra"], "riga della catena tolta: rottura scoperta")

# --- orario sul giro dell'orologio
check(I.clock_median([23 * 60, 30, 60]) == 30, "orario mediano 23:00, 00:30, 01:00 = 00:30")
check(I.clock_distance(23 * 60 + 30, 30) == 60, "23:30 e 00:30 distano 60 minuti")

# --- giornata, buio, notte fonda
t = dt.datetime(2026, 11, 22, 3, 0)
check(I.giornata(cfg, t) == dt.date(2026, 11, 21), "le 3 di notte contano per la sera prima")
check(I.is_dark(cfg, t) and not I.is_dark(cfg, dt.datetime(2026, 11, 22, 12, 0)), "buio alle 3, luce a mezzogiorno")
check(I.notte_fonda(cfg, t) and not I.notte_fonda(cfg, dt.datetime(2026, 11, 22, 23, 0)), "notte fonda 00:30-05:30")

# --- luoghi e linea della recinzione (vista: recinzione orizzontale a y=0,5; sopra = oltre)
view = {"riferimenti": ["x"], "recinzione": [[0.0, 0.5], [1.0, 0.5]], "luoghi": [
    {"id": "L1", "nome": "giardino", "lato": "dentro", "punti": [[0, 0.6], [1, 0.6], [1, 1], [0, 1]]},
    {"id": "L2", "nome": "cancello", "lato": "perimetro", "accesso": True, "punti": [[0.4, 0.5], [0.6, 0.5], [0.6, 0.6], [0.4, 0.6]]},
    {"id": "L3", "nome": "corte", "lato": "oltre", "punti": [[0, 0.2], [1, 0.2], [1, 0.5], [0, 0.5]]}]}
check(I.locate(view, 0.5, 0.8)["luogo"] == "L1", "piedi in giardino: Dentro")
check(I.locate(view, 0.5, 0.55)["luogo"] == "L2" and "accesso" in I.locate(view, 0.5, 0.55)["attributi"], "piedi al cancello: Perimetro, accesso")
check(I.locate(view, 0.5, 0.505)["lato"] == "oltre", "piedi sulla linea della recinzione: Oltre")
check(I.locate(view, 0.5, 0.3)["luogo"] == "L3", "piedi nella corte: Oltre")
check(I.locate(view, 0.5, 0.1)["nome"] == "resto oltre la recinzione", "oltre la linea fuori dai luoghi: resto oltre")
check(I.view_ready(view), "vista pronta")
print("OK" if ok else "DA RIVEDERE")
sys.exit(0 if ok else 1)
