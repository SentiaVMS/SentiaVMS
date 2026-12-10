"""Accendere e spegnere le telecamere ("sorveglianza") dal bot Telegram e dal menu della barra: un solo codice.

Progetto di Fable 5.2 con le scelte dell'autore (20/11):
- "Ferma sorveglianza" spegne solo le telecamere (attiva: false): il programma resta in funzione, quindi il bot
  risponde sempre e la sorveglianza si puo' riaccendere da Telegram. Lo spegnimento del programma e' in "Avanzate".
- Si comandano tutte le telecamere configurate (quelle con valori INSERISCI... sono "da completare" ed escluse):
  tutte, solo le esterne, solo le interne (etichetta per camera `posizione`: "interna" / "esterna"), o una per una.
- Una telecamera a piu' obiettivi e' una sola voce: i suoi obiettivi si accendono e spengono insieme.
- Conferma a ogni spegnimento (singola o gruppo), scelta dell'autore: che non sia un tocco per errore.
- Si cambia solo "attiva": allarme, notifiche, automazioni della camera restano scritti e tornano riaccendendola.
  Il config si riscrive come le Impostazioni (stesso formato, copia config.json.bak, chmod 600), poi il servizio
  riparte (o si accende se era spento) e alla ripartenza manda "Sorveglianza pronta" su Telegram.

Uso dal menu della barra (SentiaVMS):
  .venv/bin/python sorveglianza.py --stato                       JSON: telecamere fisiche, posizione, accese, pronte
  .venv/bin/python sorveglianza.py --imposta '{"Cam":true}' --da "dal Mac"   applica, riavvia, avvisa su Telegram
"""
import fcntl
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
CONFIG = percorsi.config()
MARK = percorsi.dato(".riavvio_da_telegram")
LOCK = percorsi.dato(".sorveglianza.lock")
SERVICE = "local.sentiavms.servizio"
LENS = re.compile(r" (obiettivo \d+|superiore|inferiore)$")
PLACES = {"interna": "Interne", "esterna": "Esterne"}
log = logging.getLogger("sentiavms")


# --------------------------------------------------------------------------- telecamere fisiche
def base_name(name: str) -> str:
    return LENS.sub("", name)


def ready(cam: dict) -> bool:
    """Configurata: nessun valore da compilare nell'indirizzo (le altre sono "da completare")."""
    url = str(cam.get("url") or "")
    return bool(url) and "INSERISCI" not in url


def busy() -> list[str]:
    """Cosa e' in corso adesso (informativo: dal 2/12 un cambio non interrompe niente, le telecamere cambiate finiscono
    prima l'evento in corso): eventi in registrazione e automazioni
    in corso. Dal servizio (bot) si legge direttamente, da fuori (barra) dal suo indirizzo locale."""
    import sys
    m = sys.modules.get("anteprima")
    try:
        if m is not None:                      # dentro il servizio (bot)
            ld = m.service_load()
        else:
            import urllib.request
            with urllib.request.urlopen("http://127.0.0.1:47811/carico", timeout=1) as r:
                ld = json.loads(r.read())
    except Exception:
        return []
    out = []
    if ld.get("eventi_aperti"):
        out.append(t("evento in registrazione su {nomi} (lo spezzone si chiude subito)", nomi=", ".join(ld["eventi_aperti"])))
    out += [t("{intervento}: i dispositivi tornano subito allo stato finale", intervento=x) for x in ld.get("interventi") or []]
    return out


def physical(cfg: dict) -> list[dict]:
    """Telecamere fisiche nell'ordine del config: {nome, posizione, accesa, efficace, pronta, allarme, membri}.
    efficace = almeno un obiettivo acceso che registra o riconosce le persone (una camera accesa senza registrazione
    continua ne' riconoscimento non fa niente: il servizio la salta)."""
    out: dict[str, dict] = {}
    for c in cfg.get("telecamere", []):
        name = str(c.get("nome") or "")
        if not name:
            continue
        key = base_name(name) if LENS.search(name) else name
        g = out.setdefault(key, {"nome": key, "posizione": "", "accesa": False, "efficace": False, "pronta": True,
                                 "allarme": False, "membri": []})
        g["membri"].append(name)
        if not g["posizione"]:
            g["posizione"] = str(c.get("posizione") or "")
        g["accesa"] = g["accesa"] or bool(c.get("attiva"))
        # versione 2 (2/12): una telecamera accesa con l'indirizzo locale e' sempre in analisi
        g["efficace"] = g["efficace"] or (bool(c.get("attiva")) and (bool(c.get("registrazione_continua", True))
                                                                     or bool(c.get("url") or c.get("input_args"))))
        g["pronta"] = g["pronta"] and ready(c)
        try:
            import notifiche
            ch = notifiche.cam_channels(c, cfg)
            al = any(ch[e]["allarme"] for e in notifiche.EVENTS)
        except Exception:
            al = False
        g["allarme"] = g["allarme"] or al
    return list(out.values())


def targets(cfg: dict, action: str) -> dict[str, bool]:
    """Azione di gruppo -> {telecamera fisica: accesa}. action: on|off : all|est|int."""
    on = action.startswith("on")
    group = action.split(":", 1)[1] if ":" in action else "all"
    want = {"all": None, "est": "esterna", "int": "interna"}[group]
    return {p["nome"]: on for p in physical(cfg) if p["pronta"] and (want is None or p["posizione"] == want)}


def turning_off(cfg: dict, change: dict[str, bool]) -> list[str]:
    """Telecamere (pronte e accese) che il cambio spegnerebbe."""
    now = {p["nome"]: p["accesa"] for p in physical(cfg) if p["pronta"]}
    return [k for k, v in change.items() if not v and now.get(k)]


def would_leave_none(cfg: dict, change: dict[str, bool]) -> bool:
    """Dopo il cambio non resterebbe accesa nessuna telecamera (e prima ce n'era almeno una)."""
    now = {p["nome"]: p["accesa"] for p in physical(cfg) if p["pronta"]}
    after = {**now, **{k: v for k, v in change.items() if k in now}}
    return any(now.values()) and not any(after.values())


def programmed(cfg: dict) -> dict[str, dict]:
    """Telecamere fisiche tenute accese da una programmazione in corso (anche se spente nel file):
    nome -> programmazione (con «fine» e «senza_fine»)."""
    try:
        if str(BASE) not in sys.path:
            sys.path.insert(0, str(BASE))      # con python -I la cartella dello script non e' nel path
        import programmazioni
        act = programmazioni.active(cfg)
    except Exception as e:
        log.warning("sorveglianza: programmazioni non lette: %s", e)
        return {}
    out: dict[str, dict] = {}
    for p in act:
        for n in p.get("telecamere") or []:
            out.setdefault(base_name(str(n)), p)
    return out


def _until(p: dict) -> str:
    import programmazioni
    return programmazioni.until(p["fine"], endless=bool(p.get("senza_fine")))


# --------------------------------------------------------------------------- testi
def status_lines(cfg: dict) -> list[str]:
    """Stato per il menu del bot: prima riga, telecamere per posizione, da completare."""
    ps = physical(cfg)
    usable = [p for p in ps if p["pronta"]]
    on = [p for p in usable if p["accesa"]]
    al = cfg.get("allarme_tuya") or {}
    alarm_on = __import__("notifiche").alarm_ok(cfg)     # versione 2 (2/12): centrale configurata, nessun «attivo»
    alarm_test = bool(al.get("modalita_prova", True))      # come la barra (alarmSummary): in prova la sirena non suona
    prog = programmed(cfg)
    # una programmazione in corso accende anche il riconoscimento (programmazioni.overlay): quelle camere lavorano
    eff = [p for p in on if p["efficace"] or p["nome"] in prog]
    kept = [p for p in usable if not p["accesa"] and p["nome"] in prog]     # spente nel file, accese dalla programmazione
    if eff:
        n = len(eff) + len(kept)
        lines = [t("🟢 Sorveglianza attiva su {n} telecamera di {tot}", n=n, tot=len(usable)) if n == 1
                 else t("🟢 Sorveglianza attiva su {n} telecamere di {tot}", n=n, tot=len(usable))]
    elif kept:
        names = sorted({str(x.get("nome", "")) for x in prog.values()})
        lines = [t("🗓 Sorveglianza attiva per programmazione: {nomi}", nomi=", ".join(t("«{nome}»", nome=n) for n in names))]
    elif on:
        lines = [t("🟡 Telecamere accese, ma nessuna registra o riconosce le persone")]
    else:
        lines = [t("⚪️ Sorveglianza ferma: nessuna telecamera accesa")]
    for place, title in (("esterna", t("Esterne")), ("interna", t("Interne")), ("", t("Senza posizione"))):
        group = [p for p in usable if p["posizione"] == place or (place == "" and p["posizione"] not in PLACES)]
        if not group:
            continue
        lines.append("")
        lines.append(title)
        for p in group:
            tag = (t(" · allarme (prova)") if alarm_test else t(" · allarme")) if p["accesa"] and p["allarme"] and alarm_on else ""
            if p["accesa"] and not p["efficace"] and p["nome"] not in prog:
                icon, tag = "🟡", t(" · accesa ma non registra e non riconosce")
            elif p["accesa"]:
                icon = "🟢"
            elif p["nome"] in prog:
                icon, tag = "🗓", t(" · accesa dalla programmazione")
            else:
                icon = "⚪️"
            lines.append(f"{icon} {p['nome']}{tag}")
    # allarme come nella barra del Mac: in prova / vero / spento (solo se la centrale e' configurata)
    if "allarme_tuya" in cfg:
        if not alarm_on:
            alarm = t("⚪️ Allarme spento")
        elif alarm_test:
            alarm = t("🚨 Allarme: in prova (la sirena non suona)")
        else:
            tg_on = __import__("notifiche").telegram_ok(cfg)
            alarm = (t("🚨 Allarme: vero, su conferma da Telegram") if al.get("conferma_da_telegram") and tg_on
                     else t("🚨 Allarme: vero"))
        lines += ["", alarm]
    todo = [p["nome"] for p in ps if not p["pronta"]]
    if todo:
        lines += ["", t("Da completare nelle Impostazioni: {nomi}", nomi=", ".join(todo))]
    return lines


def outcome(res: dict, by: str) -> str:
    """Esito per tutti i destinatari (testi del progetto di Fable, §3.5)."""
    return "\n".join(_outcome_lines(res, by)[0])


def warnings(res: dict) -> list[str]:
    """Solo gli avvisi dell'esito («Attenzione: …»), gia' nella lingua in uso: l'app li mostra sul Mac."""
    return _outcome_lines(res, "dal Mac")[1] if res.get("cambiato") else []


def _outcome_lines(res: dict, by: str) -> tuple[list[str], list[str]]:
    """(righe dell'esito, righe di avviso fra queste). by == "dal Mac" e' il valore passato dall'app (non tradotto)."""
    lines = [t("Sorveglianza cambiata dal Mac.") if by == "dal Mac" else t("Sorveglianza cambiata da {chi}.", chi=by)]
    warn = []
    if res["accese"]:
        lines.append(t("Accese: {nomi}.", nomi=", ".join(res["accese"])))
    if res["spente"]:
        lines.append(t("Spente: {nomi}.", nomi=", ".join(res["spente"])))
    prog = res.get("programmate") or []
    for x in prog:     # spenta nel file, ma una programmazione in corso la tiene accesa
        lines.append(t("{nome} resta accesa per la programmazione «{programmazione}» {fino}: per spegnerla interrompi la programmazione dal menu.",
                       nome=x['nome'], programmazione=x['programmazione'], fino=x['fino']))
    if res["ora"]:
        lines.append(t("Accese ora: {nomi}.", nomi=", ".join(res["ora"])) if res["accese"]
                     else t("Restano accese: {nomi}.", nomi=", ".join(res["ora"])))
        idle = res.get("non_efficaci") or []
        if idle:
            warn.append(t("Attenzione: {nomi} è accesa ma non registra e non riconosce le persone (si cambia nelle Impostazioni sul Mac).", nomi=", ".join(idle))
                        if len(idle) == 1 else
                        t("Attenzione: {nomi} sono accese ma non registrano e non riconoscono le persone (si cambia nelle Impostazioni sul Mac).", nomi=", ".join(idle)))
            lines.append(warn[-1])
        if res.get("allarme_generale") and not res.get("allarme_su_accese"):
            warn.append(t("Attenzione: nessuna delle telecamere accese fa scattare l'allarme."))
            lines.append(warn[-1])
    if res["ora"] or prog:
        lines.append(t("Le altre telecamere continuano senza fermarsi; ti avviso quando quelle cambiate sono pronte."))
    else:
        lines.append(t("Ora nessuna telecamera è accesa: niente notifiche, allarme né automazioni."))
    return lines, warn


# --------------------------------------------------------------------------- applicare
def _write(cfg: dict, raw: str):
    """Riscrive config.json come le Impostazioni (stesso formato, copia in config.json.bak, chmod 600).
    Il chiamante tiene il lock (LOCK) attorno a lettura, modifica e scrittura; file temporaneo con nome unico."""
    shutil.copy2(CONFIG, CONFIG.with_name("config.json.bak"))
    os.chmod(CONFIG.with_name("config.json.bak"), 0o600)
    fd, tmp = tempfile.mkstemp(dir=CONFIG.parent, prefix=".config.json.", suffix=".tmp")   # gia' 600
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(cfg, indent=2, ensure_ascii=False) + ("\n" if raw.endswith("\n") else ""))
        os.replace(tmp, CONFIG)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def restart():
    """Dopo un cambio del config. Servizio in funzione: niente da fare, mette in uso da solo le sole modifiche
    (recorder.Cameras, 2/12). Servizio non caricato (non dovrebbe succedere: gira finche' gira l'app, fase 4): lo
    carica dallo stesso plist dell'app, nella cartella dei dati (in sviluppo quello vecchio, ancora anche in
    LaunchAgents)."""
    dom = f"gui/{os.getuid()}"
    loaded = subprocess.run(["launchctl", "print", f"{dom}/{SERVICE}"], capture_output=True).returncode == 0
    if loaded:
        return
    if percorsi.dato(".spostamento_in_corso").exists() and subprocess.run(
            ["pgrep", "-f", "sposta_cartelle.py"], capture_output=True).returncode == 0:
        return          # spostamento delle cartelle: la sorveglianza la riavvia lo spostamento quando ha finito
    if percorsi.avvertenze_mancanti():
        return          # avvertenze legali non accettate: la sorveglianza parte dall'app dopo l'accettazione
    plist = percorsi.dato(f"{SERVICE}.plist")
    if not Path(plist).exists():
        plist = Path.home() / "Library/LaunchAgents" / f"{SERVICE}.plist"
    subprocess.Popen(["launchctl", "bootstrap", dom, str(plist)], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def apply(change: dict[str, bool], by: str, restart_now: bool = True) -> dict:
    """Accende/spegne le telecamere fisiche indicate (solo quelle pronte). Niente cambio -> niente scrittura.
    restart_now=False: il riavvio lo fa il chiamante con restart() (il bot, dopo aver mandato l'esito)."""
    with open(LOCK, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)          # bot (nel servizio) e barra (processo a parte) in fila
        raw = CONFIG.read_text()
        cfg = json.loads(raw)
        phys = {p["nome"]: p for p in physical(cfg)}
        accese, spente = [], []
        for name, on in change.items():
            p = phys.get(name)
            if not p or not p["pronta"] or p["accesa"] == on:
                continue
            for c in cfg.get("telecamere", []):
                if c.get("nome") in p["membri"]:
                    c["attiva"] = bool(on)
            (accese if on else spente).append(name)
        changed = bool(accese or spente)
        if changed:
            _write(cfg, raw)
    after = physical(cfg)
    prog = programmed(cfg)       # una programmazione in corso accende anche il riconoscimento delle sue camere
    res = {"cambiato": changed, "accese": accese, "spente": spente,
           "ora": [p["nome"] for p in after if p["accesa"] and p["pronta"]],
           "non_efficaci": [p["nome"] for p in after if p["accesa"] and p["pronta"] and not p["efficace"]
                            and p["nome"] not in prog],
           "programmate": [{"nome": p["nome"], "programmazione": str(prog[p["nome"]].get("nome", "")),
                            "fino": _until(prog[p["nome"]])}
                           for p in after if p["pronta"] and not p["accesa"] and p["nome"] in prog] if changed else [],
           "allarme_generale": __import__("notifiche").alarm_ok(cfg),     # versione 2: centrale configurata
           "allarme_su_accese": any(p["allarme"] for p in after if p["accesa"] and p["pronta"])}
    if changed:
        log.warning("sorveglianza: %s %s; accese %s, spente %s", "cambiata", by, accese, spente)
        if res["ora"] or res["programmate"]:
            MARK.write_text(json.dumps({"utente": by, "azione": "cambio"}))
            os.chmod(MARK, 0o600)
        if restart_now:
            restart()
    return res


# --------------------------------------------------------------------------- uso dalla barra
def _cli() -> int:
    a = sys.argv
    cfg = json.loads(CONFIG.read_text())
    if "--stato" in a:
        print(json.dumps({"telecamere": [{k: p[k] for k in ("nome", "posizione", "accesa", "efficace", "pronta", "allarme")}
                                         for p in physical(cfg)]}, ensure_ascii=False))
        return 0
    if "--imposta" in a:
        change = json.loads(a[a.index("--imposta") + 1])
        by = a[a.index("--da") + 1] if "--da" in a else "dal Mac"
        res = apply({str(k): bool(v) for k, v in change.items()}, by)
        if res["cambiato"]:
            sys.path.insert(0, str(BASE))      # con python -I la cartella dello script non e' nel path
            import telegram
            if telegram.configured(cfg):
                try:
                    telegram._send_all(cfg, "sendMessage", {"text": outcome(res, by)}, None, "esito sorveglianza")
                except Exception as e:
                    log.warning("sorveglianza: esito non inviato su Telegram: %s", e)
        # «avvisi»: le righe «Attenzione: …» dell'esito, gia' tradotte (l'app non deve cercarle nel testo)
        print(json.dumps({**res, "testo": outcome(res, by) if res["cambiato"] else t("Era già così: nessun cambio."),
                          "avvisi": warnings(res)}, ensure_ascii=False))
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.exit(_cli())
