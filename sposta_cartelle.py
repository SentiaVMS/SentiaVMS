"""Spostamento della cartella delle registrazioni o dell'archivio dell'analisi (2/12, docs/APP_NATIVA.md «Cambio di
cartella»: decisione dell'autore, i dati si spostano e per l'utente e' trasparente).

  sposta_cartelle.py --registrazioni <cartella nuova> | --analisi <cartella nuova> [--controlla]

Righe JSON sull'uscita: {"fase": ..., "testo": ...} durante il lavoro, {"ok": true/false, ...} alla fine.
--controlla: solo i controlli (spazio, scrittura, cartelle annidate), niente spostamento.

Regole:
  - stesso disco: si rinominano le cartelle (istantaneo) con la sorveglianza ferma per un attimo;
  - altro disco: copia in parallelo mentre la sorveglianza continua, poi (appena non ci sono eventi aperti) sorveglianza
    ferma solo per l'ultimo allineamento, la verifica (numero e grandezza dei file; per l'archivio anche SHA-256 e
    controllo d'integrita' dei database), il cambio della cartella nel config e dei percorsi salvati negli archivi;
    la sorveglianza riparte e SOLO ALLORA si cancellano gli originali;
  - qualsiasi errore prima del cambio del config: la cartella di prima resta valida e intatta, la copia parziale si
    cancella, la sorveglianza riparte;
  - della cartella delle registrazioni si spostano solo le cartelle delle telecamere (e FORENSE se l'archivio sta li'):
    mai altro (per esempio CODE durante lo sviluppo);
  - il registro in catena degli eventi non si riscrive mai: i percorsi vecchi li traduce percorsi.risolvi grazie a
    «radici_precedenti» nel config.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402

SERVICE = "local.sentiavms.servizio"
MARGIN = 5 * 1024 ** 3                      # 5 GB liberi in piu' sul disco di destinazione
YEAR = re.compile(r"^\d{4}$")


def out(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def _size(p: Path) -> tuple[int, int]:
    n = b = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                b += (Path(root) / f).lstat().st_size
                n += 1
            except OSError:
                pass
    return n, b


def _dev(p: Path) -> int:
    while not p.exists():
        p = p.parent
    return p.stat().st_dev


def _inside(a: Path, b: Path) -> bool:
    a, b = a.resolve(), b.resolve()
    return a == b or b in a.parents


def items(cfg: dict, kind: str, dst: Path) -> list[tuple[Path, Path]]:
    """(origine, destinazione) da spostare."""
    if kind == "analisi":
        return [(percorsi.analisi(cfg), dst)]
    src = percorsi.registrazioni(cfg)
    names = {re.sub(r"[^\w\- ]+", "_", str(c.get("nome") or c.get("name") or "")).strip()
             for c in cfg.get("telecamere") or [] if isinstance(c, dict)}
    out_ = []
    for d in sorted(src.iterdir()) if src.exists() else []:
        if not d.is_dir() or d.name.startswith("."):
            continue
        cam_dir = d.name in names or any(YEAR.match(x.name) for x in d.iterdir() if x.is_dir())
        if cam_dir or (d.name == "FORENSE" and not cfg.get("cartella_analisi")):
            out_.append((d, dst / d.name))
    return out_


def check(cfg: dict, kind: str, dst: Path) -> dict:
    src = percorsi.registrazioni(cfg) if kind == "registrazioni" else percorsi.analisi(cfg)
    if not dst.is_absolute():
        return {"ok": False, "errore": t("la cartella nuova deve essere un percorso completo")}
    if _inside(dst, src) or _inside(src, dst):
        return {"ok": False, "errore": t("la cartella nuova non può stare dentro quella di adesso (o viceversa)")}
    other = percorsi.analisi(cfg) if kind == "registrazioni" else percorsi.registrazioni(cfg)
    if kind == "analisi" and _inside(dst, other) and dst.resolve() != (other / "FORENSE").resolve():
        return {"ok": False, "errore": t("l'archivio non può stare dentro la cartella delle registrazioni")}
    pairs = items(cfg, kind, dst)
    busy = [str(b) for _, b in pairs if b.exists() and any(b.iterdir())]
    if busy:
        return {"ok": False, "errore": t("nella cartella nuova c'è già qualcosa con lo stesso nome: {nomi}", nomi=", ".join(busy))}
    parent = dst if dst.exists() else dst.parent
    if not parent.exists():
        return {"ok": False, "errore": t("la cartella {cartella} non esiste (disco scollegato?)", cartella=parent)}
    if not os.access(parent, os.W_OK):
        return {"ok": False, "errore": t("nella cartella {cartella} non si può scrivere", cartella=parent)}
    same = _dev(dst) == _dev(src)
    n, b = 0, 0
    for s, _ in pairs:
        k, z = _size(s)
        n, b = n + k, b + z
    if not same:
        free = shutil.disk_usage(parent).free
        if free < b + MARGIN:
            return {"ok": False, "errore": t("spazio insufficiente: servono {servono} GB più 5 di margine, liberi {liberi} GB",
                                             servono=f"{b / 1e9:.1f}", liberi=f"{free / 1e9:.1f}")}
    return {"ok": True, "origine": str(src), "stesso_disco": same, "file": n, "byte": b,
            "coppie": [[str(s), str(d)] for s, d in pairs]}


# --------------------------------------------------------------------------- sorveglianza
def _loaded() -> bool:
    return subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{SERVICE}"], capture_output=True).returncode == 0


def wait_idle(stable_s: float = 10.0):
    """Aspetta che non ci siano eventi aperti ne' lavoro in corso (servizio spento: subito)."""
    calm_since = None
    while True:
        try:
            with urllib.request.urlopen("http://127.0.0.1:47811/carico", timeout=3) as r:
                d = json.loads(r.read())
            busy = d.get("eventi_aperti", []) + d.get("occupato", [])
        except Exception:
            busy = []
        if busy:
            calm_since = None
            out(fase="attesa", testo=t("aspetto la fine di: {cosa}", cosa="; ".join(busy)))
        elif calm_since is None:
            calm_since = time.monotonic()
        elif time.monotonic() - calm_since >= stable_s:
            return
        time.sleep(1)


def stop_service() -> bool:
    if not _loaded():
        return False
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{SERVICE}"], capture_output=True)
    for _ in range(80):
        if not _loaded():
            break
        time.sleep(0.5)
    return True


def start_service():
    plist = percorsi.dato(f"{SERVICE}.plist")
    if plist.exists() and not _loaded() and not percorsi.avvertenze_mancanti():
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)], capture_output=True)


# --------------------------------------------------------------------------- copia e verifica
def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def copy(src: Path, dst: Path):
    dst.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["rsync", "-a", "--delete", f"{src}/", f"{dst}/"], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(t("copia non riuscita: {errore}", errore=(r.stderr or "").strip()[-300:]))


def verify(src: Path, dst: Path, deep: bool):
    for root, _, files in os.walk(src):
        rel = Path(root).relative_to(src)
        for f in files:
            a, b = Path(root) / f, dst / rel / f
            if a.is_symlink():
                continue
            if not b.exists() or a.stat().st_size != b.stat().st_size:
                raise RuntimeError(t("verifica non riuscita: {file}", file=rel / f))
            if deep and _sha(a) != _sha(b):
                raise RuntimeError(t("verifica non riuscita (impronta diversa): {file}", file=rel / f))
    if deep:
        for db in dst.rglob("*.sqlite"):
            c = sqlite3.connect(str(db))
            ok = c.execute("PRAGMA integrity_check").fetchone()[0]
            c.close()
            if ok != "ok":
                raise RuntimeError(t("database rovinato dopo la copia: {file}", file=db.name))


# --------------------------------------------------------------------------- config e archivi
def write_config(cfg_path: Path, change):
    """Lettura, modifica e scrittura del config sotto lo stesso lucchetto di app, barra e bot; copia .bak, 600."""
    import fcntl
    with open(percorsi.dato(".sorveglianza.lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        raw = cfg_path.read_text()
        cfg = json.loads(raw)
        change(cfg)
        bak = cfg_path.with_name(cfg_path.name + ".bak")
        bak.write_text(raw)
        os.chmod(bak, 0o600)
        fd, tmp = tempfile.mkstemp(dir=str(cfg_path.parent), prefix=".config.", suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, cfg_path)


def rewrite_archives(analisi: Path, old: str, new: str) -> int:
    """Percorsi completi salvati nei database dell'archivio (elementi, comportamenti): old -> new (con la «/»)."""
    old, new = old.rstrip("/") + "/", new.rstrip("/") + "/"
    n = 0
    for db in (analisi / "elementi" / "elementi.sqlite", analisi / "comportamenti" / "comportamenti.sqlite"):
        if not db.exists():
            continue
        c = sqlite3.connect(str(db))
        with c:
            for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                for col, typ in [(r[1], (r[2] or "").upper()) for r in c.execute(f'PRAGMA table_info("{t}")')]:
                    if typ not in ("", "TEXT"):
                        continue
                    cur = c.execute(f'UPDATE "{t}" SET "{col}" = replace("{col}", ?, ?) WHERE instr("{col}", ?) > 0',
                                    (old, new, old))
                    n += cur.rowcount
        c.close()
    return n


def run(kind: str, dst: Path) -> dict:
    cfg_path = percorsi.config()
    cfg = json.loads(cfg_path.read_text())
    plan = check(cfg, kind, dst)
    if not plan["ok"]:
        return plan
    mark = percorsi.dato(".spostamento_in_corso")
    mark.write_text(json.dumps({"tipo": kind, "verso": str(dst)}))
    created: list[Path] = []
    was_running = False
    switched = False
    pairs = [(Path(s), Path(d)) for s, d in plan["coppie"]]
    src_root = Path(plan["origine"])
    try:
        if not plan["stesso_disco"]:
            for i, (s, d) in enumerate(pairs, 1):
                out(fase="copia", testo=t("copia {i} di {n}: {nome}", i=i, n=len(pairs), nome=s.name))
                if not d.exists():
                    created.append(d)
                copy(s, d)                             # in parallelo: la sorveglianza continua
        out(fase="attesa", testo=t("aspetto che non ci siano eventi in corso"))
        wait_idle()
        was_running = stop_service()
        if plan["stesso_disco"]:
            dst.mkdir(parents=True, exist_ok=True)
            for s, d in pairs:
                if d.exists():
                    d.rmdir()                          # vuota (controllato in check)
                os.rename(s, d)
                created.append(d)
        else:
            for s, d in pairs:
                out(fase="allineamento", testo=t("ultimo allineamento: {nome}", nome=s.name))
                copy(s, d)
                verify(s, d, deep=(kind == "analisi" or s.name == "FORENSE"))
        old_analisi = percorsi.analisi(cfg)
        new_root = dst if kind == "analisi" else dst

        def change(c):
            c.setdefault("radici_precedenti", []).append({"da": str(src_root), "a": str(new_root)})
            if kind == "analisi":
                c["cartella_analisi"] = str(dst)
            else:
                c["cartella_registrazioni"] = str(dst)
        write_config(cfg_path, change)
        switched = True
        cfg_new = json.loads(cfg_path.read_text())
        n = rewrite_archives(percorsi.analisi(cfg_new), str(src_root), str(new_root))
        if kind == "registrazioni" and not cfg.get("cartella_analisi"):
            pass                                       # FORENSE dentro le registrazioni: gia' compreso nel prefisso
        out(fase="archivi", testo=t("percorsi aggiornati negli archivi: {n}", n=n), vecchio_archivio=str(old_analisi))
    except Exception as e:
        if not switched:
            for d in created:
                if not plan["stesso_disco"]:
                    shutil.rmtree(d, ignore_errors=True)
            if plan["stesso_disco"]:                   # rinominate a meta': si rimettono a posto
                for s, d in pairs:
                    if d.exists() and not s.exists():
                        os.rename(d, s)
        if was_running:
            start_service()
        mark.unlink(missing_ok=True)
        return {"ok": False, "errore": str(e), "cartella_invariata": not switched}
    if was_running:
        start_service()
    if not plan["stesso_disco"]:
        for s, _ in pairs:
            out(fase="pulizia", testo=t("cancello gli originali: {nome}", nome=s.name))
            shutil.rmtree(s, ignore_errors=True)
    mark.unlink(missing_ok=True)
    return {"ok": True, "file": plan["file"], "byte": plan["byte"], "stesso_disco": plan["stesso_disco"]}


def main(argv: list[str]) -> int:
    kind = "registrazioni" if "--registrazioni" in argv else "analisi" if "--analisi" in argv else None
    if kind is None:
        print(__doc__)
        return 2
    i = argv.index("--" + kind)
    if i + 1 >= len(argv):
        print(__doc__)
        return 2
    dst = Path(os.path.expanduser(argv[i + 1]))
    cfg = json.loads(percorsi.config().read_text())
    res = check(cfg, kind, dst) if "--controlla" in argv else run(kind, dst)
    res.pop("coppie", None)
    out(**res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
