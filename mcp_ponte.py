"""Ponte stdio -> server MCP di SentiaVMS (3/12). Per i client che lanciano un comando invece di collegarsi a un
indirizzo (Claude Desktop, Claude Code con «claude mcp add SentiaVMS -- ...»).

Legge i messaggi JSON-RPC dall'ingresso standard (uno per riga), li inoltra al server MCP del programma su 127.0.0.1
con il codice di accesso preso dalle impostazioni (stesso utente del Mac: il codice non va scritto nel client) e
scrive le risposte sull'uscita standard. Il server MCP deve essere acceso (Impostazioni › Server MCP) e l'app aperta.

  /Applications/SentiaVMS.app/Contents/Resources/ambiente/python/bin/python3 -I \
      /Applications/SentiaVMS.app/Contents/Resources/codice/mcp_ponte.py
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402


def _target():
    cfg = json.loads(percorsi.config().read_text())
    s = cfg.get("server_mcp") or {}
    if not s.get("attivo"):
        raise RuntimeError("il server MCP di SentiaVMS è spento: accendilo in Impostazioni › Server MCP")
    if not s.get("token"):
        raise RuntimeError("manca il codice di accesso del server MCP (Impostazioni › Server MCP)")
    return f"http://127.0.0.1:{int(s.get('porta') or 47812)}/mcp", str(s["token"])


def _error(mid, text):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32000, "message": text}}


def forward(msg, session: dict):
    try:
        url, token = _target()
    except Exception as e:
        return _error(msg.get("id") if isinstance(msg, dict) else None, str(e))
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "Authorization": f"Bearer {token}"}
    if session.get("id"):
        headers["Mcp-Session-Id"] = session["id"]
    req = urllib.request.Request(url, data=json.dumps(msg).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            if r.headers.get("Mcp-Session-Id"):
                session["id"] = r.headers["Mcp-Session-Id"]
            body = r.read()
            return json.loads(body) if body else None
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read() or b"{}")
        except ValueError:
            detail = {}
        if isinstance(detail, dict) and detail.get("jsonrpc"):
            return detail
        return _error(msg.get("id") if isinstance(msg, dict) else None,
                      (detail.get("errore") if isinstance(detail, dict) else None) or f"errore HTTP {e.code}")
    except (urllib.error.URLError, OSError):
        return _error(msg.get("id") if isinstance(msg, dict) else None,
                      "SentiaVMS non risponde: apri l'app e controlla che il server MCP sia acceso")


def main():
    session: dict = {}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON non valido"}}
        else:
            out = forward(msg, session)
            if isinstance(msg, dict) and "id" not in msg:
                out = None          # notifica: nessuna risposta
        if out is not None and out != []:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
