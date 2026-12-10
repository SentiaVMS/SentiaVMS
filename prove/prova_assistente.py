"""Prova dell'assistente (3/12) con un modello FINTO (server compatibile OpenAI in streaming) e il server MCP vero su una
copia del config (segreti finti): ciclo con gli strumenti, immagini salvate e passate al modello, pensiero separato,
conversazione salvata, interruzione; server MCP SPENTO nelle Impostazioni (4/12: la chat ha un canale tutto suo,
chiuso alle app esterne, aperto da «Avvia chat» a «Termina chat»), poi acceso, programma che non risponde; memoria della conversazione (contesto ridotto a 24k token:
risultati vecchi tolti, riassunto della parte vecchia, chat piena rifiutata dal server e ripresa) e chat che riparte
da zero (conversazione chiusa con «Termina chat», nuova conversazione, avvio dopo un'uscita brusca).

  .venv/bin/python prove/prova_assistente.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
PORT_MCP, PORT_LLM = 47897, 47896
TOKEN = "prova-" + os.urandom(6).hex()
fails, oks = [], 0


def port_open(port) -> bool:
    import socket
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
            return True
    except (OSError, TypeError, ValueError):
        return False


def rpc_status(port, token, origin=None) -> int:
    import urllib.error
    import urllib.request
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if origin:
        h["Origin"] = origin
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/mcp", body, h), timeout=3) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return -1


def check(c, what):
    global oks
    if c:
        oks += 1
    else:
        fails.append(what)
        print("NO:", what)


SEEN = []   # richieste ricevute dal modello finto
FULL_ONCE = []   # «pieno»: la prima richiesta e' rifiutata come farebbe mlx-vlm oltre MAX_KV_SIZE
A_MAX_PASSI = int(next(l.split("=")[1].split("#")[0] for l in (Path(__file__).resolve().parents[1] / "assistente.py").read_text().splitlines() if l.startswith("MAX_PASSI =")))
A_RIPRESE = int(next(l.split("=")[1].split("#")[0] for l in (Path(__file__).resolve().parents[1] / "assistente.py").read_text().splitlines() if l.startswith("MAX_RIPRESE_RAGIONAMENTO =")))
FLAGS = {"riassunto_guasto": False, "riassunto_lento": False, "profonda": 0}


class FakeLLM(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        msgs = body["messages"]
        tool_msgs = [m for m in msgs if m["role"] == "tool"]
        qi = max([i for i, m in enumerate(msgs) if m["role"] == "user" and isinstance(m["content"], str)
                  and m["content"].startswith("[ore ")] or [0])
        q = msgs[qi]["content"] if isinstance(msgs[qi]["content"], str) else ""
        tools_now = [m for m in msgs[qi:] if m["role"] == "tool"]
        prompt_tokens = int(len(json.dumps(msgs) + json.dumps(body.get("tools") or [])) / 3.5)
        chunks = []
        guasto = None
        everything = json.dumps(msgs, ensure_ascii=False)
        if str(msgs[0]["content"]).startswith("Sei il blocco note"):
            # appunti del ragionamento interrotto: tengono i fatti del ragionamento
            FLAGS["appunti"] = FLAGS.get("appunti", 0) + 1
            q = "appunti"
            fatti = "X=42" if "X vale 42" in everything else "nessuno"
            chunks = [{"content": f"APPUNTI-FINTI {FLAGS['appunti']}: fatti accertati {fatti}; prossimo passo: rispondere."}]
        if "memoria" in q and (("sempre" in q) or FLAGS.get("memoria", 0) < 1) and tools_now:
            # 3/12: il server finisce la memoria della GPU a meta' e manda l'errore dentro lo stream, poi chiude
            FLAGS["memoria"] = FLAGS.get("memoria", 0) + 1
            guasto = "data: " + json.dumps({"error": "[METAL] Command buffer execution failed: Insufficient Memory "
                                                     "(00000008:kIOGPUCommandBufferCallbackErrorOutOfMemory)."}) + "\n\n"
        elif "memoria" in q and not tools_now:
            chunks = [{"content": "Ho trovato la persona. Ora prendo il profilo."},
                      {"tool_calls": [{"index": 0, "id": f"m{len(SEEN)}", "function": {"name": "leggi_impostazioni",
                                                                                     "arguments": "{}"}}]}]
        elif "memoria" in q:
            chunks = [{"content": "Profilo letto dopo il nuovo tentativo."}]
        elif "vuota" in q and FLAGS.get("vuota", 0) < 1:
            FLAGS["vuota"] = 1
            chunks = []
        elif "vuota" in q:
            chunks = [{"content": "Risposta al secondo tentativo."}]
        elif "infinita" in q and "momento di rispondere" in str(msgs[-1]["content"]):
            chunks = [{"content": "Risposta finale con i dati."}]
        elif "infinita" in q and body.get("tools"):
            # 3/12: il modello continua a chiamare strumenti: all'ultimo passo deve rispondere comunque
            chunks = [{"tool_calls": [{"index": 0, "id": f"i{len(SEEN)}", "function": {"name": "leggi_impostazioni",
                                                                                     "arguments": "{}"}}]}]
        elif "infinita" in q:
            chunks = [{"content": "Risposta finale con i dati."}]
        elif q == "appunti":
            pass
        elif "pensa troppo" in q and body.get("tools") and "APPUNTI-FINTI" not in everything:
            # 4/12: il ragionamento consuma tutto lo spazio (finish_reason length) e la risposta resta vuota
            chunks = [{"reasoning_content": "Ragiono a lungo sui dati. "}] * 4 + \
                     [{"reasoning_content": "Ho capito che X vale 42.", "_finish": "length"}]
        elif "pensa troppo" in q and body.get("tools"):
            chunks = [{"reasoning_content": "Riparto dagli appunti."},
                      {"content": "Risposta dopo gli appunti: X=42." if "X=42" in everything else "appunti persi"}]
        elif "pensa sempre" in q and body.get("enable_thinking") is not False:
            chunks = [{"reasoning_content": "Ragiono ancora. ", "_finish": "length"}]
        elif "pensa sempre" in q:
            chunks = [{"content": "Risposta finale con i dati."}]
        elif "risposta lunga" in q and "si e' interrotta perche' troppo lunga" not in everything:
            chunks = [{"content": "Prima parte, "}, {"content": "", "_finish": "length"}]
        elif "risposta lunga" in q:
            chunks = [{"content": "seconda parte."}]
        elif "troncata" in q:
            guasto = "data: " + json.dumps({"choices": [{"delta": {"content": "Inizio della risp"}}]}) + "\n\n"
        if guasto:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(guasto.encode())
            self.wfile.flush()
            self.close_connection = True
            return
        if "pieno" in q and not FULL_ONCE:
            FULL_ONCE.append(1)
            d = json.dumps({"detail": f"Request needs {prompt_tokens + 99999} context tokens ({prompt_tokens} prompt + "
                                      "1000 max generation), but MAX_KV_SIZE is 30000."}).encode()
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(d)))
            self.end_headers()
            self.wfile.write(d)
            return
        if any(w in q for w in ("memoria", "vuota", "infinita", "pensa troppo", "pensa sempre", "risposta lunga",
                                "appunti")):
            pass                                # risposta gia' scelta sopra
        elif str(msgs[0]["content"]).startswith("Riassumi la conversazione"):
            if FLAGS["riassunto_guasto"]:
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            chunks = [{"content": "RIASSUNTO-FINTO: l'utente chiede analisi lunghe; nessun fatto inventato."}]
            if FLAGS["riassunto_lento"]:
                chunks = [{"content": "pezzo "}] * 300
                q = "lento"
        elif "profonda" in q:
            if FLAGS["profonda"] < 10:
                FLAGS["profonda"] += 1
                chunks = [{"tool_calls": [{"index": 0, "id": f"p{FLAGS['profonda']}",
                                           "function": {"name": "leggi_impostazioni", "arguments": "{}"}}]}]
            else:
                chunks = [{"content": "Analisi profonda finita."}]
        elif "strumento lento" in q and not tools_now:
            chunks = [{"tool_calls": [{"index": 0, "id": "sl", "function": {"name": "pausa_finta", "arguments": "{}"}}]}]
        elif "dati" in q and not tools_now:
            chunks = [{"tool_calls": [{"index": 0, "id": f"d{len(SEEN)}",
                                       "function": {"name": "leggi_impostazioni", "arguments": "{}"}}]}]
        elif "dati" in q or "pieno" in q:
            chunks = [{"content": "Letto."}]
        elif "senza apertura" in q:
            chunks = [{"content": "Penso a come "}, {"content": "rispondere.</think>Risposta pulita."}]
        elif "lungo" in q:
            chunks = [{"content": "analisi " * 1200}]
        elif "lento" in q:
            chunks = [{"content": "parola "}] * 400
        elif len(tool_msgs) == 0:
            chunks = [{"content": "<think>Devo guardare lo stato.</think>"},
                      {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "stato_generale", "arguments": "{}"}}]},
                      {"tool_calls": [{"index": 1, "id": "c2", "function": {"name": "istantanea",
                                                                          "arguments": '{"telecamera": "Prova"}'}}]}]
        elif len(tool_msgs) == 2:
            chunks = [{"reasoning_content": "Ho i dati."},
                      {"content": "Ecco il quadro.\n\n```grafico\n{\"tipo\": \"barre\", \"serie\": []}\n```\n"},
                      {"content": "```immagine\n{\"rif\": 1}\n```"}]
        else:
            chunks = [{"content": "fine"}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for d in chunks:
                d = dict(d)
                fin = d.pop("_finish", None)
                choice = {"delta": d, **({"finish_reason": fin} if fin else {})}
                self.wfile.write(f"data: {json.dumps({'choices': [choice]})}\n\n".encode())
                self.wfile.flush()
                if "lento" in q:
                    time.sleep(0.02)
            if (body.get("stream_options") or {}).get("include_usage"):
                u = {"prompt_tokens": prompt_tokens, "completion_tokens": 50, "total_tokens": prompt_tokens + 50}
                self.wfile.write(f"data: {json.dumps({'choices': [], 'usage': u})}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
        except BrokenPipeError:
            pass

    def log_message(self, *a):
        pass


def main():
    tmp = Path(tempfile.mkdtemp(prefix="prova-assistente-"))
    llm = ThreadingHTTPServer(("127.0.0.1", PORT_LLM), FakeLLM)
    threading.Thread(target=llm.serve_forever, daemon=True).start()
    srv = None
    try:
        real = Path(os.path.expanduser("~/Library/Application Support/SentiaVMS/config.json"))
        cfg = json.loads((real if real.exists() else CODE / "config.example.json").read_text())
        for k in ("notifiche_telegram", "shelly", "tuya", "allarme_tuya", "notifiche_alexa"):
            cfg.pop(k, None)
        # telecamera di prova che "riprende" un file: istantanea senza rete
        frame = tmp / "scena.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=5", "-t", "1",
                        str(frame)], check=True)
        cfg["telecamere"] = [{"nome": "Prova", "attiva": False, "input_args": ["-i", str(frame)]}]
        cfg["server_mcp"] = {"attivo": False, "porta": PORT_MCP, "permessi": "lettura", "token": TOKEN}
        (tmp / "config.json").write_text(json.dumps(cfg))
        env = {**os.environ, "SENTIAVMS_DATI": str(tmp), "SENTIAVMS_LOG": str(tmp)}
        runner = tmp / "mcp.py"
        runner.write_text(f"import sys,threading,time\nsys.path.insert(0,{str(CODE)!r})\nimport server_mcp\n"
                          "e=threading.Event()\nserver_mcp.start(e)\ntime.sleep(600)\n")
        py = str(CODE / ".venv/bin/python")
        srv = subprocess.Popen([py, "-I", str(runner)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3)
        # assistente con il modello finto: ensure() non avvia mlx-vlm
        drv = tmp / "drv.py"
        drv.write_text(f"""import sys, threading, json
sys.path.insert(0, {str(CODE)!r})
import assistente as A
A.PORTA_MODELLO = {PORT_LLM}
A.CONTESTO = 24000
A.MAX_TOKEN_RISPOSTA = 1000
A.ATTESA_TERMINA = 1
import time as _t
_call = A.Mcp.call
def call(self, name, args):
    if name == 'pausa_finta':
        _t.sleep(4)
        return {{"content": [{{"type": "text", "text": "fatto"}}]}}
    return _call(self, name, args)
A.Mcp.call = call
def ensure(self, repo):
    self.model_id = 'finto'; self.repo = repo; self._on = True
A.ModelServer.ensure = ensure
A.ModelServer.alive = lambda self: getattr(self, '_on', False)
_stop = A.ModelServer.stop
def stop(self):
    self._on = False
A.ModelServer.stop = stop
A.serve()
""")
        (tmp / "assistente/conversazioni").mkdir(parents=True)
        (tmp / "assistente/conversazioni/conv-vecchia.json").write_text(json.dumps(
            {"id": "conv-vecchia", "titolo": "vecchia", "voci": [{"ruolo": "utente", "testo": "ciao"}],
             "messaggi": [{"role": "user", "content": "[ore 10:00] ciao"}], "riassunto": "x", "immagini": 0}))
        p = subprocess.Popen([py, "-I", str(drv)], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        events = []

        def reader():
            for ln in p.stdout:
                events.append(json.loads(ln))
        threading.Thread(target=reader, daemon=True).start()

        def ask(cid, text, wait=60):
            n0 = len(events)
            p.stdin.write(json.dumps({"azione": "chiedi", "conversazione": cid, "testo": text}) + "\n")
            p.stdin.flush()
            t0 = time.time()
            while time.time() - t0 < wait:
                if any(e["evento"] in ("fine", "errore") for e in events[n0:]):
                    break
                time.sleep(0.1)
            return events[n0:]

        def act(obj, until, wait=20):
            n0 = len(events)
            p.stdin.write(json.dumps(obj) + "\n")
            p.stdin.flush()
            t0 = time.time()
            while time.time() - t0 < wait and not any(until(e) for e in events[n0:]):
                time.sleep(0.05)
            return events[n0:]
        # senza «Avvia chat» il modello non c'e': la domanda e' rifiutata
        ev = ask("conv-zero", "ciao", 10)
        check(any(e["evento"] == "errore" and "Avvia chat" in e["testo"] for e in ev) and not SEEN,
              "domanda senza «Avvia chat» rifiutata, modello mai chiamato")
        ev = act({"azione": "avvia"}, lambda e: e["evento"] == "modello" and e["stato"] == "acceso")
        check([e["stato"] for e in ev if e["evento"] == "modello"] == ["caricamento", "acceso"], "Avvia chat")
        # server MCP spento: niente ascolto pubblico, canale riservato alla chat
        chan = tmp / ".mcp_assistente.json"
        t0 = time.time()
        while time.time() - t0 < 8 and not chan.exists():
            time.sleep(0.2)
        check(not port_open(PORT_MCP), "server MCP spento: porta pubblica chiusa alle app esterne")
        ch = json.loads(chan.read_text()) if chan.exists() else {}
        check(ch.get("porta") and ch["porta"] != PORT_MCP and ch.get("codice") != TOKEN
              and oct(chan.stat().st_mode)[-3:] == "600", "canale della chat aperto, codice suo, file 600")
        check(rpc_status(ch.get("porta"), TOKEN) == 401, "il codice delle Impostazioni non apre il canale della chat")
        check(rpc_status(ch.get("porta"), None) == 401, "senza codice: rifiutato")
        check(rpc_status(ch.get("porta"), ch.get("codice"), origin="http://127.0.0.1") == 403,
              "richiesta da un browser rifiutata")
        check(rpc_status(ch.get("porta"), ch.get("codice")) == 200, "il canale risponde con il suo codice")
        ev = ask("conv-uno", "Com'e' la situazione?")
        kinds = [e["evento"] for e in ev]
        check("fine" in kinds, f"risposta finita: {kinds[-5:]} {p.stderr.read() if p.poll() is not None else ''}")
        check(any(e["evento"] == "pensiero" and "guardare" in e["delta"] for e in ev), "pensiero da <think>")
        check(any(e["evento"] == "pensiero" and "Ho i dati" in e["delta"] for e in ev), "pensiero da reasoning_content")
        sent = json.dumps(SEEN[1:])
        check("Devo guardare" not in sent and "Ho i dati" not in sent and "reasoning" not in sent,
              "il ragionamento non torna mai al modello (non occupa la memoria)")
        cv0 = json.loads((tmp / "assistente/conversazioni/conv-uno.json").read_text())
        check("Devo guardare" in cv0["voci"][-1]["pensiero"] and "Ho i dati" in cv0["voci"][-1]["pensiero"]
              and "Devo guardare" not in json.dumps(cv0["messaggi"]), "ragionamento salvato solo per l'app")
        tools = [e for e in ev if e["evento"] == "strumento" and e.get("stato") != "in corso"]
        check([t["nome"] for t in tools] == ["stato_generale", "istantanea"] and all(t["stato"] == "ok" for t in tools),
              f"due strumenti eseguiti: {[(t['nome'], t['stato'], t.get('sintesi', '')[:80]) for t in tools]}")
        img = tmp / "assistente/media/conv-uno/1.jpg"
        check(img.exists() and img.stat().st_size > 1000 and oct(img.stat().st_mode)[-3:] == "600", "immagine salvata")
        last = SEEN[-1]["messages"]
        check(any(isinstance(m["content"], list) and any(c.get("type") == "image_url" for c in m["content"])
                  for m in last), "immagine passata al modello")
        check(SEEN[0].get("tools") and any(t["function"]["name"] == "stato_generale" for t in SEEN[0]["tools"]),
              "strumenti MCP passati al modello")
        names = {t["function"]["name"] for t in SEEN[0]["tools"]}
        check({"sorveglianza_imposta", "modifica_impostazioni", "telegram_invia"} <= names,
              "la chat ha TUTTI gli strumenti anche con le Impostazioni su «lettura»")
        conv = json.loads((tmp / "assistente/conversazioni/conv-uno.json").read_text())
        v = conv["voci"][-1]
        check(conv["titolo"].startswith("Com'e'") and "```grafico" in v["testo"] and len(v["strumenti"]) == 2,
              "conversazione salvata")
        check(oct((tmp / "assistente/conversazioni/conv-uno.json").stat().st_mode)[-3:] == "600", "file 600")
        sysmsg = SEEN[0]["messages"][0]["content"]
        check("```grafico" in sysmsg and "server MCP di SentiaVMS (permessi: «completo»)" in sysmsg
              and "Ogni chat parte da zero" in sysmsg and "Estraneo nella proprietà" in sysmsg, "istruzioni di sistema")
        old = json.loads((tmp / "assistente/conversazioni/conv-vecchia.json").read_text())
        check(old.get("chiusa") and "messaggi" not in old and "riassunto" not in old and old["voci"],
              "conversazione rimasta aperta chiusa all'avvio (voci tenute, contesto cancellato)")
        check(SEEN[0].get("stream_options", {}).get("include_usage"), "token chiesti al server")
        cv = json.loads((tmp / "assistente/conversazioni/conv-uno.json").read_text())
        check(cv.get("misura", {}).get("token", 0) > 1000, f"token contati dal server salvati: {cv.get('misura')}")
        # seconda domanda nella stessa conversazione: la storia c'e'
        n_before = len(SEEN)
        ask("conv-uno", "E adesso?")
        check(len(SEEN[n_before]["messages"]) > 6, "la seconda domanda porta la storia")
        # --- memoria della conversazione (contesto 24k: alleggerisce a ~14k, riassume a ~18k)
        for i in range(5):
            ev = ask("conv-mem", f"dati {i}")
            check(any(e["evento"] == "fine" for e in ev), f"domanda con risultato grande {i}")
        cm = json.loads((tmp / "assistente/conversazioni/conv-mem.json").read_text())
        tolti = [m for m in cm["messaggi"] if m.get("_tolto")]
        tools_in = [m for m in cm["messaggi"] if m.get("role") == "tool"]
        check(tolti and tools_in and not tools_in[-1].get("_tolto"),
              f"risultati vecchi tolti, recenti interi: {len(tolti)} su {len(tools_in)}")
        check(any("tolto per fare spazio" in str(m.get("content")) for m in SEEN[-1]["messages"]),
              "il modello vede la riga al posto del risultato tolto")
        n_ev = len(events)
        for i in range(8):
            ask("conv-mem", f"lungo {i}")
        ev = events[n_ev:]
        riass = [e for e in ev if e["evento"] == "riassunto"]
        cm = json.loads((tmp / "assistente/conversazioni/conv-mem.json").read_text())
        check(riass and cm.get("riassunto", "").startswith("RIASSUNTO-FINTO") and cm.get("compattazioni"),
              f"riassunto della parte vecchia: {len(riass)} {cm.get('compattazioni')}")
        check(any(v["ruolo"] == "riassunto" for v in cm["voci"]) and len([v for v in cm["voci"] if v["ruolo"] == "utente"]) == 13,
              "nell'app la conversazione resta intera, con la riga del riassunto")
        check(not any(e["evento"] == "testo" and "RIASSUNTO-FINTO" in e.get("delta", "") for e in ev),
              "il riassunto non finisce nella risposta")
        sreq = [b for b in SEEN if str(b["messages"][0]["content"]).startswith("Riassumi la conversazione")]
        check(sreq and not sreq[0].get("tools") and "dati 0" in sreq[0]["messages"][1]["content"],
              "richiesta di riassunto senza strumenti, con la parte vecchia")
        after = [b for b in SEEN if "RIASSUNTO-FINTO" in str(b["messages"][0]["content"])]
        check(after and "CONVERSAZIONE FIN QUI" in after[-1]["messages"][0]["content"]
              and after[-1]["messages"][1]["role"] == "user" and after[-1]["messages"][1]["content"].startswith("[ore "),
              "dopo il riassunto: istruzioni + riassunto, poi gli scambi recenti interi")
        last_tok = int(len(json.dumps(SEEN[-1]["messages"]) + json.dumps(SEEN[-1].get("tools") or [])) / 3.5)
        check(last_tok < 0.8 * 23000, f"conversazione rimasta sotto la soglia: {last_tok}")
        # chat piena rifiutata dal server (come mlx-vlm oltre MAX_KV_SIZE): si fa spazio e si riprova
        ev = ask("conv-mem", "pieno")
        check(FULL_ONCE and any(e["evento"] == "fine" for e in ev), "chat piena: spazio fatto e risposta arrivata")
        ev = ask("conv-think", "senza apertura")
        fin = [e for e in ev if e["evento"] == "fine"]
        check(fin and fin[0]["voce"]["testo"] == "Risposta pulita." and "Penso a come rispondere" in fin[0]["voce"]["pensiero"]
              and any(e["evento"] == "testo_in_pensiero" for e in ev),
              "ragionamento senza «<think>» iniziale spostato fuori dalla risposta")
        # una sola domanda con molti strumenti che da sola riempie la memoria: si riassumono i primi passi
        ev = ask("conv-profonda", "analisi profonda", 120)
        cp = json.loads((tmp / "assistente/conversazioni/conv-profonda.json").read_text())
        n_calls = len([e for e in ev if e["evento"] == "strumento" and e.get("stato") == "ok"])
        check(any(e["evento"] == "riassunto" for e in ev) and any(e["evento"] == "fine" for e in ev) and n_calls == 10
              and cp.get("riassunto") and cp["messaggi"][0].get("_domanda"),
              f"domanda con molti strumenti: primi passi riassunti, domanda tenuta, nessun giro a vuoto ({n_calls})")
        # riassunto non riuscito: la parte vecchia si toglie comunque, la chat continua
        FLAGS["riassunto_guasto"] = True
        n_ev = len(events)
        for i in range(10):
            ask("conv-guasto", f"lungo {i}")
            if any(e["evento"] == "riassunto" for e in events[n_ev:]):
                break
        FLAGS["riassunto_guasto"] = False
        cg = json.loads((tmp / "assistente/conversazioni/conv-guasto.json").read_text())
        check("senza riassunto" in cg.get("riassunto", "") and any(e["evento"] == "fine" for e in events[n_ev:]),
              "riassunto non riuscito: parte vecchia tolta, risposta arrivata")
        # «Ferma» durante il riassunto: la conversazione resta com'era
        FLAGS["riassunto_lento"] = True
        n_ev, stopped = len(events), False
        for i in range(10):
            n0 = len(events)
            p.stdin.write(json.dumps({"azione": "chiedi", "conversazione": "conv-ferma", "testo": f"lungo {i}"}) + "\n")
            p.stdin.flush()
            t0 = time.time()
            while time.time() - t0 < 30 and not any(e["evento"] in ("fine", "errore") for e in events[n0:]):
                if any(e["evento"] == "stato" and "Riassumo" in e["testo"] for e in events[n0:]) and not stopped:
                    time.sleep(0.5)
                    p.stdin.write(json.dumps({"azione": "ferma"}) + "\n")
                    p.stdin.flush()
                    stopped = True
                time.sleep(0.05)
            if stopped:
                break
        FLAGS["riassunto_lento"] = False
        cf = json.loads((tmp / "assistente/conversazioni/conv-ferma.json").read_text())
        check(stopped and not cf.get("riassunto") and "lungo 0" in cf["messaggi"][0]["content"]
              and "interrotta" in cf["voci"][-1]["testo"] and not any(e["evento"] == "riassunto" for e in events[n_ev:]),
              "Ferma durante il riassunto: conversazione intatta")
        # «Termina chat» mentre uno strumento lento e' in corso: la conversazione si chiude lo stesso
        n0 = len(events)
        p.stdin.write(json.dumps({"azione": "chiedi", "conversazione": "conv-lenta", "testo": "strumento lento"}) + "\n")
        p.stdin.flush()
        t0 = time.time()
        while time.time() - t0 < 20 and not any(e["evento"] == "strumento" for e in events[n0:]):
            time.sleep(0.05)
        act({"azione": "termina"}, lambda e: e["evento"] == "modello" and e["stato"] == "spento")
        t0 = time.time()
        while time.time() - t0 < 20 and not any(e["evento"] == "fine" for e in events[n0:]):
            time.sleep(0.1)
        time.sleep(0.5)
        cl = json.loads((tmp / "assistente/conversazioni/conv-lenta.json").read_text())
        check(cl.get("chiusa") and "messaggi" not in cl, "Termina chat durante uno strumento lento: conversazione chiusa")
        act({"azione": "avvia"}, lambda e: e["evento"] == "modello" and e["stato"] == "acceso")
        # nuova conversazione: quella di prima si chiude e si dimentica
        ask("conv-n", "dati x")
        ev = act({"azione": "nuova"}, lambda e: e["evento"] == "conversazione_chiusa")
        cn = json.loads((tmp / "assistente/conversazioni/conv-n.json").read_text())
        cm = json.loads((tmp / "assistente/conversazioni/conv-mem.json").read_text())
        check(any(e.get("conversazione") == "conv-n" for e in ev if e["evento"] == "conversazione_chiusa")
              and cn.get("chiusa") and "messaggi" not in cn and cn["voci"],
              "nuova conversazione: la precedente chiusa, contesto cancellato")
        check(cm.get("chiusa") and "messaggi" not in cm and "riassunto" not in cm and cm["voci"],
              "passando a un'altra conversazione la precedente si chiude (anche il riassunto)")
        # ripresa di una conversazione chiusa: ricostruita da cio' che si vedeva, la parte vecchia riassunta
        n_sum = len([b for b in SEEN if str(b["messages"][0]["content"]).startswith("Riassumi la conversazione")])
        ev = ask("conv-mem", "ti ricordi?", 60)
        cm = json.loads((tmp / "assistente/conversazioni/conv-mem.json").read_text())
        req = [b for b in SEEN if "ti ricordi?" in json.dumps(b["messages"][-1])][0]
        sums = [b for b in SEEN if str(b["messages"][0]["content"]).startswith("Riassumi la conversazione")][n_sum:]
        check(any(e["evento"] == "ripresa" for e in ev) and any(e["evento"] == "fine" for e in ev)
              and not cm.get("chiusa") and any(v["ruolo"] == "ripresa" for v in cm["voci"]),
              "conversazione chiusa ripresa scrivendoci")
        check(sums and "dati 0" in sums[0]["messages"][1]["content"] and "leggi_impostazioni" in sums[0]["messages"][1]["content"]
              and any(e["evento"] == "riassunto" for e in ev), "ripresa lunga: il compattatore riassume la parte vecchia")
        check("ti ricordi?" in json.dumps(req["messages"][-1]) and "lungo 7" in json.dumps(req["messages"])
              and "CONVERSAZIONE FIN QUI" in req["messages"][0]["content"], "dopo la ripresa: riassunto + ultimi scambi")
        # ripresa corta: niente riassunto, domande e risposte di allora rimandate intere
        ask("conv-corta", "dati breve")
        act({"azione": "nuova"}, lambda e: e["evento"] == "conversazione_chiusa")
        n_sum = len([b for b in SEEN if str(b["messages"][0]["content"]).startswith("Riassumi la conversazione")])
        ev = ask("conv-corta", "e poi?")
        req = [b for b in SEEN if "e poi?" in json.dumps(b["messages"][-1])][0]["messages"]
        check(any(e["evento"] == "ripresa" for e in ev) and not any(e["evento"] == "riassunto" for e in ev)
              and "dati breve" in json.dumps(req) and "Letto." in json.dumps(req) and "strumenti usati" in json.dumps(req)
              and not any(m["role"] == "tool" for m in req),
              "ripresa corta: conversazione di allora intera, senza i risultati completi degli strumenti")
        # interruzione
        # 3/12: memoria della GPU finita a meta' (errore dentro lo stream): prima la risposta finiva vuota in silenzio
        ev = ask("conv-mem", "grafico memoria", 60)
        check(any(e["evento"] == "stato" and "memoria del Mac" in e["testo"] for e in ev)
              and any(e["evento"] == "fine" and "nuovo tentativo" in e["voce"]["testo"] for e in ev),
              "memoria piena: avviso, attesa e nuovo tentativo riuscito ")
        ev = ask("conv-mem2", "grafico memoria sempre", 90)
        err = [e for e in ev if e["evento"] == "errore"]
        cm2 = json.loads((tmp / "assistente/conversazioni/conv-mem2.json").read_text())
        check(err and "memoria libera" in err[0]["testo"] and not any(e["evento"] == "fine" for e in ev)
              and [v["ruolo"] for v in cm2["voci"]][-2:] == ["assistente", "errore"]
              and cm2["voci"][-2]["strumenti"],
              "memoria sempre piena: errore chiaro e quanto fatto prima resta nella conversazione")
        ev = ask("conv-vuota", "risposta vuota", 30)
        check(any(e["evento"] == "fine" and e["voce"]["testo"] == "Risposta al secondo tentativo." for e in ev),
              "risposta vuota: nuovo tentativo ")
        n_seen = len(SEEN)
        ev = ask("conv-inf", "ricerca infinita", 90)
        last = SEEN[-1]
        check(any(e["evento"] == "fine" and e["voce"]["testo"] == "Risposta finale con i dati." for e in ev)
              and last.get("tools") == SEEN[n_seen]["tools"] and last.get("enable_thinking") is not False
              and "è il momento di rispondere" in str(last["messages"][-1]["content"])
              and len([b for b in SEEN[n_seen:] if not str(b["messages"][0]["content"]).startswith("Riassumi")]) == A_MAX_PASSI + 1,
              "strumenti senza fine: all'ultimo passo risposta senza strumenti e senza ragionamento")
        n_seen = len(SEEN)
        ev = ask("conv-pensa", "pensa troppo", 30)
        fin = [e for e in ev if e["evento"] == "fine"]
        after = [b for b in SEEN[n_seen:] if "APPUNTI-FINTI" in json.dumps(b["messages"], ensure_ascii=False)]
        check(fin and fin[0]["voce"]["testo"] == "Risposta dopo gli appunti: X=42."
              and "Ragiono a lungo" in fin[0]["voce"]["pensiero"] and "Riparto dagli appunti" in fin[0]["voce"]["pensiero"]
              and any(e["evento"] == "stato" and "riassumo i punti" in e["testo"] for e in ev)
              and after and after[0].get("tools") and after[0].get("enable_thinking") is not False,
              "ragionamento che esaurisce lo spazio: appunti e il modello continua a ragionare con gli strumenti")
        cp = json.loads((tmp / "assistente/conversazioni/conv-pensa.json").read_text())
        check("APPUNTI-FINTI" not in json.dumps(cp.get("messaggi", []), ensure_ascii=False),
              "gli appunti non restano nei messaggi salvati")
        n_seen = len(SEEN)
        ev = ask("conv-sempre", "pensa sempre", 60)
        fin = [e for e in ev if e["evento"] == "fine"]
        notes_req = [b for b in SEEN[n_seen:] if str(b["messages"][0]["content"]).startswith("Sei il blocco note")]
        reqs = [b for b in SEEN[n_seen:] if not str(b["messages"][0]["content"]).startswith("Sei il blocco note")]
        check(fin and fin[0]["voce"]["testo"] == "Risposta finale con i dati." and len(notes_req) == A_RIPRESE
              and reqs[-2].get("enable_thinking") is not False and reqs[-1].get("enable_thinking") is False
              and all(b.get("tools") == reqs[0]["tools"] for b in reqs),
              f"ragionamento senza fine: {len(notes_req)} riprese, finale col ragionamento, poi senza; strumenti sempre uguali")
        lunga_n = len(SEEN)
        ev = ask("conv-lunga", "risposta lunga", 30)
        fin = [e for e in ev if e["evento"] == "fine"]
        seg = SEEN[-1]
        check(fin and fin[0]["voce"]["testo"] == "Prima parte, seconda parte." and seg.get("tools")
              and seg.get("enable_thinking") is not False,
              "risposta interrotta dal limite: continuata con lo stesso prefisso (strumenti e ragionamento come prima)")
        log = (tmp / "assistente.log").read_text() if (tmp / "assistente.log").exists() else ""
        check("conv-pensa appunti 1" in log and "conv-inf passo" in log and "conv-lunga seguito" in log, f"registro dei passi: {log[-300:]}")
        ev = ask("conv-tronca", "risposta troncata", 30)
        check(any(e["evento"] == "errore" and "interrotta" in e["testo"] for e in ev)
              and not any(e["evento"] == "fine" for e in ev), "risposta interrotta: errore invece di una fine muta")
        n0 = len(events)
        p.stdin.write(json.dumps({"azione": "chiedi", "conversazione": "conv-due", "testo": "rispondi lento"}) + "\n")
        p.stdin.flush()
        time.sleep(1.0)
        p.stdin.write(json.dumps({"azione": "ferma"}) + "\n")
        p.stdin.flush()
        t0 = time.time()
        while time.time() - t0 < 20 and not any(e["evento"] == "fine" for e in events[n0:]):
            time.sleep(0.1)
        fin = [e for e in events[n0:] if e["evento"] == "fine"]
        check(fin and "interrotta" in fin[0]["voce"]["testo"] and time.time() - t0 < 6, "interruzione")
        # id non valido
        ev = ask("../fuori", "x", 5)
        check(any(e["evento"] == "errore" for e in ev), "conversazione con nome non valido rifiutata")
        # «Termina chat» e tempo di inattivita'
        ev = act({"azione": "termina"}, lambda e: e["evento"] == "modello" and e["stato"] == "spento")
        check(any(e["evento"] == "modello" and e["stato"] == "spento" for e in ev)
              and any(e["evento"] == "conversazione_chiusa" for e in ev), "Termina chat")
        c2 = json.loads((tmp / "assistente/conversazioni/conv-due.json").read_text())
        check(c2.get("chiusa") and "messaggi" not in c2, "Termina chat chiude la conversazione in corso")
        ev = ask("conv-uno", "ancora?", 10)
        check(any(e["evento"] == "errore" for e in ev), "dopo Termina chat serve di nuovo Avvia chat")
        ev = act({"azione": "inattivita", "minuti": 25}, lambda e: e["evento"] == "inattivita")
        check(json.loads((tmp / "config.json").read_text()).get("assistente", {}).get("minuti_inattivita") == 25,
              "tempo di inattivita' salvato nel config")
        # inattivita': con 0,05 minuti la chat si termina da sola entro un giro del controllo (15 s)
        c = json.loads((tmp / "config.json").read_text())
        c["assistente"]["minuti_inattivita"] = 0.05
        (tmp / "config.json").write_text(json.dumps(c))
        act({"azione": "avvia"}, lambda e: e["evento"] == "modello" and e["stato"] == "acceso")
        n0 = len(events)
        t0 = time.time()
        while time.time() - t0 < 40 and not any(e["evento"] == "modello" and e["stato"] == "spento" for e in events[n0:]):
            time.sleep(0.5)
        check(any(e["evento"] == "modello" and e["stato"] == "spento" and "inattività" in e.get("testo", "")
                  for e in events[n0:]), "chat terminata da sola dopo l'inattivita'")
        c["assistente"]["minuti_inattivita"] = 10
        (tmp / "config.json").write_text(json.dumps(c))
        act({"azione": "avvia"}, lambda e: e["evento"] == "modello" and e["stato"] == "acceso")
        # server MCP acceso nelle Impostazioni: aperto anche alle app esterne, la chat continua col suo canale
        c = json.loads((tmp / "config.json").read_text())
        c["server_mcp"]["attivo"] = True
        (tmp / "config.json").write_text(json.dumps(c))
        t0 = time.time()
        while time.time() - t0 < 8 and not port_open(PORT_MCP):
            time.sleep(0.2)
        check(port_open(PORT_MCP) and rpc_status(PORT_MCP, TOKEN) == 200, "server MCP acceso: aperto alle app esterne")
        def tools_on(port, tok):
            import urllib.request
            h = {"Content-Type": "application/json", "Authorization": f"Bearer {tok}"}
            b = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/mcp", b, h), timeout=5) as r:
                return {t["name"] for t in json.loads(r.read())["result"]["tools"]}
        ext = tools_on(PORT_MCP, TOKEN)
        chn = json.loads(chan.read_text())
        mine = tools_on(chn["porta"], chn["codice"])
        check("stato_generale" in ext and "sorveglianza_imposta" not in ext and "modifica_impostazioni" not in ext,
              "app esterne: solo gli strumenti di lettura scelti nelle Impostazioni")
        check({"sorveglianza_imposta", "modifica_impostazioni"} <= mine, "chat: tutti gli strumenti")
        n_before = len(SEEN)
        ask("conv-tre", "Com'e' la situazione?")
        check(len(SEEN) > n_before and SEEN[n_before].get("tools"), "con il server acceso la chat ha gli strumenti")
        # «Termina chat»: il canale si chiude
        port = json.loads(chan.read_text())["porta"] if chan.exists() else None
        act({"azione": "termina"}, lambda e: e["evento"] == "modello" and e["stato"] == "spento")
        t0 = time.time()
        while time.time() - t0 < 8 and (chan.exists() or (port and port_open(port))):
            time.sleep(0.2)
        check(not chan.exists() and port and not port_open(port), "«Termina chat»: canale chiuso")
        check(port_open(PORT_MCP), "il server pubblico resta come nelle Impostazioni")
        # richiesta lasciata da un assistente morto: nessun canale
        (tmp / ".mcp_assistente_richiesta.json").write_text(json.dumps({"pid": 999999}))
        time.sleep(4)
        check(not chan.exists(), "richiesta di un assistente che non c'e' piu': canale non aperto")
        (tmp / ".mcp_assistente_richiesta.json").unlink(missing_ok=True)
        # programma che non risponde: risposta senza strumenti, detta in parole semplici
        act({"azione": "avvia"}, lambda e: e["evento"] == "modello" and e["stato"] == "acceso")
        srv.kill()
        srv.wait(5)
        n_before = len(SEEN)
        ev = ask("conv-quattro", "ciao")
        check(any(e["evento"] == "stato" and "non risponde" in e["testo"] for e in ev) and not SEEN[n_before].get("tools")
              and "non rispondono" in SEEN[n_before]["messages"][0]["content"], "programma spento: niente strumenti, detto")
        p.stdin.write(json.dumps({"azione": "chiudi"}) + "\n")
        p.stdin.flush()
        p.wait(10)
        check(p.returncode == 0, "chiusura ordinata")
    finally:
        llm.shutdown()
        if srv:
            srv.kill()
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{oks} controlli riusciti, {len(fails)} falliti")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
