"""Avviso di prova di una telecamera (26/11, decisione 15 dell'autore): «Invia un avviso di prova» nella sezione Notifiche
della scheda della telecamera.

Manda SOLO sui canali Telegram e Alexa scelti per l'evento «Estraneo nella proprietà» di quella telecamera un
messaggio / annuncio che inizia con «PROVA» e dice che e' una prova. MAI allarme, automazioni o luci (questo script
non importa alarm, azioni_tuya ne' presenza). Telegram: agli stessi destinatari dell'avviso vero (chi vede la
telecamera, telegram.resolve(cfg, None, camera)), invio diretto e contato chat per chat. Alexa: annuncio solo a voce
(niente foto caricata) su ogni account pronto; l'intervallo minimo fra gli annunci veri non cambia.

Uso: .venv/bin/python prova_avviso.py "<nome telecamera>"
Stampa UNA riga JSON {"ok": bool, "righe": ["Telegram: ...", "Alexa: ..."]} ed esce sempre con 0.
Config: config.json accanto allo script (SENTIAVMS_CONFIG per una copia di prova).
"""
import datetime as dt
import json
import logging
import os
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
from lingua import t  # noqa: E402
sys.path.insert(0, str(BASE))          # con python -I la cartella dello script non e' nel path
CONFIG = percorsi.config()
LENS = re.compile(r" (obiettivo \d+|superiore|inferiore)$")    # = telegram._LENS / sorveglianza.LENS


def _service_name(name: str) -> str:
    """Nome con cui il servizio indica la telecamera (= recorder.safe_name): lo usa l'avviso vero."""
    return re.sub(r"[^\w\- ]+", "_", name).strip() or "camera"


def find_camera(cfg: dict, name: str) -> dict | None:
    """Telecamera per nome esatto; per una telecamera a due obiettivi anche il nome comune (-> obiettivo principale,
    quello che analizza)."""
    import notifiche
    cams = [c for c in cfg.get("telecamere") or cfg.get("cameras") or [] if isinstance(c, dict)]
    for c in cams:
        if str(c.get("nome") or c.get("name") or "") == name:
            try:     # obiettivo di dettaglio: l'avviso vero parte dal principale (con i suoi canali)
                main = notifiche.detail_principal(cfg, c)
            except Exception:
                main = None
            return next((x for x in cams if str(x.get("nome") or "") == main), c) if main else c
    lenses = [c for c in cams if LENS.sub("", str(c.get("nome") or "")) == name]
    for c in lenses:
        try:
            if not notifiche.detail_principal(cfg, c):
                return c
        except Exception:
            pass
    return lenses[0] if lenses else None


def _people(n: int) -> str:
    return t("1 persona") if n == 1 else t("{n} persone", n=n)


def telegram_line(cfg: dict, cam: dict, chosen: bool, text: str) -> tuple[bool, str]:
    if not chosen:
        return True, t("Telegram: non scelto")
    import telegram
    if not telegram.configured(cfg):
        return False, t("Telegram: le notifiche Telegram sono spente o senza destinatari")
    chats, missing = telegram.resolve(cfg, None, _service_name(str(cam.get("nome") or cam.get("name") or "")))
    if not chats:
        if missing:
            return False, t("Telegram: nessun destinatario collegato ({nomi} deve aprire il bot e premere Avvia)",
                            nomi=", ".join(missing))
        return False, t("Telegram: nessun destinatario vede questa telecamera")
    tok = telegram.settings(cfg)["bot_token"]
    sent, why = 0, None
    for chat in dict.fromkeys(chats):               # una chat una volta sola
        try:
            r = telegram._call(tok, "sendMessage", {"chat_id": chat, "text": text}, timeout=20)
        except Exception as e:
            r = {"ok": False, "description": str(e)}
        if r.get("ok"):
            sent += 1
        else:
            why = why or str(r.get("description") or t("errore"))
    if not sent:
        return False, t("Telegram: non inviato ({motivo})", motivo=why)
    if sent < len(set(chats)):
        line = t("Telegram: inviato a {persone} su {tutte} ({motivo})", persone=_people(sent), tutte=len(set(chats)),
                 motivo=why)
    else:
        line = t("Telegram: inviato a {persone}", persone=_people(sent))
    if missing:
        line += t(" · non collegati: {nomi}", nomi=", ".join(missing))
    return True, line


def alexa_line(cfg: dict, chosen: bool, speech: str) -> tuple[bool, str]:
    if not chosen:
        return True, t("Alexa: non scelto")
    import alexa
    if not alexa.configured(cfg):
        return False, t("Alexa: gli annunci Alexa sono spenti o nessun Echo è collegato")
    ok_names, why = [], None
    for acc in alexa.accounts(cfg):
        if not alexa.acc_ready(acc):
            continue
        ok, info = alexa.announce(cfg, acc, speech)      # solo a voce: nessuna foto caricata
        if ok:
            ok_names.append(str(acc.get("nome") or "Alexa"))
        else:
            why = why or info
    if not ok_names:
        return False, t("Alexa: annuncio non riuscito ({motivo})", motivo=why)
    return True, t("Alexa: annuncio inviato ({nomi})", nomi=", ".join(ok_names))


def run(name: str) -> dict:
    import notifiche
    cfg = json.loads(CONFIG.read_text())
    cam = find_camera(cfg, name)
    if cam is None:
        return {"ok": False, "righe": [t("Telegram: telecamera «{nome}» non trovata", nome=name),
                                       t("Alexa: telecamera non trovata")]}
    shown = str(cam.get("nome") or cam.get("name") or name)
    ch = notifiche.cam_channels(cam, cfg).get("estraneo") or {}  # canali scelti (non se partirebbero davvero)
    when = dt.datetime.now().strftime("%H:%M")
    text = t("PROVA · Estraneo nella proprietà · {telecamera} · {ora}\n\nQuesto è solo un avviso di prova, inviato dalle Impostazioni: nessuno è entrato. Allarme e automazioni non sono stati attivati.",  # noqa: E501
             telecamera=shown, ora=when)
    speech = t("Prova. Questo è solo un avviso di prova della telecamera {telecamera}. Nessuno è entrato.",
               telecamera=LENS.sub('', shown))
    rows, ok = [], True
    for fn, args in ((telegram_line, (cfg, cam, bool(ch.get("telegram")), text)),
                     (alexa_line, (cfg, bool(ch.get("alexa")), speech))):
        try:
            good, line = fn(*args)
        except Exception as e:
            good, line = False, (t("Telegram: errore ({errore})", errore=e) if fn is telegram_line
                                     else t("Alexa: errore ({errore})", errore=e))
        ok = ok and good
        rows.append(line)
    if not ch.get("telegram") and not ch.get("alexa"):
        ok = False                       # niente da provare: nessuno dei due canali e' scelto
    return {"ok": ok, "righe": rows}


def main() -> int:
    logging.disable(logging.CRITICAL)    # una sola riga sull'uscita
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    try:
        out = run(args[0]) if args else {"ok": False, "righe": [t("Telegram: manca il nome della telecamera"),
                                                                t("Alexa: manca il nome della telecamera")]}
    except Exception as e:
        out = {"ok": False, "righe": [t("Telegram: prova non riuscita ({errore})", errore=e),
                                      t("Alexa: prova non riuscita ({errore})", errore=e)]}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
