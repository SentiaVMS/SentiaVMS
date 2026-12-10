"""Ricerca delle telecamere nella rete locale del Mac, per «Aggiungi telecamera» (26/11, richiesta dell'autore).

SOLA LETTURA: solo messaggi di scoperta e una prova di apertura delle porte RTSP (connessione TCP chiusa subito), nessun
comando ai dispositivi, nessun file scritto.

  .venv/bin/python cerca_telecamere.py --marca tuya|ezviz|tutte   -> una riga JSON
      {"ok": true, "telecamere": [...], "account_tuya": "ok"|"chiavi"|"errore"|null, "fonte_tuya": "cloud"|"rete"|null}

Tuya / Smart Life (26/11, scelta dell'autore): se Tuya Cloud e' collegato (chiavi nel config) e risponde, l'elenco e' quello
delle telecamere dell'account (nome dell'app, chiave locale per il movimento dalla Live view), con l'IP preso dalla rete
(«in_rete» falso = non si annuncia: IP da scrivere). Se il collegamento manca o non risponde: ricerca nella rete locale.
In rete ogni dispositivo Tuya Wi-Fi annuncia da solo la sua presenza in UDP (porte 6666/6667/7000; tinytuya.deviceScan,
~25 s): id, IP, versione del protocollo, codice prodotto. Una telecamera si riconosce dal codice prodotto (modelli noti),
da ONVIF (hardware TY-IPC / W51-TY) o dalla porta RTSP aperta (554 lampadine esterne, 8554 interne). Centrali, prese e
rele' restano fuori.
EZVIZ: SADP (multicast 239.255.255.250:37020, il protocollo di scoperta di Hikvision/EZVIZ) risponde anche con il servizio
locale spento: modello (CS-...), MAC, firmware; ONVIF (WS-Discovery) solo con il servizio locale acceso. Porta 554 aperta
= RTSP acceso.
"""
import json
import os
import re
import socket
import sys
import threading
import time
import uuid
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
sys.path.insert(0, str(BASE))  # l'app lo lancia con python -I

# codici prodotto Tuya delle telecamere conosciute -> modello del catalogo dell'app (tray/CameraCatalog.swift)
TUYA_CAMERA_PRODUCTS = {"wimbszslno3pek2a": "tuya.interna", "bu58lehmyltaevcz": "tuya.lampadina"}
TUYA_ONVIF_HW = (("ty-ipc", "tuya.interna"), ("w51-ty", "tuya.lampadina"))


def port_open(ip: str, port: int, timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def sadp(wait: float = 4.0) -> dict[str, dict]:
    """Dispositivi Hikvision/EZVIZ (SADP): ip -> {modello, mac, firmware, attivata}."""
    msg = (f'<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{str(uuid.uuid4()).upper()}</Uuid>'
           "<Types>inquiry</Types></Probe>")
    out: dict[str, dict] = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.bind(("", 37020))
        s.settimeout(0.5)
        for _ in range(2):
            s.sendto(msg.encode(), ("239.255.255.250", 37020))
        end = time.monotonic() + wait
        while time.monotonic() < end:
            try:
                data, (ip, _) = s.recvfrom(65535)
            except socket.timeout:
                continue
            t = data.decode(errors="replace")
            if "<ProbeMatch" not in t:
                continue

            def tag(k):
                m = re.search(f"<{k}>([^<]*)<", t)
                return m.group(1).strip() if m else ""
            ip = tag("IPv4Address") or ip
            out[ip] = {"modello": tag("DeviceDescription"), "mac": tag("MAC").replace("-", ":"),
                       "firmware": tag("SoftwareVersion"), "attivata": tag("Activated") != "false"}
    except OSError:
        pass
    finally:
        s.close()
    return out


def onvif_found(wait: float = 3.0) -> dict[str, dict]:
    try:
        import onvif
        return {d["ip"]: d for d in onvif.discover(wait)}
    except Exception:
        return {}


def tuya_scan() -> dict[str, dict]:
    try:
        import tinytuya
        return tinytuya.deviceScan(verbose=False, maxretry=12)
    except Exception:
        return {}


def tuya_account(lan: dict) -> tuple[str, dict]:
    """(stato, device_id -> dati dell'account) per le telecamere (categoria sp). Stato: «ok» (collegato e risponde),
    «chiavi» (collegamento non configurato), «errore» (configurato ma non risponde)."""
    try:
        cfg = json.loads(percorsi.config().read_text())
    except Exception:
        return "chiavi", {}
    tu = cfg.get("tuya", {})
    if any("INSERISCI" in str(tu.get(k, "INSERISCI")) for k in ("client_id", "secret")):
        return "chiavi", {}
    try:
        import tuya_dispositivi
        r = tuya_dispositivi.account_devices("sp", lan=lan, cfg=cfg)
    except Exception:
        return "errore", {}
    if not r.get("ok"):
        return "errore", {}
    return "ok", {d["device_id"]: d for d in r.get("dispositivi", [])}


def tuya_entry(ip: str, d: dict, onv: dict, a: dict, source: str) -> dict | None:
    """Una telecamera Tuya: d = annuncio in rete (vuoto se non trovata), a = dati dell'account (vuoto senza cloud).
    None = dispositivo della rete che non e' una telecamera (solo senza account: con l'account sono gia' telecamere)."""
    dev_id, pk = (d.get("gwId") or d.get("id") or a.get("device_id") or ""), d.get("productKey") or ""
    hw = " ".join(str(onv.get(ip, {}).get(k, "")) for k in ("name", "hardware")).lower()
    prod = str(a.get("prodotto", "")).lower()
    model = (TUYA_CAMERA_PRODUCTS.get(pk) or next((m for k, m in TUYA_ONVIF_HW if k in hw), None)
             or ("tuya.lampadina" if "bulb" in prod else "tuya.interna" if "interna" in prod or "indoor" in prod else None))
    rtsp = {p: port_open(ip, p) for p in (554, 8554)} if ip else {554: False, 8554: False}
    if model is None:
        if rtsp[8554]:
            model = "tuya.interna"
        elif rtsp[554]:
            model = "tuya.lampadina"
        elif a:
            model = "tuya.interna"      # telecamera dell'account di un modello che l'app non conosce
        else:
            return None                 # centrale, presa, rele': non e' una telecamera
    port = 8554 if model == "tuya.interna" else 554
    return {"marca": "tuya", "ip": ip, "modello_app": model, "device_id": dev_id, "fonte": source,
            "versione_protocollo": str(d.get("version") or a.get("versione_protocollo") or ""),
            "nome": a.get("nome", ""), "prodotto": a.get("prodotto", ""), "local_key": a.get("local_key", ""),
            "in_linea": a.get("in_linea", True), "in_rete": bool(ip), "rtsp": rtsp[port], "porta_rtsp": port,
            "onvif": ip in onv}


def search(brand: str) -> dict:
    want_tuya, want_ezviz = brand in ("tuya", "tutte"), brand in ("ezviz", "tutte")
    res: dict = {}
    jobs = [threading.Thread(target=lambda: res.__setitem__("onvif", onvif_found()))]
    if want_tuya:
        jobs.append(threading.Thread(target=lambda: res.__setitem__("tuya", tuya_scan())))
    if want_ezviz:
        jobs.append(threading.Thread(target=lambda: res.__setitem__("sadp", sadp())))
    for j in jobs:
        j.start()
    for j in jobs:
        j.join(60)
    onv = res.get("onvif", {})
    cams: list[dict] = []
    account = None

    if want_tuya:
        # 26/11 (l'autore): se Tuya Cloud e' collegato e risponde, l'elenco e' quello dell'account (anche le telecamere che ora
        # non si annunciano in rete: «non trovata in rete», IP da scrivere); altrimenti la ricerca nella rete locale
        lan = res.get("tuya", {})
        account, acc = tuya_account(lan)
        by_id = {(d.get("gwId") or d.get("id") or ""): (ip, d) for ip, d in lan.items()}
        if account == "ok":
            for dev_id, a in acc.items():
                ip, d = by_id.get(dev_id, ("", {}))
                cams.append(tuya_entry(ip, d, onv, a, "cloud"))
        else:
            for ip, d in lan.items():
                e = tuya_entry(ip, d, onv, {}, "rete")
                if e is not None:
                    cams.append(e)

    if want_ezviz:
        for ip, d in res.get("sadp", {}).items():
            desc = d.get("modello", "")
            if not desc.upper().startswith("CS-"):     # SADP risponde anche per Hikvision: qui solo EZVIZ
                continue
            cams.append({"marca": "ezviz", "ip": ip, "modello_app": "ezviz.h9c" if "H9C" in desc.upper() else "ezviz.altro",
                         "nome": desc, "prodotto": desc, "mac": d.get("mac", ""), "firmware": d.get("firmware", ""),
                         "rtsp": port_open(ip, 554), "porta_rtsp": 554, "onvif": ip in onv})
        for ip, d in onv.items():   # EZVIZ che risponde solo a ONVIF (SADP bloccato dalla rete)
            hw = (str(d.get("name", "")) + " " + str(d.get("hardware", ""))).upper()
            if "CS-" in hw and not any(c["ip"] == ip for c in cams):
                cams.append({"marca": "ezviz", "ip": ip, "modello_app": "ezviz.h9c" if "H9C" in hw else "ezviz.altro",
                             "nome": d.get("hardware") or d.get("name") or "EZVIZ", "prodotto": d.get("hardware", ""),
                             "rtsp": port_open(ip, 554), "porta_rtsp": 554, "onvif": True})

    if brand == "tutte":            # Hikvision e marche gemelle: SADP risponde anche con ONVIF spento (di serie sulle Hikvision)
        for ip, d in res.get("sadp", {}).items():
            desc = d.get("modello", "")
            if desc.upper().startswith("CS-") or any(c["ip"] == ip for c in cams):
                continue
            cams.append({"marca": "altra", "ip": ip, "modello_app": "altra.rtsp", "nome": ("Hikvision " + desc).strip(),
                         "prodotto": desc, "mac": d.get("mac", ""), "firmware": d.get("firmware", ""),
                         "rtsp": port_open(ip, 554), "porta_rtsp": 554, "onvif": ip in onv})
    if brand == "tutte":            # altre marche con ONVIF
        for ip, d in onv.items():
            if not any(c["ip"] == ip for c in cams):
                cams.append({"marca": "altra", "ip": ip, "modello_app": "altra.rtsp",
                             "nome": d.get("name") or d.get("hardware") or "", "prodotto": d.get("hardware", ""),
                             "rtsp": port_open(ip, 554), "porta_rtsp": 554, "onvif": True})
    cams.sort(key=lambda c: (not c["ip"], tuple(int(x) for x in c["ip"].split(".")) if c["ip"] else (), c.get("nome", "")))
    return {"ok": True, "telecamere": cams, "account_tuya": account,
            "fonte_tuya": ("cloud" if account == "ok" else "rete") if want_tuya else None}


def main():
    a = sys.argv[1:]
    brand = a[a.index("--marca") + 1] if "--marca" in a and len(a) > a.index("--marca") + 1 else "tutte"
    if brand not in ("tuya", "ezviz", "tutte"):
        print(json.dumps({"ok": False, "errore": t("marca sconosciuta: {marca}", marca=brand)}, ensure_ascii=False))
        return
    r = search(brand)
    if "--leggibile" in a:          # prova da terminale: senza chiavi locali
        for c in r["telecamere"]:
            print(f"- {c['marca']:5} {c['ip'] or '(non in rete)':15} {c['modello_app']:15} {c.get('nome') or '':28} "
                  f"RTSP {'acceso' if c['rtsp'] else 'spento'} (porta {c['porta_rtsp']})"
                  + (" · ONVIF" if c.get("onvif") else ""))
        print("account Tuya:", r["account_tuya"], "· fonte:", r["fonte_tuya"])
        return
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
