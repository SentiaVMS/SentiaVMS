"""Prove del motore dell'indagine con scenari sintetici (docs/INDAGINE.md §12), in una cartella temporanea.
Uso: .venv/bin/python prove/prova_indagine_motore.py"""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import indagine as I  # noqa: E402
import indagine_motore as M  # noqa: E402

ok = True


def check(c, m):
    global ok
    print(("OK   " if c else "FAIL ") + m)
    ok &= bool(c)


def fresh():
    tmp = Path(tempfile.mkdtemp())
    cfg = {"cartella_registrazioni": str(tmp), "latitudine": 45.00, "longitudine": 9.00,
           "indagine": {"attiva": True, "telecamere": ["A"], "avvisi_telegram": False}}
    I.save_places(cfg, {"inquadrature": [{"id": "V1", "camera": "A", "nome": "vista", "riferimenti": ["x"],
        "recinzione": [[0, 0.5], [1, 0.5]], "luoghi": [
            {"id": "porta", "nome": "porta di casa", "lato": "dentro", "ingresso_casa": True, "punti": [[0, 0.9], [0.2, 0.9], [0.2, 1], [0, 1]]},
            {"id": "giardino", "nome": "giardino", "lato": "dentro", "punti": [[0, 0.6], [1, 0.6], [1, 1], [0, 1]]},
            {"id": "cancello", "nome": "cancello", "lato": "perimetro", "accesso": True, "confina": ["perim_sx"],
             "punti": [[0.4, 0.5], [0.6, 0.5], [0.6, 0.6], [0.4, 0.6]]},
            {"id": "perim_sx", "nome": "recinzione sinistra", "lato": "perimetro", "punti": [[0, 0.5], [0.4, 0.5], [0.4, 0.6], [0, 0.6]]},
            {"id": "perim_dx", "nome": "recinzione destra", "lato": "perimetro", "punti": [[0.6, 0.5], [1, 0.5], [1, 0.6], [0.6, 0.6]]},
            {"id": "corte", "nome": "corte", "lato": "oltre", "punti": [[0.3, 0.2], [0.8, 0.2], [0.8, 0.5], [0.3, 0.5]]},
            {"id": "corte_sx", "nome": "corte sinistra", "lato": "oltre", "punti": [[0, 0.2], [0.3, 0.2], [0.3, 0.5], [0, 0.5]]},
            {"id": "vicino", "nome": "porta del vicino", "lato": "oltre", "ingresso_altrui": True, "punti": [[0.8, 0.3], [1, 0.3], [1, 0.5], [0.8, 0.5]]},
            {"id": "campo", "nome": "campo", "lato": "oltre", "punti": [[0, 0], [1, 0], [1, 0.2], [0, 0.2]]}]}]})
    return cfg


N = [0]


def pres(cfg, t0, pts, cam="A", ferma=False, step=0.5):
    """pts: [(fx, fy), ...] un punto ogni `step` secondi."""
    N[0] += 1
    pid = f"PRES-{t0:%Y%m%d-%H%M%S}-{N[0]:05d}"
    path = [[round(i * step, 2), [x, y], "V1", 0.8, 200] for i, (x, y) in enumerate(pts)]
    dur = (len(pts) - 1) * step
    I.log_row(cfg, "misurato", "presenza", {"presenza": pid, "camera": cam, "inizio": t0.isoformat(),
              "fine": (t0 + dt.timedelta(seconds=dur)).isoformat(), "durata_s": dur, "secondi_visibile": int(dur),
              "punteggio_max": 0.8, "percorso": path, "ferma": ferma, "buio": I.is_dark(cfg, t0)})
    return pid


def stay(x, y, secs, step=0.5):
    return [(x + (0.01 if i % 2 else 0), y) for i in range(int(secs / step) + 1)]


def walk(a, b, secs, step=0.5):
    n = int(secs / step)
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


now = dt.datetime.now().replace(microsecond=0)
D = lambda d, h, m: (now - dt.timedelta(days=d)).replace(hour=h, minute=m, second=0)  # noqa: E731

# --- R1: sosta al cancello col buio in 3 sere (23:50, 00:10 della sera dopo, 23:40)
cfg = fresh()
a = pres(cfg, D(6, 23, 50), stay(0.5, 0.55, 180))
b = pres(cfg, D(4, 0, 10), stay(0.5, 0.55, 150))
c = pres(cfg, D(3, 23, 40), stay(0.5, 0.55, 200))
r = M.recompute(cfg)
sch = M._load(cfg, "schemi.json", {})
r1 = next((v for k, v in sch.items() if v["regola"] == "R1"), {})
check(r1.get("stato") == "Attivo" and r1.get("livello") == "medio",
      f"R1 sosta al cancello in 3 sere col buio -> Attivo medio ({r1.get('stato')}, {r1.get('frase')})")
check(r1.get("giornate") == 3, f"3 giornate (00:10 conta per la sera prima): {r1.get('giornate')}")
q = M._load(cfg, "coda.json", {})
check(all(e["pila"] == "Importanti" for e in q["episodi"]), "gli episodi dello schema sono fra gli importanti")
# l'autore li spiega: Risolto
for e in q["episodi"]:
    for f in e["figure"]:
        M.declare(cfg, {"tipo": "classificazione", "figura": f["id"], "chi": "2", "cosa": "N", "ruolo": "vicino"})
sch = M._load(cfg, "schemi.json", {})
r1 = next((v for k, v in sch.items() if v["regola"] == "R1"), {})
check(r1.get("stato") == "Risolto", f"spiegati tutti gli episodi: schema Risolto ({r1.get('stato')})")

# --- passaggio a passo normale oltre la recinzione: nessuna sosta
cfg = fresh()
pres(cfg, D(2, 22, 0), walk((0.31, 0.35), (0.79, 0.35), 12))
M.recompute(cfg)
e = M._load(cfg, "episodi.json", [])[0]
check(not e["figure"][0]["segnali"].get("SO"), "passaggio oltre la recinzione: nessuna sosta")
check(e["pila"] == "Singole", f"di notte va fra le singole ({e['pila']})")

# --- soste 20 minuti prima e dopo l'alba: 1 giornata
items = [(dt.datetime(2026, 11, 20, 6, 50), "2026-11-19", "a"), (dt.datetime(2026, 11, 20, 7, 30), "2026-11-20", "b")]
check(len(M.count_days(items)) == 1, "soste prima e dopo l'alba: 1 giornata")
items = [(dt.datetime(2026, 11, 20, 23, 55), "2026-11-20", "a"), (dt.datetime(2026, 11, 21, 0, 5), "2026-11-20", "b")]
check(len(M.count_days(items)) == 1, "soste alle 23:55 e alle 00:05: 1 giornata")

# --- R2: 3 passaggi a 10-15 minuti al cancello in 3 giornate
cfg = fresh()
for d in (5, 3, 1):
    for k in range(3):
        pres(cfg, D(d, 21, 0) + dt.timedelta(minutes=12 * k), walk((0.42, 0.55), (0.58, 0.55), 10))
M.recompute(cfg)
q = M._load(cfg, "coda.json", {})
check(len(q["pr_da_confermare"]) == 3, f"3 schede «è la stessa persona?»: {len(q['pr_da_confermare'])}")
sch = M._load(cfg, "schemi.json", {})
r2 = next((v for v in sch.values() if v["regola"] == "R2"), {})
check(r2.get("stato") == "Attivo", f"R2 ripassa piu' volte in 3 giornate -> Attivo ({r2.get('stato')})")
M.declare(cfg, {"tipo": "persone_diverse", "figure": q["pr_da_confermare"][0]["figure"]})
q = M._load(cfg, "coda.json", {})
check(len(q["pr_da_confermare"]) == 2, "«persone diverse»: la scheda cade")

# --- ingresso senza arrivo visibile di notte: importante; scavalco in vista
cfg = fresh()
night = now - dt.timedelta(minutes=20)
if not I.is_dark(cfg, night):
    night = D(1, 2, 14)
pres(cfg, night - dt.timedelta(days=0), walk((0.7, 0.8), (0.5, 0.95), 20))
pres(cfg, night - dt.timedelta(days=1), walk((0.9, 0.3), (0.9, 0.8), 20))
M.recompute(cfg)
eps = sorted(M._load(cfg, "episodi.json", []), key=lambda e: e["inizio"], reverse=True)
check(eps[0]["figure"][0]["segnali"]["IN"]["origine"] == "senza arrivo visibile" and eps[0]["pila"] == "Importanti",
      "ingresso senza arrivo visibile di notte: importante")
check(eps[1]["figure"][0]["segnali"]["IN"]["origine"] == "oltre la recinzione, fuori da un accesso",
      f"scavalca la recinzione in vista: {eps[1]['figure'][0]['segnali']['IN']['origine']}")
av = M._load(cfg, "avvisi.json", {"avvisi": []})["avvisi"]
check(len(av) >= 1, f"avviso «episodio importante non segnalato»: {[a['testo'] for a in av][:1]}")

# --- rientro di giorno (cancello -> porta), movimenti da casa, movimenti nella corte
cfg = fresh()
pres(cfg, D(1, 15, 0), walk((0.5, 0.4), (0.5, 0.55), 6) + walk((0.5, 0.56), (0.1, 0.95), 15))
pres(cfg, D(1, 16, 0), walk((0.1, 0.95), (0.6, 0.8), 30))
pres(cfg, D(1, 17, 0), walk((0.9, 0.4), (0.35, 0.25), 30))
M.recompute(cfg)
piles = [e["pila"] for e in M._load(cfg, "episodi.json", [])]
check(piles == ["Rientri", "Movimenti da casa", "Movimenti nella corte"], f"rientro, movimenti da casa, corte: {piles}")

# --- R7: due episodi brevi giudicati sospetti in 2 giornate -> Attivo medio
cfg = fresh()
x1 = pres(cfg, D(4, 12, 0), walk((0.42, 0.4), (0.58, 0.4), 10))
x2 = pres(cfg, D(2, 12, 5), walk((0.42, 0.4), (0.58, 0.4), 10))
M.recompute(cfg)
for x in (x1, x2):
    M.declare(cfg, {"tipo": "classificazione", "figura": x, "chi": "3", "cosa": "S"})
r7 = next((v for v in M._load(cfg, "schemi.json", {}).values() if v["regola"] == "R7"), {})
check(r7.get("stato") == "Attivo" and r7.get("livello") == "medio", f"R7 -> Attivo medio ({r7.get('stato')}, {r7.get('livello')})")

# --- messa in scena: schema separato con [VERIFICA]
cfg = fresh()
ids = [pres(cfg, D(d, 23, 0), stay(0.5, 0.55, 120)) for d in (5, 4, 3)]
M.declare(cfg, {"tipo": "messa_in_scena", "figure": ids})
sch = M._load(cfg, "schemi.json", {})
check(all(v.get("messa_in_scena") for v in sch.values() if v["regola"] == "R1") and sch,
      "episodi di messa in scena: solo schemi di messa in scena")
av = M._load(cfg, "avvisi.json", {"avvisi": []})["avvisi"]
check(any(a["testo"].startswith("[VERIFICA]") for a in av), "avviso con il prefisso [VERIFICA]")

print("OK" if ok else "DA RIVEDERE")
sys.exit(0 if ok else 1)
