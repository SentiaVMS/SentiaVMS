"""Prova del server MCP (3/12) su una COPIA del config (SENTIAVMS_DATI temporanea, porta di prova): mai il config vero.

Controlla: codice di accesso, Origin, livelli di permesso (elenco e chiamata), segreti mai restituiti (anche dentro
gli indirizzi e i risultati degli script), strumenti di lettura sui dati veri (sola lettura), immagini, SQL in sola
lettura, modifiche delle impostazioni (protezioni: server MCP, cartelle, allarme/automazioni), ponte stdio.

  .venv/bin/python prove/prova_server_mcp.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
PORT = 47898
TOKEN = "prova-" + os.urandom(8).hex()
ok_count, fail = 0, []


def check(cond, what):
    global ok_count
    if cond:
        ok_count += 1
    else:
        fail.append(what)
        print("NO:", what)


def rpc(method, params=None, token=TOKEN, origin=None, mid=1):
    h = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    if origin:
        h["Origin"] = origin
    body = {"jsonrpc": "2.0", "id": mid, "method": method, **({"params": params} if params is not None else {})}
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/mcp", json.dumps(body).encode(), h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, None
    except OSError:
        return None, None


def call(name, args=None):
    code, r = rpc("tools/call", {"name": name, "arguments": args or {}})
    res = (r or {}).get("result") or {}
    text = "".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
    return res, text


def main():
    real_cfg_path = Path(os.path.expanduser("~/Library/Application Support/SentiaVMS/config.json"))
    if not real_cfg_path.exists():
        real_cfg_path = CODE / "config.example.json"
    cfg = json.loads(real_cfg_path.read_text())
    real_text = real_cfg_path.read_text()
    tmp = Path(tempfile.mkdtemp(prefix="prova-mcp-"))
    try:
        cfg["server_mcp"] = {"attivo": True, "porta": PORT, "accesso": "locale", "permessi": "lettura",
                             "token": TOKEN, "consenti_allarme_e_automazioni": False}
        cfg.setdefault("simulazione_presenza", {"attiva": False})
        # segreti FINTI al posto dei veri (la copia non deve poter scrivere su Telegram ne' comandare niente)
        cfg["notifiche_telegram"] = {**(cfg.get("notifiche_telegram") or {}), "bot_token": "123456:finto-token-telegram-xyz"}
        cfg["shelly"] = {"auth_key": "finta-chiave-shelly-abc", "server_uri": "https://esempio.invalid"}
        cfg["tuya"] = {**(cfg.get("tuya") or {}), "secret": "finto-segreto-tuya-def", "client_id": "finto-id-tuya-ghi"}
        cfg["allarme_tuya"] = {**(cfg.get("allarme_tuya") or {}), "local_key": "finta-local-key-jkl", "ip": "10.255.255.1"}
        for a in (cfg.get("notifiche_alexa") or {}).get("account") or []:
            a["token"] = "finto-token-alexa-mno"
            if isinstance(a.get("cloudflare_r2"), dict):
                a["cloudflare_r2"].update(access_key_id="finto-r2-id-pqr", secret_access_key="finto-r2-segreto-stu")
        for c in cfg.get("telecamere") or []:
            if isinstance(c.get("tuya"), dict):
                c["tuya"]["local_key"] = "finta-local-key-cam"
        # un segreto finto in un indirizzo per controllare la maschera
        cams = cfg.setdefault("telecamere", [])
        cams.append({"nome": "Prova MCP", "attiva": False, "url": "rtsp://admin:segretissimo99@10.0.0.9:554/x"})
        (tmp / "config.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
        os.chmod(tmp / "config.json", 0o600)
        env = {**os.environ, "SENTIAVMS_DATI": str(tmp), "SENTIAVMS_LOG": str(tmp)}
        runner = tmp / "avvia.py"
        runner.write_text(f"import sys,threading,time,logging\nsys.path.insert(0,{str(CODE)!r})\n"
                          "logging.basicConfig(level=logging.INFO)\nimport server_mcp\nev=threading.Event()\n"
                          "server_mcp.start(ev)\ntime.sleep(900)\n")
        py = str(CODE / ".venv/bin/python")
        srv = subprocess.Popen([py, "-I", str(runner)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                if rpc("ping")[0] == 200:
                    break
                time.sleep(0.2)
            run_checks(tmp, cfg, py, env)
        finally:
            srv.kill()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    check(real_cfg_path.read_text() == real_text, "config vero intatto")
    print(f"\n{ok_count} controlli riusciti, {len(fail)} falliti")
    return 1 if fail else 0


def set_level(tmp, level, allarme=False):
    p = tmp / "config.json"
    c = json.loads(p.read_text())
    c["server_mcp"].update(permessi=level, consenti_allarme_e_automazioni=allarme)
    p.write_text(json.dumps(c, indent=2, ensure_ascii=False))
    time.sleep(2.6)


def run_checks(tmp, cfg, py, env):
    # accesso
    check(rpc("ping", token="sbagliato")[0] == 401, "codice sbagliato -> 401")
    check(rpc("ping", origin="http://esempio.com")[0] == 403, "origine estranea -> 403")
    check(rpc("ping", origin="http://localhost:3000")[0] == 200, "origine locale permessa")
    code, r = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "p"}})
    check(code == 200 and r["result"]["protocolVersion"] == "2025-06-18", "initialize")
    # elenco per livello
    names = {t["name"] for t in rpc("tools/list")[1]["result"]["tools"]}
    check("stato_generale" in names and "sorveglianza_imposta" not in names and "modifica_impostazioni" not in names,
          "lettura: solo strumenti di lettura")
    res, text = call("presenza_imposta", {"attiva": True})
    check(res.get("isError") and "permesso" in text, "lettura: comando rifiutato")
    # niente comandi alla centrale o ai dispositivi
    set_level(tmp, "completo")
    all_names = {t["name"] for t in rpc("tools/list")[1]["result"]["tools"]}
    check(not any(w in n for n in all_names for w in ("sos", "centrale", "arma", "dispositivo", "relè", "rele")),
          "nessuno strumento per centrale o dispositivi")
    check({"modifica_impostazioni", "sorveglianza_imposta", "interroga_database"} <= all_names, "completo: tutto")
    set_level(tmp, "lettura")
    # segreti
    _, text = call("leggi_impostazioni")
    secrets = ["segretissimo99", TOKEN, "finto-token-telegram", "finta-chiave-shelly", "finto-segreto-tuya",
               "finto-id-tuya", "finta-local-key", "finto-token-alexa", "finto-r2"]
    check(text and not any(s in text for s in secrets), "nessun segreto in leggi_impostazioni")
    # un segreto anche dentro il risultato di uno script: il registro (log) con la chiave scritta per errore
    (tmp / "recorder.log").write_text("riga di prova con finta-chiave-shelly-abc dentro\n")
    _, text = call("registro_programma", {"righe": 5})
    check("finta-chiave-shelly" not in text and "•••" in text, "segreto nel registro mascherato")
    _, text = call("telecamere")
    check("Prova MCP" in text and "segretissimo99" not in text and "admin:•••@" in text, "password dell'indirizzo mascherata")
    _, text = call("leggi_impostazioni", {"percorso": ["telecamere", "Prova MCP", "url"]})
    check("segretissimo99" not in text, "percorso singolo mascherato")
    # lettura sui dati veri
    for name, args in (("stato_generale", {}), ("prontezza_avvisi", {}), ("programmazioni", {}),
                       ("registro_eventi", {"dal": "2026-12-01", "al": "2026-12-02", "limite": 3}),
                       ("registrazioni", {}), ("archivio_stato", {}), ("comportamenti", {"azione": "stato"}),
                       ("interroga_database", {"database": "elementi"})):
        res, text = call(name, args)
        check(not res.get("isError") and text, f"{name}: {text[:200] if res.get('isError') else 'ok'}")
    res, text = call("comportamenti", {"azione": "episodi", "argomento": "nessuno-con-questo-nome-xyz"})
    check("nessuna persona" in text, f"episodi: nome sconosciuto spiegato: {text[:200]}")
    res, text = call("comportamenti", {"azione": "episodi", "argomento": "x", "dal": "ieri"})
    check(res.get("isError"), "episodi: data non valida rifiutata")
    res, text = call("interroga_database", {"database": "elementi", "sql": "SELECT gruppo, COUNT(*) n FROM nodi GROUP BY gruppo"})
    check(not res.get("isError") and "colonne" in text, f"SQL: {text[:200]}")
    res, text = call("interroga_database", {"database": "elementi", "sql": "DELETE FROM nodi"})
    check(res.get("isError"), "SQL di scrittura rifiutato")
    res, text = call("interroga_database", {"database": "elementi", "sql": "SELECT 1; DROP TABLE nodi"})
    check(res.get("isError"), "due istruzioni rifiutate")
    res, text = call("immagine", {"percorso": "/etc/hosts"})
    check(res.get("isError") and "fuori" in text, "file fuori dalle cartelle rifiutato")
    # immagine vera di un evento, se c'e'
    _, text = call("registro_eventi", {"dal": "2026-11-20", "al": "2026-12-03", "limite": 1, "verdetto": "PERSONA"})
    rows = json.loads(text).get("righe", []) if text.startswith("{") else []
    foto = next((r["file"]["foto"] for r in rows if (r.get("file") or {}).get("foto")), None)
    if foto:
        res, _ = call("immagine", {"percorso": foto, "lato_max": 400})
        img = [c for c in res.get("content", []) if c.get("type") == "image"]
        if res.get("isError"):     # foto gia' ruotata: va bene un errore chiaro
            check("non trovato" in _, "foto ruotata: errore chiaro")
        else:
            check(img and img[0]["mimeType"] == "image/jpeg" and len(img[0]["data"]) > 1000, "immagine di un evento")
    # comandi e impostazioni (sulla copia)
    set_level(tmp, "comandi")
    res, text = call("presenza_imposta", {"attiva": False})
    check(not res.get("isError"), f"presenza_imposta: {text[:200]}")
    res, text = call("modifica_impostazioni", {"modifiche": [{"percorso": ["localita"], "valore": "x"}]})
    check(res.get("isError"), "comandi: impostazioni rifiutate")
    set_level(tmp, "completo")
    c0 = json.loads((tmp / "config.json").read_text())
    res, text = call("modifica_impostazioni", {"modifiche": [{"percorso": ["telecamere", "Prova MCP", "posizione"],
                                                              "valore": "esterna"}]})
    c1 = json.loads((tmp / "config.json").read_text())
    check(not res.get("isError") and next(c for c in c1["telecamere"] if c["nome"] == "Prova MCP")["posizione"] == "esterna",
          f"modifica di una voce: {text[:200]}")
    check((tmp / "config.json.bak").exists() and oct((tmp / "config.json").stat().st_mode)[-3:] == "600",
          "copia .bak e permessi 600")
    for mods, why in (([{"percorso": ["server_mcp", "permessi"], "valore": "completo"}], "server MCP"),
                      ([{"percorso": ["shelly", "server_uri"], "valore": "https://altro.invalid"}], "indirizzo Shelly"),
                      ([{"percorso": ["ffmpeg"], "valore": "/bin/sh"}], "ffmpeg"),
                      ([{"percorso": ["telecamere", "Prova MCP", "input_args"], "valore": ["-i", "/etc/passwd"]}],
                       "input_args"),
                      ([{"percorso": ["telecamere"], "azione": "aggiungi",
                         "valore": {"nome": "X", "input_args": ["-f", "lavfi"]}}], "telecamera con input_args"),
                      ([{"percorso": ["cartella_registrazioni"], "valore": "/tmp"}], "cartella"),
                      ([{"percorso": ["allarme_tuya", "modalita_prova"],
                         "valore": not (c1.get("allarme_tuya") or {}).get("modalita_prova")}], "allarme"),
                      ([{"percorso": ["telecamere", "Prova MCP", "notifiche"],
                         "valore": {"estraneo": {"allarme": True}}}], "allarme della telecamera"),
                      ([{"percorso": ["notifiche_telegram", "utenti"], "azione": "aggiungi", "valore": "@chiunque"}],
                       "destinatari Telegram")):
        before = (tmp / "config.json").read_text()
        res, text = call("modifica_impostazioni", {"modifiche": mods})
        check(res.get("isError") and (tmp / "config.json").read_text() == before, f"protetto: {why} ({text[:120]})")
    res, text = call("modifica_impostazioni", {"modifiche": [{"percorso": ["localita"], "valore": "Prova"},
                                                             {"percorso": ["voce_che_non_esiste", "x"], "valore": 1}]})
    check(res.get("isError") and json.loads((tmp / "config.json").read_text()).get("localita") == c1.get("localita"),
          "tutte o nessuna")
    (tmp / ".modifiche_non_salvate").write_text("")
    res, text = call("modifica_impostazioni", {"modifiche": [{"percorso": ["localita"], "valore": "Prova"}]})
    check(res.get("isError") and "non salvate" in text, "Impostazioni aperte con modifiche: rifiutato")
    (tmp / ".modifiche_non_salvate").unlink()
    # familiari: permessi anche via MCP (5/12, l'autore): niente piu' rifiuto per i familiari
    set_level(tmp, "comandi")
    res, text = call("archivio_classifica", {"assegnazioni": [{"id": "R-inesistente", "gruppo": "familiari"}]})
    check("solo dall'app" not in text, "classificare fra i familiari non piu' rifiutato dal server")
    set_level(tmp, "completo")
    # risultati lunghi: JSON valido e accorciato
    sys.path.insert(0, str(CODE))
    import server_mcp
    big = {"a": 1, "righe": [{"x": "y" * 100, "i": i} for i in range(5000)]}
    t = server_mcp.fit(big, 20_000)
    j = json.loads(t)
    check(len(t) <= 20_000 and j["_troncato"]["totale"] == 5000 and 0 < j["_troncato"]["mostrati"] < 5000,
          "risultato lungo accorciato con JSON valido")
    # stato per l'app
    st = json.loads((tmp / ".mcp_stato.json").read_text())
    check(st["in_ascolto"] and st["ultime"] and st["permessi"] == "completo", "stato per l'app")
    # ponte stdio
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18",
                                                                          "capabilities": {}, "clientInfo": {"name": "p"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "programmazioni", "arguments": {}}}]
    r = subprocess.run([py, "-I", str(CODE / "mcp_ponte.py")], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                       capture_output=True, text=True, env=env, timeout=60)
    lines = [json.loads(ln) for ln in r.stdout.splitlines() if ln.strip()]
    check(len(lines) == 2 and lines[0]["id"] == 1 and lines[1]["id"] == 2 and not lines[1]["result"]["isError"],
          f"ponte stdio: {r.stdout[:200]} {r.stderr[-200:]}")
    # porta occupata: il server riprova da solo quando si libera
    import socket
    p = tmp / "config.json"
    c = json.loads(p.read_text())
    c["server_mcp"]["porta"] = PORT + 1
    blocker = socket.socket()
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind(("127.0.0.1", PORT + 1))
    blocker.listen(1)
    p.write_text(json.dumps(c, indent=2))
    time.sleep(3)
    st = json.loads((tmp / ".mcp_stato.json").read_text())
    check(not st["in_ascolto"] and "porta" in (st.get("errore") or ""), "porta occupata: errore chiaro")
    blocker.close()
    time.sleep(12)
    st = json.loads((tmp / ".mcp_stato.json").read_text())
    check(st["in_ascolto"], "porta liberata: di nuovo in ascolto da solo")
    c["server_mcp"]["porta"] = PORT
    p.write_text(json.dumps(c, indent=2))
    time.sleep(3)
    # spento: il server chiude
    p = tmp / "config.json"
    c = json.loads(p.read_text())
    c["server_mcp"]["attivo"] = False
    p.write_text(json.dumps(c, indent=2))
    time.sleep(3)
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/mcp", timeout=2)
        check(False, "spento: ancora in ascolto")
    except urllib.error.HTTPError:
        check(False, "spento: ancora in ascolto")
    except Exception:
        check(True, "spento: non in ascolto")


if __name__ == "__main__":
    sys.exit(main())
