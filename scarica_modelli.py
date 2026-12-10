"""Modelli di SentiaVMS: stato e download per l'assistente di installazione (9/12, pacchetto pubblico).

I modelli non stanno nel pacchetto: ognuno li scarica dal proprio Mac, dalle fonti ufficiali, nella cartella dei
modelli (percorsi.modelli(): fuori dall'app, cosi' la firma resta integra). L'elenco e' modelli.json: per funzione
(«gruppo») i file con dimensione, impronta SHA-256 e indirizzo con la revisione fissata. I file piccoli che
accompagnano i pesi (codice e configurazioni, «incluso») stanno nel pacchetto e vengono solo copiati.

  python scarica_modelli.py --stato                 JSON: Mac (memoria, spazio), gruppi, cosa manca, modello scelto
  python scarica_modelli.py --elimina grande|piccolo libera lo spazio del modello NON in uso (si potra' riscaricare)
  python scarica_modelli.py --scegli grande|piccolo scrive nelle impostazioni quale modello usare (deve essere installato)
  python scarica_modelli.py --scarica base,volto    scarica cio' che manca di quei gruppi; una riga JSON per evento
                                                    (file, avanzamento, errore, fine). Si puo' interrompere e
                                                    riprendere: i file a meta' restano come «.parte».
  python scarica_modelli.py --importa PERCORSO FILE mette al suo posto un file scaricato a mano (impronta verificata)
  python scarica_modelli.py --adotta CARTELLA       sposta al loro posto i modelli uguali gia' presenti in CARTELLA
  python scarica_modelli.py --verifica              rilegge le impronte di tutti i file presenti

Variabili: HF_TOKEN (facoltativo, solo verso huggingface.co), SENTIAVMS_MODELLI, SENTIAVMS_MODELLI_ELENCO (prove: un altro
elenco), SENTIAVMS_MODELLI_INCLUSI (prove: cartella dei file inclusi), SENTIAVMS_MEMORIA_MINIMA_GB (prove).
Solo libreria standard. Non carica nessun modello: non usa la GPU ne' memoria.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402

MEMORIA_MINIMA_GB = 90          # Mac da 96 GB in su (scelta dell'autore, 9/12): il modello principale ne occupa circa 60
MARGINE_DISCO = 5 * 10 ** 9     # spazio da lasciare libero oltre ai modelli
BLOCCO = 1 << 20
TENTATIVI = 4


class Errore(Exception):
    def __init__(self, codice: str, testo: str, **altro):
        super().__init__(testo)
        self.codice, self.testo, self.altro = codice, testo, altro


def elenco() -> dict:
    p = os.environ.get("SENTIAVMS_MODELLI_ELENCO")
    return json.loads((Path(p) if p else BASE / "modelli.json").read_text())


def inclusi() -> Path:
    p = os.environ.get("SENTIAVMS_MODELLI_INCLUSI")
    if p:
        return Path(p)
    return (BASE.parent / "modelli_inclusi") if percorsi.IN_APP else (BASE / "modelli_inclusi")


def emit(**k):
    print(json.dumps(k, ensure_ascii=False), flush=True)


def sha256(path: Path, h=None):
    h = h or hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(BLOCCO)
            if not b:
                break
            h.update(b)
    return h


def presente(root: Path, f: dict) -> bool:
    """Presente = c'e' e ha la dimensione giusta (l'impronta si controlla al download e con --verifica)."""
    try:
        return (root / f["percorso"]).stat().st_size == f["byte"]
    except OSError:
        return False


def vecchi(root: Path, g: dict) -> list[Path]:
    """Cio' che resta di una versione di prima dei modelli di un gruppo (un'altra revisione dello stesso modello, un
    file con lo stesso nome ma diverso): l'assistente avvisa che verra' sostituito, e a download finito si toglie."""
    out = []
    for rel, rev in (g.get("riferimenti") or {}).items():
        snaps = (root / rel).parent.parent / "snapshots"
        if snaps.is_dir():
            out += [d for d in snaps.iterdir() if d.name != rev and not d.name.startswith(".")]
    for f in g["file"]:
        p = root / f["percorso"]
        try:
            if p.stat().st_size != f["byte"]:
                out.append(p)
        except OSError:
            pass
    return out


def scrivi_riferimenti(root: Path, gruppi: list[dict]):
    """Gruppi completi: riferimenti di Hugging Face (revisione predefinita) e pulizia delle versioni di prima."""
    for g in gruppi:
        if all(presente(root, f) for f in g["file"]):
            for rel, rev in (g.get("riferimenti") or {}).items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(rev)
            for v in vecchi(root, g):
                shutil.rmtree(v, ignore_errors=True) if v.is_dir() else v.unlink(missing_ok=True)


def memoria_gb() -> float:
    try:
        return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 2 ** 30
    except (ValueError, OSError):
        return 0.0


def mac() -> dict:
    """Le risorse di questo Mac che contano per i modelli: processore, memoria, core del processore e della grafica."""
    def sysctl(k):
        try:
            return subprocess.run(["sysctl", "-n", k], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    gpu = 0
    try:
        out = subprocess.run(["system_profiler", "SPDisplaysDataType", "-json"], capture_output=True, text=True, timeout=15).stdout
        for d in json.loads(out).get("SPDisplaysDataType") or []:
            gpu = max(gpu, int(str(d.get("sppci_cores") or 0)))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    def num(k):
        try:
            return int(sysctl(k))
        except ValueError:
            return 0
    return {"processore": sysctl("machdep.cpu.brand_string"), "core": num("hw.physicalcpu"),
            "core_veloci": num("hw.perflevel0.physicalcpu"), "core_grafica": gpu}


def consiglio(scelte: list[dict], m: dict, mem: float, apple: bool) -> dict:
    """Quale modello consigliare su questo Mac. Conta soprattutto la memoria (il modello ci deve stare tutto, insieme
    al resto del programma); processore e grafica decidono solo la velocita'. Il piu' accurato fra quelli che reggono."""
    if not apple:
        return {"scelta": "", "testo": t("SentiaVMS funziona solo sui Mac con processore Apple (M1 o successivi).")}
    ok = [s for s in scelte if s["memoria_ok"]]
    if not ok:
        serve = min((s["memoria_mac_gb"] for s in scelte), default=MEMORIA_MINIMA_GB)
        return {"scelta": "", "testo": t("Questo Mac ha {mem} GB di memoria: per SentiaVMS ne servono almeno {serve}.",
                                         mem=round(mem), serve=serve)}
    best = max(ok, key=lambda s: s["memoria_minima_gb"])
    if len(ok) == len(scelte):
        testo = t("Questo Mac regge anche il modello più accurato: ti consiglio «{nome}».", nome=best["titolo"])
    else:
        grande = max(scelte, key=lambda s: s["memoria_minima_gb"])
        testo = t("Con {mem} GB di memoria ti consiglio «{nome}»: per «{altro}» ne servono almeno {serve}.",
                  mem=round(mem), nome=best["titolo"], altro=grande["titolo"], serve=grande["memoria_mac_gb"])
    return {"scelta": best["id"], "testo": testo}


def scelta_attuale() -> str:
    import modello_condiviso
    return modello_condiviso.choice()


def stato() -> dict:
    """Il modello della seconda verifica e dell'assistente esiste in piu' misure (gruppi con «scelta»): e' indispensabile
    solo quello scelto nelle impostazioni (generale.modello); la memoria minima del Mac e' quella della scelta."""
    root = percorsi.modelli()
    attuale = scelta_attuale()
    base = root
    while not base.exists() and base != base.parent:
        base = base.parent
    libero = shutil.disk_usage(base).free
    forzato = os.environ.get("SENTIAVMS_MEMORIA_MINIMA_GB")
    mem = float(os.environ.get("SENTIAVMS_MEMORIA_GB") or memoria_gb())      # la variabile serve solo alle prove
    gruppi, scelte = [], []
    for g in elenco()["gruppi"]:
        manca = [f for f in g["file"] if not presente(root, f)]
        if g.get("scelta"):
            serve = float(forzato or g.get("memoria_minima_gb") or MEMORIA_MINIMA_GB)
            scelte.append({"id": g["scelta"], "gruppo": g["id"], "titolo": t(g.get("titolo_scelta") or g["titolo"]),
                           "descrizione": t(g.get("descrizione_scelta") or g["descrizione"]),
                           "memoria_minima_gb": round(serve), "memoria_ok": mem >= serve,
                           "memoria_mac_gb": g.get("memoria_mac_gb") or round(serve),
                           "chat_ok": mem >= float(g.get("chat_memoria_minima_gb") or 0),
                           "chat_mac_gb": g.get("chat_memoria_mac_gb") or 0,
                           "byte": sum(f["byte"] for f in g["file"]), "installato": not manca})
        # titoli, descrizioni e licenze di modelli.json: testi italiani tradotti col catalogo (mostrati nell'assistente)
        gruppi.append({"id": g["id"], "titolo": t(g["titolo"]), "descrizione": t(g["descrizione"]),
                       "obbligatorio": bool(g.get("obbligatorio")) and g.get("scelta", attuale) == attuale,
                       "scelta": g.get("scelta") or "", "avviso": t(g["avviso"]) if g.get("avviso") else "",
                       "elementi": [dict(e, nome=t(e["nome"]), licenza=t(e["licenza"])) if "nome" in e and "licenza" in e
                                    else e for e in g["elementi"]], "byte": sum(f["byte"] for f in g["file"]),
                       "da_scaricare": sum(f["byte"] for f in manca if not f.get("incluso")),
                       "installato": not manca, "sostituisce": bool(manca) and bool(vecchi(root, g))})
    minimo = min((s["memoria_minima_gb"] for s in scelte), default=float(forzato or MEMORIA_MINIMA_GB))
    return {"cartella": str(root), "spazio_libero": libero, "margine_disco": MARGINE_DISCO,
            "scelta": attuale, "scelte": scelte, "mac": (m := mac()),
            "consiglio": consiglio(scelte, m, mem, os.uname().machine == "arm64"),
            "memoria_gb": round(mem), "memoria_minima_gb": round(minimo), "memoria_ok": mem >= minimo,
            "apple_silicon": os.uname().machine == "arm64",
            "pronto": all(g["installato"] for g in gruppi if g["obbligatorio"]), "gruppi": gruppi}


# ------------------------------------------------------------------------------------------------ download
class _Rinvii(urllib.request.HTTPRedirectHandler):
    """Hugging Face rimanda i file grandi a un altro sito: il codice di accesso dell'utente non lo segue mai."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).netloc != urllib.parse.urlparse(req.full_url).netloc:
            for d in (new.headers, new.unredirected_hdrs):
                for k in [k for k in d if k.lower() == "authorization"]:
                    del d[k]
        return new


_APRI = urllib.request.build_opener(_Rinvii)


def _apri(url: str, da: int):
    h = {"User-Agent": "SentiaVMS"}
    if da:
        h["Range"] = f"bytes={da}-"
    tok = os.environ.get("HF_TOKEN")
    siti = {"huggingface.co", "hf.co", os.environ.get("SENTIAVMS_PROVA_SITO_HF") or "huggingface.co"}     # il terzo: prove
    if tok and urllib.parse.urlparse(url).netloc in siti:
        h["Authorization"] = "Bearer " + tok
    return _APRI.open(urllib.request.Request(url, headers=h), timeout=60)


def _scarica(url: str, dest: Path, byte: int, atteso: str, avanza, pagina: str = ""):
    """Scarica url in dest (prima «.parte», ripresa da dove si era arrivati), verifica dimensione e impronta."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    parte = dest.with_name(dest.name + ".parte")
    ultimo = None
    for giro in range(TENTATIVI):
        fatti = parte.stat().st_size if parte.exists() else 0
        if fatti > byte:
            parte.unlink()
            fatti = 0
        try:
            if fatti < byte:
                with _apri(url, fatti) as r:
                    tipo = r.headers.get("Content-Type", "")
                    if "text/html" in tipo and not url.endswith((".html", ".htm")):
                        # una pagina al posto del file: il distributore chiede una conferma o ha messo un limite
                        raise Errore("pagina", t("Il sito ha risposto con una pagina invece del file."), pagina=pagina or url)
                    if fatti and r.status != 206:      # il server non riprende: si riparte da capo
                        fatti = 0
                    with open(parte, "ab" if fatti else "wb") as f:
                        while True:
                            b = r.read(BLOCCO)
                            if not b:
                                break
                            f.write(b)
                            fatti += len(b)
                            avanza(fatti)
            if parte.stat().st_size != byte:
                raise OSError(f"dimensione {parte.stat().st_size} invece di {byte}")
            if sha256(parte).hexdigest() != atteso:
                parte.unlink()
                raise Errore("impronta", t("Il file scaricato non è quello atteso: lo riscarico."))
            os.replace(parte, dest)
            return
        except Errore as e:
            if e.codice == "pagina":
                raise
            ultimo = e
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise Errore("accesso", t("Il sito ha rifiutato il download (serve un accesso o c'è un limite)."),
                             pagina=pagina or url) from None
            if e.code == 416:                          # «.parte» non valida per il server
                parte.unlink(missing_ok=True)
            ultimo = e
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            ultimo = e
        time.sleep(min(2 ** giro, 10))
    raise Errore("rete", t("Download non riuscito: {errore}", errore=ultimo))


def _un_file(root: Path, f: dict, avanza):
    dest = root / f["percorso"]
    if f.get("incluso"):
        src = inclusi() / f["percorso"]
        if not src.exists():
            raise Errore("pacchetto", t("Nel pacchetto manca {file}.", file=f['percorso']))
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        if sha256(dest).hexdigest() != f["sha256"]:
            dest.unlink()
            raise Errore("pacchetto", t("{file} nel pacchetto è danneggiato.", file=f['percorso']))
        return
    arch = f.get("archivio")
    if not arch:
        _scarica(f["fonte"], dest, f["byte"], f["sha256"], avanza, f.get("pagina", ""))
        return
    # il file sta dentro un archivio: si scarica l'archivio, si estrae solo quel file, l'archivio si cancella
    tmp = root / ".scaricati" / (arch["sha256"][:16] + ".zip")
    if not (tmp.exists() and tmp.stat().st_size == arch["byte"]):
        _scarica(f["fonte"], tmp, arch["byte"], arch["sha256"], avanza, f.get("pagina", ""))
    with zipfile.ZipFile(tmp) as z:
        nome = next((n for n in z.namelist() if n.split("/")[-1] == arch["estrai"]), None)
        if not nome:
            raise Errore("impronta", t("Nell'archivio manca {file}.", file=arch['estrai']))
        dest.parent.mkdir(parents=True, exist_ok=True)
        parte = dest.with_name(dest.name + ".parte")
        with z.open(nome) as s, open(parte, "wb") as d:
            shutil.copyfileobj(s, d, BLOCCO)
    if sha256(parte).hexdigest() != f["sha256"]:
        parte.unlink()
        raise Errore("impronta", t("{file} nell'archivio non è quello atteso.", file=arch['estrai']))
    os.replace(parte, dest)
    tmp.unlink(missing_ok=True)


def scarica(ids: list[str]) -> int:
    root = percorsi.modelli()
    gruppi = [g for g in elenco()["gruppi"] if g["id"] in ids]
    da_fare = [(g, f) for g in gruppi for f in g["file"] if not presente(root, f)]
    totale = sum(f["byte"] for _, f in da_fare if not f.get("incluso"))
    root.mkdir(parents=True, exist_ok=True)
    libero = shutil.disk_usage(root).free
    gia = sum((root / f["percorso"]).with_name(Path(f["percorso"]).name + ".parte").stat().st_size
              for _, f in da_fare if (root / f["percorso"]).with_name(Path(f["percorso"]).name + ".parte").exists())
    if libero < totale - gia + MARGINE_DISCO:
        emit(evento="errore", codice="spazio", testo=t("Sul disco non c'è abbastanza spazio libero."),
             servono=totale - gia + MARGINE_DISCO, libero=libero)
        return 1
    emit(evento="inizio", totale=totale, file=len(da_fare))
    finiti, ultimo, errori = 0, [0.0, 0, time.monotonic()], 0     # ultimo = [istante, byte, istante della velocita']
    # prima i file piccoli: un errore di collegamento si vede subito, non dopo 60 GB
    for g, f in sorted(da_fare, key=lambda x: x[1]["byte"]):
        nome = Path(f["percorso"]).name

        def avanza(fatti, g=g, nome=nome):
            ora = time.monotonic()
            if ora - ultimo[0] < 0.5:
                return
            vel = (finiti + fatti - ultimo[1]) / max(ora - ultimo[2], 1e-3) if ultimo[1] else 0
            ultimo[0], ultimo[1], ultimo[2] = ora, finiti + fatti, ora
            emit(evento="avanzamento", gruppo=g["id"], file=nome, fatti=finiti + fatti, totale=totale, velocita=int(vel))

        try:
            _un_file(root, f, avanza)
        except Errore as e:
            errori += 1
            emit(evento="errore", codice=e.codice, testo=e.testo, gruppo=g["id"], file=nome, percorso=f["percorso"],
                 byte=f["byte"], **e.altro)
            if e.codice in ("rete", "pacchetto"):      # senza rete gli altri fallirebbero uguale
                break
            continue
        except OSError as e:
            errori += 1
            emit(evento="errore", codice="disco", testo=t("Scrittura non riuscita: {errore}", errore=e), gruppo=g["id"], file=nome)
            break
        if not f.get("incluso"):
            finiti += f["byte"]
        emit(evento="file", gruppo=g["id"], file=nome, fatti=finiti, totale=totale)
    scrivi_riferimenti(root, gruppi)
    shutil.rmtree(root / ".scaricati", ignore_errors=True) if not errori else None
    emit(evento="fine", ok=not errori, errori=errori, pronto=stato()["pronto"])
    return 1 if errori else 0


def importa(rel: str, src: str) -> int:
    """File scaricato a mano (il sito ha chiesto una conferma nel browser): verificato e messo al suo posto."""
    root = percorsi.modelli()
    f = next((f for g in elenco()["gruppi"] for f in g["file"] if f["percorso"] == rel), None)
    if not f:
        emit(ok=False, testo=t("File non previsto."))
        return 1
    atteso = (f.get("archivio") or f)
    if sha256(Path(src)).hexdigest() != atteso["sha256"]:
        emit(ok=False, testo=t("Non è il file giusto: riprova a scaricarlo dalla pagina indicata."))
        return 1
    if f.get("archivio"):
        tmp = root / ".scaricati" / (atteso["sha256"][:16] + ".zip")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, tmp)
        _un_file(root, f, lambda n: None)
    else:
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    emit(ok=True)
    return 0


def adotta(da: str) -> int:
    """Modelli gia' presenti in un'altra cartella di questo Mac (una versione di prima di SentiaVMS): i file uguali a
    quelli dell'elenco (dimensione e impronta) vengono SPOSTATI al loro posto, senza copie e senza download."""
    root, src = percorsi.modelli(), Path(da)
    n = byte = 0
    diversi = []
    for g in elenco()["gruppi"]:
        for f in g["file"]:
            if presente(root, f):
                continue
            try:
                vero = (src / f["percorso"]).resolve(strict=True)     # i file di Hugging Face possono essere collegamenti
                if vero.stat().st_size != f["byte"]:
                    raise OSError
            except OSError:
                continue
            if sha256(vero).hexdigest() != f["sha256"]:
                diversi.append(f["percorso"])
                continue
            dest = root / f["percorso"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.rename(vero, dest)
            except OSError:                            # altro disco: copia e poi toglie l'originale
                shutil.move(str(vero), str(dest))
            n += 1
            byte += f["byte"]
            emit(evento="adottato", file=f["percorso"], byte=byte)
    scrivi_riferimenti(root, elenco()["gruppi"])
    st = stato()
    emit(ok=True, adottati=n, byte=byte, diversi=diversi, pronto=st["pronto"],
         mancano=[g["id"] for g in st["gruppi"] if not g["installato"]])
    return 0


def verifica() -> int:
    root = percorsi.modelli()
    guasti = [f["percorso"] for g in elenco()["gruppi"] for f in g["file"]
              if presente(root, f) and sha256(root / f["percorso"]).hexdigest() != f["sha256"]]
    emit(ok=not guasti, guasti=guasti)
    return 1 if guasti else 0


def scegli(quale: str) -> int:
    """Scrive generale.modello (come le Impostazioni: stesso lock, copia .bak). Il programma se ne accorge da solo e
    cambia modello appena non sta votando; un modello non installato non si puo' scegliere."""
    import fcntl
    import sorveglianza
    st = stato()
    s = next((s for s in st["scelte"] if s["id"] == quale), None)
    if s is None:
        emit(errore=t("Scelta non valida."))
        return 2
    if not s["installato"]:
        emit(errore=t("Questo modello non è ancora stato scaricato."))
        return 1
    if percorsi.dato(".modifiche_non_salvate").exists():
        emit(errore=t("Nelle Impostazioni ci sono modifiche non salvate: salvale o annullale, poi riprova."))
        return 1
    with open(sorveglianza.LOCK, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        raw = percorsi.config().read_text()
        cfg = json.loads(raw)
        g = cfg.get("generale") if isinstance(cfg.get("generale"), dict) else {}
        if g.get("modello", "grande") != quale:
            g["modello"] = quale
            cfg["generale"] = g
            sorveglianza._write(cfg, raw)
    emit(scelta=quale)
    return 0


def elimina(quale: str) -> int:
    """Libera lo spazio di un modello a scelta che non e' quello in uso: cartella dei pesi cancellata (per riusarlo
    si riscarica dall'assistente). Mai quello scelto nelle impostazioni."""
    root = percorsi.modelli()
    g = next((g for g in elenco()["gruppi"] if g.get("scelta") == quale), None)
    if g is None:
        emit(errore=t("Scelta non valida."))
        return 2
    if quale == scelta_attuale():
        emit(errore=t("Questo è il modello in uso: prima passa all'altro."))
        return 1
    cartelle = {(root / rel).parent.parent for rel in (g.get("riferimenti") or {})}
    liberati = 0
    for c in cartelle:
        if c.is_symlink():                       # cartella collegata (prove): si toglie il collegamento, mai i file
            c.unlink()
        elif c.is_dir() and c.parent == root / "hf" / "hub" and c.name.startswith("models--"):
            liberati += sum(f.stat().st_size for f in c.rglob("*") if f.is_file() and not f.is_symlink())
            shutil.rmtree(c, ignore_errors=True)
    emit(eliminato=quale, byte=liberati)
    return 0


def main(argv: list[str]) -> int:
    if "--elimina" in argv:
        return elimina(argv[argv.index("--elimina") + 1])
    if "--stato" in argv:
        emit(**stato())
        return 0
    if "--scegli" in argv:
        return scegli(argv[argv.index("--scegli") + 1])
    if "--scarica" in argv:
        return scarica(argv[argv.index("--scarica") + 1].split(","))
    if "--importa" in argv:
        i = argv.index("--importa")
        return importa(argv[i + 1], argv[i + 2])
    if "--adotta" in argv:
        return adotta(argv[argv.index("--adotta") + 1])
    if "--verifica" in argv:
        return verifica()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
