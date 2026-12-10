"""Elenco dei dispositivi Tuya comandabili in rete locale, per le "azioni Tuya" delle Impostazioni.

Legge dal cloud (progetto in config.json -> "tuya") nomi, chiavi locali e funzioni dei dispositivi, cerca in
rete locale l'indirizzo IP e la versione del protocollo (ascolto dei messaggi che i dispositivi Tuya
mandano da soli, nessun comando) e scrive CODE/tuya_dispositivi.json (chmod 600, fuori da git: contiene
le local_key). Tiene solo i dispositivi Wi-Fi con funzioni si'/no o a scelta scrivibili; esclusi
telecamere (PTZ dalla Live view) e centrale d'allarme (sezione Allarme Tuya).

Sicurezza: i dispositivi il cui nome contiene una parola di VIETATI (es. "sparo" nel nome) restano
nell'elenco ma marcati "vietato": le Impostazioni non li offrono e azioni_tuya.py si rifiuta di comandarli.

Uso:  .venv/bin/python tuya_dispositivi.py           (aggiorna l'elenco e stampa un riepilogo senza chiavi)
      .venv/bin/python tuya_dispositivi.py --stato   (in piu' legge lo stato attuale, solo lettura)
      .venv/bin/python tuya_dispositivi.py --camere  (telecamere dell'account + IP in rete: una riga JSON, nessun file)
      .venv/bin/python tuya_dispositivi.py --centrali (centrali d'allarme, stesso formato)
Le ultime due servono alle Impostazioni (procedura "Aggiungi telecamera", scelta della centrale): sola lettura.
"""
import json
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
sys.path.insert(0, str(BASE))
CATALOG = percorsi.dato("tuya_dispositivi.json")
VIETATI = ("sparo",)
ESCLUSE_CATEGORIE = {"sp", "wg2"}   # telecamere, centrale d'allarme

NOMI_FUNZIONI = {
    "switch_1": "Interruttore", "switch": "Interruttore", "switch_led": "Luce",
    "relay_status": "Stato alla riaccensione della corrente", "switch_type": "Tipo di interruttore esterno",
    "light_mode": "Modalita' spia",
}
NOMI_VALORI = {
    "relay_status": {"off": "spento", "on": "acceso", "memory": "come prima"},
    "switch_type": {"flip": "a levetta", "sync": "sincronizzato", "button": "a pulsante"},
}


def vietato(nome: str) -> bool:
    return any(v in nome.lower() for v in VIETATI)


def read_catalog() -> list[dict]:
    try:
        return json.loads(CATALOG.read_text())
    except (OSError, ValueError):
        return []


def build() -> list[dict]:
    import recorder
    import tinytuya
    cfg = json.loads(percorsi.config().read_text())
    tu = cfg.get("tuya", {})
    if any("INSERISCI" in str(tu.get(k, "INSERISCI")) for k in ("client_id", "secret")):
        raise SystemExit(t("Chiavi del cloud Tuya non compilate (Impostazioni -> Tuya Cloud)."))
    c = recorder.TuyaCloud(tu.get("endpoint", "https://openapi.tuyaeu.com"), tu["client_id"], tu["secret"])
    c._ensure_token()
    devs, last = [], ""
    while True:
        page = c._call("GET", "/v2.0/cloud/thing/device?" + (f"last_id={last}&" if last else "") + "page_size=20") or []
        devs += page
        if len(page) < 20:
            break
        last = page[-1]["id"]
    lan = {d.get("gwId"): (ip, str(d.get("version", ""))) for ip, d in tinytuya.deviceScan(verbose=False, maxretry=12).items()}
    old = {d["device_id"]: d for d in read_catalog()}
    out = []
    for d in devs:
        if d.get("category") in ESCLUSE_CATEGORIE or not d.get("localKey"):
            continue
        model = json.loads(c._call("GET", f"/v2.0/cloud/thing/{d['id']}/model")["model"])
        funcs = []
        timer_dp = None
        for s in model.get("services", []):
            for p in s.get("properties", []):
                ts = p.get("typeSpec", {})
                if p.get("code") in ("countdown_1", "countdown") and ts.get("type") == "value" and "w" in p.get("accessMode", ""):
                    timer_dp = int(p.get("abilityId"))  # timer interno: rientro anche se il Mac si ferma
                if "w" not in p.get("accessMode", "") or ts.get("type") not in ("bool", "enum"):
                    continue
                code = p.get("code", "")
                if ts["type"] == "bool":
                    valori = [{"valore": True, "nome": "acceso"}, {"valore": False, "nome": "spento"}]
                else:
                    valori = [{"valore": v, "nome": NOMI_VALORI.get(code, {}).get(v, v)} for v in ts.get("range", [])]
                funcs.append({"dp": int(p.get("abilityId")), "codice": code,
                              "nome": NOMI_FUNZIONI.get(code, code), "tipo": ts["type"], "valori": valori})
        if not funcs:
            continue
        nome = (d.get("customName") or d.get("name") or d["id"]).strip()
        ip, ver = lan.get(d["id"], (old.get(d["id"], {}).get("ip", ""), old.get(d["id"], {}).get("versione_protocollo", "")))
        funcs.sort(key=lambda f: (f["codice"] not in ("switch_1", "switch", "switch_led"), f["dp"]))
        out.append({"nome": nome, "device_id": d["id"], "ip": ip, "versione_protocollo": ver or "3.3",
                    "local_key": d["localKey"], "categoria": d.get("category"), "prodotto": d.get("productName"),
                    "vietato": vietato(nome), "dp_timer": timer_dp, "funzioni": funcs})
    out.sort(key=lambda x: (x["vietato"], x["nome"].lower()))
    tmp = CATALOG.with_name("." + CATALOG.name + ".tmp")
    tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(CATALOG)
    return out


def account_devices(category: str, lan: dict | None = None, cfg: dict | None = None) -> dict:
    """Dispositivi dell'account di una categoria (sp = telecamere, wg2 = centrali) con IP e versione trovati in rete
    (ascolto dei messaggi che mandano da soli, nessun comando). Nessun file scritto: le chiavi restano in memoria
    all'app finche' non salva il config."""
    import recorder
    import tinytuya
    if cfg is None:
        cfg = json.loads(percorsi.config().read_text())
    tu = cfg.get("tuya", {})
    if any("INSERISCI" in str(tu.get(k, "INSERISCI")) for k in ("client_id", "secret")):
        return {"ok": False, "errore": "chiavi"}
    try:
        c = recorder.TuyaCloud(tu.get("endpoint", "https://openapi.tuyaeu.com"), tu["client_id"], tu["secret"])
        c._ensure_token()
        devs, last = [], ""
        while True:
            page = c._call("GET", "/v2.0/cloud/thing/device?" + (f"last_id={last}&" if last else "") + "page_size=20") or []
            devs += page
            if len(page) < 20:
                break
            last = page[-1]["id"]
    except Exception as e:
        return {"ok": False, "errore": "cloud", "testo": str(e)[:200]}
    devs = [d for d in devs if d.get("category") == category]
    try:   # lan: risultato di una ricerca gia' fatta (cerca_telecamere.py), cosi' non si ascolta due volte
        lan = {d.get("gwId"): (ip, str(d.get("version", ""))) for ip, d in
               (lan if lan is not None else tinytuya.deviceScan(verbose=False, maxretry=12)).items()}
    except Exception:
        lan = {}
    out = []
    for d in devs:
        ip, ver = lan.get(d["id"], ("", ""))
        out.append({"nome": " ".join(str(d.get("customName") or d.get("name") or d["id"]).split()), "device_id": d["id"],
                    "local_key": d.get("localKey", ""), "prodotto": " ".join(str(d.get("productName") or "").split()),
                    "product_id": d.get("product_id") or d.get("productId") or "", "ip": ip,
                    "versione_protocollo": ver, "in_linea": bool(d.get("isOnline", True))})
    out.sort(key=lambda x: x["nome"].lower())
    return {"ok": True, "dispositivi": out}


def main():
    if "--camere" in sys.argv or "--centrali" in sys.argv:
        print(json.dumps(account_devices("sp" if "--camere" in sys.argv else "wg2"), ensure_ascii=False))
        return
    cat = build()
    print(t("{n} dispositivi comandabili salvati in {file}", n=len(cat), file=CATALOG.name))
    for d in cat:
        line = t("- {nome}: {ip} (protocollo {versione})", nome=d['nome'], ip=d['ip'] or t('IP non trovato in rete'),
                  versione=d['versione_protocollo'])
        if d["vietato"]:
            line += t(" - ESCLUSO per sicurezza")
        if "--stato" in sys.argv and d["ip"]:
            import tinytuya
            dev = tinytuya.Device(d["device_id"], d["ip"], d["local_key"], version=float(d["versione_protocollo"]))
            dev.set_socketTimeout(5)
            st = (dev.status() or {})
            dps = st.get("dps") or {}
            sw = [f"{f['nome']}={dps.get(str(f['dp']))}" for f in d["funzioni"][:1]]
            line += t(" - stato: {stato}", stato=", ".join(sw) if dps else t("non letto ({errore})", errore=st.get('Error', '?')))
        print(line)


if __name__ == "__main__":
    main()
