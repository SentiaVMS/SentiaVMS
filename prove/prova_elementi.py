"""Prova delle operazioni sui nodi (archivio in una cartella temporanea): associa, etichette, stacca, annulla."""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import elementi as E
E._prints_possible = False      # dati senza impronte: come senza i modelli dell'aspetto

tmp = tempfile.mkdtemp()
FOTO = str(Path(tmp) / "foto.jpg")       # ogni rilevazione ha un'immagine: senza, non puo' diventare un'identita'
import numpy as np, cv2
cv2.imwrite(FOTO, np.random.default_rng(1).integers(0, 255, (360, 640, 3), dtype=np.uint8))
cfg = {"cartella_registrazioni": tmp}
c = E.connect(cfg)
r = [E.add_detection(c, "prova", f"k{i}", "persona", {"camera": "x", "foto": FOTO})[0] for i in range(5)]
# associazione con nome
t = E.associate(c, [r[0], r[1]], "vicini", "Dario")
assert E.node(c, t)["nome"] == "Dario" and E.root_of(c, r[0]) == t
# una rilevazione con gruppo dato dall'utente unita a Dario: Dario resta Dario
E.set_label(c, r[2], "sconosciuti")
t2 = E.associate(c, [r[2], t])
assert t2 == t and E.node(c, t)["gruppo"] == "vicini" and E.node(c, t)["nome"] == "Dario", E.node(c, t)
assert E.node(c, r[2])["gruppo"] is None
# due radici etichettate dall'utente: il sistema non le unisce da solo
E.set_label(c, r[3], "familiari", "Anna")
try:
    E.associate(c, [r[3], t], automatico=True); raise SystemExit("unione automatica non bloccata")
except ValueError:
    pass
# due associazioni -> nuovo padre
a2 = E.associate(c, [r[3], r[4]])
top = E.associate(c, [a2, t], "vicini", "Dario")
assert E.root_of(c, r[4]) == top and E.node(c, top)["tipo"] == "associazione" and top not in (a2, t)
assert sorted(E.leaves(c, top)) == sorted(r)
# annulla l'ultima associazione: tornano le due radici con le loro etichette
n = c.execute("SELECT max(n) FROM audit WHERE azione='associa'").fetchone()[0]
E.undo(c, n)
assert E.node(c, top) is None and E.node(c, t)["nome"] == "Dario" and E.root_of(c, r[0]) == t
assert E.node(c, a2)["nome"] == "Anna", E.node(c, a2)
# stacca
E.detach(c, r[2])
assert E.root_of(c, r[2]) == r[2] and E.root_of(c, r[0]) == t
# annulla un'etichetta
n = E.set_label(c, t, nome="Dario B")
E.undo(c, n)
assert E.node(c, t)["nome"] == "Dario"

# «Annulla» dopo una classificazione di «Da classificare» (26/11): i numeri restituiti, annullati dal piu' recente,
# riportano la rilevazione da classificare e senza gruppo, anche quando entra in un'identita' esistente
def classify_undo(items):
    out = E.classify(cfg, items)
    assert out["classificate"] == [x["id"] for x in items] and out["audit"], out
    cc = E.connect(cfg)
    cc.execute("BEGIN IMMEDIATE")
    for n in reversed(out["audit"]):
        E.undo(cc, n)
    cc.execute("COMMIT")
    return cc

q = [E.add_detection(c, "prova", f"q{i}", "persona", {"camera": "x", "foto": FOTO})[0] for i in range(4)]
for x in q:
    c.execute("UPDATE rilevazioni SET da_classificare=1 WHERE id=?", (x,))
c.commit()
def queued(cc, x):
    return cc.execute("SELECT da_classificare FROM rilevazioni WHERE id=?", (x,)).fetchone()[0] == 1
# gruppo semplice
cc = classify_undo([{"id": q[0], "gruppo": "vicini"}])
assert E.root_of(cc, q[0]) == q[0] and E.node(cc, q[0])["gruppo"] is None and queued(cc, q[0])
# «oggetti»: annullata prima dell'insegnamento, nessun oggetto da insegnare (teach_pending guarda il gruppo)
ob = E.add_detection(c, "sorveglianza", "esito:EVPROVA", "persona", {"camera": "x", "evento": "EVPROVA", "foto": FOTO})[0]
c.execute("UPDATE rilevazioni SET da_classificare=1 WHERE id=?", (ob,)); c.commit()
cc = classify_undo([{"id": ob, "gruppo": "oggetti"}])
assert E.node(cc, ob)["gruppo"] is None and queued(cc, ob)
def no_teach(cam, ev):
    raise SystemExit("insegnato un oggetto annullato")
E.teach_pending(cfg, no_teach)
assert "da_insegnare" not in (cc.execute("SELECT dati FROM rilevazioni WHERE id=?", (ob,)).fetchone()[0] or "")
# per nome in un'identita' esistente (Dario) e con la radice scelta (anche in un gruppo diverso)
cc = classify_undo([{"id": q[2], "gruppo": "vicini", "nome": "Dario"}])
assert E.root_of(cc, q[2]) == q[2] and E.node(cc, q[2])["gruppo"] is None and queued(cc, q[2])
assert E.node(cc, t)["nome"] == "Dario" and E.node(cc, t)["gruppo"] == "vicini"
cc = classify_undo([{"id": q[3], "gruppo": "familiari", "radice": t}])
assert E.root_of(cc, q[3]) == q[3] and queued(cc, q[3]) and E.node(cc, t)["gruppo"] == "vicini", E.node(cc, t)
# radice che era una rilevazione sola (diventa un'associazione): annullando l'associazione nuova sparisce
solo = r[2]                     # staccata sopra: radice di se stessa
E.set_label(c, solo, "sconosciuti")
c.commit()
cc = classify_undo([{"id": q[0], "gruppo": "sconosciuti", "radice": solo}])
assert E.root_of(cc, solo) == solo and E.node(cc, solo)["gruppo"] == "sconosciuti" and E.root_of(cc, q[0]) == q[0]
assert queued(cc, q[0])

# numeri delle identita' senza nome (26/11, l'autore: «Vicino senza nome 3»): stabili, salvati, mai riusati, mai un nome
tmp2 = tempfile.mkdtemp()
cfg2 = {"cartella_registrazioni": tmp2}
c2 = E.connect(cfg2)
v = [E.add_detection(c2, "prova", f"n{i}", "persona", {"camera": "x", "foto": FOTO})[0] for i in range(6)]
for x in v:
    E.set_label(c2, x, "vicini")
num = E.ensure_numbers(c2)
assert sorted(num[x] for x in v) == [1, 2, 3, 4, 5, 6], num
assert E.ensure_numbers(c2) == num                             # seconda volta: niente cambia
assert c2.execute("SELECT COUNT(*) FROM numeri").fetchone()[0] == 6
assert E.display_name(E.node(c2, v[2])) == f"Vicino senza nome {num[v[2]]}"
assert E.node(c2, v[2])["nome"] is None                        # il nome mostrato non e' un nome
assert all(x["nome"] for x in E.names(cfg2)) and not E.names(cfg2)   # «Per nome…»: solo nomi dati dall'utente
# un'altra identita' prende un nome: gli altri numeri restano
E.set_label(c2, v[0], nome="Gino")
n2 = E.ensure_numbers(c2)
assert v[0] not in n2 and all(n2[x] == num[x] for x in v[1:]), n2
assert E.display_name(E.node(c2, v[0])) == "Gino"
# un'identita' tolta: gli altri restano e il suo numero non torna a una nuova
gone = num[v[5]]
E.delete_detection(c2, v[5], in_association=True)
n3 = E.ensure_numbers(c2)
assert all(n3[x] == num[x] for x in v[1:5]), n3
w = E.add_detection(c2, "prova", "n-nuova", "persona", {"camera": "x", "foto": FOTO})[0]
E.set_label(c2, w, "vicini")
n4 = E.ensure_numbers(c2)
assert n4[w] == 7 and n4[w] != gone, n4
# unione: la nuova associazione prende il numero piu' basso; staccando, nessun doppione fra le radici
a = E.associate(c2, [v[1], v[2]])
n5 = E.ensure_numbers(c2)
low, high = sorted((v[1], v[2]), key=lambda x: num[x])
assert n5[a] == num[low] and v[1] not in n5 and v[2] not in n5, n5
E.detach(c2, high); E.set_label(c2, high, "vicini")
n6 = E.ensure_numbers(c2)
assert n6[a] == num[low] and n6[high] == num[high], n6        # torna col suo numero di prima
E.detach(c2, low); E.set_label(c2, low, "vicini")             # l'associazione rimasta vuota si toglie
n7 = E.ensure_numbers(c2)
assert E.node(c2, a) is None and n7[low] == num[low], n7      # associazione tolta: il numero torna a chi l'aveva
roots = [k for k in n7 if E.node(c2, k)]
assert len({n7[k] for k in roots}) == len(roots), n7           # mai due radici con lo stesso numero
# «Annulla» di una classificazione su una proposta di un'immagine sola (diventa un'associazione): stesso numero
q2 = E.add_detection(c2, "prova", "n-q", "persona", {"camera": "x", "foto": FOTO})[0]
c2.execute("UPDATE rilevazioni SET da_classificare=1 WHERE id=?", (q2,))
before = E.ensure_numbers(c2)[v[4]]
out = E.classify(cfg2, [{"id": q2, "gruppo": "vicini", "radice": v[4]}])
assoc = E.root_of(c2, v[4])
assert assoc != v[4] and E.ensure_numbers(c2)[assoc] == before
c2.execute("BEGIN IMMEDIATE")
for n in reversed(out["audit"]):
    E.undo(c2, n)
c2.execute("COMMIT")
assert E.root_of(c2, v[4]) == v[4] and E.ensure_numbers(c2)[v[4]] == before
# catena: due associazioni unite sotto un padre nuovo, poi annullate una alla volta: i numeri tornano ogni volta
E.set_label(c2, q2, "vicini")
a1 = E.associate(c2, [v[4], q2])
nn = c2.execute("SELECT max(n) FROM audit WHERE azione='associa'").fetchone()[0]
b1 = E.associate(c2, [v[3], w])
nb = c2.execute("SELECT max(n) FROM audit WHERE azione='associa'").fetchone()[0]
m = E.ensure_numbers(c2)
assert m[a1] == min(before, m.get(q2, 99) if q2 in m else before) and m[b1] == min(num[v[3]], n4[w]), m
top2 = E.associate(c2, [a1, b1])
nt = c2.execute("SELECT max(n) FROM audit WHERE azione='associa'").fetchone()[0]
assert top2 not in (a1, b1)
m2 = E.ensure_numbers(c2)
assert m2[top2] == min(m[a1], m[b1]), m2
E.undo(c2, nt)
m3 = E.ensure_numbers(c2)
assert m3[a1] == m[a1] and m3[b1] == m[b1], m3
E.undo(c2, nb); E.undo(c2, nn)
m4 = E.ensure_numbers(c2)
assert m4[v[4]] == before and m4[v[3]] == num[v[3]] and m4[w] == n4[w], m4
roots = [k for k in m4 if E.node(c2, k)]
assert len({m4[k] for k in roots}) == len(roots), m4
# gruppo cambiato: numero nuovo nel gruppo nuovo; tornando indietro ritrova il suo
E.set_label(c2, v[3], "sconosciuti")
n8 = E.ensure_numbers(c2)
assert n8[v[3]] == 1 and E.display_name(E.node(c2, v[3])) == "Sconosciuto senza nome 1", n8
E.set_label(c2, v[3], "vicini")
assert E.ensure_numbers(c2)[v[3]] == num[v[3]]
# veicoli: «Veicolo di un vicino n. 1» (non «senza nome»: il vicino un nome ce l'ha)
car = E.add_detection(c2, "prova", "auto", "veicolo", {"camera": "x", "foto": FOTO})[0]
E.set_label(c2, car, "vicini")
E.ensure_numbers(c2)
assert E.display_name(E.node(c2, car)) == "Veicolo di un vicino n. 1", E.display_name(E.node(c2, car))
# l'archivio mostrato all'app: «nome» resta quello vero (vuoto), il numero solo in numeri_senza_nome
assert E.detail(cfg2, v[4])["nome"] is None
# migrazione su un archivio esistente senza numeri: tabella creata e numeri dati una volta sola
tmp3 = tempfile.mkdtemp()
cfg3 = {"cartella_registrazioni": tmp3}
c3 = E.connect(cfg3)
old = [E.add_detection(c3, "prova", f"o{i}", "persona", {"camera": "x", "foto": FOTO})[0] for i in range(3)]
for x in old:
    E.set_label(c3, x, "familiari")
c3.execute("DROP TABLE numeri")
c3.close()
E._local.conns.pop(str(E.db_path(cfg3)))
c3 = E.connect(cfg3)                                           # archivio di prima: la tabella nasce
m1 = E.ensure_numbers(c3)
assert sorted(m1.values()) == [1, 2, 3], m1
c3.close()
E._local.conns.pop(str(E.db_path(cfg3)))
c3 = E.connect(cfg3)
assert E.ensure_numbers(c3) == m1 and c3.execute("SELECT COUNT(*) FROM numeri").fetchone()[0] == 3
# sola lettura (servizio): nessun numero nuovo
x = E.add_detection(c3, "prova", "o-nuova", "persona", {"camera": "x", "foto": FOTO})[0]
E.set_label(c3, x, "familiari")
assert x not in E.ensure_numbers(c3, assign=False)
assert c3.execute("SELECT COUNT(*) FROM numeri").fetchone()[0] == 3
print("prova elementi: tutto bene")
