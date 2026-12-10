"""Prova delle telecamere EZVIZ (e in generale ONVIF) in rete locale. Solo lettura: non cambia nulla.

  .venv/bin/python ezviz.py --cerca   telecamere ONVIF in rete (WS-Discovery): IP, nome, modello, MAC
  .venv/bin/python ezviz.py --prova   per ogni camera in config con url EZVIZ (/Streaming/Channels/) o blocco
                                      "onvif": flusso principale e leggero (codifica, risoluzione, fps, audio),
                                      modello, profili ONVIF (con quale ha il PTZ e il suo indirizzo RTSP)

Prima, nell'app EZVIZ: Profilo -> Impostazioni -> Visualizzazione LAN -> Avvia scansione -> camera -> ingranaggio
-> Impostazioni servizio locale -> RTSP acceso -> Salva (accende anche ONVIF). Password = codice di verifica
sull'etichetta della camera (utente admin). Le password non vengono mai stampate.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
sys.path.insert(0, str(BASE))  # l'app lo lancia con python -I

import onvif  # noqa: E402
EZVIZ_PATH = re.compile(r"/Streaming/Channels/(\d)0(\d)", re.I)


def hide(url: str) -> str:
    return re.sub(r"//([^:/@]+):[^@]*@", r"//\1:***@", url)


def low_url(url: str) -> str:
    """Sottoflusso: canale X01 -> X02 (EZVIZ / Hikvision)."""
    return EZVIZ_PATH.sub(lambda m: f"/Streaming/Channels/{m.group(1)}02", url)


def probe(url: str) -> str:
    ff = percorsi.ffprobe()
    try:
        r = subprocess.run([ff, "-v", "error", "-rtsp_transport", "tcp", "-timeout", "8000000", "-show_entries",
                            "stream=codec_type,codec_name,width,height,avg_frame_rate,sample_rate", "-of", "json", url],
                           capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        return "nessuna risposta in 20 s"
    if r.returncode != 0:
        err = (r.stderr.strip().splitlines() or ["errore"])[-1]
        if "401" in err:
            return "password rifiutata (admin + codice di verifica sull'etichetta)"
        return hide(err)
    parts = []
    for s in json.loads(r.stdout).get("streams", []):
        if s.get("codec_type") == "video":
            n, d = (s.get("avg_frame_rate") or "0/1").split("/")
            fps = f"{float(n) / float(d):.0f} fps" if float(d) else "? fps"
            parts.append(f"video {s.get('codec_name')} {s.get('width')}x{s.get('height')} {fps}")
        elif s.get("codec_type") == "audio":
            parts.append(f"audio {s.get('codec_name')} {s.get('sample_rate')} Hz")
    return ", ".join(parts) or "nessun flusso"


def cerca():
    found = onvif.discover()
    if "--json" in sys.argv:   # per le Impostazioni ("Cerca le telecamere in rete")
        print(json.dumps(found, ensure_ascii=False))
        return
    if not found:
        print("Nessuna telecamera ONVIF ha risposto. Per le EZVIZ: RTSP acceso nell'app (accende anche ONVIF).")
    for d in found:
        print(f"- {d['ip']}: {d.get('name', '?')} / {d.get('hardware', '?')}"
              + (f", MAC {d['mac']}" if d.get("mac") else "") + f"  ({d['servizio']})")


def prova():
    cfg = json.loads(percorsi.config().read_text())
    cams = [c for c in cfg.get("telecamere", []) if EZVIZ_PATH.search(c.get("url", "")) or isinstance(c.get("onvif"), dict)]
    if not cams:
        print("Nessuna camera EZVIZ in config.json (url con /Streaming/Channels/ o blocco \"onvif\").")
    done_onvif = set()
    for c in cams:
        url = c.get("url", "")
        print(f"\n== {c.get('nome')} ({hide(url)})")
        if "INSERISCI" in url:
            print("   url da compilare: IP della camera e codice di verifica (Impostazioni -> camera -> Indirizzo)")
            continue
        print("   principale:", probe(url))
        if low_url(url) != url:
            print("   leggero:   ", probe(low_url(url)))
        o = c.get("onvif") if isinstance(c.get("onvif"), dict) else {}
        try:
            cl = onvif.Camera.from_rtsp(url, int(o.get("porta", 80)))
            if cl.host in done_onvif:
                continue
            done_onvif.add(cl.host)
            info = cl.device_info()
            print(f"   ONVIF: {info.get('Manufacturer', '?')} {info.get('Model', '?')}, firmware {info.get('FirmwareVersion', '?')}"
                  + (" (autenticazione HTTP digest)" if cl.http_digest else ""))
            for p in cl.profiles():
                try:
                    uri = hide(cl.stream_uri(p["token"]))
                except onvif.OnvifError as e:
                    uri = str(e)
                print(f"   profilo {p['token']!r} {p['nome']!r}: {p['codifica']} {p['risoluzione']}"
                      + ("  << PTZ" if p["ptz"] else "") + f"  {uri}")
        except onvif.OnvifError as e:
            print("   ONVIF:", e)


if __name__ == "__main__":
    if "--cerca" in sys.argv:
        cerca()
    elif "--prova" in sys.argv:
        prova()
    else:
        print(__doc__)
